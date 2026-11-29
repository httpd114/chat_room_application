# -*- coding: utf-8 -*-
"""
VIVID 聊天实验室 · 服务端
- 网络核心：netcore.ReliableChannel（帧协议 / CRC32 / 序列号 / ACK / 重传 / 去重 / 心跳）
- 多服务器 gossip 互联：服务器之间转发消息与在线状态，全局消息 ID 去重防环
- Web 可视化监控台：端口 8000
- 可选 TLS：设置环境变量 VIVID_TLS=1，并用 certs/server.crt + server.key
"""
import socket
import sys
import os
import ssl
import time
import json
import uuid
import hmac
import hashlib
import secrets
from http.cookies import SimpleCookie
from urllib.parse import urlparse, parse_qs
from threading import Thread, RLock
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

import netcore
from netcore import ReliableChannel
from dashboard import DASHBOARD_HTML
from dbstore import DBStore
import ai_assistant

host = '0.0.0.0'
port = int(os.environ.get("VIVID_PORT", "5000"))
web_port = int(os.environ.get("VIVID_WEB_PORT", "8000"))
SERVER_ID = uuid.uuid4().hex[:8]           # 本服务器唯一标识（gossip 去重用）
# 演示用可读名：两台服务器一眼分清谁是 A / B；默认用 ID 前 6 位
SERVER_NAME = os.environ.get("VIVID_SERVER_NAME") or ("节点-" + SERVER_ID[:6])
TLS_ENABLED = os.environ.get("VIVID_TLS", "0") == "1"
PEERS = [p for p in os.environ.get("VIVID_PEERS", "").split(",") if p.strip()]  # host:port 列表
PEER_PORT = port + 1                        # 服务器互联端口（聊天端口 +1）

# Web 监控台登录凭据（可通过环境变量覆盖）
ADMIN_USER = os.environ.get("VIVID_ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("VIVID_ADMIN_PASS", "vivid2026")
SESSION_SECRET = secrets.token_hex(16)      # 进程级会话密钥，重启后旧 cookie 失效
SESSIONS = {}                               # token -> 过期时间戳
SESSION_TTL = 8 * 3600
# 浏览器 cookie 按域名共享、不区分端口。两台监控台同为 localhost，若用同一个
# cookie 名会互相覆盖，导致一边登录另一边立刻失效。按 Web 端口区分即可共存。
SESSION_COOKIE = "vivid_session_{}".format(web_port)

# 多服务器互联共享口令：只有口令一致的服务器才能 gossip
PEER_SECRET = os.environ.get("VIVID_PEER_SECRET", "vivid-lab-2026")


def peer_auth():
    """握手口令摘要：不直接传输明文共享密钥"""
    return hmac.new(PEER_SECRET.encode("utf-8"), b"vivid-peer-handshake", hashlib.sha256).hexdigest()


def acquire_instance_lock():
    """独占进程锁：同一聊天端口只允许一个服务端实例。

    Windows 的 SO_REUSEADDR 允许多个进程绑定同一端口，后启动的会偷偷抢走
    连接，导致浏览器连到不同进程、拓扑节点乱跳、session 对不上。这里用
    独占文件锁杜绝多开：进程退出时系统自动释放锁，不会残留死锁文件。
    """
    global _instance_lock_file
    lock_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        ".vivid_server_{}.lock".format(port))
    try:
        f = open(lock_path, "a+")
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        try:
            f.close()
        except Exception:
            pass
        print("\n" + "=" * 64)
        print("  启动失败：聊天端口 {} 已经有服务端在运行！".format(port))
        print("  不要重复双击 bat。请先关闭已有的服务端窗口，")
        print("  或在任务管理器结束对应的 python.exe，再重新启动。")
        print("=" * 64 + "\n")
        time.sleep(6)
        sys.exit(1)
    f.seek(0)
    f.truncate()
    f.write(str(os.getpid()))
    f.flush()
    _instance_lock_file = f


def create_server_socket():
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        return sock
    except socket.error as e:
        print("\nError creating server socket: {}".format(e))
        time.sleep(5)
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))
            return sock
        except socket.error as e:
            print("\nFailed to create server socket: {}".format(e))
            sys.exit(1)


_instance_lock_file = None
acquire_instance_lock()
sock = create_server_socket()

# ============ 持久化层 ============
# 每个服务端口独立一个库文件，方便一台机器上演示多服务器互联
DB_PATH = os.environ.get("VIVID_DB") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "vivid_chat_{}.db".format(port))
db = DBStore(DB_PATH)
_LEGACY_MIGRATED = db.migrate_profiles()  # 旧版本账号自动登记，永久锁定归属
BOOT_ID = db.boot(SERVER_ID, port, web_port, PEER_PORT, TLS_ENABLED, PEERS)
_saved = db.load_state(SERVER_ID)

# ============ 数据模型 ============
running = True
lock = RLock()

clients = {}            # conn -> account
addresses = {}          # conn -> (ip, port)
channels = {}           # conn -> ReliableChannel
account_conn = {}       # account -> conn（仅在线）
join_time = {}          # account -> 接入时间
total_connections = 0

accounts = dict(_saved["accounts"])     # account -> {nickname, ip, port, last_seen}
friends = {k: set(v) for k, v in _saved["friends"].items()}
friend_requests = {}    # 目标账号 -> [{from, time}]  待验证好友请求

general_history = list(_saved["general"])          # 总群（数据库恢复）
private_history = dict(_saved["private"])          # key=排序后的"a|b"
groups = dict(_saved["groups"])                    # group_id -> {...}
group_history = dict(_saved["group_history"])
next_group_id = _saved["next_group_id"]

offline_private = {}    # account -> [私聊消息]  离线暂存
offline_invites = {}    # account -> [群邀请]  离线暂存

# 网络层统计与事件
net_events = []         # 协议事件环形缓冲
seen_msg_ids = set()    # gossip 全局消息 ID 去重
peer_channels = {}      # "host:port" -> ReliableChannel（服务器互联）
peer_names = {}         # sid -> 可读名（拓扑/徽章显示用）
peer_lock = RLock()

# 跨服在线成员：account -> {name, ip, port, joined, server, sid, ts}
# 只保存“其他服务器”的用户，本机用户仍以 account_conn 为准
remote_members = {}
PRESENCE_TTL = 90        # 超过 90 秒没刷新视为掉线（心跳周期远小于此）

MAX_EVENTS = 120
MAX_SEEN_IDS = 5000


def now():
    return time.strftime("%H:%M:%S")


def log_event(typ, text):
    with lock:
        net_events.append({"time": now(), "type": typ, "text": text})
        if len(net_events) > MAX_EVENTS:
            net_events.pop(0)
    db.log_event(BOOT_ID, typ, text)


def new_uid():
    return "{}-{}".format(SERVER_ID, uuid.uuid4().hex[:10])


