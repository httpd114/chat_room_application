import socket
import threading
import queue
import tkinter as tk
from tkinter import messagebox, simpledialog, font as tkfont
import time
import json
import math
import os
import ssl

import netcore
from netcore import ReliableChannel

TLS_ENABLED = os.environ.get("VIVID_TLS", "0") == "1"

# 服务器地址记在这里：下次打开自动带上，不用每次手填
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "client_config.json")


def _detect_lan_ip():
    """探测本机当前的局域网 IP。
    电脑重启 / 换 WiFi 后 DHCP 会重新分配地址，写死 IP 必然连不上，
    所以每次启动都现场探一次（UDP 不真正发包，只让系统选出口网卡）。"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
        finally:
            s.close()
    except Exception:
        pass
    try:
        return socket.gethostbyname(socket.gethostname())
    except Exception:
        return "127.0.0.1"


def _load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_config(cfg):
    # 顺手记下"保存这条配置时的本机 IP"，下次启动若本机 IP 变了，
    # 只在"上次连的就是本机"的情况下自动换成新 IP，连别人的电脑不会被误改
    try:
        cfg["local_ip"] = _detect_lan_ip()
    except Exception:
        pass
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def _split_host_port(text, default_port=5000):
    """把 '10.0.0.5' / '10.0.0.5:5000' / '127.0.0.1' 解析成 (host, port)"""
    text = (text or "").strip()
    if not text:
        return "", default_port
    if text.count(":") == 1:
        h, _, p = text.partition(":")
        if p.isdigit():
            return h.strip(), int(p)
    return text, default_port


def _hex(c):
    c = c.lstrip("#")
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))


def _mix(c1, c2, t):
    r1, g1, b1 = _hex(c1)
    r2, g2, b2 = _hex(c2)
    return "#%02x%02x%02x" % (
        int(r1 + (r2 - r1) * t), int(g1 + (g2 - g1) * t), int(b1 + (b2 - b1) * t))


def _vivid(t):
    if t < 0.5:
        return _mix("#8B5CF6", "#EC4899", t * 2)
    return _mix("#EC4899", "#F59E0B", (t - 0.5) * 2)


class ChatClient:
    def __init__(self):
        self.sock = None
        self.rc = None
        # 服务器地址优先级：环境变量 > 上次保存的地址 > 自动探测本机 IP
        # （不写死 IP，电脑重启后 DHCP 换地址也不会连不上）
        self._cfg = _load_config()
        self.host = (os.environ.get("VIVID_HOST")
                     or self._cfg.get("host")
                     or _detect_lan_ip())
        # 电脑重启 / 换 WiFi 后本机 IP 会变：若上次连的是"本机"，自动跟到新 IP，
        # 否则地址栏还停在旧地址，表现就是一直 timed out
        cur_ip = _detect_lan_ip()
        saved_ip = self._cfg.get("local_ip")
        if (not os.environ.get("VIVID_HOST") and cur_ip and saved_ip
                and saved_ip == self.host and cur_ip != saved_ip):
            self.host = cur_ip
            self._cfg["host"] = cur_ip
            _save_config(self._cfg)
        try:
            self.port = int(os.environ.get("VIVID_PORT") or self._cfg.get("port") or 5000)
        except ValueError:
            self.port = 5000
        self.account = None
        self.password = None        # 保存密码用于断线自动重连，不落盘
        self.connected = False
        self.reconnecting = False
        self._manual_close = False
        self._hist_keys = set()     # 已回放过的历史批次，防重连重复
        self._pending_sends = []    # 掉线期间缓存的消息
        self._send_lock = threading.RLock()  # 连发线程与普通发送共用 rc，串行化一下
        self._burst_stop = False    # 连发任务的停止标志

        # VIVID 配色
        self.bg_color = "#F8FAFC"
        self.side_bg = "#FFFFFF"
        self.chat_bg = "#FFFFFF"
        self.line_color = "#E2E8F0"
        self.text_main = "#1E293B"
        self.text_muted = "#64748B"
        self.sel_color = "#F3EEFF"
        self.hover_color = "#F8F5FF"
        self.bubble_self_a, self.bubble_self_b = "#8B5CF6", "#EC4899"
        self.bubble_other_a, self.bubble_other_b = "#06B6D4", "#4F46E5"
        self.sys_text = "#94A3B8"

        # 会话数据
        self.conversations = {}   # key -> {"type","name","msgs":[]}
        self.current = None
        self.friends = {}         # account -> info
        self.groups = {}          # gid -> info

    # ---------- 绘制工具 ----------
    def _gradient_bar(self, canvas, x, y, w, h):
        for i in range(max(int(w), 1)):
            canvas.create_line(x + i, y, x + i, y + h, fill=_vivid(i / max(int(w), 1)))

    def _round_rect(self, canvas, x1, y1, x2, y2, r, fill):
        canvas.create_arc(x1, y1, x1 + 2*r, y1 + 2*r, start=90, extent=90, fill=fill, outline=fill)
        canvas.create_arc(x2 - 2*r, y1, x2, y1 + 2*r, start=0, extent=90, fill=fill, outline=fill)
        canvas.create_arc(x1, y2 - 2*r, x1 + 2*r, y2, start=180, extent=90, fill=fill, outline=fill)
        canvas.create_arc(x2 - 2*r, y2 - 2*r, x2, y2, start=270, extent=90, fill=fill, outline=fill)
        canvas.create_rectangle(x1 + r, y1, x2 - r, y2, fill=fill, outline=fill)
        canvas.create_rectangle(x1, y1 + r, x2, y2 - r, fill=fill, outline=fill)

    def _gradient_roundrect(self, canvas, x, y, w, h, r, c1, c2):
        for i in range(w):
            col = _mix(c1, c2, i / max(w - 1, 1))
            top, bottom = 0, h - 1
            if i < r:
                dy = int(round(math.sqrt(max(r*r - (r - i)**2, 0))))
                top, bottom = r - dy, h - r + dy - 1
            elif i >= w - r:
                dx = i - (w - r)
                dy = int(round(math.sqrt(max(r*r - dx*dx, 0))))
                top, bottom = r - dy, h - r + dy - 1
            if bottom >= top:
                canvas.create_line(x + i, y + top, x + i, y + bottom, fill=col)

    def _wrap_text(self, text, font_obj, max_width):
        lines, cur = [], ""
        for ch in text:
            if ch == "\n":
                lines.append(cur); cur = ""
                continue
            trial = cur + ch
            if font_obj.measure(trial) <= max_width or not cur:
                cur = trial
            else:
                lines.append(cur); cur = ch
        if cur:
            lines.append(cur)
        return lines

    # ---------- 界面 ----------
    def setup_gui(self):
        self.window = tk.Tk()
        self.window.title("VIVID 聊天实验室")
        self.window.geometry("1000x680")
        self.window.minsize(820, 560)
        self.window.configure(bg=self.bg_color)

        # 顶部标题栏
        header = tk.Canvas(self.window, height=76, highlightthickness=0, bg="#EC4899")
        header.pack(fill=tk.X)
        header.bind("<Configure>", lambda e: self._draw_header(header, e))
        self.header = header

        # 主体：左右分栏
        body = tk.Frame(self.window, bg=self.bg_color)
        body.pack(fill=tk.BOTH, expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        # 左侧会话栏
        side = tk.Frame(body, bg=self.side_bg, width=270,
                        highlightbackground=self.line_color, highlightthickness=1)
        side.grid(row=0, column=0, sticky="nsew", padx=(16, 8), pady=(14, 14))
        side.pack_propagate(False)

        # 搜索/添加行
        top = tk.Frame(side, bg=self.side_bg)
        top.pack(fill=tk.X, padx=12, pady=(14, 8))
        tk.Button(top, text="+ 加好友", command=self.add_friend_dialog,
                  font=("Microsoft YaHei", 11, "bold"), bg="#8B5CF6", fg="white",
                  activebackground="#7C3AED", activeforeground="white",
                  relief=tk.FLAT, padx=10, pady=6, cursor="hand2").pack(side=tk.LEFT)
        tk.Button(top, text="+ 建群", command=self.create_group_dialog,
                  font=("Microsoft YaHei", 11, "bold"), bg="#06B6D4", fg="white",
                  activebackground="#0891B2", activeforeground="white",
                  relief=tk.FLAT, padx=10, pady=6, cursor="hand2").pack(side=tk.LEFT, padx=(8, 0))

        # 会话列表（Canvas + 滚动）
        list_wrap = tk.Frame(side, bg=self.side_bg)
        list_wrap.pack(fill=tk.BOTH, expand=True, padx=(8, 4), pady=(2, 8))
        self.list_scroll = tk.Scrollbar(list_wrap, width=8, troughcolor=self.side_bg,
                                        bg="#D8DEE9", relief=tk.FLAT, borderwidth=0)
        self.list_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.list_canvas = tk.Canvas(list_wrap, bg=self.side_bg, highlightthickness=0,
                                     yscrollcommand=self.list_scroll.set)
        self.list_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.list_scroll.config(command=self.list_canvas.yview)
        self.list_frame = tk.Frame(self.list_canvas, bg=self.side_bg)
        self.list_canvas.create_window((0, 0), window=self.list_frame, anchor="nw", width=240)
        self.list_frame.bind("<Configure>", lambda e: self.list_canvas.configure(scrollregion=self.list_canvas.bbox("all")))

        # 底部：状态 + 退出
        bottom_side = tk.Frame(side, bg=self.side_bg)
        bottom_side.pack(fill=tk.X, padx=12, pady=(0, 12))
        self.status_label = tk.Label(bottom_side, text="● 连接中", font=("Microsoft YaHei", 11, "bold"),
                                     bg=self.side_bg, fg="#F59E0B", anchor="w")
        self.status_label.pack(side=tk.LEFT)
        tk.Button(bottom_side, text="退出", command=self.on_closing,
                  font=("Microsoft YaHei", 10, "bold"), bg="#EEF2F7", fg="#64748B",
                  activebackground="#E2E8F0", relief=tk.FLAT, padx=8, cursor="hand2").pack(side=tk.RIGHT)

        # 右侧聊天区
        chat_wrap = tk.Frame(body, bg=self.chat_bg,
                             highlightbackground=self.line_color, highlightthickness=1)
        chat_wrap.grid(row=0, column=1, sticky="nsew", padx=(8, 16), pady=(14, 14))

        self.conv_title = tk.Label(chat_wrap, text="总聊天室", font=("Microsoft YaHei", 14, "bold"),
                                   bg=self.chat_bg, fg=self.text_main, anchor="w", padx=18, pady=12)
        self.conv_title.pack(fill=tk.X)
        tk.Frame(chat_wrap, bg=self.line_color, height=1).pack(fill=tk.X)

        # 消息显示
        msg_container = tk.Frame(chat_wrap, bg=self.chat_bg)
        msg_container.pack(fill=tk.BOTH, expand=True)
        self.scrollbar = tk.Scrollbar(msg_container, width=10, troughcolor=self.chat_bg,
                                      bg="#D8DEE9", relief=tk.FLAT, borderwidth=0)
        self.scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.chat_canvas = tk.Canvas(msg_container, bg=self.chat_bg, highlightthickness=0,
                                     yscrollcommand=self.scrollbar.set)
        self.chat_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.scrollbar.config(command=self.chat_canvas.yview)
        self.messages_frame = tk.Frame(self.chat_canvas, bg=self.chat_bg)
        self.canvas_window = self.chat_canvas.create_window(
            (0, 0), window=self.messages_frame, anchor="nw", width=640)
        self.messages_frame.bind("<Configure>", lambda e: self.chat_canvas.configure(scrollregion=self.chat_canvas.bbox("all")))
        self.chat_canvas.bind("<Configure>", self._on_canvas_configure)

        # 输入区
        bottom = tk.Frame(chat_wrap, bg=self.bg_color, height=90)
        bottom.pack(fill=tk.X)
        bottom.pack_propagate(False)
        entry_box = tk.Frame(bottom, bg="#FFFFFF", highlightbackground="#CBD5E1", highlightthickness=1)
        entry_box.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(16, 8), pady=(16, 18), ipady=3)
        self.msg_entry = tk.Entry(entry_box, font=("Microsoft YaHei", 13, "bold"), bg="#FFFFFF",
                                  fg=self.text_main, relief=tk.FLAT, insertbackground="#8B5CF6", bd=0)
        self.msg_entry.pack(fill=tk.BOTH, expand=True, padx=14, pady=7)
        self.msg_entry.bind("<Return>", lambda e: self.send_message())
        btn_box = tk.Frame(bottom, bg=self.bg_color)
        btn_box.pack(side=tk.RIGHT, padx=(0, 16), pady=(16, 18))
        self.burst_btn = tk.Button(btn_box, text="连 发", command=self.open_burst_dialog,
                                   font=("Microsoft YaHei", 12, "bold"), bg="#06B6D4", fg="white",
                                   activebackground="#0891B2", activeforeground="white",
                                   relief=tk.FLAT, padx=12, cursor="hand2")
        self.burst_btn.pack(side=tk.LEFT, padx=(0, 8))
        self.send_btn = tk.Button(btn_box, text="发 送", command=self.send_message,
                                  font=("Microsoft YaHei", 14, "bold"), bg="#8B5CF6", fg="white",
                                  activebackground="#7C3AED", activeforeground="white",
                                  relief=tk.FLAT, padx=18, cursor="hand2")
        self.send_btn.pack(side=tk.LEFT)

        self.window.protocol("WM_DELETE_WINDOW", self.on_closing)
        self.msg_entry.config(state="disabled")
        self.send_btn.config(state="disabled")
        self.burst_btn.config(state="disabled")

        # 总群会话
        self.conversations["general"] = {"type": "general", "name": "总聊天室", "msgs": []}
        self.current = "general"
        self.refresh_list()

    def _draw_header(self, canvas, event):
        w = event.width
        if w < 10:
            return
        canvas.delete("all")
        self._gradient_bar(canvas, 0, 0, w, 76)
        canvas.create_text(24, 27, text="V I V I D", anchor="w",
                           font=("Segoe UI", 20, "bold"), fill="#FFFFFF")
        canvas.create_text(25, 55, text="聊天实验室  ·  总群 / 私聊 / 群聊", anchor="w",
                           font=("Microsoft YaHei", 11, "bold"), fill="#FFFFFF")
        canvas.create_text(w - 24, 38, text=self.account or "", anchor="e",
                           font=("Microsoft YaHei", 13, "bold"), fill="#FFFFFF")

    def _on_canvas_configure(self, event):
        self.chat_canvas.itemconfig(self.canvas_window, width=event.width)

    # ---------- 会话列表 ----------
    def refresh_list(self):
        for w in self.list_frame.winfo_children():
            w.destroy()
        # 总群
        self._add_list_item("general", "总聊天室", "👥", "#8B5CF6")
        # 好友
        if self.friends:
            tk.Label(self.list_frame, text="好  友", font=("Microsoft YaHei", 9, "bold"),
                     bg=self.side_bg, fg=self.sys_text, anchor="w").pack(fill=tk.X, padx=12, pady=(10, 2))
            for acc, info in self.friends.items():
                key = "p:" + acc
                dot = "●" if info.get("online") else "○"
                self._add_list_item(key, acc, dot, "#10B981" if info.get("online") else "#CBD5E1")
        # 群聊
        if self.groups:
            tk.Label(self.list_frame, text="群  聊", font=("Microsoft YaHei", 9, "bold"),
                     bg=self.side_bg, fg=self.sys_text, anchor="w").pack(fill=tk.X, padx=12, pady=(10, 2))
            for gid, info in self.groups.items():
                key = "g:" + str(gid)
                self._add_list_item(key, info.get("name", "群聊"), "▦", "#06B6D4")
        self.list_frame.update_idletasks()
        self.list_canvas.configure(scrollregion=self.list_canvas.bbox("all"))

    def _add_list_item(self, key, label, icon, color):
        selected = (key == self.current)
        bg = self.sel_color if selected else self.side_bg
        row = tk.Frame(self.list_frame, bg=bg, cursor="hand2")
        row.pack(fill=tk.X, padx=6, pady=2, ipady=7)
        icon_lbl = tk.Label(row, text=icon, font=("Microsoft YaHei", 12, "bold"), bg=bg, fg=color,
                            width=2, cursor="hand2")
        icon_lbl.pack(side=tk.LEFT, padx=(8, 4))
        text_lbl = tk.Label(row, text=label, font=("Microsoft YaHei", 11, "bold"), bg=bg,
                            fg=self.text_main, anchor="w", cursor="hand2")
        text_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

        parts = (row, icon_lbl, text_lbl)

        def paint(c):
            for w in parts:
                try:
                    w.configure(bg=c)
                except Exception:
                    pass

        # Tk 的事件不会从子控件冒泡到父容器，必须给每一块都绑定，
        # 否则点到的永远是标签本身，父 Frame 的绑定收不到事件（表现为"点了没反应"）
        for w in parts:
            w.bind("<Button-1>", lambda e, k=key: self.switch_conversation(k))
            if not selected:
                w.bind("<Enter>", lambda e: paint(self.hover_color))
                w.bind("<Leave>", lambda e: paint(self.side_bg))

    def switch_conversation(self, key):
        if key not in self.conversations:
            # 兜底：列表里显示的好友/群必须有对应会话，缺了就现建一个
            if key.startswith("p:"):
                acc = key[2:]
                info = self.friends.get(acc, {})
                self.conversations[key] = {"type": "private", "name": acc, "msgs": [],
                                           "ip": info.get("ip", ""), "port": info.get("port", "")}
            elif key.startswith("g:"):
                gid = key[2:]
                info = self.groups.get(int(gid), {}) if gid.isdigit() else {}
                self.conversations[key] = {"type": "group", "name": info.get("name", "群聊"), "msgs": []}
            else:
                return
        self.current = key
        conv = self.conversations[key]
        # 会话标题只显示名字，不再暴露对方的 IP / 端口
        title = conv["name"]
        self.conv_title.config(text=title)
        self.render_messages()
        self.refresh_list()

    # ---------- 消息渲染 ----------
    def render_messages(self):
        for w in self.messages_frame.winfo_children():
            w.destroy()
        conv = self.conversations.get(self.current)
        if not conv:
            return
        for m in conv["msgs"]:
            self._draw_bubble(m["from"], m["content"], m.get("system", False), m.get("time", ""),
                              m.get("via", ""))
        self._scroll_bottom()

    def _draw_bubble(self, sender, text, is_system=False, timestamp="", via=""):
        if is_system:
            row = tk.Frame(self.messages_frame, bg=self.chat_bg)
            row.pack(fill=tk.X, pady=(10, 4), padx=18)
            tk.Frame(row, bg=self.line_color, height=1).pack(side=tk.LEFT, fill=tk.X, expand=True, pady=8)
            tk.Label(row, text=text, font=("Microsoft YaHei", 10, "bold"), bg=self.chat_bg,
                     fg=self.sys_text).pack(side=tk.LEFT, padx=12)
            tk.Frame(row, bg=self.line_color, height=1).pack(side=tk.LEFT, fill=tk.X, expand=True, pady=8)
            return
        is_self = (sender == self.account)
        ts = timestamp or time.strftime("%H:%M")
        msg_font = tkfont.Font(family="Microsoft YaHei", size=13, weight="bold")
        name_font = tkfont.Font(family="Microsoft YaHei", size=10, weight="bold")
        lines = self._wrap_text(text, msg_font, 400)
        line_h = 24
        name_text = "{}   {}".format(sender, ts)
        if via:
            name_text = "跨服·来自 {}  |  {}".format(via, name_text)
        pad = 16
        bw = min(max(max(msg_font.measure(l) for l in lines), name_font.measure(name_text)) + 2*pad, 470)
        bh = len(lines)*line_h + 34
        row = tk.Frame(self.messages_frame, bg=self.chat_bg)
        row.pack(fill=tk.X, pady=7, padx=18)
        bubble = tk.Canvas(row, width=bw, height=bh, bg=self.chat_bg, highlightthickness=0)
        bubble.pack(side=tk.RIGHT if is_self else tk.LEFT)
        if via:
            c1, c2 = ("#0EA5E9", "#14B8A6")       # 跨服消息：青绿系，和普通气泡明显区分
        else:
            c1, c2 = ((self.bubble_self_a, self.bubble_self_b) if is_self
                      else (self.bubble_other_a, self.bubble_other_b))
        self._gradient_roundrect(bubble, 0, 0, bw, bh, 12, c1, c2)
        bubble.create_text(bw - pad if is_self else pad, 16, text=name_text, font=name_font,
                           fill="#FFFFFF", anchor="e" if is_self else "w")
        y = 35
        for line in lines:
            bubble.create_text(bw - pad if is_self else pad, y, text=line, font=msg_font,
                               fill="#FFFFFF", anchor="e" if is_self else "w")
            y += line_h

    def _scroll_bottom(self):
        self.messages_frame.update_idletasks()
        self.chat_canvas.configure(scrollregion=self.chat_canvas.bbox("all"))
        self.chat_canvas.yview_moveto(1.0)

    def append_message(self, conv_key, msg):
        if conv_key not in self.conversations:
            return
        self.conversations[conv_key]["msgs"].append(msg)
        if self.current == conv_key:
            self._draw_bubble(msg["from"], msg["content"], msg.get("system", False),
                              msg.get("time", ""), msg.get("via", ""))
            self._scroll_bottom()

    def notice(self, text):
        # 注意：after() 的关键字参数是传给 after 自己的，不能把 parent= 塞给它，
        # 否则会抛 TypeError（pythonw 下无控制台，表现就是"点了没反应"）
        self.window.after(0, lambda: messagebox.showinfo("提示", text, parent=self.window))

    # ---------- 弹窗 ----------
    def add_friend_dialog(self):
        query = simpledialog.askstring(
            "添加好友",
            "输入对方账号或 IP。若同一 IP 下有多个用户，会提示补填端口。\n"
            "精确写法：IP:端口（如 127.0.0.1:54321）或 账号:端口\n"
            "端口指监控台成员列表里显示的客户端端口。", parent=self.window)
        if query and query.strip():
            self.send({"type": "friend_add", "query": query.strip()})

    def create_group_dialog(self):
        if not self.friends:
            self.notice("还没有好友，先添加好友再建群")
            return
        win = tk.Toplevel(self.window)
        win.title("创建群聊")
        win.geometry("380x400")
        win.configure(bg="#FFFFFF")
        win.resizable(False, False)
        win.transient(self.window)
        bar = tk.Canvas(win, height=5, highlightthickness=0, bg="#EC4899")
        bar.pack(fill=tk.X)
        bar.bind("<Configure>", lambda e: (bar.delete("all"), self._gradient_bar(bar, 0, 0, e.width, 5)))
        tk.Label(win, text="创建群聊", font=("Segoe UI", 17, "bold"), bg="#FFFFFF",
                 fg=self.text_main).pack(pady=(16, 8))
        tk.Label(win, text="群名称", font=("Microsoft YaHei", 11, "bold"), bg="#FFFFFF",
                 fg=self.text_muted).pack()
        name_var = tk.StringVar(value="新群聊")
        tk.Entry(win, textvariable=name_var, font=("Microsoft YaHei", 12, "bold"), bg="#F8FAFC",
                 relief=tk.FLAT, width=26).pack(pady=6, ipady=6)
        tk.Label(win, text="选择成员（可多选）", font=("Microsoft YaHei", 11, "bold"),
                 bg="#FFFFFF", fg=self.text_muted).pack(pady=(10, 4))
        listbox = tk.Listbox(win, selectmode=tk.MULTIPLE, font=("Microsoft YaHei", 11),
                             bg="#F8FAFC", relief=tk.FLAT, height=8)
        for acc in self.friends:
            listbox.insert(tk.END, acc)
        listbox.pack(fill=tk.BOTH, expand=True, padx=24, pady=6)

        def confirm():
            members = [listbox.get(i) for i in listbox.curselection()]
            name = name_var.get().strip() or "新群聊"
            self.send({"type": "group_create", "name": name, "members": members})
            win.destroy()
        tk.Button(win, text="创建并邀请", command=confirm, font=("Microsoft YaHei", 12, "bold"),
                  bg="#06B6D4", fg="white", activebackground="#0891B2", relief=tk.FLAT,
                  padx=24, pady=8, cursor="hand2").pack(pady=12)

    def friend_request_dialog(self, from_account, nickname):
        def ask():
            ok = messagebox.askyesno("好友请求", "「{}」想加你为好友，是否通过？".format(nickname),
                                     parent=self.window)
            self.send({"type": "friend_reply", "from": from_account, "accept": ok})
        self.window.after(0, ask)

    def group_invite_dialog(self, group_id, name, from_account):
        def ask():
            ok = messagebox.askyesno("群聊邀请", "「{}」邀请你加入群聊「{}」，是否加入？".format(from_account, name),
                                     parent=self.window)
            self.send({"type": "group_reply", "group_id": group_id, "accept": ok})
        self.window.after(0, ask)

    # ---------- 网络 ----------
    def send(self, obj):
        """经可靠通道发送（帧协议 + ACK + 重传）；连发线程也走这里"""
        with self._send_lock:
            if self.rc and self.rc.is_alive():
                self.rc.send(obj)
            elif self.rc and self.rc.is_dead() and self.account and not self._manual_close:
                # 掉线期间的消息缓存，重连后补发
                self._pending_sends.append(obj)

    def _establish(self):
        """建立一条新的 TCP(+TLS) 连接并包装成可靠通道，返回 rc"""
        raw = socket.create_connection((self.host, self.port), timeout=5)
        if TLS_ENABLED:
            ctx = ssl._create_unverified_context()
            raw = ctx.wrap_socket(raw, server_hostname=self.host)
        self.sock = raw
        rc = ReliableChannel(raw, (self.host, self.port), role="client")
        self.rc = rc
        return rc

    def _connect_targets(self):
        """按优先级给出可尝试的服务器地址。
        首选登录框里填的地址；连不上时再依次试本机当前 IP、回环地址，
        这样电脑重启换了 IP（或者服务端就在本机）都不用改配置。"""
        cands = [self.host]
        for h in (_detect_lan_ip(), "127.0.0.1"):
            if h and h not in cands:
                cands.append(h)
        return cands

    def _establish_any(self, allow_fallback=True):
        targets = self._connect_targets() if allow_fallback else [self.host]
        last_err = None
        for h in targets:
            self.host = h
            try:
                return self._establish()
            except Exception as e:
                last_err = e
        raise last_err if last_err else OSError("没有可用的服务器地址")

    def _login_dialog(self):
        """VIVID 风格登录窗口：填账号密码 → 点「进入聊天室」→ 当场连服务端校验账号唯一性。
        校验不通过时窗口不关闭、输入不丢，错误原因用红字显示在窗口里。
        返回 (account, password, rc)  已登录成功的连接；取消返回 None。
        """
        state = {"rc": None, "account": "", "password": ""}
        q = queue.Queue()      # 后台校验线程 -> 主线程 的结果队列

        win = tk.Toplevel(self.window)
        win.title("登录聊天实验室")
        win.geometry("440x600+520+120")
        win.resizable(False, False)
        win.configure(bg="#FFFFFF")
        win.transient(self.window)
        win.grab_set()

        # 顶部渐变条
        head = tk.Canvas(win, width=440, height=96, highlightthickness=0, bg="#8B5CF6")
        head.pack(side=tk.TOP, fill=tk.X)
        for i in range(440):
            head.create_line(i, 0, i, 96, fill=_vivid(i / 440.0))
        head.create_text(24, 30, text="V I V I D", anchor="w",
                         font=("Segoe UI", 18, "bold"), fill="#FFFFFF")
        head.create_text(24, 62, text="聊天实验室 · 账号登录",
                         anchor="w", font=("Microsoft YaHei", 12, "bold"), fill="#FFFFFF")

        # 按钮区先占住底部，保证任何屏幕/缩放下都不会被裁掉
        btn_frame = tk.Frame(win, bg="#FFFFFF")
        btn_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=28, pady=(0, 18))

        body = tk.Frame(win, bg="#FFFFFF")
        body.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=28, pady=(14, 0))

        tk.Label(body, text="服务器地址（服务端所在电脑的 IP，本机就填 127.0.0.1）",
                 font=("Microsoft YaHei", 11, "bold"),
                 bg="#FFFFFF", fg=self.text_main).pack(anchor="w")
        addr_entry = tk.Entry(body, font=("Microsoft YaHei", 13), relief="flat", bg="#F8FAFC")
        addr_entry.insert(0, "{}{}".format(
            self.host, "" if self.port == 5000 else ":{}".format(self.port)))
        addr_entry.pack(fill=tk.X, pady=(4, 10), ipady=7)
        initial_addr = addr_entry.get()

        tk.Label(body, text="账号（昵称，作为唯一身份）", font=("Microsoft YaHei", 11, "bold"),
                 bg="#FFFFFF", fg=self.text_main).pack(anchor="w")
        acc_entry = tk.Entry(body, font=("Microsoft YaHei", 13), relief="flat", bg="#F8FAFC")
        acc_entry.pack(fill=tk.X, pady=(4, 10), ipady=7)

        tk.Label(body, text="密码", font=("Microsoft YaHei", 11, "bold"),
                 bg="#FFFFFF", fg=self.text_main).pack(anchor="w")
        pwd_entry = tk.Entry(body, show="*", font=("Microsoft YaHei", 13), relief="flat", bg="#F8FAFC")
        pwd_entry.pack(fill=tk.X, pady=(4, 8), ipady=7)

        mode = tk.StringVar(value="login")
        mode_frame = tk.Frame(body, bg="#FFFFFF")
        mode_frame.pack(anchor="w", pady=(0, 6))
        tk.Radiobutton(mode_frame, text="登录已有账号", variable=mode, value="login",
                       font=("Microsoft YaHei", 11), bg="#FFFFFF", fg=self.text_main,
                       activebackground="#FFFFFF", selectcolor="#EDE9FE").pack(side=tk.LEFT)
        tk.Radiobutton(mode_frame, text="注册新账号", variable=mode, value="register",
                       font=("Microsoft YaHei", 11), bg="#FFFFFF", fg=self.text_main,
                       activebackground="#FFFFFF", selectcolor="#EDE9FE").pack(side=tk.LEFT, padx=16)

        tk.Label(body, text="账号注册后永久唯一，不能重名；请牢记密码。",
                 font=("Microsoft YaHei", 9), bg="#FFFFFF", fg=self.text_muted).pack(anchor="w")

        err_var = tk.StringVar(value="")
        err_label = tk.Label(body, textvariable=err_var, font=("Microsoft YaHei", 10, "bold"),
                             bg="#FFFFFF", fg="#EF4444", wraplength=380, justify="left")
        err_label.pack(anchor="w", pady=(8, 0))

        account_btn = tk.Button(btn_frame, text="进入聊天室", font=("Microsoft YaHei", 11, "bold"),
                                bg="#8B5CF6", fg="#FFFFFF", relief="flat", width=12,
                                activebackground="#7C3AED", activeforeground="#FFFFFF")
        account_btn.pack(side=tk.RIGHT)
        cancel_btn = tk.Button(btn_frame, text="取消", command=win.destroy,
                               font=("Microsoft YaHei", 11, "bold"),
                               bg="#E2E8F0", fg=self.text_main, relief="flat", width=8)
        cancel_btn.pack(side=tk.RIGHT, padx=(0, 8))

        def set_busy(busy):
            st = "disabled" if busy else "normal"
            account_btn.config(state=st, text="校验中…" if busy else "进入聊天室")
            cancel_btn.config(state=st)
            addr_entry.config(state=st)
            acc_entry.config(state=st)
            pwd_entry.config(state=st)
            for w in mode_frame.winfo_children():
                w.config(state=st)

        def fail(reason):
            # 校验失败：窗口留着、输入留着，红字说明原因
            self.rc = None
            self.connected = False
            set_busy(False)
            err_var.set(reason)
            pwd_entry.focus()
            pwd_entry.selection_range(0, tk.END)

        def succeed(acc, pwd, rc):
            state["account"] = acc
            state["password"] = pwd
            state["rc"] = rc
            # 记住这次连通的地址，下次打开直接带上（IP 变了也能手动改一行）
            self._cfg["host"] = self.host
            self._cfg["port"] = self.port
            _save_config(self._cfg)
            try:
                win.grab_release()
                win.destroy()
            except Exception:
                pass

        def worker(acc, pwd, register, allow_fallback):
            """后台线程只做网络校验，结果丢进队列；绝不直接碰 UI。"""
            try:
                rc = self._establish_any(allow_fallback)
            except Exception as e:
                tip = "无法连接到服务器：{}".format(e)
                lan = _detect_lan_ip()
                if lan and lan != self.host:
                    tip += "\n本机当前 IP 是 {}，可填 {} 或 127.0.0.1 再试".format(lan, lan)
                q.put(("err", tip, None))
                return
            try:
                rc.send({"type": "login", "account": acc, "password": pwd,
                         "register": register})
                kind, reason = self._await_login(rc)
            except Exception as e:
                kind, reason = "reject", "登录失败：{}".format(e)
            if kind == "ok":
                q.put(("ok", "", (acc, pwd, rc)))
            else:
                try:
                    rc.close()
                except Exception:
                    pass
                q.put(("err", reason, None))

        def submit(event=None):
            acc = acc_entry.get().strip()
            pwd = pwd_entry.get()
            addr_text = addr_entry.get().strip() or "127.0.0.1"
            host, port = _split_host_port(addr_text, self.port or 5000)
            if not host:
                err_var.set("请填写服务器地址（本机填 127.0.0.1）")
                addr_entry.focus()
                return
            # 手动改过地址就严格按填的连，别自动换成别的服务器
            changed = (addr_text != initial_addr)
            self.host, self.port = host, port
            if not acc:
                err_var.set("请输入账号")
                acc_entry.focus()
                return
            if not pwd:
                err_var.set("请输入密码")
                pwd_entry.focus()
                return
            err_var.set("正在连接 {}:{} 校验账号…".format(host, port))
            set_busy(True)
            threading.Thread(target=worker,
                             args=(acc, pwd, mode.get() == "register",
                                   not changed),
                             daemon=True).start()

        def poll():
            """主线程轮询校验结果，保证所有 UI 操作都在主线程执行。
            注意：只要窗口还在就持续轮询，否则失败重试后第二次提交就没人取结果了。"""
            try:
                kind, reason, payload = q.get_nowait()
            except queue.Empty:
                pass
            else:
                if kind == "ok":
                    succeed(*payload)
                else:
                    fail(reason)
            try:
                if win.winfo_exists():
                    win.after(120, poll)
            except Exception:
                pass

        account_btn.config(command=submit)
        acc_entry.focus()
        addr_entry.bind("<Return>", lambda e: acc_entry.focus())
        acc_entry.bind("<Return>", lambda e: pwd_entry.focus())
        pwd_entry.bind("<Return>", submit)
        win.protocol("WM_DELETE_WINDOW", win.destroy)
        win.after(120, poll)
        self.window.wait_window(win)

        if not state["rc"]:
            return None
        return state["account"], state["password"], state["rc"]

    def _await_login(self, rc, timeout=6.0):
        """在主线程同步等待登录结果：返回 ('ok','') 或 ('reject', 原因)"""
        end = time.time() + timeout
        while time.time() < end:
            m = rc.recv_json(0.2)
            if m is False:
                return "reject", "与服务端的连接已断开"
            if isinstance(m, dict):
                t = m.get("type")
                if t == "hello":
                    self.server_name = m.get("server_name", "")
                    self.server_port = m.get("server_port", self.port)
                elif t == "login_ok":
                    if m.get("server_name"):
                        self.server_name = m["server_name"]
                    if m.get("server_port"):
                        self.server_port = m["server_port"]
                    return "ok", ""
                if t == "login_rejected":
                    return "reject", m.get("reason", "登录被拒绝")
        return "reject", "登录超时，请确认服务端已启动"

    def _login_loop(self):
        """登录框内已完成账号校验（唯一性 / 密码）。
        成功返回 True；用户取消返回 False。"""
        got = self._login_dialog()
        if not got:
            return False
        acc, pwd, rc = got
        self.account = acc
        self.password = pwd
        self.rc = rc
        self.connected = True
        self._manual_close = False
        self._hist_keys = set()      # 新会话重新回放历史
        self.header.event_generate("<Configure>")
        server_tag = getattr(self, "server_name", "") or "{}:{}".format(self.host, self.port)
        self.window.title("VIVID 聊天实验室 - {} @ {}".format(self.account, server_tag))
        self.status_label.config(text="● 已连接", fg="#10B981")
        self.msg_entry.config(state="normal")
        self.send_btn.config(state="normal")
        self.burst_btn.config(state="normal")
        self.msg_entry.focus()
        threading.Thread(target=self.receive_messages, daemon=True).start()
        return True

    def connect(self):
        self._pending_sends = []
        try:
            self.setup_gui()
            if not self._login_loop():
                self.window.destroy()
                return
            self.window.mainloop()
        except Exception as e:
            # 界面/登录窗口阶段的异常单独提示，不再误报成"无法连接到服务器"
            try:
                messagebox.showerror("启动失败", "客户端启动出错：\n" + str(e), parent=self.window)
                self.window.destroy()
            except Exception:
                pass

    def receive_messages(self):
        """可靠接收 + 心跳掉线检测 + 自动重连"""
        while not self._manual_close:
            rc = self.rc
            if not rc:
                break
            while not self._manual_close and rc.is_alive():
                msg = rc.recv_json(timeout=1)
                if msg is False:
                    break
                if msg is None:
                    continue
                if isinstance(msg, dict):
                    self.window.after(0, self.handle_msg, msg)
            if self._manual_close:
                break
            # 连接断开 → 自动重连（保留账号）
            self.window.after(0, lambda: self.status_label.config(text="● 重连中…", fg="#F59E0B"))
            self._reconnect_loop()
            rc = self.rc
            if rc and rc.is_alive():
                self.window.after(0, lambda: self.status_label.config(text="● 已重连", fg="#10B981"))
                continue
            break
        self.window.after(0, lambda: self.status_label.config(text="● 已断开", fg="#EF4444"))

    def _reconnect_loop(self):
        """指数退避式自动重连，最多尝试 30 次"""
        self.reconnecting = True
        delay = 0.5
        for attempt in range(30):
            if self._manual_close:
                break
            time.sleep(delay)
            try:
                old = self.rc
                if old:
                    old.close()
                rc = self._establish()
                rc.send({"type": "login", "account": self.account,
                         "password": self.password, "register": False})
                # 补发掉线期间缓存的消息
                for obj in list(getattr(self, "_pending_sends", [])):
                    rc.send(obj)
                self._pending_sends = []
                self.reconnecting = False
                return
            except Exception:
                delay = min(delay * 1.5, 4.0)
        self.reconnecting = False

    def handle_msg(self, msg):
        t = msg.get("type")
        if t == "hello":
            return
        elif t == "login_ok":
            self.msg_entry.config(state="normal")
            self.send_btn.config(state="normal")
            self.burst_btn.config(state="normal")
            self.msg_entry.focus()
            return
        elif t == "login_rejected":
            # 注册重名 / 密码错误 / 账号不存在 / 已在线：停止重连，提示后退出
            self._manual_close = True
            self.connected = False
            reason = msg.get("reason", "登录被拒绝")
            self.window.after(0, lambda: messagebox.showerror(
                "登录失败", reason, parent=self.window))
            self.window.after(0, self.window.destroy)
            return
        elif t == "notice":
            self.notice(msg.get("content", ""))
            return
        elif t == "system":
            self.append_message("general", {"from": "系统", "content": msg.get("content", ""),
                                            "system": True, "time": msg.get("time", "")})
            return
        elif t == "sync":
            for f in msg.get("friends", []):
                self.friends[f["account"]] = f
                key = "p:" + f["account"]
                self.conversations.setdefault(key, {"type": "private", "name": f["account"], "msgs": []})
            for g in msg.get("groups", []):
                self.groups[g["id"]] = g
                key = "g:" + str(g["id"])
                self.conversations.setdefault(key, {"type": "group", "name": g.get("name", "群聊"), "msgs": []})
            self.refresh_list()
            return
        elif t == "hist_general":
            for m in msg.get("messages", []):
                sig = m.get("_mid") or (m.get("time"), m.get("from"), m.get("content"))
                if sig in self._hist_keys:
                    continue
                self._hist_keys.add(sig)
                self.conversations["general"]["msgs"].append(
                    {"from": m.get("from", "系统"), "content": m.get("content", ""),
                     "time": m.get("time", ""), "via": m.get("via", "")})
            self.render_messages()
            return
        elif t == "hist_private":
            key = "p:" + msg["key"].split("|")[0] if msg["key"].split("|")[0] != self.account else "p:" + msg["key"].split("|")[1]
            conv = self.conversations.setdefault(key, {"type": "private", "name": key[2:], "msgs": []})
            for m in msg.get("messages", []):
                sig = m.get("_mid") or (m.get("time"), m.get("from"), m.get("content"))
                if sig in self._hist_keys:
                    continue
                self._hist_keys.add(sig)
                conv["msgs"].append({"from": m.get("from", ""), "content": m.get("content", ""),
                                     "time": m.get("time", "")})
            if self.current == key:
                self.render_messages()
            return
        elif t == "hist_group":
            gid = msg["group_id"]
            key = "g:" + str(gid)
            conv = self.conversations.setdefault(key, {"type": "group", "name": self.groups.get(gid, {}).get("name", "群聊"), "msgs": []})
            for m in msg.get("messages", []):
                sig = m.get("_mid") or (m.get("time"), m.get("from"), m.get("content"))
                if sig in self._hist_keys:
                    continue
                self._hist_keys.add(sig)
                conv["msgs"].append({"from": m.get("from", ""), "content": m.get("content", ""),
                                     "time": m.get("time", "")})
            return
        elif t == "friend_request":
            self.friend_request_dialog(msg.get("from"), msg.get("nickname", msg.get("from")))
            return
        elif t == "friend_added":
            acc = msg.get("account")
            self.friends[acc] = {"account": acc, "nickname": msg.get("nickname", acc),
                                 "online": bool(msg.get("online", True)),
                                 "ip": msg.get("ip", ""), "port": msg.get("port", "")}
            self.conversations.setdefault("p:" + acc, {"type": "private", "name": acc, "msgs": []})
            self.refresh_list()
            return
        elif t == "group_invite":
            self.group_invite_dialog(msg.get("group_id"), msg.get("name", "群聊"), msg.get("from"))
            return
        elif t == "group_joined":
            g = self.groups.get(msg.get("group_id"))
            if g:
                g.setdefault("members", []).append(msg.get("account"))
            return
        elif t == "member_found":
            self.notice("找到成员：{}".format(msg.get("account")))
            return

        # 聊天消息路由
        if t == "chat":
            self.append_message("general", {"from": msg["from"], "content": msg["content"],
                                            "time": msg["time"], "via": msg.get("via", "")})
        elif t == "private":
            peer = msg["peer"] if msg.get("peer") != self.account else msg["from"]
            key = "p:" + peer
            if key not in self.conversations:
                self.conversations[key] = {"type": "private", "name": peer, "msgs": []}
                self.refresh_list()
            self.append_message(key, {"from": msg["from"], "content": msg["content"], "time": msg["time"]})
        elif t == "group_msg":
            gid = msg["group_id"]
            key = "g:" + str(gid)
            if key not in self.conversations:
                self.conversations[key] = {"type": "group", "name": msg.get("group_name", "群聊"), "msgs": []}
                self.refresh_list()
            self.append_message(key, {"from": msg["from"], "content": msg["content"], "time": msg["time"]})

    def _chat_packet(self, ctype, key, text):
        """按会话类型组装一条聊天帧；普通发送和连发共用，避免行为不一致"""
        if ctype == "private":
            return {"type": "private", "to": key[2:], "content": text}
        if ctype == "group":
            try:
                gid = int(key[2:])
            except ValueError:
                gid = 0
            return {"type": "group_msg", "group_id": gid, "content": text}
        return {"type": "chat", "content": text}

    def send_message(self):
        text = self.msg_entry.get().strip()
        if not text or not self.connected:
            return
        text = text.replace("\n", " ").replace("\r", " ")
        conv = self.conversations.get(self.current, {})
        ctype = conv.get("type", "general")
        self.send(self._chat_packet(ctype, self.current, text))
        self.msg_entry.delete(0, tk.END)

    # ---------- 连发（演示丢包 / 重传用） ----------
    def open_burst_dialog(self):
        """打开连发面板：一次投递多条消息，发送在后台线程做，界面不卡"""
        if not self.connected:
            return
        key = self.current
        conv = self.conversations.get(key, {})
        ctype = conv.get("type", "general")
        target = conv.get("name", "总聊天室")

        win = tk.Toplevel(self.window)
        win.title("连发测试")
        win.geometry("460x360")
        win.resizable(False, False)
        win.transient(self.window)
        win.configure(bg=self.bg_color)

        head = tk.Frame(win, bg="#06B6D4", height=52)
        head.pack(fill=tk.X)
        head.pack_propagate(False)
        tk.Label(head, text="连发测试 · " + target, font=("Microsoft YaHei", 13, "bold"),
                 bg="#06B6D4", fg="white").pack(side=tk.LEFT, padx=16)
        tk.Label(win, text="每行一条消息；只有一行时按下面的条数重复发送。",
                 font=("Microsoft YaHei", 10), bg=self.bg_color,
                 fg=self.text_muted, anchor="w").pack(fill=tk.X, padx=16, pady=(12, 4))

        txt = tk.Text(win, height=6, font=("Microsoft YaHei", 11), bg="#FFFFFF",
                      fg=self.text_main, relief=tk.FLAT, highlightbackground="#CBD5E1",
                      highlightthickness=1, wrap=tk.WORD)
        txt.pack(fill=tk.BOTH, expand=True, padx=16)
        txt.insert("1.0", "测试消息")

        cfg = tk.Frame(win, bg=self.bg_color)
        cfg.pack(fill=tk.X, padx=16, pady=10)
        tk.Label(cfg, text="条数", font=("Microsoft YaHei", 11), bg=self.bg_color,
                 fg=self.text_main).pack(side=tk.LEFT)
        count_var = tk.StringVar(value="8")
        tk.Spinbox(cfg, from_=1, to=100, textvariable=count_var, width=6,
                   font=("Microsoft YaHei", 11)).pack(side=tk.LEFT, padx=(6, 18))
        tk.Label(cfg, text="间隔(ms)", font=("Microsoft YaHei", 11), bg=self.bg_color,
                 fg=self.text_main).pack(side=tk.LEFT)
        gap_var = tk.StringVar(value="120")
        tk.Spinbox(cfg, from_=0, to=2000, textvariable=gap_var, width=7,
                   font=("Microsoft YaHei", 11)).pack(side=tk.LEFT, padx=(6, 0))

        progress = tk.StringVar(value="就绪")
        tk.Label(win, textvariable=progress, font=("Microsoft YaHei", 10), bg=self.bg_color,
                 fg=self.text_muted, anchor="w").pack(fill=tk.X, padx=16)

        btns = tk.Frame(win, bg=self.bg_color)
        btns.pack(fill=tk.X, padx=16, pady=12)

        def done(sent):
            progress.set("完成，共发送 {} 条".format(sent))
            start_btn.config(state="normal")
            stop_btn.config(state="disabled")

        def start():
            raw = txt.get("1.0", tk.END).strip()
            lines = [x.strip() for x in raw.splitlines() if x.strip()]
            if not lines:
                messagebox.showwarning("提示", "请先输入要发送的内容", parent=win)
                return
            try:
                count = max(1, min(100, int(count_var.get())))
                gap = max(0, min(2000, int(gap_var.get())))
            except ValueError:
                messagebox.showwarning("提示", "条数和间隔请填数字", parent=win)
                return
            if len(lines) > 1:
                count = 1   # 多行时每行就是一条，不再重复
            total = len(lines) * count
            self._burst_stop = False
            progress.set("发送中 0/{}".format(total))
            start_btn.config(state="disabled")
            stop_btn.config(state="normal")
            threading.Thread(target=self._burst_worker,
                             args=(lines, count, gap, ctype, key, total, progress, done),
                             daemon=True).start()

        def stop():
            self._burst_stop = True
            progress.set("正在停止…")

        start_btn = tk.Button(btns, text="开始连发", command=start,
                              font=("Microsoft YaHei", 11, "bold"), bg="#06B6D4", fg="white",
                              activebackground="#0891B2", activeforeground="white",
                              relief=tk.FLAT, padx=14, cursor="hand2")
        start_btn.pack(side=tk.RIGHT)
        stop_btn = tk.Button(btns, text="停止", command=stop, state="disabled",
                             font=("Microsoft YaHei", 11), bg="#EEF2F7", fg="#64748B",
                             relief=tk.FLAT, padx=14, cursor="hand2")
        stop_btn.pack(side=tk.RIGHT, padx=(0, 8))
        win.protocol("WM_DELETE_WINDOW", lambda: (setattr(self, "_burst_stop", True), win.destroy()))

    def _ui(self, callback, *args):
        """后台线程回主线程的统一入口；窗口已关时静默忽略"""
        try:
            self.window.after(0, callback, *args)
        except Exception:
            pass

    def _burst_worker(self, lines, count, gap, ctype, key, total, progress, done):
        """后台逐条发送；不碰任何 tkinter 控件，进度通过 after 回主线程"""
        sent = 0
        for _ in range(count):
            for text in lines:
                if self._burst_stop or self._manual_close:
                    break
                self.send(self._chat_packet(ctype, key, text))
                sent += 1
                self._ui(progress.set, "发送中 {}/{}".format(sent, total))
                if gap:
                    time.sleep(gap / 1000.0)
            if self._burst_stop or self._manual_close:
                break
        self._ui(done, sent)

    def on_closing(self):
        if messagebox.askokcancel("退出", "确定要离开聊天实验室吗？", parent=self.window):
            self._manual_close = True
            try:
                if self.rc:
                    self.rc.send({"type": "close"})
                    self.rc.close()
                if self.sock:
                    self.sock.close()
            except Exception:
                pass
            self.window.destroy()


if __name__ == "__main__":
    ChatClient().connect()
