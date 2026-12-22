from __future__ import annotations

import logging

from db.audit_store import AuditStore, audit_store, derive_session_outcome
from models.fsm_state import ConversationSession
from models.session_log import SessionListItem, SessionLog, SessionOutcome
from orchestrator.session_memory import SessionMemory

logger = logging.getLogger(__name__)

_memory = SessionMemory()
_audit: AuditStore = audit_store


async def get_active_sessions() -> list[SessionListItem]:
    """Return summary rows for live Redis sessions merged with persisted audit history."""
    by_id: dict[str, SessionListItem] = {}

    try:
        persisted = await _audit.list_sessions()
        for item in persisted:
            by_id[item.session_id] = item
    except Exception as exc:
        logger.warning("Failed to list persisted audit sessions: %s", exc)

    try:
        live_sessions = await _memory.list_all()
        for session in live_sessions:
            live_item = _to_list_item(session)
            existing = by_id.get(session.session_id)
            if existing is not None and existing.ended_at is not None:
                live_item = live_item.model_copy(update={"ended_at": existing.ended_at})
            by_id[session.session_id] = live_item
    except Exception as exc:
        logger.warning("Failed to list live Redis sessions: %s", exc)

    items = list(by_id.values())
    items.sort(key=lambda item: item.started_at, reverse=True)
    return items


async def get_session_detail(session_id: str) -> SessionLog | None:
    """Return full session log combining live state and persisted audit records."""
    live_session: ConversationSession | None = None
    try:
        live_session = await _memory.load(session_id)
    except Exception as exc:
        logger.warning("Failed to load live session %s from Redis: %s", session_id, exc)

    persisted_log: SessionLog | None = None
    try:
        persisted_log = await _audit.get_session_log(session_id)
    except Exception as exc:
        logger.warning("Failed to load audit log %s: %s", session_id, exc)

    if live_session is None:
        return persisted_log

    base = _to_session_log(live_session)
    if persisted_log is None:
        return base

    return base.model_copy(
        update={
            "ended_at": persisted_log.ended_at,
            "outcome": base.outcome or persisted_log.outcome,
            "consent_events": persisted_log.consent_events,
            "turns": persisted_log.turns,
            "tool_calls": persisted_log.tool_calls,
        }
    )


def _derive_outcome(s: ConversationSession) -> SessionOutcome | None:
    return derive_session_outcome(s)


def _to_list_item(s: ConversationSession) -> SessionListItem:
    return SessionListItem(
        session_id=s.session_id,
        started_at=s.started_at,
        ended_at=None,
        outcome=_derive_outcome(s),
        final_state=s.current_state,
        patient_id=s.slots.patient_id,
    )


def _to_session_log(s: ConversationSession) -> SessionLog:
    return SessionLog(
        session_id=s.session_id,
        room_name=s.room_name,
        caller_number=s.caller_number,
        patient_id=s.slots.patient_id,
        started_at=s.started_at,
        ended_at=None,
        outcome=_derive_outcome(s),
        final_state=s.current_state,
        consent_events=[],
        turns=[],
        tool_calls=[],
        phi_tags=["caller_number", "patient_id"],
    )