def stamp(obj):
    """原地给消息打全局唯一 ID + 来源服务器标识（gossip 去重/防环用）"""
    if "_mid" not in obj:
        obj["_mid"] = new_uid()
        obj["_origin"] = SERVER_ID
        obj["_origin_name"] = SERVER_NAME   # 可读来源名，客户端用来显示“跨服”徽章
    return obj


# ============ 网络发送（可靠帧） ============
def send_json(conn, obj):
    """统一发送入口：改走可靠通道；消息原地打全局 ID 便于 gossip 去重"""
    rc = channels.get(conn)
    if not rc:
        return False
    stamp(obj)
    return rc.send(obj)


def deliver(account, obj):
    """投递给某账号：在线则直发，离线则按类型暂存；远程账号交给 gossip"""
    with lock:
        conn = account_conn.get(account)
    if conn and send_json(conn, obj):
        return True
    t = obj.get("type")
    with lock:
        if t == "private":
            offline_private.setdefault(account, []).append(obj)
        elif t == "group_invite":
            offline_invites.setdefault(account, []).append(obj)
    gossip_relay(obj)   # 本地没有该账号，转发给其他服务器碰碰运气
    return False


def is_online(account):
    with lock:
        return account in account_conn


def friend_pair(a, b):
    return "|".join(sorted([a, b]))


def _collect_online():
    """汇总本机 + 跨服在线账号：account -> {nickname, ip, port(客户端源端口), server_name}"""
    out = {}
    with lock:
        for acc, conn in account_conn.items():
            addr = addresses.get(conn) or ("", 0)
            out[acc] = {"account": acc, "nickname": accounts.get(acc, {}).get("nickname", acc),
                        "ip": addr[0], "port": addr[1], "server_name": SERVER_NAME, "remote": False}
        for acc, m in remote_members.items():
            if acc in out:              # 同名以本机为准
                continue
            out[acc] = {"account": acc, "nickname": m.get("nickname", acc),
                        "ip": m.get("ip", ""), "port": m.get("port", 0),
                        "server_name": m.get("server", ""), "remote": True}
    return out


def resolve_target(query, exclude=None):
    """把加好友输入解析成目标。返回 (account, ambiguous)：

      · 纯账号 alice        → 直接命中该账号
      · 纯 IP 127.0.0.1     → 该 IP 下只有 1 个在线账号就直接选中；
                               有多个则 ambiguous=候选列表，提示用户补填端口
      · IP:端口 127.0.0.1:54321 → 按「客户端源端口」精确定位
      · 账号:端口 alice:54321   → 账号+源端口双条件定位
    这里的端口一律指客户端连接源端口（监控台里显示的那个），不是服务器监听端口。
    """
    q = (query or "").strip()
    if not q:
        return None, None

    account_hint, loc = None, q
    if "@" in q:
        account_hint, loc = [x.strip() for x in q.split("@", 1)]

    host, port_num = None, None
    if ":" in loc:
        left, right = loc.rsplit(":", 1)
        if right.isdigit():
            host, port_num = left.strip(), int(right)
        else:
            host = loc
    elif loc.isdigit():
        port_num = int(loc)
    elif loc.replace(".", "").isdigit() and "." in loc:
        host = loc                      # 纯 IP
    elif loc:
        if not account_hint:
            account_hint = loc          # 普通账号名
        loc = ""

    candidates = [i for i in _collect_online().values() if i["account"] != exclude]

    # left 段是 IP 形态（含 localhost）才当 IP 限定，否则当账号限定
    host_is_ip = bool(host) and (host.replace(".", "").isdigit() or host == "localhost")
    name_hint = account_hint or (None if host_is_ip else host)

    # 1) IP + 源端口：精确定位到具体某个客户端窗口
    if port_num is not None:
        for i in candidates:
            if i["port"] != port_num:
                continue
            if host_is_ip and i["ip"] and host not in (i["ip"], "localhost"):
                continue
            if name_hint and i["account"] != name_hint:
                continue
            return i["account"], None
        return None, None

    # 3) 账号优先：不管在 A 还是 B，账号唯一
    if name_hint and not host_is_ip:
        for i in candidates:
            if i["account"] == name_hint:
                return i["account"], None
        return None, None

    # 4) 纯 IP：先数这个 IP 下有几个在线账号
    if host:
        matched = [i for i in candidates
                   if i["ip"] and host in (i["ip"], "localhost")]
        if len(matched) == 1:
            return matched[0]["account"], None
        if len(matched) > 1:
            return None, matched          # 多个 → 让用户补端口
        return None, None

    # 5) 兜底：纯账号名
    if q != exclude and q in accounts:
        return q, None
    return None, None


def resolve_account(query, exclude=None):
    """兼容旧调用：只返回唯一命中的账号，多个歧义时返回 None。"""
    acc, _ = resolve_target(query, exclude)
    return acc


def account_info(account):
    with lock:
        prof = accounts.get(account, {})
        conn = account_conn.get(account)
        addr = addresses.get(conn) if conn else None
        if conn or not remote_members.get(account):
            return {
                "account": account,
                "nickname": prof.get("nickname", account),
                "online": conn is not None,
                "ip": addr[0] if addr else prof.get("ip", ""),
                "port": addr[1] if addr else prof.get("port", ""),
            }
        # 跨服好友：本机没有连接，用 gossip 成员快照补全昵称/在线/来源
        m = remote_members[account]
        return {
            "account": account,
            "nickname": m.get("nickname", account),
            "online": True,
            "ip": m.get("ip", ""),
            "port": m.get("port", 0),
            "server_name": m.get("server", ""),
            "remote": True,
        }


def sync_payload(account):
    """生成完整好友/群同步帧：用于登录，也用于好友/群关系变化后双向刷新"""
    with lock:
        friend_list = [account_info(f) for f in friends.get(account, set())]
        group_list = [{"id": g["id"], "name": g["name"], "owner": g["owner"],
                       "members": sorted(g["members"])} for g in groups.values()
                      if account in g["members"]]
    return {"type": "sync", "friends": friend_list, "groups": group_list}


# ============ 业务处理 ============
def broadcast_general(sender, content, mid=None, from_peer=None, origin_name=None):
    msg = {"type": "chat", "from": sender, "nickname": accounts.get(sender, {}).get("nickname", sender),
           "content": content, "time": now()}
    if mid:
        msg["_mid"] = mid
    # 跨服消息标记来源服务器名，客户端据此显示“跨服 · 来自 XX”徽章
    if origin_name:
        msg["via"] = origin_name
    stamp(msg)
    with lock:
        if not any(m.get("_mid") == msg.get("_mid") for m in general_history):
            general_history.append(msg)
        targets = list(account_conn.items())
    db.log_message(msg, "general", BOOT_ID, SERVER_ID)
    for acc, conn in targets:
        send_json(conn, msg)
    log_event("CHAT", "{}: {}".format(sender, content[:30]))
    if from_peer is None:
        gossip_relay(msg)


