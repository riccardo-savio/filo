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
}

export type ConnState = "idle" | "connecting" | "open" | "closed";

export function useSessionSocket({
  sessionId,
  onTranscript,
  onChecklist,
  onSuggestions,
  onLog,
  onError,
}: UseSessionSocketOpts) {
  const [state, setState] = useState<ConnState>("idle");
  const socketRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    if (!sessionId) return;
    setState("connecting");
    const ws = new WebSocket(wsUrl(sessionId));
    ws.binaryType = "arraybuffer";
    socketRef.current = ws;

    ws.onopen = () => setState("open");
    ws.onclose = () => setState("closed");
    ws.onerror = () => onError?.("connessione WebSocket fallita");
    ws.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data as string) as WSEvent;
        switch (data.type) {
          case "transcript_set":
            onTranscript(data.text);
            break;
          case "checklist_delta":
            onChecklist(data.items);
            break;
          case "suggestions_set":
            onSuggestions?.(data.suggestions);
            break;
          case "log":
            onLog?.({
              ts: Date.now(),
              source: data.source,
              level: data.level,
              message: data.message,
            });
            break;
          case "error":
            onError?.(data.message);
            break;
        }
      } catch {
        // non-JSON payloads are not expected from the backend
      }
    };

    return () => {
      ws.close();
      socketRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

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
