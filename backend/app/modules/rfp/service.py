"""RFP processing pipeline (§8.3-8.9). Runs in the 'rfp' queue so concurrency and queue limits apply."""
import json
from difflib import SequenceMatcher

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.ai import embeddings, retrieval
from app.core.jobs import ON_END, JobContext, handler
from app.core.notify import notify
from app.core.storage import read_file
from app.models.ai import AIUsageLog
from app.models.core import Job, StoredFile
from app.models.knowledge import KnowledgeSection, SizingRule
from app.models.rfp import RFPAgentRun, RFPComplianceResponse, RFPDocument, RFPRequirement, RFPWorkspace
from app.modules.ask.sizing import apply_rules, required_inputs
from app.modules.rfp import agents as A
from app.modules.rfp import aimode, bidpack, bidrules, factrules, hwsizing, quantities, smartscan
from app.modules.rfp import playbook
from app.modules.rfp.playbook import with_playbook
from app.common.text import normalise
from app.parsing.extract import extract

WINDOW_CHARS = 40_000  # requirement extraction works section by section in windows of this size
DOC_AGENT_LIMIT = 600_000  # above this the document-level agents run per window and results are merged
FULL_RUN = ["analysis", "scope", "architecture", "risk", "pqtq", "boq", "synopsis", "prebid", "considerations"]
RFP_SECTIONS = ["specifications", "datasheets", "prerequisites", "architecture_and_deployment", "integrations",
                "licensing", "online_documentation", "hardware_requirements_and_sizing"]


def workspace_cost(db: Session, wid: int) -> float:
    return float(db.scalar(select(func.coalesce(func.sum(AIUsageLog.estimated_cost), 0))
                           .where(AIUsageLog.ref_type == "rfp_workspace", AIUsageLog.ref_id == wid)) or 0)


def _lines(doc: RFPDocument) -> list[str]:
    return [f"[{s['ref']}] {('(' + s['section'] + ') ') if s.get('section') else ''}{s['text']}" for s in doc.extracted]


def windows(docs: list[RFPDocument]) -> list[tuple[str, str]]:
    """[(file name, window text)] keeping lines whole and in order."""
    out = []
    for d in docs:
        buf, size = [], 0
        for line in _lines(d):
            if buf and size + len(line) > WINDOW_CHARS:
                out.append((d.name, "\n".join(buf)))
                buf, size = [], 0
            buf.append(line)
            size += len(line) + 1
        if buf:
            out.append((d.name, "\n".join(buf)))
    return out


def extract_documents(db: Session, ws: RFPWorkspace, ctx: JobContext, role: str = "rfp") -> list[RFPDocument]:
    docs = list(db.scalars(select(RFPDocument).where(RFPDocument.workspace_id == ws.id, RFPDocument.role == role,
                                                    RFPDocument.revision == ws.revision)))
    for i, d in enumerate(docs):
        if d.status == "Extracted":
            continue
        f = db.get(StoredFile, d.file_id)
        ex = extract(read_file(f), f.original_name)
        d.extracted = [{"ref": s.ref, "section": s.section, "text": s.text, "file": s.file or d.name} for s in ex.segments]
        d.used_ocr, d.status = ex.used_ocr, "Extracted"
        db.commit()
        ctx.progress(5 + int(10 * (i + 1) / max(1, len(docs))), f"Extracted {d.name}")
    return docs


def extract_requirements(db: Session, ws: RFPWorkspace, docs: list[RFPDocument], ctx: JobContext, job: Job) -> list[dict]:
    reqs: list[dict] = []
    wins = windows(docs)
    for i, (fname, text) in enumerate(wins):
        out = aimode.call(db, "requirement_extraction", system=A.EXTRACT_SYSTEM,
                      user=f'<document name="{fname}">\n{text}\n</document>', schema=A.EXTRACT_SCHEMA,
                      user_id=job.created_by, ref_id=ws.id, job_id=job.id)
        for r in out["requirements"]:
            if r["text"].strip():
                reqs.append({**r, "file": fname})
        ctx.progress(15 + int(25 * (i + 1) / max(1, len(wins))), f"Identified requirements in part {i + 1} of {len(wins)}")
    return reqs


MIN_RULE_REQUIREMENTS = 5  # fewer found by rules (a scanned or unusual RFP): fall back to AI extraction


def rule_requirements(docs: list[RFPDocument], rows: bool = False) -> list[dict]:
    """Requirements found by rules (table rows, shall / must sentences). No AI. rows: flag requirement_rows."""
    found: list[dict] = []
    for d in docs:
        found += smartscan.find_requirements(d.extracted or [], d.name, rows=rows)
    return found


