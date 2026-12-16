"""Bid synopsis read by rules, no AI (No AI mode): the 20 bid facts, dates, mandatory conditions, scope and red flags,
each in the RFP's own words with its reference. Output has the same shape as the AI synopsis (agents.ANALYSIS_SCHEMA).

How a fact is found: the text is cut into passages (a clause, a table row, a bullet). Each fact has words that name it,
words that show a value is given, and words that rule a passage out. The best passage wins; nothing is paraphrased.
"""
from __future__ import annotations

import re

from app.modules.rfp import bidpack

MAX_VALUE = 420
NOT_FOUND = "Not found by the rules - check the RFP"  # unlike "Not stated": the RFP may still say it
MONEY = r"(?:rs\.?|inr|₹|rupees)\s*[\d,]+|[\d,.]+\s*(?:/-|lakhs?|lacs?|crores?|cr\b)"
PCT = r"\d+(?:\.\d+)?\s*(?:\([a-z ]+\)\s*)?(?:%|per\s?cent)"
SPAN = r"\d+\s*(?:\([a-z -]+\)\s*)?(?:years?|yrs?|months?|weeks?|days?|hours?|hrs?)\b"
MONTHS = r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
DATE = rf"\b\d{{1,2}}\s?(?:st|nd|rd|th)?[\s./-]+(?:{MONTHS}|\d{{1,2}})[\s.,/-]+\d{{2,4}}\b|\b(?:{MONTHS})\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}\b"

PAGE_NO = re.compile(r"^\s*(?:page\s+)?\d+\s*(?:of|\|)\s*(?:\d+|p\s*a\s*g\s*e)\s*$|^\s*\d{1,3}\s*$", re.I)
NEW_PASSAGE = re.compile(r"^\s*(?:[•▪●➢*–-]\s+|\(?(?:\d{1,2}(?:\.\d{1,2}){0,4}|[a-z]|[ivx]{1,4})[.)]\s+|\d{1,2}(?:\.\d{1,2}){1,4}\s+|\d{1,2}\s+(?=[A-Z][a-z]+\s)|"
                         r"(?:clause|section|annexure|chapter|article)\s+[-\w.]+)", re.I)
_ABBR = r"(?<!\bRs\.)(?<!\bNo\.)(?<!\bM/s\.)(?<!\bviz\.)(?<!\bSr\.)(?<!\bRef\.)"  # a full stop that does not end a sentence
SENTENCE = re.compile(r"(?<=[.;?!])" + _ABBR + r"\s+(?=[A-Z(])", re.I)
TOC = re.compile(r"\.{4,}|(?:\s\.){4,}|…{2,}|-{5,}|_{5,}\s*\d+\s*$")

