from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict

from models.fsm_state import (
    ConversationSession,
    FSMState,
    LLMToolCall,
    LLMTurn,
    ToolCallType,
)
from models.session_log import (
    ConsentEvent,
    ConsentType,
    ConsentValue,
    ToolCallLog,
)
from orchestrator.states import STATE_HANDLERS, StateHandler, Transition
from utils.time import elapsed_ms, monotonic_ms, utc_now_iso

logger = logging.getLogger(__name__)

TERMINAL_STATES: frozenset[FSMState] = frozenset(
    {FSMState.CLOSING, FSMState.HUMAN_HANDOFF, FSMState.ERROR_FALLBACK}
)

_HUMAN_ESCALATION_RE = re.compile(
    r"\b("
    r"talk to a person|speak to a person|speak to someone|talk to someone|"
    r"human|representative|agent|cancel"
    r")\b",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Value types
# ---------------------------------------------------------------------------


class ToolResult(BaseModel):
    """Structured response from any domain tool execution."""

    model_config = ConfigDict(strict=True)

    success: bool
    # Slot names → new values to apply to session.slots.  Only bool/str/None
    # so we stay consistent with SessionSlots field types.
    slots_to_update: dict[str, str | bool | None] = {}
    error_message: str | None = None


@dataclass(frozen=True)
class FSMResult:
    response_text: str
    previous_state: FSMState
    current_state: FSMState
    transitioned: bool
    tool_executed: ToolCallType | None = None
    session_ended: bool = False
    latency_ms: int = 0
    tool_call_log: ToolCallLog | None = None
    consent_event: ConsentEvent | None = None


# ---------------------------------------------------------------------------
# Dependency protocols (injectable — enables unit testing without real services)
# ---------------------------------------------------------------------------


@runtime_checkable
class LLMClientProtocol(Protocol):
    async def call(
        self,
        state_handler: StateHandler,
        transcript: str,
        session: ConversationSession,
    ) -> LLMTurn: ...


@runtime_checkable
class ToolDispatcherProtocol(Protocol):
    async def dispatch(
        self,
        tool_call: LLMToolCall,
        session: ConversationSession,
    ) -> ToolResult: ...


# ---------------------------------------------------------------------------
# FSM engine
# ---------------------------------------------------------------------------


class FSM:
    """Deterministic finite-state machine that drives one conversation session.

    The LLM is called within the bounds of each state and is only allowed to:
      - classify intent
      - extract slot values
      - generate response_text
      - assemble tool-call arguments when the state permits it

    All state transitions are evaluated by the FSM, never by the LLM.
    """

    def __init__(
        self,
        session: ConversationSession,
        llm: LLMClientProtocol,
        tools: ToolDispatcherProtocol,
    ) -> None:
        self._session = session
        self._llm = llm
        self._tools = tools

    @property
    def session(self) -> ConversationSession:
        return self._session

    async def process_turn(self, transcript: str) -> FSMResult:
        """Process one caller utterance and return the agent's response + new state."""
        turn_started = monotonic_ms()
        previous_state = self._session.current_state
        handler = STATE_HANDLERS[previous_state]

        if handler.is_terminal:
            return FSMResult(
                response_text="",
                previous_state=previous_state,
                current_state=previous_state,
                transitioned=False,
                session_ended=True,
                latency_ms=elapsed_ms(turn_started),
            )

        # RETRIEVE_OR_CREATE is fully deterministic — the LLM is unreliable here
        # because it cannot see identity slots and may ask unnecessary questions.
        if previous_state == FSMState.RETRIEVE_OR_CREATE:
            return await self._handle_retrieve_or_create(transcript, turn_started)

        # 1. Call LLM within the current state's system prompt boundary.
        llm_turn = await self._llm.call(
            state_handler=handler,
            transcript=transcript,
            session=self._session,
        )

        # 2. Check for human-escalation intent (global override).
        if llm_turn.intent == "request_human":
            self._session.human_requested = True

        # 3. Apply intent-driven slot updates (e.g. consent_given → data_consent_given=True).
        self._apply_intent_slots(llm_turn.intent, handler)

        # 4. Apply LLM-extracted string slots (string fields only).
        self._apply_llm_slots(llm_turn.slots, handler)

        # 5. Execute tool call if present and permitted by this state.
        tool_executed: ToolCallType | None = None
        tool_call_log: ToolCallLog | None = None
        if llm_turn.tool_call is not None:
            if llm_turn.tool_call.name in handler.permitted_tool_calls:
                tool_executed = llm_turn.tool_call.name
                tool_started = monotonic_ms()
                tool_result = await self._tools.dispatch(
                    llm_turn.tool_call, self._session
                )
                tool_call_log = ToolCallLog(
                    tool=str(llm_turn.tool_call.name),
                    status="ok" if tool_result.success else "error",
                    latency_ms=elapsed_ms(tool_started),
                    error_message=tool_result.error_message,
                )
                self._apply_tool_result(llm_turn.tool_call.name, tool_result)
            else:
                logger.warning(
                    "LLM requested disallowed tool %s in state %s — ignoring",
                    llm_turn.tool_call.name,
                    previous_state,
                )

        # 5b. Build immutable consent event whenever a consent gate was answered.
        consent_event = self._build_consent_event(previous_state, llm_turn.intent, transcript)

        # 6. Global override: human-escalation wins over every state-specific transition.
        if self._session.human_requested:
            next_state = FSMState.HUMAN_HANDOFF
        else:
            next_state = self._evaluate_transitions(handler.transitions)
        transitioned = next_state != previous_state

        # Clear previously selected slot when leaving CONFIRM back to SLOT_SEARCH.
        # change_requested stays True until a new selected_slot_id is chosen.
        if (
            previous_state == FSMState.CONFIRM
            and next_state == FSMState.SLOT_SEARCH
            and self._session.slots.change_requested
        ):
            self._session.slots = self._session.slots.model_copy(
                update={
                    "selected_slot_id": None,
                    "selected_slot_start": None,
                    "selected_slot_end": None,
                    "selected_provider_id": None,
                }
            )

        self._session.current_state = next_state
        self._session.turn_count += 1

        return FSMResult(
            response_text=llm_turn.response_text,
            previous_state=previous_state,
            current_state=next_state,
            transitioned=transitioned,
            tool_executed=tool_executed,
            session_ended=next_state in TERMINAL_STATES,
            latency_ms=elapsed_ms(turn_started),
            tool_call_log=tool_call_log,
            consent_event=consent_event,
        )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _build_consent_event(
        self, state: FSMState, intent: str, transcript: str
    ) -> ConsentEvent | None:
        if state == FSMState.CONSENT_DATA and intent in {"consent_given", "consent_refused"}:
            return ConsentEvent(
                type=ConsentType.DATA_PROCESSING,
                value=ConsentValue.YES if intent == "consent_given" else ConsentValue.NO,
                at=utc_now_iso(),
                transcript_snippet=transcript,
                session_id=self._session.session_id,
            )
        if state == FSMState.CONFIRM and intent in {
            "booking_consent_given",
            "booking_consent_refused",
        }:
            return ConsentEvent(
                type=ConsentType.BOOKING,
                value=ConsentValue.YES if intent == "booking_consent_given" else ConsentValue.NO,
                at=utc_now_iso(),
                transcript_snippet=transcript,
                session_id=self._session.session_id,
            )
        return None

    def _apply_intent_slots(
        self, intent: str, handler: StateHandler
    ) -> None:
        updates = handler.intent_to_slots.get(intent)
        if not updates:
            return
        # model_copy preserves strict validation on the new instance.
        self._session.slots = self._session.slots.model_copy(update=updates)

    def _apply_llm_slots(
        self,
        extracted: dict[str, str | None],
        handler: StateHandler,
    ) -> None:
        """Apply string slots returned by the LLM — only allowed slots, non-null."""
        updates: dict[str, str | bool | None] = {}
        for key, value in extracted.items():
            if (
                value is not None
                and key in handler.allowed_slots
                and hasattr(self._session.slots, key)
            ):
                updates[key] = value
        if updates:
            # Hydrate slot timing & provider metadata when a slot is selected.
            selected_slot = updates.get("selected_slot_id")
            if isinstance(selected_slot, str) and selected_slot:
                updates["slot_taken"] = False
                updates["change_requested"] = False
                self._hydrate_selected_slot_metadata(selected_slot, updates)
            self._session.slots = self._session.slots.model_copy(update=updates)

    def _hydrate_selected_slot_metadata(
        self,
        slot_id: str,
        updates: dict[str, str | bool | None],
    ) -> None:
        raw = self._session.slots.available_slots_json
        if not raw:
            return
        try:
            items = json.loads(raw)
        except json.JSONDecodeError:
            return
        if not isinstance(items, list):
            return
        for item in items:
            if isinstance(item, dict) and item.get("slot_id") == slot_id:
                start = item.get("start")
                end = item.get("end")
                provider_id = item.get("provider_id")
                if isinstance(start, str):
                    updates["selected_slot_start"] = start
                if isinstance(end, str):
                    updates["selected_slot_end"] = end
                if isinstance(provider_id, str):
                    updates["selected_provider_id"] = provider_id
                break

    def _apply_tool_result(
        self, tool_name: ToolCallType, result: ToolResult
    ) -> None:
        if result.success:
            valid = {
                k: v
                for k, v in result.slots_to_update.items()
                if hasattr(self._session.slots, k)
            }
            if valid:
                self._session.slots = self._session.slots.model_copy(update=valid)
        else:
            # Handle domain-specific failure modes.
            if tool_name == ToolCallType.BOOK_APPOINTMENT:
                if result.error_message == "slot_taken":
                    self._session.slots = self._session.slots.model_copy(
                        update={
                            "slot_taken": True,
                            "selected_slot_id": None,
                            "selected_slot_start": None,
                            "selected_slot_end": None,
                        }
                    )
            elif tool_name == ToolCallType.LOOKUP_PATIENT:
                if result.error_message == "ambiguous_patient":
                    # Cannot resolve patient — transfer to human agent.
                    self._session.human_requested = True
            elif tool_name == ToolCallType.CHECK_INSURANCE:
                # Insurance failure is non-blocking; mark as checked so FSM advances.
                self._session.slots = self._session.slots.model_copy(
                    update={"coverage_checked": True, "insurance_status": "unknown"}
                )

    def _evaluate_transitions(self, transitions: list[Transition]) -> FSMState:
        for transition in transitions:
            if transition.guard(self._session):
                logger.debug(
                    "Transition: %s → %s (%s)",
                    self._session.current_state,
                    transition.target,
                    transition.description,
                )
                return transition.target
        return self._session.current_state

    async def _handle_retrieve_or_create(
        self, transcript: str, turn_started: float
    ) -> FSMResult:
        """Deterministic handler for RETRIEVE_OR_CREATE — no LLM involved.

        Existing patient: patient_id already set → go straight to VISIT_INTAKE.
        New patient: call create_patient with session slots → then go to VISIT_INTAKE.
        """
        if self._session.human_requested or bool(_HUMAN_ESCALATION_RE.search(transcript)):
            self._session.human_requested = True
            next_state = FSMState.HUMAN_HANDOFF
            self._session.current_state = next_state
            self._session.turn_count += 1
            return FSMResult(
                response_text="Transferring you to a team member now.",
                previous_state=FSMState.RETRIEVE_OR_CREATE,
                current_state=next_state,
                transitioned=True,
                session_ended=True,
                latency_ms=elapsed_ms(turn_started),
            )

        slots = self._session.slots

        if slots.patient_id is not None:
            # Existing patient found by lookup_patient in IDENTIFY — proceed.
            next_state = FSMState.VISIT_INTAKE
            self._session.current_state = next_state
            self._session.turn_count += 1
            return FSMResult(
                response_text="Got your record.",
                previous_state=FSMState.RETRIEVE_OR_CREATE,
                current_state=next_state,
                transitioned=True,
                session_ended=False,
                latency_ms=elapsed_ms(turn_started),
            )

        if slots.is_new_patient is True:
            tool_call = LLMToolCall(
                name=ToolCallType.CREATE_PATIENT,
                arguments={
                    "first_name": slots.first_name or "",
                    "last_name": slots.last_name or "",
                    "date_of_birth": slots.date_of_birth or "",
                    "phone": slots.phone or "",
                },
            )
            tool_started = monotonic_ms()
            result = await self._tools.dispatch(tool_call, self._session)
            tool_call_log = ToolCallLog(
                tool=str(ToolCallType.CREATE_PATIENT),
                status="ok" if result.success else "error",
                latency_ms=elapsed_ms(tool_started),
                error_message=result.error_message,
            )
            self._apply_tool_result(ToolCallType.CREATE_PATIENT, result)

            if self._session.slots.patient_id is not None:
                next_state = FSMState.VISIT_INTAKE
                response = "Your record is ready."
            else:
                next_state = FSMState.ERROR_FALLBACK
                response = "I'm sorry, I couldn't create your record. Transferring you now."

            self._session.current_state = next_state
            self._session.turn_count += 1
            return FSMResult(
                response_text=response,
                previous_state=FSMState.RETRIEVE_OR_CREATE,
                current_state=next_state,
                transitioned=True,
                tool_executed=ToolCallType.CREATE_PATIENT,
                session_ended=next_state in TERMINAL_STATES,
                latency_ms=elapsed_ms(turn_started),
                tool_call_log=tool_call_log,
            )

        # Unexpected state — should never happen if IDENTIFY ran correctly.
        logger.error(
            "RETRIEVE_OR_CREATE reached with no patient_id and is_new_patient=None"
        )
        next_state = FSMState.ERROR_FALLBACK
        self._session.current_state = next_state
        self._session.turn_count += 1
        return FSMResult(
            response_text="I'm sorry, there was a problem with your record. Transferring you now.",
            previous_state=FSMState.RETRIEVE_OR_CREATE,
            current_state=next_state,
            transitioned=True,
            session_ended=True,
            latency_ms=elapsed_ms(turn_started),
        )
