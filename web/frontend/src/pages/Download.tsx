import { useEffect, useMemo, useState } from "react";
import { Analysis, DOWNLOADS_ENABLED, api, fmtInt } from "../api";

export default function Download() {
  if (!DOWNLOADS_ENABLED) {
    return (
      <>
        <p className="kicker">Download</p>
        <h1>Download tables</h1>
        <p className="lede">Downloads are temporarily closed.</p>
      </>
    );
  }
  return <DownloadTables />;
}

function DownloadTables() {
  const [rows, setRows] = useState<Analysis[]>([]);
  const [q, setQ] = useState("");
  const [module, setModule] = useState("");
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api
      .manifest()
      .then((r) => setRows(r.rows))
      .catch((e) => setErr(e.message));
  }, []);

  const filtered = useMemo(() => {
    return rows.filter((r) => {
      if (module && r.module_label !== module) return false;
      if (!q) return true;
      const hay = `${r.accession} ${r.contrast} ${r.sample_type} ${r.sample_detail}`.toLowerCase();
      return hay.includes(q.toLowerCase());
    });
  }, [rows, q, module]);

  const modules = Array.from(new Set(rows.map((r) => r.module_label))).sort();

  return (
    <>
      <p className="kicker">Download</p>
      <h1>Download tables</h1>
      <p className="lede">
        Catalog metadata for every contrast, plus a CSV of the full gene table behind each analysis. The warehouse holds{" "}
        {fmtInt(rows.length)} downloadable analyses.
      </p>
      {err ? <p className="error">{err}</p> : null}
      <div className="toolbar">
        <div className="field">
          <label>Module</label>
          <select value={module} onChange={(e) => setModule(e.target.value)}>
            <option value="">All</option>
            {modules.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
        </div>
        <div className="field grow">
          <label>Filter</label>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="GSE or contrast" />
        </div>
        <a className="btn" href="/api/download/catalog.csv">
          Catalog CSV
        </a>
      </div>
      <div className="panel">
        <div className="panel-h">
          <h3>Per-analysis files</h3>
          <span>First 80 matches with direct links</span>
        </div>
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th>Dataset</th>
                <th>Module</th>
                <th>Contrast</th>
                <th>Kind</th>
                <th>File</th>
              </tr>
            </thead>
            <tbody>
              {filtered.slice(0, 80).map((r) => (
                <tr key={r.analysis_id}>
                  <td className="mono">{r.accession}</td>
                  <td>{r.module_label}</td>
                  <td>{r.contrast}</td>
                  <td>{r.result_kind}</td>
                  <td>
                    <a href={`/api/download/analysis/${r.analysis_id}.csv`}>Download</a>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