def find_requirements(db: Session, ws: RFPWorkspace, docs: list[RFPDocument], ctx: JobContext, job: Job) -> tuple[list[dict], str]:
    found = rule_requirements(docs, rows=playbook.flag(playbook.load_playbook(db), "requirement_rows"))
    if len(found) >= MIN_RULE_REQUIREMENTS or aimode.no_ai(db, ws.id):
        return found, "rules"
    return extract_requirements(db, ws, docs, ctx, job), "ai"


def _past_match(db: Session, text: str) -> tuple[str, dict | None]:
    """The closest past submitted answer (local search model, no AI) and how close it is."""
    past = retrieval.search_submitted(db, text, top_k=3)
    best, level, best_key = None, "none", (-1, -1.0)
    rank = {"none": 0, "probable": 1, "match": 2}
    for p in past:
        ratio = smartscan.text_ratio(text, p.requirement)
        lv = smartscan.match_level(p.score, ratio)
        key = (rank[lv], max(p.score, ratio))
        if key > best_key:
            best_key, level = key, lv
            best = {"id": p.id, "pair_id": p.pair_id, "customer": p.customer, "submitted_on": p.submitted_on,
                    "product_version": p.product_version, "requirement": p.requirement, "status": p.status,
                    "response": p.response, "score": p.score, "ratio": round(ratio, 4)}
    return level, best


def smart_compliance(db: Session, ws: RFPWorkspace, reqs: list[RFPRequirement], ctx: JobContext | None = None,
                     start_pct: int = 45, end_pct: int = 80, scopes: dict[int, dict] | None = None) -> dict:
    """Scope and compliance without AI: keyword scope, then the closest past answer. Returns counts."""
    counts = {"mine": 0, "not_mine": 0, "unsure": 0, "match": 0, "probable": 0, "none": 0}
    for i, r in enumerate(reqs):
        sc = (scopes or {}).get(r.id) or smartscan.scope_of(r.text, r.category)
        level, past = ("none", None)
        if sc["scope"] != "not_mine":
            level, past = _past_match(db, r.text)
            if sc["scope"] == "unsure" and level != "none":
                sc = {**sc, "scope": "mine", "reason": f"answered in a past bid ({past['customer']})"}
        counts[sc["scope"]] += 1
        if sc["scope"] != "not_mine":
            counts[level] += 1
        _upsert_response(db, r, smartscan.answer_from_match(level, past, sc))
        if ctx and (i % 25 == 0 or i == len(reqs) - 1):
            db.commit()
            ctx.progress(start_pct + int((end_pct - start_pct) * (i + 1) / max(1, len(reqs))),
                         f"Scope and past-answer matching: {i + 1} of {len(reqs)}")
    db.commit()
    return counts


def scope_rows(db: Session, wid: int) -> list[tuple[str, str, str, dict]]:
    rows = db.execute(select(RFPRequirement, RFPComplianceResponse)
                      .outerjoin(RFPComplianceResponse, RFPComplianceResponse.requirement_id == RFPRequirement.id)
                      .where(RFPRequirement.workspace_id == wid, RFPRequirement.active.is_(True))
                      .order_by(RFPRequirement.id)).all()
    out = []
    for r, c in rows:
        d = (c.origin_detail if c else None) or {}
        sc = {"scope": d.get("scope") or "unsure", "product": d.get("product", ""), "module": d.get("module", ""),
              "reason": d.get("scope_reason", "")}
        out.append((r.number, f"{r.source_file} {r.source_ref}".strip(), r.text, sc))
    return out


def store_scope(db: Session, ws: RFPWorkspace, job_id: int | None) -> None:
    """The Scope step built by code from the keyword scope (no AI)."""
    db.add(RFPAgentRun(workspace_id=ws.id, agent_key="scope", revision=ws.revision,
                       output=smartscan.scope_matrix(scope_rows(db, ws.id)), job_id=job_id))


def _evidence_for(db: Session, req: RFPRequirement, prefix: str):
    allowed = set(db.scalars(select(KnowledgeSection.key)))
    hits = retrieval.search(db, req.text, allowed, sections=RFP_SECTIONS, top_k=5, id_prefix=f"{prefix}S")
    past = retrieval.search_submitted(db, req.text, top_k=3)
    for p in past:
        p.id = f"{prefix}{p.id}"
    return hits, past