def system_broadcast(text, mid=None, from_peer=None):
    msg = {"type": "system", "content": text, "time": now()}
    if mid:
        msg["_mid"] = mid
    stamp(msg)
    db.log_message(msg, "system", BOOT_ID, SERVER_ID)
    with lock:
        targets = list(account_conn.values())
    for conn in targets:
        send_json(conn, msg)
    if from_peer is None:
        gossip_relay(msg)


def establish_friendship(a, b):
    """幂等建立双向好友关系（本机服务端内存 + SQLite），跨服确认时也调用。"""
    if not a or not b or a == b:
        return
    with lock:
        friends.setdefault(a, set()).add(b)
        friends.setdefault(b, set()).add(a)
    db.add_friendship(a, b)


def send_friend_request(account, query):
    target, ambiguous = resolve_target(query, exclude=account)
    if ambiguous:
        # 同一 IP 下有多个在线账号：列出端口让用户补填，例如 127.0.0.1:54321
        lines = ["「{}」下有多个在线用户，请在 IP 后补填端口：".format(query)]
        for i in ambiguous:
            lines.append("  {}  端口 {}".format(i["account"], i["port"]))
        lines.append("示例：127.0.0.1:{}".format(ambiguous[0]["port"]))
        send_json(account_conn[account], {"type": "notice", "content": "\n".join(lines)})
        return
    if not target:
        send_json(account_conn[account], {"type": "notice", "content": "找不到账号/IP：{}".format(query)})
        return
    if target == account:
        send_json(account_conn[account], {"type": "notice", "content": "不能添加自己"})
        return
    with lock:
        if target in friends.get(account, set()):
            send_json(account_conn[account], {"type": "notice", "content": "对方已经是你的好友"})
            return
        reqs = friend_requests.setdefault(target, [])
        if any(r["from"] == account for r in reqs):
            send_json(account_conn[account], {"type": "notice", "content": "已发送过请求，请等待对方确认"})
            return
        reqs.append({"from": account, "nickname": accounts.get(account, {}).get("nickname", account), "time": now()})
    # 必须带 to：跨服时对方服务器靠它定位本地接收人；只有 from 会被误当成收件人转发出去
    deliver(target, {"type": "friend_request", "to": target, "from": account,
                     "nickname": accounts.get(account, {}).get("nickname", account), "time": now()})
    send_json(account_conn[account], {"type": "notice", "content": "好友请求已发送给 {}".format(target)})


def reply_friend(account, from_account, accept):
    with lock:
        reqs = friend_requests.get(account, [])
        req = next((r for r in reqs if r["from"] == from_account), None)
        if req:
            reqs.remove(req)
    if not accept or not req:
        return
    # 本机（接受方所在服务器）立即建立好友关系
    establish_friendship(account, from_account)
    info = account_info(account)
    # 通知本机接受方：好友列表刷新 + 回执
    conn = account_conn.get(account)
    if conn:
        peer_info = account_info(from_account)
        send_json(conn, {"type": "friend_added", "account": from_account,
                         "nickname": peer_info["nickname"],
                         "online": peer_info["online"],
                         "ip": peer_info["ip"], "port": peer_info["port"]})
        send_json(conn, sync_payload(account))
        send_json(conn, {"type": "notice", "content": "已添加 {} 为好友".format(from_account)})
    # 通知发起方：本机直发，跨服则 gossip 到对方服务器，由对方服务端落地好友关系
    if from_account in account_conn:
        send_json(account_conn[from_account], {"type": "friend_added", "account": account,
                                               "nickname": info["nickname"], "online": True,
                                               "ip": info["ip"], "port": info["port"]})
        send_json(account_conn[from_account], sync_payload(from_account))
    else:
        obj = {"type": "friend_added", "to": from_account,
               "account": account, "nickname": info["nickname"],
               "online": True, "ip": info["ip"], "port": info["port"],
               "server_port": port}
        deliver(from_account, obj)


def send_private(account, to, content):
    with lock:
        if to not in friends.get(account, set()):
            send_json(account_conn[account], {"type": "notice", "content": "{} 还不是你的好友".format(to)})
            return
        key = friend_pair(account, to)
        msg = {"type": "private", "from": account, "nickname": accounts.get(account, {}).get("nickname", account),
               "content": content, "time": now(), "peer": to}
        private_history.setdefault(key, []).append(msg)
    stamp(msg)
    db.log_message(msg, "private", BOOT_ID, SERVER_ID, receiver=to)
    send_json(account_conn[account], msg)
    deliver(to, msg)


def create_group(owner, name, members):
    with lock:
        global next_group_id
        gid = next_group_id
        next_group_id += 1
        all_members = set(members) | {owner}
        created = now()
        groups[gid] = {"id": gid, "name": name, "owner": owner,
                       "members": all_members, "created": created}
        group_history[gid] = []
    db.save_group(gid, name, owner, all_members, created, SERVER_ID)
    for m in all_members:
        if m == owner:
            continue
        invite = {"type": "group_invite", "group_id": gid, "name": name,
                  "from": owner, "time": now()}
        deliver(m, invite)
    owner_conn = account_conn.get(owner)
    if owner_conn:
        # 群主自己也必须拿到最新群列表，否则建群后界面里什么都看不到
        send_json(owner_conn, sync_payload(owner))
        send_json(owner_conn, {"type": "notice",
                               "content": "群聊「{}」已创建，等待成员确认".format(name)})


def reply_group(account, gid, accept):
    with lock:
        g = groups.get(gid)
        invites = offline_invites.get(account, [])
        inv = next((i for i in invites if i.get("group_id") == gid), None)
        if inv:
            invites.remove(inv)
        if accept and g:
            g["members"].add(account)
    if accept and g:
        db.save_group(g["id"], g["name"], g["owner"], g["members"], g["created"], SERVER_ID)
        owner = g["owner"]
        deliver(owner, {"type": "group_joined", "group_id": gid, "account": account,
                        "nickname": accounts.get(account, {}).get("nickname", account)})
        with lock:
            others = [m for m in g["members"] if m != account]
        for m in others:
            deliver(m, {"type": "notice", "content": "{} 加入了群聊「{}」".format(account, g["name"])})
        # 让被邀请人自己也拿到群列表，否则对方界面看不到这个群
        conn = account_conn.get(account)
        if conn:
            send_json(conn, sync_payload(account))
        send_json(account_conn[account], {"type": "notice", "content": "已加入群聊「{}」".format(g["name"])})


def send_group_msg(account, gid, content):
    with lock:
        g = groups.get(gid)
        if not g or account not in g["members"]:
            send_json(account_conn[account], {"type": "notice", "content": "你不在该群聊中"})
            return
        msg = {"type": "group_msg", "group_id": gid, "group_name": g["name"],
               "from": account, "nickname": accounts.get(account, {}).get("nickname", account),
               "content": content, "time": now()}
        group_history.setdefault(gid, []).append(msg)
        targets = list(g["members"])
        gname = g["name"]
    stamp(msg)
    db.log_message(msg, "group", BOOT_ID, SERVER_ID, group_id=gid, group_name=gname)
    for m in targets:
        deliver(m, msg)


