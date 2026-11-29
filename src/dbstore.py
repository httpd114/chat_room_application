# -*- coding: utf-8 -*-
"""
dbstore.py —— VIVID 聊天实验室的 SQLite 持久化层

设计目标：
1. 标准库 sqlite3，零第三方依赖；每个服务端口一个独立数据库文件，避免多服务器互联时互相覆盖。
2. 所有写操作加锁（RLock）+ WAL 模式，适合多线程服务端并发写入。
3. 持久化：上线/离线事件、总群/私聊/群聊消息、协议事件、账号资料、好友关系、群资料。
4. 提供统计查询接口：历史明细、按小时活跃度、按天活跃度，供监控台绘制图表。
"""
import hashlib
import json
import os
import secrets
import sqlite3
import threading
import time
import uuid


class DBStore:
    def __init__(self, path=None):
        base = os.path.dirname(os.path.abspath(__file__))
        self.path = path or os.environ.get("VIVID_DB") or os.path.join(base, "vivid_chat.db")
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=10)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self._init_schema()

    # ---------- 初始化 ----------
    def _init_schema(self):
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS boots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            boot_id TEXT UNIQUE NOT NULL,
            started_at TEXT NOT NULL,
            server_id TEXT NOT NULL,
            port INTEGER,
            web_port INTEGER,
            peer_port INTEGER,
            tls INTEGER DEFAULT 0,
            peers TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS join_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            boot_id TEXT,
            ts REAL NOT NULL,
            datetime TEXT NOT NULL,
            clock TEXT NOT NULL,
            account TEXT NOT NULL,
            nickname TEXT DEFAULT '',
            ip TEXT DEFAULT '',
            port TEXT DEFAULT '',
            server_id TEXT DEFAULT '',
            event TEXT NOT NULL DEFAULT 'join'
        );
        CREATE INDEX IF NOT EXISTS idx_join_ts ON join_events(ts);
        CREATE INDEX IF NOT EXISTS idx_join_account ON join_events(account);
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mid TEXT UNIQUE,
            boot_id TEXT,
            ts REAL NOT NULL,
            datetime TEXT NOT NULL,
            clock TEXT NOT NULL,
            kind TEXT NOT NULL,
            sender TEXT DEFAULT '',
            nickname TEXT DEFAULT '',
            receiver TEXT DEFAULT '',
            group_id TEXT DEFAULT '',
            group_name TEXT DEFAULT '',
            content TEXT DEFAULT '',
            server_id TEXT DEFAULT '',
            origin TEXT DEFAULT '',
            via TEXT DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_msg_ts ON messages(ts);
        CREATE INDEX IF NOT EXISTS idx_msg_kind ON messages(kind);
        CREATE INDEX IF NOT EXISTS idx_msg_sender ON messages(sender);
        CREATE TABLE IF NOT EXISTS net_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            boot_id TEXT,
            ts REAL NOT NULL,
            datetime TEXT NOT NULL,
            clock TEXT NOT NULL,
            typ TEXT NOT NULL,
            text TEXT DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_net_ts ON net_events(ts);
        CREATE TABLE IF NOT EXISTS accounts (
            account TEXT PRIMARY KEY,
            salt TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            last_login TEXT DEFAULT '',
            server_id TEXT DEFAULT '',
            owner_tag TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS profiles (
            account TEXT PRIMARY KEY,
            nickname TEXT DEFAULT '',
            first_seen TEXT,
            last_seen TEXT,
            last_ip TEXT DEFAULT '',
            last_port TEXT DEFAULT '',
            server_id TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS friendships (
            a TEXT NOT NULL,
            b TEXT NOT NULL,
            since TEXT NOT NULL,
            PRIMARY KEY (a, b)
        );
        CREATE TABLE IF NOT EXISTS groups (
            gkey TEXT PRIMARY KEY,
            gid INTEGER NOT NULL,
            name TEXT NOT NULL,
            owner TEXT NOT NULL,
            members TEXT NOT NULL,
            created TEXT NOT NULL,
            server_id TEXT NOT NULL
        );
        """)
        # 兼容旧库：messages 缺 via 列时补上（跨服来源可读名）
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(messages)")}
        if "via" not in cols:
            self.conn.execute("ALTER TABLE messages ADD COLUMN via TEXT DEFAULT ''")
        self.conn.commit()

    def _insert(self, sql, params=()):
        with self.lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur.rowcount, cur.lastrowid

    # ---------- 时间戳 ----------
    @staticmethod
    def _stamps(clock=None):
        ts = time.time()
        dt = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
        return ts, dt, (clock or time.strftime("%H:%M:%S", time.localtime(ts)))

    def boot(self, server_id, port, web_port, peer_port, tls, peers):
        boot_id = uuid.uuid4().hex[:12]
        ts, dt, _ = self._stamps()
        self._insert(
            "INSERT INTO boots(boot_id,started_at,server_id,port,web_port,peer_port,tls,peers) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (boot_id, dt, server_id, port, web_port, peer_port, int(bool(tls)), ",".join(peers or [])))
        return boot_id

    # ---------- 写入 ----------
    def log_join(self, boot_id, account, nickname, ip, port, server_id, event="join"):
        ts, dt, clock = self._stamps()
        self._insert(
            "INSERT INTO join_events(boot_id,ts,datetime,clock,account,nickname,ip,port,server_id,event) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (boot_id, ts, dt, clock, account, nickname, str(ip), str(port), server_id, event))

    def log_message(self, msg, kind, boot_id, server_id, receiver="", group_id="", group_name=""):
        """幂等写入：同一 _mid 只落库一次（gossip 多路径到达时不会重复统计）"""
        mid = msg.get("_mid") or uuid.uuid4().hex
        ts, dt, clock = self._stamps(msg.get("time"))
        self._insert(
            "INSERT OR IGNORE INTO messages(mid,boot_id,ts,datetime,clock,kind,sender,nickname,"
            "receiver,group_id,group_name,content,server_id,origin,via) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (mid, boot_id, ts, dt, clock, kind,
             msg.get("from", ""), msg.get("nickname", ""), receiver,
             str(group_id), group_name, msg.get("content", ""),
             server_id, msg.get("_origin", ""), msg.get("via", "")))

    def log_event(self, boot_id, typ, text):
        ts, dt, clock = self._stamps()
        self._insert(
            "INSERT INTO net_events(boot_id,ts,datetime,clock,typ,text) VALUES(?,?,?,?,?,?)",
            (boot_id, ts, dt, clock, typ, str(text)))

    def upsert_profile(self, account, nickname, ip, port, server_id):
        ts, dt, _ = self._stamps()
        with self.lock:
            row = self.conn.execute("SELECT first_seen FROM profiles WHERE account=?", (account,)).fetchone()
            first = row["first_seen"] if row else dt
            self.conn.execute(
                "INSERT INTO profiles(account,nickname,first_seen,last_seen,last_ip,last_port,server_id) "
                "VALUES(?,?,?,?,?,?,?) ON CONFLICT(account) DO UPDATE SET "
                "nickname=excluded.nickname,last_seen=excluded.last_seen,"
                "last_ip=excluded.last_ip,last_port=excluded.last_port,server_id=excluded.server_id",
                (account, nickname, first, dt, str(ip), str(port), server_id))
            self.conn.commit()

    # ---------- 账号归属（永久唯一 + 密码校验） ----------
    @staticmethod
    def _hash_password(password, salt):
        """PBKDF2-HMAC-SHA256，10 万次迭代，返回十六进制摘要"""
        return hashlib.pbkdf2_hmac(
            "sha256", (password or "").encode("utf-8"),
            bytes.fromhex(salt), 100000).hex()

    def account_exists(self, account):
        with self.lock:
            row = self.conn.execute(
                "SELECT 1 FROM accounts WHERE account=?", (account,)).fetchone()
            return row is not None

    def register_account(self, account, password, server_id=""):
        """注册账号：账号永久唯一，一旦存在任何人都不能再注册同名。
        返回 (成功与否, 提示信息)
        """
        account = (account or "").strip()
        if not account:
            return False, "账号不能为空"
        if not password:
            return False, "密码不能为空"
        with self.lock:
            if self.conn.execute("SELECT 1 FROM accounts WHERE account=?", (account,)).fetchone():
                return False, "账号「{}」已被注册，不能重名".format(account)
            salt = secrets.token_hex(16)
            digest = self._hash_password(password, salt)
            dt = self._stamps()[1]
            self.conn.execute(
                "INSERT INTO accounts(account,salt,password_hash,created_at,last_login,server_id) "
                "VALUES(?,?,?,?,?,?)", (account, salt, digest, dt, dt, server_id))
            self.conn.commit()
            return True, "注册成功"

    def verify_account(self, account, password):
        """校验账号密码：不存在或密码错误都返回 False"""
        with self.lock:
            row = self.conn.execute(
                "SELECT salt,password_hash FROM accounts WHERE account=?", (account,)).fetchone()
            if not row:
                return False
            return secrets.compare_digest(
                self._hash_password(password or "", row["salt"]), row["password_hash"])

    def touch_login(self, account):
        with self.lock:
            self.conn.execute("UPDATE accounts SET last_login=? WHERE account=?",
                              (self._stamps()[1], account))
            self.conn.commit()

    def migrate_profiles(self, default_password=None):
        """旧版本遗留账号迁移：profiles 里有、accounts 里没有的账号自动登记，
        密码默认为账号名本身（可在 README 中说明），避免历史账号变成无主账号。
        返回迁移账号数量。
        """
        migrated = 0
        with self.lock:
            rows = self.conn.execute(
                "SELECT p.account FROM profiles p "
                "WHERE NOT EXISTS(SELECT 1 FROM accounts a WHERE a.account=p.account)").fetchall()
            for r in rows:
                account = r["account"]
                salt = secrets.token_hex(16)
                pwd = default_password(account) if default_password else account
                digest = self._hash_password(pwd, salt)
                dt = self._stamps()[1]
                self.conn.execute(
                    "INSERT OR IGNORE INTO accounts(account,salt,password_hash,created_at,last_login,server_id) "
                    "VALUES(?,?,?,?,?,?)", (account, salt, digest, dt, dt, "legacy"))
                migrated += 1
            if migrated:
                self.conn.commit()
        return migrated

    def add_friendship(self, a, b):
        a, b = sorted([a, b])
        _, dt, _ = self._stamps()
        self._insert("INSERT OR IGNORE INTO friendships(a,b,since) VALUES(?,?,?)", (a, b, dt))

    def save_group(self, gid, name, owner, members, created, server_id):
        self._insert(
            "INSERT INTO groups(gkey,gid,name,owner,members,created,server_id) VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(gkey) DO UPDATE SET name=excluded.name,members=excluded.members",
            ("{}:{}".format(server_id, gid), int(gid), name, owner,
             json.dumps(sorted(members), ensure_ascii=False), created, server_id))

    # ---------- 历史查询 ----------
    def history(self, limit=200, offset=0, kind="", keyword="", hours=0):
        where, args = [], []
        if kind:
            where.append("kind=?")
            args.append(kind)
        if keyword:
            like = "%{}%".format(keyword.replace("%", "\\%").replace("_", "\\_"))
            where.append("(sender LIKE ? ESCAPE '\\' OR nickname LIKE ? ESCAPE '\\' "
                         "OR content LIKE ? ESCAPE '\\' OR receiver LIKE ? ESCAPE '\\' "
                         "OR group_name LIKE ? ESCAPE '\\')")
            args += [like] * 5
        if hours:
            where.append("ts>=?")
            args.append(time.time() - int(hours) * 3600)
        sql = "SELECT * FROM messages"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY ts DESC,id DESC LIMIT ? OFFSET ?"
        args += [int(limit), int(offset)]
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def join_history(self, limit=200, offset=0, keyword="", event=""):
        where, args = [], []
        if event:
            where.append("event=?")
            args.append(event)
        if keyword:
            like = "%{}%".format(keyword.replace("%", "\\%").replace("_", "\\_"))
            where.append("(account LIKE ? ESCAPE '\\' OR nickname LIKE ? ESCAPE '\\' "
                         "OR ip LIKE ? ESCAPE '\\')")
            args += [like] * 3
        sql = "SELECT * FROM join_events"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY ts DESC,id DESC LIMIT ? OFFSET ?"
        args += [int(limit), int(offset)]
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def event_history(self, limit=200):
        with self.lock:
            return [dict(r) for r in self.conn.execute(
                "SELECT * FROM net_events ORDER BY ts DESC,id DESC LIMIT ?", (int(limit),)).fetchall()]

    def boots(self, limit=20):
        with self.lock:
            return [dict(r) for r in self.conn.execute(
                "SELECT * FROM boots ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()]

    def activity(self, days=7):
        """按小时 / 按天统计活跃度，用于高峰时段图表"""
        since = time.time() - max(1, int(days)) * 86400
        with self.lock:
            msg_hour = self.conn.execute(
                "SELECT substr(datetime,12,2) h,COUNT(*) c FROM messages WHERE ts>=? GROUP BY h",
                (since,)).fetchall()
            join_hour = self.conn.execute(
                "SELECT substr(datetime,12,2) h,COUNT(*) c FROM join_events WHERE ts>=? GROUP BY h",
                (since,)).fetchall()
            msg_day = self.conn.execute(
                "SELECT substr(datetime,1,10) d,COUNT(*) c FROM messages WHERE ts>=? GROUP BY d",
                (since,)).fetchall()
            join_day = self.conn.execute(
                "SELECT substr(datetime,1,10) d,COUNT(*) c FROM join_events WHERE ts>=? GROUP BY d",
                (since,)).fetchall()
        mh = {r["h"]: r["c"] for r in msg_hour}
        jh = {r["h"]: r["c"] for r in join_hour}
        hourly = []
        for h in range(24):
            key = "{:02d}".format(h)
            hourly.append({"hour": key, "messages": mh.get(key, 0), "joins": jh.get(key, 0)})
        md = {r["d"]: r["c"] for r in msg_day}
        jd = {r["d"]: r["c"] for r in join_day}
        days_list = []
        for i in range(max(1, int(days)) - 1, -1, -1):
            key = time.strftime("%Y-%m-%d", time.localtime(time.time() - i * 86400))
            days_list.append({"day": key, "messages": md.get(key, 0), "joins": jd.get(key, 0)})
        peak = max(hourly, key=lambda x: x["messages"] + x["joins"])
        return {"hourly": hourly, "daily": days_list,
                "peak_hour": peak["hour"] if (peak["messages"] + peak["joins"]) else "",
                "peak_total": peak["messages"] + peak["joins"]}

    def overview(self):
        with self.lock:
            q = lambda sql: self.conn.execute(sql).fetchone()[0]
            return {
                "messages": q("SELECT COUNT(*) FROM messages"),
                "joins": q("SELECT COUNT(*) FROM join_events WHERE event='join'"),
                "users": q("SELECT COUNT(*) FROM profiles"),
                "groups": q("SELECT COUNT(*) FROM groups"),
                "friendships": q("SELECT COUNT(*) FROM friendships"),
                "boots": q("SELECT COUNT(*) FROM boots"),
                "first_at": q("SELECT MIN(datetime) FROM messages") or "",
                "last_at": q("SELECT MAX(datetime) FROM messages") or "",
            }

    # ---------- 恢复内存状态 ----------
    def load_state(self, server_id, limit=1000):
        """从库恢复历史与好友/群资料，让服务端重启后客户端仍能看到旧消息"""
        with self.lock:
            profiles = {r["account"]: {"nickname": r["nickname"]}
                        for r in self.conn.execute("SELECT * FROM profiles")}
            friends = {}
            for r in self.conn.execute("SELECT a,b FROM friendships"):
                friends.setdefault(r["a"], set()).add(r["b"])
                friends.setdefault(r["b"], set()).add(r["a"])
            rows = self.conn.execute(
                "SELECT * FROM (SELECT * FROM messages ORDER BY ts DESC,id DESC LIMIT ?) ORDER BY ts,id",
                (limit,)).fetchall()
            groups = {}
            for r in self.conn.execute("SELECT * FROM groups WHERE server_id=?", (server_id,)):
                groups[int(r["gid"])] = {
                    "id": int(r["gid"]), "name": r["name"], "owner": r["owner"],
                    "members": set(json.loads(r["members"])), "created": r["created"]}
            next_gid = max(groups.keys()) + 1 if groups else 1

        general, private, group_history = [], {}, {}
        for r in rows:
            base = {"_mid": r["mid"], "_origin": r["origin"], "from": r["sender"],
                    "nickname": r["nickname"], "content": r["content"], "time": r["clock"]}
            kind = r["kind"]
            if kind == "general":
                general.append(dict(base, type="chat"))
            elif kind == "private":
                a, b = r["sender"], r["receiver"]
                if a and b:
                    key = "|".join(sorted([a, b]))
                    private.setdefault(key, []).append(dict(base, type="private", peer=b))
            elif kind == "group":
                try:
                    gid = int(r["group_id"])
                except (TypeError, ValueError):
                    continue
                group_history.setdefault(gid, []).append(
                    dict(base, type="group_msg", group_id=gid, group_name=r["group_name"]))
            elif kind == "system":
                general.append({"_mid": r["mid"], "_origin": r["origin"], "type": "system",
                                "from": "系统", "nickname": "系统",
                                "content": r["content"], "time": r["clock"]})
        return {"accounts": profiles, "friends": friends, "groups": groups,
                "next_group_id": next_gid, "general": general,
                "private": private, "group_history": group_history}

    def close(self):
        with self.lock:
            try:
                self.conn.close()
            except Exception:
                pass
