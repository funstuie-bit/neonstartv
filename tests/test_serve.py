"""Tests for the static server's response headers, caching, compression and streaming."""

import gzip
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
        self._write("data/lineup.json", b'{"channels": [' + b'{"id":"x"},' * 40 + b'{"id":"y"}]}')
        self._write("assets/logo.png", b"\x89PNG\r\n\x1a\n" + b"0" * 512)
        self._write("clip.mp4", b"0123456789")
        self._write("big.bin", b"A" * (serve.CHUNK_SIZE * 2 + 123))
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

    def _get(self, path, headers=None, method="GET"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, headers=headers or {})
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
            self.assertTrue(response.getheader("ETag"))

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

    def test_etag_and_if_modified_since_return_304(self):
        first, _ = self._get("/data/lineup.json")
        etag = first.getheader("ETag")
        last_mod = first.getheader("Last-Modified")
        self.assertTrue(etag)
        self.assertTrue(last_mod)

        res_etag, body = self._get("/data/lineup.json", {"If-None-Match": etag})
        self.assertEqual(res_etag.status, 304)
        self.assertEqual(body, b"")
        self.assertTrue(res_etag.getheader("Date"))
        self.assertEqual(res_etag.getheader("Cache-Control"), "no-cache")

        res_ims, body2 = self._get("/data/lineup.json", {"If-Modified-Since": last_mod})
        self.assertEqual(res_ims.status, 304)
        self.assertEqual(body2, b"")

    def test_gzip_compression_for_json_and_not_for_png(self):
        res, body = self._get("/data/lineup.json", {"Accept-Encoding": "gzip, deflate"})
        self.assertEqual(res.status, 200)
        self.assertEqual(res.getheader("Content-Encoding"), "gzip")
        self.assertEqual(res.getheader("Vary"), "Accept-Encoding")
        raw = gzip.decompress(body)
        self.assertTrue(raw.startswith(b'{"channels": ['))

        # ETag for gzipped response revalidates to 304
        res304, body304 = self._get(
            "/data/lineup.json",
            {"Accept-Encoding": "gzip", "If-None-Match": res.getheader("ETag")},
        )
        self.assertEqual(res304.status, 304)
        self.assertEqual(body304, b"")

        # Binary media stays uncompressed even when gzip is accepted
        png_res, _ = self._get("/assets/logo.png", {"Accept-Encoding": "gzip"})
        self.assertEqual(png_res.status, 200)
        self.assertIsNone(png_res.getheader("Content-Encoding"))

    def test_chunked_streaming_for_large_files(self):
        res, body = self._get("/big.bin")
        self.assertEqual(res.status, 200)
        self.assertEqual(len(body), serve.CHUNK_SIZE * 2 + 123)

    def test_blocks_symlink_escaping_document_root(self):
        with tempfile.TemporaryDirectory() as outside:
            secret = os.path.join(outside, "secret.txt")
            with open(secret, "wb") as fh:
                fh.write(b"top-secret")
            os.symlink(secret, os.path.join(self.root, "leak.txt"))
            res, _ = self._get("/leak.txt")
            self.assertEqual(res.status, 404)

    def test_allows_symlinked_document_root_while_blocking_escape(self):
        with tempfile.TemporaryDirectory() as parent:
            target_dir = os.path.join(parent, "release")
            outside_file = os.path.join(parent, "outside.txt")
            os.makedirs(target_dir)
            with open(os.path.join(target_dir, "ok.txt"), "wb") as fh:
                fh.write(b"ok")
            with open(outside_file, "wb") as fh:
                fh.write(b"secret")
            os.symlink(outside_file, os.path.join(target_dir, "escape.txt"))
            link_root = os.path.join(parent, "dist")
            os.symlink(target_dir, link_root)

            srv = serve.Server(("127.0.0.1", 0), link_root)
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
                conn.request("GET", "/ok.txt")
                r_ok = conn.getresponse()
                body_ok = r_ok.read()
                conn.close()
                self.assertEqual(r_ok.status, 200)
                self.assertEqual(body_ok, b"ok")

                conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
                conn.request("GET", "/escape.txt")
                r_esc = conn.getresponse()
                r_esc.read()
                conn.close()
                self.assertEqual(r_esc.status, 404)
            finally:
                srv.shutdown()
                srv.server_close()
                th.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
