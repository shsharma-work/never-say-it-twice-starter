"""Split a shell command into the simple commands it really runs.

`cd app && FOO=1 sudo pip install x | tee log` → ["cd app", "pip install x", "tee log"]
Unwraps bash -c / sh -c / eval / env / sudo / timeout / nice / nohup / xargs / command / exec,
and the contents of $( ) and backticks. Best effort and never raises.
"""

import re
import shlex
from typing import List, Tuple

WRAPPERS = {"sudo", "env", "timeout", "nice", "nohup", "command", "exec", "time", "xargs", "doas", "stdbuf", "ionice"}
SHELLS = {"bash", "sh", "zsh", "dash"}
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
SUBST = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")
OPS = {";", "&&", "||", "|", "&", "|&", ";;", "\n"}


def _tokens(cmd: str) -> List[str]:
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|")
        lex.whitespace_split = True
        lex.commenters = ""
        return list(lex)
    except ValueError:
        return cmd.replace("&&", " ; ").replace("||", " ; ").replace("|", " ; ").split()


REDIR_NOISE = re.compile(r"\s\d?>&\d|\s\d?>\s*/dev/null|\s&>\s*/dev/null")


def _strip_wrappers(words: List[str], keep_env: bool = False) -> List[str]:
    i = 0
    env: List[str] = []
    while i < len(words):
        w = words[i]
        if ASSIGN.match(w):
            env.append(w)
            i += 1
            continue
        base = w.rsplit("/", 1)[-1]
        if base in WRAPPERS:
            i += 1
            # skip wrapper options and their numeric args (timeout 30, nice -n 5, sudo -u x)
            while i < len(words) and (words[i].startswith("-") or re.match(r"^\d+[smhd]?$", words[i])):
                if words[i] in ("-u", "-g", "-n", "-s", "-k") and i + 1 < len(words):
                    i += 1
                i += 1
            continue
        break
    return (env + words[i:]) if keep_env else words[i:]


def segments(cmd: str, depth: int = 0, keep_env: bool = False) -> List[str]:
    """The simple commands inside cmd, each as one normalised string.
    keep_env=True keeps leading VAR=value assignments (they can be the whole difference)."""
    if not cmd or depth > 3:
        return []
    cmd = REDIR_NOISE.sub(" ", cmd)
    out: List[str] = []
    if has_substitution(cmd):
        for m in SUBST.finditer(cmd):
            out.extend(segments(m.group(1) or m.group(2) or "", depth + 1, keep_env))
    cur: List[str] = []
    groups: List[List[str]] = []
    for t in _tokens(cmd):
        if t in OPS or set(t) <= set(";&|"):
            if cur:
                groups.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        groups.append(cur)
    for g in groups:
        g = _strip_wrappers([w for w in g if w not in ("(", ")", "{", "}")], keep_env)
        if not g:
            continue
        base = next((w for w in g if not ASSIGN.match(w)), g[0]).rsplit("/", 1)[-1]
        if base in SHELLS and "-c" in g:
            k = g.index("-c")
            if k + 1 < len(g):
                out.extend(segments(g[k + 1], depth + 1, keep_env))
                continue
        if base == "eval" and len(g) > 1:
            out.extend(segments(" ".join(g[1:]), depth + 1, keep_env))
            continue
        out.append(" ".join(g))
    return out


WRITE_CMDS = {"rm", "mv", "cp", "tee", "touch", "truncate", "dd", "ln", "chmod", "chown", "install", "rsync"}
REDIRECT = re.compile(r"(?:^|\s)\d?>>?\s*([^\s;&|]+)")


def write_targets(cmd: str) -> List[str]:
    """Files a command may change: redirect targets, rm/mv/cp/tee/touch args, sed -i files."""
    out: List[str] = []
    for m in REDIRECT.finditer(cmd):
        t = m.group(1)
        if t not in ("/dev/null", "&1", "&2"):
            out.append(t)
    for seg in segments(cmd):
        words = seg.split()
        if not words:
            continue
        base = words[0].rsplit("/", 1)[-1]
        args = [w for w in words[1:] if not w.startswith("-")]
        if base in WRITE_CMDS:
            out.extend(args)
        elif base in ("sed", "perl") and any(w.startswith("-i") or w == "-pi" for w in words[1:]):
            out.extend(a for a in args[1:])
        elif base == "git" and len(words) > 1 and words[1] in ("mv", "rm", "checkout", "restore"):
            out.extend(a for a in args[1:])
    return out


def read_targets(cmd: str) -> List[str]:
    """Path-looking arguments of every segment (for scoped-rule lookups)."""
    out: List[str] = []
    for seg in segments(cmd):
        for w in seg.split()[1:]:
            if not w.startswith("-") and ("/" in w or "." in w) and not w.startswith(("http:", "https:")):
                out.append(w.strip("'\""))
    return out


def has_substitution(cmd: str) -> bool:
    """True if cmd runs a $( ) or `…` substitution. Backticks escaped (\\`) or inside single quotes are text."""
    single = double = False
    i = 0
    while i < len(cmd):
        c = cmd[i]
        if single:
            if c == "'":
                single = False
        elif c == "\\":
            i += 2
            continue
        elif c == "'" and not double:
            single = True
        elif c == '"':
            double = not double
        elif c == "`" or (c == "$" and cmd[i + 1 : i + 2] in ("(", "{")):
            return True
        i += 1
    return False


def is_single_simple(cmd: str, program: str) -> bool:
    """True if cmd is exactly one call of `program` with no shell operators or substitutions."""
    if not cmd or "\n" in cmd or has_substitution(cmd):
        return False
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|<>()")
        lex.whitespace_split = True
        lex.commenters = ""
        toks = list(lex)
    except ValueError:
        return False
    if not toks or any(set(t) <= set(";&|<>()") for t in toks):
        return False
    return toks[0].rsplit("/", 1)[-1] == program


def only_program(cmd: str, program: str, harmless=("head", "tail", "echo", "printf", "true")) -> bool:
    """True if every simple command in cmd is `program` (or a harmless pager like head/tail),
    with no substitutions, no file redirects and no other programs. `lore a && lore b` passes."""
    if not cmd or has_substitution(cmd) or re.search(r"(?<![0-9&])>|<", _strip_quoted(cmd)):
        return False
    segs = segments(re.sub(r"\d?>&\d", " ", cmd))
    if not segs or any(_strip_quoted(cmd).count(x) for x in ("bash -c", "sh -c", "eval ")):
        return False
    progs = [s.split()[0].rsplit("/", 1)[-1] for s in segs if s.split()]
    return progs[0] == program and all(p == program or p in harmless for p in progs)


def _strip_quoted(cmd: str) -> str:
    """cmd with quoted text removed (so '>' inside a note's text is not a redirect)."""
    return re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "''", cmd).replace("2>&1", "")


def first_words(seg: str, n: int = 2) -> Tuple[str, ...]:
    return tuple(seg.split()[:n])
