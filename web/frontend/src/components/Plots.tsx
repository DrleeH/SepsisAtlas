import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import { fmtN, fmtP } from "../api";

type Point = Record<string, unknown>;

/** Pixel height shared by the two charts in one overview row. 0 keeps the natural height. */
export const OverviewFrame = createContext(0);

function useHostWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const read = () => {
      const next = Math.round(el.clientWidth);
      setWidth((prev) => (next > 40 && Math.abs(next - prev) > 2 ? next : prev));
    };
    read();
    const observer = new ResizeObserver(read);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
}

function negLog10(v: unknown): number {
  const n = Number(v);
  if (!Number.isFinite(n) || n <= 0) return 0;
  return Math.min(-Math.log10(n), 30);
}

export function VolcanoPlot({
  points,
  xKey = "logFC",
  yKey = "p_value",
}: {
  points: Point[];
  xKey?: string;
  yKey?: string;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    let raf = 0;
    const paint = () => {
      const dpr = window.devicePixelRatio || 1;
      const w = canvas.clientWidth;
      const h = canvas.clientHeight;
      if (w < 8 || h < 8) {
        raf = window.requestAnimationFrame(paint);
        return;
      }
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const pad = { l: 48, r: 16, t: 12, b: 36 };
      const xs = points.map((p) => Number(p[xKey])).filter(Number.isFinite);
      const ys = points.map((p) => negLog10(p[yKey]));
      if (!xs.length) return;
      const xmin = Math.min(-1, ...xs);
      const xmax = Math.max(1, ...xs);
      const ymax = Math.max(2, ...ys);
      const x = (v: number) => pad.l + ((v - xmin) / (xmax - xmin)) * (w - pad.l - pad.r);
      const y = (v: number) => h - pad.b - (v / ymax) * (h - pad.t - pad.b);
      ctx.strokeStyle = "#d9e0ec";
      ctx.beginPath();
      ctx.moveTo(pad.l, pad.t);
      ctx.lineTo(pad.l, h - pad.b);
      ctx.lineTo(w - pad.r, h - pad.b);
      ctx.stroke();
      ctx.beginPath();
      ctx.setLineDash([3, 4]);
      ctx.moveTo(x(0), pad.t);
      ctx.lineTo(x(0), h - pad.b);
      const ysig = y(-Math.log10(0.05));
      ctx.moveTo(pad.l, ysig);
      ctx.lineTo(w - pad.r, ysig);
      ctx.stroke();
      ctx.setLineDash([]);
      for (const p of points) {
        const xv = Number(p[xKey]);
        const yv = negLog10(p[yKey]);
        if (!Number.isFinite(xv)) continue;
        const sig = p.sig === true || (Number(p[yKey]) < 0.05 && Number.isFinite(Number(p[yKey])));
        const fc = Number(p.logFC ?? p[xKey]);
        ctx.fillStyle = !sig ? "#9aa3b2" : fc > 0 ? "#c0392b" : "#2471a3";
        ctx.globalAlpha = sig ? 0.8 : 0.35;
        ctx.beginPath();
        ctx.arc(x(xv), y(yv), sig ? 2.6 : 1.6, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      ctx.fillStyle = "#5b6780";
      ctx.font = "11px 'IBM Plex Sans'";
      ctx.textAlign = "center";
      ctx.fillText(xKey === "mean_slope" ? "mean slope" : xKey === "logFC" ? "logFC" : xKey, w / 2, h - 8);
      ctx.save();
      ctx.translate(14, h / 2);
      ctx.rotate(-Math.PI / 2);
      const ylab =
        yKey === "p_value" ? "-log10(P)" : yKey === "fdr" || yKey === "slope_fdr" ? "-log10(FDR)" : `-log10(${yKey})`;
      ctx.fillText(ylab, 0, 0);
      ctx.restore();
    };
    raf = window.requestAnimationFrame(paint);
    return () => window.cancelAnimationFrame(raf);
  }, [points, xKey, yKey]);
  return <canvas ref={ref} />;
}

export function FdrVolcano({
  points,
  fcCut = 0.5,
  fdrCut = 0.05,
  activeIds = [],
  onPick,
}: {
  points: Point[];
  fcCut?: number;
  fdrCut?: number;
  activeIds?: string[];
  onPick?: (dataset: string) => void;
}) {
  const active = new Set(activeIds);
  const pts = points
    .map((p) => ({ dataset: String(p.dataset || ""), fc: Number(p.logFC), fdr: Number(p.fdr) }))
    .filter((p) => Number.isFinite(p.fc) && Number.isFinite(p.fdr) && p.fdr > 0 && p.fdr <= 1)
    .sort((a, b) => Number(active.has(a.dataset)) - Number(active.has(b.dataset)));
  const xOf = (fdr: number) => Math.min(-Math.log10(Math.max(fdr, 1e-16)), 16);
  const xs = pts.map((p) => xOf(p.fdr));
  const ys = pts.map((p) => p.fc);
  const xmax = Math.max(xOf(fdrCut) + 0.35, ...(xs.length ? xs : [2]), 2);
  const ymin = Math.min(-1, -fcCut, ...(ys.length ? ys : [-1]));
  const ymax = Math.max(1, fcCut, ...(ys.length ? ys : [1]));
  const pad = { l: 58, r: 14, t: 22, b: 46 };
  const w = 360;
  const h = 320;
  const X = (v: number) => pad.l + (v / xmax) * (w - pad.l - pad.r);
  const Y = (v: number) => pad.t + ((ymax - v) / (ymax - ymin)) * (h - pad.t - pad.b);
  const xTicks: number[] = [];
  for (const fdr of [0.05, 1, 0.01, 0.001, 0.0001]) {
    if (xOf(fdr) > xmax + 0.08) continue;
    if (xTicks.some((kept) => Math.abs(X(xOf(fdr)) - X(xOf(kept))) < 36)) continue;
    xTicks.push(fdr);
  }
  const ySpan = ymax - ymin;
  const yStep = ySpan > 8 ? 2 : ySpan > 4 ? 1 : 0.5;
  const yTicks: number[] = [];
  for (let v = Math.ceil(ymin / yStep) * yStep; v <= ymax + 1e-6; v += yStep) yTicks.push(Math.round(v * 10) / 10);
  return (
    <svg viewBox={`0 0 ${w} ${h}`} role="img">
      {yTicks.map((tick) => (
        <g key={`y-${tick}`}>
          <line x1={pad.l} y1={Y(tick)} x2={w - pad.r} y2={Y(tick)} stroke="#efeae2" />
          <text x={pad.l - 6} y={Y(tick) + 4} textAnchor="end" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
            {tick}
          </text>
        </g>
      ))}
      <line x1={X(xOf(fdrCut))} y1={pad.t} x2={X(xOf(fdrCut))} y2={h - pad.b} stroke="#cfc6b8" strokeDasharray="3 4" />
      <line x1={pad.l} y1={Y(fcCut)} x2={w - pad.r} y2={Y(fcCut)} stroke="#cfc6b8" strokeDasharray="3 4" />
      <line x1={pad.l} y1={Y(-fcCut)} x2={w - pad.r} y2={Y(-fcCut)} stroke="#cfc6b8" strokeDasharray="3 4" />
      <line x1={pad.l} y1={h - pad.b} x2={w - pad.r} y2={h - pad.b} stroke="#cfc6b8" />
      <line x1={pad.l} y1={pad.t} x2={pad.l} y2={h - pad.b} stroke="#cfc6b8" />
      {xTicks.map((fdr) => (
        <text key={fdr} x={X(xOf(fdr))} y={h - pad.b + 16} textAnchor="middle" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
          {fdr}
        </text>
      ))}
      {pts.map((p, i) => {
        const high = p.fdr < fdrCut && p.fc >= fcCut;
        const low = p.fdr < fdrCut && p.fc <= -fcCut;
        const on = !!p.dataset && active.has(p.dataset);
        return (
          <g
            key={`${p.dataset}-${i}`}
            style={{ cursor: p.dataset && onPick ? "pointer" : "default" }}
            onClick={() => p.dataset && onPick?.(p.dataset)}
          >
            <circle cx={X(xOf(p.fdr))} cy={Y(p.fc)} r={7} fill="transparent" />
            <circle
              cx={X(xOf(p.fdr))}
              cy={Y(p.fc)}
              r={high || low ? 2.8 : 2}
              fill={high ? "#c0392b" : low ? "#2471a3" : "#b0b7c3"}
              fillOpacity={high || low ? 0.85 : 0.55}
              stroke={on ? "#1a5276" : "none"}
              strokeWidth={on ? 1.4 : 0}
            />
            <title>{`${p.dataset} · logFC ${p.fc.toFixed(2)} · FDR ${p.fdr}`}</title>
          </g>
        );
      })}
      <rect x={pad.l} y={4} width={9} height={9} fill="#c0392b" />
      <text x={pad.l + 12} y={12} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">
        High
      </text>
      <rect x={pad.l + 52} y={4} width={9} height={9} fill="#2471a3" />
      <text x={pad.l + 64} y={12} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">
        Low
      </text>
      <text x={(pad.l + w - pad.r) / 2} y={h - 4} textAnchor="middle" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
        FDR
      </text>
      <text x={18} y={(pad.t + h - pad.b) / 2} textAnchor="middle" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans" transform={`rotate(-90 18 ${(pad.t + h - pad.b) / 2})`}>
        logFC
      </text>
    </svg>
  );
}

type StimulusPoint = {
  stimulus: string;
  sample: string;
  species: string;
  fc: number;
  fdr: number;
};

export function StimulusDots({
  points,
  active = "",
  onPick,
  fcCut = 0.5,
  fdrCut = 0.05,
}: {
  points: Point[];
  active?: string;
  onPick?: (name: string) => void;
  fcCut?: number;
  fdrCut?: number;
}) {
  const frameH = useContext(OverviewFrame);
  const { ref: hostRef, width: hostW } = useHostWidth();
  const boxed = frameH > 0 && hostW > 40;
  const rows: StimulusPoint[] = points
    .map((p) => ({
      stimulus: String(p.stimulus || ""),
      sample: String(p.sample_detail || ""),
      species: String(p.species || ""),
      fc: Number(p.logFC),
      fdr: Number(p.fdr),
    }))
    .filter(
      (p) =>
        p.stimulus &&
        Number.isFinite(p.fc) &&
        Number.isFinite(p.fdr) &&
        p.fdr < fdrCut &&
        p.fc !== 0,
    );
  const grouped = new Map<string, StimulusPoint[]>();
  for (const row of rows) {
    const bucket = grouped.get(row.stimulus) || [];
    bucket.push(row);
    grouped.set(row.stimulus, bucket);
  }
  const byCount = (names: string[], sign: "up" | "down") =>
    names.sort((a, b) => {
      const count = (name: string) =>
        (grouped.get(name) || []).filter((p) => (sign === "up" ? p.fc > 0 : p.fc < 0)).length;
      return count(b) - count(a) || a.localeCompare(b);
    });
  const higher = byCount(
    [...grouped.keys()].filter((name) => (grouped.get(name) || []).some((p) => p.fc > 0)),
    "up",
  );
  const lower = byCount(
    [...grouped.keys()].filter(
      (name) => !higher.includes(name) && (grouped.get(name) || []).some((p) => p.fc < 0),
    ),
    "down",
  );
  const stimuli = [...higher, ...lower];
  if (!stimuli.length) {
    return (
      <div className="plot-fill" ref={hostRef}>
        <svg viewBox={`0 0 ${boxed ? hostW : 640} ${boxed ? frameH : 36}`} role="img" aria-label="No stimulus contrast reaches FDR 0.05">
          <text x="4" y="22" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
            No contrast reaches FDR &lt; 0.05.
          </text>
        </svg>
      </div>
    );
  }
  const fcs = rows.map((p) => p.fc);
  const span = Math.max(...fcs) - Math.min(...fcs) || 1;
  const lo = Math.min(-fcCut, ...fcs) - span * 0.08;
  const hi = Math.max(fcCut, ...fcs) + span * 0.08;
  const step = hi - lo > 10 ? 2 : hi - lo > 5 ? 1 : 0.5;
  const ticks: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-6; v += step) ticks.push(Math.round(v * 10) / 10);
  const labelW = Math.min(250, Math.max(132, ...stimuli.map((name) => Math.ceil(name.length * 7.7))));
  const left = labelW + 16;
  const plotW = boxed ? Math.max(160, hostW - left - 18) : 640;
  const legendH = 26;
  const X = (fc: number) => left + ((fc - lo) / (hi - lo)) * plotW;
  const dodge = 12;
  const laid = stimuli.map((name) => {
    const pts = [...(grouped.get(name) || [])].sort((a, b) => a.fc - b.fc);
    const laneLast: number[] = [];
    const lanes = pts.map((p) => {
      const x = X(p.fc);
      let lane = laneLast.findIndex((prev) => x - prev >= dodge);
      if (lane < 0) {
        lane = laneLast.length;
        laneLast.push(x);
      } else laneLast[lane] = x;
      return lane;
    });
    const nLanes = Math.max(1, laneLast.length);
    return { name, pts, lanes, nLanes, h: Math.max(32, 12 + nLanes * 14) };
  });
  const top = legendH + 8;
  const bottom = 48;
  const bodyNeed = laid.reduce((sum, row) => sum + row.h, 0);
  const body = boxed ? Math.max(bodyNeed, frameH - top - bottom) : bodyNeed;
  const extra = body - bodyNeed;
  let cursor = top;
  const bands = laid.map((row) => {
    const h = row.h + (bodyNeed ? (extra * row.h) / bodyNeed : 0);
    const band = { ...row, h, y: cursor };
    cursor += h;
    return band;
  });
  const axisY = cursor;
  const h = axisY + bottom;
  const w = boxed ? hostW : left + plotW + 18;
  return (
    <div className="plot-fill" ref={hostRef}>
    <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label="logFC of stimulus contrasts at FDR below 0.05">
      <rect x={left} y={6} width={11} height={11} fill="#c0392b" />
      <text x={left + 16} y={16} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">
        High
      </text>
      <rect x={left + 70} y={6} width={11} height={11} fill="#2471a3" />
      <text x={left + 86} y={16} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">
        Low
      </text>
      {ticks.map((tick) => (
        <g key={tick}>
          <line
            x1={X(tick)}
            y1={top}
            x2={X(tick)}
            y2={axisY}
            stroke={tick === 0 ? "#8e9aaf" : "#e7edf5"}
            strokeWidth={tick === 0 ? 1.25 : 1}
          />
          <text x={X(tick)} y={axisY + 20} textAnchor="middle" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
            {tick}
          </text>
        </g>
      ))}
      {bands.map((row) =>
        active === row.name ? (
          <rect key={`${row.name}-on`} x={8} y={row.y + 3} width={w - 16} height={row.h - 6} rx={6} fill="#e8f1f8" />
        ) : null,
      )}
      {[-fcCut, fcCut].map((mark) => (
        <line
          key={mark}
          x1={X(mark)}
          y1={top}
          x2={X(mark)}
          y2={axisY}
          stroke="#c5ceda"
          strokeDasharray="3 4"
        />
      ))}
      <line x1={X(0)} y1={top} x2={X(0)} y2={axisY} stroke="#8e9aaf" strokeWidth={1.25} />
      {bands.map((row) => {
        const mid = row.y + row.h / 2;
        const on = active === row.name;
        const minFc = Math.min(...row.pts.map((p) => p.fc));
        const maxFc = Math.max(...row.pts.map((p) => p.fc));
        return (
          <g key={row.name}>
            <line x1={left} y1={mid} x2={left + plotW} y2={mid} stroke="#eef2f6" />
            {maxFc > minFc ? (
              <line
                x1={X(minFc)}
                y1={mid}
                x2={X(maxFc)}
                y2={mid}
                stroke="#c5ceda"
                strokeWidth={1.5}
              />
            ) : null}
            <text
              x={left - 10}
              y={mid + 5}
              textAnchor="end"
              fontSize="14"
              fill={on ? "#1a5276" : "#2471a3"}
              fontWeight={on ? 600 : 400}
              fontFamily="IBM Plex Sans"
              textDecoration="underline"
              style={{ cursor: onPick ? "pointer" : "default" }}
              onClick={() => onPick?.(row.name)}
            >
              {row.name}
            </text>
            {row.pts.map((p, i) => {
              const lane = row.lanes[i];
              const cy = mid + (lane - (row.nLanes - 1) / 2) * 11;
              return (
                <circle
                  key={`${p.sample}-${p.fc}-${i}`}
                  cx={X(p.fc)}
                  cy={cy}
                  r={5.5}
                  fill={p.fc > 0 ? "#c0392b" : "#2471a3"}
                  stroke="#ffffff"
                  strokeWidth={1.5}
                  style={{ cursor: onPick ? "pointer" : "default" }}
                  onClick={() => onPick?.(row.name)}
                >
                  <title>{`${p.sample} · ${p.species} · logFC ${fmtN(p.fc, 2)} · FDR ${fmtP(p.fdr)}`}</title>
                </circle>
              );
            })}
          </g>
        );
      })}
      <text x={left + plotW / 2} y={axisY + 36} textAnchor="middle" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
        logFC
      </text>
    </svg>
    </div>
  );
}

