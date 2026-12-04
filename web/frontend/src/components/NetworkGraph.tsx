import { useMemo, useState } from "react";

export type NetNode = { id: string; label: string; query?: boolean; n?: number };
export type NetEdge = {
  source: string;
  source_key: string;
  target: string;
  target_key: string;
  relation: string;
  n: number;
  confidence: number;
};

type Kind = "up" | "down" | "other";
type Role = "query" | "drug" | "up" | "down";
type Side = "left" | "right" | "top" | "center";

type DrawNode = {
  id: string;
  label: string;
  role: Role;
  n: number;
};

const KIND_COLOR: Record<Kind, string> = {
  up: "#c0392b",
  down: "#2471a3",
  other: "#5b6780",
};

const TOP_N = 5;
const LINE = 1.5;

function edgeKind(rel: string): Kind {
  const r = (rel || "").toLowerCase();
  if (r.includes("up") || r.includes("activ") || r.includes("promot")) return "up";
  if (r.includes("down") || r.includes("inhibit") || r.includes("repress") || r.includes("suppres")) return "down";
  return "other";
}

function relationLabel(rel: string) {
  return (rel || "regulates").replace(/_/g, " ");
}

function clip(label: string, n: number) {
  if (label.length <= n) return label;
  return `${label.slice(0, n - 1)}…`;
}

function drugId(id: string) {
  return `drug:${id}`;
}

function placeSpread(
  items: DrawNode[],
  pos: Record<string, { x: number; y: number; side: Side }>,
  cx: number,
  cy: number,
  startDeg: number,
  sweep: number,
  side: Side,
) {
  const rings = [230, 340, 280];
  items.forEach((item, i) => {
    const t = items.length === 1 ? 0.5 : i / (items.length - 1);
    const deg = ((startDeg + sweep * t) * Math.PI) / 180;
    const ring = rings[i % rings.length];
    pos[item.id] = { x: cx + Math.cos(deg) * ring, y: cy + Math.sin(deg) * ring, side };
  });
}

