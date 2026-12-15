"""Read filled compliance workbooks as bid teams keep them (flag compliance_workbook): one past RFP per tab, headings
missing, split over two rows or repeated further down, merged answer cells, reference links, and notes in the answer column.

read_workbook() works out the answer column from the Yes / Complied values as well as from the headings. Tabs it cannot
read that way fall back to compliance_sheet.parse_rows (one heading row, remarks-only sheets, Word tables).
"""
import io
import re
from pathlib import Path

from app.modules.knowledge.compliance_sheet import REF_HEADERS, REQ_HEADERS, RESP_HEADERS, _find, parse_rows

STATUS_MAX = 40             # submitted_requirement_responses.status
REFERENCE_MAX = 300         # submitted_requirement_responses.reference
MIN_REQUIREMENT = 12        # shorter texts ("Reports") match anything
MERGE_READ_LIMIT = 15 * 1024 * 1024  # merged cells need the whole workbook in memory: skipped above this size
CHECK = "To be checked"

# A cell that is only an answer: "Yes", "Y", "Fully Complied", "Not Applicable".
ANSWER = re.compile(r"^\W*((fully|partially|partly|not|non)[\s-]*)?(yes|no|y|n|c|nc|pc|complied|comply|complies|compliant|"
                    r"compliance|partial|partially|supported|available|agreed|accepted|ok|n\.?\s?/?\s?a\.?|applicable)\W*$", re.I)
STARTS_WITH_ANSWER = re.compile(r"^\s*((fully|partially|partly|not|non)[\s-]+)?(yes|no|complied|comply|complies|compliant|"
                                r"supported|available|agreed|accepted|partial|partially)\b[\s,.:;\-–]*", re.I)
# Words that limit a Yes: the answer is kept, but a person has to set the status again.
CAVEAT = re.compile(r"\b(not|no|except|excluding|only|subject to|scope|third[- ]party|3rd[- ]party|partial\w*|custom\w*|"
                    r"roadmap|future|call|confirm|check|tbd|pending)\b", re.I)
STATUS_HEAD = re.compile(r"yes\s*/\s*no|\by\s*/\s*n\b|^\W*((bidder|vendor|oem|mandatory|technical)\W*s?\W+)?"
                         r"(compliance|complied|compliant)(\W+status)?\W*(\(.*\))?\W*$|^\W*status\W*$", re.I)
POINTER = re.compile(r"^\s*(refer|see|page|pg|section|clause|annex|https?:)", re.I)
GENERIC_TAB = re.compile(r"^(sheet|table|tab)?\s*\d*$", re.I)


def clean(v) -> str:
    return " ".join(str(v).replace("\xa0", " ").split()) if v is not None else ""


def norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def _at(cells: list[str], i: int | None) -> str:
    return cells[i] if i is not None and i < len(cells) else ""


def _has_answer(cells: list[str]) -> bool:
    """A row with an answer in it. "No." is also a usual heading for the serial number."""
    return any(ANSWER.match(c) and not STATUS_HEAD.search(c) and c.lower() not in ("no.", "no") for c in cells if c)


def _header_status(cells: list[str], avg: dict[int, float]) -> int | None:
    """The answer column when this row is a heading row, else None."""
    if _has_answer(cells):
        return None
    for i, c in enumerate(cells):
        if c and len(c) <= 60 and STATUS_HEAD.search(c) and avg.get(i, 0) <= 40:
            return i
    return None