export function PerturbBars({
  points,
  active = "",
  onPick,
  fdrCut = 0.05,
  legend = false,
}: {
  points: Point[];
  active?: string;
  onPick?: (name: string) => void;
  fdrCut?: number;
  legend?: boolean;
}) {
  const frameH = useContext(OverviewFrame);
  const { ref: hostRef, width: hostW } = useHostWidth();
  const boxed = frameH > 0 && hostW > 40;
  const rows = points
    .map((p) => ({
      perturbation: String(p.perturbation || ""),
      sample: String(p.sample_detail || ""),
      dataset: String(p.dataset || ""),
      species: String(p.species || ""),
      fc: Number(p.logFC),
      fdr: Number(p.fdr),
    }))
    .filter(
      (p) =>
        p.perturbation &&
        Number.isFinite(p.fc) &&
        Number.isFinite(p.fdr) &&
        p.fdr < fdrCut &&
        p.fc !== 0,
    )
    .sort((a, b) => b.fc - a.fc || a.perturbation.localeCompare(b.perturbation));
  const higher = rows.filter((row) => row.fc > 0).slice(0, 5);
  const lower = rows
    .filter((row) => row.fc < 0)
    .sort((a, b) => a.fc - b.fc || a.perturbation.localeCompare(b.perturbation))
    .slice(0, 5)
    .sort((a, b) => b.fc - a.fc || a.perturbation.localeCompare(b.perturbation));
  const shown = [...higher, ...lower];
  if (!shown.length) {
    return (
      <div className="plot-fill" ref={hostRef}>
        <svg viewBox={`0 0 ${boxed ? hostW : 640} ${boxed ? frameH : 36}`} role="img" aria-label="No perturbation contrast reaches FDR 0.05">
          <text x="4" y="22" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
            No contrast reaches FDR &lt; 0.05.
          </text>
        </svg>
      </div>
    );
  }
  const labels = shown.map((row) => row.perturbation);
  const fcs = shown.map((row) => row.fc);
  const span = Math.max(...fcs) - Math.min(...fcs) || 1;
  const lo = Math.min(0, ...fcs) - span * 0.06;
  const hi = Math.max(0, ...fcs) + span * 0.06;
  const step = hi - lo > 10 ? 2 : hi - lo > 5 ? 1 : 0.5;
  const ticks: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-6; v += step) ticks.push(Math.round(v * 10) / 10);
  const labelW = Math.min(280, Math.max(148, ...labels.map((label) => Math.ceil(label.length * 7.4))));
  const left = labelW + 14;
  const plotW = boxed ? Math.max(160, hostW - left - 16) : 340;
  const legendH = legend ? 26 : 0;
  const top = legend ? legendH + 8 : 8;
  const gap = higher.length && lower.length ? 16 : 0;
  const bottom = 52;
  const bodyNeed = shown.length * 30 + gap;
  const body = boxed ? Math.max(bodyNeed, frameH - top - bottom) : bodyNeed;
  const rowH = shown.length ? (body - gap) / shown.length : 30;
  const barH = 12;
  const w = boxed ? hostW : left + plotW + 16;
  const axisY = top + shown.length * rowH + gap;
  const h = axisY + bottom;
  const X = (fc: number) => left + ((fc - lo) / (hi - lo)) * plotW;
  const yOf = (i: number) => top + i * rowH + (i >= higher.length ? gap : 0);
  return (
    <div className="plot-fill" ref={hostRef}>
    <svg {...(boxed ? {} : { width: w, height: h })} viewBox={`0 0 ${w} ${h}`} role="img" aria-label="Top 5 high and top 5 low logFC of genetic perturbation contrasts at FDR below 0.05">
      {legend ? (
        <>
          <rect x={left} y={6} width={11} height={11} fill="#c0392b" />
          <text x={left + 16} y={16} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">
            High
          </text>
          <rect x={left + 70} y={6} width={11} height={11} fill="#2471a3" />
          <text x={left + 86} y={16} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">
            Low
          </text>
        </>
      ) : null}
      {ticks.map((tick) => (
        <g key={tick}>
          <line x1={X(tick)} y1={top} x2={X(tick)} y2={axisY} stroke={tick === 0 ? "#8e9aaf" : "#e7edf5"} strokeWidth={tick === 0 ? 1.25 : 1} />
          <text x={X(tick)} y={axisY + 18} textAnchor="middle" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
            {tick}
          </text>
        </g>
      ))}
      {shown.map((row, i) => {
        const y = yOf(i);
        const mid = y + rowH / 2;
        const on = active === row.perturbation;
        const x0 = X(0);
        const x1 = X(row.fc);
        return (
          <g key={`${row.dataset}-${row.perturbation}-${row.sample}-${i}`}>
            {on ? <rect x={6} y={y + 2} width={w - 12} height={rowH - 4} rx={6} fill="#e8f1f8" /> : null}
            <text
              x={left - 10}
              y={mid + 5}
              textAnchor="end"
              fontSize="14"
              fill={on ? "#1a5276" : "#2471a3"}
              fontWeight={on ? 600 : 400}
              fontFamily="IBM Plex Sans"
              textDecoration="underline"
              style={{ cursor: onPick ? "pointer" : "default" }}
              onClick={() => onPick?.(row.perturbation)}
            >
              {labels[i]}
            </text>
            <rect
              x={Math.min(x0, x1)}
              y={mid - barH / 2}
              width={Math.max(2, Math.abs(x1 - x0))}
              height={barH}
              rx={2}
              fill={row.fc > 0 ? "#c0392b" : "#2471a3"}
              style={{ cursor: onPick ? "pointer" : "default" }}
              onClick={() => onPick?.(row.perturbation)}
            >
              <title>{`${row.sample || row.species} · ${row.dataset} · logFC ${fmtN(row.fc, 2)} · FDR ${fmtP(row.fdr)}`}</title>
            </rect>
          </g>
        );
      })}
      <line x1={X(0)} y1={top} x2={X(0)} y2={axisY} stroke="#8e9aaf" strokeWidth={1.25} />
      <text x={left + plotW / 2} y={axisY + 40} textAnchor="middle" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
        logFC
      </text>
    </svg>
    </div>
  );
}

