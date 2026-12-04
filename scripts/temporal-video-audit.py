#!/usr/bin/env python3
"""
temporal-video-audit.py — Zero-dependency frame-by-frame temporal glitch detector
for real-world UI, desktop, web, and video/media QA.

Uses pure Python 3 stdlib + FFmpeg (no pip/PIL/numpy required) to normalize any
VFR/CFR screen recording (.mov, .mp4, .webm, .mkv) into an exact CFR YUV420P
stream and detect human-visible temporal defects across 100% of frames:

  1. BLACK_FLASH           - 1..7 frame dark plunge with triad rebound
  2. TILE_SCISSOR_GLITCH   - 3x3 spatial tile partial/quadrant blackout + rebound
  3. STROBE_FLICKER        - Rapid oscillating flicker bursts or transient
                             triad-rebound luminance/stale-frame flashes
  4. VIEWPORT_DRAG_BLACKOUT- Sustained blackout (120 ms - 8 s) rebounding to content
  5. TONE_COLOR_SNAP       - Persistent brightness/highlight/chroma step on the
                             SAME scene (high structural correlation + coherent shift)
  6. FREEZE_STALL          - Unexpected mid-motion duplicate-frame stall (--expect-motion)

Outputs:
  - audit.json                   Structured machine-readable metrics & verdict
  - audit.md                     Concise human-readable defect summary
  - anomalies_contact_sheet.png  3-up [BEFORE | GLITCH | AFTER] panel grid (if anomalies)
  - keyframes_contact_sheet.png  3x2 representative session summary grid

Exit codes:
  0 = PASS (0 anomalies)
  2 = FAIL (>= 1 temporal anomaly detected)
  1 = Operational / CLI error
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ANALYSIS_W = 96   # Divisible by 3 (32 px/tile) and 2 (48 px chroma)
ANALYSIS_H = 54   # Divisible by 3 (18 px/tile) and 2 (27 px chroma)
TILE_COLS = 3
TILE_ROWS = 3
TILE_W = ANALYSIS_W // TILE_COLS  # 32
TILE_H = ANALYSIS_H // TILE_ROWS  # 18
THUMB_STEP = 3                    # 32x18 = 576 luma samples for corr/MAD


def find_ffmpeg(explicit: Optional[str] = None) -> Tuple[str, Optional[str]]:
    """Auto-discover ffmpeg and ffprobe without hardcoding environment paths."""
    candidates: List[str] = []
    if explicit:
        candidates.append(explicit)
    for env_key in ("REAL_WORLD_QA_FFMPEG", "FFMPEG_PATH"):
        v = os.environ.get(env_key)
        if v:
            candidates.append(v)
    is_win = sys.platform == "win32"
    exe_name = "ffmpeg.exe" if is_win else "ffmpeg"
    probe_name = "ffprobe.exe" if is_win else "ffprobe"
    for dir_key in ("FFMPEG_DIR", "REAL_WORLD_QA_FFMPEG_DIR"):
        ff_dir = os.environ.get(dir_key)
        if ff_dir:
            candidates.append(os.path.join(ff_dir, exe_name))
    which_ff = shutil.which("ffmpeg")
    if which_ff:
        candidates.append(which_ff)
    if is_win:
        candidates.extend([
            os.path.join(os.getcwd(), ".tools", "ffmpeg", "bin", "ffmpeg.exe"),
            r"C:\ffmpeg\bin\ffmpeg.exe",
            r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        ])
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            candidates.extend(sorted(glob.glob(os.path.join(local_app, "Microsoft", "WinGet", "Packages", "*FFmpeg*", "**", "ffmpeg.exe"), recursive=True)))
    else:
        candidates.extend([
            "/opt/homebrew/bin/ffmpeg",
            "/usr/local/bin/ffmpeg",
            os.path.join(os.getcwd(), ".tools", "ffmpeg", "bin", "ffmpeg"),
        ])
        candidates.extend(sorted(glob.glob("/Applications/*.app/Contents/Resources/tools/ffmpeg/bin/ffmpeg")))

    ffmpeg_path: Optional[str] = None
    for cand in candidates:
        if cand and os.path.isfile(cand) and (is_win or os.access(cand, os.X_OK)):
            ffmpeg_path = cand
            break
    if not ffmpeg_path:
        raise FileNotFoundError(
            "ffmpeg not found. Install ffmpeg (e.g. `brew install ffmpeg` or `winget install Gyan.FFmpeg`) or pass --ffmpeg /path/to/ffmpeg."
        )

    ffprobe_path: Optional[str] = None
    sibling = os.path.join(os.path.dirname(ffmpeg_path), probe_name)
    if os.path.isfile(sibling) and (is_win or os.access(sibling, os.X_OK)):
        ffprobe_path = sibling
    else:
        ffprobe_path = shutil.which("ffprobe")
    return ffmpeg_path, ffprobe_path


def probe_video(video_path: str, ffprobe_path: Optional[str], ffmpeg_path: str) -> Dict[str, Any]:
    """Return width, height, duration_sec, source_fps."""
    info: Dict[str, Any] = {"width": 0, "height": 0, "duration_sec": 0.0, "source_fps": 30.0}
    if ffprobe_path:
        cmd = [
            ffprobe_path, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,avg_frame_rate,r_frame_rate,duration",
            "-show_entries", "format=duration",
            "-of", "json", video_path,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout)
            streams = data.get("streams") or []
            if streams:
                s = streams[0]
                info["width"] = int(s.get("width") or 0)
                info["height"] = int(s.get("height") or 0)
                for key in ("avg_frame_rate", "r_frame_rate"):
                    rate = s.get(key) or ""
                    if "/" in rate:
                        num_s, den_s = rate.split("/", 1)
                        num, den = float(num_s), float(den_s)
                        if den > 0 and num > 0:
                            fps = num / den
                            if 5.0 <= fps <= 240.0:
                                info["source_fps"] = round(fps, 3)
                                break
                dur = s.get("duration") or (data.get("format") or {}).get("duration")
                if dur:
                    try:
                        info["duration_sec"] = float(dur)
                    except ValueError:
                        pass
            return info

    # Fallback: parse ffmpeg -i stderr if ffprobe is unavailable
    res = subprocess.run([ffmpeg_path, "-hide_banner", "-i", video_path], capture_output=True, text=True)
    for line in res.stderr.splitlines():
        if "Video:" in line:
            parts = [p.strip() for p in line.split(",")]
            for p in parts:
                if " fps" in p:
                    try:
                        fps = float(p.split(" fps")[0].strip())
                        if 5.0 <= fps <= 240.0:
                            info["source_fps"] = round(fps, 3)
                    except ValueError:
                        pass
    return info


def parse_roi(roi_str: Optional[str]) -> Optional[Tuple[float, float, float, float]]:
    if not roi_str:
        return None
    parts = [float(p.strip()) for p in roi_str.split(",")]
    if len(parts) != 4:
        raise ValueError("--roi must be x,y,w,h (normalized 0..1)")
    x, y, w, h = parts
    if not (0.0 <= x < 1.0 and 0.0 <= y < 1.0 and 0.01 <= w <= 1.0 and 0.01 <= h <= 1.0):
        raise ValueError("--roi values must satisfy 0<=x,y<1 and 0.01<=w,h<=1")
    if x + w > 1.001 or y + h > 1.001:
        raise ValueError("--roi x+w and y+h must be <= 1.0")
    return x, y, min(w, 1.0 - x), min(h, 1.0 - y)


def build_vf_prefix(fps: float, roi: Optional[Tuple[float, float, float, float]]) -> str:
    filters = [f"fps={fps:.4f}"]
    if roi:
        x, y, w, h = roi
        filters.append(f"crop=iw*{w:.6f}:ih*{h:.6f}:iw*{x:.6f}:ih*{y:.6f}")
    return ",".join(filters)


def percentile_from_counter(counts: Counter, total: int, q: float) -> float:
    target = total * q
    acc = 0
    for val in range(256):
        c = counts.get(val, 0)
        if c:
            acc += c
            if acc >= target:
                return float(val)
    return 255.0


def extract_frame_metrics(
    video_path: str,
    ffmpeg_path: str,
    fps: float,
    roi: Optional[Tuple[float, float, float, float]] = None,
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Stream CFR YUV420P full-range 96x54 frames from ffmpeg and compute per-frame metrics."""
    vf_prefix = build_vf_prefix(fps, roi)
    vf = (
        f"{vf_prefix},"
        f"scale={ANALYSIS_W}:{ANALYSIS_H}:flags=area:in_range=auto:out_range=full,"
        f"format=yuv420p"
    )
    cmd: List[str] = [ffmpeg_path, "-v", "error", "-nostdin"]
    if start_sec is not None and start_sec > 0:
        cmd.extend(["-ss", f"{start_sec:.4f}"])
    cmd.extend(["-i", video_path])
    if end_sec is not None and end_sec > 0:
        if start_sec is not None and start_sec > 0:
            dur = max(0.05, end_sec - start_sec)
            cmd.extend(["-t", f"{dur:.4f}"])
        else:
            cmd.extend(["-t", f"{end_sec:.4f}"])
    cmd.extend(["-vf", vf, "-f", "rawvideo", "-pix_fmt", "yuv420p", "pipe:1"])

    y_size = ANALYSIS_W * ANALYSIS_H
    c_size = (ANALYSIS_W // 2) * (ANALYSIS_H // 2)
    frame_bytes = y_size + 2 * c_size

    # Precompute tile row slice offsets into Y plane
    tile_slices: List[List[Tuple[int, int]]] = []
    for tr in range(TILE_ROWS):
        for tc in range(TILE_COLS):
            r0 = tr * TILE_H
            c0 = tc * TILE_W
            rows = [(r * ANALYSIS_W + c0, r * ANALYSIS_W + c0 + TILE_W) for r in range(r0, r0 + TILE_H)]
            tile_slices.append(rows)
    tile_pixels = float(TILE_W * TILE_H)

    # Precompute thumbnail sample indices (32x18 uniform grid)
    thumb_offsets: List[int] = []
    for r in range(1, ANALYSIS_H, THUMB_STEP):
        row_base = r * ANALYSIS_W
        for c in range(1, ANALYSIS_W, THUMB_STEP):
            thumb_offsets.append(row_base + c)

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdout is not None

    frames: List[Dict[str, Any]] = []
    idx = 0
    base_time = start_sec if (start_sec is not None and start_sec > 0) else 0.0

    try:
        while True:
            buf = proc.stdout.read(frame_bytes)
            if not buf or len(buf) < frame_bytes:
                break
            y_plane = buf[:y_size]
            u_plane = buf[y_size : y_size + c_size]
            v_plane = buf[y_size + c_size :]

            y_counts = Counter(y_plane)
            mean_y = sum(v * c for v, c in y_counts.items()) / float(y_size)
            p50_y = percentile_from_counter(y_counts, y_size, 0.50)
            p95_y = percentile_from_counter(y_counts, y_size, 0.95)
            dark_cnt = sum(c for v, c in y_counts.items() if v < 24)
            near_black_cnt = sum(c for v, c in y_counts.items() if v < 14)
            dark_ratio = dark_cnt / float(y_size)
            near_black_ratio = near_black_cnt / float(y_size)

            u_counts = Counter(u_plane)
            v_counts = Counter(v_plane)
            chroma_sat = (
                sum(abs(val - 128) * c for val, c in u_counts.items())
                + sum(abs(val - 128) * c for val, c in v_counts.items())
            ) / float(c_size)

            tile_means: List[float] = []
            tile_darks: List[float] = []
            tile_p95s: List[float] = []
            for rows in tile_slices:
                t_bytes = b"".join(y_plane[s:e] for s, e in rows)
                tc_cnt = Counter(t_bytes)
                tile_means.append(sum(v * c for v, c in tc_cnt.items()) / tile_pixels)
                tile_darks.append(sum(c for v, c in tc_cnt.items() if v < 24) / tile_pixels)
                tile_p95s.append(percentile_from_counter(tc_cnt, int(tile_pixels), 0.95))

            thumb = bytes(y_plane[o] for o in thumb_offsets)

            frames.append({
                "idx": idx,
                "t": base_time + (idx / fps),
                "mean_y": mean_y,
                "p50_y": p50_y,
                "p95_y": p95_y,
                "dark_ratio": dark_ratio,
                "near_black_ratio": near_black_ratio,
                "chroma_sat": chroma_sat,
                "tile_means": tile_means,
                "tile_darks": tile_darks,
                "tile_p95s": tile_p95s,
                "thumb": thumb,
            })
            idx += 1
    finally:
        proc.stdout.close()
        stderr_txt = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        if proc.stderr:
            proc.stderr.close()
        rc = proc.wait()
        if rc != 0 and not frames:
            raise RuntimeError(f"ffmpeg frame extraction failed (rc={rc}): {stderr_txt.strip()}")

    return frames


def thumb_mad(a: bytes, b: bytes) -> float:
    return sum(abs(x - y) for x, y in zip(a, b)) / float(len(a))


def thumb_corr(a: bytes, b: bytes) -> float:
    n = float(len(a))
    sa = sum(a)
    sb = sum(b)
    ma = sa / n
    mb = sb / n
    num = 0.0
    da = 0.0
    db = 0.0
    for x, y in zip(a, b):
        xa = x - ma
        yb = y - mb
        num += xa * yb
        da += xa * xa
        db += yb * yb
    if da < 1e-6 and db < 1e-6:
        return 1.0 if abs(ma - mb) < 4.0 else 0.0
    if da < 1e-6 or db < 1e-6:
        return 0.0
    return num / math.sqrt(da * db)


def tile_thumb_mad(a: bytes, b: bytes, tile_idx: int) -> float:
    """Compute MAD within one 3x3 tile on the 32x18 thumbnail."""
    # Thumbnail is 32 wide x 18 high -> tiles approx 10/11 wide x 6 high
    tr = tile_idx // 3
    tc = tile_idx % 3
    r0, r1 = tr * 6, (tr + 1) * 6
    c_bounds = [(0, 11), (11, 21), (21, 32)]
    c0, c1 = c_bounds[tc]
    total = 0
    cnt = 0
    for r in range(r0, r1):
        base = r * 32
        for c in range(c0, c1):
            total += abs(a[base + c] - b[base + c])
            cnt += 1
    return total / float(max(1, cnt))


def detect_anomalies(
    frames: List[Dict[str, Any]],
    fps: float,
    expect_motion: bool = False,
    max_freeze_ms: float = 400.0,
) -> List[Dict[str, Any]]:
    """Run all 6 deterministic temporal glitch detectors and return merged anomalies."""
    n = len(frames)
    if n < 5:
        return []

    raw_events: List[Dict[str, Any]] = []
    short_max_frames = max(3, int(round(fps * 0.14)))       # <= 140 ms = transient flash
    sustained_max_frames = max(12, int(round(fps * 8.0)))   # <= 8 s = drag blackout

    # Helper: pick cleanest lit reference frame within a small window before/after
    def best_lit_ref(indices: Sequence[int]) -> int:
        return max(indices, key=lambda i: frames[i]["mean_y"] - 40.0 * frames[i]["dark_ratio"])

    # ------------------------------------------------------------------
    # 1. Whole-frame BLACK_FLASH & VIEWPORT_DRAG_BLACKOUT
    # ------------------------------------------------------------------
    # Compute adaptive local baseline over +/- 15 frames (excluding immediate dark dips)
    win = max(6, int(round(fps * 0.40)))
    # Mark frames that are significantly darker than their local neighborhood
    dark_flag = [False] * n
    dark_tile_counts = [0] * n

    for i in range(n):
        lo = max(0, i - win)
        hi = min(n, i + win + 1)
        # Use 80th percentile of neighbor mean_y as local "lit" baseline
        nbr_y = sorted(frames[j]["mean_y"] for j in range(lo, hi))
        nbr_d = sorted(frames[j]["dark_ratio"] for j in range(lo, hi))
        base_y = nbr_y[int(0.80 * (len(nbr_y) - 1))]
        base_d = nbr_d[int(0.20 * (len(nbr_d) - 1))]

        f = frames[i]
        whole_drop = (
            base_y >= 24.0
            and (base_y - f["mean_y"]) >= 16.0
            and (f["dark_ratio"] - base_d >= 0.22 or (f["mean_y"] <= 16.0 and base_y >= 32.0))
        )

        # Also count how many of the 9 spatial tiles plunged dark relative to neighborhood
        plunged_tiles = 0
        for k in range(9):
            t_nbr_y = sorted(frames[j]["tile_means"][k] for j in range(lo, hi))
            t_nbr_d = sorted(frames[j]["tile_darks"][k] for j in range(lo, hi))
            tb_y = t_nbr_y[int(0.80 * (len(t_nbr_y) - 1))]
            tb_d = t_nbr_d[int(0.20 * (len(t_nbr_d) - 1))]
            if (
                tb_y >= 26.0
                and tb_d <= 0.55
                and (tb_y - f["tile_means"][k]) >= 18.0
                and f["tile_darks"][k] >= 0.68
                and (f["tile_darks"][k] - tb_d) >= 0.35
            ):
                plunged_tiles += 1
        dark_tile_counts[i] = plunged_tiles

        if whole_drop or plunged_tiles >= 3:
            dark_flag[i] = True

    # Group contiguous dark_flag runs
    i = 0
    covered_flash_frames = set()
    while i < n:
        if not dark_flag[i]:
            i += 1
            continue
        a = i
        while i < n and dark_flag[i]:
            i += 1
        b = i - 1
        run_len = b - a + 1
        if a == 0 or b == n - 1:
            # Unbounded at clip start/end -> could be fade-in/out; skip unless inner rebound exists
            continue

        pre_cands = list(range(max(0, a - 4), a))
        post_cands = list(range(b + 1, min(n, b + 5)))
        pre = best_lit_ref(pre_cands)
        post = best_lit_ref(post_cands)

        # Find worst dark frame inside [a..b]
        peak = min(range(a, b + 1), key=lambda j: frames[j]["mean_y"] - 35.0 * frames[j]["dark_ratio"])
        f_pre, f_peak, f_post = frames[pre], frames[peak], frames[post]

        # Rebound check: both pre & post must be meaningfully lit and similar in exposure
        pre_post_lit = min(f_pre["mean_y"], f_post["mean_y"]) >= 22.0
        drop_vs_both = min(f_pre["mean_y"], f_post["mean_y"]) - f_peak["mean_y"]
        dark_jump = f_peak["dark_ratio"] - max(f_pre["dark_ratio"], f_post["dark_ratio"])
        max_tiles_dark = max(dark_tile_counts[j] for j in range(a, b + 1))

        # Check tile rebound directly for viewport-inside-chrome recordings
        rebounded_tiles = 0
        for k in range(9):
            if (
                min(f_pre["tile_means"][k], f_post["tile_means"][k]) >= 26.0
                and max(f_pre["tile_darks"][k], f_post["tile_darks"][k]) <= 0.55
                and f_peak["tile_darks"][k] >= 0.68
                and (min(f_pre["tile_means"][k], f_post["tile_means"][k]) - f_peak["tile_means"][k]) >= 18.0
            ):
                rebounded_tiles += 1

        if not pre_post_lit:
            continue
        if not ((drop_vs_both >= 15.0 and dark_jump >= 0.20) or rebounded_tiles >= 3):
            continue

        # Reject genuine fade-to-black scene cuts where pre and post are totally different brightness
        # (unless it's a long sustained blackout rebounding to bright content)
        dur_ms = (run_len / fps) * 1000.0
        if run_len <= short_max_frames:
            if rebounded_tiles >= 6 or (drop_vs_both >= 18.0 and dark_jump >= 0.24):
                kind = "BLACK_FLASH"
                severity = 95.0 + min(5.0, drop_vs_both / 20.0)
            else:
                kind = "TILE_SCISSOR_GLITCH"
                severity = 85.0 + min(10.0, rebounded_tiles * 2.0)
            for idx_f in range(max(0, a - 1), min(n, b + 2)):
                covered_flash_frames.add(idx_f)
            raw_events.append({
                "type": kind,
                "severity": round(severity, 2),
                "start_frame": a,
                "peak_frame": peak,
                "end_frame": b,
                "pre_frame": pre,
                "post_frame": post,
                "start_sec": round(frames[a]["t"], 3),
                "peak_sec": round(f_peak["t"], 3),
                "duration_ms": round(dur_ms, 1),
                "metrics": {
                    "pre_mean_y": round(f_pre["mean_y"], 2),
                    "peak_mean_y": round(f_peak["mean_y"], 2),
                    "post_mean_y": round(f_post["mean_y"], 2),
                    "dark_ratio_jump": round(dark_jump, 3),
                    "rebounded_tiles": rebounded_tiles,
                },
                "summary": (
                    f"{kind} at t={f_peak['t']:.2f}s ({run_len}f / {dur_ms:.0f}ms): "
                    f"luma {f_pre['mean_y']:.1f} -> {f_peak['mean_y']:.1f} -> {f_post['mean_y']:.1f}, "
                    f"dark_jump={dark_jump:+.2f}, tiles={rebounded_tiles}/9"
                ),
            })
        elif run_len <= sustained_max_frames:
            for idx_f in range(a, b + 1):
                covered_flash_frames.add(idx_f)
            raw_events.append({
                "type": "VIEWPORT_DRAG_BLACKOUT",
                "severity": 92.0,
                "start_frame": a,
                "peak_frame": peak,
                "end_frame": b,
                "pre_frame": pre,
                "post_frame": post,
                "start_sec": round(frames[a]["t"], 3),
                "peak_sec": round(f_peak["t"], 3),
                "duration_ms": round(dur_ms, 1),
                "metrics": {
                    "pre_mean_y": round(f_pre["mean_y"], 2),
                    "peak_mean_y": round(f_peak["mean_y"], 2),
                    "post_mean_y": round(f_post["mean_y"], 2),
                    "dark_ratio_jump": round(dark_jump, 3),
                    "rebounded_tiles": rebounded_tiles,
                    "max_tiles_dark": max_tiles_dark,
                },
                "summary": (
                    f"VIEWPORT_DRAG_BLACKOUT at t={frames[a]['t']:.2f}s..{frames[b]['t']:.2f}s "
                    f"({dur_ms:.0f}ms): luma {f_pre['mean_y']:.1f} -> {f_peak['mean_y']:.1f} -> "
                    f"{f_post['mean_y']:.1f}, tiles={rebounded_tiles}/9"
                ),
            })

    # ------------------------------------------------------------------
    # 2. Localized 1-2 tile TILE_SCISSOR_GLITCH (corner/quadrant flashes)
    # ------------------------------------------------------------------
    tile_glitch_hits: Dict[int, List[Tuple[int, float, float, int, int]]] = {}
    for k in range(9):
        t_flag = [False] * n
        for i in range(n):
            if i in covered_flash_frames:
                continue
            lo = max(0, i - win)
            hi = min(n, i + win + 1)
            t_nbr_y = sorted(frames[j]["tile_means"][k] for j in range(lo, hi))
            t_nbr_d = sorted(frames[j]["tile_darks"][k] for j in range(lo, hi))
            tb_y = t_nbr_y[int(0.80 * (len(t_nbr_y) - 1))]
            tb_d = t_nbr_d[int(0.20 * (len(t_nbr_d) - 1))]
            if (
                tb_y >= 30.0
                and tb_d <= 0.45
                and (tb_y - frames[i]["tile_means"][k]) >= 22.0
                and frames[i]["tile_darks"][k] >= 0.72
                and (frames[i]["tile_darks"][k] - tb_d) >= 0.40
            ):
                t_flag[i] = True
        j = 0
        while j < n:
            if not t_flag[j]:
                j += 1
                continue
            a = j
            while j < n and t_flag[j]:
                j += 1
            b = j - 1
            run_len = b - a + 1
            if a == 0 or b == n - 1 or run_len > short_max_frames:
                continue
            pre = max(range(max(0, a - 3), a), key=lambda idx_: frames[idx_]["tile_means"][k])
            post = max(range(b + 1, min(n, b + 4)), key=lambda idx_: frames[idx_]["tile_means"][k])
            peak = min(range(a, b + 1), key=lambda idx_: frames[idx_]["tile_means"][k])
            pre_m, pk_m, post_m = (
                frames[pre]["tile_means"][k],
                frames[peak]["tile_means"][k],
                frames[post]["tile_means"][k],
            )
            pre_d, pk_d, post_d = (
                frames[pre]["tile_darks"][k],
                frames[peak]["tile_darks"][k],
                frames[post]["tile_darks"][k],
            )
            if (
                min(pre_m, post_m) >= 30.0
                and (min(pre_m, post_m) - pk_m) >= 22.0
                and (pk_d - max(pre_d, post_d)) >= 0.38
                and abs(pre_m - post_m) <= 18.0
            ):
                # Extra spatial triad check on that tile
                mad_pre_post = tile_thumb_mad(frames[pre]["thumb"], frames[post]["thumb"], k)
                mad_pk_pre = tile_thumb_mad(frames[peak]["thumb"], frames[pre]["thumb"], k)
                mad_pk_post = tile_thumb_mad(frames[peak]["thumb"], frames[post]["thumb"], k)
                if min(mad_pk_pre, mad_pk_post) >= max(16.0, 2.0 * mad_pre_post):
                    tile_glitch_hits.setdefault(peak, []).append((k, pk_d - max(pre_d, post_d), min(pre_m, post_m) - pk_m, pre, post))

    # Merge nearby tile_glitch_hits within 3 frames
    sorted_peaks = sorted(tile_glitch_hits.keys())
    idx_p = 0
    while idx_p < len(sorted_peaks):
        cluster_peaks = [sorted_peaks[idx_p]]
        idx_p += 1
        while idx_p < len(sorted_peaks) and sorted_peaks[idx_p] - cluster_peaks[-1] <= 3:
            cluster_peaks.append(sorted_peaks[idx_p])
            idx_p += 1
        tiles = sorted({h[0] for pk in cluster_peaks for h in tile_glitch_hits[pk]})
        best_pk = max(cluster_peaks, key=lambda pk: max(h[2] for h in tile_glitch_hits[pk]))
        pre = min(h[3] for pk in cluster_peaks for h in tile_glitch_hits[pk])
        post = max(h[4] for pk in cluster_peaks for h in tile_glitch_hits[pk])
        max_drop = max(h[2] for pk in cluster_peaks for h in tile_glitch_hits[pk])
        max_djump = max(h[1] for pk in cluster_peaks for h in tile_glitch_hits[pk])
        dur_ms = ((cluster_peaks[-1] - cluster_peaks[0] + 1) / fps) * 1000.0
        for idx_f in range(max(0, cluster_peaks[0] - 1), min(n, cluster_peaks[-1] + 2)):
            covered_flash_frames.add(idx_f)
        raw_events.append({
            "type": "TILE_SCISSOR_GLITCH",
            "severity": round(84.0 + min(10.0, len(tiles) * 2.5), 2),
            "start_frame": cluster_peaks[0],
            "peak_frame": best_pk,
            "end_frame": cluster_peaks[-1],
            "pre_frame": pre,
            "post_frame": post,
            "start_sec": round(frames[cluster_peaks[0]]["t"], 3),
            "peak_sec": round(frames[best_pk]["t"], 3),
            "duration_ms": round(dur_ms, 1),
            "metrics": {
                "tiles_affected": tiles,
                "tile_count": len(tiles),
                "max_tile_luma_drop": round(max_drop, 2),
                "max_tile_dark_jump": round(max_djump, 3),
            },
            "summary": (
                f"TILE_SCISSOR_GLITCH at t={frames[best_pk]['t']:.2f}s ({len(tiles)}/9 tiles {tiles}): "
                f"max tile luma drop={max_drop:.1f}, dark_jump={max_djump:+.2f}"
            ),
        })

    # ------------------------------------------------------------------
    # 3. STROBE_FLICKER (A: Rapid oscillation bursts, B: Triad-rebound transient pops)
    # ------------------------------------------------------------------
    # Mode A: Rapid alternating luminance sign-flips (catches 5-30 Hz scrub strobing & loops)
    impulses: List[Tuple[int, int, float]] = []  # (frame_idx, sign, magnitude)
    for i in range(1, n):
        dy = frames[i]["mean_y"] - frames[i - 1]["mean_y"]
        tile_deltas = [frames[i]["tile_means"][k] - frames[i - 1]["tile_means"][k] for k in range(9)]
        max_td = max(tile_deltas, key=lambda v: abs(v))
        # Prefer whole-frame delta if large, else localized viewport tile delta
        if abs(dy) >= 5.5:
            impulses.append((i, 1 if dy > 0 else -1, abs(dy)))
        elif abs(max_td) >= 15.0:
            # Ensure >= 2 tiles move in the same direction so single-cursor movement doesn't trigger
            sgn = 1 if max_td > 0 else -1
            same_dir = sum(1 for td in tile_deltas if td * sgn >= 10.0)
            if same_dir >= 2:
                impulses.append((i, sgn, abs(max_td) * 0.5))

    # Find bursts where >= 4 alternating impulses (3+ sign reversals) occur within 0.65 s
    burst_window = max(6, int(round(fps * 0.65)))
    max_gap = max(3, int(round(fps * 0.28)))
    idx_imp = 0
    strobe_covered = set()
    while idx_imp < len(impulses):
        seq = [impulses[idx_imp]]
        j = idx_imp + 1
        while j < len(impulses):
            if impulses[j][0] - seq[-1][0] > max_gap:
                break
            if impulses[j][1] != seq[-1][1]:
                seq.append(impulses[j])
            elif impulses[j][2] > seq[-1][2]:
                seq[-1] = impulses[j]
            j += 1
        # Check if any sub-span within burst_window has >= 4 alternating impulses
        if len(seq) >= 4:
            # Trim to dense oscillating core
            a_f = seq[0][0]
            b_f = seq[-1][0]
            span_s = max(1.0 / fps, (b_f - a_f) / fps)
            reversals = len(seq) - 1
            if reversals >= 3 and (b_f - a_f) <= max(burst_window * 2, int(round(fps * 3.0))):
                # Distinguish real same-scene / alternating strobe flicker from intentional rapid
                # playhead scrubbing across genuinely different shots (e.g. bright sky -> dark close-up
                # -> wide scene) by verifying either structural similarity across transitions OR
                # dark/blank oscillation frames!
                step_corrs = [
                    thumb_corr(frames[max(0, seq[k][0] - 1)]["thumb"], frames[seq[k][0]]["thumb"])
                    for k in range(len(seq))
                ]
                step_corrs_sorted = sorted(step_corrs)
                med_corr = step_corrs_sorted[len(step_corrs_sorted) // 2] if step_corrs_sorted else 1.0
                has_dark_dip = any(frames[pt[0]]["dark_ratio"] >= 0.70 for pt in seq)
                if med_corr < 0.72 and not has_dark_dip:
                    idx_imp = j
                    continue
                peak_imp = max(seq, key=lambda x: x[2])
                pre_f = max(0, a_f - 2)
                post_f = min(n - 1, b_f + 2)
                for cf in range(a_f, b_f + 1):
                    strobe_covered.add(cf)
                raw_events.append({
                    "type": "STROBE_FLICKER",
                    "severity": round(88.0 + min(10.0, reversals * 1.2), 2),
                    "start_frame": a_f,
                    "peak_frame": peak_imp[0],
                    "end_frame": b_f,
                    "pre_frame": pre_f,
                    "post_frame": post_f,
                    "start_sec": round(frames[a_f]["t"], 3),
                    "peak_sec": round(frames[peak_imp[0]]["t"], 3),
                    "duration_ms": round(span_s * 1000.0, 1),
                    "metrics": {
                        "mode": "oscillating_burst",
                        "sign_reversals": reversals,
                        "peak_delta_y": round(peak_imp[2], 2),
                        "oscillation_hz": round(reversals / (2.0 * span_s), 2),
                    },
                    "summary": (
                        f"STROBE_FLICKER at t={frames[a_f]['t']:.2f}s..{frames[b_f]['t']:.2f}s "
                        f"({reversals} reversals, ~{reversals / (2.0 * span_s):.1f} Hz, "
                        f"peak dY={peak_imp[2]:.1f})"
                    ),
                })
                idx_imp = j
                continue
        idx_imp += 1

    # Mode B: Transient Triad-Rebound Pops (1..4 frame white flash, gray flash, HDR flash,
    # stale/reordered frame pop, or 1 Hz non-pure-black flicker!)
    max_pop_span = max(2, int(round(fps * 0.09)))  # up to ~90 ms
    i = 2
    while i < n - 2:
        if i in covered_flash_frames or i in strobe_covered:
            i += 1
            continue
        best_hit: Optional[Tuple[int, int, float, float, float]] = None  # (pre, post, min_mad, pp_mad, delta_y)
        for span in range(1, max_pop_span + 1):
            pre = i - 1
            post = i + span
            if post >= n:
                break
            pp_mad = thumb_mad(frames[pre]["thumb"], frames[post]["thumb"])
            if pp_mad > 7.5:
                continue
            # Check worst excursion inside [i .. post-1]
            pk = max(
                range(i, post),
                key=lambda j_: min(
                    thumb_mad(frames[j_]["thumb"], frames[pre]["thumb"]),
                    thumb_mad(frames[j_]["thumb"], frames[post]["thumb"]),
                ),
            )
            if pk in covered_flash_frames or pk in strobe_covered:
                continue
            m_pre = thumb_mad(frames[pk]["thumb"], frames[pre]["thumb"])
            m_post = thumb_mad(frames[pk]["thumb"], frames[post]["thumb"])
            min_exc = min(m_pre, m_post)
            dy_exc = min(
                abs(frames[pk]["mean_y"] - frames[pre]["mean_y"]),
                abs(frames[pk]["mean_y"] - frames[post]["mean_y"]),
            )
            if min_exc >= max(9.5, 2.7 * max(pp_mad, 1.0)) and (dy_exc >= 7.0 or min_exc >= 14.0):
                if best_hit is None or min_exc > best_hit[2]:
                    best_hit = (pre, post, min_exc, pp_mad, dy_exc)
        if best_hit is not None:
            pre, post, min_exc, pp_mad, dy_exc = best_hit
            pk = max(
                range(i, post),
                key=lambda j_: min(
                    thumb_mad(frames[j_]["thumb"], frames[pre]["thumb"]),
                    thumb_mad(frames[j_]["thumb"], frames[post]["thumb"]),
                ),
            )
            dur_ms = ((post - i) / fps) * 1000.0
            raw_events.append({
                "type": "STROBE_FLICKER",
                "severity": round(82.0 + min(12.0, min_exc * 0.4), 2),
                "start_frame": i,
                "peak_frame": pk,
                "end_frame": post - 1,
                "pre_frame": pre,
                "post_frame": post,
                "start_sec": round(frames[i]["t"], 3),
                "peak_sec": round(frames[pk]["t"], 3),
                "duration_ms": round(dur_ms, 1),
                "metrics": {
                    "mode": "triad_rebound_pop",
                    "min_excursion_mad": round(min_exc, 2),
                    "pre_post_mad": round(pp_mad, 2),
                    "luma_excursion": round(dy_exc, 2),
                },
                "summary": (
                    f"STROBE_FLICKER (transient pop) at t={frames[pk]['t']:.2f}s ({dur_ms:.0f}ms): "
                    f"triad MAD={min_exc:.1f} vs pre-post={pp_mad:.1f}, dY={dy_exc:.1f}"
                ),
            })
            i = post + 1
            continue
        i += 1

    # ------------------------------------------------------------------
    # 4. TONE_COLOR_SNAP (HDR <-> Rec.709 / gamma / LUT step on SAME scene)
    # ------------------------------------------------------------------
    step_hold = max(3, int(round(fps * 0.08)))  # Must persist >= ~80 ms so transient flashes don't double-fire
    last_snap_frame = -100
    for i in range(step_hold, n - step_hold - 2):
        if i - last_snap_frame < max(8, int(round(fps * 0.35))):
            continue
        if i in covered_flash_frames or i in strobe_covered:
            continue
        pre = i - 2
        post = i + 2
        if any(idx_ in covered_flash_frames for idx_ in range(pre, post + 1)):
            continue

        # Check stability BEFORE (pre-2..pre) and AFTER (post..post+2) so it's a step, not a smooth fade/pan
        pre_stable = thumb_mad(frames[max(0, pre - 2)]["thumb"], frames[pre]["thumb"]) <= 6.0
        post_stable = thumb_mad(frames[post]["thumb"], frames[min(n - 1, post + 2)]["thumb"]) <= 6.0
        if not (pre_stable and post_stable):
            continue

        corr = thumb_corr(frames[pre]["thumb"], frames[post]["thumb"])
        if corr < 0.87:
            continue

        f_pre, f_post = frames[pre], frames[post]
        if max(f_pre["mean_y"], f_post["mean_y"]) < 20.0:
            continue

        dy = f_post["mean_y"] - f_pre["mean_y"]
        dp95 = f_post["p95_y"] - f_pre["p95_y"]
        dchr = f_post["chroma_sat"] - f_pre["chroma_sat"]

        # Directional coherence across tiles (prevents UI sidebars/popups from triggering!)
        tile_dy = [f_post["tile_means"][k] - f_pre["tile_means"][k] for k in range(9)]
        tile_dp95 = [f_post["tile_p95s"][k] - f_pre["tile_p95s"][k] for k in range(9)]
        pos_y = sum(1 for d in tile_dy if d >= 5.5)
        neg_y = sum(1 for d in tile_dy if d <= -5.5)
        pos_p95 = sum(1 for d in tile_dp95 if d >= 10.0)
        neg_p95 = sum(1 for d in tile_dp95 if d <= -10.0)
        coherent_y = max(pos_y, neg_y) >= 5
        coherent_p95 = max(pos_p95, neg_p95) >= 5

        luma_snap = abs(dy) >= 10.5 and coherent_y
        highlight_snap = abs(dp95) >= 18.0 and (coherent_p95 or coherent_y)
        chroma_snap = abs(dchr) >= 6.5 and corr >= 0.90 and (abs(dy) >= 4.0 or abs(dp95) >= 8.0 or abs(dchr) >= 9.0)

        if luma_snap or highlight_snap or chroma_snap:
            # Verify persistence across hold window
            hold_end = min(n - 1, post + step_hold)
            still_shifted = (
                abs(frames[hold_end]["mean_y"] - f_pre["mean_y"]) >= abs(dy) * 0.60
                if luma_snap
                else (
                    abs(frames[hold_end]["p95_y"] - f_pre["p95_y"]) >= abs(dp95) * 0.60
                    if highlight_snap
                    else abs(frames[hold_end]["chroma_sat"] - f_pre["chroma_sat"]) >= abs(dchr) * 0.60
                )
            )
            if not still_shifted:
                continue
            last_snap_frame = i
            raw_events.append({
                "type": "TONE_COLOR_SNAP",
                "severity": round(86.0 + min(10.0, (abs(dy) + abs(dp95) * 0.5 + abs(dchr)) / 5.0), 2),
                "start_frame": i - 1,
                "peak_frame": post,
                "end_frame": post,
                "pre_frame": pre,
                "post_frame": min(n - 1, post + 2),
                "start_sec": round(frames[i]["t"], 3),
                "peak_sec": round(f_post["t"], 3),
                "duration_ms": round((4 / fps) * 1000.0, 1),
                "metrics": {
                    "structural_corr": round(corr, 4),
                    "delta_mean_y": round(dy, 2),
                    "delta_p95_y": round(dp95, 2),
                    "delta_chroma_sat": round(dchr, 2),
                    "coherent_tiles_y": max(pos_y, neg_y),
                },
                "summary": (
                    f"TONE_COLOR_SNAP at t={frames[i]['t']:.2f}s (corr={corr:.3f}, same scene): "
                    f"dMeanY={dy:+.1f}, dP95={dp95:+.1f}, dChroma={dchr:+.1f}"
                ),
            })

    # Mode B: Transient Triad Tone-Color Pop (1..12 frames / 16..220 ms) — catches brief Play-click /
    # Pause-click HDR -> Rec.709 -> HDR flickers that rebound BEFORE the 80 ms step hold!
    max_tone_pop_span = max(3, int(round(fps * 0.24)))
    t_idx = 2
    while t_idx < n - 3:
        if t_idx in covered_flash_frames or t_idx in strobe_covered:
            t_idx += 1
            continue
        best_tone_pop = None
        for span in range(1, max_tone_pop_span + 1):
            pre = t_idx - 1
            post = t_idx + span
            if post >= n:
                break
            if thumb_mad(frames[pre]["thumb"], frames[post]["thumb"]) > 6.5:
                continue
            corr_pp = thumb_corr(frames[pre]["thumb"], frames[post]["thumb"])
            if corr_pp < 0.90:
                continue
            f_pre, f_post = frames[pre], frames[post]
            if max(f_pre["mean_y"], f_post["mean_y"]) < 20.0:
                continue
            # Check worst tone deviation inside [t_idx .. post-1] while scene structure stays identical
            for pk in range(t_idx, post):
                if pk in covered_flash_frames or pk in strobe_covered:
                    continue
                corr_pk = thumb_corr(f_pre["thumb"], frames[pk]["thumb"])
                if corr_pk < 0.85:
                    continue
                dy_pre = frames[pk]["mean_y"] - f_pre["mean_y"]
                dy_post = frames[pk]["mean_y"] - f_post["mean_y"]
                dp95_pre = frames[pk]["p95_y"] - f_pre["p95_y"]
                dp95_post = frames[pk]["p95_y"] - f_post["p95_y"]
                dchr_pre = frames[pk]["chroma_sat"] - f_pre["chroma_sat"]
                dchr_post = frames[pk]["chroma_sat"] - f_post["chroma_sat"]
                # Must depart from BOTH pre and post in the same direction (true pop & rebound!)
                same_dir_y = (dy_pre * dy_post > 0) and min(abs(dy_pre), abs(dy_post)) >= 7.5
                same_dir_p95 = (dp95_pre * dp95_post > 0) and min(abs(dp95_pre), abs(dp95_post)) >= 16.0
                same_dir_chr = (dchr_pre * dchr_post > 0) and min(abs(dchr_pre), abs(dchr_post)) >= 6.0
                if not (same_dir_y or same_dir_p95 or same_dir_chr):
                    continue
                tile_dy = [frames[pk]["tile_means"][k] - f_pre["tile_means"][k] for k in range(9)]
                tile_dp95 = [frames[pk]["tile_p95s"][k] - f_pre["tile_p95s"][k] for k in range(9)]
                coh_y = max(sum(1 for d in tile_dy if d >= 4.5), sum(1 for d in tile_dy if d <= -4.5)) >= 5
                coh_p95 = max(sum(1 for d in tile_dp95 if d >= 9.0), sum(1 for d in tile_dp95 if d <= -9.0)) >= 5
                if (same_dir_y and coh_y) or (same_dir_p95 and (coh_p95 or coh_y)) or (same_dir_chr and corr_pk >= 0.90):
                    score = abs(dy_pre) + abs(dp95_pre) * 0.5 + abs(dchr_pre)
                    if best_tone_pop is None or score > best_tone_pop[0]:
                        best_tone_pop = (score, pre, pk, post, corr_pk, dy_pre, dp95_pre, dchr_pre)
        if best_tone_pop is not None:
            _, pre, pk, post, corr_pk, dy_pre, dp95_pre, dchr_pre = best_tone_pop
            dur_ms = ((post - t_idx) / fps) * 1000.0
            for cf in range(t_idx, post):
                strobe_covered.add(cf)
            raw_events.append({
                "type": "TONE_COLOR_SNAP",
                "severity": round(87.0 + min(10.0, (abs(dy_pre) + abs(dp95_pre) * 0.5) / 5.0), 2),
                "start_frame": t_idx,
                "peak_frame": pk,
                "end_frame": post - 1,
                "pre_frame": pre,
                "post_frame": post,
                "start_sec": round(frames[t_idx]["t"], 3),
                "peak_sec": round(frames[pk]["t"], 3),
                "duration_ms": round(dur_ms, 1),
                "metrics": {
                    "mode": "transient_tone_pop",
                    "structural_corr": round(corr_pk, 4),
                    "delta_mean_y": round(dy_pre, 2),
                    "delta_p95_y": round(dp95_pre, 2),
                    "delta_chroma_sat": round(dchr_pre, 2),
                },
                "summary": (
                    f"TONE_COLOR_SNAP (transient {dur_ms:.0f}ms HDR/SDR pop) at t={frames[pk]['t']:.2f}s "
                    f"(corr={corr_pk:.3f}): dMeanY={dy_pre:+.1f}, dP95={dp95_pre:+.1f}, dChroma={dchr_pre:+.1f}"
                ),
            })
            t_idx = post + 1
            continue
        t_idx += 1

    # ------------------------------------------------------------------
    # 5. FREEZE_STALL (Optional: --expect-motion)
    # ------------------------------------------------------------------
    if expect_motion and n >= 10:
        f2f_mad = [0.0] + [thumb_mad(frames[k - 1]["thumb"], frames[k]["thumb"]) for k in range(1, n)]
        moving_indices = [k for k in range(1, n) if f2f_mad[k] >= 0.45]
        min_freeze_frames = max(4, int(round(fps * (max_freeze_ms / 1000.0))))
        if not moving_indices:
            # Entire video is completely frozen when motion was expected
            mid = n // 2
            raw_events.append({
                "type": "FREEZE_STALL",
                "severity": 90.0,
                "start_frame": 0,
                "peak_frame": mid,
                "end_frame": n - 1,
                "pre_frame": 0,
                "post_frame": n - 1,
                "start_sec": round(frames[0]["t"], 3),
                "peak_sec": round(frames[mid]["t"], 3),
                "duration_ms": round((n / fps) * 1000.0, 1),
                "metrics": {"max_f2f_mad": round(max(f2f_mad), 3), "entire_clip_frozen": True},
                "summary": f"FREEZE_STALL: entire clip static ({n} frames / {(n / fps):.2f}s) while motion expected",
            })
        else:
            first_move = moving_indices[0]
            last_move = moving_indices[-1]
            k = first_move
            while k <= last_move:
                if f2f_mad[k] >= 0.40:
                    k += 1
                    continue
                a = k
                while k <= last_move and f2f_mad[k] < 0.40:
                    k += 1
                b = k - 1
                run_len = b - a + 1
                if run_len >= min_freeze_frames:
                    dur_ms = (run_len / fps) * 1000.0
                    mid = (a + b) // 2
                    raw_events.append({
                        "type": "FREEZE_STALL",
                        "severity": round(75.0 + min(15.0, dur_ms / 100.0), 2),
                        "start_frame": a,
                        "peak_frame": mid,
                        "end_frame": b,
                        "pre_frame": max(0, a - 2),
                        "post_frame": min(n - 1, b + 2),
                        "start_sec": round(frames[a]["t"], 3),
                        "peak_sec": round(frames[mid]["t"], 3),
                        "duration_ms": round(dur_ms, 1),
                        "metrics": {"frozen_frames": run_len, "duration_ms": round(dur_ms, 1)},
                        "summary": f"FREEZE_STALL at t={frames[a]['t']:.2f}s..{frames[b]['t']:.2f}s ({dur_ms:.0f}ms, {run_len} dup frames)",
                    })

    # Sort chronologically and assign IDs
    raw_events.sort(key=lambda e: (e["start_frame"], -e["severity"]))
    for idx_e, ev in enumerate(raw_events, start=1):
        ev["id"] = f"ANOM-{idx_e:03d}"
    return raw_events


def render_frames_subset(
    video_path: str,
    ffmpeg_path: str,
    fps: float,
    roi: Optional[Tuple[float, float, float, float]],
    frame_indices: List[int],
    temp_dir: str,
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
    panel_w: int = 480,
    panel_h: int = 270,
) -> Dict[int, str]:
    """Extract exact unique CFR frame indices as PNGs via one single ffmpeg pass."""
    unique_sorted = sorted(set(i for i in frame_indices if i >= 0))
    if not unique_sorted:
        return {}
    select_expr = "+".join(f"eq(n\\,{i})" for i in unique_sorted)
    vf_prefix = build_vf_prefix(fps, roi)
    vf = (
        f"{vf_prefix},"
        f"select='{select_expr}',"
        f"scale={panel_w}:{panel_h}:force_original_aspect_ratio=decrease,"
        f"pad={panel_w}:{panel_h}:(ow-iw)/2:(oh-ih)/2:color=#101318"
    )
    out_pattern = os.path.join(temp_dir, "f_%05d.png")
    cmd: List[str] = [ffmpeg_path, "-v", "error", "-nostdin"]
    if start_sec is not None and start_sec > 0:
        cmd.extend(["-ss", f"{start_sec:.4f}"])
    cmd.extend(["-i", video_path])
    if end_sec is not None and end_sec > 0:
        if start_sec is not None and start_sec > 0:
            cmd.extend(["-t", f"{max(0.05, end_sec - start_sec):.4f}"])
        else:
            cmd.extend(["-t", f"{end_sec:.4f}"])
    cmd.extend(["-vf", vf, "-vsync", "0", out_pattern])
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg frame extract failed: {res.stderr.strip()}")

    mapping: Dict[int, str] = {}
    for seq_i, fidx in enumerate(unique_sorted, start=1):
        p = os.path.join(temp_dir, f"f_{seq_i:05d}.png")
        if os.path.isfile(p):
            mapping[fidx] = p
    return mapping


def render_contact_sheets(
    video_path: str,
    ffmpeg_path: str,
    fps: float,
    roi: Optional[Tuple[float, float, float, float]],
    total_frames: int,
    anomalies: List[Dict[str, Any]],
    out_dir: str,
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
    max_anomaly_rows: int = 8,
) -> Tuple[Optional[str], Optional[str]]:
    """Build keyframes_contact_sheet.png (3x2) and anomalies_contact_sheet.png (3-up BEFORE|GLITCH|AFTER)."""
    if total_frames < 2:
        return None, None

    # 6 representative keyframes across the clip
    kf_fracs = [0.05, 0.23, 0.41, 0.59, 0.77, 0.95]
    kf_indices = [min(total_frames - 1, max(0, int(round(f * (total_frames - 1))))) for f in kf_fracs]

    # Pick top diverse anomalies (highest severity first, spread across time)
    selected_anoms: List[Dict[str, Any]] = []
    if anomalies:
        ranked = sorted(anomalies, key=lambda e: (-e["severity"], e["start_frame"]))
        for ev in ranked:
            if len(selected_anoms) >= max_anomaly_rows:
                break
            # Avoid picking two rows within 4 frames of each other if we have plenty
            if any(abs(ev["peak_frame"] - s["peak_frame"]) <= 4 for s in selected_anoms):
                continue
            selected_anoms.append(ev)
        selected_anoms.sort(key=lambda e: e["start_frame"])

    needed: List[int] = list(kf_indices)
    for ev in selected_anoms:
        needed.extend([ev["pre_frame"], ev["peak_frame"], ev["post_frame"]])

    kf_sheet_path: Optional[str] = None
    anom_sheet_path: Optional[str] = None

    with tempfile.TemporaryDirectory(prefix="rwqa_sheet_") as tmp:
        fmap = render_frames_subset(
            video_path, ffmpeg_path, fps, roi, needed, tmp,
            start_sec=start_sec, end_sec=end_sec,
        )

        # 1. Keyframes 3x2 sheet
        kf_files = [fmap[i] for i in kf_indices if i in fmap]
        if len(kf_files) == 6:
            kf_sheet_path = os.path.join(out_dir, "keyframes_contact_sheet.png")
            cmd = [ffmpeg_path, "-y", "-v", "error"]
            for p in kf_files:
                cmd.extend(["-i", p])
            fc = (
                "[0:v]drawbox=x=0:y=0:w=iw:h=ih:color=#334155@0.9:t=2,pad=iw+6:ih+6:3:3:color=#0b0e14[k0];"
                "[1:v]drawbox=x=0:y=0:w=iw:h=ih:color=#334155@0.9:t=2,pad=iw+6:ih+6:3:3:color=#0b0e14[k1];"
                "[2:v]drawbox=x=0:y=0:w=iw:h=ih:color=#334155@0.9:t=2,pad=iw+6:ih+6:3:3:color=#0b0e14[k2];"
                "[3:v]drawbox=x=0:y=0:w=iw:h=ih:color=#334155@0.9:t=2,pad=iw+6:ih+6:3:3:color=#0b0e14[k3];"
                "[4:v]drawbox=x=0:y=0:w=iw:h=ih:color=#334155@0.9:t=2,pad=iw+6:ih+6:3:3:color=#0b0e14[k4];"
                "[5:v]drawbox=x=0:y=0:w=iw:h=ih:color=#334155@0.9:t=2,pad=iw+6:ih+6:3:3:color=#0b0e14[k5];"
                "[k0][k1][k2]hstack=inputs=3[r0];"
                "[k3][k4][k5]hstack=inputs=3[r1];"
                "[r0][r1]vstack=inputs=2[out]"
            )
            cmd.extend(["-filter_complex", fc, "-map", "[out]", "-frames:v", "1", kf_sheet_path])
            subprocess.run(cmd, check=True, capture_output=True)

        # 2. 3-up Anomalies Sheet: [BLUE=BEFORE | RED=GLITCH | GREEN=AFTER]
        valid_rows = [
            ev for ev in selected_anoms
            if ev["pre_frame"] in fmap and ev["peak_frame"] in fmap and ev["post_frame"] in fmap
        ]
        if valid_rows:
            anom_sheet_path = os.path.join(out_dir, "anomalies_contact_sheet.png")
            cmd = [ffmpeg_path, "-y", "-v", "error"]
            filter_parts: List[str] = []
            row_labels: List[str] = []
            in_idx = 0
            for r_idx, ev in enumerate(valid_rows):
                for col, (fkey, color, thick) in enumerate([
                    ("pre_frame", "#38bdf8@0.9", 3),
                    ("peak_frame", "#ef4444@1.0", 6),
                    ("post_frame", "#22c55e@0.9", 3),
                ]):
                    cmd.extend(["-i", fmap[ev[fkey]]])
                    filter_parts.append(
                        f"[{in_idx}:v]drawbox=x=0:y=0:w=iw:h=ih:color={color}:t={thick},"
                        f"pad=iw+8:ih+8:4:4:color=#0b0e14[p{r_idx}_{col}]"
                    )
                    in_idx += 1
                filter_parts.append(f"[p{r_idx}_0][p{r_idx}_1][p{r_idx}_2]hstack=inputs=3[row{r_idx}]")
                row_labels.append(f"[row{r_idx}]")
            if len(row_labels) == 1:
                fc = ";".join(filter_parts) + ";[row0]copy[out]"
            else:
                fc = ";".join(filter_parts) + f";{''.join(row_labels)}vstack=inputs={len(row_labels)}[out]"
            cmd.extend(["-filter_complex", fc, "-map", "[out]", "-frames:v", "1", anom_sheet_path])
            subprocess.run(cmd, check=True, capture_output=True)

    return kf_sheet_path, anom_sheet_path


def write_markdown_report(report: Dict[str, Any], md_path: str) -> None:
    lines = [
        f"# Temporal Video Audit Report — `{report['verdict']}`",
        "",
        f"- **Input:** `{report['video']}`",
        f"- **Analysis FPS / Frames:** `{report['analysis_fps']} fps` · `{report['total_frames']}` frames (`{report['duration_sec']:.2f}s`)",
        f"- **ROI:** `{report['roi'] or 'full-frame'}` · **Expect Motion:** `{report['expect_motion']}`",
        f"- **Anomalies Detected:** `{report['anomaly_count']}`",
        "",
        "## Detector Counts",
        "",
        "| Detector | Count |",
        "| :--- | ---: |",
    ]
    for k, v in report["counts_by_type"].items():
        lines.append(f"| `{k}` | {v} |")
    lines.append("")
    if report["anomalies"]:
        lines.extend([
            "## Detected Anomalies",
            "",
            "| ID | Type | Time (s) | Duration (ms) | Pre / Peak / Post Frames | Summary |",
            "| :--- | :--- | ---: | ---: | :--- | :--- |",
        ])
        for ev in report["anomalies"]:
            lines.append(
                f"| `{ev['id']}` | `{ev['type']}` | `{ev['peak_sec']:.3f}` | `{ev['duration_ms']:.0f}` | "
                f"`{ev['pre_frame']} / {ev['peak_frame']} / {ev['post_frame']}` | {ev['summary']} |"
            )
        lines.append("")
        if report.get("anomalies_contact_sheet"):
            lines.append(
                f"**3-Up Anomaly Contact Sheet** (`Blue = BEFORE`, `Red = GLITCH`, `Green = AFTER`): "
                f"`{report['anomalies_contact_sheet']}`"
            )
    else:
        lines.append("Zero temporal glitches detected across 100% of analyzed frames.")
    if report.get("keyframes_contact_sheet"):
        lines.append(f"\n**Keyframes Summary Sheet:** `{report['keyframes_contact_sheet']}`")
    Path(md_path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def audit_video(
    video_path: str,
    out_dir: str,
    ffmpeg_path: str,
    ffprobe_path: Optional[str],
    fps_override: Optional[float] = None,
    roi: Optional[Tuple[float, float, float, float]] = None,
    expect_motion: bool = False,
    max_freeze_ms: float = 400.0,
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
    max_sheet_rows: int = 8,
) -> Dict[str, Any]:
    os.makedirs(out_dir, exist_ok=True)
    meta = probe_video(video_path, ffprobe_path, ffmpeg_path)
    fps = fps_override if fps_override else min(60.0, max(15.0, float(meta.get("source_fps") or 30.0)))

    frames = extract_frame_metrics(
        video_path=video_path,
        ffmpeg_path=ffmpeg_path,
        fps=fps,
        roi=roi,
        start_sec=start_sec,
        end_sec=end_sec,
    )
    anomalies = detect_anomalies(
        frames=frames,
        fps=fps,
        expect_motion=expect_motion,
        max_freeze_ms=max_freeze_ms,
    )
    kf_sheet, anom_sheet = render_contact_sheets(
        video_path=video_path,
        ffmpeg_path=ffmpeg_path,
        fps=fps,
        roi=roi,
        total_frames=len(frames),
        anomalies=anomalies,
        out_dir=out_dir,
        start_sec=start_sec,
        end_sec=end_sec,
        max_anomaly_rows=max_sheet_rows,
    )

    all_types = [
        "BLACK_FLASH",
        "TILE_SCISSOR_GLITCH",
        "STROBE_FLICKER",
        "VIEWPORT_DRAG_BLACKOUT",
        "TONE_COLOR_SNAP",
        "FREEZE_STALL",
    ]
    counts_by_type = {t: sum(1 for e in anomalies if e["type"] == t) for t in all_types}
    mean_y_vals = [f["mean_y"] for f in frames] or [0.0]

    report: Dict[str, Any] = {
        "schema_version": 1,
        "video": os.path.abspath(video_path),
        "source_meta": meta,
        "analysis_fps": round(fps, 3),
        "roi": list(roi) if roi else None,
        "expect_motion": expect_motion,
        "total_frames": len(frames),
        "duration_sec": round(len(frames) / fps, 3) if fps > 0 else 0.0,
        "luma_summary": {
            "min_mean_y": round(min(mean_y_vals), 2),
            "median_mean_y": round(sorted(mean_y_vals)[len(mean_y_vals) // 2], 2),
            "max_mean_y": round(max(mean_y_vals), 2),
        },
        "verdict": "PASS" if len(anomalies) == 0 else "FAIL",
        "anomaly_count": len(anomalies),
        "counts_by_type": counts_by_type,
        "anomalies": anomalies,
        "keyframes_contact_sheet": os.path.abspath(kf_sheet) if kf_sheet else None,
        "anomalies_contact_sheet": os.path.abspath(anom_sheet) if anom_sheet else None,
    }

    json_path = os.path.join(out_dir, "audit.json")
    md_path = os.path.join(out_dir, "audit.md")
    Path(json_path).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    write_markdown_report(report, md_path)
    return report


def run_self_test(ffmpeg_path: str, ffprobe_path: Optional[str]) -> int:
    """Synthesize clean + 5 injected-glitch test videos and verify 100% precision & recall."""
    print(f"[self-test] Using ffmpeg: {ffmpeg_path}")
    with tempfile.TemporaryDirectory(prefix="rwqa_selftest_") as tmp:
        def gen(name: str, vf: str, dur: float = 3.0) -> str:
            out = os.path.join(tmp, f"{name}.mp4")
            cmd = [
                ffmpeg_path, "-y", "-v", "error",
                "-f", "lavfi", "-i", f"testsrc2=size=320x180:rate=30:duration={dur}",
                "-vf", vf,
                "-c:v", "mpeg4", "-q:v", "2", "-pix_fmt", "yuv420p",
                out,
            ]
            subprocess.run(cmd, check=True, capture_output=True)
            return out

        cases = [
            (
                "clean_moving",
                "format=yuv420p",
                True,
                set(),
                True,
            ),
            (
                "black_flash_2f",
                "drawbox=x=0:y=0:w=iw:h=ih:color=black@1.0:t=fill:enable='between(n,40,41)'",
                False,
                {"BLACK_FLASH"},
                False,
            ),
            (
                "tile_scissor_2f",
                "drawbox=x=0:y=0:w=iw*0.42:h=ih*0.45:color=black@1.0:t=fill:enable='between(n,45,46)'",
                False,
                {"TILE_SCISSOR_GLITCH"},
                False,
            ),
            (
                "viewport_drag_blackout_600ms",
                "drawbox=x=iw*0.1:y=ih*0.1:w=iw*0.8:h=ih*0.8:color=black@1.0:t=fill:enable='between(n,35,53)'",
                False,
                {"VIEWPORT_DRAG_BLACKOUT"},
                False,
            ),
            (
                "strobe_flicker",
                "lutyuv=y='val*0.50':enable='eq(n,30)+eq(n,32)+eq(n,34)+eq(n,36)+eq(n,38)'",
                False,
                {"STROBE_FLICKER"},
                False,
            ),
            (
                "tone_color_snap_hdr_to_709",
                "lutyuv=y='val*0.62':u='128+(val-128)*0.50':v='128+(val-128)*0.50':enable='gte(n,45)'",
                False,
                {"TONE_COLOR_SNAP"},
                False,
            ),
            (
                "freeze_stall_700ms",
                "setpts=PTS",
                True,
                {"FREEZE_STALL"},
                False,
            ),
        ]

        failures: List[str] = []
        for name, vf, expect_motion, expected_types, expect_pass in cases:
            if name == "freeze_stall_700ms":
                # Hold a single static frame for 0.8s in the middle of moving video
                vid = os.path.join(tmp, f"{name}.mp4")
                fc = (
                    "[0:v]trim=start_frame=0:end_frame=30,setpts=PTS-STARTPTS[a];"
                    "[0:v]trim=start_frame=30:end_frame=31,loop=loop=23:size=1:start=0,setpts=PTS-STARTPTS[b];"
                    "[0:v]trim=start_frame=31:end_frame=65,setpts=PTS-STARTPTS[c];"
                    "[a][b][c]concat=n=3:v=1:a=0,format=yuv420p[out]"
                )
                subprocess.run(
                    [
                        ffmpeg_path, "-y", "-v", "error",
                        "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=3.0",
                        "-filter_complex", fc, "-map", "[out]",
                        "-c:v", "mpeg4", "-q:v", "2", "-pix_fmt", "yuv420p", vid,
                    ],
                    check=True,
                    capture_output=True,
                )
            else:
                vid = gen(name, vf)
            out_dir = os.path.join(tmp, f"audit_{name}")
            rep = audit_video(
                vid, out_dir, ffmpeg_path, ffprobe_path,
                fps_override=30.0, expect_motion=expect_motion,
            )
            found_types = {e["type"] for e in rep["anomalies"]}
            if expect_pass:
                ok = rep["verdict"] == "PASS" and rep["anomaly_count"] == 0
            else:
                ok = rep["verdict"] == "FAIL" and expected_types.issubset(found_types)
                if ok and not rep.get("anomalies_contact_sheet"):
                    ok = False
            status = "PASS" if ok else "FAIL"
            print(
                f"  [{status}] {name:30s} verdict={rep['verdict']:4s} "
                f"anomalies={rep['anomaly_count']} types={sorted(found_types)}"
            )
            if not ok:
                failures.append(f"{name}: expected pass={expect_pass} types={sorted(expected_types)}, got {rep['verdict']} {sorted(found_types)}")

        if failures:
            print("[self-test] FAILED:")
            for f in failures:
                print(f"  - {f}")
            return 1
        print("[self-test] ALL 7 SYNTHETIC CASES PASSED (100% recall across all 6 detectors, 0 false positives).")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Zero-dependency frame-by-frame temporal glitch auditor for real-world QA."
    )
    parser.add_argument("video", nargs="?", help="Path to screen/window recording (.mov, .mp4, .webm)")
    parser.add_argument("--out-dir", help="Directory to write audit.json, audit.md, and contact sheets")
    parser.add_argument("--fps", type=float, default=None, help="Analysis CFR fps (default: source fps capped at 60)")
    parser.add_argument("--roi", default=None, help="Normalized crop region x,y,w,h in [0,1] (e.g. 0.15,0.12,0.70,0.72)")
    parser.add_argument("--start-sec", type=float, default=None, help="Optional trim start in seconds")
    parser.add_argument("--end-sec", type=float, default=None, help="Optional trim end in seconds")
    parser.add_argument("--expect-motion", action="store_true", help="Enable FREEZE_STALL detection during active motion")
    parser.add_argument("--max-freeze-ms", type=float, default=400.0, help="Max duplicate-frame freeze before FREEZE_STALL (default: 400)")
    parser.add_argument("--max-sheet-rows", type=int, default=8, help="Max 3-up rows in anomalies_contact_sheet.png")
    parser.add_argument("--ffmpeg", default=None, help="Explicit path to ffmpeg binary")
    parser.add_argument("--self-test", action="store_true", help="Run built-in synthetic precision/recall verification")
    args = parser.parse_args()

    try:
        ffmpeg_path, ffprobe_path = find_ffmpeg(args.ffmpeg)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.self_test:
        return run_self_test(ffmpeg_path, ffprobe_path)

    if not args.video:
        parser.error("video path is required unless --self-test is passed")
    if not os.path.isfile(args.video):
        print(f"ERROR: Video not found: {args.video}", file=sys.stderr)
        return 1

    out_dir = args.out_dir or os.path.join(os.path.dirname(os.path.abspath(args.video)), "temporal_audit")
    try:
        roi = parse_roi(args.roi)
        rep = audit_video(
            video_path=args.video,
            out_dir=out_dir,
            ffmpeg_path=ffmpeg_path,
            ffprobe_path=ffprobe_path,
            fps_override=args.fps,
            roi=roi,
            expect_motion=args.expect_motion,
            max_freeze_ms=args.max_freeze_ms,
            start_sec=args.start_sec,
            end_sec=args.end_sec,
            max_sheet_rows=args.max_sheet_rows,
        )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(
        f"[temporal-video-audit] {rep['verdict']} | frames={rep['total_frames']} "
        f"@ {rep['analysis_fps']}fps ({rep['duration_sec']:.2f}s) | anomalies={rep['anomaly_count']}"
    )
    for k, v in rep["counts_by_type"].items():
        if v:
            print(f"  - {k}: {v}")
    if rep["anomalies"]:
        print(f"  Contact sheet: {rep['anomalies_contact_sheet']}")
    print(f"  Report JSON  : {os.path.join(out_dir, 'audit.json')}")
    return 0 if rep["verdict"] == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
