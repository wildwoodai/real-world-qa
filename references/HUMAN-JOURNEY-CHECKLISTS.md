# First-60-Seconds Human Torture Checklists

Every bug a user calls "obvious" happens inside the **first 60 seconds** of normal human interaction. Pick the checklist matching your app category and record the entire sequence at **30–60 fps** — never run steps in isolation with mocks when doing release QA.

---

## 1. Video Players, NLEs, Media & GPU-Accelerated Desktop Apps
1. **Cold Launch via OS File Open:** Open a **real** high-res clip (e.g., 4K60 LOG/HDR, RAW, and non-16:9 clip) via Finder `open -a` / double-click — NOT a synthetic 16×16 stub and NOT bypassing the native launcher.
   - *Verify:* 0 unexpected Keychain / Gatekeeper / permission prompts; UI chrome visible (never blank); exact aspect ratio (0 black bars); correct initial color space / HDR EDR headroom.
2. **Uninterrupted 10-Second Playback Watch (on 59.94p/60p/50p/25p & HDR/LOG clips):** Do not touch anything for 8–10 s while playing at 1× speed.
   - *Catches:* Unrequested hardware display modesets (`display_modeset_count > 0` via `CGDisplaySetDisplayMode` that cut out the physical monitor below screen capture!), 1 Hz auto-scaler reallocations, scissor-clip flashes, A/V clock glitches, unexpected frame freezes.
3. **Stationary Tooltip-Dwell (`hover_dwell`, ≥ 1000 ms) + Toolbar Hover Sweep:** Dwell stationary for **≥ 1000 ms** on the seek slider, Play/Pause button, and toolbar buttons so native `ToolTip` popups (600–800 ms delay) actually open, then sweep across the rest of the toolbar.
   - *Catches:* Hover `ToolTip` popups triggering popup-occlusion logic (`IsLightDismissEnabled`) that hides GPU/Metal/D3D11 layers to solid black or snaps HDR down to Rec.709!
4. **Hit-Verified Real HID Playhead Scrub — WHILE PLAYING (in EVERY primary view mode):** Measure exact slider track coordinates from a full-window screenshot first, then `leftMouseDown` → hold 150 ms → drag smoothly right → left → right over 2.5 s → `leftMouseUp`. Confirm `drag_miss_count == 0`!
   - *Catches:* Blind coordinate drags missing the track, mouse-down thumb popups blacking out the viewport, HDR → Rec.709 snaps during drag, seek storms, stale frame flashbacks.
5. **Direct UI Play/Pause Button Clicks + Keyboard Toggles (in EVERY primary view mode):** Click the actual on-screen Play/Pause button 4× (with 0.9 s intervals) AND press `Space` 4×, then `Right Arrow` / `Left Arrow` 4×.
   - *Catches:* 2-frame Play-click HDR → Rec.709 → HDR flicker, Pause reverting permanently to Rec.709 (`HDR · Loading…` race), 1-frame black gap, dead keyboard focus after clicking UI controls.
6. **Hit-Verified Real HID Playhead Scrub — WHILE PAUSED (in EVERY primary view mode):** Drag the playhead thumb directly along the track while paused (`drag_miss_count == 0`).
   - *Catches:* Tearing down the paused 16-bit HDR GPU surface during drag (reverting color to 8-bit Rec.709 while dragging!), 15–30 Hz strobing from destroying/recreating bitmaps/CALayers per tick.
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
