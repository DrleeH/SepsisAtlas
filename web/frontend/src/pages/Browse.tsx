import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Analysis, api, BrowseItem, DOWNLOADS_ENABLED, Filters, fmtN, fmtP, MODULES } from "../api";
import DataTable from "../components/DataTable";
import { ForestPlot, VolcanoPlot } from "../components/Plots";

function geoUrl(accession: string) {
  return `https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=${encodeURIComponent(accession)}`;
}

export function BrowseList() {
  const [sp, setSp] = useSearchParams();
  const [filters, setFilters] = useState<Filters | null>(null);
  const [items, setItems] = useState<BrowseItem[]>([]);
  const [total, setTotal] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [form, setForm] = useState({
    module: sp.get("module") && MODULES.includes(sp.get("module") as (typeof MODULES)[number]) ? sp.get("module")! : "",
    species: "",
    sample_type: "",
    sample_detail: "",
    q: "",
    offset: 0,
  });

  useEffect(() => {
    const m = sp.get("module") || "";
    if (m && MODULES.includes(m as (typeof MODULES)[number]) && m !== form.module) {
      setForm((f) => ({ ...f, module: m, species: "", sample_type: "", sample_detail: "", offset: 0 }));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sp]);

  useEffect(() => {
    api
      .filters({
        module: form.module || undefined,
        species: form.species || undefined,
        sample_type: form.sample_type || undefined,
      })
      .then(setFilters)
      .catch((e) => setErr(e.message));
  }, [form.module, form.species, form.sample_type]);

  useEffect(() => {
    api
      .browse({ ...form, limit: 36 })
      .then((r) => {
        setItems(r.items);
        setTotal(r.total);
      })
      .catch((e) => setErr(e.message));
  }, [form]);

  function setModule(v: string) {
    setForm((f) => ({ ...f, module: v, species: "", sample_type: "", sample_detail: "", offset: 0 }));
    const next = new URLSearchParams(sp);
    if (v) next.set("module", v);
    else next.delete("module");
    setSp(next, { replace: true });
  }

  function setSpecies(v: string) {
    setForm((f) => ({ ...f, species: v, sample_type: "", sample_detail: "", offset: 0 }));
  }

  function setSampleType(v: string) {
    setForm((f) => ({ ...f, sample_type: v, sample_detail: "", offset: 0 }));
  }

  function setDetail(v: string) {
    setForm((f) => ({ ...f, sample_detail: v, offset: 0 }));
  }

  function setQ(v: string) {
    setForm((f) => ({ ...f, q: v, offset: 0 }));
  }

  function setOffset(v: number) {
    setForm((f) => ({ ...f, offset: v }));
  }

  const pages = Math.max(1, Math.ceil(total / 36));
  const page = Math.floor(form.offset / 36) + 1;

  return (
    <>
      <p className="kicker">Browse</p>
      <h1>Find a cohort</h1>
      <p className="lede">
        Filters follow the English annotation table: module, then species, sample class, and sample.
      </p>
      {err ? <p className="error">{err}</p> : null}
      <div className="cascade">
        <div className="field">
          <label>1 · Module</label>
          <select value={form.module} onChange={(e) => setModule(e.target.value)}>
            <option value="">All modules</option>
            {MODULES.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
        </div>
        <div className="field">
          <label>2 · Species</label>
          <select value={form.species} onChange={(e) => setSpecies(e.target.value)}>
            <option value="">Any</option>
            {(filters?.species || []).map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </div>
        <div className="field">
          <label>3 · Sample class</label>
          <select value={form.sample_type} onChange={(e) => setSampleType(e.target.value)}>
            <option value="">Any</option>
            {(filters?.sample_type || []).map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </div>
        <div className="field grow">
          <label>4 · Sample</label>
          <select
            value={form.sample_detail}
            onChange={(e) => setDetail(e.target.value)}
            disabled={!form.sample_type}
          >
            <option value="">Any</option>
            {(filters?.sample_detail || []).map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </div>
        <div className="field">
          <label>Accession</label>
          <input value={form.q} onChange={(e) => setQ(e.target.value)} placeholder="GSE…" />
        </div>
      </div>
      <p className="muted">{total.toLocaleString("en-US")} dataset × module cards</p>
      <div className="card-grid">
        {items.map((it) => (
          <article className="dataset-card" key={`${it.dataset}-${it.module}`}>
            <Link to={`/browse/${encodeURIComponent(it.dataset)}?module=${encodeURIComponent(it.module)}`}>
              <span className="badge">{it.module}</span>
              <h3>{it.dataset}</h3>
              <p>
                {it.species} · {it.sample_type}
                {it.sample_detail ? ` · ${it.sample_detail}` : ""}
              </p>
              <p className="card-meta">
                {it.n_analyses} {it.n_analyses === 1 ? "analysis" : "analyses"}
                {it.title ? ` · ${it.title}` : ""}
              </p>
            </Link>
            <span className="card-actions">
              <a href={geoUrl(it.dataset)} target="_blank" rel="noreferrer">
                GEO
              </a>
              {DOWNLOADS_ENABLED ? (
                <a
                  className="btn small"
                  href={api.datasetCsvUrl(it.dataset, it.module)}
                  onClick={(e) => e.stopPropagation()}
                >
                  Download
                </a>
              ) : null}
            </span>
          </article>
        ))}
      </div>
      {pages > 1 ? (
        <div className="pager">
          <span>
            page {page} / {pages}
          </span>
          <span>
            <button className="btn ghost small" disabled={page === 1} onClick={() => setOffset(form.offset - 36)}>
              Prev
            </button>{" "}
            <button
              className="btn ghost small"
              disabled={page >= pages}
              onClick={() => setOffset(form.offset + 36)}
            >
              Next
            </button>
          </span>
        </div>
      ) : null}
    </>
  );
}

export function DatasetPage() {
  const { accession = "" } = useParams();
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const module = sp.get("module") || undefined;
  const [analyses, setAnalyses] = useState<Analysis[]>([]);
  const [meta, setMeta] = useState<Record<string, string | null>>({});
  const [aid, setAid] = useState<number | null>(null);
  const [table, setTable] = useState<{
    columns: string[];
    rows: Record<string, unknown>[];
    total: number;
    sort: string;
    dir: string;
  } | null>(null);
  const [plot, setPlot] = useState<{ type: string; points: Record<string, unknown>[]; n_sig?: number; n_all?: number } | null>(
    null
  );
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api
      .dataset(accession, module)
      .then((r) => {
        setMeta(r.meta);
        setAnalyses(r.analyses);
        setAid(r.analyses[0]?.analysis_id ?? null);
      })
      .catch((e) => setErr(e.message));
  }, [accession, module]);

  useEffect(() => {
    if (!aid) return;
    let cancel = false;
    api
      .table(aid, { limit: 100000, offset: 0, sort: "p_value", dir: "asc" })
      .then((r) => {
        if (!cancel) setTable({ columns: r.columns, rows: r.rows, total: r.total, sort: r.sort, dir: r.dir });
      })
      .catch((e) => {
        if (!cancel) setErr(e.message);
      });
    api
      .plot(aid)
      .then((r) => {
        if (!cancel) setPlot({ type: r.type, points: r.points, n_sig: r.n_sig, n_all: r.n_all });
      })
      .catch(() => {
        if (!cancel) setPlot(null);
      });
    return () => {
      cancel = true;
    };
  }, [aid]);

  const current = analyses.find((a) => a.analysis_id === aid);
  const sampleLine = [meta.species, meta.sample_type, meta.sample_detail].filter(Boolean).join(" · ");
  const note = (current?.note || meta.note || "").trim();
  const description = [meta.title, sampleLine, note].filter(Boolean).join(". ").replace(/\.\.+/g, ".");
  const headerFilter = new Set(["gene", "logFC", "p_value", "fdr", "slope_p", "slope_fdr"]);

  return (
    <>
      <button className="btn ghost small" onClick={() => nav("/browse")}>
        Back to browse
      </button>
      <h1 className="dataset-id">
        <a href={geoUrl(accession)} target="_blank" rel="noreferrer">
          {accession}
        </a>
      </h1>
      <p className="kicker">
        {current?.module_label || module || "Dataset"}
        <a className="geo-mark" href={geoUrl(accession)} target="_blank" rel="noreferrer">
          Open in GEO
        </a>
      </p>
      {description ? <p className="lede">{description}</p> : null}
      {DOWNLOADS_ENABLED ? (
        <div className="toolbar">
          <a className="btn small" href={api.datasetCsvUrl(accession, module)}>
            Download dataset
          </a>
        </div>
      ) : null}
      {err ? <p className="error">{err}</p> : null}

      <div className="contrast-list">
        {analyses.map((a) => (
          <button
            key={a.analysis_id}
            className={a.analysis_id === aid ? "chip on" : "chip"}
            onClick={() => setAid(a.analysis_id)}
          >
            {a.contrast || a.result_kind}
            {a.stratum ? ` · ${a.stratum}` : ""}
          </button>
        ))}
      </div>

      <div className="split dataset-view">
        <div className="dataset-table">
          {table ? (
            <DataTable
              rows={table.rows}
              columnTools
              pageSize={40}
              columns={table.columns.map((c) => ({
                key: c,
                label: c,
                numeric: ["logFC", "p_value", "fdr", "effect", "ci_low", "ci_high", "mean_slope", "slope_t", "slope_p", "slope_fdr", "mean_rho", "median_rho", "n_patients"].includes(c),
                gene: c === "gene",
                filter: headerFilter.has(c),
                compare: c === "logFC" ? (">" as const) : ("<" as const),
                placeholder: c === "gene" ? "Symbol" : c === "logFC" ? "0" : "0.05",
                render: ["p_value", "fdr", "slope_p", "slope_fdr"].includes(c)
                  ? (r) => fmtP(r[c])
                  : ["logFC", "effect", "ci_low", "ci_high", "mean_slope", "slope_t", "mean_rho", "median_rho"].includes(c)
                    ? (r) => fmtN(r[c])
                    : undefined,
              }))}
            />
          ) : (
            <div className="empty">Choose a contrast.</div>
          )}
        </div>
        <div className="dataset-plot">
          <div className="plot-box">
          {plot?.type === "volcano" ? (
            <VolcanoPlot points={plot.points} yKey={module === "Differential expression" ? "fdr" : "p_value"} />
          ) : null}
          {plot?.type === "forest" ? <ForestPlot points={plot.points} /> : null}
          {plot?.type === "slope" ? <VolcanoPlot points={plot.points} xKey="mean_slope" yKey="slope_fdr" /> : null}
          </div>
        </div>
      </div>
    </>
  );
}
