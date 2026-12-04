#!/usr/bin/env python3
"""
macos-session-recorder.py — Real-world macOS QA session recorder.

Co-records:
  1. Continuous screen/window video via macOS native `screencapture -v`
  2. 40 Hz native Swift CGWindowList + all-layer OS modal sentinel
     (detects zero-window disappear ticks, surprise window jumps, and
      SecurityAgent / Keychain / CrashReporter prompts across layers 0..2000)
  3. Real macOS HID pointer & keyboard gestures via CGEvent
     (hover sweeps, continuous mouse-down drags, clicks, keystrokes)

Zero pip dependencies (Python 3 stdlib + Xcode/CLT `swiftc`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

SWIFT_HELPER_SOURCE = r'''
import Foundation
import CoreGraphics
import ApplicationServices

struct WinInfo: Codable {
    let pid: Int32
    let wid: Int
    let owner: String
    let title: String
    let layer: Int
    let x: Double
    let y: Double
    let w: Double
    let h: Double
    let alpha: Double
}

struct ModalInfo: Codable {
    let pid: Int32
    let wid: Int
    let owner: String
    let title: String
    let layer: Int
    let x: Double
    let y: Double
    let w: Double
    let h: Double
}

struct Sample: Codable {
    let t: Double
    let windows: [WinInfo]
    let unexpected_modals: [ModalInfo]
}

struct FrameDelta: Codable {
    let dx: Double
    let dy: Double
    let dw: Double
    let dh: Double
}

struct DisplayModesetEvent: Codable {
    let t: Double
    let from_hz: Double
    let to_hz: Double
    let width: Int
    let height: Int
    let pixel_width: Int
    let pixel_height: Int
}

struct TelemetryReport: Codable {
    let owner_query: String
    let duration_sec: Double
    let hz: Double
    let total_ticks: Int
    let first_seen_tick: Int
    let zero_window_ticks: Int
    let unexpected_modal_ticks: Int
    let display_modeset_count: Int
    let initial_display_refresh_hz: Double
    let final_display_refresh_hz: Double
    let display_modeset_events: [DisplayModesetEvent]
    let max_frame_delta: FrameDelta
    let observed_pids: [Int32]
    let unexpected_modals_summary: [String]
    let initial_bounds: [Double]?
    let final_bounds: [Double]?
    let samples: [Sample]
}

let suspiciousModalOwners: Set<String> = [
    "SecurityAgent",
    "CoreServicesUIAgent",
    "ProblemReporter",
    "ReportCrash",
    "Keychain Access",
]

func queryWindows(ownerQuery: String) -> ([WinInfo], [ModalInfo]) {
    let q = ownerQuery.lowercased()
    guard let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else {
        return ([], [])
    }
    var matched: [WinInfo] = []
    var modals: [ModalInfo] = []

    for item in list {
        let owner = (item[kCGWindowOwnerName as String] as? String) ?? ""
        let title = (item[kCGWindowName as String] as? String) ?? ""
        let layer = (item[kCGWindowLayer as String] as? Int) ?? 0
        let pid = Int32((item[kCGWindowOwnerPID as String] as? Int) ?? 0)
        let wid = (item[kCGWindowNumber as String] as? Int) ?? 0
        let alpha = (item[kCGWindowAlpha as String] as? Double) ?? 1.0
        guard let bdict = item[kCGWindowBounds as String] as? [String: Any] else { continue }
        let x = (bdict["X"] as? Double) ?? 0
        let y = (bdict["Y"] as? Double) ?? 0
        let w = (bdict["Width"] as? Double) ?? 0
        let h = (bdict["Height"] as? Double) ?? 0
        if alpha <= 0.01 || w < 20 || h < 20 { continue }

        if suspiciousModalOwners.contains(owner) {
            // Ignore tiny status items; real modal dialogs are >= 180x80
            if w >= 180 && h >= 80 {
                modals.append(ModalInfo(pid: pid, wid: wid, owner: owner, title: title, layer: layer, x: x, y: y, w: w, h: h))
            }
        }
        if !q.isEmpty && owner.lowercased().contains(q) && layer == 0 && w >= 120 && h >= 80 {
            matched.append(WinInfo(pid: pid, wid: wid, owner: owner, title: title, layer: layer, x: x, y: y, w: w, h: h, alpha: alpha))
        }
    }
    // Sort matched by area descending so index 0 is the primary app window
    matched.sort { ($0.w * $0.h) > ($1.w * $1.h) }
    return (matched, modals)
}

func primaryBounds(ownerQuery: String) -> WinInfo? {
    let (wins, _) = queryWindows(ownerQuery: ownerQuery)
    return wins.first
}

func postMouse(_ type: CGEventType, x: Double, y: Double, button: CGMouseButton = .left) {
    let pt = CGPoint(x: x, y: y)
    if let ev = CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: pt, mouseButton: button) {
        ev.post(tap: .cghidEventTap)
    }
}

func modifierFlags(_ names: [String]) -> CGEventFlags {
    var flags: CGEventFlags = []
    for n in names {
        switch n.lowercased() {
        case "cmd", "command": flags.insert(.maskCommand)
        case "shift": flags.insert(.maskShift)
        case "alt", "option": flags.insert(.maskAlternate)
        case "ctrl", "control": flags.insert(.maskControl)
        default: break
        }
    }
    return flags
}

func postKey(keycode: CGKeyCode, modifiers: [String]) {
    let flags = modifierFlags(modifiers)
    if let down = CGEvent(keyboardEventSource: nil, virtualKey: keycode, keyDown: true) {
        down.flags = flags
        down.post(tap: .cghidEventTap)
    }
    usleep(35_000)
    if let up = CGEvent(keyboardEventSource: nil, virtualKey: keycode, keyDown: false) {
        up.flags = flags
        up.post(tap: .cghidEventTap)
    }
}

func runSnapshot(owner: String) {
    let (wins, modals) = queryWindows(ownerQuery: owner)
    struct SnapOut: Codable {
        let windows: [WinInfo]
        let unexpected_modals: [ModalInfo]
    }
    let out = SnapOut(windows: wins, unexpected_modals: modals)
    let enc = JSONEncoder()
    enc.outputFormatting = [.prettyPrinted, .sortedKeys]
    if let data = try? enc.encode(out), let s = String(data: data, encoding: .utf8) {
        print(s)
    }
}

func runMonitor(owner: String, duration: Double, hz: Double, outPath: String) {
    let intervalUs = UInt32(max(5_000, Int(1_000_000.0 / max(1.0, hz))))
    let start = Date()
    var samples: [Sample] = []
    var firstSeenTick = -1
    var zeroTicks = 0
    var modalTicks = 0
    var pids = Set<Int32>()
    var modalKeys = Set<String>()
    var prevBounds: WinInfo? = nil
    var initialBounds: [Double]? = nil
    var finalBounds: [Double]? = nil
    var maxDx = 0.0, maxDy = 0.0, maxDw = 0.0, maxDh = 0.0

    // 40 Hz Hardware Display Modeset Sentinel: catches unrequested CGDisplaySetDisplayMode
    // refresh-rate/mode switches that blank the physical display below screencapture!
    let mainDisplay = CGMainDisplayID()
    func queryDisplayMode() -> (hz: Double, w: Int, h: Int, pw: Int, ph: Int) {
        guard let mode = CGDisplayCopyDisplayMode(mainDisplay) else {
            return (0.0, 0, 0, 0, 0)
        }
        return (mode.refreshRate, mode.width, mode.height, mode.pixelWidth, mode.pixelHeight)
    }
    let initMode = queryDisplayMode()
    var prevMode = initMode
    var modesetEvents: [DisplayModesetEvent] = []

    var tick = 0
    while true {
        let elapsed = Date().timeIntervalSince(start)
        if elapsed >= duration && tick > 0 { break }
        let curMode = queryDisplayMode()
        if curMode.w > 0 && prevMode.w > 0 &&
           (abs(curMode.hz - prevMode.hz) > 0.1 || curMode.w != prevMode.w || curMode.h != prevMode.h ||
            curMode.pw != prevMode.pw || curMode.ph != prevMode.ph) {
            modesetEvents.append(DisplayModesetEvent(
                t: (elapsed * 1000.0).rounded() / 1000.0,
                from_hz: (prevMode.hz * 100.0).rounded() / 100.0,
                to_hz: (curMode.hz * 100.0).rounded() / 100.0,
                width: curMode.w,
                height: curMode.h,
                pixel_width: curMode.pw,
                pixel_height: curMode.ph
            ))
            prevMode = curMode
        }
        let (wins, modals) = queryWindows(ownerQuery: owner)
        if !wins.isEmpty {
            if firstSeenTick < 0 { firstSeenTick = tick }
            for w in wins { pids.insert(w.pid) }
            let primary = wins[0]
            if initialBounds == nil { initialBounds = [primary.x, primary.y, primary.w, primary.h] }
            finalBounds = [primary.x, primary.y, primary.w, primary.h]
            if let prev = prevBounds {
                maxDx = max(maxDx, abs(primary.x - prev.x))
                maxDy = max(maxDy, abs(primary.y - prev.y))
                maxDw = max(maxDw, abs(primary.w - prev.w))
                maxDh = max(maxDh, abs(primary.h - prev.h))
            }
            prevBounds = primary
        } else if firstSeenTick >= 0 {
            zeroTicks += 1
        }
        if !modals.isEmpty {
            modalTicks += 1
            for m in modals {
                modalKeys.insert("\(m.owner):\(m.title)@L\(m.layer)")
            }
        }
        samples.append(Sample(t: (elapsed * 1000.0).rounded() / 1000.0, windows: wins, unexpected_modals: modals))
        tick += 1
        usleep(intervalUs)
    }

    let report = TelemetryReport(
        owner_query: owner,
        duration_sec: duration,
        hz: hz,
        total_ticks: tick,
        first_seen_tick: firstSeenTick,
        zero_window_ticks: zeroTicks,
        unexpected_modal_ticks: modalTicks,
        display_modeset_count: modesetEvents.count,
        initial_display_refresh_hz: (initMode.hz * 100.0).rounded() / 100.0,
        final_display_refresh_hz: (prevMode.hz * 100.0).rounded() / 100.0,
        display_modeset_events: modesetEvents,
        max_frame_delta: FrameDelta(dx: maxDx, dy: maxDy, dw: maxDw, dh: maxDh),
        observed_pids: Array(pids).sorted(),
        unexpected_modals_summary: Array(modalKeys).sorted(),
        initial_bounds: initialBounds,
        final_bounds: finalBounds,
        samples: samples
    )
    let enc = JSONEncoder()
    enc.outputFormatting = [.prettyPrinted]
    do {
        let data = try enc.encode(report)
        try data.write(to: URL(fileURLWithPath: outPath))
    } catch {
        fputs("ERROR writing telemetry: \(error)\n", stderr)
        exit(1)
    }
}

struct GestureEventLog: Codable {
    let index: Int
    let type: String
    let label: String
    let t_start: Double
    let t_end: Double
    let expect_visual_change: Bool
}

func runHid(owner: String, scriptPath: String, logOutPath: String) {
    guard let data = try? Data(contentsOf: URL(fileURLWithPath: scriptPath)),
          let steps = try? JSONSerialization.jsonObject(with: data) as? [[String: Any]] else {
        fputs("ERROR reading gesture script: \(scriptPath)\n", stderr)
        exit(1)
    }
    let t0 = Date()
    var logs: [GestureEventLog] = []
    for (idx, step) in steps.enumerated() {
        let kind = (step["type"] as? String) ?? ""
        let label = (step["label"] as? String) ?? kind
        let expectChange = (step["expect_visual_change"] as? Bool) ?? (kind == "drag")
        let tStart = Date().timeIntervalSince(t0)
        switch kind {
        case "wait":
            let ms = (step["ms"] as? Double) ?? 500
            usleep(UInt32(max(0, ms * 1000.0)))
        case "hover_dwell":
            // Stationary pointer dwell (>= 900 ms) so OS/framework hover ToolTip popups ALWAYS fire!
            guard let b = primaryBounds(ownerQuery: owner),
                  let pos = step["pos"] as? [Double], pos.count == 2 else { continue }
            let px = b.x + b.w * pos[0]
            let py = b.y + b.h * pos[1]
            let durMs = max(900.0, (step["duration_ms"] as? Double) ?? 1100.0)
            postMouse(.mouseMoved, x: px, y: py)
            usleep(UInt32(durMs * 1000.0))
        case "hover_sweep":
            guard let b = primaryBounds(ownerQuery: owner),
                  let fromArr = step["from"] as? [Double], fromArr.count == 2,
                  let toArr = step["to"] as? [Double], toArr.count == 2 else { continue }
            let stepsN = max(2, (step["steps"] as? Int) ?? 20)
            let durMs = (step["duration_ms"] as? Double) ?? 900
            let stepUs = UInt32(max(4_000, (durMs * 1000.0) / Double(stepsN)))
            for i in 0...stepsN {
                let u = Double(i) / Double(stepsN)
                let rx = fromArr[0] + (toArr[0] - fromArr[0]) * u
                let ry = fromArr[1] + (toArr[1] - fromArr[1]) * u
                postMouse(.mouseMoved, x: b.x + b.w * rx, y: b.y + b.h * ry)
                usleep(stepUs)
            }
        case "click":
            guard let b = primaryBounds(ownerQuery: owner),
                  let pos = step["pos"] as? [Double], pos.count == 2 else { continue }
            let px = b.x + b.w * pos[0]
            let py = b.y + b.h * pos[1]
            postMouse(.mouseMoved, x: px, y: py)
            usleep(60_000)
            postMouse(.leftMouseDown, x: px, y: py)
            usleep(50_000)
            postMouse(.leftMouseUp, x: px, y: py)
            let afterMs = (step["wait_after_ms"] as? Double) ?? 300
            usleep(UInt32(max(0, afterMs * 1000.0)))
        case "drag":
            guard let b = primaryBounds(ownerQuery: owner),
                  let fromArr = step["from"] as? [Double], fromArr.count == 2,
                  let toArr = step["to"] as? [Double], toArr.count == 2 else { continue }
            let stepsN = max(4, (step["steps"] as? Int) ?? 36)
            let durMs = (step["duration_ms"] as? Double) ?? 1000
            let holdMs = (step["hold_ms"] as? Double) ?? 120
            let stepUs = UInt32(max(8_000, (durMs * 1000.0) / Double(stepsN)))
            let x0 = b.x + b.w * fromArr[0]
            let y0 = b.y + b.h * fromArr[1]
            postMouse(.mouseMoved, x: x0, y: y0)
            usleep(80_000)
            postMouse(.leftMouseDown, x: x0, y: y0)
            usleep(UInt32(max(20_000, holdMs * 1000.0)))
            for i in 1...stepsN {
                let u = Double(i) / Double(stepsN)
                let px = b.x + b.w * (fromArr[0] + (toArr[0] - fromArr[0]) * u)
                let py = b.y + b.h * (fromArr[1] + (toArr[1] - fromArr[1]) * u)
                postMouse(.leftMouseDragged, x: px, y: py)
                usleep(stepUs)
            }
            let x1 = b.x + b.w * toArr[0]
            let y1 = b.y + b.h * toArr[1]
            usleep(60_000)
            postMouse(.leftMouseUp, x: x1, y: y1)
            let afterMs = (step["wait_after_ms"] as? Double) ?? 350
            usleep(UInt32(max(0, afterMs * 1000.0)))
        case "key":
            let code = CGKeyCode((step["keycode"] as? Int) ?? 49)
            let mods = (step["modifiers"] as? [String]) ?? []
            postKey(keycode: code, modifiers: mods)
            let afterMs = (step["wait_after_ms"] as? Double) ?? 350
            usleep(UInt32(max(0, afterMs * 1000.0)))
        default:
            break
        }
        let tEnd = Date().timeIntervalSince(t0)
        if kind != "wait" {
            logs.append(GestureEventLog(
                index: idx,
                type: kind,
                label: label,
                t_start: (tStart * 1000.0).rounded() / 1000.0,
                t_end: (tEnd * 1000.0).rounded() / 1000.0,
                expect_visual_change: expectChange
            ))
        }
    }
    if !logOutPath.isEmpty {
        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted]
        if let encoded = try? enc.encode(logs) {
            try? encoded.write(to: URL(fileURLWithPath: logOutPath))
        }
    }
}

let args = CommandLine.arguments
if args.count < 2 {
    fputs("Usage: helper <snapshot|monitor|hid> ...\n", stderr)
    exit(1)
}
let cmd = args[1]
func argVal(_ flag: String, defaultVal: String = "") -> String {
    if let i = args.firstIndex(of: flag), i + 1 < args.count { return args[i + 1] }
    return defaultVal
}
switch cmd {
case "snapshot":
    runSnapshot(owner: argVal("--owner"))
case "monitor":
    let owner = argVal("--owner")
    let dur = Double(argVal("--duration", defaultVal: "10")) ?? 10.0
    let hz = Double(argVal("--hz", defaultVal: "40")) ?? 40.0
    let out = argVal("--out")
    runMonitor(owner: owner, duration: dur, hz: hz, outPath: out)
case "hid":
    runHid(owner: argVal("--owner"), scriptPath: argVal("--script"), logOutPath: argVal("--log-out"))
default:
    fputs("Unknown subcommand: \(cmd)\n", stderr)
    exit(1)
}
'''


def ensure_swift_helper() -> str:
    """Compile and cache the lightweight native macOS CGWindowList + CGEvent helper."""
    h = hashlib.sha256(SWIFT_HELPER_SOURCE.encode("utf-8")).hexdigest()[:12]
    cache_dir = os.path.join(os.path.expanduser("~"), ".cache", "real-world-qa")
    os.makedirs(cache_dir, exist_ok=True)
    bin_path = os.path.join(cache_dir, f"macos_hid_sentinel_{h}")
    if os.path.isfile(bin_path) and os.access(bin_path, os.X_OK):
        return bin_path

    src_path = os.path.join(cache_dir, f"macos_hid_sentinel_{h}.swift")
    Path(src_path).write_text(SWIFT_HELPER_SOURCE, encoding="utf-8")
    tmp_bin = f"{bin_path}.tmp.{os.getpid()}"
    res = subprocess.run(
        ["swiftc", "-O", src_path, "-o", tmp_bin],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Failed to compile Swift helper:\n{res.stderr}")
    os.replace(tmp_bin, bin_path)
    return bin_path


def get_snapshot(helper: str, owner: str) -> Dict[str, Any]:
    res = subprocess.run([helper, "snapshot", "--owner", owner], capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def infer_owner_from_app(app_path: str) -> str:
    base = os.path.basename(app_path.rstrip("/"))
    if base.endswith(".app"):
        base = base[:-4]
    return base


def run_self_test() -> int:
    print("[self-test] Compiling/verifying native Swift CGWindowList + CGEvent helper...")
    helper = ensure_swift_helper()
    print(f"  Helper binary: {helper}")
    snap = get_snapshot(helper, "Finder")
    if "windows" not in snap or "unexpected_modals" not in snap:
        print("ERROR: Unexpected snapshot schema", file=sys.stderr)
        return 1
    print(
        f"  Snapshot OK: matched_windows={len(snap['windows'])}, "
        f"unexpected_modals={len(snap['unexpected_modals'])}"
    )
    sc = subprocess.run(["which", "screencapture"], capture_output=True, text=True)
    if sc.returncode != 0:
        print("ERROR: macOS screencapture utility not found", file=sys.stderr)
        return 1
    print(f"  screencapture OK: {sc.stdout.strip()}")
    print("[self-test] macos-session-recorder PASSED.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Record continuous macOS video + 40 Hz CGWindowList/SecurityAgent telemetry + real HID gestures."
    )
    parser.add_argument("--app", help="Path to .app bundle (e.g. /Applications/MyApp.app)")
    parser.add_argument("--owner", help="Window owner name substring to monitor (default: inferred from --app)")
    parser.add_argument("--open-file", help="Real media/document file to pass to `open -a <app> <file>`")
    parser.add_argument("--out-dir", help="Output directory for session.mov and telemetry.json")
    parser.add_argument("--duration", type=float, default=12.0, help="Recording duration in seconds (default: 12)")
    parser.add_argument("--hz", type=float, default=40.0, help="Window/modal sentinel polling rate (default: 40)")
    parser.add_argument("--launch-timeout", type=float, default=12.0, help="Seconds to wait for window to appear")
    parser.add_argument("--settle-sec", type=float, default=1.0, help="Seconds to wait after window appears before recording")
    parser.add_argument("--script", help="Path to JSON array of real HID gestures to replay during recording")
    parser.add_argument("--capture-mode", choices=["window", "fullscreen"], default="window",
                        help="Capture tight window region (+margin) or full display (default: window)")
    parser.add_argument("--margin", type=int, default=12, help="Pixel margin around window in window capture mode")
    parser.add_argument("--no-launch", action="store_true", help="Attach to already-running app instead of launching")
    parser.add_argument("--quit-after", action="store_true", help="Cleanly quit the app after recording finishes")
    parser.add_argument("--self-test", action="store_true", help="Compile helper and verify CGWindowList + screencapture")
    args = parser.parse_args()

    if args.self_test:
        return run_self_test()

    if not args.app and not args.owner:
        parser.error("Provide --app or --owner")
    if not args.out_dir:
        parser.error("--out-dir is required")

    owner = args.owner or infer_owner_from_app(args.app)
    os.makedirs(args.out_dir, exist_ok=True)
    helper = ensure_swift_helper()

    # 1. Launch app via real OS LaunchServices entrypoint (zero bypass env vars!)
    if not args.no_launch:
        if not args.app or not os.path.exists(args.app):
            print(f"ERROR: App bundle not found: {args.app}", file=sys.stderr)
            return 1
        launch_cmd = ["open", "-a", args.app]
        if args.open_file:
            if not os.path.exists(args.open_file):
                print(f"ERROR: --open-file not found: {args.open_file}", file=sys.stderr)
                return 1
            launch_cmd.append(args.open_file)
        print(f"[recorder] Launching via macOS LaunchServices: {' '.join(launch_cmd)}")
        subprocess.run(launch_cmd, check=True)

    # 2. Wait for primary window to appear (while ALSO checking for immediate SecurityAgent modals!)
    deadline = time.time() + args.launch_timeout
    primary: Optional[Dict[str, Any]] = None
    launch_modals: List[Dict[str, Any]] = []
    while time.time() < deadline:
        snap = get_snapshot(helper, owner)
        if snap["unexpected_modals"]:
            launch_modals.extend(snap["unexpected_modals"])
        if snap["windows"]:
            primary = snap["windows"][0]
            break
        time.sleep(0.15)

    if primary is None:
        print(
            f"ERROR: No visible window for '{owner}' appeared within {args.launch_timeout:.1f}s "
            f"(launch_modals={len(launch_modals)})",
            file=sys.stderr,
        )
        return 1

    # Bring app cleanly to front
    subprocess.run(
        ["osascript", "-e", f'tell application "{owner}" to activate'],
        capture_output=True,
    )
    if args.settle_sec > 0:
        time.sleep(args.settle_sec)

    # Refresh bounds after settle
    snap = get_snapshot(helper, owner)
    if snap["windows"]:
        primary = snap["windows"][0]

    video_path = os.path.join(args.out_dir, "session.mov")
    telemetry_path = os.path.join(args.out_dir, "telemetry.json")

    # 3. Build screencapture -v command
    sc_cmd = ["screencapture", "-v", "-x", "-C", "-V", f"{args.duration:.2f}"]
    capture_rect: Optional[List[int]] = None
    if args.capture_mode == "window":
        rx = max(0, int(round(primary["x"])) - args.margin)
        ry = max(0, int(round(primary["y"])) - args.margin)
        rw = int(round(primary["w"])) + 2 * args.margin
        rh = int(round(primary["h"])) + 2 * args.margin
        # Ensure even dimensions for H.264/HEVC video encoding
        rw = rw + (rw % 2)
        rh = rh + (rh % 2)
        capture_rect = [rx, ry, rw, rh]
        sc_cmd.extend(["-R", f"{rx},{ry},{rw},{rh}"])
    sc_cmd.append(video_path)

    # 4. Launch 40 Hz monitor + screencapture concurrently
    mon_cmd = [
        helper, "monitor",
        "--owner", owner,
        "--duration", f"{args.duration + 0.35:.2f}",
        "--hz", f"{args.hz:.1f}",
        "--out", telemetry_path,
    ]
    print(f"[recorder] Capturing {args.duration:.1f}s video ({args.capture_mode}) + {args.hz:.0f} Hz sentinel...")
    mon_proc = subprocess.Popen(mon_cmd)
    sc_proc = subprocess.Popen(sc_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    # Give screencapture ~0.25s to start streaming before HID actions begin
    hid_executed: List[str] = []
    gesture_log_path = os.path.join(args.out_dir, "gesture_events.json")
    hid_offset_sec = 0.30
    if args.script:
        if not os.path.isfile(args.script):
            print(f"ERROR: Gesture script not found: {args.script}", file=sys.stderr)
            sc_proc.terminate()
            mon_proc.terminate()
            return 1
        time.sleep(hid_offset_sec)
        steps_data = json.loads(Path(args.script).read_text(encoding="utf-8"))
        hid_executed = [s.get("label") or s.get("type", "step") for s in steps_data if s.get("type") != "wait"]
        print(f"[recorder] Running real HID gestures ({len(steps_data)} steps)...")
        hid_proc = subprocess.run(
            [helper, "hid", "--owner", owner, "--script", args.script, "--log-out", gesture_log_path],
            capture_output=True,
            text=True,
        )
        if hid_proc.returncode != 0:
            print(f"WARNING: HID driver stderr: {hid_proc.stderr.strip()}", file=sys.stderr)

    sc_out, sc_err = sc_proc.communicate()
    mon_proc.wait()

    if args.quit_after:
        try:
            subprocess.run(
                ["osascript", "-e", f'tell application "{owner}" to quit'],
                capture_output=True,
                timeout=3.0,
            )
        except subprocess.TimeoutExpired:
            pass
        # Clean SIGTERM fallback for any remaining observed PIDs (e.g. non-AppleScriptable helper binaries)
        if os.path.isfile(telemetry_path):
            try:
                _t = json.loads(Path(telemetry_path).read_text(encoding="utf-8"))
                for pid in _t.get("observed_pids", []):
                    try:
                        os.kill(int(pid), 15)
                    except OSError:
                        pass
            except Exception:
                pass

    if sc_proc.returncode != 0 or not os.path.isfile(video_path):
        print(
            f"ERROR: screencapture failed (rc={sc_proc.returncode}): {sc_err.decode('utf-8', errors='replace').strip()}",
            file=sys.stderr,
        )
        return 1

    # Verify every drag gesture actually hit and visually moved the UI/viewport (catches 5-pixel coordinate misses!)
    gesture_events: List[Dict[str, Any]] = []
    drag_verifications: List[Dict[str, Any]] = []
    drag_miss_count = 0
    if os.path.isfile(gesture_log_path):
        try:
            gesture_events = json.loads(Path(gesture_log_path).read_text(encoding="utf-8"))
        except Exception:
            gesture_events = []

    def find_ffmpeg_bin() -> Optional[str]:
        import shutil
        for candidate in [
            shutil.which("ffmpeg"),
            "/opt/homebrew/bin/ffmpeg",
            "/usr/local/bin/ffmpeg",
            "/Applications/Framecraft.app/Contents/Resources/tools/ffmpeg/bin/ffmpeg",
        ]:
            if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
        return None

    ffmpeg_bin = find_ffmpeg_bin()
    if ffmpeg_bin and gesture_events:
        w_s, h_s = 96, 54
        frame_bytes = w_s * h_s
        for ev in gesture_events:
            if ev.get("type") != "drag" or not ev.get("expect_visual_change", True):
                continue
            t0 = max(0.0, float(ev.get("t_start", 0.0)) + hid_offset_sec)
            t1 = min(args.duration, float(ev.get("t_end", t0 + 0.5)) + hid_offset_sec)
            dur = max(0.25, t1 - t0)
            try:
                res = subprocess.run(
                    [
                        ffmpeg_bin, "-v", "error", "-nostdin",
                        "-ss", f"{t0:.3f}", "-t", f"{dur:.3f}", "-i", video_path,
                        "-vf", f"fps=6,scale={w_s}:{h_s}:flags=area,format=gray",
                        "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1",
                    ],
                    capture_output=True,
                    timeout=10,
                )
                raw = res.stdout
                n_f = len(raw) // frame_bytes
                if n_f >= 2:
                    f_first = raw[:frame_bytes]
                    max_mad = 0.0
                    for fi in range(1, n_f):
                        f_cur = raw[fi * frame_bytes : (fi + 1) * frame_bytes]
                        mad = sum(abs(a - b) for a, b in zip(f_first, f_cur)) / float(frame_bytes)
                        if mad > max_mad:
                            max_mad = mad
                    hit = max_mad >= 0.35
                    if not hit:
                        drag_miss_count += 1
                        print(
                            f"[recorder] WARNING: drag gesture #{ev.get('index')} ({ev.get('label')}) "
                            f"produced near-zero visual change (max_mad={max_mad:.3f} < 0.35) — "
                            f"coordinates likely missed the slider/control!",
                            file=sys.stderr,
                        )
                    drag_verifications.append({
                        "index": ev.get("index"),
                        "label": ev.get("label"),
                        "t_start": round(t0, 3),
                        "t_end": round(t1, 3),
                        "max_mad": round(max_mad, 3),
                        "hit_verified": hit,
                    })
            except Exception:
                pass

    # Enrich telemetry.json with capture metadata
    telem = json.loads(Path(telemetry_path).read_text(encoding="utf-8"))
    telem["capture_mode"] = args.capture_mode
    telem["capture_rect"] = capture_rect
    telem["video_path"] = os.path.abspath(video_path)
    telem["app_path"] = os.path.abspath(args.app) if args.app else None
    telem["open_file"] = os.path.abspath(args.open_file) if args.open_file else None
    telem["hid_gestures_executed"] = hid_executed
    telem["gesture_events"] = gesture_events
    telem["drag_verifications"] = drag_verifications
    telem["drag_miss_count"] = drag_miss_count
    telem["launch_unexpected_modals"] = len(launch_modals)
    telem["unexpected_modal_ticks"] = int(telem.get("unexpected_modal_ticks", 0)) + len(launch_modals)
    Path(telemetry_path).write_text(json.dumps(telem, indent=2) + "\n", encoding="utf-8")

    print(
        f"[recorder] DONE | video={video_path} | ticks={telem['total_ticks']} | "
        f"zero_window_ticks={telem['zero_window_ticks']} | "
        f"unexpected_modal_ticks={telem['unexpected_modal_ticks']} | "
        f"display_modesets={telem.get('display_modeset_count', 0)} | "
        f"drag_misses={drag_miss_count} | "
        f"max_delta={telem['max_frame_delta']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
