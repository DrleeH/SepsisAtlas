import { useEffect, useRef, useState } from "react";

type Tissue = { name: string; n_up: number; n_down: number };
type Group = { label: string; n_up: number; n_down: number; tissues: Tissue[] };

const SRC: Record<string, string> = {
  Human: "/anatomogram/homo_sapiens.male.svg",
  Mouse: "/anatomogram/mus_musculus.male.svg",
};

const TO_ORGAN: Record<string, string[]> = {
  heart: ["heart"],
  he: ["heart"],
  liver: ["liver"],
  "liver tissue": ["liver"],
  li: ["liver"],
  lung: ["lung"],
  lu: ["lung"],
  spleen: ["spleen"],
  sp: ["spleen"],
  kidney: ["kidney"],
  "whole kidney": ["kidney"],
  ki: ["kidney"],
  brain: ["brain"],
  brainstem: ["brain"],
  hippocampus: ["hippocampus", "brain"],
  "dorsal hippocampus": ["hippocampus", "brain"],
  "ventral hippocampus": ["hippocampus", "brain"],
  "bone marrow": ["bone marrow"],
  bm: ["bone marrow"],
  skin: ["skin"],
  thymus: ["thymus"],
  th: ["thymus"],
  "adipose tissue": ["adipose tissue", "white adipose tissue", "brown adipose tissue"],
  adipose: ["adipose tissue", "white adipose tissue", "brown adipose tissue"],
  "skeletal muscle": ["skeletal muscle", "quadriceps femoris"],
  gastrocnemius: ["skeletal muscle", "quadriceps femoris"],
  colon: ["colon"],
  co: ["colon"],
  "small intestine": ["small intestine"],
  intestine: ["small intestine", "colon"],
  cecum: ["caecum"],
  "lymph node": ["lymph node"],
  iln: ["lymph node"],
  "adrenal gland": ["adrenal gland"],
  stomach: ["stomach"],
  aorta: ["aorta"],
  pancreas: ["pancreas"],
  esophagus: ["esophagus"],
  trachea: ["trachea"],
  "spinal cord": ["spinal cord"],
  "urinary bladder": ["urinary bladder"],
  "gall bladder": ["gall bladder"],
};

function targetsFor(name: string, present: Set<string>): string[] {
  const keys = (TO_ORGAN[name.toLowerCase()] || []).filter((key) => present.has(key));
  if (!keys.length) return [];
  if (name.toLowerCase().includes("hippocampus") && keys.includes("hippocampus")) return ["hippocampus"];
  if (name.toLowerCase() === "brainstem" || name.toLowerCase() === "brain") return keys.includes("brain") ? ["brain"] : keys;
  return keys;
}

const REST: Record<string, string> = {
  brain: "#e4b3c2",
  hippocampus: "#d9899a",
  cerebellum: "#e7c4cf",
  heart: "#d45b70",
  lung: "#8eb8d8",
  liver: "#c9846a",
  kidney: "#c46b62",
  spleen: "#b07aa8",
  stomach: "#e3b07a",
  pancreas: "#e8c98a",
  "small intestine": "#e6c36a",
  colon: "#d7b15a",
  caecum: "#c9a24e",
  ileum: "#e0c070",
  jejunum: "#e8cc78",
  duodenum: "#dcb86a",
  rectum: "#c9a35a",
  appendix: "#d2b06a",
  "gall bladder": "#7fbf7a",
  "adrenal gland": "#e0c15a",
  thymus: "#e8a0b4",
  "adipose tissue": "#f0d7a8",
  "white adipose tissue": "#f3e0b8",
  "brown adipose tissue": "#e8c090",
  "bone marrow": "#e8d0c4",
  testis: "#e8c8a8",
  esophagus: "#e7cbb0",
  trachea: "#d7e4ee",
  aorta: "#c96b78",
  diaphragm: "#e4c2bc",
  "urinary bladder": "#e8d29a",
  eye: "#d9e6f2",
};

const HIDDEN = new Set(["bone", "cartilage", "femur", "skull", "rib", "vertebra", "spine"]);

/** Gross tissues that occur in the mouse datasets, matched to anatomogram titles. */
const IN_DATA = new Set([
  "liver",
  "spleen",
  "lung",
  "kidney",
  "heart",
  "brain",
  "bone marrow",
  "thymus",
  "adrenal gland",
  "caecum",
  "colon",
  "lymph node",
  "skin",
  "blood vessel",
  "circulatory system",
]);

