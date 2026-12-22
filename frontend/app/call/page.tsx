'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { type FormEvent, useEffect, useRef, useState } from 'react';
import StateBadge from '@/components/StateBadge';
import { endSession, sendTurn, startSession } from '@/services/conversationService';
import type { ChatMessage } from '@/types/conversation';
import type { FSMState } from '@/types/session';

const BAR_COUNT = 40;

type CallStatus = 'connecting' | 'idle' | 'listening' | 'processing' | 'speaking' | 'ended';

interface SpeechRecognitionAlternative {
  readonly transcript: string;
}
interface SpeechRecognitionResult {
  readonly [index: number]: SpeechRecognitionAlternative | undefined;
}
interface SpeechRecognitionResultList {
  readonly [index: number]: SpeechRecognitionResult | undefined;
}
interface SpeechRecognitionEvent extends Event {
  readonly results: SpeechRecognitionResultList;
}
interface SpeechRecognitionErrorEvent extends Event {
  readonly error: string;
}
interface SpeechRecognitionInstance {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onstart: ((ev: Event) => void) | null;
  onend: ((ev: Event) => void) | null;
  onresult: ((ev: SpeechRecognitionEvent) => void) | null;
  onerror: ((ev: SpeechRecognitionErrorEvent) => void) | null;
  start(): void;
  abort(): void;
}
type SpeechRecognitionCtor = new () => SpeechRecognitionInstance;

const VALID_FSM_STATES: ReadonlySet<string> = new Set<FSMState>([
  'GREETING',
  'CONSENT_DATA',
  'IDENTIFY',
  'RETRIEVE_OR_CREATE',
  'VISIT_INTAKE',
  'SLOT_SEARCH',
  'INSURANCE_CHECK',
  'CONFIRM',
  'BOOK',
  'CLOSING',
  'HUMAN_HANDOFF',
  'ERROR_FALLBACK',
]);

function asFsmState(value: string | undefined): FSMState {
  if (value && VALID_FSM_STATES.has(value)) {
    return value as FSMState;
  }
  return 'CONSENT_DATA';
}

function getSpeechRecognitionCtor(): SpeechRecognitionCtor | undefined {
  if (typeof window === 'undefined') return undefined;
  const w = window as Window &
    typeof globalThis & {
      SpeechRecognition?: SpeechRecognitionCtor;
      webkitSpeechRecognition?: SpeechRecognitionCtor;
    };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition;
}

const STATUS_LABEL: Record<CallStatus, string> = {
  connecting: 'Connecting...',
  idle: 'Tap mic or type below',
  listening: 'Listening...',
  processing: 'Processing...',
  speaking: 'AI Speaking...',
  ended: 'Call Ended',
};

const CALL_STEPS: Array<{ key: string; label: string; states: FSMState[] }> = [
  { key: 'consent',   label: 'Consent',   states: ['GREETING', 'CONSENT_DATA'] },
  { key: 'identify',  label: 'Identify',  states: ['IDENTIFY', 'RETRIEVE_OR_CREATE'] },
  { key: 'visit',     label: 'Visit',     states: ['VISIT_INTAKE'] },
  { key: 'slots',     label: 'Slots',     states: ['SLOT_SEARCH'] },
  { key: 'insurance', label: 'Insurance', states: ['INSURANCE_CHECK'] },
  { key: 'confirm',   label: 'Confirm',   states: ['CONFIRM', 'BOOK'] },
  { key: 'done',      label: 'Booked',    states: ['CLOSING'] },
];

const QUICK_REPLIES: Partial<Record<FSMState, string[]>> = {
  CONSENT_DATA: ['Yes, I consent', 'Talk to a person'],
  IDENTIFY: ['Sarah Johnson 1985-04-12 5550001001', 'Talk to a person'],
  RETRIEVE_OR_CREATE: ['Continue'],
  VISIT_INTAKE: ['Annual checkup at Downtown', 'Follow-up at Northside'],
  SLOT_SEARCH: ['Search slots', 'Option 1', 'Option 2'],
  INSURANCE_CHECK: ['BlueCross MBR12345', 'Self-pay'],
  CONFIRM: ['Yes, confirm booking', 'Change time'],
  BOOK: ['Confirm booking'],
};

function stepIndexForState(state: FSMState): number {
  const idx = CALL_STEPS.findIndex((step) => step.states.includes(state));
  return idx === -1 ? -1 : idx;
}

