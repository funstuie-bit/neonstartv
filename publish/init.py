#!/usr/bin/env python3
"""Scaffold a fresh NeonStarTV instance in one command.

``python3 publish/init.py --dir my-tv --name "My TV"`` writes a minimal
``site.yaml`` (the branding), a single query channel
(``channels/first-channel.yaml``) that starts baking something watchable
immediately, and ``channels/_platform.yaml`` pointing the station IDs at the
bundled music pool. Existing files are never
overwritten, so it is safe to re-run.
"""

import argparse
import os
import sys

STARTER_CHANNEL_ID = "first-channel"
PLATFORM_FILE = "_platform.yaml"


# The instance configuration read by publish/build.py. Keep this in sync with
# build.DEFAULT_SITE and build.load_site: a missing file must stay harmless.
SITE_TEMPLATE = """\
name: {name}
logo_sub: PROGRAM GUIDE
tagline: "Like cable TV, but weirder."
standby_lede: "24/7 channels cut from Internet Archive video, all running on one shared clock."
source_label: ARCHIVE.ORG
accent: "#FFE94A"
accent2: "#00E5FF"
skin: neon
reactions:
  - ["laugh", "\U0001f602"]
  - ["fire", "\U0001f525"]
  - ["heart", "\u2764\ufe0f"]
"""

# A query channel over the Prelinger Archives: a huge, stable, public-domain-ish
# collection, with a format filter so nearly every item has a playable file.
CHANNEL_TEMPLATE = """\
# NeonStarTV channel definition.
# See docs/authoring-channels.md for every field.
id: {id}
name: {name}
color: "{color}"
family: films
description: "{description}"
logomark:
  type: pixel
  rows:
{rows}
source:
  query: 'mediatype:movies AND collection:prelinger AND format:MPEG4'
  limit: 40
  sort: 'title asc'
skim:
  outS: null
bumpers:
  copy:
{copy}
schedule:
  anchor: 2026-01-01T00:00:00Z
  start_index: 0
"""

# Network-level station IDs. Copy is omitted so the baker's generic defaults
# apply; the music glob is explicit because a fresh checkout ships the pool.
PLATFORM_TEMPLATE = """\
# Network-level station IDs between channels.
# See docs/authoring-channels.md for copy and music.
bumps:
  music: assets/bumpers/music/*.mp3
"""

CHANNEL_NAME = "PRELINGER CLASSICS"
CHANNEL_COLOR = "#FF6B00"
CHANNEL_DESCRIPTION = (
    "Public-domain films from the Prelinger Archives - industrial shorts, home "
    "movies and ephemeral oddities, all safe for the projector."
)
CHANNEL_LOGOMARK_ROWS = [
    "..cccc..",
    ".cckkcc.",
    "cck..kcc",
    "ck....kc",
    "ck....kc",
    "cck..kcc",
    ".cckkcc.",
    "..cccc..",
]
CHANNEL_COPY = [
    "you are watching a channel someone just made.",
    "every film here is older than the internet.",
    "the projector is warm and the seats are free.",
    "no adverts, no interruptions.",
    "[%s]" % CHANNEL_NAME.lower(),
    "somewhere a projector is still running.",
]


def _quote(value):
    """Render a string as a double-quoted scalar the yamlish subset accepts."""
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return '"%s"' % text


def render_site(name):
    """Return the text of a fresh ``site.yaml`` for the given display name."""
    return SITE_TEMPLATE.format(name=_quote(name))


def render_platform():
    """Return the text of a fresh platform bumper file."""
    return PLATFORM_TEMPLATE


def render_channel():
    """Return the text of the starter channel file."""
    rows = "\n".join('    - "%s"' % row for row in CHANNEL_LOGOMARK_ROWS)
    copy = "\n".join('    - "%s"' % line for line in CHANNEL_COPY)
    return CHANNEL_TEMPLATE.format(
        id=STARTER_CHANNEL_ID,
        name=CHANNEL_NAME,
        color=CHANNEL_COLOR,
        description=CHANNEL_DESCRIPTION.replace('"', '\\"'),
        rows=rows,
        copy=copy,
    )


def _write_if_absent(path, text):
    """Write ``text`` to ``path`` unless the file already exists. True if written."""
    if os.path.exists(path):
        return False
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return True


def scaffold(directory, name):
    """Create the starter tree under ``directory``; return ``(path, written)`` pairs.

    Each pair is ``(path, written)`` where ``written`` is False when an existing
    file was left untouched.
    """
    directory = os.path.abspath(directory)
    channels_dir = os.path.join(directory, "channels")
    os.makedirs(channels_dir, exist_ok=True)

    site_path = os.path.join(directory, "site.yaml")
    channel_path = os.path.join(channels_dir, STARTER_CHANNEL_ID + ".yaml")
    platform_path = os.path.join(channels_dir, PLATFORM_FILE)

    return [
        (site_path, _write_if_absent(site_path, render_site(name))),
        (channel_path, _write_if_absent(channel_path, render_channel())),
        (platform_path, _write_if_absent(platform_path, render_platform())),
    ]


def _print_summary(results, directory):
    for path, written in results:
        rel = os.path.relpath(path, directory)
        if written:
            print("wrote   %s" % rel)
        else:
            print("kept    %s (already exists)" % rel)

    print("")
    print("Next steps:")
    print("  make publish   # bake the channels into data/")
    print("  make dist      # assemble the static tree in dist/")
    print("  make serve     # open http://127.0.0.1:8899/")
    print("")
    print("Make it yours: edit site.yaml (name, tagline, colours, reactions).")
    print("Add content:")
    print("  python3 publish/channel_tool.py --from https://archive.org/details/<identifier>")
    print("or define a query channel in channels/<id>.yaml, then re-run make publish.")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Scaffold a fresh NeonStarTV instance (site.yaml + one channel)."
    )
    parser.add_argument("--name", default="My TV",
                        help="display name for the instance, written to site.yaml")
    parser.add_argument("--dir", default=".",
                        help="directory to scaffold in (created if missing)")
    args = parser.parse_args(argv)

    try:
        results = scaffold(args.dir, args.name)
    except OSError as exc:
        sys.stderr.write("error: could not scaffold %s: %s\n" % (args.dir, exc))
        return 1

    _print_summary(results, os.path.abspath(args.dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
