"""Bid Playbook: the bid team's standing facts and rules (OEM stance, qualification limits, capability gaps,
mandatory notes, output rules). Stored as one JSON value in system_settings["bid_playbook"]; no migration.

render_prefix() turns it into a compact block that is put in front of the RFP agents' system prompts when the
feature flag playbook_prompts is on. Contact details are never sent to the AI.
"""
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from app.core.settings_store import get_setting, set_setting

SETTING_KEY = "bid_playbook"
PREFIX_BUDGET = 6000  # characters (about 1,500 tokens)
PLACEHOLDER = "REPLACE WITH"
DEFAULT_FLAGS = {"playbook_prompts": False, "section_scope": False, "evidence_compliance": False,
                 "regex_synopsis": False, "requirement_rows": False, "compliance_workbook": False,
                 "boq_from_rfp": False, "no_ai_mode": False,
                 "delete_workspaces": False}
NO_EVIDENCE_STATUS = "Needs Product Validation"


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Contact(_M):
    name: str = ""
    email: str = ""
    phone: str = ""


class Entity(_M):
    legal_name: str = ""
    brand: str = ""
    stance: str = ""
    primary_contact: Contact = Contact()


class OemPQ(_M):
    turnover_cr: Optional[float] = Field(None, ge=0)
    turnover_note: str = ""
    direct_orders: Optional[bool] = None
    direct_orders_note: str = ""
    make_in_india: Optional[bool] = None
    certifications_held: List[str] = []
    certifications_not_held: List[str] = []
    replacements: Dict[str, str] = {}


class Reference(_M):
    customer: str = Field(min_length=1)
    vertical: str = ""
    product: str = ""
    status: str = ""
    note: str = ""


class CapabilityGap(_M):
    id: str = Field(min_length=1)
    product: str = ""
    keywords: List[str] = Field(min_length=1)
    position: str = Field(min_length=1)
    action: Literal["block_auto_complied", "flag_only"] = "block_auto_complied"


class Confirmed(_M):
    product: str = Field(min_length=1)
    items: List[str] = Field(min_length=1)
    source: str = ""


class MandatoryNote(_M):
    id: str = Field(min_length=1)
    applies_to: List[str] = []
    text: str = Field(min_length=1)
    bold: bool = False


class OutputRules(_M):
    no_pricing: Literal[True] = True  # cannot be switched off
    undocumented_status: str = "OEM Confirmation Required"
    doc_sources: List[str] = ["docs.motadata.com"]
    prebid_max: int = Field(10, ge=1, le=10)
    prebid_only_on_request: bool = True
    prebid_default_columns: List[str] = ["Sr", "Clause", "Existing", "Amendment", "Justification"]


class Cost(_M):
    per_rfp_token_cap: Optional[int] = Field(None, ge=1)


class Playbook(_M):
    as_of: str = ""
    entity: Entity = Entity()
    oem_pq: OemPQ = OemPQ()
    references: List[Reference] = []
    capability_gaps: List[CapabilityGap] = []
    confirmed_capabilities: List[Confirmed] = []
    licensing_rules: List[str] = []
    mandatory_notes: List[MandatoryNote] = []
    output_rules: OutputRules = OutputRules()
    competitor_terms: List[str] = []
    cost: Cost = Cost()
    feature_flags: Dict[str, bool] = {}
    min_product_version: Optional[str] = None


def _clean(data: dict) -> dict:
    """Drop comment keys such as "_note" and fill in the default flags."""
    data = {k: v for k, v in (data or {}).items() if not str(k).startswith("_")}
    flags = data.get("feature_flags")
    data["feature_flags"] = {**DEFAULT_FLAGS, **(flags if isinstance(flags, dict) else {})}
    return data


def validate(data) -> tuple:
    """(Playbook or None, errors [{path, message}])."""
    if not isinstance(data, dict):
        return None, [{"path": "", "message": "The playbook must be a JSON object"}]
    try:
        return Playbook.model_validate(_clean(data)), []
    except ValidationError as e:
        return None, [{"path": ".".join(str(p) for p in err["loc"]), "message": err["msg"]} for err in e.errors()]


DEFAULTS = Playbook.model_validate(_clean({}))


def warnings(pb: Playbook) -> list:
    out = [f"Mandatory note '{n.id}' still has placeholder text; it is left out of AI prompts until replaced."
           for n in pb.mandatory_notes if PLACEHOLDER in n.text.upper()]
    if not pb.capability_gaps:
        out.append("No capability gaps: past answers can be reused as Compliant without a gap check.")
    return out


