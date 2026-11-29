# -*- coding: utf-8 -*-
"""
netcore.py —— VIVID 聊天室网络核心层（课程设计用）

把所有"网络复杂度"集中在这一层，服务端的业务代码几乎不用改：

1. 自定义帧协议：magic(2) | version(1) | type(1) | seq(4) | length(4) | crc32(4) | payload
   - 固定 16 字节帧头，解决 TCP 粘包/拆包（按 length 精确取载荷）
   - CRC32 校验，检测传输错误（损坏帧丢弃 + 计入统计）
2. 可靠传输：序列号 + ACK + 超时重传 + 接收端去重
   - 发送端为每个 DATA 帧起超时定时器，未收到 ACK 则重传
   - 接收端记录已收序号，重复帧直接回 ACK 不重复投递
3. 心跳：应用层的 ping/pong，服务端超时判定掉线
4. 统计：收发帧数、字节数、重传、去重、CRC 错误、RTT、丢包模拟

设计原则：对上层提供类似 socket 的接口（send / recv_json / close），
上层只需把原来 conn.sendall(json+"\\n") 换成 rc.send(obj)，
把 conn.recv() 循环换成 rc.recv_json() 循环。
"""

import socket
import struct
import zlib
import json
import time
import threading
import os

# ============ 帧协议常量 ============
MAGIC = b"VD"              # 2 字节魔数 "VD" = Vivid
VERSION = 1
HEADER_SIZE = 16
HEADER_FMT = "!2sBBIII"    # magic(2) version(1) type(1) seq(4) length(4) crc(4)

TYPE_DATA = 1              # 应用数据（JSON）
TYPE_ACK = 2               # 确认帧
TYPE_PING = 3              # 心跳请求
TYPE_PONG = 4              # 心跳响应

RECV_TIMEOUT = 0.25        # recv_json 内部轮询间隔（秒）
RESEND_TIMEOUT = 0.4       # 未收到 ACK 的重传超时（秒）
MAX_RETRIES = 8            # 单帧最大重传次数
PING_INTERVAL = 5.0        # 心跳发送间隔（秒）
DEAD_TIMEOUT = 18.0        # 多久没收到对端任何帧判定掉线（秒）

# 可配置的故障注入（演示用）：0 表示关闭
#   启动时：set VIVID_LOSS=0.3 / VIVID_DELAY=0.2 / VIVID_CORRUPT=0.3 / VIVID_DUP=0.3
#   运行中：监控台「故障注入」面板，或调用 netcore.configure(...)
def _env_float(name, default, low, high):
    try:
        return max(low, min(high, float(os.environ.get(name, str(default)))))
    except (TypeError, ValueError):
        return default


SIM_LOSS = _env_float("VIVID_LOSS", 0.0, 0.0, 1.0)       # 首次发送随机丢弃该比例的数据帧
SIM_DELAY = _env_float("VIVID_DELAY", 0.0, 0.0, 2.0)     # 每帧人为延迟（秒）
SIM_CORRUPT = _env_float("VIVID_CORRUPT", 0.0, 0.0, 1.0)  # 首次发送按概率改坏 CRC 字段
SIM_DUP = _env_float("VIVID_DUP", 0.0, 0.0, 1.0)         # 接收端按概率注入一份重复副本


def _config_float(name, value, low, high):
    try:
        return max(low, min(high, float(value)))
    except (TypeError, ValueError):
        return None


def configure(loss=None, delay=None, corrupt=None, dup=None):
    """运行时调整故障注入参数，返回当前生效值。丢包/损坏只作用于之后的首次发送。"""
    global SIM_LOSS, SIM_DELAY, SIM_CORRUPT, SIM_DUP
    for name, value, lo, hi in (("loss", loss, 0.0, 1.0),
                                ("delay", delay, 0.0, 2.0),
                                ("corrupt", corrupt, 0.0, 1.0),
                                ("dup", dup, 0.0, 1.0)):
        parsed = _config_float(name, value, lo, hi) if value is not None else None
        if parsed is not None:
            globals()["SIM_" + name.upper()] = parsed
    return {"loss": SIM_LOSS, "delay": SIM_DELAY,
            "corrupt": SIM_CORRUPT, "dup": SIM_DUP}


