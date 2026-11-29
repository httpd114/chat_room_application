> ## 📘 网络课程设计说明（先看这里）
>
> 本项目在聊天室基础上实现了一套完整的**应用层网络协议栈**，网络层面的设计、原理与答辩要点见 **[网络设计说明.md](网络设计说明.md)**。
>
> **网络特性一览**：自定义帧协议（16 字节头 + 长度前缀解决粘包）· CRC32 检错 · 序列号 + ACK + 超时重传 + 接收端去重 · 心跳保活与自动重连 · 多服务器 gossip 互联（全局消息 ID 防环 + 互联口令校验）· TLS 1.3 加密 · Web 网络可视化监控台（拓扑图 / RTT 曲线 / 事件日志）· SQLite 持久化（上线记录 / 消息历史 / 高峰时段统计）· 监控台登录鉴权。
>
> **快速启动（Windows 双击即可）**：
> 1. 双击 `start_server.bat` 启动服务端
> 2. 双击 `start_client.bat`（可多开，不同账号）进入聊天室
> 3. 客户端输入框右侧有「连发」按钮：可设条数与间隔，一次投递多条消息（每行一条不同内容）；配合监控台故障注入栏可演示丢包重传、CRC 检错和重复帧去重；普通发送仍是回车或「发送」
> 4. 浏览器打开 `http://localhost:8000`，用 `admin` / `vivid2026` 登录监控台
> 5. 在「数据库历史归档」查看谁在何时加入、发了什么消息、高峰时段图表，并可按类型/时间/关键词筛选、导出 CSV
>
> **账号 = 名字 + 密码，永久唯一**：首次进入点「注册新账号」设置密码，之后用账号 + 密码登录。名字一旦注册就永久归属，别人（即使你下线或服务端重启）都无法再用同名注册；密码用 PBKDF2 加盐哈希存库，不保存明文。断线重连自动用保存的密码重新登录。老账号初始密码 = 账号名本身。
> **数据持久化**：每次启动会在脚本目录生成 `vivid_chat_5000.db`（按端口区分），服务重启后历史记录和账号归属仍在。
> **修改管理员密码 / 互联口令**：设置环境变量 `VIVID_ADMIN_USER`、`VIVID_ADMIN_PASS`、`VIVID_PEER_SECRET`（多台服务器需一致）。
> **加密演示**：在 `start_server.bat` 和 `start_client.bat` 里同时取消 `rem set "VIVID_TLS=1"` 的注释（双服互联时 `start_server2.bat` 也要取消），重启后生效；证书在 `certs/`。
> **多服务器演示**：用环境变量 `VIVID_PORT` / `VIVID_PEERS` 启动多个服务端，详见网络设计说明文档。
> **AI 网络分析助手（监控台）**：在「AI 网络分析助手」面板可直接提问，支持事件解读（如 `解释 RETRANS`）、自然语言查历史（谁发言最多 / 高峰时段 / 私聊多少条）、异常诊断。默认本地引擎、断网可用；如需 LLM 润色，在启动服务端前设置 `VIVID_AI_API`（OpenAI 兼容 chat/completions 地址）、`VIVID_AI_KEY`、`VIVID_AI_MODEL`，API 不可用时自动回落到本地答案。

# Python Chat Room Application 🗨️

