#!/usr/bin/env python3
"""Create and inspect NeonStarTV channel files from the command line.

Turns an archive.org item (or a search query) into one channel YAML file that
``publish/build.py`` can bake, without anyone hand-writing YAML:

* ``--from <url|identifier>`` — fetch the item's metadata and write a channel.
  If the upload holds more than one playable video file the channel is written
  with ``expand_files: true`` so every recording becomes its own programme.
  The default channel name is the item's own ``metadata.title`` when that is
  usable (cleaned by ``build.clean_title``, upper-cased, capped at 60 chars);
  otherwise the prettified identifier is used and a hint is printed.
* ``--from-query '<query>'``  — write a query channel instead.
* ``--check``                 — validate every channel file under ``--channels``.
* ``--list``                  — print the channels it finds.

Generated files carry a pixel logomark (picked by a hash of the channel id, so
it is stable run to run) and a small pool of generic bumper copy that mentions
the channel by name.  Everything is stdlib only; archive.org responses come
from the shared ``publish.archiveorg`` cache.
"""

import argparse
import hashlib
import os
import re
import sys
import urllib.parse
from datetime import datetime, timezone

try:
    from . import archiveorg
    from . import build
    from . import yamlish
except ImportError:  # executed directly as a script
    import archiveorg
    import build
    import yamlish


__all__ = [
    "ToolError",
    "parse_identifier",
    "prettify",
    "slugify",
    "pick_logomark",
    "LOGOMARKS",
    "PALETTE",
    "main",
]


ARCHIVE_HOSTS = ("archive.org", "www.archive.org")
_DETAILS_RE = re.compile(r"^/(?:details|metadata)/([^/?#]+)")
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_ID_BAD_RE = re.compile(r"[/\\\s]")

# A small built-in accent palette, cycled through as channels are added.
PALETTE = [
    "#FFE94A",
    "#00E5FF",
    "#B6FF3C",
    "#FF00AA",
    "#FF6B35",
    "#9D4EDD",
    "#7CFF6B",
    "#FF4D6D",
]

# Eight distinct 8x8 pixel marks. Characters: ``.`` empty, ``c`` channel
# colour, ``d`` dark shade, ``l`` light shade, ``k`` dark ink, ``g`` accent.
LOGOMARKS = [
    (
        "........",
        ".dddddd.",
        ".d.cc.d.",
        ".d.cc.d.",
        ".d.cc.d.",
        ".d.cc.d.",
        ".dddddd.",
        "........",
    ),
    (
        "...cc...",
        "...cc...",
        "cccccccc",
        ".cccccc.",
        "..cccc..",
        ".cc..cc.",
        ".c....c.",
        "........",
    ),
    (
        "...kk...",
        ".k.cc.k.",
        "k..cc..k",
        "..cccc..",
        "k..cc..k",
        ".k.cc.k.",
        "...kk...",
        "........",
    ),
    (
        "........",
        ".cc..cc.",
        "cccccccc",
        "cccccccc",
        ".cccccc.",
        "..cccc..",
        "...cc...",
        "........",
    ),
    (
        "..c..c..",
        ".cccccc.",
        "cc.cc.cc",
        "cccccccc",
        "c.c..c.c",
        "..c..c..",
        ".c....c.",
        "........",
    ),
    (
        "...cc...",
        "..cccc..",
        ".cccccc.",
        "cccccccc",
        ".cccccc.",
        "..cccc..",
        "...cc...",
        "........",
    ),
    (
        "ll......",
        "ll..gg..",
        "ll..gg..",
        "llllgggg",
        "llllgggg",
        "..gg..ll",
        "..gg..ll",
        "......ll",
    ),
    (
        "...kk...",
        "...kk...",
        "kkkkkkkk",
        "kkkkkkkk",
        "...kk...",
        "...kk...",
        "...kk...",
        "........",
    ),
]

# Generic station-ID lines written into every generated channel; the channel's
# own name is appended as a bracketed tag line.
BUMPER_POOL = (
    "You are watching NeonStarTV.",
    "Stay tuned - more is coming right up.",
    "Back in a moment.",
)

_DEFAULT_ID = "channel"

# Module roots permitted in this file (stdlib plus the sibling publisher
# modules); asserted by the import-hygiene test.
ALLOWED_IMPORT_ROOTS = frozenset(
    {"argparse", "hashlib", "os", "re", "sys", "urllib", "datetime",
     "archiveorg", "build", "yamlish"}
)


class ToolError(ValueError):
    """Raised for bad user input; the CLI reports it and exits non-zero."""


# --------------------------------------------------------------- identifiers --


