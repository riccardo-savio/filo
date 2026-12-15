import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { AddItemForm } from "../components/AddItemForm";
import { Notes } from "../components/Notes";
import { Checklist } from "../components/Checklist";
import { DevLog } from "../components/DevLog";
import { SessionControls } from "../components/SessionControls";
import { Suggestions } from "../components/Suggestions";
import { Transcript } from "../components/Transcript";
import { WikiSummary } from "../components/WikiSummary";
import { useAudioCapture } from "../hooks/useAudioCapture";
import { useBrowserSpeech } from "../hooks/useBrowserSpeech";
import { useDemoTranscript } from "../hooks/useDemoTranscript";
import { useSessionSocket } from "../hooks/useSessionSocket";
import { api } from "../lib/api";
import { flushPendingSaves } from "../lib/pendingSaves";
import type {
  AudioSource,
  DevLogEntry,
  NoteSection,
  Session,
} from "../lib/types";
import { initLiveState, liveSessionReducer } from "../state/liveSession";

interface Props {
  session: Session;
  onExit: () => void;
}

/** Close code: the session ended (via /end elsewhere, or already ended). */
const CODE_SESSION_ENDED = 4005;

export function LiveSession({ session, onExit }: Props) {
  const [live, dispatch] = useReducer(
    liveSessionReducer,
    session,
    initLiveState,
  );
  const { items, suggestions, transcript, logs, error, notes, ended } = live;
  const [source, setSource] = useState<AudioSource>("microphone");
  const [startedAt, setStartedAt] = useState<Date | null>(null);
  // The socket is open for the whole life of an unfinished session; Avvia /
  // Interrompi only start and stop audio capture.
  const [socketActive, setSocketActive] = useState(session.ended_at === null);
  const [connectionLost, setConnectionLost] = useState(false);
  const [ending, setEnding] = useState(false);
  const [showTranscript, setShowTranscript] = useState(false);
  const [showChecklistForm, setShowChecklistForm] = useState(false);
  // <Notes> flags blocks added after its first render as "nuovo": mount it
  // only once the server's full snapshot arrived so a reload or resume does
  // not flag every existing block.
  const [notesLoaded, setNotesLoaded] = useState(false);
  // Mirrors notesLoaded for the REST fallback, which must not overwrite a
  // notes_set that arrived while it was in flight.
  const notesLoadedRef = useRef(false);
  const notesRequested = useRef(false);

  const setError = useCallback(
    (message: string | null) => dispatch({ type: "error", message }),
    [],
  );
  const appendLog = useCallback(
    (entry: DevLogEntry) => dispatch({ type: "log", entry }),
    [],
  );

  const loadNotes = useCallback((sections: NoteSection[]) => {
    notesLoadedRef.current = true;
    setNotesLoaded(true);
    dispatch({
      type: "ws",
      event: { type: "notes_set", sections },
      ts: Date.now(),
    });
  }, []);

  const socketSessionId = socketActive && !ended ? session.id : null;
  const {
    state: wsState,
    sendAudio,
    sendText,
  } = useSessionSocket({
    sessionId: socketSessionId,
    onEvent: (event) => {
      if (event.type === "notes_set") loadNotes(event.sections);
      else dispatch({ type: "ws", event, ts: Date.now() });
    },
    onError: setError,
    onClose: handleSocketClosed,
  });

  // Without a socket (session ended, or connecting gave up) no notes_set
  // will come: load the notes once over REST instead.
  useEffect(() => {
    if (socketSessionId !== null || notesLoaded || notesRequested.current)
      return;
    notesRequested.current = true;
    api.listNotes(session.id).then(
      (sections) => {
        if (!notesLoadedRef.current) loadNotes(sections);
      },
      () => setError("Impossibile caricare gli appunti"),
    );
  }, [socketSessionId, notesLoaded, session.id, loadNotes, setError]);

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
    setStartedAt(new Date());
    if (source === "chrome") speech.start();
    else if (source === "demo") demo.start();
    else await audio.start(source);
  }

  function stopCapture() {
    audio.stop();
    speech.stop();
    demo.stop();
    setStartedAt(null);
  }

  async function handleEnd() {
    setEnding(true);
    stopCapture();
    // Let in-flight note edits land before the session is ended (409 after).
    await flushPendingSaves();
    setSocketActive(false);
    try {
      await api.endSession(session.id);
      dispatch({ type: "ended" });
    } catch {
      setError("Impossibile terminare la sessione");
      setSocketActive(true);
    } finally {
      setEnding(false);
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

  // Server close: stop capturing so we don't record into the void. 4005 means
  // the session was ended elsewhere; anything else (network, backend restart)
  // offers a reconnect. Our own closes never reach here.
  function handleSocketClosed(code: number) {
    stopCapture();
    setSocketActive(false);
    if (code === CODE_SESSION_ENDED) dispatch({ type: "ended" });
    else setConnectionLost(true);
  }

  function handleReconnect() {
    setError(null);
    setConnectionLost(false);
    setSocketActive(true);
  }

  return (
    <div className="h-screen overflow-hidden flex flex-col bg-slate-100">
      <SessionControls
        title={session.title}
        startedAt={startedAt}
        source={source}
        recording={recording}
        ended={ended}
        ending={ending}
        offline={wsState !== "open"}
        onSourceChange={setSource}
        onStart={handleStart}
        onStop={stopCapture}
        onEnd={() => void handleEnd()}
      />
      {connectionLost && !ended && (
        <div className="px-4 py-2 bg-amber-50 text-amber-900 text-sm border-b border-amber-200 flex items-center gap-3">
          <span>Connessione persa</span>
          <button
            type="button"
            onClick={handleReconnect}
            className="px-3 py-1 rounded bg-amber-600 text-white hover:bg-amber-700"
          >
            Riconnetti
          </button>
        </div>
      )}
      {error && (
        <div className="px-4 py-2 bg-rose-50 text-rose-800 text-sm border-b border-rose-200">
          {error}
        </div>
      )}
      <main className="flex-1 grid md:grid-cols-[2fr_1fr] gap-4 p-4 min-h-0">
        {/* Notes panel */}
        <section className="flex flex-col min-h-0 rounded-xl bg-white shadow-sm border border-slate-200">
          <header className="px-4 py-3 border-b border-slate-200">
            <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-600">
              Appunti
            </h2>
          </header>
          <div className="flex-1 overflow-y-auto p-4 space-y-4">
            {ended && <WikiSummary sessionId={session.id} onError={setError} />}
            {notesLoaded ? (
              <Notes
                sessionId={session.id}
                sections={notes}
                readOnly={ended}
                onError={setError}
              />
            ) : (
              <p className="text-sm text-slate-400">Caricamento appunti…</p>
            )}
          </div>
        </section>

        <div className="flex flex-col gap-4 min-h-0">
          {/* Checklist panel: only when there are items (or on demand) */}
          {items.length > 0 ? (
            <section className="flex flex-col min-h-0 flex-1 rounded-xl bg-white shadow-sm border border-slate-200">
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
                {!ended && <AddItemForm onAdd={handleAdd} />}
              </div>
            </section>
          ) : (
            !ended && (
              <div>
                <button
                  type="button"
                  onClick={() => setShowChecklistForm((v) => !v)}
                  className="text-sm text-slate-600 hover:text-slate-900"
                >
                  + checklist
                </button>
                {showChecklistForm && <AddItemForm onAdd={handleAdd} />}
              </div>
            )
          )}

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
        </div>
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
