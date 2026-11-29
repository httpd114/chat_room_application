@echo off
title 聊天室客户端 - 连接 5000
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe"
set "PYW=%LOCALAPPDATA%\Microsoft\WindowsApps\pythonw.exe"
set "PYTHONIOENCODING=gbk"
rem TLS加密演示: 去掉下一行行首的 rem 即开启(需与服务端同时开)
rem set "VIVID_TLS=1"
echo.
echo   ============================================================
echo      聊天室客户端  (本机)
echo   ============================================================
echo   本机网卡与 IP:
"%PY%" -c "import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect(('8.8.8.8',80)); print('     WLAN 当前IP : '+s.getsockname()[0]); print('     主机名 : '+socket.gethostname()); s.close()"
echo.
echo   端口       : 5000
echo   服务器地址 : 登录窗口默认自动填好, 本机直接点「进入聊天室」
echo                连不上时把上面那行当前 IP 或 127.0.0.1 填进去即可
echo   其他电脑   : 服务器地址填服务端电脑的 IP
echo   ============================================================
echo.
start "" "%PYW%" chatroom_client.py
echo   已打开聊天窗口, 本窗口可以关闭。
echo.
pause
