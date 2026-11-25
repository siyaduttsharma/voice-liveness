import type { Mode, ServerMsg } from "./types";

/** High-resolution epoch milliseconds - the clock every client timestamp uses. */
export const nowMs = (): number => performance.timeOrigin + performance.now();

export function wsUrl(sessionId: string): string {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  return `${proto}://${location.host}/ws/verify/${sessionId}`;
}

type Listener = (msg: ServerMsg) => void;

/**
 * Thin WebSocket wrapper for /ws/verify/{id}:
 *  - NTP-style clock sync (N pings; server keeps the min-RTT sample)
 *  - JSON send/receive with an outbound hook for the event log
 */
export class VerifySocket {
  private ws: WebSocket | null = null;
  private listeners = new Set<Listener>();
  private pendingSync = new Map<number, (tServer: number) => void>();
  onSend?: (msg: Record<string, unknown>) => void;
  onClose?: () => void;

  constructor(public readonly sessionId: string) {}

  connect(): Promise<void> {
    return new Promise((resolve, reject) => {
      const ws = new WebSocket(wsUrl(this.sessionId));
      this.ws = ws;
      ws.onopen = () => resolve();
      ws.onerror = () => reject(new Error("WebSocket connection failed"));
      ws.onclose = () => this.onClose?.();
      ws.onmessage = (ev) => {
        const msg = JSON.parse(ev.data) as ServerMsg;
        if (msg.type === "sync_ack") {
          this.pendingSync.get(msg.t_client)?.(msg.t_server);
          this.pendingSync.delete(msg.t_client);
        }
        this.listeners.forEach((l) => l(msg));
      };
    });
  }

  on(listener: Listener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  send(msg: Record<string, unknown>, quiet = false): void {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(msg));
      if (!quiet) this.onSend?.(msg);
    }
  }

  hello(mode: Mode): void {
    this.send({ type: "hello", mode });
  }

  /** Measure the client/server clock offset; the server uses it to map our timestamps onto its clock. */
  async syncClock(rounds = 5): Promise<void> {
    const samples: [number, number, number][] = [];
    for (let i = 0; i < rounds; i++) {
      const tSend = nowMs();
      const tServer = await new Promise<number>((resolve) => {
        this.pendingSync.set(tSend, resolve);
        this.send({ type: "sync", t_client: tSend }, true);
      });
      samples.push([tSend, tServer, nowMs()]);
    }
    this.send({ type: "sync_report", samples });
  }

  close(): void {
    this.onClose = undefined;
    this.ws?.close();
    this.ws = null;
    this.listeners.clear();
  }
}