export function PrognosisForest({
  points,
  active = "",
  onPick,
}: {
  points: Point[];
  active?: string;
  onPick?: (name: string) => void;
}) {
  const frameH = useContext(OverviewFrame);
  const { ref: hostRef, width: hostW } = useHostWidth();
  const boxed = frameH > 0 && hostW > 40;
  const rows = points
    .map((p) => ({
      key: `${String(p.dataset || "")} ${String(p.result_kind || "")}`.trim(),
      dataset: String(p.dataset || ""),
      kind: String(p.result_kind || ""),
      sample: String(p.sample_detail || ""),
      effect: Number(p.effect),
      lo: Number(p.ci_low),
      hi: Number(p.ci_high),
      p: Number(p.p_value),
      fdr: Number(p.fdr),
    }))
    .filter(
      (row) =>
        row.dataset &&
        row.kind &&
        Number.isFinite(row.effect) &&
        row.effect > 0 &&
        Number.isFinite(row.p) &&
        row.p < 0.05,
    )
    .sort((a, b) => b.effect - a.effect || a.key.localeCompare(b.key));
  if (!rows.length) {
    return (
      <div className="plot-fill" ref={hostRef}>
        <svg viewBox={`0 0 ${boxed ? hostW : 640} ${boxed ? frameH : 36}`} role="img" aria-label="No odds ratio or hazard ratio">
          <text x="4" y="22" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
            No model reaches P &lt; 0.05.
          </text>
        </svg>
      </div>
    );
  }
  const core = rows.map((row) => row.effect).filter((v) => v >= 0.2 && v <= 5);
  const pool = core.length ? core : rows.map((row) => Math.min(20, Math.max(0.05, row.effect)));
  const nice = [0.1, 0.25, 0.5, 1, 2, 4, 8, 16];
  const rawLo = Math.min(0.5, ...pool) / 1.2;
  const rawHi = Math.max(2, ...pool) * 1.2;
  const xmin = [...nice].reverse().find((tick) => tick <= rawLo * 1.05) ?? 0.25;
  const xmax = nice.find((tick) => tick >= rawHi) ?? 16;
  const ticks = nice.filter((tick) => tick >= xmin - 1e-9 && tick <= xmax + 1e-9);
  const labels = rows.map((row) => row.dataset);
  const labelW = Math.min(220, Math.max(132, ...labels.map((label) => Math.ceil(label.length * 7.6))));
  const left = labelW + 16;
  const plotW = boxed ? Math.max(180, hostW - left - 28) : 520;
  const top = 36;
  const bottom = 56;
  const bodyNeed = rows.length * 28;
  const body = boxed ? Math.max(bodyNeed, frameH - top - 8 - bottom) : bodyNeed;
  const rowH = rows.length ? body / rows.length : 28;
  const w = boxed ? hostW : left + plotW + 28;
  const axisY = top + rows.length * rowH + 8;
  const h = axisY + bottom;
  const lx = boxed ? 8 : left;
  const X = (v: number) => {
    const clamped = Math.min(xmax, Math.max(xmin, v));
    return left + ((Math.log(clamped) - Math.log(xmin)) / (Math.log(xmax) - Math.log(xmin))) * plotW;
  };
  const colorOf = (row: { effect: number; p: number }) => {
    if (!Number.isFinite(row.p) || row.p >= 0.05) return "#9aa3b2";
    if (row.effect > 1) return "#c0392b";
    if (row.effect < 1) return "#2471a3";
    return "#9aa3b2";
  };
  return (
    <div className="plot-fill" ref={hostRef}>
    <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label="Forest plot of odds ratios and hazard ratios on a log scale">
      <circle cx={lx + 5} cy={14} r={4.5} fill="#9aa3b2" />
      <text x={lx + 16} y={18} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">OR</text>
      <polygon points={`${lx + 58},9 ${lx + 63},14 ${lx + 58},19 ${lx + 53},14`} fill="#9aa3b2" />
      <text x={lx + 70} y={18} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">HR</text>
      <rect x={lx + 118} y={8} width={11} height={11} fill="#c0392b" />
      <text x={lx + 134} y={18} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">Higher risk</text>
      <rect x={lx + 230} y={8} width={11} height={11} fill="#2471a3" />
      <text x={lx + 246} y={18} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">Lower risk</text>
      {ticks.map((tick) => (
        <g key={tick}>
          <line x1={X(tick)} y1={top} x2={X(tick)} y2={axisY} stroke={tick === 1 ? "#8e9aaf" : "#e7edf5"} strokeWidth={tick === 1 ? 1.25 : 1} />
          <text x={X(tick)} y={axisY + 18} textAnchor="middle" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
            {tick}
          </text>
        </g>
      ))}
      {rows.map((row, i) => {
        const y = top + i * rowH;
        const mid = y + rowH / 2;
        const on = active === row.dataset || active === row.key;
        const col = colorOf(row);
        const xEff = X(row.effect);
        const loOk = Number.isFinite(row.lo) && row.lo > 0;
        const hiOk = Number.isFinite(row.hi) && row.hi > 0;
        const xLo = loOk ? X(row.lo) : xEff;
        const xHi = hiOk ? X(row.hi) : xEff;
        const clipLo = loOk && row.lo < xmin;
        const clipHi = hiOk && row.hi > xmax;
        const tip = `${row.sample || row.dataset} · ${row.kind} ${fmtN(row.effect, 2)}${
          loOk && hiOk ? ` (${fmtN(row.lo, 2)}–${fmtN(row.hi, 2)})` : ""
        } · P ${fmtP(row.p)}${Number.isFinite(row.fdr) ? ` · FDR ${fmtP(row.fdr)}` : ""}`;
        return (
          <g key={`${row.key}-${i}`}>
            {on ? <rect x={6} y={y + 1} width={w - 12} height={rowH - 2} rx={6} fill="#e8f1f8" /> : null}
            <text
              x={left - 10}
              y={mid + 5}
              textAnchor="end"
              fontSize="14"
              fill={on ? "#1a5276" : "#2471a3"}
              fontWeight={on ? 600 : 400}
              fontFamily="IBM Plex Sans"
              textDecoration="underline"
              style={{ cursor: onPick ? "pointer" : "default" }}
              onClick={() => onPick?.(row.dataset)}
            >
              {row.dataset}
            </text>
            <line x1={xLo} y1={mid} x2={xHi} y2={mid} stroke={col} strokeWidth={1.6}>
              <title>{tip}</title>
            </line>
            {clipLo ? <polygon points={`${xLo},${mid} ${xLo + 7},${mid - 4} ${xLo + 7},${mid + 4}`} fill={col} /> : null}
            {clipHi ? <polygon points={`${xHi},${mid} ${xHi - 7},${mid - 4} ${xHi - 7},${mid + 4}`} fill={col} /> : null}
            {row.kind === "HR" ? (
              <polygon
                points={`${xEff},${mid - 5} ${xEff + 5},${mid} ${xEff},${mid + 5} ${xEff - 5},${mid}`}
                fill={col}
                style={{ cursor: onPick ? "pointer" : "default" }}
                onClick={() => onPick?.(row.dataset)}
              >
                <title>{tip}</title>
              </polygon>
            ) : (
              <circle
                cx={xEff}
                cy={mid}
                r={4.5}
                fill={col}
                style={{ cursor: onPick ? "pointer" : "default" }}
                onClick={() => onPick?.(row.dataset)}
              >
                <title>{tip}</title>
              </circle>
            )}
          </g>
        );
      })}
      <line x1={X(1)} y1={top} x2={X(1)} y2={axisY} stroke="#8e9aaf" strokeWidth={1.25} />
      <text x={left + plotW / 2} y={axisY + 40} textAnchor="middle" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
        OR / HR
      </text>
    </svg>
    </div>
  );
}