# key: (words that name the fact, words that show its value, words that rule the passage out)
FACTS: dict[str, tuple[str, str, str]] = {
    "tender_number": (r"\b(?:tender|bid|rfp|nit|e-?tender|enquiry)\s*(?:reference|ref\.?|notice|enquiry)?\s*(?:no\b|number|id\b)|\brfp\s+\d|\bgem reference",
                      r"[A-Z0-9]+[/-][\w./-]*\d{2,}", r"annexure|format of|subject:|we,|\bour\b|undersigned|quot(?:e|ing) the"),
    "bid_type": (r"gem portal|government e-?market|e-?procurement|e-?tender(?:ing)?|nprocure|cppp|eprocure|online bid|two[- ](?:bid|cover|part|stage|packet)|single stage",
                 r"portal|www\.|https?:|two[- ]|online|electronic", r"annexure|undersigned|helpdesk"),
    "estimated_value": (r"estimated (?:cost|value|contract value|bid value|project cost|tender value)|approximate (?:cost|value)|project value",
                        MONEY, r"experience|similar|% of (?:the )?estimated|\bmarks\b|last \w+ years|each project"),
    "emd": (r"\be\.?m\.?d\b|earnest\s+money|bid security|bid-security", MONEY + "|" + PCT + r"|exempt|declaration",
            r"refund|forfeit|return(?:ed)?|annexure|format|undersigned|released"),
    "tender_fee": (r"(?:tender|bid|document|rfp|processing|application)\s*(?:document\s*)?(?:processing\s*)?(?:fees?|cost|charges)|cost of (?:the )?(?:tender|bid|rfp)",
                   MONEY + r"|\bnil\b|no tender fee|free of cost", r"cost of bid preparation|borne by|annexure|undersigned|exempt"),
    "pbg": (r"performance (?:bank )?(?:guarantee|security)|\bpbg\b|contract performance|security deposit",
            PCT + "|" + MONEY, r"format|undersigned|whereas|hereby|invoke|forfeit|we,"),
    "contract_period": (r"(?:contract|project|agreement) (?:period|duration|term|tenure)|period of (?:the )?(?:contract|agreement)|valid(?:ity)? (?:of|for) (?:the )?contract|"
                        r"for (?:a|the) period of|solutions? for \d+", SPAN, r"blacklist|debar|experience|last \w+ years|financial year|(?:bid|offer|proposal) (?:validity|should hold)|validity period|valid for .{0,20}days|penalt"),
    "warranty_amc": (r"\bwarranty|\bamc\b|\bats\b|annual (?:maintenance|technical support)", SPAN, r"turnover|experience|format|undersigned|revenue"),
    "delivery_timeline": (r"deliver(?:y|ed)|implement(?:ation|ed)|go[- ]?live|commission(?:ing|ed)|completion (?:period|of (?:work|the project|implementation))|installation",
                          r"within\s+\w*\s*" + SPAN + "|" + SPAN.replace("years?|yrs?|", "").replace("|hours?|hrs?", ""),
                          r"experience|penalt|liquidated|rejected|replace|fault|refund|warranty|payment|invoice|certificate"),
    "bidder_turnover": (r"turn\s?over", MONEY, r"undersigned|certif(?:y|ied) that|format"),
    "bidder_experience": (r"experience|similar (?:work|project|nature|order)|successfully (?:completed|executed|implemented)|should have (?:executed|implemented|completed|supplied)",
                          r"\b(?:one|two|three|four|five|\d+)\b.{0,60}(?:projects?|orders?|works?|years?|clients?)",
                          r"resume|curriculum|\bcv\b|manpower|engineer|personnel|key person|undersigned|marks"),
    "certifications": (r"\biso\b|cmmi?\b|cert-?in|stqc|soc\s?2|certifi(?:cation|ed)", r"iso[\s/-]*(?:iec)?[\s-]*\d{4,5}|cmmi?[\s-]*(?:level)?[\s-]*\d|soc\s?2|cert-?in|stqc",
                       r"undersigned|digital signature|marks"),
    "oem_criteria": (r"\boem(?:'s|s)?\b|original equipment manufacturer|\bmaf\b|manufacturer'?s? authori[sz]ation",
                     r"authori[sz]|\bmaf\b|should (?:be|have)|must|shall|presence|support cent", r"undersigned|we,|format|hereby"),
    "make_in_india": (r"make in india|local content|class[- ]?(?:i|1|ii|2)\b.{0,25}(?:local )?supplier|ppp[- ]mii|land border",
                      r"local content|class|order|\d+\s*%|eligible|preference", r"undersigned|we,|hereby"),
    "consortium_subcontracting": (r"consorti(?:um|a)|joint venture|sub[- ]?contract", r"not (?:be )?(?:allowed|permitted|acceptable)|allowed|permitted|shall not|maximum|prior",
                                  r"undersigned|format|hereby|experience"),
    "evaluation_method": (r"\bqcbs\b|\bl-?1\b|lowest (?:quote|price|bid|cost|evaluated|commercial)|least cost|quality and cost|technical score|evaluation (?:of bids|criteria|method)",
                          r"\bl-?1\b|qcbs|weight|lowest|\d+\s*[:%]|qualif", r"undersigned|annexure|penalt|resource|engineer|\bl-?[23]\b|escalat"),
    "payment_terms": (r"payment (?:terms?|schedule|milestone|shall|will)|terms of payment|payments? (?:to|for)", PCT + r"|quarterly|annual|monthly|milestone|within \d+ days",
                      r"\bemd\b|bid security|penalt|performance (?:bank )?guarantee|turnover|undersigned"),
    "sla_penalties": (r"penalt(?:y|ies)|service level|\bsla\b|beyond resolution time", PCT + "|" + MONEY + r"|per (?:hour|day|week)|every hour", r"undersigned|format|indemn|blacklist|terminat|equal to or more than"),
    "liquidated_damages": (r"liquidated damages?|\bld\b|delay in (?:delivery|implementation|execution|completion)", PCT + "|" + MONEY + r"|per (?:day|week)",
                           r"undersigned|format"),
}
LOOSE = {"bid_type", "make_in_india"}
BEST_OF = {"bidder_experience": 2, "oem_criteria": 3, "certifications": 2, "sla_penalties": 2, "payment_terms": 2, "bid_type": 1}
# The clause that sets the fact, against one that mentions it in passing.
STRONG = {
    "emd": r"(?:\be\.?m\.?d\b|earnest\s+money|bid security).{0,120}(?:" + MONEY + ")", "pbg": r"(?:guarantee|security|pbg).{0,160}" + PCT + "|" + PCT + r".{0,80}(?:contract|order|po) value",
    "contract_period": r"(?:contract|project|agreement).{0,60}" + SPAN + "|for (?:a|the) period of " + SPAN,
    "bidder_turnover": r"(?:average|minimum|annual).{0,60}turn\s?over", "oem_criteria": r"\bmaf\b|authori[sz]ation|authori[sz]ed partner",
    "delivery_timeline": r"within\s+" + SPAN + r"|\bT\s?\+\s?\d|go[- ]?live", "liquidated_damages": r"liquidated damages?.{0,200}" + PCT,
    "evaluation_method": r"\bqcbs\b|\bl-?1\b", "payment_terms": r"terms of payment|payment (?:terms?|schedule)", "warranty_amc": r"warranty.{0,60}" + SPAN + "|" + SPAN + r".{0,40}warranty",
    "sla_penalties": r"penalt(?:y|ies).{0,120}(?:" + PCT + "|" + MONEY + ")|(?:" + PCT + "|" + MONEY + r").{0,80}(?:penalt|per (?:hour|day|week)|every hour)",
    "certifications": r"(?:bidder|oem).{0,120}(?:\biso\b|\bcmmi?\b)|cmmi?\s+level", "consortium_subcontracting": r"consorti\w+.{0,80}(?:not|allowed|permitted)|sub-?contract\w*.{0,80}(?:not|permitted)",
    "tender_number": r"(?:reference|ref\.?|notice|tender|rfp|nit)\s*(?:no\.?|number)\s*[:.-]", "estimated_value": r"estimated.{0,60}(?:" + MONEY + ")",
    "bidder_experience": r"(?:bidder|agency|firm|company).{0,120}experience|similar (?:work|project|nature)", "tender_fee": r"(?:tender|bid|document|processing|application)\s*(?:document\s*|processing\s*)?(?:fees?|cost).{0,60}(?:" + MONEY + r"|\bnil\b)",
    "make_in_india": r"class[- ]?(?:i|1)\b.{0,25}local supplier|\d+\s*%.{0,40}local content|local content.{0,60}\d+\s*%", "bid_type": r"gem portal|e-?procurement|nprocure|cppp",
}
_RE = {k: tuple(re.compile(p, re.I) for p in v) for k, v in FACTS.items()}
_STRONG = {k: re.compile(p, re.I) for k, p in STRONG.items()}


