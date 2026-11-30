import { useState } from "react";
import type { TurnResult } from "../lib/types";

interface Props {
  results: TurnResult[];
  nTurns: number;
}

const HUMAN_BAND: [number, number] = [300, 1100];
const W = 420, H = 230, M = { top: 18, right: 12, bottom: 34, left: 52 };

/** Time-to-first-speech per turn against the natural human band. One series -> no legend. */
export function LatencyChart({ results, nTurns }: Props) {
  const [hover, setHover] = useState<number | null>(null);
  const maxVal = Math.max(2500, ...results.map((r) => r.features.ttfs_ms));
  const yMax = Math.ceil(maxVal / 500) * 500;
  const iw = W - M.left - M.right, ih = H - M.top - M.bottom;
  const y = (v: number) => M.top + ih - (v / yMax) * ih;
  const slot = iw / nTurns;
  const barW = Math.min(56, slot * 0.45);
  const ticks = Array.from({ length: yMax / 500 + 1 }, (_, i) => i * 500);
  const hovered = results.find((r) => r.turn === hover);

  return (
    <div className="card">
      <div className="card-head">
        <h2 className="card-title">Reaction time per answer</h2>
        <span className="sub">ms</span>
      </div>
      <div className="chart-wrap">
        <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img"
          aria-label={`Bar chart of time to first speech per turn. ${results.map((r) => `Turn ${r.turn + 1}: ${r.features.ttfs_ms.toFixed(0)} ms`).join(". ")}`}>
          {/* human band */}
          <rect x={M.left} width={iw} y={y(HUMAN_BAND[1])} height={y(HUMAN_BAND[0]) - y(HUMAN_BAND[1])} className="band" />
          {ticks.map((t) => (
            <g key={t}>
              <line x1={M.left} x2={M.left + iw} y1={y(t)} y2={y(t)} className="grid-line" />
              <text x={M.left - 8} y={y(t) + 4} className="axis-label" textAnchor="end">{t}</text>
            </g>
          ))}
          {Array.from({ length: nTurns }, (_, i) => {
            const cx = M.left + slot * i + slot / 2;
            const r = results.find((x) => x.turn === i);
            const v = r?.features.ttfs_ms ?? 0;
            const top = y(v), h = M.top + ih - top;
            return (
              <g key={i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
                <rect x={cx - slot / 2} y={M.top} width={slot} height={ih} fill="transparent" />
                {r && (
                  <>
                    <path className={`bar ${hover === i ? "bar-hover" : ""}`}
                      d={`M${cx - barW / 2},${M.top + ih} V${top + Math.min(4, h)} q0,-4 4,-4 h${barW - 8} q4,0 4,4 V${M.top + ih} Z`} />
                    <text x={cx} y={top - 6} className="value-label" textAnchor="middle">{v.toFixed(0)}</text>
                  </>
                )}
                <text x={cx} y={H - 12} className="axis-label" textAnchor="middle">Turn {i + 1}</text>
              </g>
            );
          })}
          <line x1={M.left} x2={M.left + iw} y1={M.top + ih} y2={M.top + ih} className="axis-line" />
        </svg>
        {hovered && (
          <div className="tooltip" style={{ left: `${((M.left + slot * hovered.turn + slot / 2) / W) * 100}%` }}>
            <strong>Turn {hovered.turn + 1} · {hovered.features.category}</strong>
            <span>TTFS <b>{hovered.features.ttfs_ms.toFixed(0)} ms</b></span>
            <span>Duration <b>{hovered.features.speech_duration_ms.toFixed(0)} ms</b></span>
            <span>Correctness <b>{(hovered.features.correctness_score * 100).toFixed(0)}%</b></span>
          </div>
        )}
      </div>
      <p className="hint"><span className="band-swatch" aria-hidden /> The shaded band is where people answer ({HUMAN_BAND[0]}–{HUMAN_BAND[1]} ms).</p>
    </div>
  );
}
