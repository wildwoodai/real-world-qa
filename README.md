# real-world-qa

> **Stop shipping bugs that pass every unit test and static screenshot yet flicker, black out, or pop up OS prompts within 5 seconds when a real human opens your app.**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-zero%20(Python%20stdlib%20%2B%20Node%2018%2B%20%2B%20FFmpeg)-brightgreen.svg)](scripts/temporal-video-audit.py)
[![Platforms](https://img.shields.io/badge/works%20with-Antigravity%20%7C%20Claude%20Code%20%7C%20Codex%20%7C%20Cursor-informational.svg)](#installation)

AI coding agents are great at getting unit tests green and taking crisp static screenshots—yet humans still open the finished app and immediately hit obvious glitches:
- **1-frame black flashes** on play/pause or route transitions that a single settled screenshot can never see.
- **Partial-viewport / scissor flickers** (1 Hz corner or quadrant blackouts during playback or canvas redraw).
- **Playhead & slider blackouts or 15–30 Hz scrub strobing** that only happen under **real mouse hover & continuous mouse-down drags** (firing real `ToolTip` / `Slider` popups), never under synthetic `Seek()` API calls.
- **HDR ↔ Rec.709 / gamma / theme tone snaps** or **1–4 frame window disappearances** during mode or process handoffs.
- **Unexpected OS modal prompts** (macOS `SecurityAgent` / Keychain password dialogs, Gatekeeper alerts, crash reporters) hidden during development because automated tests used ad-hoc builds or auth-bypass environment variables.

**`real-world-qa`** is a drop-in Antigravity / AI coding agent skill + three zero-dependency executable tools that enforce **Ship-Artifact Parity → Continuous 30–60 fps Capture + Real HID Gestures → Automated Frame-by-Frame Temporal Glitch Audit → 3-Up Anomaly Contact Sheets → Hard QA Release Gate**.

---

## What It Detects Automatically (100% of Frames at 30–60 fps)

[`scripts/temporal-video-audit.py`](scripts/temporal-video-audit.py) streams any VFR/CFR screen recording (`.mov`, `.mp4`, `.webm`, `.mkv`) through your local `ffmpeg` into a normalized CFR stream (pure Python 3 stdlib—zero `pip`, zero `PIL`, zero `numpy`) and runs **6 deterministic detectors**:

| Detector | What It Catches | How It Avoids False Positives |
| :--- | :--- | :--- |
| **`BLACK_FLASH`** | 1–7 frame full-frame or viewport dark flashes (e.g., Play/Pause or swapchain drops) | **Triad-rebound check** (`F[t-k] → dark F[t] → F[t+k]`) ignores legitimate dark scenes and real fade-to-black cuts |
| **`TILE_SCISSOR_GLITCH`** | Partial viewport / corner / quadrant blackouts missed by whole-frame brightness averages | **3×3 spatial tile grid** tracking per-tile dark-pixel fraction + localized triad MAD rebound |
| **`STROBE_FLICKER`** | 5–30 Hz scrub strobing, render loops, and transient 1–4 frame bright/gray/stale-frame pops | Alternating luminance sign-reversal bursts + Triad MAD inequality (`min(mad(t,pre), mad(t,post)) >> mad(pre,post)`) |
| **`VIEWPORT_DRAG_BLACKOUT`** | Sustained 120 ms–8 s viewport blackouts during slider/playhead drags while chrome stays lit | Multi-tile sustained dark drop followed by rebound to pre-drag exposure |
| **`TONE_COLOR_SNAP`** | Abrupt HDR ↔ SDR / Rec.709 / gamma / LUT shifts **AND transient 16–220 ms (1–13 frame) Play/Pause HDR→709→HDR or opaque-layer reveal pops** | Requires **high structural correlation** (`corr ≥ 0.85`, same scene) **AND coherent directional luma/highlight/chroma shift** (rejects scene cuts and sidebars) |
| **`FREEZE_STALL`** | Mid-playback/animation duplicate-frame freezes (`--expect-motion`) | Flags unexpected static runs bounded by active motion (ignoring intentional leading/trailing pause) |

Whenever any glitch is detected, it exits with code **`2`** and automatically renders a **3-up anomaly contact sheet (`anomalies_contact_sheet.png`)**—`Blue = BEFORE | Red = GLITCH | Green = AFTER`—so an agent or engineer sees the exact glitch frame immediately.

---

## The 6-Stage Real-World QA Protocol

```text
  Stage 1 · Ship-Artifact Parity
            Verify the real signed/built artifact (spctl, codesign -dr - across ALL
            nested executables, or prod bundle). Zero auth/license/launcher bypasses.
                │
                ▼
  Stage 2 · First-60-Seconds Human Torture Script (30-60 fps Video + 40 Hz Sentinel)
            Cold OS launch -> uninterrupted watch -> slow HID hover sweep ->
            continuous mouse-down drag (active & paused) -> rapid toggles ->
            mode/process handoff -> clean quit & relaunch.
                │
                ▼
  Stage 3 · Deterministic Frame-by-Frame Temporal Audit (temporal-video-audit.py)
            Scan 100% of frames across all 6 temporal detectors (exit 0 or 2).
                │
                ▼
  Stage 4 · 3-Up Visual Contact-Sheet Inspection (Agentic Zoom-In)
            Inspect anomalies_contact_sheet.png & keyframes_contact_sheet.png.
            Fix any real bug, rebuild target artifact, and loop Stages 2-4.
                │
                ▼
  Stage 5 · Record Proof-of-Work Run Ledger (qa-gate.mjs record-run)
            Attach video, audit.json, 40 Hz window/modal telemetry, HID gestures,
            and visual notes.
                │
                ▼
  Stage 6 · Hard Release Gate (qa-gate.mjs gate -> MUST exit 0)
            Blocks sign-off on ANY unresolved temporal glitch, zero-window disappear,
            SecurityAgent/OS modal, missing HID gestures, or bypassed ship artifact.
```

---

## Bundled Zero-Dependency Tools

| Tool | Runtime | Purpose |
| :--- | :--- | :--- |
| [`scripts/temporal-video-audit.py`](scripts/temporal-video-audit.py) | Python 3 stdlib + `ffmpeg` | Frame-by-frame temporal glitch auditor (incl. 16–220 ms transient HDR/SDR tone-pop detection) + 3-up `BEFORE \| GLITCH \| AFTER` contact sheet renderer (`--self-test` verifies 7/7 synthetic cases) |
| [`scripts/macos-session-recorder.py`](scripts/macos-session-recorder.py) | Python 3 stdlib + macOS `swiftc` + `screencapture` | Co-records continuous 60 fps macOS video, 40 Hz `CGWindowList` + `CGDisplayCopyDisplayMode` hardware modeset sentinel + all-layer (`0..2000`) `SecurityAgent`/CrashReporter sentinel, `hover_dwell` tooltip tests, and hit-verified `CGEvent` drags (`drag_miss_count == 0`) |
| [`scripts/windows-session-recorder.py`](scripts/windows-session-recorder.py) | Python 3 stdlib + Win32 `ctypes` + FFmpeg `ddagrab` | Co-records continuous 60 fps Windows DXGI swapchain video, 40 Hz `EnumWindows` + `EnumDisplaySettingsW` hardware modeset sentinel + `CredentialUIBroker`/`Consent`/`WerFault` modal sentinel, `hover_dwell` tooltip tests, and hit-verified `SendInput` drags (`drag_miss_count == 0`) |
| [`scripts/qa-gate.mjs`](scripts/qa-gate.mjs) | Node 18+ (zero deps) | Deterministic Proof-of-Work ledger and hard release gate (`init`, `set-artifact`, `record-run`, `record-waiver`, `status`, `gate`, `--self-test` — hard-blocks unresolved anomalies, display modesets, missed drags, zero-window disappears, and OS modals) |

Platform playbooks for **macOS**, **Web / Playwright**, **Windows (`ddagrab` + FlaUI)**, and **Mobile (`simctl` / `adb`)** are in [`references/PLATFORM-PLAYBOOKS.md`](references/PLATFORM-PLAYBOOKS.md), and category-specific "First-60-Seconds Human Torture Scripts" are in [`references/HUMAN-JOURNEY-CHECKLISTS.md`](references/HUMAN-JOURNEY-CHECKLISTS.md).

---

## Installation

### Google Antigravity (Global Skill)
```bash
git clone https://github.com/wildwoodai/real-world-qa.git ~/.gemini/config/skills/real-world-qa
```

### Claude Code / Codex / Cursor / Generic Agent Skills
Clone into your agent's skills directory (e.g., `~/.claude/skills/real-world-qa` or `.agents/skills/real-world-qa`) and verify all bundled tools pass their built-in self-tests:

```bash
SKILL_DIR="$HOME/.gemini/config/skills/real-world-qa"

# 1. Verify temporal glitch detector (7 synthetic cases: 100% recall, 0 false positives)
PYTHONDONTWRITEBYTECODE=1 python3 "$SKILL_DIR/scripts/temporal-video-audit.py" --self-test

# 2. Verify QA release gate
node "$SKILL_DIR/scripts/qa-gate.mjs" --self-test

# 3. (macOS only) Verify Swift CGWindowList/SecurityAgent sentinel + screencapture
PYTHONDONTWRITEBYTECODE=1 python3 "$SKILL_DIR/scripts/macos-session-recorder.py" --self-test
```

### Quick CLI Usage
Audit any existing screen recording (macOS `.mov`, Playwright `.webm`, Windows `.mp4`):
```bash
PYTHONDONTWRITEBYTECODE=1 python3 "$SKILL_DIR/scripts/temporal-video-audit.py" \
  path/to/recording.mov \
  --out-dir ./qa-audit \
  --fps 60 \
  --expect-motion
```

---

## Pairing With Other Skills

- Pair with **[`wildwoodai/task-adherence`](https://github.com/wildwoodai/task-adherence)**: `task-adherence` verifies *every clause of your user prompt* against live runtime evidence; `real-world-qa` proves *zero temporal flickers, drag blackouts, window disappears, or OS prompts* when a real human uses the shipped artifact.

---

## Credits, Inspirations & Open-Source Attribution

All code and documentation in `real-world-qa` were written from scratch under the [MIT License](LICENSE) with **zero vendored or copied third-party source code**. This methodology was directly inspired by published engineering research and open-source work from the following teams and projects (see also [`NOTICE`](NOTICE) and [`references/RESEARCH-SYNTHESIS.md`](references/RESEARCH-SYNTHESIS.md)):

| Source / Project | Inspiration & Credit |
| :--- | :--- |
| **Anthropic** (*Building Effective Agents*, Claude Code, Computer Use) | Generator–Verifier separation, deterministic pass/fail verification scripts outside LLM judgment, environmental GUI grounding, and fresh-context evaluators. |
| **Google DeepMind / Gemini Team** (Multimodal & Agentic Video Understanding) | Hybrid deterministic-scan → targeted high-resolution visual zoom-in pipeline across 100% of frames instead of lossy 1 fps sampling. |
| **Microsoft & Playwright Contributors** ([`microsoft/playwright`](https://github.com/microsoft/playwright), [`microsoft/playwright-mcp`](https://github.com/microsoft/playwright-mcp), Apache-2.0) | Synchronized video + trace co-recording, accessibility-tree + real pointer hover/drag gestures, and ROI-scoped visual assertions. |
| **Cursor Team** (Closed-Loop Verification & Bugbot) | Closed-loop build → launch → record → audit → fix workflows, file-backed telemetry logs, Artifact-Based Proof-of-Work, and model-auditing-model review. |
| **Jesse Vincent & [`obra/superpowers`](https://github.com/obra/superpowers)** (MIT) | Strict separation between implementation and real-app QA verification, banning "verified in code" sign-offs. |
| **SkillsBench & `agent-skills` Contributors** | Multi-frame temporal brightness/layout flicker sweeps (`detect-flicker.ts`) and visual quality testing skills. |
| **TestDino (`testdino-hq/playwright-skill`), [Argos CI](https://github.com/argos-ci/argos) (MIT), and [BackstopJS](https://github.com/garris/BackstopJS) (MIT)** | Evidence-first visual triage, side-by-side contact sheets, and hard visual regression release gates. |
| **[FFmpeg Project](https://ffmpeg.org/)** *(external user-installed CLI; not bundled)* | Constant-frame-rate normalization, raw frame streaming, contact-sheet composition, and conceptual inspiration from `blackdetect`/`freezedetect`. |
| **[FlaUI](https://github.com/FlaUI/FlaUI) (MIT) & Apple macOS Platform Frameworks** | Windows UIA3 + `ddagrab` and macOS CoreGraphics (`CGWindowListCopyWindowInfo`, `CGEvent`) / `screencapture` desktop automation patterns. |

---

## License

[MIT License](LICENSE) — Copyright (c) 2026 Wildwood AI.