def run_compliance(db: Session, ws: RFPWorkspace, reqs: list[RFPRequirement], ctx: JobContext, job: Job,
                   start_pct: int = 45, end_pct: int = 85) -> None:
    todo = list(reqs)
    for i in range(0, len(todo), 6):
        batch = todo[i:i + 6]
        parts, lookup = [], {}
        for r in batch:
            prefix = f"R{r.id}-"
            hits, past = _evidence_for(db, r, prefix)
            lookup[str(r.id)] = (hits, past)
            p = "\n".join(f'<source id="{x.id}" title="Past answer: {x.customer} {x.submitted_on} v{x.product_version}">'
                          f"Requirement: {x.requirement}\nStatus: {x.status}\nResponse: {x.response}</source>" for x in past)
            parts.append(f'<requirement id="{r.id}" ref="{r.source_file} {r.source_ref}">{r.text}</requirement>\n'
                         f"<sources>\n{retrieval.format_hits(hits)}\n{p}\n</sources>")
        out = aimode.call(db, "technical_compliance", system=with_playbook(db, A.COMPLIANCE_SYSTEM), user="\n\n".join(parts),
                      schema=A.COMPLIANCE_SCHEMA, user_id=job.created_by, ref_id=ws.id, job_id=job.id)
        by_id = {str(r.id): r for r in batch}
        for a in out["answers"]:
            r = by_id.get(a["requirement_id"])
            if not r:
                continue
            hits, past = lookup[str(r.id)]
            _upsert_response(db, r, answer_values(a, hits, past))
        db.commit()
        ctx.progress(start_pct + int((end_pct - start_pct) * min(1, (i + 6) / max(1, len(todo)))),
                     f"Compliance answers: {min(i + 6, len(todo))} of {len(todo)}")


def answer_values(a: dict, hits: list, past: list) -> dict:
    """Compliance answer fields from one model answer, with citations and where a reused answer came from."""
    cites = [h.citation() for h in hits if h.id in a["source_ids"]]
    reused = [x for x in past if x.id in a["source_ids"]]
    cites += [{"id": x.id, "kind": "submitted_rfp", "customer": x.customer, "submitted_on": x.submitted_on,
               "product_version": x.product_version, "pair_id": x.pair_id} for x in reused]
    origin = "submitted_rfp" if reused and not any(h.id in a["source_ids"] for h in hits) else "ai"
    return {"status": a["status"], "response": a["proposed_response"], "explanation": a["explanation"],
            "evidence": a["evidence"], "sources": cites, "validation_remarks": a["validation_remarks"], "origin": origin,
            "origin_detail": {"reused_from": [{"customer": x.customer, "date": x.submitted_on,
                                               "product_version": x.product_version} for x in reused]}}


def _upsert_response(db: Session, r: RFPRequirement, values: dict) -> None:
    resp = db.scalar(select(RFPComplianceResponse).where(RFPComplianceResponse.requirement_id == r.id))
    if resp is None:
        resp = RFPComplianceResponse(requirement_id=r.id)
        db.add(resp)
    elif resp.approved:
        return  # never overwrite an approved answer
    old = resp.origin_detail or {}
    if "origin_detail" in values and "scope" in old and "scope" not in (values["origin_detail"] or {}):
        values = {**values, "origin_detail": {**(values["origin_detail"] or {}),
                                              **{k: old[k] for k in ("scope", "scope_reason", "module", "product") if k in old}}}
    for k, v in values.items():
        setattr(resp, k, v)


def full_text(db: Session, ws: RFPWorkspace) -> list[str]:
    docs = db.scalars(select(RFPDocument).where(RFPDocument.workspace_id == ws.id, RFPDocument.role.in_(["rfp", "corrigendum"]))
                      .order_by(RFPDocument.id)).all()
    text = "\n\n".join(f'<document name="{d.name}">\n' + "\n".join(_lines(d)) + "\n</document>" for d in docs)
    if len(text) <= DOC_AGENT_LIMIT:
        return [text]
    return [f'<document name="{n}">\n{t}\n</document>' for n, t in windows(list(docs))]


KEY_PASSAGE_AGENTS = {"analysis"}  # read the key passages, not the whole RFP


def key_text(db: Session, ws: RFPWorkspace) -> str:
    docs = db.scalars(select(RFPDocument).where(RFPDocument.workspace_id == ws.id, RFPDocument.role.in_(["rfp", "corrigendum"]))
                      .order_by(RFPDocument.id)).all()
    return smartscan.key_passages([(d.name, _lines(d)) for d in docs])


def compliance_digest(db: Session, ws: RFPWorkspace, statuses: tuple[str, ...] = ()) -> str:
    """One line per requirement with its answer; statuses limits it to those answers."""
    rows = db.execute(select(RFPRequirement, RFPComplianceResponse)
                      .outerjoin(RFPComplianceResponse, RFPComplianceResponse.requirement_id == RFPRequirement.id)
                      .where(RFPRequirement.workspace_id == ws.id, RFPRequirement.active.is_(True))
                      .order_by(RFPRequirement.id)).all()
    return "\n".join(f"{r.number} [{r.source_ref}] {r.text[:300]} => {c.status if c else 'pending'}"
                     + (f" ({c.validation_remarks[:150]})" if c and c.validation_remarks else "") for r, c in rows
                     if not statuses or (c and c.status in statuses))


