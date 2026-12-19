#!/usr/bin/env python3
"""Thor Portal — one LAN front door for every model service on the Thor.

Runs on the Thor itself. Phones/laptops open http://thor.local (or :8100);
every generation call is proxied server-side so a device only ever talks to
this one origin. Direct service ports stay available for agents/scripts.
"""
import asyncio
import json
import math
import os
import subprocess
import time
import uuid
from pathlib import Path

import httpx
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse

HOME = Path.home()
COMFY = "http://127.0.0.1:8188"
VIDEO = "http://127.0.0.1:8210"
CODER = "http://127.0.0.1:8001"
OLLAMA = "http://127.0.0.1:11434"
JEV = "http://127.0.0.1:8077"
FOUNDRY = "http://127.0.0.1:8200"
GEN3D_H = "http://127.0.0.1:8215"
GEN3D_T = "http://127.0.0.1:8216"
FREEFALL_API = os.environ.get("FREEFALL_API", "http://127.0.0.1:8220")
COMFY_OUT = HOME / "image-studio/ComfyUI/output"
VIDEO_OUT = HOME / "video-studio/outputs"
FOUNDRY_OUT = HOME / "foundry/out"
LAN_IP = "192.168.0.78"

app = FastAPI(title="Thor Portal")
client = httpx.AsyncClient(timeout=httpx.Timeout(600.0, connect=10.0))

SERVICES = [
    ("coder", "Coder LLM — Qwen3-Coder-30B", 8001, "/v1/models"),
    ("jev", "JEV perception rack", 8077, "/cards"),
    ("comfy", "ComfyUI image engine", 8188, "/system_stats"),
    ("image-portal", "Image studio (classic)", 8190, "/"),
    ("foundry", "Foundry 3D factory", 8200, "/"),
    ("video", "Video studio — Wan2.2", 8210, "/health"),
    ("gen3d-hunyuan", "Hunyuan3D-2.1 photo→3D", 8215, "/health"),
    ("gen3d-triposg", "TripoSG photo→3D", 8216, "/health"),
    ("ollama", "Ollama chat models", 11434, "/api/tags"),
    ("agent", "Thor Agent — Forge", 8230, "/health"),
]

CSS = """
:root{--bg:#0d1117;--card:#161b22;--line:#30363d;--tx:#e6edf3;--mut:#8b949e;--acc:#f0883e;--ok:#3fb950;--bad:#f85149}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:16px/1.5 -apple-system,system-ui,Segoe UI,Roboto,sans-serif}
header{position:sticky;top:0;background:#0d1117ee;backdrop-filter:blur(6px);border-bottom:1px solid var(--line);padding:10px 16px;z-index:5}
header b{font-size:19px}header .sub{color:var(--mut);font-size:13px}
nav{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
nav a{color:var(--tx);text-decoration:none;border:1px solid var(--line);border-radius:999px;padding:6px 14px;font-size:14px;background:var(--card)}
nav a.on{border-color:var(--acc);color:var(--acc)}
main{max-width:860px;margin:0 auto;padding:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px;margin:0 0 14px}
.card h2{margin:0 0 6px;font-size:18px}.card h3{margin:14px 0 6px;font-size:15px;color:var(--acc)}
.mut{color:var(--mut);font-size:14px}.ok{color:var(--ok)}.bad{color:var(--bad)}
label{display:block;margin:12px 0 4px;font-size:14px;color:var(--mut)}
input[type=text],textarea,select{width:100%;background:#0d1117;border:1px solid var(--line);border-radius:10px;color:var(--tx);padding:11px;font-size:16px}
textarea{min-height:84px}input[type=file]{margin:6px 0}
.row{display:flex;gap:10px;flex-wrap:wrap}.row>div{flex:1;min-width:130px}
button{background:var(--acc);color:#14100c;border:0;border-radius:10px;padding:13px 20px;font-size:16px;font-weight:600;width:100%;margin-top:14px;cursor:pointer}
button.ghost{background:var(--card);color:var(--tx);border:1px solid var(--line)}
code,pre{background:#0d1117;border:1px solid var(--line);border-radius:8px;padding:2px 6px;font-size:13px}
pre{padding:10px;overflow-x:auto;white-space:pre-wrap;word-break:break-all}
img.out,video.out{width:100%;border-radius:12px;border:1px solid var(--line);margin-top:10px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}
.grid img{width:100%;border-radius:10px;border:1px solid var(--line)}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:7px}
.big{font-size:26px;font-weight:700}.addr{font-size:20px;font-weight:700;color:var(--acc)}
.chatlog{display:flex;flex-direction:column;gap:8px;margin:10px 0}
.msg{padding:10px 12px;border-radius:12px;max-width:92%;white-space:pre-wrap}
.msg.u{align-self:flex-end;background:#1f3a5f}.msg.a{align-self:flex-start;background:#21262d}
.spin{color:var(--acc)}a{color:var(--acc)}
"""

def page(title, active, body):
    nav = "".join(
        f'<a href="{href}" class="{"on" if key == active else ""}">{label}</a>'
        for key, href, label in [
            ("prompt", "/", "Prompt"), ("iterate", "/iterate", "Iterate"), ("showcase", "/showcase", "Showcase"),
            ("agent", "/agent", "Agent"), ("image", "/image", "Images"),
            ("video", "/video", "Video"), ("chat", "/chat", "Chat"), ("perception", "/perception", "Perception"),
            ("3d", "/3d", "3D"), ("freefall", "/freefall", "Freefall"), ("display", "/display", "Display"),
            ("neon-brass", "/neon-brass/", "Neon Brass"),
            ("arena", "/arena/", "Thor Arena"),
            ("status", "/status", "Status"),
        ])
    return HTMLResponse(f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title} — Thor</title>
<style>{CSS}</style></head><body>
<header><b>Thor</b> <span class="sub">models on your network — thor.local</span><nav>{nav}</nav></header>
<main>{body}</main></body></html>""")

_probe_cache = {"t": 0, "data": None}
_probe_lock = asyncio.Lock()

async def probe_services():
    if time.time() - _probe_cache["t"] < 8 and _probe_cache["data"]:
        return _probe_cache["data"]
    async with _probe_lock:
        if time.time() - _probe_cache["t"] < 8 and _probe_cache["data"]:
            return _probe_cache["data"]
        async def one(sid, name, port, path):
            try:
                r = await client.get(f"http://127.0.0.1:{port}{path}", timeout=1.5)
                up = r.status_code == 200
            except Exception:
                up = False
            return {"id": sid, "name": name, "port": port, "up": up,
                    "url": f"http://thor.local:{port}", "ip_url": f"http://{LAN_IP}:{port}"}
        out = await asyncio.gather(*(one(*s) for s in SERVICES))
        _probe_cache.update(t=time.time(), data=out)
        return out

_stats_cache = {"t": 0.0, "data": None}

def thor_stats():
    if _stats_cache["data"] is not None and time.time() - _stats_cache["t"] < 5:
        return _stats_cache["data"]
    stats = _thor_stats_compute()
    _stats_cache.update(t=time.time(), data=stats)
    return stats

async def thor_stats_async():
    # nvidia-smi subprocess must never block the event loop (2026-12-17 incident:
    # /api/status took 11 s under CPU saturation and phone browsers timed out).
    if _stats_cache["data"] is not None and time.time() - _stats_cache["t"] < 5:
        return _stats_cache["data"]
    return await asyncio.to_thread(thor_stats)

def _thor_stats_compute():
    stats = {}
    try:
        mem = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, v = line.split(":", 1)
            mem[k] = int(v.split()[0]) // 1024
        stats["ram_used_gb"] = round((mem["MemTotal"] - mem["MemAvailable"]) / 1024, 1)
        stats["ram_available_gb"] = round(mem["MemAvailable"] / 1024, 1)
        stats["ram_total_gb"] = round(mem["MemTotal"] / 1024, 1)
    except Exception:
        pass
    try:
        st = os.statvfs("/")
        stats["disk_free_gb"] = round(st.f_bavail * st.f_frsize / 1e9)
    except Exception:
        pass
    try:
        g = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=2)
        util, temp = g.stdout.strip().split(",")
        stats["gpu_util"] = int(util); stats["gpu_temp"] = int(temp)
    except Exception:
        pass
    return stats

@app.get("/api/status")
async def api_status():
    return {"services": await probe_services(), "thor": await thor_stats_async(),
            "lan": {"name": "thor.local", "ip": LAN_IP}}

@app.get("/status")
async def home():
    svcs = await probe_services()
    st = await thor_stats_async()
    rows = "".join(
        f'<div><span class="dot" style="background:{"var(--ok)" if s["up"] else "var(--bad)"}"></span>'
        f'<b>{s["name"]}</b> <span class="mut">:{s["port"]}</span> '
        f'<a href="{s["url"]}">open</a></div>' for s in svcs)
    stat_line = " · ".join(x for x in [
        f'GPU {st.get("gpu_util", "?")}% · {st.get("gpu_temp", "?")}°C' if "gpu_util" in st else "",
        f'RAM {st.get("ram_used_gb", "?")}/{st.get("ram_total_gb", "?")} GB ({st.get("ram_available_gb", "?")} available)' if "ram_used_gb" in st else "",
        f'{st.get("disk_free_gb", "?")} GB free' if "disk_free_gb" in st else ""] if x)
    body = f"""
<div class="card"><div class="addr">thor.local</div>
<p class="mut">Every model on the Thor, from any phone or laptop on this Wi-Fi.
If <code>thor.local</code> does not resolve, use <code>http://{LAN_IP}</code>.</p>
<p>{stat_line}</p></div>
<div class="card"><h2>Make something</h2>
<p><a href="/image">🖼 Images</a> — SDXL, SDXL Lightning (fast), FLUX.1-dev</p>
<p><a href="/video">🎬 Video</a> — Wan2.2 text-to-video and image-to-video</p>
<p><a href="/chat">💬 Chat</a> — Qwen3-Coder-30B + Ollama models</p>
<p><a href="/perception">👁 Perception</a> — JEV judge + image/video embeddings</p>
<p><a href="/3d">🧊 3D Studio</a> — photo→3D (Hunyuan3D-2.1, TripoSG) + Foundry parametric assets</p>
<p><a href="/freefall">🪂 Freefall</a> — talk to a desktop, it clicks (voice + screen agent)</p></div>
<div class="card"><h2>Services</h2>{rows}
<p class="mut">Direct ports work from laptops and agents too — each page below lists its API.</p></div>
<div class="card"><h2>How this works</h2>
<p class="mut">The Thor (Jetson AGX Thor, 122 GB) hosts every model. This portal proxies your
requests to the right service, so your phone only ever talks to one address. Generation runs
on the Thor's GPU; your device just sends prompts and shows results. First request to a cold
model takes longer while it loads (video ~70 s); after that it stays warm.</p></div>"""
    body += reach_card()
    return page("Status", "status", body)

# ---------- images (ComfyUI) ----------

PROMPT_DEFAULT = "fishing boat at dawn in Sitka harbor, golden light on calm water, spruce-covered mountains behind, photorealistic, detailed"
NEG_DEFAULT = "blurry, deformed, watermark, low quality"

def wf_sdxl(prompt, neg, seed, w, h, lightning=False):
    wf = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "sd_xl_base_1.0.safetensors"}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": ["1", 1]}},
        "4": {"class_type": "EmptyLatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "5": {"class_type": "KSampler", "inputs": {"seed": seed, "steps": 25, "cfg": 7.0,
              "sampler_name": "euler", "scheduler": "normal", "denoise": 1.0,
              "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0]}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"filename_prefix": "portal", "images": ["6", 0]}},
    }
    if lightning:
        wf["8"] = {"class_type": "LoraLoader", "inputs": {"lora_name": "sdxl_lightning_4step_lora.safetensors",
                   "strength_model": 1.0, "strength_clip": 1.0, "model": ["1", 0], "clip": ["1", 1]}}
        wf["2"]["inputs"]["clip"] = ["8", 1]; wf["3"]["inputs"]["clip"] = ["8", 1]
        wf["5"]["inputs"].update(model=["8", 0], steps=4, cfg=1.0, scheduler="sgm_uniform")
    return wf

def wf_flux(prompt, seed, w, h):
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "flux1-dev.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "DualCLIPLoader", "inputs": {"clip_name1": "clip_l.safetensors",
              "clip_name2": "t5xxl_fp8_e4m3fn.safetensors", "type": "flux"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["2", 0]}},
        "5": {"class_type": "FluxGuidance", "inputs": {"guidance": 3.5, "conditioning": ["4", 0]}},
        "6": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "7": {"class_type": "ModelSamplingFlux", "inputs": {"max_shift": 1.15, "base_shift": 0.5,
              "width": w, "height": h, "model": ["1", 0]}},
        "8": {"class_type": "KSampler", "inputs": {"seed": seed, "steps": 20, "cfg": 1.0,
              "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0,
              "model": ["7", 0], "positive": ["5", 0], "negative": ["5", 0], "latent_image": ["6", 0]}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
        "10": {"class_type": "SaveImage", "inputs": {"filename_prefix": "portal", "images": ["9", 0]}},
    }

async def comfy_run(wf):
    r = await client.post(f"{COMFY}/prompt", json={"prompt": wf, "client_id": uuid.uuid4().hex})
    r.raise_for_status()
    pid = r.json()["prompt_id"]
    t0 = time.time()
    while time.time() - t0 < 900:
        h = (await client.get(f"{COMFY}/history/{pid}")).json()
        if pid in h:
            entry = h[pid]
            status = entry.get("status", {})
            if status.get("status_str") == "error":
                raise RuntimeError(str(status.get("messages"))[:400])
            for node in entry.get("outputs", {}).values():
                for img in node.get("images", []):
                    return img["filename"], round(time.time() - t0, 1)
        await asyncio.sleep(2)
    raise TimeoutError("image generation timed out")

@app.post("/api/image/generate")
async def image_generate(model: str = Form("sdxl"), prompt: str = Form(...),
                         negative: str = Form(NEG_DEFAULT), seed: int = Form(4242),
                         size: str = Form("1024x1024")):
    w, h = (int(x) for x in size.split("x"))
    if model == "flux":
        wf = wf_flux(prompt, seed, w, h)
    elif model == "lightning":
        wf = wf_sdxl(prompt, negative, seed, w, h, lightning=True)
    else:
        wf = wf_sdxl(prompt, negative, seed, w, h)
    try:
        fname, secs = await comfy_run(wf)
    except Exception as e:
        return JSONResponse({"error": str(e)[:400]}, status_code=502)
    return {"file": fname, "url": f"/media/image/{fname}", "seconds": secs, "model": model}

@app.get("/media/image/{name}")
async def media_image(name: str):
    p = (COMFY_OUT / name).resolve()
    if p.parent != COMFY_OUT.resolve() or not p.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    return FileResponse(p)

@app.get("/image")
async def image_page():
    recent = sorted(COMFY_OUT.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)[:12] \
        if COMFY_OUT.exists() else []
    grid = "".join(f'<a href="/media/image/{p.name}"><img src="/media/image/{p.name}" loading="lazy"></a>' for p in recent)
    body = f"""
<div class="card"><h2>Generate an image</h2>
<label>Model</label><select id="model">
<option value="lightning">SDXL Lightning — fastest (~5 s)</option>
<option value="sdxl">SDXL base — balanced (~15 s)</option>
<option value="flux">FLUX.1-dev — best quality (~60–90 s)</option></select>
<label>Prompt</label><textarea id="prompt">{PROMPT_DEFAULT}</textarea>
<label>Negative prompt (SDXL only)</label><input type="text" id="neg" value="{NEG_DEFAULT}">
<div class="row"><div><label>Size</label><select id="size">
<option>1024x1024</option><option>1216x832</option><option>832x1216</option><option>768x768</option></select></div>
<div><label>Seed</label><input type="text" id="seed" value="4242"></div></div>
<button id="go">Generate</button><p id="st" class="mut"></p><div id="out"></div></div>
<div class="card"><h2>Recent</h2><div class="grid">{grid}</div></div>
<div class="card"><h2>How to use</h2>
<p class="mut">Describe the picture, pick a model, tap Generate. Lightning is for quick drafts;
FLUX is slow and gorgeous. Same seed + prompt = same picture; change the seed for variations.
Tap any recent image to open it full-size, then long-press to save it to your phone.</p>
<h3>For laptops &amp; agents</h3>
<p class="mut">Full ComfyUI UI/API at <code>http://thor.local:8188</code>. Through this portal:</p>
<pre>curl -X POST http://thor.local/api/image/generate \\
  -d model=flux -d seed=7 -d size=1024x1024 \\
  --data-urlencode "prompt=a lighthouse in a storm"</pre></div>
<script>
document.getElementById('go').onclick=async()=>{{
 const st=document.getElementById('st'),out=document.getElementById('out');
 st.innerHTML='<span class="spin">Generating on the Thor…</span>';out.innerHTML='';
 const fd=new FormData();
 fd.append('model',document.getElementById('model').value);
 fd.append('prompt',document.getElementById('prompt').value);
 fd.append('negative',document.getElementById('neg').value);
 fd.append('seed',document.getElementById('seed').value);
 fd.append('size',document.getElementById('size').value);
 try{{const r=await fetch('/api/image/generate',{{method:'POST',body:fd}});const d=await r.json();
  if(d.error){{st.textContent='Error: '+d.error;return}}
  st.textContent='Done in '+d.seconds+' s · '+d.model;
  out.innerHTML='<img class="out" src="'+d.url+'">';
 }}catch(e){{st.textContent='Failed: '+e}}}};
</script>"""
    return page("Images", "image", body)

# ---------- video (Wan2.2 studio :8210) ----------

@app.post("/api/video/generate")
async def video_generate(prompt: str = Form(...), preset: str = Form("standard"),
                         seed: int = Form(4242), image: UploadFile | None = File(None)):
    presets = {"quick": (640, 368, 25, 24), "standard": (832, 480, 49, 24), "long": (832, 480, 81, 24)}
    w, h, frames, steps = presets.get(preset, presets["standard"])
    payload = {"prompt": prompt, "width": w, "height": h, "num_frames": frames,
               "num_inference_steps": steps, "seed": seed, "fps": 24}
    if image is not None and image.filename:
        import base64
        payload["image_b64"] = base64.b64encode(await image.read()).decode()
    try:
        r = await client.post(f"{VIDEO}/generate", json=payload)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        return JSONResponse({"error": str(e)[:400]}, status_code=502)

@app.get("/api/video/jobs/{job_id}")
async def video_job(job_id: str):
    r = await client.get(f"{VIDEO}/jobs/{job_id}")
    return JSONResponse(r.json(), status_code=r.status_code)

@app.get("/media/video/{name}")
async def media_video(name: str):
    p = (VIDEO_OUT / name).resolve()
    if p.parent != VIDEO_OUT.resolve() or not p.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    return FileResponse(p, media_type="video/mp4")

@app.get("/video")
async def video_page():
    clips = sorted(VIDEO_OUT.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)[:6] \
        if VIDEO_OUT.exists() else []
    items = "".join(f'<video class="out" controls playsinline src="/media/video/{p.name}"></video>'
                    f'<p class="mut">{p.name}</p>' for p in clips)
    body = f"""
<div class="card"><h2>Generate a video</h2>
<label>Prompt — describe the motion</label>
<textarea id="prompt">fishing boat at dawn in Sitka harbor, golden light on calm water, gentle waves, spruce-covered mountains behind, slow cinematic drift</textarea>
<label>Start from a photo (optional — image-to-video)</label>
<input type="file" id="img" accept="image/*">
<div class="row"><div><label>Preset</label><select id="preset">
<option value="quick">Quick draft — 25 frames, ~1 min</option>
<option value="standard" selected>Standard — 49 frames, 832×480</option>
<option value="long">Long — 81 frames, 832×480</option></select></div>
<div><label>Seed</label><input type="text" id="seed" value="4242"></div></div>
<button id="go">Generate video</button><p id="st" class="mut"></p><div id="out"></div></div>
<div class="card"><h2>Recent clips</h2>{items or '<p class="mut">No clips yet.</p>'}</div>
<div class="card"><h2>How to use</h2>
<p class="mut">Wan2.2-TI2V-5B runs on the Thor. Text alone makes a clip from scratch; add a photo
and the clip starts from that exact frame and animates it — try generating an image first, then
animating it here. First job after idle loads the model (~70 s); standard clips then take a
minute or two. Jobs queue one at a time.</p>
<h3>For laptops &amp; agents</h3>
<pre>curl -X POST http://thor.local:8210/generate -H 'Content-Type: application/json' \\
  -d '{{"prompt":"waves rolling into a rocky cove","width":832,"height":480,"num_frames":49,"num_inference_steps":30,"seed":7}}'
