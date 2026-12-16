# Thor Portal

One LAN address for the Jetson AGX Thor's model services, built 2026-12-15/16.

Open **http://thor.local** (fallback http://192.168.0.78) from any phone or laptop on the home LAN.

## Pages

- `/` — live status: GPU, RAM, disk, every service dot
- `/image` — FLUX.1-dev, SDXL base, SDXL Lightning generation with gallery
- `/video` — Wan2.2-TI2V-5B text-to-video and image-to-video (Quick 640×368/25f, Standard 832×480/49f at 24 steps, Long 832×480/81f)
- `/chat` — Qwen3-Coder-30B and Ollama models
- `/perception` — JEV judge and image similarity
- `/3d` — Photo → 3D model (Hunyuan3D-2.1 shape, Hunyuan + PBR paint, TripoSG) with downloadable GLBs, plus Foundry parametric minting
- `/freefall` — Freefall desktop agent: dry-run, background, and per-task-consent Drive, all brains on the Thor
- `/display` — fullscreen showcase theatre for the Thor's monitor: live generation, gallery, 3D turntables, video theatre, machine room, self-critique, Freefall self-view

Every page carries "How to use" instructions and curl examples for laptops and agents. Direct service ports stay live for agents: coder :8001, Freefall VLM :8002, JEV :8077, ComfyUI :8188, image portal :8190, Foundry :8200, video :8210, Hunyuan :8215, TripoSG :8216, Freefall wrapper :8220, Ollama :11434.

## Process record (2026-12-15/16)

Built during the Thor bring-up after the box had been off: services restored from the Toshiba cold shelf and hash-gated downloads, the shelf Wan2.2 copy identified as an experimental CLIP-concat variant and replaced with the official diffusers transformer, Freefall installed with seven root-cause fixes (see SuperInstance/freefall-thor), 3D proofs run (see SuperInstance/gen3d-thor), and a bounded night self-improvement programme (see SuperInstance/thor-night-programme) that set the 24-step video default (standard clip 599 s → 285 s) and fixed the Quick preset size.

Measured highlights: FLUX 82.9 s cold, SDXL Lightning 6.0 s, Hunyuan shape 112.3 s (watertight GLB), Hunyuan paint +316.2 s (2048² PBR), TripoSG 29.4 s, Freefall Drive proof verified complete p=1.00.

## Run

`thor-portal.service` runs `portal.py` on :8100; `thor-portal-80.service` redirects :80 to :8100. The Freefall wrapper token is read server-side from `/etc/freefall-thor/wrapper.env` at runtime and is never sent to browsers; no secrets live in this repo.
