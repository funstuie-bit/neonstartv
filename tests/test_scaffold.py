"""Tests for the scaffolding tools: publish/init.py and publish/export_template.py.

Everything runs offline and deterministic inside temporary directories; nothing
here touches archive.org or the repository's own channels/ or data/.
"""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLISH = os.path.join(ROOT, "publish")
if PUBLISH not in sys.path:
    sys.path.insert(0, PUBLISH)

import build  # noqa: E402
import export_template  # noqa: E402
import init  # noqa: E402


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neonstartv-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)


class InitTests(TempDirTestCase):
    def test_writes_site_and_starter_channel(self):
        init.scaffold(self.tmp, "My TV")

        self.assertTrue(os.path.exists(self.path("site.yaml")))
        channel_path = self.path("channels", "first-channel.yaml")
        self.assertTrue(os.path.exists(channel_path))

        channels = build.load_channels(self.path("channels"))
        self.assertEqual(len(channels), 1)
        channel = channels[0]
        self.assertEqual(channel["id"], "first-channel")
        self.assertIn("collection:prelinger", channel["query"])
        self.assertIn("format:MPEG4", channel["query"])
        self.assertEqual(channel["limit"], 40)
        self.assertTrue(channel["bumper_copy"])
        self.assertTrue(any(line.startswith("[") for line in channel["bumper_copy"]))

        platform = build.load_platform(self.path("channels"))
        self.assertEqual(platform["music"], ["assets/bumpers/music/*.mp3"])
        self.assertIsNone(platform["copy"])

    def test_starter_logomark_is_a_square_pixel_grid(self):
        init.scaffold(self.tmp, "My TV")
        channel = build.load_channels(self.path("channels"))[0]
        mark = channel["logomark"]
        self.assertEqual(mark["type"], "pixel")
        rows = mark["rows"]
        self.assertEqual(len(rows), 8)
        self.assertEqual({len(row) for row in rows}, {8})

    def test_site_yaml_is_loadable_and_branded(self):
        init.scaffold(self.tmp, "My TV")
        site = build.load_site(self.path("site.yaml"))
        self.assertEqual(site["name"], "My TV")
        self.assertEqual(site["skin"], "neon")
        self.assertEqual(site["accent"], "#FFE94A")
        self.assertTrue(site["reactions"])
        for pair in site["reactions"]:
            self.assertEqual(len(pair), 2)

    def test_idempotent(self):
        first = init.scaffold(self.tmp, "My TV")
        self.assertTrue(all(written for _, written in first))

        # An existing file is left exactly as it is, even if edited.
        channel_path = self.path("channels", "first-channel.yaml")
        with open(channel_path, "w", encoding="utf-8") as handle:
            handle.write("id: first-channel\n")
        second = init.scaffold(self.tmp, "Other Name")
        self.assertFalse(any(written for _, written in second))
        with open(channel_path, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "id: first-channel\n")
        self.assertEqual(build.load_site(self.path("site.yaml"))["name"], "My TV")

    def test_cli_success_prints_next_steps(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = init.main(["--dir", self.tmp, "--name", "My TV"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("make publish", text)
        self.assertIn("channel_tool.py", text)

    def test_cli_creates_missing_directory(self):
        nested = self.path("deep", "instance")
        code = init.main(["--dir", nested, "--name", "My TV"])
        self.assertEqual(code, 0)
        self.assertTrue(os.path.exists(os.path.join(nested, "site.yaml")))

    def test_cli_reports_failure_with_nonzero_exit(self):
        blocker = self.path("not-a-dir")
        with open(blocker, "w", encoding="utf-8") as handle:
            handle.write("file, not directory\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = init.main(["--dir", blocker, "--name", "My TV"])
        self.assertEqual(code, 1)
        self.assertIn("error:", err.getvalue())


def build_source_tree(root):
    """Create a synthetic repo tree exercising every exclusion rule."""
    for rel in ("channels", "data", "dist", "releases", ".cache", ".git", ".omp", "__pycache__",
                "mp3", "demo_vid", "brag-output-2026-10-16-221101", "client", "publish", "docs", "tests", "assets",
                os.path.join("examples", "channels")):
        os.makedirs(os.path.join(root, rel), exist_ok=True)
    files = {
        "channels/mine.yaml": "id: mine\n",
        "data/lineup.json": "{}\n",
        "dist/index.html": "<html></html>\n",
        "releases/20260101T000000Z/index.html": "<html></html>\n",
        "mp3/staging-track.mp3": "ID3\n",
        "demo_vid/raw.mp4": "MP4\n",
        "brag-output-2026-10-16-221101/brag.mp4": "MP4\n",
        ".cache/deadbeef.json": "{}\n",
        ".git/config": "[core]\n",
        ".omp/AGENTS.md": "# notes\n",
        ".DS_Store": "junk\n",
        "publish/__pycache__/build.cpython-311.pyc": "bytecode",
        "examples/.hyperframes/frame.png": "PNG\n",
        "client/app.js": "// app\n",
        "publish/build.py": "// build\n",
        "docs/quickstart.md": "# Quickstart\n",
        "tests/test_x.py": "# test\n",
        "examples/channels/example-query.yaml": "id: example-query\n",
        "examples/channels/example-upload.yaml": "id: example-upload\n",
        "Makefile": "all:\n",
        "README.md": "# README\n",
        "AGENT.md": "# AGENT\n",
        "LICENSE": "MIT\n",
        "site.yaml": "name: Personal Instance\n",
        ".env": "SECRET_TOKEN=do-not-export\n",
        "private-notes.md": "personal notes\n",
        "stale.pyc": "bytecode",
    }
    for rel, text in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)


class ExportTemplateTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.src = self.path("src")
        os.makedirs(self.src, exist_ok=True)
        build_source_tree(self.src)

    def test_excludes_instance_data_and_includes_examples(self):
        out = self.path("out")
        export_template.export_tree(self.src, out, "Your TV")

        entries = set(os.listdir(out))
        for excluded in ("channels", "data", "dist", "releases", ".cache", ".git",
                         ".omp", "mp3", "demo_vid", "brag-output-2026-10-16-221101",
                         ".env", "private-notes.md", ".DS_Store"):
            self.assertNotIn(excluded, entries)
        self.assertNotIn("stale.pyc", entries)
        self.assertFalse(
            os.path.exists(os.path.join(out, "examples", ".hyperframes"))
        )

        for included in ("examples", "client", "publish", "docs", "tests",
                         "assets", "Makefile", "README.md", "AGENT.md",
                         "LICENSE", "site.yaml"):
            self.assertIn(included, entries)

        self.assertFalse(
            os.path.exists(os.path.join(out, "publish", "__pycache__"))
        )
        self.assertTrue(
            os.path.exists(os.path.join(out, "examples", "channels",
                                       "example-query.yaml"))
        )
        self.assertTrue(
            os.path.exists(os.path.join(out, "examples", "channels",
                                       "example-upload.yaml"))
        )

    def test_writes_a_fresh_site_yaml(self):
        out = self.path("out")
        export_template.export_tree(self.src, out, "Your TV")
        site = build.load_site(os.path.join(out, "site.yaml"))
        self.assertEqual(site["name"], "Your TV")
        self.assertNotEqual(site["name"], "Personal Instance")

    def test_refuses_non_empty_destination(self):
        out = self.path("out")
        os.makedirs(out)
        with open(os.path.join(out, "keep.txt"), "w", encoding="utf-8") as handle:
            handle.write("present\n")
        with self.assertRaises(export_template.TemplateError):
            export_template.export_tree(self.src, out, "Your TV")

    def test_refuses_file_destination(self):
        out = self.path("out")
        with open(out, "w", encoding="utf-8") as handle:
            handle.write("file\n")
        with self.assertRaises(export_template.TemplateError):
            export_template.export_tree(self.src, out, "Your TV")

    def test_accepts_empty_existing_directory(self):
        out = self.path("out")
        os.makedirs(out)
        export_template.export_tree(self.src, out, "Your TV")
        self.assertTrue(os.path.exists(os.path.join(out, "AGENT.md")))

    def test_cli_returns_zero(self):
        out = self.path("out")
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = export_template.main(["--out", out, "--name", "Your TV"])
        self.assertEqual(code, 0)
        self.assertIn("Next steps", stdout.getvalue())

    def test_cli_refuses_non_empty_with_nonzero_exit(self):
        out = self.path("out")
        os.makedirs(out)
        with open(os.path.join(out, "keep.txt"), "w", encoding="utf-8") as handle:
            handle.write("present\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = export_template.main(["--out", out, "--name", "Your TV"])
        self.assertEqual(code, 1)
        self.assertIn("not empty", err.getvalue())

    def test_rejects_symlinks_inside_allowed_tree(self):
        secret = self.path("outside.txt")
        with open(secret, "w", encoding="utf-8") as handle:
            handle.write("secret\n")
        os.symlink(secret, os.path.join(self.src, "docs", "leak.md"))
        out = self.path("out-sym")
        with self.assertRaises(export_template.TemplateError):
            export_template.export_tree(self.src, out, "Your TV")

    def test_rejects_symlinked_release_file(self):
        secret = self.path("outside-readme.md")
        with open(secret, "w", encoding="utf-8") as handle:
            handle.write("secret\n")
        readme = os.path.join(self.src, "README.md")
        os.remove(readme)
        os.symlink(secret, readme)
        out = self.path("out-sym-file")
        with self.assertRaises(export_template.TemplateError):
            export_template.export_tree(self.src, out, "Your TV")

    def test_makefile_passes_shell_metacharacters_literally(self):
        marker = self.path("should-not-exist")
        # 1) Command-line arg with shell backticks, quotes, and semicolon
        out1 = self.path("make-out-cli")
        payload_cli = '`touch "%s"` "Quoted"; TV' % marker
        proc = subprocess.run(
            ["make", "-C", ROOT, "template", "TEMPLATE_OUT=" + out1, "TEMPLATE_NAME=" + payload_cli],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(os.path.exists(marker), "shell backtick injection executed")
        self.assertEqual(build.load_site(os.path.join(out1, "site.yaml"))["name"], payload_cli)

        # 2) Environment value with $(...) command substitution
        out2 = self.path("make-out-env")
        payload_env = '$(touch "%s") "Quoted"; TV' % marker
        env = dict(os.environ, TEMPLATE_OUT=out2, TEMPLATE_NAME=payload_env)
        proc2 = subprocess.run(
            ["make", "-C", ROOT, "template"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertFalse(os.path.exists(marker), "shell $() injection executed")
        self.assertEqual(build.load_site(os.path.join(out2, "site.yaml"))["name"], payload_env)


class RealTreeExportTests(TempDirTestCase):
    """The repository itself must export to a starter containing the docs."""

    def test_repository_exports_docs_and_examples(self):
        out = self.path("release")
        export_template.export_tree(ROOT, out, "Your TV")

        self.assertTrue(os.path.exists(os.path.join(out, "AGENT.md")))
        self.assertTrue(os.path.exists(os.path.join(out, "site.yaml")))
        self.assertTrue(os.path.isdir(os.path.join(out, "examples")))
        self.assertFalse(os.path.exists(os.path.join(out, "channels")))
        self.assertFalse(os.path.exists(os.path.join(out, "data")))
        self.assertFalse(os.path.exists(os.path.join(out, "dist")))
        self.assertEqual(build.load_site(os.path.join(out, "site.yaml"))["name"], "Your TV")


if __name__ == "__main__":
    unittest.main()