curl http://thor.local:8210/jobs/JOB_ID
curl http://thor.local:8210/outputs/JOB_ID.mp4 -o clip.mp4</pre></div>
<script>
document.getElementById('go').onclick=async()=>{{
 const st=document.getElementById('st'),out=document.getElementById('out');out.innerHTML='';
 const fd=new FormData();
 fd.append('prompt',document.getElementById('prompt').value);
 fd.append('preset',document.getElementById('preset').value);
 fd.append('seed',document.getElementById('seed').value);
 const f=document.getElementById('img').files[0]; if(f) fd.append('image',f);
 st.innerHTML='<span class="spin">Submitting…</span>';
 try{{const r=await fetch('/api/video/generate',{{method:'POST',body:fd}});const d=await r.json();
  if(d.error){{st.textContent='Error: '+d.error;return}}
  const jid=d.job_id;
  const poll=async()=>{{const jr=await fetch('/api/video/jobs/'+jid);const j=await jr.json();
   if(j.status==='done'){{st.textContent='Done — load '+j.load_s+' s, generation '+j.gen_s+' s';
    out.innerHTML='<video class="out" controls playsinline autoplay src="/media/video/'+j.file+'"></video>';return}}
   if(j.status==='failed'){{st.textContent='Failed: '+(j.error||'unknown');return}}
   st.innerHTML='<span class="spin">'+j.status+'…</span>'; setTimeout(poll,3000)}};
  poll();
 }}catch(e){{st.textContent='Failed: '+e}}}};
</script>"""
    return page("Video", "video", body)

# ---------- chat (coder :8001 + ollama :11434) ----------

@app.get("/api/chat/models")
async def chat_models():
    models = [{"id": "coder:Qwen3-Coder-30B-A3B-Instruct", "label": "Qwen3-Coder-30B (fast, code)"}]
    try:
        r = await client.get(f"{OLLAMA}/api/tags", timeout=5)
        for m in r.json().get("models", []):
            models.append({"id": f"ollama:{m['name']}", "label": m["name"]})
    except Exception:
        pass
    return {"models": models}

@app.post("/api/chat")
async def chat(payload: dict):
    model = payload.get("model", "coder:Qwen3-Coder-30B-A3B-Instruct")
    messages = payload.get("messages", [])
    if ":" in model and model.split(":", 1)[0] in ("coder", "ollama"):
        backend, name = model.split(":", 1)
    else:
        backend, name = ("coder", model) if "coder" in model.lower() else ("ollama", model)
    base = CODER if backend == "coder" else OLLAMA
    try:
        r = await client.post(f"{base}/v1/chat/completions",
                              json={"model": name, "messages": messages, "stream": False})
        r.raise_for_status()
        return r.json()
    except Exception as e:
        return JSONResponse({"error": str(e)[:400]}, status_code=502)

@app.get("/chat")
async def chat_page():
    body = """
<div class="card"><h2>Chat with a Thor model</h2>
<label>Model</label><select id="model"></select>
<div class="chatlog" id="log"></div>
<label>Message</label><textarea id="msg" placeholder="Ask anything…"></textarea>
<button id="go">Send</button><p id="st" class="mut"></p></div>
<div class="card"><h2>How to use</h2>
<p class="mut">Qwen3-Coder-30B is the fast resident brain (~63 tokens/s) — best for code and
agent work. Ollama models include qwen3.5:9b (can see images via its API) and Nemotron
variants; first reply from an Ollama model includes its load time.</p>
<h3>For laptops &amp; agents</h3>
<p class="mut">Both speak the OpenAI API. Point any client at:</p>
<pre>Base URL:  http://thor.local:8001/v1   (Coder-30B)
Base URL:  http://thor.local:11434/v1  (Ollama models)
API key:   anything (e.g. "local")</pre>
<pre>curl http://thor.local:8001/v1/chat/completions -H 'Content-Type: application/json' \\
  -d '{"model":"Qwen3-Coder-30B-A3B-Instruct","messages":[{"role":"user","content":"hi"}]}'</pre></div>
<script>
let hist=[];
fetch('/api/chat/models').then(r=>r.json()).then(d=>{
 const s=document.getElementById('model');
 d.models.forEach(m=>{const o=document.createElement('option');o.value=m.id;o.textContent=m.label;s.appendChild(o)})});
document.getElementById('go').onclick=async()=>{
 const log=document.getElementById('log'),st=document.getElementById('st');
 const text=document.getElementById('msg').value.trim(); if(!text)return;
 document.getElementById('msg').value='';
 hist.push({role:'user',content:text});
 log.innerHTML+='<div class="msg u"></div>'; log.lastChild.textContent=text;
 st.innerHTML='<span class="spin">Thinking…</span>';
 try{const r=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},
   body:JSON.stringify({model:document.getElementById('model').value,messages:hist})});
  const d=await r.json(); st.textContent='';
  if(d.error){st.textContent='Error: '+d.error;return}
  const reply=d.choices[0].message.content; hist.push({role:'assistant',content:reply});
  log.innerHTML+='<div class="msg a"></div>'; log.lastChild.textContent=reply;
  log.lastChild.scrollIntoView();
 }catch(e){st.textContent='Failed: '+e}};
</script>"""
    return page("Chat", "chat", body)

# ---------- perception (JEV :8077) ----------

@app.post("/api/perception/judge")
async def judge(text: str = Form(...), question: str = Form("Is this text coherent?")):
    r = await client.post(f"{JEV}/judge", json={"text": text, "question": question})
    return JSONResponse(r.json(), status_code=r.status_code)

@app.post("/api/perception/similarity")
async def similarity(a: UploadFile = File(...), b: UploadFile = File(...)):
    async def embed(f: UploadFile):
        r = await client.post(f"{JEV}/embed/image",
                              files={"file": (f.filename or "img", await f.read())})
        r.raise_for_status()
        return r.json()["embedding"]
    try:
        ea, eb = await embed(a), await embed(b)
    except Exception as e:
        return JSONResponse({"error": str(e)[:400]}, status_code=502)
    dot = sum(x * y for x, y in zip(ea, eb))
    na = math.sqrt(sum(x * x for x in ea)); nb = math.sqrt(sum(y * y for y in eb))
    return {"cosine_similarity": round(dot / (na * nb), 4), "dim": len(ea)}

@app.get("/perception")
async def perception_page():
    body = """
<div class="card"><h2>JEV judge — does this text hold together?</h2>
<label>Text</label><textarea id="jtext">The harbour was calm and the boats rested at anchor.</textarea>
<label>Question</label><input type="text" id="jq" value="Is this text coherent?">
<button id="jgo">Judge</button><p id="jst" class="mut"></p><pre id="jout"></pre></div>
<div class="card"><h2>Image similarity — I-JEPA embeddings</h2>
<label>Image A</label><input type="file" id="ia" accept="image/*">
<label>Image B</label><input type="file" id="ib" accept="image/*">
<button id="sgo">Compare</button><p id="sst" class="mut"></p></div>
<div class="card"><h2>How to use</h2>
<p class="mut">The JEV rack is the Thor's perception shelf: a semantic judge that scores whether
text supports a claim, I-JEPA image embeddings (1280-dim) for similarity/search, and V-JEPA 2
video embeddings. Similarity near 1.0 = near-duplicate scenes; near 0 = unrelated.</p>
<h3>For laptops &amp; agents</h3>
<pre>curl -X POST http://thor.local:8077/judge -H 'Content-Type: application/json' \\
  -d '{"text":"...","question":"Is this coherent?"}'
curl -X POST http://thor.local:8077/embed/image -F file=@photo.jpg
curl -X POST http://thor.local:8077/embed/video -F file=@clip.mp4
curl http://thor.local:8077/cards   # full toolcard registry</pre></div>
<script>
document.getElementById('jgo').onclick=async()=>{
 const fd=new FormData();fd.append('text',document.getElementById('jtext').value);
 fd.append('question',document.getElementById('jq').value);
 const st=document.getElementById('jst');st.innerHTML='<span class="spin">Judging…</span>';
 const r=await fetch('/api/perception/judge',{method:'POST',body:fd});const d=await r.json();
 st.textContent='';document.getElementById('jout').textContent=JSON.stringify(d,null,2)};
document.getElementById('sgo').onclick=async()=>{
 const fd=new FormData();
 fd.append('a',document.getElementById('ia').files[0]);fd.append('b',document.getElementById('ib').files[0]);
 const st=document.getElementById('sst');st.innerHTML='<span class="spin">Embedding…</span>';
 const r=await fetch('/api/perception/similarity',{method:'POST',body:fd});const d=await r.json();
 st.textContent=d.error?('Error: '+d.error):('Cosine similarity: '+d.cosine_similarity+'  ('+d.dim+'-dim embeddings)')};
</script>"""
    return page("Perception", "perception", body)

# ---------- 3D foundry ----------

ARCHETYPES = ["fishing_boat", "harbor_house", "pier", "spruce", "terrain"]

@app.post("/api/3d/mint")
async def mint(archetype: str = Form(...), seed: int = Form(4242)):
    if archetype not in ARCHETYPES:
        return JSONResponse({"error": "unknown archetype"}, status_code=400)
    try:
        proc = await asyncio.create_subprocess_exec(
            "python3", "mint.py", "mint", "--archetype", archetype, "--seed", str(seed),
            cwd=str(HOME / "foundry"), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=300)
        result = None
        for line in out.decode().splitlines():
            line = line.strip()
            if line.startswith("{") and '"minted"' in line:
                result = json.loads(line)
        if result is None:
            raise RuntimeError(out.decode()[-300:])
    except Exception as e:
        return JSONResponse({"error": str(e)[:400]}, status_code=502)
    glb = Path(result["glb"])
    preview = None
    for cand in glb.parent.glob("*.png"):
        preview = f"/media/foundry/{archetype}/seed-{seed}/{cand.name}"
        break
    return {"result": result, "glb_url": f"/media/foundry/{archetype}/seed-{seed}/{glb.name}",
            "preview": preview}

@app.get("/media/foundry/{archetype}/{seeddir}/{name}")
async def media_foundry(archetype: str, seeddir: str, name: str):
    p = (FOUNDRY_OUT / archetype / seeddir / name).resolve()
    if FOUNDRY_OUT.resolve() not in p.parents or not p.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    return FileResponse(p)


# ---------- diffusion 3D (Hunyuan3D-2.1 :8215, TripoSG :8216) ----------

GEN3D_ENGINES = {
    "hunyuan": (GEN3D_H, "hunyuan", False),
    "hunyuan-paint": (GEN3D_H, "hunyuan", True),
    "triposg": (GEN3D_T, "triposg", False),
}
GEN3D_DIRS = {"hunyuan": HOME / "gen3d-studio/outputs/hunyuan",
              "triposg": HOME / "gen3d-studio/outputs/triposg"}

@app.post("/api/3d/generate")
async def gen3d_generate(engine: str = Form("triposg"), seed: int = Form(4242),
                         steps: int = Form(50), gallery: str = Form(""),
                         image: UploadFile | None = File(None)):
    if engine not in GEN3D_ENGINES:
        return JSONResponse({"error": "unknown engine"}, status_code=400)
    base, sub, paint = GEN3D_ENGINES[engine]
    import base64
    if image is not None and image.filename:
        raw = await image.read()
    elif gallery:
        p = (COMFY_OUT / gallery).resolve()
        if p.parent != COMFY_OUT.resolve() or not p.exists():
            return JSONResponse({"error": "gallery image not found"}, status_code=404)
        raw = p.read_bytes()
    else:
        return JSONResponse({"error": "upload an image or pick one from the gallery"},
                            status_code=400)
    payload = {"image_b64": base64.b64encode(raw).decode(),
               "seed": seed, "steps": max(5, min(steps, 100))}
    if sub == "hunyuan":
        payload["paint"] = paint
    try:
        r = await client.post(f"{base}/generate", json=payload, timeout=30)
        r.raise_for_status()
        d = r.json()
    except Exception as e:
        return JSONResponse({"error": f"{engine} service unreachable: {e}"[:300]},
                            status_code=502)
    return {"job_id": d["job_id"], "engine": engine, "status": d.get("status", "queued")}

@app.get("/api/3d/jobs/{engine}/{job_id}")
async def gen3d_job(engine: str, job_id: str):
    if engine not in GEN3D_ENGINES:
        return JSONResponse({"error": "unknown engine"}, status_code=400)
    base, sub, _paint = GEN3D_ENGINES[engine]
    try:
        r = await client.get(f"{base}/jobs/{job_id}", timeout=10)
        d = r.json()
    except Exception as e:
        return JSONResponse({"error": str(e)[:300]}, status_code=502)
    if r.status_code != 200:
        return JSONResponse(d, status_code=r.status_code)
    d["engine"] = engine
    if d.get("status") == "done":
        outdir = GEN3D_DIRS[sub]
        if d.get("preview"):
            d["preview_url"] = f"/media/gen3d/{sub}/{d['preview']}"
        if d.get("file"):
            d["glb_url"] = f"/media/gen3d/{sub}/{d['file']}"
            try:
                d["size_bytes"] = (outdir / d["file"]).stat().st_size
            except Exception:
                pass
    return d

@app.get("/media/gen3d/{sub}/{name}")
async def media_gen3d_file(sub: str, name: str):
    if sub not in GEN3D_DIRS:
        return JSONResponse({"error": "not found"}, status_code=404)
    base = GEN3D_DIRS[sub]
    p = (base / name).resolve()
    if p.parent != base.resolve() or not p.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    return FileResponse(p)

def _gen3d_recent(limit=6):
    items = []
    for sub, outdir in GEN3D_DIRS.items():
        try:
            jobs = sorted(outdir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        except Exception:
            jobs = []
        for jf in jobs[:limit]:
            try:
                d = json.loads(jf.read_text())
            except Exception:
                continue
            if d.get("status") != "done" or not d.get("file"):
                continue
            label = "Hunyuan3D-2.1" + (" + paint" if d.get("paint") else "") if sub == "hunyuan" else "TripoSG"
            secs = d.get("shape_s") or d.get("gen_s")
            items.append((jf.stat().st_mtime, sub, d, label, secs))
    items.sort(reverse=True)
    cards = ""
    for _mt, sub, d, label, secs in items[:limit]:
        prev = (f'<img src="/media/gen3d/{sub}/{d["preview"]}" loading="lazy">'
                if d.get("preview") else "")
        cards += (f'<div>{prev}<p class="mut">{label} · {d.get("faces", "?")} faces'
                  f'{" · " + str(secs) + " s" if secs else ""}<br>'
                  f'<a href="/media/gen3d/{sub}/{d["file"]}">GLB</a></p></div>')
    return cards

@app.get("/3d")
async def foundry_page():
    opts = "".join(f'<option>{a}</option>' for a in ARCHETYPES)
    gallery = sorted(COMFY_OUT.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)[:8] \
        if COMFY_OUT.exists() else []
    thumbs = "".join(
        f'<img src="/media/image/{p.name}" data-name="{p.name}" loading="lazy" '
        f'style="cursor:pointer" onclick="pick(this)">' for p in gallery)
    recent3d = _gen3d_recent()
    body = f"""
<div class="card"><h2>Photo → 3D model</h2>
<p class="mut">One photo of a whole object in, a GLB mesh out. Whole subject in frame,
plain background works best. Jobs run one at a time on the Thor's GPU.</p>
<label>Engine</label><select id="engine">
<option value="triposg">TripoSG — fastest (~30 s, shape only, no textures)</option>
<option value="hunyuan">Hunyuan3D-2.1 — shape (~2 min)</option>
<option value="hunyuan-paint">Hunyuan3D-2.1 + PBR paint — textured (~7 min)</option></select>
<label>Photo — upload one…</label><input type="file" id="photo" accept="image/*">
<label>…or pick a recent generated image</label>
<div class="grid" id="thumbs">{thumbs}</div>
<div class="row"><div><label>Seed</label><input type="text" id="dseed" value="4242"></div>
<div><label>Steps</label><input type="text" id="dsteps" value="50"></div></div>
<button id="dgo">Generate 3D model</button><p id="dst" class="mut"></p><div id="dout"></div></div>
<div class="card"><h2>Recent photo→3D</h2><div class="grid">{recent3d}</div></div>
<div class="card"><h2>Mint a parametric asset (Foundry)</h2>
<div class="row"><div><label>Archetype</label><select id="arch">{opts}</select></div>
<div><label>Seed</label><input type="text" id="seed" value="4242"></div></div>
<button id="go">Mint</button><p id="st" class="mut"></p><div id="out"></div></div>
<div class="card"><h2>How to use</h2>
<p class="mut"><b>Photo→3D</b> turns a picture into a mesh: TripoSG is the quick draft,
Hunyuan3D-2.1 is the quality shape, and its paint pass adds PBR textures (color, metalness,
roughness) so the model looks right in Blender or a game engine. First job after idle pays a
~1 min model load. <b>Foundry</b> is the parametric factory: seed + archetype fully determine
the asset, rendered in about two seconds — same seed = same asset, forever. For the full
builder (describe it in words, watch it appear in live Blender), open the
<a href="http://thor.local:8200">Foundry portal</a>.</p>
<h3>For laptops &amp; agents</h3>
<pre># through this portal:
curl -X POST http://thor.local/api/3d/generate -F engine=hunyuan-paint -F seed=4242 -F steps=50 -F image=@photo.jpg
curl http://thor.local/api/3d/jobs/hunyuan-paint/JOB_ID
# direct services (base64 JSON):
curl -X POST http://thor.local:8215/generate -H 'Content-Type: application/json' \\
  -d '{{"image_b64":"&lt;base64&gt;","seed":4242,"steps":50,"paint":true}}'
curl http://thor.local:8215/jobs/JOB_ID
curl -O http://thor.local:8215/outputs/JOB_ID-painted.glb
# TripoSG (shape only): same calls on :8216, outputs/JOB_ID.glb
# Foundry mint:
curl -X POST http://thor.local/api/3d/mint -d archetype=fishing_boat -d seed=7</pre></div>
<script>
let picked='';
function pick(el){{picked=el.dataset.name;
 document.querySelectorAll('#thumbs img').forEach(i=>i.style.outline='');
 el.style.outline='3px solid var(--acc)';}}
document.getElementById('dgo').onclick=async()=>{{
 const st=document.getElementById('dst'),out=document.getElementById('dout');out.innerHTML='';
 const fd=new FormData();
 fd.append('engine',document.getElementById('engine').value);
 fd.append('seed',document.getElementById('dseed').value);
 fd.append('steps',document.getElementById('dsteps').value);
 const f=document.getElementById('photo').files[0];
 if(f)fd.append('image',f);else if(picked)fd.append('gallery',picked);
 else{{st.textContent='Pick a photo first — upload one or tap a thumbnail.';return}}
 st.innerHTML='<span class="spin">Uploading…</span>';
 try{{const r=await fetch('/api/3d/generate',{{method:'POST',body:fd}});const d=await r.json();
  if(d.error){{st.textContent='Error: '+d.error;return}}
  const eng=d.engine,jid=d.job_id;const t0=Date.now();
  const iv=setInterval(async()=>{{
   const s=await(await fetch('/api/3d/jobs/'+eng+'/'+jid)).json();
   const el=((Date.now()-t0)/1000).toFixed(0);
   let extra='';
   if(s.load_s)extra+=' · load '+s.load_s+' s';
   if(s.shape_s)extra+=' · shape '+s.shape_s+' s';
   if(s.gen_s)extra+=' · gen '+s.gen_s+' s';
   if(s.paint_s)extra+=' · paint '+s.paint_s+' s';
   st.innerHTML='<span class="spin">'+s.status+'… '+el+' s'+extra+'</span>';
   if(s.status==='done'){{clearInterval(iv);
    const mb=s.size_bytes?(s.size_bytes/1048576).toFixed(1)+' MB':'';
    st.textContent='Done · '+s.faces+' faces · '+s.verts+' verts'+(mb?' · '+mb:'')+extra;
    out.innerHTML=(s.preview_url?'<img class="out" src="'+s.preview_url+'">':'')+
     '<p><a href="'+s.glb_url+'">Download GLB</a></p>';}}
   if(s.status==='failed'){{clearInterval(iv);st.textContent='Failed: '+(s.error||'unknown');}}
  }},3000);
 }}catch(e){{st.textContent='Failed: '+e}}}};