export default function NetworkGraph({
  nodes,
  edges,
  drugNodes = [],
  drugEdges = [],
  onSelect,
}: {
  nodes: NetNode[];
  edges: NetEdge[];
  drugNodes?: NetNode[];
  drugEdges?: NetEdge[];
  onSelect?: (gene: string) => void;
}) {
  const [hover, setHover] = useState<string | null>(null);
  const model = useMemo(() => {
    const query = nodes.find((n) => n.query) || drugNodes.find((n) => n.query) || nodes[0];
    if (!query) return null;
    const qid = query.id;

    const geneEdges = edges.filter((e) => e.source_key !== e.target_key);
    const incoming = new Set<string>();
    const outgoing = new Set<string>();
    geneEdges.forEach((e) => {
      if (e.target_key === qid && e.source_key !== qid) incoming.add(e.source_key);
      if (e.source_key === qid && e.target_key !== qid) outgoing.add(e.target_key);
    });

    const geneById = new Map<string, DrawNode>();
    nodes.forEach((n) => {
      if (n.id === qid || n.query) return;
      const role: Role = incoming.has(n.id) ? "up" : "down";
      if (!incoming.has(n.id) && !outgoing.has(n.id)) return;
      geneById.set(n.id, { id: n.id, label: n.label, role, n: n.n || 0 });
    });
    const upsAll = [...geneById.values()].filter((n) => n.role === "up").sort((a, b) => b.n - a.n);
    const downsAll = [...geneById.values()].filter((n) => n.role === "down").sort((a, b) => b.n - a.n);
    const ups = upsAll.slice(0, TOP_N);
    const downs = downsAll.slice(0, TOP_N);
    const geneKeep = new Set([...ups, ...downs].map((n) => n.id));

    const drugsAll = drugNodes
      .filter((n) => !n.query && n.id !== qid)
      .map((n) => ({ id: drugId(n.id), label: n.label, role: "drug" as const, n: n.n || 0 }))
      .sort((a, b) => b.n - a.n);
    const drugs = drugsAll.slice(0, TOP_N);
    const drugKeep = new Set(drugs.map((n) => n.id));

    const merged = new Map<string, NetEdge & { kind: Kind }>();
    const take = (e: NetEdge, sourceKey: string, targetKey: string) => {
      const kind = edgeKind(e.relation);
      const id = `${sourceKey}|${targetKey}|${kind}`;
      const prev = merged.get(id);
      if (!prev || e.n > prev.n) {
        merged.set(id, { ...e, source_key: sourceKey, target_key: targetKey, kind, n: (prev?.n || 0) + e.n });
      } else {
        prev.n += e.n;
      }
    };
    geneEdges.forEach((e) => {
      const ends = [e.source_key, e.target_key];
      if (!ends.includes(qid)) return;
      const other = e.source_key === qid ? e.target_key : e.source_key;
      if (!geneKeep.has(other)) return;
      take(e, e.source_key, e.target_key);
    });
    drugEdges.forEach((e) => {
      const sourceKey = e.source_key === qid ? qid : drugId(e.source_key);
      const targetKey = e.target_key === qid ? qid : drugId(e.target_key);
      if (sourceKey !== qid && !drugKeep.has(sourceKey)) return;
      if (targetKey !== qid && !drugKeep.has(targetKey)) return;
      take(e, sourceKey, targetKey);
    });

    const cx = 520;
    const cy = 360;
    const pos: Record<string, { x: number; y: number; side: Side }> = {
      [qid]: { x: cx, y: cy, side: "center" },
    };
    placeSpread(ups, pos, cx, cy, 105, 95, "left");
    placeSpread(downs, pos, cx, cy, -20, 100, "right");
    placeSpread(drugs, pos, cx, cy, 230, 80, "top");

    let minX = cx;
    let minY = cy;
    let maxX = cx;
    let maxY = cy;
    Object.values(pos).forEach((p) => {
      const label = p.side === "center" ? 36 : 150;
      const x0 = p.side === "right" ? p.x - 16 : p.side === "top" ? p.x - label / 2 : p.x - 16 - label;
      const x1 = p.side === "left" ? p.x + 16 : p.side === "top" ? p.x + label / 2 : p.x + 16 + (p.side === "right" ? label : 0);
      const y0 = p.side === "top" ? p.y - 32 : p.y - 18;
      const y1 = p.y + 18;
      minX = Math.min(minX, x0);
      maxX = Math.max(maxX, x1);
      minY = Math.min(minY, y0);
      maxY = Math.max(maxY, y1);
    });
    const shiftX = 20 - minX;
    const shiftY = 56 - minY;
    Object.values(pos).forEach((p) => {
      p.x += shiftX;
      p.y += shiftY;
    });
    const w = maxX + shiftX + 24;
    const h = maxY + shiftY + 28;

    const drawn = [...merged.values()].flatMap((e) => {
      const a = pos[e.source_key];
      const b = pos[e.target_key];
      if (!a || !b) return [];
      return [{ edge: e, a, b }];
    });
    const grouped = new Map<string, typeof drawn>();
    drawn.forEach((item) => {
      const key = `${item.edge.source_key}>${item.edge.target_key}`;
      const list = grouped.get(key) || [];
      list.push(item);
      grouped.set(key, list);
    });
    const paths = drawn.map((item) => {
      const forward = `${item.edge.source_key}>${item.edge.target_key}`;
      const list = grouped.get(forward) || [item];
      const i = list.indexOf(item);
      const hasReverse = grouped.has(`${item.edge.target_key}>${item.edge.source_key}`);
      const a = item.a;
      const b = item.b;
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const len = Math.hypot(dx, dy) || 1;
      const ux = dx / len;
      const uy = dy / len;
      const ra = item.edge.source_key === qid ? 24 : 10;
      const rb = item.edge.target_key === qid ? 26 : 14;
      const x1 = a.x + ux * ra;
      const y1 = a.y + uy * ra;
      const x2 = b.x - ux * rb;
      const y2 = b.y - uy * rb;
      const curve = (i - (list.length - 1) / 2) * 8 + (hasReverse ? 6 : 0);
      const mx = (x1 + x2) / 2 - uy * curve;
      const my = (y1 + y2) / 2 + ux * curve;
      return {
        id: `${item.edge.source_key}|${item.edge.target_key}|${item.edge.kind}`,
        d: `M ${x1} ${y1} Q ${mx} ${my} ${x2} ${y2}`,
        kind: item.edge.kind,
        edge: item.edge,
      };
    });

    return {
      w,
      h,
      qid,
      pos,
      paths,
      drawNodes: [
        { id: qid, label: query.label, role: "query" as const, n: query.n || 0 },
        ...drugs,
        ...ups,
        ...downs,
      ],
      shownDrugs: drugs.length,
      totalDrugs: drugsAll.length,
      shownUp: ups.length,
      totalUp: upsAll.length,
      shownDown: downs.length,
      totalDown: downsAll.length,
    };
  }, [nodes, edges, drugNodes, drugEdges]);

  if (!model || model.drawNodes.length < 2) return <div className="empty">No regulatory links for this gene.</div>;

  const caption = hover ? model.paths.find((e) => e.id === hover)?.edge : null;
  const trimmed =
    model.totalDrugs > model.shownDrugs || model.totalUp > model.shownUp || model.totalDown > model.shownDown;
  const idle = caption
    ? ""
    : `Each gene and each drug is its own node, spread around the queried gene. Drugs sit above, upstream genes to the left, and downstream genes to the right. Two arrows mean the pair regulates each other.${
        trimmed ? " Each group shows the 5 items reported by the most papers." : ""
      }`;

  return (
    <div className="network-wrap">
      <svg viewBox={`0 0 ${model.w} ${model.h}`} role="img" className="network-svg" aria-label="Regulatory network">
        <defs>
          {(["up", "down", "other"] as Kind[]).map((kind) => (
            <marker key={kind} id={`net-arrow-${kind}`} markerWidth="7" markerHeight="7" refX="6.2" refY="3.5" orient="auto">
              <path d="M0,0 L7,3.5 L0,7 Z" fill={KIND_COLOR[kind]} />
            </marker>
          ))}
        </defs>
        <line x1={16} y1={22} x2={40} y2={22} stroke={KIND_COLOR.up} strokeWidth={2} markerEnd="url(#net-arrow-up)" />
        <text x={48} y={26} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">Upregulates</text>
        <line x1={158} y1={22} x2={182} y2={22} stroke={KIND_COLOR.down} strokeWidth={2} markerEnd="url(#net-arrow-down)" />
        <text x={190} y={26} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">Inhibits</text>
        <line x1={268} y1={22} x2={292} y2={22} stroke={KIND_COLOR.other} strokeWidth={2} markerEnd="url(#net-arrow-other)" />
        <text x={300} y={26} fontSize="14" fill="#2c3e50" fontFamily="IBM Plex Sans">Other</text>
        {model.paths.map((e) => {
          const on = hover === e.id;
          return (
            <path
              key={e.id}
              d={e.d}
              fill="none"
              stroke={KIND_COLOR[e.kind]}
              strokeWidth={on ? LINE + 0.6 : LINE}
              strokeOpacity={hover && !on ? 0.16 : 0.9}
              strokeLinecap="round"
              markerEnd={`url(#net-arrow-${e.kind})`}
              onMouseEnter={() => setHover(e.id)}
              onMouseLeave={() => setHover(null)}
            >
              <title>{`${e.edge.source} ${relationLabel(e.edge.relation)} ${e.edge.target}`}</title>
            </path>
          );
        })}
        {model.drawNodes.map((n) => {
          const p = model.pos[n.id];
          if (!p) return null;
          const query = n.role === "query";
          const drug = n.role === "drug";
          const hasDown = model.drawNodes.some((item) => item.role === "down");
          const label = drug ? clip(n.label, 26) : n.label;
          const clickable = !query && !drug;
          const labelX = query ? (hasDown ? 0 : 28) : p.side === "left" ? -14 : p.side === "top" ? 0 : 14;
          const labelY = query ? (hasDown ? -32 : 4) : p.side === "top" ? -16 : 4;
          const labelAnchor = query ? (hasDown ? "middle" : "start") : p.side === "left" ? "end" : p.side === "top" ? "middle" : "start";
          return (
            <g
              key={n.id}
              transform={`translate(${p.x} ${p.y})`}
              style={{ cursor: clickable ? "pointer" : "default" }}
              onClick={() => {
                if (clickable) onSelect?.(n.label);
              }}
            >
              {label !== n.label ? <title>{n.label}</title> : null}
              {query ? <circle r={20} fill="#c0392b" /> : null}
              {drug ? <rect x={-6} y={-6} width={12} height={12} rx={2} fill="#0f766e" /> : null}
              {!query && !drug ? <circle r={7} fill="#1b2a4e" /> : null}
              <text
                x={labelX}
                y={labelY}
                textAnchor={labelAnchor}
                fontSize="14"
                fontFamily="IBM Plex Sans"
                fontWeight={query ? 600 : 400}
                fill="#1d283a"
                stroke="#fff"
                strokeWidth={4}
                paintOrder="stroke"
              >
                {label}
              </text>
            </g>
          );
        })}
      </svg>
      <p className="plot-caption">
        {caption
          ? `${caption.source} ${relationLabel(caption.relation)} ${caption.target} · ${caption.n} ${
              caption.n === 1 ? "paper" : "papers"
            }`
          : idle}
      </p>
    </div>
  );
}
