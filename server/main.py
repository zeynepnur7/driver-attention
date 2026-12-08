"""FastAPI server: streams CV telemetry to clients (Unity, browser) over WebSocket.

Run (from the project root):
    uvicorn server.main:app --port 8000                 # real camera
    SOURCE=sim uvicorn server.main:app --port 8000      # no camera, scripted scenario

Environment variables:
    SOURCE        camera | sim            (default: camera)
    UPDATE_HZ     broadcast rate          (default: 10)
    CAMERA_INDEX  webcam index            (default: 0)
    SIM_SPEED     scenario speed factor   (default: 1, sim only)

Message format: docs/json_contract.md
"""
import asyncio
import json
import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

from .sources import CameraSource, SimulatedSource

SCHEMA_VERSION = "0.1"
STALE_SECONDS = 2.0     # no new CV result for this long -> stop broadcasting

log = logging.getLogger("server")


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def _default(o):
    if hasattr(o, "item"):          # numpy scalars
        return o.item()
    return str(o)


def dumps(obj):
    return json.dumps(obj, default=_default, separators=(",", ":"))


def build_config(update_hz):
    from fatigue import MonitorConfig, ScoringConfig
    m, s = MonitorConfig(), ScoringConfig()
    return {
        "update_hz": update_hz,
        "calibration_seconds": m.calib_seconds,
        "ear_threshold_ratio": m.ear_threshold_ratio,
        "head_down_pitch_deg": m.head_down_pitch,
        "look_away_yaw_deg": m.look_away_yaw,
        "head_hold_seconds": m.head_hold_seconds,
        "microsleep_seconds": m.microsleep_seconds,
        "perclos_window_seconds": m.perclos_window_seconds,
        "perclos_min_fill_seconds": m.perclos_min_fill_seconds,
        "face_lost_seconds": s.face_lost_seconds,
    }


def make_source():
    if os.getenv("SOURCE", "camera").lower() == "sim":
        return SimulatedSource(speed=float(os.getenv("SIM_SPEED", "1")))
    return CameraSource(int(os.getenv("CAMERA_INDEX", "0")))


async def broadcast(clients, text):
    """Send to every client; a slow or dead client is dropped, never waited for."""
    async def send(ws):
        try:
            await asyncio.wait_for(ws.send_text(text), timeout=1.0)
            return None
        except Exception:
            return ws

    for dead in await asyncio.gather(*(send(ws) for ws in list(clients))):
        if dead is not None:
            clients.discard(dead)


async def broadcaster(app):
    st = app.state
    loop = asyncio.get_running_loop()
    period = 1.0 / st.update_hz
    next_t = loop.time()
    while True:
        next_t += period
        if next_t < loop.time() - period:       # fell behind: don't burst
            next_t = loop.time()
        await asyncio.sleep(max(0.0, next_t - loop.time()))

        data = st.source.get_latest()
        age = st.source.latest_age()
        if data is None or age is None or age > STALE_SECONDS:
            continue

        data = dict(data)
        data.setdefault("face_detected", data.get("status") != "no_face")
        st.seq += 1
        if st.clients:
            await broadcast(st.clients, dumps({
                "type": "telemetry",
                "schema_version": SCHEMA_VERSION,
                "session_id": st.session_id,
                "seq": st.seq,
                "timestamp": now_iso(),
                "data": data,
            }))


@asynccontextmanager
async def lifespan(app):
    st = app.state
    st.update_hz = float(os.getenv("UPDATE_HZ", "10"))
    st.session_id = str(uuid.uuid4())
    st.started_wall = datetime.now().astimezone()
    st.seq = 0
    st.clients = set()
    st.source = make_source()
    st.source.start()
    st.config = build_config(st.update_hz)
    task = asyncio.create_task(broadcaster(app))
    log.warning("session %s started (source=%s, %.0f Hz)",
                st.session_id, st.source.kind, st.update_hz)
    try:
        yield
    finally:
        # NOTE: uvicorn closes WebSocket connections before this point, so a
        # "session_ended" message cannot be delivered from here. It will be sent
        # by the session-end endpoint once sessions are stored (database step).
        task.cancel()
        st.source.stop()


