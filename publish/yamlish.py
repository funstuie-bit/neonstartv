"""Minimal YAML-subset parser for NeonStarTV channel files.

Supported constructs:

* block mappings keyed by indentation (``key: value`` / nested ``key:``)
* ``- `` block sequences (scalars, or ``- key: value`` mapping items)
* inline ``[a, b]`` lists
* single- and double-quoted strings (with escapes), plus bare scalars
* ``null`` / ``~``, ``true`` / ``false``, integers and floats
* ``#`` comments, either whole-line or trailing a value
* blank lines

Anything outside this subset raises :class:`YamlishError` carrying the
offending 1-based line number.  ``load(text)`` parses a string,
``load_file(path)`` reads UTF-8 from disk.
"""

import re

__all__ = ["YamlishError", "load", "load_file"]


_INT_RE = re.compile(r"^[+-]?[0-9]+$")
_FLOAT_RE = re.compile(
    r"^[+-]?(?:[0-9]+\.[0-9]*|\.[0-9]+|[0-9]+)(?:[eE][+-]?[0-9]+)?$"
)

_DOUBLE_ESCAPES = {
    "0": "\0",
    "a": "\a",
    "b": "\b",
    "t": "\t",
    "n": "\n",
    "v": "\v",
    "f": "\f",
    "r": "\r",
    "e": "\x1b",
    '"': '"',
    "\\": "\\",
    "/": "/",
}


class YamlishError(ValueError):
    """Raised for anything outside the supported YAML subset."""

    def __init__(self, lineno, message):
        self.lineno = lineno
        self.message = message
        super().__init__("line %d: %s" % (lineno, message))


def _strip_comment(text):
    """Remove a trailing ``#`` comment, ignoring ``#`` inside quotes."""
    out = []
    quote = None
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if quote is not None:
            if quote == '"' and ch == "\\":
                out.append(ch)
                i += 1
                if i < n:
                    out.append(text[i])
                    i += 1
                continue
            if ch == quote:
                quote = None
            out.append(ch)
            i += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            out.append(ch)
        elif ch == "#" and (i == 0 or text[i - 1] in " \t"):
            break
        else:
            out.append(ch)
        i += 1
    return "".join(out).rstrip()


def _find_colon(text):
    """Return the index of a top-level ``: `` separator, or -1."""
    quote = None
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if quote is not None:
            if quote == '"' and ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ('"', "'"):
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == ":" and depth == 0:
            nxt = text[i + 1] if i + 1 < n else ""
            if nxt == "" or nxt in " \t":
                return i
        i += 1
    return -1


def _split_inline_list(text, lineno):
    """Split inline ``[a, b]`` contents on top-level commas."""
    parts = []
    buf = []
    quote = None
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if quote is not None:
            if quote == '"' and ch == "\\":
                buf.append(ch)
                i += 1
                if i < n:
                    buf.append(text[i])
                    i += 1
                continue
            if ch == quote:
                quote = None
            buf.append(ch)
        elif ch in ('"', "'"):
            quote = ch
            buf.append(ch)
        elif ch in "[{":
            depth += 1
            buf.append(ch)
        elif ch in "]}":
            depth -= 1
            buf.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    if quote is not None:
        raise YamlishError(lineno, "unterminated quote in inline list")
    parts.append("".join(buf))
    return parts


def _unescape_double(text, lineno):
    out = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 1
            if i >= n:
                raise YamlishError(lineno, "dangling escape in double-quoted string")
            esc = text[i]
            if esc == "u":
                hexs = text[i + 1 : i + 5]
                if len(hexs) != 4:
                    raise YamlishError(lineno, "malformed \\u escape")
                try:
                    out.append(chr(int(hexs, 16)))
                except ValueError:
                    raise YamlishError(lineno, "malformed \\u escape")
                i += 4
            elif esc in _DOUBLE_ESCAPES:
                out.append(_DOUBLE_ESCAPES[esc])
            else:
                raise YamlishError(lineno, "unknown escape '\\%s'" % esc)
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _lex(text):
    """Return ``(lineno, indent, content)`` for every significant line."""
    rows = []
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = _strip_comment(raw.rstrip("\r"))
        if not line.strip():
            continue
        indent = 0
        while indent < len(line) and line[indent] in " \t":
            if line[indent] == "\t":
                raise YamlishError(lineno, "tabs are not allowed for indentation")
            indent += 1
        rows.append((lineno, indent, line[indent:]))
    return rows


