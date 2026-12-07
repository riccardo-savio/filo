import { useCallback, useEffect, useRef, useState } from "react";
import { wsUrl } from "../lib/api";
import type {
  ChecklistItem,
  DevLogEntry,
  Suggestion,
  WSEvent,
} from "../lib/types";

interface UseSessionSocketOpts {
  sessionId: string | null;
  onTranscript: (text: string) => void;
  onChecklist: (items: ChecklistItem[]) => void;
  onSuggestions?: (suggestions: Suggestion[]) => void;
  onLog?: (entry: DevLogEntry) => void;
  onError?: (msg: string) => void;
  /** Called when the server (or the network) closes the socket. */
  onClose?: () => void;
}

export type ConnState = "idle" | "connecting" | "open" | "closed";

interface SocketStatus {
  sessionId: string;
  state: "open" | "closed";
}

export function useSessionSocket(opts: UseSessionSocketOpts) {
  const { sessionId } = opts;
  const [status, setStatus] = useState<SocketStatus | null>(null);
  const socketRef = useRef<WebSocket | null>(null);

  // Latest callbacks, so the socket effect only depends on `sessionId`.
  const handlersRef = useRef(opts);
  useEffect(() => {
    handlersRef.current = opts;
  });

  useEffect(() => {
    if (!sessionId) return;
    const ws = new WebSocket(wsUrl(sessionId));
    ws.binaryType = "arraybuffer";
    socketRef.current = ws;
    // Events from a socket we already replaced or closed are ignored.
    const isCurrent = () => socketRef.current === ws;

    ws.onopen = () => {
      if (isCurrent()) setStatus({ sessionId, state: "open" });
    };
    ws.onclose = () => {
      if (!isCurrent()) return;
      setStatus({ sessionId, state: "closed" });
      handlersRef.current.onClose?.();
    };
    ws.onerror = () => {
      if (isCurrent()) {
        handlersRef.current.onError?.("connessione WebSocket fallita");
      }
    };
    ws.onmessage = (ev) => {
      if (!isCurrent()) return;
      const h = handlersRef.current;
      try {
        const data = JSON.parse(ev.data as string) as WSEvent;
        switch (data.type) {
          case "transcript_set":
            h.onTranscript(data.text);
            break;
          case "checklist_delta":
            h.onChecklist(data.items);
            break;
          case "suggestions_set":
            h.onSuggestions?.(data.suggestions);
            break;
          case "log":
            h.onLog?.({
              ts: Date.now(),
              source: data.source,
              level: data.level,
              message: data.message,
            });
            break;
          case "error":
            h.onError?.(data.message);
            break;
        }
      } catch {
        // non-JSON payloads are not expected from the backend
      }
    };

    return () => {
      socketRef.current = null;
      ws.close();
    };
  }, [sessionId]);

  let state: ConnState = "idle";
  if (sessionId) {
    state = status?.sessionId === sessionId ? status.state : "connecting";
  }

  const sendAudio = useCallback(async (blob: Blob) => {
    const ws = socketRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    const buf = await blob.arrayBuffer();
    ws.send(buf);
  }, []);

  // Text already recognised in the browser (Chrome Web Speech API).
  const sendText = useCallback((text: string) => {
    const ws = socketRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    ws.send(JSON.stringify({ type: "transcript_text", text }));
  }, []);

  return { state, sendAudio, sendText };
}