export function TimeTracks({
  points,
  active = "",
  onPick,
  fdrCut = 0.05,
}: {
  points: Point[];
  active?: string;
  onPick?: (name: string) => void;
  fdrCut?: number;
}) {
  const frameH = useContext(OverviewFrame);
  const { ref: hostRef, width: hostW } = useHostWidth();
  const boxed = frameH > 0 && hostW > 40;
  const rows = points
    .map((p) => ({
      dataset: String(p.dataset || ""),
      series: String(p.series || p.sample_detail || ""),
      sample: String(p.sample_detail || ""),
      species: String(p.species || ""),
      fc: Number(p.logFC),
      fdr: Number(p.fdr),
      times: String(p.time_values || "")
        .split(",")
        .map((v) => Number(v))
        .filter((v) => Number.isFinite(v)),
      timeLabel: String(p.time_points || ""),
    }))
    .filter(
      (row) =>
        row.dataset &&
        row.series &&
        Number.isFinite(row.fc) &&
        row.fc !== 0 &&
        Number.isFinite(row.fdr) &&
        row.fdr < fdrCut,
    )
    .sort((a, b) => b.fc - a.fc || a.dataset.localeCompare(b.dataset) || a.series.localeCompare(b.series));
  if (!rows.length) {
    return (
      <div className="time-fan" ref={hostRef}>
        <svg viewBox={`0 0 ${boxed ? hostW : 640} ${boxed ? frameH : 36}`} role="img" aria-label="No time trend">
          <text x="4" y="22" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
            No time trend reaches FDR &lt; 0.05.
          </text>
        </svg>
      </div>
    );
  }
  const datasets = [...new Set(rows.map((row) => row.dataset))].sort((a, b) => a.localeCompare(b));
  const focused = active && datasets.includes(active) ? active : "";
  const left = 58;
  const top = 36;
  const bottom = boxed ? 56 : 32;
  const plotW = boxed ? Math.max(180, hostW - left - 20) : 520;
  const plotH = boxed ? Math.max(156, frameH - top - bottom) : 156;
  const w = boxed ? hostW : left + plotW + 20;
  const h = top + plotH + bottom;
  const labelY = boxed ? h - 16 : top + plotH + 22;
  const lo = Math.min(0, ...rows.map((row) => row.fc));
  const hi = Math.max(0, ...rows.map((row) => row.fc));
  const span = hi - lo || 1;
  const step = span > 2 ? 1 : span > 1 ? 0.5 : 0.25;
  const yMin = Math.floor((lo - span * 0.06) / step) * step;
  const yMax = Math.ceil((hi + span * 0.06) / step) * step;
  const yOf = (fc: number) => top + ((yMax - fc) / (yMax - yMin)) * plotH;
  const y0 = yOf(0);
  const x0 = left;
  const x1 = left + plotW;
  const colorOf = (fc: number) => (fc > 0 ? "#c0392b" : "#2471a3");
  const ticks: number[] = [];
  for (let v = Math.ceil(yMin / step) * step; v <= yMax + step * 0.01; v += step) {
    ticks.push(Number(v.toFixed(2)));
  }
  const ordered = [...rows].sort((a, b) => {
    const af = focused && a.dataset === focused ? 1 : 0;
    const bf = focused && b.dataset === focused ? 1 : 0;
    return af - bf || Math.abs(a.fc) - Math.abs(b.fc);
  });
  return (
    <div className="time-fan" ref={hostRef}>
      <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label="Time-trend slopes from the start to the end of each series">
        <line x1={left + 4} y1={16} x2={left + 22} y2={10} stroke="#c0392b" strokeWidth={2} />
        <circle cx={left + 22} cy={10} r={3} fill="#c0392b" />
        <text x={left + 30} y={14} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">Rising</text>
        <line x1={left + 108} y1={10} x2={left + 126} y2={16} stroke="#2471a3" strokeWidth={2} />
        <circle cx={left + 126} cy={16} r={3} fill="#2471a3" />
        <text x={left + 134} y={14} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">Falling</text>
        {ticks.map((tick) => (
          <g key={tick}>
            <line x1={left} y1={yOf(tick)} x2={x1} y2={yOf(tick)} stroke={tick === 0 ? "#b5aea6" : "#e4e7ee"} strokeWidth={1} strokeDasharray={tick === 0 ? "4 3" : undefined} />
            <text x={left - 8} y={yOf(tick) + 4} textAnchor="end" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
              {tick === 0 ? "0" : fmtN(tick, Math.abs(step) < 1 ? 2 : 0)}
            </text>
          </g>
        ))}
        <text x={16} y={top + plotH / 2} textAnchor="middle" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans" transform={`rotate(-90 16 ${top + plotH / 2})`}>
          logFC
        </text>
        {ordered.map((row, i) => {
          const on = focused === row.dataset;
          const dim = Boolean(focused) && !on;
          const col = dim ? "#c8c2ba" : colorOf(row.fc);
          const y1 = yOf(row.fc);
          const tip = `${row.dataset} · ${row.sample || row.series} · ${row.species} · logFC ${fmtN(row.fc)} · FDR ${fmtP(row.fdr)}${
            row.timeLabel ? ` · ${row.timeLabel}` : ""
          }`;
          const samples = row.times;
          const tStart = samples.length ? Math.min(...samples) : 0;
          const tEnd = samples.length ? Math.max(...samples) : 1;
          const tSpan = tEnd - tStart || 1;
          const dx = x1 - x0;
          const dy = y1 - y0;
          return (
            <g key={`${row.dataset}-${row.series}-${i}`}>
              <line x1={x0} y1={y0} x2={x1} y2={y1} stroke="transparent" strokeWidth={10} style={{ cursor: onPick ? "pointer" : "default" }} onClick={() => onPick?.(row.dataset)}>
                <title>{tip}</title>
              </line>
              <line x1={x0} y1={y0} x2={x1} y2={y1} stroke={col} strokeWidth={on ? 2.4 : 1.6} pointerEvents="none" />
              {samples.map((t, k) => {
                const frac = (t - tStart) / tSpan;
                return (
                  <circle key={k} cx={x0 + dx * frac} cy={y0 + dy * frac} r={frac === 0 || frac === 1 ? 3.2 : 2.4} fill={col} pointerEvents="none" />
                );
              })}
            </g>
          );
        })}
        <text x={x0} y={labelY} fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">Start</text>
        <text x={x1} y={labelY} textAnchor="end" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">End</text>
      </svg>
      <div className="time-fan-caption">
        {datasets.map((dataset) => (
          <button
            key={dataset}
            type="button"
            className={focused === dataset ? "on" : ""}
            onClick={() => onPick?.(dataset)}
          >
            {dataset}
          </button>
        ))}
      </div>
    </div>
  );
}

