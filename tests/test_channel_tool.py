"""Tests for publish/channel_tool.py.

Offline and deterministic: archive.org metadata responses come from prefilled
cache entries built from the JSON fixtures under tests/fixtures/.
"""

import ast
import contextlib
import io
import os
import re
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLISH = os.path.join(ROOT, "publish")
if PUBLISH not in sys.path:
    sys.path.insert(0, PUBLISH)

import archiveorg  # noqa: E402
import build  # noqa: E402
import channel_tool  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures")
FIXTURE_CHANNELS = os.path.join(FIXTURES, "channels")

ANCHOR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T00:00:00Z$")
MARK_CHARS = set("cdlkg.")


def run(argv):
    """Run the CLI, capturing stdout and stderr; return (code, out, err)."""
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = channel_tool.main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


class ParseIdentifierTests(unittest.TestCase):
    def test_accepts_details_url(self):
        self.assertEqual(
            channel_tool.parse_identifier("https://archive.org/details/demo-item-a"),
            "demo-item-a",
        )

    def test_accepts_details_url_with_query_and_fragment(self):
        self.assertEqual(
            channel_tool.parse_identifier("https://archive.org/details/multi-item?foo=bar#x"),
            "multi-item",
        )

    def test_accepts_metadata_url(self):
        self.assertEqual(
            channel_tool.parse_identifier("https://archive.org/metadata/demo-item-b"),
            "demo-item-b",
        )

    def test_accepts_scheme_less_and_bare(self):
        self.assertEqual(channel_tool.parse_identifier("archive.org/details/x"), "x")
        self.assertEqual(channel_tool.parse_identifier("demo-item-a"), "demo-item-a")
        self.assertEqual(channel_tool.parse_identifier("Some.Identifier-9"), "Some.Identifier-9")

    def test_rejects_other_hosts_paths_and_junk(self):
        for bad in (
            "https://example.com/details/x",
            "https://archive.org/foo/x",
            "",
            "   ",
            "has/slash",
            "has space",
        ):
            with self.assertRaises(channel_tool.ToolError):
                channel_tool.parse_identifier(bad)
        with self.assertRaises(channel_tool.ToolError):
            channel_tool.parse_identifier(None)


class NameHelperTests(unittest.TestCase):
    def test_prettify(self):
        self.assertEqual(channel_tool.prettify("demo-item-a"), "DEMO ITEM A")
        self.assertEqual(channel_tool.prettify("GamesmasterS4E18Gore"), "GAMESMASTER S4 E18 GORE")

    def test_slugify(self):
        self.assertEqual(channel_tool.slugify("DEMO ITEM A"), "demo-item-a")
        self.assertEqual(channel_tool.slugify("  !!!  "), "channel")

    def test_validate_id_rejects_bad_stems(self):
        for bad in ("with space", "a/b", "_hidden", ".dot"):
            with self.assertRaises(channel_tool.ToolError):
                channel_tool.validate_id(bad)


class LogomarkTests(unittest.TestCase):
    def test_at_least_six_distinct_square_marks(self):
        self.assertGreaterEqual(len(channel_tool.LOGOMARKS), 6)
        self.assertEqual(len(set(channel_tool.LOGOMARKS)), len(channel_tool.LOGOMARKS))
        for mark in channel_tool.LOGOMARKS:
            self.assertEqual(len(mark), 8)
            for row in mark:
                self.assertEqual(len(row), 8)
                self.assertLessEqual(set(row), MARK_CHARS)

    def test_pick_is_deterministic(self):
        first = channel_tool.pick_logomark("demo-channel")
        second = channel_tool.pick_logomark("demo-channel")
        self.assertEqual(first, second)
        self.assertIn(tuple(first), channel_tool.LOGOMARKS)


class GenerateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neon-channel-tool-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.channels = os.path.join(self.tmp, "channels")
        self.cache = os.path.join(self.tmp, "cache")
        for identifier, fixture in (
            ("demo-item-a", ("meta", "demo-item-a.json")),
            ("multi-item", ("meta", "multi-item.json")),
            ("junk-item", ("meta", "junk-item.json")),
            ("long-title-item", ("meta", "long-title-item.json")),
            ("SomeUploaderCamelCaseTitle", ("meta", "camel-item.json")),
        ):
            target = archiveorg.cache_path(self.cache, archiveorg.metadata_url(identifier))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(FIXTURES, *fixture), target)

    def from_item(self, value, extra=None):
        argv = ["--from", value, "--channels", self.channels,
                "--cache", self.cache, "--offline"]
        if extra:
            argv += extra
        return run(argv)

    def load(self, name):
        return build.load_channels(self.channels, only=[name])[0]

    def test_single_video_is_one_programme_without_expand(self):
        code, _, err = self.from_item("https://archive.org/details/demo-item-a")
        self.assertEqual(code, 0, err)
        self.assertIn("1 playable video file(s)", err)
        channel = self.load("demo-item-a")
        self.assertEqual(channel["name"], "DEMO ITEM A")
        self.assertEqual(channel["identifiers"], ["demo-item-a"])
        self.assertFalse(channel["expandFiles"])
        self.assertEqual(channel["limit"], 1)
        self.assertIsNone(channel["query"])
        self.assertIsNone(channel["fileMatch"])
        self.assertEqual(channel["startIndex"], 0)
        self.assertEqual(channel["logomark"]["type"], "pixel")
        self.assertEqual(len(channel["logomark"]["rows"]), 8)

    def test_multi_video_auto_expands(self):
        code, _, err = self.from_item("multi-item")
        self.assertEqual(code, 0, err)
        self.assertIn("2 playable video file(s)", err)
        channel = self.load("multi-item")
        self.assertTrue(channel["expandFiles"])
        self.assertEqual(channel["limit"], 2)

    def test_file_match_is_written(self):
        code, _, err = self.from_item("multi-item", ["--match", "First"])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.load("multi-item")["fileMatch"], "First")

    def test_name_id_color_anchor_options(self):
        code, _, err = self.from_item(
            "demo-item-a",
            ["--name", "My Show", "--id", "my-show", "--color", "#010203",
             "--anchor", "2026-06-01T00:00:00Z"],
        )
        self.assertEqual(code, 0, err)
        channel = self.load("my-show")
        self.assertEqual(channel["name"], "My Show")
        self.assertEqual(channel["id"], "my-show")
        self.assertEqual(channel["color"], "#010203")
        self.assertEqual(channel["epochMs"], build.parse_iso_z("2026-06-01T00:00:00Z"))

    def test_default_anchor_is_today_midnight(self):
        code, _, err = self.from_item("demo-item-a")
        self.assertEqual(code, 0, err)
        with open(os.path.join(self.channels, "demo-item-a.yaml"), encoding="utf-8") as handle:
            body = handle.read()
        anchor = re.search(r'anchor:\s*"?([^"\n]+)"?', body).group(1).strip()
        self.assertRegex(anchor, ANCHOR_RE)

    def test_default_copy_mentions_channel_and_round_trips(self):
        code, _, err = self.from_item("demo-item-a")
        self.assertEqual(code, 0, err)
        channel = self.load("demo-item-a")
        self.assertIn("[DEMO ITEM A]", channel["bumper_copy"])
        self.assertGreaterEqual(len(channel["bumper_copy"]), 2)

    def test_item_title_wins_over_identifier(self):
        code, _, err = self.from_item("multi-item")
        self.assertEqual(code, 0, err)
        # multi-item's metadata.title is "One Upload, Many Tapes", not "MULTI ITEM".
        self.assertEqual(self.load("multi-item")["name"], "ONE UPLOAD, MANY TAPES")

    def test_junk_title_falls_back_to_identifier_with_hint(self):
        code, _, err = self.from_item("junk-item")
        self.assertEqual(code, 0, err)
        self.assertIn("no usable title", err)
        self.assertIn("--name", err)
        self.assertEqual(self.load("junk-item")["name"], "JUNK ITEM")

    def test_over_long_title_is_truncated(self):
        code, _, err = self.from_item("long-title-item")
        self.assertEqual(code, 0, err)
        name = self.load("long-title-item")["name"]
        self.assertLessEqual(len(name), 60)
        self.assertTrue(name.endswith("\u2026"), name)

    def test_name_flag_always_wins(self):
        code, _, err = self.from_item("multi-item", ["--name", "Custom Thing"])
        self.assertEqual(code, 0, err)
        self.assertNotIn("no usable title", err)
        channel = self.load("multi-item")
        self.assertEqual(channel["name"], "Custom Thing")
        self.assertEqual(channel["id"], "multi-item")

    def test_id_is_slugified_from_identifier_whatever_the_title_says(self):
        code, _, err = self.from_item("SomeUploaderCamelCaseTitle")
        self.assertEqual(code, 0, err)
        channel = self.load("some-uploader-camel-case-title")
        self.assertEqual(channel["id"], "some-uploader-camel-case-title")
        self.assertEqual(channel["name"], "REAL SHOW TITLE")

    def test_dry_run_prints_yaml_and_writes_nothing(self):
        code, out, err = self.from_item("demo-item-a", ["--id", "preview", "--dry-run"])
        self.assertEqual(code, 0, err)
        self.assertIn('id: "preview"', out)
        self.assertTrue(out.startswith("#") or "source:" in out)
        self.assertFalse(os.path.exists(os.path.join(self.channels, "preview.yaml")))

    def test_existing_file_refused_without_force(self):
        self.assertEqual(self.from_item("demo-item-a")[0], 0)
        code, _, err = self.from_item("demo-item-a")
        self.assertEqual(code, 1)
        self.assertIn("already exists", err)
        code, _, err = self.from_item("demo-item-a", ["--force"])
        self.assertEqual(code, 0, err)

    def test_offline_unknown_item_errors_without_writing(self):
        code, _, err = self.from_item("does-not-exist")
        self.assertEqual(code, 1)
        self.assertIn("offline", err)
        self.assertFalse(os.path.exists(os.path.join(self.channels, "does-not-exist.yaml")))

    def test_query_channel_round_trips(self):
        query = "mediatype:movies AND collection:democollection"
        code, _, err = run([
            "--from-query", query, "--name", "DEMO QUERY", "--id", "demo-query",
            "--channels", self.channels, "--cache", self.cache, "--offline",
        ])
        self.assertEqual(code, 0, err)
        channel = self.load("demo-query")
        self.assertEqual(channel["query"], query)
        self.assertEqual(channel["identifiers"], [])
        self.assertEqual(channel["limit"], build.DEFAULT_LIMIT)
        self.assertFalse(channel["expandFiles"])

    def test_query_channel_derives_name_from_collection(self):
        code, _, err = run([
            "--from-query", "mediatype:movies AND collection:democollection",
            "--channels", self.channels, "--cache", self.cache, "--offline",
        ])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.load("democollection")["name"], "DEMOCOLLECTION")

    def test_generated_files_load_through_build(self):
        self.from_item("demo-item-a")
        self.from_item("multi-item")
        channels = {c["id"]: c for c in build.load_channels(self.channels)}
        self.assertEqual(set(channels), {"demo-item-a", "multi-item"})
        self.assertFalse(channels["demo-item-a"]["expandFiles"])
        self.assertTrue(channels["multi-item"]["expandFiles"])

    def test_invalid_color_and_limit_are_rejected(self):
        code, _, err = self.from_item("demo-item-a", ["--color", "red"])
        self.assertEqual(code, 1)
        self.assertIn("colour", err)
        code, _, err = self.from_item("demo-item-a", ["--limit", "0"])
        self.assertEqual(code, 1)
        self.assertIn("--limit", err)


