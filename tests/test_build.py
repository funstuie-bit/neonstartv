"""Tests for the publisher pipeline (publish/build.py, publish/archiveorg.py).

All tests are offline and deterministic: archive.org responses come from
prefilled cache entries built from the JSON fixtures under tests/fixtures/.
"""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(ROOT, "publish") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "publish"))

import archiveorg  # noqa: E402
import build  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures")
CHANNELS = os.path.join(FIXTURES, "channels")
QUERY = "mediatype:movies AND collection:democollection"


def load_fixture(*parts):
    with open(os.path.join(FIXTURES, *parts), "r", encoding="utf-8") as handle:
        return json.load(handle)


class PickVideoTests(unittest.TestCase):
    def test_prefers_h264_or_mpeg4(self):
        files = [
            {"name": "plain.mp4", "format": "512Kb MPEG4", "length": "10.5"},
            {"name": "hd.mp4", "format": "h.264", "length": "20.25"},
        ]
        self.assertEqual(archiveorg.pick_video(files), ("plain.mp4", 10.5))

    def test_prefers_h264_when_first(self):
        files = [
            {"name": "hd.mp4", "format": "h.264 IA", "length": "30"},
            {"name": "plain.mp4", "format": "Cinepack", "length": "40"},
        ]
        self.assertEqual(archiveorg.pick_video(files), ("hd.mp4", 30.0))

    def test_falls_back_to_first_mp4(self):
        files = [
            {"name": "x.mp4", "format": "Cinepack", "length": "10"},
            {"name": "y.mp4", "format": "MPEG2", "length": "20"},
        ]
        self.assertEqual(archiveorg.pick_video(files), ("x.mp4", 10.0))

    def test_ignores_non_mp4_and_bad_lengths(self):
        self.assertEqual(
            archiveorg.pick_video([{"name": "a.ogg", "format": "Ogg", "length": "5"}]),
            (None, None),
        )
        self.assertEqual(
            archiveorg.pick_video([{"name": "a.mp4", "format": "h.264", "length": ""}]),
            (None, None),
        )
        self.assertEqual(
            archiveorg.pick_video([{"name": "a.mp4", "format": "h.264", "length": "0"}]),
            (None, None),
        )

    def test_empty_files(self):
        self.assertEqual(archiveorg.pick_video([]), (None, None))
        self.assertEqual(archiveorg.pick_video(None), (None, None))


class BakeRuleTests(unittest.TestCase):
    def test_duration_rules(self):
        self.assertEqual(build.validate_duration(10), 10)
        for bad in (0, -3, 10.5, "10", True, None):
            with self.assertRaises(build.BakeError):
                build.validate_duration(bad)

    def test_out_s_rules(self):
        self.assertEqual(build.validate_out_s(5, 10), 5)
        for bad, duration in ((0, 10), (10, 10), (11, 10), (-1, 10), (5.5, 10), ("5", 10)):
            with self.assertRaises(build.BakeError):
                build.validate_out_s(bad, duration)

    def test_start_index_rules(self):
        self.assertEqual(build.check_start_index(0, 5), 0)
        self.assertEqual(build.check_start_index(4, 5), 4)
        for bad, count in ((5, 5), (-1, 5), ("0", 5), (1, 0)):
            with self.assertRaises(build.BakeError):
                build.check_start_index(bad, count)


class BuildItemTests(unittest.TestCase):
    def test_builds_item_and_detail(self):
        meta = load_fixture("meta", "demo-item-a.json")
        item, detail, warning = build.build_item("demo-item-a", meta, out_s=None)
        self.assertIsNone(warning)
        self.assertEqual(item["id"], "demo-item-a")
        self.assertEqual(item["mp4"], "demo-item-a.mp4")
        self.assertEqual(item["duration"], 900)
        self.assertEqual(item["title"], "Demo Item A")
        self.assertEqual(item["year"], "1993")
        self.assertNotIn("outS", item)
        self.assertEqual(detail["description"], "The first fixture item.")
        self.assertEqual(detail["licenseurl"], "http://creativecommons.org/licenses/by/4.0/")
        self.assertEqual(detail["collection"], ["democollection", "test-fixtures"])

    def test_skips_item_without_video(self):
        meta = load_fixture("meta", "demo-item-c.json")
        item, detail, warning = build.build_item("demo-item-c", meta)
        self.assertIsNone(item)
        self.assertIsNone(detail)
        self.assertIn("mp4", warning)

    def test_drops_out_of_range_out_s(self):
        meta = load_fixture("meta", "demo-item-a.json")
        item, _, warning = build.build_item("demo-item-a", meta, out_s=900)
        self.assertIsNotNone(item)
        self.assertNotIn("outS", item)
        self.assertIn("outS", warning)

    def test_valid_out_s_is_baked(self):
        meta = load_fixture("meta", "demo-item-a.json")
        item, _, warning = build.build_item("demo-item-a", meta, out_s=90)
        self.assertIsNone(warning)
        self.assertEqual(item["outS"], 90)

    def test_duration_must_be_int_positive(self):
        meta = {
            "metadata": {"title": "Zero"},
            "files": [{"name": "z.mp4", "format": "h.264", "length": "0.4"}],
        }
        item, _, warning = build.build_item("zero", meta)
        self.assertIsNone(item)
        self.assertIn("duration", warning)


