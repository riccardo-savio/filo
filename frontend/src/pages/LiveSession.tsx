import { useCallback, useState } from "react";
import { AddItemForm } from "../components/AddItemForm";
import { Checklist } from "../components/Checklist";
import { DevLog } from "../components/DevLog";
import { SessionControls } from "../components/SessionControls";
import { Suggestions } from "../components/Suggestions";
import { Transcript } from "../components/Transcript";
import { useAudioCapture } from "../hooks/useAudioCapture";
import { useBrowserSpeech } from "../hooks/useBrowserSpeech";
import { useDemoTranscript } from "../hooks/useDemoTranscript";
import { useSessionSocket } from "../hooks/useSessionSocket";
import { api } from "../lib/api";
import type {
  AudioSource,
  ChecklistItem,
  DevLogEntry,
  Session,
  Suggestion,
} from "../lib/types";

interface Props {
  session: Session;
  onExit: () => void;
}

const MAX_LOG_ENTRIES = 300;

export function LiveSession({ session, onExit }: Props) {
  const [items, setItems] = useState<ChecklistItem[]>(session.items);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [transcript, setTranscript] = useState<string>(session.transcript);
  const [logs, setLogs] = useState<DevLogEntry[]>([]);
  const [source, setSource] = useState<AudioSource>("microphone");
  const [startedAt, setStartedAt] = useState<Date | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [socketActive, setSocketActive] = useState(false);
  const [showTranscript, setShowTranscript] = useState(false);

  const appendLog = useCallback((entry: DevLogEntry) => {
    setLogs((prev) => {
      const next = [...prev, entry];
      return next.length > MAX_LOG_ENTRIES
        ? next.slice(next.length - MAX_LOG_ENTRIES)
        : next;
    });
  }, []);

  const {
    state: wsState,
    sendAudio,
    sendText,
  } = useSessionSocket({
    sessionId: socketActive ? session.id : null,
    onTranscript: setTranscript,
    onChecklist: setItems,
    onSuggestions: setSuggestions,
    onLog: appendLog,
    onError: setError,
    onClose: handleSocketClosed,
  });

  const onChunk = useCallback(
    (blob: Blob) => {
      void sendAudio(blob);
    },
    [sendAudio],
  );

  const onSkipped = useCallback(
    (info: { reason: string; peakRms: number }) => {
      appendLog({
        ts: Date.now(),
        source: "vad",
        level: "debug",
        message: `skip clip — ${info.reason}`,
      });
    },
    [appendLog],
  );

  const audio = useAudioCapture({
    onChunk,
    onSkipped,
    onError: (err) => setError(err.message),
  });

  const speech = useBrowserSpeech({
    onText: sendText,
    onError: (err) => setError(err.message),
  });

  const demo = useDemoTranscript({ onText: sendText });

  const recording = audio.recording || speech.recording || demo.recording;

  async function handleStart() {
    setError(null);
    setSocketActive(true);
    setStartedAt(new Date());
    if (source === "chrome") speech.start();
    else if (source === "demo") demo.start();
    else await audio.start(source);
  }

  async function handleStop() {
    audio.stop();
    speech.stop();
    demo.stop();
    setSocketActive(false);
    setStartedAt(null);
    try {
      await api.endSession(session.id);
    } catch {
      // non-fatal: runtime persists on disconnect
    }
  }

  async function handleAdd(
    title: string,
    description: string | null,
  ): Promise<void> {
    await api.addItem(session.id, { title, description });
  }

  async function handleAcceptSuggestion(id: string): Promise<void> {
    await api.acceptSuggestion(session.id, id);
  }

  async function handleRejectSuggestion(id: string): Promise<void> {
    await api.rejectSuggestion(session.id, id);
  }

  // Server closed the socket (session ended elsewhere, backend restart):
  // stop capturing so we don't record into the void.
  function handleSocketClosed() {
    audio.stop();
    speech.stop();
    demo.stop();
    setStartedAt(null);
  }

  return (
    <div className="h-screen overflow-hidden flex flex-col bg-slate-100">
      <SessionControls
        title={session.title}
        startedAt={startedAt}
        source={source}
        recording={recording}
        onSourceChange={setSource}
        onStart={handleStart}
        onStop={handleStop}
      />
      {error && (
        <div className="px-4 py-2 bg-rose-50 text-rose-800 text-sm border-b border-rose-200">
          {error}
        </div>
      )}
      <main className="flex-1 grid md:grid-cols-2 gap-4 p-4 min-h-0">
        {/* Checklist panel */}
        <section className="flex flex-col min-h-0 rounded-xl bg-white shadow-sm border border-slate-200">
          <header className="px-4 py-3 border-b border-slate-200 flex items-baseline justify-between">
            <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-600">
              Checklist
            </h2>
            <span className="text-xs text-slate-400 tabular-nums">
              {items.filter((i) => i.state === "discussed").length}/
              {items.length} discussi
            </span>
          </header>
          <div className="flex-1 overflow-y-auto p-4">
            <Checklist items={items} />
            <AddItemForm onAdd={handleAdd} />
          </div>
        </section>

        {/* Suggestions panel */}
        <section className="flex flex-col min-h-0 rounded-xl bg-white shadow-sm border border-slate-200">
          <header className="px-4 py-3 border-b border-slate-200 flex items-baseline justify-between">
            <div className="flex items-center gap-2">
              <span
                className={`inline-block w-2 h-2 rounded-full ${
                  suggestions.length > 0
                    ? "bg-amber-400 animate-pulse"
                    : "bg-slate-300"
                }`}
              />
              <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-600">
                Suggerimenti
              </h2>
            </div>
            <span className="text-xs text-slate-400 tabular-nums">
              {suggestions.length === 0 ? "—" : suggestions.length}
            </span>
          </header>
          <div className="flex-1 overflow-y-auto p-4 flex flex-col">
            <Suggestions
              suggestions={suggestions}
              onAccept={handleAcceptSuggestion}
              onReject={handleRejectSuggestion}
            />
          </div>
        </section>
      </main>

      {/* Collapsed-by-default transcript — trusted, de-emphasized */}
      <aside className="border-t border-slate-200 bg-white">
        <button
          type="button"
          onClick={() => setShowTranscript((v) => !v)}
          className="w-full flex items-center justify-between px-4 py-2 text-xs uppercase tracking-wider text-slate-500 hover:text-slate-800"
        >
          <span>
            Trascrizione{" "}
            <span className="normal-case text-slate-400">
              · {transcript.split(/\s+/).filter(Boolean).length} parole
            </span>
          </span>
          <span>{showTranscript ? "nascondi" : "mostra"}</span>
        </button>
        {showTranscript && (
          <div className="h-40 px-4 pb-3">
            <Transcript text={transcript} />
          </div>
        )}
      </aside>

      <DevLog entries={logs} />

      <footer className="p-2 border-t border-slate-200 bg-white text-xs text-slate-500 flex justify-between">
        <span>
          WebSocket: <span className="tabular-nums">{wsState}</span>
        </span>
        <button
          type="button"
          onClick={onExit}
          className="text-slate-700 hover:text-slate-900"
        >
          ← torna al setup
        </button>
      </footer>
    </div>
  );
}
