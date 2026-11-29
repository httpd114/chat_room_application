# -*- coding: utf-8 -*-
"""监控台智能分析引擎：事件解读 / 自然语言查历史 / 异常告警。

默认使用本地规则引擎（零外部依赖、断网可用）。
可选接入 OpenAI 兼容的 Chat Completions API 做回答润色：
    VIVID_AI_API  例如 https://api.openai.com/v1/chat/completions
    VIVID_AI_KEY  密钥
    VIVID_AI_MODEL 默认 gpt-4o-mini
LLM 仅做“把结构化的本地分析写成自然语言”，超时或失败自动降级到本地答案，
不会让演示现场因网络问题卡住。
"""

import json
import os
import re
import time
import urllib.request

# ---------- 事件解读知识库 ----------
EVENT_INFO = {
    "HANDSHAKE": ("握手建立", "客户端与服务端交换身份和初始序列号，可靠帧通道正式建立。"),
    "ACK": ("确认帧", "接收方回送 ACK 确认收到的帧序号，发送方据此推进发送窗口。"),
    "RETRANS": ("超时重传", "ACK 在超时时间内未到达，发送方重发该帧——这是丢包下消息仍完整送达的关键机制。"),
    "RETRANSMIT": ("超时重传", "与 RETRANS 相同：ACK 超时触发重发，保证可靠交付。"),
    "CRC-ERR": ("CRC 检错失败", "帧尾 CRC32 校验不通过，判定为损坏帧直接丢弃，等待发送方重传。"),
    "HEARTBEAT": ("心跳保活", "周期性 PING/PONG 探测对端存活，及时发现半开连接。"),
    "DISCONNECT": ("连接断开", "连接正常关闭或超时掉线，服务端清理会话与资源。"),
    "GOSSIP": ("跨服同步", "服务器之间通过互联端口广播消息，依靠全局消息 ID 防止环路重复投递。"),
    "CHAT": ("聊天消息", "一条应用层消息经可靠帧通道投递到目标会话。"),
    "LOGIN": ("登录成功", "账号密码校验通过，建立会话并恢复历史好友/群资料。"),
    "AUTH": ("鉴权通过", "互联口令或管理端身份校验成功。"),
    "AUTH-FAIL": ("鉴权失败", "口令或身份不匹配，连接被拒绝并记录安全事件。"),
    "SIM": ("故障注入", "人为设置丢包 / 延迟 / CRC 损坏 / 重复帧比例，用于演示协议栈的容错能力。"),
}


def explain_event(typ, text=""):
    """把一条协议事件翻译成人话 + 原理说明。"""
    key = str(typ or "").strip().upper()
    title, principle = EVENT_INFO.get(key, ("协议事件", "这是协议栈在运行过程中记录的一个事件。"))
    parts = ["「{}」事件".format(key or "未知"), "含义：{}。".format(title)]
    if text:
        parts.append("日志原文：{}。".format(text))
    parts.append("原理：{}".format(principle))
    return " ".join(parts)


def _sql_all(db, sql, args=()):
    """只读查询，复用 DBStore 的锁，避免与写入线程竞争。"""
    with db.lock:
        return [dict(r) for r in db.conn.execute(sql, tuple(args)).fetchall()]


def _sql_one(db, sql, args=()):
    rows = _sql_all(db, sql, args)
    return rows[0] if rows else {}


def _fmt_rows(rows, cols, limit=6):
    out = []
    for r in rows[:limit]:
        out.append(" · ".join("{}: {}".format(c, r.get(c, "")) for c in cols))
    return "\n".join(out) if out else "（无匹配记录）"