SCOPE_BATCH = 150  # requirements per scope call, so the matrix fits the output limit
SCOPE_SECTIONS = ["internal_presales_knowledge", "licensing", "datasheets", "specifications", "online_documentation"]


def run_scope(db: Session, ws: RFPWorkspace, job: Job) -> dict:
    """Owner and module for every active requirement, plus the scope summary. Works from the requirement list and
    compliance answers rather than the full RFP text, in batches."""
    agent_key, schema, system, _ = A.DOC_AGENTS["scope"]
    rows = db.execute(select(RFPRequirement, RFPComplianceResponse)
                      .outerjoin(RFPComplianceResponse, RFPComplianceResponse.requirement_id == RFPRequirement.id)
                      .where(RFPRequirement.workspace_id == ws.id, RFPRequirement.active.is_(True))
                      .order_by(RFPRequirement.id)).all()
    allowed = set(db.scalars(select(KnowledgeSection.key)))
    hits = retrieval.search(db, "Motadata modules product scope standard exclusions deviations partner responsibilities "
                                "what the partner supplies", allowed, sections=SCOPE_SECTIONS, top_k=10)
    knowledge = f"<knowledge>\n{retrieval.format_hits(hits)}\n</knowledge>"
    merged: dict = {}
    for i in range(0, len(rows), SCOPE_BATCH):
        listing = "\n".join(f"{r.number} | {r.category} | {r.source_file} {r.source_ref} | {' '.join(r.text.split())[:500]}"
                            f" | {c.status if c else 'pending'}" for r, c in rows[i:i + SCOPE_BATCH])
        out = aimode.call(db, agent_key, system=with_playbook(db, system), user=f'<document name="requirements">\n{listing}\n</document>\n{knowledge}',
                      schema=schema, user_id=job.created_by, ref_id=ws.id, job_id=job.id)
        bidpack.merge_outputs(merged, out)
    bidpack.finalise_scope(merged, [r.number for r, _ in rows])
    merged["citations"] = [h.citation() for h in hits]
    return merged


def _latest(db: Session, wid: int, key: str) -> dict:
    run = db.scalar(select(RFPAgentRun).where(RFPAgentRun.workspace_id == wid, RFPAgentRun.agent_key == key)
                    .order_by(RFPAgentRun.id.desc()))
    return (run.edited_output or run.output) if run else {}


def considerations_material(db: Session, ws: RFPWorkspace) -> str:
    """What the key considerations are built from: the reviewed synopsis and scope (latest versions, including the
    team's edits), risks, PQ/TQ gaps and the compliance position."""
    analysis, scope = _latest(db, ws.id, "analysis"), _latest(db, ws.id, "scope")
    risk, pqtq = _latest(db, ws.id, "risk"), _latest(db, ws.id, "pqtq")
    counts = dict(db.execute(select(RFPComplianceResponse.status, func.count())
                             .join(RFPRequirement, RFPRequirement.id == RFPComplianceResponse.requirement_id)
                             .where(RFPRequirement.workspace_id == ws.id, RFPRequirement.active.is_(True))
                             .group_by(RFPComplianceResponse.status)).all())
    weak = db.execute(select(RFPRequirement, RFPComplianceResponse)
                      .join(RFPComplianceResponse, RFPComplianceResponse.requirement_id == RFPRequirement.id)
                      .where(RFPRequirement.workspace_id == ws.id, RFPRequirement.active.is_(True),
                             RFPComplianceResponse.status.in_(["Non-Compliant", "Partially Compliant",
                                                               "Needs Product Validation"]))
                      .order_by(RFPRequirement.id).limit(80)).all()
    parts = {
        "bid_synopsis": {k: analysis.get(k) for k in ("bid_facts", "red_flags", "dates", "mandatory_conditions",
                                                      "missing_information", "submission_requirements")},
        "scope": {k: scope.get(k) for k in ("modules_in_scope", "partner_items", "customer_prerequisites", "out_of_scope",
                                            "motadata_gaps", "owner_counts")},
        "risks": risk.get("items"),
        "pq_tq_missing": [{"criterion": x.get("criterion"), "ref": x.get("ref"), "missing": x.get("missing_items")}
                          for x in pqtq.get("items") or [] if x.get("missing_items")],
        "compliance_counts": counts,
        "weak_requirements": [f"{r.number} [{r.source_ref}] {' '.join(r.text.split())[:250]} => {c.status}"
                              + (f" ({c.validation_remarks[:150]})" if c.validation_remarks else "") for r, c in weak],
    }
    return json.dumps(parts, ensure_ascii=False, default=str)