document.getElementById('go').onclick=async()=>{{
 const st=document.getElementById('st'),out=document.getElementById('out');out.innerHTML='';
 const fd=new FormData();fd.append('archetype',document.getElementById('arch').value);
 fd.append('seed',document.getElementById('seed').value);
 st.innerHTML='<span class="spin">Minting…</span>';
 try{{const r=await fetch('/api/3d/mint',{{method:'POST',body:fd}});const d=await r.json();
  if(d.error){{st.textContent='Error: '+d.error;return}}
  st.textContent='Minted in '+d.result.wall_s+' s on '+d.result.device;
  out.innerHTML=(d.preview?'<img class="out" src="'+d.preview+'">':'')+
   '<p><a href="'+d.glb_url+'">Download GLB</a></p>';
 }}catch(e){{st.textContent='Failed: '+e}}}};
</script>"""
    return page("3D Studio", "3d", body)

# ---------- freefall (wrapper :8220, token held server-side) ----------

def _freefall_headers():
    token = os.environ.get("FREEFALL_WRAPPER_TOKEN", "")
    if not token:
        try:
            for line in Path("/etc/freefall-thor/wrapper.env").read_text().splitlines():
                if line.startswith("FREEFALL_WRAPPER_TOKEN="):
                    token = line.split("=", 1)[1].strip().strip('"')
        except Exception:
            pass
    return {"X-Freefall-Token": token} if token else {}

@app.get("/api/freefall/status")
async def freefall_status():
    try:
        r = await client.get(f"{FREEFALL_API}/api/status", headers=_freefall_headers(), timeout=5)
        return JSONResponse(r.json(), status_code=r.status_code)
    except Exception:
        return JSONResponse({"state": "setting-up",
                             "detail": "Freefall wrapper is not answering yet."})

@app.get("/api/freefall/health")
async def freefall_health():
    try:
        r = await client.get(f"{FREEFALL_API}/api/health", headers=_freefall_headers(), timeout=5)
        return JSONResponse(r.json(), status_code=r.status_code)
    except Exception:
        return JSONResponse({"state": "setting-up"})

@app.post("/api/freefall/task")
async def freefall_task(text: str = Form(...), mode: str = Form("dry-run"),
                        drive_consent: str = Form("")):
    payload = {"text": text, "mode": mode}
    if mode == "drive":
        if drive_consent != "yes":
            return JSONResponse({"error": "Drive mode needs the consent box ticked for this task."},
                                status_code=400)
        payload["drive_consent"] = True
    try:
        r = await client.post(f"{FREEFALL_API}/api/task", json=payload,
                              headers=_freefall_headers(), timeout=15)
        return JSONResponse(r.json(), status_code=r.status_code)
    except Exception as e:
        return JSONResponse({"error": f"Freefall not reachable yet: {e}"[:300]}, status_code=503)

@app.post("/api/freefall/stop")
async def freefall_stop():
    try:
        r = await client.post(f"{FREEFALL_API}/api/stop", headers=_freefall_headers(), timeout=10)
        return JSONResponse(r.json(), status_code=r.status_code)
    except Exception as e:
        return JSONResponse({"error": str(e)[:300]}, status_code=503)

@app.get("/media/freefall/screenshot.jpg")
async def freefall_screenshot():
    try:
        r = await client.get(f"{FREEFALL_API}/api/screenshot", headers=_freefall_headers(), timeout=10)
        if r.status_code != 200:
            return JSONResponse({"error": "no screenshot yet"}, status_code=404)
        from fastapi.responses import Response
        return Response(r.content, media_type="image/jpeg")
    except Exception:
        return JSONResponse({"error": "no screenshot yet"}, status_code=404)

@app.get("/freefall")
async def freefall_page():
    body = """
<div class="card"><h2>Freefall — talk, it clicks</h2>
<p id="fst" class="mut">Checking the brain…</p>
<label>Task</label><textarea id="task" placeholder="e.g. open the text editor and type a shopping list"></textarea>
<label>Mode</label><select id="mode">
<option value="dry-run">Dry-run — plan only, touches nothing</option>
<option value="guide">Guide — explains and points, no clicking</option>
<option value="background">Background — acts inside the app, pointer stays yours</option>
<option value="drive">Drive — real mouse and keyboard</option></select>
<label id="consentwrap" style="display:none"><input type="checkbox" id="consent">
 I consent to Drive mode for this one task on the Thor desktop</label>
<button id="go">Start task</button>
<button id="stop" class="ghost">Emergency stop</button>
<p id="st" class="mut"></p><div id="shot"></div><pre id="tail"></pre></div>
<div class="card"><h2>How to use</h2>
<p class="mut">Freefall is the open-source clone of OpenAI's Skydive: a voice-and-screen agent
that watches a desktop and operates it. The brain runs here on the Thor — a vision planner sees
screenshots, a fast decision model checks risk, and a code-level safety gate blocks deletes and
payments no matter what the model says. Devices on the LAN stream their screens to the Thor and
execute its commands. Start with Dry-run on a new device: it shows the plan and touches nothing.</p>
<h3>For laptops &amp; agents</h3>
<pre># MCP server (Claude Code / Codex / Cursor): freefall mcp
# Brain API (this portal proxies it, token stays server-side):
curl http://thor.local/api/freefall/status
curl -X POST http://thor.local/api/freefall/task -d text="..." -d mode=dry-run
# Drive needs per-task consent: -d mode=drive -d drive_consent=yes</pre></div>
<script>
document.getElementById('mode').onchange=e=>{
 document.getElementById('consentwrap').style.display=e.target.value==='drive'?'block':'none'};
async function refresh(){try{const r=await fetch('/api/freefall/status');const d=await r.json();
 document.getElementById('fst').textContent='Brain: '+(d.state||d.status||JSON.stringify(d).slice(0,160));
 document.getElementById('tail').textContent=(d.transcript_tail||d.tail||'');
 const sr=await fetch('/media/freefall/screenshot.jpg?t='+Date.now());
 if(sr.ok)document.getElementById('shot').innerHTML='<img class="out" src="/media/freefall/screenshot.jpg?t='+Date.now()+'">';
}catch(e){document.getElementById('fst').textContent='Brain: unreachable'}}
refresh();setInterval(refresh,4000);
document.getElementById('go').onclick=async()=>{
 const fd=new FormData();fd.append('text',document.getElementById('task').value);
 fd.append('mode',document.getElementById('mode').value);
 if(document.getElementById('consent').checked)fd.append('drive_consent','yes');
 const st=document.getElementById('st');st.innerHTML='<span class="spin">Sending…</span>';
 const r=await fetch('/api/freefall/task',{method:'POST',body:fd});const d=await r.json();
 st.textContent=d.error?('Error: '+d.error):('Running: '+JSON.stringify(d).slice(0,200));refresh()};
document.getElementById('stop').onclick=async()=>{
 await fetch('/api/freefall/stop',{method:'POST'});refresh()};
