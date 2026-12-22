from __future__ import annotations

import json
import logging

from sqlalchemy import Integer, String, Text, select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from config import settings
from db.catalog import resolve_location, resolve_provider
from models.analytics import AnalyticsSummary, ToolMetric
from models.appointment import AppointmentStatus, BookingConfirmation
from models.fsm_state import ConversationSession, FSMState
from models.session_log import (
    ConsentEvent,
    ConsentType,
    ConsentValue,
    SessionListItem,
    SessionLog,
    SessionOutcome,
    ToolCallLog,
    TurnLog,
)
from utils.time import utc_now_iso

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


class SessionRecordORM(Base):
    __tablename__ = "audit_sessions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    room_name: Mapped[str] = mapped_column(String(128))
    caller_number: Mapped[str] = mapped_column(String(64))
    patient_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[str] = mapped_column(String(64))
    ended_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    final_state: Mapped[str] = mapped_column(String(32))
    appointment_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    booking_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    confirmation_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    selected_slot_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    location_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    visit_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason_for_visit: Mapped[str | None] = mapped_column(Text, nullable=True)
    slot_start: Mapped[str | None] = mapped_column(String(64), nullable=True)
    slot_end: Mapped[str | None] = mapped_column(String(64), nullable=True)
    insurer_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    insurance_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    phi_tags_json: Mapped[str] = mapped_column(
        Text, default='["caller_number", "patient_id"]'
    )


class TurnLogORM(Base):
    """Append-only conversation turn audit table."""

    __tablename__ = "audit_turns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    n: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(32))
    agent_text: Mapped[str] = mapped_column(Text)
    caller_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[str] = mapped_column(String(64))


class ToolCallLogORM(Base):
    """Append-only external/domain tool call audit table."""

    __tablename__ = "audit_tool_calls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    tool: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32))
    latency_ms: Mapped[int] = mapped_column(Integer)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(64))


class ConsentEventORM(Base):
    """Append-only immutable verbal consent audit table."""

    __tablename__ = "audit_consent_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    consent_type: Mapped[str] = mapped_column(String(32))
    value: Mapped[str] = mapped_column(String(16))
    recorded_at: Mapped[str] = mapped_column(String(64))
    transcript_snippet: Mapped[str] = mapped_column(Text)


def derive_session_outcome(session: ConversationSession) -> SessionOutcome | None:
    """Derive a session outcome from the current FSM state and booking slots."""
    if session.slots.appointment_id is not None:
        return SessionOutcome.BOOKED
    if session.current_state == FSMState.CLOSING:
        return SessionOutcome.NO_BOOKING
    if session.current_state == FSMState.HUMAN_HANDOFF:
        return SessionOutcome.TRANSFERRED
    if session.current_state == FSMState.ERROR_FALLBACK:
        return SessionOutcome.ERROR
    return None


def _percentile(sorted_vals: list[int], pct: float) -> int:
    if not sorted_vals:
        return 0
    idx = min(len(sorted_vals) - 1, max(0, int(round((len(sorted_vals) - 1) * pct))))
    return sorted_vals[idx]


def _row_to_booking_confirmation(row: SessionRecordORM) -> BookingConfirmation:
    assert row.appointment_id is not None
    provider = resolve_provider(row.provider_id)
    location = resolve_location(row.location_id)
    status_val = row.booking_status or str(AppointmentStatus.BOOKED)
    return BookingConfirmation(
        session_id=row.session_id,
        appointment_id=row.appointment_id,
        confirmation_code=row.confirmation_code,
        slot_id=row.selected_slot_id,
        status=AppointmentStatus(status_val),
        provider_id=row.provider_id,
        provider_name=provider.name if provider else None,
        provider_specialty=provider.specialty if provider else None,
        location_id=row.location_id,
        location_name=location.name if location else None,
        location_address=location.address if location else None,
        start=row.slot_start,
        end=row.slot_end,
        visit_type=row.visit_type,
        reason=row.reason_for_visit,
        insurer_name=row.insurer_name,
        insurance_status=row.insurance_status,
    )


