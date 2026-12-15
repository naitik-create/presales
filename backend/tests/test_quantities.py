"""Quantities read from the RFP text (app.modules.rfp.quantities). Synthetic text only; no AI or database."""
from app.modules.rfp import bidparams, quantities as Q


def page(text, ref="p.1"):
    return {"ref": ref, "text": text}


def row(*cells, ref="BoQ!R2"):
    return {"ref": ref, "text": " | ".join(cells), "cells": list(cells)}


def values(*segments):
    return {i["name"]: i["value"] for i in Q.read_quantities(list(segments))["inputs"]}


ITSM = page("Request for Proposal for IT Service Management (ITSM) and Asset Management for 05 (five) years")
TABLE = page("Description Requirement\nHow many helpdesk technicians needs access? 8 users\nEndpoint MFA add on For 2500 machines\n"
             "No. of Domain users need access to the portal 2500 users\nIT Technician for ITSM tool 60 users\nNodes 3500\n"
             "All the solutions should be deployed in the DC/DR setup.\nThe system shall run in high availability at DC.", "p.9")


def test_flowed_table_on_a_service_desk_tender():
    out = Q.read_quantities([ITSM, TABLE])
    got = {i["name"]: (i["value"], i["ref"]) for i in out["inputs"]}
    # 2500 belongs to the row above the technicians; nodes are assets on this kind of tender
    assert got == {"technicians": (60, "p.9"), "assets": (3500, "p.9"), "dr": (1, "p.9"), "ha": (1, "p.9")}
    assert out["product_line"] == "serviceops"
    assert next(i for i in out["inputs"] if i["name"] == "technicians")["note"] == "IT Technician for ITSM tool 60 users"
    notes = " ".join(out["notes"])
    assert "also gives 8 for technicians" in notes and "2500 users" in notes and "2500 endpoints" in notes and "taken as assets" in notes


def test_monitoring_tender_adds_up_the_device_rows():
    rows = [row("1", "Routers", "120"), row("2", "Switches", "1,400 Nos."), row("3", "Physical servers", "80"), row("4", "Firewalls", "10")]
    out = Q.read_quantities([page("RFP for Network Management System (NMS)"), *rows])
    assert {i["name"]: i["value"] for i in out["inputs"]} == {"devices": 1610}
    assert out["product_line"] == "aiops" and any("counted twice" in n for n in out["notes"])


def test_stated_total_wins_over_parts():
    assert values(page("The NMS shall monitor 900 devices from day one."), row("Routers", "120"))["devices"] == 900


def test_numbers_that_are_not_quantities():
    for text in ("The bidder should have experience of 3 projects with 5000 devices.", "The NMS should support 3000+ devices from 150 vendors.",
                 "The solution should be scalable to 10000 nodes.", "Page 9 of 59", "The technicians shall respond within 4 hours",
                 "Nodes 2024", "Minimum of 50,000 assets during the last 3 years in a public sector undertaking",
                 "Devices shall be replaced within 30 days"):
        assert values(page(text)) == {}, text
    assert values(row("3", "APM shall map the application topology")) == {}  # a serial number


def test_log_flow_and_patch_figures():
    got = values(page("The solution shall handle 5000 EPS and 200 GB per day of logs.\nPatch management for 1,200 endpoints is required."))
    assert got["log_eps"] == 5000 and got["log_gb_per_day"] == 200 and got["endpoints"] == 1200


def test_optional_high_availability_is_not_assumed():
    assert "ha" not in values(page("The solution should support flexible options including high availability."))


def test_prefill_uses_the_figures_and_keeps_agent_figures_first():
    found = Q.read_quantities([ITSM, TABLE])
    scope = {"modules_in_scope": [{"product": "ObserveOps"}, {"product": "ServiceOps"}]}
    out = bidparams.prefill(customer="A", products=[], analysis={}, scope=scope, sizing_inputs=[], found=found)
    p, src = out["params"], out["sources"]
    assert (p["technicians"], p["assets"], p["monitoring_nodes"]) == (60, 3500, 0)
    assert p["architecture"] == "ha_dr" and p["product_line"] == "serviceops"
    assert src["technicians"] == "RFP p.9" and src["product_line"] == "RFP title"
    assert out["notes"] and not bidparams.warnings(p)
    assert bidparams.compute_sizing(p, out["sizing_inputs"])["status"] == "ok"
    agent = [{"name": "technicians", "value": 75, "ref": "p.40", "note": ""}]
    assert bidparams.prefill(customer="A", products=[], analysis={}, scope=scope, sizing_inputs=agent,
                             found=found)["params"]["technicians"] == 75
    off = bidparams.prefill(customer="A", products=[], analysis={}, scope=scope, sizing_inputs=[])
    assert off["params"]["technicians"] == 0 and off["params"]["product_line"] == "combined"
