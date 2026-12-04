import { FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, fmtInt, fmtN, fmtP, MetaChoice, MetaFilterState, MetaGeneRow, MetaSelection } from "../api";
import NoteTip from "../components/NoteTip";
import { MetaLogFcForest } from "../components/Plots";

const ALL = "All";

const INITIAL: MetaSelection = {
  module: "Differential expression",
  treatment: "Clinical",
  contrast: "Sepsis vs control",
  species: ALL,
  sample: ALL,
  route: ALL,
  time_bin: ALL,
};

const LEVEL_LABEL: Record<string, string> = {
  early: "Early (≤6 h)",
  late: "Late (≥12 h)",
  intermediate: "Intermediate",
  "in vivo": "In vivo",
  "in vitro": "In vitro",
};

function choiceLabel(choice: MetaChoice) {
  return `${LEVEL_LABEL[choice.value] || choice.value} (${fmtInt(choice.n_datasets)})`;
}

function visibleChoices(level: string, choices: MetaChoice[]) {
  if (level === "treatment") {
    return choices.filter((choice) => choice.eligible || choice.value === "Fungal" || choice.n_datasets >= 2);
  }
  if (level === "contrast") {
    const eligible = choices.filter((choice) => choice.eligible);
    return eligible.length ? eligible : choices;
  }
  return choices;
}