</script>"""
    return page("Freefall", "freefall", body)

# ── Tonight on the Thor: showcase display ────────────────────────────────
# Added 2026-12-16. A fullscreen theatre for the Thor's own monitor (and any
# phone): live generation, gallery, 3D turntable, video theatre, machine
# room, perception verdicts, Freefall self-view. Ambient generation and the
# overnight image-to-video chain run as asyncio tasks inside this portal
# process (no cron): GPU-polite gates documented in _display_loop. A
# workspace guard yields the screen to Freefall Drive tasks automatically.
import base64 as _b64
import io as _io
import random as _random

DISPLAY_STATE_FILE = HOME / "thor-portal/display-state.json"
GEN3D_OUT = HOME / "gen3d-studio/outputs"
NIGHT_STATUS = HOME / "night-programme/status.json"
THREE_STATIC = HOME / "foundry/portal/static"

DISPLAY_PROMPTS = [
    "fishing boat at dawn in Sitka harbor, golden light on calm water, spruce-covered mountains behind, photorealistic",
    "humpback whale breaching in a misty Alaska channel at first light, dramatic spray, photorealistic",
    "a lighthouse on a rocky Sitka shoreline under aurora borealis, stars, long exposure photograph",
    "old-growth spruce forest in Tongass rainforest, shafts of morning light through fog, photorealistic",
    "salmon troller working a glassy sea at sunset, orange sky reflected on water, cinematic photograph",
    "glacier calving into a turquoise fjord, icebergs, dramatic clouds, photorealistic",
    "a wooden harbor boardwalk in rain, warm lantern light, reflections on wet planks, cinematic",
    "bald eagle soaring over snow-capped coastal mountains, crisp morning air, wildlife photography",
    "abstract topographic map of a coastline rendered in gold lines on deep navy, elegant minimal art",
    "a tiny cabin on a remote Alaska beach at blue hour, warm window light, Milky Way overhead",
    "herring fleet lights on dark water at night, long exposure, dreamy bokeh, photograph",
    "mist rolling over a harbor of small fishing boats, muted teal and amber palette, painterly",
    "ice crystals forming on a boat rail at sunrise, macro photography, sparkling detail",
    "abstract aurora ribbons over geometric mountain silhouettes, screen-print poster style",
]
DISPLAY_MODELS = ["lightning", "sdxl", "lightning", "flux", "lightning", "sdxl"]

_dstate = {"date": "", "overnight_videos": 0, "last_ambient": 0, "model_idx": 0,
           "prompt_idx": 0, "low_since": None, "ambient_prompt_id": None,
           "ambient_started": 0, "ambient_model": None, "ambient_prompt": None,
           "last_gen_s": None, "last_gen_file": None, "comfy_seen": {},
           "perception": {}, "coder_tok_s": None, "coder_t": 0,
           "judge_ms": None, "judge_t": 0, "drive_was_running": False,
           "video_job": None}


def _dload():
    try:
        d = json.loads(DISPLAY_STATE_FILE.read_text())
        for k in ("date", "overnight_videos", "last_ambient", "model_idx", "prompt_idx"):
            if k in d:
                _dstate[k] = d[k]
    except Exception:
        pass


def _dsave():
    try:
        DISPLAY_STATE_FILE.write_text(json.dumps(
            {k: _dstate[k] for k in ("date", "overnight_videos", "last_ambient",
                                     "model_idx", "prompt_idx")}))
    except Exception:
        pass


_dload()

_img_meta_cache = {}


def _png_meta(p: Path):
    key = (str(p), p.stat().st_mtime)
    if key in _img_meta_cache:
        return _img_meta_cache[key]
    model, prompt = "ComfyUI", ""
    try:
        from PIL import Image as _Im
        im = _Im.open(p)
        raw = im.text.get("prompt", "") if hasattr(im, "text") else ""
        if raw:
            g = json.loads(raw)
            texts = []
            for node in g.values():
                ct = node.get("class_type", "")
                ins = node.get("inputs", {})
                if ct == "UNETLoader":
                    model = "FLUX.1-dev"
                elif ct == "CheckpointLoaderSimple":
                    model = "SDXL base"
                elif ct == "LoraLoader" and "lightning" in str(ins.get("lora_name", "")):
                    model = "SDXL Lightning"
                elif ct == "CLIPTextEncode" and isinstance(ins.get("text"), str):
                    texts.append(ins["text"])
            if texts:
                prompt = max(texts, key=len)
    except Exception:
        pass
    name = p.name.lower()
    if "flux" in name:
        model = "FLUX.1-dev"
    elif "lightning" in name:
        model = "SDXL Lightning"
    elif "sdxl" in name:
        model = "SDXL base"
    out = {"model": model, "prompt": prompt}
    _img_meta_cache[key] = out
    return out


def _display_images(limit=24):
    out = []
    try:
        files = sorted(COMFY_OUT.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
    except Exception:
        files = []
    for p in files[:limit]:
        m = _png_meta(p)
        out.append({"name": p.name, "url": f"/media/image/{p.name}",
                    "model": m["model"], "prompt": m["prompt"],
                    "mtime": int(p.stat().st_mtime)})
    return out


def _display_videos():
    out = []
    try:
        files = sorted(VIDEO_OUT.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
    except Exception:
        files = []
    for p in files[:6]:
        if p.stat().st_mtime < 1797404459:  # before official Wan swap (2026-12-15 22:00 AKST)
            continue
        meta = {}
        try:
            meta = json.loads((VIDEO_OUT / (p.stem + ".json")).read_text())
        except Exception:
            pass
        if meta.get("gen_s") is not None and meta["gen_s"] < 30:
            continue  # undercooked scheduler tests, not showcase material
        req = meta.get("request", {})
        out.append({"name": p.name, "url": f"/media/video/{p.name}",
                    "prompt": req.get("prompt", ""), "gen_s": meta.get("gen_s"),
                    "load_s": meta.get("load_s"), "width": req.get("width"),
                    "height": req.get("height"), "frames": req.get("num_frames"),
                    "i2v": bool(meta.get("has_image")), "mtime": int(p.stat().st_mtime)})
    return out


def _display_models3d():
    out = []
    for arch, label in [("fishing_boat", "Fishing boat"), ("pier", "Pier"),
                        ("spruce", "Spruce"), ("harbor_house", "Harbor house"),
                        ("terrain", "Sitka terrain")]:
        try:
            seeds = sorted((FOUNDRY_OUT / arch).glob("seed-*/asset.glb"),
                           key=lambda p: p.stat().st_mtime, reverse=True)
        except Exception:
            seeds = []
        if seeds:
            g = seeds[0]
            out.append({"label": f"{label} — Foundry parametric",
                        "url": f"/media/foundry/{arch}/{g.parent.name}/asset.glb",
                        "preview": f"/media/foundry/{arch}/{g.parent.name}/preview.png",
                        "kind": "foundry"})
    for sub, label in [("hunyuan", "Hunyuan3D-2.1"), ("triposg", "TripoSG")]:
        try:
            glbs = sorted((GEN3D_OUT / sub).glob("*.glb"),
                          key=lambda p: p.stat().st_mtime, reverse=True)
        except Exception:
            glbs = []
        for g in glbs[:2]:
            prev = GEN3D_OUT / sub / (g.stem.replace("-painted", "") + ".png")
            out.append({"label": f"{label} — image to 3D" + (" · painted" if "-painted" in g.name else ""),
                        "url": f"/media/display/gen3d/{sub}/{g.name}",
                        "preview": f"/media/display/gen3d/{sub}/{prev.name}" if prev.exists() else None,
                        "kind": "gen3d"})
    return out


def _night_status():
    try:
        return json.loads(NIGHT_STATUS.read_text())
    except Exception:
        return None


def _machine_stats():
    s = _thor_stats_compute()
    try:
        g = subprocess.run(["nvidia-smi", "--query-gpu=power.draw,power.limit,clocks.sm",
                            "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=5)
        pw, pl, clk = [x.strip() for x in g.stdout.strip().split(",")]
        s["gpu_power_w"] = float(pw); s["gpu_power_limit_w"] = float(pl)
        s["gpu_clock_mhz"] = int(clk)
    except Exception:
        pass
    return s


async def _service_latencies():
    out = {}
    async def one(sid, port, path):
        t0 = time.time()
        try:
            r = await client.get(f"http://127.0.0.1:{port}{path}", timeout=3)
            out[sid] = {"up": r.status_code == 200, "ms": round((time.time() - t0) * 1000)}
        except Exception:
            out[sid] = {"up": False, "ms": None}
    await asyncio.gather(*(one(s[0], s[2], s[3]) for s in SERVICES))
    return out


async def _coder_tok_s():
    if time.time() - _dstate["coder_t"] < 60 and _dstate["coder_tok_s"]:
        return _dstate["coder_tok_s"]
    try:
        r = await client.post(f"{CODER}/v1/chat/completions", timeout=30, json={
            "model": "Qwen3-Coder-30B-A3B-Instruct",
            "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
            "max_tokens": 8})
        d = r.json()
        v = d.get("timings", {}).get("predicted_per_second")
        if v:
            _dstate["coder_tok_s"] = round(v, 1); _dstate["coder_t"] = time.time()
    except Exception:
        pass
    return _dstate["coder_tok_s"]


async def _judge_ms():
    if time.time() - _dstate["judge_t"] < 60 and _dstate["judge_ms"]:
        return _dstate["judge_ms"]
    try:
        t0 = time.time()
        r = await client.post(f"{JEV}/judge", timeout=10, json={
            "text": "The harbour was calm at dawn.", "question": "Is this text coherent?"})
        d = r.json()
        _dstate["judge_ms"] = round(d.get("ms", (time.time() - t0) * 1000), 1)
        _dstate["judge_t"] = time.time()
    except Exception:
        pass
    return _dstate["judge_ms"]


async def _freefall_summary():
    try:
        r = await client.get(f"{FREEFALL_API}/api/status", headers=_freefall_headers(), timeout=4)
        d = r.json()
        return {"state": d.get("state"), "mode": d.get("mode"),
                "text": (d.get("text") or "")[:120],
                "tail": (d.get("transcript_tail") or "")[-300:]}
    except Exception:
        return {"state": "unreachable"}


@app.get("/api/display/manifest")
async def display_manifest():
    return {"images": await asyncio.to_thread(_display_images, ), "videos": await asyncio.to_thread(_display_videos),
            "models3d": await asyncio.to_thread(_display_models3d), "night": await asyncio.to_thread(_night_status),
            "freefall": await _freefall_summary(),
            "ambient": {"last_gen_s": _dstate["last_gen_s"],
                        "last_gen_file": _dstate["last_gen_file"],
                        "next_model": DISPLAY_MODELS[_dstate["model_idx"] % len(DISPLAY_MODELS)],
                        "overnight_videos": _dstate["overnight_videos"],
                        "low_since": _dstate["low_since"]},
            "ts": int(time.time())}


@app.get("/api/display/machine")
async def display_machine():
    return {"thor": await asyncio.to_thread(_machine_stats), "services": await _service_latencies(),
            "coder_tok_s": await _coder_tok_s(), "judge_ms": await _judge_ms(),
            "last_image_gen_s": _dstate["last_gen_s"], "night": _night_status(),
            "ts": int(time.time())}


def _comfy_graph_info(graph):
    model, prompt, steps = "ComfyUI", "", None
    texts = []
    for node in (graph or {}).values():
        if not isinstance(node, dict):
            continue
        ct = node.get("class_type", ""); ins = node.get("inputs", {})
        if ct == "UNETLoader":
            model = "FLUX.1-dev"
        elif ct == "CheckpointLoaderSimple":
            model = "SDXL base"
        elif ct == "LoraLoader" and "lightning" in str(ins.get("lora_name", "")):
            model = "SDXL Lightning"
        elif ct == "CLIPTextEncode" and isinstance(ins.get("text"), str):
            texts.append(ins["text"])
        elif ct == "KSampler":
            steps = ins.get("steps")
    if texts:
        prompt = max(texts, key=len)
    return model, prompt, steps


@app.get("/api/display/comfy")
async def display_comfy():
    try:
        q = (await client.get(f"{COMFY}/queue", timeout=4)).json()
    except Exception:
        return {"running": None, "pending": 0, "reachable": False}
    running = None
    run = q.get("queue_running") or []
    if run:
        item = run[0]
        pid = item[1] if len(item) > 1 else None
        graph = item[2] if len(item) > 2 else {}
        model, prompt, steps = _comfy_graph_info(graph)
        now = time.time()
        seen = _dstate["comfy_seen"].setdefault(pid, now)
        running = {"prompt_id": pid, "model": model, "prompt": prompt,
                   "steps": steps, "elapsed_s": round(now - seen, 1),
                   "ambient": pid == _dstate["ambient_prompt_id"]}
    return {"running": running, "pending": len(q.get("queue_pending") or []),
            "reachable": True,
            "ambient": {"model": _dstate["ambient_model"],
                        "prompt": _dstate["ambient_prompt"],
                        "last_gen_s": _dstate["last_gen_s"],
                        "last_gen_file": _dstate["last_gen_file"]}}


@app.post("/api/display/perception")
async def display_perception(payload: dict):
    name = str(payload.get("image", ""))
    p = (COMFY_OUT / name).resolve()
    if p.parent != COMFY_OUT.resolve() or not p.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    cached = _dstate["perception"].get(name)
    if cached:
        return cached
    meta = _png_meta(p)
    desc, verdict = "", {}
    try:
        from PIL import Image as _Im
        im = _Im.open(p).convert("RGB")
        im.thumbnail((768, 768))
        buf = _io.BytesIO(); im.save(buf, format="JPEG", quality=85)
        data_uri = "data:image/jpeg;base64," + _b64.b64encode(buf.getvalue()).decode()
        r = await client.post("http://127.0.0.1:8002/v1/chat/completions", timeout=120, json={
            "model": "qwen3-vl-30b-a3b", "max_tokens": 80, "temperature": 0.4,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": "Describe this image in one vivid sentence."},
                {"type": "image_url", "image_url": {"url": data_uri}}]}]})
        desc = r.json()["choices"][0]["message"]["content"].strip()
    except Exception as e:
        desc = f"(vision model unavailable: {str(e)[:80]})"
    try:
        q = ("Does this description match the image prompt: " + (meta["prompt"] or "a generated image") + "?")
        t0 = time.time()
        r = await client.post(f"{JEV}/judge", timeout=15,
                              json={"text": desc, "question": q})
        d = r.json()
        verdict = {"pos": d.get("pos"), "verdict": d.get("verdict"),
                   "ms": round(d.get("ms", (time.time() - t0) * 1000), 1)}
    except Exception:
        verdict = {}
    out = {"image": name, "model": meta["model"], "prompt": meta["prompt"],
           "description": desc, "judge": verdict}
    _dstate["perception"][name] = out
    return out


@app.get("/media/display/gen3d/{sub}/{name}")
async def media_gen3d(sub: str, name: str):
    base = (GEN3D_OUT / sub).resolve()
    p = (base / name).resolve()
    if sub not in ("hunyuan", "triposg") or p.parent != base or not p.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    return FileResponse(p)


@app.get("/display-static/{path:path}")
async def display_static(path: str):
    p = (THREE_STATIC / path).resolve()
    if THREE_STATIC.resolve() not in p.parents or not p.exists() or p.is_dir():
        return JSONResponse({"error": "not found"}, status_code=404)
    return FileResponse(p, media_type="text/javascript")

async def _gpu_util():
    try:
        g = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu",
                            "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=5)
        return int(g.stdout.strip().splitlines()[0])
    except Exception:
        return 100


async def _queues_idle():
    try:
        q = (await client.get(f"{COMFY}/queue", timeout=4)).json()
        if q.get("queue_running") or q.get("queue_pending"):
            return False
    except Exception:
        return False
    for port in (8210, 8215, 8216):
        try:
            h = (await client.get(f"http://127.0.0.1:{port}/health", timeout=3)).json()
            if h.get("queued"):
                return False
        except Exception:
            pass
    return True


async def _ambient_submit():
    model = DISPLAY_MODELS[_dstate["model_idx"] % len(DISPLAY_MODELS)]
    prompt = DISPLAY_PROMPTS[_dstate["prompt_idx"] % len(DISPLAY_PROMPTS)]
    seed = _random.randint(1, 999999)
    if model == "flux":
        wf = wf_flux(prompt, seed, 1024, 1024)
        wf["10"]["inputs"]["filename_prefix"] = "display"
    else:
        wf = wf_sdxl(prompt, NEG_DEFAULT, seed, 1024, 1024, lightning=(model == "lightning"))
        wf["7"]["inputs"]["filename_prefix"] = "display"
    r = await client.post(f"{COMFY}/prompt", timeout=15,
                          json={"prompt": wf, "client_id": "thor-display"})
    r.raise_for_status()
    _dstate["ambient_prompt_id"] = r.json()["prompt_id"]
    _dstate["ambient_started"] = time.time()
    _dstate["ambient_model"] = model
    _dstate["ambient_prompt"] = prompt
    _dstate["model_idx"] += 1
    _dstate["prompt_idx"] += 1
    _dsave()


async def _ambient_poll():
    pid = _dstate["ambient_prompt_id"]
    if not pid:
        return
    try:
        h = (await client.get(f"{COMFY}/history/{pid}", timeout=5)).json()
    except Exception:
        return
    if pid in h:
        for node in h[pid].get("outputs", {}).values():
            for img in node.get("images", []):
                _dstate["last_gen_file"] = img["filename"]
                _dstate["last_gen_s"] = round(time.time() - _dstate["ambient_started"], 1)
        _dstate["ambient_prompt_id"] = None
        _dstate["last_ambient"] = time.time()
        _dsave()


async def _overnight_video():
    imgs = _display_images(6)
    best = None
    for im in imgs:
        if im["name"].startswith("display") or "FLUX" in im["model"]:
            best = im
            break
    if not best and imgs:
        best = imgs[0]
    if not best:
        return
    p = COMFY_OUT / best["name"]
    payload = {"prompt": (best["prompt"] or "gentle cinematic motion, calm water, slow drift")
               + ", gentle motion, slow cinematic drift",
               "width": 416, "height": 240, "num_frames": 17,
               "num_inference_steps": 20, "seed": _random.randint(1, 999999), "fps": 24,
               "image_b64": _b64.b64encode(p.read_bytes()).decode()}
    r = await client.post(f"{VIDEO}/generate", json=payload, timeout=30)
    r.raise_for_status()
    _dstate["video_job"] = r.json().get("job_id")
    _dstate["overnight_videos"] += 1
    _dsave()


async def _display_loop():
    # GPU-polite ambient generation + overnight image-to-video chain.
    # Gates: GPU util <20% sustained; ComfyUI/video/3D queues empty.
    # Ambient image: after 2 min low (5 min for FLUX/SDXL), max 1 per 15 min.
    # Overnight video: after 30 min low, max 2 per night (state file).
    while True:
        try:
            await asyncio.sleep(30)
            today = time.strftime("%Y-%m-%d")
            if _dstate["date"] != today:
                _dstate["date"] = today
                _dstate["overnight_videos"] = 0
                _dsave()
            await _ambient_poll()
            if time.time() - _last_interactive_ts < 900:
                _dstate["low_since"] = None
                continue
            util = await _gpu_util()
            idle = await _queues_idle()
            now = time.time()
            if util < 20 and idle and not _dstate["ambient_prompt_id"]:
                if _dstate["low_since"] is None:
                    _dstate["low_since"] = now
            else:
                _dstate["low_since"] = None
                continue
            low_for = now - _dstate["low_since"]
            model = DISPLAY_MODELS[_dstate["model_idx"] % len(DISPLAY_MODELS)]
            need = 300 if model in ("flux", "sdxl") else 120
            if low_for >= need and now - _dstate["last_ambient"] >= 900:
                await _ambient_submit()
                _dstate["low_since"] = None
                continue
            if low_for >= 1800 and _dstate["overnight_videos"] < 2:
                await _overnight_video()
                _dstate["low_since"] = None
        except Exception:
            pass


def _xdo(*args):
    env = dict(os.environ, DISPLAY=":1",
               XAUTHORITY="/run/user/1000/gdm/Xauthority")
    try:
        return subprocess.run(["xdotool", *args], capture_output=True,
                              text=True, timeout=5, env=env).stdout.strip()
    except Exception:
        return ""


async def _workspace_guard():
    # Yield the screen to Freefall Drive tasks: display window lives on
    # workspace 2 (index 1); while a Drive task runs, workspace 1 (index 0)
    # is active so Freefall's capture sees its work surface. Acts only on
    # Drive start/stop transitions, never fights manual switching.
    while True:
        try:
            await asyncio.sleep(5)
            s = await _freefall_summary()
            running = s.get("state") == "running" and s.get("mode") == "drive"
            if running == _dstate["drive_was_running"]:
                continue
            _dstate["drive_was_running"] = running
            win = await asyncio.to_thread(_xdo, "search", "--name", "Tonight on the Thor")
            if not win:
                continue
            if running:
                await asyncio.to_thread(_xdo, "set_desktop", "0")
            else:
                await asyncio.to_thread(_xdo, "set_desktop", "1")
        except Exception:
            pass


@app.on_event("startup")
async def _display_startup():
    asyncio.create_task(_display_loop())
    asyncio.create_task(_workspace_guard())

DISPLAY_HTML = r"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Tonight on the Thor</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
html,body{width:100%;height:100%;background:#05070b;color:#e8edf4;overflow:hidden;cursor:none;
 font-family:-apple-system,system-ui,"Segoe UI",Roboto,sans-serif}
.scene{position:absolute;inset:0;opacity:0;transition:opacity 1.6s ease;pointer-events:none;overflow:hidden}
.scene.on{opacity:1}
.kicker{position:absolute;top:4vh;left:5vw;font-size:1.6vw;letter-spacing:.35em;text-transform:uppercase;color:#f0883e;z-index:5}
.caption{position:absolute;left:5vw;right:5vw;bottom:5vh;z-index:5;text-shadow:0 2px 18px #000}
.caption .big{font-size:3.2vw;font-weight:700;line-height:1.15}
.caption .sub{font-size:1.5vw;color:#c9d4e3;margin-top:.6vh}
.fullimg{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.kenburns{animation:kb 26s ease-in-out infinite alternate}
@keyframes kb{from{transform:scale(1.02) translate(0,0)}to{transform:scale(1.14) translate(-1.5%,-2%)}}
.shade{position:absolute;inset:0;background:linear-gradient(180deg,rgba(5,7,11,.45),transparent 30%,transparent 55%,rgba(5,7,11,.75));z-index:2}
video.full{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.center{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:6vw;z-index:3}
.clock{font-size:9vw;font-weight:800;line-height:1;letter-spacing:-.02em}
.dateline{font-size:2vw;color:#9fb0c3;margin-top:1vh}
.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:2vw;width:88vw;margin-top:5vh}
.stat{background:rgba(20,27,38,.82);border:1px solid #26314a;border-radius:1.2vw;padding:2vh 1.5vw;text-align:left}
.stat .v{font-size:3.4vw;font-weight:800}
.stat .l{font-size:1.2vw;color:#9fb0c3;text-transform:uppercase;letter-spacing:.15em;margin-top:.4vh}
.dots{display:flex;gap:1.4vw;justify-content:center;margin-top:4vh;flex-wrap:wrap}
.dotitem{display:flex;align-items:center;gap:.5vw;font-size:1.3vw;color:#c9d4e3}
.dot{width:1vw;height:1vw;border-radius:50%;background:#3fb950;box-shadow:0 0 12px #3fb95088}
.dot.bad{background:#f85149;box-shadow:0 0 12px #f8514988}
.bar{height:1.6vh;background:#1b2436;border-radius:99px;overflow:hidden;margin-top:1vh}
.bar i{display:block;height:100%;background:linear-gradient(90deg,#f0883e,#ffb86b);width:0%;transition:width 1s ease}
.gauges{display:grid;grid-template-columns:repeat(3,1fr);gap:2vw;width:90vw}
.gauge{background:rgba(20,27,38,.85);border:1px solid #26314a;border-radius:1.2vw;padding:2.5vh 1.8vw;text-align:left}
.gauge .v{font-size:4.6vw;font-weight:800;line-height:1}
.gauge .l{font-size:1.2vw;color:#9fb0c3;text-transform:uppercase;letter-spacing:.18em;margin-top:.6vh}
.lanes{margin-top:3vh;text-align:left;width:70vw}
.lane{display:flex;justify-content:space-between;font-size:1.7vw;padding:.8vh 0;border-bottom:1px solid #1b2436}
.lane .st{color:#f0883e}.lane .st.done{color:#3fb950}
.theatre-img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;filter:blur(18px) brightness(.8);transition:filter 2s ease}
.theatre-img.sharp{filter:blur(0) brightness(1)}
#gl{position:absolute;inset:0;width:100%;height:100%}
.verdict{font-size:5vw;font-weight:800;color:#3fb950}
.desc{font-size:2.2vw;line-height:1.4;max-width:80vw;color:#e8edf4}
.side{display:grid;grid-template-columns:1.2fr 1fr;height:100%}
.side .imgwrap{position:relative;overflow:hidden}
.side .txt{padding:8vh 4vw;display:flex;flex-direction:column;justify-content:center;gap:2vh}
.ffimg{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;background:#000}
.titlecard{position:absolute;left:5vw;bottom:6vh;z-index:5;text-shadow:0 2px 18px #000}
.titlecard .t{font-size:3.6vw;font-weight:800}
.titlecard .s{font-size:1.6vw;color:#c9d4e3;margin-top:.5vh}
.progresswrap{position:absolute;left:5vw;right:5vw;bottom:26vh;z-index:5}
</style>
<script type="importmap">{"imports":{"three":"/display-static/three.module.js","three/addons/":"/display-static/addons/"}}</script>
</head><body>

<section class="scene" id="sc-title">
 <img class="fullimg kenburns" id="title-bg" alt="">
 <div class="shade"></div><div class="kicker">Tonight on the Thor</div>
 <div class="center"><div class="clock" id="clock">--:--</div>
 <div class="dateline" id="dateline"></div>
 <div class="grid" id="title-stats"></div>
 <div class="dots" id="title-dots"></div></div>
</section>

<section class="scene" id="sc-theatre">
 <img class="theatre-img" id="th-img" alt="">
 <div class="shade"></div><div class="kicker">Live generation theatre</div>
 <div class="progresswrap"><div style="font-size:1.6vw" id="th-status">Watching the image engine…</div>
 <div class="bar"><i id="th-bar"></i></div></div>
 <div class="caption"><div class="big" id="th-model">—</div><div class="sub" id="th-prompt"></div></div>
</section>

<section class="scene" id="sc-gallery">
 <img class="fullimg kenburns" id="gal-img" alt="">
 <div class="shade"></div><div class="kicker">Gallery — made tonight</div>
 <div class="caption"><div class="big" id="gal-model">—</div><div class="sub" id="gal-prompt"></div></div>
</section>

<section class="scene" id="sc-3d">
 <canvas id="gl"></canvas>
 <div class="kicker">3D turntable</div>
 <div class="caption"><div class="big" id="gl-label">—</div><div class="sub">Rendered live in your browser from a model this machine made</div></div>
</section>

<section class="scene" id="sc-video">
 <video class="full" id="vid" muted loop playsinline autoplay></video>
 <div class="shade"></div><div class="kicker">Video theatre</div>
 <div class="titlecard"><div class="t" id="vid-title">Wan2.2</div><div class="s" id="vid-sub"></div></div>
</section>

<section class="scene" id="sc-machine">
 <div class="kicker">The machine room</div>
 <div class="center"><div class="gauges" id="gauges"></div>
 <div class="lanes" id="lanes"></div></div>
</section>

<section class="scene" id="sc-perception">
 <div class="side"><div class="imgwrap"><img class="fullimg" id="perc-img" alt=""></div>
 <div class="txt"><div class="kicker" style="position:static">The Thor critiques its own art</div>
 <div class="verdict" id="perc-verdict">…</div>
 <div class="desc" id="perc-desc">Asking the vision model…</div>
 <div class="sub" id="perc-meta" style="color:#9fb0c3;font-size:1.3vw"></div></div></div>
</section>

<section class="scene" id="sc-freefall">
 <img class="ffimg" id="ff-img" alt="">
 <div class="shade"></div><div class="kicker">Freefall — the Thor watching itself work</div>
 <div class="caption"><div class="big" id="ff-state">—</div><div class="sub" id="ff-text"></div></div>
</section>

<script>
const $=id=>document.getElementById(id);
let M=null, ST=null, MC=null, galIdx=0, vidIdx=0, glIdx=0, percCache={};
const SCENES=["sc-title","sc-theatre","sc-gallery","sc-3d","sc-video","sc-machine","sc-perception","sc-freefall"];
const DUR={"sc-title":20000,"sc-theatre":30000,"sc-gallery":24000,"sc-3d":30000,"sc-video":30000,"sc-machine":24000,"sc-perception":26000,"sc-freefall":20000};
let cur=-1, timer=null;

function fmtClock(){const d=new Date();
 $("clock").textContent=d.toLocaleTimeString("en-US",{timeZone:"America/Anchorage",hour:"numeric",minute:"2-digit"});
 $("dateline").textContent=d.toLocaleDateString("en-US",{timeZone:"America/Anchorage",weekday:"long",month:"long",day:"numeric"})+" · Sitka, Alaska · thor.local";}
setInterval(fmtClock,1000);fmtClock();

async function jget(u){const r=await fetch(u);return r.json()}
async function refresh(){try{M=await jget("/api/display/manifest")}catch(e){}
 try{ST=await jget("/api/status")}catch(e){}
 try{MC=await jget("/api/display/machine")}catch(e){}
 renderTitle();renderMachine();}
refresh();setInterval(refresh,15000);

function statBox(v,l){return '<div class="stat"><div class="v">'+v+'</div><div class="l">'+l+'</div></div>'}
function renderTitle(){if(!ST)return;const t=ST.thor||{};
 $("title-stats").innerHTML=statBox((t.gpu_util??"–")+"%","GPU · "+(t.gpu_temp??"–")+"°C")
  +statBox((t.ram_used_gb??"–")+" GB","RAM of "+(t.ram_total_gb??"–")+" GB")
  +statBox((t.disk_free_gb??"–")+" GB","Disk free")
  +statBox(M?M.images.length:"–","Images on show");
 $("title-dots").innerHTML=(ST.services||[]).map(s=>'<span class="dotitem"><span class="dot'+(s.up?"":" bad")+'"></span>'+s.name.split("—")[0]+'</span>').join("");
 if(M&&M.images.length)$("title-bg").src=M.images[0].url;}

function gauge(v,l,pct){return '<div class="gauge"><div class="v">'+v+'</div><div class="l">'+l+'</div><div class="bar"><i style="width:'+Math.min(100,pct||0)+'%"></i></div></div>'}
function renderMachine(){if(!MC)return;const t=MC.thor||{};
 $("gauges").innerHTML=
  gauge((t.gpu_util??"–")+"%","GPU · "+(t.gpu_temp??"–")+"°C · "+(t.gpu_power_w??"–")+"W",t.gpu_util||0)
 +gauge((t.ram_used_gb??"–")+" GB","RAM of "+(t.ram_total_gb??"–")+" GB",100*(t.ram_used_gb||0)/(t.ram_total_gb||1))
 +gauge(MC.coder_tok_s??"–","Coder tok/s · Qwen3-Coder-30B",MC.coder_tok_s||0)
 +gauge((MC.judge_ms??"–")+" ms","JEV judge latency",Math.min(100,(MC.judge_ms||0)/5))
 +gauge((MC.last_image_gen_s??"–")+" s","Last image generation",Math.min(100,MC.last_image_gen_s||0))
 +gauge((t.disk_free_gb??"–")+" GB","Disk free",100-(100*(t.disk_free_gb||0)/936));
 let lanes=(MC.night&&MC.night.lanes)||[];
 if(!Array.isArray(lanes))lanes=Object.entries(lanes).map(([k,v])=>({name:k,status:(v&&v.state)||(v&&v.status)||"running",done:v&&(v.state==="done"||v.done)}));
 $("lanes").innerHTML=lanes.length?lanes.map(l=>'<div class="lane"><span>'+(l.name||l.id||"lane")+'</span><span class="st'+((l.status==="done"||l.done)?" done":"")+'">'+((l.status==="done"||l.done)?"✓ done":(l.status||"running"))+'</span></div>').join("")
  :'<div class="lane"><span>Night programme</span><span class="st">warming up</span></div>';}

// ── Generation theatre: ComfyUI websocket progress + live previews ──
let thDone=false;
function comfyWS(){try{
 const ws=new WebSocket("ws://"+location.hostname+":8188/ws?clientId=thor-display-"+Math.random().toString(36).slice(2));
 ws.binaryType="arraybuffer";
 ws.onmessage=e=>{if(typeof e.data==="string"){const m=JSON.parse(e.data);
   if(m.type==="progress"){$("th-bar").style.width=(100*m.data.value/m.data.max)+"%";
     $("th-status").textContent="Sampling step "+m.data.value+" of "+m.data.max;}
   if(m.type==="executing"&&m.data.node===null){thDone=true;$("th-img").classList.add("sharp");
     $("th-status").textContent="Done — revealing the finished image";refresh();}}
  else{const b=new Uint8Array(e.data);if(b.length>8){const fmt=new DataView(e.data).getUint32(4);
   const blob=new Blob([e.data.slice(8)],{type:fmt===2?"image/png":"image/jpeg"});
   $("th-img").src=URL.createObjectURL(blob);$("th-img").classList.remove("sharp");}}};
 ws.onclose=()=>setTimeout(comfyWS,5000);}catch(e){setTimeout(comfyWS,5000)}}
comfyWS();
async function pollComfy(){try{const c=await jget("/api/display/comfy");
 if(c.running){thDone=false;$("th-model").textContent=c.running.model+(c.running.ambient?" · ambient":"");
  $("th-prompt").textContent="“"+c.running.prompt+"”";
  if(!thDone)$("th-status").textContent="Generating · "+c.running.elapsed_s+"s elapsed"+(c.running.steps?" · "+c.running.steps+" steps":"");}
 else{$("th-model").textContent="Image engine idle";
  $("th-prompt").textContent="Next ambient piece: "+(c.ambient.model||"")+" — the Thor paints when the GPU rests";
  if(M&&M.images.length){$("th-img").src=M.images[0].url;$("th-img").classList.add("sharp");}
  $("th-status").textContent="Last generation: "+(c.ambient.last_gen_s??"–")+"s · "+(c.ambient.last_gen_file||"");}}catch(e){}}
setInterval(pollComfy,2500);pollComfy();

function showGallery(){if(!M||!M.images.length)return;const im=M.images[galIdx%M.images.length];galIdx++;
 $("gal-img").src=im.url;$("gal-model").textContent=im.model;$("gal-prompt").textContent="“"+(im.prompt||im.name)+"”";}
function showVideo(){if(!M||!M.videos.length)return;const v=M.videos[vidIdx%M.videos.length];vidIdx++;
 const el=$("vid");el.src=v.url;el.play().catch(()=>{});
 $("vid-title").textContent="Wan2.2"+(v.i2v?" · image to video":" · text to video");
 $("vid-sub").textContent=(v.width||832)+"×"+(v.height||480)+" · "+(v.frames||49)+" frames · generated on this machine in "+(v.gen_s??"–")+"s · “"+(v.prompt||"")+"”";}
async function showPerception(){if(!M||!M.images.length)return;const im=M.images[(galIdx-1+M.images.length)%M.images.length];
 $("perc-img").src=im.url;$("perc-verdict").textContent="…";$("perc-desc").textContent="Asking the vision model…";$("perc-meta").textContent=im.model;
 try{const r=await fetch("/api/display/perception",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({image:im.name})});
 const d=await r.json();$("perc-desc").textContent="“"+d.description+"”";
 const j=d.judge||{};$("perc-verdict").textContent=(j.verdict||"judged")+(j.pos!=null?" · "+Number(j.pos).toFixed(2):"");
 $("perc-meta").textContent=d.model+" · judged by JEV in "+(j.ms??"–")+" ms · prompt: “"+(d.prompt||"")+"”";}catch(e){$("perc-desc").textContent="Perception rack unreachable";}}
function showFreefall(){if(M&&M.freefall){$("ff-state").textContent="State: "+(M.freefall.state||"—")+(M.freefall.mode?" · "+M.freefall.mode:"");
 $("ff-text").textContent=M.freefall.text||M.freefall.tail||"";}$("ff-img").src="/media/freefall/screenshot.jpg?t="+Date.now();}
setInterval(()=>{if(SCENES[cur]==="sc-freefall")$("ff-img").src="/media/freefall/screenshot.jpg?t="+Date.now()},4000);

// ── 3D turntable (three.js, light scene, paused when hidden) ──
let glReady=false, glGroup=null, glRenderer=null, glScene=null, glCam=null;
async function initGL(){if(glReady)return;glReady=true;
 const THREE=await import("three");const {GLTFLoader}=await import("three/addons/loaders/GLTFLoader.js");
 const cv=$("gl");glRenderer=new THREE.WebGLRenderer({canvas:cv,antialias:true,alpha:true});
 glRenderer.setPixelRatio(Math.min(devicePixelRatio,1.5));
 glScene=new THREE.Scene();glScene.fog=new THREE.Fog(0x05070b,8,26);
 glCam=new THREE.PerspectiveCamera(40,innerWidth/innerHeight,.1,100);glCam.position.set(3.4,2.2,4.6);glCam.lookAt(0,.6,0);
 glScene.add(new THREE.HemisphereLight(0xdfeaff,0x1a2436,1.1));
 const key=new THREE.DirectionalLight(0xffe0b8,2.2);key.position.set(4,6,3);glScene.add(key);
 const rim=new THREE.DirectionalLight(0x7fb4ff,1.2);rim.position.set(-5,3,-4);glScene.add(rim);
 const grid=new THREE.PolarGridHelper(3.2,12,6,48,0x2a3a5c,0x16203a);glScene.add(grid);
 glGroup=new THREE.Group();glScene.add(glGroup);
 window._loader=new GLTFLoader();window._THREE=THREE;
 (function loop(){requestAnimationFrame(loop);
  if(SCENES[cur]!=="sc-3d")return;
  glGroup.rotation.y+=0.006;glRenderer.setSize(innerWidth,innerHeight,false);glRenderer.render(glScene,glCam);})();}
async function showGL(){await initGL();if(!M||!M.models3d.length)return;
 const m=M.models3d[glIdx%M.models3d.length];glIdx++;$("gl-label").textContent=m.label;
 try{const g=await window._loader.loadAsync(m.url);
  while(glGroup.children.length)glGroup.remove(glGroup.children[0]);
  const THREE=window._THREE;const box=new THREE.Box3().setFromObject(g.scene);
  const c=box.getCenter(new THREE.Vector3());const s=box.getSize(new THREE.Vector3());
  const k=2.6/Math.max(s.x,s.y,s.z);g.scene.scale.setScalar(k);
  g.scene.position.set(-c.x*k,-box.min.y*k,-c.z*k);glGroup.add(g.scene);}catch(e){$("gl-label").textContent=m.label+" (load failed)";}}

const ENTER={"sc-gallery":showGallery,"sc-video":showVideo,"sc-perception":showPerception,"sc-freefall":showFreefall,"sc-3d":showGL,"sc-machine":renderMachine,"sc-title":renderTitle,"sc-theatre":pollComfy};
function next(){cur=(cur+1)%SCENES.length;const id=SCENES[cur];
 document.querySelectorAll(".scene").forEach(s=>s.classList.remove("on"));
 $(id).classList.add("on");if(ENTER[id])ENTER[id]();
 clearTimeout(timer);timer=setTimeout(next,DUR[id]);}
const _sm={"title":0,"theatre":1,"gallery":2,"3d":3,"video":4,"machine":5,"perception":6,"freefall":7};
const _sq=new URLSearchParams(location.search).get("scene");if(_sq in _sm)cur=_sm[_sq]-1;
setTimeout(next,600);
document.addEventListener("click",()=>next());
</script></body></html>"""