class TimeTests(unittest.TestCase):
    def test_parse_iso_z(self):
        expected = int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
        self.assertEqual(build.parse_iso_z("2026-01-01T00:00:00Z"), expected)

    def test_parse_iso_z_rejects_garbage(self):
        for bad in ("not a date", "", None):
            with self.assertRaises(build.BakeError):
                build.parse_iso_z(bad)


class VersionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neon-version-")
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_fresh_channel_starts_at_one(self):
        self.assertEqual(build.next_version(self.tmp, "demo-channel"), 1)
        self.assertEqual(build.existing_versions(self.tmp, "demo-channel"), [])

    def test_increments_past_existing_versions(self):
        manifests = os.path.join(self.tmp, "manifests", "demo-channel")
        os.makedirs(manifests)
        with open(os.path.join(manifests, "v1.json"), "w", encoding="utf-8") as handle:
            handle.write("{}")
        self.assertEqual(build.next_version(self.tmp, "demo-channel"), 2)
        with open(os.path.join(manifests, "v7.json"), "w", encoding="utf-8") as handle:
            handle.write("{}")
        self.assertEqual(build.next_version(self.tmp, "demo-channel"), 8)
        self.assertEqual(build.existing_versions(self.tmp, "demo-channel"), [1, 7])


class ChannelValidationTests(unittest.TestCase):
    def test_id_must_match_filename_stem(self):
        data = {"id": "other", "name": "N", "color": "#fff", "source": {"query": "q"},
                "schedule": {"anchor": "2026-01-01T00:00:00Z", "start_index": 0}}
        with self.assertRaises(build.BakeError):
            build.normalize_channel("demo-channel", data, "demo-channel.yaml")

    def test_source_requires_exactly_one_form(self):
        base = {"id": "c", "name": "N", "color": "#fff",
                "schedule": {"anchor": "2026-01-01T00:00:00Z", "start_index": 0}}
        with self.assertRaises(build.BakeError):
            build.normalize_channel("c", base, "c.yaml")
        both = dict(base, source={"query": "q", "identifiers": ["a"]})
        with self.assertRaises(build.BakeError):
            build.normalize_channel("c", both, "c.yaml")

    def test_missing_required_field(self):
        data = {"id": "c", "color": "#fff", "source": {"query": "q"},
                "schedule": {"anchor": "2026-01-01T00:00:00Z", "start_index": 0}}
        with self.assertRaises(build.BakeError):
            build.normalize_channel("c", data, "c.yaml")

    def test_logomark_passthrough(self):
        data = {"id": "c", "name": "N", "color": "#fff", "source": {"query": "q"},
                "schedule": {"anchor": "2026-01-01T00:00:00Z", "start_index": 0},
                "logomark": {"type": "pixel", "rows": ["..cc.."]}}
        channel = build.normalize_channel("c", data, "c.yaml")
        self.assertEqual(channel["logomark"], {"type": "pixel", "rows": ["..cc.."]})


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neon-build-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.out = os.path.join(self.tmp, "data")
        self.cache = os.path.join(self.tmp, "cache")
        self._prefill_cache()

    def _prefill_cache(self):
        entries = [
            (
                archiveorg.search_url(QUERY, build.SEARCH_PAGE_ROWS, 1, sort="title asc"),
                ("search_democollection_p1.json",),
            ),
            (archiveorg.metadata_url("demo-item-a"), ("meta", "demo-item-a.json")),
            (archiveorg.metadata_url("demo-item-b"), ("meta", "demo-item-b.json")),
            (archiveorg.metadata_url("demo-item-c"), ("meta", "demo-item-c.json")),
        ]
        for url, fixture in entries:
            target = archiveorg.cache_path(self.cache, url)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(FIXTURES, *fixture), target)

    def bake(self, extra=None):
        argv = [
            "--channels", CHANNELS,
            "--out", self.out,
            "--cache", self.cache,
            "--offline",
        ]
        if extra:
            argv += extra
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = build.main(argv)
        self.assertEqual(code, 0, stderr.getvalue())
        return stdout.getvalue()

    def read_json(self, *parts):
        with open(os.path.join(self.out, *parts), "r", encoding="utf-8") as handle:
            return json.load(handle)

    def test_lineup_top_level_shape(self):
        self.bake()
        lineup = self.read_json("lineup.json")
        self.assertEqual(lineup["engine"], 2)
        self.assertEqual(lineup["audioBase"], "assets/bumpers/music/")
        self.assertRegex(lineup["generatedAt"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertEqual([c["id"] for c in lineup["channels"]], ["demo-channel", "query-channel"])

    def test_manifest_and_details_contract(self):
        self.bake()
        lineup = self.read_json("lineup.json")
        demo = next(c for c in lineup["channels"] if c["id"] == "demo-channel")
        self.assertEqual(demo["stats"]["items"], 2)
        self.assertEqual(demo["stats"]["videoSeconds"], 900 + 1235)

        ptr = demo["versions"][0]
        self.assertEqual(ptr["v"], 1)
        self.assertEqual(ptr["manifest"], "manifests/demo-channel/v1.json")
        self.assertEqual(ptr["details"], "details/demo-channel/v1.json")
        self.assertEqual(ptr["effectiveAtMs"], ptr["epochMs"])
        self.assertEqual(ptr["startIndex"], 0)

        manifest = self.read_json("manifests", "demo-channel", "v1.json")
        self.assertEqual(manifest["engine"], 2)
        self.assertEqual(manifest["channel"], "demo-channel")
        self.assertEqual(manifest["version"], 1)
        self.assertEqual(manifest["platform"], "platform/neon.json")
        self.assertEqual(manifest["audio"], [])
        self.assertEqual(len(manifest["items"]), 2)
        for item in manifest["items"]:
            self.assertIsInstance(item["duration"], int)
            self.assertGreater(item["duration"], 0)
            self.assertNotIn("outS", item)  # skim.outS is null for this channel
        self.assertTrue(all(b["active"] is True for b in manifest["bumps"]))
        self.assertEqual(manifest["bumps"][0]["slides"][0]["text"], "Back in a moment.")

        details = self.read_json("details", "demo-channel", "v1.json")
        self.assertEqual(details["channel"], "demo-channel")
        self.assertEqual(details["version"], 1)
        self.assertEqual(len(details["items"]), len(manifest["items"]))
        self.assertEqual(details["items"][0]["licenseurl"],
                         "http://creativecommons.org/licenses/by/4.0/")

    def test_query_channel_pagination_and_out_s(self):
        output = self.bake()
        lineup = self.read_json("lineup.json")
        query = next(c for c in lineup["channels"] if c["id"] == "query-channel")
        self.assertEqual(query["stats"]["items"], 2)

        manifest = self.read_json("manifests", "query-channel", "v1.json")
        for item in manifest["items"]:
            self.assertEqual(item["outS"], 45)
            self.assertLess(item["outS"], item["duration"])
        self.assertEqual(manifest["items"][0]["id"], "demo-item-a")
        self.assertEqual(manifest["items"][1]["id"], "demo-item-b")
        self.assertIn("query-channel", output)
        self.assertIn("demo-channel", output)

    def test_platform_file_uses_platform_copy(self):
        self.bake()
        platform = self.read_json("platform", "neon.json")
        self.assertEqual(platform["engine"], 2)
        self.assertEqual(platform["audio"], [])
        self.assertEqual(
            [b["slides"][0]["text"] for b in platform["bumps"]],
            ["Fixture platform identification.", "Fixture station break."],
        )
        self.assertTrue(all(b["active"] is True for b in platform["bumps"]))

    def test_platform_default_when_file_absent(self):
        bare = os.path.join(self.tmp, "bare-channels")
        os.makedirs(bare)
        shutil.copyfile(
            os.path.join(CHANNELS, "demo-channel.yaml"),
            os.path.join(bare, "demo-channel.yaml"),
        )
        argv = ["--channels", bare, "--out", self.out, "--cache", self.cache, "--offline"]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(build.main(argv), 0)
        platform = self.read_json("platform", "neon.json")
        self.assertEqual(
            [b["slides"][0]["text"] for b in platform["bumps"]],
            build.DEFAULT_PLATFORM_BUMPERS,
        )

    def test_second_bake_increments_version(self):
        self.bake()
        self.bake()
        lineup = self.read_json("lineup.json")
        demo = next(c for c in lineup["channels"] if c["id"] == "demo-channel")
        self.assertEqual(demo["versions"][0]["v"], 2)
        self.assertEqual(demo["versions"][0]["manifest"], "manifests/demo-channel/v2.json")
        self.assertEqual(sorted(v["v"] for v in demo["versions"]), [1, 2])
        self.read_json("manifests", "demo-channel", "v2.json")
        self.read_json("manifests", "demo-channel", "v1.json")

    def test_only_flag_bakes_one_channel(self):
        self.bake(["--only", "demo-channel"])
        lineup = self.read_json("lineup.json")
        self.assertEqual([c["id"] for c in lineup["channels"]], ["demo-channel"])

    def test_custom_engine_and_platform_id(self):
        self.bake(["--engine", "9", "--platform-id", "custom"])
        lineup = self.read_json("lineup.json")
        self.assertEqual(lineup["engine"], 9)
        manifest = self.read_json("manifests", "demo-channel", "v1.json")
        self.assertEqual(manifest["engine"], 9)
        self.assertEqual(manifest["platform"], "platform/custom.json")
        self.read_json("platform", "custom.json")

    def test_offline_without_cache_skips_channel(self):
        empty_cache = os.path.join(self.tmp, "empty-cache")
        argv = ["--channels", CHANNELS, "--out", self.out, "--cache", empty_cache, "--offline"]
        stderr = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
            self.assertEqual(build.main(argv), 0)
        lineup = self.read_json("lineup.json")
        self.assertEqual(lineup["channels"], [])
        self.assertIn("no cached response", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
