"""Sanitize Odoo XML-RPC/JSON-RPC fault text before it reaches callers or logs.

Standalone helper. Strips traceback wrappers, filesystem paths, user details,
credentials, and URL userinfo while keeping the business fault message.
"""

from __future__ import annotations

import ast
import re

_FAULT_WRAPPER_RE = re.compile(
    r"^<Fault\s+[^:]+:\s*(.*)>\s*$",
    re.DOTALL,
)
_TRACEBACK_MARK = "Traceback (most recent call last):"
_EXCEPTION_PREFIX_RE = re.compile(
    r"^(?:[\w.]+\.)?(?:UserError|ValidationError|AccessError|"
    r"MissingError|RedirectWarning):\s*(.*)$"
)
_FILE_DQ_RE = re.compile(r'File\s+"[^"]+"(?:,\s*line\s+\d+)?(?:,\s*in\s+\S+)?')
_FILE_SQ_RE = re.compile(r"File\s+'[^']+'(?:,\s*line\s+\d+)?(?:,\s*in\s+\S+)?")
_UNIX_PATH_RE = re.compile(
    r"(?<![\w.])/(?:usr|opt|app|var|home|tmp|srv)(?:/[^\s'\"\)\],;:]*)*"
)
_USER_DETAIL_RE = re.compile(r"(?i)\bUser:\s*[^\n]+")
_USERINFO_URL_RE = re.compile(
    r"([a-zA-Z][a-zA-Z0-9+.-]*://)([^/\s@]+)@"
)
_CREDENTIAL_KV_RE = re.compile(
    r"""(?ix)
    ["']?
    \b(password|passwd|pwd|api[_-]?key|access[_-]?token|refresh[_-]?token|
       client[_-]?secret|token|secret|authorization|credential)s?\b
    ["']?
    \s*[:=]\s*
    (?:
        "(?:\\.|[^"\\])*"
      | '(?:\\.|[^'\\])*'
      | (?:Bearer|Basic|Digest|Token)\s+[^\s"']+
      | [^\s,;}\]]+
    )
    """
)
# Unquoted scheme tokens must not consume surrounding quotes, so a quoted
# password such as password="alpha beta Bearer gamma" keeps its closing quote.
_AUTH_SCHEME_VALUE = r'(?:"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[^\s"\']+)'
# Digest params are comma-separated, so unquoted values must stop at commas.
_DIGEST_PARAM_VALUE = r'(?:"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[^\s,"\']+)'
_AUTH_SCHEME_RE = re.compile(
    rf"""(?ix)
    \b(?:Bearer|Basic|Token)\s+{_AUTH_SCHEME_VALUE}
    |
    \bDigest\s+(?:
        [A-Za-z0-9._\-]+\s*=\s*{_DIGEST_PARAM_VALUE}
        (?:\s*,\s*[A-Za-z0-9._\-]+\s*=\s*{_DIGEST_PARAM_VALUE})*
      | [^\s"']+
    )
    """
)


def _unescape_fault_inner(inner: str) -> str:
    text = inner.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        try:
            value = ast.literal_eval(text)
            if isinstance(value, str):
                return value
        except (SyntaxError, ValueError):
            text = text[1:-1]
    return (
        text.replace("\\n", "\n")
        .replace("\\t", "\t")
        .replace("\\'", "'")
        .replace('\\"', '"')
        .replace("\\\\", "\\")
    )


def _unwrap_fault(text: str) -> str:
    match = _FAULT_WRAPPER_RE.match(text.strip())
    if not match:
        return text
    return _unescape_fault_inner(match.group(1))


def _is_traceback_frame(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    if line.startswith(" ") or line.startswith("\t"):
        return True
    if stripped.startswith("File ") or stripped.startswith('File "') or stripped.startswith("File '"):
        return True
    return False


def _strip_traceback(text: str) -> str:
    if _TRACEBACK_MARK not in text:
        return text
    before, after = text.split(_TRACEBACK_MARK, 1)
    kept = []
    for raw_line in after.splitlines():
        if _is_traceback_frame(raw_line):
            continue
        kept.append(_strip_exception_prefix(raw_line.strip()))
    body = " ".join(part for part in kept if part)
    prefix = before.strip()
    if prefix and body:
        return f"{prefix} {body}"
    return body or prefix or "Odoo request failed"


def _strip_exception_prefix(text: str) -> str:
    match = _EXCEPTION_PREFIX_RE.match(text.strip())
    if match and match.group(1).strip():
        return match.group(1).strip()
    return text


def sanitize_odoo_fault_message(raw: str) -> str:
    """Return a caller-safe Odoo fault message.

    Removes ``<Fault ...>`` wrappers, Python tracebacks, filesystem paths,
    ``User:`` details, credential key/value pairs, Authorization scheme
    credentials, and URL userinfo. Clean business text such as
    ``Operation not allowed`` is kept.
    """
    text = "" if raw is None else str(raw)
    text = _unwrap_fault(text)
    text = _strip_traceback(text)
    text = _strip_exception_prefix(text)

    text = _FILE_DQ_RE.sub("[file]", text)
    text = _FILE_SQ_RE.sub("[file]", text)
    text = _UNIX_PATH_RE.sub("[path]", text)
    text = _USER_DETAIL_RE.sub("User: [redacted]", text)
    text = _USERINFO_URL_RE.sub(r"\1[redacted]@", text)
    # Redact Authorization schemes before generic credential assignment so
    # "Authorization: Basic <encoded>" cannot leave the credential behind.
    text = _AUTH_SCHEME_RE.sub(
        lambda m: f"{m.group(0).split(None, 1)[0]} [redacted]",
        text,
    )
    text = _CREDENTIAL_KV_RE.sub(lambda m: f"{m.group(1)}=[redacted]", text)

    text = text.replace(_TRACEBACK_MARK, " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text or "Odoo request failed"
