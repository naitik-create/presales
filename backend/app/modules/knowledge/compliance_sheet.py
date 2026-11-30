"""Read a submitted compliance sheet (XLSX/XLS/CSV, or a Word table) into requirement-response pairs (§6.4)."""
import re

from app.parsing.extract import extract

# Most specific words first: a "Technical Specification" column wins over a "Clause" or "Description" one.
REQ_HEADERS = ("requirement", "specification", "technical spec", "description", "feature", "parameter", "clause")
STATUS_HEADERS = ("compliance", "complied", "compliant", "yes/no", "y/n", "status")
RESP_HEADERS = ("remark", "response", "comment", "explanation", "justification", "bidder", "vendor response")
REF_HEADERS = ("s.no", "sr", "sl", "no.", "ref", "clause no", "id", "#", "clause")
# Number-like columns ("Clause No.", "Sr. No.", "Page") are never the requirement text.
NUMBER_COL = re.compile(r"(\bno\b\.?|\bnumber\b|\bnum\b|#|\bsr\b|\bsl\b|\bs\.\s*no|\bpage\b|\bsection\b|\bref\b)")


# How an answer starts when the sheet has no separate compliance column: "Complied. ..." -> "Complied".
STATUS_WORDS = re.compile(r"^\s*(fully complied|partially complied|not complied|complied|compliant|non[- ]compliant|"
                          r"partially|yes|no)\b", re.I)


def _status_from(response: str) -> str:
    m = STATUS_WORDS.match(response)
    return m.group(1).capitalize() if m else ""


def _find(headers: list[str], names: tuple[str, ...], exclude: set[int], skip_numbers: bool = False) -> int | None:
    """The column whose heading holds the earliest name in `names` (names are in order of preference)."""
    for n in names:
        for i, h in enumerate(headers):
            if i in exclude or n not in h or (skip_numbers and NUMBER_COL.search(h)):
                continue
            return i
    return None


def parse_rows(rows: list[tuple[str, str, list[str]]]) -> tuple[list[dict], list[dict]]:
    """rows = [(sheet or table, ref, cells)]. Returns (pairs, the header row found in each sheet:
    [{"sheet", "requirement", "status", "response", "ref"} with the heading text of each detected column])."""
    pairs: list[dict] = []
    found: list[dict] = []
    current_sheet = None
    cols: dict[str, int | None] | None = None
    for sheet, ref, raw in rows:
        if sheet != current_sheet:
            current_sheet, cols = sheet, None
        cells = [c.strip() for c in raw]
        lower = [c.lower() for c in cells]
        if cols is None:
            req = _find(lower, REQ_HEADERS, set(), skip_numbers=True)
            st = _find(lower, STATUS_HEADERS, {req} if req is not None else set())
            resp = _find(lower, RESP_HEADERS, {i for i in (req, st) if i is not None})
            # A sheet with only a remarks column (no Y/N column) still gives usable answers.
            if req is not None and (st is not None or resp is not None):
                used = {i for i in (req, st) if i is not None}
                ref_i = _find(lower, REF_HEADERS, used | ({resp} if resp is not None else set()))
                cols = {"req": req, "status": st, "resp": resp, "ref": ref_i}
                found.append({"sheet": sheet, **{k: (cells[i] if i is not None else "") for k, i in
                                                 (("requirement", req), ("status", st), ("response", resp), ("ref", ref_i))}})
            continue

        def cell(k: str) -> str:
            i = cols.get(k)
            return cells[i] if i is not None and i < len(cells) else ""

        requirement = cell("req")
        if len(requirement) < 8:
            continue
        status = cell("status") if cols["status"] is not None else _status_from(cell("resp"))
        pairs.append({"requirement": requirement, "status": status, "response": cell("resp"),
                      "reference": f"{ref} {cell('ref')}".strip()})
    return pairs, found


def _rows(data: bytes, name: str) -> list[tuple[str, str, list[str]]]:
    return [(seg.section, seg.ref, list(seg.cells)) for seg in extract(data, name).segments]


def parse_compliance_sheet(data: bytes, name: str) -> list[dict]:
    return parse_rows(_rows(data, name))[0]


def preview_compliance_sheet(data: bytes, name: str) -> dict:
    """What an import would read: the detected columns per sheet, the number of pairs and a sample."""
    pairs, headers = parse_rows(_rows(data, name))
    return {"columns": headers, "pairs": len(pairs), "sample": pairs[:5]}
