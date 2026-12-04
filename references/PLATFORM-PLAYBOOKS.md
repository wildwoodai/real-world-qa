# Platform Capture & Automation Playbooks

Use the exact playbook below for your target platform so Stage 2 records **continuous 30–60 fps video**, **real HID/pointer input**, and **synchronized OS/runtime telemetry**.

---

## 1. macOS Native / Desktop Apps (AppKit, SwiftUI, Uno/Skia, Electron, Tauri, Qt)

### Pre-Flight Ship-Artifact Verification
```bash
APP="/Applications/MyApp.app"
codesign --verify --deep --strict --verbose=2 "$APP"
spctl -a -vv "$APP"
# CRITICAL: Verify every executable in Contents/MacOS shares expected Team ID & identifier!
for exe in "$APP"/Contents/MacOS/*; do
  if file "$exe" | grep -q "Mach-O.*executable"; then
    echo "--- $exe ---"
    codesign -dr - "$exe" 2>&1
  fi
done
```

### Live 60 fps Video + 40 Hz Window/Modal Sentinel + Real HID Driver
Use the bundled recorder [../scripts/macos-session-recorder.py](../scripts/macos-session-recorder.py):
```bash
PYTHONDONTWRITEBYTECODE=1 python3 "<skill_dir>/scripts/macos-session-recorder.py" \
  --app "/Applications/MyApp.app" \
  --open-file "/path/to/real-test-media.mp4" \
  --out-dir "<scratch>/macos-qa-run" \
  --duration 15 \
  --script "<scratch>/gestures.json"
```
What it captures automatically:
- `session.mov`: Continuous 60 fps screen/window recording (`screencapture -v -R x,y,w,h` or full-display region cropped cleanly to the target window).
- `telemetry.json`: 40 Hz timeline of every matching window (`pid`, `wid`, `x`, `y`, `w`, `h`, `alpha`), `zero_window_ticks`, max resize delta `(dx, dy, dw, dh)`, and **all-layer modal sentinel** (`SecurityAgent`, `CoreServicesUIAgent`, `UserNotificationCenter`, crash reporter windows on layers `0..2000`).
- `keyframes/`: Clean PNG snapshots at `start`, `mid`, `after_drag`, `after_transition`, and `end`.
- Real HID gestures via compiled Swift `CGEvent` (`mouseMoved`, `leftMouseDown`, 60 Hz interpolated `leftMouseDragged`, `leftMouseUp`, `keyDown`/`keyUp`) — **never** bypassing AppKit/UI hover ToolTips or slider popups!

### Post-Capture Temporal Audit
```bash
PYTHONDONTWRITEBYTECODE=1 python3 "<skill_dir>/scripts/temporal-video-audit.py" \
  "<scratch>/macos-qa-run/session.mov" \
  --out-dir "<scratch>/macos-qa-run/audit" \
  --fps 60 \
  --expect-motion
```

---

## 2. Web Apps, SPAs & PWAs (React, Next.js, Vue, Svelte, Canvas/WebGL)

### Capture Setup (Playwright Video + Trace + Real Pointer + Runtime Sentinel)
Always enable **continuous video** (`recordVideo` at full viewport size, e.g., `1440×900` desktop AND `390×844` mobile) AND **Playwright Trace** (`screenshots: true, snapshots: true`) plus hard console/error/CLS listeners:
```ts
const context = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  recordVideo: { dir: `${outDir}/video`, size: { width: 1440, height: 900 } },
});
await context.tracing.start({ screenshots: true, snapshots: true, sources: false });

const errors: string[] = [];
page.on('console', msg => { if (msg.type() === 'error') errors.push(`console.error: ${msg.text()}`); });
page.on('pageerror', err => errors.push(`pageerror: ${err.message}`));
page.on('response', res => { if (res.status() >= 400) errors.push(`HTTP ${res.status()}: ${res.url()}`); });

// Inject CLS (Cumulative Layout Shift) observer BEFORE navigation
await page.addInitScript(() => {
  (window as any).__clsTotal = 0;
  new PerformanceObserver(list => {
    for (const e of list.getEntries() as any[]) {
      if (!e.hadRecentInput) (window as any).__clsTotal += e.value;
    }
  }).observe({ type: 'layout-shift', buffered: true });
});
```

