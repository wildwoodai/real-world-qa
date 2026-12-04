---
name: real-world-qa
description: >-
  Real-world, human-perception QA methodology and automated temporal glitch
  detection for desktop apps (macOS/Windows), video/media/creative tools, and
  web apps. Eliminates the "passes unit tests and static screenshots, glitches
  immediately when a human opens it" failure mode by recording continuous
  30-60 fps video of real human HID gestures (hover, drag/scrub, mode switches,
  resizes) on the actual shipped/signed artifact, running automated
  frame-by-frame temporal anomaly detection (black flashes, scissor/quadrant
  blackouts, strobe flicker, drag blackouts, HDR<->SDR tone snaps, freezes),
  monitoring 40 Hz OS window/modal sentinels (zero-window disappears, resize
  jumps, SecurityAgent/Keychain prompts), inspecting 3-up anomaly contact
  sheets, and passing a hard QA release gate. Use before shipping or whenever
  testing live playback, rendering, animations, transitions, sliders/scrubbing,
  signing/OS integration, or verifying that no obvious glitches exist.
---

# Real-World Human-Perception & Temporal Glitch QA (`real-world-qa`)

Stop shipping bugs that pass every unit test, formal check, and static screenshot yet glitch within 5 seconds when a real human opens the app.

> **Core Principle:** Static screenshots are **mathematically blind** to temporal glitches (1-frame black flashes, 1 Hz scissor flickers, 15–30 Hz scrub strobing, HDR ↔ Rec.709 tone snaps, 1–4 frame window disappearances), and synthetic shortcuts (test-only auth/license bypass env vars, CLI shortcuts, programmatic `Seek()` instead of real mouse drags) hide real-world OS, pointer-popup, and signing bugs. This skill forces every release candidate through **Ship-Artifact Parity → Continuous 60 fps Capture + Real HID Gestures → Automated Frame-by-Frame Signal Audit → 3-Up Visual Inspection → Hard QA Gate**.

*(Synthesized from engineering best practices published by Anthropic, Google/Gemini, Microsoft, Cursor, and open-source GitHub visual/video QA tooling — see [references/RESEARCH-SYNTHESIS.md](./references/RESEARCH-SYNTHESIS.md).)*

---

## Why Traditional AI Testing Misses Obvious Bugs

| Blind Spot | What Passes | What Breaks in Real Life | How `real-world-qa` Catches It |
| :--- | :--- | :--- | :--- |
| **Static single-frame screenshots** | End-state PNG at `t = 2s` looks crisp | 1 Hz black/scissor flash, 2-frame Play/Pause HDR→709→HDR pop, 15–30 Hz scrub strobe, 1–4 frame window disappear | Continuous **30–60 fps video recording** + frame-by-frame triad-rebound, tile-blackout & transient tone-pop audit (`temporal-video-audit.py`) |
| **Synthetic API / keyboard shortcuts / missed clicks** | `Seek(t)` unit test passes, or blind `drag` misses a slider by 6 px and silently passes | Real UI Play-button click flickers; hovering ≥1s triggers a `ToolTip` popup that drops HDR to 709 or blanks video; playhead drag reverts to 709 | **Real OS HID gestures + Visual Hit-Verification**: `hover_dwell` (`≥1000 ms` to force tooltips open), direct UI button `click`s, and automated `drag_miss_count == 0` pixel-delta verification |
| **Compositor-only capture missing hardware display blackouts** | `screencapture` video looks clean (`0` black frames) | App calls `CGDisplaySetDisplayMode` (120→59.94 Hz) mid-playback/after pause, cutting the physical monitor to solid black for 0.5–2 s *below* screen capture! | **40 Hz Hardware Display Modeset Sentinel** (`CGDisplayCopyDisplayMode` polling in `macos-session-recorder.py` → hard gate failure on `display_modeset_count > 0`) |
| **Test-bypass env vars & single-mode checks** | Ad-hoc build with `LICENSE_DIR` passes, or only Cinema Mode tested while Pro Mode breaks | Cross-binary Keychain ACL prompt (`SecurityAgent`), Pro Mode paused-drag/pause 709 revert, Launcher → Studio handoff jump | **Ship-Artifact Parity + Multi-Mode Matrix**: test the **actual signed/installed bundle** via **real OS entrypoints** across **every primary mode** (e.g., Cinema AND Pro) with zero bypasses |
| **Developer self-rationalization** | Same-turn agent assumes glitch is "just capture noise" or skips QA after "small UI/logo tweaks" | Obvious flicker ships to the user | **Hard Quantitative Gate (`qa-gate.mjs`)** + automatic **3-up anomaly contact sheets** (`BEFORE \| GLITCH \| AFTER`) inspected via `read_file` on **every** release candidate |