@app.get("/display")
async def display_page():
    return HTMLResponse(DISPLAY_HTML)


# ---------- unified prompt portal ----------

import sqlite3

VLM = "http://127.0.0.1:8002"
TAILNET_IP = "100.110.175.36"
TAILNET_PORT = 18100
QR_DIR = Path(__file__).parent / "qr"
HIST_DB = Path(__file__).parent / "prompt-history.db"
HEAVY_MIN_AVAIL_GB = 40.0

def _hist_db():
    conn = sqlite3.connect(HIST_DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS history(
        id TEXT PRIMARY KEY, ts REAL, model TEXT, prompt TEXT, params TEXT,
        kind TEXT, status TEXT, result TEXT, seconds REAL)""")
    return conn

def _hist_add(jid, model, prompt, params, kind):
    try:
        c = _hist_db()
        c.execute("INSERT OR REPLACE INTO history VALUES (?,?,?,?,?,?,?,?,?)",
                  (jid, time.time(), model, prompt, json.dumps(params), kind, "running", None, None))
        c.commit(); c.close()
    except Exception:
        pass

def _hist_finish(jid, status, result, seconds):
    try:
        c = _hist_db()
        c.execute("UPDATE history SET status=?, result=?, seconds=? WHERE id=?",
                  (status, json.dumps(result) if result is not None else None, seconds, jid))
        c.commit(); c.close()
    except Exception:
        pass

def _mem_available_gb():
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 1048576.0
    except Exception:
        pass
    return None

async def _gen3d_idle(base):
    try:
        r = await client.get(f"{base}/health", timeout=5)
        d = r.json()
        return d.get("queued", 1) == 0
    except Exception:
        return False

async def _budget_prepare(job, heavy_kind):
    """Shared GPU memory budget. Wan2.2's move-to-GPU stalls for many minutes
    when unified memory is pressured/fragmented (observed twice), so video and
    Hunyuan-paint get a higher floor: free ComfyUI first, then stop idle 3D
    services (restarted after the job) until the floor is met."""
    paint = job["model"] == "3d:hunyuan-paint"
    # Paint's own load+bake eats ~60 GB RSS; a 55 GB floor left it paging at
    # 5 GB available (2026-12-17 retest). Paint gets 75 GB and always evicts
    # a resident Wan2.2.
    floor = 75.0 if paint else (55.0 if heavy_kind == "video" else HEAVY_MIN_AVAIL_GB)
    avail = _mem_available_gb()
    if avail is None:
        return "memory check unavailable"
    job["mem_avail_gb"] = round(avail, 1)
    if avail >= floor:
        return f"memory budget ok ({avail:.0f} GB available, floor {floor:.0f})"
    notes = []
    job["status_text"] = f"freeing ComfyUI models ({avail:.0f} GB < {floor:.0f} GB floor)"
    try:
        await client.post(f"{COMFY}/free", json={"unload_models": True, "free_memory": True}, timeout=15)
    except Exception:
        pass
    await asyncio.sleep(2)
    avail = _mem_available_gb() or avail
    notes.append(f"freed ComfyUI → {avail:.0f} GB")
    stopped = []
    if avail < floor:
        try:
            ps = (await client.get(f"{OLLAMA}/api/ps", timeout=5)).json()
            for m in ps.get("models", []):
                await client.post(f"{OLLAMA}/api/generate",
                                  json={"model": m["name"], "keep_alive": 0}, timeout=20)
            await asyncio.sleep(2)
            avail = _mem_available_gb() or avail
            notes.append(f"unloaded Ollama models → {avail:.0f} GB")
        except Exception:
            pass
    if avail < floor:
        for unit, base in (("gen3d-triposg", GEN3D_T), ("gen3d-hunyuan", GEN3D_H)):
            if job["model"].startswith("3d:") and unit.endswith(job["model"].split(":")[1].split("-")[0]):
                continue
            if await _gen3d_idle(base):
                job["status_text"] = f"stopping idle {unit} to make room ({avail:.0f} GB < {floor:.0f})"
                proc = await asyncio.create_subprocess_exec(
                    "sudo", "systemctl", "stop", unit,
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                await proc.wait()
                stopped.append(unit)
                await asyncio.sleep(2)
                avail = _mem_available_gb() or avail
                notes.append(f"stopped {unit} → {avail:.0f} GB")
                if avail >= floor:
                    break
    if (heavy_kind != "video" and avail < floor) or paint:
        try:
            vh = (await client.get(f"{VIDEO}/health", timeout=5)).json()
            if vh.get("loaded") and vh.get("queued", 1) == 0:
                job["status_text"] = f"evicting resident Wan2.2 ({avail:.0f} GB < {floor:.0f})"
                proc = await asyncio.create_subprocess_exec(
                    "sudo", "systemctl", "restart", "video-studio",
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                await proc.wait()
                await asyncio.sleep(3)
                avail = _mem_available_gb() or avail
                notes.append(f"evicted Wan2.2 → {avail:.0f} GB")
        except Exception:
            pass
    job["_stopped_units"] = stopped
    job["mem_avail_gb"] = round(avail, 1)
    return "; ".join(notes) + f" (floor {floor:.0f} GB)"

async def _budget_restore(job):
    for unit in job.get("_stopped_units") or []:
        proc = await asyncio.create_subprocess_exec(
            "sudo", "systemctl", "start", unit,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await proc.wait()

_heavy_lock = asyncio.Lock()
_heavy_queue = []  # job ids waiting, for position display
_prompt_jobs = {}

# Two-class heavy-job priority (Casey interactive priority, 2026-12-17):
# interactive jobs (a person at the portal) always run ahead of background
# jobs (playtest, ambient display, agent batch). Background callers mark
# themselves with header X-Thor-Job-Class: background. A running job is
# never preempted; ordering applies to the queue.
_heavy_waiters: list[dict] = []
_heavy_seq = 0
_heavy_running = False
_last_interactive_ts = 0.0

async def _heavy_acquire(job):
    global _heavy_seq, _heavy_running
    _heavy_seq += 1
    entry = {"job_id": job["id"], "cls": job.get("cls", "interactive"),
             "seq": _heavy_seq, "event": asyncio.Event()}
    _heavy_waiters.append(entry)
    _heavy_queue.append(job["id"])
    while True:
        ordered = sorted(_heavy_waiters,
                         key=lambda e: (0 if e["cls"] == "interactive" else 1, e["seq"]))
        for i, e in enumerate(ordered):
            if e["job_id"] in _prompt_jobs:
                _prompt_jobs[e["job_id"]]["queue_pos"] = i + (1 if _heavy_running else 0)
        if not _heavy_running and ordered and ordered[0] is entry:
            _heavy_running = True
            _heavy_waiters.remove(entry)
            _heavy_queue.remove(job["id"])
            job["queue_pos"] = None
            return
        entry["event"].clear()
        try:
            await asyncio.wait_for(entry["event"].wait(), timeout=2)
        except asyncio.TimeoutError:
            pass

def _heavy_release():
    global _heavy_running
    _heavy_running = False
    for e in _heavy_waiters:
        e["event"].set()

def _new_job(model, prompt, params, kind):
    jid = uuid.uuid4().hex[:12]
    job = {"id": jid, "model": model, "prompt": prompt, "params": params, "kind": kind,
           "status": "queued", "status_text": "queued", "created": time.time(),
           "result": None, "error": None, "seconds": None, "queue_pos": None}
    _prompt_jobs[jid] = job
    _hist_add(jid, model, prompt, params, kind)
    return job

async def _run_heavy(job, coro_fn):
    """Serialize heavy generations; interactive jobs queue ahead of background."""
    job["status_text"] = f"queued ({job.get('cls', 'interactive')})"
    await _heavy_acquire(job)
    try:
        job["status"] = "running"
        t0 = time.time()
        try:
            job["budget"] = await _budget_prepare(job, job["kind"])
            job["status_text"] = "running"
            result = await coro_fn(job)
            job["result"] = result
            job["status"] = "done"
            job["status_text"] = "done"
        except Exception as e:
            job["status"] = "error"
            job["error"] = str(e)[:400]
            job["status_text"] = "error"
        job["seconds"] = round(time.time() - t0, 1)
        _hist_finish(job["id"], job["status"], job["result"] or {"error": job["error"]}, job["seconds"])
        await _budget_restore(job)
    finally:
        _heavy_release()

async def _poll_service_job(base, job_id, timeout_s=1800):
    """Poll a service job; a 404 means the service restarted and lost the job —
    fail fast instead of spinning to the timeout (Forge job-lost pattern)."""
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        r = await client.get(f"{base}/jobs/{job_id}", timeout=15)
        if r.status_code == 404:
            raise RuntimeError("job lost — the service restarted mid-job; please re-run")
        r.raise_for_status()
        d = r.json()
        if d.get("status") == "done":
            return d
        if d.get("status") in ("failed", "error"):
            raise RuntimeError(str(d.get("error") or d.get("status"))[:400])
        await asyncio.sleep(3)
    raise TimeoutError("job timed out")

@app.get("/api/prompt/models")
async def prompt_models():
    chat = [
        {"id": "chat:coder", "label": "Qwen3-Coder-30B — fast, code + general", "timing": "~63 tok/s"},
        {"id": "chat:vlm", "label": "Qwen3-VL-30B — sees attached images", "timing": "~2 s/answer", "vision": True},
    ]
    try:
        r = await client.get(f"{OLLAMA}/api/tags", timeout=5)
        for m in r.json().get("models", []):
            caps = m.get("capabilities", [])
            chat.append({"id": f"chat:ollama:{m['name']}",
                         "label": f"{m['name']} (Ollama, {m.get('details', {}).get('parameter_size', '?')})",
                         "timing": "first reply loads the model",
                         "vision": "vision" in caps})
    except Exception:
        pass
    return {"groups": [
        {"modality": "chat", "label": "Chat / text", "models": chat},
        {"modality": "image", "label": "Image", "models": [
            {"id": "image:lightning", "label": "SDXL Lightning", "timing": "~5 s"},
            {"id": "image:sdxl", "label": "SDXL base", "timing": "~15 s"},
            {"id": "image:flux", "label": "FLUX.1-dev — best quality", "timing": "~60–90 s"},
        ]},
        {"modality": "video", "label": "Video", "models": [
            {"id": "video:wan", "label": "Wan2.2-TI2V-5B (text or image → video)", "timing": "quick ~1 min · standard ~5 min"},
        ]},
        {"modality": "3d", "label": "3D", "models": [
            {"id": "3d:triposg", "label": "TripoSG photo→3D", "timing": "~30 s warm"},
            {"id": "3d:hunyuan", "label": "Hunyuan3D-2.1 photo→3D", "timing": "~2 min"},
            {"id": "3d:hunyuan-paint", "label": "Hunyuan3D-2.1 + PBR paint", "timing": "~7 min"},
            {"id": "3d:foundry", "label": "Foundry parametric mint", "timing": "~3 s"},
        ]},
        {"modality": "perception", "label": "Perception", "models": [
            {"id": "perc:judge", "label": "JEV judge — does the text hold together?", "timing": "~0.2 s"},
            {"id": "perc:similarity", "label": "I-JEPA image similarity (2 images)", "timing": "~1 s"},
        ]},
    ]}

def _chat_backend(model_id):
    if model_id == "chat:coder":
        return CODER, "Qwen3-Coder-30B-A3B-Instruct"
    if model_id == "chat:vlm":
        return VLM, "qwen3-vl-30b-a3b"
    if model_id.startswith("chat:ollama:"):
        return OLLAMA, model_id.split("chat:ollama:", 1)[1]
    return None, None

@app.post("/api/prompt/run")
async def prompt_run(request: Request, model: str = Form(...), prompt: str = Form(""),
                     params: str = Form("{}"), gallery: str = Form(""),
                     image: UploadFile | None = File(None),
                     image2: UploadFile | None = File(None)):
    try:
        p = json.loads(params) if params else {}
    except Exception:
        p = {}
    img_raw = await image.read() if image is not None and image.filename else None
    img2_raw = await image2.read() if image2 is not None and image2.filename else None
    if img_raw is None and gallery:
        gp = (COMFY_OUT / gallery).resolve()
        if gp.parent == COMFY_OUT.resolve() and gp.exists():
            img_raw = await asyncio.to_thread(gp.read_bytes)
    kind = model.split(":", 1)[0] if ":" in model else ""
    job = _new_job(model, prompt, p, kind)
    job["cls"] = "background" if request.headers.get("x-thor-job-class") == "background" else "interactive"
    if job["cls"] == "interactive" and kind in ("image", "video", "3d"):
        globals().__setitem__("_last_interactive_ts", time.time())

    if kind == "chat":
        base, name = _chat_backend(model)
        if base is None:
            _hist_finish(job["id"], "error", {"error": "unknown chat model"}, 0)
            return JSONResponse({"error": "unknown chat model"}, status_code=400)
        messages = []
        if p.get("system"):
            messages.append({"role": "system", "content": p["system"]})
        if img_raw is not None:
            import base64 as _b64
            mime = "image/png" if img_raw[:8].startswith(b"\x89PNG") else "image/jpeg"
            messages.append({"role": "user", "content": [
                {"type": "text", "text": prompt or "Describe this image."},
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64," + _b64.b64encode(img_raw).decode()}}]})
        else:
            messages.append({"role": "user", "content": prompt})
        payload = {"model": name, "messages": messages, "stream": True,
                   "temperature": float(p.get("temperature", 0.7)),
                   "max_tokens": int(p.get("max_tokens", 1024))}
        if base == OLLAMA:
            # Ollama thinking models stream reasoning first and can eat the whole
            # token budget before answering; reasoning_effort none disables that.
            payload["reasoning_effort"] = p.get("reasoning_effort", "none")
        job["status"] = "running"; job["status_text"] = "streaming"

        async def gen():
            t0 = time.time(); text = ""; err = None
            yield f"data: {json.dumps({'type': 'job', 'job_id': job['id'], 'model': model})}\n\n"
            try:
                async with client.stream("POST", f"{base}/v1/chat/completions", json=payload,
                                         timeout=httpx.Timeout(900.0, connect=10.0)) as r:
                    if r.status_code != 200:
                        body = (await r.aread()).decode()[:300]
                        raise RuntimeError(f"backend {r.status_code}: {body}")
                    async for line in r.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data)
                            d0 = chunk["choices"][0]["delta"]
                            delta = d0.get("content") or ""
                            think = d0.get("reasoning") or d0.get("reasoning_content") or ""
                        except Exception:
                            continue
                        if think:
                            yield f"data: {json.dumps({'type': 'thinking', 'text': think})}\n\n"
                        if delta:
                            text += delta
                            yield f"data: {json.dumps({'type': 'delta', 'text': delta})}\n\n"
            except Exception as e:
                err = str(e)[:400]
                yield f"data: {json.dumps({'type': 'error', 'error': err})}\n\n"
            secs = round(time.time() - t0, 1)
            job["seconds"] = secs
            if err:
                job["status"] = "error"; job["error"] = err
                _hist_finish(job["id"], "error", {"error": err}, secs)
            else:
                job["status"] = "done"
                job["result"] = {"kind": "chat", "text": text, "seconds": secs}
                _hist_finish(job["id"], "done", job["result"], secs)
                yield f"data: {json.dumps({'type': 'done', 'seconds': secs})}\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    if kind == "image":
        mname = model.split(":", 1)[1]
        seed = int(p.get("seed", 4242)); size = p.get("size", "1024x1024")
        w, h = (int(x) for x in size.split("x"))
        neg = p.get("negative", NEG_DEFAULT)
        async def do_image(j):
            if mname == "flux":
                wf = wf_flux(prompt, seed, w, h)
            elif mname == "lightning":
                wf = wf_sdxl(prompt, neg, seed, w, h, lightning=True)
            else:
                wf = wf_sdxl(prompt, neg, seed, w, h)
            j["status_text"] = "generating image"
            fname, secs = await comfy_run(wf)
            return {"kind": "image", "url": f"/media/image/{fname}", "file": fname, "seconds": secs}
        asyncio.create_task(_run_heavy(job, do_image))
        return {"job_id": job["id"]}

    if kind == "video":
        preset = p.get("preset", "quick")
        presets = {"quick": (640, 368, 25, 24), "standard": (832, 480, 49, 24), "long": (832, 480, 81, 24)}
        w, h, frames, steps = presets.get(preset, presets["quick"])
        payload = {"prompt": prompt, "width": w, "height": h, "num_frames": frames,
                   "num_inference_steps": steps, "seed": int(p.get("seed", 4242)), "fps": 24}
        if img_raw is not None:
            import base64 as _b64
            payload["image_b64"] = _b64.b64encode(img_raw).decode()
        async def do_video(j):
            # Load watchdog: Wan2.2's move-to-GPU can stall indefinitely under
            # memory fragmentation. If "loading" persists >300 s, restart the
            # video service once and resubmit.
            for attempt in (1, 2):
                j["status_text"] = "loading Wan2.2 / generating" + (" (retry)" if attempt == 2 else "")
                r = await client.post(f"{VIDEO}/generate", json=payload, timeout=30)
                r.raise_for_status()
                jid = r.json()["job_id"]
                t0 = time.time(); load_since = None; d = None
                while time.time() - t0 < 1800:
                    try:
                        rr = await client.get(f"{VIDEO}/jobs/{jid}", timeout=15)
                    except Exception:
                        if attempt == 1 and time.time() - t0 > 300:
                            break
                        await asyncio.sleep(3); continue
                    if rr.status_code == 404:
                        raise RuntimeError("job lost — the service restarted mid-job; please re-run")
                    rr.raise_for_status()
                    d = rr.json()
                    if d.get("status") == "done":
                        break
                    if d.get("status") in ("failed", "error"):
                        raise RuntimeError(str(d.get("error") or d.get("status"))[:400])
                    if d.get("status") == "loading":
                        load_since = load_since or time.time()
                        j["status_text"] = f"loading Wan2.2 ({int(time.time() - load_since)} s)"
                        if attempt == 1 and time.time() - load_since > 300:
                            break
                    else:
                        j["status_text"] = f"generating ({int(time.time() - t0)} s)"
                        if attempt == 1 and time.time() - t0 > 600:
                            j["status_text"] = "generation stalled — restarting video service and retrying"
                            break
                    await asyncio.sleep(3)
                if d and d.get("status") == "done":
                    return {"kind": "video", "url": f"/media/video/{d['file']}", "file": d["file"],
                            "load_s": d.get("load_s"), "gen_s": d.get("gen_s"),
                            "attempts": attempt}
                if attempt == 1:
                    j["status_text"] = "Wan load stalled — restarting video service and retrying"
                    proc = await asyncio.create_subprocess_exec(
                        "sudo", "systemctl", "restart", "video-studio",
                        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                    await proc.wait()
                    await asyncio.sleep(5)
                    continue
                raise TimeoutError("video job timed out")
        asyncio.create_task(_run_heavy(job, do_video))
        return {"job_id": job["id"]}

    if kind == "3d":
        engine = model.split(":", 1)[1]
        seed = int(p.get("seed", 4242)); steps = int(p.get("steps", 50))
        if engine == "foundry":
            archetype = p.get("archetype", "fishing_boat")
            async def do_mint(j):
                j["status_text"] = "minting"
                d = await mint(archetype=archetype, seed=seed)
                if isinstance(d, JSONResponse):
                    raise RuntimeError(d.body.decode()[:300])
                return {"kind": "3d", "preview_url": d.get("preview"), "glb_url": d["glb_url"],
                        "stats": d["result"]}
            asyncio.create_task(_run_heavy(job, do_mint))
            return {"job_id": job["id"]}
        if img_raw is None:
            _hist_finish(job["id"], "error", {"error": "photo→3D needs an attached image"}, 0)
            return JSONResponse({"error": "photo→3D needs an attached image (or pick a gallery image)"},
                                status_code=400)
        base, sub, paint = GEN3D_ENGINES[engine]
        import base64 as _b64
        payload = {"image_b64": _b64.b64encode(img_raw).decode(), "seed": seed,
                   "steps": max(5, min(steps, 100))}
        if sub == "hunyuan":
            payload["paint"] = paint
        async def do_3d(j):
            j["status_text"] = "loading model / generating mesh" + (" + painting" if paint else "")
            r = await client.post(f"{base}/generate", json=payload, timeout=30)
            r.raise_for_status()
            d = await _poll_service_job(base, r.json()["job_id"])
            out = {"kind": "3d", "engine": engine, "faces": d.get("faces"), "verts": d.get("verts"),
                   "gen_s": d.get("gen_s") or d.get("shape_s"), "paint_s": d.get("paint_s")}
            if d.get("preview"):
                out["preview_url"] = f"/media/gen3d/{sub}/{d['preview']}"
            if d.get("file"):
                out["glb_url"] = f"/media/gen3d/{sub}/{d['file']}"
                try:
                    out["size_bytes"] = (GEN3D_DIRS[sub] / d["file"]).stat().st_size
                except Exception:
                    pass
            return out
        asyncio.create_task(_run_heavy(job, do_3d))
        return {"job_id": job["id"]}

    if kind == "perc":
        job["status"] = "running"
        t0 = time.time()
        try:
            if model == "perc:judge":
                r = await client.post(f"{JEV}/judge",
                                      json={"text": prompt, "question": p.get("question", "Is this text coherent?")},
                                      timeout=30)
                r.raise_for_status()
                result = {"kind": "json", "data": r.json()}
            else:
                if img_raw is None or img2_raw is None:
                    raise RuntimeError("similarity needs two attached images")
                async def emb(raw):
                    rr = await client.post(f"{JEV}/embed/image", files={"file": ("img", raw)}, timeout=60)
                    rr.raise_for_status()
                    return rr.json()["embedding"]
                ea, eb = await emb(img_raw), await emb(img2_raw)
                dot = sum(x * y for x, y in zip(ea, eb))
                na = math.sqrt(sum(x * x for x in ea)); nb = math.sqrt(sum(y * y for y in eb))
                result = {"kind": "json", "data": {"cosine_similarity": round(dot / (na * nb), 4), "dim": len(ea)}}
            job["result"] = result; job["status"] = "done"
        except Exception as e:
            job["status"] = "error"; job["error"] = str(e)[:400]
        job["seconds"] = round(time.time() - t0, 1)
        _hist_finish(job["id"], job["status"], job["result"] or {"error": job["error"]}, job["seconds"])
        return {"job_id": job["id"]}

    _hist_finish(job["id"], "error", {"error": "unknown model"}, 0)
    return JSONResponse({"error": "unknown model"}, status_code=400)

@app.get("/api/prompt/jobs/{job_id}")
async def prompt_job(job_id: str):
    job = _prompt_jobs.get(job_id)
    if job is None:
        return JSONResponse({"error": "job not found (portal may have restarted)"}, status_code=404)
    out = {k: job[k] for k in ("id", "model", "kind", "status", "status_text", "queue_pos",
                                "result", "error", "seconds")}
    out["queue_class"] = job.get("cls", "interactive")
    if job["status"] == "queued" and job.get("queue_pos"):
        out["status_text"] = (f"queued (background) — position {job['queue_pos']}; interactive jobs go first"
                              if out["queue_class"] == "background" else f"queued — position {job['queue_pos']}")
    return out

@app.get("/api/prompt/history")
async def prompt_history(limit: int = 30):
    try:
        c = _hist_db()
        rows = c.execute("SELECT id,ts,model,prompt,params,kind,status,result,seconds "
                         "FROM history ORDER BY ts DESC LIMIT ?", (max(1, min(limit, 100)),)).fetchall()
        c.close()
    except Exception:
        rows = []
    out = []
    for r in rows:
        out.append({"id": r[0], "ts": r[1], "model": r[2], "prompt": r[3],
                    "params": json.loads(r[4] or "{}"), "kind": r[5], "status": r[6],
                    "result": json.loads(r[7]) if r[7] else None, "seconds": r[8]})
    return {"history": out}

def _qr_png(name, url):
    QR_DIR.mkdir(exist_ok=True)
    p = QR_DIR / f"{name}.png"
    if not p.exists():
        try:
            import segno
            segno.make(url, error="m").save(str(p), scale=6, border=2)
        except Exception:
            return None
    return f"/media/qr/{name}.png"

@app.get("/media/qr/{name}")
async def media_qr(name: str):
    p = (QR_DIR / name).resolve()
    if p.parent != QR_DIR.resolve() or not p.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    return FileResponse(p, media_type="image/png")

def reach_card():
    lan_qr = _qr_png("lan", f"http://{LAN_IP}")
    name_qr = _qr_png("name", "http://thor.local")
    ts_qr = _qr_png("tailnet", f"http://{TAILNET_IP}:{TAILNET_PORT}")
    def cell(qr, url, note):
        img = f'<img class="qr" src="{qr}" alt="QR for {url}">' if qr else ""
        return f'<div class="reach">{img}<div><a href="{url}">{url}</a><p class="mut">{note}</p></div></div>'
    return f"""<div class="card"><h2>Reach this portal</h2>
{cell(lan_qr, f"http://{LAN_IP}", "On this Wi-Fi — works on every device. Scan or tap.")}
{cell(name_qr, "http://thor.local", "On this Wi-Fi by name. Android often can't resolve .local — use the IP or QR.")}
{cell(ts_qr, f"http://{TAILNET_IP}:{TAILNET_PORT}", f"From anywhere — needs Tailscale on (private tailnet route via the Oracle; never public). MagicDNS: http://ok:{TAILNET_PORT}")}
</div>"""

PROMPT_CSS = """
.strip{display:flex;gap:12px;flex-wrap:wrap;align-items:center;font-size:13px;color:var(--mut)}
.strip b{color:var(--tx)}
.res{border:1px solid var(--line);border-radius:12px;padding:12px;margin:10px 0;background:#0d1117}
.res h4{margin:0 0 6px;font-size:14px;color:var(--acc)}
.res .txt{white-space:pre-wrap}
.cmp{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px}
.hist{font-size:13px}.hist div{border-top:1px solid var(--line);padding:8px 0;cursor:pointer}
.hist div:hover{background:#21262d}
.reach{display:flex;gap:14px;align-items:center;margin:10px 0}
.qr{width:104px;height:104px;border-radius:8px;background:#fff;padding:4px}
.chk{display:flex;gap:8px;align-items:center;margin:6px 0;font-size:14px}
.chk input{width:auto}
details{margin-top:8px}summary{cursor:pointer;color:var(--mut);font-size:14px}
"""

@app.get("/")
async def prompt_page():
    recent_imgs = sorted(COMFY_OUT.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)[:8] \
        if COMFY_OUT.exists() else []
    gal_opts = "".join(f'<option value="{p.name}">{p.name}</option>' for p in recent_imgs)
    arch_opts = "".join(f'<option>{a}</option>' for a in ARCHETYPES)
    body = f"""
<style>{PROMPT_CSS}</style>
<div class="card"><div class="strip" id="strip">loading status…</div></div>
<div class="card"><h2>Prompt the Thor</h2>
<label>Prompt</label><textarea id="prompt" placeholder="Ask, describe a picture, describe a video, paste text to judge…">{PROMPT_DEFAULT}</textarea>
<label>Model</label><select id="model"></select>
<p class="mut" id="mtiming"></p>
<div class="chk"><input type="checkbox" id="compare"><label for="compare" style="margin:0">Compare mode — same prompt, several models side by side</label></div>
<div id="cmpbox" style="display:none"></div>
<div id="p-chat" class="params" style="display:none">
 <div class="row"><div><label>Temperature</label><input type="text" id="temperature" value="0.7"></div>
 <div><label>Max tokens</label><input type="text" id="max_tokens" value="1024"></div></div>
 <label>System prompt (optional)</label><input type="text" id="system" placeholder="You are a helpful assistant">
</div>
<div id="p-image" class="params" style="display:none">
 <div class="row"><div><label>Size</label><select id="size"><option>1024x1024</option><option>1216x832</option><option>832x1216</option><option>768x768</option></select></div>
 <div><label>Seed</label><input type="text" id="iseed" value="4242"></div></div>
 <label>Negative prompt (SDXL)</label><input type="text" id="negative" value="{NEG_DEFAULT}">
</div>
<div id="p-video" class="params" style="display:none">
 <div class="row"><div><label>Preset</label><select id="preset"><option value="quick">Quick — 640×368, 25f</option><option value="standard">Standard — 832×480, 49f</option><option value="long">Long — 832×480, 81f</option></select></div>
 <div><label>Seed</label><input type="text" id="vseed" value="4242"></div></div>
</div>
<div id="p-3d" class="params" style="display:none">
 <div class="row"><div><label>Seed</label><input type="text" id="dseed" value="4242"></div>
 <div><label>Steps</label><input type="text" id="dsteps" value="50"></div></div>
 <label>Foundry archetype (mint only)</label><select id="archetype">{arch_opts}</select>
</div>
<div id="p-perception" class="params" style="display:none">
 <label>Judge question</label><input type="text" id="question" value="Is this text coherent?">
</div>
<label>Attach image (vision chat · image-to-video · photo→3D · similarity A)</label>
<input type="file" id="img" accept="image/*">
<label>…or use a recent generated image</label>
<select id="gallery"><option value="">— none —</option>{gal_opts}</select>
<label>Second image (similarity B)</label>
<input type="file" id="img2" accept="image/*">
<div class="chk"><input type="checkbox" id="toshow" checked><label for="toshow" style="margin:0">Add successful assets to the Showcase</label></div>
<button id="go">Run</button>
<p id="st" class="mut"></p>
<div id="results"></div></div>
<div class="card"><h2>History</h2><p class="mut">Saved on the Thor — tap an entry to load it back into the box.</p>
<div class="hist" id="hist"></div></div>
{reach_card()}
<div class="card"><h2>How to use</h2>
<p class="mut">One box, every model on the Thor. Chat answers stream as they generate; images,
video and 3D run as jobs with live status (heavy jobs queue one at a time so the GPU's memory
budget holds — the status line shows your queue position and how much memory is free). Compare
mode runs one prompt across several chat or image models so you can judge them side by side.
Attach a photo to talk to the vision model, animate it, or turn it into a 3D mesh.</p>
<h3>For laptops &amp; agents</h3>
<pre>curl http://thor.local/api/prompt/models
curl -X POST http://thor.local/api/prompt/run -d model=image:lightning \\
  --data-urlencode "prompt=a lighthouse at dusk"
curl http://thor.local/api/prompt/jobs/JOB_ID
curl http://thor.local/api/prompt/history</pre></div>
<script>
const $=id=>document.getElementById(id);
let CAT={{}};
async function loadModels(){{
 const d=await (await fetch('/api/prompt/models')).json();
 const sel=$('model'); sel.innerHTML='';
 d.groups.forEach(g=>{{CAT[g.modality]=g.models;
  const og=document.createElement('optgroup'); og.label=g.label;
  g.models.forEach(m=>{{const o=document.createElement('option');o.value=m.id;o.textContent=m.label+' · '+m.timing;o.dataset.mod=g.modality;og.appendChild(o)}});
  sel.appendChild(og)}});
 onModel();
}}
function curMod(){{const o=$('model').selectedOptions[0];return o?o.dataset.mod:''}}
function onModel(){{
 const mod=curMod();
 ['chat','image','video','3d','perception'].forEach(m=>$('p-'+m).style.display=(m===mod?'block':'none'));
 buildCompare();
}}
function buildCompare(){{
 const box=$('cmpbox'); box.innerHTML='';
 if(!$('compare').checked){{box.style.display='none';return}}
 box.style.display='block';
 const mod=curMod();
 if(mod!=='chat'&&mod!=='image'){{box.innerHTML='<p class="mut">Compare works for chat and image models.</p>';return}}
 (CAT[mod]||[]).forEach(m=>{{
  const d=document.createElement('div');d.className='chk';
  d.innerHTML='<input type="checkbox" class="cmpm" value="'+m.id+'"><span>'+m.label+'</span>';
  box.appendChild(d)}});
}}
$('model').onchange=onModel; $('compare').onchange=buildCompare;
async function strip(){{
 try{{const d=await (await fetch('/api/status')).json();const t=d.thor;
  const dots=d.services.map(s=>'<span class="dot" style="background:'+(s.up?'var(--ok)':'var(--bad)')+'"></span>'+s.id).join(' ');
  $('strip').innerHTML='<span>GPU <b>'+(t.gpu_util??'?')+'%</b> '+(t.gpu_temp??'?')+'°C</span><span>RAM free <b>'+(t.ram_available_gb??'?')+' GB</b></span><span>Disk <b>'+(t.disk_free_gb??'?')+' GB</b></span><span>'+dots+'</span>';
 }}catch(e){{}}
}}
strip(); setInterval(strip,10000);
function paramsFor(mod){{
 if(mod==='chat')return {{temperature:parseFloat($('temperature').value)||0.7,max_tokens:parseInt($('max_tokens').value)||1024,system:$('system').value}};
 if(mod==='image')return {{seed:parseInt($('iseed').value)||4242,size:$('size').value,negative:$('negative').value}};
 if(mod==='video')return {{preset:$('preset').value,seed:parseInt($('vseed').value)||4242}};
 if(mod==='3d')return {{seed:parseInt($('dseed').value)||4242,steps:parseInt($('dsteps').value)||50,archetype:$('archetype').value}};
 if(mod==='perception')return {{question:$('question').value}};
 return {{}};
}}
function mkCard(title){{
 const c=document.createElement('div');c.className='res';
 c.innerHTML='<h4></h4><div class="body"><span class="spin">starting…</span></div>';
 c.querySelector('h4').textContent=title; return c;
}}
function renderResult(card,r,secs){{
 const b=card.querySelector('.body');
 if(!r){{b.innerHTML='<span class="bad">no result</span>';return}}
 if(r.kind==='chat'){{b.innerHTML='<div class="txt"></div><p class="mut">'+secs+' s</p>';b.querySelector('.txt').textContent=r.text}}
 else if(r.kind==='image'){{b.innerHTML='<img class="out" src="'+r.url+'"><p class="mut">'+r.seconds+' s · <a href="'+r.url+'">open</a></p>'}}
 else if(r.kind==='video'){{b.innerHTML='<video class="out" controls playsinline autoplay src="'+r.url+'"></video><p class="mut">load '+r.load_s+' s · gen '+r.gen_s+' s</p>'}}
 else if(r.kind==='3d'){{b.innerHTML=(r.preview_url?'<img class="out" src="'+r.preview_url+'">':'')+'<p class="mut">'+(r.faces?r.faces+' faces · ':'')+(r.gen_s?'gen '+r.gen_s+' s · ':'')+(r.paint_s?'paint '+r.paint_s+' s · ':'')+'<a href="'+r.glb_url+'">download GLB</a></p>'}}
 else if(r.kind==='json'){{const pre=document.createElement('pre');pre.textContent=JSON.stringify(r.data,null,2);b.innerHTML='';b.appendChild(pre)}}
 else{{b.textContent=JSON.stringify(r)}}
}}
async function runOne(model,prompt,card){{
 const mod=model.split(':')[0];
 const fd=new FormData();
 fd.append('model',model); fd.append('prompt',prompt);
 fd.append('params',JSON.stringify(paramsFor(mod==='perc'?'perception':mod)));
 const f=$('img').files[0]; if(f)fd.append('image',f);
 const f2=$('img2').files[0]; if(f2)fd.append('image2',f2);
 if(!f&&$('gallery').value)fd.append('gallery',$('gallery').value);
 const t0=Date.now();
 if(mod==='chat'){{
  const b=card.querySelector('.body'); b.innerHTML='<div class="txt"></div>';
  const txt=b.querySelector('.txt');
  const resp=await fetch('/api/prompt/run',{{method:'POST',body:fd}});
  if(!resp.ok){{txt.textContent='Error: '+resp.status;return}}
  const reader=resp.body.getReader(); const dec=new TextDecoder(); let buf='';
  while(true){{const {{done,value}}=await reader.read(); if(done)break;
   buf+=dec.decode(value,{{stream:true}});
   let i; while((i=buf.indexOf('\\n\\n'))>=0){{const ev=buf.slice(0,i);buf=buf.slice(i+2);
    if(!ev.startsWith('data:'))continue;
    try{{const d=JSON.parse(ev.slice(5));
     if(d.type==='thinking'){{if(!txt.dataset.think){{txt.dataset.think='1';const th=document.createElement('div');th.className='mut';th.style.fontStyle='italic';th.textContent='thinking… ';b.insertBefore(th,txt)}}}}
     if(d.type==='delta')txt.textContent+=d.text;
     if(d.type==='error')txt.textContent+='\\n[error: '+d.error+']';
     if(d.type==='done'){{const p=document.createElement('p');p.className='mut';p.textContent=d.seconds+' s';b.appendChild(p)}}
    }}catch(e){{}}}}}}
  return;
 }}
 const r=await fetch('/api/prompt/run',{{method:'POST',body:fd}});
 const d=await r.json();
 if(d.error){{card.querySelector('.body').innerHTML='<span class="bad">Error: '+d.error+'</span>';return}}
 const jid=d.job_id;
 let misses=0;
 while(true){{
  let jr;
  try{{jr=await fetch('/api/prompt/jobs/'+jid); misses=0}}
  catch(e){{ if(++misses>20){{card.querySelector('.body').innerHTML='<span class="bad">Lost contact with the portal — the job may still finish; check History.</span>';return}}
   card.querySelector('.body').innerHTML='<span class="spin">reconnecting…</span>';
   await new Promise(res=>setTimeout(res,3000)); continue}}
  if(jr.status===404){{card.querySelector('.body').innerHTML='<span class="bad">Job lost (portal restarted) — re-run.</span>';return}}
  const j=await jr.json();
  const el=((Date.now()-t0)/1000).toFixed(0);
  if(j.status==='done'){{renderResult(card,j.result,j.seconds);
   if($('toshow').checked&&(j.result.kind==='image'||j.result.kind==='video'||j.result.kind==='3d')){{
    fetch('/api/showcase/add',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{history_id:jid,source:'prompt'}})}})
     .then(r=>r.json()).then(d=>{{if(d.ok)card.querySelector('.body').insertAdjacentHTML('beforeend','<p class="mut">Added to <a href="/showcase">Showcase</a>.</p>')}}).catch(()=>{{}});}}
   return}}
  if(j.status==='error'){{card.querySelector('.body').innerHTML='<span class="bad">Error: '+(j.error||'unknown')+'</span>';return}}
  card.querySelector('.body').innerHTML='<span class="spin">'+(j.status_text||j.status)+(j.queue_pos?' · queue #'+j.queue_pos:'')+' · '+el+' s</span>';
  await new Promise(res=>setTimeout(res,2500));
 }}
}}
$('go').onclick=async()=>{{
 const prompt=$('prompt').value.trim();
 const res=$('results'); res.innerHTML='';
 let models=[$('model').value];
 if($('compare').checked){{
  const sel=[...document.querySelectorAll('.cmpm:checked')].map(x=>x.value);
  if(sel.length)models=sel.slice(0,3);
 }}
 const wrap=document.createElement('div');
 if(models.length>1)wrap.className='cmp';
 res.appendChild(wrap);
 const cards=models.map(m=>{{const c=mkCard(m);wrap.appendChild(c);return [m,c]}});
 $('st').textContent='Running '+models.length+' model(s)…';
 const mod=models[0].split(':')[0];
 if(mod==='image'){{for(const [m,c] of cards)await runOne(m,prompt,c)}}
 else{{await Promise.all(cards.map(([m,c])=>runOne(m,prompt,c)))}}
 $('st').textContent='Done.'; loadHist();
}};
async function loadHist(){{
 try{{const d=await (await fetch('/api/prompt/history?limit=20')).json();
  const h=$('hist'); h.innerHTML='';
  d.history.forEach(e=>{{
   const div=document.createElement('div');
   const when=new Date(e.ts*1000).toLocaleTimeString([],{{hour:'2-digit',minute:'2-digit'}});
   div.innerHTML='<b></b> <span class="mut"></span><br><span></span>';
   div.querySelector('b').textContent=e.model;
   div.querySelector('.mut').textContent=when+' · '+e.status+(e.seconds?' · '+e.seconds+' s':'');
   div.querySelectorAll('span')[1].textContent=(e.prompt||'').slice(0,110);
   div.onclick=()=>{{ $('prompt').value=e.prompt||'';
    const sel=$('model'); for(const o of sel.options)if(o.value===e.model)sel.value=e.model; onModel();
    window.scrollTo({{top:0,behavior:'smooth'}})}};
   h.appendChild(div)}});
 }}catch(e){{}}
}}
loadModels().then(()=>{{
 const q=new URLSearchParams(location.search);
 if(q.get('prompt'))$('prompt').value=q.get('prompt');
 if(q.get('model')){{const sel=$('model'); for(const o of sel.options)if(o.value===q.get('model'))sel.value=q.get('model'); onModel();}}
 if(q.get('seed')){{['iseed','vseed','dseed'].forEach(id=>{{const el=$(id); if(el)el.value=q.get('seed')}})}}
}});
loadHist();
</script>"""
    return page("Prompt", "prompt", body)


# ---------- showcase ----------

def _showcase_db():
    conn = sqlite3.connect(HIST_DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS showcase(
        id TEXT PRIMARY KEY, ts REAL, kind TEXT, title TEXT, model TEXT,
        prompt TEXT, params TEXT, media_url TEXT, glb_url TEXT,
        seconds REAL, source TEXT)""")
    return conn