def run_considerations(db: Session, ws: RFPWorkspace, job: Job) -> dict:
    agent_key, schema, system, _ = A.DOC_AGENTS["considerations"]
    allowed = set(db.scalars(select(KnowledgeSection.key)))
    hits = retrieval.search(db, "Motadata standard deviations exclusions commercial terms partner responsibilities "
                                "OEM eligibility MAF", allowed, sections=SCOPE_SECTIONS, top_k=6)
    out = aimode.call(db, agent_key, system=with_playbook(db, system),
                  user=f"<bid_material>\n{considerations_material(db, ws)}\n</bid_material>\n"
                       f"<knowledge>\n{retrieval.format_hits(hits)}\n</knowledge>",
                  schema=schema, user_id=job.created_by, ref_id=ws.id, job_id=job.id)
    order = {"High": 0, "Medium": 1, "Low": 2}
    out["items"] = sorted(out.get("items") or [], key=lambda x: order.get(x.get("impact"), 3))
    out["citations"] = [h.citation() for h in hits]
    return out


PAST_PREBID_TOPICS = ["OEM eligibility turnover MAF certification relaxation", "penalty liquidated damages SLA cap",
                      "payment terms milestones", "quantity sizing devices licences clarification",
                      "log retention storage hardware", "specification restrictive vendor specific", "timeline go-live"]


def past_prebid_material(db: Session) -> str:
    """Queries the team raised in past bids (imported in Knowledge Hub, approved), found per common topic."""
    from app.modules.knowledge.prebid_sheet import TITLE_PREFIX
    allowed = set(db.scalars(select(KnowledgeSection.key)))
    seen, hits = set(), []
    for topic in PAST_PREBID_TOPICS:
        for h in retrieval.search(db, f"pre-bid query raised {topic}", allowed, sections=["internal_presales_knowledge"],
                                  top_k=4, id_prefix="Q"):
            if h.title.startswith(TITLE_PREFIX) and h.chunk_id not in seen:
                seen.add(h.chunk_id)
                hits.append(h)
    if not hits:
        return ""
    for i, h in enumerate(hits[:16], start=1):
        h.id = f"Q{i}"
    return (f"\n<past_prebid_queries note=\"queries Motadata and partners raised in earlier tenders, with the "
            f"authority's reply where known\">\n{retrieval.format_hits(hits[:16])}\n</past_prebid_queries>")


def rfp_segments(db: Session, ws: RFPWorkspace) -> tuple[list[dict], str]:
    """The text of the RFP and its corrigenda, and the name of the first document."""
    docs = db.scalars(select(RFPDocument).where(RFPDocument.workspace_id == ws.id, RFPDocument.role.in_(["rfp", "corrigendum"]))
                      .order_by(RFPDocument.id)).all()
    return [s for d in docs for s in d.extracted or []], docs[0].name if docs else ""


def weak_requirements(db: Session, ws: RFPWorkspace) -> tuple[dict, list[str]]:
    """(answers per status, the requirements in our scope that are not met)."""
    rows = db.execute(select(RFPRequirement, RFPComplianceResponse)
                      .join(RFPComplianceResponse, RFPComplianceResponse.requirement_id == RFPRequirement.id)
                      .where(RFPRequirement.workspace_id == ws.id, RFPRequirement.active.is_(True))
                      .order_by(RFPRequirement.id)).all()
    counts: dict[str, int] = {}
    for _r, c in rows:
        counts[c.status] = counts.get(c.status, 0) + 1
    return counts, [f"{r.number} [{r.source_ref}] {' '.join(r.text.split())}" for r, c in rows
                    if c.status in ("Non-Compliant", "Partially Compliant")]


def run_by_rules(db: Session, ws: RFPWorkspace, key: str) -> dict:
    """A review step made without AI (No AI mode)."""
    if key == "analysis":
        return factrules.read_synopsis(rfp_segments(db, ws)[0])
    if key == "considerations":
        return bidrules.considerations(_latest(db, ws.id, "analysis"), _latest(db, ws.id, "scope"), *weak_requirements(db, ws))
    if key == "prebid":
        segs, name = rfp_segments(db, ws)
        limit = min(A.PREBID_MAX, playbook.load_playbook(db).output_rules.prebid_max)
        return bidpack.finalise_prebid(bidrules.prebid(segs, document=name, limit=limit, quantities=quantities.read_quantities(segs)))
    raise aimode.Blocked()


