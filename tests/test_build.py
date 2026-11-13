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

    def test_prefers_the_mp4_derivative_over_a_huge_m4v_original(self):
        # archive.org keeps the 10 GB upload as .m4v and an 800 MB h.264 copy as
        # .mp4; streaming the original would be a needless tenfold transfer
        files = [
            {"name": "Film.m4v", "format": "MPEG4", "length": "8233.36", "source": "original"},
            {"name": "Film.mp4", "format": "h.264", "length": "8233.41", "source": "derivative"},
        ]
        self.assertEqual(archiveorg.pick_video(files), ("Film.mp4", 8233.41))

    def test_accepts_the_m4v_extension(self):
        # collection:vhskids uploads MPEG4 recordings as `.m4v`; they play in the
        # browser, and dropping them left channels with a warning instead of a show
        self.assertEqual(
            archiveorg.pick_video([{"name": "tape.m4v", "format": "MPEG4", "length": "7424.96"}]),
            ("tape.m4v", 7424.96),
        )
        self.assertEqual(
            archiveorg.list_videos(
                [
                    {"name": "B Tape.m4v", "format": "MPEG4", "length": "60"},
                    {"name": "A Tape.mp4", "format": "h.264", "length": "90"},
                    {"name": "A Tape.ia.mp4", "format": "h.264", "length": "90"},
                    {"name": "A Tape_512kb.mp4", "format": "h.264", "length": "90"},
                ]
            ),
            [("A Tape.mp4", 90.0), ("B Tape.m4v", 60.0)],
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
        self.assertIn("no usable video", warning)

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

    def test_override_replaces_title_and_year(self):
        meta = load_fixture("meta", "demo-item-a.json")
        item, _, warning = build.build_item(
            "demo-item-a", meta, override={"title": "Demo Item A (1989)", "year": "1989"}
        )
        self.assertIsNone(warning)
        self.assertEqual(item["title"], "Demo Item A (1989)")
        self.assertEqual(item["year"], "1989")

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

    def test_overrides_are_normalized(self):
        data = {
            "id": "c", "name": "N", "color": "#fff",
            "source": {
                "identifiers": ["a"],
                "overrides": {"a": {"title": "  Clean Title  ", "year": 1989}},
            },
            "schedule": {"anchor": "2026-01-01T00:00:00Z", "start_index": 0},
        }
        channel = build.normalize_channel("c", data, "c.yaml")
        self.assertEqual(
            channel["overrides"], {"a": {"title": "Clean Title", "year": "1989"}}
        )

    def test_overrides_must_name_a_channel_identifier(self):
        data = {
            "id": "c", "name": "N", "color": "#fff",
            "source": {"identifiers": ["a"], "overrides": {"b": {"year": 1989}}},
            "schedule": {"anchor": "2026-01-01T00:00:00Z", "start_index": 0},
        }
        with self.assertRaises(build.BakeError):
            build.normalize_channel("c", data, "c.yaml")

    def test_overrides_require_identifiers(self):
        data = {
            "id": "c", "name": "N", "color": "#fff",
            "source": {"query": "q", "overrides": {"a": {"year": 1989}}},
            "schedule": {"anchor": "2026-01-01T00:00:00Z", "start_index": 0},
        }
        with self.assertRaises(build.BakeError):
            build.normalize_channel("c", data, "c.yaml")

    def test_overrides_reject_bad_fields(self):
        base = {
            "id": "c", "name": "N", "color": "#fff",
            "source": {"identifiers": ["a"]},
            "schedule": {"anchor": "2026-01-01T00:00:00Z", "start_index": 0},
        }
        for spec in (
            {"a": {"year": "89"}},
            {"a": {"year": True}},
            {"a": {"title": "   "}},
            {"a": {"duration": 90}},
            {"a": "1989"},
        ):
            data = dict(base, source={"identifiers": ["a"], "overrides": spec})
            with self.assertRaises(build.BakeError):
                build.normalize_channel("c", data, "c.yaml")

    def test_logomark_passthrough(self):
        data = {"id": "c", "name": "N", "color": "#fff", "source": {"query": "q"},
                "schedule": {"anchor": "2026-01-01T00:00:00Z", "start_index": 0},
                "logomark": {"type": "pixel", "rows": ["..cc.."]}}
        channel = build.normalize_channel("c", data, "c.yaml")
        self.assertEqual(channel["logomark"], {"type": "pixel", "rows": ["..cc.."]})


class ChannelNumberTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neon-numbers-")
        self.addCleanup(shutil.rmtree, self.tmp)

    def _write(self, channel_id, extra=""):
        text = (
            "id: %s\nname: %s\ncolor: \"#fff\"\n%s"
            "source:\n  query: \"mediatype:movies\"\n"
            "schedule:\n  anchor: 2026-01-01T00:00:00Z\n  start_index: 0\n"
            % (channel_id, channel_id.upper(), extra)
        )
        with open(os.path.join(self.tmp, channel_id + ".yaml"), "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_default_order_is_alphabetical(self):
        for channel_id in ("alpha", "beta", "gamma"):
            self._write(channel_id)
        channels = build.load_channels(self.tmp)
        self.assertEqual([c["id"] for c in channels], ["alpha", "beta", "gamma"])
        self.assertEqual([c["number"] for c in channels], [1, 2, 3])

    def test_explicit_number_pulls_one_channel_forward(self):
        for channel_id in ("alpha", "beta", "gamma", "delta"):
            self._write(channel_id)
        self._write("delta", extra="number: 2\n")
        channels = build.load_channels(self.tmp)
        self.assertEqual([c["id"] for c in channels], ["alpha", "delta", "beta", "gamma"])
        self.assertEqual([c["number"] for c in channels], [1, 2, 3, 4])

    def test_duplicate_numbers_are_rejected(self):
        self._write("alpha", extra="number: 2\n")
        self._write("beta", extra="number: 2\n")
        with self.assertRaises(build.BakeError):
            build.load_channels(self.tmp)

    def test_bad_number_is_rejected(self):
        for bad in ("zero: 0\n", "text: \"four\"\n", "boolean: true\n"):
            field, value = bad.split(":", 1)
            data = {"id": "c", "name": "C", "color": "#fff", "number": None,
                    "source": {"query": "q"},
                    "schedule": {"anchor": "2026-01-01T00:00:00Z", "start_index": 0}}
            data["number"] = {"zero": 0, "text": "four", "boolean": True}[field]
            with self.assertRaises(build.BakeError):
                build.normalize_channel("c", data, "c.yaml")


class BumperMusicTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neon-music-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.music = os.path.join(self.tmp, "assets", "bumpers", "music")
        os.makedirs(self.music)

    def touch(self, name):
        path = os.path.join(self.music, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(b"ID3")
        return path

    def test_music_accepts_string_or_list(self):
        self.assertEqual(build.normalize_music("x/*.mp3", "c"), ["x/*.mp3"])
        self.assertEqual(build.normalize_music(["a/*.mp3", "b/*.mp3"], "c"),
                         ["a/*.mp3", "b/*.mp3"])
        for bad in (5, True, [], [""], ["ok", 3]):
            with self.assertRaises(build.BakeError):
                build.normalize_music(bad, "c")

    def test_resolves_served_files_in_stable_order(self):
        self.touch("02 - Beta.mp3")
        self.touch("01 - Alpha.mp3")
        warnings = []
        audio = build.bumper_audio(
            ["assets/bumpers/music/*.mp3"], self.tmp, "channel demo", warnings.append
        )
        self.assertEqual([a["filename"] for a in audio], ["01 - Alpha.mp3", "02 - Beta.mp3"])
        self.assertEqual([a["title"] for a in audio], ["Alpha", "Beta"])
        self.assertEqual([a["id"] for a in audio], ["channel-demo-audio-1", "channel-demo-audio-2"])
        self.assertEqual(warnings, [])

    def test_ignores_files_outside_the_music_directory(self):
        self.touch("inside.mp3")
        outside = os.path.join(self.tmp, "outside.mp3")
        with open(outside, "wb") as handle:
            handle.write(b"ID3")
        warnings = []
        audio = build.bumper_audio(
            ["assets/bumpers/music/*.mp3", "outside.mp3"], self.tmp, "demo", warnings.append
        )
        self.assertEqual([a["filename"] for a in audio], ["inside.mp3"])
        self.assertTrue(any("outside" in w for w in warnings))

    def test_empty_match_warns_and_returns_nothing(self):
        warnings = []
        audio = build.bumper_audio(["assets/bumpers/music/*.mp3"], self.tmp, "demo", warnings.append)
        self.assertEqual(audio, [])
        self.assertTrue(any("no bumper music" in w for w in warnings))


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

    def bake(self, extra=None, channels=CHANNELS):
        argv = [
            "--channels", channels,
            "--out", self.out,
            "--cache", self.cache,
            "--site", os.path.join(FIXTURES, "site.yaml"),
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

    def test_bumper_music_is_baked_into_platform_and_channel(self):
        project = os.path.join(self.tmp, "music-project")
        channels = os.path.join(project, "channels")
        music = os.path.join(project, "assets", "bumpers", "music")
        os.makedirs(music)
        shutil.copytree(CHANNELS, channels)
        for name in ("02 - Second.mp3", "01 - First.mp3"):
            with open(os.path.join(music, name), "wb") as handle:
                handle.write(b"ID3")
        with open(os.path.join(channels, "_platform.yaml"), "w", encoding="utf-8") as handle:
            handle.write('bumps:\n  copy: ["Platform."]\n'
                         '  music: assets/bumpers/music/*.mp3\n')
        channel_path = os.path.join(channels, "demo-channel.yaml")
        with open(channel_path, "r", encoding="utf-8") as handle:
            text = handle.read()
        text = text.replace(
            '  copy: ["Back in a moment.", \'Stay tuned!\']',
            '  copy: ["Back in a moment.", \'Stay tuned!\']\n'
            '  music: assets/bumpers/music/*.mp3',
        )
        with open(channel_path, "w", encoding="utf-8") as handle:
            handle.write(text)

        self.bake(channels=channels)

        platform = self.read_json("platform", "neon.json")
        self.assertEqual([a["filename"] for a in platform["audio"]],
                         ["01 - First.mp3", "02 - Second.mp3"])
        self.assertEqual([a["title"] for a in platform["audio"]], ["First", "Second"])
        manifest = self.read_json("manifests", "demo-channel", "v1.json")
        self.assertEqual([a["filename"] for a in manifest["audio"]],
                         ["01 - First.mp3", "02 - Second.mp3"])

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

    def test_site_json_is_emitted_from_the_instance_config(self):
        # values come from the --site file, so a fork's own site.yaml cannot break this
        self.bake()
        site = self.read_json("site.json")
        self.assertEqual(site["name"], "Fixture TV")
        self.assertEqual(site["logo_sub"], "TEST GUIDE")
        self.assertEqual(site["source_label"], "TEST ARCHIVE")
        self.assertEqual(site["accent"], "#39FF14")
        self.assertEqual(site["skin"], "modern")
        self.assertEqual(site["reactions"], [["laugh", "😂"], ["heart", "❤️"]])

    def test_rebuild_keeps_one_version_pointer(self):
        """A rebuild of unchanged content leaves a single current version on disk."""
        self.bake()
        self.bake()
        lineup = self.read_json("lineup.json")
        demo = next(c for c in lineup["channels"] if c["id"] == "demo-channel")
        self.assertEqual(demo["versions"][0]["v"], 1)
        self.assertEqual(demo["versions"][0]["manifest"], "manifests/demo-channel/v1.json")
        self.assertEqual([v["v"] for v in demo["versions"]], [1])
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


    def test_identical_rebuild_reuses_version_and_prunes_history(self):
        self.bake()
        first = self.read_json("lineup.json")["channels"][0]["versions"][0]["v"]
        self.bake()
        second = self.read_json("lineup.json")["channels"][0]["versions"][0]["v"]
        self.assertEqual(first, 1)
        self.assertEqual(second, first)
        self.assertEqual(
            sorted(os.listdir(os.path.join(self.out, "manifests", "demo-channel"))),
            ["v1.json"],
        )

    def test_changed_content_bumps_version_and_prunes_the_old_one(self):
        self.bake()
        cache_file = archiveorg.cache_path(self.cache, archiveorg.metadata_url("demo-item-a"))
        with open(cache_file, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        payload["metadata"]["title"] = "Renamed Item"
        with open(cache_file, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)

        self.bake()
        demo = [c for c in self.read_json("lineup.json")["channels"] if c["id"] == "demo-channel"][0]
        self.assertEqual(demo["versions"][0]["v"], 2)
        self.assertEqual(
            sorted(os.listdir(os.path.join(self.out, "manifests", "demo-channel"))),
            ["v2.json"],
        )

    def test_keep_versions_retains_history(self):
        self.bake(["--keep-versions", "2"])
        cache_file = archiveorg.cache_path(self.cache, archiveorg.metadata_url("demo-item-a"))
        with open(cache_file, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        payload["metadata"]["title"] = "Renamed Item"
        with open(cache_file, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)

        self.bake(["--keep-versions", "2"])
        demo = [c for c in self.read_json("lineup.json")["channels"] if c["id"] == "demo-channel"][0]
        self.assertEqual([entry["v"] for entry in demo["versions"]], [2, 1])
        self.assertEqual(
            sorted(os.listdir(os.path.join(self.out, "manifests", "demo-channel"))),
            ["v1.json", "v2.json"],
        )


class MultiFileTests(unittest.TestCase):
    """One archive.org item holding many recordings becomes many programmes."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neon-multi-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.out = os.path.join(self.tmp, "data")
        self.cache = os.path.join(self.tmp, "cache")
        self.channels = os.path.join(self.tmp, "channels")
        os.makedirs(self.channels)
        target = archiveorg.cache_path(self.cache, archiveorg.metadata_url("multi-item"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(os.path.join(FIXTURES, "meta", "multi-item.json"), target)

    def write_channel(self, extra_lines=""):
        body = (
            "id: multi\n"
            "name: MULTI\n"
            'color: "#00E5FF"\n'
            "source:\n"
            "  identifiers: [multi-item]\n"
            "  expand_files: true\n"
            "  limit: 10\n"
            "%s"
            "schedule:\n"
            "  anchor: 2026-01-01T00:00:00Z\n"
            "  start_index: 0\n"
        ) % extra_lines
        with open(os.path.join(self.channels, "multi.yaml"), "w", encoding="utf-8") as handle:
            handle.write(body)

    def bake(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = build.main([
                "--channels", self.channels,
                "--out", self.out,
                "--cache", self.cache,
                "--offline",
            ])
        self.assertEqual(code, 0, stderr.getvalue())
        with open(os.path.join(self.out, "lineup.json"), "r", encoding="utf-8") as handle:
            lineup = json.load(handle)
        manifest = os.path.join(self.out, lineup["channels"][0]["versions"][0]["manifest"])
        with open(manifest, "r", encoding="utf-8") as handle:
            return lineup, json.load(handle)

    def test_every_video_file_becomes_a_programme(self):
        self.write_channel()
        _, manifest = self.bake()
        self.assertEqual(len(manifest["items"]), 2)  # the .ia.mp4 duplicate is folded
        self.assertEqual([i["title"] for i in manifest["items"]], ["A First Tape", "B Second Tape"])
        self.assertEqual([i["duration"] for i in manifest["items"]], [61, 120])
        self.assertEqual({i["id"] for i in manifest["items"]}, {"multi-item"})
        self.assertEqual([i["mp4"] for i in manifest["items"]], ["A First Tape.mp4", "B Second Tape.mp4"])

    def test_files_are_ordered_by_name(self):
        self.write_channel()
        _, manifest = self.bake()
        names = [i["mp4"] for i in manifest["items"]]
        self.assertEqual(names, sorted(names, key=str.lower))

    def test_file_match_filters(self):
        self.write_channel("  file_match: 'Part|First'\n")
        _, manifest = self.bake()
        self.assertEqual([i["title"] for i in manifest["items"]], ["A First Tape"])

    def test_limit_caps_total_programmes(self):
        self.write_channel()
        with open(os.path.join(self.channels, "multi.yaml"), "r", encoding="utf-8") as handle:
            body = handle.read().replace("limit: 10", "limit: 1")
        with open(os.path.join(self.channels, "multi.yaml"), "w", encoding="utf-8") as handle:
            handle.write(body)
        _, manifest = self.bake()
        self.assertEqual(len(manifest["items"]), 1)


class SiteConfigTests(unittest.TestCase):
    """site.yaml is how a fork makes the app its own."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neon-site-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.path = os.path.join(self.tmp, "site.yaml")

    def write(self, text):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_missing_file_keeps_defaults(self):
        site = build.load_site(os.path.join(self.tmp, "absent.yaml"))
        self.assertEqual(site["name"], build.DEFAULT_SITE["name"])
        self.assertEqual(site["skin"], "neon")

    def test_fields_override_defaults(self):
        self.write('name: "Example TV"\ntagline: "hello"\naccent: "#39FF14"\nskin: modern\n')
        site = build.load_site(self.path)
        self.assertEqual(site["name"], "Example TV")
        self.assertEqual(site["tagline"], "hello")
        self.assertEqual(site["accent"], "#39FF14")
        self.assertEqual(site["skin"], "modern")

    def test_bad_colour_warns_and_keeps_default(self):
        self.write('accent: "not-a-colour"\n')
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            site = build.load_site(self.path)
        self.assertEqual(site["accent"], build.DEFAULT_SITE["accent"])
        self.assertIn("accent", stderr.getvalue())

    def test_bad_skin_warns_and_keeps_default(self):
        self.write("skin: neonbutwrong\n")
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            site = build.load_site(self.path)
        self.assertEqual(site["skin"], build.DEFAULT_SITE["skin"])
        self.assertIn("skin", stderr.getvalue())

    def test_reactions_keep_only_valid_pairs(self):
        self.write('reactions:\n  - ["laugh", "😂"]\n  - ["broken"]\n')
        site = build.load_site(self.path)
        self.assertEqual(site["reactions"], [["laugh", "😂"]])

    def test_descriptions_cannot_smuggle_markup(self):
        self.write('tagline: "<b>bold</b> claim"\n')
        self.assertEqual(build.load_site(self.path)["tagline"], "bold claim")

    def test_unreadable_file_falls_back_to_defaults(self):
        self.write("name: [unclosed\n")
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            site = build.load_site(self.path)
        self.assertEqual(site["name"], build.DEFAULT_SITE["name"])
        self.assertIn("warning", stderr.getvalue())


class TextCleaningTests(unittest.TestCase):
    """Uploader-supplied HTML must never reach the UI as markup."""

    def test_description_markup_is_stripped(self):
        raw = '<span style="color:rgb(13,13,13)">Approximately 12 minutes</span>'
        self.assertEqual(build.clean_text(raw), "Approximately 12 minutes")

    def test_description_script_and_style_blocks_are_dropped(self):
        raw = "<style>p{color:red}</style><script>var x=1</script>real text"
        self.assertEqual(build.clean_text(raw), "real text")

    def test_description_escaped_markup_is_stripped(self):
        self.assertEqual(build.clean_text("&lt;b&gt;bold&lt;/b&gt; &amp; fine"), "bold & fine")

    def test_description_links_leave_their_text(self):
        raw = '<div>tape from <a href="https://youtube.com/x">dooklarue</a> uploaded</div>'
        self.assertEqual(build.clean_text(raw), "tape from dooklarue uploaded")

    def test_description_breaks_become_spaces_and_runs_collapse(self):
        self.assertEqual(build.clean_text("line one<br>line two\n\n  three"), "line one line two three")

    def test_description_is_capped(self):
        out = build.clean_text("word " * 400, limit=50)
        self.assertLessEqual(len(out), 51)
        self.assertTrue(out.endswith("\u2026"))

    def test_title_drops_media_extension(self):
        self.assertEqual(
            build.clean_title("JSC-509 Apollo 9-Three To Make Ready.wmv", "jsc509-apollo-9-three"),
            "JSC-509 Apollo 9-Three To Make Ready",
        )

    def test_junk_numeric_title_falls_back_to_identifier(self):
        self.assertEqual(build.clean_title("000625 1", "000625_1_2019"), "Untitled 000625 1 2019")

    def test_title_falling_back_when_absent(self):
        self.assertEqual(build.clean_title("", "prelinger-demo-2019"), "prelinger demo 2019")

    def test_real_title_is_kept(self):
        self.assertEqual(build.clean_title("Real Title", "real-title"), "Real Title")

    def test_title_markup_is_stripped(self):
        self.assertEqual(build.clean_title("<i>Real</i> Title", "real-title"), "Real Title")

    def test_unlabelled_reel_is_labelled_not_left_as_digits(self):
        # archive.org reels with no metadata carry only the reel number as title
        self.assertEqual(build.clean_title("000625 1", "0006251"), "Untitled 0006251")
        self.assertEqual(build.clean_title("000627h", "000627h"), "Untitled 000627h")

    def test_reel_number_with_embedded_letters_is_not_treated_as_junk(self):
        self.assertEqual(build.clean_title("Medic 123a", "medic-123a"), "Medic 123a")

    def test_expanded_file_title_drops_uploader_tags(self):
        self.assertEqual(build.file_title("S01E04 - Episode 04 [dummy].mp4"), "S01E04 - Episode 04")
        self.assertEqual(build.file_title("S02E03 - Episode 15 [subtitled].mp4"), "S02E03 - Episode 15")
        self.assertEqual(build.file_title("S03E18 - Episode 51 [no end credits].mp4"), "S03E18 - Episode 51")
        self.assertEqual(build.file_title("S02E04 - Episode 16 [DUAL AUDIO].mp4"), "S02E04 - Episode 16")

    def test_expanded_file_title_keeps_a_content_warning(self):
        # "[incomplete]" is not encoding noise: the viewer should know the tape is short
        self.assertEqual(build.file_title("S02E07 - Episode 19 [incomplete].mp4"), "S02E07 - Episode 19 [incomplete]")

    def test_expanded_file_title_strips_paths_dates_and_downloader_prefixes(self):
        self.assertEqual(
            build.file_title("Season 2/Whose Line Is It Anyway UK S02E01.mp4"),
            "Whose Line Is It Anyway UK S02E01",
        )
        self.assertEqual(
            build.file_title("20191107_Taskmaster_Taskmaster - Series 1, Episode 3 'The poet and the egg'.mp4"),
            "Taskmaster - S01E03 - The poet and the egg",
        )
        self.assertEqual(
            build.file_title("yt5s.com-Family Fortunes - S1_Ep01!!! (1980)-(480p).mp4"),
            "Family Fortunes - S1_Ep01!!! (1980)-(480p)",
        )

    def test_expanded_file_title_still_falls_back_for_junk_names(self):
        self.assertEqual(build.file_title("000625 1.mp4", "reel-000625"), "reel 000625")

    def test_episode_title_prefixes_the_upload_name(self):
        # celebrity_deathmatch_season1 names its files "S01E07 - Episode 07"; without
        # the upload name the guide shows no programme at all
        self.assertEqual(
            build.episode_title("Celebrity DeathMatch", "S01E07 - Episode 07 [dummy].mp4"),
            "Celebrity DeathMatch - S01E07",
        )

    def test_episode_title_keeps_a_meaningful_suffix(self):
        self.assertEqual(
            build.episode_title("Celebrity DeathMatch", "S01E00 - Pilot Episodes [dummy].mp4"),
            "Celebrity DeathMatch - S01E00 - Pilot Episodes",
        )

    def test_episode_title_leaves_files_that_carry_their_own_title(self):
        # a file name with a real title after the code already names the programme
        self.assertEqual(
            build.episode_title("One Step Beyond S1 E3 EMERGENCY ONLY", "S1E3 - EMERGENCY ONLY.mp4"),
            "S1E3 - EMERGENCY ONLY",
        )
        self.assertEqual(
            build.episode_title("Beverly Hillbillies", "s02e03 Grannys Garden.mp4"),
            "s02e03 Grannys Garden",
        )

    def test_episode_title_leaves_named_and_bare_forms_alone(self):
        self.assertEqual(
            build.episode_title("Celebrity DeathMatch", "Celebrity Deathmatch S01E07.mp4"),
            "Celebrity Deathmatch S01E07",
        )
        self.assertEqual(
            build.episode_title("OutofThi1954", "s02e03 Grannys Garden"),
            "s02e03 Grannys Garden",
        )
        self.assertEqual(
            build.episode_title("", "S01E07 - Episode 07 [dummy].mp4"),
            "S01E07 - Episode 07",
        )

    def test_series_title_drops_the_season_range(self):
        self.assertEqual(build.series_title("Celebrity DeathMatch Season 1-6"), "Celebrity DeathMatch")
        self.assertEqual(build.series_title("Radar Men From The Moon"), "Radar Men From The Moon")


class ExpandedEntryTests(unittest.TestCase):
    def channel(self, **overrides):
        return {
            "expandFiles": True,
            "fileMatch": None,
            "outS": None,
            "overrides": overrides,
        }

    def test_episode_sort_key_orders_numbers_not_text(self):
        titles = ["Show S01E10.mp4", "Show S01E02.mp4", "Show S01E01.mp4"]
        self.assertEqual(
            sorted(titles, key=build.episode_sort_key),
            ["Show S01E01.mp4", "Show S01E02.mp4", "Show S01E10.mp4"],
        )

    def test_single_file_uses_display_override(self):
        meta = {
            "metadata": {"title": "Wheel (September 5, 2001)"},
            "files": [
                {"name": "Wheel (September 5, 2001).mp4", "format": "h.264", "length": "1773"}
            ],
        }
        channel = self.channel(
            wheel={"title": "Wheel of Fortune: September 5, 2001", "year": "2001"}
        )
        items, _, _ = build.entries_for_item("wheel", meta, channel)
        self.assertEqual(items[0]["title"], "Wheel of Fortune: September 5, 2001")
        self.assertEqual(items[0]["year"], "2001")

    def test_series_override_keeps_episode_titles_and_adds_year(self):
        meta = {
            "metadata": {"title": "Taskmaster Series 1"},
            "files": [
                {"name": "Taskmaster - Series 1, Episode 2 'The poet and the egg'.mp4",
                 "format": "h.264", "length": "1800"},
                {"name": "Taskmaster - Series 1, Episode 1 'The poet and the egg'.mp4",
                 "format": "h.264", "length": "1800"},
            ],
        }
        channel = self.channel(task={"title": "Taskmaster", "year": "2015"})
        items, _, _ = build.entries_for_item("task", meta, channel)
        self.assertEqual([item["title"] for item in items],
                         ["Taskmaster - S01E01 - The poet and the egg",
                          "Taskmaster - S01E02 - The poet and the egg"])
        self.assertTrue(all(item["year"] == "2015" for item in items))


if __name__ == "__main__":
    unittest.main()