[![Python Version](https://img.shields.io/badge/python-3.6%2B-blue)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)

A modern, real-time chat room application built with Python's socket programming and Tkinter GUI. This application enables multiple clients to connect to a central server and exchange messages in a group chat environment.

## 🖥️ System Requirements

- Any operating system (Windows, macOS, Linux)
- Minimum 512MB RAM
- 50MB free disk space
- Display resolution: 1024x768 or higher

## ✨ Features

### Core Features

- Real-time group chat functionality with multi-client support
- Modern Graphical User Interface (GUI) built with Tkinter
- User name input dialog on startup with validation
- Graceful client disconnection handling
- Server broadcast messaging system
- Graceful server shutdown with client notifications
- Automatic port cleanup and reuse
- Robust error handling and process management

### GUI Features 🎨

- Clean and intuitive chat window interface
- Dedicated Quit button with confirmation dialog
- Scrollable message history with automatic scrolling
- Full-width message input field with Enter key support
- Dynamic window title showing current user's name
- Proper window closing handling with cleanup
- Error handling with user-friendly message boxes
- Resizable window support for better UX

### Process Management 🔄

- Automatic cleanup of zombie processes
- Port availability checking
- Process monitoring and status tracking
- Graceful shutdown of all components
- Comprehensive error handling

## 🚀 Quick Start

### Prerequisites

- Python 3.6 or higher
- No external dependencies required! (Uses Python standard library)

### Installation

1. Clone the repository:

```bash
git clone https://github.com/shabbirshuvo/chat_room_application.git
cd chat_room_application
```

2. (Optional) Create and activate a virtual environment:

```bash
# Windows
python -m venv venv
.\venv\Scripts\activate

# Linux/Mac
python3 -m venv venv
source venv/bin/activate
```

## 🎮 Usage

### Option 1: Quick Demo (Recommended)

Run the demo script to automatically start a server and two clients with random names:

```bash
python run_demo.py
```

This will:

- Start the chat server
- Launch two chat clients with unique random names
- Open GUI windows for both clients
- Enable chat between the clients
- Handle client closures gracefully
- Clean up processes automatically

### Option 2: Manual Setup

1. Start the server:

```bash
python chatroom_server.py
```

2. In separate terminal windows, start multiple clients:

```bash
python chatroom_client.py
```

3. For each client:
   - Enter your name when prompted
   - Start chatting in the GUI window
   - Use the Quit button or close window to exit

## 🔧 Technical Details

### Server Features

- Listens on `0.0.0.0:5000` (LAN clients can connect) with reliable frame channel
- Web monitoring console on port 8000 with login protection
- SQLite database persists join events and every message across restarts
- Handles multiple simultaneous client connections using threads
- Implements automatic socket cleanup and port reuse
- Graceful shutdown with client notifications
- Robust error handling and recovery

### Client Features

- GUI-based interface using Tkinter
- Automatic name validation
- Real-time message updates
- Connection status monitoring
- Graceful disconnection handling
- Error recovery and reconnection attempts

### Process Management 🔄

- Automatic cleanup of zombie processes
- Port availability checking
- Process monitoring and status tracking
- Graceful shutdown of all components
- Comprehensive error handling

## 📁 Project Structure

```
chat_room_application/
├── chatroom_server.py  # 服务端：业务 / gossip / Web API / 登录鉴权
├── chatroom_client.py  # 客户端 GUI：可靠收发 / 心跳 / 自动重连
├── netcore.py          # 帧协议、CRC、ACK 重传、去重、心跳、RTT 统计
├── dbstore.py          # SQLite 持久化：历史消息、加入事件、活跃度统计
├── dashboard.py        # 监控台页面：登录、实时拓扑、历史图表与表格
├── start_server.bat    # 服务端启动（含数据库与管理员提示）
├── start_client.bat    # 客户端启动
├── certs/              # TLS 自签证书
├── run_demo.py         # 快速演示脚本
├── requirements.txt    # 仅标准库，无第三方依赖
├── LICENSE
└── README.md
```

## 🚫 Common Issues and Solutions

1. Port Already in Use 🔌

   - The application will automatically attempt to clean up and retry
   - If that fails, manually kill Python processes:

     ```bash
     # Windows
     taskkill /F /IM python.exe

     # Linux/Mac
     pkill -f python
     ```

2. Client Connection Issues 🌐

   - Ensure the server is running first
   - Check if the port is not blocked by firewall
   - Try restarting the application

3. Process Cleanup 🧹

   - The demo script handles cleanup automatically
   - For manual cleanup, use the commands above
   - Wait a few seconds between stopping and starting

## ✉️ Contact

For any questions or feedback, feel free to reach out:

- Email: your.email@example.com (optional)
- LinkedIn: [Your LinkedIn](https://linkedin.com/in/yourusername) (optional)

## 🤝 Contributing

Contributions are welcome! Here's how you can help:

1. Fork the repository
2. Create a new branch (`git checkout -b feature/improvement`)
3. Make your changes
4. Commit your changes (`git commit -am 'Add new feature'`)
5. Push to the branch (`git push origin feature/improvement`)
6. Create a Pull Request

## 📝 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 👤 Author

**Shabbir Shuvo**

- GitHub: [@shabbirshuvo](https://github.com/shabbirshuvo)

## 🌟 Show your support

Give a ⭐️ if this project helped you!
