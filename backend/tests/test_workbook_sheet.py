"""Compliance workbooks as bid teams keep them. Synthetic text only."""
import io

from openpyxl import Workbook

from app.modules.knowledge import workbook_sheet as W
from app.modules.rfp.smartscan import status_from_past

REQ = ["The system shall discover network devices using SNMP", "The system shall raise an alert when a link goes down",
       "The system shall export reports as PDF and Excel", "The system shall support role based access for users"]


def tab(rows, sheet="S", merged=None):
    return W.read_tab(sheet, [(f"{sheet}!R{i}", r) for i, r in enumerate(rows, 1)], merged)


def statuses(t):
    return [(p["requirement"], p["status"]) for p in t["pairs"]]


def test_heading_split_over_two_rows():
    t = tab([["NMS software", "", "", "Compliance (Yes/No)"], ["Sr.No.", "Component", "Description", ""],
             ["1", "Discovery", REQ[0], "Yes"], ["", "Change and Compliance Management", REQ[1], "Yes"]])
    assert statuses(t) == [(REQ[0], "Yes"), (REQ[1], "Yes")]
    assert t["columns"][0]["requirement"] == "Description" and t["pairs"][0]["reference"] == "S!R3 1"


def test_answer_column_without_a_heading():
    t = tab([["Sr No", "Specifications", ""], ["1", "", ""], ["2", REQ[0], "Yes"], ["3", REQ[1], "Y"], ["4", REQ[2], "No"]])
    assert statuses(t) == [(REQ[0], "Yes"), (REQ[1], "Yes"), (REQ[2], "No")]


def test_no_requirement_heading_and_reference_links():
    url = "https://docs.example.com/monitors"
    t = tab([["11.3 Monitoring", "", "", ""], ["A long introduction to the monitoring system " * 3, "", "Compliance (Yes/No)", "Cross Reference Links"],
             ["Functional", REQ[0], "Yes", url], ["", REQ[1], "No", url]])
    assert [p["response"] for p in t["pairs"]] == [f"Complied. Reference: {url}", ""]


def test_repeated_heading_with_moved_columns():
    t = tab([["No.", "Specification", "Compliance"], ["1", REQ[0], "Yes"],
             ["Sr. No.", "Feature", "Requirement", "Complied (Y/N)", "Remarks"],
             ["1", "Reports", REQ[2], "Y", "Available in the report builder module"]])
    assert statuses(t) == [(REQ[0], "Yes"), (REQ[2], "Yes")]
    assert t["pairs"][1]["response"] == "Available in the report builder module"


def test_notes_and_long_answers():
    long = "We support the listed algorithms as described in the annexure"
    t = tab([["No.", "Requirement", "Compliance", "Remarks"], ["1", REQ[0], "Yes", "int call"], ["2", REQ[1], long, ""],
             ["3", REQ[2], "Yes, Excel not in scope", ""], ["4", REQ[3], "Yes", "8"]])
    st = {p["requirement"]: p for p in t["pairs"]}
    assert st[REQ[0]]["status"] == "To be checked: int call" and st[REQ[0]]["response"] == ""
    assert st[REQ[1]]["status"] == "To be checked" and st[REQ[1]]["response"] == long
    assert [status_from_past(p["status"], p["response"]) for p in t["pairs"]] == ["Needs Product Validation"] * 3 + ["Compliant"]
    assert st[REQ[3]]["response"] == ""
    assert all(len(p["status"]) <= W.STATUS_MAX for p in t["pairs"])


def test_repeats_short_texts_and_unanswered_rows():
    t = tab([["No.", "Requirement", "Compliance"], ["1", REQ[0], "Yes"], ["2", REQ[0].upper(), "Yes"], ["3", "Reports", "Yes"],
             ["4", "The system shall integrate with the directory service used by the customer", ""]])
    assert statuses(t) == [(REQ[0], "Yes")] and t["repeats"] == 2 and t["unanswered"] == 1


def test_remarks_only_sheet_still_read():
    t = tab([["Clause", "Description of Requirement", "Bidder's Response"], ["7.1", REQ[0], "Complied. Uses SNMP and ICMP discovery."]])
    assert t["pairs"][0]["status"] == "Complied" and t["pairs"][0]["response"].startswith("Complied. Uses")


def test_workbook_gives_one_result_per_tab_and_joins_merged_answers():
    wb = Workbook()
    a = wb.active
    a.title = "CityBank"
    for row in (["No.", "Requirement", "Compliance (Yes/No)"], [1, "The system shall report on:", "Yes"], ["", "availability", None],
                ["", "utilisation", None], [2, REQ[1], "Yes"]):
        a.append(row)
    a.merge_cells("C2:C4")
    b = wb.create_sheet("Sheet1")
    b.append(["Specification", "Compliance"])
    b.append([REQ[2], "Y"])
    wb.create_sheet("Notes").append(["Nothing to import here"])
    buf = io.BytesIO()
    wb.save(buf)
    tabs = W.read_workbook(buf.getvalue(), "past.xlsx")
    assert [t["sheet"] for t in tabs] == ["CityBank", "Sheet1", "Notes"]
    assert statuses(tabs[0]) == [("The system shall report on: availability utilisation", "Yes"), (REQ[1], "Yes")]
    assert statuses(tabs[1]) == [(REQ[2], "Yes")] and tabs[2]["pairs"] == []
    assert [W.customer_from_tab(t["sheet"]) for t in tabs[:2]] == ["City Bank", ""]


def test_large_sheet():
    rows = [["No.", "Requirement", "Compliance"]] + [[str(i), f"The system shall monitor interface number {i}", "Yes"] for i in range(20000)]
    assert len(tab(rows)["pairs"]) == 20000
