"""Licence and sizing quantities read from the RFP text by rules, no AI (flag boq_from_rfp): "IT Technician for ITSM
tool 50 users", "Nodes 4000", "Routers | 120". Fills the Sizing and BOQ step, which otherwise needs the architecture
agent. Every figure keeps its reference and the RFP's own words; presales confirms them before a BOQ is made.
"""
from __future__ import annotations

import re

NUM = r"(?<![\w.,/-])(\d{1,3}(?:,\d{2,3})+|\d{1,7})(?![\w/-]|[.,]\d)\+?"
# A figure about time, money, dates, ratings or the document itself is not a quantity.
NOT_QTY = re.compile(r"^\s*(years?|months?|weeks?|days?|hours?|hrs?|min(ute)?s?|sec(ond)?s?|%|percent|x\s*\d|gb|tb|mb|kb|lakhs?|crores?|"
                     r"cores?|vcpu|of\s+\d|versions?|reports?|templates?|projects?|types?|vendors?|oems?)\b|^\s*%", re.I)
BEFORE_NOT_QTY = re.compile(r"(?<![a-z])(page|annexure|clause|section|sr\.?|s\.?\s*no\.?|rs\.?|inr|₹|table|form|iso|version|v\.?|schedule)\s*[:.-]?\s*$", re.I)
# Eligibility, references and product limits state numbers the customer is not buying.
NOT_DEMAND = re.compile(r"experience|similar|reference|purchase order|work order|completion|turnover|deployments?\b.*\b(india|psu|government)|"
                        r"scalab|scale\b|up\s?to|capable of|capacity to|at any (given )?time|device types?|per (technician|user|device|node|asset)|"
                        r"penalt|deduct|training|trained|out[- ]of[- ]the[- ]box|\bvendors?\b|last \w+ (?:\(\w+\) )?years?|public sector", re.I)

LABELS: dict[str, str] = {
    "technicians": r"technicians?|service\s?desk (?:agents?|engineers?|analysts?|users)|help\s?desk (?:agents?|engineers?|analysts?|users)|"
                   r"itsm (?:agents?|users|licen[cs]es?)|fulfill?ers?",
    "assets": r"(?:it |hardware |software |managed )?assets|configuration items",
    "nodes": r"nodes",
    "devices": r"devices|network elements",
    "endpoints": r"end\s?points?|desktops?(?: (?:and|&|/) laptops?)?|laptops?|workstations?|client machines",
    "log_eps": r"eps|events per second",
    "log_gb_per_day": r"gb\s*(?:/|per|a)\s*day",
    "flows_per_sec": r"fps|flows per second",
    "ncm_devices": r"(?:ncm|nccm|configuration management)[^.\d]{0,30}(?:devices|nodes)",
    "users": r"(?:domain |end |portal |self[- ]service )?users|employees",
    "apm_apps": r"(?:apm|application performance)[^.\d]{0,40}applications?",
}
PARTS = {"servers": r"(?:physical |virtual |windows |linux |unix )?servers?", "virtual machines": r"virtual machines?|vms?",
         "routers": r"routers?", "switches": r"switch(?:es)?", "firewalls": r"firewalls?", "access points": r"(?:wireless )?access points?",
         "network devices": r"network devices?", "databases": r"databases?|database instances?", "storage": r"storage (?:devices?|systems?)"}
_FILL = r"(?:[a-z&()'/?:-]+\s+){0,6}?"  # "Technician <for ITSM tool> 50"

SERVICE_TITLE = re.compile(r"\bitsm\b|\bitam\b|it service management|it asset management|service\s?desk|help\s?desk|ticketing", re.I)
OBSERVE_TITLE = re.compile(r"\bnms\b|\bems\b|\bapm\b|\baiops\b|network (management|monitoring)|enterprise management|infrastructure (management|monitoring)|"
                           r"observability|log management|\bsiem\b|application performance", re.I)


PROSE = re.compile(r"\b(shall|should|must|will|has|have|is|are)\b", re.I)


def _int(t: str) -> int:
    return int(t.replace(",", ""))


def _units(segments: list[dict]) -> list[tuple[str, str]]:
    """(ref, text) to look at one by one: table rows as a whole, running text by line and by sentence."""
    out, seen = [], set()
    for s in segments:
        if s.get("cells"):
            cells = [c for c in s["cells"] if c]
            if len(cells) > 1 and re.fullmatch(r"\d{1,3}[.)]?", cells[0].strip()):
                cells = cells[1:]  # serial number
            texts = [" ".join(cells)]
        else:
            lines = [" ".join(x.split()) for x in (s.get("text") or "").split("\n")]
            # Sentences broken over lines. Table rows run together are not sentences: their numbers belong to other rows.
            prose = re.split(r"(?<=[.;?!])\s+(?=[A-Z])", " ".join(x for x in lines if x))
            texts = [x for x in lines if x] + [x for x in prose if len(x) <= 400 and PROSE.search(x)]
        for t in texts:
            t = " ".join(t.split()).lstrip("\uf0a7\uf0b7•▪·- ")
            if t and (s.get("ref"), t) not in seen:
                seen.add((s.get("ref"), t))
                out.append((s.get("ref", ""), t))
    return out


