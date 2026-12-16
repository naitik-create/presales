"""Pre-bid queries and key considerations without AI (No AI mode).

Pre-bid: a library of the queries an OEM and its partner usually raise. An entry is used when the RFP has the clause it
is about, and quotes that clause with its reference. Considerations: a checklist filled from the synopsis, the scope
and the compliance position. Nothing here judges the bid: that stays with the team.
"""
from __future__ import annotations

import re

from app.modules.rfp import factrules as F

P = re.compile


class Q:
    def __init__(self, category, impact, clause, query, change, reason, clear=""):
        self.category, self.impact, self.query, self.change, self.reason = category, impact, query, change, reason
        self.clause = P(clause, re.I)
        self.clear = P(clear, re.I) if clear else None


# Most important first. Wording has no customer or product names; the clause quoted is the RFP's own.
LIBRARY: list[Q] = [
    Q("Restrictive or vendor-specific specification", "High",
      r"\b(?:zoho|manageengine|solarwinds|servicenow|ivanti|freshservice|summit ai|dynatrace|datadog|splunk|nagios|microfocus|broadcom)\b",
      "The clause names a specific product or vendor. We request that the requirement be stated functionally and that any solution giving "
      "equivalent functionality be accepted.",
      "Replace the product name with the functional requirement, and add \"or equivalent\".",
      "A named product can favour one vendor.", r"integrat|migrat|existing"),
    Q("Restrictive or vendor-specific specification", "High",
      r"(?:non[- ]?compl\w*|not (?:meet|comply)|deviat\w+|fail\w* to (?:meet|comply)).{0,160}(?:reject|disqualif)",
      "Please confirm that minor deviations, or requirements met by an alternative method or integration, will not lead to rejection, and that "
      "bidders may record deviations with justification.",
      "Only non-compliance with the eligibility criteria and core functions to lead to rejection; other deviations to be evaluated on merit.",
      "One missed line could reject the whole bid.", r"deviations? requested"),
    Q("OEM / MAF condition", "High", r"(?:implement|install|deploy)\w*.{0,25}(?:by|through|from) (?:the )?oem\b|engage (?:the )?oem",
      "Please confirm that implementation by the bidder's OEM-certified engineers, with OEM guidance and sign-off, meets this requirement, and "
      "state the onsite presence expected from the OEM.",
      "Implementation by the OEM or by OEM-certified partner resources under OEM supervision to be accepted.",
      "Onsite OEM delivery adds effort and liability.", r"bidder or oem|oem or|verif"),
    Q("OEM / MAF condition", "High", r"bidder (?:is not able|fails?|is unable).{0,160}\boem\b",
      "We request that the OEM's undertaking be limited to product support, updates and patches, and not to the bidder's other contractual obligations.",
      "OEM responsibility to be limited to product support under the support contract.", "Moves the partner's delivery risk to the OEM."),
    Q("SLA / penalty", "High", r"(?:" + F.MONEY + "|" + F.PCT + r").{0,50}(?:per|every|each) (?:hour|day|week)|penalt(?:y|ies).{0,100}" + F.PCT,
      "We request an overall cap on SLA penalties, and that time lost due to the customer's approvals, access, infrastructure or third parties be "
      "excluded from the calculation.",
      "Total penalties to be capped at a stated percentage of the annual support value, with exclusions for delays not caused by the bidder.",
      "Penalties without a clear cap are an open commercial risk.", r"maximum|capped|\bcap\b|ceiling|not exceed"),
    Q("SLA / penalty", "High", r"unlimited liabilit|liabilit\w+ (?:shall|will) (?:be|remain) unlimited|without any limit",
      "We request that the bidder's total liability be limited, with indirect and consequential losses excluded.",
      "Total liability to be limited to the contract value.", "Unlimited liability may need management approval.", r"not be unlimited"),
    Q("Eligibility / PQ relaxation", "High", r"\boem\b.{0,100}(?:turn\s?over|(?:should|must|shall) have.{0,80}(?:supplied|deployed|experience|presence))",
      "We request that the OEM criterion be relaxed so that established Indian OEMs with comparable deployments can take part.",
      "OEM turnover, quantity and experience criteria to be reduced, or bidder and OEM credentials to be considered together.",
      "Decides whether the OEM qualifies.", r"professional|engineer|resource"),
    Q("Eligibility / PQ relaxation", "Medium",
      r"(?:bidder|agency|firm|company).{0,120}(?:experience|executed|implemented|completed).{0,160}(?:projects?|orders?|years?)",
      "Please confirm that projects executed by the OEM or its partners, and ongoing projects with a go-live certificate, will count towards this criterion.",
      "Credentials of the bidder or its OEM, completed or ongoing, to be accepted.", "Decides which partners can bid.", r"blacklist|engineer|resource|marks|page number|validation"),
    Q("Contradiction", "Medium", r"\d\W*(?:\w+\W+){0,3}warranty.{0,120}(?:\bats\b|\bamc\b)|(?:\bats\b|\bamc\b).{0,60}\d.{0,60}warranty",
      "Please confirm the warranty period, the ATS / AMC period that follows it, the date each starts from, and whether support in the warranty "
      "period is to be quoted separately.",
      "State the warranty and ATS / AMC periods and their start dates in one place.", "Unclear periods make bids hard to compare."),
    Q("Payment / commercial terms", "Medium", r"100\s*%.{0,120}(?:sign[- ]?off|completion|go[- ]?live)|(?:sign[- ]?off|completion|go[- ]?live).{0,80}100\s*%",
      "We request milestone-based payment for implementation, and licence payment on delivery.",
      "Payment to be split across delivery, installation, acceptance testing and sign-off.", "Late payment strains the partner's cash flow.",
      r"upload|serviceab|assets"),
    Q("Timeline", "Medium", r"(?:implement|deliver|complet|go[- ]?live|install|commission)\w*.{0,160}within\s+\d+\s*(?:\([a-z -]+\)\s*)?(?:weeks?|months?|days?)",
      "We request a review of this timeline, counted from the date the site, infrastructure and access are ready.",
      "Timeline to start from site readiness and to exclude delays not caused by the bidder.", "Short timelines increase the delay risk.",
      r"penalt|replace|fault|refund|invoice|guarantee"),
    Q("Scope unclear", "Medium", r"(?:upgrad|replac|enhanc)\w*.{0,120}(?:free of cost|without any (?:extra|additional) cost|no (?:extra|additional) cost|at no cost)",
      "Please confirm that upgrades are limited to new versions of the supplied software under support, and that added capacity or new features will be "
      "handled as change requests.",
      "Obligation to be limited to version upgrades of the supplied software during the support period.", "Open-ended obligation without payment."),
    Q("Scope unclear", "Medium", r"(?:bidder|vendor|si)\b.{0,160}(?:server|hardware|storage|database|operating system).{0,120}(?:required|necessary|needed|provide|supply)",
      "Please confirm who will provide the server hardware, storage, operating system, virtualisation and database licences, and whether the bidder needs "
      "to give only the sizing.",
      "List what the customer will provide and what the bidder must supply.", "Responsibility for infrastructure changes the bid."),
    Q("Scope unclear", "Medium", r"customi[sz]\w+.{0,140}(?:without any|no additional|free of|as and when|as per requirement)",
      "Please state the number and type of customisations, reports and templates expected.",
      "Customisation beyond a stated quantity to be handled as change requests.", "Unlimited customisation cannot be estimated."),
    Q("Scope unclear", "Medium", r"integrat\w+.{0,120}(?:third[- ]party|existing|other|various)\b.{0,60}(?:tools?|systems?|solutions?|applications?)",
      "Please share the list of systems to be integrated, with product names, versions and the integration method available for each.",
      "Integration scope to be limited to the systems listed, using standard APIs.", "Unlisted integrations cannot be estimated."),
]
QUANTITY = Q("Quantity or sizing unclear", "High", r"$^",
             "Please confirm the quantities for licensing and sizing: the number and type of devices, servers and assets, the number of named or concurrent "
             "technicians, and whether the DR site needs separate licences.",
             "Publish a quantity table with the metric and count for each module, including DR.", "Licence counts depend on these figures.")


