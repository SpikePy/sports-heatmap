#!/usr/bin/env python3
"""Bulk-download all GPX tracks from your Garmin Connect account."""

import argparse
import getpass
import os
import re
import sys
import time
from pathlib import Path

from garminconnect import (
    Garmin,
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)


def sanitize_filename(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", text).strip("_")


def prompt_mfa() -> str:
    return input("Enter Garmin MFA code: ").strip()


def authenticate(tokens_dir: Path) -> Garmin:
    tokens_dir.mkdir(parents=True, exist_ok=True)

    # Try resuming from saved tokens first
    if any(tokens_dir.iterdir()):
        try:
            client = Garmin()
            client.login(str(tokens_dir))
            print(f"Logged in using cached tokens in {tokens_dir}")
            return client
        except Exception as exc:
            print(f"Cached tokens invalid or expired ({exc}), logging in again...")

    email = os.environ.get("GARMIN_EMAIL") or input("Garmin email: ").strip()
    password = os.environ.get("GARMIN_PASSWORD") or getpass.getpass("Garmin password: ")

    client = Garmin(email=email, password=password, prompt_mfa=prompt_mfa)
    client.login(str(tokens_dir))
    print(f"Login successful. Session tokens saved to {tokens_dir}")
    return client


def existing_activity_files(output_dir: Path) -> dict[str, list[Path]]:
    files: dict[str, list[Path]] = {}
    if not output_dir.exists():
        return files
    for path in output_dir.glob("*.gpx"):
        # Filenames end with _<activity_id>.gpx
        match = re.search(r"_(\d+)\.gpx$", path.name)
        if match:
            files.setdefault(match.group(1), []).append(path)
    return files


def env_bool(name: str, default: bool = True) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"", "0", "false", "off", "no", "disabled"}


def download_all_gpx(
    client: Garmin,
    output_dir: Path,
    batch_size: int = 100,
    delay: float = 0.5,
    max_activities: int | None = None,
    prune: bool = True,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    existing_files = existing_activity_files(output_dir)
    already_downloaded = set(existing_files)
    if already_downloaded:
        print(f"Found {len(already_downloaded)} already-downloaded GPX files in {output_dir}")

    start = 0
    downloaded = 0
    skipped_existing = 0
    skipped_no_gps = 0
    failed = 0
    pruned = 0
    processed = 0
    seen_ids: set[str] = set()
    completed_full_listing = False

    while True:
        print(f"Fetching activities {start}..{start + batch_size - 1}...")
        activities = client.get_activities(start, batch_size)
        if not activities:
            completed_full_listing = True
            break

        for activity in activities:
            if max_activities is not None and processed >= max_activities:
                break
            processed += 1

            activity_id = str(activity["activityId"])
            seen_ids.add(activity_id)
            if activity_id in already_downloaded:
                skipped_existing += 1
                continue

            # Skip activities that have no GPS track if Garmin reports it
            has_polyline = activity.get("hasPolyline")
            if has_polyline is False:
                skipped_no_gps += 1
                continue

            start_time = (activity.get("startTimeLocal") or "unknown-date")[:10]
            activity_type = sanitize_filename(
                (activity.get("activityType") or {}).get("typeKey", "activity")
            )
            filename = f"{start_time}_{activity_type}_{activity_id}.gpx"
            dest = output_dir / filename

            try:
                gpx_data = client.download_activity(
                    activity_id, dl_fmt=Garmin.ActivityDownloadFormat.GPX
                )
                if not gpx_data or b"<trkpt" not in gpx_data:
                    skipped_no_gps += 1
                    continue

                dest.write_bytes(gpx_data)
                downloaded += 1
                print(f"  [{downloaded}] Saved {filename}")
            except GarminConnectTooManyRequestsError:
                print("Rate limited by Garmin (429). Sleeping 30s before retrying...")
                time.sleep(30)
                try:
                    gpx_data = client.download_activity(
                        activity_id, dl_fmt=Garmin.ActivityDownloadFormat.GPX
                    )
                    if gpx_data and b"<trkpt" in gpx_data:
                        dest.write_bytes(gpx_data)
                        downloaded += 1
                        print(f"  [{downloaded}] Saved {filename} (after retry)")
                    else:
                        skipped_no_gps += 1
                except Exception as retry_exc:
                    failed += 1
                    print(f"  [FAIL] {activity_id}: {retry_exc}", file=sys.stderr)
            except Exception as exc:
                failed += 1
                print(f"  [FAIL] {activity_id}: {exc}", file=sys.stderr)

            if delay > 0:
                time.sleep(delay)

        if max_activities is not None and processed >= max_activities:
            break
        if len(activities) < batch_size:
            completed_full_listing = True
            break
        start += batch_size

    if prune and max_activities is None and completed_full_listing:
        if seen_ids:
            removed_ids = already_downloaded - seen_ids
            for activity_id in sorted(removed_ids):
                for path in existing_files.get(activity_id, []):
                    try:
                        path.unlink()
                        pruned += 1
                        print(f"  [PRUNE] Removed {path.name}")
                    except OSError as exc:
                        print(f"  [WARN] Could not remove {path.name}: {exc}", file=sys.stderr)
        elif already_downloaded:
            print(
                "Warning: Garmin returned 0 activities; skipping prune to protect local archive.",
                file=sys.stderr,
            )

    print("\nDone!")
    print(f"  Downloaded:       {downloaded}")
    print(f"  Skipped existing: {skipped_existing}")
    print(f"  Skipped no GPS:   {skipped_no_gps}")
    print(f"  Pruned deleted:   {pruned}")
    print(f"  Failed:           {failed}")


def default_data_path(subpath: str, fallback: str) -> Path:
    data_dir = os.environ.get("DATA_DIR")
    return Path(data_dir) / subpath if data_dir else Path(fallback)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Download all GPX tracks from your Garmin Connect account."
    )
    parser.add_argument(
        "-o",
        "--output-dir",
        type=Path,
        default=default_data_path("gpx", "gpx"),
        help="Directory to save GPX files (default: $DATA_DIR/gpx or ./gpx)",
    )
    parser.add_argument(
        "--tokens-dir",
        type=Path,
        default=default_data_path(".garmin_tokens", ".garmin_tokens"),
        help="Directory to cache Garmin session tokens (default: $DATA_DIR/.garmin_tokens or ./.garmin_tokens)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.5,
        help="Delay in seconds between downloads (default: 0.5)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of activities to process (useful for testing)",
    )
    parser.add_argument(
        "--prune",
        action=argparse.BooleanOptionalAction,
        default=env_bool("SYNC_PRUNE", True),
        help="Delete local GPX files removed from Garmin Connect (default: enabled, or $SYNC_PRUNE)",
    )
    args = parser.parse_args()

    try:
        client = authenticate(args.tokens_dir)
        download_all_gpx(
            client=client,
            output_dir=args.output_dir,
            delay=args.delay,
            max_activities=args.limit,
            prune=args.prune,
        )
    except (GarminConnectAuthenticationError, GarminConnectConnectionError) as exc:
        print(f"Garmin error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted. Re-run the script to resume where you left off.")
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
