#!/usr/bin/env python3
"""Check baked media URLs with lightweight HTTP Range requests.

Reads ``data/lineup.json`` and each channel's active manifest, then sends a
``Range: bytes=0-0`` GET request against every (or a sampled subset of)
programme URLs on archive.org. Reports any non-200/206 responses and exits
non-zero when dead links are found.

Usage:
    python3 publish/probe_media.py [--data data] [--channel 3am] [--sample 20]
"""

import argparse
import concurrent.futures
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

try:
    from . import archiveorg
except ImportError:  # executed directly as a script
    import archiveorg


DEFAULT_TIMEOUT = 15
DEFAULT_WORKERS = 6


def media_url(item):
    """Build the archive.org download URL for one manifest item."""
    name = item.get("mp4") or item.get("file")
    identifier = item.get("id")
    if not identifier or not name:
        return None
    return "https://archive.org/download/%s/%s" % (
        urllib.parse.quote(str(identifier), safe=""),
        urllib.parse.quote(str(name), safe=""),
    )


def collect_targets(data_dir, only=None, sample=None):
    """Return ``[(channel_id, item_id, filename, url), ...]`` from baked data."""
    lineup_path = os.path.join(data_dir, "lineup.json")
    with open(lineup_path, "r", encoding="utf-8") as handle:
        lineup = json.load(handle)

    only_set = set(only) if only else None
    targets = []
    seen = set()
    for ch in lineup.get("channels") or []:
        cid = ch.get("id")
        if only_set and cid not in only_set:
            continue
        versions = ch.get("versions") or []
        if not versions:
            continue
        manifest_path = os.path.join(data_dir, versions[0]["manifest"])
        with open(manifest_path, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        items = manifest.get("items") or []
        if sample and sample > 0 and len(items) > sample:
            step = len(items) / float(sample)
            items = [items[int(i * step)] for i in range(sample)]
        for item in items:
            url = media_url(item)
            if not url or url in seen:
                continue
            seen.add(url)
            targets.append((cid, item.get("id"), item.get("mp4") or item.get("file"), url))
    return targets


def probe_url(url, timeout=DEFAULT_TIMEOUT):
    """Return ``(ok, status_or_error)`` for one media URL using Range 0-0."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": archiveorg.USER_AGENT,
            "Range": "bytes=0-0",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.getcode()
            resp.read(1)
            return status in (200, 206), str(status)
    except urllib.error.HTTPError as exc:
        return False, "HTTP %d" % exc.code
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        return False, str(exc)


def probe_targets(targets, timeout=DEFAULT_TIMEOUT, workers=DEFAULT_WORKERS, prober=probe_url):
    """Probe targets in parallel; return ``(checked, failures)``."""
    failures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        future_map = {
            pool.submit(prober, target[3], timeout): target for target in targets
        }
        for future in concurrent.futures.as_completed(future_map):
            cid, identifier, filename, url = future_map[future]
            try:
                ok, detail = future.result()
            except Exception as exc:  # noqa: BLE001
                ok, detail = False, str(exc)
            if not ok:
                failures.append({
                    "channel": cid,
                    "id": identifier,
                    "file": filename,
                    "url": url,
                    "error": detail,
                })
    failures.sort(key=lambda row: (row["channel"], row["id"], row["file"]))
    return len(targets), failures


def build_parser():
    parser = argparse.ArgumentParser(
        prog="probe_media.py",
        description="Verify baked archive.org media URLs answer HTTP 206/200.",
    )
    parser.add_argument("--data", default="data", help="baked data directory")
    parser.add_argument("--channel", action="append", default=None, metavar="ID",
                        help="check only this channel id (repeatable)")
    parser.add_argument("--sample", type=int, default=0, metavar="N",
                        help="probe at most N evenly spaced items per channel (0 = all)")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                        help="per-request timeout in seconds")
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS,
                        help="concurrent requests (default %d)" % DEFAULT_WORKERS)
    parser.add_argument("--json", action="store_true", help="emit JSON summary")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        targets = collect_targets(args.data, only=args.channel, sample=args.sample)
    except (OSError, ValueError, KeyError) as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 2

    checked, failures = probe_targets(targets, timeout=args.timeout, workers=args.workers)
    if args.json:
        json.dump({"checked": checked, "failed": len(failures), "failures": failures}, sys.stdout, indent=2)
        sys.stdout.write("\n")
    else:
        for row in failures:
            sys.stdout.write("FAIL %-20s %-36s %s (%s)\n" % (
                row["channel"], row["id"], row["file"], row["error"]
            ))
        sys.stdout.write("checked=%d ok=%d failed=%d\n" % (checked, checked - len(failures), len(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
