# First-60-Seconds Human Torture Checklists

Every bug a user calls "obvious" happens inside the **first 60 seconds** of normal human interaction. Pick the checklist matching your app category and record the entire sequence at **30–60 fps** — never run steps in isolation with mocks when doing release QA.

---

## 1. Video Players, NLEs, Media & GPU-Accelerated Desktop Apps
1. **Cold Launch via OS File Open:** Open a **real** high-res clip (e.g., 4K60 LOG/HDR, RAW, and non-16:9 clip) via Finder `open -a` / double-click — NOT a synthetic 16×16 stub and NOT bypassing the native launcher.
   - *Verify:* 0 unexpected Keychain / Gatekeeper / permission prompts; UI chrome visible (never blank); exact aspect ratio (0 black bars); correct initial color space / HDR EDR headroom.
2. **Uninterrupted 10-Second Playback Watch:** Do not touch anything for 8–10 s while playing at 1× speed.
   - *Catches:* 1 Hz auto-scaler/resolution reallocations, scissor-clip flashes, A/V clock glitches, periodic telemetry UI thrash, unexpected frame freezes.
3. **Real HID Toolbar Hover Sweep:** Move the mouse slowly across every top/bottom toolbar button and slider, pausing ~200 ms on each to let native `ToolTip` popups open.
   - *Catches:* Hover popups triggering popup-occlusion logic that hides GPU/Metal/D3D11 layers to solid black!
4. **Real HID Playhead Scrub — WHILE PLAYING:** Move pointer to playhead thumb, `leftMouseDown`, hold 150 ms, drag smoothly right → left → right over 2.5 s, release `leftMouseUp`.
   - *Catches:* Mouse-down thumb popups blacking out the viewport until mouse-up, seek storms, stale frame flashbacks.
5. **Rapid Play / Pause / Step Toggles:** Press `Space` 4 times (with 0.8 s intervals), then `Right Arrow` / `Left Arrow` 4 times.
   - *Catches:* 1-frame black flash on Play start, 1-frame black gap or stale image flash on Pause, dead keyboard focus after clicking UI controls.
6. **Real HID Playhead Scrub — WHILE PAUSED:** Drag playhead smoothly across the timeline while paused.
   - *Catches:* 15–30 Hz strobing from destroying/recreating bitmaps or native Metal/GPU still layers per tick.
7. **Mode & Window Transitions:** Click Cinema ↔ Pro (both playing AND paused), switch HDR ↔ SDR, Maximize ↔ Unmaximize, and drag window corner to resize.
   - *Catches:* HDR → 709 → HDR brightness collapse, reverting to Rec.709, app disappearing for 1–4 frames on process handoff, unexpected window resize/jump, clipped right-edge buttons/icons, disappearing sidebars on maximize.
8. **Clean Quit & Cold Relaunch:** `Cmd+Q` / `Alt+F4`, verify 0 lingering processes and hardware display refresh rate restored, then relaunch and confirm preferences/license persisted cleanly with 0 repeat prompts.

---

## 2. Creative, Design, Photo & Canvas Apps (WebGL, Skia, Metal, CoreGraphics)
1. Open a real multi-layer / high-DPI project via the standard Open dialog or drag-and-drop.
2. Continuous pinch/scroll zoom (25% → 400% → Fit) and pan drag across the canvas under 60 fps capture.
3. Rapidly drag adjustment sliders (Exposure, Blur, Opacity, Brush Size) continuously back and forth — watch for canvas blanking, half-tile flashes, or lag spikes.
4. Open/close modals, color pickers, and context menus over the GPU canvas — verify clean z-ordering with zero flash when dismissing.
5. Undo/Redo (`Cmd+Z` / `Shift+Cmd+Z`) 5× rapidly — verify zero stale texture flash.
6. Resize window from compact → wide → maximized — verify zero clipped inspector controls or distorted aspect ratio.

---

## 3. Web Apps, SaaS Dashboards & Storefronts
1. **Cold Navigation (Fresh Incognito Context):** Load landing/app URL with cache empty — watch for FOUC (Flash of Unstyled Content), hydration layout shifts (`CLS >= 0.05`), broken fonts/images, or flickering skeleton loaders.
2. **Real Hover & Scroll Sweep:** Hover nav menus, cards, tooltips; scroll smoothly top-to-bottom and back — watch for sticky-header jitter, z-index collisions, or horizontal overflow.
3. **Interactive Form & Modal Flow:** Trigger validation errors, submit valid data, open/close drawers & modals, press `Escape` and browser `Back` — verify zero flicker, zero console errors, zero HTTP 4xx/5xx.
4. **Multi-Viewport Pass:** Repeat at Desktop (`1440×900`), Compact Laptop (`1280×800`), and Mobile (`390×844`) — verify zero clipped text, zero colliding buttons, zero unreadable overflow.
5. **Hard Reload Persistence:** Refresh page after mutating state — verify state persists without flashing stale/empty UI first.

---

## 4. General Native Desktop Utilities & Electron/Tauri Apps
1. Install from the **actual distributable** (`.dmg`/`.pkg`/`.msi`/`.exe`) into the standard OS apps folder.
2. Launch from OS launcher (Spotlight/Finder/Start Menu) — verify Gatekeeper/SmartScreen trust, Keychain/Credential Locker silence, and first-launch window geometry.
3. Toggle Light ↔ Dark OS appearance (if supported), drag across monitors / DPI scales (1× ↔ 2× Retina), minimize & restore, maximize & restore — all under continuous 30–60 fps capture.
4. Quit cleanly and relaunch — confirm window bounds, auth session, and preferences restore with zero prompts or flicker.