def validate_identifier(identifier):
    """Return ``identifier`` if it is a plausible archive.org id, else raise."""
    if not identifier:
        raise ToolError("empty archive.org identifier")
    if _ID_BAD_RE.search(identifier):
        raise ToolError("invalid archive.org identifier: %r" % (identifier,))
    return identifier


def parse_identifier(value):
    """Extract an archive.org identifier from a URL or a bare identifier.

    Accepts ``https://archive.org/details/<id>`` (with or without a query or
    fragment), ``https://archive.org/metadata/<id>``, the scheme-less
    ``archive.org/details/<id>``, and a bare identifier.
    """
    if value is None:
        raise ToolError("missing archive.org URL/identifier")
    raw = value.strip()
    if not raw:
        raise ToolError("empty archive.org URL/identifier")

    if raw.startswith("http://") or raw.startswith("https://"):
        parts = urllib.parse.urlsplit(raw)
        host = (parts.hostname or "").lower()
        if host not in ARCHIVE_HOSTS:
            raise ToolError("not an archive.org URL: %r" % (value,))
        match = _DETAILS_RE.match(parts.path or "")
        if not match:
            raise ToolError(
                "archive.org URL must be /details/<id> or /metadata/<id>: %r"
                % (value,)
            )
        return validate_identifier(urllib.parse.unquote(match.group(1)))

    if raw.startswith("archive.org/") or raw.startswith("www.archive.org/"):
        return parse_identifier("https://" + raw)

    return validate_identifier(raw)


def validate_id(channel_id):
    """Return ``channel_id`` if it is usable as a filename stem, else raise."""
    if not channel_id:
        raise ToolError("empty channel id")
    if _ID_BAD_RE.search(channel_id):
        raise ToolError("channel id must not contain spaces or path separators: %r" % (channel_id,))
    if channel_id.startswith("_"):
        raise ToolError("channel id must not start with '_' (reserved for config): %r" % (channel_id,))
    if channel_id.startswith("."):
        raise ToolError("channel id must not start with '.': %r" % (channel_id,))
    return channel_id


# ------------------------------------------------------------- name helpers --


def prettify(identifier):
    """Human display name for an archive.org identifier, upper-cased.

    ``demo-item-a`` -> ``DEMO ITEM A``; camelCase and letter/digit seams are
    split too, so ``GamesmasterS4E18`` -> ``GAMESMASTER S4 E18``.
    """
    text = str(identifier).strip().replace("-", " ").replace("_", " ")
    text = _CAMEL_RE.sub(" ", text)
    tokens = text.split()
    if not tokens:
        return str(identifier).strip().upper()
    return " ".join(token.upper() for token in tokens)


def slugify(name):
    """Lower-case hyphenated slug derived from ``name``."""
    slug = _SLUG_RE.sub("-", str(name).strip().lower()).strip("-")
    return slug or _DEFAULT_ID


# ------------------------------------------------------------ presentation --


def pick_logomark(channel_id):
    """Return the pixel-logomark rows for ``channel_id`` (stable per id)."""
    digest = hashlib.sha256(str(channel_id).encode("utf-8")).hexdigest()
    index = int(digest, 16) % len(LOGOMARKS)
    return list(LOGOMARKS[index])


def _existing_channel_count(directory):
    if not os.path.isdir(directory):
        return 0
    count = 0
    for name in os.listdir(directory):
        stem, ext = os.path.splitext(name)
        if ext in (".yaml", ".yml") and not stem.startswith("_"):
            count += 1
    return count


def pick_color(directory):
    """Cycle the built-in palette based on how many channels already exist."""
    return PALETTE[_existing_channel_count(directory) % len(PALETTE)]


def validate_color(color):
    if not isinstance(color, str) or not _HEX_RE.match(color):
        raise ToolError("colour must be a hex string like '#FFE94A', got %r" % (color,))
    return color


def today_anchor():
    """Today at 00:00:00Z."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00Z")


def default_copy(name):
    """Generic station-ID copy plus a bracketed tag line naming the channel."""
    return list(BUMPER_POOL) + ["[%s]" % name]


def _shorten(text, limit=60):
    """Trim ``text`` to ``limit`` characters on a word boundary with an ellipsis."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    cut = head.rsplit(" ", 1)[0]
    if not cut:
        cut = head
    return cut + "\u2026"


def usable_title(meta, identifier):
    """The item's own ``metadata.title`` if it says something useful, else ``None``.

    ``build.clean_title`` already strips markup, drops a trailing media
    extension, and substitutes the identifier when the title is empty, equals
    the identifier, or is a bare reel number.  Comparing its result with the
    empty-title fallback therefore tells us whether the uploader supplied a
    real name.
    """
    raw = ((meta or {}).get("metadata") or {}).get("title")
    fallback = build.clean_title("", identifier)
    cleaned = build.clean_title(raw, identifier)
    if cleaned and cleaned != fallback:
        return cleaned
    return None