def match_again(db: Session, ws: RFPWorkspace, ctx: JobContext | None = None, ids: list[int] | None = None) -> dict:
    """Look again in the past answers for requirements that have no confirmed answer yet. No AI. Answers that are
    approved, matched, edited by the team or written by the AI are left alone, and so is the scope."""
    q = (select(RFPRequirement, RFPComplianceResponse)
         .outerjoin(RFPComplianceResponse, RFPComplianceResponse.requirement_id == RFPRequirement.id)
         .where(RFPRequirement.workspace_id == ws.id, RFPRequirement.active.is_(True)).order_by(RFPRequirement.id))
    if ids:
        q = q.where(RFPRequirement.id.in_(ids))
    reqs, scopes = [], {}
    for r, c in db.execute(q).all():
        if c is not None:
            d = c.origin_detail or {}
            open_answer = c.status == "Needs Product Validation" and (d.get("match") == "probable" or not (c.response or "").strip())
            if c.approved or d.get("edited") or c.origin not in ("rule", "submitted_rfp") or d.get("match") == "match" or not open_answer:
                continue
            if d.get("scope"):
                scopes[r.id] = {"scope": d["scope"], "reason": d.get("scope_reason", ""), "module": d.get("module", ""),
                                "product": d.get("product", "")}
        reqs.append(r)
    counts = smart_compliance(db, ws, reqs, ctx, 5, 95, scopes=scopes)
    return {"checked": len(reqs), "match": counts["match"], "probable": counts["probable"], "none": counts["none"]}


def run_doc_agent(db: Session, ws: RFPWorkspace, key: str, job: Job) -> dict:
    if key != "scope" and aimode.no_ai(db, ws.id):
        return run_by_rules(db, ws, key)
    if key == "scope":  # built from the keyword scope of each requirement, no AI (run_scope is the AI version)
        return smartscan.scope_matrix(scope_rows(db, ws.id))
    if key == "considerations":
        return run_considerations(db, ws, job)
    agent_key, schema, system, uses_kb = A.DOC_AGENTS[key]
    parts = [key_text(db, ws)] if key in KEY_PASSAGE_AGENTS else full_text(db, ws)
    extra = ""
    if key in ("risk", "synopsis", "pqtq", "prebid", "boq"):
        # Pre-bid queries only need the requirements we cannot meet; the RFP text itself is already there.
        only = ("Non-Compliant", "Partially Compliant") if key == "prebid" else ()
        extra += f"\n<compliance_answers>\n{compliance_digest(db, ws, only)}\n</compliance_answers>"
    hits = []
    if uses_kb:
        allowed = set(db.scalars(select(KnowledgeSection.key)))
        q = {"architecture": "deployment architecture high availability prerequisites sizing",
             "pqtq": "certifications OEM support experience", "boq": "licensing model licence metrics modules"}[key]
        hits = retrieval.search(db, q, allowed, top_k=8)
        extra += f"\n<knowledge>\n{retrieval.format_hits(hits)}\n</knowledge>"
    if key == "prebid":
        extra += past_prebid_material(db)
    sys = with_playbook(db, system)
    if key == "architecture":
        names = required_inputs(list(db.scalars(select(SizingRule).where(SizingRule.active.is_(True)))))
        sys += f"\nSizing input names: {', '.join(names) or '(none configured)'}."
    if key == "prebid":
        limit = min(A.PREBID_MAX, playbook.load_playbook(db).output_rules.prebid_max)
        if limit < A.PREBID_MAX:
            sys += f"\nReturn at most {limit} queries."
    merged: dict = {}
    for part in parts:
        out = aimode.call(db, agent_key, system=sys, user=part + extra, schema=schema, user_id=job.created_by,
                      ref_id=ws.id, job_id=job.id)
        bidpack.merge_outputs(merged, out)
    if key == "analysis":
        bidpack.finalise_analysis(merged)
    if key == "prebid":
        bidpack.finalise_prebid(merged)
    if key == "architecture":
        inputs = {i["name"]: i["value"] for i in merged.get("sizing_inputs", [])}
        products = ws.products or ["ObserveOps"]
        merged["sizing"] = [{"product": p, **_sizing(db, p, inputs)} for p in products]
        merged["motadata_sizing"] = hwsizing.compute(merged.get("motadata_inputs", []), ws.products or ["ObserveOps", "ServiceOps"])
        merged["citations"] = [h.citation() for h in hits if h.id in merged.get("source_ids", [])]
    return merged


def _sizing(db: Session, product: str, inputs: dict) -> dict:
    res = apply_rules(db, product, inputs)
    return {"status": res.status, "rows": res.rows, "missing": res.missing, "out_of_range": res.out_of_range}


def store_agent_run(db: Session, ws: RFPWorkspace, key: str, output: dict, job: Job) -> None:
    db.add(RFPAgentRun(workspace_id=ws.id, agent_key=key, revision=ws.revision, output=output, job_id=job.id))


def renumber(db: Session, ws: RFPWorkspace) -> None:
    for i, r in enumerate(db.scalars(select(RFPRequirement).where(RFPRequirement.workspace_id == ws.id)
                                     .order_by(RFPRequirement.id)), start=1):
        if not r.number:
            r.number = f"R{i:03d}"


