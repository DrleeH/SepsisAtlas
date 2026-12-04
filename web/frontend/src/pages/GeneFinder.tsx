import { FormEvent, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { FINDER_MODULES, OverviewSearch, api, loadGenePage } from "../api";

const EXAMPLES = ["TNF", "IL1B", "Il1b", "Tnf"];

function pairName(row: { human_gene: string | null; mouse_gene: string | null; gene: string }) {
  return [row.human_gene, row.mouse_gene].filter(Boolean).join(" / ") || row.gene;
}

function SymbolLink({ symbol }: { symbol: string | null }) {
  if (!symbol) return <>—</>;
  return (
    <Link to={`/gene?gene=${encodeURIComponent(symbol)}`} onMouseEnter={() => loadGenePage(symbol)}>
      {symbol}
    </Link>
  );
}

export default function GeneFinder() {
  const nav = useNavigate();
  const [sp, setSp] = useSearchParams();
  const query = sp.get("gene") || "";
  const [module, setModule] = useState<(typeof FINDER_MODULES)[number]>("All modules");
  const [draft, setDraft] = useState(query);
  const [data, setData] = useState<OverviewSearch | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setDraft(query);
  }, [query]);

  useEffect(() => {
    if (data?.match === "exact" && data.genes.length === 1) loadGenePage(data.genes[0].gene);
  }, [data]);

  useEffect(() => {
    if (!query) {
      setData(null);
      setErr(null);
      return;
    }
    let stop = false;
    setLoading(true);
    setErr(null);
    api
      .searchOverview(query)
      .then((res) => {
        if (!stop) setData(res);
      })
      .catch((e: Error) => {
        if (!stop) setErr(e.message || "Search failed");
      })
      .finally(() => {
        if (!stop) setLoading(false);
      });
    return () => {
      stop = true;
    };
  }, [query]);

  function go(symbol: string, mod: (typeof FINDER_MODULES)[number] = module) {
    const gene = symbol.trim();
    if (!gene) return;
    if (mod === "All modules") {
      setSp({ gene });
      return;
    }
    if (mod === "Literature evidence") {
      nav(`/textmining?gene=${encodeURIComponent(gene)}`);
      return;
    }
    nav(`/search?module=${encodeURIComponent(mod)}&gene=${encodeURIComponent(gene)}`);
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    go(draft);
  }

  return (
    <>
      <div className="page-head">
        <div>
          <p className="kicker">Gene search</p>
          <h1>Search</h1>
        </div>
      </div>
      <p className="lede">
        Choose all modules to see how many papers and significant datasets match a gene, or open one module
        directly. Official symbols and former names both work.
      </p>
      <form className="finder-bar" onSubmit={submit}>
        <select aria-label="Module" value={module} onChange={(e) => setModule(e.target.value as (typeof FINDER_MODULES)[number])}>
          {FINDER_MODULES.map((item) => (
            <option key={item} value={item}>
              {item}
            </option>
          ))}
        </select>
        <input
          aria-label="Gene symbol"
          placeholder="Enter a gene symbol, e.g. TNF"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          spellCheck={false}
        />
        <button className="btn" type="submit">
          Search
        </button>
      </form>
      <ul className="gene-examples">
        {EXAMPLES.map((symbol) => (
          <li key={symbol}>
            <button type="button" onClick={() => go(symbol)}>
              {symbol}
            </button>
          </li>
        ))}
      </ul>
      {loading ? <p className="muted">Searching…</p> : null}
      {err ? <p className="error">{err}</p> : null}
      {data && !loading && data.match === "alias" ? (
        <p className="match-note">
          {data.q} is a former name of {data.genes.map((row) => pairName(row)).join(", ")}.
        </p>
      ) : null}
      {data && !loading && data.match === "prefix" ? (
        <p className="match-note">No exact symbol for {data.q}. Showing genes that start with {data.gene_key}.</p>
      ) : null}
      {data && !loading && data.genes.length > 0 ? (
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th>Human gene</th>
                <th>Mouse gene</th>
                <th>Former names</th>
                <th className="num">Papers</th>
                <th className="num">Differential expression</th>
                <th className="num">External stimulus</th>
                <th className="num">Genetic perturbation</th>
                <th className="num">Prognosis</th>
                <th className="num">Time series</th>
              </tr>
            </thead>
            <tbody>
              {data.genes.map((row) => (
                <tr key={row.gene_key}>
                  <td className="gene">
                    <SymbolLink symbol={row.human_gene} />
                  </td>
                  <td className="gene">
                    <SymbolLink symbol={row.mouse_gene} />
                  </td>
                  <td className="former">{row.former_names.length ? row.former_names.join(", ") : "—"}</td>
                  <td className="num">{row.papers}</td>
                  <td className="num">{row.differential_expression}</td>
                  <td className="num">{row.external_stimulus}</td>
                  <td className="num">{row.genetic_perturbation}</td>
                  <td className="num">{row.prognosis}</td>
                  <td className="num">{row.time_series}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {data && !loading && data.genes.length === 0 ? (
        <div className="empty">No gene in the warehouse starts with {data.gene_key}.</div>
      ) : null}
    </>
  );
}
