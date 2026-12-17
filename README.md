# Thor Portal

One LAN address for the Jetson AGX Thor's model services, built 2026-12-15/16,
extended 2026-12-17 with a unified Prompt front door, an Iterate vibe-coding
chat, and a Showcase of assets with the prompts that made them.

Open **http://thor.local** (fallback http://192.168.0.78) from any phone or
laptop on the home LAN. Off-LAN, with Tailscale on: **http://100.110.175.36:18100**
(MagicDNS http://ok:18100). The Prompt and Status pages carry a Reach card with
QR codes for all three addresses. Android often can't resolve `.local` — use
the IP or scan a QR.

## Pages

- `/` — **Prompt**: one box for every model on the Thor. Grouped live catalog
  (Ollama tags queried live), per-modality params, image attach, streaming chat,
  job cards with live status/elapsed/queue position, compare mode for chat and
  image models, server-side history (sqlite, survives restarts), and an
  "Add to Showcase" toggle. Remix links (`?prompt=&model=&seed=`) load a
  Showcase piece back into the box.
- `/iterate` — **Iterate**: a Forge-backed chat for refining an idea version by
  version. Each turn drafts a prompt, runs the model, critiques the asset
  (VLM describe + JEV judge), and offers tappable `Try:` refinement chips.
  Version strip v1..vN with Branch and side-by-side Compare; the chat can also
  write and run sandbox code over an asset (vibe-coding turns).
- `/showcase` — **Showcase**: curated assets with the exact prompts that made
  them (recovered from PNG metadata, job JSONs and history; unrecoverable
  prompts are labelled "prompt not recorded", never invented). Remix and
  Iterate actions on every card.
- `/agent` — Forge, the resident Thor agent (persistent sessions, per-project
  memory, tools for every model service). Iterate threads are Forge sessions.
- `/status` — live status: GPU, RAM available, disk, every service dot, Reach card.
- `/image` — FLUX.1-dev, SDXL base, SDXL Lightning generation with gallery
- `/video` — Wan2.2-TI2V-5B text-to-video and image-to-video (Quick 640×368/25f, Standard 832×480/49f at 24 steps, Long 832×480/81f)
- `/chat` — Qwen3-Coder-30B and Ollama models
- `/perception` — JEV judge and image similarity
- `/3d` — Photo → 3D model (Hunyuan3D-2.1 shape, Hunyuan + PBR paint, TripoSG) with downloadable GLBs, plus Foundry parametric minting
- `/freefall` — Freefall desktop agent: dry-run, background, and per-task-consent Drive, all brains on the Thor
- `/display` — fullscreen showcase theatre for the Thor's monitor: live generation, gallery, 3D turntables, video theatre, machine room, self-critique, Freefall self-view

Every page carries "How to use" instructions and curl examples for laptops and
agents. Direct service ports stay live for agents: coder :8001, Freefall VLM
:8002, JEV :8077, ComfyUI :8188, image portal :8190, Foundry :8200, video
:8210, Hunyuan :8215, TripoSG :8216, Freefall wrapper :8220, Forge :8230,
Ollama :11434.

Prompt APIs: `GET /api/prompt/models` (live catalog), `POST /api/prompt/run`
(dispatch by model id — `chat:coder`, `chat:vlm`, `chat:ollama:<name>`,
`image:lightning|sdxl|flux`, `video:wan`, `3d:triposg|hunyuan|hunyuan-paint|foundry`,
`perc:judge|similarity`), `GET /api/prompt/jobs/{id}`, `GET /api/prompt/history`.
Chat streams via SSE proxy; media jobs poll with fail-fast on lost jobs (a 404
from a backend service means it restarted mid-job — the card says so instead of
spinning).

## Memory budget and interactive priority

The Thor's GPU memory is unified with system RAM, so heavy generations are
serialized through one portal-level queue with two classes: **interactive**
jobs (a person at the portal) always run ahead of **background** jobs
(playtest, ambient display, agent batch — marked `X-Thor-Job-Class: background`).
Queue class and position show in the job status line. Ambient display
generation yields for 15 minutes after any interactive job.

Before a heavy job runs, the budget check measures available memory against a
floor (40 GB heavy, 55 GB video, 75 GB Hunyuan paint) and, when under floor,
frees ComfyUI models, unloads Ollama models, stops idle 3D services
(restarted after the job), and evicts a resident Wan2.2. The status strip
shows available memory live.

## Staying responsive under load

Portal handlers never block the event loop on backend calls: stats are cached
(5 s) and computed in a threadpool, service probes are single-flight with
1.5 s timeouts, and display/xdotool/gallery work is offloaded. The systemd
priority drop-in in `thor-portal.service.d/priority.conf` (`Nice=-5`,
`CPUWeight=800`) keeps the portal ahead of batch CPU work. Playtest proof:
page loads ≤ 0.05 s while a FLUX generation ran. See `PLAYTEST.md`.

## Reachability

- LAN: portal binds `0.0.0.0:8100`; `thor-portal-80.service` redirects :80.
- Off-LAN private: Thor unit `thor-portal-tunnel` (autossh
  `-R 127.0.0.1:18100:127.0.0.1:8100` to the Oracle); Oracle unit
  `thor-portal-tailnet` proxies **only** `100.110.175.36:18100` →
  `127.0.0.1:18100`. Verified with `ss`: :18100 listens on loopback and the
  tailnet IP only; the public IP refuses. The whole portal rides the tailnet
  bind — acceptable because the tailnet is Casey's private network. Nothing
  is publicly exposed.

## Playtest

`PLAYTEST.md` records the 2026-12-17 cold-user playtest: catalog matrix,
Iterate loop, edge cases, defects found and fixed (Ollama reasoning streams,
Wan load stall, fp32 VAE decode stall → bf16, event-loop blocking, Iterate
SSE event mismatch, memory-budget floors, interactive priority), with timings.

## Process record (2026-12-15/16)

Built during the Thor bring-up after the box had been off: services restored from the Toshiba cold shelf and hash-gated downloads, the shelf Wan2.2 copy identified as an experimental CLIP-concat variant and replaced with the official diffusers transformer, Freefall installed with seven root-cause fixes (see SuperInstance/freefall-thor), 3D proofs run (see SuperInstance/gen3d-thor), and a bounded night self-improvement programme (see SuperInstance/thor-night-programme) that set the 24-step video default (standard clip 599 s → 285 s) and fixed the Quick preset size.

Measured highlights: FLUX 82.9 s cold, SDXL Lightning 6.0 s, Hunyuan shape 112.3 s (watertight GLB), Hunyuan paint +316.2 s (2048² PBR), TripoSG 29.4 s, Freefall Drive proof verified complete p=1.00.

## Run

`thor-portal.service` runs `portal.py` on :8100; `thor-portal-80.service` redirects :80 to :8100. The Freefall wrapper token is read server-side from `/etc/freefall-thor/wrapper.env` at runtime and is never sent to browsers; no secrets live in this repo. History and Showcase live in `prompt-history.db` beside `portal.py` (runtime state, not in git).