function pairRows(points: Point[], kind: string, fdrCut: number) {
  return points
    .map((p) => ({
      dataset: String(p.dataset || ""),
      comparison: String(p.comparison || ""),
      sample: String(p.sample_detail || ""),
      species: String(p.species || ""),
      fc: Number(p.logFC),
      fdr: Number(p.fdr),
      kind: String(p.effect_kind || p.contrast || ""),
    }))
    .filter(
      (row) =>
        row.dataset &&
        row.comparison &&
        row.kind === kind &&
        Number.isFinite(row.fc) &&
        row.fc !== 0 &&
        Number.isFinite(row.fdr) &&
        row.fdr < fdrCut,
    )
    .sort((a, b) => b.fc - a.fc || a.dataset.localeCompare(b.dataset) || a.comparison.localeCompare(b.comparison));
}

const PAIR_PLOT_W = 400;
const PAIR_LEFT = 16;
const PAIR_TOP = 36;
const PAIR_PLOT_H = 108;
const PAIR_W = PAIR_LEFT + PAIR_PLOT_W + 16;
const PAIR_H = PAIR_TOP + PAIR_PLOT_H + 32;

function pairSlots(n: number) {
  const count = Math.max(n, 1);
  const rowH = PAIR_PLOT_H / count;
  return { rowH, axisY: PAIR_TOP + PAIR_PLOT_H };
}

export function GroupDiverge({
  points,
  active = "",
  onPick,
  fdrCut = 0.05,
}: {
  points: Point[];
  active?: string;
  onPick?: (name: string) => void;
  fdrCut?: number;
}) {
  const rows = pairRows(points, "Time × group", fdrCut);
  if (!rows.length) {
    return (
      <svg viewBox="0 0 640 36" role="img" aria-label="No time by group contrast">
        <text x="4" y="22" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
          No time × group contrast reaches FDR &lt; 0.05.
        </text>
      </svg>
    );
  }
  const plotW = PAIR_PLOT_W;
  const left = PAIR_LEFT;
  const top = PAIR_TOP;
  const w = PAIR_W;
  const h = PAIR_H;
  const { rowH, axisY } = pairSlots(rows.length);
  const maxAbs = Math.max(...rows.map((row) => Math.abs(row.fc)), 1e-4);
  const amp = Math.min(14, rowH / 2 - 6);
  return (
    <div className="time-fan">
    <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label="Time by group: the reference stays flat and the other group diverges">
      <line x1={8} y1={16} x2={28} y2={16} stroke="#9aa3b2" strokeWidth={2} />
      <text x={34} y={20} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">Reference</text>
      <line x1={118} y1={20} x2={138} y2={10} stroke="#c0392b" strokeWidth={2} />
      <text x={144} y={20} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">Faster rise</text>
      <line x1={232} y1={10} x2={252} y2={20} stroke="#2471a3" strokeWidth={2} />
      <text x={258} y={20} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">Faster fall</text>
      {rows.map((row, i) => {
        const y0 = top + i * rowH;
        const mid = y0 + rowH / 2;
        const on = active === row.dataset;
        const end = mid - (row.fc / maxAbs) * amp;
        const col = row.fc > 0 ? "#c0392b" : "#2471a3";
        const tip = `${row.dataset} · ${row.comparison} · ${row.sample} · ${row.species} · logFC ${fmtN(row.fc)} · FDR ${fmtP(row.fdr)}`;
        return (
          <g key={`${row.dataset}-${row.comparison}-${i}`} style={{ cursor: onPick ? "pointer" : "default" }} onClick={() => onPick?.(row.dataset)}>
            {on ? <rect x={6} y={y0 + 2} width={w - 12} height={rowH - 4} rx={6} fill="#e8f1f8" /> : null}
            <polygon points={`${left},${mid} ${left + plotW},${mid} ${left + plotW},${end}`} fill={col} opacity={0.16}>
              <title>{tip}</title>
            </polygon>
            <line x1={left} y1={mid} x2={left + plotW} y2={mid} stroke="#9aa3b2" strokeWidth={1.6} />
            <line x1={left} y1={mid} x2={left + plotW} y2={end} stroke={col} strokeWidth={1.8}>
              <title>{tip}</title>
            </line>
            <circle cx={left + plotW} cy={end} r={3.2} fill={col}>
              <title>{tip}</title>
            </circle>
          </g>
        );
      })}
      <text x={left} y={axisY + 22} fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">Start</text>
      <text x={left + plotW} y={axisY + 22} textAnchor="end" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">End</text>
      <text x={left + plotW / 2} y={axisY + 22} textAnchor="middle" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
        Time
      </text>
    </svg>
    <div className="time-fan-caption">
      {rows.map((row, i) => (
        <button key={`${row.dataset}-${i}`} type="button" className={active === row.dataset ? "on" : ""} onClick={() => onPick?.(row.dataset)}>
          {row.dataset}
        </button>
      ))}
    </div>
    </div>
  );
}

