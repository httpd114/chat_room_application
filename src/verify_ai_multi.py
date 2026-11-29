# -*- coding: utf-8 -*-
"""AI 多意图修复验证：直接调用 ai_assistant.ask()，不需要启动服务。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ai_assistant

SNAP = {
    "net": {
        "sent_frames": 120, "recv_frames": 118, "retransmits": 6,
        "lost_sim": 5, "crc_errors": 2, "duplicates": 1, "avg_rtt": 45,
    },
    "sim": {"loss": 0.30, "delay": 0.0, "corrupt": 0.0, "dup": 0.0},
    "topo_nodes": [
        {"name": "服务器A", "kind": "server"},
        {"name": "服务器B", "kind": "server"},
        {"name": "客户端alice", "kind": "client"},
    ],
    "online": 1,
    "total_connections": 1,
    "message_count": 2,
    "events": [],
}

CASES = [
    ("有几台服务器，在线多少人？", ["服务器节点 2 个", "当前在线 1 人"]),
    ("在线多少人", ["当前在线 1 人"]),
    ("有多少人在线", ["当前在线 1 人"]),
    ("当前在线几人", ["当前在线 1 人"]),
    ("重传和丢包统计", ["重传 6 次", "模拟丢包 5 帧"]),
    ("有几台服务器，在线多少人，丢包多少",
     ["服务器节点 2 个", "当前在线 1 人", "重传 6 次"]),
    ("解释 RETRANS", ["超时重传", "原理"]),
]

failed = 0
for question, expect in CASES:
    t0 = time.time()
    result = ai_assistant.ask(question, SNAP, db=None)
    cost = (time.time() - t0) * 1000
    answer = result["answer"].replace("\n", " | ")
    ok = all(token in answer for token in expect)
    if not ok:
        failed += 1
    print("[{}] {}ms  source={} kind={}".format(
        "PASS" if ok else "FAIL", int(cost), result["source"], result["kind"]))
    print("  Q: {}".format(question))
    print("  A: {}".format(answer))
    if not ok:
        print("  缺少: {}".format([t for t in expect if t not in answer]))

print("\n结果：{} / {} 通过".format(len(CASES) - failed, len(CASES)))
sys.exit(1 if failed else 0)
