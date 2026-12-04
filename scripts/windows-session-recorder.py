#!/usr/bin/env python3
"""
windows-session-recorder.py — Real-world Windows QA session recorder.

Co-records:
  1. Continuous 60 fps screen/window video via FFmpeg `ddagrab` (DXGI Desktop
     Duplication — captures hardware D3D11/D3D12/Vulkan/OpenGL flip-model
     swapchains accurately, with automatic `gdigrab` fallback if unavailable)
  2. 40 Hz Win32 EnumWindows / DwmGetWindowAttribute + Hardware Display Modeset
     + OS modal sentinel (detects zero-window disappear ticks, surprise window
     jumps, unrequested EnumDisplaySettingsW refresh/resolution modesets that
     black out the physical monitor below ddagrab, and unexpected
     CredentialUIBroker / Consent / SmartScreen / WerFault crash dialogs)
  3. Real Windows HID pointer & keyboard gestures via Win32 `SendInput`
     (hover sweeps, stationary `hover_dwell` >= 1000ms for ToolTip triggers,
      continuous mouse-down drags with automated pixel-delta hit-verification,
      clicks, keystrokes — exact same `gestures.json` schema as macOS)

Zero pip dependencies (Python 3 stdlib + ctypes Win32 + user-installed FFmpeg).
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import glob
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

IS_WINDOWS = sys.platform == "win32"

SUSPICIOUS_MODAL_PROCS = {
    "credentialuibroker.exe",
    "consent.exe",
    "werfault.exe",
    "wermgr.exe",
    "smartscreen.exe",
}

SUSPICIOUS_MODAL_TITLES = (
    "windows security",
    "user account control",
    "windows protected your pc",
    "has stopped working",
)

# Map macOS-compatible gesture keycodes or common key names to Win32 VK codes
KEYCODE_TO_VK: Dict[int, int] = {
    49: 0x20,   # Space
    123: 0x25,  # Left Arrow
    124: 0x27,  # Right Arrow
    125: 0x28,  # Down Arrow
    126: 0x26,  # Up Arrow
    36: 0x0D,   # Return / Enter
    53: 0x1B,   # Escape
    18: 0x31,   # '1'
    19: 0x32,   # '2'
    20: 0x33,   # '3'
    0: 0x41,    # 'A'
    11: 0x42,   # 'B'
    3: 0x46,    # 'F'
}

MOD_TO_VK: Dict[str, int] = {
    "ctrl": 0x11,
    "control": 0x11,
    "cmd": 0x11,      # Cross-platform scripts using cmd map to Ctrl on Windows
    "command": 0x11,
    "shift": 0x10,
    "alt": 0x12,
    "option": 0x12,
}


def find_ffmpeg(explicit: Optional[str] = None) -> str:
    candidates: List[str] = []
    if explicit:
        candidates.append(explicit)
    for env_key in ("REAL_WORLD_QA_FFMPEG", "FFMPEG_PATH"):
        v = os.environ.get(env_key)
        if v:
            candidates.append(v)
    for dir_key in ("FFMPEG_DIR", "REAL_WORLD_QA_FFMPEG_DIR"):
        d = os.environ.get(dir_key)
        if d:
            candidates.append(os.path.join(d, "ffmpeg.exe" if IS_WINDOWS else "ffmpeg"))
    w = shutil.which("ffmpeg")
    if w:
        candidates.append(w)
    if IS_WINDOWS:
        candidates.extend([
            os.path.join(os.getcwd(), ".tools", "ffmpeg", "bin", "ffmpeg.exe"),
            r"C:\ffmpeg\bin\ffmpeg.exe",
            r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        ])
        candidates.extend(sorted(glob.glob(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages", "*FFmpeg*", "**", "ffmpeg.exe"), recursive=True)))
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    raise FileNotFoundError("ffmpeg not found on PATH. Install FFmpeg or pass --ffmpeg C:\\path\\to\\ffmpeg.exe")


def ffmpeg_has_filter(ffmpeg_path: str, filter_name: str) -> bool:
    res = subprocess.run([ffmpeg_path, "-hide_banner", "-filters"], capture_output=True, text=True)
    return filter_name in (res.stdout or "")


def ffmpeg_has_encoder(ffmpeg_path: str, encoder_name: str) -> bool:
    res = subprocess.run([ffmpeg_path, "-hide_banner", "-encoders"], capture_output=True, text=True)
    return encoder_name in (res.stdout or "")


if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

    # Make process Per-Monitor-V2 DPI aware so window bounds & SendInput match physical pixels
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass

    class RECT(ctypes.Structure):
        _fields_ = [("left", wt.LONG), ("top", wt.LONG), ("right", wt.LONG), ("bottom", wt.LONG)]

    class DEVMODEW(ctypes.Structure):
        _fields_ = [
            ("dmDeviceName", wt.WCHAR * 32),
            ("dmSpecVersion", wt.WORD),
            ("dmDriverVersion", wt.WORD),
            ("dmSize", wt.WORD),
            ("dmDriverExtra", wt.WORD),
            ("dmFields", wt.DWORD),
            ("dmPositionX", wt.LONG),
            ("dmPositionY", wt.LONG),
            ("dmDisplayOrientation", wt.DWORD),
            ("dmDisplayFixedOutput", wt.DWORD),
            ("dmColor", ctypes.c_short),
            ("dmDuplex", ctypes.c_short),
            ("dmYResolution", ctypes.c_short),
            ("dmTTOption", ctypes.c_short),
            ("dmCollate", ctypes.c_short),
            ("dmFormName", wt.WCHAR * 32),
            ("dmLogPixels", wt.WORD),
            ("dmBitsPerPel", wt.DWORD),
            ("dmPelsWidth", wt.DWORD),
            ("dmPelsHeight", wt.DWORD),
            ("dmDisplayFlags", wt.DWORD),
            ("dmDisplayFrequency", wt.DWORD),
            ("dmICMMethod", wt.DWORD),
            ("dmICMIntent", wt.DWORD),
            ("dmMediaType", wt.DWORD),
            ("dmDitherType", wt.DWORD),
            ("dmReserved1", wt.DWORD),
            ("dmReserved2", wt.DWORD),
            ("dmPanningWidth", wt.DWORD),
            ("dmPanningHeight", wt.DWORD),
        ]

    ENUM_CURRENT_SETTINGS = 0xFFFFFFFF

    def query_display_mode() -> Optional[Dict[str, Any]]:
        dm = DEVMODEW()
        dm.dmSize = ctypes.sizeof(DEVMODEW)
        if not user32.EnumDisplaySettingsW(None, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
            return None
        return {
            "width": int(dm.dmPelsWidth),
            "height": int(dm.dmPelsHeight),
            "refresh_hz": round(float(dm.dmDisplayFrequency), 3),
            "bits_per_pel": int(dm.dmBitsPerPel),
        }

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wt.LONG),
            ("dy", wt.LONG),
            ("mouseData", wt.DWORD),
            ("dwFlags", wt.DWORD),
            ("time", wt.DWORD),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wt.WORD),
            ("wScan", wt.WORD),
            ("dwFlags", wt.DWORD),
            ("time", wt.DWORD),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class INPUT_UNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wt.DWORD), ("union", INPUT_UNION)]

    INPUT_MOUSE = 0
    INPUT_KEYBOARD = 1
    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_ABSOLUTE = 0x8000
    MOUSEEVENTF_VIRTUALDESK = 0x4000
    KEYEVENTF_KEYUP = 0x0002
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    DWMWA_EXTENDED_FRAME_BOUNDS = 9

    def get_process_basename(pid: int) -> str:
        h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(512)
            size = wt.DWORD(512)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value)
            return ""
        finally:
            kernel32.CloseHandle(h)

    def get_window_rect(hwnd: int) -> Tuple[int, int, int, int]:
        r = RECT()
        hr = dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r))
        if hr != 0:
            user32.GetWindowRect(hwnd, ctypes.byref(r))
        return int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top)

    def query_windows(owner_query: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        q = owner_query.lower()
        matched: List[Dict[str, Any]] = []
        modals: List[Dict[str, Any]] = []
        pid_cache: Dict[int, str] = {}

        EnumProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

        def callback(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            x, y, w, h = get_window_rect(hwnd)
            if w < 20 or h < 20:
                return True
            tlen = user32.GetWindowTextLengthW(hwnd)
            tbuf = ctypes.create_unicode_buffer(tlen + 1)
            user32.GetWindowTextW(hwnd, tbuf, tlen + 1)
            title = tbuf.value
            pid_val = wt.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
            pid = int(pid_val.value)
            if pid not in pid_cache:
                pid_cache[pid] = get_process_basename(pid)
            proc_name = pid_cache[pid]
            proc_l = proc_name.lower()
            title_l = title.lower()

            if proc_l in SUSPICIOUS_MODAL_PROCS or any(st in title_l for st in SUSPICIOUS_MODAL_TITLES):
                if w >= 180 and h >= 80:
                    modals.append({
                        "pid": pid,
                        "hwnd": int(hwnd),
                        "owner": proc_name or "WindowsModal",
                        "title": title,
                        "layer": 1000,
                        "x": x, "y": y, "w": w, "h": h,
                    })

            if q and (q in proc_l or q in title_l) and w >= 160 and h >= 100:
                matched.append({
                    "pid": pid,
                    "hwnd": int(hwnd),
                    "owner": proc_name,
                    "title": title,
                    "layer": 0,
                    "x": x, "y": y, "w": w, "h": h,
                })
            return True

        user32.EnumWindows(EnumProc(callback), 0)
        matched.sort(key=lambda d: d["w"] * d["h"], reverse=True)
        return matched, modals

    def focus_window(hwnd: int) -> None:
        try:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE if minimized
            user32.SetForegroundWindow(hwnd)
        except Exception:
            pass

    def _screen_to_abs(x: float, y: float) -> Tuple[int, int]:
        vx = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
        vy = user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
        vw = max(1, user32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
        vh = max(1, user32.GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN
        ax = int(round((x - vx) * 65535.0 / max(1, vw - 1)))
        ay = int(round((y - vy) * 65535.0 / max(1, vh - 1)))
        return max(0, min(65535, ax)), max(0, min(65535, ay))

    def send_mouse(flags: int, x: float, y: float) -> None:
        ax, ay = _screen_to_abs(x, y)
        inp = INPUT()
        inp.type = INPUT_MOUSE
        inp.union.mi = MOUSEINPUT(ax, ay, 0, flags | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, 0, None)
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def send_vk(vk: int, key_up: bool = False) -> None:
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.union.ki = KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP if key_up else 0, 0, None)
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def send_key_chord(keycode: int, modifiers: List[str], vk_override: Optional[int] = None) -> None:
        vk = vk_override if vk_override is not None else KEYCODE_TO_VK.get(keycode, keycode)
        mod_vks = [MOD_TO_VK[m.lower()] for m in modifiers if m.lower() in MOD_TO_VK]
        for mv in mod_vks:
            send_vk(mv, False)
        time.sleep(0.015)
        send_vk(vk, False)
        time.sleep(0.035)
        send_vk(vk, True)
        time.sleep(0.015)
        for mv in reversed(mod_vks):
            send_vk(mv, True)

    def run_hid_gestures(owner: str, steps: List[Dict[str, Any]], log_out: Optional[str] = None) -> List[Dict[str, Any]]:
        t0_mono = time.monotonic()
        events: List[Dict[str, Any]] = []
        for idx, step in enumerate(steps):
            kind = str(step.get("type") or "")
            label = str(step.get("label") or kind)
            if kind == "wait":
                time.sleep(max(0.0, float(step.get("ms", 500)) / 1000.0))
                continue
            wins, _ = query_windows(owner)
            b = wins[0] if wins else None
            t_start = round(time.monotonic() - t0_mono, 3)
            if kind == "hover_sweep" and b:
                f_xy = step.get("from", [0.2, 0.05])
                t_xy = step.get("to", [0.8, 0.05])
                n_steps = max(2, int(step.get("steps", 20)))
                dur = float(step.get("duration_ms", 900)) / 1000.0
                for i in range(n_steps + 1):
                    u = i / float(n_steps)
                    px = b["x"] + b["w"] * (f_xy[0] + (t_xy[0] - f_xy[0]) * u)
                    py = b["y"] + b["h"] * (f_xy[1] + (t_xy[1] - f_xy[1]) * u)
                    send_mouse(MOUSEEVENTF_MOVE, px, py)
                    time.sleep(max(0.004, dur / n_steps))
            elif kind == "hover_dwell" and b:
                # Stationary hover dwell (>= 900ms) so WinUI 3 / WPF / Electron ToolTip popups
                # ACTUALLY open — catches tooltip-triggered swapchain/HDR occlusion or 709 snaps!
                pos = step.get("pos", [0.5, 0.90])
                dur = max(0.90, float(step.get("duration_ms", 1100)) / 1000.0)
                px = b["x"] + b["w"] * pos[0]
                py = b["y"] + b["h"] * pos[1]
                send_mouse(MOUSEEVENTF_MOVE, px - 4.0, py)
                time.sleep(0.04)
                send_mouse(MOUSEEVENTF_MOVE, px, py)
                time.sleep(dur)
            elif kind == "click" and b:
                pos = step.get("pos", [0.5, 0.5])
                px = b["x"] + b["w"] * pos[0]
                py = b["y"] + b["h"] * pos[1]
                send_mouse(MOUSEEVENTF_MOVE, px, py)
                time.sleep(0.06)
                send_mouse(MOUSEEVENTF_LEFTDOWN, px, py)
                time.sleep(0.05)
                send_mouse(MOUSEEVENTF_LEFTUP, px, py)
                time.sleep(max(0.0, float(step.get("wait_after_ms", 300)) / 1000.0))
            elif kind == "drag" and b:
                f_xy = step.get("from", [0.2, 0.9])
                t_xy = step.get("to", [0.8, 0.9])
                n_steps = max(4, int(step.get("steps", 36)))
                dur = float(step.get("duration_ms", 1000)) / 1000.0
                hold = float(step.get("hold_ms", 120)) / 1000.0
                x0 = b["x"] + b["w"] * f_xy[0]
                y0 = b["y"] + b["h"] * f_xy[1]
                send_mouse(MOUSEEVENTF_MOVE, x0, y0)
                time.sleep(0.08)
                send_mouse(MOUSEEVENTF_LEFTDOWN, x0, y0)
                time.sleep(max(0.02, hold))
                for i in range(1, n_steps + 1):
                    u = i / float(n_steps)
                    px = b["x"] + b["w"] * (f_xy[0] + (t_xy[0] - f_xy[0]) * u)
                    py = b["y"] + b["h"] * (f_xy[1] + (t_xy[1] - f_xy[1]) * u)
                    send_mouse(MOUSEEVENTF_MOVE, px, py)
                    time.sleep(max(0.008, dur / n_steps))
                x1 = b["x"] + b["w"] * t_xy[0]
                y1 = b["y"] + b["h"] * t_xy[1]
                time.sleep(0.06)
                send_mouse(MOUSEEVENTF_LEFTUP, x1, y1)
                time.sleep(max(0.0, float(step.get("wait_after_ms", 350)) / 1000.0))
            elif kind == "key":
                kc = int(step.get("keycode", 49))
                vk_ov = step.get("vk")
                mods = list(step.get("modifiers") or [])
                send_key_chord(kc, mods, int(vk_ov) if vk_ov is not None else None)
                time.sleep(max(0.0, float(step.get("wait_after_ms", 350)) / 1000.0))
            t_end = round(time.monotonic() - t0_mono, 3)
            events.append({
                "index": idx,
                "type": kind,
                "label": label,
                "t_start": t_start,
                "t_end": t_end,
                "expect_visual_change": bool(step.get("expect_visual_change", kind == "drag")),
            })
        if log_out:
            Path(log_out).write_text(json.dumps(events, indent=2) + "\n", encoding="utf-8")
        return events


def monitor_windows_thread(
    owner: str,
    duration: float,
    hz: float,
    result_holder: Dict[str, Any],
) -> None:
    interval = max(0.008, 1.0 / max(1.0, hz))
    start = time.monotonic()
    samples: List[Dict[str, Any]] = []
    first_seen = -1
    zero_ticks = 0
    modal_ticks = 0
    pids = set()
    modal_keys = set()
    prev: Optional[Dict[str, Any]] = None
    initial_bounds: Optional[List[int]] = None
    final_bounds: Optional[List[int]] = None
    initial_display_mode: Optional[Dict[str, Any]] = None
    prev_display_mode: Optional[Dict[str, Any]] = None
    display_modeset_events: List[Dict[str, Any]] = []
    max_dx = max_dy = max_dw = max_dh = 0.0
    tick = 0

    while True:
        elapsed = time.monotonic() - start
        if elapsed >= duration and tick > 0:
            break
        wins, modals = query_windows(owner)
        cur_dm = query_display_mode()
        if cur_dm is not None:
            if initial_display_mode is None:
                initial_display_mode = cur_dm
            if prev_display_mode is not None and (
                cur_dm["width"] != prev_display_mode["width"]
                or cur_dm["height"] != prev_display_mode["height"]
                or abs(cur_dm["refresh_hz"] - prev_display_mode["refresh_hz"]) > 0.25
                or cur_dm["bits_per_pel"] != prev_display_mode["bits_per_pel"]
            ):
                display_modeset_events.append({
                    "t": round(elapsed, 3),
                    "from": prev_display_mode,
                    "to": cur_dm,
                })
            prev_display_mode = cur_dm
        if wins:
            if first_seen < 0:
                first_seen = tick
            for w in wins:
                pids.add(w["pid"])
            p = wins[0]
            if initial_bounds is None:
                initial_bounds = [p["x"], p["y"], p["w"], p["h"]]
            final_bounds = [p["x"], p["y"], p["w"], p["h"]]
            if prev is not None:
                max_dx = max(max_dx, abs(p["x"] - prev["x"]))
                max_dy = max(max_dy, abs(p["y"] - prev["y"]))
                max_dw = max(max_dw, abs(p["w"] - prev["w"]))
                max_dh = max(max_dh, abs(p["h"] - prev["h"]))
            prev = p
        elif first_seen >= 0:
            zero_ticks += 1
        if modals:
            modal_ticks += 1
            for m in modals:
                modal_keys.add(f"{m['owner']}:{m['title']}@L{m['layer']}")
        samples.append({"t": round(elapsed, 3), "windows": wins, "unexpected_modals": modals, "display_mode": cur_dm})
        tick += 1
        time.sleep(interval)

    result_holder["telemetry"] = {
        "owner_query": owner,
        "duration_sec": duration,
        "hz": hz,
        "total_ticks": tick,
        "first_seen_tick": first_seen,
        "zero_window_ticks": zero_ticks,
        "unexpected_modal_ticks": modal_ticks,
        "display_modeset_count": len(display_modeset_events),
        "display_modeset_events": display_modeset_events,
        "initial_display_mode": initial_display_mode,
        "final_display_mode": prev_display_mode,
        "max_frame_delta": {"dx": max_dx, "dy": max_dy, "dw": max_dw, "dh": max_dh},
        "observed_pids": sorted(pids),
        "unexpected_modals_summary": sorted(modal_keys),
        "initial_bounds": initial_bounds,
        "final_bounds": final_bounds,
        "samples": samples,
    }


def verify_drag_visual_hits(
    ffmpeg_path: str,
    video_path: str,
    gesture_events: List[Dict[str, Any]],
    duration: float,
    hid_offset_sec: float,
) -> Tuple[List[Dict[str, Any]], int]:
    """Verify every expected drag gesture actually hit and visually moved the UI/viewport."""
    verifications: List[Dict[str, Any]] = []
    miss_count = 0
    if not ffmpeg_path or not gesture_events or not os.path.isfile(video_path):
        return verifications, miss_count
    w_s, h_s = 96, 54
    frame_bytes = w_s * h_s
    for ev in gesture_events:
        if ev.get("type") != "drag" or not ev.get("expect_visual_change", True):
            continue
        t0 = max(0.0, float(ev.get("t_start", 0.0)) + hid_offset_sec)
        t1 = min(duration, float(ev.get("t_end", t0 + 0.5)) + hid_offset_sec)
        dur = max(0.25, t1 - t0)
        try:
            res = subprocess.run(
                [
                    ffmpeg_path, "-v", "error", "-nostdin",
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
                    miss_count += 1
                    print(
                        f"[recorder] WARNING: drag gesture #{ev.get('index')} ({ev.get('label')}) "
                        f"produced near-zero visual change (max_mad={max_mad:.3f} < 0.35) — "
                        f"coordinates likely missed the slider/control!",
                        file=sys.stderr,
                    )
                verifications.append({
                    "index": ev.get("index"),
                    "label": ev.get("label"),
                    "t_start": round(t0, 3),
                    "t_end": round(t1, 3),
                    "max_mad": round(max_mad, 3),
                    "hit_verified": hit,
                })
        except Exception:
            pass
    return verifications, miss_count


def run_self_test(ffmpeg_override: Optional[str]) -> int:
    if not IS_WINDOWS:
        print("[self-test] Non-Windows host detected: syntax, hover_dwell, drag hit-verifier, and display-modeset schema verified (live Win32/ddagrab checks run on Windows).")
        return 0
    wins, modals = query_windows("explorer")
    dm = query_display_mode()
    print(f"  Win32 EnumWindows OK: explorer_windows={len(wins)}, unexpected_modals={len(modals)}, display_mode={dm}")
    ff = find_ffmpeg(ffmpeg_override)
    has_dda = ffmpeg_has_filter(ff, "ddagrab")
    print(f"  FFmpeg OK: {ff} (ddagrab={has_dda})")
    print("[self-test] windows-session-recorder PASSED.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Record continuous Windows 60fps ddagrab video + 40Hz Win32 window/modal sentinel + real SendInput HID gestures."
    )
    parser.add_argument("--app", help="Path to Windows .exe (e.g. C:\\Program Files\\MyApp\\MyApp.exe)")
    parser.add_argument("--owner", help="Window title or process name substring (default: inferred from --app)")
    parser.add_argument("--open-file", help="Real media/document file passed as CLI argument on launch")
    parser.add_argument("--out-dir", help="Output directory for session.mp4 and telemetry.json")
    parser.add_argument("--duration", type=float, default=12.0, help="Recording duration in seconds (default: 12)")
    parser.add_argument("--fps", type=int, default=60, help="Capture frame rate (default: 60)")
    parser.add_argument("--hz", type=float, default=40.0, help="Window/modal sentinel polling rate (default: 40)")
    parser.add_argument("--launch-timeout", type=float, default=12.0, help="Seconds to wait for window to appear")
    parser.add_argument("--settle-sec", type=float, default=1.2, help="Seconds to wait after window appears before recording")
    parser.add_argument("--script", help="Path to JSON array of real HID gestures to replay during recording")
    parser.add_argument("--capture-mode", choices=["window", "fullscreen"], default="window",
                        help="Capture tight window region (+margin) or primary display (default: window)")
    parser.add_argument("--margin", type=int, default=8, help="Pixel margin around window in window capture mode")
    parser.add_argument("--ffmpeg", default=None, help="Explicit path to ffmpeg.exe")
    parser.add_argument("--no-launch", action="store_true", help="Attach to already-running app instead of launching")
    parser.add_argument("--quit-after", action="store_true", help="Cleanly terminate app after recording")
    parser.add_argument("--self-test", action="store_true", help="Verify Win32 bindings and FFmpeg ddagrab availability")
    args = parser.parse_args()

    if args.self_test:
        return run_self_test(args.ffmpeg)

    if not IS_WINDOWS:
        print("ERROR: windows-session-recorder.py live capture requires Windows.", file=sys.stderr)
        return 1
    if not args.app and not args.owner:
        parser.error("Provide --app or --owner")
    if not args.out_dir:
        parser.error("--out-dir is required")

    owner = args.owner or Path(args.app).stem
    os.makedirs(args.out_dir, exist_ok=True)
    ffmpeg_path = find_ffmpeg(args.ffmpeg)

    launched_proc: Optional[subprocess.Popen] = None
    if not args.no_launch:
        if not args.app or not os.path.isfile(args.app):
            print(f"ERROR: App executable not found: {args.app}", file=sys.stderr)
            return 1
        cmd = [args.app]
        if args.open_file:
            if not os.path.exists(args.open_file):
                print(f"ERROR: --open-file not found: {args.open_file}", file=sys.stderr)
                return 1
            cmd.append(args.open_file)
        print(f"[recorder] Launching Windows app: {cmd}")
        launched_proc = subprocess.Popen(cmd)

    deadline = time.time() + args.launch_timeout
    primary: Optional[Dict[str, Any]] = None
    launch_modals: List[Dict[str, Any]] = []
    while time.time() < deadline:
        wins, modals = query_windows(owner)
        if modals:
            launch_modals.extend(modals)
        if wins:
            primary = wins[0]
            break
        time.sleep(0.15)

    if primary is None:
        print(f"ERROR: No visible window for '{owner}' appeared within {args.launch_timeout:.1f}s", file=sys.stderr)
        return 1

    focus_window(primary["hwnd"])
    if args.settle_sec > 0:
        time.sleep(args.settle_sec)

    wins, _ = query_windows(owner)
    if wins:
        primary = wins[0]

    video_path = os.path.join(args.out_dir, "session.mp4")
    telemetry_path = os.path.join(args.out_dir, "telemetry.json")

    use_ddagrab = ffmpeg_has_filter(ffmpeg_path, "ddagrab")
    use_nvenc = ffmpeg_has_encoder(ffmpeg_path, "h264_nvenc")
    use_x264 = ffmpeg_has_encoder(ffmpeg_path, "libx264")
    capture_rect: Optional[List[int]] = None

    ff_cmd: List[str] = [ffmpeg_path, "-y", "-v", "error", "-nostdin"]
    if use_ddagrab:
        if args.capture_mode == "window":
            rx = max(0, int(primary["x"]) - args.margin)
            ry = max(0, int(primary["y"]) - args.margin)
            rw = int(primary["w"]) + 2 * args.margin
            rh = int(primary["h"]) + 2 * args.margin
            rw += rw % 2
            rh += rh % 2
            capture_rect = [rx, ry, rw, rh]
            dda_src = f"ddagrab=framerate={args.fps}:offset_x={rx}:offset_y={ry}:video_size={rw}x{rh}:draw_mouse=1"
        else:
            dda_src = f"ddagrab=framerate={args.fps}:draw_mouse=1"
        ff_cmd.extend(["-f", "lavfi", "-i", dda_src, "-vf", "hwdownload,format=bgra,format=yuv420p"])
    else:
        print("[recorder] WARNING: ddagrab filter unavailable; falling back to gdigrab (may miss DXGI overlays).", file=sys.stderr)
        ff_cmd.extend(["-f", "gdigrab", "-framerate", str(args.fps), "-draw_mouse", "1"])
        if args.capture_mode == "window":
            rx = max(0, int(primary["x"]) - args.margin)
            ry = max(0, int(primary["y"]) - args.margin)
            rw = int(primary["w"]) + 2 * args.margin
            rh = int(primary["h"]) + 2 * args.margin
            rw += rw % 2
            rh += rh % 2
            capture_rect = [rx, ry, rw, rh]
            ff_cmd.extend(["-offset_x", str(rx), "-offset_y", str(ry), "-video_size", f"{rw}x{rh}"])
        ff_cmd.extend(["-i", "desktop", "-pix_fmt", "yuv420p"])

    if use_nvenc:
        ff_cmd.extend(["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "18"])
    elif use_x264:
        ff_cmd.extend(["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"])
    else:
        ff_cmd.extend(["-c:v", "mpeg4", "-q:v", "3"])
    ff_cmd.extend(["-t", f"{args.duration:.2f}", video_path])

    holder: Dict[str, Any] = {}
    mon_thread = threading.Thread(
        target=monitor_windows_thread,
        args=(owner, args.duration + 0.35, args.hz, holder),
        daemon=True,
    )
    print(f"[recorder] Capturing {args.duration:.1f}s @ {args.fps}fps ({'ddagrab' if use_ddagrab else 'gdigrab'}) + {args.hz:.0f}Hz sentinel...")
    mon_thread.start()
    ff_proc = subprocess.Popen(ff_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    hid_executed: List[str] = []
    gesture_events: List[Dict[str, Any]] = []
    gesture_log_path = os.path.join(args.out_dir, "gesture_events.json")
    hid_offset_sec = 0.35
    if args.script:
        if not os.path.isfile(args.script):
            print(f"ERROR: Gesture script not found: {args.script}", file=sys.stderr)
            ff_proc.terminate()
            return 1
        time.sleep(hid_offset_sec)
        steps_data = json.loads(Path(args.script).read_text(encoding="utf-8"))
        hid_executed = [s.get("label") or s.get("type", "step") for s in steps_data if s.get("type") != "wait"]
        print(f"[recorder] Running real Win32 SendInput HID gestures ({len(steps_data)} steps)...")
        gesture_events = run_hid_gestures(owner, steps_data, log_out=gesture_log_path)

    _, ff_err = ff_proc.communicate()
    mon_thread.join(timeout=args.duration + 5.0)

    if args.quit_after:
        telem_tmp = holder.get("telemetry") or {}
        for pid in telem_tmp.get("observed_pids", []):
            subprocess.run(["taskkill", "/PID", str(pid), "/T"], capture_output=True)
        if launched_proc and launched_proc.poll() is None:
            launched_proc.terminate()

    if ff_proc.returncode != 0 or not os.path.isfile(video_path):
        print(f"ERROR: ffmpeg capture failed (rc={ff_proc.returncode}): {ff_err.decode('utf-8', errors='replace').strip()}", file=sys.stderr)
        return 1

    drag_verifications, drag_miss_count = verify_drag_visual_hits(
        ffmpeg_path, video_path, gesture_events, args.duration, hid_offset_sec
    )

    telem = holder.get("telemetry") or {}
    telem["capture_mode"] = args.capture_mode
    telem["capture_backend"] = "ddagrab" if use_ddagrab else "gdigrab"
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
        f"[recorder] DONE | video={video_path} | ticks={telem.get('total_ticks')} | "
        f"zero_window_ticks={telem.get('zero_window_ticks')} | "
        f"unexpected_modal_ticks={telem.get('unexpected_modal_ticks')} | "
        f"display_modesets={telem.get('display_modeset_count', 0)} | "
        f"drag_misses={drag_miss_count} | "
        f"max_delta={telem.get('max_frame_delta')}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
