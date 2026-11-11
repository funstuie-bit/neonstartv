"""Tests for the static server's response headers."""

import http.client
import os
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import serve  # noqa: E402


class ServeHeadersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "data"))
        os.makedirs(os.path.join(self.root, "assets"))
        self._write("app.js", b"console.log(1);")
        self._write("data/lineup.json", b'{"channels": []}')
        self._write("assets/logo.png", b"\x89PNG\r\n\x1a\n")
        self._write("clip.mp4", b"0123456789")
        self.server = serve.Server(("127.0.0.1", 0), self.root)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tmp.cleanup()

    def _write(self, rel, data):
        path = os.path.join(self.root, rel)
        with open(path, "wb") as fh:
            fh.write(data)

    def _get(self, path, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", path, headers=headers or {})
            response = conn.getresponse()
            body = response.read()
            return response, body
        finally:
            conn.close()

    def test_code_and_schedule_revalidate(self):
        # The guide is swapped behind a symlink, so a cached manifest would keep
        # showing a stale schedule (and stale programme titles).
        for path in ("/app.js", "/data/lineup.json"):
            response, _ = self._get(path)
            self.assertEqual(response.status, 200)
            self.assertEqual(response.getheader("Cache-Control"), "no-cache", path)

    def test_media_is_not_forced_to_revalidate(self):
        response, _ = self._get("/assets/logo.png")
        self.assertEqual(response.status, 200)
        self.assertIsNone(response.getheader("Cache-Control"))

    def test_range_requests_still_work(self):
        response, body = self._get("/clip.mp4", {"Range": "bytes=2-5"})
        self.assertEqual(response.status, 206)
        self.assertEqual(body, b"2345")
        self.assertEqual(response.getheader("Content-Range"), "bytes 2-5/10")
        self.assertEqual(response.getheader("Accept-Ranges"), "bytes")


if __name__ == "__main__":
    unittest.main()