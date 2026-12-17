# Portal playtest — 2026-12-17

Cold-user playtest of the unified Prompt portal (`/`), Iterate (`/iterate`) and
Showcase (`/showcase`), driven through the LAN address `http://192.168.0.78:8100`
the way a phone would. Media cells were judged by decoding and viewing frames,
not by byte size. All heavy cells ran as **background** class
(`X-Thor-Job-Class: background`) behind an interactive-priority gate: before each
heavy cell the harness checked the portal journal for prompt runs from non-self
clients in the last 10 minutes and deferred while Casey was actively generating.

## Summary

| Run | Cells | Passed | Notes |
| --- | ---: | ---: | --- |
| Playtest A (catalog matrix) | 29 | 18 | 11 failures, all traced below |
| Retest (after fixes) | 13 | 8 | tail failures invalidated by mid-run restarts |
| Retest 2 (priority rules) | 8 | 7 | 1 failure = GPU nondeterminism, see below |
| Playtest B (Iterate loop) | 8 | 8 | full vibe-coding loop |

Final state: every catalog model, edge case and loop step passes. The single
remaining "failure" is byte-identical history re-run, which GPU nondeterminism
makes unachievable (mean |Δ| 0.40/255 between two same-seed Lightning renders);
the re-run itself dispatches the stored prompt+params correctly.

## Playtest A — catalog matrix (29 cells, 18 pass)

Passed: live catalog (17 models); chat on coder (0.6 s, ttft 0.13), VLM (0.6 s),
qwen3.5:9b (7.5 s), nemotron-3.5-lightning (14.5 s), nemotron-3-nano:30b
(84.7 s), qwen3-coder (10.4 s), llama3.2:3b (3.5 s); compare chat ×3 (6.5 s);
JEV judge (pos 0.7655, 54 ms); video standard (96.6 s, frames coherent);
Foundry mint pier seed 2026 (9.4 s); heavy-queue serialization (queue position
observed, both jobs done); edge cases: empty prompt, 8k-char prompt, bad model
id → HTTP 400, wrong-type image attach rejected, lost-job 404 fail-fast.

Failed (11): the three image cells and image compare timed out in the *test
client's poll transport* under extreme memory contention (7–9 GB available with
Ollama nemotrons + Wan + coder/VLM resident); portal history later showed the
jobs had completed (Lightning 435.3 s, SDXL 64.8 s, FLUX 202.9 s). Downstream
cells (VLM describe, similarity, I2V, 3D ×3) cascaded from the missing image
files. History re-run failed on a filename assertion (ComfyUI increments
filenames) — test bug, corrected to pixel comparison.

## Defects found and fixed

1. **Ollama thinking models streamed empty answers** — reasoning deltas ate the
   token budget. Portal now sends `reasoning_effort: "none"` for Ollama and
   relays reasoning deltas as a "thinking…" marker. qwen3.5:9b: 0 deltas →
   42 deltas / 180 chars.
2. **Wan2.2 load stall** — bulk `.to("cuda")` migration stalled 10+ min under
   unified-memory pressure. Video service now loads per-component with
   `device_map="cuda"` (load 24–32 s). Portal also restarts the video service
   once if a job sits in `loading` > 300 s, and now also if `generating`
   exceeds 600 s.
3. **fp32 VAE decode stall (I2V)** — diffusion finished, then decode spun at
   GPU 0% / CPU 80% for 12+ min under memory pressure. Switched the video
   unit to `WAN_VAE_DTYPE=bfloat16` (Lane A judged bf16 ≈ fp32 quality,
   0.6949 vs 0.691): I2V gen 68.8 s direct, 116.8 s via portal. Frames
   coherent; minor color artifacts at frame edges noted.
4. **Bad model id left a history row stuck `running`** — history now finishes
   as `error`; verified clean (HTTP 400, 0 stuck rows).
5. **Prompt UI poll died on transient fetch failure** — poll now tolerates up
   to 20 missed fetches, then shows an honest lost-contact message pointing at
   History.
6. **Memory budget too weak for image/paint jobs** — budget v3: floors 40 GB
   (heavy), 55 GB (video), 75 GB (Hunyuan paint); under floor it frees
   ComfyUI, unloads Ollama models, stops idle 3D services (restarted after),
   and evicts a resident Wan2.2 (always, for paint). Effect measured:
   Lightning 435.3 s → 2.1 s, SDXL 10.0 s, FLUX 36.1 s in retest. Paint still
   took 1387 s of paint time in retest 2 because its own ~60 GB RSS pushed
   available memory to 5 GB — the 75 GB floor + unconditional Wan eviction
   landed after that run.
7. **Portal blocked its event loop under CPU saturation** (12:09 incident:
   `/api/status` 11.25 s while a 654%-CPU cargo run and a video generation
   saturated the box). Fixes: `thor_stats()` cached 5 s and computed via
   `asyncio.to_thread` with a 2 s nvidia-smi timeout; service probes
   single-flight with 1.5 s timeouts; display manifest/machine, xdotool
   workspace guard and gallery reads offloaded to the threadpool. The systemd
   priority drop-in (`Nice=-5`, `CPUWeight=800`, in
   `thor-portal.service.d/priority.conf` in this repo) is part of the fix.
   After: `/api/status` 2 ms, `/` 5 ms, manifest 0.75 s under load average 8.8.