app = FastAPI(title="Driver Attention API", lifespan=lifespan)


def session_started_message(st):
    return dumps({
        "type": "session_started",
        "schema_version": SCHEMA_VERSION,
        "session_id": st.session_id,
        "timestamp": st.started_wall.isoformat(timespec="milliseconds"),
        "config": st.config,
    })


@app.websocket("/ws/live")
async def ws_live(ws: WebSocket):
    await ws.accept()
    st = ws.app.state
    await ws.send_text(session_started_message(st))
    st.clients.add(ws)
    try:
        while True:
            await ws.receive_text()      # we ignore client messages; this detects disconnects
    except WebSocketDisconnect:
        pass
    finally:
        st.clients.discard(ws)


@app.get("/health")
def health():
    st = app.state
    latest = st.source.get_latest()
    age = st.source.latest_age()
    return {
        "ok": st.source.error is None,
        "error": st.source.error,
        "source": st.source.kind,
        "session_id": st.session_id,
        "clients": len(st.clients),
        "update_hz": st.update_hz,
        "messages_sent": st.seq,
        "latest_state": None if latest is None else latest.get("state"),
        "latest_age_seconds": None if age is None else round(age, 2),
    }


@app.post("/calibration/restart")
def calibration_restart():
    app.state.source.restart_calibration()
    return {"ok": True}


@app.get("/", response_class=HTMLResponse)
def viewer():
    return VIEWER_HTML


VIEWER_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><title>Driver Attention - live</title>
<style>
 body{font-family:system-ui,sans-serif;margin:0;background:#111;color:#eee}
 #bar{padding:18px 24px;font-size:28px;font-weight:700;color:#000;background:#777}
 #grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;padding:16px 24px}
 .card{background:#1c1c1c;border-radius:8px;padding:12px}
 .card b{display:block;font-size:12px;color:#999;margin-bottom:4px;font-weight:600}
 .card span{font-size:22px}
 pre{margin:0 24px 24px;padding:12px;background:#1c1c1c;border-radius:8px;font-size:12px;overflow:auto}
 button{margin:0 24px 12px;padding:8px 14px}
</style></head><body>
<div id="bar">connecting...</div>
<button onclick="fetch('/calibration/restart',{method:'POST'})">Restart calibration</button>
<div id="grid"></div>
<pre id="raw"></pre>
<script>
const COLORS={ALERT:'#3ddc84',DISTRACTED:'#ffd54a',DROWSY:'#ff9f1a',CRITICAL:'#ff4d4d',NO_FACE:'#888',CALIBRATING:'#4dd0e1'};
const f=(v,d=1)=>v===null||v===undefined?'-':(typeof v==='number'?v.toFixed(d):v);
let n=0, t0=performance.now();
const ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/ws/live');
ws.onclose=()=>{bar.textContent='disconnected';bar.style.background='#777'};
ws.onmessage=e=>{
  const m=JSON.parse(e.data);
  if(m.type!=='telemetry'){raw.textContent=JSON.stringify(m,null,2);return}
  n++; const d=m.data, hz=n/((performance.now()-t0)/1000);
  bar.textContent=d.state+(d.calibration.active?'  '+Math.round(d.calibration.progress*100)+'%':'');
  bar.style.background=COLORS[d.state]||'#777';
  grid.innerHTML=[
   ['Fatigue',d.scores.fatigue],['Distraction',d.scores.distraction],
   ['EAR',f(d.eyes.ear,3)],['PERCLOS',d.perclos.ready?f(d.perclos.value,2):'-'],
   ['Pitch',f(d.head.pitch)],['Yaw',f(d.head.yaw)],['Roll',f(d.head.roll)],
   ['Blinks',d.eyes.blink_count],['Microsleeps',d.eyes.microsleep_count],
   ['Alerts',d.alerts.join(', ')||'-'],['Msg rate',hz.toFixed(1)+' Hz'],['seq',m.seq]
  ].map(([k,v])=>`<div class=card><b>${k}</b><span>${v===null?'-':v}</span></div>`).join('');
  raw.textContent=JSON.stringify(m,null,2);
};
</script></body></html>
"""