def _clause_no(text: str) -> str:
    m = re.match(r"(?:clause|section|annexure)?\s*(\d{1,2}(?:\.\d{1,2}){1,4})\b", text, re.I)
    return m.group(1) if m else ""


def _short(text: str, pat: re.Pattern, words: int = 50) -> str:
    t = F.clip(text, pat, 400).split()
    return " ".join(t[:words]) + (" …" if len(t) > words else "")


def _instructions(ps: list[tuple[str, str]]) -> tuple[str, str]:
    for ref, t in ps:
        if re.search(r"quer(?:y|ies)|clarification", t, re.I) and re.search(r"[\w.]+@[\w.]+", t):
            return F.clip(t, P(r"quer(?:y|ies)|clarification", re.I), 300), ref
    return "", ""


def _tender_format(segments: list[dict], ps: list[tuple[str, str]]) -> dict:
    """The tender's own query columns, when its format is a real table (Word or Excel)."""
    from app.modules.knowledge.prebid_sheet import _detect
    text, at = _instructions(ps)
    for s in segments:
        cells = [c for c in s.get("cells") or [] if c]
        cols = _detect([c.lower() for c in cells]) if 3 <= len(cells) <= 9 else None
        if cols and all(len(c) < 60 for c in cells):
            by = {i: f for f, i in cols.items()}
            return {"found": True, "ref": s.get("ref", ""), "instructions": text,
                    "columns": [{"heading": c, "field": {"reply": "blank"}.get(by.get(i, "blank"), by.get(i, "blank"))} for i, c in enumerate(cells)]}
    return {"found": False, "ref": at, "instructions": text, "columns": []}


