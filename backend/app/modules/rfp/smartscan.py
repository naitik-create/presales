"""Low-cost RFP reading: find requirements, pick out Motadata's scope and reuse past compliance answers, without AI.

1. Requirements by rules: spreadsheet and table rows (the specification column when the table has a header row, else
   the longest cell), and "shall / must / should" sentences in running text.
2. Scope by keywords: each requirement is "mine" (an ObserveOps / ServiceOps / platform module), "not_mine" (hardware,
   cabling, civil, other vendors' products, or a commercial / eligibility / legal clause covered in the Synopsis) or
   "unsure". The database side also uses the local search model for the unsure ones (no AI call).
3. Compliance by matching: a requirement that closely matches a past submitted answer takes that answer.

Pure functions (no database, no AI) so they are easy to test. The database side is in service.py.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from app.modules.knowledge.compliance_sheet import NUMBER_COL, REQ_HEADERS, STATUS_HEADERS

MIN_LEN, MAX_LEN = 20, 1500

# ---------- 1. requirements ----------
REQ_VERBS = re.compile(
    r"\b(shall|must|should|is required|are required|required to|will be required|has to|have to|needs? to|"
    r"is to be|are to be|bidder (?:will|to)|vendor (?:will|to)|ability to|able to|capable of)\b", re.I)
SENTENCE_END = re.compile(r"(?<=[.;:])\s+(?=[A-Z(•\-\d])")
BULLET = re.compile(r"^\s*(?:[•\-–*▪●]|\(?[a-z0-9ivx]{1,4}[.)])\s+", re.I)
TABLE_REF = re.compile(r"(!R\d+$|^R\d+$|table row)")
# A new specification row inside running text: PDFs often flow a "The tool should ..." table without full stops.
ROW_START = re.compile(r"(?:The|This|Proposed|Offered)\s+(?:proposed\s+|offered\s+)?"
                       r"(?:tool|solution|system|software|platform|application|product)s?\s+(?:should|shall|must)\b"
                       r"|Ability to\b")
ROW_SPLIT = re.compile(rf"\s+(?={ROW_START.pattern})")
PAGE_LINE = re.compile(r"^\s*page\s+\d+(?:\s+of\s+\d+)?\s*$", re.I)


def _cells(seg: dict) -> list[str]:
    return [c.strip() for c in seg["text"].split(" | ")]


def _is_table(seg: dict) -> bool:
    return bool(TABLE_REF.search(seg.get("ref", ""))) or " | " in seg["text"]


OTHER_HEADERS = STATUS_HEADERS + ("remark", "response", "bidder", "make", "model", "quantity", "qty", "unit", "page")


def _header_col(cells: list[str]) -> int | None:
    """The requirement column when this row is a table's header row: short cells, a requirement-like heading and at least
    one other typical heading (Sl. No., Compliance, Remarks...)."""
    lower = [c.lower() for c in cells]
    if any(len(c) > 60 for c in cells) or any(REQ_VERBS.search(c) for c in cells):
        return None
    if not any(NUMBER_COL.search(h) or any(n in h for n in OTHER_HEADERS) for h in lower):
        return None
    for n in REQ_HEADERS:
        for i, h in enumerate(lower):
            if n in h and not NUMBER_COL.search(h):
                return i
    return None


def _clean(t: str) -> str:
    return " ".join(BULLET.sub("", t).split())


def _ok(t: str) -> bool:
    return MIN_LEN <= len(t) <= MAX_LEN and sum(ch.isalpha() for ch in t) >= 12


def _pieces(t: str) -> list[str]:
    """Split a requirement longer than MAX_LEN at commas / semicolons (else at spaces) instead of dropping it."""
    t = _clean(t)
    if len(t) <= MAX_LEN:
        return [t]
    out: list[str] = []
    cur = ""
    for part in re.split(r"(?<=[,;])\s+", t):
        while len(part) > MAX_LEN:  # one piece with no comma: cut at the last space
            cut = part.rfind(" ", 0, MAX_LEN)
            cut = cut if cut > 0 else MAX_LEN
            if cur:
                out.append(cur)
                cur = ""
            out.append(part[:cut])
            part = part[cut:].strip()
        if cur and len(cur) + 1 + len(part) > MAX_LEN:
            out.append(cur)
            cur = part
        else:
            cur = f"{cur} {part}".strip()
    if cur:
        out.append(cur)
    return out


def _norm_line(line: str) -> str:
    return re.sub(r"\d+", "#", " ".join(line.split()).lower())


def _repeated_lines(segments: list[dict]) -> set[str]:
    """Page headers / footers: lines (digits ignored) on at least 3 pages and 30% of the running-text pages."""
    pages = [seg for seg in segments if not _is_table(seg)]
    if len(pages) < 3:
        return set()
    count: dict[str, int] = {}
    for seg in pages:
        for line in {_norm_line(x) for x in seg["text"].split("\n")}:
            if len(line) >= 8:
                count[line] = count.get(line, 0) + 1
    return {line for line, n in count.items() if n >= 3 and n >= 0.3 * len(pages)}


def _prose(text: str, repeated: set[str]) -> str:
    """Running text without page headers / footers and without the short sub-headings of a capability table
    ("Incident management") that sit between rows, so they don't end up glued to a requirement."""
    lines = text.split("\n")
    keep: list[str] = []
    for i, line in enumerate(lines):
        bare = line.strip()
        if not bare or PAGE_LINE.match(bare) or _norm_line(bare) in repeated:
            continue
        nxt = next((x.strip() for x in lines[i + 1:] if x.strip()), "")
        prev = lines[i - 1] if i else ""
        heading = (len(bare) <= 60 and bare[0].isupper() and not REQ_VERBS.search(bare) and bare[-1] not in ".,;:"
                   and (not nxt or ROW_START.match(nxt) is not None) and (not keep or prev.endswith("  ")))
        if not heading:
            keep.append(line)
    return "\n".join(keep)