export function GroupDumbbell({
  points,
  active = "",
  onPick,
  fdrCut = 0.05,
}: {
  points: Point[];
  active?: string;
  onPick?: (name: string) => void;
  fdrCut?: number;
}) {
  const rows = pairRows(points, "Group", fdrCut);
  if (!rows.length) {
    return (
      <svg viewBox="0 0 640 36" role="img" aria-label="No group difference">
        <text x="4" y="22" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
          No group difference reaches FDR &lt; 0.05.
        </text>
      </svg>
    );
  }
  const plotW = PAIR_PLOT_W;
  const left = PAIR_LEFT;
  const top = PAIR_TOP;
  const w = PAIR_W;
  const h = PAIR_H;
  const { rowH, axisY } = pairSlots(rows.length);
  const vals = rows.map((row) => row.fc);
  const lo = Math.min(0, ...vals);
  const hi = Math.max(0, ...vals);
  const pad = Math.max(hi - lo, 1e-4) * 0.08;
  const xMin = lo < 0 ? lo - pad : 0;
  const xMax = hi + pad;
  const xOf = (v: number) => left + ((v - xMin) / (xMax - xMin)) * plotW;
  const x0 = xOf(0);
  return (
    <div className="time-fan">
    <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label="Group difference on the logFC scale">
      <circle cx={10} cy={14} r={4} fill="none" stroke="#9aa3b2" strokeWidth={1.6} />
      <text x={20} y={18} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">Reference</text>
      <circle cx={112} cy={14} r={4} fill="#c0392b" />
      <text x={122} y={18} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">Higher</text>
      <circle cx={186} cy={14} r={4} fill="#2471a3" />
      <text x={196} y={18} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">Lower</text>
      <line x1={x0} y1={top} x2={x0} y2={axisY} stroke="#8e9aaf" strokeWidth={1.25} />
      {rows.map((row, i) => {
        const y0 = top + i * rowH;
        const mid = y0 + rowH / 2;
        const on = active === row.dataset;
        const x = xOf(row.fc);
        const col = row.fc > 0 ? "#c0392b" : "#2471a3";
        const tip = `${row.dataset} · ${row.comparison} · ${row.sample} · ${row.species} · logFC ${fmtN(row.fc)} · FDR ${fmtP(row.fdr)}`;
        return (
          <g key={`${row.dataset}-${row.comparison}-${i}`}>
            {on ? <rect x={6} y={y0 + 1} width={w - 12} height={rowH - 2} rx={6} fill="#e8f1f8" /> : null}
            <line x1={x0} y1={mid} x2={x} y2={mid} stroke={col} strokeWidth={1.6}>
              <title>{tip}</title>
            </line>
            <circle cx={x0} cy={mid} r={4} fill="#fff" stroke="#9aa3b2" strokeWidth={1.6} />
            <circle cx={x} cy={mid} r={4.2} fill={col} style={{ cursor: onPick ? "pointer" : "default" }} onClick={() => onPick?.(row.dataset)}>
              <title>{tip}</title>
            </circle>
          </g>
        );
      })}
      <text x={x0} y={axisY + 18} textAnchor="middle" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">0</text>
      <text x={left + plotW} y={axisY + 18} textAnchor="end" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
        logFC
      </text>
    </svg>
    <div className="time-fan-caption">
      {rows.map((row, i) => (
        <button key={`${row.dataset}-${i}`} type="button" className={active === row.dataset ? "on" : ""} onClick={() => onPick?.(row.dataset)}>
          {row.dataset}
        </button>
      ))}
    </div>
    </div>
  );
}

export function PairedRows({
  items,
  caption = "",
  upLabel = "High",
  downLabel = "Low",
  xLabel = "Datasets",
  labelWidth,
  compact = false,
  legend = true,
  active = "",
  onPick,
}: {
  items: { label: string; n_up: number; n_down: number }[];
  caption?: string;
  upLabel?: string;
  downLabel?: string;
  xLabel?: string;
  labelWidth?: number;
  compact?: boolean;
  legend?: boolean;
  active?: string;
  onPick?: (label: string) => void;
}) {
  const max = Math.max(1, ...items.map((it) => Math.max(it.n_up, it.n_down)));
  const labelW = labelWidth ?? Math.min(190, Math.max(96, ...items.map((it) => Math.ceil(it.label.length * 7.6))));
  const rowH = compact ? 22 : 40;
  const barH = compact ? 7 : 12;
  const barStep = compact ? 9 : 15;
  const plotW = 210;
  const left = labelW + 8;
  const top = legend ? (compact ? 20 : 28) : compact ? 4 : 8;
  const w = left + plotW + 28;
  const h = top + Math.max(1, items.length) * rowH + (caption ? 64 : compact ? 36 : 44);
  const X = (n: number) => left + (n / max) * plotW;
  const ticks = [0, Math.ceil(max / 2), max];
  return (
    <svg viewBox={`0 0 ${w} ${h}`} role="img">
      {legend ? (
        <>
          <rect x={left} y={6} width={11} height={11} fill="#c0392b" />
          <text x={left + 16} y={16} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">
            {upLabel}
          </text>
          <rect x={left + 70} y={6} width={11} height={11} fill="#2471a3" />
          <text x={left + 86} y={16} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">
            {downLabel}
          </text>
        </>
      ) : null}
      {ticks.map((tick) => (
        <g key={tick}>
          <line x1={X(tick)} y1={top} x2={X(tick)} y2={top + items.length * rowH} stroke="#efeae2" />
          <text x={X(tick)} y={top + items.length * rowH + 16} textAnchor="middle" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
            {tick}
          </text>
        </g>
      ))}
      {items.map((it, i) => {
        const y = top + i * rowH + (compact ? 2 : 6);
        const on = active === it.label;
        return (
          <g
            key={it.label}
            style={{ cursor: onPick ? "pointer" : "default" }}
            onClick={() => onPick?.(it.label)}
          >
            <rect x={0} y={top + i * rowH} width={w} height={rowH} fill={on ? "#eef3f8" : "transparent"} />
            <text
              x={labelW}
              y={y + barStep + 2}
              textAnchor="end"
              fontSize="14"
              fontWeight={on ? 600 : 400}
              fill="#2c3e50"
              fontFamily="IBM Plex Sans"
            >
              {it.label}
            </text>
            <rect x={left} y={y} width={Math.max(it.n_up ? 2 : 0, X(it.n_up) - left)} height={barH} fill="#c0392b" />
            <rect x={left} y={y + barStep} width={Math.max(it.n_down ? 2 : 0, X(it.n_down) - left)} height={barH} fill="#2471a3" />
            <title>{`${it.label}: ${it.n_up} high, ${it.n_down} low`}</title>
          </g>
        );
      })}
      <text x={left + plotW / 2} y={top + items.length * rowH + (compact ? 28 : 36)} textAnchor="middle" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
        {xLabel}
      </text>
      {caption ? (
        <text x={w / 2} y={h - 6} textAnchor="middle" fontSize="12" fill="#5c5348" fontFamily="IBM Plex Sans">
          {caption}
        </text>
      ) : null}
    </svg>
  );
}

/** Forest of logFC estimates with linear CI (meta-analysis), sorted by logFC. */
export function MetaLogFcForest({
  points,
  labelKey = "gene",
  maxRows = 24,
  xLabel = "logFC",
}: {
  points: Point[];
  labelKey?: string;
  maxRows?: number;
  xLabel?: string;
}) {
  const rows = [...points]
    .filter((p) => Number.isFinite(Number(p.logFC)))
    .sort((a, b) => Number(b.logFC) - Number(a.logFC))
    .slice(0, maxRows);
  const w = 720;
  const rowH = 22;
  const h = Math.max(160, 48 + rows.length * rowH);
  const vals = rows
    .flatMap((p) => [Number(p.logFC), Number(p.ci_low), Number(p.ci_high)])
    .filter(Number.isFinite);
  const span = Math.max(1, ...vals.map(Math.abs), 1);
  const xmin = -span;
  const xmax = span;
  const padL = 168;
  const padR = 24;
  const x = (v: number) => padL + ((v - xmin) / (xmax - xmin)) * (w - padL - padR);
  const zero = x(0);
  return (
    <svg viewBox={`0 0 ${w} ${h}`} role="img" style={{ width: "100%", height: "auto" }}>
      <line x1={zero} y1={20} x2={zero} y2={h - 28} stroke="#d4c8b6" strokeDasharray="3 4" />
      {rows.map((p, i) => {
        const y = 32 + i * rowH;
        const eff = Number(p.logFC);
        const lo = Number(p.ci_low);
        const hi = Number(p.ci_high);
        const pv = Number(p.p_value ?? p.fdr);
        const col = Number.isFinite(pv) && pv < 0.05 ? (eff >= 0 ? "#c0392b" : "#2471a3") : "#7a746a";
        const label = String(p[labelKey] ?? p.gene ?? p.dataset ?? "");
        return (
          <g key={`${label}-${i}`}>
            <text x={8} y={y + 4} fontSize="12" fontFamily="IBM Plex Mono, monospace" fill="#1b1814">
              {label.length > 22 ? `${label.slice(0, 20)}…` : label}
            </text>
            {Number.isFinite(lo) && Number.isFinite(hi) ? (
              <line x1={x(lo)} y1={y} x2={x(hi)} y2={y} stroke={col} strokeWidth="1.5" />
            ) : null}
            {Number.isFinite(eff) ? <circle cx={x(eff)} cy={y} r="3.4" fill={col} /> : null}
          </g>
        );
      })}
      <text x={(padL + w - padR) / 2} y={h - 8} textAnchor="middle" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
        {xLabel}
      </text>
    </svg>
  );
}

