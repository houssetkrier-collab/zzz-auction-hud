"""Zero-dependency LAN Web Mirror server for viewing live HUD & X-ray board on a phone/second screen."""

from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, Optional


WEB_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>ZZZ Auction HUD - 副屏战术终端</title>
<style>
  :root { --bg:#0d1015; --card:#151a23; --bd:#263042; --y:#f2d600; --c:#00d4ff; --g:#22c55e; --r:#ef4444; --t:#f1f5f9; --m:#94a3b8; }
  * { box-sizing:border-box; }
  body { margin:0; padding:14px; background:var(--bg); color:var(--t); font-family:"Microsoft YaHei UI",system-ui,sans-serif; }
  .wrap { max-width:720px; margin:0 auto; }
  h1 { margin:0 0 10px; font-size:18px; color:var(--y); display:flex; justify-content:space-between; align-items:center; }
  .badge { font-size:12px; padding:3px 8px; border-radius:4px; background:#1e2532; color:var(--c); }
  .grid4 { display:grid; grid-template-columns:repeat(2,1fr); gap:8px; margin-bottom:10px; }
  @media(min-width:560px){ .grid4{ grid-template-columns:repeat(4,1fr); } }
  .kpi { background:var(--card); border:1px solid var(--bd); border-radius:8px; padding:10px; text-align:center; }
  .kpi .lbl { font-size:12px; color:var(--m); }
  .kpi .val { font-size:20px; font-weight:700; font-family:Consolas,monospace; margin-top:4px; }
  .card { background:var(--card); border:1px solid var(--bd); border-radius:8px; padding:10px 12px; margin-bottom:10px; }
  .rec { padding:10px; border-radius:6px; font-weight:700; margin-top:8px; }
  .rec.BUY { background:#11301e; color:#4ade80; }
  .rec.CAUTION { background:#33250b; color:#fbbf24; }
  .rec.PASS { background:#361217; color:#f87171; }
  .board { display:grid; grid-template-columns:repeat(12,1fr); gap:2px; background:#090c10; padding:6px; border-radius:6px; }
  .cell { aspect-ratio:1/1; border-radius:3px; display:flex; align-items:center; justify-content:center; font-size:10px; font-weight:700; font-family:Consolas,monospace; color:#0d1015; }
  .sub { font-size:12px; color:var(--m); line-height:1.5; }
</style>
</head>
<body>
<div class="wrap">
  <h1>⚡ ZZZ 拍卖大亨 · 副屏透视终端 <span class="badge" id="venue">等待同步...</span></h1>
  <div class="grid4">
    <div class="kpi"><div class="lbl">最优止损 B*(1.25×)</div><div class="val" id="bstar" style="color:#00d4ff">--</div></div>
    <div class="kpi"><div class="lbl">保险价 P25</div><div class="val" id="p25" style="color:#4ade80">--</div></div>
    <div class="kpi"><div class="lbl">预期价 P50</div><div class="val" id="p50" style="color:#f2d600">--</div></div>
    <div class="kpi"><div class="lbl">400w头奖 / Z刺客</div><div class="val" id="jp" style="color:#ff4d6d">--</div></div>
  </div>
  <div class="card">
    <div class="sub" id="stats">等待数据...</div>
    <div class="sub" id="plan" style="color:#f2d600;margin-top:4px;"></div>
    <div class="rec CAUTION" id="rec">等待 HUD 同步...</div>
  </div>
  <div class="card">
    <div class="sub" style="margin-bottom:6px;">12×10 透视盘面（每块标注条件期望均价）</div>
    <div class="board" id="board"></div>
  </div>
  <div class="card">
    <div class="sub" id="ledger">账本同步中...</div>
  </div>
</div>
<script>
const COLORS = {EMPTY:'#1a1f29',UNKNOWN:'#cbd5e1',C:'#4ade80',B:'#38bdf8',A:'#c084fc',S:'#facc15',Z:'#ff4d6d'};
function fmt(v){ if(v===null||v===undefined) return '--'; const s=v<0?'-':''; const a=Math.abs(v); return a>=10000? s+(a/10000).toFixed(1)+'万': s+Math.round(a); }
async function tick(){
  try{
    const r = await fetch('/api/state'); const d = await r.json();
    document.getElementById('venue').textContent = d.venue_label + ' · ' + (d.character||'通用');
    document.getElementById('bstar').textContent = fmt(d.optimal_bid_cap);
    document.getElementById('p25').textContent = fmt(d.p25);
    document.getElementById('p50').textContent = fmt(d.p50);
    document.getElementById('jp').textContent = (d.jackpot_4m_prob*100).toFixed(0)+'% / '+(d.assassin_z_prob*100).toFixed(0)+'%';
    document.getElementById('stats').textContent = `P10~P90: ${fmt(d.p10)} ~ ${fmt(d.p90)} | 盈利概率: ${(d.profit_prob*100).toFixed(1)}% | 期望净收: ${fmt(d.expected_net_profit)} | 有效样本: ${d.accepted_samples}`;
    document.getElementById('plan').textContent = d.bid_button_plan || '';
    const rec = document.getElementById('rec'); rec.className = 'rec ' + (d.recommendation_level||'CAUTION'); rec.textContent = d.recommendation || '';
    const bd = document.getElementById('board'); bd.innerHTML = '';
    const cellLabel = {};
    (d.blocks||[]).forEach(b => {
      const r0 = Math.floor(b.row + b.height/2); const c0 = Math.floor(b.col + b.width/2);
      cellLabel[r0+','+c0] = b.ev ? Math.round(b.ev/10000)+'w' : b.rarity;
    });
    (d.grid||[]).forEach((row, ri) => row.forEach((rar, ci) => {
      const el = document.createElement('div'); el.className = 'cell';
      el.style.background = COLORS[rar] || '#1a1f29';
      if(rar==='Z'||rar==='A'||rar==='B') el.style.color = '#fff';
      el.textContent = cellLabel[ri+','+ci] || '';
      bd.appendChild(el);
    }));
    const lg = d.ledger_summary || {};
    document.getElementById('ledger').textContent = `账本统计：累计净收益 ${fmt(lg.total_net_profit||0)} | 总对局 ${lg.total_matches||0} | 盈利局 ${((lg.profitable_rate||0)*100).toFixed(0)}% | 场均 ${fmt(lg.avg_net_profit||0)}`;
  }catch(e){}
}
tick(); setInterval(tick, 1000);
</script>
</body>
</html>
"""


def get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


class LanWebMirror:
    """Lightweight read-only HTTP mirror exposing live HUD state on LAN."""

    def __init__(self, state_provider: Callable[[], Dict[str, Any]], port: int = 18765) -> None:
        self._state_provider = state_provider
        self.port = port
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def running(self) -> bool:
        return self._server is not None

    @property
    def url(self) -> str:
        return f"http://{get_lan_ip()}:{self.port}"

    def start(self) -> str:
        if self._server is not None:
            return self.url

        provider = self._state_provider

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def do_GET(self) -> None:  # noqa: N802
                if self.path.startswith("/api/state"):
                    data = json.dumps(provider(), ensure_ascii=False).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                else:
                    body = WEB_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

        self._server = ThreadingHTTPServer(("0.0.0.0", self.port), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, name="zzz-web-mirror", daemon=True)
        self._thread.start()
        return self.url

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
            self._thread = None
