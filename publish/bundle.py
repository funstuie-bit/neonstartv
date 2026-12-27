"""Optionally pack the active guide into the deployment copy of lineup.json."""

import json
from pathlib import Path
import shutil
import sys
import tempfile


def bundle(data_dir):
    root = Path(data_dir)
    lineup_path = root / "lineup.json"
    if root.is_symlink() or lineup_path.is_symlink():
        raise ValueError("refusing to overwrite a symlinked lineup")
    startup = {}

    def include(name, prefix):
        if not name:
            return None
        if ".." in Path(name).parts or Path(name).is_absolute():
            raise ValueError("invalid guide path: %s" % name)
        if not name.startswith(prefix) or not name.endswith(".json"):
            return None  # Custom paths still work via the client's individual requests.
        path = root / name
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("guide path outside data: %s" % name)
        if name not in startup and path.is_file():
            doc = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(doc, dict):
                startup[name] = doc
        return startup.get(name)

    # Packing is optional. Keep the copied lineup intact if a document is
    # unreadable or the destination cannot accommodate a larger file.
    try:
        lineup = json.loads(lineup_path.read_text(encoding="utf-8"))
        include("site.json", "")
        for channel in lineup["channels"]:
            versions = channel.get("versions")
            if versions:
                manifest = include(versions[0].get("manifest"), "manifests/")
                if manifest:
                    include(manifest.get("platform"), "platform/")
        if not startup:
            return
        lineup["startup"] = startup
        try:
            content = json.dumps(lineup, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        except ValueError as exc:
            # Python accepts non-finite numbers that would break JSON.parse on the entire guide.
            print("warning: using unpacked guide: %s" % exc, file=sys.stderr)
            return
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            packed = Path(tmp) / "lineup.json"
            packed.write_text(content + "\n", encoding="utf-8")
            shutil.copymode(lineup_path, packed)
            packed.replace(lineup_path)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print("warning: using unpacked guide: %s" % exc, file=sys.stderr)


if __name__ == "__main__":
    bundle(sys.argv[1])
