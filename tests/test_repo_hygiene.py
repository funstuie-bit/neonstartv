"""Generic repository hygiene checks against accidental local-environment leaks.

Scans tracked source, documentation, configuration and test files (excluding
third-party baked archive.org metadata under ``data/`` and binary assets) for:

* personal workstation home paths
* private RFC 1918 LAN IPv4 addresses
* local/private network hostnames (``.local``, ``.lan``, ``.ts.net``, etc.)
* common credential and private-key patterns
* unexpected email addresses outside third-party licence notices and RFC 2606
  example domains
"""

import os
import pathlib
import re
import subprocess
import unittest


ROOT = pathlib.Path(__file__).resolve().parent.parent

SKIP_PREFIXES = ("data/", "assets/", "docs/screenshots/")
BINARY_SUFFIXES = (".png", ".gif", ".jpg", ".jpeg", ".woff2", ".mp3", ".ico", ".svg")

# Built dynamically where helpful so this test file never triggers its own rules.
HOME_PATH_RE = re.compile(
    r"(?:/" + "Users/[A-Za-z0-9._-]+|/" + "home/[A-Za-z0-9._-]+|[A-Za-z]:\\\\" + r"Users\\[A-Za-z0-9._-]+)"
)
PRIVATE_IPV4_RE = re.compile(
    r"\b(?:192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|"
    r"172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"
)
PRIVATE_DOMAIN_RE = re.compile(
    r"\b[a-z0-9][a-z0-9-]*\.(?:local|lan|home\.arpa|ts\.net|internal)\b",
    re.IGNORECASE,
)
SECRET_RE = re.compile(
    r"(?:"
    + "ghp" + r"_[A-Za-z0-9]{20,}|"
    + "github_pat" + r"_[A-Za-z0-9_]{20,}|"
    + "sk" + r"-[A-Za-z0-9]{20,}|"
    + "AIza" + r"[0-9A-Za-z_-]{35}|"
    + "-----BEGIN " + r"(?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----"
    + ")"
)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

ALLOWED_EMAIL_DOMAINS = (
    "example.com",
    "example.org",
    "example.net",
    "users.noreply.github.com",
)
ALLOWED_EXACT_EMAILS = {
    "info@indiantypefoundry.com",  # Vendored SIL OFL font copyright notice
}


def _repo_text_files():
    """Return relative paths of repository text files subject to hygiene checks."""
    try:
        out = subprocess.check_output(
            ["git", "-C", str(ROOT), "ls-files"],
            stderr=subprocess.DEVNULL,
        ).decode("utf-8")
        candidates = out.splitlines()
    except (OSError, subprocess.SubprocessError):
        candidates = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = sorted(
                d for d in dirnames
                if d not in (".git", ".cache", "dist", "releases", "__pycache__")
            )
            for fname in sorted(filenames):
                rel = os.path.relpath(os.path.join(dirpath, fname), ROOT)
                candidates.append(rel.replace(os.sep, "/"))

    selected = []
    for rel in candidates:
        if rel == "tests/test_repo_hygiene.py":
            continue
        if rel.startswith(SKIP_PREFIXES) or rel.lower().endswith(BINARY_SUFFIXES):
            continue
        full = ROOT / rel
        if full.is_file():
            selected.append((rel, full))
    return selected


class RepoHygieneTest(unittest.TestCase):
    def test_no_local_paths_private_networks_or_secrets(self):
        violations = []
        checks = (
            ("local home path", HOME_PATH_RE),
            ("private LAN IP", PRIVATE_IPV4_RE),
            ("private network domain", PRIVATE_DOMAIN_RE),
            ("credential or private key", SECRET_RE),
        )
        for rel, path in _repo_text_files():
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for lineno, line in enumerate(text.splitlines(), 1):
                for label, pattern in checks:
                    if pattern.search(line):
                        violations.append(f"{rel}:{lineno}: unexpected {label}")
        self.assertEqual(violations, [], "\n".join(violations))

    def test_no_unexpected_email_addresses(self):
        violations = []
        for rel, path in _repo_text_files():
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for lineno, line in enumerate(text.splitlines(), 1):
                for match in EMAIL_RE.finditer(line):
                    addr = match.group(0).lower()
                    domain = addr.split("@", 1)[1]
                    if addr in ALLOWED_EXACT_EMAILS or domain in ALLOWED_EMAIL_DOMAINS:
                        continue
                    violations.append(f"{rel}:{lineno}: unexpected email address")
        self.assertEqual(violations, [], "\n".join(violations))


if __name__ == "__main__":
    unittest.main()