def prebid(segments: list[dict], *, document: str = "", limit: int = 10, quantities: dict | None = None) -> dict:
    """Same shape as the AI pre-bid output (agents.PREBID_SCHEMA), before bidpack.finalise_prebid."""
    ps = F.passages(segments)
    found: list[tuple[Q, str, str]] = []
    used: set[tuple[str, str]] = set()
    for q in LIBRARY:
        hits = [(r, t) for r, t in ps if q.clause.search(t) and not (q.clear and q.clear.search(t)) and not F.FORM.search(t) and not F.BLANK_FORM.search(t)]
        hit = next((h for h in hits if h not in used), None)
        if hit:
            used.add(hit)
            refs = list(dict.fromkeys([hit[0], *(r for r, _t in hits)]))[:4]
            found.append((q, hit[1], ", ".join(refs)))
    given = [i for i in (quantities or {}).get("inputs") or [] if i["name"] not in ("ha", "dr")]
    if quantities is not None:
        found.append((QUANTITY, " // ".join(i["note"] for i in given[:4]) or "No quantities were found in the RFP.",
                      ", ".join(dict.fromkeys(i["ref"] for i in given[:4]))))
    order = {"High": 0, "Medium": 1, "Low": 2}
    found.sort(key=lambda x: order[x[0].impact])  # stable: keeps the library order within an impact
    queries = []
    for rank, (q, clause, ref) in enumerate(found[:limit], start=1):
        queries.append({"rank": rank, "impact": q.impact, "category": q.category, "document": document, "section": "",
                        "page": ref, "clause_no": _clause_no(clause), "ref": ref, "clause_text": _short(clause, q.clause),
                        "query": q.query, "suggested_change": q.change, "reason": f"{q.reason} (standard query, matched by rules)"})
    return {"tender_format": _tender_format(segments, ps), "queries": queries, "method": "rules"}