export function ForestPlot({ points, labelKey = "gene" }: { points: Point[]; labelKey?: string }) {
  const rows = points.slice(0, 24);
  const w = 640;
  const rowH = 22;
  const h = Math.max(160, 40 + rows.length * rowH);
  const xs = rows.flatMap((p) => [Number(p.effect), Number(p.ci_low), Number(p.ci_high)]).filter(Number.isFinite);
  const xmin = Math.min(0.2, ...xs, 0.5);
  const xmax = Math.max(2, ...xs, 2);
  const x = (v: number) => 180 + ((Math.log(Math.max(v, 0.05)) - Math.log(xmin)) / (Math.log(xmax) - Math.log(xmin))) * 420;
  return (
    <svg viewBox={`0 0 ${w} ${h}`} role="img">
      <line x1={x(1)} y1={16} x2={x(1)} y2={h - 18} stroke="#d4c8b6" strokeDasharray="3 4" />
      {rows.map((p, i) => {
        const y = 28 + i * rowH;
        const eff = Number(p.effect);
        const lo = Number(p.ci_low);
        const hi = Number(p.ci_high);
        const pv = Number(p.p_value);
        const col = Number.isFinite(pv) && pv < 0.05 ? "#9a2332" : "#1e4a46";
        return (
          <g key={i}>
            <text x={8} y={y + 4} fontSize="10" fontFamily="IBM Plex Mono" fill="#1b1814">
              {String(p[labelKey] ?? p.gene ?? p.dataset ?? "")}
            </text>
            {Number.isFinite(lo) && Number.isFinite(hi) ? (
              <line x1={x(lo)} y1={y} x2={x(hi)} y2={y} stroke={col} />
            ) : null}
            {Number.isFinite(eff) ? <circle cx={x(eff)} cy={y} r="3.2" fill={col} /> : null}
          </g>
        );
      })}
      <text x={390} y={h - 4} textAnchor="middle" fontSize="11" fill="#5c5348">
        Effect (OR / HR), log scale
      </text>
    </svg>
  );
}

export function LollipopPlot({ points }: { points: Point[] }) {
  const rows = [...points]
    .filter((p) => Number.isFinite(Number(p.logFC)))
    .sort((a, b) => Math.abs(Number(b.logFC)) - Math.abs(Number(a.logFC)))
    .slice(0, 28);
  const h = Math.max(180, 36 + rows.length * 18);
  const xs = rows.map((p) => Number(p.logFC));
  const m = Math.max(1, ...xs.map(Math.abs));
  const x = (v: number) => 210 + ((v + m) / (2 * m)) * 400;
  const zero = x(0);
  return (
    <svg viewBox={`0 0 640 ${h}`} role="img">
      <line x1={zero} y1={12} x2={zero} y2={h - 20} stroke="#d4c8b6" />
      {rows.map((p, i) => {
        const y = 20 + i * 18;
        const xv = x(Number(p.logFC));
        const fdr = Number(p.fdr);
        const col = Number.isFinite(fdr) && fdr < 0.05 ? "#9a2332" : "#8a7d6c";
        return (
          <g key={i}>
            <text x={8} y={y + 4} fontSize="10" fontFamily="IBM Plex Mono" fill="#1b1814">
              {String(p.dataset)}
            </text>
            <line x1={zero} y1={y} x2={xv} y2={y} stroke={col} />
            <circle cx={xv} cy={y} r="3" fill={col} />
          </g>
        );
      })}
      <text x={410} y={h - 4} textAnchor="middle" fontSize="11" fill="#5c5348">
        logFC (Case minus Control)
      </text>
    </svg>
  );
}

export function PieChart({ up, down, ns }: { up: number; down: number; ns: number }) {
  const legend = [
    { key: "Up", n: up, color: "#c0392b" },
    { key: "Down", n: down, color: "#2471a3" },
    { key: "NS", n: ns, color: "#b0b7c3" },
  ];
  const parts = legend.filter((p) => p.n > 0);
  const total = parts.reduce((s, p) => s + p.n, 0) || 1;
  const cx = 120;
  const cy = 118;
  const r = 78;
  let a = -Math.PI / 2;
  const slices = parts.map((p) => {
    const a0 = a;
    a += (p.n / total) * Math.PI * 2;
    return { ...p, a0, a1: a };
  });
  function slicePath(a0: number, a1: number) {
    if (a1 - a0 >= Math.PI * 2 - 1e-6) {
      return `M ${cx} ${cy - r} A ${r} ${r} 0 1 1 ${cx} ${cy + r} A ${r} ${r} 0 1 1 ${cx} ${cy - r}`;
    }
    const large = a1 - a0 > Math.PI ? 1 : 0;
    const x0 = cx + Math.cos(a0) * r;
    const y0 = cy + Math.sin(a0) * r;
    const x1 = cx + Math.cos(a1) * r;
    const y1 = cy + Math.sin(a1) * r;
    return `M ${cx} ${cy} L ${x0} ${y0} A ${r} ${r} 0 ${large} 1 ${x1} ${y1} Z`;
  }
  return (
    <svg viewBox="0 0 340 236" role="img">
      {slices.map((s) => (
        <path key={s.key} d={slicePath(s.a0, s.a1)} fill={s.color} />
      ))}
      {legend.map((p, i) => (
        <g key={p.key} transform={`translate(230 ${64 + i * 36})`}>
          <rect width="12" height="12" fill={p.color} y="-10" />
          <text x="20" y="0" fontSize="13" fill="#2c3e50" fontFamily="IBM Plex Sans">
            {p.key} ({p.n})
          </text>
        </g>
      ))}
    </svg>
  );
}

export function SampleTypeBar({
  rows,
  caption = "Contrasts (red = up, blue = down, gray = NS)",
  hideNs = false,
  keepOrder = false,
}: {
  rows: { sample_type: string; n_up: number; n_down: number; n_ns: number }[];
  caption?: string;
  hideNs?: boolean;
  keepOrder?: boolean;
}) {
  const data = keepOrder
    ? rows
    : [...rows].sort((a, b) => b.n_up + b.n_down + b.n_ns - (a.n_up + a.n_down + a.n_ns));
  const labels = data.map((d) => d.sample_type || "Unknown");
  const max = Math.max(1, ...data.map((d) => d.n_up + d.n_down + (hideNs ? 0 : d.n_ns)));
  const labelWidth = Math.min(230, Math.max(72, ...labels.map((l) => Math.ceil(l.length * 6.3)), 72));
  const pad = { l: labelWidth + 14, r: hideNs ? 118 : 16, t: 12, b: 36 };
  const w = 560;
  const h = Math.max(180, 48 + data.length * 28);
  const ih = h - pad.t - pad.b;
  const rowH = data.length ? ih / data.length : 20;
  return (
    <svg viewBox={`0 0 ${w} ${h}`} role="img">
      {data.map((d, i) => {
        const y = pad.t + i * rowH + 4;
        const bh = Math.max(10, rowH - 10);
        const scale = (w - pad.l - pad.r) / max;
        const wUp = d.n_up * scale;
        const wDown = d.n_down * scale;
        const wNs = hideNs ? 0 : d.n_ns * scale;
        const shown = d.n_up + d.n_down + (hideNs ? 0 : d.n_ns);
        return (
          <g key={d.sample_type + i}>
            <text
              x={pad.l - 8}
              y={y + bh * 0.72}
              textAnchor="end"
              fontSize="11"
              fill="#2c3e50"
              fontFamily="IBM Plex Sans"
            >
              {labels[i]}
            </text>
            <rect x={pad.l} y={y} width={wUp} height={bh} fill="#c0392b" />
            <rect x={pad.l + wUp} y={y} width={wDown} height={bh} fill="#2471a3" />
            {hideNs ? null : <rect x={pad.l + wUp + wDown} y={y} width={wNs} height={bh} fill="#b0b7c3" />}
            {hideNs ? (
              <text
                x={pad.l + (shown > 0 ? wUp + wDown : 0) + 6}
                y={y + bh * 0.72}
                fontSize="11"
                fill="#5c5348"
                fontFamily="IBM Plex Sans"
              >
                {d.n_up} up, {d.n_down} down
              </text>
            ) : null}
          </g>
        );
      })}
      <text x={(pad.l + w - pad.r) / 2} y={h - 8} textAnchor="middle" fontSize="11" fill="#5c5348">
        {caption}
      </text>
    </svg>
  );
}

function mixHex(from: string, to: string, t: number) {
  const parse = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const a = parse(from);
  const b = parse(to);
  const c = a.map((v, i) => Math.round(v + (b[i] - v) * Math.max(0, Math.min(1, t))));
  return `rgb(${c[0]}, ${c[1]}, ${c[2]})`;
}

