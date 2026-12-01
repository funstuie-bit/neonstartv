"""Polite, cache-backed access to the archive.org JSON APIs.

* ``search(query, rows, page, sort=None)`` -> ``advancedsearch.php`` docs list
* ``metadata(identifier)`` -> ``/metadata/<id>`` dictionary
* ``pick_video(files)`` -> ``(name, duration_float)`` for the preferred video

Every response is cached on disk under ``cache_dir`` keyed by the SHA-256 of
the exact request URL, so repeated runs (and ``--offline`` runs) never touch
the network.  Uncached fetches send a descriptive User-Agent, retry transient
failures, and sleep briefly afterwards.
"""

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

__all__ = [
    "ArchiveOrgError",
    "search",
    "metadata",
    "pick_video",
    "search_url",
    "metadata_url",
    "cache_path",
    "prune_cache",
]

BASE = "https://archive.org"
USER_AGENT = "NeonStarTV/0.1 (+https://github.com/funstuie-bit/neonstartv)"
SLEEP_SECONDS = 1.0
RETRIES = 3
TIMEOUT = 60


class ArchiveOrgError(RuntimeError):
    """Raised when a request cannot be served (network failure or --offline)."""


def search_url(query, rows, page, sort=None):
    """Build the advancedsearch.php URL for one page of results."""
    params = [("q", query)]
    for field in ("identifier", "title", "date"):
        params.append(("fl[]", field))
    params.append(("rows", str(int(rows))))
    params.append(("page", str(int(page))))
    params.append(("output", "json"))
    if sort:
        params.append(("sort[]", sort))
    return BASE + "/advancedsearch.php?" + urllib.parse.urlencode(params)


def metadata_url(identifier):
    """Build the metadata URL for one identifier."""
    return BASE + "/metadata/" + urllib.parse.quote(identifier, safe="")


def cache_path(cache_dir, url):
    """Return the cache file path for a request URL."""
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
    return os.path.join(cache_dir, digest + ".json")


def _read_cache(cache_dir, url, max_age=None):
    path = cache_path(cache_dir, url)
    if not os.path.exists(path):
        return None
    if max_age is not None:
        try:
            age = time.time() - os.path.getmtime(path)
        except OSError:
            return None
        if age > max_age:
            return None
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def prune_cache(cache_dir, max_age):
    """Remove cached JSON files older than ``max_age`` seconds; return count removed."""
    if max_age is None or not cache_dir or not os.path.isdir(cache_dir):
        return 0
    cutoff = time.time() - max_age
    removed = 0
    for name in os.listdir(cache_dir):
        if not name.endswith(".json"):
            continue
        path = os.path.join(cache_dir, name)
        try:
            if os.path.isfile(path) and os.path.getmtime(path) < cutoff:
                os.remove(path)
                removed += 1
        except OSError:
            continue
    return removed


def _write_cache(cache_dir, url, body):
    path = cache_path(cache_dir, url)
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(body)
    os.replace(tmp, path)


def _fetch_json(url, cache_dir, offline=False, sleep_seconds=SLEEP_SECONDS, retries=RETRIES, max_age=None):
    """Return parsed JSON for ``url``, reading from cache first."""
    cached = _read_cache(cache_dir, url, max_age=None if offline else max_age)
    if cached is not None:
        return cached
    if offline:
        raise ArchiveOrgError("offline mode: no cached response for %s" % url)

    last_error = None
    for attempt in range(retries):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                body = response.read().decode("utf-8")
            payload = json.loads(body)
            _write_cache(cache_dir, url, body)
            time.sleep(sleep_seconds)
            return payload
        except (urllib.error.URLError, urllib.error.HTTPError, OSError, ValueError) as exc:
            last_error = exc
            if attempt + 1 >= retries:
                break
            time.sleep(sleep_seconds * (attempt + 1))
    raise ArchiveOrgError("request failed: %s (%s)" % (url, last_error))