def _columns(head: list[str], rows: list[list[str]], status: int | None) -> dict | None:
    """Requirement, answer, remark, reference and link columns of one table. head: lower-case heading cells."""
    width = max((len(r) for r in rows), default=0)
    answers = {i: sum(bool(ANSWER.match(_at(r, i))) for r in rows) for i in range(width)}
    best = max(answers, key=lambda i: answers[i], default=None)
    if best is not None and answers[best] and not answers.get(status, 0):
        status = best
    if status is None or not answers.get(status):
        return None
    answered = [r for r in rows if _at(r, status)]
    links = {i for i in range(width) if any(_at(r, i).lower().startswith("http") for r in answered)}
    size = {i: sum(len(_at(r, i)) for r in answered) for i in range(width) if i != status and i not in links}
    short = [h if len(h) <= 60 else "" for h in head]
    req = _find(short, REQ_HEADERS, {status} | links, skip_numbers=True)
    if req is None or sum(bool(_at(r, req)) for r in answered) * 2 < len(answered):
        remarks = {i for i, h in enumerate(short) if h and any(n in h for n in RESP_HEADERS)}
        options = {i: n for i, n in size.items() if i not in remarks}
        req = max(options, key=lambda i: options[i], default=None)
    if req is None or not size.get(req):
        return None
    used = {req, status} | links
    resp = _find(short, RESP_HEADERS, used)
    ref = _find(short, REF_HEADERS, used | ({resp} if resp is not None else set()))
    if ref is None and 0 not in used and 0 != resp and not _at(short, 0):
        ref = 0 if size.get(0, 0) <= 8 * len(answered) else None
    return {"req": req, "status": status, "resp": resp, "ref": ref, "link": min(links) if links else None}


def _answer(status: str, remark: str, link: str) -> tuple[str, str]:
    """(status, response). The response is copied into later customer sheets, so short internal notes stay out of it."""
    if re.fullmatch(r"[\d\W]*", remark):
        remark = ""
    if ANSWER.match(status):
        status = {"y": "Yes", "n": "No"}.get(status.lower().strip(" ."), status)
        if remark and len(remark.split()) <= 3 and not ANSWER.match(remark) and not POINTER.match(remark):
            return f"{CHECK}: {remark}"[:STATUS_MAX], ""
        if not remark and link and not re.match(r"\W*(no|n|not|non|partial)", status, re.I):
            remark = f"Complied. Reference: {link}"
        return status[:STATUS_MAX], remark
    # Free text in the answer column: "Yes, AD not in scope", "We support encryption as in the annexure".
    m = STARTS_WITH_ANSWER.match(status)
    rest = status[m.end():].strip() if m else status
    if m and not CAVEAT.search(rest):
        return m.group(0).strip(" ,.:;-–")[:STATUS_MAX], remark or rest
    return (f"{CHECK}: {rest}"[:STATUS_MAX] if len(rest) <= STATUS_MAX - len(CHECK) - 2 else CHECK), remark or (
        rest if len(rest.split()) > 5 else "")


def read_tab(sheet: str, rows: list[tuple[str, list[str]]], merged: dict[int, list] | None = None) -> dict:
    """rows = [(ref, cells)]; merged = {row position: [(position of the first row, first column, last column)]}.
    Returns {"sheet", "pairs", "columns", "repeats", "unanswered"}."""
    merged = merged or {}
    cells = [[clean(c) for c in r] for _, r in rows]
    width = max((len(c) for c in cells), default=0)
    avg = {}
    for i in range(width):
        sizes = [len(_at(c, i)) for c in cells if _at(c, i)]
        avg[i] = sum(sizes) / len(sizes) if sizes else 0
    heads = {i: s for i, c in enumerate(cells) if (s := _header_status(c, avg)) is not None}

    pairs: list[dict] = []
    columns: list[dict] = []
    by_row: dict[int, dict] = {}
    unanswered = 0
    starts = sorted({0, *heads})
    cols = None
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(cells)
        head_row = cells[start] if start in heads else []
        # Headings split over two rows ("Compliance" above "Sr.No. | Description"), or a first row without one.
        body = start + 1 if start in heads else start
        if body < end and not _has_answer(cells[body]):
            extra = cells[body]
            if extra and all(len(c) <= 40 for c in extra) and _find([c.lower() for c in extra], REQ_HEADERS, set(), True) is not None:
                head_row = [_at(extra, i) or _at(head_row, i) for i in range(max(len(head_row), len(extra)))]
                body += 1
        found = _columns([h.lower() for h in head_row], cells[body:end], heads.get(start))
        if found is None and start in heads and cols and cols["status"] == heads[start]:
            found = cols
        if found is None:
            continue
        cols = found
        shown = {"sheet": sheet, **{k: _at(head_row, cols[c]) for k, c in
                                    (("requirement", "req"), ("status", "status"), ("response", "resp"), ("ref", "ref"))}}
        shown = {k: v if len(v) <= 80 else "" for k, v in shown.items()}
        shown["requirement"] = shown["requirement"] or f"column {cols['req'] + 1}"
        shown["status"] = shown["status"] or f"column {cols['status'] + 1}"
        if shown not in columns:
            columns.append(shown)
        for i in range(body, end):
            text, status = _at(cells[i], cols["req"]), _at(cells[i], cols["status"])
            if not text:
                continue
            if not status:
                top = next((t for t, a, b in merged.get(i, []) if a <= cols["status"] <= b), None)
                parent = by_row.get(top)
                if parent:
                    parent["requirement"] += " " + text
                    by_row[i] = parent
                elif len(text) > 60:
                    unanswered += 1
                continue
            link = _at(cells[i], cols["link"])
            st, resp = _answer(status, _at(cells[i], cols["resp"]), link if link.lower().startswith("http") else "")
            pair = {"requirement": text, "status": st, "response": resp,
                    "reference": f"{rows[i][0]} {_at(cells[i], cols['ref'])}".strip()[:REFERENCE_MAX]}
            by_row[i] = pair
            pairs.append(pair)

    if not pairs:  # remarks-only sheets
        pairs, columns = parse_rows([(sheet, ref, list(c)) for ref, c in rows])
        for p in pairs:
            p["status"], p["reference"] = p["status"][:STATUS_MAX], p["reference"][:REFERENCE_MAX]
    seen: set[tuple[str, str]] = set()
    kept = []
    for p in pairs:
        key = (norm(p["requirement"]), p["status"].lower())
        if len(p["requirement"]) < MIN_REQUIREMENT or key in seen:
            continue
        seen.add(key)
        kept.append(p)
    return {"sheet": sheet, "pairs": kept, "columns": columns, "repeats": len(pairs) - len(kept), "unanswered": unanswered}