def _kwargs_of(db, question):
    """本地意图识别：把自然语言问题解析成一次具体的数据库/状态查询。"""
    q = question.strip()

    if re.search(r"(谁|哪个账号).*(最多|最活跃|发得最)", q) or "发言排行" in q:
        rows = _sql_all(db,
            "SELECT sender, COUNT(*) c FROM messages GROUP BY sender ORDER BY c DESC LIMIT 8")
        if not rows:
            return "目前数据库里还没有消息记录，先在聊天室发几条再问吧。"
        top = "\n".join("{}. {} — {} 条".format(i + 1, r["sender"], r["c"])
                        for i, r in enumerate(rows))
        return "按发言条数统计（取自 messages 表 GROUP BY sender）：\n{}".format(top)

    if re.search(r"(私聊多少|群聊多少|总群多少|私聊|群聊|总群)", q) and re.search(r"(多少|数量|统计|条)", q):
        m = re.search(r"(私聊|群聊|总群)", q)
        kind = {"私聊": "private", "群聊": "group", "总群": "general"}[m.group(1)]
        n = _sql_one(db, "SELECT COUNT(*) c FROM messages WHERE kind=?", (kind,)).get("c", 0)
        return "{}消息 {} 条。".format(m.group(1), n)

    if re.search(r"(多少条|总共.*消息|消息总数|发了多少)", q):
        n = _sql_one(db, "SELECT COUNT(*) c FROM messages").get("c", 0)
        kinds = _sql_all(db, "SELECT kind, COUNT(*) c FROM messages GROUP BY kind")
        dist = "，其中 " + "、".join("{} {}".format(r["kind"], r["c"]) for r in kinds) if kinds else ""
        return "历史消息共 {} 条{}。".format(n, dist)

    if re.search(r"(加入|上线|谁进来|注册).*(谁|记录|哪些)|谁加入|加入记录", q):
        rows = _sql_all(db,
            "SELECT account, nickname, datetime, event FROM join_events ORDER BY ts DESC LIMIT 8")
        return "最近的加入 / 离开记录：\n{}".format(
            _fmt_rows(rows, ["datetime", "account", "nickname", "event"]))

    if re.search(r"(高峰|几点|时段|最活跃的时间)", q):
        since = time.time() - 7 * 86400
        rows = _sql_all(db,
            "SELECT substr(datetime,12,2) h, COUNT(*) c FROM messages WHERE ts>=? "
            "GROUP BY h ORDER BY c DESC LIMIT 5", (since,))
        if not rows:
            return "近 7 天还没有消息，无法统计高峰时段。"
        return "近 7 天消息高峰时段：\n" + "\n".join(
            " · {:02d}:00 — {} 条".format(int(r["h"]), r["c"]) for r in rows)

    if re.search(r"(注册账号|多少用户|多少账号|用户数)", q):
        n = _sql_one(db, "SELECT COUNT(*) c FROM profiles").get("c", 0)
        return "已注册账号 {} 个（profiles 表，永久唯一）。".format(n)

    if re.search(r"(重传|丢包|CRC|损坏|重复帧|检错|去重)", q):
        # 由调用方传入 net/sim 快照；这里返回特殊标记，answer() 会补齐
        return "__NET_STATS__"

    if re.search(r"(服务器|节点|互联).*(几个|多少|哪些)|几台服务器|节点数", q):
        return "__TOPO__"

    if re.search(r"(在线|人数).*(人数|多少|几人|几个)|在线人数|多少人在线|在线多少|在线几", q):
        return "__ONLINE__"

    # 兜底：当作关键词搜索
    kw = q.strip("。？? 搜索查找关于")
    if kw:
        rows = _sql_all(db,
            "SELECT datetime, sender, content FROM messages WHERE content LIKE ? "
            "ORDER BY ts DESC LIMIT 8", ("%{}%".format(kw),))
        if rows:
            return "包含「{}」的历史消息：\n{}".format(
                kw, _fmt_rows(rows, ["datetime", "sender", "content"]))
    return ("我可以帮你查这些：谁发言最多、消息总数、谁加入过、高峰时段、"
            "私聊/群聊数量、重传与丢包统计、当前拓扑与在线人数，"
            "或者输入某个关键词搜历史消息。也可以直接问「解释 RETRANS」。")


def llm_enabled():
    return bool(os.environ.get("VIVID_AI_API") and os.environ.get("VIVID_AI_KEY"))


def status():
    return {"engine": "local+llm" if llm_enabled() else "local",
            "llm": llm_enabled(),
            "model": os.environ.get("VIVID_AI_MODEL", "gpt-4o-mini") if llm_enabled() else ""}


