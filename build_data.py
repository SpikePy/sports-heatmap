#!/usr/bin/env python3
"""Preprocess Garmin GPX files into a compact JSON dataset for the heatmap website."""

import argparse
from datetime import datetime
import json
import math
import os
import re
import time
from pathlib import Path


def default_data_path(subpath: str, fallback: str) -> Path:
    data_dir = os.environ.get("DATA_DIR")
    return Path(data_dir) / subpath if data_dir else Path(fallback)


GPX_DIR = default_data_path("gpx", "gpx")
OUT_FILE = default_data_path("tracks.json", "site/data/tracks.json")

CATEGORY_MAP = {
    "cycling": "biking",
    "road_biking": "biking",
    "mountain_biking": "biking",
    "gravel_cycling": "biking",
    "running": "running",
    "hiking": "hiking",
    "walking": "walking",
    "mountaineering": "mountaineering",
    "inline_skating": "inline_skating",
    "open_water_swimming": "swimming",
    "other": "other",
}

TRKSEG_RE = re.compile(r"<trkseg>(.*?)</trkseg>", re.DOTALL)
TRKPT_BLOCK_RE = re.compile(
    r'<trkpt\s+lat="([^"]+)"\s+lon="([^"]+)"[^>]*>(.*?)</trkpt>', re.DOTALL
)
TRKPT_SELF_RE = re.compile(r'<trkpt\s+lat="([^"]+)"\s+lon="([^"]+)"[^>]*/\s*>')
NAME_RE = re.compile(r"<trk>.*?<name>([^<]+)</name>", re.DOTALL)
TIME_RE = re.compile(r"<time>([^<]+)</time>")
FILENAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(.+)_(\d+)\.gpx$")

# Split a track into separate segments when paused and moved, or on large GPS jumps
PAUSE_GAP_SEC = 60.0
PAUSE_MOVE_KM = 0.08   # 80 m displacement after >=60s pause
MAX_STEP_KM = 0.50     # 500 m single-step jump regardless of time gap