def on_login(conn, account):
    """登录成功，同步所有状态与历史"""
    with lock:
        prof = accounts.get(account, {})
        friend_list = [account_info(f) for f in friends.get(account, set())]
        group_list = [{"id": g["id"], "name": g["name"], "owner": g["owner"],
                       "members": sorted(g["members"])} for g in groups.values() if account in g["members"]]
        pending = list(friend_requests.get(account, []))
        pending_invites = list(offline_invites.get(account, []))
        offline_msgs = list(offline_private.get(account, []))
        offline_private.pop(account, None)
        offline_invites.pop(account, None)
        gh = list(general_history)
        private = {}
        for key, msgs in private_history.items():
            if account in key.split("|"):
                private[key] = list(msgs)
        group_msgs = {}
        for gid in [g["id"] for g in groups.values() if account in g["members"]]:
            group_msgs[gid] = list(group_history.get(gid, []))

    send_json(conn, {"type": "login_ok", "account": account,
                     "nickname": prof.get("nickname", account),
                     "server_name": SERVER_NAME, "server_port": port})
    send_json(conn, {"type": "sync", "friends": friend_list, "groups": group_list})
    send_json(conn, {"type": "hist_general", "messages": gh})
    for key, msgs in private.items():
        send_json(conn, {"type": "hist_private", "key": key, "messages": msgs})
    for gid, msgs in group_msgs.items():
        send_json(conn, {"type": "hist_group", "group_id": gid, "messages": msgs})
    for req in pending:
        send_json(conn, dict(req, type="friend_request"))
    for inv in pending_invites:
        send_json(conn, inv)
    for msg in offline_msgs:
        send_json(conn, msg)


def dispatch(conn, account, msg):
    t = msg.get("type")
    if t == "chat":
        broadcast_general(account, msg.get("content", ""))
    elif t == "friend_add":
        send_friend_request(account, msg.get("query", ""))
    elif t == "friend_reply":
        reply_friend(account, msg.get("from", ""), bool(msg.get("accept")))
    elif t == "private":
        send_private(account, msg.get("to", ""), msg.get("content", ""))
    elif t == "group_create":
        create_group(account, msg.get("name", "新群聊"), msg.get("members", []))
    elif t == "group_reply":
        reply_group(account, msg.get("group_id"), bool(msg.get("accept")))
    elif t == "group_msg":
        send_group_msg(account, msg.get("group_id"), msg.get("content", ""))
    elif t == "query_member":
        q = msg.get("query", "")
        acc = resolve_account(q)
        if acc:
            send_json(conn, {"type": "member_found", "query": q, "account": acc,
                             **account_info(acc)})
        else:
            send_json(conn, {"type": "notice", "content": "在线成员中找不到：{}".format(q)})


def remove_client(conn):
    account = None
    with lock:
        if conn in clients:
            account = clients.pop(conn)
        if conn in addresses:
            del addresses[conn]
        if account and account_conn.get(account) is conn:
            del account_conn[account]
    rc = channels.pop(conn, None)
    if rc:
        rc.close()


def handle_client(conn):
    """客户端会话：从可靠通道读登录帧 + 业务帧"""
    global total_connections
    rc = channels.get(conn)
    if not rc:
        return
    account = None
    try:
        # 第一帧 = 登录：{"type":"login","account":"xxx","password":"xxx","register":bool}
        first = rc.recv_json(timeout=15)
        if not first or not isinstance(first, dict):
            return
        account = (first.get("account") or "").strip() or "匿名"
        password = first.get("password", "")
        want_register = bool(first.get("register"))

        def reject_login(reason):
            send_json(conn, {"type": "login_rejected", "account": account, "reason": reason})
            log_event("AUTH-FAIL", "登录被拒绝: {} ({})".format(account, reason))
            channels.pop(conn, None)
            time.sleep(0.2)
            rc.close()

        # 账号归属校验：注册或密码验证，无论是否在线都生效，杜绝重名冒用
        if want_register:
            ok, reason = db.register_account(account, password, SERVER_ID)
            if not ok:
                reject_login(reason)
                return
        else:
            if not db.account_exists(account):
                reject_login("账号「{}」尚未注册，请选择「注册账号」".format(account))
                return
            if not db.verify_account(account, password):
                reject_login("账号「{}」密码错误".format(account))
                return
        db.touch_login(account)

        # 同名账号在线时拒绝新登录（不再踢掉对方）
        # 只有当旧连接已经死亡（断线重连的竞态窗口）才允许接管。
        duplicate = False
        stale_rc = None
        with lock:
            old_conn = account_conn.get(account)
            if old_conn and old_conn is not conn:
                old_rc = channels.get(old_conn)
                if old_rc and old_rc.is_alive():
                    duplicate = True
                else:
                    if old_conn in clients:
                        del clients[old_conn]
                    if old_conn in addresses:
                        del addresses[old_conn]
                    account_conn.pop(account, None)
                    stale_rc = old_rc
        if duplicate:
            reject_login("账号「{}」已在线，请先在其他设备退出".format(account))
            return
        if stale_rc:
            stale_rc.close()

        with lock:
            if account not in accounts:
                accounts[account] = {"nickname": account}
            accounts[account].update({"ip": addresses.get(conn, ('', ''))[0],
                                      "port": addresses.get(conn, ('', ''))[1],
                                      "last_seen": now()})
            clients[conn] = account
            account_conn[account] = conn
            join_time[account] = now()
            total_connections += 1
            nick = accounts[account].get("nickname", account)
            client_ip, client_port = addresses.get(conn, ('', ''))
        db.upsert_profile(account, nick, client_ip, client_port, SERVER_ID)
        db.log_join(BOOT_ID, account, nick, client_ip, client_port, SERVER_ID, "join")
        print(">>> 用户加入  IP: {} 端口: {} 账号: {}".format(
            addresses.get(conn, ('?', '?'))[0],
            addresses.get(conn, ('?', '?'))[1], account), flush=True)
        log_event("LOGIN", "{} 登录 ({}:{})".format(
            account, addresses.get(conn, ('?', '?'))[0], addresses.get(conn, ('?', '?'))[1]))
        presence_broadcast(account, True, client_ip, client_port, nick)
        on_login(conn, account)
        system_broadcast("{} 加入了聊天实验室".format(account))

        # 后续帧 = 业务消息
        while running and rc.is_alive():
            msg = rc.recv_json(timeout=1)
            if msg is False:      # 连接关闭
                break
            if msg is None:       # 超时，继续等（心跳由通道维护）
                continue
            if not isinstance(msg, dict):
                continue
            if msg.get("type") == "close":
                break
            dispatch(conn, account, msg)
    except Exception as e:
        print(">>> 客户端异常: {}".format(e), flush=True)
    finally:
        if account:
            was_online = False
            with lock:
                was_online = account_conn.get(account) is conn
            if was_online:
                addr = addresses.get(conn, ('', ''))
                remove_client(conn)
                db.log_join(BOOT_ID, account, accounts.get(account, {}).get("nickname", account),
                            addr[0], addr[1], SERVER_ID, "leave")
                system_broadcast("{} 离开了聊天实验室".format(account))
                presence_broadcast(account, False, addr[0], addr[1],
                                   accounts.get(account, {}).get("nickname", account))


