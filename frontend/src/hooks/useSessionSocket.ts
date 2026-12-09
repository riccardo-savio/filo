import { useCallback, useEffect, useRef, useState } from "react";
import { wsUrl } from "../lib/api";
import type { WSEvent } from "../lib/types";
import { parseWSEvent } from "../lib/wsEvents";

interface UseSessionSocketOpts {
  sessionId: string | null;
  /** Every well-formed server event (see lib/wsEvents). */
  onEvent: (event: WSEvent) => void;
  /** Connection-level failures. */
  onError?: (msg: string) => void;
  /** Called with the close code when the server (or the network) closes
   * the socket; 4005 means the session ended. */
  onClose?: (code: number) => void;
}

const CODE_ANOTHER_ACTIVE = 4001;
const ANOTHER_ACTIVE_MSG = "another session is active";
const MAX_RETRIES = 3;
const RETRY_DELAY_MS = 500;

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
    let retries = 0;
    let retryTimer: number | undefined;
    let disposed = false;

    const connect = () => {
      const ws = new WebSocket(wsUrl(sessionId));
      ws.binaryType = "arraybuffer";
      socketRef.current = ws;
      // Events from a socket we already replaced or closed are ignored.
      const isCurrent = () => socketRef.current === ws;

      ws.onopen = () => {
        if (isCurrent()) setStatus({ sessionId, state: "open" });
      };
      ws.onclose = (ev) => {
        if (!isCurrent()) return;
        // After a reload the server may not have paused the previous socket
        // yet and refuses the new one: retry a few times before giving up.
        if (ev.code === CODE_ANOTHER_ACTIVE) {
          if (retries < MAX_RETRIES && !disposed) {
            retries += 1;
            retryTimer = window.setTimeout(connect, RETRY_DELAY_MS);
            return;
          }
          handlersRef.current.onError?.("un'altra sessione è già attiva");
        }
        setStatus({ sessionId, state: "closed" });
        handlersRef.current.onClose?.(ev.code);
      };
      ws.onerror = () => {
        if (isCurrent()) {
          handlersRef.current.onError?.("connessione WebSocket fallita");
        }
      };
      ws.onmessage = (ev) => {
        if (!isCurrent()) return;
        const event = parseWSEvent(ev.data);
        if (!event) return;
        // The server sends this just before closing with 4001; the close
        // code already drives the retry, so the event is not an error.
        if (event.type === "error" && event.message === ANOTHER_ACTIVE_MSG) {
          return;
        }
        handlersRef.current.onEvent(event);
      };
    };
    connect();

    return () => {
      disposed = true;
      window.clearTimeout(retryTimer);
      const ws = socketRef.current;
      socketRef.current = null;
      ws?.close();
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