export default function Meta() {
  const [selection, setSelection] = useState<MetaSelection>(INITIAL);
  const [filters, setFilters] = useState<MetaFilterState | null>(null);
  const [forest, setForest] = useState<{
    gene: string;
    points: Record<string, unknown>[];
    meta: MetaGeneRow | null;
    effectLabel: string;
    method: string;
    resolution: string;
  } | null>(null);
  const [loadingFilters, setLoadingFilters] = useState(true);
  const [loadingGene, setLoadingGene] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [geneErr, setGeneErr] = useState<string | null>(null);
  const [geneInput, setGeneInput] = useState("IL1B");
  const [ranOnce, setRanOnce] = useState(false);

  useEffect(() => {
    let cancel = false;
    setLoadingFilters(true);
    api
      .metaFilters(selection)
      .then((data) => {
        if (cancel) return;
        setFilters(data);
        setSelection((prev) => {
          const treatmentChoices = visibleChoices("treatment", data.choices.treatment || []);
          const contrastChoices = visibleChoices("contrast", data.choices.contrast || []);
          const next = { ...prev };
          let changed = false;
          if (!treatmentChoices.some((choice) => choice.value === prev.treatment)) {
            const bestTreatment = [...treatmentChoices].sort((a, b) => b.n_datasets - a.n_datasets)[0];
            next.treatment = bestTreatment?.value || "";
            next.contrast = "";
            changed = true;
          }
          if (next.treatment && !contrastChoices.some((choice) => choice.value === next.contrast)) {
            const best = [...contrastChoices].sort((a, b) => b.n_datasets - a.n_datasets)[0];
            if ((best?.value || "") !== next.contrast) {
              next.contrast = best?.value || "";
              changed = true;
            }
          }
          for (const key of ["species", "sample", "route", "time_bin"] as const) {
            if (prev[key] === ALL) continue;
            const options = data.choices[key] || [];
            if (!options.some((choice) => choice.value === prev[key])) {
              next[key] = ALL;
              changed = true;
            }
          }
          return changed ? next : prev;
        });
        setErr(null);
      })
      .catch((error: Error) => {
        if (!cancel) setErr(error.message);
      })
      .finally(() => {
        if (!cancel) setLoadingFilters(false);
      });
    return () => {
      cancel = true;
    };
  }, [selection]);

  function update(patch: Partial<MetaSelection>) {
    setSelection((prev) => {
      const next = { ...prev, ...patch };
      if (patch.module && patch.module !== prev.module) {
        next.treatment = "";
        next.contrast = "";
        next.species = ALL;
        next.sample = ALL;
        next.route = ALL;
        next.time_bin = ALL;
      } else if (patch.treatment && patch.treatment !== prev.treatment) {
        next.contrast = "";
        next.species = ALL;
        next.sample = ALL;
        next.route = ALL;
        next.time_bin = ALL;
      } else if (patch.contrast && patch.contrast !== prev.contrast) {
        next.species = ALL;
        next.sample = ALL;
        next.route = ALL;
        next.time_bin = ALL;
      } else if (patch.species && patch.species !== prev.species) {
        next.sample = ALL;
        next.route = ALL;
        next.time_bin = ALL;
      } else if (patch.sample && patch.sample !== prev.sample) {
        next.route = ALL;
        next.time_bin = ALL;
      }
      return next;
    });
    setForest(null);
    setGeneErr(null);
  }

  function loadGene(symbol: string) {
    const gene = symbol.trim().toUpperCase();
    if (!gene || !filters?.pool.eligible) return;
    setGeneInput(gene);
    setLoadingGene(true);
    setGeneErr(null);
    api
      .metaSelect(gene, selection)
      .then((result) => {
        setForest({
          gene: result.gene,
          points: result.points,
          meta: result.meta,
          effectLabel: result.effect_label || "logFC",
          method: result.method || "",
          resolution: result.resolution || "",
        });
        setRanOnce(true);
        if (!result.points.length) {
          setGeneErr("This gene has no study-level effects in the selected pool.");
        } else if (!result.meta) {
          setGeneErr("Fewer than 3 studies report this gene, so no pooled estimate was calculated.");
        }
      })
      .catch((error: Error) => setGeneErr(error.message))
      .finally(() => setLoadingGene(false));
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    loadGene(geneInput);
  }

  useEffect(() => {
    if (ranOnce || loadingFilters || !filters?.pool.eligible || !selection.contrast) return;
    loadGene(geneInput);
    // The first eligible selection loads the default gene once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filters, loadingFilters, ranOnce, selection.contrast]);

  const effectLabel = forest?.effectLabel || filters?.pool.effect_label || "logFC";
  const sides = selection.contrast.split(" vs ");
  const caseName = sides[0] || "the case group";
  const controlName = sides[1] || "the control group";
  const higher = forest?.meta
    ? forest.effectLabel === "slope"
      ? forest.meta.logFC > 0
        ? "increases over time"
        : "decreases over time"
      : forest.meta.logFC > 0
        ? `higher in ${caseName}`
        : `higher in ${controlName}`
    : null;
  const sig = Boolean(forest?.meta && forest.meta.fdr < 0.05);
  const routeChoices = filters?.choices.route || [];
  const timeChoices = filters?.choices.time_bin || [];
  const showRoute = routeChoices.length > 1;
  const showTime = timeChoices.length > 0;

  function selectBox(
    level: keyof MetaSelection,
    label: string,
    choices: MetaChoice[],
    includeAll: boolean,
  ) {
    const shown = visibleChoices(level, choices);
    return (
      <div className="field">
        <label>{label}</label>
        <select
          value={selection[level]}
          onChange={(event) => update({ [level]: event.target.value })}
        >
          {includeAll ? <option value={ALL}>All</option> : null}
          {!includeAll && !selection[level] ? <option value="">Select</option> : null}
          {shown.map((choice) => (
            <option key={choice.value} value={choice.value}>
              {choiceLabel(choice)}
            </option>
          ))}
        </select>
      </div>
    );
  }

  return (
    <>
      <div className="page-head">
        <div>
          <p className="kicker">Cross-dataset</p>
          <h1>Meta-analysis</h1>
        </div>
      </div>
      <p className="lede">
        Leave a level on All to pool every dataset under the levels above it. A pool needs at least 3
        datasets before it can run.
      </p>

      {err ? <p className="error">{err}</p> : null}

      <div className="panel meta-form">
        <div className="panel-b pad">
          <div className="meta-levels">
            {selectBox("module", "Analysis", filters?.choices.module || [], false)}
            {selectBox("treatment", "Treatment", filters?.choices.treatment || [], false)}
            {selectBox("contrast", "Contrast", filters?.choices.contrast || [], false)}
            {selectBox("species", "Species", filters?.choices.species || [], true)}
            {selectBox("sample", "Sample", filters?.choices.sample || [], true)}
            {showRoute ? selectBox("route", "Route", routeChoices, true) : null}
            {showTime ? selectBox("time_bin", "Time", timeChoices, true) : null}
            <form className="field meta-gene-field" onSubmit={onSubmit}>
              <label>Gene</label>
              <div className="meta-gene-search">
                <input
                  value={geneInput}
                  onChange={(event) => setGeneInput(event.target.value.toUpperCase())}
                  placeholder="IL1B"
                  spellCheck={false}
                  aria-label="Gene symbol"
                />
                <button className="btn" type="submit" disabled={loadingGene || !filters?.pool.eligible}>
                  Run meta-analysis
                </button>
              </div>
            </form>
          </div>
          <p className="muted meta-method">
            {loadingFilters
              ? "Updating filters…"
              : `${fmtInt(filters?.pool.n_datasets || 0)} datasets · ${
                  filters?.pool.eligible ? "ready" : "fewer than 3 datasets"
                }${forest?.method ? ` · ${forest.method}` : ""}`}
          </p>
        </div>
      </div>

      {loadingGene ? <p className="muted">Running meta-analysis…</p> : null}
      {forest?.resolution && !forest.meta ? <p className="muted">{forest.resolution}</p> : null}
      {geneErr && !forest?.meta ? <p className="error">{geneErr}</p> : null}

      {forest?.meta ? (
        <div className="panel meta-result">
          <div className="panel-b pad">
            <p className="meta-callout">
              <strong>{forest.gene}</strong> is <span className={forest.meta.logFC > 0 ? "up" : "down"}>{higher}</span>{" "}
              {sig ? "(significant)" : "(not significant)"}.
            </p>
            {forest.resolution ? <p className="muted">{forest.resolution}</p> : null}
            <div className="meta-stat-grid">
              <div>
                <p className="muted">Meta {effectLabel}</p>
                <p className={forest.meta.logFC > 0 ? "up" : "down"}>{fmtN(forest.meta.logFC)}</p>
              </div>
              <div>
                <p className="muted">95% CI</p>
                <p>
                  {fmtN(forest.meta.ci_low)} – {fmtN(forest.meta.ci_high)}
                </p>
              </div>
              <div>
                <p className="muted">P value</p>
                <p>{fmtP(forest.meta.p_value)}</p>
              </div>
              <div>
                <p className="muted">FDR</p>
                <p>{fmtP(forest.meta.fdr)}</p>
              </div>
              <div>
                <p className="muted">Studies</p>
                <p>{fmtInt(forest.points.length)}</p>
              </div>
              <div>
                <p className="muted">Heterogeneity I²</p>
                <p>{fmtN(forest.meta.I2, 1)}%</p>
              </div>
            </div>
            {geneErr ? <p className="error">{geneErr}</p> : null}
            <div className="plot-box meta-forest">
              <MetaLogFcForest points={forest.points} labelKey="dataset" maxRows={40} xLabel={effectLabel} />
            </div>
            <p className="muted">Studies sorted by {effectLabel}. Each line is one dataset.</p>

            <h4 style={{ margin: "1.2rem 0 0.4rem" }}>Included studies</h4>
            <div className="table-wrap">
              <table className="data">
                <thead>
                  <tr>
                    <th>Dataset</th>
                    <th>Contrast</th>
                    <th>{effectLabel}</th>
                    <th>95% CI</th>
                    <th>P</th>
                    <th>FDR</th>
                    <th>n case</th>
                    <th>n control</th>
                    <th>Note</th>
                  </tr>
                </thead>
                <tbody>
                  {forest.points.map((point, index) => {
                    const row = point as Record<string, string | number | null>;
                    return (
                      <tr key={`${row.dataset}-${index}`}>
                        <td className="mono">
                          <Link to={`/browse/${encodeURIComponent(String(row.dataset))}?module=${encodeURIComponent(selection.module)}`}>
                            {row.dataset}
                          </Link>
                        </td>
                        <td>{row.contrast}</td>
                        <td>{fmtN(row.logFC)}</td>
                        <td>
                          {fmtN(row.ci_low)} – {fmtN(row.ci_high)}
                        </td>
                        <td>{fmtP(row.p_value)}</td>
                        <td>{fmtP(row.fdr)}</td>
                        <td>{fmtInt(row.n_case)}</td>
                        <td>{fmtInt(row.n_control)}</td>
                        <td className="note">
                          <NoteTip text={String(row.note || "")} />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