def on_channel_dead(rc):
    """心跳超时：找到对应 conn 走正常下线流程"""
    conn = None
    with lock:
        for c, r in list(channels.items()):
            if r is rc:
                conn = c
                break
    if conn is None:
        return
    account = clients.get(conn)
    with lock:
        still_current = account and account_conn.get(account) is conn
    if not still_current:
        channels.pop(conn, None)
        return
    addr = addresses.get(conn, ('', ''))
    remove_client(conn)
    if account:
        db.log_join(BOOT_ID, account, accounts.get(account, {}).get("nickname", account),
                    addr[0], addr[1], SERVER_ID, "timeout")
        system_broadcast("{} 因心跳超时掉线".format(account))
        presence_broadcast(account, False, addr[0], addr[1],
                           accounts.get(account, {}).get("nickname", account))
        log_event("DISCONNECT", "{} 心跳超时".format(account))


# ============ 多服务器 gossip 互联 ============
def gossip_relay(obj, exclude=None):
    """把消息转发给其他服务器（exclude 为来源 peer key，防止立即回传）"""
    stamp(obj)          # 保证有全局 ID
    # 本机是源头之一：登记 mid，防止消息绕环回来时再次广播
    with lock:
        seen_msg_ids.add(obj["_mid"])
        if len(seen_msg_ids) > MAX_SEEN_IDS:
            for x in list(seen_msg_ids)[:1000]:
                seen_msg_ids.discard(x)
    with peer_lock:
        peers = [(k, v) for k, v in peer_channels.items() if k != exclude]
    if not peers:
        return
    for key, (rc, sid) in peers:
        if rc.is_alive():
            rc.send(obj)
    log_event("GOSSIP", "转发 {} 至 {} 台服务器".format(obj.get("type", "?"), len(peers)))


def presence_broadcast(account, online, ip="", port_=0, nickname=""):
    """向其他服务器广播某账号上线/下线，实现跨服在线成员同步。"""
    obj = {"type": "member_online" if online else "member_offline",
           "account": account, "nickname": nickname or account,
           "ip": ip, "port": port_, "server": SERVER_NAME, "sid": SERVER_ID,
           "ts": time.time()}
    gossip_relay(obj)


def prune_remote_members():
    """清理超时未刷新的远程成员（对端服务器崩溃/断链时兜底）。"""
    now_t = time.time()
    with lock:
        stale = [a for a, m in remote_members.items() if now_t - m.get("ts", 0) > PRESENCE_TTL]
        for a in stale:
            remote_members.pop(a, None)
    return len(stale)


peer_socket = None
peer_port = port + 1


def create_peer_socket():
    global peer_socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", peer_port))
    s.listen(20)
    return s


def unregister_peer(rc, key=None, reason=""):
    """移除失效的 peer 链路；同名重启时旧链路也走这里清理。"""
    removed = []
    with peer_lock:
        for k, (old_rc, old_sid) in list(peer_channels.items()):
            if old_rc is rc or (key is not None and k == key):
                peer_channels.pop(k, None)
                removed.append((k, old_sid))
        for _, old_sid in removed:
            # 只有该 sid 已无任何链路时才删名字，避免误删仍在用的节点
            if not any(s == old_sid for _, (_, s) in peer_channels.items()):
                peer_names.pop(old_sid, None)
    for k, old_sid in removed:
        log_event("GOSSIP", "服务器链路断开{}: {} ({})".format(
            " " + reason if reason else "", old_sid[:6], k))


def register_peer(rc, sid, key, name=None):
    """注册 peer。按『可读名 + server_id』去重：

    重启服务端会换新的 server_id，但服务器名不变（服务器A / 服务器B）。
    若仍只按 sid 去重，A 每重启 B 一次就多一个节点。因此同名视为同一台
    服务器，直接替换旧链路并清理旧 sid，保证拓扑节点数恒定。
    """
    pname = name or sid[:6]
    with peer_lock:
        for k, (old_rc, old_sid) in list(peer_channels.items()):
            if old_rc is rc:
                continue
            same_sid = old_sid == sid
            same_name = bool(name) and peer_names.get(old_sid) == pname
            if same_sid or same_name:
                old_rc.close()
                peer_channels.pop(k, None)
                if not any(s == old_sid for _, (_, s) in peer_channels.items()):
                    peer_names.pop(old_sid, None)
        peer_channels[key] = (rc, sid)
        peer_names[sid] = pname
    log_event("GOSSIP", "服务器互联建立: {} ({})".format(pname, key))
    # 新链路建立时把本机在线成员全量同步过去（覆盖“先上线后开服务器”的场景）
    with lock:
        online_accounts = list(account_conn.keys())
    for acc in online_accounts:
        addr = addresses.get(account_conn.get(acc), ('', ''))
        presence_broadcast(acc, True, addr[0], addr[1],
                           accounts.get(acc, {}).get("nickname", acc))


def gossip_connect(peer):
    """主动连接另一台服务器的 peer 端口；失败持续重试"""
    def worker():
        parts = peer.split(":")
        if len(parts) != 2:
            return
        h, p = parts[0], int(parts[1])
        while running:
            try:
                raw = socket.create_connection((h, p), timeout=3)
                if TLS_ENABLED:
                    ctx = ssl._create_unverified_context()
                    raw = ctx.wrap_socket(raw, server_hostname=h)
                rc = ReliableChannel(raw, (h, p), role="peer")
                # 握手：交换 server_id 与共享口令摘要，防止任意服务器接入
                rc.send({"type": "peer_hello", "sid": SERVER_ID, "name": SERVER_NAME,
                         "auth": peer_auth()})
                ack = rc.recv_json(timeout=6)
                if (not isinstance(ack, dict) or ack.get("type") != "peer_ack"
                        or not hmac.compare_digest(str(ack.get("auth", "")), peer_auth())):
                    log_event("AUTH-FAIL", "服务器 {} 互联口令校验失败".format(peer))
                    rc.close()
                    raise RuntimeError("peer auth failed")
                register_peer(rc, ack.get("sid") or sid_of(peer), "out:" + peer,
                              ack.get("name"))
                print(">>> 已连接服务器 {} - {} (口令校验通过)".format(
                    peer, ack.get("name") or "?"), flush=True)
                while running and rc.is_alive():
                    time.sleep(1)
                unregister_peer(rc, "out:" + peer, "出站断开")
                rc.close()
            except Exception:
                pass
            if running:
                time.sleep(3)
    Thread(target=worker, daemon=True).start()


def sid_of(peer):
    return "peer-" + peer.replace(":", "-")


