"""Bid playbook: validation, defaults, prompt prefix (app.modules.rfp.playbook). Synthetic values only; no AI calls."""
import pytest

from app.modules.rfp import playbook as P


def _sample(**over) -> dict:
    data = {
        "_note": "comment keys are ignored",
        "as_of": "2026-01",
        "entity": {"legal_name": "Example OEM Ltd", "brand": "ExampleBrand", "stance": "OEM only; never bids directly.",
                   "primary_contact": {"name": "Test Person", "email": "test.person@example.com", "phone": "+00 0000 0000"}},
        "oem_pq": {"turnover_cr": 12, "turnover_note": "Higher thresholds need a query.", "direct_orders": False,
                   "certifications_held": ["Cert A"], "certifications_not_held": ["Cert B"],
                   "replacements": {"Cert B": "Offer Cert A instead."}},
        "references": [{"customer": "Customer One", "vertical": "BFSI", "product": "NMS", "status": "live"}],
        "capability_gaps": [{"id": "gap_x", "product": "ProductX", "keywords": ["feature x", "x mode"],
                             "position": "Feature X is not available.", "action": "block_auto_complied"}],
        "confirmed_capabilities": [{"product": "ProductX", "items": ["Thing one"], "source": "PM, Jan"}],
        "licensing_rules": ["Rule one."],
        "mandatory_notes": [{"id": "n1", "applies_to": ["boq"], "text": "Delivered as packages."},
                            {"id": "n2", "applies_to": ["boq"], "text": "REPLACE WITH EXACT TEXT later."}],
        "output_rules": {"prebid_max": 8},
        "feature_flags": {"playbook_prompts": True},
    }
    data.update(over)
    return data


def test_valid_sample_and_comment_keys_ignored():
    pb, errors = P.validate(_sample())
    assert errors == [] and pb is not None
    assert pb.output_rules.prebid_max == 8
    assert pb.output_rules.prebid_default_columns == ["Sr", "Clause", "Existing", "Amendment", "Justification"]


@pytest.mark.parametrize("bad, path", [
    ({"capability_gaps": [{"id": "g", "keywords": [], "position": "p"}]}, "capability_gaps.0.keywords"),
    ({"capability_gaps": [{"id": "g", "keywords": ["k"], "position": "p", "action": "ignore"}]}, "capability_gaps.0.action"),
    ({"oem_pq": {"turnover_cr": "fifty"}}, "oem_pq.turnover_cr"),
    ({"output_rules": {"no_pricing": False}}, "output_rules.no_pricing"),
    ({"output_rules": {"prebid_max": 25}}, "output_rules.prebid_max"),
    ({"refrences": []}, "refrences"),  # typo in a section name
])
def test_validation_errors_name_the_path(bad, path):
    pb, errors = P.validate(bad)
    assert pb is None
    assert any(e["path"] == path for e in errors), errors


def test_not_an_object():
    assert P.validate(["x"])[1][0]["message"] == "The playbook must be a JSON object"


def test_defaults_fill_missing_sections_and_flags():
    pb, errors = P.validate({"licensing_rules": ["Only rule."]})
    assert errors == []
    assert pb.output_rules.no_pricing is True and pb.output_rules.prebid_max == 10
    assert pb.feature_flags == P.DEFAULT_FLAGS
    assert P.flag(pb, "playbook_prompts") is False
    pb2, _ = P.validate({"feature_flags": {"section_scope": True}})
    assert pb2.feature_flags["section_scope"] is True and pb2.feature_flags["playbook_prompts"] is False
    assert P.DEFAULTS.capability_gaps == [] and P.flag(P.DEFAULTS, "playbook_prompts") is False


def test_prefix_content_and_privacy():
    pb, _ = P.validate(_sample())
    text = P.render_prefix(pb)
    assert text.startswith("<bid_playbook>") and text.endswith("</bid_playbook>")
    assert "Feature X is not available." in text and "Never mark these Compliant" in text
    assert "Needs Product Validation" in text and "Never state, estimate or ask for prices" in text
    assert "at most 8" in text and "Delivered as packages." in text
    assert "Not held: Cert B. Offer Cert A instead." in text and "INR 12 crore" in text
    for private in ("Test Person", "test.person@example.com", "0000 0000"):
        assert private not in text
    assert "REPLACE WITH" not in text  # placeholder notes are left out


def test_prefix_respects_budget_and_keeps_gaps_and_rules():
    many_refs = [{"customer": f"Customer {i}", "vertical": "Govt", "product": "Product " * 5} for i in range(300)]
    pb, _ = P.validate(_sample(references=many_refs))
    full = P.render_prefix(pb, budget_chars=10**6)
    small = P.render_prefix(pb, budget_chars=3000)
    assert len(full) > 3000 >= len(small)
    assert "Feature X is not available." in small and "Never state, estimate or ask for prices" in small
    assert "Customer 299" not in small  # references are trimmed first
    assert len(P.render_prefix(pb)) <= P.PREFIX_BUDGET


def test_warnings():
    pb, _ = P.validate(_sample())
    assert any("'n2'" in w for w in P.warnings(pb))
    assert any("No capability gaps" in w for w in P.warnings(P.DEFAULTS))


def test_with_playbook_follows_flag(monkeypatch):
    on, _ = P.validate(_sample())
    off, _ = P.validate(_sample(feature_flags={"playbook_prompts": False}))
    monkeypatch.setattr(P, "load_playbook", lambda db: off)
    assert P.with_playbook(None, "SYSTEM") == "SYSTEM"
    monkeypatch.setattr(P, "load_playbook", lambda db: on)
    out = P.with_playbook(None, "SYSTEM")
    assert out.startswith("<bid_playbook>") and out.endswith("\n\nSYSTEM")


# ---------- API (needs the test database; runs in CI) ----------
def test_playbook_api_roundtrip_and_permissions(client, clean_db):
    from tests.conftest import HEADERS, login
    login(client, "admin", clean_db)
    r = client.get("/api/rfp/playbook")
    assert r.status_code == 200 and r.json()["saved"] is False and r.json()["prompts_on"] is False

    bad = client.post("/api/rfp/playbook/validate", headers=HEADERS, json={"output_rules": {"prebid_max": 50}})
    assert bad.status_code == 200 and bad.json()["ok"] is False
    assert bad.json()["errors"][0]["path"] == "output_rules.prebid_max"
    assert client.put("/api/rfp/playbook", headers=HEADERS, json={"output_rules": {"prebid_max": 50}}).status_code == 422

    r = client.put("/api/rfp/playbook", headers=HEADERS, json=_sample())
    assert r.status_code == 200, r.text
    got = client.get("/api/rfp/playbook").json()
    assert got["saved"] is True and got["prompts_on"] is True
    assert got["playbook"]["capability_gaps"][0]["id"] == "gap_x"
    assert "test.person@example.com" not in got["prefix"] and got["prefix_chars"] <= got["budget_chars"]

    roles = {x["name"]: x["id"] for x in client.get("/api/admin/roles").json()}
    pw = client.post("/api/admin/users", headers=HEADERS, json={"username": "eng", "full_name": "Eng",
                                                                "role_ids": [roles["Presales Engineer"]]}).json()["temporary_password"]
    client.post("/api/auth/logout", headers=HEADERS)
    login(client, "eng", pw)
    assert client.get("/api/rfp/playbook").status_code == 200  # rfp.view
    assert client.put("/api/rfp/playbook", headers=HEADERS, json=_sample()).status_code == 403  # needs rfp.approve
