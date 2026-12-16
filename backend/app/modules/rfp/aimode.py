"""AI mode and No AI mode, per RFP workspace (flag no_ai_mode).

ai     the steps run as before: rules where they are enough, Claude for the rest.
no_ai  every step runs by rules and past answers. call() is the only way the RFP module reaches the AI, and it refuses
       in this mode, so nothing can be charged by accident.

Stored without a migration as an RFPAgentRun row with agent_key "ai_mode"; the latest row counts.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import client as ai
from app.models.rfp import RFPAgentRun, RFPWorkspace
from app.modules.rfp import playbook

KEY = "ai_mode"
AI, NO_AI = "ai", "no_ai"
MODES = (AI, NO_AI)
RULE_STEPS = {"analysis", "scope", "considerations", "prebid", "compliance", "match"}  # available in No AI mode
BLOCKED = "This RFP is in No AI mode, so paid AI is blocked. Switch it to AI mode to use this."


class Blocked(ai.AIDisabled):
    def __init__(self) -> None:
        super().__init__(BLOCKED)


def available(db: Session) -> bool:
    return playbook.flag(playbook.load_playbook(db), "no_ai_mode")


def get(db: Session, wid: int) -> str:
    if not available(db):
        return AI
    run = db.scalar(select(RFPAgentRun).where(RFPAgentRun.workspace_id == wid, RFPAgentRun.agent_key == KEY)
                    .order_by(RFPAgentRun.id.desc()))
    mode = (run.output or {}).get("mode") if run else AI
    return mode if mode in MODES else AI


def no_ai(db: Session, wid: int) -> bool:
    return get(db, wid) == NO_AI


def put(db: Session, ws: RFPWorkspace, mode: str, by: str) -> None:
    """The caller commits."""
    if mode not in MODES:
        raise ValueError("Choose ai or no_ai")
    db.add(RFPAgentRun(workspace_id=ws.id, agent_key=KEY, revision=ws.revision, output={"mode": mode, "by": by}))


def call(db: Session, agent_key: str, *, ref_id: int, **kw):
    """app.ai.client.call for an RFP workspace, refused in No AI mode."""
    if no_ai(db, ref_id):
        raise Blocked()
    return ai.call(db, agent_key, ref_type="rfp_workspace", ref_id=ref_id, **kw)
