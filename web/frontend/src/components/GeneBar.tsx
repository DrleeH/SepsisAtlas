import { FormEvent, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { SEARCH_MODULES } from "../api";

type Props = {
  gene?: string;
  module?: string;
  onSearch?: (gene: string, module: string) => void;
  size?: "hero" | "compact";
  showModule?: boolean;
};

export default function GeneBar({
  gene = "",
  module = SEARCH_MODULES[0],
  onSearch,
  size = "compact",
  showModule = true,
}: Props) {
  const nav = useNavigate();
  const [g, setG] = useState(gene);
  const [m, setM] = useState(module);
  useEffect(() => {
    setG(gene);
    setM(module);
  }, [gene, module]);

  function submit(e: FormEvent) {
    e.preventDefault();
    const symbol = g.trim();
    if (!symbol) return;
    if (onSearch) onSearch(symbol, m);
    else nav(`/search?gene=${encodeURIComponent(symbol)}&module=${encodeURIComponent(m)}`);
  }

  return (
    <form className={`search-instrument ${size}${showModule ? "" : " no-module"}`} onSubmit={submit}>
      <input
        aria-label="Gene symbol"
        placeholder="Enter a gene symbol, e.g. TNF"
        value={g}
        onChange={(e) => setG(e.target.value)}
        spellCheck={false}
      />
      {showModule && (
        <select aria-label="Module" value={m} onChange={(e) => setM(e.target.value)}>
          {SEARCH_MODULES.map((x) => (
            <option key={x} value={x}>
              {x}
            </option>
          ))}
        </select>
      )}
      <button className="btn" type="submit">
        Search
      </button>
    </form>
  );
}