def _match_magic(ver):
    return ver == VERSION


class Stats:
    """连接级统计（线程安全）"""
    def __init__(self):
        self.lock = threading.RLock()
        self.sent_frames = 0
        self.recv_frames = 0
        self.sent_bytes = 0
        self.recv_bytes = 0
        self.retransmits = 0
        self.duplicates = 0
        self.crc_errors = 0
        self.ack_frames = 0
        self.ping_frames = 0
        self.lost_sim = 0
        self.corrupt_sim = 0
        self.dup_sim = 0
        self.rtt_samples = []   # 最近 40 个 RTT（毫秒）
        self.created = time.time()

    def snapshot(self):
        with self.lock:
            rtts = list(self.rtt_samples)
            return {
                "sent_frames": self.sent_frames,
                "recv_frames": self.recv_frames,
                "sent_bytes": self.sent_bytes,
                "recv_bytes": self.recv_bytes,
                "retransmits": self.retransmits,
                "duplicates": self.duplicates,
                "crc_errors": self.crc_errors,
                "ack_frames": self.ack_frames,
                "ping_frames": self.ping_frames,
                "lost_sim": self.lost_sim,
                "corrupt_sim": self.corrupt_sim,
                "dup_sim": self.dup_sim,
                "avg_rtt": round(sum(rtts) / len(rtts), 1) if rtts else 0,
                "max_rtt": round(max(rtts), 1) if rtts else 0,
                "uptime": int(time.time() - self.created),
            }