def find_requirements(segments: list[dict], file: str, rows: bool = False) -> list[dict]:
    """segments: a document's extracted parts [{ref, section, text}]. Returns [{text, ref, section, file, category}].

    rows (flag requirement_rows): also split flowed "The tool should ..." tables into one requirement per row, drop page
    headers / footers and table sub-headings, split over-long text instead of dropping it, and file bid-process
    instructions under Submission."""
    out: list[dict] = []
    seen: set[str] = set()
    col: dict[str, int | None] = {}  # table / sheet -> requirement column once its header row is seen

    repeated = _repeated_lines(segments) if rows else set()

    def add(text: str, seg: dict) -> None:
        for text in _pieces(text) if rows else [_clean(text)]:
            key = text.lower()
            if _ok(text) and key not in seen:
                seen.add(key)
                out.append({"text": text, "ref": seg.get("ref", ""), "section": seg.get("section", ""), "file": file,
                            "category": category(text, seg.get("section", ""), bid_process=rows)})

    for seg in segments:
        if _is_table(seg):
            cells = _cells(seg)
            table = seg.get("section", "") or "-"
            h = _header_col(cells)
            if h is not None:
                col[table] = h
                continue
            i = col.get(table)
            if i is not None and i < len(cells) and len(cells[i]) >= MIN_LEN:
                add(cells[i], seg)
            else:  # no header seen: the longest cell, when it reads like text
                best = max(cells, key=len) if cells else ""
                if len(best) >= MIN_LEN and (REQ_VERBS.search(best) or (len(best) >= 30 and len(cells) >= 2)):
                    add(best, seg)
            continue
        for sentence in SENTENCE_END.split(_prose(seg["text"], repeated) if rows else seg["text"]):
            for row in ROW_SPLIT.split(sentence) if rows else [sentence]:
                if REQ_VERBS.search(row):
                    add(row, seg)
    return out


# ---------- category ----------
CATEGORY_WORDS: list[tuple[str, tuple[str, ...]]] = [
    ("Submission", ("bid submission", "submit the bid", "sealed", "envelope", "bid opening", "last date", "e-procurement portal",
                    "bid due", "technical bid", "financial bid", "online bid")),
    ("PQ", ("turnover", "net worth", "experience of", "similar work", "incorporat", "blacklist", "debarred", "iso 9001", "cmmi", "manufacturer authori", "maf", "pre-qualification",
            "eligibility criteria", "years of existence", "registered in india", "gst registration", "pan card")),
    ("Commercial", ("payment", "emd", "earnest money", "bank guarantee", "performance security", "pbg", "invoice", "price",
                    "rate contract", "taxes", "gst", "liquidated damage", "penalty", "insurance")),
    ("Legal", ("arbitration", "jurisdiction", "indemn", "termination", "force majeure", "confidential", "intellectual property",
               "governing law", "dispute")),
    ("SLA", ("uptime", "resolution time", "response time", "availability of", "99.", "mttr", "service level")),
    ("Support", ("warranty", "amc", "ats", "annual maintenance", "technical support", "24x7 support", "24 x 7 support", "helpline")),
    ("Implementation", ("training", "installation", "commissioning", "go-live", "go live", "implementation plan",
                        "project manager", "documentation", "handover", "acceptance test", "uat", "migration")),
]
NON_TECHNICAL = {"Submission", "PQ", "Commercial", "Legal"}
# Instructions to bidders ("the offer should remain valid for 90 days", "L1 bidder will be selected"). Only used when
# the text names no Motadata capability, so "the bidder shall configure SNMP polling" stays Technical.
BID_LEGAL_WORDS = ("integrity pact", "integrity agreement", "non-disclosure", "nda", "counter party", "counter-party",
                   "guarantee", "exit management", "sub-contract", "subcontract", "publicity", "breach")