# fact label starts with: (category, impact, action, owner)
_CHECKS: list[tuple[str, str, str, str, str]] = [
    ("EMD", "Submission / documents", "Medium", "Arrange the EMD, or the exemption documents, before submission.", "Partner / SI"),
    ("Tender fee", "Submission / documents", "Low", "Arrange the tender fee, if any.", "Partner / SI"),
    ("Performance bank", "Commercial and payment", "Medium", "Confirm the partner can give the guarantee in the time allowed.", "Partner / SI"),
    ("Bidder turnover", "Eligibility / PQ", "High", "Check the partner meets the turnover criterion; collect the CA certificate.", "Sales"),
    ("Bidder experience", "Eligibility / PQ", "High", "Check the partner's purchase orders and completion certificates.", "Sales"),
    ("Certifications", "Eligibility / PQ", "Medium", "Collect valid certificates from the partner and OEM.", "Presales"),
    ("OEM criteria", "OEM / MAF", "High", "Check each OEM condition and prepare the MAF in the tender's format.", "Presales"),
    ("Make in India", "Eligibility / PQ", "Medium", "Prepare the local content declaration.", "Commercial / legal"),
    ("Consortium", "Eligibility / PQ", "Low", "Agree the bidding structure with the partner.", "Sales"),
    ("Payment terms", "Commercial and payment", "Medium", "Agree back-to-back payment terms with the partner.", "Commercial / legal"),
    ("SLA", "Penalty / SLA / LD", "High", "Check the penalties against the support Motadata gives; ask for a cap if there is none.", "Commercial / legal"),
    ("Liquidated", "Penalty / SLA / LD", "Medium", "Check the cap on liquidated damages.", "Commercial / legal"),
    ("Delivery", "Timeline", "Medium", "Confirm the implementation plan fits the timeline.", "Presales"),
    ("Warranty", "Commercial and payment", "Medium", "Match the support term offered to the warranty and AMC / ATS period.", "Presales"),
]


def considerations(analysis: dict, scope: dict, counts: dict, weak: list[str], limit: int = 20) -> dict:
    """Same shape as the AI output (agents.CONSIDERATIONS_SCHEMA). analysis and scope are the latest reviewed versions;
    counts: compliance status -> number; weak: "R012 [p.4] text" of requirements that are not met."""
    from app.modules.rfp.bidpack import NOT_STATED
    items: list[dict] = []

    def add(category, text, impact, ref, action, owner):
        items.append({"category": category, "consideration": text, "impact": impact, "ref": ref, "action": action, "owner": owner})

    for f in analysis.get("red_flags") or []:
        add("Other", f.get("issue", ""), f.get("impact", "Medium"), f.get("ref", ""),
            "Decide: raise a pre-bid query, take a deviation or accept the risk.", "Presales")
    bad, check = counts.get("Non-Compliant", 0) + counts.get("Partially Compliant", 0), counts.get("Needs Product Validation", 0)
    if bad:
        add("Motadata product gap", f"{bad} requirement(s) are not met or partly met: {'; '.join(w[:140] for w in weak[:3])}", "High", "",
            "Decide the deviation or workaround for each.", "Product team")
    if check:
        add("Motadata product gap", f"{check} requirement(s) still need an answer or product confirmation.", "High" if check > 20 else "Medium", "",
            "Answer them on the Compliance step before deciding to bid.", "Presales")
    missing = []
    for start, category, impact, action, owner in _CHECKS:
        f = next((x for x in analysis.get("bid_facts") or [] if str(x.get("item", "")).startswith(start)), None)
        if not f or f.get("value") in (F.NOT_FOUND, NOT_STATED, ""):
            missing.append(f["item"] if f else start)
            continue
        add(category, f"{f['item']}: {f['value'][:260]}", impact, f.get("ref", ""), action, owner)
    if missing:
        add("Submission / documents", "Not found in the synopsis: " + ", ".join(missing), "Medium", "", "Check the RFP for these and fill in the synopsis.", "Presales")
    for x in (scope.get("partner_items") or [])[:3]:
        add("Partner dependency", x.get("item", ""), "Medium", x.get("ref", ""), "Confirm the partner will supply it.", "Partner / SI")
    order = {"High": 0, "Medium": 1, "Low": 2}
    items.sort(key=lambda x: order.get(x["impact"], 3))
    high = sum(1 for x in items if x["impact"] == "High")
    return {"bid_view": {"recommendation": "Needs discussion",
                         "reason": f"Made by rules, which do not judge the bid. {high} high-impact point(s) to review; {check} requirement(s) not answered yet."},
            "items": items[:limit], "method": "rules", "citations": []}
