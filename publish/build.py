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
import html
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
DEFAULT_SITE = {
    "name": "NeonStarTV",
    "logo_sub": "PROGRAM GUIDE",
    "tagline": "Like cable TV, but weirder.",
    "standby_lede": (
        "24/7 channels cut from Internet Archive video, all running on one shared "
        "clock. Tune in and it is always already on air."
    ),
    "source_label": "ARCHIVE.ORG",
    "accent": "#FFE94A",
    "accent2": "#00E5FF",
    "skin": "neon",
    "reactions": [
        ["laugh", "\U0001f602"], ["skull", "\U0001f480"], ["shocked", "\U0001f631"],
        ["fire", "\U0001f525"], ["question", "\u2753"], ["poo", "\U0001f4a9"],
        ["heart", "\u2764\ufe0f"],
    ],
}

_HEX_COLOUR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

DEFAULT_LIMIT = 100
SEARCH_PAGE_ROWS = 100
AUDIO_BASE = "assets/bumpers/music/"
AUDIO_ROOT = AUDIO_BASE.rstrip("/")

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


_SCRIPT_RE = re.compile(r"<(script|style)\b.*?</\1\s*>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_BR_RE = re.compile(r"<\s*br\s*/?\s*>|</\s*p\s*>", re.I)
_WS_RE = re.compile(r"\s+")
_MEDIA_EXT_RE = re.compile(r"\s*\.(mp4|m4v|mkv|mov|avi|wmv|webm|ogv|mpe?g)\s*$", re.I)
# a bare reel number, optionally with one trailing letter (e.g. "000627h")
_JUNK_TITLE_RE = re.compile(r"[\d\s._-]*\d[\d\s._-]*[a-z]?", re.I)
# Uploaders tag re-encodes and dubs in square brackets, so an expanded programme
# would be titled "S01E04 - Episode 04 [dummy]". The tag describes the *file*, not
# the programme: drop it. Content warnings ("[incomplete]") stay — a viewer wants
# to know the rip is short.
_NOISE_TAG_RE = re.compile(r"\s*\[(?:dummy|dual audio|subtitled|no end credits)\]\s*", re.I)
# A trailing season/volume range in an upload title: "… Season 1-6", "… Vol. 2".
_SERIES_SUFFIX_RE = re.compile(
    r"\s*[-–—:]?\s*(?:season|series|vol(?:ume)?\.?)\s*\d+(?:\s*[-–—]\s*\d+)?\s*$",
    re.I,
)
# A file named only by its episode code: "S01E07 - Episode 07", "s02e03 Grannys Garden".
_EPISODE_CODE_RE = re.compile(r"^([Ss]\d+[Ee]\d+)\b[^A-Za-z0-9]*(.*)$")
_EPISODE_NOISE_RE = re.compile(r"^episode\s+0*\d+$", re.I)
_EPISODE_LABEL_RE = re.compile(r"^(?:pilot|pilot episodes?|preview)$", re.I)
# Uploaders prefix the date and their own name, or a downloader host, to the
# actual programme name. Neither describes the programme.
_FILE_PREFIX_RE = re.compile(r"^(?:\d{8}[_-][^_/]+[_-]|yt5s\.com[-_])", re.I)
_SERIES_EPISODE_RE = re.compile(r"\bSeries\s+(\d+)\s*,\s*Episode\s+(\d+)\b", re.I)
_QUOTED_TAIL_RE = re.compile(r"\s*['\"]([^'\"]+)['\"]\s*$")
_EPISODE_SORT_RE = re.compile(r"\bS(\d{1,3})\s*[._ -]?\s*E(?:p(?:isode)?\s*)?(\d{1,4})\b", re.I)
_SEASON_X_EPISODE_RE = re.compile(r"\b(\d{1,3})x(\d{1,3})\b")


def clean_text(value, limit=1200):
    """Plain text for the UI.

    archive.org descriptions frequently carry uploader-supplied HTML (font tags,
    inline styles, YouTube boilerplate). Render it as text, never markup.
    """
    text = _text(value)
    if not text:
        return ""
    text = _SCRIPT_RE.sub(" ", text)          # drop script/style blocks wholesale
    text = _BR_RE.sub(" ", text)              # treat breaks as spaces
    # uploaders escape markup inconsistently, so unescape-then-strip twice:
    # that catches both `<span>` and `&lt;span&gt;`
    for _ in range(2):
        text = html.unescape(text)
        text = _TAG_RE.sub(" ", text)
    text = _WS_RE.sub(" ", text).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + "\u2026"
    return text


def clean_title(value, identifier="", limit=140):
    """A human title: no markup, no file extension, no bare identifier."""
    title = _text(value)
    for _ in range(2):
        title = html.unescape(title)
        title = _TAG_RE.sub(" ", title)
    title = _MEDIA_EXT_RE.sub("", title).strip()
    title = _WS_RE.sub(" ", title).strip()
    looks_like_id = (
        not title
        or (identifier and title.lower() == identifier.lower())
        or bool(_JUNK_TITLE_RE.fullmatch(title))
    )
    if looks_like_id and identifier:
        title = re.sub(r"_+", " ", identifier)
        title = re.sub(r"\s*-\s*", " ", title)
        title = _WS_RE.sub(" ", title).strip()
        # Some archive.org reels carry no human metadata at all (title, description
        # and subject are all the reel number). Label them rather than emit bare digits.
        if _JUNK_TITLE_RE.fullmatch(title):
            title = "Untitled %s" % title
    if len(title) > limit:
        title = title[:limit].rsplit(" ", 1)[0] + "\u2026"
    return title or identifier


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


def build_item(identifier, meta, out_s=None, override=None):
    """Build ``(item, detail, warning)`` for one resolved archive.org item.

    ``item`` is ``None`` when the identifier must be skipped; ``warning`` then
    explains why.  ``warning`` may also be set while ``item`` is present, e.g.
    when an unusable ``outS`` was dropped.  ``override`` may supply a display
    ``title`` and/or four-digit ``year`` when the upload's metadata is wrong.
    """
    files = meta.get("files") or []
    name, duration_float = archiveorg.pick_video(files)
    if not name:
        return None, None, "no usable video file"
    try:
        duration = validate_duration(int(round(float(duration_float))))
    except BakeError as exc:
        return None, None, str(exc)

    md = meta.get("metadata") or {}
    item = {
        "id": identifier,
        "mp4": name,
        "duration": duration,
        "title": clean_title(md.get("title"), identifier),
        "year": _year_from(md),
    }
    if override:
        if override.get("title"):
            item["title"] = override["title"]
        if override.get("year"):
            item["year"] = override["year"]

    warning = None
    if out_s is not None:
        try:
            item["outS"] = validate_out_s(out_s, duration)
        except BakeError as exc:
            warning = "dropping outS: %s" % exc

    detail = {"description": clean_text(md.get("description"))}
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


def normalize_music(value, owner):
    """Accept one glob string or a list of them; ``None`` means "no music"."""
    if value is None:
        return None
    if isinstance(value, str):
        patterns = [value]
    elif isinstance(value, list) and all(isinstance(item, str) for item in value):
        patterns = value
    else:
        raise BakeError("%s: 'bumpers.music' must be a glob string or a list of globs" % owner)
    patterns = [pattern.strip() for pattern in patterns if pattern.strip()]
    if not patterns:
        raise BakeError("%s: 'bumpers.music' must not be empty" % owner)
    return patterns


def bumper_audio(patterns, root, owner, warn):
    """Resolve music globs under ``assets/bumpers/music/`` into player entries.

    Paths are relative to the checkout root (the parent of ``channels/``), and
    only files inside the served music directory are accepted so the client can
    address every track as ``audioBase + filename``.
    """
    if not patterns:
        return []
    music_root = os.path.realpath(os.path.join(root, AUDIO_ROOT))
    found = {}
    for pattern in patterns:
        absolute = pattern if os.path.isabs(pattern) else os.path.join(root, pattern)
        for path in glob.glob(absolute, recursive=True):
            if not os.path.isfile(path):
                continue
            real = os.path.realpath(path)
            try:
                inside = os.path.commonpath([real, music_root]) == music_root
            except ValueError:  # different drives on Windows
                inside = False
            if not inside:
                warn("%s: %s is outside %s/; ignored" % (owner, path, AUDIO_ROOT))
                continue
            found[os.path.relpath(real, music_root).replace(os.sep, "/")] = True
    if not found:
        warn("%s: no bumper music matched %s" % (owner, ", ".join(patterns)))
        return []
    audio = []
    prefix = re.sub(r"[^a-z0-9]+", "-", owner.lower()).strip("-") or "bumper"
    for index, filename in enumerate(sorted(found, key=str.lower), 1):
        stem = os.path.splitext(os.path.basename(filename))[0]
        title = re.sub(r"^\d+\s*[-._]\s*", "", stem).strip() or stem
        audio.append({"id": "%s-audio-%d" % (prefix, index), "filename": filename, "title": title})
    return audio


def normalize_overrides(channel_id, source, identifiers):
    """Validate optional per-identifier title/year display overrides."""
    raw = source.get("overrides") or {}
    if not isinstance(raw, dict):
        raise BakeError("channel %s: source.overrides must be a mapping" % channel_id)
    if raw and not identifiers:
        raise BakeError(
            "channel %s: source.overrides requires source.identifiers" % channel_id
        )
    overrides = {}
    known = set(identifiers)
    for key, spec in raw.items():
        identifier = str(key)
        if not isinstance(spec, dict) or not spec:
            raise BakeError(
                "channel %s: source.overrides.%s must be a mapping with title and/or year"
                % (channel_id, identifier)
            )
        unknown = set(spec) - {"title", "year"}
        if unknown:
            raise BakeError(
                "channel %s: source.overrides.%s has unknown field(s): %s"
                % (channel_id, identifier, ", ".join(sorted(str(f) for f in unknown)))
            )
        if identifiers and identifier not in known:
            raise BakeError(
                "channel %s: source.overrides.%s is not in source.identifiers"
                % (channel_id, identifier)
            )
        title = spec.get("title")
        if title is not None:
            if not isinstance(title, str) or not title.strip():
                raise BakeError(
                    "channel %s: source.overrides.%s.title must be a non-empty string"
                    % (channel_id, identifier)
                )
            title = title.strip()
        year = spec.get("year")
        if year is not None:
            if isinstance(year, bool) or not isinstance(year, (int, str)):
                raise BakeError(
                    "channel %s: source.overrides.%s.year must be a four-digit year"
                    % (channel_id, identifier)
                )
            year = str(year).strip()
            if not re.fullmatch(r"[0-9]{4}", year):
                raise BakeError(
                    "channel %s: source.overrides.%s.year must be a four-digit year"
                    % (channel_id, identifier)
                )
        if title is None and year is None:
            raise BakeError(
                "channel %s: source.overrides.%s must set title and/or year"
                % (channel_id, identifier)
            )
        overrides[identifier] = {"title": title, "year": year}
    return overrides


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
    overrides = normalize_overrides(channel_id, source, [str(i) for i in identifiers])

    # A single archive.org item can hold many recordings (a whole series in one
    # upload). With expand_files each playable video file becomes its own programme.
    expand_files = bool(source.get("expand_files"))
    file_match = source.get("file_match")
    if file_match is not None:
        if not isinstance(file_match, str) or not file_match:
            raise BakeError("channel %s: source.file_match must be a non-empty string" % channel_id)
        try:
            re.compile(file_match)
        except re.error as exc:
            raise BakeError("channel %s: source.file_match is not a valid regex: %s" % (channel_id, exc))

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
    music = normalize_music(bumpers.get("music"), "channel %s" % channel_id)

    name = _require(channel_id, data, "name")
    color = _require(channel_id, data, "color")

    # Optional explicit dial position. Channels without one fill the gaps in
    # alphabetical order, so setting a single number moves only that channel.
    number = data.get("number")
    if number is not None and (
        isinstance(number, bool) or not isinstance(number, int) or number <= 0
    ):
        raise BakeError("channel %s: 'number' must be a positive int" % channel_id)

    return {
        "id": channel_id,
        "name": str(name),
        "color": str(color),
        "number": number,
        "family": data.get("family"),
        "description": data.get("description"),
        "logomark": data.get("logomark"),
        "query": query,
        "identifiers": [str(i) for i in identifiers],
        "overrides": overrides,
        "limit": limit,
        "sort": source.get("sort"),
        "exclude": set(str(e) for e in exclude),
        "expandFiles": expand_files,
        "fileMatch": file_match,
        "outS": out_s,
        "bumper_copy": [str(c) for c in copy],
        "bumper_music": music,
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
    return _number_channels(channels)


def _number_channels(channels):
    """Assign a unique dial number to every channel and return them in order.

    Explicit ``number`` values win; the rest fill the lowest free positions in
    filename order. This keeps the default alphabetical dial while letting one
    channel be pulled forward (e.g. an era channel next to its neighbours).
    """
    claimed = {}
    for channel in channels:
        number = channel.get("number")
        if number is None:
            continue
        other = claimed.get(number)
        if other is not None:
            raise BakeError(
                "channels %s and %s both claim number %d"
                % (other["id"], channel["id"], number)
            )
        claimed[number] = channel

    taken = set(claimed)
    next_number = 1
    for channel in channels:
        if channel.get("number") is not None:
            continue
        while next_number in taken:
            next_number += 1
        channel["number"] = next_number
        taken.add(next_number)
    return sorted(channels, key=lambda channel: channel["number"])


def load_platform(channels_dir):
    """Return platform bumper copy and music from ``channels/_platform.yaml``.

    ``copy`` is ``None`` when the file is absent or carries no copy (use the
    built-in generic default); ``music`` is a glob list or ``None``.
    """
    path = None
    for candidate in (PLATFORM_FILE, "_platform.yml"):
        full = os.path.join(channels_dir, candidate)
        if os.path.exists(full):
            path = full
            break
    if path is None:
        return {"copy": None, "music": None}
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
    return {"copy": texts or None, "music": normalize_music(bumpers.get("music"), path)}


# ----------------------------------------------------------- resolve items --


def load_site(site_path="site.yaml"):
    """Read the instance configuration; anything missing keeps the default.

    This is what makes a fork "yours": name, straplines, colours and reactions all
    live in site.yaml rather than in the client source.
    """
    site = dict(DEFAULT_SITE)
    if not site_path or not os.path.exists(site_path):
        return site
    try:
        with open(site_path, "r", encoding="utf-8") as handle:
            data = yamlish.load(handle.read())
    except Exception as exc:  # noqa: BLE001 - a bad site.yaml must not stop a bake
        sys.stderr.write("warning: %s: %s; using defaults\n" % (site_path, exc))
        return site
    if not isinstance(data, dict):
        sys.stderr.write("warning: %s: must be a mapping; using defaults\n" % site_path)
        return site

    for key in ("name", "logo_sub", "tagline", "standby_lede", "source_label"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            site[key] = clean_text(value, limit=400)

    for key in ("accent", "accent2"):
        value = data.get(key)
        if isinstance(value, str) and _HEX_COLOUR_RE.match(value.strip()):
            site[key] = value.strip()
        elif value is not None:
            sys.stderr.write("warning: %s: %s must be a #RRGGBB colour; ignoring\n" % (site_path, key))

    skin = data.get("skin")
    if skin in ("neon", "modern"):
        site["skin"] = skin
    elif skin is not None:
        sys.stderr.write("warning: %s: skin must be 'neon' or 'modern'; ignoring\n" % site_path)

    reactions = data.get("reactions")
    if isinstance(reactions, list) and reactions:
        pairs = []
        for entry in reactions:
            if isinstance(entry, (list, tuple)) and len(entry) == 2:
                name, emoji = entry
                if isinstance(name, str) and name.strip() and isinstance(emoji, str) and emoji.strip():
                    pairs.append([name.strip(), emoji.strip()])
        if pairs:
            site["reactions"] = pairs
        else:
            sys.stderr.write("warning: %s: reactions must be [name, emoji] pairs; ignoring\n" % site_path)

    return site


def resolve_identifiers(channel, cache_dir, offline, query_ttl=None):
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
            max_age=query_ttl,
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


def read_json(path):
    """Return parsed JSON, or None when the file is absent or unreadable."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def body_without_version(doc):
    """The compared part of a manifest/details document (the version stamp aside)."""
    if not isinstance(doc, dict):
        return None
    return {k: v for k, v in doc.items() if k != "version"}


def prune_versions(out_dir, channel_id, keep):
    """Delete emitted versions outside `keep` (newest first), returning what remains."""
    existing = existing_versions(out_dir, channel_id)
    kept = sorted(set(keep) & set(existing), reverse=True)
    for v in existing:
        if v in kept:
            continue
        for kind in ("manifests", "details"):
            path = os.path.join(out_dir, kind, channel_id, "v%d.json" % v)
            if os.path.exists(path):
                os.remove(path)
    return kept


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


def file_title(name, identifier=""):
    """Title for one video file inside an expanded item.

    The file name is the only metadata a multi-file upload gives a programme, so it
    is used, minus its media extension and minus uploader tags about the encoding.
    Dates and bare reel numbers still fall back to the identifier.
    """
    stem = re.sub(r"\.[^.]+$", "", name)
    stem = stem.rsplit("/", 1)[-1]
    stem = _FILE_PREFIX_RE.sub("", stem)
    stem = _SERIES_EPISODE_RE.sub(
        lambda match: "S%02dE%02d" % (int(match.group(1)), int(match.group(2))),
        stem,
    )
    stem = _QUOTED_TAIL_RE.sub(lambda match: " - " + match.group(1), stem)
    return clean_title(_NOISE_TAG_RE.sub(" ", stem), identifier)


def series_title(value, identifier=""):
    """The upload's own name, minus a trailing season or volume range.

    ``"Celebrity DeathMatch Season 1-6"`` becomes ``"Celebrity DeathMatch"``;
    titles with no such range are returned unchanged.
    """
    title = clean_title(value, identifier)
    stripped = _SERIES_SUFFIX_RE.sub("", title).strip(" -–—:")
    return stripped or title


def episode_title(series, name, identifier=""):
    """Name a file that carries only an episode code after its upload.

    Some uploads number their files and nothing else — ``S01E07 - Episode 07`` —
    so the guide would show no show name at all. Prefix the upload's name and drop
    the redundant "Episode 07". A file name that carries its own title after the
    code (``S1E3 - EMERGENCY ONLY``) already identifies the programme, so it is left
    alone, as is a series name that is really the identifier (no spaces).
    """
    title = file_title(name, identifier)
    if not series or " " not in series or series.lower() in title.lower():
        return title
    match = _EPISODE_CODE_RE.match(title)
    if not match:
        return title
    code, rest = match.group(1), match.group(2).strip(" -–—:")
    if _EPISODE_NOISE_RE.match(rest):
        rest = ""
    elif rest and not _EPISODE_LABEL_RE.match(rest):
        return title
    return "%s - %s%s" % (series, code, (" - " + rest) if rest else "")


def episode_sort_key(title):
    """Order expanded files by season/episode when the name carries a code.

    Archive.org sorts by the full path, and uploaders often put a random video
    ID in that path, so a series can otherwise start at episode 3. Named files
    without a code fall back to alphabetical order after all coded episodes.
    """
    for pattern in (_EPISODE_SORT_RE, _SEASON_X_EPISODE_RE):
        match = pattern.search(title)
        if match:
            return (0, int(match.group(1)), int(match.group(2)), title.casefold())
    return (1, 0, 0, title.casefold())


def entries_for_item(identifier, meta, channel):
    """Return ``(items, details, warnings)`` for one archive.org item.

    Normally that is a single programme. When the channel asks for
    ``expand_files``, every playable video file in the item becomes a programme,
    titled from the file name — which is how a whole-series-in-one-upload becomes
    a channel.
    """
    override = channel.get("overrides", {}).get(identifier)
    if not channel["expandFiles"]:
        item, detail, message = build_item(
            identifier, meta, out_s=channel["outS"], override=override
        )
        if item is None:
            return [], [], [message]
        return [item], [detail], ([message] if message else [])

    md = meta.get("metadata") or {}
    files = archiveorg.list_videos(meta.get("files") or [])
    if channel["fileMatch"]:
        pattern = re.compile(channel["fileMatch"], re.I)
        files = [pair for pair in files if pattern.search(pair[0])]

    warnings = []
    items, details = [], []
    series = series_title(md.get("title"), identifier)
    if override and override.get("title"):
        series = override["title"]
    single = len(files) == 1
    files.sort(key=lambda pair: episode_sort_key(file_title(pair[0], identifier)))
    for name, length in files:
        title = episode_title(series, name, identifier)
        if single and override and override.get("title"):
            title = override["title"]
        item = {
            "id": identifier,
            "mp4": name,
            "duration": int(round(length)),
            "title": title,
        }
        if override and override.get("year"):
            item["year"] = override["year"]
        items.append(item)
        detail = {"description": clean_text(md.get("description"))}
        licenseurl = _text(md.get("licenseurl"))
        if licenseurl:
            detail["licenseurl"] = licenseurl
        collection = md.get("collection")
        if collection:
            if isinstance(collection, str):
                collection = [collection]
            detail["collection"] = [str(c) for c in collection]
        details.append(detail)
    if not items:
        warnings.append("no playable video files matched")
    return items, details, warnings


def process_channel(
    channel, out_dir, cache_dir, offline, engine, platform_id, warn,
    keep_versions=1, root=None, cache_ttl=None, query_ttl=None,
):
    """Bake one channel; return its summary dict, or ``None`` if skipped."""
    effective_query_ttl = query_ttl if query_ttl is not None else cache_ttl
    try:
        identifiers = resolve_identifiers(channel, cache_dir, offline, query_ttl=effective_query_ttl)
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
            meta = archiveorg.metadata(identifier, cache_dir=cache_dir, offline=offline, max_age=cache_ttl)
        except archiveorg.ArchiveOrgError as exc:
            warn("channel %s: %s: %s" % (channel["id"], identifier, exc))
            skipped += 1
            continue
        new_items, new_details, messages = entries_for_item(identifier, meta, channel)
        for message in messages:
            warn("channel %s: %s: %s" % (channel["id"], identifier, message))
        if not new_items:
            skipped += 1
            continue
        items.extend(new_items)
        details.extend(new_details)

    if len(items) > channel["limit"]:
        items = items[: channel["limit"]]
        details = details[: channel["limit"]]

    if not items:
        warn("channel %s: no usable items; skipping" % channel["id"])
        return None

    try:
        check_start_index(channel["startIndex"], len(items))
    except BakeError as exc:
        warn("channel %s: %s" % (channel["id"], exc))
        return None

    # Reuse the current version when the bake produced identical content, so a
    # plain `make publish` does not churn the data tree; otherwise bump.
    prior = existing_versions(out_dir, channel["id"])
    version = (prior[-1] + 1) if prior else 1
    platform_rel = "platform/%s.json" % platform_id
    audio = bumper_audio(
        channel["bumper_music"], root or os.getcwd(), "channel %s" % channel["id"], warn
    )

    manifest = {
        "engine": engine,
        "channel": channel["id"],
        "version": version,
        "items": items,
        "bumps": channel_bumps(channel),
        "audio": audio,
        "platform": platform_rel,
    }
    details_doc = {
        "channel": channel["id"],
        "version": version,
        "items": details,
    }

    if prior:
        previous = prior[-1]
        old_manifest = read_json(os.path.join(out_dir, "manifests", channel["id"], "v%d.json" % previous))
        old_details = read_json(os.path.join(out_dir, "details", channel["id"], "v%d.json" % previous))
        same = (
            body_without_version(old_manifest) is not None
            and body_without_version(old_manifest) == body_without_version(manifest)
            and body_without_version(old_details) == body_without_version(details_doc)
        )
        if same:
            version = previous
            manifest["version"] = version
            details_doc["version"] = version

    manifest_rel = "manifests/%s/v%d.json" % (channel["id"], version)
    details_rel = "details/%s/v%d.json" % (channel["id"], version)
    write_json(os.path.join(out_dir, manifest_rel), manifest)
    write_json(os.path.join(out_dir, details_rel), details_doc)

    # The client reads versions[0] as the active pointer, so newest comes first.
    # Only the current version stays on disk unless --keep-versions asks for more.
    keep = {version}
    if keep_versions > 1:
        keep |= set(prior[-keep_versions:])
    versions = prune_versions(out_dir, channel["id"], keep)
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
        "number": channel["number"],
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
    project_root = os.path.dirname(os.path.abspath(channels_dir))
    try:
        channels = load_channels(channels_dir, only=only)
        platform = load_platform(channels_dir)
    except BakeError as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 2
    platform_audio = bumper_audio(platform["music"], project_root, "platform", warn)

    out_dir = args.out
    os.makedirs(out_dir, exist_ok=True)

    cache_ttl = getattr(args, "cache_ttl", None)
    query_ttl = getattr(args, "query_ttl", None)
    prune_cache_age = getattr(args, "prune_cache", None)

    lineup_channels = []
    for channel in channels:
        summary = process_channel(
            channel, out_dir, args.cache, args.offline, args.engine, args.platform_id, warn,
            args.keep_versions, project_root, cache_ttl=cache_ttl, query_ttl=query_ttl,
        )
        if summary is None:
            continue
        lineup_channels.append(summary["lineup"])
        report(channel["id"], summary)

    write_json(os.path.join(out_dir, "site.json"), load_site(args.site))

    lineup = {
        "engine": args.engine,
        "generatedAt": utc_now_iso(),
        "audioBase": AUDIO_BASE,
        "channels": lineup_channels,
    }
    write_json(os.path.join(out_dir, "lineup.json"), lineup)

    platform_doc = {
        "engine": args.engine,
        "bumps": platform_bumps(args.platform_id, platform["copy"]),
        "audio": platform_audio,
    }
    write_json(os.path.join(out_dir, "platform", "%s.json" % args.platform_id), platform_doc)

    if prune_cache_age is not None and not args.offline:
        removed = archiveorg.prune_cache(args.cache, prune_cache_age)
        if removed:
            sys.stdout.write("pruned %d stale cache file(s)\n" % removed)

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
    parser.add_argument("--cache-ttl", type=int, default=None, metavar="SECONDS",
                        help="re-fetch cached archive.org responses older than SECONDS")
    parser.add_argument("--query-ttl", type=int, default=None, metavar="SECONDS",
                        help="re-fetch cached search query pages older than SECONDS (defaults to --cache-ttl)")
    parser.add_argument("--prune-cache", type=int, default=None, metavar="SECONDS",
                        help="delete cached JSON files older than SECONDS after baking")
    parser.add_argument("--platform-id", default=DEFAULT_PLATFORM_ID,
                        help="platform id used for platform/<id>.json")
    parser.add_argument("--engine", type=int, default=DEFAULT_ENGINE,
                        help="engine version stamped into every emitted file")
    parser.add_argument("--keep-versions", type=int, default=1, metavar="N",
                        help="versions to retain per channel (default 1: only the current one)")
    parser.add_argument("--site", default="site.yaml", metavar="PATH",
                        help="instance configuration file (name, straplines, colours)")
    return parser


def main(argv=None):
    return run(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