def showcase_add(entry):
    c = _showcase_db()
    c.execute("INSERT OR REPLACE INTO showcase VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              (entry["id"], entry.get("ts", time.time()), entry["kind"], entry.get("title", ""),
               entry.get("model", ""), entry.get("prompt"), json.dumps(entry.get("params", {})),
               entry.get("media_url"), entry.get("glb_url"), entry.get("seconds"),
               entry.get("source", "manual")))
    c.commit(); c.close()

@app.get("/api/showcase")
async def showcase_list():
    try:
        c = _showcase_db()
        rows = c.execute("SELECT id,ts,kind,title,model,prompt,params,media_url,glb_url,seconds,source "
                         "FROM showcase ORDER BY ts DESC").fetchall()
        c.close()
    except Exception:
        rows = []
    return {"entries": [{"id": r[0], "ts": r[1], "kind": r[2], "title": r[3], "model": r[4],
                         "prompt": r[5], "params": json.loads(r[6] or "{}"), "media_url": r[7],
                         "glb_url": r[8], "seconds": r[9], "source": r[10]} for r in rows]}

@app.post("/api/showcase/add")
async def showcase_add_api(payload: dict):
    hid = payload.get("history_id", "")
    c = _hist_db()
    row = c.execute("SELECT model,prompt,params,kind,result,seconds FROM history WHERE id=?",
                    (hid,)).fetchone()
    c.close()
    if not row:
        return JSONResponse({"error": "history entry not found"}, status_code=404)
    model, prompt, params, kind, result, seconds = row
    result = json.loads(result) if result else {}
    media_url = result.get("url") or result.get("preview_url")
    glb_url = result.get("glb_url")
    if not media_url and not glb_url:
        return JSONResponse({"error": "that run produced no asset to showcase"}, status_code=400)
    entry = {"id": f"hist-{hid}", "kind": result.get("kind", kind), "title": payload.get("title", ""),
             "model": model, "prompt": prompt, "params": json.loads(params or "{}"),
             "media_url": media_url, "glb_url": glb_url, "seconds": seconds,
             "source": payload.get("source", "prompt")}
    showcase_add(entry)
    return {"ok": True, "id": entry["id"]}

