"""Spot lasting decisions, corrections, reports of failure, and "it's done" in the user's words.

Broad on purpose (high recall): the Claude in the session makes the final call using the
remember skill's examples, which keeps precision high.
"""

import re
from typing import Any, Dict, List

FAMILIES = {
    "durable": r"\b(?:from now on|going forward|moving forward|always|never|don'?t|do not|stop (?:doing|using)|avoid|make sure|"
    r"remember (?:that|to)|keep in mind|note that|heads up|fyi|prefer|instead of|rather than|we use|we're using|we are using|"
    r"(?:we|I|\w+ and I|I and \w+|they) (?:have |had |just )?(?:agreed|decided|chose|settled|went with|switched|moved|standardi[sz]ed)|"
    r"(?:agreed|decided) (?:with|on|that)|(?:team|we) (?:has |have )?(?:agreed|decided)|"
    r"let'?s (?:use|not|keep|stick|go with|always|never|avoid|only)|only use|must(?:n'?t)?|should(?:n'?t)? (?:ever|always)|"
    r"(?:is|are) not allowed|is off[- ]limits|owns?|is on it|is rewriting|convention|policy|standard is|rule is|from here on|"
    r"(?:went|go|going|stick) with|settled on|chose|picked|before (?:every|each|any)|every time|each time|whenever|in this (?:repo|project|codebase))\b",
    "temporal": r"\b(?:until|till|for now|for the time being|temporar(?:y|ily)|once (?:\w+ ){0,5}(?:merged|shipped|released|approved|done|lands?|live)|"
    r"this (?:sprint|week|release|quarter)|after (?:the|we) \w+|before (?:the|we) (?:release|launch|ship|merge)|by (?:mon|tue|wed|thu|fri)\w*)\b",
    "reason": r"\b(?:because|since|so that|otherwise|the reason|due to|as (?:it|they|we) |caused|that'?s why)\b",
    "owner": r"\b(?:[A-Z][a-z]+(?:'s)? (?:call|decision|idea|team)|(?:with|by|from|and) [A-Z][a-z]+|[A-Z][a-z]+ (?:said|asked|wants|agreed|decided|owns|is rewriting|is on it|pointed out|found))\b",
    "correction": r"\b(?:I (?:told|said|asked) you|again[!.]?$|as I said|you keep|not again|that'?s (?:wrong|not right)|I already said|how many times|you did it again|stop doing that)\b",
    "failure": r"\b(?:broke|breaks|broken|failed|fails|crashed|caused (?:an?|the) (?:outage|incident|bug|problem)|went down|blew up)\b",
    "retirement": r"\b(?:(?:is|was|got|has been|have been|are) (?:now )?(?:merged|shipped|released|removed|done|approved|finished|deployed|live|over)|"
    r"no longer (?:needed|true|applies|the case)|not needed any ?more|we can now|you can now|is lifted|freeze is over|feel free to)\b",
    "override": r"\b(?:go ahead and|(?:just )?this (?:one )?time|I know,? (?:but|just)|override|make an exception|"
    r"allow it (?:this|once)|it'?s (?:fine|ok|okay) this time|(?:do it|run it|you may) anyway)\b",
}
NEGATIVE = re.compile(
    r"\b(?:hypothetically|I wonder|wondering|nit:|on line \d+|line \d+|what if|should we|would it|could we|do we|does it|is it|are we|can you explain|why does|just this once|"
    r"for this (?:file|change|one|test|commit) only|only for this|never ?mind|ignore that)\b",
    re.I,
)
QUESTION = re.compile(r"(?i)^\s*(?:does|do|is|are|can|could|would|should|what|why|how|when|where|which|who|will|did|has|have)\b")
COMPILED = {k: re.compile(v, re.I | re.M) for k, v in FAMILIES.items()}
CODE_BLOCK = re.compile(r"```.*?```", re.S)