### Real Human Pointer Gestures (Not `.fill()` / `.click({ force: true })` Shortcuts!)
```ts
// 1. Slow hover sweep across header/toolbar controls (triggers hover tooltips & dropdowns)
for (const btn of await page.locator('header button, [role="toolbar"] button').all()) {
  const box = await btn.boundingBox();
  if (box) { await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 8 }); await page.waitForTimeout(180); }
}
// 2. Real mouse-down continuous drag on sliders/scrubbers/canvas
const slider = await page.locator('input[type="range"], [role="slider"]').first().boundingBox();
if (slider) {
  const y = slider.y + slider.height / 2;
  await page.mouse.move(slider.x + slider.width * 0.15, y);
  await page.mouse.down();
  await page.mouse.move(slider.x + slider.width * 0.85, y, { steps: 45 });
  await page.mouse.move(slider.x + slider.width * 0.30, y, { steps: 30 });
  await page.mouse.up();
}
```

### Post-Capture Temporal Audit on Playwright Video
```bash
PYTHONDONTWRITEBYTECODE=1 python3 "<skill_dir>/scripts/temporal-video-audit.py" \
  "<outDir>/video/<recorded>.webm" \
  --out-dir "<outDir>/audit" \
  --fps 30
```
Assert `errors.length === 0`, `clsTotal < 0.05`, and `temporal-video-audit.py` exits `0`.

---

## 3. Windows Native / Desktop Apps (WinUI 3, WPF, WinForms, Electron, Tauri, D3D11/D3D12)

### Pre-Flight Ship-Artifact Verification
- Verify Authenticode signature (`Get-AuthenticodeSignature`) on installer and every bundled `.exe`/`.dll`.
- Check SmartScreen / UAC / Credential Locker prompts cleanly on a non-elevated standard user session.

### Live 60 fps DXGI Video + 40 Hz Win32 Window/Modal Sentinel + Real `SendInput` Gestures
Use the bundled zero-dependency Windows recorder [../scripts/windows-session-recorder.py](../scripts/windows-session-recorder.py) (uses the exact same `gestures.json` format as macOS):
```powershell
$env:PYTHONDONTWRITEBYTECODE = "1"
python "$env:USERPROFILE\.gemini\config\skills\real-world-qa\scripts\windows-session-recorder.py" `
  --app "C:\Path\To\MyApp.exe" `
  --open-file "C:\Path\To\real-test-media.mp4" `
  --out-dir "$env:TEMP\windows-qa-run" `
  --duration 15 `
  --fps 60 `
  --hz 40 `
  --script "$env:TEMP\gestures.json" `
  --quit-after
```
- Captures hardware D3D11/D3D12/DXGI flip-model swapchains accurately via FFmpeg Desktop Duplication (`ddagrab`, unlike legacy `gdigrab` which misses hardware overlays), with automatic NVENC/libx264 encoding.
- Monitors `EnumWindows` + `DwmGetWindowAttribute` + `EnumDisplaySettingsW` at 40 Hz (`zero_window_ticks`, `display_modeset_count`, `max_frame_delta`, and unexpected `CredentialUIBroker.exe` / `Consent.exe` / `SmartScreen.exe` / `WerFault.exe` modal dialogs).
- Replays real Win32 `SendInput` hover sweeps, stationary `hover_dwell` (`>= 1000 ms` to force WinUI 3 / WPF ToolTips open), continuous mouse-down drags with automated pixel-delta hit-verification (`drag_miss_count == 0`), clicks, and keystrokes.
- Then run `python "$env:USERPROFILE\.gemini\config\skills\real-world-qa\scripts\temporal-video-audit.py" "$env:TEMP\windows-qa-run\session.mp4" --out-dir "$env:TEMP\windows-qa-run\audit" --fps 60` on the recording!

---

## 4. Mobile Apps (iOS Simulator / Physical iOS / Android Emulator / Device)

- **iOS Simulator:** `xcrun simctl io booted recordVideo --codec=h264 session.mp4` while running XCUITest real touch/drag/swipe gestures (`press(forDuration:thenDragTo:)`).
- **Android (`adb`):** `adb shell screenrecord --bit-rate 8000000 /sdcard/session.mp4` + `adb pull` while running real touch sweeps (`adb shell input swipe` / UIAutomator / Maestro).
- Run `temporal-video-audit.py` on the pulled recording to catch frame drops, black-flash route transitions, keyboard-resize flickers, and scroll jank.