@app.post("/api/showcase/add-card")
async def showcase_add_card(payload: dict):
    media_url = payload.get("media_url")
    glb_url = payload.get("glb_url")
    if not media_url and not glb_url:
        return JSONResponse({"error": "no asset url"}, status_code=400)
    entry = {"id": "card-" + uuid.uuid4().hex[:12], "kind": payload.get("kind", "image"),
             "title": payload.get("title", ""), "model": payload.get("model", ""),
             "prompt": payload.get("prompt"), "params": payload.get("params", {}),
             "media_url": media_url, "glb_url": glb_url,
             "seconds": payload.get("seconds"), "source": payload.get("source", "iterate")}
    showcase_add(entry)
    return {"ok": True, "id": entry["id"]}

@app.post("/api/showcase/remove")
async def showcase_remove(payload: dict):
    c = _showcase_db()
    c.execute("DELETE FROM showcase WHERE id=?", (payload.get("id", ""),))
    c.commit(); c.close()
    return {"ok": True}

SHOWCASE_CSS = """
.sc-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px}
.sc-card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px}
.sc-card img,.sc-card video{width:100%;border-radius:10px;border:1px solid var(--line)}
.sc-card .prompt{font-size:13px;background:#0d1117;border:1px solid var(--line);border-radius:8px;padding:8px;white-space:pre-wrap;word-break:break-word}
.sc-card .meta{font-size:12px;color:var(--mut);margin:6px 0}
.sc-actions{display:flex;gap:8px}.sc-actions button{margin-top:8px;padding:9px;font-size:14px}
.badge{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:1px 8px;font-size:11px;color:var(--mut)}
"""

@app.get("/showcase")
async def showcase_page():
    body = f"""
<style>{SHOWCASE_CSS}</style>
<div class="card"><h2>Showcase — assets and the prompts that made them</h2>
<p class="mut">Every piece here carries its exact prompt, model and settings. <b>Remix</b> loads it
into the Prompt page; <b>Iterate</b> opens a conversation that starts from this asset and refines it.
Pieces marked <span class="badge">playtest</span> were made while testing the portal itself.</p></div>
<div class="sc-grid" id="grid"></div>
<script>
const $=id=>document.getElementById(id);
function esc(s){{return (s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;")}}
async function load(){{
 const d=await (await fetch('/api/showcase')).json();
 const g=$('grid'); g.innerHTML='';
 d.entries.forEach(e=>{{
  const c=document.createElement('div'); c.className='sc-card';
  let media='';
  if(e.kind==='video'&&e.media_url)media='<video controls playsinline loop muted src="'+e.media_url+'"></video>';
  else if(e.media_url)media='<img loading="lazy" src="'+e.media_url+'">';
  const when=new Date(e.ts*1000).toLocaleDateString([],{{month:'short',day:'numeric'}});
  const pr=e.prompt?esc(e.prompt):'<i>prompt not recorded</i>';
  const params=Object.entries(e.params||{{}}).map(([k,v])=>k+'='+v).join(' · ');
  c.innerHTML=media+'<div class="meta"><b>'+esc(e.model)+'</b> · '+when+(e.seconds?' · '+e.seconds+' s':'')+
   ' <span class="badge">'+esc(e.source)+'</span></div>'+
   (e.title?'<div><b>'+esc(e.title)+'</b></div>':'')+
   '<div class="prompt">'+pr+'</div>'+
   (params?'<div class="meta">'+esc(params)+'</div>':'')+
   (e.glb_url?'<p><a href="'+e.glb_url+'">Download GLB</a></p>':'')+
   '<div class="sc-actions"><button class="ghost remix">Remix</button><button class="ghost iter">Iterate</button><button class="ghost copy">Copy prompt</button></div>';
  c.querySelector('.remix').onclick=()=>{{
   const q=new URLSearchParams({{prompt:e.prompt||'',model:e.model}});
   if(e.params&&e.params.seed!==undefined)q.set('seed',e.params.seed);
   location.href='/?'+q.toString()}};
  c.querySelector('.iter').onclick=()=>{{
   const q=new URLSearchParams({{seed_prompt:e.prompt||'',seed_model:e.model,seed_media:e.media_url||'',seed_title:e.title||e.model}});
   location.href='/iterate?'+q.toString()}};
  c.querySelector('.copy').onclick=()=>navigator.clipboard&&navigator.clipboard.writeText(e.prompt||'');
  g.appendChild(c);
 }});
 if(!d.entries.length)g.innerHTML='<p class="mut">Nothing here yet — generate something on the Prompt page and add it.</p>';
}}
load();
</script>"""
    return page("Showcase", "showcase", body)

# ---------- iterate (vibe-coding loop on Forge sessions) ----------

ITERATE_SEED = (
    "You are my iteration partner for making assets on this Thor. We will refine one idea "
    "version by version. Rules for every turn: (1) state the exact generation prompt and seed "
    "you are about to use, in a line starting with 'Prompt:'; (2) run the generation; "
    "(3) critique the result honestly — describe what you see (use your vision tool) and judge "
    "it against my intent (use your judge tool); (4) end your reply with exactly three short "
    "refinement directions, each on its own line starting with 'Try:'. When I steer "
    "('warmer light', 'more weathered'), fold the change into the next prompt and say what "
    "changed. When I ask for code, write it, run it in your sandbox, and show code + output. "
    "Keep each version's prompt self-contained so any version can be branched from later.")

@app.post("/api/iterate/threads")
async def iterate_new_thread(payload: dict):
    title = payload.get("title") or ("Iterate " + time.strftime("%H:%M"))
    r = await client.post(f"{AGENT}/api/sessions",
                          json={"title": title, "project": payload.get("project", "iterate"),
                                "backend": payload.get("backend", "local")}, timeout=15)
    d = r.json()
    sid = d.get("id") or d.get("session", {}).get("id")
    return {"id": sid, "seed": ITERATE_SEED}

@app.get("/api/iterate/threads/{sid}/versions")
async def iterate_versions(sid: str):
    r = await client.get(f"{AGENT}/api/sessions/{sid}", timeout=15)
    if r.status_code != 200:
        return JSONResponse({"error": "thread not found"}, status_code=404)
    d = r.json()
    versions = []
    last_user = ""
    for m in d.get("messages", []):
        if m.get("role") == "user":
            last_user = m.get("content", "")
        for c in m.get("cards", []) or []:
            if c.get("kind") in ("image", "video", "model3d"):
                versions.append({"n": len(versions) + 1, "kind": c["kind"],
                                 "url": c.get("url") or c.get("preview_url"),
                                 "glb_url": c.get("glb_url"), "caption": c.get("caption", ""),
                                 "prompt": c.get("prompt"), "seed": c.get("seed"),
                                 "model": c.get("model") or c.get("engine"),
                                 "steering": last_user[:200], "ts": m.get("ts")})
    return {"versions": versions}

@app.post("/api/iterate/threads/{sid}/branch")
async def iterate_branch(sid: str, payload: dict):
    n = int(payload.get("version", 1))
    v = (await iterate_versions(sid))
    if isinstance(v, JSONResponse):
        return v
    versions = v["versions"]
    if not (1 <= n <= len(versions)):
        return JSONResponse({"error": "no such version"}, status_code=400)
    ver = versions[n - 1]
    r = await client.post(f"{AGENT}/api/sessions",
                          json={"title": f"Branch from v{n}", "project": "iterate",
                                "backend": "local"}, timeout=15)
    d = r.json()
    nsid = d.get("id") or d.get("session", {}).get("id")
    attach = None
    if ver.get("url") and ver["kind"] == "image":
        try:
            img = await client.get(f"http://127.0.0.1:8100{ver['url']}", timeout=20)
            if img.status_code == 200:
                ar = await client.post(f"{AGENT}/api/sessions/{nsid}/attach",
                                       files={"image": ("branch.png", img.content)}, timeout=30)
                attach = ar.json().get("file")
        except Exception:
            pass
    return {"id": nsid, "attach": attach,
            "seed": ITERATE_SEED + f" We are branching from version {n} ({ver['caption']}). "
                    f"The steering that produced it was: {ver['steering']}. "
                    "Treat the attached image as the current version to refine."}

ITERATE_CSS = """
.vstrip{display:flex;gap:10px;overflow-x:auto;padding:6px 0}
.vstrip .v{min-width:120px;border:1px solid var(--line);border-radius:10px;padding:6px;background:#0d1117;cursor:pointer}
.vstrip .v.sel{border-color:var(--acc)}
.vstrip img,.vstrip video{width:100%;border-radius:6px}
.vstrip .cap{font-size:11px;color:var(--mut)}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin:8px 0}
.chip{border:1px solid var(--acc);color:var(--acc);border-radius:999px;padding:6px 12px;font-size:14px;cursor:pointer;background:var(--card)}
.cmp2{display:grid;grid-template-columns:1fr 1fr;gap:10px}
"""

