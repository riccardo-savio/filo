import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { AddItemForm } from "../components/AddItemForm";
import { Notes } from "../components/Notes";
import { Checklist } from "../components/Checklist";
import { DevLog } from "../components/DevLog";
import {
  IconChecklist,
  IconClose,
  IconLog,
  IconPlus,
  IconSparkle,
  IconTranscript,
} from "../components/icons";
import { SessionControls } from "../components/SessionControls";
import { SideRail, type PanelId, type RailPanel } from "../components/SideRail";
import { SubtitleStrip } from "../components/SubtitleStrip";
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

/** Focus the rail control (icon or "Aggiungi checklist") of a panel. */
function focusRailEntry(rail: HTMLElement | null, id: PanelId) {
  rail?.querySelector<HTMLElement>(`[data-panel-id="${id}"]`)?.focus();
}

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
  // Side panel picked on the rail (one at a time); see openPanel below.
  const [activePanel, setActivePanel] = useState<PanelId | null>(null);
  const panelRef = useRef<HTMLElement>(null);
  const railRef = useRef<HTMLDivElement>(null);
  const notesRef = useRef<HTMLElement>(null);
  const prevOpenPanel = useRef<PanelId | null>(null);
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

  const panels: RailPanel[] = [
    {
      id: "checklist",
      label: "Checklist",
      icon: <IconChecklist />,
      badge: items.filter((i) => i.state === "candidate").length,
      visible: items.length > 0,
    },
    {
      id: "suggestions",
      label: "Suggerimenti",
      icon: <IconSparkle />,
      badge: suggestions.length,
      visible: !ended,
    },
    {
      id: "transcript",
      label: "Trascrizione completa",
      icon: <IconTranscript />,
    },
    { id: "log", label: "Dev log", icon: <IconLog /> },
  ];

  // The checklist panel also opens from "Aggiungi checklist" while there are
  // no items yet; a panel whose content no longer applies closes by itself.
  const canOpen = (id: PanelId) =>
    id === "checklist"
      ? items.length > 0 || !ended
      : panels.find((p) => p.id === id)?.visible !== false;
  const openPanel =
    activePanel !== null && canOpen(activePanel) ? activePanel : null;
  const openLabel = panels.find((p) => p.id === openPanel)?.label;

  useEffect(() => {
    const prev = prevOpenPanel.current;
    prevOpenPanel.current = openPanel;
    if (openPanel !== null) {
      panelRef.current?.focus();
      return;
    }
    // Closed by itself (its entry disappeared, e.g. the session ended):
    // don't strand keyboard focus on <body>.
    if (prev !== null && document.activeElement === document.body)
      notesRef.current?.focus();
  }, [openPanel]);

  // Escape closes the open panel wherever the focus is, unless the focused
  // control already used the key.
  useEffect(() => {
    if (openPanel === null) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented || e.isComposing) return;
      setActivePanel(null);
      focusRailEntry(railRef.current, openPanel);
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [openPanel]);

  function togglePanel(id: PanelId) {
    setActivePanel(openPanel === id ? null : id);
  }

  function closePanel() {
    setActivePanel(null);
    if (openPanel !== null) focusRailEntry(railRef.current, openPanel);
  }

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-ink-900">
      <SessionControls
        title={session.title}
        startedAt={startedAt}
        source={source}
        recording={recording}
        getLevel={
          source === "chrome" || source === "demo" ? undefined : audio.getLevel
        }
        ended={ended}
        ending={ending}
        offline={wsState !== "open"}
        onSourceChange={setSource}
        onStart={handleStart}
        onStop={stopCapture}
        onEnd={() => void handleEnd()}
      />
      {connectionLost && !ended && (
        <div className="flex shrink-0 items-center gap-3 border-b border-warn/30 bg-warn/10 px-4 py-1.5 text-sm text-warn">
          <span>Connessione persa</span>
          <button
            type="button"
            onClick={handleReconnect}
            className="btn px-2.5 py-0.5 text-xs"
          >
            Riconnetti
          </button>
        </div>
      )}
      {error && (
        <div className="shrink-0 border-b border-bad/30 bg-bad/10 px-4 py-1.5 text-sm text-bad">
          {error}
        </div>
      )}

      <div className="relative flex min-h-0 flex-1">
        {/* Notes: a centered document that scrolls on its own. Side panels
            overlay it (absolute) so they never squeeze its width. */}
        <main className="min-w-0 flex-1 overflow-y-auto px-4 py-6 md:px-8">
          <div className="mx-auto w-full max-w-[860px] space-y-4">
            {ended && <WikiSummary sessionId={session.id} onError={setError} />}
            <section
              ref={notesRef}
              tabIndex={-1}
              aria-label="Appunti"
              className="panel px-6 py-5 outline-none shadow-[0_0_0_1px_rgb(124_92_255/0.2),0_0_40px_rgb(124_92_255/0.1)] md:px-10"
            >
              <h2 className="label mb-3">Appunti</h2>
              {notesLoaded ? (
                <Notes
                  sessionId={session.id}
                  sections={notes}
                  readOnly={ended}
                  onError={setError}
                />
              ) : (
                <p className="text-sm text-ink-300">Caricamento appunti…</p>
              )}
            </section>
          </div>
        </main>

        {openPanel !== null && (
          <section
            ref={panelRef}
            tabIndex={-1}
            aria-label={openLabel}
            className="panel slide-in-right absolute bottom-3 right-[52px] top-3 z-10 flex w-[380px] max-w-[calc(100%-64px)] flex-col shadow-2xl shadow-black/50 outline-none focus-visible:border-violet/60"
          >
            <header className="flex items-center justify-between gap-2 border-b border-ink-600 px-4 py-2.5">
              <h2 className="label">{openLabel}</h2>
              <div className="flex items-center gap-2">
                {openPanel === "checklist" && items.length > 0 && (
                  <span className="text-xs tabular-nums text-ink-300">
                    {items.filter((i) => i.state === "discussed").length}/
                    {items.length} discussi
                  </span>
                )}
                {openPanel === "transcript" && (
                  <span className="text-xs tabular-nums text-ink-300">
                    {transcript.split(/\s+/).filter(Boolean).length} parole
                  </span>
                )}
                <button
                  type="button"
                  aria-label="Chiudi pannello"
                  onClick={closePanel}
                  className="btn-ghost h-7 w-7 p-0"
                >
                  <IconClose width={16} height={16} />
                </button>
              </div>
            </header>
            <div className="flex min-h-0 flex-1 flex-col overflow-y-auto p-4">
              {openPanel === "checklist" && (
                <>
                  <Checklist items={items} />
                  {!ended && <AddItemForm onAdd={handleAdd} />}
                </>
              )}
              {openPanel === "suggestions" && (
                <Suggestions
                  suggestions={suggestions}
                  onAccept={handleAcceptSuggestion}
                  onReject={handleRejectSuggestion}
                />
              )}
              {openPanel === "transcript" && (
                <div className="min-h-0 flex-1">
                  <Transcript text={transcript} />
                </div>
              )}
              {openPanel === "log" && <DevLog entries={logs} />}
            </div>
          </section>
        )}

        <div ref={railRef} className="flex">
          <SideRail
            panels={panels}
            activeId={openPanel}
            onToggle={togglePanel}
            footer={
              items.length === 0 &&
              !ended && (
                <button
                  type="button"
                  data-panel-id="checklist"
                  aria-label="Aggiungi checklist"
                  aria-expanded={openPanel === "checklist"}
                  title="Aggiungi checklist"
                  onClick={() => togglePanel("checklist")}
                  className={`focus-ring flex h-9 w-9 items-center justify-center rounded-lg border border-dashed transition-colors ${
                    openPanel === "checklist"
                      ? "border-violet/40 bg-violet/20 text-white"
                      : "border-ink-600 text-ink-300 hover:bg-ink-700 hover:text-ink-100"
                  }`}
                >
                  <IconPlus />
                </button>
              )
            }
          />
        </div>
      </div>

      {!ended && <SubtitleStrip text={transcript} />}

      <footer className="flex shrink-0 justify-between border-t border-ink-600 px-4 py-1.5 text-xs text-ink-300">
        <span>
          WebSocket: <span className="tabular-nums">{wsState}</span>
        </span>
        <button
          type="button"
          onClick={onExit}
          className="focus-ring rounded hover:text-ink-100"
        >
          ← torna al setup
        </button>
      </footer>
    </div>
  );
}
