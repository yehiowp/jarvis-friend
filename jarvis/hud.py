from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STARTED = time.time()

MODULES = [
    ("CORE 大腦", "qwen3.5:9b"),
    ("WAKE 喚醒", "Hey Jarvis"),
    ("EARS 聽覺", "Whisper"),
    ("VOICE 語音", "Edge/SAPI"),
    ("VISION 螢幕", "qwen3.5:9b"),
    ("HANDS 手勢", "MediaPipe"),
    ("MEMORY 記憶", "本地 JSON"),
    ("TASKS 待辦", "本地 JSON"),
]


def gpu_status() -> dict:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return {"name": "未偵測到 NVIDIA GPU", "used_mb": 0, "total_mb": 0, "util": 0}
    try:
        out = subprocess.run(
            [exe, "--query-gpu=name,memory.used,memory.total,utilization.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
        ).stdout.strip().splitlines()[0]
        name, used, total, util = [p.strip() for p in out.split(",")]
        return {"name": name, "used_mb": int(used), "total_mb": int(total), "util": int(util)}
    except Exception:
        return {"name": "GPU 查詢失敗", "used_mb": 0, "total_mb": 0, "util": 0}


def build_status(jarvis) -> dict:
    cpu = mem = disk_free = None
    try:
        import psutil

        cpu = psutil.cpu_percent(interval=0.1)
        mem = psutil.virtual_memory().percent
    except Exception:
        pass
    try:
        disk_free = round(shutil.disk_usage(Path.home().anchor or "/").free / 1024**3, 1)
    except Exception:
        pass
    return {
        "uptime_s": int(time.time() - STARTED),
        "cpu": cpu,
        "mem": mem,
        "disk_free_gb": disk_free,
        "gpu": gpu_status(),
        "modules": [{"name": n, "detail": d, "on": True} for n, d in MODULES],
        "open_tasks": len(jarvis.tasks.open_tasks()),
        "memories": len(jarvis.memory.search("", limit=10000)),
        "recent": jarvis.audit.recent(6),
        "last_reply": jarvis.mouth.last_text,
        "state": getattr(jarvis, "state", "STANDBY 待命"),
        **(jarvis.holo.status() if hasattr(jarvis, "holo")
           else {"hud_mode": "standard", "holo_desk": False}),
        **(jarvis.preview.status() if hasattr(jarvis, "preview")
           else {"preview_enabled": False}),
    }


HUD_HTML = r"""<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<title>J.A.R.V.I.S.</title><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
*{box-sizing:border-box}body{margin:0;background:#02070d;color:#bfe9ff;font-family:"Segoe UI",system-ui,sans-serif;overflow:hidden}
#bg{position:fixed;inset:0;background:radial-gradient(circle at 50% 42%,#0a2a44 0,#04101d 45%,#01040a 100%)}
.grid{position:relative;display:grid;grid-template-columns:300px 1fr 300px;grid-template-rows:64px 1fr 150px;height:100vh;gap:14px;padding:16px}
.panel{border:1px solid rgba(80,200,255,.35);background:rgba(4,24,40,.55);border-radius:10px;padding:14px;backdrop-filter:blur(4px);box-shadow:0 0 24px rgba(0,160,255,.12) inset}
h1{margin:0;font-size:26px;letter-spacing:.35em;color:#e8f8ff;text-shadow:0 0 18px #29b6ff}
.sub{color:#6fc3e8;letter-spacing:.2em;font-size:12px}
header{grid-column:1/4;display:flex;justify-content:space-between;align-items:center}
#clock{font-size:28px;color:#e8f8ff;font-variant-numeric:tabular-nums}
.center{position:relative;display:flex;align-items:center;justify-content:center}
canvas{max-width:min(62vh,90%)}
#state{position:absolute;bottom:6%;letter-spacing:.4em;color:#8fdcff}
h2{font-size:13px;letter-spacing:.3em;color:#6fc3e8;margin:0 0 10px}
.row{display:flex;justify-content:space-between;padding:5px 0;border-bottom:1px dashed rgba(80,200,255,.18);font-size:14px}
.bar{height:8px;background:#07263d;border-radius:4px;overflow:hidden;margin:4px 0 10px}
.bar i{display:block;height:100%;background:linear-gradient(90deg,#0af,#7df9ff);box-shadow:0 0 12px #0af;transition:width .6s}
.dot{color:#39ff9c;text-shadow:0 0 8px #39ff9c}
footer{grid-column:1/4;display:flex;flex-direction:column;gap:10px}
#log{flex:1;overflow:auto;font-size:15px;line-height:1.55}
#log b{color:#7df9ff}
form{display:flex;gap:10px}
input{flex:1;background:rgba(2,20,36,.8);border:1px solid rgba(80,200,255,.5);border-radius:8px;color:#e8f8ff;padding:12px 14px;font-size:16px;outline:none}
button{background:rgba(0,90,140,.5);border:1px solid #29b6ff;color:#e8f8ff;border-radius:8px;padding:10px 18px;cursor:pointer;letter-spacing:.15em}
button:hover{background:rgba(0,140,210,.6)}
.quick{display:flex;gap:8px;flex-wrap:wrap}
@media(max-width:900px){.grid{grid-template-columns:1fr;grid-template-rows:56px 1fr 180px}.side{display:none}}
/* Holo desk：圓形全息工作台（純版面切換，沿用既有 canvas 動畫，不加新迴圈） */
body.holo .grid{grid-template-columns:250px 1fr 250px}
body.holo .side{border-radius:50%;aspect-ratio:1;align-self:center;overflow:hidden;padding:56px 44px;text-align:center}
body.holo header,body.holo footer{border-radius:999px}
body.holo canvas{max-width:min(78vh,96%)}
body.holo #state{color:#bffcff;text-shadow:0 0 14px #29b6ff}
#preview{position:absolute;inset:0;margin:auto;max-width:min(70vh,92%);display:none;cursor:grab}
body.preview-on #preview{display:block}
#boot{position:fixed;inset:0;background:#01040a;z-index:9;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:18px;transition:opacity 1.2s}
#boot h1{font-size:44px}#bootlog{color:#6fc3e8;letter-spacing:.25em;font-size:14px;line-height:2;text-align:center}
</style></head><body><div id="boot"><h1>J.A.R.V.I.S.</h1><div id="bootlog"></div></div><div id="bg"></div><div class="grid">
<header class="panel"><div><h1>J.A.R.V.I.S.</h1><div class="sub">JUST A RATHER VERY INTELLIGENT SYSTEM</div></div><div id="clock">--:--:--</div></header>
<aside class="panel side"><h2>SYSTEM 系統</h2><div id="sys"></div><h2 style="margin-top:16px">GPU</h2><div id="gpu"></div></aside>
<main class="center"><canvas id="core" width="720" height="720"></canvas><canvas id="preview" width="720" height="720"></canvas><div id="state">STANDBY 待命</div></main>
<aside class="panel side"><h2>MODULES 模組</h2><div id="mods"></div><h2 style="margin-top:16px">ACTIVITY 活動</h2><div id="act" style="font-size:13px;line-height:1.6"></div></aside>
<footer class="panel"><div id="log"><b>J.A.R.V.I.S.</b> 系統上線。你，請下指令，或說 Hey Jarvis。</div>
<div class="quick"><button data-q="啟動全息桌面">全息桌面</button><button data-q="關閉全息桌面">常駐介面</button><button data-q="開啟手勢預覽">3D 預覽</button><button data-q="關閉手勢預覽">關閉預覽</button><button data-q="電腦狀態">電腦狀態</button><button data-q="待辦清單">待辦清單</button><button data-q="看一下螢幕">看螢幕</button><button data-q="今日報告">今日報告</button></div>
<form id="f"><input id="in" placeholder="輸入指令…" autocomplete="off"><button>送出</button></form></footer>
</div><script>
const c=document.getElementById('core'),x=c.getContext('2d');let t=0,energy=.25;
function ring(r,w,dash,sp,col){x.save();x.translate(360,360);x.rotate(t*sp);x.strokeStyle=col;x.lineWidth=w;x.setLineDash(dash);x.shadowColor='#29b6ff';x.shadowBlur=16;x.beginPath();x.arc(0,0,r,0,Math.PI*2);x.stroke();x.restore()}
function draw(){t+=.008+energy*.02;x.clearRect(0,0,720,720);
 ring(330,2,[4,14],.25,'rgba(80,200,255,.5)');ring(300,10,[70,26],-.5,'rgba(60,190,255,.85)');
 ring(262,3,[2,9],.9,'rgba(140,230,255,.7)');ring(228,16,[120,42],.35,'rgba(30,160,240,.9)');
 ring(185,2,[30,18],-1.2,'rgba(160,240,255,.8)');
 const g=x.createRadialGradient(360,360,10,360,360,150+energy*40);
 g.addColorStop(0,'rgba(240,255,255,.98)');g.addColorStop(.35,'rgba(140,230,255,.9)');
 g.addColorStop(.75,'rgba(20,140,230,.45)');g.addColorStop(1,'rgba(0,60,120,0)');
 x.fillStyle=g;x.shadowColor='#29b6ff';x.shadowBlur=60;x.beginPath();x.arc(360,360,145+Math.sin(t*4)*5+energy*22,0,Math.PI*2);x.fill();
 x.shadowBlur=0;x.strokeStyle='rgba(220,250,255,.9)';x.lineWidth=3;x.beginPath();
 for(let i=0;i<10;i++){const a=i/10*Math.PI*2+t*.4;x.moveTo(360+Math.cos(a)*88,360+Math.sin(a)*88);x.lineTo(360+Math.cos(a+.31)*128,360+Math.sin(a+.31)*128)}x.stroke();
 x.strokeStyle='rgba(125,249,255,.85)';x.lineWidth=3;x.shadowColor='#29b6ff';x.shadowBlur=10;
 for(let i=0;i<72;i++){const a=i/72*Math.PI*2;const h=8+Math.abs(Math.sin(t*3+i*1.7))*(14+energy*64);
  x.beginPath();x.moveTo(360+Math.cos(a)*338,360+Math.sin(a)*338);x.lineTo(360+Math.cos(a)*(338+h),360+Math.sin(a)*(338+h));x.stroke()}
 x.shadowBlur=0;energy+=(.25-energy)*.015;requestAnimationFrame(draw)}draw();
const $=id=>document.getElementById(id);
const bootLines=['CORE ............ ONLINE','WAKE ............ ONLINE','VISION .......... ONLINE','HANDS ........... ONLINE','MEMORY .......... ONLINE','ALL SYSTEMS NOMINAL'];
bootLines.forEach((l,i)=>setTimeout(()=>{$('bootlog').innerHTML+=l+'<br>'},350*(i+1)));
setTimeout(()=>{$('boot').style.opacity=0;setTimeout(()=>$('boot').remove(),1300)},350*bootLines.length+700);
setInterval(()=>{$('clock').textContent=new Date().toLocaleTimeString('zh-TW',{hour12:false})},500);
async function status(){try{const s=await(await fetch('/api/status')).json();
 $('sys').innerHTML=`<div class="row"><span>CPU</span><span>${s.cpu??'--'}%</span></div><div class="bar"><i style="width:${s.cpu||0}%"></i></div>
 <div class="row"><span>記憶體</span><span>${s.mem??'--'}%</span></div><div class="bar"><i style="width:${s.mem||0}%"></i></div>
 <div class="row"><span>系統碟剩餘</span><span>${s.disk_free_gb??'--'} GB</span></div>
 <div class="row"><span>待辦</span><span>${s.open_tasks}</span></div><div class="row"><span>長期記憶</span><span>${s.memories}</span></div>
 <div class="row"><span>運行</span><span>${Math.floor(s.uptime_s/60)} 分</span></div>`;
 const g=s.gpu,p=g.total_mb?Math.round(g.used_mb/g.total_mb*100):0;
 $('gpu').innerHTML=`<div class="row"><span>${g.name}</span></div><div class="row"><span>VRAM</span><span>${(g.used_mb/1024).toFixed(1)} / ${(g.total_mb/1024).toFixed(1)} GB</span></div><div class="bar"><i style="width:${p}%"></i></div><div class="row"><span>使用率</span><span>${g.util}%</span></div>`;
 $('mods').innerHTML=s.modules.map(m=>`<div class="row"><span><span class="dot">●</span> ${m.name}</span><span>${m.detail}</span></div>`).join('');
 if(s.state)$('state').textContent=s.state;
 document.body.classList.toggle('holo',!!s.holo_desk);
 document.body.classList.toggle('preview-on',!!s.preview_enabled);
 if(s.preview_enabled)drawPreview(s);
 $('act').innerHTML=s.recent.slice().reverse().map(r=>`<div>L${r.level} ${r.command}</div>`).join('')||'尚無活動';
}catch(e){}}
status();setInterval(status,1500);
const pv=document.getElementById('preview'),px=pv.getContext('2d');let pvDrag=null;
function drawPreview(s){px.clearRect(0,0,720,720);const tr=s.preview_transform||{};
 const yaw=(tr.yaw_deg||0)*Math.PI/180,pitch=(tr.pitch_deg||0)*Math.PI/180;
 const base=720*.26*(tr.scale||1),cx=360+(tr.pan_x||0)*720,cy=360+(tr.pan_y||0)*720;
 const pts=(s.preview_vertices||[]).map(v=>{const[x,y,z]=v;
  const x1=x*Math.cos(yaw)+z*Math.sin(yaw),z1=-x*Math.sin(yaw)+z*Math.cos(yaw);
  const y2=y*Math.cos(pitch)-z1*Math.sin(pitch),z2=y*Math.sin(pitch)+z1*Math.cos(pitch);
  const d=4/Math.max(4-z2,.5);return[cx+x1*base*d,cy-y2*base*d]});
 px.strokeStyle='rgba(255,214,120,.95)';px.lineWidth=2;px.shadowColor='#ffb84d';px.shadowBlur=8;
 (s.preview_edges||[]).forEach(e=>{px.beginPath();px.moveTo(...pts[e[0]]);px.lineTo(...pts[e[1]]);px.stroke()});
 px.shadowBlur=0;px.fillStyle='#ffe1a8';px.font='15px sans-serif';px.textAlign='center';
 px.fillText((s.preview_model||'')+'  拖拉旋轉 / 滾輪縮放',360,700)}
async function previewPost(body){try{await fetch('/api/preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});status()}catch(e){}}
pv.addEventListener('pointerdown',e=>{pvDrag=[e.clientX,e.clientY]});
pv.addEventListener('pointermove',e=>{if(!pvDrag)return;
 const dx=(e.clientX-pvDrag[0])/pv.clientWidth,dy=(e.clientY-pvDrag[1])/pv.clientHeight;
 pvDrag=[e.clientX,e.clientY];previewPost({action:'drag',dx,dy})});
pv.addEventListener('pointerup',()=>pvDrag=null);
pv.addEventListener('wheel',e=>{e.preventDefault();previewPost({action:'scale',factor:e.deltaY<0?1.08:0.93})},{passive:false});
async function send(q){if(!q)return;energy=1;$('state').textContent='PROCESSING 處理中';
 $('log').innerHTML+=`<div><b>你</b> ${q}</div>`;$('log').scrollTop=1e9;
 try{const r=await(await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:q})})).json();
 $('log').innerHTML+=`<div><b>J.A.R.V.I.S.</b> ${r.reply}</div>`}catch(e){$('log').innerHTML+='<div>連線中斷。</div>'}
 $('log').scrollTop=1e9;$('state').textContent='STANDBY 待命';status()}
$('f').onsubmit=e=>{e.preventDefault();const v=$('in').value.trim();$('in').value='';send(v)};
document.querySelectorAll('[data-q]').forEach(b=>b.onclick=()=>send(b.dataset.q));
</script></body></html>"""


def serve_hud(jarvis, port: int = 8765) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # quiet
            pass

        def _send(self, body: bytes, content_type: str) -> None:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            if self.path == "/api/status":
                self._send(json.dumps(build_status(jarvis), ensure_ascii=False).encode(),
                           "application/json; charset=utf-8")
            else:
                self._send(HUD_HTML.encode(), "text/html; charset=utf-8")

        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length", 0))
            try:
                payload = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                payload = {}
            if self.path == "/api/preview":
                # 預覽變換只作用於預覽介面，不觸發工具/桌面控制。
                preview = getattr(jarvis, "preview", None)
                if preview is not None:
                    action = str(payload.get("action", ""))
                    if action == "drag":
                        preview.apply_drag(float(payload.get("dx", 0)),
                                           float(payload.get("dy", 0)))
                    elif action == "scale":
                        preview.apply_scale(float(payload.get("factor", 1)))
                    elif action == "reset":
                        preview.reset()
                self._send(json.dumps({"ok": True}).encode(),
                           "application/json; charset=utf-8")
                return
            text = str(payload.get("text", "")).strip()
            before = len(jarvis.mouth.history)
            if text:
                jarvis.handle(text)
            reply = "\n".join(jarvis.mouth.history[before:]) or "收到。"
            self._send(json.dumps({"reply": reply}, ensure_ascii=False).encode(),
                       "application/json; charset=utf-8")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True, name="jarvis-hud").start()
    return server