@app.get("/iterate")
async def iterate_page():
    body = f"""
<style>{ITERATE_CSS}</style>
<div class="card"><h2>Iterate — refine an idea, version by version</h2>
<p class="mut">Talk to Forge like a crew member: give it an idea, it drafts a prompt, runs the
model, critiques the result, and offers three directions to try next. Steer in plain words —
"warmer light", "more weathered hull", "now make it a video", "turn v2 into 3D". Ask for code
and it writes and runs it in its sandbox. Every asset becomes a version below; tap one to
branch from it, pick two to compare.</p>
<div class="row"><div><label>Thread</label><select id="thread"></select></div>
<div><button class="ghost" id="newthread" type="button">New thread</button></div></div>
<div class="vstrip" id="vstrip"></div>
<div id="cmpbox"></div>
<div id="log" class="chatlog" style="margin-top:10px"></div>
<div class="chips" id="chips"></div>
<p id="status" class="mut"></p>
<label>Steer the next version</label>
<textarea id="msg" placeholder="e.g. A red troller leaving harbor at dawn — then make it warmer and more weathered"></textarea>
<label>Attach an image (optional)</label><input type="file" id="attach" accept="image/*">
<button id="go" type="button">Send</button></div>
<div class="card"><h2>How it works</h2>
<p class="mut">Each thread is a Forge session with project memory. Forge states the exact prompt
and seed before generating, critiques its own output with the vision model and JEV judge, and
ends each turn with three "Try:" refinements — tap one to run it. Versions are the media cards
from the thread in order; branching starts a new thread seeded with that version's asset and
steering. Code turns run in Forge's sandboxed workspace and show code + output inline.</p></div>
<script>
const $=id=>document.getElementById(id);
let sid=null, seedText=null, seedAttach=null, versions=[], cmpSel=[];
const log=$('log'), st=$('status');
function esc(s){{return (s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;")}}
function addMsg(role,text){{const d=document.createElement('div');d.className='msg '+(role=='user'?'u':'a');d.textContent=text;log.appendChild(d);d.scrollIntoView({{behavior:'smooth',block:'end'}});return d}}
function addCard(c){{
 const d=document.createElement('div');d.className='msg a';let h='';
 if(c.kind=='image'&&c.url)h='<div class="mut">'+esc(c.caption||'')+'</div><img class="out" src="'+c.url+'">';
 else if(c.kind=='video'&&c.url)h='<div class="mut">'+esc(c.caption||'')+'</div><video class="out" src="'+c.url+'" controls loop muted playsinline></video>';
 else if(c.kind=='model3d')h='<div class="mut">'+esc(c.caption||'3D model')+'</div>'+(c.preview_url?'<img class="out" src="'+c.preview_url+'">':'')+(c.glb_url?'<p><a href="'+c.glb_url+'">Download GLB</a></p>':'');
 else if(c.kind=='code')h='<div class="mut">'+esc(c.caption||'')+'</div>'+(c.code?'<pre>'+esc(c.code)+'</pre>':'')+'<pre>'+esc(c.body||'')+'</pre>';
 else if(c.kind=='error')h='<div class="bad">'+esc(c.caption||'error')+'</div><pre>'+esc(c.body||'')+'</pre>';
 else if(c.kind=='consent_request')h='<div class="mut">Freefall Drive needs consent:</div><p>'+esc(c.body||'')+'</p><label><input type="checkbox" class="consent"> Allow Drive</label><button type="button" class="consentgo">Allow &amp; run</button>';
 else if(c.kind=='confirm_download')h='<div class="mut">'+esc(c.caption||'')+'</div><p>'+esc(c.body||'')+'</p><button type="button" class="dlgo">Confirm download</button>';
 else h='<div class="mut">'+esc(c.caption||'')+'</div><pre>'+esc(c.body||'')+'</pre>';
 d.innerHTML=h;log.appendChild(d);
 const cg=d.querySelector('.consentgo');if(cg)cg.onclick=()=>{{if(d.querySelector('.consent').checked)send(lastUser,true);else alert('Tick consent first')}};
 const dg=d.querySelector('.dlgo');if(dg)dg.onclick=()=>send('Yes — confirm the large download and proceed with confirm_large=true.',false);
 d.scrollIntoView({{behavior:'smooth',block:'end'}});
}}
let lastUser='';
function renderVersions(){{
 const vs=$('vstrip'); vs.innerHTML='';
 versions.forEach(v=>{{
  const d=document.createElement('div'); d.className='v'+(cmpSel.includes(v.n)?' sel':'');
  const media=v.kind==='video'?'<video src="'+v.url+'" muted playsinline></video>':'<img src="'+v.url+'">';
  d.innerHTML=media+'<div class="cap">v'+v.n+' · '+esc(v.caption)+'</div>'+
   '<div class="cap">'+esc(v.steering)+'</div>'+
   '<button class="ghost" style="padding:5px;font-size:12px;margin-top:4px">Branch</button> '+
   '<button class="ghost cmpb" style="padding:5px;font-size:12px;margin-top:4px">Compare</button>';
  d.querySelector('button').onclick=async()=>{{
   const r=await (await fetch('/api/iterate/threads/'+sid+'/branch',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{version:v.n}})}})).json();
   if(r.id){{sid=r.id; seedText=r.seed; seedAttach=r.attach; await loadThreads(); await loadThread(); st.textContent='Branched from v'+v.n+' — steer the next version.'}}}};
  d.querySelector('.cmpb').onclick=()=>{{
   if(cmpSel.includes(v.n))cmpSel=cmpSel.filter(x=>x!==v.n); else cmpSel.push(v.n);
   if(cmpSel.length>2)cmpSel=cmpSel.slice(-2);
   renderVersions(); renderCompare();}};
  vs.appendChild(d);
 }});
}}
function renderCompare(){{
 const box=$('cmpbox'); box.innerHTML='';
 if(cmpSel.length!==2)return;
 const [a,b]=cmpSel.map(n=>versions.find(v=>v.n===n));
 const cell=v=>'<div class="res"><h4>v'+v.n+' · '+esc(v.caption)+'</h4>'+
  (v.kind==='video'?'<video class="out" src="'+v.url+'" controls playsinline></video>':'<img class="out" src="'+v.url+'">')+
  '<p class="mut">'+esc(v.steering)+'</p>'+(v.glb_url?'<a href="'+v.glb_url+'">GLB</a>':'')+'</div>';
 box.innerHTML='<div class="cmp2">'+cell(a)+cell(b)+'</div>';
}}
function renderChips(text){{
 const chips=$('chips'); chips.innerHTML='';
 (text||'').split('\\n').filter(l=>l.trim().startsWith('Try:')).slice(0,3).forEach(l=>{{
  const t=l.trim().slice(4).trim();
  const c=document.createElement('span'); c.className='chip'; c.textContent=t;
  c.onclick=()=>{{ $('msg').value=t; send(t,false); }};
  chips.appendChild(c);
 }});
}}
async function loadVersions(){{
 if(!sid)return;
 const d=await (await fetch('/api/iterate/threads/'+sid+'/versions')).json();
 versions=d.versions||[]; renderVersions();
}}
async function loadThread(){{
 if(!sid)return;
 log.innerHTML=''; $('chips').innerHTML='';
 const d=await (await fetch('/api/agent/sessions/'+sid)).json();
 let lastA='';
 (d.messages||[]).forEach(m=>{{
  if(m.role==='user'){{ if(!m.content.startsWith('You are my iteration partner'))addMsg('user',m.content); }}
  else{{ addMsg('assistant',m.content); lastA=m.content; (m.cards||[]).forEach(addCard); }}
 }});
 renderChips(lastA);
 await loadVersions();
}}
async function loadThreads(){{
 const d=await (await fetch('/api/agent/sessions')).json();
 const sel=$('thread'); sel.innerHTML='';
 (d.sessions||[]).filter(s=>s.project==='iterate').forEach(s=>{{
  const o=document.createElement('option'); o.value=s.id; o.textContent=s.title; sel.appendChild(o)}});
 if(sid)sel.value=sid; else if(sel.options.length){{sid=sel.value; await loadThread()}}
}}
$('thread').onchange=async e=>{{sid=e.target.value; seedText=null; await loadThread()}};
$('newthread').onclick=async()=>{{
 const d=await (await fetch('/api/iterate/threads',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{}})}})).json();
 sid=d.id; seedText=d.seed; seedAttach=null; await loadThreads(); await loadThread();
 st.textContent='New thread — describe the idea.';
}};
async function send(text,consent){{
 if(!sid)await $('newthread').onclick();
 lastUser=text;
 addMsg('user',text); $('chips').innerHTML='';
 st.innerHTML='<span class="spin">Forge is working…</span>';
 let attach=seedAttach;
 const f=$('attach').files[0];
 if(f){{const fd=new FormData();fd.append('image',f);
  const ad=await (await fetch('/api/agent/sessions/'+sid+'/attach',{{method:'POST',body:fd}})).json();
  attach=ad.file; $('attach').value=''}}
 const full=(seedText?seedText+'\\n\\n':'')+text;
 const r=await fetch('/api/agent/sessions/'+sid+'/messages',{{method:'POST',headers:{{'Content-Type':'application/json'}},
  body:JSON.stringify({{text:full,backend:'local',drive_consent:!!consent,attach}})}});
 seedText=null; seedAttach=null;
 const reader=r.body.getReader(); const dec=new TextDecoder(); let buf='';
 const aDiv=addMsg('assistant','');
 let acc='';
 while(true){{const {{done,value}}=await reader.read(); if(done)break;
  buf+=dec.decode(value,{{stream:true}});
  let i; while((i=buf.indexOf('\\n\\n'))>=0){{const ev=buf.slice(0,i);buf=buf.slice(i+2);
   if(!ev.startsWith('data:'))continue;
   try{{const d=JSON.parse(ev.slice(5));
    if(d.type==='text'){{acc=d.content||acc; aDiv.textContent=acc}}
    else if(d.type==='delta'){{acc+=d.text; aDiv.textContent=acc}}
    else if(d.type==='tool_result')addCard(d.card);
    else if(d.type==='card')addCard(d.card);
    else if(d.type==='tool_call')st.innerHTML='<span class="spin">Using '+esc(d.name||'tool')+'…</span>';
    else if(d.type==='progress')st.innerHTML='<span class="spin">'+esc(d.text||'working')+'</span>';
    else if(d.type==='status')st.innerHTML='<span class="spin">'+esc(d.text||'working')+'…</span>';
    else if(d.type==='error')aDiv.textContent+='\\n[error: '+d.error+']';
   }}catch(e){{}}}}}}
 st.textContent='';
 renderChips(acc);
 await loadVersions();
}}
$('go').onclick=()=>{{const t=$('msg').value.trim(); if(!t)return; $('msg').value=''; send(t,false)}};
(async()=>{{
 const q=new URLSearchParams(location.search);
 await loadThreads();
 if(q.get('seed_prompt')||q.get('seed_media')){{
  const d=await (await fetch('/api/iterate/threads',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{title:'Iterate: '+(q.get('seed_title')||'showcase piece')}})}})).json();
  sid=d.id; seedText=d.seed+' We start from an existing asset made with '+(q.get('seed_model')||'')+
   ' using this prompt: "'+(q.get('seed_prompt')||'')+'". First describe what you see in it, judge it, then propose the next version.';
  await loadThreads(); await loadThread();
  st.textContent='Seeded from showcase — steer the next version.';
 }}
}})();
</script>"""
    return page("Iterate", "iterate", body)


# ---------------------------------------------------------------- thor agent
AGENT = "http://127.0.0.1:8230"

@app.get("/api/agent/backends")
async def agent_backends():
    r = await client.get(f"{AGENT}/api/backends", timeout=10)
    return r.json()

@app.get("/api/agent/sessions")
async def agent_sessions():
    r = await client.get(f"{AGENT}/api/sessions", timeout=10)
    return r.json()

@app.post("/api/agent/sessions")
async def agent_new_session(payload: dict):
    r = await client.post(f"{AGENT}/api/sessions", json=payload, timeout=10)
    return r.json()

@app.get("/api/agent/sessions/{sid}")
async def agent_get_session(sid: str):
    r = await client.get(f"{AGENT}/api/sessions/{sid}", timeout=10)
    return JSONResponse(r.json(), status_code=r.status_code)

@app.patch("/api/agent/sessions/{sid}")
async def agent_patch_session(sid: str, payload: dict):
    r = await client.patch(f"{AGENT}/api/sessions/{sid}", json=payload, timeout=10)
    return r.json()

@app.get("/api/agent/projects")
async def agent_projects():
    r = await client.get(f"{AGENT}/api/projects", timeout=10)
    return r.json()

@app.post("/api/agent/sessions/{sid}/attach")
async def agent_attach(sid: str, image: UploadFile = File(...)):
    raw = await image.read()
    r = await client.post(f"{AGENT}/api/sessions/{sid}/attach",
                          files={"image": (image.filename or "image.png", raw)}, timeout=30)
    return r.json()

@app.post("/api/agent/sessions/{sid}/messages")
async def agent_message(sid: str, payload: dict):
    async def gen():
        async with client.stream("POST", f"{AGENT}/api/sessions/{sid}/messages",
                                 json=payload, timeout=httpx.Timeout(1800.0, connect=10.0)) as r:
            async for chunk in r.aiter_bytes():
                yield chunk
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

@app.get("/media/agent/{sid}/{name}")
async def media_agent(sid: str, name: str):
    r = await client.get(f"{AGENT}/media/{sid}/{name}", timeout=30)
    if r.status_code != 200:
        return JSONResponse({"error": "not found"}, status_code=404)
    return StreamingResponse(iter([r.content]),
                             media_type=r.headers.get("content-type", "application/octet-stream"))

NEON_BRASS = "http://127.0.0.1:8240"

THOR_ARENA = "http://127.0.0.1:8250"

@app.get("/arena")
async def arena_root():
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/arena/", status_code=307)

@app.api_route("/arena/{path:path}", methods=["GET", "POST"])
async def arena_proxy(path: str, request: Request):
    body = await request.body()
    r = await client.request(request.method, f"{THOR_ARENA}/{path}",
                             params=dict(request.query_params), content=body,
                             headers={"content-type": request.headers.get("content-type", "application/json"),
                                      "authorization": request.headers.get("authorization", "")},
                             timeout=120)
    return StreamingResponse(iter([r.content]), status_code=r.status_code,
                             media_type=r.headers.get("content-type", "application/octet-stream"))

@app.get("/neon-brass")
async def neon_brass_root():
    # Trailing slash matters: the dashboard fetches data.json relative to its URL.
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/neon-brass/", status_code=307)

@app.get("/neon-brass/{path:path}")
async def neon_brass_proxy(path: str):
    r = await client.get(f"{NEON_BRASS}/{path}", timeout=30)
    if r.status_code != 200:
        return JSONResponse({"error": "not found"}, status_code=r.status_code)
    return StreamingResponse(iter([r.content]),
                             media_type=r.headers.get("content-type", "application/octet-stream"))

@app.get("/agent")
async def agent_page():
    body = """
<div class="card">
<h2>Forge — the Thor's resident agent</h2>
<p class="mut">A session agent with the Thor's whole toolbox: images, video, 3D, code, model downloads, ZCode delegation, Freefall. It remembers your projects across sessions. Talk to it like a crew member — ask it to make things.</p>
<div class="row">
<div><label>Session</label><select id="sess"></select></div>
<div><label>Project</label><select id="proj"></select></div>
<div><label>Brain</label><select id="backend"></select></div>
</div>
<div class="row">
<div><button class="ghost" id="newsess" type="button">New session</button></div>
<div><button class="ghost" id="rename" type="button">Rename session</button></div>
</div>
<div id="log" class="chatlog" style="margin-top:14px"></div>
<div id="status" class="mut"></div>
<label>Message</label>
<textarea id="msg" placeholder="e.g. Make me a picture of a red troller at dawn, then turn it into a 3D model"></textarea>
<label>Attach an image (optional)</label>
<input type="file" id="attach" accept="image/*">
<button id="go" type="button">Send</button>
</div>
<div class="card"><h2>How to use</h2>
<p class="mut">Forge chains tools on its own: image → 3D → judge → animate → code to analyze the result. Tell it facts about a project ("the boat project is called Aurora") and it remembers them in later sessions. Downloads from Hugging Face are hash-verified; anything over 25 GB asks your confirm first. Freefall Drive asks for a per-task consent tick. Code runs in a sandboxed workspace on the Thor.</p>
<h3>For laptops &amp; agents</h3>
<pre>Agent API:  http://thor.local:8230
POST /api/sessions {"title":"...","project":"..."}
POST /api/sessions/{id}/messages {"text":"..."}  (SSE stream)
Local brain: Qwen3-Coder-30B :8001 · Vision: Qwen3-VL-30B :8002</pre></div>
<script>
let sid=null, lastUserText="";
const log=document.getElementById('log'), st=document.getElementById('status');
function esc(s){return (s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;")}
function addMsg(role,text){const d=document.createElement('div');d.className='msg '+(role=='user'?'u':'a');d.textContent=text;log.appendChild(d);d.scrollIntoView({behavior:'smooth',block:'end'});return d}
function addCard(c){
 const d=document.createElement('div');d.className='msg a';let h='';
 if(c.kind=='image'&&c.url)h=`<div class="mut">${esc(c.caption||'')}</div><img class="out" src="${c.url}">`;
 else if(c.kind=='video'&&c.url)h=`<div class="mut">${esc(c.caption||'')}</div><video class="out" src="${c.url}" controls loop muted playsinline></video>`;
 else if(c.kind=='model3d')h=`<div class="mut">${esc(c.caption||'3D model')}</div>${c.preview_url?`<img class="out" src="${c.preview_url}">`:''}${c.glb_url?`<p><a href="${c.glb_url}">Download GLB${c.glb_file?' ('+esc(c.glb_file)+')':''}</a></p>`:''}`;
 else if(c.kind=='code')h=`<div class="mut">${esc(c.caption||'')}</div>${c.code?`<pre>${esc(c.code)}</pre>`:''}<pre>${esc(c.body||'')}</pre>`;
 else if(c.kind=='error')h=`<div class="bad">${esc(c.caption||'error')}</div><pre>${esc(c.body||'')}</pre>`;
 else if(c.kind=='consent_request')h=`<div class="mut">Freefall Drive needs your consent for this task:</div><p>${esc(c.body||'')}</p><label><input type="checkbox" class="consent"> Allow Drive for this task</label><button type="button" class="consentgo">Allow &amp; run</button>`;
 else if(c.kind=='confirm_download')h=`<div class="mut">${esc(c.caption||'')}</div><p>${esc(c.body||'')}</p><button type="button" class="dlgo">Confirm download</button>`;
 else h=`<div class="mut">${esc(c.caption||'')}</div><pre>${esc(c.body||'')}</pre>`;
 d.innerHTML=h;log.appendChild(d);
 const cg=d.querySelector('.consentgo');if(cg)cg.onclick=()=>{if(d.querySelector('.consent').checked)send(lastUserText,true);else alert('Tick the consent box first')};
 const dg=d.querySelector('.dlgo');if(dg)dg.onclick=()=>send('Yes — confirm the large download and proceed with confirm_large=true.',false);
 d.scrollIntoView({behavior:'smooth',block:'end'});
}
async function loadSessions(){
 const d=await (await fetch('/api/agent/sessions')).json();
 const sel=document.getElementById('sess');sel.innerHTML='';
 d.sessions.forEach(s=>{const o=document.createElement('option');o.value=s.id;o.textContent=s.title+' · '+s.project;sel.appendChild(o)});
 if(!sid&&d.sessions.length)sid=d.sessions[0].id;
 if(sid)sel.value=sid;
}
async function loadProjects(){
 const d=await (await fetch('/api/agent/projects')).json();
 const sel=document.getElementById('proj');sel.innerHTML='';
 d.projects.forEach(p=>{const o=document.createElement('option');o.value=p;o.textContent=p;sel.appendChild(o)});
 const np=document.createElement('option');np.value='__new';np.textContent='+ new project…';sel.appendChild(np);
}
async function loadBackends(){
 const d=await (await fetch('/api/agent/backends')).json();
 const sel=document.getElementById('backend');sel.innerHTML='';
 d.backends.forEach(b=>{const o=document.createElement('option');o.value=b.id;o.textContent=b.label+(b.available?'':' (not keyed yet)');o.disabled=!b.available;sel.appendChild(o)});
}
async function openSession(id){
 sid=id;log.innerHTML='';
 const d=await (await fetch('/api/agent/sessions/'+id)).json();
 if(d.session){document.getElementById('proj').value=d.session.project;document.getElementById('backend').value=d.session.backend}
 (d.messages||[]).forEach(m=>{addMsg(m.role,m.content);(m.cards||[]).forEach(addCard)});
 if(!(d.messages||[]).length)addMsg('assistant','Forge here, on the Thor. What are we making?');
}
async function send(text,consent){
 if(!sid)return;
 lastUserText=text;addMsg('user',text);st.innerHTML='<span class="spin">Forge is working…</span>';
 let attach=null;
 const f=document.getElementById('attach').files[0];
 if(f){const fd=new FormData();fd.append('image',f);const ad=await (await fetch(`/api/agent/sessions/${sid}/attach`,{method:'POST',body:fd})).json();attach=ad.file;document.getElementById('attach').value=''}
 const backend=document.getElementById('backend').value;
 const r=await fetch(`/api/agent/sessions/${sid}/messages`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text,backend,drive_consent:!!consent,attach})});
 const reader=r.body.getReader();const dec=new TextDecoder();let buf='';
 while(true){const {done,value}=await reader.read();if(done)break;buf+=dec.decode(value,{stream:true});
  let i;while((i=buf.indexOf(String.fromCharCode(10,10)))>=0){const line=buf.slice(0,i);buf=buf.slice(i+2);
   if(!line.startsWith('data:'))continue;const ev=JSON.parse(line.slice(5));
   if(ev.type=='progress')st.textContent=ev.text;
   else if(ev.type=='tool_call')st.textContent='Using '+ev.name+'…';
   else if(ev.type=='tool_result')addCard(ev.card);
   else if(ev.type=='text')addMsg('assistant',ev.content);
   else if(ev.type=='error')addMsg('assistant','Error: '+ev.error);
  }}
 st.textContent='';loadSessions();
}
document.getElementById('go').onclick=()=>{const t=document.getElementById('msg').value.trim();if(!t)return;document.getElementById('msg').value='';send(t,false)};
document.getElementById('sess').onchange=e=>openSession(e.target.value);
document.getElementById('newsess').onclick=async()=>{
 let proj=document.getElementById('proj').value;
 if(proj=='__new'){proj=prompt('Project name:','general')||'general'}
 const d=await (await fetch('/api/agent/sessions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:'Session '+(new Date()).toLocaleTimeString(),project:proj,backend:document.getElementById('backend').value})})).json();
 await loadSessions();await loadProjects();openSession(d.id);
};
document.getElementById('rename').onclick=async()=>{
 const t=prompt('Session title:');if(!t)return;
 await fetch('/api/agent/sessions/'+sid,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:t})});
 loadSessions();
};
document.getElementById('proj').onchange=async e=>{
 if(e.target.value=='__new')return;
 await fetch('/api/agent/sessions/'+sid,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({project:e.target.value})});
};
(async()=>{await loadBackends();await loadProjects();await loadSessions();
 if(!sid){const d=await (await fetch('/api/agent/sessions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:'First session',project:'general'})})).json();sid=d.id;await loadSessions()}
 openSession(sid);})();
</script>
"""
    return page("Agent", "agent", body)