8. **Iterate page parsed the wrong SSE event types** — it expected
   `delta/card/status`; Forge emits `text/tool_result/progress/done`. The
   thread worked server-side but the page showed no streaming text or chips.
   Fixed to handle Forge's event types (same handling as the Agent page).
9. **Forge media cards carried no prompt** — image/video/3D cards now include
   `prompt`, `seed` and `model`, so Iterate versions and Showcase entries
   carry the exact generation prompt instead of "prompt not recorded".
10. **Reach card printed a literal `{TAILNET_PORT}`** — plain string where an
    f-string was needed. Fixed; QR PNGs verified byte-identical to segno
    regeneration for `http://192.168.0.78`, `http://thor.local`,
    `http://100.110.175.36:18100`.

## Interactive priority (12:19 incident)

Casey's phone SDXL generation crawled while three heavy jobs (his SDXL +
playtest Wan + playtest Hunyuan paint) ran concurrently at 16 GB available.
The playtest jobs were evicted; his image completed. That eviction is recorded
as a **pass of the priority behaviour**, not a defect. Standing design now:

- The heavy-job queue has two classes. Interactive jobs (a person at the
  portal) always run ahead of background jobs (playtest, ambient display,
  agent batch; marked with `X-Thor-Job-Class: background`). A running job is
  never preempted; ordering applies to the queue. Queue class + position show
  in the UI status line.
- Ambient display generation yields for 15 minutes after any interactive job.
- The playtest harness gates heavy cells on recent interactive activity.

## Retest 2 (8 cells, 7 pass)

- Page load < 2 s during heavy generation: **PASS** — `/` 0.01 s,
  `/api/status` 0.05 s, `/showcase` 0.00 s, `/iterate` 0.00 s while a FLUX job
  ran (the job itself completed in 210.1 s under cargo load).
- I2V (bf16 VAE): PASS 116.8 s (gen 20.0 s). Standard video: PASS 89.7 s
  (gen 79.4 s). Frames viewed coherent.
- Hunyuan shape: PASS 275.2 s (485,138 faces). Hunyuan paint: PASS 1504.0 s
  (paint 1387.2 s under paging; budget floor raised after this run).
- History re-run: functional PASS, byte-identical FAIL — same seed+params
  produced mean |Δ| 0.40, max 63 (GPU nondeterminism). Recorded honestly;
  re-run is correct, bit-exactness is not a property of this stack.
- Bad-model history clean: PASS.

## Playtest B — Iterate loop (8 cells, 8 pass)

Thread `82ca574e6d59` ("Playtest — harbor troller"), Forge-backed:

1. New thread: PASS.
2. v1 image+chips: PASS 10.8 s — Lightning image, VLM critique ("missing the
   sense of motion… moored, not departing"), judge verdict, 3 `Try:` chips.
3. Steer "warmer light, more weathered hull" → v2: PASS 14.3 s, 3 chips.
4. Version strip: PASS (v1, v2 with captions).
5. 3D from v2 (TripoSG): PASS 57.8 s — model3d card produced; final text was
   "(stopped after tool rounds — ask me to continue)" after the card, a minor
   UX wart: the asset lands but the closing summary is truncated.
6. Vibe-code turn: PASS 67.4 s — sandbox Python loaded the GLB and printed
   Vertices: 174807, Faces: 349786, with code cards shown.
7. Branch v1 → video: PASS 279.9 s — branch thread `5721337fd2ca`, quick
   Wan video card.
8. Versions → Showcase: PASS 5/5 added with prompts carried from cards.

Notes: the local coder model does not reliably emit the seed's `Prompt:` line
in its prose; the exact prompt is still recorded because Forge cards now carry
it. One version (v5) is a Freefall screenshot card the agent captured mid-turn;
versions include every image card, screenshots included. The v5 entry was
removed from the Showcase as curation.

## Reachability proofs

- LAN: all pages (`/`, `/status`, `/image`, `/video`, `/chat`, `/perception`,
  `/3d`, `/freefall`, `/display`, `/agent`, `/iterate`, `/showcase`) and APIs
  return 200 from `192.168.0.78`, each < 10 ms at rest.
- Tailnet: `http://100.110.175.36:18100/` from the Oracle returns the Prompt
  portal (0.17 s). `ss` on the Oracle shows :18100 listening only on
  `127.0.0.1` and `100.110.175.36`; the public IP refuses. The whole portal
  rides the tailnet bind — acceptable because the tailnet is Casey's private
  network; nothing is publicly exposed.
- QR codes on the Reach card verified byte-identical to segno regeneration.
- History + Showcase persist across portal restart (history=30, showcase=37
  at retest; 52 showcase entries at ship, 40 with recorded prompts, 12
  honestly "prompt not recorded").

## Known deficits

- Forge's MiniMax backend is still unkeyed (local coder/VLM brains only);
  needs one Thor-desk login to mint.
- Thor `gh` auth is expired; pushes go through the Oracle bundle route.
- Orin and ProArt were unreachable throughout, so laptop-side LAN verification
  from a second device is still owed; LAN proof is via `192.168.0.78` from
  the Thor plus Casey's own phone use during the incident.
- Video service load fix (`device_map="cuda"`) lives in
  `~/video-studio/app.py` on the Thor (backup
  `app.py.bak-2026-12-17-loadfix`); it is not in this repo.
- bf16 VAE decode can leave minor color artifacts at frame edges; fp32
  decode stalls under memory pressure. bf16 is the shipped trade.
