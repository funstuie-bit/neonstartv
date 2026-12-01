#!/usr/bin/env python3
"""Export the repo as a clean starter tree for someone else to brand.

``python3 publish/export_template.py --out /tmp/my-tv --name "Your TV"`` copies
the source tree (client, publish scripts, docs, examples, tests, Makefile) but
leaves behind everything instance-owned - ``channels/``, ``data/``, ``dist/``,
the fetch cache, VCS metadata and bytecode - and writes a fresh ``site.yaml``
carrying the given name.
"""

import argparse
import os
import shutil
import sys

# Directories that belong to a local checkout, not to the released template
# (`mp3/` is scratch space for sourcing bumper music).
EXCLUDED_DIRS = {"channels", "data", "dist", "releases", ".cache", ".git", ".omp",
                 "__pycache__", "mp3", "demo_vid"}
EXCLUDED_PREFIXES = ("brag-output-",)
EXCLUDED_SUFFIXES = (".pyc",)
# The instance's own branding is replaced with a fresh one.
EXCLUDED_FILES = {"site.yaml"}
# Build caches and OS litter, dropped wherever they appear.
EXCLUDED_ANYWHERE = {"__pycache__", ".DS_Store", ".hyperframes"}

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
    """Raised when the export cannot proceed (e.g. a non-empty destination)."""


def _quote(value):
    """Render a string as a double-quoted scalar the yamlish subset accepts."""
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return '"%s"' % text


def render_site(name):
    """Return the text of a fresh ``site.yaml`` for the given display name."""
    return SITE_TEMPLATE.format(name=_quote(name))


def make_ignore(src_root):
    """Return a ``shutil.copytree`` ignore callable for the source root.

    Instance-owned directories are only excluded at the root, so a nested
    ``examples/channels/`` (sample definitions, not the live set) is kept.
    Bytecode, OS litter and frame-cache directories are dropped wherever they
    appear.
    """
    src_abs = os.path.abspath(src_root)

    def _ignore(directory, names):
        at_root = os.path.abspath(directory) == src_abs
        ignored = []
        for name in names:
            if name in EXCLUDED_ANYWHERE or name.endswith(EXCLUDED_SUFFIXES):
                ignored.append(name)
            elif at_root and (
                name in EXCLUDED_DIRS
                or name in EXCLUDED_FILES
                or name.startswith(EXCLUDED_PREFIXES)
            ):
                ignored.append(name)
        return ignored

    return _ignore


def export_tree(src_root, out_dir, name):
    """Copy ``src_root`` to ``out_dir`` as a clean starter; return the written path.

    Raises :class:`TemplateError` when ``out_dir`` exists and is not empty.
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

    shutil.copytree(src_root, out_dir, ignore=make_ignore(src_root), dirs_exist_ok=True)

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
        description="Export a clean NeonStarTV starter tree (no instance data)."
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
