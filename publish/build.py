#!/usr/bin/env python3
"""NeonStarTV publisher.

Bakes the channel YAML files under ``--channels`` into the static data tree
under ``--out``:

* ``lineup.json``                      — channel index for the guide
* ``manifests/<id>/v<N>.json``         — ordered items + bumpers per version
* ``details/<id>/v<N>.json``           — per-item descriptions and licences
* ``platform/<platform-id>.json``      — platform-wide bumpers and audio

Archive.org responses are cached under ``--cache`` (see ``archiveorg.py``);
``--offline`` refuses the network entirely and reads the cache only.
"""

import argparse
import glob
import json
import os
import re
import sys
from datetime import datetime, timezone

try:
    from . import archiveorg
    from . import yamlish
except ImportError:  # executed directly as a script
    import archiveorg
    import yamlish


DEFAULT_ENGINE = 2
DEFAULT_PLATFORM_ID = "neon"
DEFAULT_LIMIT = 100
SEARCH_PAGE_ROWS = 100
AUDIO_BASE = "assets/bumpers/music/"

# Generic, own-words platform bumpers (the client pairs these with channel
# bumpers between programmes).  Channel files only carry channel-level copy.
DEFAULT_PLATFORM_BUMPERS = [
    "NeonStarTV - station identification.",
    "Coming up next on NeonStarTV.",
    "You are watching NeonStarTV.",
    "Back in a moment.",
]

_YEAR_RE = re.compile(r"(\d{4})")
_VERSION_RE = re.compile(r"^v(\d+)\.json$")
PLATFORM_FILE = "_platform.yaml"


class BakeError(ValueError):
    """Raised when channel data or baked output violates the contract."""


# --------------------------------------------------------------------- time --


def utc_now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso_z(text):
    """Parse an ISO 8601 UTC instant (``...Z``) into integer epoch ms."""
    if not isinstance(text, str):
        raise BakeError("anchor must be a string, got %r" % (text,))
    raw = text.strip()
    if not raw:
        raise BakeError("anchor must not be empty")
    candidate = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        moment = datetime.fromisoformat(candidate)
    except ValueError:
        raise BakeError("unparseable ISO 8601 anchor: %r" % (text,))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return int(round(moment.timestamp() * 1000))


# ------------------------------------------------------------------ bake --


def validate_duration(duration):
    """Return ``duration`` if it is an int > 0, else raise."""
    if isinstance(duration, bool) or not isinstance(duration, int):
        raise BakeError("duration must be an int, got %r" % (duration,))
    if duration <= 0:
        raise BakeError("duration must be > 0, got %r" % (duration,))
    return duration


def validate_out_s(out_s, duration):
    """Return ``out_s`` if it is an int with 0 < out_s < duration, else raise."""
    if isinstance(out_s, bool) or not isinstance(out_s, int):
        raise BakeError("outS must be an int, got %r" % (out_s,))
    if not 0 < out_s < duration:
        raise BakeError(
            "outS must satisfy 0 < outS < duration, got outS=%r duration=%r"
            % (out_s, duration)
        )
    return out_s


def check_start_index(start_index, item_count):
    """Return ``start_index`` if it indexes into ``item_count`` items, else raise."""
    if isinstance(start_index, bool) or not isinstance(start_index, int):
        raise BakeError("startIndex must be an int, got %r" % (start_index,))
    if item_count <= 0:
        if start_index != 0:
            raise BakeError(
                "startIndex %r out of range for empty item list" % (start_index,)
            )
        return start_index
    if not 0 <= start_index < item_count:
        raise BakeError(
            "startIndex %r out of range for %d items" % (start_index, item_count)
        )
    return start_index


def existing_versions(out_dir, channel_id):
    """Return the sorted version numbers already emitted for a channel."""
    manifests = os.path.join(out_dir, "manifests", channel_id)
    if not os.path.isdir(manifests):
        return []
    found = set()
    for name in os.listdir(manifests):
        match = _VERSION_RE.match(name)
        if match:
            found.add(int(match.group(1)))
    return sorted(found)


def next_version(out_dir, channel_id):
    """Return 1 for a fresh channel, else one past the highest existing version."""
    versions = existing_versions(out_dir, channel_id)
    return (versions[-1] + 1) if versions else 1


# ------------------------------------------------------------ item records --


