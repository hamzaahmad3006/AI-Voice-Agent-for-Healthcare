// Health and observability types for the Health page

export type ServiceStatus = 'ok' | 'degraded' | 'unreachable' | 'error';

export interface HealthStatus {
  status: ServiceStatus;
  environment: string;
  redis: ServiceStatus;
  database: ServiceStatus;
}

export interface ServiceHealth {
  name: string;
  status: ServiceStatus;
  latencyMs: number | null;
  lastChecked: string; // ISO 8601
}

export interface HealthState {
  health: HealthStatus | null;
  loading: boolean;
  error: string | null;
}
