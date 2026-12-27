"""Offline deployment tests for the packed guide."""

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from publish.bundle import bundle


class BundleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "data"
        self.root.mkdir()
        self.active = {"manifest": "manifests/tv/v2.json", "details": "details/tv/v2.json"}
        self.lineup = {"channels": [{"versions": [self.active, {"manifest": "manifests/tv/v1.json"}]}]}
        self.write("lineup.json", self.lineup)

    def write(self, name, doc):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc), encoding="utf-8")

    def test_active_only_and_details_stay_lazy(self):
        active = {"items": [{"title": "Café"}], "platform": "platform/neon.json"}
        expected = {"site.json": {"name": "TV"}, "platform/neon.json": {"bumps": []},
                    self.active["manifest"]: active}
        for name, doc in expected.items():
            self.write(name, doc)
        self.write("manifests/tv/v1.json", {"items": []})
        self.write(self.active["details"], {"items": []})
        bundle(self.root)
        packed = json.loads((self.root / "lineup.json").read_text(encoding="utf-8"))
        self.assertEqual(packed.pop("startup"), expected)
        self.assertEqual(packed, self.lineup)

    def test_missing_files_keep_their_pointers(self):
        bundle(self.root)
        packed = json.loads((self.root / "lineup.json").read_text(encoding="utf-8"))
        self.assertEqual(packed, self.lineup)

    def test_custom_manifest_paths_still_use_split_requests(self):
        self.active["manifest"] = "custom/tv.json"
        self.write("lineup.json", self.lineup)
        self.write("site.json", {"name": "TV"})
        bundle(self.root)
        packed = json.loads((self.root / "lineup.json").read_text(encoding="utf-8"))
        self.assertEqual(packed.pop("startup"), {"site.json": {"name": "TV"}})
        self.assertEqual(packed, self.lineup)

    def test_malformed_optional_file_preserves_original_lineup(self):
        original = (self.root / "lineup.json").read_bytes()
        for invalid in (b"{", b'{"accent": NaN}'):
            with self.subTest(invalid=invalid):
                (self.root / "site.json").write_bytes(invalid)
                with contextlib.redirect_stderr(io.StringIO()) as warnings:
                    bundle(self.root)
                self.assertIn("unpacked guide", warnings.getvalue())
                self.assertEqual((self.root / "lineup.json").read_bytes(), original)

    def test_failed_replace_preserves_original_lineup(self):
        original = (self.root / "lineup.json").read_bytes()
        self.write("site.json", {"name": "TV"})
        with patch.object(Path, "replace", side_effect=OSError("disk full")):
            with contextlib.redirect_stderr(io.StringIO()) as warnings:
                bundle(self.root)
        self.assertIn("disk full", warnings.getvalue())
        self.assertEqual((self.root / "lineup.json").read_bytes(), original)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["lineup.json", "site.json"])

    def test_rejects_traversal_in_platform(self):
        self.write(self.active["manifest"], {"platform": "platform/../../private.json"})
        with self.assertRaises(ValueError):
            bundle(self.root)

    def test_rejects_symlinks_outside_data(self):
        (self.root / "manifests").symlink_to(self.root.parent, target_is_directory=True)
        with self.assertRaises(ValueError):
            bundle(self.root)

    def test_never_writes_through_a_symlink(self):
        lineup = self.root / "lineup.json"
        original = lineup.rename(self.root.parent / "original.json")
        lineup.symlink_to(original)
        with self.assertRaises(ValueError):
            bundle(self.root)
        self.assertEqual(json.loads(original.read_text()), self.lineup)
