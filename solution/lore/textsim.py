"""Cheap, deterministic text similarity for spotting duplicates and contradictions.

No embeddings and no model calls: token overlap, subject keys (the things a rule is
about: libraries, commands, paths) and polarity (use X vs. not X).
"""

import re
from typing import Dict, List, Set, Tuple

STOP = set(
    """a an the and or but if then so to of in on at by for from with without into onto this that these those
    is are was were be been being it its it's we our us you your i me my they them their he she his her
    please just also really very should would could can may might will shall do does did done have has had
    all any each every some such than too only own same other more most less few about over under again
    here there when where why how what which who whom whose let lets let's ok okay yes no not don't dont
    never always must use using used make sure sure note project file files code thing things way""".split()
)
# Words kept for polarity but not as content tokens.
NEG_MARKERS = re.compile(r"\b(?:never|don'?t|do not|avoid|stop|no longer|not|instead of|rather than|over|ban|banned|forbid)\b", re.I)
SUBJ_AFTER = re.compile(
    r"\b(?:use|using|uses|with|via|run|runs|running|prefer|switch(?:ed)? to|move(?:d)? to|go(?:ne)? with|went with|stick with|keep)\s+([`'\"]?[\w@./:+#-]+)",
    re.I,
)
NEG_SUBJ = re.compile(
    r"\b(?:instead of|rather than|over|not|never use|don'?t use|do not use|no more|stop using|avoid|away from|"
    r"switched from|moved from|migrated from|replaced)\s+([`'\"]?[\w@./:+#-]+)",
    re.I,
)
BACKTICK = re.compile(r"`([^`]+)`")
WORD = re.compile(r"[A-Za-z0-9_@./+#-]+")


SYNONYMS = {
    "annotation": "hint", "annotate": "hint", "typed": "type", "typing": "type",
    "func": "function", "fn": "function", "method": "function",
    "repo": "project", "codebase": "project", "test": "test", "spec": "test",
    "deps": "dependency", "dependencie": "dependency", "package": "dependency", "lib": "library",
    "db": "database", "postgresql": "postgres", "pg": "postgres", "js": "javascript", "ts": "typescript",
    "forbid": "never", "prohibit": "never", "disallow": "never",
}


def stem(w: str) -> str:
    for suf in ("ing", "ies", "es", "ed", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def _norm_word(w: str) -> str:
    return w.strip("`'\".,;:!?()[]{}").lower()


def tokens(text: str) -> Set[str]:
    out = set()
    for raw in WORD.findall(text or ""):
        w = _norm_word(raw)
        if not w or w in STOP or len(w) < 2:
            continue
        st = stem(w)
        out.add(SYNONYMS.get(st, SYNONYMS.get(w, st)))
    return out


def subjects(text: str) -> Tuple[Set[str], Set[str]]:
    """(positive subjects, negative subjects)."""
    text = text or ""
    neg = {_norm_word(m) for m in NEG_SUBJ.findall(text)}
    pos = {_norm_word(m) for m in SUBJ_AFTER.findall(text)}
    for b in BACKTICK.findall(text):
        b = b.strip().lower()
        if b and b not in neg:
            pos.add(b)
    neg = {n for n in neg if n and n not in STOP}
    pos = {p for p in pos if p and p not in STOP} - neg
    return pos, neg


def negative(text: str) -> bool:
    return bool(NEG_MARKERS.search(text or ""))


def jaccard(a: Set[str], b: Set[str]) -> float:
    if not a and not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def score(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    pa, na = subjects(a)
    pb, nb = subjects(b)
    sa, sb = pa | na, pb | nb
    t = jaccard(ta, tb)
    if sa and sb:
        return 0.6 * t + 0.4 * jaccard(sa, sb)
    return t


def contradicts(a: str, b: str) -> bool:
    pa, na = subjects(a)
    pb, nb = subjects(b)
    return bool((pa & nb) or (na & pb))


DUPLICATE = "duplicate"
SIMILAR = "similar"
UNRELATED = "unrelated"


def classify(a: str, b: str) -> Tuple[str, float]:
    s = score(a, b)
    if contradicts(a, b):
        return SIMILAR, max(s, 0.5)
    if s >= 0.85 and negative(a) == negative(b):
        return DUPLICATE, s
    if s >= 0.45:
        return SIMILAR, s
    return UNRELATED, s


def best_matches(text: str, candidates: List[Tuple[str, str]], limit: int = 3, floor: float = 0.3) -> List[Dict]:
    """candidates: (key, text). Returns [{key, text, kind, score}] best first."""
    out = []
    for key, ct in candidates:
        kind, s = classify(text, ct)
        if kind != UNRELATED or s >= floor:
            out.append({"key": key, "text": ct, "kind": kind, "score": round(s, 2)})
    out.sort(key=lambda d: -d["score"])
    return out[:limit]