export default function CallPage(): JSX.Element {
  const router = useRouter();
  const [status, setStatus] = useState<CallStatus>('connecting');
  const [fsmState, setFsmState] = useState<FSMState>('CONSENT_DATA');
  const [demoMode, setDemoMode] = useState(false);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [confirmationCode, setConfirmationCode] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [textInput, setTextInput] = useState('');
  const [seconds, setSeconds] = useState(0);
  const [speechSupported, setSpeechSupported] = useState(true);

  const secondsRef = useRef(0);
  const sessionIdRef = useRef<string | null>(null);
  const sessionEndedRef = useRef(false);
  const statusRef = useRef<CallStatus>('connecting');
  const turnInProgressRef = useRef(false);
  const recognitionRef = useRef<SpeechRecognitionInstance | null>(null);
  const waveformRef = useRef<HTMLDivElement>(null);
  const barsRef = useRef<HTMLDivElement[]>([]);
  const rafRef = useRef<number | null>(null);
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const chatRef = useRef<HTMLDivElement>(null);

  // ── Timer ──────────────────────────────────────────────────────────────────
  useEffect(() => {
    const id = setInterval(() => {
      if (!sessionEndedRef.current) {
        secondsRef.current += 1;
        setSeconds(secondsRef.current);
      }
    }, 1000);
    return (): void => clearInterval(id);
  }, []);

  // ── Waveform ───────────────────────────────────────────────────────────────
  useEffect(() => {
    const el = waveformRef.current;
    if (el === null) return;
    el.innerHTML = '';
    barsRef.current = [];
    for (let i = 0; i < BAR_COUNT; i++) {
      const bar = document.createElement('div');
      bar.className = 'wave-bar w-1.5 bg-primary rounded-full opacity-60';
      bar.style.height = `${Math.random() * 60 + 10}%`;
      el.appendChild(bar);
      barsRef.current.push(bar);
    }
    function animate(): void {
      const active =
        statusRef.current === 'listening' || statusRef.current === 'speaking';
      barsRef.current.forEach((bar) => {
        const h = active ? Math.random() * 80 + 15 : Math.random() * 20 + 8;
        bar.style.height = `${h}%`;
        if (h > 60) bar.classList.replace('bg-primary', 'bg-secondary');
        else bar.classList.replace('bg-secondary', 'bg-primary');
      });
      timeoutRef.current = setTimeout(() => {
        rafRef.current = requestAnimationFrame(animate);
      }, 150);
    }
    rafRef.current = requestAnimationFrame(animate);
    return (): void => {
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
      if (timeoutRef.current !== null) clearTimeout(timeoutRef.current);
    };
  }, []);

  // ── Auto-scroll ────────────────────────────────────────────────────────────
  useEffect(() => {
    if (chatRef.current) chatRef.current.scrollTop = chatRef.current.scrollHeight;
  }, [messages]);

  statusRef.current = status;

  const addMessageRef = useRef<(role: 'ai' | 'user', text: string) => void>(() => {});
  addMessageRef.current = (role: 'ai' | 'user', text: string): void => {
    const s = secondsRef.current;
    const time = `${Math.floor(s / 60).toString().padStart(2, '0')}:${(s % 60).toString().padStart(2, '0')}`;
    setMessages((prev) => [...prev, { role, text, time }]);
  };

  const listenRef = useRef<() => void>(() => {});
  const submitTurnRef = useRef<(text: string) => void>(() => {});

  const speakRef = useRef<(text: string, autoListen?: boolean) => void>(() => {});
  speakRef.current = (text: string, autoListen = true): void => {
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) {
      statusRef.current = sessionEndedRef.current ? 'ended' : 'idle';
      setStatus(statusRef.current);
      return;
    }
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.rate = 1.0;
    setStatus('speaking');
    statusRef.current = 'speaking';

    let fired = false;
    const onDone = (): void => {
      if (fired) return;
      fired = true;
      clearTimeout(fallback);
      window.speechSynthesis.cancel();
      const nextStatus: CallStatus = sessionEndedRef.current ? 'ended' : 'idle';
      statusRef.current = nextStatus;
      setStatus(nextStatus);
      if (autoListen && !sessionEndedRef.current) {
        setTimeout(() => listenRef.current(), 700);
      }
    };

    const wordCount = text.trim().split(/\s+/).length;
    const estimatedMs = Math.min((wordCount / 150) * 60_000 + 3_000, 30_000);
    const fallback = setTimeout(onDone, estimatedMs);
    utterance.onend = onDone;
    utterance.onerror = (): void => {
      if (!fired) {
        fired = true;
        clearTimeout(fallback);
        const nextStatus: CallStatus = sessionEndedRef.current ? 'ended' : 'idle';
        statusRef.current = nextStatus;
        setStatus(nextStatus);
      }
    };
    window.speechSynthesis.speak(utterance);
  };

  submitTurnRef.current = (rawText: string): void => {
    const text = rawText.trim();
    const sid = sessionIdRef.current;
    if (!text || !sid || sessionEndedRef.current || turnInProgressRef.current) return;

    turnInProgressRef.current = true;
    recognitionRef.current?.abort();
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }

    addMessageRef.current('user', text);
    statusRef.current = 'processing';
    setStatus('processing');

    sendTurn(sid, text)
      .then((res) => {
        setFsmState(asFsmState(res.state));
        if (res.confirmation_code) {
          setConfirmationCode(res.confirmation_code);
        }
        addMessageRef.current('ai', res.response_text);
        if (res.session_ended) {
          sessionEndedRef.current = true;
          turnInProgressRef.current = false;
          setStatus('ended');
          speakRef.current(res.response_text, false);
        } else {
          turnInProgressRef.current = false;
          speakRef.current(res.response_text);
        }
      })
      .catch(() => {
        turnInProgressRef.current = false;
        addMessageRef.current('ai', 'Connection error. Please try speaking or typing again.');
        statusRef.current = 'idle';
        setStatus('idle');
      });
  };

  listenRef.current = (): void => {
    const sid = sessionIdRef.current;
    if (!sid || sessionEndedRef.current) return;
    if (statusRef.current !== 'idle') return;

    const SpeechRec = getSpeechRecognitionCtor();
    if (!SpeechRec) return;

    recognitionRef.current?.abort();
    const recognition = new SpeechRec();
    recognition.continuous = false;
    recognition.interimResults = false;
    recognition.lang = 'en-US';
    recognitionRef.current = recognition;

    recognition.onstart = (): void => {
      statusRef.current = 'listening';
      setStatus('listening');
    };
    recognition.onend = (): void => {
      if (statusRef.current === 'listening') {
        statusRef.current = 'idle';
        setStatus('idle');
        if (!turnInProgressRef.current && !sessionEndedRef.current) {
          setTimeout(() => listenRef.current(), 300);
        }
      }
    };

    recognition.onresult = (event: SpeechRecognitionEvent): void => {
      const alt = event.results[0]?.[0];
      if (!alt) return;
      submitTurnRef.current(alt.transcript);
    };

    recognition.onerror = (event: SpeechRecognitionErrorEvent): void => {
      if (event.error !== 'no-speech') {
        statusRef.current = 'idle';
        setStatus('idle');
      }
    };

    recognition.start();
  };

  // ── Initialize session on mount ────────────────────────────────────────────
  const initializedRef = useRef(false);

  useEffect(() => {
    if (initializedRef.current) return;
    initializedRef.current = true;

    if (!getSpeechRecognitionCtor()) setSpeechSupported(false);

    startSession()
      .then(({ session_id, greeting, state, demo_mode }) => {
        sessionIdRef.current = session_id;
        setSessionId(session_id);
        setFsmState(asFsmState(state));
        setDemoMode(Boolean(demo_mode));
        addMessageRef.current('ai', greeting);
        speakRef.current(greeting);
      })
      .catch(() => {
        addMessageRef.current(
          'ai',
          'Unable to connect to VocalHealth AI. Please check the backend is running.',
        );
        sessionEndedRef.current = true;
        setStatus('ended');
      });
  }, []);

  // ── Controls ───────────────────────────────────────────────────────────────
  const handleMicClick = (): void => {
    if (sessionEndedRef.current || status === 'processing') return;
    if (status === 'listening') {
      recognitionRef.current?.abort();
      statusRef.current = 'idle';
      setStatus('idle');
      return;
    }
    window.speechSynthesis.cancel();
    turnInProgressRef.current = false;
    statusRef.current = 'idle';
    listenRef.current();
  };

  const handleTextSubmit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    if (!textInput.trim() || status === 'processing' || sessionEndedRef.current) return;
    const value = textInput;
    setTextInput('');
    submitTurnRef.current(value);
  };

  const handleEndCall = async (): Promise<void> => {
    window.speechSynthesis.cancel();
    recognitionRef.current?.abort();
    sessionEndedRef.current = true;
    setStatus('ended');
    const sid = sessionIdRef.current;
    if (sid) {
      try {
        await endSession(sid);
      } catch {
        // Navigate regardless if backend is unreachable
      }
      router.push(`/confirmation?session_id=${encodeURIComponent(sid)}`);
      return;
    }
    router.push('/confirmation');
  };

  const mins = Math.floor(seconds / 60).toString().padStart(2, '0');
  const secs = (seconds % 60).toString().padStart(2, '0');
  const micActive = status === 'listening';
  const micDisabled = !speechSupported || status === 'ended' || status === 'processing';
  const confirmationHref = sessionId
    ? `/confirmation?session_id=${encodeURIComponent(sessionId)}`
    : '/confirmation';
  const currentStepIdx = stepIndexForState(fsmState);
  const quickReplies =
    status === 'ended' || status === 'connecting' || status === 'processing'
      ? []
      : (QUICK_REPLIES[fsmState] ?? []);

  return (
    <>
      {/* Top Nav */}
      <header className="fixed top-0 left-0 w-full z-50 flex justify-between items-center px-margin-mobile md:px-margin-desktop h-16 bg-surface/70 backdrop-blur-xl shadow-sm">
        <Link href="/" className="flex items-center gap-base">
          <span className="material-symbols-outlined text-primary text-headline-md fill-icon">
            health_and_safety
          </span>
          <span className="font-headline-md text-headline-md font-bold text-primary">
            VocalHealth AI
          </span>
        </Link>
        <div className="flex items-center gap-md">
          {demoMode && (
            <span className="hidden sm:inline-flex items-center rounded-full bg-tertiary-fixed px-sm py-xs font-label-caps text-label-caps text-on-tertiary-fixed-variant">
              DEMO MODE
            </span>
          )}
          <StateBadge state={fsmState} />
          <Link
            href="/dashboard"
            aria-label="Dashboard"
            className="material-symbols-outlined text-on-surface-variant hover:text-primary transition-colors duration-300 ease-out active:scale-95"
          >
            dashboard
          </Link>
          <Link
            href="/health"
            aria-label="Service health"
            className="material-symbols-outlined text-on-surface-variant hover:text-primary transition-colors duration-300 ease-out active:scale-95"
          >
            monitor_heart
          </Link>
        </div>
      </header>

      {/* Main */}
      <main className="flex-grow pt-24 pb-12 px-margin-mobile md:px-margin-desktop flex flex-col md:flex-row gap-lg">
        {/* ── Voice Interface ─────────────────────────────────────────────── */}
        <section className="flex-grow flex flex-col items-center justify-center relative bg-surface-container-lowest rounded-xl shadow-sm border border-outline-variant p-lg overflow-hidden">
          <div className="absolute inset-0 pointer-events-none opacity-20 overflow-hidden">
            <div className="absolute -top-1/4 -left-1/4 w-1/2 h-1/2 bg-primary rounded-full blur-[120px] animate-pulse-glow" />
            <div
              className="absolute -bottom-1/4 -right-1/4 w-1/2 h-1/2 bg-secondary rounded-full blur-[120px] animate-pulse-glow"
              style={{ animationDelay: '1s' }}
            />
          </div>

          {/* Live 7-stage FSM progress stepper */}
          <ol className="z-10 mb-lg flex flex-wrap items-center justify-center gap-xs w-full max-w-xl">
            {CALL_STEPS.map((step, index) => {
              const completed =
                currentStepIdx > index ||
                (confirmationCode !== null && index === CALL_STEPS.length - 1);
              const active = currentStepIdx === index && !completed;
              return (
                <li
                  key={step.key}
                  className={`flex items-center gap-xs rounded-full px-sm py-xs font-caption text-caption border transition-colors ${
                    completed
                      ? 'bg-secondary-container text-on-secondary-container border-secondary/30'
                      : active
                      ? 'bg-primary text-on-primary border-primary'
                      : 'bg-surface-container-low text-outline border-outline-variant'
                  }`}
                >
                  <span className="font-bold">{completed ? '✓' : index + 1}</span>
                  <span>{step.label}</span>
                </li>
              );
            })}
          </ol>

          {/* AI Avatar */}
          <div className="flex flex-col items-center gap-sm mb-lg z-10">
            <div
              className={`w-24 h-24 rounded-full bg-primary-fixed-dim flex items-center justify-center shadow-lg border-4 transition-all duration-300 ${
                micActive
                  ? 'border-secondary animate-pulse'
                  : status === 'speaking'
                  ? 'border-primary animate-pulse'
                  : 'border-surface-container-highest'
              }`}
            >
              <span className="material-symbols-outlined text-primary text-[48px] fill-icon">
                neurology
              </span>
            </div>
            <h1 className="font-headline-md text-headline-md text-primary">Aura AI</h1>
            <p
              className={`font-label-caps text-label-caps tracking-widest uppercase transition-colors ${
                micActive
                  ? 'text-secondary'
                  : status === 'processing'
                  ? 'text-tertiary'
                  : status === 'speaking'
                  ? 'text-primary'
                  : status === 'ended'
                  ? 'text-error'
                  : 'text-on-surface-variant'
              }`}
            >
              {STATUS_LABEL[status]}
            </p>
          </div>

          {/* Waveform */}
          <div
            ref={waveformRef}
            className="flex items-center justify-center gap-1 h-24 mb-lg z-10 w-full max-w-lg"
          />

          {confirmationCode !== null && (
            <div className="mb-lg z-10 flex flex-col items-center gap-sm rounded-xl border border-secondary bg-secondary-container/40 px-md py-sm text-center">
              <p className="font-label-caps text-label-caps text-secondary">
                APPOINTMENT CONFIRMED · {confirmationCode}
              </p>
              <Link
                href={confirmationHref}
                className="inline-flex items-center gap-xs rounded-full bg-secondary px-md py-xs font-label-caps text-label-caps text-on-secondary hover:opacity-90 transition-opacity"
              >
                <span className="material-symbols-outlined text-[18px]">check_circle</span>
                View Confirmation &amp; Receipt
              </Link>
            </div>
          )}

          {!speechSupported && (
            <div className="mb-lg z-10 px-md py-sm bg-surface-container-high text-on-surface-variant rounded-lg font-body-md text-center max-w-sm border border-outline-variant">
              Browser voice input is unavailable here — use the text input or quick replies in the transcription panel.
            </div>
          )}

          {/* Controls */}
          <div className="flex flex-col items-center gap-md z-10 w-full max-w-md">
            <div className="font-label-caps text-label-caps text-primary tracking-widest mb-base">
              {mins}:{secs}
            </div>
            <div className="flex items-center gap-lg">
              {/* Mic */}
              <button
                type="button"
                onClick={handleMicClick}
                disabled={micDisabled}
                aria-label={micActive ? 'Stop listening' : 'Start listening'}
                className={`w-16 h-16 rounded-full flex items-center justify-center border transition-all duration-300 group ${
                  micActive
                    ? 'bg-secondary border-secondary'
                    : 'border-outline-variant hover:bg-surface-container-high'
                } disabled:opacity-40 disabled:cursor-not-allowed`}
              >
                <span
                  className={`material-symbols-outlined group-active:scale-90 transition-colors ${
                    micActive ? 'text-on-secondary' : 'text-on-surface-variant'
                  }`}
                >
                  {micActive ? 'mic' : 'mic_none'}
                </span>
              </button>

              {/* End call */}
              <button
                type="button"
                onClick={() => {
                  void handleEndCall();
                }}
                aria-label="End call"
                className="w-20 h-20 rounded-full bg-error text-on-error flex items-center justify-center shadow-lg shadow-error/20 hover:scale-105 active:scale-95 transition-all duration-300"
              >
                <span className="material-symbols-outlined text-[32px] fill-icon">call_end</span>
              </button>

              {/* Volume / stop AI speech */}
              <button
                type="button"
                onClick={() => {
                  window.speechSynthesis.cancel();
                  if (!sessionEndedRef.current) setStatus('idle');
                }}
                aria-label="Mute AI speech"
                className="w-16 h-16 rounded-full flex items-center justify-center border border-outline-variant hover:bg-surface-container-high transition-all duration-300 group"
              >
                <span className="material-symbols-outlined text-on-surface-variant group-active:scale-90">
                  {status === 'speaking' ? 'volume_off' : 'volume_up'}
                </span>
              </button>
            </div>
          </div>
        </section>

        {/* ── Live Transcription Panel ─────────────────────────────────────── */}
        <aside className="w-full md:w-[400px] flex flex-col bg-surface-container-low rounded-xl border border-outline-variant h-[calc(100vh-200px)] sticky top-24">
          <div className="p-md border-b border-outline-variant flex justify-between items-center bg-surface-container rounded-t-xl">
            <h2 className="font-label-caps text-label-caps text-primary uppercase">
              Live Transcription
            </h2>
            <span
              className={`w-2 h-2 rounded-full ${
                status === 'ended' ? 'bg-error' : 'bg-secondary animate-pulse'
              }`}
            />
          </div>

          <div ref={chatRef} className="flex-grow overflow-y-auto p-md space-y-md scroll-smooth">
            {messages.length === 0 && (
              <p className="font-body-md text-on-surface-variant text-center mt-lg italic">
                Connecting to Aura AI...
              </p>
            )}
            {messages.map((msg, i) =>
              msg.role === 'ai' ? (
                <div key={i} className="flex flex-col items-start gap-xs max-w-[85%]">
                  <div className="bg-primary-container text-on-primary-container p-sm rounded-xl rounded-tl-none font-body-md shadow-sm">
                    {msg.text}
                  </div>
                  <span className="font-caption text-caption text-on-surface-variant ml-xs">
                    Aura AI • {msg.time}
                  </span>
                </div>
              ) : (
                <div key={i} className="flex flex-col items-end gap-xs ml-auto max-w-[85%]">
                  <div className="bg-surface-container-highest text-on-surface p-sm rounded-xl rounded-tr-none font-body-md shadow-sm border border-outline-variant">
                    {msg.text}
                  </div>
                  <span className="font-caption text-caption text-on-surface-variant mr-xs">
                    You • {msg.time}
                  </span>
                </div>
              ),
            )}

            {status === 'processing' && (
              <div className="flex flex-col items-start gap-xs max-w-[85%] animate-pulse">
                <div className="bg-primary-container/30 text-primary p-sm rounded-xl rounded-tl-none font-body-md italic text-sm">
                  Aura is thinking...
                </div>
              </div>
            )}
          </div>

          {/* Quick reply chips + text fallback input + HIPAA notice */}
          <div className="p-md bg-surface-container-high border-t border-outline-variant rounded-b-xl space-y-sm">
            {quickReplies.length > 0 && (
              <div className="flex flex-wrap gap-xs">
                {quickReplies.map((reply) => (
                  <button
                    key={reply}
                    type="button"
                    onClick={() => submitTurnRef.current(reply)}
                    className="rounded-full border border-outline-variant bg-surface-container-lowest px-sm py-xs font-caption text-caption text-primary hover:bg-primary hover:text-on-primary transition-colors"
                  >
                    {reply}
                  </button>
                ))}
              </div>
            )}
            <form onSubmit={handleTextSubmit} className="flex items-center gap-xs">
              <input
                type="text"
                value={textInput}
                onChange={(e) => setTextInput(e.target.value)}
                disabled={status === 'ended' || status === 'connecting' || status === 'processing'}
                placeholder={
                  status === 'ended' ? 'Call has ended' : 'Type a response (optional)...'
                }
                className="flex-1 rounded-full border border-outline-variant bg-surface-container-lowest px-md py-xs font-body-md text-on-surface placeholder:text-outline focus:border-primary focus:outline-none disabled:opacity-50"
              />
              <button
                type="submit"
                disabled={
                  !textInput.trim() ||
                  status === 'ended' ||
                  status === 'connecting' ||
                  status === 'processing'
                }
                aria-label="Send message"
                className="h-9 w-9 rounded-full bg-primary text-on-primary flex items-center justify-center hover:opacity-90 disabled:opacity-40 transition-opacity"
              >
                <span className="material-symbols-outlined text-[18px]">send</span>
              </button>
            </form>
            <div className="flex items-center gap-sm px-sm py-xs bg-surface-container-lowest rounded-full border border-outline-variant">
              <span className="material-symbols-outlined text-outline text-sm">info</span>
              <p className="font-caption text-caption text-on-surface-variant">
                Secure HIPAA-aligned audited session
              </p>
            </div>
          </div>
        </aside>
      </main>

      {/* Footer */}
      <footer className="w-full py-md px-margin-mobile md:px-margin-desktop flex flex-col md:flex-row justify-between items-center gap-sm bg-surface-container border-t border-outline-variant">
        <div className="font-label-caps text-label-caps text-on-surface-variant">
          VocalHealth AI
        </div>
        <p className="font-caption text-caption text-secondary">
          © 2026 VocalHealth AI. HIPAA Aligned &amp; Audited.
        </p>
        <div className="flex gap-md">
          <Link
            className="font-caption text-caption text-on-surface-variant hover:text-primary underline transition-all duration-300"
            href="/dashboard"
          >
            Dashboard
          </Link>
          <Link
            className="font-caption text-caption text-on-surface-variant hover:text-primary underline transition-all duration-300"
            href="/health"
          >
            System Health
          </Link>
        </div>
      </footer>
    </>
  );
}