def _numbers(label: str, text: str) -> list[int]:
    """Quantities stated for a label, after it ("Nodes 4000", short lines only) or in front of it ("4000 nodes")."""
    found = []
    pats = [re.compile(rf"{NUM}\s*(?:nos?\.?|numbers?|units?)?\s*(?:of\s+)?(?:(?!(?:users?|machines?|nodes?|and|for|to)\b)[a-z-]+\s+){{0,2}}?(?:{label})\b", re.I)]
    if len(text) <= 140:
        pats.append(re.compile(rf"\b(?:{label})\b[\s:|?=()-]*{_FILL}[\s:|?=()-]*{NUM}", re.I))
    for pat in pats:
        for m in pat.finditer(text):
            if NOT_QTY.match(text[m.end(1):].lstrip("+ ")) and not label.startswith("gb"):
                continue
            if BEFORE_NOT_QTY.search(text[:m.start(1)]):
                continue
            n = _int(m.group(1))
            if n > 1 and not (1990 <= n <= 2099 and "," not in m.group(1)):
                found.append(n)
    return found


def product_line(title: str) -> str:
    """serviceops / aiops when the tender's title names only one of them, else ""."""
    service, observe = bool(SERVICE_TITLE.search(title)), bool(OBSERVE_TITLE.search(title))
    return "serviceops" if service and not observe else "aiops" if observe and not service else ""


def title_text(segments: list[dict], limit: int = 1500) -> str:
    return " ".join(" ".join(s.get("text") or "" for s in segments[:40]).split())[:limit]


def _sentence_with(segments: list[dict], pat: re.Pattern) -> tuple[str, str] | None:
    for ref, t in _units(segments):
        if pat.search(t):
            return ref, t
    return None


DR = re.compile(r"\bDC\b.{0,40}\bDR\b|\bDR (?:site|setup|cent(?:er|re))\b|disaster recovery (?:\(DR\) )?(?:site|cent(?:er|re)|setup)", re.S)
HA = re.compile(r"high[- ]availab|\bHA (?:mode|setup|cluster|configuration|deployment)", re.I)
HA_NEEDED = re.compile(r"\b(shall|should|must|required?|deployed?|architecture)\b", re.I)


def read_quantities(segments: list[dict]) -> dict:
    """segments: the stored {ref, text, cells} of the RFP documents. Returns {"inputs": sizing inputs in the architecture
    agent's format, "product_line", "notes": what to check}."""
    hits: dict[str, list[tuple[int, str, str]]] = {}
    for ref, text in _units(segments):
        if not re.search(r"\d", text) or NOT_DEMAND.search(text):
            continue
        for name, label in {**LABELS, **PARTS}.items():
            for n in _numbers(label, text):
                hits.setdefault(name, []).append((n, ref, text))
    title = title_text(segments)
    line = product_line(title)
    notes: list[str] = []
    inputs: dict[str, dict] = {}

    def put(name: str, n: float, ref: str, words: str) -> None:
        inputs[name] = {"name": name, "value": n, "ref": ref, "note": words[:200]}

    def take(name: str, source: str) -> bool:
        best = max(hits.get(source) or [], key=lambda h: h[0], default=None)
        if not best:
            return False
        put(name, *best)
        others = {}
        for n, ref, text in hits[source]:
            if n != best[0]:
                others.setdefault(n, (ref, text))
        for n, (ref, text) in list(others.items())[:3]:
            notes.append(f"The RFP also gives {n} for {source} ({ref}: \"{text[:120]}\"). The larger figure, {best[0]}, is used.")
        return True

    for name in ("technicians", "log_eps", "log_gb_per_day", "flows_per_sec", "ncm_devices", "apm_apps"):
        take(name, name)
    if not take("assets", "assets") and line == "serviceops" and take("assets", "nodes"):
        notes.append(f"Assets: the RFP says \"nodes\" ({inputs['assets']['ref']}); on a service desk / asset tender they are taken as "
                     "assets. Check it.")
    if line != "serviceops":
        if not take("devices", "nodes") and not take("devices", "devices"):
            parts = {p: max(hits[p], key=lambda h: h[0]) for p in PARTS if hits.get(p)}
            if "network devices" in parts:  # already counts these
                parts = {p: h for p, h in parts.items() if p not in ("routers", "switches", "firewalls", "access points")}
            if parts:
                put("devices", sum(h[0] for h in parts.values()), ", ".join(dict.fromkeys(h[1] for h in parts.values())),
                    " + ".join(f"{h[0]} {p}" for p, h in parts.items()))
                notes.append(f"Monitoring nodes are the sum of {inputs['devices']['note']}. Check for items counted twice.")
    patch = [h for h in hits.get("endpoints") or [] if re.search(r"\bpatch", h[2], re.I)]
    if patch:
        put("endpoints", *max(patch, key=lambda h: h[0]))
    elif hits.get("endpoints"):
        n, ref, text = max(hits["endpoints"], key=lambda h: h[0])
        notes.append(f"The RFP gives {n} endpoints ({ref}: \"{text[:120]}\"), not clearly for patching. Enter Patch endpoints if needed.")

    people = [h for h in hits.get("users") or [] if h[0] > 50 and h[0] != inputs.get("technicians", {}).get("value")]
    if people and line != "aiops":
        n, ref, text = max(people, key=lambda h: h[0])
        notes.append(f"The RFP gives {n} users ({ref}: \"{text[:120]}\"). They are not technicians, so no licence field is filled from it.")

    dr = _sentence_with(segments, DR)
    if dr:
        put("dr", 1, *dr)
    ha = next(((ref, t) for ref, t in _units(segments) if HA.search(t) and HA_NEEDED.search(t)
               and not re.search(r"\boption|if required|wherever", t, re.I)), None)
    if ha:
        put("ha", 1, *ha)
        notes.append(f"High availability is taken as required ({ha[0]}: \"{ha[1][:140]}\"). Change the architecture if it is optional.")
    if line:
        name = {"serviceops": "ServiceOps only", "aiops": "ObserveOps only"}[line]
        notes.append(f"Product line: {name}, from the tender title. Change it if the scope also needs the other product.")
    return {"inputs": list(inputs.values()), "product_line": line, "notes": notes}
