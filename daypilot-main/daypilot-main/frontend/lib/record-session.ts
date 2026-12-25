type Result = { 0: { transcript: string } };
type Recognition = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onstart: (() => void) | null;
  onresult: ((event: { results: ArrayLike<Result> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
};
type SpeechWindow = Window & { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition };

export function getRecognizer() {
  const host = window as SpeechWindow;
  return window.isSecureContext && (host.SpeechRecognition ?? host.webkitSpeechRecognition);
}

const hints: Record<string,string> = {
  'not-allowed': 'Allow microphone access in your browser or type your plan.',
  'audio-capture': 'Check your microphone connection or type your plan.',
  'no-speech': 'No speech detected. Record again or type your plan.',
  network: 'The speech service lost its connection. Check the transcript and try again.'
};

export function recordSession(r: Recognition, language: string, prefix: string, callbacks: {
  ready(): void;
  transcript(text: string): void;
  finish(text: string, review: boolean, message: string): void;
}) {
  let started = false, ended = false;
  let intent: 'review' | 'edit' | undefined;
  let words = '';
  let lastSound = 0;
  let lastWord = 0;
  let timer: ReturnType<typeof setTimeout>;
  const value = () => [prefix.trim(), words].filter(Boolean).join(' ');

  function release() {
    ended = true;
    clearTimeout(timer);
    r.onstart = r.onend = r.onresult = r.onerror = null;
  }
  function complete(error?: string) {
    if (ended) return;
    release();
    const edit = intent === 'edit';
    const message = edit ? '' : error || (!words ? hints['no-speech'] : '');
    callbacks.finish(value(), !edit && !message && !!words, message);
  }
  function stop(action: 'edit' | 'review') {
    if (ended || intent) return;
    intent = action;
    clearTimeout(timer);
    if (!started) {
      complete();
      r.abort();
      return;
    }
    // Allow the service to replace interim words with its final transcript.
    timer = setTimeout(() => { complete(); r.abort(); }, 1600);
    try { r.stop(); } catch { complete(); }
  }
  function checkSilence() {
    if (ended || intent) return;
    // Briefly extend the grace period for live audio while recognition catches up.
    // Persistent background noise alone must never keep a session open.
    const cutoff = words ? Math.min(lastWord + 8500, Math.max(lastWord, lastSound) + 3200) : lastWord + 10000;
    const left = cutoff - Date.now();
    if (left > 0) timer = setTimeout(checkSilence, left);
    else stop('review');
  }

  r.lang = language;
  r.continuous = r.interimResults = true;
  r.onstart = () => {
    clearTimeout(timer);
    started = true;
    lastWord = Date.now();
    callbacks.ready();
    checkSilence();
  };
  r.onresult = e => {
    const next = Array.from(e.results, row => row[0].transcript.trim()).filter(Boolean).join(' ');
    if (!next || words === next) return;
    lastWord = Date.now();
    words = next;
    callbacks.transcript(value());
    if (!intent) {
      clearTimeout(timer);
      checkSilence();
    }
  };
  r.onerror = e => complete(e.error === 'no-speech' && words ? undefined :
    hints[e.error] ?? 'Recording stopped. Please check the transcript.');
  r.onend = () => complete();
  return {
    start() {
      timer = setTimeout(() => {
        complete('Microphone access timed out. Check permissions or type your plan.');
        r.abort();
      }, 25000);
      try { r.start(); } catch { complete('Could not start recording. Try typing your plan.'); }
    },
    sound() { lastSound = Date.now(); },
    stop,
    cancel() {
      if (ended) return;
      release();
      r.abort();
    }
  };
}
