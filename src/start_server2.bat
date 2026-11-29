@echo off
title 第二台服务器 - 端口 6000
cd /d "%~dp0"
rem 已加独占锁：若本端口已有服务端在跑，重复双击会直接拒绝并提示，不会多开抢端口
set "PY=%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe"
set "PYTHONIOENCODING=gbk"
rem 第二台服务器：聊天端口 6000，互联端口 6001，Web 监控台 8001
rem 主动连接第一台服务器的互联端口 5001（填对方的 IP:互联端口）
set "VIVID_PORT=6000"
set "VIVID_WEB_PORT=8001"
set "VIVID_PEERS=127.0.0.1:5001"
set "VIVID_SERVER_NAME=服务器B"
rem 两台共享口令必须一致，默认 vivid-lab-2026；如需修改，两台都要改
rem set "VIVID_PEER_SECRET=vivid-lab-2026"
rem TLS加密演示: 双服互联必须两台服务端同时开启,否则 A/B 连不上
rem set "VIVID_TLS=1"
echo.
echo   ============================================================
echo      第二台服务器  (单机双服互联演示)
echo   ============================================================
echo   聊天服务 : 0.0.0.0:6000
echo   互联端口 : 6001  (与第一台的 5001 建立 gossip 链路)
echo   互联目标 : 127.0.0.1:5001  (第一台服务器)
echo   Web 监控 : http://localhost:8001
echo   数据库   : vivid_chat_6000.db
echo.
echo   口令校验 : 两台 VIVID_PEER_SECRET 必须一致, 否则日志出现 AUTH-FAIL 并拒绝互联
echo   客户端连第二台时, 服务器地址填 127.0.0.1:6000
echo   ============================================================
echo.
"%PY%" chatroom_server.py
echo.
echo   服务器已停止
pause