def embed_requirements(db: Session, reqs: list[RFPRequirement]) -> None:
    cfg = embeddings.active_config(db)
    if not cfg:
        return
    for i in range(0, len(reqs), 64):
        batch = reqs[i:i + 64]
        for r, v in zip(batch, embeddings.embed(cfg, [r.text for r in batch])):
            r.embedding = v


@handler("rfp.process")
def process(db: Session, job: Job, ctx: JobContext) -> dict:
    ws = db.get(RFPWorkspace, job.payload["workspace_id"])
    ws.status = "Processing"
    db.commit()
    docs = extract_documents(db, ws, ctx)
    found, method = find_requirements(db, ws, docs, ctx, job)
    db.execute(delete(RFPRequirement).where(RFPRequirement.workspace_id == ws.id, RFPRequirement.revision == ws.revision))
    new = []
    for i, r in enumerate(found, start=1):
        req = RFPRequirement(workspace_id=ws.id, number=f"R{i:03d}", text=r["text"], category=r["category"],
                             source_file=r["file"], source_ref=r["ref"], revision=ws.revision)
        db.add(req)
        new.append(req)
    db.flush()
    embed_requirements(db, new)
    db.commit()
    if not new and aimode.no_ai(db, ws.id):
        raise ValueError("The rules found no requirements in this RFP. It may be a poor scan. Switch it to AI mode and analyse it again.")
    ctx.progress(42, f"{len(new)} requirements identified ({'by rules' if method == 'rules' else 'by AI'})")
    counts = smart_compliance(db, ws, new, ctx)  # scope and past answers: no AI
    store_scope(db, ws, job.id)
    from app.modules.rfp import stages
    stages.reset_state(db, ws.id)  # fresh analysis: every review step starts again
    # Only the synopsis runs now, on the key passages. Other steps are generated on demand from the Bid workflow.
    ctx.progress(85, f"Running {A.DOC_AGENT_LABELS['analysis']} on the key passages")
    synopsis_error = ""
    try:
        store_agent_run(db, ws, "analysis", run_doc_agent(db, ws, "analysis", job), job)
    except Exception as e:  # requirements, scope and compliance are kept; the synopsis can be generated again
        db.rollback()
        ws = db.get(RFPWorkspace, ws.id)
        synopsis_error = str(e).split("\n")[0][:300]
    ws.status = "Awaiting Review"
    db.commit()
    if job.created_by:
        notify(db, job.created_by, "rfp_done", f"RFP analysis ready: {ws.name}",
               f"{len(new)} requirements, {counts['mine']} in Motadata scope ({counts['match']} matched past answers, "
               f"{counts['probable']} probable, {counts['none']} to answer), {counts['unsure']} unsure. "
               + (f"Synopsis failed ({synopsis_error}); press Generate on the Synopsis step. " if synopsis_error else "")
               + f"Estimated cost {workspace_cost(db, ws.id):.2f}.", f"/rfp/{ws.id}")
    return {"requirements": len(new), "method": method, **counts, "synopsis_error": synopsis_error}


@handler("rfp.agent")
def rerun_agent(db: Session, job: Job, ctx: JobContext) -> dict:
    ws = db.get(RFPWorkspace, job.payload["workspace_id"])
    key = job.payload["agent"]
    if key == "match" or (key == "compliance" and aimode.no_ai(db, ws.id)):
        out = match_again(db, ws, ctx, job.payload.get("requirement_ids"))
        store_scope(db, ws, job.id)  # a past answer can settle an unsure scope
        db.commit()
        ctx.progress(100, f"{out['checked']} open requirement(s) checked: {out['match']} matched, {out['probable']} probable, {out['none']} not found")
        return {"agent": "match", **out}
    if key == "compliance":
        ids = job.payload.get("requirement_ids")
        q = select(RFPRequirement).where(RFPRequirement.workspace_id == ws.id, RFPRequirement.active.is_(True))
        if ids:
            q = q.where(RFPRequirement.id.in_(ids))
        run_compliance(db, ws, list(db.scalars(q)), ctx, job, 5, 95)
    else:
        store_agent_run(db, ws, key, run_doc_agent(db, ws, key, job), job)
        from app.modules.rfp import stages, workflow
        if key in workflow.STAGE_OF_AGENT:
            stage = workflow.STAGE_OF_AGENT[key]
            stages.changed(db, ws, stage, f"{workflow.BY_KEY[stage]['label']} was regenerated")
    db.commit()
    return {"agent": key}


