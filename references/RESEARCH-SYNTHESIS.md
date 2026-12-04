# Research Synthesis: Industry & Open-Source Best Practices for Real-World AI QA

This reference distills engineering guidance published by **Anthropic**, **Google / Gemini**, **Microsoft**, **Cursor**, and **open-source GitHub QA ecosystems** into the concrete architecture of `real-world-qa`.

---

## 1. Anthropic (Claude Code, Computer Use, Agent Engineering)
**Core Publications & Patterns:** *Building Effective Agents*, Claude Code verification loops, Computer Use grounding, and adversarial evaluator patterns.

1. **The Generator–Verifier Gap:** When the same model context generates both the implementation and the tests, tests inherit the exact same blind spots and shortcuts. Decouple generation from verification via independent deterministic checks (compilers, E2E runners, signal detectors) and fresh-context evaluator subagents.
2. **Give the Agent a Deterministic Pass/Fail Check:** Never rely on prompt instructions like *"be careful"* or *"double-check for glitches"*. Wrap real-world verification in repeatable executable scripts (`temporal-video-audit.py`, `qa-gate.mjs`) that return hard exit codes and structured evidence.
3. **Environmental Ground Truth Over Token Assumptions:** GUI / Computer Use agents must ground every step in live rendered reality (screenshots, accessibility trees, OS window lists, real runtime outputs) rather than assuming code changes took visual effect.
4. **Enforce Invariants via Hard Gates, Not Soft Prompts:** Put non-negotiable release requirements behind deterministic gate scripts and hooks rather than trusting narrative summaries.
5. **Human-on-the-Loop via Verifiable Evidence:** Deliver structured Proof-of-Work artifacts (test logs, anomaly contact sheets, telemetry timelines) instead of asking the user to manually act as QA.

**How `real-world-qa` applies this:** Every check runs deterministic scripts (`temporal-video-audit.py`, `macos-session-recorder.py`, `qa-gate.mjs`) returning hard pass/fail exit codes, backed by fresh-context evaluation on high-stakes releases.

---

## 2. Google / Gemini (Multimodal Video Understanding & UI QA)
**Core Publications & Patterns:** Gemini Files API / Multimodal Live API, Agentic Video Understanding, semantic vs pixel-diff visual QA.

1. **Uniform 1 FPS Sampling Misses Micro-Glitches:** Traditional video QA that decodes uniformly at 1 fps wastes tokens on static stretches while completely missing 16–50 ms single-frame black flashes, scissor clips, and micro-flickers.
2. **Agentic Video Understanding (Coarse Signal Scan → High-Res Visual Zoom-In):** Combine fast deterministic scanning over 100% of frames with targeted high-resolution multimodal inspection of the exact flagged timestamp slices. This cuts visual-inspection tokens dramatically while achieving **frame-accurate** glitch detection.
3. **Structured Visual Evaluation Rubrics:** Ground visual inspection with explicit defect taxonomies (`BLACK_FLASH`, `TILE_SCISSOR_GLITCH`, `STROBE_FLICKER`, `VIEWPORT_DRAG_BLACKOUT`, `TONE_COLOR_SNAP`, `LAYOUT_CLIP`) and exact timestamps rather than open-ended *"does this look okay?"* questions.
4. **Deterministic Layer + Vision Layer Together:** Never let an LLM alone declare visual health without quantitative signal checks, and never let raw pixel-diff alone fail on harmless anti-aliasing noise — pair deterministic anomaly detection with multimodal human-like visual review of 3-up contact sheets.

**How `real-world-qa` applies this:** `temporal-video-audit.py` scans **every single frame at full 30–60 fps**, isolates exact anomaly triads (`t-k | t | t+k`), and renders compact 3-up contact sheets that the agent inspects visually via `read_file`.

---

## 3. Microsoft (Playwright, Playwright MCP, Trace Viewer & Visual Regression)
**Core Publications & Patterns:** Microsoft Playwright (`@playwright/test`), official `microsoft/playwright-mcp`, Trace Viewer, video recording, and `toHaveScreenshot`.

