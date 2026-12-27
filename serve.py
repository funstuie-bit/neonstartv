#!/usr/bin/env python3
"""NeonStarTV static server.

Serves a directory of static files over HTTP (stdlib only, Python 3.9+).
The client syncs its clock to the server's ``Date`` header, so every response
carries an accurate HTTP-date. ``Range`` requests are honoured (streamed in
chunks), text/JSON assets support ``ETag`` / ``If-Modified-Since`` (304) and
on-the-fly ``gzip`` compression, and abrupt client disconnects are ignored
instead of filling the server log with tracebacks.

Usage:
    python3 serve.py [--dir dist] [--port 8899] [--host 127.0.0.1]
"""

import argparse
import email.utils
import gzip
import os
import re
import socket
import sys
from datetime import datetime, timezone
from functools import lru_cache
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

CHUNK_SIZE = 65536
MIN_GZIP_SIZE = 256

# The guide is updated by replacing the whole build behind a symlink, so cached
# manifests would otherwise pin an old schedule (and old titles) in the browser.
REVALIDATE_TYPES = {
    ".html", ".htm", ".css", ".js", ".mjs", ".json", ".webmanifest", ".map",
}

COMPRESSIBLE_TYPES = {
    ".html", ".htm", ".css", ".js", ".mjs", ".json", ".svg", ".txt", ".webmanifest", ".map",
}

_DISCONNECT_ERRORS = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError)
_GZIP_ACCEPT_RE = re.compile(r"(?:^|,)\s*gzip\s*(?:;\s*q\s*=\s*([0-9.]+))?(?:\s*,|$)", re.I)


def _guess_type(path):
    ext = os.path.splitext(path)[1].lower()
    return CONTENT_TYPES.get(ext, "application/octet-stream")


def _cache_control(path):
    ext = os.path.splitext(path)[1].lower()
    return [("Cache-Control", "no-cache")] if ext in REVALIDATE_TYPES else []


def _is_compressible(path, size):
    ext = os.path.splitext(path)[1].lower()
    return ext in COMPRESSIBLE_TYPES and size >= MIN_GZIP_SIZE


def _accepts_gzip(header):
    if not header:
        return False
    match = _GZIP_ACCEPT_RE.search(header)
    if not match:
        return False
    q = match.group(1)
    if q is None:
        return True
    try:
        return float(q) > 0
    except ValueError:
        return False


def _make_etag(size, mtime_ns, compressed=False):
    tag = "%x-%x" % (mtime_ns, size)
    if compressed:
        tag += "-gzip"
    return '"%s"' % tag


def _etag_matches(header, etag):
    if not header:
        return False
    target = etag.strip()
    if target.startswith("W/"):
        target = target[2:]
    for token in header.split(","):
        cand = token.strip()
        if cand == "*":
            return True
        if cand.startswith("W/"):
            cand = cand[2:]
        if cand == target:
            return True
    return False


def _not_modified_since(header, mtime):
    if not header:
        return False
    try:
        since = email.utils.parsedate_to_datetime(header)
    except (TypeError, ValueError, IndexError):
        return False
    if since is None:
        return False
    if since.tzinfo is None:
        since = since.replace(tzinfo=timezone.utc)
    return int(mtime) <= int(since.timestamp())