def _text(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        return " ".join(_text(v) for v in value).strip()
    return str(value).strip()


def _year_from(meta):
    for field in ("date", "year", "publicdate"):
        text = _text(meta.get(field))
        if not text:
            continue
        match = _YEAR_RE.search(text)
        if match:
            return match.group(1)
    return ""


def build_item(identifier, meta, out_s=None):
    """Build ``(item, detail, warning)`` for one resolved archive.org item.

    ``item`` is ``None`` when the identifier must be skipped; ``warning`` then
    explains why.  ``warning`` may also be set while ``item`` is present, e.g.
    when an unusable ``outS`` was dropped.
    """
    files = meta.get("files") or []
    name, duration_float = archiveorg.pick_video(files)
    if not name:
        return None, None, "no usable .mp4 video file"
    try:
        duration = validate_duration(int(round(float(duration_float))))
    except BakeError as exc:
        return None, None, str(exc)

    md = meta.get("metadata") or {}
    item = {
        "id": identifier,
        "mp4": name,
        "duration": duration,
        "title": _text(md.get("title")) or identifier,
        "year": _year_from(md),
    }

    warning = None
    if out_s is not None:
        try:
            item["outS"] = validate_out_s(out_s, duration)
        except BakeError as exc:
            warning = "dropping outS: %s" % exc

    detail = {"description": _text(md.get("description"))}
    licenseurl = _text(md.get("licenseurl"))
    if licenseurl:
        detail["licenseurl"] = licenseurl
    collection = md.get("collection")
    if collection:
        if isinstance(collection, str):
            collection = [collection]
        detail["collection"] = [str(c) for c in collection]

    return item, detail, warning


# ------------------------------------------------------------- channel I/O --


def _require(channel_id, data, field):
    if field not in data or data[field] is None:
        raise BakeError("channel %s: missing required field %r" % (channel_id, field))
    return data[field]


def normalize_channel(channel_id, data, path):
    if not isinstance(data, dict):
        raise BakeError("%s: channel file must be a mapping" % path)

    declared = data.get("id")
    if declared is None:
        raise BakeError("%s: missing required field 'id'" % path)
    if str(declared) != channel_id:
        raise BakeError(
            "%s: 'id' (%r) must match the filename stem (%r)"
            % (path, declared, channel_id)
        )

    source = data.get("source")
    if not isinstance(source, dict):
        raise BakeError("channel %s: 'source' must be a mapping" % channel_id)
    query = source.get("query")
    identifiers = source.get("identifiers") or []
    if isinstance(identifiers, str):
        identifiers = [identifiers]
    if bool(query) == bool(identifiers):
        raise BakeError(
            "channel %s: provide exactly one of source.query or source.identifiers"
            % channel_id
        )
    if query is not None and not isinstance(query, str):
        raise BakeError("channel %s: source.query must be a string" % channel_id)

    limit = source.get("limit")
    if limit is None:
        limit = len(identifiers) if identifiers else DEFAULT_LIMIT
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise BakeError("channel %s: source.limit must be a positive int" % channel_id)

    exclude = source.get("exclude") or []
    if isinstance(exclude, str):
        exclude = [exclude]

    schedule = data.get("schedule")
    if not isinstance(schedule, dict):
        raise BakeError("channel %s: 'schedule' must be a mapping" % channel_id)
    anchor = _require(channel_id, schedule, "anchor")
    start_index = _require(channel_id, schedule, "start_index")
    if isinstance(start_index, bool) or not isinstance(start_index, int):
        raise BakeError("channel %s: schedule.start_index must be an int" % channel_id)

    skim = data.get("skim") or {}
    if not isinstance(skim, dict):
        raise BakeError("channel %s: 'skim' must be a mapping" % channel_id)
    out_s = skim.get("outS")
    if isinstance(out_s, bool) or (out_s is not None and not isinstance(out_s, int)):
        raise BakeError("channel %s: skim.outS must be an int or null" % channel_id)

    bumpers = data.get("bumpers") or {}
    if not isinstance(bumpers, dict):
        raise BakeError("channel %s: 'bumpers' must be a mapping" % channel_id)
    copy = bumpers.get("copy") or []
    if isinstance(copy, str):
        copy = [copy]

    name = _require(channel_id, data, "name")
    color = _require(channel_id, data, "color")

    return {
        "id": channel_id,
        "name": str(name),
        "color": str(color),
        "family": data.get("family"),
        "description": data.get("description"),
        "logomark": data.get("logomark"),
        "query": query,
        "identifiers": [str(i) for i in identifiers],
        "limit": limit,
        "sort": source.get("sort"),
        "exclude": set(str(e) for e in exclude),
        "outS": out_s,
        "bumper_copy": [str(c) for c in copy],
        "epochMs": parse_iso_z(anchor),
        "startIndex": start_index,
        "path": path,
    }


def load_channels(channels_dir, only=None):
    """Load and normalize every ``*.yaml``/``*.yml`` channel file.

    Files whose stem starts with ``_`` are supporting config (e.g.
    ``_platform.yaml``) and are never treated as channels.
    """
    patterns = [os.path.join(channels_dir, "*.yaml"), os.path.join(channels_dir, "*.yml")]
    paths = sorted(p for pattern in patterns for p in glob.glob(pattern))
    channels = []
    for path in paths:
        stem = os.path.splitext(os.path.basename(path))[0]
        if stem.startswith("_"):
            continue
        if only is not None and stem not in only:
            continue
        try:
            data = yamlish.load_file(path)
        except yamlish.YamlishError as exc:
            raise BakeError("%s: %s" % (path, exc))
        channels.append(normalize_channel(stem, data, path))
    return channels


def load_platform_copy(channels_dir):
    """Return the platform bumper copy list from ``channels/_platform.yaml``.

    ``None`` (use the built-in generic default) when the file is absent or
    carries no copy.
    """
    path = None
    for candidate in (PLATFORM_FILE, "_platform.yml"):
        full = os.path.join(channels_dir, candidate)
        if os.path.exists(full):
            path = full
            break
    if path is None:
        return None
    try:
        data = yamlish.load_file(path)
    except yamlish.YamlishError as exc:
        raise BakeError("%s: %s" % (path, exc))
    if not isinstance(data, dict):
        raise BakeError("%s: platform file must be a mapping" % path)
    bumpers = data.get("bumps") or {}
    if not isinstance(bumpers, dict):
        raise BakeError("%s: 'bumps' must be a mapping" % path)
    copy = bumpers.get("copy") or []
    if isinstance(copy, str):
        copy = [copy]
    texts = [str(c) for c in copy]
    return texts or None


# ----------------------------------------------------------- resolve items --


def resolve_identifiers(channel, cache_dir, offline):
    """Return the ordered identifier list for a channel."""
    if channel["identifiers"]:
        return [i for i in channel["identifiers"] if i not in channel["exclude"]]

    query = channel["query"]
    limit = channel["limit"]
    collected = []
    seen = set()
    page = 1
    while len(collected) < limit:
        docs = archiveorg.search(
            query,
            SEARCH_PAGE_ROWS,
            page,
            sort=channel["sort"],
            cache_dir=cache_dir,
            offline=offline,
        )
        if not docs:
            break
        for doc in docs:
            identifier = doc.get("identifier")
            if not identifier or identifier in seen or identifier in channel["exclude"]:
                continue
            seen.add(identifier)
            collected.append(identifier)
            if len(collected) >= limit:
                break
        if len(docs) < SEARCH_PAGE_ROWS:
            break
        page += 1
    return collected[:limit]


# ------------------------------------------------------------- emission --


def write_json(path, payload):
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(tmp, path)


def channel_bumps(channel):
    return [
        {
            "id": "%s-bumper-%d" % (channel["id"], index),
            "slides": [{"text": text}],
            "active": True,
        }
        for index, text in enumerate(channel["bumper_copy"])
    ]


def platform_bumps(platform_id, copy=None):
    texts = [str(t) for t in copy] if copy else DEFAULT_PLATFORM_BUMPERS
    return [
        {
            "id": "%s-bumper-%d" % (platform_id, index),
            "slides": [{"text": text}],
            "active": True,
        }
        for index, text in enumerate(texts)
    ]


def process_channel(channel, out_dir, cache_dir, offline, engine, platform_id, warn):
    """Bake one channel; return its summary dict, or ``None`` if skipped."""
    try:
        identifiers = resolve_identifiers(channel, cache_dir, offline)
    except archiveorg.ArchiveOrgError as exc:
        warn("channel %s: %s" % (channel["id"], exc))
        return None

    requested = channel["limit"] if channel["query"] else len(channel["identifiers"])
    resolved = len(identifiers)
    skipped = 0
    items = []
    details = []

    for identifier in identifiers:
        try:
            meta = archiveorg.metadata(identifier, cache_dir=cache_dir, offline=offline)
        except archiveorg.ArchiveOrgError as exc:
            warn("channel %s: %s: %s" % (channel["id"], identifier, exc))
            skipped += 1
            continue
        item, detail, message = build_item(identifier, meta, out_s=channel["outS"])
        if item is None:
            warn("channel %s: %s: %s" % (channel["id"], identifier, message))
            skipped += 1
            continue
        if message:
            warn("channel %s: %s: %s" % (channel["id"], identifier, message))
        items.append(item)
        details.append(detail)

    if not items:
        warn("channel %s: no usable items; skipping" % channel["id"])
        return None

    try:
        check_start_index(channel["startIndex"], len(items))
    except BakeError as exc:
        warn("channel %s: %s" % (channel["id"], exc))
        return None

    version = next_version(out_dir, channel["id"])
    manifest_rel = "manifests/%s/v%d.json" % (channel["id"], version)
    details_rel = "details/%s/v%d.json" % (channel["id"], version)
    platform_rel = "platform/%s.json" % platform_id

    manifest = {
        "engine": engine,
        "channel": channel["id"],
        "version": version,
        "items": items,
        "bumps": channel_bumps(channel),
        "audio": [],
        "platform": platform_rel,
    }
    details_doc = {
        "channel": channel["id"],
        "version": version,
        "items": details,
    }
    write_json(os.path.join(out_dir, manifest_rel), manifest)
    write_json(os.path.join(out_dir, details_rel), details_doc)

    # The client reads versions[0] as the active pointer, so newest comes first.
    versions = sorted(set(existing_versions(out_dir, channel["id"])) | {version}, reverse=True)
    version_entries = [
        {
            "v": v,
            "manifest": "manifests/%s/v%d.json" % (channel["id"], v),
            "details": "details/%s/v%d.json" % (channel["id"], v),
            "epochMs": channel["epochMs"],
            "startIndex": channel["startIndex"],
            "effectiveAtMs": channel["epochMs"],
        }
        for v in versions
    ]

    lineup_entry = {
        "id": channel["id"],
        "name": channel["name"],
        "color": channel["color"],
        "family": channel["family"],
        "description": channel["description"],
        "logomark": channel["logomark"],
        "stats": {
            "items": len(items),
            "videoSeconds": sum(item["duration"] for item in items),
        },
        "versions": version_entries,
    }

    return {
        "lineup": lineup_entry,
        "requested": requested,
        "resolved": resolved,
        "skipped": skipped,
        "items": len(items),
        "videoSeconds": sum(item["duration"] for item in items),
    }


def report(channel_id, summary):
    sys.stdout.write(
        "%-24s requested=%-4d resolved=%-4d skipped=%-4d items=%-4d videoSeconds=%d\n"
        % (
            channel_id,
            summary["requested"],
            summary["resolved"],
            summary["skipped"],
            summary["items"],
            summary["videoSeconds"],
        )
    )


def run(args, warn=None):
    """Execute a bake; return a process exit code."""
    if warn is None:
        def warn(message):
            sys.stderr.write("warning: %s\n" % message)

    channels_dir = args.channels
    if not os.path.isdir(channels_dir):
        sys.stderr.write("error: channels directory not found: %s\n" % channels_dir)
        return 2

    only = set(args.only) if args.only else None
    try:
        channels = load_channels(channels_dir, only=only)
        platform_copy = load_platform_copy(channels_dir)
    except BakeError as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 2

    out_dir = args.out
    os.makedirs(out_dir, exist_ok=True)

    lineup_channels = []
    for channel in channels:
        summary = process_channel(
            channel, out_dir, args.cache, args.offline, args.engine, args.platform_id, warn
        )
        if summary is None:
            continue
        lineup_channels.append(summary["lineup"])
        report(channel["id"], summary)

    lineup = {
        "engine": args.engine,
        "generatedAt": utc_now_iso(),
        "audioBase": AUDIO_BASE,
        "channels": lineup_channels,
    }
    write_json(os.path.join(out_dir, "lineup.json"), lineup)

    platform = {
        "engine": args.engine,
        "bumps": platform_bumps(args.platform_id, platform_copy),
        "audio": [],
    }
    write_json(os.path.join(out_dir, "platform", "%s.json" % args.platform_id), platform)

    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="build.py",
        description="Bake NeonStarTV channel files into the static data tree.",
    )
    parser.add_argument("--channels", default="channels", help="channel YAML directory")
    parser.add_argument("--out", default="data", help="output data directory")
    parser.add_argument("--cache", default=".cache", help="archive.org response cache directory")
    parser.add_argument("--only", action="append", default=None, metavar="ID",
                        help="bake only this channel id (repeatable)")
    parser.add_argument("--offline", action="store_true",
                        help="refuse network access; use the cache only")
    parser.add_argument("--platform-id", default=DEFAULT_PLATFORM_ID,
                        help="platform id used for platform/<id>.json")
    parser.add_argument("--engine", type=int, default=DEFAULT_ENGINE,
                        help="engine version stamped into every emitted file")
    return parser


def main(argv=None):
    return run(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
