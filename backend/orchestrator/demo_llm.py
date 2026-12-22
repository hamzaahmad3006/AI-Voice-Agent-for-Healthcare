from __future__ import annotations

import json
import re

from models.fsm_state import (
    ConversationSession,
    FSMState,
    LLMToolCall,
    LLMTurn,
    ToolCallType,
)
from orchestrator.states import StateHandler

_HUMAN_RE = re.compile(
    r"\b(talk to a person|speak to a person|speak to someone|talk to someone|"
    r"human|representative|agent|cancel)\b",
    re.IGNORECASE,
)
_YES_RE = re.compile(r"\b(yes|yeah|yep|sure|agree|confirm|ok|okay|go ahead|book)\b", re.I)
_NO_RE = re.compile(r"\b(no|nope|don't|do not|refuse|decline)\b", re.I)
_SELF_PAY_RE = re.compile(r"\b(self[- ]?pay|no insurance|uninsured|cash|none)\b", re.I)
_CHANGE_RE = re.compile(r"\b(change|different|another|reschedule)\b", re.I)
_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_PHONE_RE = re.compile(r"(\d[\d\s\-()]{6,}\d)")


class DemoLLMClient:
    """Deterministic zero-API-key LLM client for local demos and offline testing.

    Used automatically when `GROQ_API_KEY` is empty in development (or when
    `DEMO_MODE=true`), allowing anyone to complete a full 12-state appointment
    booking end-to-end without external credentials.
    """

    async def call(
        self,
        state_handler: StateHandler,
        transcript: str,
        session: ConversationSession,
    ) -> LLMTurn:
        text = transcript.strip()
        if _HUMAN_RE.search(text):
            return LLMTurn(
                intent="request_human",
                slots={},
                response_text="Transferring you to a human team member now.",
                tool_call=None,
            )

        state = state_handler.state
        slots = session.slots

        if state == FSMState.GREETING:
            return LLMTurn(
                intent="greeting_acknowledged",
                slots={},
                response_text=(
                    "Welcome to VocalHealth AI. Do you consent to us collecting "
                    "your information to book an appointment?"
                ),
                tool_call=None,
            )

        if state == FSMState.CONSENT_DATA:
            if _YES_RE.search(text):
                return LLMTurn(
                    intent="consent_given",
                    slots={},
                    response_text="Thank you. What is your first name?",
                    tool_call=LLMToolCall(
                        name=ToolCallType.RECORD_CONSENT,
                        arguments={"transcript_snippet": text},
                    ),
                )
            if _NO_RE.search(text):
                return LLMTurn(
                    intent="consent_refused",
                    slots={},
                    response_text="Understood. I will transfer you to a team member.",
                    tool_call=LLMToolCall(
                        name=ToolCallType.RECORD_CONSENT,
                        arguments={"transcript_snippet": text},
                    ),
                )
            return LLMTurn(
                intent="unclear",
                slots={},
                response_text="Please say yes or no — do you consent to data collection?",
                tool_call=None,
            )

        if state == FSMState.IDENTIFY:
            return self._handle_identify(text, session)

        if state == FSMState.VISIT_INTAKE:
            return self._handle_visit_intake(text, session)

        if state == FSMState.SLOT_SEARCH:
            return self._handle_slot_search(text, session)

        if state == FSMState.INSURANCE_CHECK:
            return self._handle_insurance(text, session)

        if state == FSMState.CONFIRM:
            if _CHANGE_RE.search(text):
                return LLMTurn(
                    intent="change_request",
                    slots={},
                    response_text="No problem. Let's pick another appointment slot.",
                    tool_call=None,
                )
            if _YES_RE.search(text):
                return LLMTurn(
                    intent="booking_consent_given",
                    slots={},
                    response_text="Thank you. Say continue or confirm to finalize booking.",
                    tool_call=LLMToolCall(
                        name=ToolCallType.RECORD_CONSENT,
                        arguments={"transcript_snippet": text},
                    ),
                )
            if _NO_RE.search(text):
                return LLMTurn(
                    intent="booking_consent_refused",
                    slots={},
                    response_text="Okay, I won't book this appointment. Goodbye.",
                    tool_call=LLMToolCall(
                        name=ToolCallType.RECORD_CONSENT,
                        arguments={"transcript_snippet": text},
                    ),
                )
            slot_time = slots.selected_slot_start or "your chosen time"
            clinic = slots.location_id or "LOC001"
            return LLMTurn(
                intent="confirm_prompt",
                slots={},
                response_text=f"Confirm appointment at {clinic} for {slot_time}?",
                tool_call=None,
            )

        if state == FSMState.BOOK:
            return LLMTurn(
                intent="booking_in_progress",
                slots={},
                response_text=(
                    "Your appointment is confirmed! You can view and download your "
                    "receipt on the confirmation page."
                ),
                tool_call=LLMToolCall(
                    name=ToolCallType.BOOK_APPOINTMENT,
                    arguments={
                        "patient_id": slots.patient_id or "",
                        "slot_id": slots.selected_slot_id or "",
                        "visit_type": slots.visit_type or "consult",
                        "reason": slots.reason_for_visit or "checkup",
                        "consent_ref": slots.booking_consent_ref or "",
                        "idempotency_key": session.session_id,
                    },
                ),
            )

        return LLMTurn(
            intent="call_ending",
            slots={},
            response_text="Thank you for calling VocalHealth AI. Goodbye.",
            tool_call=None,
        )

    def _handle_identify(self, text: str, session: ConversationSession) -> LLMTurn:
        slots = session.slots
        extracted: dict[str, str | None] = {}

        # Extract date first, then strip it so date digits are never matched as a phone number
        date_match = _DATE_RE.search(text)
        if date_match and not slots.date_of_birth:
            extracted["date_of_birth"] = date_match.group(1)
        text_without_date = _DATE_RE.sub(" ", text)

        phone_match = _PHONE_RE.search(text_without_date)
        if phone_match and not slots.phone:
            digits = "".join(ch for ch in phone_match.group(1) if ch.isdigit())
            if len(digits) >= 7:
                extracted["phone"] = digits

        cleaned = re.sub(
            r"\b(my name is|i am|it is|it's|dob|born|phone|number)\b",
            "",
            text_without_date,
            flags=re.IGNORECASE,
        )
        cleaned = _PHONE_RE.sub("", cleaned)
        words = [w.strip(",. ") for w in cleaned.split() if w.strip(",. ").isalpha()]

        if not slots.first_name and words:
            extracted["first_name"] = words[0].title()
            if not slots.last_name and len(words) >= 2:
                extracted["last_name"] = words[1].title()
        elif not slots.last_name and words:
            extracted["last_name"] = words[0].title()

        first = extracted.get("first_name") or slots.first_name
        last = extracted.get("last_name") or slots.last_name
        dob = extracted.get("date_of_birth") or slots.date_of_birth
        phone = extracted.get("phone") or slots.phone

        if all([first, last, dob, phone]):
            return LLMTurn(
                intent="providing_identity",
                slots=extracted,
                response_text="Thank you. Looking up your patient record now.",
                tool_call=LLMToolCall(
                    name=ToolCallType.LOOKUP_PATIENT,
                    arguments={
                        "first_name": first,
                        "last_name": last,
                        "date_of_birth": dob,
                        "phone": phone,
                    },
                ),
            )

        if not first:
            prompt = "What is your first name?"
        elif not last:
            prompt = "What is your last name?"
        elif not dob:
            prompt = "What is your date of birth in YYYY-MM-DD format?"
        else:
            prompt = "What is your phone number?"

        return LLMTurn(
            intent="identity_incomplete",
            slots=extracted,
            response_text=prompt,
            tool_call=None,
        )

    def _handle_visit_intake(self, text: str, session: ConversationSession) -> LLMTurn:
        slots = session.slots
        lower = text.lower()
        extracted: dict[str, str | None] = {}

        if not slots.location_id:
            if "north" in lower:
                extracted["location_id"] = "LOC002"
            elif "east" in lower:
                extracted["location_id"] = "LOC003"
            elif any(
                kw in lower
                for kw in ("downtown", "any", "nearest", "closest", "main", "loc001")
            ):
                extracted["location_id"] = "LOC001"

        if not slots.reason_for_visit and text:
            extracted["reason_for_visit"] = text
            extracted["visit_type"] = "follow-up" if "follow" in lower else "consult"
            extracted["urgency"] = "urgent" if "urgent" in lower else "routine"

        reason = extracted.get("reason_for_visit") or slots.reason_for_visit
        location = extracted.get("location_id") or slots.location_id

        if reason and location:
            return LLMTurn(
                intent="visit_details_provided",
                slots=extracted,
                response_text="Got it. Say search or continue to view available slots.",
                tool_call=None,
            )

        prompt = (
            "Which clinic do you prefer — Downtown, Northside, or Eastside?"
            if reason
            else "What is the reason for your visit and preferred clinic?"
        )
        return LLMTurn(
            intent="visit_details_incomplete",
            slots=extracted,
            response_text=prompt,
            tool_call=None,
        )

    def _handle_slot_search(self, text: str, session: ConversationSession) -> LLMTurn:
        slots = session.slots
        if not slots.available_slots_json:
            return LLMTurn(
                intent="no_preference",
                slots={},
                response_text=(
                    "I found available slots: Option 1 at 9:00 AM, Option 2 at 11:00 AM, "
                    "Option 3 at 1:00 PM. Which option would you like?"
                ),
                tool_call=LLMToolCall(
                    name=ToolCallType.SEARCH_SLOTS,
                    arguments={
                        "location_id": slots.location_id or "LOC001",
                        "visit_type": slots.visit_type or "consult",
                        "urgency": slots.urgency or "routine",
                        "provider_id": slots.provider_id,
                    },
                ),
            )

        available: list[dict[str, object]] = []
        try:
            parsed = json.loads(slots.available_slots_json)
            if isinstance(parsed, list):
                available = [item for item in parsed if isinstance(item, dict)]
        except json.JSONDecodeError:
            available = []

        if available:
            idx = 0
            num_match = re.search(r"\b([1-6])\b", text)
            if num_match:
                candidate = int(num_match.group(1)) - 1
                if 0 <= candidate < len(available):
                    idx = candidate
            elif "second" in text.lower() and len(available) > 1:
                idx = 1
            elif "third" in text.lower() and len(available) > 2:
                idx = 2

            chosen_id = str(available[idx].get("slot_id", ""))
            return LLMTurn(
                intent="slot_selected",
                slots={"selected_slot_id": chosen_id},
                response_text=(
                    "Slot selected. What is your insurance provider and member ID, "
                    "or say self-pay?"
                ),
                tool_call=None,
            )

        return LLMTurn(
            intent="no_preference",
            slots={},
            response_text="Please choose option 1, 2, or 3.",
            tool_call=None,
        )

    def _handle_insurance(self, text: str, session: ConversationSession) -> LLMTurn:
        slots = session.slots
        if _SELF_PAY_RE.search(text):
            return LLMTurn(
                intent="no_insurance",
                slots={"insurer_name": "self_pay"},
                response_text=(
                    "Noted as self-pay. Shall I confirm and book your appointment?"
                ),
                tool_call=None,
            )

        tokens = [t.strip(",. ") for t in text.split() if t.strip(",. ")]
        extracted: dict[str, str | None] = {}
        if not slots.insurer_name and tokens:
            extracted["insurer_name"] = tokens[0]
        if not slots.member_id and len(tokens) >= 2:
            extracted["member_id"] = tokens[-1]
        elif not slots.member_id and slots.insurer_name and tokens:
            extracted["member_id"] = tokens[0]

        insurer = extracted.get("insurer_name") or slots.insurer_name
        member_id = extracted.get("member_id") or slots.member_id

        if insurer and member_id:
            return LLMTurn(
                intent="insurance_provided",
                slots=extracted,
                response_text=(
                    f"Insurance {insurer} verified. Shall I confirm your appointment?"
                ),
                tool_call=LLMToolCall(
                    name=ToolCallType.CHECK_INSURANCE,
                    arguments={
                        "insurer_name": insurer,
                        "member_id": member_id,
                        "group_number": slots.group_number,
                        "patient_id": slots.patient_id,
                    },
                ),
            )

        prompt = (
            "What is your insurance member ID?"
            if insurer
            else "What is your insurance provider name and member ID, or say self-pay?"
        )
        return LLMTurn(
            intent="insurance_incomplete",
            slots=extracted,
            response_text=prompt,
            tool_call=None,
        )