BLANK_FORM = re.compile(r"_{4,}|\bpro-?\s?forma\b|name of the bidder|letterhead|table of contents", re.I)


def _line(t: str) -> str:
    return " ".join(t.split())


def _repeated(segments: list[dict]) -> set[str]:
    """Page headers and footers: short lines on many pages."""
    count: dict[str, int] = {}
    for s in segments:
        for x in {re.sub(r"\d+", "#", _line(x)) for x in (s.get("text") or "").split("\n")[:8] + (s.get("text") or "").split("\n")[-5:]}:
            count[x] = count.get(x, 0) + 1
    need = max(4, len(segments) // 4)
    return {x for x, n in count.items() if n >= need}


def passages(segments: list[dict]) -> list[tuple[str, str]]:
    """[(ref, text)]: clauses, bullets and table rows with wrapped lines joined."""
    skip = _repeated(segments)
    out: list[tuple[str, str]] = []
    for s in segments:
        if s.get("cells"):
            out.append((s.get("ref", ""), " | ".join(c for c in s["cells"] if c)))
            continue
        lines = [_line(x) for x in (s.get("text") or "").split("\n")]
        if sum(1 for x in lines if TOC.search(x) and re.search(r"\d\s*$", x)) >= 5:
            continue  # a table of contents page
        buf: list[str] = []

        def flush() -> None:
            text = _line(" ".join(buf))
            buf.clear()
            if not text:
                return
            part = ""
            for sent in SENTENCE.split(text):  # keep short neighbours together so a label stays with its value
                if part and len(part) + len(sent) > 380:
                    out.append((s.get("ref", ""), part))
                    part = ""
                part = f"{part} {sent}".strip()
            if part:
                out.append((s.get("ref", ""), part))

        for x in lines:
            if not x:
                continue
            if PAGE_NO.match(x) or TOC.search(x) or (len(segments) > 6 and s is not segments[0] and re.sub(r"\d+", "#", x) in skip):
                continue
            if NEW_PASSAGE.match(x):
                flush()
            buf.append(x)
        flush()
    return [(r, t) for r, t in out if len(t) > 3]


def clip(text: str, around: re.Pattern | None = None, limit: int = MAX_VALUE) -> str:
    """The passage, or the part that matters: from the start of the sentence (or the label) to the end of the sentence
    after the match. Always the RFP's own words."""
    text = text.lstrip("•▪●\uf0a7\uf0b7\uf0d8➢*–- ")
    m = around.search(text) if around else None
    start, end = 0, len(text)
    if m and len(text) > 160:
        stops = [x.end() for x in re.finditer(r"[.;?!]" + _ABBR + r"\s+(?=[A-Z(\d])", text)]
        before = max([x for x in stops if x <= m.start()], default=0)
        start = before if m.start() - before <= 120 else m.start()
        end = next((x for x in stops if x >= max(m.end(), start + 60)), len(text))
    if end - start > limit:
        cut = text.rfind(" ", start, start + limit)
        end = cut if cut > start else start + limit
    return ("… " if start else "") + text[start:end].strip() + (" …" if end < len(text) else "")


def _score(key: str, text: str, pos: float) -> float:
    name, value, out = _RE[key]
    m = name.search(text)
    if not m:
        return 0
    if BLANK_FORM.search(text):
        return 0
    s = 1.0 + (2.0 if value.search(text) else -1.0)
    if _STRONG[key].search(text):
        s += 2
    if m.start() < 60:  # the passage is about this fact
        s += 0.75
    if out.search(text):
        s -= 2.5
    return s - 0.5 * pos  # earlier clauses set the terms, later ones are formats and annexures


_ORG = r"(?:LIMITED|Limited|Ltd\.?|LTD\.?|Corporation|CORPORATION|Authority|AUTHORITY|Department|DEPARTMENT|Ministry|Board|BOARD|Council|COUNCIL|University|" \
       r"UNIVERSITY|Institute|INSTITUTE|Commission|Nigam|NIGAM|Directorate|DIRECTORATE|Bank|BANK|Mission|MISSION|Trust|TRUST|Police|POLICE)"
BUYER = re.compile(rf"\b((?:[A-Z][\w&'-]*\s+(?:(?:of|and|for|the)\s+)?){{0,7}}{_ORG}(?:\s+(?:of|OF|for)\s+(?:[A-Z][\w-]+\s?){{1,3}})?(?:\s+(?:Limited|Ltd\.?))?)")
NOT_BUYER = re.compile(r"\b(?:bidders?|oem|msme|nsic|msef|small industries|reserve bank|idbi|scheduled|nationali[sz]ed|any|issuing|commercial bank|branch|"
                       r"private limited|pvt|request for|tender for|rfp for|supply|selection)\b", re.I)


def _buyer(segments: list[dict]) -> dict | None:
    """The organisation named most on the first pages; the title page counts more."""
    count: dict[str, list] = {}
    for i, s in enumerate(segments[:15]):
        for line in (s.get("text") or "").split("\n"):
            for m in BUYER.finditer(_line(line)):
                name = re.sub(r"^(?:The|Of|And|For|By|To|M/s)\s+", "", m.group(1).strip(" .,-"))
                if len(name.split()) >= 2 and not NOT_BUYER.search(name):
                    c = count.setdefault(name.lower(), [0, name, s.get("ref", "")])
                    c[0] += 4 if i == 0 else 1
    if not count:
        return None
    _n, name, ref = max(count.values(), key=lambda c: (c[0], len(c[1])))
    return {"value": name.title().replace(" Of ", " of ").replace(" And ", " and ") if name.isupper() else name, "ref": ref}


DATE_ITEMS = [
    ("Pre-bid meeting", r"pre[- ]?bid (?:meeting|conference)"),
    ("Last date for pre-bid queries", r"(?:queries|clarifications?).{0,80}(?:last date|before|latest|by|up ?to|till)|(?:last date|deadline).{0,60}(?:quer|clarif)"),
    ("Bid submission", r"(?:last date|due date|closing date|deadline|end date).{0,80}(?:submi|bid|tender|receipt)|bid submission|submission of (?:bids?|tender|proposal)"),
    ("Technical bid opening", r"opening of (?:the )?(?:technical |eligibility )?(?:bids?|tender)|(?:technical )?bid opening"),
    ("Commercial bid opening", r"opening of (?:the )?(?:commercial|financial|price)|(?:commercial|financial|price) bid opening"),
    ("Tender published", r"date of (?:issue|publication|commencement|release)|(?:rfp|tender|bid) (?:issue|published|start)"),
]
_DATE = re.compile(DATE, re.I)
_OTHER_DATE = re.compile(r"date of (?:issue|publi|release)|bid opening|opening of|last date|due date|pre[- ]?bid meeting with", re.I)
TIME = re.compile(r"^.{0,30}?(\d{1,2}[:.]\d{2}\s*(?:hrs|hours|am|pm|a\.m\.|p\.m\.)?)", re.I)


def find_dates(ps: list[tuple[str, str]]) -> list[dict]:
    out = []
    for item, words in DATE_ITEMS:
        pat, best = re.compile(words, re.I), None
        for i, (ref, t) in enumerate(ps):
            for m in pat.finditer(t):
                d = _DATE.search(t, m.start())
                between = t[m.end():d.start()] if d else ""
                if d and len(between) < 160 and not _OTHER_DATE.search(between):
                    gap = max(0, d.start() - m.end()) + i / 10
                    if best is None or gap < best[0]:
                        tm = TIME.match(t[d.end():])
                        best = (gap, _line(d.group(0)) + (f", {_line(tm.group(1))}" if tm else ""), ref)
        if best:
            out.append({"item": item, "date": best[1], "ref": best[2]})
    return out


# issue, impact, pattern the clause must have, pattern that clears it
RED_FLAGS: list[tuple[str, str, str, str]] = [
    ("Rejected for missing any mandatory requirement", "High", r"(?:not meet|non[- ]?compl|deviat|fail\w* to (?:meet|comply)|do not clearly).{0,160}(?:reject|disqualif)", r""),
    ("Termination or penalty beyond a cap", "High", r"penalt.{0,80}(?:equal to or more than|exceeds|is more than|crosses)\s+(?:more than\s+)?" + PCT, r""),
    ("Penalty per hour or day", "High", r"(?:" + MONEY + "|" + PCT + r").{0,50}(?:per|every|each) (?:hour|day)", r"maximum|capped|cap of|ceiling"),
    ("Unlimited liability or wide indemnity", "High", r"unlimited liabilit|liabilit\w+ (?:shall|will) (?:be|remain) unlimited|without any limit", r"not be unlimited"),
    ("Implementation must be done by the OEM", "High", r"(?:implement|install|deploy)\w*.{0,25}(?:by|through|from) (?:the )?oem\b|engage (?:the )?oem", r"bidder or oem|oem or|verif"),
    ("OEM must step in if the bidder fails", "High", r"bidder (?:is not able|fails?|is unable).{0,160}\boem\b", r""),
    ("A vendor or product is named in the specification", "High",
     r"\b(?:zoho|manageengine|solarwinds|servicenow|bmc|ivanti|freshservice|symphony|summit ai|dynatrace|datadog|splunk|nagios|microfocus|hp openview|broadcom)\b", r"integrat|migrat|existing"),
    ("Upgrades or replacement at no extra cost", "Medium", r"(?:upgrad|replac|enhanc)\w*.{0,120}(?:free of cost|without any (?:extra|additional) cost|no (?:extra|additional) cost|at no cost)", r""),
    ("Payment only after sign-off", "Medium", r"100\s*%.{0,120}(?:sign[- ]?off|completion|go[- ]?live)|(?:sign[- ]?off|completion|go[- ]?live).{0,80}100\s*%", r"upload|compliance"),
    ("OEM turnover or experience condition", "Medium", r"\boem\b.{0,120}(?:turn\s?over|experience|presence in india)", r""),
    ("Customisation without a limit", "Medium", r"customi[sz]\w+.{0,120}(?:without any|no additional|free of|as and when|as per requirement)", r""),
    ("Resident engineer or onsite support needed", "Medium", r"(?:resident|onsite|on-site) (?:engineer|support|resource|manpower)", r"not required"),
    ("Source code escrow", "Medium", r"\bescrow\b", r""),
]
_FLAGS = [(a, b, re.compile(c, re.I), re.compile(d, re.I) if d else None) for a, b, c, d in RED_FLAGS]
SUBMISSION = re.compile(r"(?:bid|bidder|bids|proposal|tender)s? (?:shall|should|must|has to|have to|to) (?:be )?(?:submit|upload|furnish|enclos|attach)\w*", re.I)
MANDATORY = re.compile(r"\bmandatory\b|(?:shall|will|liable to) be (?:summarily |outright(?:ly)? )?(?:rejected|disqualified)|\bmust (?:be|have|submit|comply)\b", re.I)
FORM = re.compile(r"undersigned|we,|i/we|hereby|whereas|\bour (?:bid|company|firm)\b|signature|on the letterhead", re.I)
SCOPE_HEAD = re.compile(r"scope of (?:the )?work|scope of (?:the )?(?:services|project|supply)|broad scope|project scope", re.I)
SCOPE_VERB = re.compile(r"\b(?:supply|install\w*|implement\w*|deploy\w*|configur\w*|integrat\w*|maintain|maintenance|support|migrat\w*|training|design|commission\w*|provide|operat\w*)\b", re.I)


def _tagged(ref: str, t: str, limit: int = 260) -> str:
    return f"{clip(t, limit=limit)} [{ref}]"


def _unique(rows: list, key=lambda r: r) -> list:
    seen, out = set(), []
    for r in rows:
        k = re.sub(r"\W+", "", str(key(r)).lower())[:90]
        if k and k not in seen:
            seen.add(k)
            out.append(r)
    return out


def red_flags(ps: list[tuple[str, str]], limit: int = 14) -> list[dict]:
    out = []
    for issue, impact, pat, clear in _FLAGS:
        hits = [(ref, t) for ref, t in ps if pat.search(t) and not (clear and clear.search(t)) and not FORM.search(t)]
        if hits:
            ref, t = hits[0]
            more = list(dict.fromkeys(r for r, _ in hits[1:] if r != ref))[:4]
            out.append({"issue": f"{issue}: \"{clip(t, pat, 240)}\"", "impact": impact, "ref": ", ".join([ref, *more])})
    return out[:limit]


def read_synopsis(segments: list[dict]) -> dict:
    """segments: stored {ref, text, section, cells} of the RFP and its corrigenda. Same keys as the AI synopsis."""
    ps = passages(segments)
    n = max(1, len(ps))
    facts = []
    buyer = _buyer(segments)
    if buyer:
        facts.append({"key": "issuing_authority", **buyer})
    for key in FACTS:
        scored = sorted(((_score(key, t, i / n), -i, ref, t) for i, (ref, t) in enumerate(ps)), reverse=True)
        # A passage that only mentions the fact is worse than "Not stated": it must set the term.
        need = 2.4 if key in LOOSE else 3.6
        good = _unique([x for x in scored if x[0] >= need][:8], key=lambda x: x[3])[: BEST_OF.get(key, 1)]
        good = [g for g in good if g[0] >= good[0][0] - 1]
        if good:
            limit = MAX_VALUE if len(good) == 1 else 300
            at = _STRONG[key]
            facts.append({"key": key, "value": " // ".join(clip(t, at, limit) for _s, _i, _r, t in good),
                          "ref": ", ".join(dict.fromkeys(r for _s, _i, r, _t in good))})
    stated = {f["key"] for f in facts}
    labels = dict(bidpack.BID_FACTS)
    scope: list[str] = []
    for i, (ref, t) in enumerate(ps):
        if SCOPE_HEAD.search(t[:80]):
            scope += [_tagged(r, x) for r, x in ps[i:i + 14] if SCOPE_VERB.search(x) and 40 < len(x)]
        if len(scope) >= 30:
            break
    by = {f["key"]: f for f in facts}
    dates = find_dates(ps)
    bits = []
    if "issuing_authority" in by:
        bits.append(f"Issued by {by['issuing_authority']['value']}.")
    first = next((t for _r, t in ps[:25] if re.search(r"request for proposal|\brfp\b|\btender\b|\bsupply\b", t, re.I) and len(t) > 60), "")
    if first:
        bits.append(f"Title: {clip(first, limit=300)}")
    bits += [f"{d['item']}: {d['date']} [{d['ref']}]." for d in dates]
    bits.append("Read from the RFP by rules, without AI. Check each value against the page given.")
    rows = [{**f, "value": NOT_FOUND} if f["value"] == bidpack.NOT_STATED else f for f in bidpack.facts_list(facts)]
    return {"bid_facts": rows, "red_flags": red_flags(ps), "summary": " ".join(bits), "objectives": [],
            "scope": _unique(scope)[:15],
            "submission_requirements": _unique([_tagged(r, t) for r, t in ps if SUBMISSION.search(t) and not FORM.search(t)])[:12],
            "dates": dates, "milestones": [],
            "mandatory_conditions": _unique([_tagged(r, t) for r, t in ps if MANDATORY.search(t) and not FORM.search(t)])[:15],
            "missing_information": [f"{labels[k]}: not found by the rules. Check the RFP." for k in labels if k not in stated],
            "method": "rules"}
