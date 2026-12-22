export interface ChatMessage {
  role: 'ai' | 'user';
  text: string;
  time: string;
}

export interface SessionStartResponse {
  session_id: string;
  greeting: string;
  state?: string;
  demo_mode?: boolean;
}

export interface TurnResponse {
  response_text: string;
  state: string;
  session_ended: boolean;
  booking_confirmed?: boolean;
  appointment_id?: string | null;
  confirmation_code?: string | null;
}

export interface SessionEndResponse {
  session_id: string;
  ended: boolean;
  ended_at: string;
}