BID_PROCESS_WORDS = ("bidder", "bidders", "bid", "bids", "offer", "l1", "tender", "rfp", "signatory", "signed",
                     "self-certificate", "self certificate", "deadline", "validity")


def category(text: str, section: str = "", bid_process: bool = False) -> str:
    t = " ".join(f"{section} {text}".lower().split())
    for cat, words in CATEGORY_WORDS:
        if any(_has(t, w) for w in words):
            return cat
        if cat == "Legal" and bid_process and any(_has(t, w) for w in BID_LEGAL_WORDS):
            return cat
    if bid_process and any(_has(t, w) for w in BID_PROCESS_WORDS) and not _module_hits(t):
        return "Submission"
    return "Technical"


# ---------- 2. scope ----------
# Module -> keywords. Matched as whole words / phrases, case-insensitive.
MODULE_WORDS: list[tuple[str, str, tuple[str, ...]]] = [
    ("ObserveOps", "Network monitoring", ("network monitoring", "nms", "snmp", "icmp", "ping", "interface utili", "bandwidth",
                                          "wan link", "link utili", "router", "switch", "wireless", "access point", "sd-wan",
                                          "network device", "network performance", "latency", "jitter", "packet loss")),
    ("ObserveOps", "Flow analytics", ("netflow", "sflow", "ipfix", "jflow", "flow analy", "traffic analy", "top talker")),
    ("ObserveOps", "Network configuration management (NCM)", ("ncm", "configuration backup", "config backup",
                                                              "configuration change", "configuration compliance",
                                                              "firmware upgrade", "network configuration")),
    ("ObserveOps", "IP address management (IPAM)", ("ipam", "ip address management", "subnet", "dhcp", "dns monitoring")),
    ("ObserveOps", "Topology and maps", ("topology", "network map", "discovery", "auto-discover", "auto discover",
                                        "dependency map", "layer 2", "layer 3")),
    ("ObserveOps", "Server and application monitoring", ("server monitoring", "server performance", "application monitoring",
                                                         "cpu", "memory utili", "disk utili", "process monitoring", "service monitoring",
                                                         "windows", "linux", "unix", "wmi", "ssh", "agent", "agentless",
                                                         "url monitoring", "web application", "middleware", "iis", "apache",
                                                         "tomcat", "exchange", "active directory monitoring", "ems",
                                                         "enterprise management system")),
    ("ObserveOps", "Virtualisation and cloud monitoring", ("vmware", "hyper-v", "virtuali", "esxi", "vcenter", "cloud",
                                                           "aws", "azure", "gcp", "container", "kubernetes", "docker",
                                                           "nutanix", "citrix")),
    ("ObserveOps", "Database monitoring", ("database monitoring", "oracle", "sql server", "mysql", "postgres", "mongodb",
                                           "db2", "sybase", "database")),
    ("ObserveOps", "Log management", ("syslog", "log management", "log analy", "event log", "log collection", "log retention",
                                      "log search", "logs", "log correlation", "audit log")),
    ("ObserveOps", "APM", ("apm", "application performance", "transaction trac", "code level", "code-level", "byte code",
                           "distributed trac")),
    ("ObserveOps", "Real user monitoring", ("real user monitoring", "rum", "end user experience", "synthetic")),
    ("ObserveOps", "Event correlation and AIOps", ("alarm", "alert", "event correlation", "correlat", "root cause", "rca",
                                                   "anomaly", "threshold", "baseline", "aiops", "noise reduction",
                                                   "notification", "escalation", "fault management", "event management",
                                                   "predictive", "machine learning")),
    ("ObserveOps", "Dashboards and reporting", ("dashboard", "report", "kpi", "widget", "graph", "trend", "capacity planning",
                                                "forecast", "historical data", "drill down", "drill-down", "export to pdf")),
    ("ServiceOps", "Service desk (incident, problem, change, request)", (
        "service desk", "helpdesk", "help desk", "ticket", "incident management", "problem management",
        "change management", "release management", "service request", "itsm", "itil", "sla management", "work order",
        "call logging", "technician", "requester")),
    ("ServiceOps", "Service catalogue and self-service portal", ("service catalog", "self-service", "self service",
                                                                  "end user portal", "chatbot", "virtual agent")),
    ("ServiceOps", "Asset management and CMDB", ("cmdb", "asset management", "itam", "asset inventory", "software metering",
                                                 "license compliance", "configuration item", "asset discovery",
                                                 "hardware inventory", "software inventory")),
    ("ServiceOps", "Patch management", ("patch",)),
    ("ServiceOps", "Vulnerability management", ("vulnerabilit",)),
    ("ServiceOps", "Software deployment and endpoint management", ("software deployment", "remote control", "remote desktop",
                                                                   "endpoint management", "desktop management", "mdm",
                                                                   "mobile device management", "usb")),
    ("ServiceOps", "Knowledge base", ("knowledge base", "knowledge management", "kb article")),
    ("ServiceOps", "Project management", ("project management",)),
    ("Platform", "Platform (HA/DR, security, integrations, user management)", (
        "role based", "role-based", "rbac", "ldap", "single sign", "sso", "multi-tenant", "multi tenant", "high availability",
        "disaster recovery", "rest api", "api", "integration", "mobile app", "two factor", "2fa", "mfa", "audit trail",
        "the solution", "the proposed solution", "the tool", "the software", "monitoring tool", "monitoring solution",
        "management system", "web based", "web-based", "html5", "browser", "observability", "unified console",
        "single console", "scalab", "distributed architecture", "collector", "poller")),
]
# Things Motadata does not supply. A requirement that only matches these (and not a monitoring word) is not ours.
NOT_MINE_WORDS = (
    "rack", "ups", "cabling", "cable", "patch cord", "patch panel", "power supply", "civil", "furniture", "air condition",
    "hvac", "fire", "cctv", "laptop", "printer", "scanner", "projector", "dg set", "earthing", "electrical", "fibre laying",
    "processor", "cores", "ghz", "ram", "hdd", "ssd", "raid", "rack mount", "1u", "2u", "chassis", "redundant power",
    "sfp", "transceiver", "port density", "throughput", "gbps", "mbps", "firewall appliance", "operating system licen",
    "antivirus", "anti-virus", "email server", "mail server", "video conferenc", "ip phone", "storage array", "san switch",
    "tape", "backup software", "dlp", "nac", "manpower", "resident engineer", "onsite engineer", "facility management",
)
# Words that make a requirement ours even when it names hardware ("monitor the UPS", "alert on rack temperature").
MONITOR_WORDS = re.compile(r"\b(monitor\w*|alert\w*|alarm\w*|report\w*|dashboard\w*|discover\w*|poll\w*|track\w*|"
                           r"visibility|threshold\w*|ticket\w*)\b", re.I)


