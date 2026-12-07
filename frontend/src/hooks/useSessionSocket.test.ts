import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useSessionSocket } from "./useSessionSocket";

class FakeWebSocket {
  static OPEN = 1;
  static instances: FakeWebSocket[] = [];
  readyState = 0;
  binaryType = "";
  onopen: (() => void) | null = null;
  onclose: ((ev: { code: number }) => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  serverSend(data: unknown) {
    this.onmessage?.({ data: JSON.stringify(data) });
  }
  constructor(public url: string) {
    FakeWebSocket.instances.push(this);
  }
  close() {}
  send() {}
  serverClose(code: number) {
    this.onclose?.({ code });
  }
}

const last = () => FakeWebSocket.instances[FakeWebSocket.instances.length - 1];

beforeEach(() => {
  vi.useFakeTimers();
  FakeWebSocket.instances = [];
  vi.stubGlobal("WebSocket", FakeWebSocket);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function setup() {
  const onError = vi.fn();
  const onClose = vi.fn();
  renderHook(() =>
    useSessionSocket({ sessionId: "s1", onEvent: vi.fn(), onError, onClose }),
  );
  return { onError, onClose };
}

describe("useSessionSocket", () => {
  it("retries up to 3 times, 500 ms apart, on close code 4001", () => {
    const { onError, onClose } = setup();
    expect(FakeWebSocket.instances).toHaveLength(1);

    for (let attempt = 1; attempt <= 3; attempt++) {
      act(() => last().serverClose(4001));
      expect(FakeWebSocket.instances).toHaveLength(attempt);
      act(() => {
        vi.advanceTimersByTime(499);
      });
      expect(FakeWebSocket.instances).toHaveLength(attempt);
      act(() => {
        vi.advanceTimersByTime(1);
      });
      expect(FakeWebSocket.instances).toHaveLength(attempt + 1);
    }
    expect(onError).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();

    act(() => last().serverClose(4001));
    expect(FakeWebSocket.instances).toHaveLength(4);
    expect(onError).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledWith(4001);
  });

  it("ignores the 4001 error event so retries leave no banner", () => {
    const onEvent = vi.fn();
    const onError = vi.fn();
    renderHook(() => useSessionSocket({ sessionId: "s1", onEvent, onError }));
    act(() => {
      last().serverSend({
        type: "error",
        message: "another session is active",
      });
      last().serverClose(4001);
      vi.advanceTimersByTime(500);
    });
    act(() => last().serverSend({ type: "transcript_set", text: "ciao" }));
    expect(onEvent).toHaveBeenCalledTimes(1);
    expect(onEvent).toHaveBeenCalledWith({
      type: "transcript_set",
      text: "ciao",
    });
    expect(onError).not.toHaveBeenCalled();
  });

  it("does not retry on other close codes", () => {
    const { onError, onClose } = setup();
    act(() => FakeWebSocket.instances[0].serverClose(4005));
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(FakeWebSocket.instances).toHaveLength(1);
    expect(onError).not.toHaveBeenCalled();
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledWith(4005);
  });
});
