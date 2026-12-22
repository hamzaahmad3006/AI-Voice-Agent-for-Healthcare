export interface ToolMetric {
  tool: string;
  totalCalls: number;
  okCalls: number;
  errorCalls: number;
  successRate: number;
  avgLatencyMs: number;
}

export interface AnalyticsSummary {
  totalSessions: number;
  activeSessions: number;
  bookedSessions: number;
  handoffSessions: number;
  noBookingSessions: number;
  errorSessions: number;
  bookingConversionRate: number;
  consentGrantRate: number;
  avgTurnLatencyMs: number;
  p50TurnLatencyMs: number;
  p95TurnLatencyMs: number;
  stateDistribution: Record<string, number>;
  toolMetrics: ToolMetric[];
}
