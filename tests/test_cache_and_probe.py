"""Tests for archive.org cache TTL / pruning and the media URL prober."""

import json
import os
import shutil
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLISH = os.path.join(ROOT, "publish")
if PUBLISH not in sys.path:
    sys.path.insert(0, PUBLISH)

import archiveorg  # noqa: E402
import probe_media  # noqa: E402


class CacheTtlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neonstartv-cache-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_read_cache_respects_max_age(self):
        url = "https://archive.org/metadata/demo-item"
        archiveorg._write_cache(self.tmp, url, '{"metadata": {"title": "Demo"}}')
        path = archiveorg.cache_path(self.tmp, url)

        # Fresh cache hits with generous TTL
        self.assertEqual(archiveorg._read_cache(self.tmp, url, max_age=3600)["metadata"]["title"], "Demo")

        # Age file by 2 hours -> expires with 1 hour TTL, still hits without TTL
        old = time.time() - 7200
        os.utime(path, (old, old))
        self.assertIsNone(archiveorg._read_cache(self.tmp, url, max_age=3600))
        self.assertIsNotNone(archiveorg._read_cache(self.tmp, url, max_age=None))

    def test_offline_ignores_max_age(self):
        url = "https://archive.org/metadata/demo-offline"
        archiveorg._write_cache(self.tmp, url, '{"metadata": {"title": "OldButCached"}}')
        path = archiveorg.cache_path(self.tmp, url)
        old = time.time() - 999999
        os.utime(path, (old, old))

        payload = archiveorg._fetch_json(url, self.tmp, offline=True, max_age=10)
        self.assertEqual(payload["metadata"]["title"], "OldButCached")

    def test_prune_cache_removes_only_stale_json(self):
        old_url = "https://archive.org/metadata/stale"
        new_url = "https://archive.org/metadata/fresh"
        archiveorg._write_cache(self.tmp, old_url, "{}")
        archiveorg._write_cache(self.tmp, new_url, "{}")
        old_path = archiveorg.cache_path(self.tmp, old_url)
        new_path = archiveorg.cache_path(self.tmp, new_url)
        old_ts = time.time() - 10000
        os.utime(old_path, (old_ts, old_ts))

        removed = archiveorg.prune_cache(self.tmp, max_age=3600)
        self.assertEqual(removed, 1)
        self.assertFalse(os.path.exists(old_path))
        self.assertTrue(os.path.exists(new_path))


class ProbeMediaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neonstartv-probe-")
        os.makedirs(os.path.join(self.tmp, "manifests", "ch1"))
        with open(os.path.join(self.tmp, "lineup.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "channels": [{
                    "id": "ch1",
                    "versions": [{"v": 1, "manifest": "manifests/ch1/v1.json"}],
                }]
            }, fh)
        with open(os.path.join(self.tmp, "manifests", "ch1", "v1.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "items": [
                    {"id": "item-ok", "mp4": "video ok.mp4", "duration": 100},
                    {"id": "item-bad", "mp4": "missing.mp4", "duration": 100},
                    {"id": "item-ok", "mp4": "video ok.mp4", "duration": 100},
                ]
            }, fh)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_collect_targets_deduplicates_and_quotes(self):
        targets = probe_media.collect_targets(self.tmp)
        self.assertEqual(len(targets), 2)
        self.assertIn("video%20ok.mp4", targets[0][3])

    def test_probe_targets_reports_failures(self):
        targets = probe_media.collect_targets(self.tmp)
        def fake_probe(url, timeout):
            return (True, "206") if "item-ok" in url else (False, "HTTP 404")

        checked, failures = probe_media.probe_targets(targets, prober=fake_probe, workers=2)
        self.assertEqual(checked, 2)
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]["id"], "item-bad")
        self.assertEqual(failures[0]["error"], "HTTP 404")


if __name__ == "__main__":
    unittest.main()