class ReliableChannel:
    """
    可靠通道：包装一个 socket，提供面向消息的可靠收发。

    用法：
        rc = ReliableChannel(conn, peer_addr)
        rc.send({"type": "chat", "content": "hi"})     # 可靠发送对象
        obj = rc.recv_json(timeout=5)                    # 接收一条消息（已去重）
        rc.close()
    """

    def __init__(self, sock, addr=None, role="server", enable_heartbeat=True):
        self.sock = sock
        self.addr = addr or ("?", 0)
        self.role = role
        self.stats = Stats()
        self._seq = 0
        self._lock = threading.RLock()
        self._send_lock = threading.RLock()   # 保护 sendall，避免多线程帧交错
        self._pending = {}          # seq -> {data, time, retries}
        self._seen = set()          # 已接收序号（去重）
        self._seen_order = []       # 序号顺序，控制去重集合大小
        self._corrupt_seen = set()  # 已被注入 CRC 损坏的序号，避免重传帧再次被损坏
        self._recv_queue = []       # 已解包待上层取用的对象
        self._queue_cond = threading.Condition(self._lock)
        self._last_recv = time.time()
        self._running = True
        self._closed = False
        self._dead = False
        self._send_times = {}       # seq -> 首次发送时间（算 RTT）
        self._thread = None
        self._ping_thread = None
        self._on_dead = None        # 掉线回调
        self.enable_heartbeat = enable_heartbeat
        self._thread = threading.Thread(target=self._worker, daemon=True,
                                        name="rcv-{}".format(self.addr[0]))
        self._thread.start()
        if enable_heartbeat:
            self._ping_thread = threading.Thread(target=self._pinger, daemon=True,
                                                 name="png-{}".format(self.addr[0]))
            self._ping_thread.start()

    # ---------- 底层帧收发 ----------
    def _pack(self, typ, seq, payload=b""):
        crc = zlib.crc32(payload) & 0xffffffff
        return struct.pack(HEADER_FMT, MAGIC, VERSION, typ, seq, len(payload), crc) + payload

    def _raw_send(self, data):
        try:
            if SIM_DELAY > 0:
                time.sleep(SIM_DELAY)
            with self._send_lock:
                self.sock.sendall(data)
            with self.stats.lock:
                self.stats.sent_frames += 1
                self.stats.sent_bytes += len(data)
            return True
        except OSError:
            return False

    def _send_frame(self, typ, seq, payload=b""):
        return self._raw_send(self._pack(typ, seq, payload))

    def send(self, obj):
        """可靠发送一个 JSON 对象（带序列号 + ACK + 重传）

        丢包模拟只作用于"首次发送"：命中时该帧不上线，
        但已登记到 pending，超时后由 _check_resend 重传补上——
        这样演示时能清楚看到"丢了 → 重传 → 送达"的完整过程。
        """
        payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        with self._lock:
            seq = self._seq
            self._seq = (self._seq + 1) & 0xffffffff
            self._pending[seq] = {"payload": payload, "time": time.time(), "retries": 0}
            self._send_times[seq] = time.time()
        if SIM_LOSS > 0 and typ_loss():
            with self.stats.lock:
                self.stats.lost_sim += 1
            return True     # 不真正发出，等待超时重传
        return self._send_frame(TYPE_DATA, seq, payload)

    def _send_ack(self, seq):
        self._send_frame(TYPE_ACK, seq)

    def _send_ping(self):
        self._send_frame(TYPE_PING, 0)
        with self.stats.lock:
            self.stats.ping_frames += 1

    def _recv_exact(self, n):
        """精确读取 n 字节（处理 TCP 拆包）"""
        buf = b""
        while len(buf) < n and self._running:
            try:
                chunk = self.sock.recv(n - len(buf))
            except (OSError, ConnectionError):
                return None
            if not chunk:
                return None
            buf += chunk
        return buf if len(buf) == n else None

    # ---------- 后台工作线程 ----------
    def _worker(self):
        """接收帧 + 处理 ACK + 重传（单线程内完成，避免多线程竞争）"""
        buf = b""
        self.sock.settimeout(0.5)
        while self._running:
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                self._check_timeout()
                self._check_resend()
                continue
            except (OSError, ConnectionError):
                break
            if not chunk:
                break
            buf += chunk
            with self.stats.lock:
                self.stats.recv_bytes += len(chunk)
            # 按帧头逐帧解析（解决粘包）
            while len(buf) >= HEADER_SIZE:
                magic, ver, typ, seq, length, crc = struct.unpack(
                    HEADER_FMT, buf[:HEADER_SIZE])
                if magic != MAGIC or not _match_magic(ver) or length > 8 * 1024 * 1024:
                    buf = b""       # 非法帧，重新同步
                    with self.stats.lock:
                        self.stats.crc_errors += 1
                    break
                if len(buf) < HEADER_SIZE + length:
                    break          # 半包，等下一次 recv
                payload = buf[HEADER_SIZE:HEADER_SIZE + length]
                buf = buf[HEADER_SIZE + length:]
                with self.stats.lock:
                    self.stats.recv_frames += 1
                self._on_frame(typ, seq, payload, crc)
        self._running = False
        self._dead = True
        with self._queue_cond:
            self._queue_cond.notify_all()

    def _on_frame(self, typ, seq, payload, crc, dup_injected=False):
        self._last_recv = time.time()
        if typ == TYPE_DATA:
            # CRC 校验；故障注入在接收端把校验值改坏，模拟"线上比特翻转"，
            # 这样 crc_errors 会在本端统计里真实上升，发送端等不到 ACK 自然重传
            bad_crc = crc
            if (SIM_CORRUPT > 0 and not dup_injected and seq not in self._corrupt_seen
                    and _roll(SIM_CORRUPT)):
                self._corrupt_seen.add(seq)
                if len(self._corrupt_seen) > 2000:
                    self._corrupt_seen.clear()
                with self.stats.lock:
                    self.stats.corrupt_sim += 1
                bad_crc = crc ^ 0xffffffff
            if (zlib.crc32(payload) & 0xffffffff) != bad_crc:
                with self.stats.lock:
                    self.stats.crc_errors += 1
                return  # 损坏帧丢弃；发送端会超时重传
            with self._lock:
                if seq in self._seen:
                    with self.stats.lock:
                        self.stats.duplicates += 1
                    self._send_ack(seq)          # 重复帧也要回 ACK
                    return
                self._seen.add(seq)
                self._seen_order.append(seq)
                if len(self._seen_order) > 2000:
                    old = self._seen_order.pop(0)
                    self._seen.discard(old)
            self._send_ack(seq)
            try:
                obj = json.loads(payload.decode("utf-8"))
            except Exception:
                return
            with self._queue_cond:
                self._recv_queue.append(obj)
                self._queue_cond.notify_all()
            # 演示用：再喂一份完全相同的副本给接收逻辑，验证按 seq 去重
            if SIM_DUP > 0 and not dup_injected and _roll(SIM_DUP):
                with self.stats.lock:
                    self.stats.dup_sim += 1
                self._on_frame(TYPE_DATA, seq, payload, crc, True)
        elif typ == TYPE_ACK:
            with self._lock:
                if seq in self._pending:
                    del self._pending[seq]
                if seq in self._send_times:
                    rtt = (time.time() - self._send_times.pop(seq)) * 1000
                    with self.stats.lock:
                        self.stats.rtt_samples.append(rtt)
                        if len(self.stats.rtt_samples) > 40:
                            self.stats.rtt_samples.pop(0)
            with self.stats.lock:
                self.stats.ack_frames += 1
        elif typ == TYPE_PING:
            self._send_frame(TYPE_PONG, 0)
        elif typ == TYPE_PONG:
            pass

    def _check_resend(self):
        now = time.time()
        with self._lock:
            expired = [s for s, v in self._pending.items()
                       if now - v["time"] >= RESEND_TIMEOUT]
            for seq in expired:
                item = self._pending[seq]
                if item["retries"] >= MAX_RETRIES:
                    del self._pending[seq]
                    continue
                item["retries"] += 1
                item["time"] = now
                payload = item["payload"]
                self._send_frame(TYPE_DATA, seq, payload)
                with self.stats.lock:
                    self.stats.retransmits += 1

    def _check_timeout(self):
        if self.enable_heartbeat and time.time() - self._last_recv > DEAD_TIMEOUT:
            self._dead = True
            self._running = False
            self._notify_dead()

    def _pinger(self):
        while self._running:
            time.sleep(PING_INTERVAL)
            if not self._running:
                break
            self._send_ping()

    def _notify_dead(self):
        cb = self._on_dead
        if cb:
            try:
                cb(self)
            except Exception:
                pass

    def set_on_dead(self, cb):
        self._on_dead = cb

    # ---------- 上层接口 ----------
    def recv_json(self, timeout=None):
        """阻塞接收一条消息对象；超时返回 None；连接关闭返回 False"""
        deadline = None if timeout is None else time.time() + timeout
        with self._queue_cond:
            while self._running:
                if self._recv_queue:
                    return self._recv_queue.pop(0)
                if self._dead and not self._recv_queue:
                    return False
                remaining = None if deadline is None else deadline - time.time()
                if remaining is not None and remaining <= 0:
                    return None
                self._queue_cond.wait(min(RECV_TIMEOUT, remaining) if remaining else RECV_TIMEOUT)
        return False

    def is_alive(self):
        return self._running and not self._dead

    def is_dead(self):
        return self._dead

    def stats_snapshot(self):
        return self.stats.snapshot()

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._running = False
        with self._queue_cond:
            self._queue_cond.notify_all()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


def _roll(prob):
    """按给定概率返回 True"""
    import random
    return random.random() < prob


def typ_loss():
    """按 SIM_LOSS 概率返回 True"""
    return _roll(SIM_LOSS)