def search(query, rows, page=1, sort=None, cache_dir=".cache", offline=False, max_age=None):
    """Return the ``response.docs`` list for one advancedsearch page."""
    url = search_url(query, rows, page, sort=sort)
    payload = _fetch_json(url, cache_dir, offline=offline, max_age=max_age)
    response = payload.get("response") or {}
    return response.get("docs") or []


def metadata(identifier, cache_dir=".cache", offline=False, max_age=None):
    """Return the full metadata dictionary for one identifier."""
    return _fetch_json(metadata_url(identifier), cache_dir, offline=offline, max_age=max_age)


def _file_length(entry):
    raw = entry.get("length")
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


# The MP4 family reaches the browser under both extensions, and archive.org uses
# each: an upload that carries only `.m4v` plays fine but used to be dropped.
_VIDEO_EXTENSIONS = (".mp4", ".m4v")


def _is_video(entry):
    name = entry.get("name") or ""
    return name.lower().endswith(_VIDEO_EXTENSIONS)


def _is_mp4(entry):
    name = entry.get("name") or ""
    return name.lower().endswith(".mp4")


def _is_preferred(entry):
    fmt = (entry.get("format") or "").lower()
    return "h.264" in fmt or "mpeg4" in fmt


def list_videos(files):
    """Every playable video file in an item, ordered by name.

    Used when a single archive.org item holds many recordings (a whole series in
    one upload, for instance) and each should become its own programme.
    """
    keep = {}
    for entry in files or []:
        if not isinstance(entry, dict) or not _is_video(entry):
            continue
        name = entry.get("name")
        length = _file_length(entry)
        if not name or length is None or length <= 0:
            continue
        keep[name] = length
    # archive.org commonly publishes both `film.mp4` and `film.ia.mp4` — keep one
    for name in list(keep):
        lower = name.lower()
        for ext in _VIDEO_EXTENSIONS:
            if lower.endswith(".ia" + ext):
                twin = name[: -len(".ia" + ext)] + name[-len(ext):]
                if twin in keep:
                    del keep[name]
                break
    # Older uploads also publish a `_512kb` (or smaller) transcode beside the
    # primary MP4. It is the same recording, so the guide must not list it twice.
    for name in list(keep):
        lower = name.lower()
        for ext in _VIDEO_EXTENSIONS:
            if not lower.endswith(ext):
                continue
            stem = name[: -len(ext)]
            for suffix in ("_512kb", "_256kb", "_64kb"):
                if stem.lower().endswith(suffix):
                    twin = stem[: -len(suffix)] + name[-len(ext):]
                    if twin in keep:
                        del keep[name]
                    break
            break
    return sorted(keep.items(), key=lambda pair: pair[0].lower())


def pick_video(files):
    """Return ``(name, duration_float)`` for the preferred video file.

    Preference order: a playable ``.mp4``, then a playable ``.m4v``, then the
    remaining files in list order.  ``.mp4`` wins over ``.m4v`` because archive.org
    publishes its browser-sized h.264 derivative as ``.mp4`` beside the uploaded
    original (which can be the same film at ten times the size).  Files without a
    usable positive ``length`` are ignored.  Returns ``(None, None)`` when no
    candidate exists.
    """
    candidates = []
    for entry in files or []:
        if not isinstance(entry, dict) or not _is_video(entry):
            continue
        length = _file_length(entry)
        if length is None or length <= 0:
            continue
        candidates.append((entry.get("name"), length, entry))
    ordered = (
        [c for c in candidates if _is_mp4(c[2]) and _is_preferred(c[2])]
        + [c for c in candidates if not _is_mp4(c[2]) and _is_preferred(c[2])]
        + [c for c in candidates if _is_mp4(c[2]) and not _is_preferred(c[2])]
        + [c for c in candidates if not _is_mp4(c[2]) and not _is_preferred(c[2])]
    )
    if ordered:
        name, length, _ = ordered[0]
        return name, length
    return None, None
