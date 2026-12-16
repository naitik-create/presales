"""Synopsis, pre-bid queries and considerations by rules (No AI mode). Synthetic text only; no AI or database."""
from app.modules.rfp import bidpack, bidrules, factrules as F

PAGES = [
    "EXAMPLE STATE CORPORATION LIMITED\nRequest for Proposal for supply and support of an IT service management solution\n"
    "RFP Reference Number: ESC/IT/2026/014\nGEM Reference No. - GEM/2026/B/1234567",
    "RFP Document Details\n4 Earnest Money Deposit (EMD) Rs. 3,00,000/- by way of NEFT, to be paid to\nExample State Corporation Limited.\n"
    "5 Date, time and place for online Pre-bid meeting 16-Jul-2026 11:00 AM\n6 Last Date for Submission of Online Bid 30-Jul-2026 05:00 PM\n"
    "7 Email Id for queries before the meeting: bids@example.org",
    "Eligibility\n1 The bidder should have an average annual turnover of at least Rs. 5 Crores for the last three financial years.\n"
    "2 Bidder should have experience of implementation of ITSM solution in minimum 2 projects during the past 3 years.\n"
    "3 Bidder needs to provide Manufacturer Authorization Form (MAF) from OEM. If the bidder fails to perform, services will be provided by OEM.",
    "1. The implementation shall be done by OEM at the customer site.\n2. Non-compliance to any of the criteria would result in rejection of the bid.\n"
    "3. The contract period is for a period of 5 years.\n4. Sub-contracting is not permitted.\n5. Support for ExampleAuth and Zoho OneAuth authentication.",
    "1. Performance Bank Guarantee: the successful bidder shall submit a guarantee for 5% of the contract value.\n"
    "2. Penalty of Rs.2000/- for every hour beyond resolution time.\n3. L1 bidder will be selected on the lowest quote.",
    "Table of Contents\nTurnover of Rs. 9 Crores ........ 4\nPenalty ........ 5\nEMD ........ 6\nL1 ........ 7\nISO 9001 ........ 8"]
SEGS = [{"ref": f"p.{i}", "text": t, "section": "", "cells": []} for i, t in enumerate(PAGES, start=1)]


def facts(out):
    labels = {label: key for key, label in bidpack.BID_FACTS}
    return {labels[f["item"]]: (f["value"], f["ref"]) for f in out["bid_facts"]}


def test_synopsis_facts_keep_the_rfp_words_and_page():
    out = F.read_synopsis(SEGS)
    f = facts(out)
    assert list(f) == [k for k, _ in bidpack.BID_FACTS]  # same rows, same order as the AI synopsis
    assert f["issuing_authority"] == ("Example State Corporation Limited", "p.1")
    assert "ESC/IT/2026/014" in f["tender_number"][0]
    for key, words, ref in (("emd", "Rs. 3,00,000/-", "p.2"), ("bidder_turnover", "at least Rs. 5 Crores", "p.3"),
                            ("bidder_experience", "minimum 2 projects", "p.3"), ("oem_criteria", "Manufacturer Authorization", "p.3"),
                            ("pbg", "5% of the contract value", "p.5"), ("contract_period", "5 years", "p.4"),
                            ("sla_penalties", "Rs.2000/- for every hour", "p.5"), ("evaluation_method", "L1", "p.5"),
                            ("consortium_subcontracting", "not permitted", "p.4")):
        assert words in f[key][0] and f[key][1] == ref, (key, f[key])
    assert f["make_in_india"] == (F.NOT_FOUND, "")  # never claims that the RFP does not state it
    assert any("Make in India" in m for m in out["missing_information"])
    assert "9 Crores" not in str(out)  # the contents page is not a source


def test_dates_and_red_flags():
    out = F.read_synopsis(SEGS)
    dates = {d["item"]: (d["date"], d["ref"]) for d in out["dates"]}
    assert dates["Pre-bid meeting"] == ("16-Jul-2026, 11:00 AM", "p.2")
    assert dates["Bid submission"] == ("30-Jul-2026, 05:00 PM", "p.2")
    issues = " ".join(r["issue"] for r in out["red_flags"])
    assert "must be done by the OEM" in issues and "Penalty per hour" in issues and "OneAuth" in issues
    assert all(r["ref"] for r in out["red_flags"])


def test_abbreviations_do_not_end_a_sentence():
    assert F.SENTENCE.split("Turnover of Rs. 5 Crores. Next point") == ["Turnover of Rs. 5 Crores.", "Next point"]


def test_empty_rfp():
    out = F.read_synopsis([])
    assert all(f["value"] == F.NOT_FOUND for f in out["bid_facts"]) and out["red_flags"] == []


def test_prebid_uses_only_clauses_the_rfp_has():
    out = bidpack.finalise_prebid(bidrules.prebid(SEGS, document="rfp.pdf"))
    qs = out["queries"]
    assert 4 <= len(qs) <= 10 and [q["rank"] for q in qs] == list(range(1, len(qs) + 1))
    text = " ".join(" ".join(p.split()) for p in PAGES)
    for q in qs:
        assert q["ref"] and q["query"] and q["clause_text"].strip("… ").split(" …")[0] in text
    cats = {q["category"] for q in qs}
    assert "OEM / MAF condition" in cats and "SLA / penalty" in cats and "Timeline" not in cats
    assert out["tender_format"]["found"] is False and "bids@example.org" in out["tender_format"]["instructions"]
    assert len(bidrules.prebid(SEGS, limit=3)["queries"]) == 3
    assert bidrules.prebid([{"ref": "p.1", "text": "The system shall discover devices."}])["queries"] == []


def test_prebid_clear_words_and_quantities():
    capped = [{"ref": "p.1", "text": "Penalty of Rs.2000/- per hour, capped at 10% of the value."}]
    assert bidrules.prebid(capped)["queries"] == []
    q = bidrules.prebid(capped, quantities={"inputs": [{"name": "assets", "value": 10, "ref": "p.4", "note": "Nodes 10"}]})["queries"]
    assert [(x["category"], x["ref"], x["clause_text"]) for x in q] == [("Quantity or sizing unclear", "p.4", "Nodes 10")]


def test_prebid_tender_format_from_a_table():
    row = ["Sr. No.", "Page No.", "Clause", "Query"]
    fmt = bidrules.prebid([*SEGS, {"ref": "table row 1", "text": " | ".join(row), "cells": row}])["tender_format"]
    assert fmt["found"] and [c["heading"] for c in fmt["columns"]] == row and fmt["columns"][3]["field"] == "query"


def test_considerations_checklist_does_not_judge():
    out = bidrules.considerations(F.read_synopsis(SEGS), {"partner_items": [{"item": "Servers", "ref": "p.4"}]},
                                  {"Non-Compliant": 1, "Needs Product Validation": 30}, ["R004 [p.4] OneAuth"])
    assert out["bid_view"]["recommendation"] == "Needs discussion"
    assert len(out["items"]) <= 20 and out["items"][0]["impact"] == "High"
    text = " ".join(i["consideration"] for i in out["items"])
    assert "R004" in text and "30 requirement(s)" in text
    from app.modules.rfp import agents
    assert {i["category"] for i in out["items"]} <= set(agents.CONSIDERATION_CATEGORIES)
    assert {i["owner"] for i in out["items"]} <= set(agents.CONSIDERATION_OWNERS)
    assert {q.category for q in [*bidrules.LIBRARY, bidrules.QUANTITY]} <= set(bidpack.PREBID_CATEGORIES)
    assert bidrules.considerations({}, {}, {}, [])["items"]  # nothing generated yet: lists what to check
