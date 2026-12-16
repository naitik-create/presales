"""Rule-based requirement finding, keyword scope and past-answer matching. No database or AI."""
from app.modules.rfp import smartscan as S

SHEET = [
    {"ref": "Tech!R1", "section": "Tech", "text": "Technical specifications for EMS"},  # title row, no header words
    {"ref": "Tech!R2", "section": "Tech", "text": "Sl. No. | Clause No. | Specification | Compliance (Y/N) | Remarks"},
    {"ref": "Tech!R3", "section": "Tech", "text": "1 | 4.1 | The NMS shall support SNMP v1, v2c and v3 polling"},
    {"ref": "Tech!R4", "section": "Tech", "text": "2 | 4.2 | Netflow, sFlow and IPFIX based traffic analysis"},
    {"ref": "Tech!R5", "section": "Tech", "text": "3 | 4.3 | Short"},
    {"ref": "Tech!R6", "section": "Tech", "text": "4 | 4.4 | The NMS shall support SNMP v1, v2c and v3 polling"},  # duplicate
]
PROSE = [{"ref": "p.12", "section": "Eligibility", "text":
          "The bidder shall have an average annual turnover of Rs 50 crore. Bids are opened online. "
          "The OEM must provide a MAF."}]


def test_requirements_from_sheet_and_prose():
    reqs = S.find_requirements(SHEET, "rfp.xlsx")
    assert [r["text"] for r in reqs] == ["The NMS shall support SNMP v1, v2c and v3 polling",
                                         "Netflow, sFlow and IPFIX based traffic analysis"]
    assert reqs[0]["ref"] == "Tech!R3" and reqs[0]["file"] == "rfp.xlsx" and reqs[0]["category"] == "Technical"
    prose = S.find_requirements(PROSE, "rfp.pdf")
    assert [r["text"] for r in prose] == ["The bidder shall have an average annual turnover of Rs 50 crore.",
                                          "The OEM must provide a MAF."]
    assert len(prose) == 2 and prose[0]["category"] == "PQ" and prose[1]["category"] == "PQ"


def test_scope():
    mine = S.scope_of("The NMS shall support SNMP v1, v2c and v3 polling")
    assert mine["scope"] == "mine" and mine["module"] == "Network monitoring"
    assert S.scope_of("The service desk shall support incident and problem management")["product"] == "ServiceOps"
    assert S.scope_of("Server with 2 x Intel Xeon processor, 64 GB RAM, 2 x 960 GB SSD in RAID 1")["scope"] == "not_mine"
    assert S.scope_of("42U rack with dual UPS and structured cabling")["scope"] == "not_mine"
    assert S.scope_of("The solution shall monitor UPS and generate alerts on battery failure")["scope"] == "mine"
    assert S.scope_of("The bidder shall have turnover of 50 crore", "PQ")["scope"] == "not_mine"
    assert S.scope_of("The vendor shall nominate a single point of contact")["scope"] == "unsure"
    # short words are whole words only: "ups" in "groups", "ram" in "program", "api" in "capital"
    assert S.scope_of("Users can be organised in groups and programs")["scope"] == "unsure"


def test_category_uses_whole_words():
    assert S.category("Supports export in standard formats") == "Technical"  # "ats" inside "formats"
    assert S.category("Provide 3 years ATS from go-live") == "Support"
    assert S.category("Earnest money deposit of Rs 5 lakh") == "Commercial"


def test_match_levels_and_answers():
    assert S.match_level(0.95, 0.2) == "match" and S.match_level(0.5, 0.9) == "match"
    assert S.match_level(0.86, 0.3) == "probable" and S.match_level(0.6, 0.4) == "none"
    assert S.status_from_past("Y") == "Compliant" and S.status_from_past("Complied") == "Compliant"
    assert S.status_from_past("Partially complied") == "Partially Compliant"
    assert S.status_from_past("No") == "Non-Compliant" and S.status_from_past("NA") == "Not Applicable"
    assert S.status_from_past("", "Complied. Available out of the box.") == "Compliant"
    assert S.status_from_past("see note") == "Needs Product Validation"
    past = {"id": "P1", "pair_id": 7, "customer": "ACME", "submitted_on": "2025-03-01", "product_version": "8.0",
            "requirement": "NMS shall support SNMP v1/v2c/v3", "status": "Y", "response": "Supported.", "score": 0.95,
            "ratio": 0.7}
    sc = S.scope_of("The NMS shall support SNMP v1, v2c and v3 polling")
    a = S.answer_from_match("match", past, sc)
    assert a["status"] == "Compliant" and a["response"] == "Supported." and a["origin"] == "submitted_rfp"
    assert a["origin_detail"]["scope"] == "mine" and a["origin_detail"]["similarity"] == 95
    assert a["origin_detail"]["reused_from"][0]["customer"] == "ACME"
    p = S.answer_from_match("probable", past, sc)
    assert p["status"] == "Needs Product Validation" and p["response"] == "Supported." and "Probable" in p["validation_remarks"]
    n = S.answer_from_match("none", None, sc)
    assert n["origin"] == "rule" and "Not found in past answers" in n["validation_remarks"]
    out = S.answer_from_match("none", None, S.scope_of("42U rack with dual UPS"))
    assert out["status"] == "Not Applicable" and out["origin"] == "scope_filter"