def accept_peers():
    """接受其他服务器主动连过来的 peer 连接（独立端口）"""
    global peer_socket
    peer_socket = create_peer_socket()
    print(">>> 服务器互联端口 : {}".format(peer_port), flush=True)
    while running:
        try:
            raw, addr = peer_socket.accept()
            rc = ReliableChannel(raw, addr, role="peer")
            # 第一帧应是 peer_hello
            first = rc.recv_json(timeout=6)
            if (not isinstance(first, dict) or first.get("type") != "peer_hello"
                    or not hmac.compare_digest(str(first.get("auth", "")), peer_auth())):
                log_event("AUTH-FAIL", "{}:{} 互联口令校验失败，已拒绝".format(*addr))
                rc.close()
                continue
            sid = first.get("sid") or sid_of("{}:{}".format(*addr))
            rc.send({"type": "peer_ack", "sid": SERVER_ID, "name": SERVER_NAME,
                     "auth": peer_auth()})
            register_peer(rc, sid, "in:" + "{}:{}".format(*addr), first.get("name"))
        except socket.error:
            break
        except Exception:
            pass


def handle_peer_messages():
    """后台线程：处理所有 peer 通道上的消息；失效链路立即清理。"""
    def loop():
        while running:
            with peer_lock:
                items = list(peer_channels.items())
            for key, (rc, sid) in items:
                # 心跳超时 / socket 已关闭 → 立即从拓扑和转发表移除，避免幽灵节点
                if not rc.is_alive():
                    unregister_peer(rc, key, "掉线")
                    continue
                while True:
                    msg = rc.recv_json(0.02)
                    if msg is False:
                        unregister_peer(rc, key, "连接关闭")
                        break
                    if not msg:
                        if not rc.is_alive():
                            unregister_peer(rc, key, "心跳超时")
                        break
                    if msg.get("type") in ("peer_hello", "peer_ack"):
                        continue
                    handle_gossip(msg, key)
            time.sleep(0.02)
    Thread(target=loop, daemon=True).start()


def _gossip_deliver_local(msg, source_peer):
    """把 gossip 消息尝试投递给本机在线账号；本机没有则继续扩散到其他服务器。"""
    t = msg.get("type")
    target = (msg.get("peer") or msg.get("to") or msg.get("from")
              or msg.get("account") or (msg.get("group_id") and "GROUP"))
    delivered = False
    if target and target != "GROUP":
        with lock:
            conn = account_conn.get(target)
        if conn:
            send_json(conn, msg)
            delivered = True
    elif t == "group_msg":
        with lock:
            g = groups.get(msg.get("group_id"))
            targets = list(g["members"]) if g else []
        for m in targets:
            with lock:
                c = account_conn.get(m)
            if c:
                send_json(c, msg)
                delivered = True
    if not delivered:
        gossip_relay(msg, exclude=source_peer)


def handle_gossip(msg, source_peer):
    """处理来自其他服务器的消息：来源防环 + 全局 ID 去重 → 本地处理 → 继续扩散"""
    mid = msg.get("_mid")
    origin = msg.get("_origin")
    # 防环1：源头就是本机，说明消息绕回来了，直接丢弃
    if origin == SERVER_ID:
        return
    if mid:
        with lock:
            if mid in seen_msg_ids:
                return
            seen_msg_ids.add(mid)
            if len(seen_msg_ids) > MAX_SEEN_IDS:
                for x in list(seen_msg_ids)[:1000]:
                    seen_msg_ids.discard(x)
    t = msg.get("type")
    log_event("GOSSIP", "收到 {} 来自 {}".format(t, source_peer))
    if t in ("member_online", "member_offline"):
        acc = msg.get("account", "")
        sid = msg.get("sid", "")
        # 本机有同名在线用户时以本机为准，忽略远程 presence，避免互相覆盖
        with lock:
            local_online = acc in account_conn
            if t == "member_online":
                if not local_online:
                    remote_members[acc] = {"name": acc, "nickname": msg.get("nickname", acc),
                                           "ip": msg.get("ip", ""), "port": msg.get("port", 0),
                                           "joined": msg.get("joined", ""),
                                           "server": msg.get("server", ""), "sid": sid,
                                           "ts": time.time()}
            else:
                # 只删除来自同一服务器的记录，避免误删别处的同名账号
                if remote_members.get(acc, {}).get("sid") == sid:
                    remote_members.pop(acc, None)
        gossip_relay(msg, exclude=source_peer)   # 继续扩散到更多服务器
        return
    if t == "chat":
        broadcast_general(msg.get("from", "?"), msg.get("content", ""),
                          mid=mid, from_peer=source_peer,
                          origin_name=msg.get("_origin_name") or (origin or "")[:6])
        gossip_relay(msg, exclude=source_peer)
    elif t == "system":
        system_broadcast(msg.get("content", ""), mid=mid, from_peer=source_peer)
        gossip_relay(msg, exclude=source_peer)
    elif t == "friend_request":
        # 跨服加好友：把请求落到本机待办列表，接收方同意时 reply_friend 才能找到
        to_acc = msg.get("to") or msg.get("account")
        from_acc = msg.get("from")
        with lock:
            if to_acc in account_conn and from_acc:
                reqs = friend_requests.setdefault(to_acc, [])
                if not any(r["from"] == from_acc for r in reqs):
                    reqs.append({"from": from_acc,
                                 "nickname": msg.get("nickname", from_acc),
                                 "time": msg.get("time", now())})
        # 再走通用投递，把弹窗送到接收方客户端（已投递就不再扩散）
        _gossip_deliver_local(msg, source_peer)
    elif t == "friend_added":
        # 跨服确认：发起方服务端也要落地好友关系，否则之后无法私聊
        to_acc = msg.get("to")
        other = msg.get("account")
        if to_acc and other:
            establish_friendship(to_acc, other)
            conn = account_conn.get(to_acc)
            if conn:
                send_json(conn, {"type": "friend_added", "account": other,
                                 "nickname": msg.get("nickname", other),
                                 "online": True,
                                 "ip": msg.get("ip", ""), "port": msg.get("port", 0)})
                send_json(conn, sync_payload(to_acc))
        _gossip_deliver_local(msg, source_peer)
    elif t in ("private", "group_invite", "group_msg", "group_joined",
               "notice", "member_found"):
        # 跨服务器来的消息也落库，便于本台监控台看到完整历史
        if t == "private":
            db.log_message(msg, "private", BOOT_ID, SERVER_ID, receiver=msg.get("peer", ""))
        elif t == "group_msg":
            db.log_message(msg, "group", BOOT_ID, SERVER_ID,
                           group_id=msg.get("group_id", ""), group_name=msg.get("group_name", ""))
        # 尝试本地投递；本地没有则继续扩散
        _gossip_deliver_local(msg, source_peer)


