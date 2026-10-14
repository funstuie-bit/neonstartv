"""Tests for the YAML-subset parser (publish/yamlish.py)."""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(ROOT, "publish") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "publish"))

import yamlish  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures")


class FixtureChannelTests(unittest.TestCase):
    def test_parses_fixture_channel(self):
        data = yamlish.load_file(os.path.join(FIXTURES, "channels", "demo-channel.yaml"))
        self.assertIsInstance(data, dict)
        self.assertEqual(data["id"], "demo-channel")
        self.assertEqual(data["name"], "DEMO CHANNEL")
        self.assertEqual(data["color"], "#00E5FF")
        self.assertEqual(data["family"], "tv-series")
        self.assertEqual(
            data["description"], "A fixture channel for the publisher tests."
        )
        self.assertEqual(data["logomark"], "DEMO")

    def test_nested_maps_and_inline_lists(self):
        data = yamlish.load_file(os.path.join(FIXTURES, "channels", "demo-channel.yaml"))
        self.assertEqual(data["source"]["identifiers"], ["demo-item-a", "demo-item-b"])
        self.assertEqual(data["source"]["limit"], 2)
        self.assertEqual(data["source"]["exclude"], ["demo-item-skip"])
        self.assertEqual(data["source"]["sort"], "title asc")
        self.assertEqual(data["bumpers"]["copy"], ["Back in a moment.", "Stay tuned!"])
        self.assertEqual(data["schedule"]["anchor"], "2026-01-01T00:00:00Z")
        self.assertEqual(data["schedule"]["start_index"], 0)
        self.assertIsNone(data["skim"]["outS"])

    def test_query_fixture_out_s(self):
        data = yamlish.load_file(os.path.join(FIXTURES, "channels", "query-channel.yaml"))
        self.assertEqual(data["source"]["query"], "mediatype:movies AND collection:democollection")
        self.assertEqual(data["skim"]["outS"], 45)

    def test_platform_fixture(self):
        data = yamlish.load_file(os.path.join(FIXTURES, "channels", "_platform.yaml"))
        self.assertEqual(
            data["bumps"]["copy"],
            ["Fixture platform identification.", "Fixture station break."],
        )


class ScalarTests(unittest.TestCase):
    def test_scalar_coercion(self):
        data = yamlish.load(
            "a: 1\n"
            "b: 2.5\n"
            "c: null\n"
            "d: true\n"
            "e: false\n"
            "f: 'x: y'\n"
            'g: "a\\nb"\n'
            "h: bare words\n"
            "i: 1e3\n"
            "j: -7\n"
        )
        self.assertEqual(data["a"], 1)
        self.assertIsInstance(data["a"], int)
        self.assertEqual(data["b"], 2.5)
        self.assertIsInstance(data["b"], float)
        self.assertIsNone(data["c"])
        self.assertIs(data["d"], True)
        self.assertIs(data["e"], False)
        self.assertEqual(data["f"], "x: y")
        self.assertEqual(data["g"], "a\nb")
        self.assertEqual(data["h"], "bare words")
        self.assertEqual(data["i"], 1000.0)
        self.assertEqual(data["j"], -7)

    def test_single_quote_escape(self):
        self.assertEqual(yamlish.load("k: 'it''s fine'\n")["k"], "it's fine")

    def test_empty_inline_list(self):
        self.assertEqual(yamlish.load("x: []\n")["x"], [])

    def test_null_without_value(self):
        self.assertIsNone(yamlish.load("x:\n")["x"])


class CommentAndBlankLineTests(unittest.TestCase):
    def test_comments_and_blank_lines(self):
        data = yamlish.load(
            "# leading comment\n"
            "\n"
            "a: 1  # trailing comment\n"
            "\n"
            "# another comment\n"
            "b: keep#this\n"
            "\n"
        )
        self.assertEqual(data, {"a": 1, "b": "keep#this"})

    def test_hash_in_quotes_is_not_a_comment(self):
        data = yamlish.load('color: "#00E5FF"  # accent\n')
        self.assertEqual(data["color"], "#00E5FF")

    def test_only_comments_is_empty(self):
        self.assertIsNone(yamlish.load("# nothing here\n\n"))


class BlockSequenceTests(unittest.TestCase):
    def test_scalar_sequence(self):
        data = yamlish.load("items:\n  - one\n  - two\n")
        self.assertEqual(data["items"], ["one", "two"])

    def test_sequence_of_maps(self):
        data = yamlish.load(
            "bumps:\n"
            "  - id: x\n"
            "    slides: [alpha]\n"
            "  - id: y\n"
            "    slides: [beta, gamma]\n"
        )
        self.assertEqual(
            data["bumps"],
            [
                {"id": "x", "slides": ["alpha"]},
                {"id": "y", "slides": ["beta", "gamma"]},
            ],
        )

    def test_nested_map_inside_sequence(self):
        data = yamlish.load(
            "logomark:\n"
            "  type: pixel\n"
            "  rows:\n"
            "    - '..cc..'\n"
            "    - 'cccccc'\n"
        )
        self.assertEqual(data["logomark"]["type"], "pixel")
        self.assertEqual(data["logomark"]["rows"], ["..cc..", "cccccc"])


class ErrorTests(unittest.TestCase):
    def test_tab_indentation_rejected(self):
        with self.assertRaises(yamlish.YamlishError) as ctx:
            yamlish.load("a:\n\tb: 1\n")
        self.assertEqual(ctx.exception.lineno, 2)

    def test_missing_colon_rejected(self):
        with self.assertRaises(yamlish.YamlishError) as ctx:
            yamlish.load("a: 1\njust a line\n")
        self.assertEqual(ctx.exception.lineno, 2)

    def test_bad_dedent_rejected(self):
        with self.assertRaises(yamlish.YamlishError):
            yamlish.load("a:\n    b: 1\n  c: 2\n")

    def test_unterminated_quote_rejected(self):
        with self.assertRaises(yamlish.YamlishError):
            yamlish.load('a: "oops\n')

    def test_inline_flow_mapping_rejected(self):
        with self.assertRaises(yamlish.YamlishError):
            yamlish.load("a: {b: 1}\n")

    def test_duplicate_key_rejected(self):
        with self.assertRaises(yamlish.YamlishError):
            yamlish.load("a: 1\na: 2\n")


if __name__ == "__main__":
    unittest.main()