def source_form(channel):
    """``'query'`` or ``'identifiers'`` for a normalized channel dict."""
    return "query" if channel["query"] is not None else "identifiers"


# ---------------------------------------------------------------- rendering --


def _quote(text):
    """Double-quote and escape a scalar for the yamlish YAML subset."""
    out = ['"']
    for ch in str(text):
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def render_channel(spec):
    """Render a channel spec dict into yamlish-compatible YAML text."""
    lines = [
        "# Generated by publish/channel_tool.py - edit freely.",
        "id: %s" % _quote(spec["id"]),
        "name: %s" % _quote(spec["name"]),
        "color: %s" % _quote(spec["color"]),
        "logomark:",
        "  type: pixel",
        "  rows:",
    ]
    for row in spec["rows"]:
        lines.append("    - %s" % _quote(row))

    lines.append("source:")
    if spec["query"] is not None:
        lines.append("  query: %s" % _quote(spec["query"]))
    else:
        identifiers = ", ".join(_quote(i) for i in spec["identifiers"])
        lines.append("  identifiers: [%s]" % identifiers)
        if spec["expand"]:
            lines.append("  expand_files: true")
        if spec["file_match"]:
            lines.append("  file_match: %s" % _quote(spec["file_match"]))
    lines.append("  limit: %d" % spec["limit"])

    lines.append("schedule:")
    lines.append("  anchor: %s" % _quote(spec["anchor"]))
    lines.append("  start_index: %d" % spec["start_index"])

    lines.append("bumpers:")
    lines.append("  copy:")
    for line in spec["copy"]:
        lines.append("    - %s" % _quote(line))
    return "\n".join(lines) + "\n"