def _llm_polish(question, local_answer, timeout=4):
    """把本地分析结果交给 LLM 润色；失败返回 None 触发降级。"""
    if not llm_enabled():
        return None
    api = os.environ.get("VIVID_AI_API", "")
    key = os.environ.get("VIVID_AI_KEY", "")
    model = os.environ.get("VIVID_AI_MODEL", "gpt-4o-mini")
    prompt = ("你在协助讲解一个网络课程设计项目（自定义帧协议 + CRC32 + ACK 重传 "
              "+ 去重 + 多服务器互联 + Web 监控台）。用户问：{}\n"
              "系统查到的准确结果如下，请原样保留所有数字与事实，只把它组织成"
              "简洁、口语化、适合答辩讲解的中文回答，不要编造数据，不超过 150 字：\n{}").format(
        question, local_answer)
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}],
                       "temperature": 0.2}).encode("utf-8")
    try:
        req = urllib.request.Request(api, data=body, headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer {}".format(key)})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = data["choices"][0]["message"]["content"].strip()
        return text or None
    except Exception:
        return None


def ask(question, snapshot=None, db=None):
    """统一问答入口。

    返回 {'answer': str, 'source': 'local'|'llm', 'kind': str}
    """
    q = str(question or "").strip()
    if not q:
        return {"answer": "请输入你的问题。", "source": "local", "kind": "empty"}
    snap = snapshot or {}

    # 1) 事件解读：直接点事件日志或输入「解释 XXX」
    m = re.search(r"(解释|解读|什么意思|说明)\s*[:：]?\s*([A-Za-z-]+)", q, re.I)
    if m and m.group(2).upper() in EVENT_INFO:
        local = explain_event(m.group(2), "")
        kind = "event"
    elif q.upper().strip() in EVENT_INFO:
        local = explain_event(q.upper().strip(), "")
        kind = "event"
    elif re.search(r"(异常|告警|诊断|健康|状态如何|有没有问题|哪里不对)", q):
        items = diagnose(snap, snap.get("events"))
        local = "当前异常诊断（共 {} 项）：\n".format(len(items)) + "\n".join(
            " · [{}] {}：{}".format(x["level"], x["title"], x["text"]) for x in items)
        kind = "diagnose"
    else:
        # 2) 不依赖数据库的实时问题（网络统计 / 拓扑 / 在线人数）
        # 三类查询可同时命中：一句话问多件事时逐条汇总，不再只答第一件
        kind = "query"
        parts = []
        if re.search(r"(重传|丢包|CRC|损坏|重复帧|检错|去重)", q):
            net = snap.get("net", {}) or {}
            sim = snap.get("sim", {}) or {}
            parts.append(
                "当前网络统计：收发帧 {}/{}，重传 {} 次，模拟丢包 {} 帧，"
                "CRC 错误 {} 次，重复帧去除 {} 次，平均 RTT {} ms。"
                "故障注入设定：丢包 {:.0f}% / 延迟 {}ms / CRC 损坏 {:.0f}% / 重复 {:.0f}%。".format(
                    net.get("sent_frames", 0), net.get("recv_frames", 0),
                    net.get("retransmits", 0), net.get("lost_sim", 0),
                    net.get("crc_errors", 0), net.get("duplicates", 0),
                    net.get("avg_rtt", 0),
                    (sim.get("loss", 0) or 0) * 100, int((sim.get("delay", 0) or 0) * 1000),
                    (sim.get("corrupt", 0) or 0) * 100, (sim.get("dup", 0) or 0) * 100))
        if re.search(r"(服务器|节点|互联).*(几个|多少|哪些)|几台服务器|节点数", q):
            nodes = snap.get("topo_nodes", []) or []
            servers = [n["name"] for n in nodes if n.get("kind") == "server"]
            parts.append("当前拓扑共 {} 个节点，其中服务器节点 {} 个：{}。".format(
                len(nodes), len(servers), "、".join(servers) or "无"))
        if re.search(r"(在线|人数).*(人数|多少|几人|几个)|在线人数|多少人在线|在线多少|在线几", q):
            parts.append("当前在线 {} 人，累计连接 {} 次，总群发言 {} 条。".format(
                snap.get("online", 0), snap.get("total_connections", 0),
                snap.get("message_count", 0)))
        if parts:
            local = "\n".join(parts)
        else:
            # 3) 需要数据库的历史查询
            local = _kwargs_of(db, q) if db is not None else "数据库暂不可用。"
            if local == "__NET_STATS__":
                net = snap.get("net", {}) or {}
                sim = snap.get("sim", {}) or {}
                local = "网络统计：重传 {} 次 / 丢包 {} 帧 / CRC {} 次。".format(
                    net.get("retransmits", 0), net.get("lost_sim", 0), net.get("crc_errors", 0))
            elif local == "__TOPO__":
                local = "当前拓扑共 {} 个节点。".format(len(snap.get("topo_nodes", []) or []))
            elif local == "__ONLINE__":
                local = "当前在线 {} 人。".format(snap.get("online", 0))

    answer = _llm_polish(q, local) or local
    return {"answer": answer, "source": "llm" if answer != local else "local", "kind": kind}


def diagnose(snapshot=None, events=None):
    """异常告警：根据实时状态生成诊断条目列表。"""
    snap = snapshot or {}
    net = snap.get("net", {}) or {}
    sim = snap.get("sim", {}) or {}
    evs = events if events is not None else (snap.get("events") or [])
    items = []

    loss = sim.get("loss", 0) or 0
    corrupt = sim.get("corrupt", 0) or 0
    dup = sim.get("dup", 0) or 0
    delay = sim.get("delay", 0) or 0
    if loss > 0:
        items.append({"level": "warn", "title": "正在注入丢包 {:.0f}%".format(loss * 100),
                      "text": "已发送帧被随机丢弃，依赖 ACK 超时重传补发；预期重传次数上升，消息仍应完整。"})
    if corrupt > 0:
        items.append({"level": "warn", "title": "CRC 损坏 {:.0f}%".format(corrupt * 100),
                      "text": "接收端会丢弃校验失败的帧并等待重传，聊天区不应出现乱码。"})
    if dup > 0:
        items.append({"level": "warn", "title": "重复帧 {:.0f}%".format(dup * 100),
                      "text": "接收端按序列号去重，聊天区不应出现重复消息。"})
    if delay > 0:
        items.append({"level": "info", "title": "链路延迟 {}ms".format(int(delay * 1000)),
                      "text": "ACK 往返变慢，RTT 曲线会相应抬升，属于注入的预期现象。"})

    if net.get("retransmits", 0) > 0:
        items.append({"level": "info", "title": "已发生 {} 次重传".format(net["retransmits"]),
                      "text": "说明 ACK 超时机制正在工作，这是可靠传输的正常表现。"})
    if net.get("crc_errors", 0) > 0:
        items.append({"level": "warn", "title": "检测到 {} 次 CRC 错误".format(net["crc_errors"]),
                      "text": "损坏帧已被丢弃，未污染聊天区。"})
    if net.get("duplicates", 0) > 0:
        items.append({"level": "info", "title": "去除 {} 个重复帧".format(net["duplicates"]),
                      "text": "接收端去重生效，消息不会重复显示。"})
    rtt = net.get("avg_rtt", 0) or 0
    if rtt > 200:
        items.append({"level": "warn", "title": "平均 RTT {}ms 偏高".format(rtt),
                      "text": "检查是否启用了延迟注入，或客户端与服务端之间的链路是否拥塞。"})

    fails = [e for e in evs if str(e.get("type", "")).upper() in ("AUTH-FAIL",)]
    if fails:
        items.append({"level": "danger", "title": "出现 {} 次鉴权失败".format(len(fails)),
                      "text": "最近一条：{}。请确认口令配置一致。".format(fails[-1].get("text", ""))})

    servers = [n for n in (snap.get("topo_nodes") or []) if n.get("kind") == "server"]
    if len(servers) > 1:
        items.append({"level": "ok", "title": "{} 个服务器节点互联正常".format(len(servers)),
                      "text": "跨服消息通过互联端口广播，全局 ID 防止环路。"})
    if not items:
        items.append({"level": "ok", "title": "网络状态正常",
                      "text": "无故障注入、无异常重传或鉴权失败，协议栈运行平稳。"})
    return items