def _has(t: str, word: str) -> bool:
    """Phrase match from a word start. Short words (UPS, RAM, API, SSO...) must be whole words; longer ones are stems
    ("monitor" matches "monitoring")."""
    end = r"(?![a-z0-9])" if len(word) <= 4 else ""
    return re.search(rf"(?<![a-z0-9]){re.escape(word)}{end}", t) is not None


def _module_hits(t: str) -> list[tuple[str, str, str]]:
    """(product, module, matched word) for each module whose keywords appear in the lower-cased text."""
    hits: list[tuple[str, str, str]] = []
    for product, module, words in MODULE_WORDS:
        w = next((w for w in words if _has(t, w)), None)
        if w:
            hits.append((product, module, w))
    return hits


def scope_of(text: str, cat: str = "Technical") -> dict:
    """{"scope": mine | not_mine | unsure, "product", "module", "reason"}"""
    t = " ".join(text.lower().split())
    if cat in NON_TECHNICAL:
        return {"scope": "not_mine", "product": "", "module": "",
                "reason": f"{cat} clause: covered in the Synopsis, not in the technical compliance"}
    hits = _module_hits(t)
    specific = [h for h in hits if h[0] != "Platform"]
    other = next((w for w in NOT_MINE_WORDS if _has(t, w)), None)
    if other and not MONITOR_WORDS.search(t):
        if specific:
            return {"scope": "unsure", "product": specific[0][0], "module": specific[0][1],
                    "reason": f"mentions '{specific[0][2]}' but also '{other}'"}
        return {"scope": "not_mine", "product": "", "module": "", "reason": f"hardware / other supply: '{other}'"}
    if specific or hits:
        product, module, w = (specific or hits)[0]
        return {"scope": "mine", "product": product, "module": module, "reason": f"'{w}'"}
    return {"scope": "unsure", "product": "", "module": "", "reason": "no Motadata keyword"}