def customer_from_tab(sheet: str) -> str:
    """A suggestion the user corrects: "CityBank_NMS" -> "City Bank NMS", "Sheet1" -> "" (no name in it)."""
    if GENERIC_TAB.match(sheet.strip()):
        return ""
    return " ".join(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", sheet.replace("_", " ")).split())


def _merged(data: bytes) -> dict[str, dict[int, list[tuple[int, int, int]]]]:
    """{tab: {row: [(first row, first column, last column)]}} for cells merged downwards."""
    from openpyxl import load_workbook

    out: dict = {}
    for ws in load_workbook(io.BytesIO(data), data_only=True).worksheets:
        rows = out.setdefault(ws.title, {})
        for m in ws.merged_cells.ranges:
            if m.max_row > m.min_row and m.max_row - m.min_row < 200:
                for r in range(m.min_row + 1, m.max_row + 1):
                    rows.setdefault(r, []).append((m.min_row, m.min_col, m.max_col))
    return out


def _positions(refs: list[str], merged: dict[int, list]) -> dict[int, list]:
    """_merged() of one tab with sheet rows and columns turned into positions in the extracted rows."""
    at = {int(ref.rsplit("!R", 1)[-1]): i for i, ref in enumerate(refs)}
    return {at[row]: [(at[top], a - 1, b - 1) for top, a, b in spans if top in at]
            for row, spans in merged.items() if row in at}


def read_workbook(data: bytes, name: str) -> list[dict]:
    """One result of read_tab per tab, in order. Word and CSV files give one result named after the file."""
    from app.parsing.extract import extract

    segments = [s for s in extract(data, name).segments if s.cells]
    if Path(name).suffix.lower() not in (".xlsx", ".xls"):
        if Path(name).suffix.lower() == ".csv":
            return [read_tab(Path(name).stem, [(s.ref, list(s.cells)) for s in segments])]
        pairs, columns = parse_rows([(s.section, s.ref, list(s.cells)) for s in segments])
        for p in pairs:
            p["status"], p["reference"] = p["status"][:STATUS_MAX], p["reference"][:REFERENCE_MAX]
        return [{"sheet": Path(name).stem, "pairs": pairs, "columns": columns, "repeats": 0, "unanswered": 0}]
    merged = _merged(data) if name.lower().endswith(".xlsx") and len(data) <= MERGE_READ_LIMIT else {}
    tabs: dict[str, list] = {}
    for s in segments:
        tabs.setdefault(s.section, []).append((s.ref, list(s.cells)))
    return [read_tab(t, rows, _positions([r for r, _ in rows], merged.get(t, {})))
            for t, rows in tabs.items()]