export function DivergingCount({
  rows,
  caption,
}: {
  rows: { label: string; n_up: number; n_down: number }[];
  caption: string;
}) {
  const max = Math.max(1, ...rows.map((r) => Math.max(r.n_up, r.n_down)));
  const labelW = 88;
  const numW = 42;
  const barW = 200;
  const mid = labelW + numW + barW;
  const w = mid + barW + numW + 16;
  const rowH = 52;
  const h = 34 + rows.length * rowH + 26;
  return (
    <svg viewBox={`0 0 ${w} ${h}`} role="img">
      <text x={mid - 10} y={18} textAnchor="end" fontSize="13" fill="#2471a3" fontFamily="IBM Plex Sans">
        Down
      </text>
      <text x={mid + 10} y={18} fontSize="13" fill="#c0392b" fontFamily="IBM Plex Sans">
        Up
      </text>
      <line x1={mid} y1={26} x2={mid} y2={26 + rows.length * rowH} stroke="#cfc6b8" />
      {rows.map((r, i) => {
        const y = 34 + i * rowH;
        const bh = 20;
        const wDown = (r.n_down / max) * barW;
        const wUp = (r.n_up / max) * barW;
        return (
          <g key={r.label}>
            <text x={labelW} y={y + 15} textAnchor="end" fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">
              {r.label}
            </text>
            <text x={mid - wDown - 8} y={y + 15} textAnchor="end" fontSize="13" fill="#5c5348" fontFamily="IBM Plex Sans">
              {r.n_down}
            </text>
            <rect x={mid - wDown} y={y} width={wDown} height={bh} fill="#2471a3" />
            <rect x={mid} y={y} width={wUp} height={bh} fill="#c0392b" />
            <text x={mid + wUp + 8} y={y + 15} fontSize="13" fill="#5c5348" fontFamily="IBM Plex Sans">
              {r.n_up}
            </text>
          </g>
        );
      })}
      <text x={w / 2} y={h - 6} textAnchor="middle" fontSize="12" fill="#5c5348" fontFamily="IBM Plex Sans">
        {caption}
      </text>
    </svg>
  );
}


export function CountHeatmap({
  rows,
  species,
  caption,
}: {
  rows: { label: string; counts: Record<string, { up: number; down: number }> }[];
  species: string[];
  caption: string;
}) {
  const cols = species.flatMap((sp) => [
    { species: sp, dir: "up" as const },
    { species: sp, dir: "down" as const },
  ]);
  const maxOf = (dir: "up" | "down") =>
    Math.max(1, ...rows.flatMap((r) => species.map((sp) => r.counts[sp]?.[dir] || 0)));
  const maxUp = maxOf("up");
  const maxDown = maxOf("down");
  const labelW = Math.min(250, Math.max(108, ...rows.map((r) => r.label.length * 7.2)));
  const cell = 42;
  const gap = 4;
  const w = labelW + 16 + cols.length * (cell + gap) + 12;
  const h = 58 + rows.length * (cell + gap) + 28;
  return (
    <svg viewBox={`0 0 ${w} ${h}`} role="img">
      {species.map((sp, i) => (
        <text
          key={sp}
          x={labelW + 16 + i * 2 * (cell + gap) + cell + gap / 2}
          y={16}
          textAnchor="middle"
          fontSize="13"
          fill="#2c3e50"
          fontFamily="IBM Plex Sans"
        >
          {sp}
        </text>
      ))}
      {cols.map((col, i) => (
        <text
          key={`${col.species}-${col.dir}`}
          x={labelW + 16 + i * (cell + gap) + cell / 2}
          y={36}
          textAnchor="middle"
          fontSize="12"
          fill={col.dir === "up" ? "#c0392b" : "#2471a3"}
          fontFamily="IBM Plex Sans"
        >
          {col.dir === "up" ? "Up" : "Down"}
        </text>
      ))}
      {rows.map((r, ri) => (
        <g key={r.label}>
          <text
            x={labelW}
            y={58 + ri * (cell + gap) + cell / 2 + 4}
            textAnchor="end"
            fontSize="13"
            fill="#2c3e50"
            fontFamily="IBM Plex Sans"
          >
            {r.label}
          </text>
          {cols.map((col, ci) => {
            const n = r.counts[col.species]?.[col.dir] || 0;
            const t = n / (col.dir === "up" ? maxUp : maxDown);
            const fill = n === 0 ? "#f6f3ee" : mixHex(col.dir === "up" ? "#f8e4e0" : "#e3eef6", col.dir === "up" ? "#c0392b" : "#2471a3", t);
            const x = labelW + 16 + ci * (cell + gap);
            const y = 50 + ri * (cell + gap);
            return (
              <g key={`${r.label}-${col.species}-${col.dir}`}>
                <rect x={x} y={y} width={cell} height={cell} rx={4} fill={fill} stroke="#e6e0d6" />
                <text
                  x={x + cell / 2}
                  y={y + cell / 2 + 4}
                  textAnchor="middle"
                  fontSize="13"
                  fill={t > 0.62 ? "#fff" : "#2c3e50"}
                  fontFamily="IBM Plex Sans"
                >
                  {n}
                </text>
              </g>
            );
          })}
        </g>
      ))}
      <text x={w / 2} y={h - 6} textAnchor="middle" fontSize="12" fill="#5c5348" fontFamily="IBM Plex Sans">
        {caption}
      </text>
    </svg>
  );
}

export function PairedColumns({
  groups,
  caption = "",
  upLabel = "Up",
  downLabel = "Down",
  yLabel = "",
  stretch = false,
}: {
  groups: { species: string; items: { label: string; n_up: number; n_down: number }[] }[];
  caption?: string;
  upLabel?: string;
  downLabel?: string;
  yLabel?: string;
  stretch?: boolean;
}) {
  const max = Math.max(1, ...groups.flatMap((g) => g.items.flatMap((it) => [it.n_up, it.n_down])));
  const axisW = yLabel ? 86 : 36;
  const pairW = 34;
  const catW = yLabel ? 64 : 92;
  const groupGap = 36;
  const plotH = 180;
  const top = 36;
  const base = top + plotH;
  const h = base + (yLabel ? (caption ? 176 : 150) : caption ? 108 : 86);
  let x = axisW + 8;
  const layout = groups.map((g) => {
    const start = x;
    const items = g.items.map((it) => {
      const at = x;
      x += catW;
      return { ...it, x: at };
    });
    const end = x;
    x += groupGap;
    return { ...g, start, end, items };
  });
  const w = Math.max(360, x + 12);
  const y = (n: number) => base - (n / max) * plotH;
  const ticks = [0, Math.ceil(max / 2), max];
  return (
    <svg
      viewBox={`0 0 ${w} ${h}`}
      role="img"
      style={stretch ? { width: "100%", height: "auto", maxWidth: "none" } : yLabel ? { width: w, height: h, maxWidth: "none" } : undefined}
    >
      {ticks.map((tick) => (
        <g key={tick}>
          <line x1={axisW} y1={y(tick)} x2={w - 8} y2={y(tick)} stroke="#efeae2" />
          <text x={axisW - 6} y={y(tick) + 4} textAnchor="end" fontSize="14" fill="#5c5348" fontFamily="IBM Plex Sans">
            {tick}
          </text>
        </g>
      ))}
      <line x1={axisW} y1={base} x2={w - 8} y2={base} stroke="#cfc6b8" />
      <rect x={axisW + 8} y={8} width={11} height={11} fill="#c0392b" />
      <text x={axisW + 24} y={18} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">
        {upLabel}
      </text>
      <rect x={axisW + 72} y={8} width={11} height={11} fill="#2471a3" />
      <text x={axisW + 88} y={18} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">
        {downLabel}
      </text>
      {yLabel ? (
        <text
          x={34}
          y={(top + base) / 2}
          textAnchor="middle"
          fontSize="14"
          fill="#5c5348"
          fontFamily="IBM Plex Sans"
          transform={`rotate(-90 34 ${(top + base) / 2})`}
        >
          {yLabel}
        </text>
      ) : null}
      {layout.map((g) => (
        <g key={g.species}>
          {g.species ? (
            <text x={(g.start + g.end) / 2} y={30} textAnchor="middle" fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">
              {g.species}
            </text>
          ) : null}
          {g.items.map((it) => {
            const xUp = it.x + (catW - pairW) / 2;
            const xDown = xUp + 18;
            return (
              <g key={`${g.species}-${it.label}`}>
                <rect x={xUp} y={y(it.n_up)} width={14} height={Math.max(it.n_up ? 2 : 0, base - y(it.n_up))} fill="#c0392b" />
                <rect x={xDown} y={y(it.n_down)} width={14} height={Math.max(it.n_down ? 2 : 0, base - y(it.n_down))} fill="#2471a3" />
                {it.n_up === 0 ? <line x1={xUp} y1={base} x2={xUp + 14} y2={base} stroke="#c0392b" strokeWidth="2" /> : null}
                {it.n_down === 0 ? <line x1={xDown} y1={base} x2={xDown + 14} y2={base} stroke="#2471a3" strokeWidth="2" /> : null}
                <text
                  x={it.x + catW / 2}
                  y={base + 14}
                  textAnchor="end"
                  fontSize="14"
                  fill="#2c3e50"
                  fontFamily="IBM Plex Sans"
                  transform={`rotate(-55 ${it.x + catW / 2} ${base + 14})`}
                >
                  {it.label}
                </text>
              </g>
            );
          })}
        </g>
      ))}
      {caption ? (
        <text x={w / 2} y={h - 8} textAnchor="middle" fontSize="12" fill="#5c5348" fontFamily="IBM Plex Sans">
          {caption}
        </text>
      ) : null}
    </svg>
  );
}