const SURFACE = new Set(["skin"]);
const VESSEL = new Set(["blood vessel", "circulatory system"]);

function isHidden(name: string) {
  if (VESSEL.has(name)) return false;
  return HIDDEN.has(name) || /artery|vein|vessel|aorta|circulatory/.test(name);
}

function isAdipose(name: string) {
  return name.toLowerCase().includes("adipose");
}

function ink(up: number, down: number) {
  if (up > 0 && down > 0) return "#c4a3c8";
  return down > up ? "#8eb8d6" : "#e7a09c";
}

function restColor(name: string) {
  if (REST[name]) return REST[name];
  let hash = 0;
  for (const ch of name) hash = (hash * 33 + ch.charCodeAt(0)) % 360;
  return `hsl(${hash} 42% 72%)`;
}

function pretty(name: string) {
  return name.replace(/\b[a-z]/g, (ch) => ch.toUpperCase());
}

function countText(up: number, down: number) {
  if (up > 0 && down > 0) return `${up} up, ${down} down`;
  if (down > 0) return `${down} down`;
  return `${up} up`;
}

function shapesUnder(el: Element): SVGElement[] {
  const own = el.matches("path, polygon, circle, ellipse, rect, use") ? [el as SVGElement] : [];
  return [...own, ...el.querySelectorAll("path, polygon, circle, ellipse, rect, use")] as SVGElement[];
}

