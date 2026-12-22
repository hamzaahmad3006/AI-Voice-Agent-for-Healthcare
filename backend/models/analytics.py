from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class ToolMetric(BaseModel):
    model_config = ConfigDict(strict=True)

    tool: str
    total_calls: int
    ok_calls: int
    error_calls: int
    success_rate: float
    avg_latency_ms: int


class AnalyticsSummary(BaseModel):
    model_config = ConfigDict(strict=True)

    total_sessions: int
    active_sessions: int
    booked_sessions: int
    handoff_sessions: int
    no_booking_sessions: int
    error_sessions: int
    booking_conversion_rate: float
    consent_grant_rate: float
    avg_turn_latency_ms: int
    p50_turn_latency_ms: int
    p95_turn_latency_ms: int
    state_distribution: dict[str, int]
    tool_metrics: list[ToolMetric]