def _emit(args, spec):
    """Render, self-validate, and (unless ``--dry-run``) write one channel."""
    text = render_channel(spec)
    path = os.path.join(args.channels, spec["id"] + ".yaml")
    # Guarantee the file we produce actually loads through the baker.
    data = yamlish.load(text)
    build.normalize_channel(spec["id"], data, path)

    if args.dry_run:
        sys.stdout.write(text)
        return 0

    if os.path.exists(path) and not args.force:
        raise ToolError(
            "channel file already exists: %s (pass --force to overwrite)" % path
        )
    os.makedirs(args.channels, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    print("wrote %s" % path, file=sys.stderr)
    return 0


def _check_limit(limit):
    if limit is not None and limit <= 0:
        raise ToolError("--limit must be a positive integer, got %r" % (limit,))
    return limit


def _check_anchor(anchor):
    if anchor is None:
        return today_anchor()
    build.parse_iso_z(anchor)  # raises BakeError for a bad instant
    return anchor


def _derive_query_base(query):
    """Best-effort short name for a query channel (collection then identifier)."""
    for field in ("collection", "identifier"):
        match = re.search(r'%s:"?([A-Za-z0-9._-]+)' % field, query)
        if match:
            return match.group(1)
    return "query-channel"


# ---------------------------------------------------------------- commands --


def _cmd_from(args):
    identifier = parse_identifier(args.archive_from)
    meta = archiveorg.metadata(identifier, cache_dir=args.cache, offline=args.offline)
    videos = archiveorg.list_videos((meta or {}).get("files"))
    count = len(videos)
    total_seconds = sum(length for _, length in videos)
    hours = total_seconds / 3600.0

    print(
        "%s: %d playable video file(s), %.1f hours total"
        % (identifier, count, hours),
        file=sys.stderr,
    )
    if count == 0:
        print(
            "warning: %r has no playable video files; the baker will skip it"
            % (identifier,),
            file=sys.stderr,
        )

    expand = count > 1
    limit = _check_limit(args.limit)
    if limit is None:
        limit = count if expand else 1
    if expand:
        print(
            "  -> expand_files: true, limit %d (one programme per video file)" % limit,
            file=sys.stderr,
        )
    else:
        print("  -> one programme per item, limit %d" % limit, file=sys.stderr)

    name = args.name if args.name else None
    if name is None:
        title = usable_title(meta, identifier)
        if title:
            name = _shorten(title.upper())
        else:
            name = _shorten(prettify(identifier))
            print(
                "using the item id for the name (no usable title); "
                "pass --name to override",
                file=sys.stderr,
            )
    # The id is slugified from the identifier either way, so the filename stays
    # stable and predictable whatever the item's title happens to say.
    default_id = slugify(prettify(identifier))
    channel_id = validate_id(args.channel_id if args.channel_id else default_id)
    color = validate_color(args.color if args.color else pick_color(args.channels))

    spec = {
        "id": channel_id,
        "name": name,
        "color": color,
        "rows": pick_logomark(channel_id),
        "query": None,
        "identifiers": [identifier],
        "expand": expand,
        "file_match": args.file_match,
        "limit": limit,
        "anchor": _check_anchor(args.anchor),
        "start_index": 0,
        "copy": default_copy(name),
    }
    return _emit(args, spec)


def _cmd_query(args):
    query = (args.query or "").strip()
    if not query:
        raise ToolError("--from-query must not be empty")

    name = args.name if args.name else prettify(_derive_query_base(query))
    channel_id = validate_id(args.channel_id if args.channel_id else slugify(name))
    color = validate_color(args.color if args.color else pick_color(args.channels))
    limit = _check_limit(args.limit)
    if limit is None:
        limit = build.DEFAULT_LIMIT

    spec = {
        "id": channel_id,
        "name": name,
        "color": color,
        "rows": pick_logomark(channel_id),
        "query": query,
        "identifiers": [],
        "expand": False,
        "file_match": args.file_match,
        "limit": limit,
        "anchor": _check_anchor(args.anchor),
        "start_index": 0,
        "copy": default_copy(name),
    }
    return _emit(args, spec)


def _cmd_check(args):
    directory = args.channels
    if not os.path.isdir(directory):
        raise ToolError("channels directory not found: %s" % directory)
    try:
        channels = build.load_channels(directory)
    except build.BakeError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    for channel in channels:
        print(
            "ok\t%s\t%s\t%s\tlimit=%d"
            % (channel["id"], channel["name"], source_form(channel), channel["limit"])
        )
    print("%d channel(s) valid" % len(channels))
    return 0


def _cmd_list(args):
    directory = args.channels
    if not os.path.isdir(directory):
        raise ToolError("channels directory not found: %s" % directory)
    channels = build.load_channels(directory)
    for channel in channels:
        print(
            "%s\t%s\t%s\tlimit=%d"
            % (channel["id"], channel["name"], source_form(channel), channel["limit"])
        )
    return 0


def _run(args):
    if args.check:
        return _cmd_check(args)
    if args.list_channels:
        return _cmd_list(args)
    if args.query is not None:
        return _cmd_query(args)
    return _cmd_from(args)


# ------------------------------------------------------------------- parser --


def _build_parser():
    parser = argparse.ArgumentParser(
        prog="channel_tool.py",
        description="Create and inspect NeonStarTV channel YAML files.",
    )
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument(
        "--from",
        dest="archive_from",
        metavar="URL|ID",
        help="archive.org item URL or identifier to turn into a channel",
    )
    actions.add_argument(
        "--from-query",
        dest="query",
        metavar="QUERY",
        help="archive.org advancedsearch query to turn into a channel",
    )
    actions.add_argument(
        "--check",
        action="store_true",
        help="validate every channel file under --channels",
    )
    actions.add_argument(
        "--list",
        dest="list_channels",
        action="store_true",
        help="print the channels under --channels",
    )

    parser.add_argument("--name", default=None, help="channel display name")
    parser.add_argument("--id", dest="channel_id", default=None, help="channel id / filename stem")
    parser.add_argument("--color", default=None, help="accent colour, e.g. '#FFE94A'")
    parser.add_argument("--limit", type=int, default=None, help="max programmes")
    parser.add_argument("--match", dest="file_match", default=None, metavar="REGEX",
                        help="source.file_match regex (with --from)")
    parser.add_argument("--anchor", default=None, metavar="ISO8601Z",
                        help="schedule anchor (default: today 00:00:00Z)")
    parser.add_argument("--channels", default="channels", metavar="DIR",
                        help="channel YAML directory (default: channels)")
    parser.add_argument("--cache", default=".cache", metavar="DIR",
                        help="archive.org response cache (default: .cache)")
    parser.add_argument("--offline", action="store_true",
                        help="serve archive.org responses from the cache only")
    parser.add_argument("--dry-run", dest="dry_run", action="store_true",
                        help="print the YAML and write nothing")
    parser.add_argument("--force", action="store_true",
                        help="overwrite an existing channel file")
    return parser


def main(argv=None):
    parser = _build_parser()
    args = parser.parse_args(argv)

    if not any((args.archive_from is not None, args.query is not None,
                args.check, args.list_channels)):
        parser.error("nothing to do: pass --from, --from-query, --check or --list")

    try:
        return _run(args)
    except ToolError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    except archiveorg.ArchiveOrgError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    except build.BakeError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