function AnatomogramPanel({ species, tissues }: { species: string; tissues: Tissue[] }) {
  const host = useRef<HTMLDivElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const [tip, setTip] = useState<{ x: number; y: number; text: string } | null>(null);
  const [missing, setMissing] = useState<string[]>([]);
  const [legend, setLegend] = useState<{ text: string; color: string }[]>([]);

  useEffect(() => {
    const node = host.current;
    const src = SRC[species];
    if (!node || !src) return;
    let cancel = false;
    const cleanups: Array<() => void> = [];
    fetch(src)
      .then((res) => res.text())
      .then((svg) => {
        if (cancel || !host.current) return;
        const parsed = new DOMParser().parseFromString(svg, "image/svg+xml");
        const imported = parsed.documentElement;
        if (!imported || imported.tagName.toLowerCase() !== "svg" || !host.current) return;
        host.current.replaceChildren(document.importNode(imported, true));
        const root = host.current.querySelector("svg");
        if (!root) return;
        root.setAttribute("width", "100%");
        root.setAttribute("height", "100%");
        root.querySelectorAll("a").forEach((link) => link.remove());

        root.querySelectorAll("#LAYER_OUTLINE path").forEach((path) => {
          const el = path as SVGElement;
          el.style.fill = "#f4efe6";
          el.style.fillRule = "nonzero";
          el.style.stroke = "none";
          el.style.fillOpacity = "1";
        });

        const byTitle = new Map<string, Element[]>();
        root.querySelectorAll("#LAYER_EFO title").forEach((title) => {
          const name = (title.textContent || "").trim().toLowerCase();
          const parent = title.parentElement;
          if (!name || !parent) return;
          const list = byTitle.get(name) || [];
          list.push(parent);
          byTitle.set(name, list);
        });

        const present = new Set(byTitle.keys());
        const placed = new Map<string, Tissue[]>();
        const unmatched: string[] = [];
        for (const tissue of tissues) {
          if (isAdipose(tissue.name)) continue;
          const keys = targetsFor(tissue.name, present);
          if (!keys.length) {
            unmatched.push(tissue.name);
            continue;
          }
          for (const key of keys) {
            const list = placed.get(key) || [];
            list.push(tissue);
            placed.set(key, list);
          }
        }
        setMissing(unmatched);

        const painted: { key: string; parents: Element[]; area: number; diff: boolean; vessel: boolean }[] = [];
        const notes: { text: string; color: string; n: number }[] = [];

        for (const [organ, parents] of byTitle) {
          if (isHidden(organ) || isAdipose(organ) || !IN_DATA.has(organ)) {
            parents.forEach((parent) => parent.setAttribute("display", "none"));
            continue;
          }
          const shapes = parents.flatMap((parent) => {
            parent.removeAttribute("display");
            return shapesUnder(parent);
          });
          let minX = Infinity;
          let minY = Infinity;
          let maxX = -Infinity;
          let maxY = -Infinity;
          for (const shape of shapes) {
            if (!(shape instanceof SVGGraphicsElement)) continue;
            const box = shape.getBoundingClientRect();
            if (!box.width && !box.height) continue;
            minX = Math.min(minX, box.left);
            minY = Math.min(minY, box.top);
            maxX = Math.max(maxX, box.right);
            maxY = Math.max(maxY, box.bottom);
          }
          const area = minX < Infinity ? (maxX - minX) * (maxY - minY) : 0;
          const hits = (placed.get(organ) || []).filter((hit) => !isAdipose(hit.name));
          const up = hits.reduce((sum, hit) => sum + hit.n_up, 0);
          const down = hits.reduce((sum, hit) => sum + hit.n_down, 0);
          const diff = up + down > 0;
          const vessel = VESSEL.has(organ);
          const color = diff ? ink(up, down) : "#b5aea6";
          const text = diff
            ? hits.map((hit) => `${hit.name} · ${countText(hit.n_up, hit.n_down)}`).join("; ")
            : pretty(organ);
          for (const shape of shapes) {
            shape.style.fill = diff ? color : "none";
            shape.style.fillOpacity = diff ? "0.55" : "1";
            shape.style.stroke = color;
            shape.style.strokeOpacity = "1";
            shape.style.strokeWidth = vessel ? "0.35" : "0.5";
            shape.style.vectorEffect = "non-scaling-stroke";
            shape.style.pointerEvents = vessel ? "none" : "auto";
            shape.style.cursor = vessel ? "default" : "pointer";
            const enter = (event: Event) => {
              const box = card.current?.getBoundingClientRect();
              const mouse = event as MouseEvent;
              if (!box) return;
              setTip({ x: mouse.clientX - box.left + 12, y: mouse.clientY - box.top + 12, text });
            };
            const leave = () => setTip(null);
            shape.addEventListener("mouseenter", enter);
            shape.addEventListener("mousemove", enter);
            shape.addEventListener("mouseleave", leave);
            cleanups.push(() => {
              shape.removeEventListener("mouseenter", enter);
              shape.removeEventListener("mousemove", enter);
              shape.removeEventListener("mouseleave", leave);
            });
          }
          if (diff && !vessel) notes.push({ text, color, n: up + down });
          painted.push({ key: organ, parents, area, diff, vessel });
        }

        const layer = root.querySelector("#LAYER_EFO");
        const rank = (item: { key: string; vessel: boolean; diff: boolean }) =>
          item.vessel ? 0 : SURFACE.has(item.key) ? 1 : item.diff ? 3 : 2;
        painted
          .sort((a, b) => rank(a) - rank(b) || b.area - a.area)
          .forEach((item) => item.parents.forEach((parent) => layer?.append(parent)));
        notes.sort((a, b) => b.n - a.n || a.text.localeCompare(b.text));
        setLegend(notes.map(({ text, color }) => ({ text, color })));
      })
      .catch(() => {
        if (!cancel && host.current) host.current.textContent = "Anatomogram could not be loaded.";
      });
    return () => {
      cancel = true;
      cleanups.forEach((fn) => fn());
    };
  }, [species, tissues]);

  return (
    <div className="anatomogram-card" ref={card} onMouseLeave={() => setTip(null)}>
      <div className="anatomogram-species">{species}</div>
      <div className="anatomogram-host" ref={host} />
      {legend.length ? (
        <ul className="anatomogram-legend">
          {legend.map((item) => (
            <li key={item.text}>
              <i style={{ background: item.color }} />
              {item.text}
            </li>
          ))}
        </ul>
      ) : null}
      {tip ? (
        <div className="anatomogram-tip" style={{ left: tip.x, top: tip.y }}>
          {tip.text}
        </div>
      ) : null}
      {missing.length ? <p className="anatomogram-missing">Not drawn: {missing.join(", ")}</p> : null}
    </div>
  );
}

export function AnatomogramFigure({ groups, caption }: { groups: Group[]; caption: string }) {
  return (
    <div className="anatomogram">
      <div className="anatomogram-row">
        {groups.map((group) => (
          <AnatomogramPanel key={group.label} species={group.label} tissues={group.tissues} />
        ))}
      </div>
      <p className="anatomogram-caption">{caption}</p>
    </div>
  );
}