def accept_incoming_connections():
    while running:
        try:
            conn, addr = sock.accept()
            print(">>> 客户端接入  IP: {}  端口: {}".format(addr[0], addr[1]), flush=True)
            if TLS_ENABLED:
                try:
                    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                    ctx.load_cert_chain(certfile="certs/server.crt", keyfile="certs/server.key")
                    conn = ctx.wrap_socket(conn, server_side=True)
                except Exception as e:
                    print(">>> TLS 握手失败: {}".format(e), flush=True)
                    conn.close()
                    continue
            with lock:
                addresses[conn] = addr   # TLS 包装后用新 conn 登记
            rc = ReliableChannel(conn, addr, role="server")
            rc.set_on_dead(on_channel_dead)
            with lock:
                channels[conn] = rc
            log_event("HANDSHAKE", "{}:{} 建立可靠连接".format(addr[0], addr[1]))
            send_json(conn, {"type": "hello", "server_name": SERVER_NAME, "server_port": port})
            Thread(target=handle_client, args=(conn,), daemon=True).start()
        except socket.error:
            break
        except Exception as e:
            log_event("CRC-ERR", "接入异常: {}".format(e))


# ============ Web 监控 ============
def network_totals():
    with lock:
        rcs = list(channels.values())
    totals = {"sent_frames": 0, "recv_frames": 0, "sent_bytes": 0, "recv_bytes": 0,
              "retransmits": 0, "duplicates": 0, "crc_errors": 0, "ack_frames": 0,
              "ping_frames": 0, "lost_sim": 0, "corrupt_sim": 0, "dup_sim": 0,
              "rtt_samples": []}
    for rc in rcs:
        s = rc.stats_snapshot()
        for k in ("sent_frames", "recv_frames", "sent_bytes", "recv_bytes",
                  "retransmits", "duplicates", "crc_errors", "ack_frames",
                  "ping_frames", "lost_sim", "corrupt_sim", "dup_sim"):
            totals[k] += s.get(k, 0)
    # RTT 采样聚合（从各连接抽样）
    for rc in rcs[:8]:
        snap = rc.stats.snapshot()
        with rc.stats.lock:
            if rc.stats.rtt_samples:
                totals["rtt_samples"].extend(rc.stats.rtt_samples[-10:])
    rtts = totals["rtt_samples"]
    totals["avg_rtt"] = round(sum(rtts) / len(rtts), 1) if rtts else 0
    totals["max_rtt"] = round(max(rtts), 1) if rtts else 0
    totals["rtt_series"] = [round(x, 1) for x in rtts[-40:]]
    totals.pop("rtt_samples", None)
    return totals


def get_snapshot():
    prune_remote_members()
    with lock:
        members = []
        for acc, conn in account_conn.items():
            addr = addresses.get(conn, ('', ''))
            rc = channels.get(conn)
            rtt = rc.stats_snapshot()["avg_rtt"] if rc else 0
            members.append({"name": acc, "ip": addr[0], "port": addr[1],
                            "joined": join_time.get(acc, ""), "online": True,
                            "server": SERVER_ID, "server_name": SERVER_NAME,
                            "rtt": rtt, "remote": False})
        # 合并其他服务器的在线成员（同名以本机为准）
        for acc, m in remote_members.items():
            if acc in account_conn:
                continue
            srv_name = m.get("server") or peer_names.get(m.get("sid", ""), "远程服务器")
            members.append({"name": acc, "ip": m.get("ip", ""), "port": m.get("port", 0),
                            "joined": m.get("joined", ""), "online": True,
                            "server": m.get("sid", ""), "server_name": srv_name,
                            "rtt": 0, "remote": True})
        members.sort(key=lambda m: (m.get("joined") or ""))
        online = len(members)
        total = total_connections
        msgs = [{"time": m.get("time", ""), "sender": m.get("from", "系统"),
                 "content": m.get("content", "")} for m in general_history]
        stats = {
            "friends": sum(len(v) for v in friends.values()) // 2,
            "groups": len(groups),
            "private": sum(len(v) for v in private_history.values()),
        }
        events = list(net_events)
    # 拓扑：服务端居中，客户端环绕；peer 服务器单独排布
    import math
    nodes = [{"kind": "server", "name": SERVER_NAME, "x": 215, "y": 150}]
    links = []
    n = max(len(members), 1)
    for i, m in enumerate(members):
        if n == 1:
            ang = 0.0                       # 单人放右侧，别压在服务器节点名字上
        elif n == 2:
            ang = math.pi * i               # 双人左右对称，横向铺开更饱满
        else:
            ang = 2 * math.pi * i / n - math.pi / 2
        x = 215 + 150 * math.cos(ang)
        y = 150 + 110 * math.sin(ang)
        nodes.append({"kind": "client", "name": m["name"], "online": True,
                      "remote": m.get("remote", False), "x": x, "y": y})
        links.append({"a": {"x": 215, "y": 150}, "b": {"x": x, "y": y}, "kind": "client"})
    with peer_lock:
        peer_items = list(peer_channels.items())
    # 防御性去重：正常情况下 register_peer 已保证一台服务器只留一条链路；
    # 这里再按可读名/sid 过一遍，避免历史残留画出多个同名节点。
    uniq_peers = []
    seen_names, seen_sids = set(), set()
    for key, (rc, sid) in peer_items:
        pname = peer_names.get(sid, sid[:6])
        if pname in seen_names or sid in seen_sids:
            continue
        seen_names.add(pname)
        seen_sids.add(sid)
        uniq_peers.append((key, rc, sid, pname))
    npeer = len(uniq_peers)
    for i, (key, rc, sid, pname) in enumerate(uniq_peers):
        # 右侧纵向排布，始终落在 430×300 画布内（原来 x=400+i*60 会溢出）
        x = 355
        y = 150 if npeer == 1 else 70 + i * min(140, 180.0 / max(npeer - 1, 1))
        nodes.append({"kind": "server", "name": pname, "x": x, "y": y})
        links.append({"a": {"x": 215, "y": 150}, "b": {"x": x, "y": y}, "kind": "peer"})
    servers = [{"id": SERVER_ID, "name": SERVER_NAME,
                "peers": [{"id": sid, "name": pname} for _, _, sid, pname in uniq_peers]}]
    for _, _, sid, pname in uniq_peers:
        servers.append({"id": sid, "name": pname, "peers": []})
    return {
        "online": online, "total_connections": total, "message_count": len(msgs),
        "members": members, "messages": msgs, "stats": stats, "events": events,
        "net": network_totals(), "sim": netcore.configure(),
        "topo_nodes": nodes, "topo_links": links,
        "servers": servers, "server_time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "db": {"overview": db.overview(), "activity": db.activity(7),
               "file": os.path.basename(DB_PATH), "boot_id": BOOT_ID},
    }