# ---------- 3. compliance by matching past answers ----------
MATCH_SCORE, MATCH_RATIO = 0.92, 0.88        # same requirement: take the past answer
HINT_SCORE = 0.76                            # related only: named as a pointer, its answer is never used
PROBABLE_SCORE, PROBABLE_RATIO = 0.84, 0.65  # similar: show the past answer, to be checked

_STATUS = [
    (re.compile(r"^\s*(partial|partly)", re.I), "Partially Compliant"),
    (re.compile(r"^\s*(not complied|non[- ]?complian|not complian|no\b|n\b|not supported|not available)", re.I), "Non-Compliant"),
    (re.compile(r"^\s*(n\.?a\.?\b|not applicable)", re.I), "Not Applicable"),
    (re.compile(r"^\s*(yes|y\b|complied|compliant|fully complied|c\b|supported|available|ok\b|agreed|accepted)", re.I), "Compliant"),
]


def status_from_past(status: str, response: str = "") -> str:
    for text in (status, response):
        for pat, value in _STATUS:
            if text and pat.match(text):
                return value
    return "Needs Product Validation"


def _norm(t: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", t.lower()).split())


def text_ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, _norm(a), _norm(b)).ratio()


def match_level(score: float, ratio: float) -> str:
    """score: search-model similarity (0-1); ratio: word-for-word similarity (0-1)."""
    if score >= MATCH_SCORE or ratio >= MATCH_RATIO:
        return "match"
    if score >= PROBABLE_SCORE or ratio >= PROBABLE_RATIO:
        return "probable"
    return "none"


def answer_from_match(level: str, past: dict | None, scope: dict) -> dict:
    """Compliance answer fields for one requirement. past: {customer, submitted_on, product_version, requirement,
    status, response, score, ratio, pair_id, id} or None."""
    detail = {"scope": scope["scope"], "scope_reason": scope["reason"], "module": scope.get("module", ""),
              "product": scope.get("product", ""), "match": level}
    if scope["scope"] == "not_mine":
        return {"status": "Not Applicable", "response": "", "explanation": "", "evidence": "", "sources": [],
                "validation_remarks": f"Outside Motadata scope ({scope['reason']}). Move it to My scope if it is ours.",
                "origin": "scope_filter", "origin_detail": detail}
    if past and level in ("match", "probable"):
        pct = round(max(past["score"], past["ratio"]) * 100)
        who = f"{past['customer']} {past['submitted_on']}".strip()
        detail |= {"similarity": pct, "past_requirement": past["requirement"],
                   "reused_from": [{"customer": past["customer"], "date": past["submitted_on"],
                                    "product_version": past["product_version"]}]}
        src = [{"id": past.get("id", "P1"), "kind": "submitted_rfp", "customer": past["customer"],
                "submitted_on": past["submitted_on"], "product_version": past["product_version"], "pair_id": past.get("pair_id")}]
        if level == "match":
            status = status_from_past(past["status"], past["response"])
            return {"status": status, "response": past["response"] or ("Complied." if status == "Compliant" else ""),
                    "explanation": "", "evidence": f"Same requirement answered for {who} ({pct}% match).",
                    "sources": src, "validation_remarks": "" if status != "Needs Product Validation" else
                    "Past answer had no clear status. Check.", "origin": "submitted_rfp", "origin_detail": detail}
        return {"status": "Needs Product Validation", "response": past["response"], "explanation": "",
                "evidence": f"Similar requirement answered for {who} ({pct}% match): {past['requirement'][:400]}",
                "sources": src, "validation_remarks": f"Probable match ({pct}%) - past status '{past['status'] or '-'}'. "
                "Check the wording, then set the status.", "origin": "submitted_rfp", "origin_detail": detail}
    note = "Scope unsure: is this ours? " if scope["scope"] == "unsure" else ""
    hint = ""
    if past and past["score"] >= HINT_SCORE:
        hint = (f" Closest past requirement ({round(past['score'] * 100)}% similar, not the same), {past['customer']}: "
                f"\"{' '.join(past['requirement'].split())[:300]}\" - answered: {(past['status'] or past['response'] or '-')[:120]}")
    return {"status": "Needs Product Validation", "response": "", "explanation": "", "evidence": "", "sources": [],
            "validation_remarks": f"{note}Not found in past answers. Answer it here, or in AI mode select it and use 'Ask AI for selected'.{hint}",
            "origin": "rule", "origin_detail": detail}