class _Parser:
    def __init__(self, rows):
        self.rows = rows
        self.pos = 0

    def parse(self):
        if not self.rows:
            return None
        value = self._block(self.rows[0][1])
        if self.pos != len(self.rows):
            raise YamlishError(
                self.rows[self.pos][0], "unexpected trailing content"
            )
        return value

    def _peek(self):
        if self.pos < len(self.rows):
            return self.rows[self.pos]
        return None

    def _block(self, indent):
        row = self.rows[self.pos]
        if row[1] != indent:
            raise YamlishError(row[0], "unexpected indentation")
        if row[2] == "-" or row[2].startswith("- "):
            return self._sequence(indent)
        return self._mapping(indent)

    def _mapping(self, indent):
        result = {}
        while self.pos < len(self.rows):
            lineno, ind, content = self.rows[self.pos]
            if ind < indent:
                break
            if ind > indent:
                raise YamlishError(lineno, "unexpected indentation")
            if content == "-" or content.startswith("- "):
                raise YamlishError(lineno, "sequence item inside a mapping")
            key, rest = self._split_key_value(lineno, content)
            if key in result:
                raise YamlishError(lineno, "duplicate key %r" % (key,))
            self.pos += 1
            rest = rest.strip()
            if rest == "":
                nxt = self._peek()
                if nxt is not None and nxt[1] > indent:
                    value = self._block(nxt[1])
                elif nxt is not None and nxt[1] == indent and (
                    nxt[2] == "-" or nxt[2].startswith("- ")
                ):
                    value = self._sequence(indent)
                else:
                    value = None
            else:
                value = self._value(lineno, rest)
            result[key] = value
        return result

    def _sequence(self, indent):
        result = []
        while self.pos < len(self.rows):
            lineno, ind, content = self.rows[self.pos]
            if ind < indent:
                break
            if ind > indent:
                raise YamlishError(lineno, "unexpected indentation")
            if not (content == "-" or content.startswith("- ")):
                break
            after = content[1:]
            spaces = len(after) - len(after.lstrip(" "))
            item_col = indent + 1 + spaces
            rest = after.strip()
            self.pos += 1
            if rest == "":
                nxt = self._peek()
                if nxt is not None and nxt[1] > indent:
                    result.append(self._block(nxt[1]))
                else:
                    result.append(None)
                continue
            if _find_colon(rest) >= 0:
                sub = [(lineno, item_col, rest)]
                while self.pos < len(self.rows) and self.rows[self.pos][1] >= item_col:
                    sub.append(self.rows[self.pos])
                    self.pos += 1
                result.append(_Parser(sub).parse())
            else:
                result.append(self._value(lineno, rest))
        return result

    def _split_key_value(self, lineno, content):
        idx = _find_colon(content)
        if idx < 0:
            raise YamlishError(lineno, "expected 'key: value', got %r" % (content,))
        key_text = content[:idx].strip()
        if not key_text:
            raise YamlishError(lineno, "empty mapping key")
        return self._key(lineno, key_text), content[idx + 1 :]

    def _key(self, lineno, text):
        if text[0] in ('"', "'"):
            value = self._scalar(lineno, text)
            if not isinstance(value, str):
                raise YamlishError(lineno, "quoted key must be a string")
            return value
        return text

    def _value(self, lineno, text):
        text = text.strip()
        if text.startswith("["):
            if not text.endswith("]"):
                raise YamlishError(lineno, "unterminated inline list")
            inner = text[1:-1].strip()
            if inner == "":
                return []
            return [self._scalar(lineno, part) for part in _split_inline_list(inner, lineno)]
        if text.startswith("{"):
            raise YamlishError(lineno, "inline mappings are not supported")
        return self._scalar(lineno, text)

    def _scalar(self, lineno, text):
        text = text.strip()
        if text == "":
            return None
        if text[0] == '"':
            if len(text) < 2 or text[-1] != '"':
                raise YamlishError(lineno, "unterminated double-quoted string")
            return _unescape_double(text[1:-1], lineno)
        if text[0] == "'":
            if len(text) < 2 or text[-1] != "'":
                raise YamlishError(lineno, "unterminated single-quoted string")
            return text[1:-1].replace("''", "'")
        low = text.lower()
        if low in ("null", "~"):
            return None
        if low == "true":
            return True
        if low == "false":
            return False
        if _INT_RE.match(text):
            return int(text)
        if _FLOAT_RE.match(text):
            return float(text)
        return text


def load(text):
    """Parse a YAML-subset document from ``text``."""
    if not isinstance(text, str):
        raise TypeError("yamlish.load expects str, got %r" % (type(text),))
    return _Parser(_lex(text)).parse()


def load_file(path):
    """Parse a YAML-subset document from a UTF-8 file."""
    with open(path, "r", encoding="utf-8") as handle:
        return load(handle.read())
