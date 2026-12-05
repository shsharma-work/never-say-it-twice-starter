"""Find secrets before anything is written.

Three tiers:
1. Known key formats and credential assignments (patterns).
2. Long high-entropy tokens, and plain-word passwords ("the password is hunter22").
3. Literal values from the project's .env files (read in memory, never stored).

User-provided text with a secret is refused. Text lore writes on its own
(failure output, commands) is masked instead.
"""

import math
import os
import re
from typing import Dict, List, Tuple

MASK = "[secret]"

PATTERNS: List[Tuple[str, str]] = [
    ("Anthropic/OpenAI key", r"sk-(?:ant-)?[A-Za-z0-9_-]{20,}"),
    ("Stripe key", r"\b[rsp]k_(?:live|test)_[A-Za-z0-9]{16,}"),
    ("GitHub token", r"\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{30,}"),
    ("GitHub token", r"\bgithub_pat_[A-Za-z0-9_]{30,}"),
    ("npm token", r"\bnpm_[A-Za-z0-9]{30,}"),
    ("AWS access key", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("Slack token", r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    ("Slack webhook", r"https://hooks\.slack\.com/services/[A-Za-z0-9/]+"),
    ("Google API key", r"\bAIza[0-9A-Za-z_-]{35}\b"),
    ("JWT", r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    ("private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("URL with credentials", r"[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@"),
    ("bearer token", r"[Bb]earer\s+[A-Za-z0-9._~+/-]{20,}"),
    (
        "credential assignment",
        r"(?i)\b(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|client[_-]?secret|auth)\b[\"']?\s*[:=]\s*[\"']?(?!\$\{?)[^\s\"'`]{6,}",
    ),
]

# "the password is hunter22", "token was abc123xyz", "pin: 4471"
PLAIN = re.compile(
    r"(?i)\b(?:password|passphrase|passcode|pin|secret|token|api key|apikey|credentials?)\b"
    r"(?:\s+(?:for|of|to)\s+[\w.-]+)?\s*(?:is|was|=|:|are)\s+[\"'`]?([^\s\"'`,;]{4,})"
)
PLAIN_ALLOW = {
    "stored", "kept", "in", "set", "the", "a", "an", "required", "needed", "missing", "rotated",
    "secret", "private", "available", "read", "loaded", "defined", "configured", "located", "saved",
    "env", "never", "not", "only", "managed", "provided", "passed", "injected", "fetched",
}

TOKEN = re.compile(r"[A-Za-z0-9+/=_\-]{20,}")
HEXSHA = re.compile(r"^[0-9a-f]{7,64}$")
UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def entropy(s: str) -> float:
    if not s:
        return 0.0
    counts: Dict[str, int] = {}
    for c in s:
        counts[c] = counts.get(c, 0) + 1
    n = len(s)
    return -sum(v / n * math.log2(v / n) for v in counts.values())


def _classes(s: str) -> int:
    return sum(
        [
            any(c.islower() for c in s),
            any(c.isupper() for c in s),
            any(c.isdigit() for c in s),
            any(c in "+/=_-" for c in s),
        ]
    )


def _looks_random(tok: str) -> bool:
    if HEXSHA.match(tok) or UUID.match(tok):
        return False
    if "/" in tok and tok.count("/") >= 2 and not any(c.isdigit() for c in tok):
        return False  # a path
    return len(tok) >= 20 and entropy(tok) >= 4.0 and _classes(tok) >= 3


_env_cache: Dict[str, Tuple[float, List[str]]] = {}


def env_values(root: str) -> List[str]:
    """Literal values from .env* files at the project root (kept in memory only)."""
    vals: List[str] = []
    try:
        names = [n for n in os.listdir(root) if n.startswith(".env")]
    except OSError:
        return vals
    for n in names:
        if n.endswith((".example", ".sample", ".template")):
            continue
        p = os.path.join(root, n)
        try:
            mt = os.path.getmtime(p)
            cached = _env_cache.get(p)
            if cached and cached[0] == mt:
                vals.extend(cached[1])
                continue
            got = []
            with open(p, encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    v = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if len(v) >= 6 and v.lower() not in ("true", "false", "localhost", "development", "production"):
                        got.append(v)
            _env_cache[p] = (mt, got)
            vals.extend(got)
        except OSError:
            continue
    return vals


def find(text: str, root: str = "") -> List[str]:
    """Kinds of secrets found in text (never the values)."""
    if not text:
        return []
    kinds: List[str] = []
    for kind, pat in PATTERNS:
        if re.search(pat, text):
            kinds.append(kind)
    for m in PLAIN.finditer(text):
        val = m.group(1)
        if val.lower().strip(".") not in PLAIN_ALLOW and not val.startswith(("$", "{", ".env", "<", "[")):
            kinds.append("password in plain words")
            break
    for tok in TOKEN.findall(text):
        if _looks_random(tok):
            kinds.append("random-looking token")
            break
    if root:
        for v in env_values(root):
            if v in text:
                kinds.append("a value from your .env file")
                break
    seen = []
    for k in kinds:
        if k not in seen:
            seen.append(k)
    return seen


def mask(text: str, root: str = "") -> str:
    """Replace anything secret-looking with [secret]."""
    if not text:
        return text
    out = text
    for _, pat in PATTERNS:
        out = re.sub(pat, MASK, out)
    out = PLAIN.sub(lambda m: m.group(0).replace(m.group(1), MASK) if m.group(1).lower() not in PLAIN_ALLOW else m.group(0), out)
    out = TOKEN.sub(lambda m: MASK if _looks_random(m.group(0)) else m.group(0), out)
    if root:
        for v in env_values(root):
            out = out.replace(v, MASK)
    return out