1. **Co-Recorded Evidence ("Trace + Video Together"):** A video alone tells you *what* flashed; pairing it with structured runtime traces (actions, DOM/window snapshots, console errors, network status, timing marks) tells you *exactly why* at the exact millisecond.
2. **Accessibility-Tree + Real User Actions:** `microsoft/playwright-mcp` interacts through semantic accessibility snapshots (`getByRole`, `getByLabel`, `getByTestId`) and real pointer actions (`mouse.move`, `down`, `up`) rather than brittle internal state mutation.
3. **Region-Scoped & Masked Comparisons:** Full-window raw diffs drown in noise from clocks, thumbnails, or moving video; scope checks to meaningful ROIs (viewport interior vs chrome strips) and isolate dynamic areas.
4. **Tight Tolerance + Standard Environment:** Never silence a failing visual check by inflating tolerance thresholds until real layout/clipping bugs pass; test in consistent OS/container environments matching customer targets.

**How `real-world-qa` applies this:** `macos-session-recorder.py` co-records 60 fps video alongside a 40 Hz window-geometry/modal/input-event timeline (`telemetry.json`), while `temporal-video-audit.py` supports `--roi` viewport scoping and a 3×3 spatial tile grid.

---

## 4. Cursor Team (Closed-Loop Verification & Artifact-Based Proof-of-Work)
**Core Publications & Patterns:** Cursor Agent Best Practices ("Closing the Loop"), built-in Browser visual verification, `.cursorrules` verification commands, and Bugbot multi-model auditing.

1. **Close the Loop Before Involving the Human:** An open-loop agent edits code and hands it to the user to discover obvious bugs; a closed-loop agent builds, launches, interacts, inspects rendered pixels, fixes failures, and re-verifies autonomously.
2. **Guard Multi-Viewport & Responsive Blind Spots:** Agents reading code tokens routinely miss right-edge clipping, overflow scrollbars, and collapsed toolbars across realistic window sizes (e.g., 1120px vs 1280px vs maximized vs mobile).
3. **Token-Efficient File-Backed Logs:** Write high-frequency telemetry and frame diagnostics to disk (`.json` / `.log`) and inspect summarized results + targeted slices rather than dumping raw logs into chat context.
4. **Artifact-Based Proof-of-Work & Model-Auditing-Model:** Every completion report should provide reproducible proof (commands run, quantitative pass metrics, visual evidence) and use an independent review pass on high-risk diffs.

**How `real-world-qa` applies this:** All recordings, telemetry JSON, and contact sheets are persisted to scratch files; `qa-gate.mjs` generates a concise Proof-of-Work report table and blocks completion until every requirement passes live.

---

## 5. Open-Source GitHub Best-Practice Repositories & Tools

| Ecosystem / Repo Pattern | Key Technique Adopted into `real-world-qa` |
| :--- | :--- |
| **`microsoft/playwright-mcp` & `microsoft/playwright`** | Accessibility-tree navigation, real pointer drag/hover events, synchronized video + trace artifacts, console/pageerror/network failure gates. |
| **`obra/superpowers` & separated QA evaluator skills** | Strict separation between implementation and real-app QA evaluation; banning "looks good in code" sign-offs. |
| **`skillsbench` (`detect-flicker.ts`) & `agent-skills/quality-visual-testing`** | Automated temporal brightness/layout stability sweeps across early/mid/final frames to detect CSS/hydration/render-loop flicker. |
| **`testdino-hq/playwright-skill` & `argos-ci` / `backstopjs`** | Evidence-first visual triage, side-by-side diff contact sheets, and strict PR/release gating on unresolved visual regressions. |
| **FFmpeg `blackdetect` / `freezedetect` / `scene` + OpenCV/SSIM QA pipelines** | Constant-frame-rate (CFR) normalization of VFR screen captures, frame-accurate black-flash detection (`d <= 1 frame`), and triad-rebound (`F[t-1] ↔ F[t] ↔ F[t+1]`) separation of real glitches from legitimate video cuts. |
| **macOS `ScreenCaptureKit` / `CGWindowList` / `CGEvent` & Windows `FlaUI` / `ddagrab`** | True desktop-app real-world testing outside browser sandboxes: capturing native Metal/D3D11 layers, OS sheets (`SecurityAgent`), multi-process window handoffs, and real HID pointer drags. |

---

## 6. Real-World Case Study: How This Methodology Catches Obvious Glitches Missed by Traditional AI Testing

This skill was forged after debugging real-world macOS Apple Silicon Metal video-player bugs that passed unit tests, formal verification, and static screenshots yet glitched immediately when a human opened footage:

| Bug Caught by a Human in Seconds | Why Traditional Testing Missed It | Exact `real-world-qa` Detector That Catches It Automatically |
| :--- | :--- | :--- |
| **1 Hz playback flicker (scissor clip on auto-scale)** | Static screenshots at settled frames missed transient 16–33 ms partial blackouts | `temporal-video-audit.py` **`TILE_SCISSOR_GLITCH`** (3×3 tile blackout + triad rebound) during Stage 2 10 s uninterrupted playback recording |
| **Playhead drag blacking out viewport until mouse-up** | Programmatic `Seek()` never triggered real UI `Slider` thumb popup / hover `ToolTip` occlusion | Stage 2 **real HID `leftMouseDown` → `leftMouseDragged` → `leftMouseUp`** + **`VIEWPORT_DRAG_BLACKOUT`** detector |
| **15–30 Hz strobing on paused scrub** | Never dragged playhead while paused under 60 fps continuous capture | Stage 2 **paused HID drag** + **`STROBE_FLICKER`** (alternating luma sign-reversal detector) |
| **1-frame black flash on Play / Pause** | Only sampled before & 1 s after Play/Pause | Stage 2 **rapid Spacebar toggles** + **`BLACK_FLASH`** (single-frame triad rebound detector) |
| **Mode-switch HDR→Rec.709→HDR flash, disappear, resize, 709 revert** | Tested secondary process directly instead of Launcher → Main UI handoff; ignored 40 Hz window gap | Stage 1 **Ship-Artifact Parity** + Stage 2 **real mode-switch click** + 40 Hz **`zero_window_ticks` & `|dx,dy,dw,dh|`** + **`TONE_COLOR_SNAP`** |
| **Repeated OS Keychain / credential password prompt** | Automated tests set test-bypass env vars or ran ad-hoc dev builds instead of signed release bundles | Stage 1 **Ship-Artifact Parity** (`codesign -dr -` across all nested binaries) + **40 Hz all-layer `SecurityAgent` sentinel** |

---

## 7. Credits & Open-Source Attribution

All scripts and documentation in `real-world-qa` are original MIT-licensed implementations written from scratch with zero vendored third-party code. The methodology directly synthesizes ideas and published engineering practices from:

- **Anthropic** — *Building Effective Agents*, Claude Code deterministic verification loops, Computer Use environmental grounding, and Generator–Verifier separation.
- **Google DeepMind / Gemini Team** — Multimodal & Agentic Video Understanding (coarse deterministic scan over 100% of frames followed by targeted high-resolution visual zoom-in).
- **Microsoft & Playwright Contributors** — [microsoft/playwright](https://github.com/microsoft/playwright) (Apache-2.0) and [microsoft/playwright-mcp](https://github.com/microsoft/playwright-mcp) (Apache-2.0) for synchronized video + trace co-recording, accessibility-tree interactions, real pointer gestures, and ROI-scoped visual assertions.
- **Cursor Team** — Closed-Loop Agent Verification, file-backed token-efficient telemetry, Proof-of-Work artifacts, and Bugbot model-auditing-model review.
- **Jesse Vincent & `obra/superpowers` Contributors** — [obra/superpowers](https://github.com/obra/superpowers) (MIT) for strict implementation-vs-verification separation and evidence-before-claims discipline.
- **SkillsBench & `agent-skills` Contributors** — Multi-frame temporal flicker sweeps (`detect-flicker.ts`) and visual quality skill patterns.
- **TestDino, Argos CI, and BackstopJS** — [argos-ci/argos](https://github.com/argos-ci/argos) (MIT), [garris/BackstopJS](https://github.com/garris/BackstopJS) (MIT), and Playwright visual triage workflows for side-by-side anomaly contact sheets and hard visual regression gates.
- **FFmpeg Project** — [FFmpeg](https://ffmpeg.org/) (LGPL/GPL; invoked solely as an external user-installed CLI binary at runtime, never bundled) for CFR normalization, raw frame streaming, contact sheet tiling, and inspiration from `blackdetect`/`freezedetect`.
- **FlaUI & Apple Platform APIs** — [FlaUI](https://github.com/FlaUI/FlaUI) (MIT) on Windows and Apple CoreGraphics (`CGWindowListCopyWindowInfo`, `CGEvent`) / `screencapture` on macOS.
