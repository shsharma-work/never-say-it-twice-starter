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
    r"\b(?:what if|should we|would it|could we|do we|does it|is it|are we|can you explain|why does|just this once|"
    r"for this (?:file|change|one|test|commit) only|only for this|never ?mind|ignore that)\b",
    re.I,
)
QUESTION = re.compile(r"(?i)^\s*(?:does|do|is|are|can|could|would|should|what|why|how|when|where|which|who|will|did|has|have)\b")
COMPILED = {k: re.compile(v, re.I | re.M) for k, v in FAMILIES.items()}
CODE_BLOCK = re.compile(r"```.*?```", re.S)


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
    res["families"], res["phrases"] = fams, phrases
    neg = bool(NEGATIVE.search(text)) or bool(QUESTION.match(text) and text.rstrip().endswith("?"))
    question_only = text.rstrip().endswith("?") and "durable" not in fams
    d = "durable" in fams
    if "correction" in fams or ("failure" in fams and ("reason" in fams or "durable" in fams)):
        res["strength"] = "strong"
    elif d and not neg and ({"reason", "temporal", "owner"} & set(fams)):
        res["strength"] = "strong"
    elif (d or "temporal" in fams) and not question_only and not neg:
        res["strength"] = "weak"
    res["negative"] = neg
    return res


def wants(res: Dict[str, Any], family: str) -> bool:
    return family in (res.get("families") or [])