class CheckListTests(unittest.TestCase):
    def test_check_good_set_succeeds(self):
        code, out, err = run(["--check", "--channels", FIXTURE_CHANNELS])
        self.assertEqual(code, 0, err)
        self.assertIn("demo-channel", out)
        self.assertIn("query-channel", out)

    def test_check_broken_file_fails(self):
        tmp = tempfile.mkdtemp(prefix="neon-check-")
        self.addCleanup(shutil.rmtree, tmp)
        with open(os.path.join(tmp, "broken.yaml"), "w", encoding="utf-8") as handle:
            handle.write(
                'id: not-the-stem\nname: N\ncolor: "#fff"\nsource:\n  query: q\n'
                "schedule:\n  anchor: 2026-01-01T00:00:00Z\n  start_index: 0\n"
            )
        code, _, err = run(["--check", "--channels", tmp])
        self.assertEqual(code, 1)
        self.assertIn("must match the filename stem", err)

    def test_check_missing_dir_fails(self):
        code, _, err = run(["--check", "--channels", os.path.join(tempfile.gettempdir(), "no-such-dir-xyz")])
        self.assertEqual(code, 1)
        self.assertIn("not found", err)

    def test_list_prints_id_name_source_limit(self):
        code, out, err = run(["--list", "--channels", FIXTURE_CHANNELS])
        self.assertEqual(code, 0, err)
        self.assertIn("demo-channel", out)
        self.assertIn("DEMO CHANNEL", out)
        self.assertIn("identifiers", out)
        self.assertIn("limit=2", out)
        self.assertIn("query", out)


class CliContractTests(unittest.TestCase):
    def test_help_works(self):
        with self.assertRaises(SystemExit) as caught:
            channel_tool.main(["--help"])
        self.assertEqual(caught.exception.code, 0)

    def test_no_action_is_an_error(self):
        with self.assertRaises(SystemExit) as caught:
            channel_tool.main([])
        self.assertNotEqual(caught.exception.code, 0)


class ImportHygieneTests(unittest.TestCase):
    def test_only_stdlib_and_sibling_modules_are_imported(self):
        path = os.path.join(PUBLISH, "channel_tool.py")
        with open(path, "r", encoding="utf-8") as handle:
            tree = ast.parse(handle.read(), filename=path)
        roots = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    roots.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    roots.add(node.module.split(".")[0])
        unexpected = roots - channel_tool.ALLOWED_IMPORT_ROOTS
        self.assertEqual(unexpected, set(), "unexpected imports: %s" % sorted(unexpected))


if __name__ == "__main__":
    unittest.main()
