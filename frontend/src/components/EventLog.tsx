import { useEffect, useRef } from "react";
import type { LogEntry } from "../lib/types";

interface Props {
  entries: LogEntry[];
  sessionId: string | null;
  clock: { offset_ms: number; rtt_ms: number | null } | null;
}

export function EventLog({ entries, sessionId, clock }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current?.scrollTo({ top: ref.current.scrollHeight });
  }, [entries.length]);
  return (
    <div className="card">
      <div className="card-head">
        <h2 className="card-title">Messages</h2>
        <span className="sub mono">
          {sessionId ? `/ws/verify/${sessionId.slice(0, 8)}…` : "not connected"}
          {clock ? ` · offset ${clock.offset_ms.toFixed(0)} ms · rtt ${clock.rtt_ms?.toFixed(0)} ms` : ""}
        </span>
      </div>
      <div className="log mono" ref={ref}>
        {entries.length === 0 && <span className="empty">Events between the browser and FastAPI appear here.</span>}
        {entries.map((e) => (
          <div key={e.id} className={`log-${e.dir}`}>
            <span className="log-t">{new Date(e.t).toLocaleTimeString([], { hour12: false })}</span>
            <span className="log-dir">{e.dir === "in" ? "←" : e.dir === "out" ? "→" : "•"}</span>
            <span>{e.text}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
