#!/usr/bin/env python3
"""Export the repo as a clean starter tree for someone else to brand.

``python3 publish/export_template.py --out /tmp/my-tv --name "Your TV"`` copies
an explicit allowlist of portable release files and directories (client, publish
scripts, docs, examples, tests, assets, server, Makefile, licences) and rejects
any symlinks inside the exported tree, so untracked personal files (``.env``,
notes, caches, channels, baked data) can never leak into a starter export. It
then writes a fresh ``site.yaml`` carrying the given name.
"""

import argparse
import os
import shutil
import sys

# Explicit allowlist of root files and directories that belong in a clean starter.
RELEASE_FILES = (
    ".gitignore",
    "AGENT.md",
    "LICENSE",
    "Makefile",
    "NOTICE",
    "README.md",
    "serve.py",
)
RELEASE_DIRS = (
    "assets",
    "client",
    "docs",
    "examples",
    "publish",
    "tests",
)
# Build caches and OS litter, skipped wherever they appear inside allowed dirs.
SKIPPED_NAMES = {"__pycache__", ".DS_Store", ".hyperframes"}
SKIPPED_SUFFIXES = (".pyc",)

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


class TemplateError(RuntimeError):
    """Raised when the export cannot proceed (e.g. non-empty target or symlink)."""


def _quote(value):
    """Render a string as a double-quoted scalar the yamlish subset accepts."""
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return '"%s"' % text


def render_site(name):
    """Return the text of a fresh ``site.yaml`` for the given display name."""
    return SITE_TEMPLATE.format(name=_quote(name))


def _is_skipped(name):
    return name in SKIPPED_NAMES or name.endswith(SKIPPED_SUFFIXES)


def _copy_file(src, dst):
    if os.path.islink(src):
        raise TemplateError("refusing to export symlink: %s" % src)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)


def _copy_dir(src_dir, dst_dir):
    if os.path.islink(src_dir):
        raise TemplateError("refusing to export symlink: %s" % src_dir)
    os.makedirs(dst_dir, exist_ok=True)
    for entry in sorted(os.listdir(src_dir)):
        if _is_skipped(entry):
            continue
        src_path = os.path.join(src_dir, entry)
        dst_path = os.path.join(dst_dir, entry)
        if os.path.islink(src_path):
            raise TemplateError("refusing to export symlink: %s" % src_path)
        if os.path.isdir(src_path):
            _copy_dir(src_path, dst_path)
        elif os.path.isfile(src_path):
            shutil.copy2(src_path, dst_path)


def export_tree(src_root, out_dir, name):
    """Copy the allowlisted starter tree from ``src_root`` to ``out_dir``.

    Raises :class:`TemplateError` when ``out_dir`` exists and is not empty, or
    when any file or directory inside the allowlist is a symlink.
    """
    src_root = os.path.abspath(src_root)
    out_dir = os.path.abspath(out_dir)

    if os.path.exists(out_dir):
        if not os.path.isdir(out_dir):
            raise TemplateError("%s exists and is not a directory" % out_dir)
        if os.listdir(out_dir):
            raise TemplateError("%s already exists and is not empty" % out_dir)
    elif os.path.islink(out_dir):
        raise TemplateError("%s exists and is not a directory" % out_dir)

    os.makedirs(out_dir, exist_ok=True)

    for rel in RELEASE_FILES:
        src = os.path.join(src_root, rel)
        if os.path.lexists(src):
            _copy_file(src, os.path.join(out_dir, rel))

    for rel in RELEASE_DIRS:
        src = os.path.join(src_root, rel)
        if os.path.lexists(src):
            if os.path.islink(src):
                raise TemplateError("refusing to export symlink: %s" % src)
            if os.path.isdir(src):
                _copy_dir(src, os.path.join(out_dir, rel))

    site_path = os.path.join(out_dir, "site.yaml")
    with open(site_path, "w", encoding="utf-8") as handle:
        handle.write(render_site(name))
    return site_path


def _print_summary(out_dir, name):
    print("Exported a clean starter to %s (site.yaml name: %s)." % (out_dir, name))
    print("")
    print("Next steps:")
    print("  cd %s" % out_dir)
    print("  python3 publish/init.py --name \"%s\"   # add a first channel" % name)
    print("  make publish   # bake the channels into data/")
    print("  make dist      # assemble the static tree in dist/")
    print("  make serve     # open http://127.0.0.1:8899/")
    print("")
    print("Add more content with python3 publish/channel_tool.py --from <url>.")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Export a clean NeonStarTV starter tree (allowlisted release files only)."
    )
    parser.add_argument("--out", required=True, metavar="DIR",
                        help="destination directory; must be absent or empty")
    parser.add_argument("--name", default="Your TV",
                        help="display name written to the fresh site.yaml")
    args = parser.parse_args(argv)

    src_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        export_tree(src_root, args.out, args.name)
    except (TemplateError, OSError, shutil.Error) as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 1

    _print_summary(os.path.abspath(args.out), args.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
