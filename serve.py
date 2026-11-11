#!/usr/bin/env python3
"""NeonStarTV static server.

Serves a directory of static files over HTTP (stdlib only, Python 3.9+).
The client syncs its clock to the server's ``Date`` header, so every response
carries an accurate HTTP-date. ``Range`` requests are honoured, which lets a
browser seek within locally served ``.mp4`` files.

Usage:
    python3 serve.py [--dir dist] [--port 8899] [--host 127.0.0.1]
"""

import argparse
import os
import socket
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

# Explicit content types for the assets this project serves; fall back to a
# small built-in table rather than depending on the platform's mime database.
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mp3": "audio/mpeg",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".txt": "text/plain; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".map": "application/json; charset=utf-8",
}


def _guess_type(path):
    ext = os.path.splitext(path)[1].lower()
    return CONTENT_TYPES.get(ext, "application/octet-stream")


# The guide is updated by replacing the whole build behind a symlink, so cached
# manifests would otherwise pin an old schedule (and old titles) in the browser.
REVALIDATE_TYPES = {
    ".html", ".htm", ".css", ".js", ".mjs", ".json", ".webmanifest", ".map",
}


def _cache_control(path):
    ext = os.path.splitext(path)[1].lower()
    return [("Cache-Control", "no-cache")] if ext in REVALIDATE_TYPES else []


class Handler(BaseHTTPRequestHandler):
    server_version = "NeonStarTV/0.1"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # -- logging: one startup line only, silence per-request noise -----------
    def log_message(self, fmt, *args):  # noqa: A003 - stdlib signature
        pass

    def log_error(self, fmt, *args):
        pass

    # -- helpers -------------------------------------------------------------
    def version_string(self):
        return self.server_version

    def _http_date(self):
        """Current time as an HTTP-date (RFC 7231, GMT)."""
        return self.date_time_string(datetime.now(timezone.utc).timestamp())

    def _send_headers(self, status, ctype, extra=()):
        # Emit the status line and headers ourselves (rather than via
        # send_response) so Date is computed once, at response time, and the
        # client's clock sync gets exactly one accurate value.
        self.send_response_only(status)
        self.send_header("Server", self.version_string())
        self.send_header("Date", self._http_date())
        self.send_header("Content-Type", ctype)
        for key, value in extra:
            self.send_header(key, value)
        self.end_headers()

    def _resolve(self, url_path):
        """Map a request path to a safe absolute path under the served root.

        Returns None if the path escapes the root directory.
        """
        path = unquote(urlsplit(url_path).path)
        if "\x00" in path:
            return None
        root = os.path.abspath(self.server.root)
        # Join with the root-relative path, then normalise away any "..".
        target = os.path.abspath(os.path.join(root, path.lstrip("/")))
        if target != root and not target.startswith(root + os.sep):
            return None
        if os.path.isdir(target):
            target = os.path.join(target, "index.html")
        return target

    def _not_found(self):
        body = b"404 Not Found\n"
        self._send_headers(
            404,
            "text/plain; charset=utf-8",
            [("Content-Length", str(len(body)))],
        )
        if self.command != "HEAD":
            self.wfile.write(body)

    def _parse_range(self, header, size):
        """Parse a single-range ``bytes=`` header. Returns (start, end) or None."""
        if not header or not header.startswith("bytes="):
            return None
        spec = header[len("bytes="):].strip()
        if "," in spec:  # only single ranges are supported
            return None
        try:
            first, _, last = spec.partition("-")
            if first == "":
                # Suffix range: last N bytes.
                n = int(last)
                if n <= 0:
                    return None
                start = max(0, size - n)
                end = size - 1
            else:
                start = int(first)
                end = int(last) if last else size - 1
        except ValueError:
            return None
        if start > end or start >= size:
            return None
        return start, min(end, size - 1)

    def _serve_file(self, absolute, head_only=False):
        try:
            size = os.path.getsize(absolute)
            mtime = os.path.getmtime(absolute)
        except OSError:
            self._not_found()
            return

        range_header = self.headers.get("Range")
        rng = self._parse_range(range_header, size) if range_header else None
        # HEAD (and any head_only call) returns headers only.
        send_body = not head_only and self.command != "HEAD"

        if range_header and rng is None:
            # Unsatisfiable range.
            self._send_headers(
                416,
                "text/plain; charset=utf-8",
                [("Content-Range", "bytes */%d" % size), ("Content-Length", "0")],
            )
            return

        try:
            with open(absolute, "rb") as fh:
                if rng is None:
                    self._send_headers(
                        200,
                        _guess_type(absolute),
                        [
                            ("Content-Length", str(size)),
                            ("Accept-Ranges", "bytes"),
                            ("Last-Modified", self.date_time_string(mtime)),
                        ] + _cache_control(absolute),
                    )
                    if send_body:
                        self.wfile.write(fh.read(size))
                else:
                    start, end = rng
                    fh.seek(start)
                    chunk = fh.read(end - start + 1)
                    self._send_headers(
                        206,
                        _guess_type(absolute),
                        [
                            ("Content-Length", str(len(chunk))),
                            ("Accept-Ranges", "bytes"),
                            ("Content-Range", "bytes %d-%d/%d" % (start, end, size)),
                            ("Last-Modified", self.date_time_string(mtime)),
                        ] + _cache_control(absolute),
                    )
                    if send_body:
                        self.wfile.write(chunk)
        except OSError:
            self._not_found()

    def _handle(self, head_only=False):
        absolute = self._resolve(self.path)
        if absolute is None:
            self._not_found()
            return
        if not os.path.isfile(absolute):
            self._not_found()
            return
        self._serve_file(absolute, head_only=head_only)

    def do_GET(self):  # noqa: N802 - stdlib signature
        self._handle()

    def do_HEAD(self):  # noqa: N802 - stdlib signature
        self._handle(head_only=True)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, root):
        self.root = root
        super().__init__(address, Handler)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Serve a NeonStarTV build tree.")
    parser.add_argument("--dir", default="dist", help="directory to serve")
    parser.add_argument("--port", type=int, default=8899, help="port to listen on")
    parser.add_argument(
        "--host", default="127.0.0.1", help="address to bind (default 127.0.0.1)"
    )
    args = parser.parse_args(argv)

    root = os.path.abspath(args.dir)
    if not os.path.isdir(root):
        sys.stderr.write("serve.py: directory not found: %s\n" % args.dir)
        return 1

    try:
        server = Server((args.host, args.port), root)
    except OSError as exc:
        if exc.errno == getattr(socket, "EADDRINUSE", None):
            sys.stderr.write("serve.py: port %d already in use\n" % args.port)
        else:
            sys.stderr.write("serve.py: %s\n" % exc)
        return 1

    sys.stderr.write(
        "NeonStarTV serving %s at http://%s:%d/\n" % (root, args.host, args.port)
    )
    sys.stderr.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        sys.stderr.write("\n")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