def parse_timestamp(ts_str: str) -> float | None:
    try:
        return datetime.fromisoformat(ts_str.strip().replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def extract_segments(text: str) -> list[list[tuple[float, float]]]:
    """Parse GPX track segments and split across pause/teleport jumps."""
    seg_blocks = TRKSEG_RE.findall(text) or [text]
    segments: list[list[tuple[float, float]]] = []

    for block in seg_blocks:
        pts_with_time: list[tuple[float, float, float | None]] = []
        for lat_s, lon_s, body in TRKPT_BLOCK_RE.findall(block):
            tm = TIME_RE.search(body)
            ts = parse_timestamp(tm.group(1)) if tm else None
            pts_with_time.append((float(lat_s), float(lon_s), ts))

        if not pts_with_time:
            for lat_s, lon_s in TRKPT_SELF_RE.findall(block):
                pts_with_time.append((float(lat_s), float(lon_s), None))

        if len(pts_with_time) < 2:
            continue

        cur: list[tuple[float, float]] = [(pts_with_time[0][0], pts_with_time[0][1])]
        prev_lat, prev_lon, prev_ts = pts_with_time[0]

        for lat, lon, ts in pts_with_time[1:]:
            dist_km = haversine_km(prev_lat, prev_lon, lat, lon)
            dt = (ts - prev_ts) if (ts is not None and prev_ts is not None) else None
            is_pause_jump = dt is not None and dt >= PAUSE_GAP_SEC and dist_km >= PAUSE_MOVE_KM
            is_big_jump = dist_km >= MAX_STEP_KM

            if is_pause_jump or is_big_jump:
                if len(cur) >= 2:
                    segments.append(cur)
                cur = [(lat, lon)]
            else:
                cur.append((lat, lon))

            prev_lat, prev_lon, prev_ts = lat, lon, ts

        if len(cur) >= 2:
            segments.append(cur)

    return segments


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def perp_dist_sq(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx = bx - ax
    dy = by - ay
    if dx == 0.0 and dy == 0.0:
        return (px - ax) ** 2 + (py - ay) ** 2
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    cx = ax + t * dx
    cy = ay + t * dy
    return (px - cx) ** 2 + (py - cy) ** 2


def douglas_peucker(pts: list[tuple[float, float]], eps_deg: float) -> list[tuple[float, float]]:
    """Iterative Douglas-Peucker simplification in degree space."""
    n = len(pts)
    if n <= 2:
        return pts
    eps_sq = eps_deg * eps_deg
    keep = bytearray(n)
    keep[0] = 1
    keep[n - 1] = 1
    stack = [(0, n - 1)]

    while stack:
        start, end = stack.pop()
        if end <= start + 1:
            continue
        ax, ay = pts[start]
        bx, by = pts[end]
        max_d = -1.0
        idx = -1
        for i in range(start + 1, end):
            d = perp_dist_sq(pts[i][0], pts[i][1], ax, ay, bx, by)
            if d > max_d:
                max_d = d
                idx = i
        if max_d > eps_sq and idx != -1:
            keep[idx] = 1
            stack.append((start, idx))
            stack.append((idx, end))

    return [pts[i] for i in range(n) if keep[i]]


def process_gpx(path: Path) -> dict | None:
    m = FILENAME_RE.match(path.name)
    if not m:
        return None
    date_str, raw_type, activity_id = m.groups()
    category = CATEGORY_MAP.get(raw_type, "other")

    text = path.read_text(encoding="utf-8", errors="ignore")
    raw_segments = extract_segments(text)
    if not raw_segments:
        return None

    name_m = NAME_RE.search(text)
    name = name_m.group(1).strip() if name_m else f"{raw_type.replace('_', ' ').title()} ({date_str})"
    time_m = TIME_RE.search(text)
    start_time = time_m.group(1).strip() if time_m else f"{date_str}T00:00:00Z"

    # Compute total distance within each continuous segment (excluding pause jumps)
    dist_km = 0.0
    simp_segments: list[list[list[float]]] = []
    min_lat, min_lon = 90.0, 180.0
    max_lat, max_lon = -90.0, -180.0

    for seg in raw_segments:
        for i in range(1, len(seg)):
            dist_km += haversine_km(seg[i - 1][0], seg[i - 1][1], seg[i][0], seg[i][1])

        # Simplify to ~12m tolerance (0.00011 deg ~ 12m)
        simp = douglas_peucker(seg, 0.00011)
        if len(simp) < 2:
            continue
        for lat, lon in simp:
            if lat < min_lat:
                min_lat = lat
            if lat > max_lat:
                max_lat = lat
            if lon < min_lon:
                min_lon = lon
            if lon > max_lon:
                max_lon = lon
        # Round to 5 decimal places (~1.1m precision)
        simp_segments.append([[round(lat, 5), round(lon, 5)] for lat, lon in simp])

    if not simp_segments:
        return None

    return {
        "id": activity_id,
        "date": date_str,
        "time": start_time,
        "name": name,
        "category": category,
        "subtype": raw_type,
        "distance_km": round(dist_km, 2),
        "bbox": [round(min_lat, 5), round(min_lon, 5), round(max_lat, 5), round(max_lon, 5)],
        "segments": simp_segments,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Preprocess Garmin GPX files into a compact JSON dataset."
    )
    parser.add_argument(
        "--gpx-dir",
        type=Path,
        default=GPX_DIR,
        help="Directory containing .gpx files (default: $DATA_DIR/gpx or ./gpx)",
    )
    parser.add_argument(
        "--out-file",
        type=Path,
        default=OUT_FILE,
        help="Output tracks JSON path (default: $DATA_DIR/tracks.json or ./site/data/tracks.json)",
    )
    args = parser.parse_args()

    t0 = time.time()
    files = sorted(args.gpx_dir.glob("*.gpx"), reverse=True)
    tracks = []
    total_simp_pts = 0

    for i, path in enumerate(files, 1):
        rec = process_gpx(path)
        if rec:
            tracks.append(rec)
            total_simp_pts += sum(len(seg) for seg in rec["segments"])
        if i % 200 == 0 or i == len(files):
            print(f"Processed {i}/{len(files)} GPX files...")

    args.out_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "count": len(tracks),
        "tracks": tracks,
    }
    tmp_file = args.out_file.with_name(f".{args.out_file.name}.tmp")
    tmp_file.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    tmp_file.replace(args.out_file)
    size_mb = args.out_file.stat().st_size / (1024 * 1024)
    print(
        f"Done in {time.time() - t0:.1f}s: {len(tracks)} tracks, "
        f"{total_simp_pts:,} simplified points -> {args.out_file} ({size_mb:.2f} MB)"
    )


if __name__ == "__main__":
    main()
