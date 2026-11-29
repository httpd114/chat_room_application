@echo off
title 聊天室服务端 - 端口 5000
cd /d "%~dp0"
rem 已加独占锁：若本端口已有服务端在跑，重复双击会直接拒绝并提示，不会多开抢端口
set "PY=%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe"
set "PYTHONIOENCODING=gbk"
rem AI 增强：已内置通义千问 qwen-plus，直接双击即启用；网络不可用会自动回落到本地引擎
set "VIVID_AI_API=https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
set "VIVID_AI_KEY=sk-ws-H.XDXDXXH.KqGN.MEUCIQD8PxqSqmhID28rWGX2NrOrIMfL-4rNOpn9CY6khbPdQAIgPdeeDvNLq3CspBL7NB3H66mYt2m15kmW9n9ejPVWNAE"
set "VIVID_AI_MODEL=qwen-plus"
rem 如需修改, 去掉下面几行前面的 rem 并改成自己的值
set "VIVID_SERVER_NAME=服务器A"
rem set "VIVID_ADMIN_USER=admin"
rem set "VIVID_ADMIN_PASS=vivid2026"
rem set "VIVID_PEER_SECRET=vivid-lab-2026"
rem TLS加密演示: 去掉下一行行首的 rem 即开启(证书在 certs/;客户端也要同时开)
rem set "VIVID_TLS=1"
rem 故障注入演示: 去掉 rem 后, 首次发送会随机丢弃该比例数据帧, 由 ACK 超时重传补发
rem set "VIVID_LOSS=0.3"
rem set "VIVID_DELAY=0.15"
rem set "VIVID_CORRUPT=0.3"
rem set "VIVID_DUP=0.3"
echo.
echo   ============================================================
echo      聊天室服务端  (本机)
echo   ============================================================
echo   本机网卡与 IP:
"%PY%" -c "import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect(('8.8.8.8',80)); print('     WLAN 当前IP : '+s.getsockname()[0]); print('     主机名 : '+socket.gethostname()); s.close()"
echo.
echo   服务端监听 : 0.0.0.0:5000  (所有网卡)
echo   互联端口   : 5001  (服务器之间 gossip 同步, 需相同口令)
echo   Web 监控台 : http://localhost:8000
echo   监控台登录 : admin / vivid2026  (登录后查看历史与高峰时段)
echo   数据库文件 : vivid_chat_5000.db  (重启后历史仍在)
echo   聊天账号   : 首次进入选「注册新账号」设密码, 名字永久唯一不能重名
echo.
echo   网络特性 : 帧协议+CRC32 / 序列号+ACK / 超时重传 / 心跳 / 去重
echo              TLS可选 / 多服务器互联口令校验 / SQLite持久化
echo   客户端连进来时, 下方会显示对方的 IP 和端口
echo   ============================================================
echo.
"%PY%" chatroom_server.py
echo.
echo   服务端已停止。
pause