class MonitorHandler(BaseHTTPRequestHandler):
    """带登录鉴权的监控台 HTTP 接口"""

    def _token_from_cookie(self):
        try:
            cookie = SimpleCookie()
            cookie.load(self.headers.get("Cookie", ""))
            if SESSION_COOKIE in cookie:
                return cookie[SESSION_COOKIE].value
            # 兼容旧 cookie 名（升级过渡）
            return cookie["vivid_session"].value if "vivid_session" in cookie else ""
        except Exception:
            return ""

    def _current_user(self):
        token = self._token_from_cookie()
        if not token:
            return None
        if SESSIONS.get(token, 0) < time.time():
            SESSIONS.pop(token, None)
            return None
        return ADMIN_USER

    def _send(self, code, payload, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, code, obj, extra=None):
        self._send(code, json.dumps(obj, ensure_ascii=False), extra=extra)

    def _require(self):
        user = self._current_user()
        if user:
            return True
        self._json(401, {"error": "unauthorized"})
        return False

    @staticmethod
    def _num(qs, key, default=0):
        try:
            return int(qs.get(key, default))
        except (TypeError, ValueError):
            return default

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        if path == "/api/session":
            user = self._current_user()
            self._json(200, {"login": bool(user), "user": user or ""})
        elif path in ("/api/data", "/api/history", "/api/joins", "/api/events",
                      "/api/boots", "/api/sim", "/api/ai/status", "/api/ai/diagnose"):
            if not self._require():
                return
            if path == "/api/sim":
                self._json(200, netcore.configure())
            elif path == "/api/ai/status":
                self._json(200, ai_assistant.status())
            elif path == "/api/ai/diagnose":
                self._json(200, {"items": ai_assistant.diagnose(get_snapshot())})
            elif path == "/api/data":
                self._json(200, get_snapshot())
            elif path == "/api/history":
                self._json(200, {"rows": db.history(
                    limit=min(self._num(qs, "limit", 200), 1000),
                    offset=self._num(qs, "offset", 0), kind=qs.get("kind", ""),
                    keyword=qs.get("q", ""), hours=self._num(qs, "hours", 0))})
            elif path == "/api/joins":
                self._json(200, {"rows": db.join_history(
                    limit=min(self._num(qs, "limit", 200), 1000),
                    offset=self._num(qs, "offset", 0), keyword=qs.get("q", ""),
                    event=qs.get("event", ""))})
            elif path == "/api/events":
                self._json(200, {"rows": db.event_history(min(self._num(qs, "limit", 200), 1000))})
            else:
                self._json(200, {"rows": db.boots(min(self._num(qs, "limit", 20), 100))})
        elif path in ("/", "/index.html", "/login"):
            self._send(200, DASHBOARD_HTML, "text/html; charset=utf-8")
        else:
            self._send(404, "Not Found", "text/plain; charset=utf-8")

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            body = {}
        if path == "/api/login":
            user = str(body.get("user", "")).strip()
            password = str(body.get("password", ""))
            if (hmac.compare_digest(user, ADMIN_USER)
                    and hmac.compare_digest(password, ADMIN_PASS)):
                token = secrets.token_urlsafe(32)
                SESSIONS[token] = time.time() + SESSION_TTL
                cookie = "{}={}; Path=/; HttpOnly; SameSite=Lax; Max-Age={}".format(
                    SESSION_COOKIE, token, SESSION_TTL)
                self._json(200, {"ok": True, "user": user}, extra={"Set-Cookie": cookie})
                log_event("AUTH", "监控台登录成功: {}".format(user))
            else:
                self._json(401, {"error": "账号或密码错误"})
                log_event("AUTH-FAIL", "监控台登录失败: {}".format(user or "空账号"))
        elif path == "/api/logout":
            SESSIONS.pop(self._token_from_cookie(), None)
            self._json(200, {"ok": True},
                       extra={"Set-Cookie": "{}=; Path=/; Max-Age=0".format(SESSION_COOKIE)})
        elif path == "/api/sim":
            if not self._require():
                return
            cfg = netcore.configure(body.get("loss"), body.get("delay"),
                                    body.get("corrupt"), body.get("dup"))
            log_event("SIM", "故障注入: 丢包 {:.0f}% / 延迟 {}ms / CRC损坏 {:.0f}% / 重复帧 {:.0f}%".format(
                cfg["loss"] * 100, int(cfg["delay"] * 1000),
                cfg["corrupt"] * 100, cfg["dup"] * 100))
            self._json(200, {"ok": True, **cfg})
        elif path == "/api/ai/ask":
            if not self._require():
                return
            question = str(body.get("question", ""))[:500]
            result = ai_assistant.ask(question, get_snapshot(), db)
            log_event("AI-ASK", "智能分析提问: {} ({})".format(question[:60], result["source"]))
            self._json(200, result)
        else:
            self._send(404, "Not Found", "text/plain; charset=utf-8")

    def log_message(self, fmt, *args):
        pass


httpd = None


def start_web_server():
    global httpd
    try:
        httpd = ThreadingHTTPServer(("0.0.0.0", web_port), MonitorHandler)
        print(">>> Web 监控台已启动 : http://localhost:{}".format(web_port), flush=True)
        httpd.serve_forever()
    except Exception as e:
        print(">>> Web 监控启动失败: {}".format(e), flush=True)


def shutdown_server():
    global running
    running = False
    with lock:
        targets = list(account_conn.values())
    for conn in targets:
        try:
            send_json(conn, {"type": "system", "content": "服务器正在关闭..."})
        except:
            pass
    with lock:
        clients.clear(); addresses.clear(); account_conn.clear(); join_time.clear()
    try:
        sock.shutdown(socket.SHUT_RDWR); sock.close()
    except:
        pass
    if httpd:
        try:
            httpd.shutdown(); httpd.server_close()
        except:
            pass
    db.close()


if __name__ == '__main__':
    try:
        sock.listen(20)
        print("Server listening on port {}  [ID={}]".format(port, SERVER_ID), flush=True)
        print("Reliable frames: CRC32 + SEQ + ACK + RETX + heartbeat", flush=True)
        print("Database: {}  (history persisted)".format(DB_PATH), flush=True)
        print("Account: register once, password required, duplicate names rejected", flush=True)
        if _LEGACY_MIGRATED:
            print("Legacy accounts migrated: {}  (default password = account name)".format(
                _LEGACY_MIGRATED), flush=True)
        print("Web admin: {} / {}  (VIVID_ADMIN_USER / VIVID_ADMIN_PASS)".format(
            ADMIN_USER, ADMIN_PASS), flush=True)
        print("Peer secret: {}  (VIVID_PEER_SECRET)".format(PEER_SECRET), flush=True)
        if TLS_ENABLED:
            print("TLS: ENABLED", flush=True)
        if PEERS:
            print("Peers: {}".format(", ".join(PEERS)), flush=True)
        print("Press Ctrl+C to shutdown the server", flush=True)
        Thread(target=start_web_server, daemon=True).start()
        # 服务器互联：总是接受入站 peer，总是处理 peer 消息
        Thread(target=accept_peers, daemon=True).start()
        handle_peer_messages()
        for p in PEERS:
            gossip_connect(p)
        accept_thread = Thread(target=accept_incoming_connections, daemon=True)
        accept_thread.start()
        accept_thread.join()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        shutdown_server()
        sys.exit(0)
    except Exception as e:
        print(f"\nError: {e}")
        shutdown_server()
        sys.exit(1)