# Signals that something is meant to last (unambiguous on their own).
LASTING = re.compile(
    r"(?i)\b(?:from now on|going forward|moving forward|for future reference|for the record|remember:|note:|fyi|fwiw|heads up|"
    r"until (?:\w+ ){1,3}(?:signs? off|approves?|says? so|gives? the ok|confirms?)|that'?s intentional|on purpose|"
    r"(?:the )?decision is|decided:?|we (?:agreed|decided|chose|settled|went with|switched|moved|use|always|never|don'?t)|"
    r"convention|policy|the rule is|standard is|owned by|owns|owner|on-?call|deadline|legal|frozen|freeze|"
    r"stays? (?:that way|at|on|in|the same)|it stays|nobody|no one|everyone|anyone|in this (?:repo|project|codebase|workspace|service)|"
    r"our (?:\w+ )?(?:wrapper|convention|standard|rule|policy|team)|naming is|are prefixed|follows?|target(?:s)? msrv|"
    r"outage|took (?:\w+ )?down|incident|double[- ]charged|broke|went down|killed|"
    r"(?:I|we) (?:said|told you|already said)|again:|redo it|"
    r"before (?:every|each|any) |every time|each time|whenever|only (?:from|via|through|in)|"
    r"(?:has|have|need|needs) to (?:stay|be|go|use|follow|target)|must (?:stay|be|go|use|follow|not)|"
    r"not us|route (?:questions|requests)|needs? (?:her|his|their|\w+'s) (?:review|approval|sign-?off)|approves?)\b"
)
# Explicit markers that count even inside a task request ("Fix X; fyi we always Y").
EXPLICIT = re.compile(
    r"(?i)\b(?:from now on|going forward|for future reference|for the record|remember:|note:|fyi|fwiw|heads up|by the way|btw|"
    r"(?:the )?decision is|decided:|we (?:agreed|decided)|convention|policy|the rule is|again:|(?:I|we) (?:said|told you)|"
    r"that'?s intentional|on purpose|until (?:\w+ ){1,3}(?:signs? off|approves?|says? so|confirms?))\b"
)
# Words that sound like rules but are just as common inside a one-off task ("make it never return null").
AMBIGUOUS = re.compile(r"(?i)\b(?:always|never|must|should|has to|have to|needs? to|until|for now|instead of|don'?t|do not|make sure|avoid|only)\b")
IMPERATIVE = re.compile(
    r"(?i)^\s*(?:please\s+|pls\s+|ok(?:ay)?,?\s+|so\s+|hey,?\s+|now\s+|also\s+|and\s+)*(?:fix|write|add|refactor|make|update|create|implement|"
    r"remove|delete|rename|run|use|change|bump|wait|move|convert|keep|set|put|try|check|look|show|explain|help|build|deploy|"
    r"revert|undo|rewrite|clean|format|generate|install|open|test|debug|review|merge|push|commit|split|extract|replace|"
    r"migrate|document|draft|summari[sz]e|list|find|search|read|tell|give|send|retry|disable|enable|skip|ignore|let'?s see)\b"
)


# Chatter that is never a lasting rule: status updates, thanks, apologies, jokes.
CHATTER = re.compile(
    r"(?i)^\s*(?:thanks|thank you|thx|ty|lol|haha|nice|great|cool|good catch|sorry|oops|my bad|brb|heading|i'?m (?:heading|off|back)|"
    r"back from|lgtm|looks good|perfect|awesome|ok(?:ay)? thanks|never ?mind)\b|\b(?:typo|i meant)\b"
)


def detect(prompt: str) -> Dict[str, Any]:
    text = CODE_BLOCK.sub(" ", prompt or "").strip()
    res: Dict[str, Any] = {"families": [], "strength": None, "phrases": []}
    if not text or text.startswith(("/", "<")) or len(text.split()) < 4:
        return res
    fams: List[str] = []
    phrases: List[str] = []
    for k, rx in COMPILED.items():
        if k == "owner":
            m = re.search(FAMILIES[k], text)  # case-sensitive: names
        else:
            m = rx.search(text)
        if m:
            fams.append(k)
            phrases.append(m.group(0).strip())
    lasting = LASTING.search(text)
    if lasting:
        phrases.insert(0, lasting.group(0).strip())
    res["families"], res["phrases"] = fams, phrases
    question = text.rstrip().endswith("?")
    neg = bool(NEGATIVE.search(text)) or (question and not lasting)
    imperative = bool(IMPERATIVE.match(text))
    # Every sentence after the first that is a statement counts too ("Fix X, and btw we mock time with freezegun").
    sentences = [x.strip() for x in re.split(r"(?<=[.!;?])\s+|,\s*(?:and\s+)?(?:btw|by the way|fyi|fwiw|also|oh and(?: fwiw)?)\b,?", text) if x.strip()]
    statement = any(len(x.split()) >= 5 and not IMPERATIVE.match(x) and not x.endswith("?") for x in sentences)
    d = "durable" in fams
    if imperative and not statement:
        lasting = EXPLICIT.search(text)  # inside a task request only explicit markers count
    if "correction" in fams or ("failure" in fams and not neg and ({"reason", "durable"} & set(fams) or lasting)):
        res["strength"] = "strong"
    elif (lasting or (d and not imperative)) and not neg and ({"reason", "temporal", "owner"} & set(fams)):
        res["strength"] = "strong"
    elif lasting and not neg:
        res["strength"] = "weak"
    elif d and not neg and not (imperative and AMBIGUOUS.search(text) and not statement):
        res["strength"] = "weak"
    elif statement and not neg and not imperative and not CHATTER.search(text):
        res["strength"] = "weak"  # a plain statement about the project: Claude decides
    res["negative"] = neg
    res["imperative"] = imperative
    return res


def wants(res: Dict[str, Any], family: str) -> bool:
    return family in (res.get("families") or [])