@handler("rfp.corrigendum")
def corrigendum(db: Session, job: Job, ctx: JobContext) -> dict:
    """Show added, changed and removed requirements; keep approved answers for unchanged ones; re-run agents only for changes."""
    ws = db.get(RFPWorkspace, job.payload["workspace_id"])
    mode = job.payload.get("mode", "corrigendum")
    ws.status = "Processing"
    db.commit()
    role = "rfp" if mode == "revised" else "corrigendum"
    docs = extract_documents(db, ws, ctx, role=role)
    existing = list(db.scalars(select(RFPRequirement).where(RFPRequirement.workspace_id == ws.id, RFPRequirement.active.is_(True))))
    changed_reqs: list[RFPRequirement] = []
    next_no = (db.scalar(select(func.count()).select_from(RFPRequirement).where(RFPRequirement.workspace_id == ws.id)) or 0) + 1
    for r in existing:
        r.change = ""
    by_rules = mode != "revised" and aimode.no_ai(db, ws.id)  # cannot tell which requirements a corrigendum removes
    if mode == "revised" or by_rules:
        found, _method = find_requirements(db, ws, docs, ctx, job)
        unmatched = {r.id: r for r in existing}
        for f in found:
            nf = normalise(f["text"])
            best, score = None, 0.0
            for r in unmatched.values():
                s = SequenceMatcher(None, nf, normalise(r.text)).ratio()
                if s > score:
                    best, score = r, s
            if best and score >= 0.97:
                unmatched.pop(best.id)
                best.source_ref, best.revision = f["ref"], ws.revision
            elif best and score >= 0.75:
                unmatched.pop(best.id)
                best.text, best.change, best.source_ref, best.revision = f["text"], "changed", f["ref"], ws.revision
                changed_reqs.append(best)
            else:
                nr = RFPRequirement(workspace_id=ws.id, number=f"R{next_no:03d}", text=f["text"], category=f["category"],
                                    source_file=f["file"], source_ref=f["ref"], revision=ws.revision, change="added")
                next_no += 1
                db.add(nr)
                changed_reqs.append(nr)
        for r in ([] if by_rules else unmatched.values()):
            r.change, r.active = "removed", False
    else:
        listing = "\n".join(f"{r.number}: {r.text[:400]}" for r in existing)
        by_no = {r.number: r for r in existing}
        for fname, text in windows(docs):
            out = aimode.call(db, "requirement_extraction", system=A.CORRIGENDUM_SYSTEM,
                          user=f"<requirements>\n{listing}\n</requirements>\n<document name=\"{fname}\">\n{text}\n</document>",
                          schema=A.CORRIGENDUM_SCHEMA, user_id=job.created_by, ref_id=ws.id, job_id=job.id)
            for ch in out["changes"]:
                target = by_no.get(ch["original_number"])
                if ch["action"] == "added":
                    nr = RFPRequirement(workspace_id=ws.id, number=f"R{next_no:03d}", text=ch["text"], category=ch["category"] or "Technical",
                                        source_file=fname, source_ref=ch["ref"], revision=ws.revision, change="added")
                    next_no += 1
                    db.add(nr)
                    changed_reqs.append(nr)
                elif target and ch["action"] == "changed":
                    target.text, target.change, target.source_ref, target.revision = ch["text"], "changed", ch["ref"], ws.revision
                    changed_reqs.append(target)
                elif target and ch["action"] == "removed":
                    target.change, target.active = "removed", False
    db.flush()
    for r in changed_reqs:
        resp = db.scalar(select(RFPComplianceResponse).where(RFPComplianceResponse.requirement_id == r.id))
        if resp:
            resp.approved = False  # the requirement changed, so its answer needs review again
    embed_requirements(db, changed_reqs)
    db.commit()
    smart_compliance(db, ws, changed_reqs, ctx, 50, 80)
    store_scope(db, ws, job.id)
    store_agent_run(db, ws, "analysis", run_doc_agent(db, ws, "analysis", job), job)
    db.commit()
    from app.modules.rfp import stages
    why = f"{'Revised RFP' if mode == 'revised' else 'Corrigendum'} processed (revision {ws.revision})"
    stages.flag(db, ws.id, ["synopsis", "scope", "considerations", "prebid"], why)
    stages.changed(db, ws, "synopsis", why)
    ws.status = "Awaiting Review"
    db.commit()
    if job.created_by:
        notify(db, job.created_by, "rfp_done", f"Corrigendum processed: {ws.name}", f"{len(changed_reqs)} requirements changed.", f"/rfp/{ws.id}")
    return {"changed": len(changed_reqs)}


def _rfp_failed(db: Session, job: Job, status: str) -> None:
    ws = db.get(RFPWorkspace, job.payload.get("workspace_id"))
    if ws:
        if job.kind != "rfp.agent":  # one optional step failed: the analysis and the other steps still stand
            ws.status = "Failed" if status == "Failed" else "Cancelled"
        if job.created_by:
            notify(db, job.created_by, "rfp_failed", f"RFP job {status.lower()}: {ws.name}",
                   (job.error or "").split("\n")[0][:300], f"/rfp/{ws.id}")


for _k in ("rfp.process", "rfp.corrigendum", "rfp.agent"):
    ON_END[_k] = _rfp_failed