class AuditStore:
    """Async SQLAlchemy audit log repository (SQLite dev / PostgreSQL prod)."""

    def __init__(self, database_url: str | None = None) -> None:
        self._database_url = database_url or settings.database_url
        self._engine: AsyncEngine | None = None
        self._session_factory: async_sessionmaker[AsyncSession] | None = None
        self._initialized = False

    def _ensure_engine(self) -> async_sessionmaker[AsyncSession]:
        if self._engine is None:
            self._engine = create_async_engine(self._database_url, future=True)
            self._session_factory = async_sessionmaker(
                self._engine, expire_on_commit=False
            )
        assert self._session_factory is not None
        return self._session_factory

    async def init_db(self) -> None:
        """Create audit tables if they do not exist yet."""
        self._ensure_engine()
        assert self._engine is not None
        async with self._engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self._initialized = True

    async def _ensure_initialized(self) -> async_sessionmaker[AsyncSession]:
        factory = self._ensure_engine()
        if not self._initialized:
            await self.init_db()
        return factory

    async def ping(self) -> bool:
        """Verify database connectivity."""
        try:
            factory = await self._ensure_initialized()
            async with factory() as db:
                await db.execute(text("SELECT 1"))
            return True
        except Exception as exc:
            logger.warning("Audit DB ping failed: %s", exc)
            return False

    async def upsert_session(
        self,
        session: ConversationSession,
        *,
        ended_at: str | None = None,
        outcome: SessionOutcome | None = None,
    ) -> None:
        """Insert or update the summary record for a conversation session."""
        factory = await self._ensure_initialized()
        derived_outcome = outcome if outcome is not None else derive_session_outcome(session)
        slots = session.slots
        provider_id = slots.selected_provider_id or slots.provider_id

        async with factory() as db:
            existing = await db.get(SessionRecordORM, session.session_id)
            if existing is None:
                record = SessionRecordORM(
                    session_id=session.session_id,
                    room_name=session.room_name,
                    caller_number=session.caller_number,
                    patient_id=slots.patient_id,
                    started_at=session.started_at,
                    ended_at=ended_at,
                    outcome=str(derived_outcome) if derived_outcome is not None else None,
                    final_state=str(session.current_state),
                    appointment_id=slots.appointment_id,
                    booking_status=(
                        str(AppointmentStatus.BOOKED)
                        if slots.appointment_id is not None
                        else None
                    ),
                    confirmation_code=slots.confirmation_code,
                    selected_slot_id=slots.selected_slot_id,
                    provider_id=provider_id,
                    location_id=slots.location_id,
                    visit_type=slots.visit_type,
                    reason_for_visit=slots.reason_for_visit,
                    slot_start=slots.selected_slot_start,
                    slot_end=slots.selected_slot_end,
                    insurer_name=slots.insurer_name,
                    insurance_status=slots.insurance_status,
                )
                db.add(record)
            else:
                existing.patient_id = slots.patient_id or existing.patient_id
                existing.final_state = str(session.current_state)
                if derived_outcome is not None:
                    existing.outcome = str(derived_outcome)
                if ended_at is not None:
                    existing.ended_at = ended_at
                elif derived_outcome is not None and existing.ended_at is None:
                    existing.ended_at = utc_now_iso()
                if slots.appointment_id is not None:
                    existing.appointment_id = slots.appointment_id
                    if existing.booking_status is None:
                        existing.booking_status = str(AppointmentStatus.BOOKED)
                existing.confirmation_code = (
                    slots.confirmation_code or existing.confirmation_code
                )
                existing.selected_slot_id = slots.selected_slot_id or existing.selected_slot_id
                existing.provider_id = provider_id or existing.provider_id
                existing.location_id = slots.location_id or existing.location_id
                existing.visit_type = slots.visit_type or existing.visit_type
                existing.reason_for_visit = slots.reason_for_visit or existing.reason_for_visit
                existing.slot_start = slots.selected_slot_start or existing.slot_start
                existing.slot_end = slots.selected_slot_end or existing.slot_end
                existing.insurer_name = slots.insurer_name or existing.insurer_name
                existing.insurance_status = slots.insurance_status or existing.insurance_status
            await db.commit()

    async def mark_session_ended(
        self,
        session_id: str,
        *,
        ended_at: str | None = None,
        outcome: SessionOutcome | None = None,
    ) -> bool:
        """Mark an existing session as ended without deleting its audit trail."""
        factory = await self._ensure_initialized()
        async with factory() as db:
            existing = await db.get(SessionRecordORM, session_id)
            if existing is None:
                return False
            existing.ended_at = ended_at or existing.ended_at or utc_now_iso()
            if outcome is not None and existing.outcome is None:
                existing.outcome = str(outcome)
            await db.commit()
            return True

    async def cancel_booking(self, session_id: str) -> BookingConfirmation | None:
        """Mark a session's appointment as cancelled and return updated confirmation."""
        factory = await self._ensure_initialized()
        async with factory() as db:
            row = await db.get(SessionRecordORM, session_id)
            if row is None or row.appointment_id is None:
                return None
            row.booking_status = str(AppointmentStatus.CANCELLED)
            row.outcome = str(SessionOutcome.NO_BOOKING)
            if row.ended_at is None:
                row.ended_at = utc_now_iso()
            await db.commit()
            return _row_to_booking_confirmation(row)

    async def append_turn(self, session_id: str, turn: TurnLog) -> None:
        """Append one conversation turn to the immutable turn log."""
        factory = await self._ensure_initialized()
        async with factory() as db:
            db.add(
                TurnLogORM(
                    session_id=session_id,
                    n=turn.n,
                    state=str(turn.state),
                    agent_text=turn.agent_text,
                    caller_text=turn.caller_text,
                    latency_ms=turn.latency_ms,
                    created_at=utc_now_iso(),
                )
            )
            await db.commit()

    async def append_tool_call(self, session_id: str, tool_call: ToolCallLog) -> None:
        """Append one tool execution metric to the immutable tool log."""
        factory = await self._ensure_initialized()
        async with factory() as db:
            db.add(
                ToolCallLogORM(
                    session_id=session_id,
                    tool=tool_call.tool,
                    status=tool_call.status,
                    latency_ms=tool_call.latency_ms,
                    error_message=tool_call.error_message,
                    created_at=utc_now_iso(),
                )
            )
            await db.commit()

    async def append_consent_event(self, event: ConsentEvent) -> None:
        """Append an immutable verbal consent event."""
        factory = await self._ensure_initialized()
        async with factory() as db:
            db.add(
                ConsentEventORM(
                    session_id=event.session_id,
                    consent_type=str(event.type),
                    value=str(event.value),
                    recorded_at=event.at,
                    transcript_snippet=event.transcript_snippet,
                )
            )
            await db.commit()

    async def list_sessions(self, limit: int = 100) -> list[SessionListItem]:
        """Return recent persisted sessions ordered newest-first."""
        factory = await self._ensure_initialized()
        async with factory() as db:
            stmt = (
                select(SessionRecordORM)
                .order_by(SessionRecordORM.started_at.desc())
                .limit(limit)
            )
            rows = (await db.execute(stmt)).scalars().all()
            return [
                SessionListItem(
                    session_id=row.session_id,
                    started_at=row.started_at,
                    ended_at=row.ended_at,
                    outcome=SessionOutcome(row.outcome) if row.outcome else None,
                    final_state=FSMState(row.final_state),
                    patient_id=row.patient_id,
                )
                for row in rows
            ]

    async def list_appointments(self, limit: int = 100) -> list[BookingConfirmation]:
        """Return all booked and cancelled appointments ordered newest-first."""
        factory = await self._ensure_initialized()
        async with factory() as db:
            stmt = (
                select(SessionRecordORM)
                .where(SessionRecordORM.appointment_id.is_not(None))
                .order_by(SessionRecordORM.started_at.desc())
                .limit(limit)
            )
            rows = (await db.execute(stmt)).scalars().all()
            return [_row_to_booking_confirmation(row) for row in rows]

    async def get_session_log(self, session_id: str) -> SessionLog | None:
        """Load the full persisted audit log for a single session."""
        factory = await self._ensure_initialized()
        async with factory() as db:
            row = await db.get(SessionRecordORM, session_id)
            if row is None:
                return None

            turn_rows = (
                (
                    await db.execute(
                        select(TurnLogORM)
                        .where(TurnLogORM.session_id == session_id)
                        .order_by(TurnLogORM.n.asc(), TurnLogORM.id.asc())
                    )
                )
                .scalars()
                .all()
            )
            tool_rows = (
                (
                    await db.execute(
                        select(ToolCallLogORM)
                        .where(ToolCallLogORM.session_id == session_id)
                        .order_by(ToolCallLogORM.id.asc())
                    )
                )
                .scalars()
                .all()
            )
            consent_rows = (
                (
                    await db.execute(
                        select(ConsentEventORM)
                        .where(ConsentEventORM.session_id == session_id)
                        .order_by(ConsentEventORM.id.asc())
                    )
                )
                .scalars()
                .all()
            )

            phi_tags: list[str]
            try:
                loaded = json.loads(row.phi_tags_json)
                phi_tags = [str(tag) for tag in loaded] if isinstance(loaded, list) else []
            except json.JSONDecodeError:
                phi_tags = ["caller_number", "patient_id"]

            return SessionLog(
                session_id=row.session_id,
                room_name=row.room_name,
                caller_number=row.caller_number,
                patient_id=row.patient_id,
                started_at=row.started_at,
                ended_at=row.ended_at,
                outcome=SessionOutcome(row.outcome) if row.outcome else None,
                final_state=FSMState(row.final_state),
                consent_events=[
                    ConsentEvent(
                        type=ConsentType(c.consent_type),
                        value=ConsentValue(c.value),
                        at=c.recorded_at,
                        transcript_snippet=c.transcript_snippet,
                        session_id=c.session_id,
                    )
                    for c in consent_rows
                ],
                turns=[
                    TurnLog(
                        n=t.n,
                        state=FSMState(t.state),
                        agent_text=t.agent_text,
                        caller_text=t.caller_text,
                        latency_ms=t.latency_ms,
                    )
                    for t in turn_rows
                ],
                tool_calls=[
                    ToolCallLog(
                        tool=tc.tool,
                        status=tc.status,
                        latency_ms=tc.latency_ms,
                        error_message=tc.error_message,
                    )
                    for tc in tool_rows
                ],
                phi_tags=phi_tags,
            )

    async def get_booking_confirmation(self, session_id: str) -> BookingConfirmation | None:
        """Return rich booking details for a confirmed/cancelled session, if present."""
        factory = await self._ensure_initialized()
        async with factory() as db:
            row = await db.get(SessionRecordORM, session_id)
            if row is None or row.appointment_id is None:
                return None
            return _row_to_booking_confirmation(row)

    async def get_analytics_summary(self) -> AnalyticsSummary:
        """Compute booking funnel, latency percentiles, consent rate, and tool metrics."""
        factory = await self._ensure_initialized()
        async with factory() as db:
            sessions = (await db.execute(select(SessionRecordORM))).scalars().all()
            turns = (await db.execute(select(TurnLogORM))).scalars().all()
            tools = (await db.execute(select(ToolCallLogORM))).scalars().all()
            consents = (await db.execute(select(ConsentEventORM))).scalars().all()

        total = len(sessions)
        booked = sum(
            1
            for s in sessions
            if s.outcome == str(SessionOutcome.BOOKED)
            and s.booking_status != str(AppointmentStatus.CANCELLED)
        )
        handoffs = sum(
            1
            for s in sessions
            if s.outcome == str(SessionOutcome.TRANSFERRED)
            or s.final_state == str(FSMState.HUMAN_HANDOFF)
        )
        errors = sum(
            1
            for s in sessions
            if s.outcome == str(SessionOutcome.ERROR)
            or s.final_state == str(FSMState.ERROR_FALLBACK)
        )
        no_booking = sum(1 for s in sessions if s.outcome == str(SessionOutcome.NO_BOOKING))
        terminal = {
            str(FSMState.CLOSING),
            str(FSMState.HUMAN_HANDOFF),
            str(FSMState.ERROR_FALLBACK),
        }
        active = sum(1 for s in sessions if s.ended_at is None and s.final_state not in terminal)

        state_distribution: dict[str, int] = {}
        for s in sessions:
            state_distribution[s.final_state] = state_distribution.get(s.final_state, 0) + 1

        latencies = sorted(
            t.latency_ms for t in turns if t.latency_ms is not None and t.n > 0
        )
        avg_latency = int(round(sum(latencies) / len(latencies))) if latencies else 0
        p50_latency = _percentile(latencies, 0.50)
        p95_latency = _percentile(latencies, 0.95)

        consent_yes = sum(1 for c in consents if c.value == str(ConsentValue.YES))
        consent_rate = round((consent_yes / len(consents)) * 100.0, 1) if consents else 0.0
        conversion_rate = round((booked / total) * 100.0, 1) if total else 0.0

        tool_buckets: dict[str, list[ToolCallLogORM]] = {}
        for tc in tools:
            tool_buckets.setdefault(tc.tool, []).append(tc)

        tool_metrics: list[ToolMetric] = []
        for name, bucket in sorted(tool_buckets.items()):
            ok_count = sum(1 for item in bucket if item.status == "ok")
            err_count = len(bucket) - ok_count
            avg_ms = int(round(sum(item.latency_ms for item in bucket) / len(bucket)))
            tool_metrics.append(
                ToolMetric(
                    tool=name,
                    total_calls=len(bucket),
                    ok_calls=ok_count,
                    error_calls=err_count,
                    success_rate=round((ok_count / len(bucket)) * 100.0, 1),
                    avg_latency_ms=avg_ms,
                )
            )

        return AnalyticsSummary(
            total_sessions=total,
            active_sessions=active,
            booked_sessions=booked,
            handoff_sessions=handoffs,
            no_booking_sessions=no_booking,
            error_sessions=errors,
            booking_conversion_rate=conversion_rate,
            consent_grant_rate=consent_rate,
            avg_turn_latency_ms=avg_latency,
            p50_turn_latency_ms=p50_latency,
            p95_turn_latency_ms=p95_latency,
            state_distribution=state_distribution,
            tool_metrics=tool_metrics,
        )

    async def close(self) -> None:
        """Dispose the SQLAlchemy async engine cleanly."""
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None
            self._session_factory = None
            self._initialized = False


audit_store = AuditStore()