---

## Mandatory 6-Stage Real-World QA Protocol

Execute Stages 1–6 in order before claiming an app, feature, playback/rendering fix, or release is verified.

### Stage 1 · Initialize QA Ledger & Enforce Ship-Artifact Parity
1. Create a run ledger in your scratch directory (never inside the user's repo):
   ```bash
   node "<skill_dir>/scripts/qa-gate.mjs" init \
     --file "<scratch>/real-world-qa.json" \
     --app "<App Name + Version>" \
     --target "<Exact artifact path or live URL>" \
     --platform "<macos|windows|web|mobile>"
   ```
2. **Ship-Artifact Parity Check (Non-Negotiable):**
   - Identify the **exact customer artifact** (e.g., `/Applications/MyApp.app` signed with Developer ID / Store cert, packaged `.exe`, or production `vite build` / deployed URL).
   - Verify signature/integrity BEFORE testing (e.g., `spctl -a -vv`, `codesign --verify --deep --strict`, `codesign -dr -` across **every** nested executable inside `Contents/MacOS/`!).
   - Record artifact provenance with `qa-gate.mjs set-artifact`. Never pass test-bypass env vars that suppress Keychain, auth, permissions, or launcher routing in the final ship check (if you also run an isolated test case, you MUST still run an un-bypassed ship-entrypoint check!).

### Stage 2 · Execute the "First-60-Seconds Human Torture Script" Under Continuous 30–60 fps Recording
Select the matching real-world journey from [references/HUMAN-JOURNEY-CHECKLISTS.md](./references/HUMAN-JOURNEY-CHECKLISTS.md) and platform capture recipe from [references/PLATFORM-PLAYBOOKS.md](./references/PLATFORM-PLAYBOOKS.md).

Every real-world UI/media session MUST capture **continuous 30–60 fps video** PLUS **40 Hz OS/runtime telemetry** covering ALL applicable human gestures:
1. **Cold Launch via Real OS Entrypoint** with **real user media/data** (never only a 16×16 synthetic file).
2. **Uninterrupted Watch (5–10 s)** during active playback, scrolling, or animation (catches 1 Hz timer/auto-scaler glitches and stutter/freeze runs).
3. **Stationary Pointer Tooltip Dwell (`hover_dwell`, ≥ 1000 ms) + Hover Sweep:** Dwell stationary for **≥ 1000 ms** directly on interactive controls that own tooltips (seek slider, Play/Pause button, toolbar icons) so OS/framework hover `ToolTip` popups (typically delayed 600–800 ms) ACTUALLY open — a fast 200 ms sweep will miss tooltip-triggered GPU/HDR occlusion bugs!
4. **Hit-Verified Mouse-Down Continuous Drag / Scrub** (both **while active/playing** AND **while paused/idle**, in **every** view mode): `mouseMoved` → `leftMouseDown` → smooth 60 Hz `leftMouseDragged` sweep (15% → 85% → 25%) → `leftMouseUp`. Verify `drag_miss_count == 0` in `telemetry.json` (never trust a blind coordinate drag whose pixels didn't move — measure exact control coordinates from a full-window frame first!).
5. **Direct UI-Button Clicks + Keyboard Toggles** (click the actual Play/Pause UI button × 4 AND press `Space` × 4, Step/Arrow keys × 4, Tab/View switches × 2, Maximize ↔ Unmaximize, Window Resize drag).
6. **Mode / Process Transitions & Hardware Display Sentinel** (e.g., Cinema ↔ Pro, Light ↔ Dark, HDR ↔ SDR, Route navigation) monitored at **40 Hz** for:
   - `zero_window_ticks == 0` (app must NEVER disappear between frames)
   - `display_modeset_count == 0` (app must NEVER trigger unrequested `CGDisplaySetDisplayMode` refresh-rate switches that black out the physical monitor below screen capture!)
   - `drag_miss_count == 0` (every expected `drag` gesture must visually move the UI/content!)
   - Window frame continuity (`|dx|, |dy|, |dw|, |dh|` within tolerance — zero surprise jumps)
   - `unexpected_modal_ticks == 0` (no `SecurityAgent`, crash dialog, or broken permission sheet).
7. **Clean Quit & Cold Relaunch** (verifies persistence, hardware display/audio restore, zero zombie processes, zero repeated prompts). **NEVER skip `real-world-qa` before any release push**, even when the latest commit only touched icons/UI/branding — always verify the exact build going to users!

On macOS, run [scripts/macos-session-recorder.py](./scripts/macos-session-recorder.py) to co-record 60 fps window/screen video + 40 Hz `CGWindowList` + all-layer `SecurityAgent` sentinel + real `CGEvent` HID gestures in one command. On Windows 10/11, run [scripts/windows-session-recorder.py](./scripts/windows-session-recorder.py) to co-record 60 fps `ddagrab` DXGI swapchain video + 40 Hz Win32 `EnumWindows` / `CredentialUIBroker` / `WerFault` modal sentinel + real `SendInput` HID gestures using the exact same `gestures.json` format.

### Stage 3 · Run Deterministic Frame-by-Frame Temporal Glitch Audit
NEVER judge a recording by skimming 2 static frames or watching at 1 fps. Run [scripts/temporal-video-audit.py](./scripts/temporal-video-audit.py) on **EVERY** recorded `.mov` / `.mp4` / `.webm`:
```bash
PYTHONDONTWRITEBYTECODE=1 python3 "<skill_dir>/scripts/temporal-video-audit.py" \
  "<recording.mov>" \
  --out-dir "<scratch>/audit-<case>" \
  --roi "<x,y,w,h_normalized_optional>" \
  --expect-motion   # add for active playback/animation segments
```
What `temporal-video-audit.py` automatically detects across **every single frame**:
- **`BLACK_FLASH`**: 1–4 frame full-frame or viewport-ROI dark flash with triad rebound (`F[t-k] → dark F[t] → F[t+k]`), ignoring legitimate dark scenes and real scene cuts.
- **`TILE_SCISSOR_GLITCH`**: Per-tile 3×3 spatial grid blackout + rebound — catches 25%–50% corner/quadrant scissor glitches that whole-frame brightness averages miss!
- **`STROBE_FLICKER`**: High-frequency oscillating luminance bursts (≥ 3 rapid alternating sign-flips within 0.5 s — catches 10–30 Hz scrub strobing and 1–4 Hz render loops).
- **`VIEWPORT_DRAG_BLACKOUT`**: Sustained viewport plunge to near-black (100 ms – 5 s) while window chrome remains visible, rebounding back to content (catches mouse-down GPU surface hiding).
- **`TONE_COLOR_SNAP`**: Detects BOTH sustained color/gamma steps AND **transient 16–220 ms triad tone pops** (`F[pre] → snapped F[peak] → F[post]` while structural correlation stays high, `corr >= 0.85`) — catches even a 2-frame Play/Pause HDR ↔ Rec.709 flicker and mid-drag color reverts without false-triggering on video scene cuts!
- **`FREEZE_STALL`** *(when `--expect-motion` is set)*: Unexpected duplicate-frame freeze runs (> 300 ms stall during expected motion).

The script outputs:
- `audit.json` (structured verdict `PASS`/`FAIL`, exact timestamps, frame indices, metrics)
- `audit.md` (human-readable anomaly summary)
- `anomalies_contact_sheet.png` (**3-up `BEFORE | GLITCH | AFTER` panels** for top flagged anomalies so you can inspect them directly!).

### Stage 4 · Visual Inspection of Contact Sheets & Agentic Zoom-In
Follow Google Gemini's **Agentic Video Understanding** & Anthropic's **Evidence-First** pattern:
1. Open `anomalies_contact_sheet.png` (if any anomalies exist) AND representative `start / mid / transition / end` keyframes directly with `read_file`.
2. **Never hand-wave an anomaly!** For every flagged glitch:
   - If it is a **real bug** (even a 1-frame flash, subtle scissor clip, tone snap, or clipped control): **STOP, diagnose root cause, fix it, rebuild the actual target artifact, and re-run Stages 2–4!**
   - Only mark an anomaly `benign` if you visually inspect the 3-up contact sheet and prove it is an intentional user action (e.g., an intentional black fade in the test video source itself, verified against the source clip).
3. For high-stakes releases (or after fixing multiple glitches), delegate a **fresh-context evaluator subagent** (Anthropic Generator-Verifier Separation / Cursor Bugbot pattern) to audit the contact sheets, telemetry JSON, and recordings independently!

### Stage 5 · Record Every Evidence Artifact & Check OS/Runtime Sentinels
Log every test run into the QA gate ledger:
```bash
node "<skill_dir>/scripts/qa-gate.mjs" record-run --file "<scratch>/real-world-qa.json" \
  --id "JOURNEY-01" \
  --journey "Cold Finder open -> 8s 4K60 S-Log3 play -> HID playhead drag -> Cinema->Pro" \
  --video "<path/to/recording.mov>" \
  --audit-json "<path/to/audit.json>" \
  --telemetry-json "<path/to/window_telemetry.json>" \
  --hid-gestures "hover_toolbar,drag_playhead_playing,drag_playhead_paused,click_pro_button" \
  --visual-notes "Inspected start/mid/end frames; 0 glitches, 0 clipping, active HDR EDR"
```

### Stage 6 · Pass the Hard Real-World QA Release Gate (MUST Exit `0`)
```bash
node "<skill_dir>/scripts/qa-gate.mjs" gate \
  --file "<scratch>/real-world-qa.json" \
  --markdown "<scratch>/real-world-qa-report.md"
```
- Do **NOT** declare the app "tested", "glitch-free", or "ready to ship" if `qa-gate.mjs gate` returns non-zero.
- In your final message to the user, include the concise **Real-World QA Proof-of-Work Table** (Artifact tested, Journeys recorded at fps/duration, Temporal Audit counts across all 6 glitch classes, OS Sentinel counts, and links to key frames/reports).

---

## Composing With Other Skills
- Pair with **`task-adherence`** when implementing multi-part user requests (`task-adherence` verifies *every clause of the spec*; `real-world-qa` proves *zero temporal/visual/OS glitches* when a real human uses the shipped artifact).
- Pair with **`ui-craft-enforcer`** or **`customer-simulator`** for static brand-system linting and web UX copy/persona clarity.

---

## Bundled Tools & References
- [scripts/temporal-video-audit.py](./scripts/temporal-video-audit.py) — Zero-pip-dependency 30–60 fps temporal glitch detector + 3-up anomaly contact sheet renderer (`--self-test` supported).
- [scripts/macos-session-recorder.py](./scripts/macos-session-recorder.py) — macOS 60 fps capture + 40 Hz `CGWindowList`/all-layer `SecurityAgent` sentinel + real `CGEvent` HID mouse/hover/drag driver.
- [scripts/windows-session-recorder.py](./scripts/windows-session-recorder.py) — Windows 10/11 60 fps `ddagrab` DXGI capture + 40 Hz Win32 `EnumWindows` / `CredentialUIBroker` / `WerFault` modal sentinel + real `SendInput` HID driver.
- [scripts/qa-gate.mjs](./scripts/qa-gate.mjs) — Deterministic Proof-of-Work QA release gate (`--self-test` supported).
- [references/RESEARCH-SYNTHESIS.md](./references/RESEARCH-SYNTHESIS.md) — Industry best practices and explicit attributions for Anthropic, Google/Gemini, Microsoft/Playwright, Cursor, and open-source GitHub QA repos.
- [references/PLATFORM-PLAYBOOKS.md](./references/PLATFORM-PLAYBOOKS.md) — Exact capture & automation recipes for macOS, Windows, Web/Playwright, and Mobile.
- [references/HUMAN-JOURNEY-CHECKLISTS.md](./references/HUMAN-JOURNEY-CHECKLISTS.md) — Category-specific "First-60-Seconds Human Torture Scripts".
- [NOTICE](./NOTICE) — Explicit credits, inspirations, and open-source attributions.