def test_key_passages_skip_technical_rows():
    lines = [f"[p.{i}] Cover line {i}" for i in range(45)] + [
        "[p.50] (Tech) Dashboards shall be role based", "[p.51] (Tech) The NMS shall support SNMP polling",
        "[p.60] (Terms) EMD of Rs 5 lakh shall be submitted", "[p.61] (Terms) next line"]
    text = S.key_passages([("rfp.pdf", lines)])
    assert "Cover line 0" in text and "EMD of Rs 5 lakh" in text and "next line" in text
    assert "Dashboards shall be role based" not in text


def test_scope_matrix():
    rows = [("R001", "p.1", "SNMP polling", S.scope_of("The NMS shall support SNMP polling")),
            ("R002", "p.2", "42U rack", S.scope_of("42U rack with dual UPS")),
            ("R003", "p.3", "contact", S.scope_of("The vendor shall nominate a single point of contact"))]
    m = S.scope_matrix(rows)
    assert [r["owner"] for r in m["matrix"]] == ["Motadata", "Not applicable", "Shared"]
    assert m["modules_in_scope"][0]["module"] == "Network monitoring"
    assert m["out_of_scope"] == [{"item": "42U rack", "ref": "p.2"}]


# A capability table that a PDF flows into running text: one row per line, no full stops, sub-headings between rows,
# and the same page header on every page. Synthetic text.
HEADER = "Tender for Monitoring Tools for 05 (five) years   \n"


def _page(n: int, body: str) -> dict:
    return {"ref": f"p.{n}", "section": "", "text": f"{HEADER}Page {n} of 9   \n{body}"}


TABLE_PAGES = [
    _page(1, "Capabilities Compliant \n(Y/N) \nIncident management   \n"
             "The tool should create tickets from email and web forms   \n"
             "The tool should allow technicians to link, merge or clone incidents and record the root cause of a \n"
             "problem   \n"
             "Ability to assign tickets by round robin   \n"
             "Problem management   "),
    _page(2, "The tool should allow technicians to mark a problem as known error   \n"
             "The solution shall integrate with Microsoft \nActive Directory for user sync   "),
    _page(3, "The bidder shall bear all costs of preparing the bid."),
]


def test_flowed_capability_table_gives_one_requirement_per_row():
    texts = [r["text"] for r in S.find_requirements(TABLE_PAGES, "rfp.pdf", rows=True)]
    assert texts[:5] == [
        "The tool should create tickets from email and web forms",
        "The tool should allow technicians to link, merge or clone incidents and record the root cause of a problem",
        "Ability to assign tickets by round robin",
        "The tool should allow technicians to mark a problem as known error",
        "The solution shall integrate with Microsoft Active Directory for user sync",
    ]
    # page header, "Page n of 9" and sub-headings never become part of a requirement
    assert not any("Tender for" in t or "Page " in t or "management" in t.split()[-1] for t in texts)


def test_long_text_is_split_not_dropped():
    text = "".join(f"the system shall poll interface {i} of every device, " for i in range(60))
    seg = {"ref": "p.4", "section": "", "text": text}  # about 3,100 characters, no full stop
    reqs = S.find_requirements([seg], "rfp.pdf", rows=True)
    assert len(reqs) >= 2 and all(len(r["text"]) <= S.MAX_LEN for r in reqs)
    assert sum(len(r["text"]) for r in reqs) > 3000
    assert S._pieces("x" * 3200) == ["x" * 1500, "x" * 1500, "x" * 200]  # no space at all: hard cut


def test_bid_process_clauses_are_not_technical():
    cat = lambda t: S.category(t, bid_process=True)  # noqa: E731
    assert cat("The offer should remain valid for a period of at least 90 days") == "Submission"
    assert cat("L1 bidder will be selected based on the lowest quote") == "Submission"
    assert cat("All self-certificates shall be signed by the authorised signatory") == "Submission"
    assert cat("The Bidder will have to enter into an Integrity Pact with the buyer") == "Legal"
    assert cat("The bidder shall not sub-contract any part of the work") == "Legal"
    # a capability named by the bidder stays technical, and is ours
    assert cat("The bidder shall configure SNMP polling for all switches") == "Technical"
    assert S.scope_of("The bidder shall configure SNMP polling for all switches")["scope"] == "mine"
    assert S.scope_of("L1 bidder will be selected", cat("L1 bidder will be selected"))["scope"] == "not_mine"
    assert S.category("The offer should remain valid for 90 days") == "Technical"  # flag off: unchanged


def test_flag_off_keeps_old_behaviour():
    old = S.find_requirements(TABLE_PAGES, "rfp.pdf")
    assert len(old) < len(S.find_requirements(TABLE_PAGES, "rfp.pdf", rows=True))
    assert S.find_requirements([{"ref": "p.4", "section": "", "text": "the system shall poll " * 100}], "x") == []


def test_related_past_answer_is_only_a_pointer():
    scope = {"scope": "mine", "reason": "", "module": "", "product": ""}
    past = {"id": "P1", "pair_id": 1, "customer": "Past bid", "submitted_on": "", "product_version": "", "requirement": "Show custom dashboards",
            "status": "Compliant", "response": "Yes, complied", "score": 0.80, "ratio": 0.4}
    out = S.answer_from_match("none", past, scope)
    assert out["status"] == "Needs Product Validation" and out["response"] == "" and out["sources"] == []
    assert "80% similar, not the same" in out["validation_remarks"] and "Show custom dashboards" in out["validation_remarks"]
    assert "Closest" not in S.answer_from_match("none", {**past, "score": 0.7}, scope)["validation_remarks"]
