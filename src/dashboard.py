# -*- coding: utf-8 -*-
"""带登录鉴权的历史统计 + 网络可视化监控台（VIVID 明亮风格）"""

DASHBOARD_HTML = r'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>VIVID 聊天室 · 网络与历史监控台</title>
<style>
  *{box-sizing:border-box;margin:0;padding:0}
  body{font-family:"Microsoft YaHei",sans-serif;background:#F8FAFC;color:#1E293B;min-height:100vh}
  header{background:linear-gradient(90deg,#8B5CF6 0%,#EC4899 55%,#F59E0B 100%);padding:18px 34px;color:#fff;box-shadow:0 4px 18px rgba(139,92,246,.25);display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}
  header h1{font-size:24px;font-weight:800;letter-spacing:.5px}
  header p{font-size:13px;font-weight:600;opacity:.95;margin-top:4px}
  .live{display:inline-block;width:9px;height:9px;border-radius:50%;background:#22C55E;margin-right:8px;animation:pulse 1.4s infinite}
  @keyframes pulse{0%,100%{opacity:1}50%{opacity:.35}}
  .who{display:flex;align-items:center;gap:10px;font-size:13px;font-weight:800}
  .who button{background:rgba(255,255,255,.22);color:#fff;border:1px solid rgba(255,255,255,.45);padding:6px 14px;border-radius:9px;font-weight:800;font-size:12px;cursor:pointer}
  .who button:hover{background:rgba(255,255,255,.35)}
  main{max-width:1500px;margin:0 auto;padding:22px 30px 60px}
  .cards{display:grid;grid-template-columns:repeat(8,1fr);gap:13px;margin-bottom:16px}
  .db-cards{display:grid;grid-template-columns:repeat(4,1fr);gap:13px;margin-bottom:18px}
  .card{background:#fff;border-radius:14px;padding:14px;box-shadow:0 6px 20px rgba(15,23,42,.06);border:1px solid #EEF2F7;position:relative;overflow:hidden}
  .card::before{content:"";position:absolute;left:0;top:0;bottom:0;width:4px}
  .card.c1::before{background:linear-gradient(#8B5CF6,#EC4899)} .card.c2::before{background:linear-gradient(#06B6D4,#4F46E5)}
  .card.c3::before{background:linear-gradient(#F59E0B,#EC4899)} .card.c4::before{background:linear-gradient(#10B981,#059669)}
  .card.c5::before{background:linear-gradient(#3B82F6,#8B5CF6)} .card.c6::before{background:linear-gradient(#EF4444,#F59E0B)}
  .card.c7::before{background:linear-gradient(#14B8A6,#6366F1)} .card.c8::before{background:linear-gradient(#A855F7,#EC4899)}
  .card.d1::before{background:linear-gradient(#8B5CF6,#6366F1)} .card.d2::before{background:linear-gradient(#EC4899,#F59E0B)}
  .card.d3::before{background:linear-gradient(#06B6D4,#10B981)} .card.d4::before{background:linear-gradient(#4F46E5,#8B5CF6)}
  .card .label{font-size:11px;font-weight:700;color:#64748B;white-space:nowrap}
  .card .num{font-size:29px;font-weight:800;margin-top:5px;line-height:1}
  .card .unit{font-size:12px;font-weight:700;color:#94A3B8;margin-left:2px}
  .sec-title{font-size:14px;font-weight:800;color:#475569;margin:4px 0 10px;display:flex;align-items:center;gap:8px}
  .sec-title::before{content:"";width:5px;height:16px;border-radius:3px;background:linear-gradient(#8B5CF6,#EC4899)}
  .simbar{display:flex;align-items:center;gap:9px;flex-wrap:wrap;background:#fff;border:1px solid #EEF2F7;border-radius:12px;padding:10px 16px;margin-bottom:16px;box-shadow:0 4px 14px rgba(15,23,42,.04)}
  .simbar .st{font-size:12px;font-weight:800;color:#7C3AED;white-space:nowrap}
  .simbar select{border:1px solid #E2E8F0;border-radius:8px;padding:6px 9px;font-size:11px;font-weight:700;font-family:inherit;background:#fff;color:#334155;outline:none}
  .simbar .btn{padding:7px 13px;font-size:11px}
  .simbar .sv{font-size:11px;font-weight:800;color:#475569;margin-left:4px}
  .simbar .hint{font-size:10.5px;font-weight:600;color:#94A3B8;margin-left:auto}
  .grid{display:grid;grid-template-columns:1.02fr .96fr 1fr;gap:14px;align-items:stretch;height:470px;margin-bottom:20px}
  .col{display:flex;flex-direction:column;align-items:stretch;gap:14px;min-width:0;min-height:0;height:100%;padding:0;overflow:hidden}
  .panel{background:#fff;border-radius:16px;box-shadow:0 6px 20px rgba(15,23,42,.06);border:1px solid #EEF2F7;overflow:hidden;display:flex;flex-direction:column;flex:0 0 auto;min-height:0;min-width:0;width:100%;max-width:100%;align-self:stretch;box-sizing:border-box}
  .panel.fill{flex:1 1 auto}
  .col > .panel{flex:1 1 0;width:100%;max-width:100%;margin:0}
  .col > .panel.fixed{flex:0 0 auto}
  .col > .panel.topo-p{flex:1.32 1 0}
  .col > .panel.rtt-p{flex:1 1 0}
  #members{max-height:166px}
  .col.evcol > .panel.evlog{flex:1.45 1 0}
  .col.evcol > .panel.effp{flex:1.1 1 0}
  .panel h2{font-size:13px;font-weight:800;padding:12px 18px;color:#fff;background:linear-gradient(90deg,#8B5CF6,#EC4899);display:flex;align-items:center;gap:8px;flex:0 0 auto}
  .panel.green h2{background:linear-gradient(90deg,#06B6D4,#10B981)}
  .panel.blue h2{background:linear-gradient(90deg,#06B6D4,#4F46E5)}
  .panel.amber h2{background:linear-gradient(90deg,#F59E0B,#EC4899)}
  .panel h2 .cnt{margin-left:auto;font-size:11px;font-weight:800;background:rgba(255,255,255,.25);padding:2px 10px;border-radius:20px}
  .pbody{flex:1 1 auto;min-height:0;display:flex;flex-direction:column}
  .scroll{flex:1 1 auto;min-height:0;overflow-y:auto;padding-bottom:4px}
  #topo{width:100%;height:236px;display:block;background:radial-gradient(circle at 50% 46%,#FBF9FF 0%,#fff 62%)}
  #rtt{width:100%;height:126px;display:block}
  .member{display:flex;align-items:center;gap:11px;padding:10px 16px;border-bottom:1px solid #F1F5F9}
  .member:last-child{border-bottom:none}
  .avatar{width:34px;height:34px;border-radius:10px;flex:0 0 auto;display:flex;align-items:center;justify-content:center;color:#fff;font-weight:800;font-size:15px}
  .m-info{flex:1;min-width:0} .m-name{font-size:12.5px;font-weight:800;white-space:nowrap;overflow:hidden;text-overflow:ellipsis} .m-meta{font-size:11px;font-weight:600;color:#64748B;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .m-time{font-size:10px;font-weight:700;color:#94A3B8;white-space:nowrap;text-align:right}
  .dot{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:5px}
  .dot.on{background:#22C55E} .dot.off{background:#CBD5E1}
  .msg-list{padding:2px 0}
  .msg{padding:9px 16px;border-bottom:1px solid #F8FAFC} .msg:last-child{border-bottom:none}
  .msg-head{display:flex;align-items:center;gap:8px} .msg-time{font-size:10px;font-weight:700;color:#94A3B8}
  .msg-name{font-size:11px;font-weight:800}
  .msg-text{font-size:12px;font-weight:600;color:#334155;margin-top:4px;padding:6px 10px;background:#F8FAFC;border-radius:9px;display:inline-block;max-width:100%;word-break:break-word}
  .ev-list{padding:2px 0;font-family:Consolas,monospace;overflow-x:hidden}
  .ev{padding:9px 14px;font-size:11.5px;border-bottom:1px solid #F8FAFC;display:flex;gap:7px;align-items:center;min-width:0}
  .ev-t{color:#94A3B8;white-space:nowrap}
  .tag{font-size:10px;font-weight:800;padding:1px 7px;border-radius:5px;color:#fff;white-space:nowrap;flex:0 0 auto}
  .ev-msg{color:#475569;word-break:break-all;flex:1 1 auto;min-width:0}
  .ev-foot{flex:0 0 auto;border-top:1px solid #F1F5F9;background:#FCFDFE;padding:9px 12px;display:flex;gap:6px;flex-wrap:wrap;font-family:inherit}
  .ev-foot .k{background:#F1F5F9;border-radius:20px;padding:3px 9px;font-size:10px;font-weight:800;color:#64748B}
  .eff{flex:1 1 auto;min-height:0;display:grid;grid-template-columns:1fr 1fr;grid-template-rows:repeat(3,minmax(0,1fr));gap:7px;padding:7px 10px;height:100%}
  .eff-cell{background:#FCFDFE;border:1px solid #EEF2F7;border-radius:10px;padding:4px 9px;display:flex;flex-direction:column;justify-content:center;min-height:0;min-width:0;overflow:hidden}
  .eff-cell .k{font-size:10px;font-weight:800;color:#94A3B8;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;line-height:1.15}
  .eff-cell .v{font-size:16px;font-weight:800;margin-top:1px;line-height:1.15}
  .empty{padding:26px 20px;text-align:center;color:#94A3B8;font-size:12px;font-weight:600;line-height:1.7}
  .empty b{display:block;font-size:12.5px;color:#64748B;margin-bottom:3px}
  .empty span{font-weight:600;color:#A8B4C4}
  .charts{display:grid;grid-template-columns:1fr 1fr;gap:18px;padding:14px 18px}
  .chart-box{background:#FCFDFE;border:1px solid #EEF2F7;border-radius:12px;padding:10px 8px}
  .chart-box h3{font-size:12px;font-weight:800;color:#475569;margin-bottom:4px;padding-left:6px}
  .chart{width:100%;height:210px;display:block}
  .legend{font-size:10px;font-weight:700;color:#64748B;padding:0 6px 4px;display:flex;gap:14px}
  .legend i{display:inline-block;width:9px;height:9px;border-radius:3px;margin-right:4px}
  .peak{padding:0 18px 14px;font-size:12px;font-weight:700;color:#475569}
  .peak b{color:#EC4899;font-size:16px}
  .toolbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;padding:12px 18px;background:#F8FAFC;border-bottom:1px solid #EEF2F7}
  .toolbar select,.toolbar input{border:1px solid #E2E8F0;border-radius:8px;padding:7px 10px;font-size:12px;font-weight:600;font-family:inherit;background:#fff;color:#334155}
  .btn{background:linear-gradient(90deg,#8B5CF6,#EC4899);color:#fff;border:none;border-radius:8px;padding:8px 15px;font-size:12px;font-weight:800;cursor:pointer;font-family:inherit}
  .btn.ghost{background:#fff;color:#7C3AED;border:1px solid #DDD6FE}
  .tabs{display:flex;gap:6px;padding:10px 18px;border-bottom:1px solid #F1F5F9;flex-wrap:wrap}
  .tab{border:none;background:#F1F5F9;color:#64748B;border-radius:20px;padding:6px 14px;font-size:11px;font-weight:800;cursor:pointer;font-family:inherit}
  .tab.active{background:linear-gradient(90deg,#8B5CF6,#EC4899);color:#fff}
  .table-wrap{overflow:auto;max-height:520px}
  table{width:100%;border-collapse:collapse;font-size:12px}
  th{background:#F8FAFC;color:#64748B;font-weight:800;text-align:left;padding:9px 12px;position:sticky;top:0;border-bottom:1px solid #E2E8F0;white-space:nowrap}
  td{padding:9px 12px;border-bottom:1px solid #F1F5F9;font-weight:600;color:#334155;vertical-align:top}
  tr:hover td{background:#FAF5FF}
  .pill{font-size:10px;font-weight:800;color:#fff;padding:2px 8px;border-radius:12px;white-space:nowrap}
  .pager{display:flex;align-items:center;justify-content:space-between;padding:10px 18px;font-size:11px;font-weight:700;color:#64748B;background:#FCFDFE}
  .pager button{background:#fff;border:1px solid #E2E8F0;border-radius:8px;padding:5px 12px;font-size:11px;font-weight:800;color:#7C3AED;cursor:pointer;font-family:inherit}
  .ai-panel{margin-bottom:20px;border:1px solid #DDD6FE;background:#fff;border-radius:16px;box-shadow:0 6px 20px rgba(124,58,237,.08);overflow:hidden}
  .ai-panel h2{background:linear-gradient(90deg,#6D28D9,#8B5CF6,#EC4899)}
  .ai-status{font-size:10px;font-weight:800;background:rgba(255,255,255,.25);padding:2px 10px;border-radius:20px}
  .ai-body{padding:14px 18px;display:grid;grid-template-columns:1fr 1.15fr;gap:14px}
  .ai-chips{display:flex;flex-wrap:wrap;gap:7px;margin-bottom:10px}
  .ai-chip{border:1px solid #DDD6FE;background:#FAF5FF;color:#6D28D9;border-radius:20px;padding:5px 11px;font-size:11px;font-weight:800;cursor:pointer;font-family:inherit}
  .ai-chip:hover{background:#EDE9FE}
  .ai-input-row{display:flex;gap:7px}
  .ai-input-row input{flex:1;border:1px solid #E2E8F0;border-radius:9px;padding:9px 11px;font-size:12px;font-family:inherit;outline:none;min-width:0}
  .ai-input-row input:focus{border-color:#8B5CF6;box-shadow:0 0 0 3px rgba(139,92,246,.12)}
  .ai-answer{margin-top:10px;background:#FAF5FF;border:1px solid #EDE9FE;border-radius:11px;padding:12px 14px;font-size:12px;font-weight:600;color:#475569;line-height:1.75;white-space:pre-wrap;word-break:break-word;min-height:56px;max-height:220px;overflow-y:auto}
  .ai-answer.busy{color:#94A3B8}
  .ai-answer .src{display:inline-block;margin-top:8px;font-size:10px;font-weight:800;color:#7C3AED;background:#EDE9FE;border-radius:20px;padding:2px 9px}
  .diag-list{display:grid;grid-template-columns:1fr 1fr;gap:8px;align-content:start}
  .diag-item{border-radius:10px;padding:9px 11px;border:1px solid #E2E8F7;background:#FCFDFE}
  .diag-item .dt{font-size:12px;font-weight:800;margin-bottom:3px}
  .diag-item .dx{font-size:11px;font-weight:600;color:#64748B;line-height:1.6}
  .diag-item.ok{border-color:#A7F3D0;background:#F0FDF4} .diag-item.ok .dt{color:#047857}
  .diag-item.info{border-color:#BFDBFE;background:#EFF6FF} .diag-item.info .dt{color:#1D4ED8}
  .diag-item.warn{border-color:#FDE68A;background:#FFFBEB} .diag-item.warn .dt{color:#B45309}
  .diag-item.danger{border-color:#FECACA;background:#FEF2F2} .diag-item.danger .dt{color:#B91C1C}
  @media(max-width:980px){.ai-body{grid-template-columns:1fr}.diag-list{grid-template-columns:1fr}}
  footer{text-align:center;font-size:12px;font-weight:600;color:#94A3B8;padding:8px 0 26px}
  .login-mask{position:fixed;inset:0;z-index:99;display:flex;align-items:center;justify-content:center;background:linear-gradient(135deg,rgba(139,92,246,.96),rgba(236,72,153,.92),rgba(245,158,11,.9))}
  .login-mask.hidden{display:none}
  .login-box{background:#fff;border-radius:22px;padding:36px 40px;width:370px;box-shadow:0 24px 60px rgba(76,29,149,.32)}
  .login-box h2{font-size:23px;font-weight:800;color:#7C3AED;margin-bottom:6px}
  .login-box p{font-size:12px;font-weight:600;color:#64748B;margin-bottom:22px}
  .login-box label{display:block;font-size:12px;font-weight:800;color:#475569;margin:12px 0 5px}
  .login-box input{width:100%;border:1px solid #E2E8F0;border-radius:10px;padding:11px 12px;font-size:14px;font-family:inherit;outline:none}
  .login-box input:focus{border-color:#8B5CF6;box-shadow:0 0 0 3px rgba(139,92,246,.14)}
  .login-box .btn{width:100%;margin-top:20px;padding:11px;font-size:14px}
  .login-err{color:#EF4444;font-size:12px;font-weight:700;min-height:18px;margin-top:10px}
  /* 窄屏：单列堆叠，卡片按内容高度排布（必须放在最后，避免被上面的基础规则覆盖） */
  @media(max-width:980px){
    .grid{grid-template-columns:1fr;height:auto;max-width:740px;margin:0 auto 20px}
    .col{height:auto;overflow:visible}
    .col > .panel,.col > .panel.fixed,.col > .panel.topo-p,.col > .panel.rtt-p,.col.evcol > .panel.evlog,.col.evcol > .panel.effp{flex:0 0 auto}
    #topo{height:260px}
    #members{max-height:none}
    #messages{max-height:320px}
    #events{min-height:240px;max-height:360px}
    .eff{grid-template-rows:repeat(3,minmax(48px,1fr))}
  }
</style>
</head>
<body>
<div id="login" class="login-mask">
  <form class="login-box" id="loginForm">
    <h2>监控台登录</h2>
    <p>多服务器互联已启用，历史数据仅管理员可见</p>
    <label>管理员账号</label>
    <input id="lgUser" autocomplete="username" value="admin" autofocus>
    <label>登录密码</label>
    <input id="lgPass" type="password" autocomplete="current-password" value="vivid2026">
    <span style="font-size:11px;font-weight:600;color:#94A3B8">默认密码已填好，可直接点「进入监控台」</span>
    <div class="login-err" id="lgErr"></div>
    <button class="btn" type="submit">进入监控台</button>
  </form>
</div>
<header>
  <div>
    <h1><span class="live"></span>VIVID 聊天室 · 网络与历史监控台</h1>
    <p>可靠帧协议 · CRC32 · ACK 重传 · 心跳 · TLS · 多服务器互联 　|　<span id="clock"></span></p>
  </div>
  <div class="who">管理员：<span id="user">-</span><button id="logout">退出登录</button></div>
</header>
<main>
  <div class="sec-title">实时网络状态</div>
  <div class="simbar">
    <span class="st">故障注入演示</span>
    <select id="simLoss">
      <option value="0">不丢包（正常）</option>
      <option value="0.1">丢包 10%</option>
      <option value="0.3">丢包 30%</option>
      <option value="0.5">丢包 50%</option>
      <option value="0.8">丢包 80%</option>
    </select>
    <select id="simDelay">
      <option value="0">无延迟</option>
      <option value="0.15">延迟 150ms</option>
      <option value="0.3">延迟 300ms</option>
    </select>
    <select id="simCorrupt">
      <option value="0">CRC 正常</option>
      <option value="0.1">CRC 损坏 10%</option>
      <option value="0.3">CRC 损坏 30%</option>
      <option value="0.5">CRC 损坏 50%</option>
    </select>
    <select id="simDup">
      <option value="0">不重复</option>
      <option value="0.1">重复 10%</option>
      <option value="0.3">重复 30%</option>
      <option value="0.5">重复 50%</option>
    </select>
    <button class="btn" id="simApply">应用</button>
    <button class="btn ghost" id="simReset">恢复正常</button>
    <span class="sv" id="simState">当前：丢包 0% · 延迟 0ms · CRC 0% · 重复 0%</span>
    <span class="hint">应用后连发几条：丢包→重传，CRC→检错，重复→去重</span>
  </div>
  <div class="cards">
    <div class="card c1"><div class="label">在线人数</div><div class="num" id="s-online">0</div></div>
    <div class="card c2"><div class="label">累计连接</div><div class="num" id="s-total">0</div></div>
    <div class="card c3"><div class="label">总群发言</div><div class="num" id="s-msg">0</div></div>
    <div class="card c4"><div class="label">收发帧数</div><div class="num" id="s-frames">0</div></div>
    <div class="card c5"><div class="label">重传次数</div><div class="num" id="s-retrans">0</div></div>
    <div class="card c6"><div class="label">模拟丢包</div><div class="num" id="s-lost">0</div></div>
    <div class="card c7"><div class="label">平均 RTT</div><div class="num" id="s-rtt">0<span class="unit">ms</span></div></div>
    <div class="card c8"><div class="label">服务器节点</div><div class="num" id="s-servers">1</div></div>
  </div>
  <div class="grid">
    <div class="col">
      <div class="panel topo-p"><h2>网络拓扑 <span class="cnt" id="topo-cnt">实时</span></h2>
        <div class="pbody"><svg id="topo" viewBox="0 0 430 300" preserveAspectRatio="xMidYMid meet"></svg></div>
      </div>
      <div class="panel green rtt-p"><h2>RTT 延迟曲线 <span class="cnt">最近 40 帧</span></h2>
        <div class="pbody"><svg id="rtt" viewBox="0 0 430 130" preserveAspectRatio="none"></svg></div>
      </div>
    </div>
    <div class="col">
      <div class="panel blue fixed"><h2>在线成员 <span class="cnt" id="m-cnt">0 人</span></h2>
        <div class="scroll" id="members"></div>
      </div>
      <div class="panel amber fill"><h2>总群发言 <span class="cnt" id="h-cnt">0 条</span></h2>
        <div class="scroll msg-list" id="messages"></div>
      </div>
    </div>
    <div class="col evcol">
      <div class="panel evlog"><h2>协议事件日志 <span class="cnt" id="e-cnt">0 条</span></h2>
        <div class="scroll ev-list" id="events"></div>
        <div class="ev-foot" id="evFoot"></div>
      </div>
      <div class="panel effp"><h2>协议效率 <span class="cnt">实时</span></h2>
        <div class="eff" id="effBox"></div>
      </div>
    </div>
  </div>

  <div class="panel ai-panel">
    <h2>AI 网络分析助手 <span class="ai-status" id="aiStatus">引擎检测中…</span></h2>
    <div class="ai-body">
      <div>
        <div class="ai-chips">
          <button class="ai-chip" data-q="解释 RETRANS">解释 RETRANS</button>
          <button class="ai-chip" data-q="解释 CRC-ERR">解释 CRC-ERR</button>
          <button class="ai-chip" data-q="谁发言最多">谁发言最多</button>
          <button class="ai-chip" data-q="高峰时段">高峰时段</button>
          <button class="ai-chip" data-q="重传和丢包统计">重传和丢包统计</button>
          <button class="ai-chip" data-q="当前网络有异常吗">异常诊断</button>
        </div>
        <div class="ai-input-row">
          <input id="aiQ" placeholder="输入问题，例如：谁发言最多 / 解释 GOSSIP / 当前网络有异常吗">
          <button class="btn" id="aiAsk">提问</button>
        </div>
        <div class="ai-answer" id="aiAnswer"> AI 助手已就绪。点上面的快捷问题，或直接输入自然语言提问——事件解读、历史查询、异常诊断都能回答。</div>
      </div>
      <div class="diag-list" id="diagList"><div class="diag-item info"><div class="dt">正在生成诊断…</div></div></div>
    </div>
  </div>

  <div class="sec-title">数据库历史归档（服务重启不丢失）</div>
  <div class="db-cards">
    <div class="card d1"><div class="label">历史消息总数</div><div class="num" id="d-msg">0</div></div>
    <div class="card d2"><div class="label">累计加入次数</div><div class="num" id="d-join">0</div></div>
    <div class="card d3"><div class="label">注册账号</div><div class="num" id="d-user">0</div></div>
    <div class="card d4"><div class="label">服务启动次数</div><div class="num" id="d-boot">0</div></div>
  </div>
  <div class="charts">
    <div class="chart-box">
      <h3>24 小时活跃分布（消息 / 加入）</h3>
      <svg id="hourChart" class="chart" viewBox="0 0 760 210" preserveAspectRatio="none"></svg>
      <div class="legend"><span><i style="background:#8B5CF6"></i>消息</span><span><i style="background:#EC4899"></i>加入</span></div>
    </div>
    <div class="chart-box">
      <h3>近 7 天活跃趋势</h3>
      <svg id="dayChart" class="chart" viewBox="0 0 760 210" preserveAspectRatio="none"></svg>
      <div class="legend"><span><i style="background:#8B5CF6"></i>消息</span><span><i style="background:#06B6D4"></i>加入</span></div>
    </div>
  </div>
  <div class="peak" id="peak">正在统计高峰时段…</div>

  <div class="panel">
    <h2>历史明细查询 <span class="cnt" id="q-cnt">0 条</span></h2>
    <div class="toolbar">
      <select id="fKind">
        <option value="">全部消息</option><option value="general">总群</option>
        <option value="private">私聊</option><option value="group">群聊</option><option value="system">系统</option>
      </select>
      <select id="fHours">
        <option value="0">全部时间</option><option value="1">最近 1 小时</option>
        <option value="24">最近 24 小时</option><option value="168">最近 7 天</option>
      </select>
      <input id="fKeyword" placeholder="搜索账号 / 内容 / IP" style="width:210px">
      <button class="btn" id="btnSearch">查询</button>
      <button class="btn ghost" id="btnExport">导出 CSV</button>
      <span style="font-size:11px;font-weight:700;color:#94A3B8">数据库：<span id="dbFile">-</span></span>
    </div>
    <div class="tabs">
      <button class="tab active" data-tab="messages">消息明细</button>
      <button class="tab" data-tab="joins">加入 / 离开记录</button>
      <button class="tab" data-tab="events">网络事件</button>
      <button class="tab" data-tab="boots">服务启动记录</button>
    </div>
    <div class="table-wrap" id="histTable"><div class="empty">登录后自动加载历史数据</div></div>
    <div class="pager">
      <button id="prevPage">← 上一页</button>
      <span id="pageInfo">第 1 页 · 每页 50 条</span>
      <button id="nextPage">下一页 →</button>
    </div>
  </div>
</main>
<footer>VIVID 聊天实验室 · 实时状态每 3 秒刷新 · 历史数据来自 SQLite 持久化层</footer>
<script>
var PALETTE=[['#8B5CF6','#EC4899'],['#06B6D4','#4F46E5'],['#F59E0B','#EC4899'],['#10B981','#059669'],['#3B82F6','#8B5CF6']];
var TAG={'HANDSHAKE':'#8B5CF6','ACK':'#10B981','RETRANS':'#EF4444','CRC-ERR':'#DC2626','HEARTBEAT':'#06B6D4','DISCONNECT':'#64748B','GOSSIP':'#F59E0B','CHAT':'#EC4899','LOGIN':'#3B82F6','AUTH':'#10B981','AUTH-FAIL':'#EF4444'};
var KIND={'general':'总群','private':'私聊','group':'群聊','system':'系统'};
var JOINEV={'join':'加入','leave':'离开','timeout':'超时掉线'};
var state={user:'',tab:'messages',offset:0,limit:50,rows:[],timer:null};
function hash(s){var h=0;for(var i=0;i<s.length;i++)h=(h*31+s.charCodeAt(i))|0;return Math.abs(h);}
function esc(s){var d=document.createElement('div');d.textContent=s==null?'':String(s);return d.innerHTML;}
function colorFor(n){return PALETTE[hash(String(n))%PALETTE.length];}
function svgEl(t,a){var e=document.createElementNS('http://www.w3.org/2000/svg',t);for(var k in a)e.setAttribute(k,a[k]);return e;}
function pill(text,color){return '<span class="pill" style="background:'+color+'">'+esc(text)+'</span>';}
async function api(path,opt){var r=await fetch(path,opt);if(r.status===401){showLogin();throw new Error('unauthorized');}if(!r.ok)throw new Error('HTTP '+r.status);return r.json();}
function showLogin(){document.getElementById('login').classList.remove('hidden');}
function hideLogin(){document.getElementById('login').classList.add('hidden');}
function renderSim(s){
  s=s||{loss:0,delay:0,corrupt:0,dup:0};
  document.getElementById('simState').textContent='当前：丢包 '+Math.round((s.loss||0)*100)+'% · 延迟 '+Math.round((s.delay||0)*1000)+'ms · CRC '+Math.round((s.corrupt||0)*100)+'% · 重复 '+Math.round((s.dup||0)*100)+'%';
  [['simLoss',s.loss,'丢包'],['simDelay',s.delay,'延迟'],['simCorrupt',s.corrupt,'CRC 损坏'],['simDup',s.dup,'重复帧']].forEach(function(p){
    var el=document.getElementById(p[0]),v=(Math.round((p[1]||0)*100)/100).toString();
    if(!el.querySelector('option[value="'+v+'"]')){
      var op=document.createElement('option');op.value=v;
      op.textContent=p[2]+(p[0]==='simDelay'?Math.round(v*1000)+'ms':Math.round(v*100)+'%');
      el.insertBefore(op,el.firstChild);
    }
    el.value=v;
  });
}
async function applySim(loss,delay,corrupt,dup){
  var st=document.getElementById('simState');st.textContent='正在应用…';
  try{
    var r=await api('/api/sim',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({loss:loss,delay:delay,corrupt:corrupt,dup:dup})});
    renderSim(r);refreshAll();loadDiag();
  }catch(e){st.textContent='应用失败：'+e.message;}
}
document.getElementById('simApply').onclick=function(){
  applySim(document.getElementById('simLoss').value,document.getElementById('simDelay').value,
           document.getElementById('simCorrupt').value,document.getElementById('simDup').value);
};
document.getElementById('simReset').onclick=function(){applySim(0,0,0,0);};
async function loadSession(){try{var d=await api('/api/session');if(d.login){state.user=d.user;document.getElementById('user').textContent=d.user;hideLogin();start();}else{showLogin();}}catch(e){showLogin();}}
async function doLogin(){
  var u=document.getElementById('lgUser').value.trim(),p=document.getElementById('lgPass').value;
  document.getElementById('lgErr').textContent='';
  try{
    var d=await api('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({user:u,password:p})});
    state.user=d.user;document.getElementById('user').textContent=d.user;document.getElementById('lgPass').value='';hideLogin();start();
  }catch(e){document.getElementById('lgErr').textContent='账号或密码错误，请重试';}
}
async function doLogout(){try{await api('/api/logout',{method:'POST'});}catch(e){}if(state.timer){clearInterval(state.timer);state.timer=null;}state.user='';document.getElementById('user').textContent='-';showLogin();}
function start(){if(state.timer)clearInterval(state.timer);refreshAll();loadAiStatus();loadDiag();state.timer=setInterval(refreshAll,3000);}
async function refreshAll(){try{var d=await api('/api/data');render(d);await loadHistory();}catch(e){}}
function renderTopo(d){
  var s=document.getElementById('topo');s.innerHTML='';
  var nodes=d.topo_nodes||[],links=d.topo_links||[];
  document.getElementById('topo-cnt').textContent=nodes.length+' 节点';
  var hasClient=nodes.some(function(n){return n.kind!=='server'});
  if(!hasClient){
    [96,134].forEach(function(r,i){
      s.appendChild(svgEl('circle',{cx:215,cy:150,r:r,fill:'none',stroke:'#E9D5FF','stroke-width':1.2,'stroke-dasharray':'6 6',opacity:i?0.65:1}));
    });
    var t1=svgEl('text',{x:215,y:248,'text-anchor':'middle','font-size':11,'font-weight':'800',fill:'#A78BFA'});
    t1.textContent='等待客户端接入';
    var t2=svgEl('text',{x:215,y:266,'text-anchor':'middle','font-size':10,'font-weight':'700',fill:'#C7B6F5'});
    t2.textContent='连接后自动出现成员节点与链路';
    s.appendChild(t1);s.appendChild(t2);
  }
  links.forEach(function(l){var a=l.a,b=l.b;if(!a||!b)return;
    s.appendChild(svgEl('line',{x1:a.x,y1:a.y,x2:b.x,y2:b.y,stroke:l.kind==='peer'?'#F59E0B':'#CBD5E1','stroke-width':l.kind==='peer'?2.5:1.5,'stroke-dasharray':l.kind==='peer'?'5 3':'none'}));
  });
  nodes.forEach(function(n){
    var g=svgEl('g',{});var fill=n.kind==='server'?'url(#gv)':(n.online?'#fff':'#F1F5F9');var r=n.kind==='server'?30:20;
    if(n.kind==='server'){var defs=svgEl('defs',{}),lg=svgEl('linearGradient',{id:'gv',x1:'0',y1:'0',x2:'1',y2:'1'});
      lg.appendChild(svgEl('stop',{offset:'0%','stop-color':'#8B5CF6'}));lg.appendChild(svgEl('stop',{offset:'100%','stop-color':'#EC4899'}));defs.appendChild(lg);g.appendChild(defs);
      g.appendChild(svgEl('circle',{cx:n.x,cy:n.y,r:r+11,fill:'rgba(139,92,246,.10)'}));}
    g.appendChild(svgEl('circle',{cx:n.x,cy:n.y,r:r,fill:fill,stroke:n.kind==='server'?'#EC4899':(n.online?'#8B5CF6':'#CBD5E1'),'stroke-width':2}));
    var txt=svgEl('text',{x:n.x,y:n.y+4,'text-anchor':'middle','font-size':n.kind==='server'?14:11,'font-weight':'800',fill:n.kind==='server'?'#fff':'#475569'});
    txt.textContent=n.kind==='server'?'SRV':esc(String(n.name||'?').charAt(0));g.appendChild(txt);
    var lab=svgEl('text',{x:n.x,y:n.y+r+14,'text-anchor':'middle','font-size':10,'font-weight':'700',fill:'#64748B'});
    lab.textContent=n.kind==='server'?(n.name||'server'):(n.name||'');g.appendChild(lab);s.appendChild(g);
  });
}
function renderRtt(net){
  var s=document.getElementById('rtt');s.innerHTML='';var W=430,H=130;
  for(var i=0;i<=3;i++){var gy=12+(H-34)*i/3;s.appendChild(svgEl('line',{x1:8,y1:gy,x2:W-8,y2:gy,stroke:'#F1F5F9','stroke-width':1}));}
  var arr=(net&&net.rtt_series)||[];
  if(!arr.length){
    var t=svgEl('text',{x:W/2,y:H/2-1,'text-anchor':'middle','font-size':11.5,'font-weight':'800',fill:'#A8B4C4'});t.textContent='暂无 RTT 样本';
    var t2=svgEl('text',{x:W/2,y:H/2+17,'text-anchor':'middle','font-size':10,'font-weight':'700',fill:'#CBD5E1'});t2.textContent='客户端收发数据后自动生成曲线';
    s.appendChild(t);s.appendChild(t2);return;
  }
  var max=Math.max.apply(null,arr.concat([10])),step=(W-16)/Math.max(arr.length-1,1);
  var pts=arr.map(function(v,i){return (8+i*step)+','+(H-16-(v/max)*(H-40));}).join(' ');
  s.appendChild(svgEl('polyline',{points:pts,fill:'none',stroke:'#8B5CF6','stroke-width':2.5,'stroke-linejoin':'round'}));
  var t=svgEl('text',{x:8,y:14,'font-size':10,fill:'#94A3B8','font-weight':'700'});t.textContent='max '+Math.round(max)+'ms';s.appendChild(t);
}
function renderEff(net){
  var n=net||{};
  var sent=n.sent_frames||0,retx=n.retransmits||0,lost=n.lost_sim||0,dup=n.duplicates||0,crc=n.crc_errors||0,ping=n.ping_frames||0;
  var base=sent+retx;
  var retxRate=base?retx/base*100:0;
  var lostRate=base?lost/base*100:0;
  var okRate=base?Math.max(100-retxRate,0):100;
  var cells=[
    ['有效帧率',okRate.toFixed(1)+'%','#10B981'],
    ['重传率',retxRate.toFixed(1)+'%','#F59E0B'],
    ['丢包率',lostRate.toFixed(1)+'%','#EF4444'],
    ['CRC 错误',crc,'#DC2626'],
    ['重复去除',dup,'#06B6D4'],
    ['心跳帧',ping,'#8B5CF6']
  ];
  document.getElementById('effBox').innerHTML=cells.map(function(c){
    return '<div class="eff-cell"><div class="k">'+c[0]+'</div><div class="v" style="color:'+c[2]+'">'+c[1]+'</div></div>';
  }).join('');
}
function renderHour(list){
  var s=document.getElementById('hourChart');s.innerHTML='';var W=760,H=210,pad=26;
  var max=1;list.forEach(function(x){max=Math.max(max,x.messages+x.joins);});
  for(var i=0;i<=4;i++){var y=H-pad-(H-2*pad)*i/4;s.appendChild(svgEl('line',{x1:pad,y1:y,x2:W-pad,y2:y,stroke:'#EEF2F7','stroke-width':1}));
    var lb=svgEl('text',{x:2,y:y+4,'font-size':9,fill:'#94A3B8'});lb.textContent=Math.round(max*i/4);s.appendChild(lb);}
  var bw=(W-2*pad)/24;
  list.forEach(function(x,i){
    var total=x.messages+x.joins,h=(H-2*pad)*total/max,mh=total?(H-2*pad)*x.messages/max:0,jh=h-mh;
    var bx=pad+i*bw+2;
    if(mh>0)s.appendChild(svgEl('rect',{x:bx,y:H-pad-mh,width:bw-4,height:mh,fill:'#8B5CF6',rx:2}));
    if(jh>0)s.appendChild(svgEl('rect',{x:bx,y:H-pad-h,width:bw-4,height:jh,fill:'#EC4899',rx:2}));
    if(i%3===0){var t=svgEl('text',{x:bx+bw/2,y:H-8,'text-anchor':'middle','font-size':9,fill:'#64748B','font-weight':'700'});t.textContent=x.hour+':00';s.appendChild(t);}
  });
}
function renderDay(list){
  var s=document.getElementById('dayChart');s.innerHTML='';var W=760,H=210,pad=28;
  var max=1;list.forEach(function(x){max=Math.max(max,x.messages,x.joins);});
  for(var i=0;i<=4;i++){var y=H-pad-(H-2*pad)*i/4;s.appendChild(svgEl('line',{x1:pad,y1:y,x2:W-pad,y2:y,stroke:'#EEF2F7'}));}
  function line(key,color){
    var step=(W-2*pad)/Math.max(list.length-1,1);
    var pts=list.map(function(x,i){return (pad+i*step)+','+(H-pad-(H-2*pad)*x[key]/max);});
    s.appendChild(svgEl('polyline',{points:pts.join(' '),fill:'none',stroke:color,'stroke-width':2.5}));
    pts.forEach(function(p,i){var a=p.split(',');s.appendChild(svgEl('circle',{cx:a[0],cy:a[1],r:3,fill:color}));});
  }
  line('messages','#8B5CF6');line('joins','#06B6D4');
  list.forEach(function(x,i){if(list.length>7&&i%2!==0&&i!==list.length-1)return;
    var step=(W-2*pad)/Math.max(list.length-1,1);
    var t=svgEl('text',{x:pad+i*step,y:H-8,'text-anchor':'middle','font-size':9,fill:'#64748B','font-weight':'700'});t.textContent=x.day.slice(5);s.appendChild(t);});
}
function render(d){
  document.getElementById('s-online').textContent=d.online;
  document.getElementById('s-total').textContent=d.total_connections;
  document.getElementById('s-msg').textContent=d.message_count;
  var n=d.net||{};
  document.getElementById('s-frames').textContent=(n.sent_frames||0)+(n.recv_frames||0);
  document.getElementById('s-retrans').textContent=n.retransmits||0;
  document.getElementById('s-lost').textContent=n.lost_sim||0;
  document.getElementById('s-rtt').innerHTML=(n.avg_rtt||0)+'<span class="unit">ms</span>';
  document.getElementById('s-servers').textContent=(d.servers||[]).length||1;
  document.getElementById('m-cnt').textContent=d.online+' 人';
  document.getElementById('h-cnt').textContent=d.message_count+' 条';
  document.getElementById('e-cnt').textContent=(d.events||[]).length+' 条';
  document.getElementById('clock').textContent=d.server_time;
  renderSim(d.sim);renderTopo(d);renderRtt(n);renderEff(n);
  var box=document.getElementById('members');
  if(!d.members.length){box.innerHTML='<div class="empty"><b>当前没有人在线</b><span>双击 start_client.bat 打开客户端，成员会实时出现在这里</span></div>';}
  else{box.innerHTML=d.members.map(function(m){var c=colorFor(m.name);var badge=m.remote?'<span class="pill" style="background:#8B5CF6;margin-left:6px">'+esc(m.server_name||'跨服')+'</span>':'';var meta=m.remote?('来自 '+esc(m.server_name||'远程服务器')):(esc(m.ip)+' · RTT '+esc(m.rtt||0)+'ms');return '<div class="member"><div class="avatar" style="background:linear-gradient(135deg,'+c[0]+','+c[1]+')">'+esc(String(m.name).charAt(0))+'</div><div class="m-info"><div class="m-name"><span class="dot '+(m.online?'on':'off')+'"></span>'+esc(m.name)+badge+'</div><div class="m-meta">'+meta+'</div></div><div class="m-time">'+esc(m.joined)+'</div></div>';}).join('');}
  var list=document.getElementById('messages');
  if(!d.messages.length){list.innerHTML='<div class="empty"><b>还没有发言记录</b><span>总群里的每条消息都会实时滚动到这里</span></div>';}
  else{list.innerHTML=d.messages.slice().reverse().map(function(m){var c=colorFor(m.sender);return '<div class="msg"><div class="msg-head"><span class="msg-time">'+esc(m.time)+'</span><span class="msg-name" style="color:'+c[0]+'">'+esc(m.sender)+'</span></div><div class="msg-text">'+esc(m.content)+'</div></div>';}).join('');}
  var ev=document.getElementById('events'),evs=d.events||[];
  if(!evs.length){ev.innerHTML='<div class="empty"><b>暂无协议事件</b><span>握手、心跳、重传、鉴权等事件会实时打印在这里</span></div>';}
  else{ev.innerHTML=evs.slice().reverse().map(function(e){var col=TAG[e.type]||'#64748B';return '<div class="ev"><span class="ev-t">'+esc(e.time)+'</span><span class="tag" style="background:'+col+'">'+esc(e.type)+'</span><span class="ev-msg">'+esc(e.text)+'</span></div>';}).join('');}
  var cnt={};evs.forEach(function(e){cnt[e.type]=(cnt[e.type]||0)+1;});
  var foot=Object.keys(cnt).sort(function(a,b){return cnt[b]-cnt[a];}).slice(0,4);
  document.getElementById('evFoot').innerHTML=foot.length?foot.map(function(k){return '<span class="k" style="color:'+(TAG[k]||'#64748B')+'">'+esc(k)+' '+cnt[k]+'</span>';}).join(''):'<span class="k">等待协议事件</span>';
  var db=d.db||{},o=db.overview||{},a=db.activity||{};
  document.getElementById('d-msg').textContent=o.messages||0;
  document.getElementById('d-join').textContent=o.joins||0;
  document.getElementById('d-user').textContent=o.users||0;
  document.getElementById('d-boot').textContent=o.boots||0;
  document.getElementById('dbFile').textContent=db.file||'-';
  renderHour(a.hourly||[]);renderDay(a.daily||[]);
  document.getElementById('peak').innerHTML='高峰时段：<b>'+esc(a.peak_hour||'暂无数据')+'</b> 时 · 该时段共 '+esc(a.peak_total||0)+' 次消息与加入事件　|　首条记录 '+esc(o.first_at||'无')+'　|　最近记录 '+esc(o.last_at||'无');
}
async function loadHistory(){
  var url,q='limit='+state.limit+'&offset='+state.offset;
  if(state.tab==='messages'){
    var kind=document.getElementById('fKind').value,hours=document.getElementById('fHours').value,kw=document.getElementById('fKeyword').value.trim();
    if(kind)q+='&kind='+encodeURIComponent(kind);
    if(hours!=='0')q+='&hours='+hours;
    if(kw)q+='&q='+encodeURIComponent(kw);
    url='/api/history?'+q;
  }else if(state.tab==='joins'){
    var kw2=document.getElementById('fKeyword').value.trim();if(kw2)q+='&q='+encodeURIComponent(kw2);
    url='/api/joins?'+q;
  }else{url=state.tab==='events'?('/api/events?limit='+state.limit):('/api/boots?limit='+state.limit);}
  var data=await api(url);state.rows=data.rows||[];renderTable(state.rows);
  document.getElementById('q-cnt').textContent=state.rows.length+' 条';
  var page=Math.floor(state.offset/state.limit)+1;
  document.getElementById('pageInfo').textContent='第 '+page+' 页 · 每页 '+state.limit+' 条';
}
function renderTable(rows){
  var box=document.getElementById('histTable'),html='';
  if(!rows.length){box.innerHTML='<div class="empty">没有符合条件的记录</div>';return;}
  if(state.tab==='messages'){
    html='<table><thead><tr><th>时间</th><th>类型</th><th>发送者</th><th>会话 / 群</th><th>内容</th><th>来源服务器</th></tr></thead><tbody>';
    rows.forEach(function(r){var col=r.kind==='general'?'#8B5CF6':(r.kind==='private'?'#EC4899':(r.kind==='group'?'#06B6D4':'#94A3B8'));
      var conv=r.kind==='private'?(r.sender+' ↔ '+r.receiver):(r.kind==='group'?(r.group_name||r.group_id):'总群');
      var src=r.via?('↩ 来自 '+esc(r.via)):'本机';
      html+='<tr><td>'+esc(r.datetime)+'</td><td>'+pill(KIND[r.kind]||r.kind,col)+'</td><td>'+esc(r.nickname||r.sender)+'</td><td>'+esc(conv)+'</td><td>'+esc(r.content)+'</td><td>'+src+'</td></tr>';});
  }else if(state.tab==='joins'){
    html='<table><thead><tr><th>时间</th><th>账号</th><th>昵称</th><th>IP</th><th>端口</th><th>事件</th><th>服务器</th></tr></thead><tbody>';
    rows.forEach(function(r){var col=r.event==='join'?'#10B981':(r.event==='timeout'?'#EF4444':'#F59E0B');
      html+='<tr><td>'+esc(r.datetime)+'</td><td>'+esc(r.account)+'</td><td>'+esc(r.nickname)+'</td><td>'+esc(r.ip)+'</td><td>'+esc(r.port)+'</td><td>'+pill(JOINEV[r.event]||r.event,col)+'</td><td>'+esc(r.server_id)+'</td></tr>';});
  }else if(state.tab==='events'){
    html='<table><thead><tr><th>时间</th><th>类型</th><th>内容</th></tr></thead><tbody>';
    rows.forEach(function(r){html+='<tr><td>'+esc(r.datetime)+'</td><td>'+pill(r.typ,TAG[r.typ]||'#64748B')+'</td><td>'+esc(r.text)+'</td></tr>';});
  }else{
    html='<table><thead><tr><th>启动时间</th><th>服务器 ID</th><th>聊天端口</th><th>Web 端口</th><th>互联端口</th><th>TLS</th><th>互联对象</th></tr></thead><tbody>';
    rows.forEach(function(r){html+='<tr><td>'+esc(r.started_at)+'</td><td>'+esc(r.server_id)+'</td><td>'+esc(r.port)+'</td><td>'+esc(r.web_port)+'</td><td>'+esc(r.peer_port)+'</td><td>'+(r.tls?'开启':'关闭')+'</td><td>'+esc(r.peers||'-')+'</td></tr>';});
  }
  box.innerHTML=html+'</tbody></table>';
}
function exportCSV(){
  var heads={messages:['时间','类型','发送者','昵称','会话','内容','服务器'],joins:['时间','账号','昵称','IP','端口','事件','服务器'],events:['时间','类型','内容'],boots:['启动时间','服务器ID','聊天端口','Web端口','互联端口','TLS','互联对象']}[state.tab];
  var lines=[heads.join(',')];
  state.rows.forEach(function(r){
    var arr;
    if(state.tab==='messages')arr=[r.datetime,KIND[r.kind]||r.kind,r.sender,r.nickname,(r.kind==='private'?(r.sender+'|'+r.receiver):(r.group_name||'')),r.content,r.via?('来自 '+r.via):'本机'];
    else if(state.tab==='joins')arr=[r.datetime,r.account,r.nickname,r.ip,r.port,JOINEV[r.event]||r.event,r.server_id];
    else if(state.tab==='events')arr=[r.datetime,r.typ,r.text];
    else arr=[r.started_at,r.server_id,r.port,r.web_port,r.peer_port,r.tls?'1':'0',r.peers];
    lines.push(arr.map(function(v){return '"'+String(v==null?'':v).replace(/"/g,'""')+'"';}).join(','));
  });
  var blob=new Blob(['\ufeff'+lines.join('\r\n')],{type:'text/csv;charset=utf-8'});
  var a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='vivid_'+state.tab+'.csv';a.click();URL.revokeObjectURL(a.href);
}
async function loadAiStatus(){
  try{var d=await api('/api/ai/status');
    document.getElementById('aiStatus').textContent=d.llm?('LLM 增强 · '+d.model):'本地引擎 · 离线可用';
  }catch(e){document.getElementById('aiStatus').textContent='引擎不可用';}
}
async function loadDiag(){
  try{var d=await api('/api/ai/diagnose');var box=document.getElementById('diagList');
    box.innerHTML=(d.items||[]).map(function(x){return '<div class="diag-item '+esc(x.level)+'"><div class="dt">'+esc(x.title)+'</div><div class="dx">'+esc(x.text)+'</div></div>';}).join('');
  }catch(e){}
}
async function askAi(q){
  q=(q||'').trim();if(!q)return;
  var box=document.getElementById('aiAnswer');box.className='ai-answer busy';box.textContent='正在分析…';
  try{
    var r=await api('/api/ai/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:q})});
    box.className='ai-answer';box.innerHTML=esc(r.answer)+'<span class="src">'+(r.source==='llm'?'LLM 润色':'本地引擎')+' · '+(r.kind||'query')+'</span>';
  }catch(e){box.className='ai-answer';box.textContent='分析失败：'+e.message;}
  if(state.tab)loadDiag();
}
document.getElementById('aiAsk').onclick=function(){askAi(document.getElementById('aiQ').value);};
document.getElementById('aiQ').addEventListener('keydown',function(e){if(e.key==='Enter'){e.preventDefault();askAi(this.value);}});
document.querySelectorAll('.ai-chip').forEach(function(b){b.onclick=function(){document.getElementById('aiQ').value=b.dataset.q;askAi(b.dataset.q);};});
document.getElementById('loginForm').addEventListener('submit',function(e){e.preventDefault();doLogin();});
document.getElementById('logout').onclick=doLogout;
document.getElementById('btnSearch').onclick=function(){state.offset=0;loadHistory();};
document.getElementById('btnExport').onclick=exportCSV;
document.getElementById('prevPage').onclick=function(){if(state.offset>=state.limit){state.offset-=state.limit;loadHistory();}};
document.getElementById('nextPage').onclick=function(){if(state.rows.length>=state.limit){state.offset+=state.limit;loadHistory();}};
document.querySelectorAll('.tab').forEach(function(b){b.onclick=function(){document.querySelectorAll('.tab').forEach(function(x){x.classList.remove('active');});b.classList.add('active');state.tab=b.dataset.tab;state.offset=0;loadHistory();};});
loadSession();
</script>
</body>
</html>
'''