def load_playbook(db: Session) -> Playbook:
    pb, errors = validate(get_setting(db, SETTING_KEY) or {})
    return pb if pb is not None and not errors else DEFAULTS


def is_saved(db: Session) -> bool:
    return bool(get_setting(db, SETTING_KEY))


def save_playbook(db: Session, data) -> Playbook:
    """Validate and store. Raises ValueError(errors) when invalid. The caller commits."""
    pb, errors = validate(data)
    if errors:
        raise ValueError(errors)
    set_setting(db, SETTING_KEY, pb.model_dump(mode="json"))
    return pb


def flag(pb: Playbook, name: str) -> bool:
    return bool(pb.feature_flags.get(name, DEFAULT_FLAGS.get(name, False)))


# ---------- prompt prefix ----------
def _sections(pb: Playbook) -> list:
    """[(heading, [lines])] in priority order: the last sections are trimmed first."""
    o = pb.output_rules
    rules = [
        "Never state, estimate or ask for prices, rates or costs in any output; the BoQ is always unpriced.",
        f"Without evidence (a past answer or a {', '.join(o.doc_sources) or 'documentation'} source), use status "
        f"'{NO_EVIDENCE_STATUS}' (the bid team calls it '{o.undocumented_status}'); never assume compliance.",
        f"Pre-bid queries: at most {o.prebid_max}"
        + (", only when the user asks" if o.prebid_only_on_request else "")
        + f"; use the tender's own format, else the columns {' / '.join(o.prebid_default_columns)}.",
    ]
    if pb.entity.stance:
        rules.insert(0, f"{pb.entity.brand or 'We'} ({pb.entity.legal_name or 'the OEM'}): {pb.entity.stance}")
    gaps = [f"[{g.product or 'All'}] {', '.join(g.keywords)}: {g.position}"
            + (" Never mark these Compliant from a past answer." if g.action == "block_auto_complied" else "")
            for g in pb.capability_gaps]
    notes = [n.text for n in pb.mandatory_notes if PLACEHOLDER not in n.text.upper()]
    q = pb.oem_pq
    pq = []
    if q.turnover_cr is not None:
        pq.append(f"OEM turnover is about INR {q.turnover_cr:g} crore. {q.turnover_note}".strip())
    if q.direct_orders is False:
        pq.append(f"The OEM has no direct orders. {q.direct_orders_note}".strip())
    if q.make_in_india is not None:
        pq.append(f"Make in India: {'yes' if q.make_in_india else 'no'}.")
    if q.certifications_held:
        pq.append("Certifications held: " + "; ".join(q.certifications_held) + ".")
    for c in q.certifications_not_held:
        pq.append(f"Not held: {c}." + (f" {q.replacements[c]}" if c in q.replacements else ""))
    confirmed = [f"{c.product}: {'; '.join(c.items)}" + (f" ({c.source})" if c.source else "")
                 for c in pb.confirmed_capabilities]
    refs = [f"{r.customer}" + (f" ({r.vertical})" if r.vertical else "") + (f": {r.product}" if r.product else "")
            + (f" [{r.status}]" if r.status else "") for r in pb.references]
    return [
        ("Rules", rules),
        ("Capability gaps (state the position; do not claim these)", gaps),
        ("Mandatory notes for BoQ, SOW, sizing and proposal outputs", notes),
        ("OEM qualification facts", pq),
        ("Licensing rules", list(pb.licensing_rules)),
        ("Capabilities confirmed by product management", confirmed),
        ("Reference customers", refs),
    ]


def _render(sections: list) -> str:
    body = "\n".join(f"{h}:\n" + "\n".join(f"- {line}" for line in lines) for h, lines in sections if lines)
    return ("<bid_playbook>\nStanding facts and rules from the Motadata bid team. Follow them in every answer.\n"
            f"{body}\n</bid_playbook>")


def render_prefix(pb: Playbook, budget_chars: int = PREFIX_BUDGET) -> str:
    """Compact text for AI system prompts, at most budget_chars. Lowest-priority lines are dropped first;
    the Rules section is never trimmed. Contact details are never included."""
    sections = [(h, list(lines)) for h, lines in _sections(pb)]
    text = _render(sections)
    i = len(sections) - 1
    while len(text) > budget_chars and i > 0:
        if sections[i][1]:
            sections[i][1].pop()
            text = _render(sections)
        else:
            i -= 1
    return text


def with_playbook(db: Session, system: str) -> str:
    """The system prompt with the playbook in front, when the playbook_prompts flag is on."""
    pb = load_playbook(db)
    if not flag(pb, "playbook_prompts"):
        return system
    return render_prefix(pb) + "\n\n" + system
