"""Pack the active guide into the deployment copy of lineup.json."""

import json
from pathlib import Path
import sys


def bundle(data_dir):
    root = Path(data_dir)
    lineup_path = root / "lineup.json"
    if root.is_symlink() or lineup_path.is_symlink():
        raise ValueError("refusing to overwrite a symlinked lineup")
    lineup = json.loads(lineup_path.read_text(encoding="utf-8"))
    startup = {}

    def include(name, prefix):
        if not name:
            return None
        if not name.startswith(prefix) or not name.endswith(".json") or ".." in Path(name).parts:
            raise ValueError("invalid guide path: %s" % name)
        path = root / name
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("guide path outside data: %s" % name)
        if name not in startup and path.is_file():
            startup[name] = json.loads(path.read_text(encoding="utf-8"))
        return startup.get(name)

    include("site.json", "")
    for channel in lineup["channels"]:
        versions = channel.get("versions")
        if versions:
            manifest = include(versions[0].get("manifest"), "manifests/")
            if manifest:
                include(manifest.get("platform"), "platform/")

    lineup["startup"] = startup
    lineup_path.write_text(json.dumps(lineup, ensure_ascii=False, separators=(",", ":")) + "\n",
                           encoding="utf-8")


if __name__ == "__main__":
    bundle(sys.argv[1])