def _compress(data):
    return gzip.compress(data, compresslevel=6)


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
        if ctype is not None:
            self.send_header("Content-Type", ctype)
        for key, value in extra:
            self.send_header(key, value)
        self.end_headers()

    def _resolve(self, url_path):
        """Map a request path to a safe real path inside the served root.

        Resolves symlinks on both the document root and the requested target so
        a symlink placed inside the served tree can never expose a file outside
        it. Returns None if the path escapes the resolved root directory.
        """
        path = unquote(urlsplit(url_path).path)
        if "\x00" in path:
            return None
        root = os.path.realpath(self.server.root)
        joined = os.path.abspath(os.path.join(root, path.lstrip("/")))
        if joined != root and not joined.startswith(root + os.sep):
            return None
        if os.path.isdir(joined):
            joined = os.path.join(joined, "index.html")
        target = os.path.realpath(joined)
        if target != root and not target.startswith(root + os.sep):
            return None
        return target

    def _not_found(self):
        body = b"404 Not Found\n"
        try:
            self._send_headers(
                404,
                "text/plain; charset=utf-8",
                [("Content-Length", str(len(body)))],
            )
            if self.command != "HEAD":
                self.wfile.write(body)
        except _DISCONNECT_ERRORS:
            pass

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

    def _stream_bytes(self, fh, remaining):
        while remaining > 0:
            chunk = fh.read(min(CHUNK_SIZE, remaining))
            if not chunk:
                break
            self.wfile.write(chunk)
            remaining -= len(chunk)

    def _serve_file(self, absolute, head_only=False):
        try:
            st = os.stat(absolute)
            size = st.st_size
            mtime = st.st_mtime
            mtime_ns = getattr(st, "st_mtime_ns", int(mtime * 1e9))
        except OSError:
            self._not_found()
            return

        range_header = self.headers.get("Range")
        rng = self._parse_range(range_header, size) if range_header else None
        # HEAD (and any head_only call) returns headers only.
        send_body = not head_only and self.command != "HEAD"

        if range_header and rng is None:
            # Unsatisfiable range.
            try:
                self._send_headers(
                    416,
                    "text/plain; charset=utf-8",
                    [("Content-Range", "bytes */%d" % size), ("Content-Length", "0")],
                )
            except _DISCONNECT_ERRORS:
                pass
            return

        compressible = _is_compressible(absolute, size)
        use_gzip = rng is None and compressible and _accepts_gzip(self.headers.get("Accept-Encoding"))
        etag = _make_etag(size, mtime_ns, compressed=use_gzip)
        last_mod = self.date_time_string(mtime)

        if rng is None:
            inm = self.headers.get("If-None-Match")
            ims = self.headers.get("If-Modified-Since")
            matched = _etag_matches(inm, etag) if inm else _not_modified_since(ims, mtime)
            if matched:
                extra = [
                    ("ETag", etag),
                    ("Last-Modified", last_mod),
                ] + _cache_control(absolute)
                if compressible:
                    extra.append(("Vary", "Accept-Encoding"))
                try:
                    self._send_headers(304, None, extra)
                except _DISCONNECT_ERRORS:
                    pass
                return

        try:
            with open(absolute, "rb") as fh:
                if rng is None and use_gzip:
                    payload = self.server.gzip_payload(fh.read())
                    extra = [
                        ("Content-Length", str(len(payload))),
                        ("Content-Encoding", "gzip"),
                        ("Vary", "Accept-Encoding"),
                        ("ETag", etag),
                        ("Last-Modified", last_mod),
                    ] + _cache_control(absolute)
                    self._send_headers(200, _guess_type(absolute), extra)
                    if send_body:
                        self.wfile.write(payload)
                elif rng is None:
                    extra = [
                        ("Content-Length", str(size)),
                        ("Accept-Ranges", "bytes"),
                        ("ETag", etag),
                        ("Last-Modified", last_mod),
                    ] + _cache_control(absolute)
                    if compressible:
                        extra.append(("Vary", "Accept-Encoding"))
                    self._send_headers(200, _guess_type(absolute), extra)
                    if send_body:
                        self._stream_bytes(fh, size)
                else:
                    start, end = rng
                    length = end - start + 1
                    fh.seek(start)
                    extra = [
                        ("Content-Length", str(length)),
                        ("Accept-Ranges", "bytes"),
                        ("Content-Range", "bytes %d-%d/%d" % (start, end, size)),
                        ("ETag", _make_etag(size, mtime_ns, compressed=False)),
                        ("Last-Modified", last_mod),
                    ] + _cache_control(absolute)
                    self._send_headers(206, _guess_type(absolute), extra)
                    if send_body:
                        self._stream_bytes(fh, length)
        except _DISCONNECT_ERRORS:
            return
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
        # Cache by the actual bytes, so permissions, symlink swaps and rewrites
        # with identical size and mtime still follow the normal read path.
        self._small_gzip = lru_cache(maxsize=16)(_compress)
        self._large_gzip = lru_cache(maxsize=1)(_compress)
        super().__init__(address, Handler)

    def gzip_payload(self, data):
        # Retain at most 4 MiB of small inputs and one guide up to 8 MiB,
        # plus their compressed outputs. Larger responses bypass both caches.
        if len(data) <= 256 * 1024:
            return self._small_gzip(data)
        if len(data) <= 8 * 1024 * 1024:
            return self._large_gzip(data)
        return _compress(data)

    def handle_error(self, request, client_address):
        # Browsers routinely cancel Range/fetch connections on channel switches;
        # ignore client-side disconnects instead of filling the log with tracebacks.
        _, exc, _ = sys.exc_info()
        if isinstance(exc, _DISCONNECT_ERRORS):
            return
        super().handle_error(request, client_address)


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