# ---------- key passages for the synopsis (instead of the whole RFP) ----------
FACT_WORDS = ("tender no", "tender number", "bid number", "rfp no", "nit", "emd", "earnest", "bid security", "tender fee",
              "document fee", "performance bank", "pbg", "performance security", "contract period", "warranty", "amc",
              "ats", "turnover", "net worth", "experience", "certif", "iso", "maf", "oem", "make in india",
              "local content", "consortium", "sub-contract", "subcontract", "evaluation", "l1", "qcbs", "estimated cost",
              "estimated value", "payment", "penalt", "liquidated", "last date", "due date", "pre-bid", "prebid",
              "bid opening", "submission", "timeline", "weeks", "months", "days from", "go-live", "delivery",
              "implementation period", "gem", "portal", "issued by", "department", "authority", "corporation", "limited")
KEY_HEAD_LINES = 40          # the first lines of each document (title page: tender number, buyer, dates)
KEY_PASSAGES_LIMIT = 120_000  # characters sent to the synopsis


def key_passages(docs: list[tuple[str, list[str]]], limit: int = KEY_PASSAGES_LIMIT) -> str:
    """docs: [(file name, lines "[ref] (section) text")]. The title pages, every non-technical clause and every line
    naming a bid fact, with one line of context either side, in document order. Technical specification rows are left
    out: they are handled by the compliance matching."""
    out: list[str] = []
    size = 0
    for name, lines in docs:
        keep: set[int] = set(range(min(KEY_HEAD_LINES, len(lines))))
        for i, line in enumerate(lines):
            low = " ".join(line.lower().split())
            if category(line) != "Technical" or any(_has(low, w) for w in FACT_WORDS):
                keep.update((i - 1, i, i + 1))
        picked = [lines[i] for i in sorted(k for k in keep if 0 <= k < len(lines))]
        block = f'<document name="{name}">\n' + "\n".join(picked) + "\n</document>"
        if size + len(block) > limit:
            block = block[: max(0, limit - size)] + "\n</document>"
        out.append(block)
        size += len(block)
        if size >= limit:
            break
    return "\n\n".join(out)


def scope_matrix(rows: list[tuple[str, str, str, dict]]) -> dict:
    """Scope step content built from the keyword scope, no AI. rows: [(number, ref, text, scope dict)]."""
    owner = {"mine": "Motadata", "not_mine": "Not applicable", "unsure": "Shared"}
    matrix, modules, out_of_scope = [], {}, []
    for number, ref, text, sc in rows:
        matrix.append({"number": number, "owner": owner[sc["scope"]], "product": sc.get("product", ""),
                       "module": sc.get("module", ""),
                       "note": ("Check: " if sc["scope"] == "unsure" else "") + sc.get("reason", "")})
        if sc["scope"] == "mine" and sc.get("module"):
            modules.setdefault((sc["product"], sc["module"]), []).append(number)
        if sc["scope"] == "not_mine" and not sc.get("reason", "").endswith("technical compliance"):
            out_of_scope.append({"item": text[:200], "ref": ref})
    counts: dict[str, int] = {}
    for m in matrix:
        counts[m["owner"]] = counts.get(m["owner"], 0) + 1
    return {
        "modules_in_scope": [{"product": p, "module": m, "basis": f"{len(n)} requirement(s): {', '.join(n[:8])}"
                              + (" ..." if len(n) > 8 else "")} for (p, m), n in sorted(modules.items(), key=lambda x: -len(x[1]))],
        "partner_items": [], "customer_prerequisites": [], "out_of_scope": out_of_scope[:100], "motadata_gaps": [],
        "matrix": matrix,
        "owner_counts": [{"owner": o, "requirements": counts[o]} for o in ("Motadata", "Shared", "Not applicable") if o in counts],
        "method": "keywords",
    }
