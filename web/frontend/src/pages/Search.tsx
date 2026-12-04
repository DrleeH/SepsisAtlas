import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { DeRow, DOWNLOADS_ENABLED, SEARCH_MODULES, api, fmtN, fmtP, GeneSearch, GeneSummary } from "../api";
import GeneFinder from "./GeneFinder";
import DataTable from "../components/DataTable";
import GeneBar from "../components/GeneBar";
import NoteTip from "../components/NoteTip";
import PlotCarousel, { PlotSlide } from "../components/PlotCarousel";
import { AnatomogramFigure } from "../components/Anatomogram";
import { FdrVolcano, ForestPlot, GroupDumbbell, GroupDiverge, PairedRows, PerturbBars, PieChart, PrognosisForest, SampleTypeBar, StimulusDots, TimeTracks, VolcanoPlot } from "../components/Plots";

function modelLabel(value: unknown) {
  const text = String(value ?? "");
  return text === "Clinical sampling" ? "Clinical" : text;
}

function datasetLink(module: string) {
  return (row: Record<string, unknown>) => {
    const id = String(row.dataset || "");
    if (!id) return "—";
    return <Link to={`/browse/${encodeURIComponent(id)}?module=${encodeURIComponent(module)}`}>{id}</Link>;
  };
}

const MODULE_COPY: Record<string, { kicker: string; title: string; body: string; bullets: string[] }> = {
  "Differential expression": {
    kicker: "Single gene · General",
    title: "Differential expression",
    body: "Case–control limma across mapped sepsis datasets. Human and mouse results stay on separate rows.",
    bullets: [
      "FDR < 0.05 is significant. Positive logFC is higher in Case.",
      "A human symbol is matched to human contrasts, and a mouse symbol to mouse contrasts.",
      "Hover Note for the full Case / Control grouping, sample sizes, and source labels.",
    ],
  },
  "External stimulus": {
    kicker: "Single gene · Stimulus",
    title: "External stimulus",
    body: "LPS, infection, drugs, and other experimental stimuli. Each row is one stimulus contrast.",
    bullets: [
      "FDR < 0.05 is significant. Positive logFC is higher after the stimulus.",
      "Stimulus is the treatment or challenge. Sample class, sample, and cell type come from the clinical table.",
      "Human and mouse results stay on separate rows.",
    ],
  },
  "Genetic perturbation": {
    kicker: "Single gene · Perturbation",
    title: "Genetic perturbation",
    body: "Knockout, knockdown, overexpression, and genotype contrasts. Each row is one perturbation contrast.",
    bullets: [
      "FDR < 0.05 is significant. Positive logFC is higher in the perturbed group.",
      "Perturbation is the altered gene and the genetic method. Sample class, sample, and cell type come from the clinical table.",
      "Human and mouse results stay on separate rows.",
    ],
  },
  Prognosis: {
    kicker: "Single gene · Survival / outcome",
    title: "Prognosis",
    body: "Logistic odds ratios and Cox hazard ratios for death.",
    bullets: [
      "The forest plot shows models at P < 0.05 on a log scale. The line at 1 is no association. A circle is an odds ratio and a diamond is a hazard ratio.",
      "P < 0.05 marks a model. Effect > 1 means higher expression with higher odds or hazard of death.",
      "The table keeps every fitted model, including those that are not significant.",
    ],
  },
  "Time series": {
    kicker: "Single gene · Longitudinal",
    title: "Time series",
    body: "Linear time trends across longitudinal sepsis series.",
    bullets: [
      "Each line starts at logFC 0 and ends at the time-trend logFC. Dots mark the sampled times. Dataset IDs sit under the plot; choosing one filters the table.",
      "FDR < 0.05 marks a series. Positive logFC means expression increases with time.",
      "Time × group keeps the reference course flat and draws the other group’s extra change. Group difference places the two groups on a logFC scale.",
      "The tables keep every contrast, including those that are not significant.",
    ],
  },
};

function isSearchModule(v: string | null): v is (typeof SEARCH_MODULES)[number] {
  return !!v && (SEARCH_MODULES as readonly string[]).includes(v);
}

export function aliasLine(aliases?: Record<string, string>, gene?: string) {
  if (!aliases || !Object.keys(aliases).length) return gene || "";
  const human = aliases.Human;
  const mouse = aliases.Mouse;
  if (human && mouse && human !== mouse) return `${human} / ${mouse}`;
  return human || mouse || gene || "";
}

type DirCount = { up: Set<string>; down: Set<string>; any: Set<string> };

function blankDir(): DirCount {
  return { up: new Set(), down: new Set(), any: new Set() };
}

function addDataset(slot: DirCount, dataset: string, logFC: number | null, fdr: number | null) {
  if (!dataset) return;
  slot.any.add(dataset);
  if (fdr == null || fdr >= 0.05 || logFC == null) return;
  if (logFC > 0) slot.up.add(dataset);
  else if (logFC < 0) slot.down.add(dataset);
}

const BLOOD_NAME: Record<string, string> = {
  "whole blood": "Whole blood",
  "peripheral blood": "Whole blood",
  "whole-blood rna": "Whole blood",
  "whole-blood leukocytes (paxgene)": "Whole blood",
  plasma: "Plasma",
  serum: "Serum",
  exosomes: "Exosomes",
  pbmc: "PBMC",
};
const BLOOD_ORDER = ["Whole blood", "Plasma", "PBMC", "Serum", "Exosomes"];

function placeOf(row: DeRow): { band: "Blood" | "Tissue" | "Cell" | "Urine"; name: string } | null {
  const detail = (row.sample_detail || "").trim();
  const kind = row.sample_type || "";
  const key = detail.toLowerCase();
  if (key === "pbmc") return { band: "Blood", name: "PBMC" };
  if (kind === "Blood") return { band: "Blood", name: BLOOD_NAME[key] || detail || "Blood" };
  if (kind === "Urine" || key === "urine") return { band: "Urine", name: "Urine" };
  if (kind === "Tissue" && detail) return { band: "Tissue", name: detail };
  if (kind === "Cell" && detail) return { band: "Cell", name: detail };
  return null;
}

function deDatasetCharts(rows: DeRow[]) {
  const speciesSeen = new Set(rows.map((r) => r.species || "Unknown"));
  const species = ["Human", "Mouse"].filter((s) => speciesSeen.has(s));
  for (const s of [...speciesSeen].sort()) if (!species.includes(s)) species.push(s);

  const overallAcc = new Map<string, DirCount>();
  const placeAcc = new Map<string, DirCount>();
  const cellAcc = new Map<string, DirCount>();

  for (const r of rows) {
    const sp = r.species || "Unknown";
    const overall = overallAcc.get(sp) ?? blankDir();
    overallAcc.set(sp, overall);
    addDataset(overall, r.dataset, r.logFC, r.fdr);

    const place = placeOf(r);
    if (place) {
      const key = `${sp}\t${place.band}\t${place.name}`;
      const slot = placeAcc.get(key) ?? blankDir();
      placeAcc.set(key, slot);
      addDataset(slot, r.dataset, r.logFC, r.fdr);
    }

    const cellName = (r.cell_type || r.sample_detail || "").trim();
    if ((r.sample_type || "") === "Cell" && cellName) {
      const slot = cellAcc.get(cellName) ?? blankDir();
      cellAcc.set(cellName, slot);
      addDataset(slot, r.dataset, r.logFC, r.fdr);
    }
  }

  const sig = (sp: string, band: string, name: string) => {
    const slot = placeAcc.get(`${sp}\t${band}\t${name}`);
    return slot ? slot.up.size + slot.down.size : 0;
  };
  const namesIn = (band: string) => {
    const names = new Set<string>();
    for (const key of placeAcc.keys()) {
      const [sp, b, name] = key.split("\t");
      if (b === band && sig(sp, band, name) > 0) names.add(name);
    }
    return names;
  };
  const topBand = (band: string) => {
    const chosen = new Set<string>();
    for (const sp of species) {
      [...namesIn(band)]
        .map((name) => ({ name, n: sig(sp, band, name) }))
        .filter((item) => item.n > 0)
        .sort((a, b) => b.n - a.n || a.name.localeCompare(b.name))
        .slice(0, 4)
        .forEach((item) => chosen.add(item.name));
    }
    return [...chosen].sort((a, b) => {
      const na = species.reduce((sum, sp) => sum + sig(sp, band, a), 0);
      const nb = species.reduce((sum, sp) => sum + sig(sp, band, b), 0);
      return nb - na || a.localeCompare(b);
    });
  };
  const bloodNames = BLOOD_ORDER.filter((name) => species.some((sp) => sig(sp, "Blood", name) > 0));
  for (const name of namesIn("Blood")) if (!bloodNames.includes(name)) bloodNames.push(name);
  const placeNames = [
    ...bloodNames.map((name) => ({ band: "Blood", name })),
    ...topBand("Tissue").map((name) => ({ band: "Tissue", name })),
    ...topBand("Cell").map((name) => ({ band: "Cell", name })),
    ...(species.some((sp) => sig(sp, "Urine", "Urine") > 0) ? [{ band: "Urine", name: "Urine" }] : []),
  ];
  const places = placeNames.map(({ band, name }) => ({
    label: band === "Urine" ? "Urine" : `${band} · ${name}`,
    counts: Object.fromEntries(
      species.map((sp) => {
        const slot = placeAcc.get(`${sp}\t${band}\t${name}`) ?? blankDir();
        return [sp, { up: slot.up.size, down: slot.down.size }];
      }),
    ),
  }));
  const cellItems = [...cellAcc.entries()]
    .map(([label, slot]) => ({
      label,
      n_up: slot.up.size,
      n_down: slot.down.size,
      datasets: [...new Set([...slot.up, ...slot.down])].sort(),
    }))
    .filter((item) => item.n_up + item.n_down > 0)
    .sort((a, b) => b.n_up + b.n_down - (a.n_up + a.n_down) || a.label.localeCompare(b.label));
  const cells = cellItems.length ? [{ species: "", items: cellItems }] : [];
  const humanSamples = ["Whole blood", "PBMC"].map((label) => {
    const slot = placeAcc.get(`Human\tBlood\t${label}`) ?? blankDir();
    return {
      label,
      n_up: slot.up.size,
      n_down: slot.down.size,
      datasets: [...new Set([...slot.up, ...slot.down])].sort(),
    };
  });

  return {
    species,
    overall: species.map((sp) => {
      const slot = overallAcc.get(sp) ?? blankDir();
      const tissues = [...namesIn("Tissue")]
        .map((name) => {
          const place = placeAcc.get(`${sp}\tTissue\t${name}`) ?? blankDir();
          return { name, n_up: place.up.size, n_down: place.down.size };
        })
        .filter((item) => item.n_up + item.n_down > 0)
        .sort((a, b) => b.n_up + b.n_down - (a.n_up + a.n_down) || a.name.localeCompare(b.name));
      return { label: sp, n_up: slot.up.size, n_down: slot.down.size, tissues };
    }),
    places,
    cells,
    humanSamples,
  };
}

export default function Search() {
  const [sp] = useSearchParams();
  if (!isSearchModule(sp.get("module"))) return <GeneFinder />;
  return <SearchModule />;
}

function SearchModule() {
  const [sp, setSp] = useSearchParams();
  const gene = sp.get("gene") || "";
  const module = isSearchModule(sp.get("module")) ? sp.get("module")! : SEARCH_MODULES[0];
  const [data, setData] = useState<GeneSearch | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(Boolean(gene));
  const copy = MODULE_COPY[module];

  useEffect(() => {
    if (!gene) {
      setData(null);
      return;
    }
    setLoading(true);
    setErr(null);
    api
      .searchGene(gene, module)
      .then(setData)
      .catch((e) => setErr(e.message))
      .finally(() => setLoading(false));
  }, [gene, module]);

  const deCols = useMemo(
    () => [
      { key: "dataset", label: "Dataset ID", gene: true, render: datasetLink(module) },
      ...(module === "Differential expression" || module === "External stimulus" || module === "Genetic perturbation"
        ? [{ key: "species", label: "Species" }]
        : []),
      ...(module === "External stimulus"
        ? [{ key: "stimulus", label: "Stimulus", clip: true, exact: true }]
        : module === "Genetic perturbation"
          ? [{ key: "perturbation", label: "Perturbation", clip: true, exact: true }]
          : [
            { key: "case_group", label: "Case", clip: true },
            { key: "control_group", label: "Control", clip: true },
          ]),
      { key: "logFC", label: "logFC", numeric: true, compare: ">", placeholder: "0.5", render: (r: Record<string, unknown>) => fmtN(r.logFC) },
      { key: "p_value", label: "Pvalue", numeric: true, compare: "<", placeholder: "0.05", render: (r: Record<string, unknown>) => fmtP(r.p_value) },
      { key: "fdr", label: "FDR", numeric: true, compare: "<", placeholder: "0.05", render: (r: Record<string, unknown>) => fmtP(r.fdr) },
      ...(module === "Differential expression"
        ? [{
            key: "model",
            label: "Model",
            render: (r: Record<string, unknown>) => modelLabel(r.model) || "—",
            text: (r: Record<string, unknown>) => modelLabel(r.model),
          }]
        : module === "External stimulus" || module === "Genetic perturbation"
          ? [
              { key: "sample_type", label: "Sample class" },
              { key: "sample_detail", label: "Sample", clip: true },
              { key: "cell_type", label: "Cell type" },
            ]
          : [{ key: "sample_detail", label: "Sample type" }]),
      {
        key: "note",
        label: "Note",
        note: true,
        render: (r: Record<string, unknown>) => <NoteTip text={String(r.note || "")} />,
      },
    ],
    [module]
  );

  function run(nextGene: string, nextModule: string) {
    setSp({ gene: nextGene, module: nextModule });
  }

  const empty = !gene;
  const isStim = module === "External stimulus";
  const isPert = module === "Genetic perturbation";
  const isProg = module === "Prognosis";
  const isTS = module === "Time series";
  const none = data && (isTS ? data.n_de === 0 : data.n_de + data.n_or_hr + data.n_slope === 0);
  const factorColumn = isStim ? "stimulus" : isPert ? "perturbation" : isProg || isTS ? "dataset" : "";
  const stimKey = `${gene}-${module}`;
  const [stimFilter, setStimFilter] = useState<{ scope: string; value: string; seq: number } | null>(null);
  const [dePick, setDePick] = useState<{ source: "volcano" | "sample" | "cell"; label: string; ids: string[]; seq: number } | null>(null);
  const stimPreset =
    stimFilter && stimFilter.scope === stimKey && factorColumn
      ? { key: factorColumn, value: stimFilter.value, seq: stimFilter.seq }
      : null;
  function pickStimulus(name: string) {
    setStimFilter((prev) => ({
      scope: stimKey,
      value: prev?.scope === stimKey && prev.value === name ? "" : name,
      seq: (prev?.seq ?? 0) + 1,
    }));
  }
  function pickDataset(source: "volcano" | "sample" | "cell", label: string, ids: string[]) {
    if (!ids.length) return;
    setDePick((prev) => {
      const same = prev?.source === source && prev.label === label && prev.ids.length > 0;
      if (!same) {
        requestAnimationFrame(() => document.getElementById("de-table")?.scrollIntoView({ behavior: "smooth", block: "start" }));
      }
      return {
        source,
        label: same ? "" : label,
        ids: same ? [] : ids,
        seq: (prev?.seq ?? 0) + 1,
      };
    });
  }
  useEffect(() => {
    setDePick(null);
  }, [gene, module]);
  const dePreset = dePick
    ? {
        key: "dataset",
        value: dePick.ids.length === 1 ? dePick.ids[0] : "",
        seq: dePick.seq,
        anyOf: dePick.ids,
      }
    : null;
  const deCharts = useMemo(
    () => (module === "Differential expression" && data ? deDatasetCharts(data.de) : null),
    [data, module],
  );
  const s = data?.summary;
  const slopeSum = s?.slope;
  const top = s?.top;
  const names = data ? aliasLine(data.aliases, data.gene) : "";
  const hasResult = !!(data && (isTS ? data.n_de > 0 : data.n_de > 0 || data.n_or_hr > 0 || data.n_slope > 0));
  const orRows = useMemo(
    () =>
      (data?.or_hr || []).map((row) => ({
        ...row,
        model_key: `${row.dataset} ${row.result_kind}`,
      })),
    [data],
  );
  const tsTrends = useMemo(
    () => (data?.de || []).filter((row) => row.contrast === "TimeTrend"),
    [data],
  );
  const tsPairs = useMemo(
    () => (data?.de || []).filter((row) => row.contrast === "TimexGroup" || row.contrast === "GroupMain"),
    [data],
  );

  const slides = useMemo(() => {
    if (!data) return [] as PlotSlide[];
    const out: PlotSlide[] = [];
    if (isTS && slopeSum && data.n_slope > 0) {
      out.push({
        title: "Slope status",
        badge: "Pie",
        caption: `Slopes: ${slopeSum.pie.up} rising, ${slopeSum.pie.down} falling, ${slopeSum.pie.ns} not significant.`,
        node: <PieChart up={slopeSum.pie.up} down={slopeSum.pie.down} ns={slopeSum.pie.ns} />,
      });
    } else if (s) {
      out.push({
        title: "DE status",
        badge: "Pie",
        caption: `Contrasts: ${s.pie.up} up, ${s.pie.down} down, ${s.pie.ns} not significant (${
          module === "Differential expression" ? "FDR" : "P"
        } < 0.05).`,
        node: <PieChart up={s.pie.up} down={s.pie.down} ns={s.pie.ns} />,
      });
    }
    if (isProg && data.n_or_hr > 0) {
      out.push({
        title: "Forest — OR / HR",
        badge: "Prognosis",
        caption: "Module signature. Effect > 1 associates higher expression with Case. Red: P < 0.05.",
        node: <ForestPlot points={data.or_hr} labelKey="dataset" />,
      });
    }
    if (isTS && data.n_slope > 0) {
      out.push({
        title: "Slope volcano",
        badge: "Time series",
        caption: "Module signature. Positive mean slope rises with time within patients.",
        node: <VolcanoPlot points={data.slope} xKey="mean_slope" yKey="slope_fdr" />,
      });
    }
    if (data.n_de > 0 && !isProg) {
      out.push({
        title: isTS ? "Time-course volcano" : "Volcano",
        badge: "DE",
        caption: isTS
          ? "Time trend, time × group, and group-main limma contrasts. Dashed line: P = 0.05."
          : module === "Differential expression"
            ? "Each point is one contrast. Dashed line: FDR = 0.05. Positive logFC is higher in Case."
            : "Each point is one contrast. Dashed line: P = 0.05. Positive logFC is higher in Case.",
        node: (
          <VolcanoPlot points={data.de} yKey={module === "Differential expression" ? "fdr" : "p_value"} />
        ),
      });
    }
    if (s?.by_sample_type?.length) {
      out.push({
        title: "By sample type",
        badge: "Bar",
        caption: `Counts of significant up and down contrasts (${
          module === "Differential expression" ? "FDR" : "P"
        } < 0.05) within each sample type.`,
        node: (
          <SampleTypeBar
            rows={s.by_sample_type}
            caption={`Contrasts at ${module === "Differential expression" ? "FDR" : "P"} < 0.05 (red = up, blue = down, gray = NS)`}
          />
        ),
      });
    } else if (isTS && slopeSum?.by_sample_type?.length) {
      out.push({
        title: "By sample type",
        badge: "Bar",
        caption: "Significant slope counts by sample type.",
        node: <SampleTypeBar rows={slopeSum.by_sample_type} />,
      });
    }
    return out;
  }, [data, isProg, isTS, module, s, slopeSum]);

  return (
    <>
      <div className="page-head">
        <div>
          <p className="kicker">{copy?.kicker || "Gene search"}</p>
          <h1>{copy?.title || module}</h1>
        </div>
        {gene ? (
          <button type="button" className="btn ghost" onClick={() => setSp({ module })}>
            New search
          </button>
        ) : null}
      </div>
      <p className="lede">{copy?.body}</p>

      {empty ? (
        <div className="module-landing">
          <GeneBar gene={gene} module={module} onSearch={run} size="hero" />
          <ul className="module-bullets">
            {(copy?.bullets || []).map((b) => (
              <li key={b}>{b}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {gene && !loading && !hasResult ? <GeneBar gene={gene} module={module} onSearch={run} /> : null}

      {loading ? <p className="muted">Reading warehouse…</p> : null}
      {err ? <p className="error">{err}</p> : null}
      {none ? (
        <div className="empty">
          No rows for {data.gene_key} in {module}.
        </div>
      ) : null}

      {hasResult && isStim && data ? (
        <div className="de-layout">
          <div className="panel">
            <div className="panel-b pad">
              <div className="summary-text">
                {stimulusSummary(data, stimPreset?.value || "", pickStimulus)}
              </div>
            </div>
          </div>
          <div className="panel">
            <div className="plot-box stimulus-dots">
              <StimulusDots points={data.de} active={stimPreset?.value || ""} onPick={pickStimulus} />
            </div>
          </div>
        </div>
      ) : null}

      {hasResult && isPert && data ? (
        <div className="de-layout">
          <div className="panel">
            <div className="panel-b pad">
              <div className="summary-text">
                {stimulusSummary(data, stimPreset?.value || "", pickStimulus, "perturbation")}
              </div>
            </div>
          </div>
          <div className="panel">
            <div className="plot-box perturb-bars">
              <PerturbBars points={data.de} active={stimPreset?.value || ""} onPick={pickStimulus} />
            </div>
          </div>
        </div>
      ) : null}

      {hasResult && isTS && data ? (
        <div className="de-layout">
          <div className="panel">
            <div className="panel-b pad">
              <div className="summary-text">{timeSeriesSummary(data)}</div>
            </div>
          </div>
          <div className="panel">
            <div className="plot-box time-tracks">
              <TimeTracks points={tsTrends} active={stimPreset?.value || ""} onPick={pickStimulus} />
            </div>
          </div>
        </div>
      ) : null}

      {hasResult && isProg && data ? (
        <div className="de-layout">
          <div className="panel">
            <div className="panel-b pad">
              <div className="summary-text">
                {prognosisSummary(data)}
              </div>
            </div>
          </div>
          <div className="panel">
            <div className="plot-box prognosis-forest">
              <PrognosisForest points={orRows} active={stimPreset?.value || ""} onPick={pickStimulus} />
            </div>
          </div>
        </div>
      ) : null}

      {hasResult && module === "Differential expression" && s ? (
        <div className="de-layout">
          <div className="de-row r1">
            <div className="panel">
              <div className="panel-b pad">
                {data ? <p className="summary-text">{moduleBlurb(module, data, names, s, slopeSum, top)}</p> : null}
              </div>
            </div>
            <div className="panel volcano-card">
              <div className="plot-box volcano">
                <FdrVolcano
                  points={data?.de || []}
                  activeIds={dePick?.ids || []}
                  onPick={(dataset) => pickDataset("volcano", dataset, [dataset])}
                />
              </div>
            </div>
          </div>
          {module === "Differential expression" ? (
          <div className="de-row r2">
            <div className="de-stack">
              <div className="panel human-card">
                <div className="panel-h">
                  <h3>Human samples</h3>
                </div>
                <div className="plot-box">
                  <PairedRows
                    items={deCharts?.humanSamples || []}
                    labelWidth={168}
                    active={dePick?.source === "sample" ? dePick.label : ""}
                    onPick={(label) => {
                      const item = (deCharts?.humanSamples || []).find((row) => row.label === label);
                      if (item) pickDataset("sample", label, item.datasets);
                    }}
                  />
                </div>
              </div>
              <div className="panel cells-card">
                <div className="panel-h">
                  <h3>Cells</h3>
                </div>
                <div className="plot-box">
                  {deCharts?.cells.length ? (
                    <PairedRows
                      items={deCharts.cells[0].items}
                      labelWidth={168}
                      compact
                      legend={false}
                      active={dePick?.source === "cell" ? dePick.label : ""}
                      onPick={(label) => {
                        const item = deCharts.cells[0].items.find((row) => row.label === label);
                        if (item) pickDataset("cell", label, item.datasets);
                      }}
                    />
                  ) : (
                    <p className="muted">No cell sample is differential at FDR &lt; 0.05.</p>
                  )}
                </div>
              </div>
            </div>
            <div className="panel mouse-card">
              <div className="panel-h">
                <h3>Mouse</h3>
              </div>
              <div className="plot-box">
                {(deCharts?.overall || []).some((group) => group.label === "Mouse") ? (
                  <AnatomogramFigure
                    groups={(deCharts?.overall || []).filter((group) => group.label === "Mouse")}
                    caption="Filled organs differ at FDR < 0.05. Red = up, blue = down, purple = both. An outline alone means no differential expression."
                  />
                ) : (
                  <p className="muted">No mouse contrast for this gene.</p>
                )}
              </div>
            </div>
          </div>
          ) : null}
        </div>
      ) : null}

      {hasResult && module !== "Differential expression" && !isStim && !isPert && !isProg && !isTS ? (
        <div className="split summary-split">
          <div className="panel">
            <div className="panel-h">
              <h3>Gene query</h3>
              <button type="button" className="btn ghost small" onClick={() => setSp({ module })}>
                New search
              </button>
            </div>
            <div className="panel-b pad">
              <GeneBar gene={gene} module={module} onSearch={run} />
              {data && s ? <p className="summary-text">{moduleBlurb(module, data, names, s, slopeSum, top)}</p> : null}
            </div>
          </div>
          <PlotCarousel slides={slides} resetKey={`${gene}-${module}`} />
        </div>
      ) : null}

      {data && data.n_de > 0 && !isProg && !isTS ? (
        <div className="panel" id="de-table">
          <div className="panel-h">
            <h3>{isTS ? "Time-course differential expression" : isStim ? "External stimulus" : isPert ? "Genetic perturbation" : "Differential expression"}</h3>
            <div className="panel-h-side">
              <span>{data.n_de} contrasts</span>
              {DOWNLOADS_ENABLED ? (
                <a className="btn small" href={api.geneCsvUrl(gene, module)}>
                  Download
                </a>
              ) : null}
            </div>
          </div>
          <div className="panel-b">
            <DataTable
              key={`${gene}-${module}`}
              rows={data.de as unknown as Record<string, unknown>[]}
              columns={deCols}
              columnTools
              highlightSig={false}
              presetFilter={isStim || isPert ? stimPreset : module === "Differential expression" ? dePreset : null}
            />
          </div>
        </div>
      ) : null}

      {data && isProg && data.n_or_hr > 0 ? (
        <div className="panel">
          <div className="panel-h">
            <h3>Logistic OR / Cox HR</h3>
            <div className="panel-h-side">
              <span>{data.n_or_hr} models</span>
              {DOWNLOADS_ENABLED ? (
                <a className="btn small" href={api.geneCsvUrl(gene, module)}>
                  Download
                </a>
              ) : null}
            </div>
          </div>
          <div className="panel-b">
            <DataTable
              key={`${gene}-${module}-or`}
              rows={orRows as unknown as Record<string, unknown>[]}
              columnTools
              highlightSig={false}
              presetFilter={stimPreset}
              fit
              columns={[
                { key: "dataset", label: "Dataset ID", gene: true, exact: true, render: datasetLink(module) },
                { key: "sample_detail", label: "Sample" },
                { key: "effect", label: "OR/HR", numeric: true, compare: ">" as const, placeholder: "1", render: (r) => fmtN(r.effect) },
                { key: "ci_low", label: "CI low", numeric: true, compare: ">" as const, placeholder: "1", render: (r) => fmtN(r.ci_low) },
                { key: "ci_high", label: "CI high", numeric: true, compare: "<" as const, placeholder: "1", render: (r) => fmtN(r.ci_high) },
                { key: "p_value", label: "Pvalue", numeric: true, compare: "<" as const, placeholder: "0.05", render: (r) => fmtP(r.p_value) },
                { key: "fdr", label: "FDR", numeric: true, compare: "<" as const, placeholder: "0.05", render: (r) => fmtP(r.fdr) },
                { key: "note", label: "Note", note: true, render: (r) => <NoteTip text={String(r.note || "")} /> },
              ]}
            />
          </div>
        </div>
      ) : null}

      {data && isTS && tsTrends.length > 0 ? (
        <div className="panel">
          <div className="panel-h">
            <h3>Time trend</h3>
            <div className="panel-h-side">
              <span>{tsTrends.length} series</span>
              {DOWNLOADS_ENABLED ? (
                <a className="btn small" href={api.geneCsvUrl(gene, module)}>
                  Download
                </a>
              ) : null}
            </div>
          </div>
          <div className="panel-b">
            <DataTable
              key={`${gene}-${module}-ts`}
              rows={tsTrends as unknown as Record<string, unknown>[]}
              columnTools
              highlightSig={false}
              presetFilter={stimPreset}
              fit
              columns={[
                { key: "dataset", label: "Dataset ID", gene: true, exact: true, render: datasetLink(module) },
                { key: "species", label: "Species" },
                { key: "sample_detail", label: "Sample" },
                { key: "series", label: "Series" },
                { key: "logFC", label: "logFC", numeric: true, compare: ">" as const, placeholder: "0", render: (r) => fmtN(r.logFC) },
                { key: "p_value", label: "Pvalue", numeric: true, compare: "<" as const, placeholder: "0.05", render: (r) => fmtP(r.p_value) },
                { key: "fdr", label: "FDR", numeric: true, compare: "<" as const, placeholder: "0.05", render: (r) => fmtP(r.fdr) },
                { key: "note", label: "Note", note: true, render: (r) => <NoteTip text={String(r.note || "")} /> },
              ]}
            />
          </div>
        </div>
      ) : null}

      {data && isTS && tsPairs.length > 0 ? (
        <div className="de-row r2 ts-pair-row">
          <div className="panel">
            <div className="plot-box group-diverge">
              <GroupDiverge points={tsPairs} active={stimPreset?.value || ""} onPick={pickStimulus} />
            </div>
          </div>
          <div className="panel">
            <div className="plot-box group-dumbbell">
              <GroupDumbbell points={tsPairs} active={stimPreset?.value || ""} onPick={pickStimulus} />
            </div>
          </div>
        </div>
      ) : null}

      {data && isTS && tsPairs.length > 0 ? (
        <div className="panel">
          <div className="panel-h">
            <h3>Two-group time series</h3>
            <div className="panel-h-side">
              <span>{tsPairs.length} contrasts</span>
              {DOWNLOADS_ENABLED && tsTrends.length === 0 ? (
                <a className="btn small" href={api.geneCsvUrl(gene, module)}>
                  Download
                </a>
              ) : null}
            </div>
          </div>
          <div className="panel-b">
            <DataTable
              key={`${gene}-${module}-pair`}
              rows={tsPairs as unknown as Record<string, unknown>[]}
              columnTools
              highlightSig={false}
              presetFilter={stimPreset}
              fit
              columns={[
                { key: "dataset", label: "Dataset ID", gene: true, exact: true, render: datasetLink(module) },
                { key: "species", label: "Species" },
                { key: "sample_detail", label: "Sample" },
                { key: "comparison", label: "Comparison" },
                { key: "effect_kind", label: "Effect" },
                { key: "logFC", label: "logFC", numeric: true, compare: ">" as const, placeholder: "0", render: (r) => fmtN(r.logFC) },
                { key: "p_value", label: "Pvalue", numeric: true, compare: "<" as const, placeholder: "0.05", render: (r) => fmtP(r.p_value) },
                { key: "fdr", label: "FDR", numeric: true, compare: "<" as const, placeholder: "0.05", render: (r) => fmtP(r.fdr) },
                { key: "note", label: "Note", note: true, render: (r) => <NoteTip text={String(r.note || "")} /> },
              ]}
            />
          </div>
        </div>
      ) : null}

      {data && data.n_slope > 0 && !isTS ? (
        <div className="panel">
          <div className="panel-h">
            <h3>Patient slope</h3>
            <span>{data.n_slope} rows</span>
          </div>
          {DOWNLOADS_ENABLED ? (
            <div className="panel-b pad-sm">
              <a className="btn small" href={api.geneCsvUrl(gene, module)}>
                Download
              </a>
            </div>
          ) : null}
          <div className="panel-b">
            <DataTable
              rows={data.slope as unknown as Record<string, unknown>[]}
              columns={[
                { key: "dataset", label: "Dataset ID", gene: true, render: datasetLink(module) },
                { key: "stratum", label: "Stratum" },
                { key: "sample_detail", label: "Sample type" },
                { key: "mean_slope", label: "Mean slope", numeric: true, render: (r) => fmtN(r.mean_slope, 4) },
                { key: "n_patients", label: "N", numeric: true },
                { key: "slope_p", label: "Pvalue", numeric: true, render: (r) => fmtP(r.slope_p) },
                { key: "slope_fdr", label: "FDR", numeric: true, render: (r) => fmtP(r.slope_fdr) },
                {
                  key: "note",
                  label: "Note",
                  note: true,
                  render: (r) => <NoteTip text={String(r.note || "")} />,
                },
              ]}
            />
          </div>
        </div>
      ) : null}
    </>
  );
}

function speciesPhrase(species: Set<string>) {
  const names = [...species]
    .map((name) => (name === "Human" ? "human" : name === "Mouse" ? "mouse" : name.toLowerCase()))
    .sort();
  return names.join(" and ");
}

function StimulusFacts({
  items,
  active,
  onPick,
}: {
  items: { name: string; n: number; contrasts: number; species: string }[];
  active: string;
  onPick: (name: string) => void;
}) {
  return items.map((item, i) => (
    <span key={item.name}>
      {i ? "; " : null}
      <button
        type="button"
        className={`stim-link${active === item.name ? " on" : ""}`}
        onClick={() => onPick(item.name)}
      >
        {item.name}
      </button>
      {` (${item.n} dataset${item.n === 1 ? "" : "s"}${
        item.contrasts > item.n ? `, ${item.contrasts} contrasts` : ""
      }${item.species ? `, ${item.species}` : ""})`}
    </span>
  ));
}

function seriesContext(row: { note?: string; time_points?: string | null }) {
  const note = row.note || "";
  const time = note.match(/with time points at (.+)\.$/)?.[1] || row.time_points || "";
  const model = note.match(/^(.+?), \d+ samples from \d+ individuals/)?.[1] || "";
  return { time, model };
}

function changePhrase(row: { contrast: string; logFC: number | null }) {
  const up = (row.logFC ?? 0) > 0;
  if (row.contrast === "GroupMain") return up ? "a higher level" : "a lower level";
  if (row.contrast === "TimexGroup") return up ? "a steeper rise" : "a steeper fall";
  return up ? "a rise" : "a fall";
}

function timeSeriesSummary(data: GeneSearch) {
  const trends = data.de.filter((row) => row.contrast === "TimeTrend" && row.logFC != null && row.fdr != null);
  const pairs = data.de.filter((row) => row.contrast === "TimexGroup" || row.contrast === "GroupMain");
  const sigTrend = trends.filter((row) => (row.fdr ?? 1) < 0.05 && row.logFC !== 0);
  const sigPair = pairs.filter((row) => row.fdr != null && row.fdr < 0.05 && row.logFC != null && row.logFC !== 0);
  const keyOf = (row: { dataset: string; series?: string | null }) => `${row.dataset} ${row.series || ""}`;
  const higher = new Set(sigTrend.filter((row) => (row.logFC ?? 0) > 0).map(keyOf));
  const lower = new Set(sigTrend.filter((row) => (row.logFC ?? 0) < 0).map(keyOf));
  const nKind = (kind: string) => new Set(sigPair.filter((row) => row.contrast === kind).map((row) => `${row.dataset} ${row.comparison || ""}`)).size;
  const course = nKind("TimexGroup");
  const group = nKind("GroupMain");
  const largest = [...sigTrend, ...sigPair].sort((a, b) => Math.abs(b.logFC ?? 0) - Math.abs(a.logFC ?? 0))[0];
  if (!trends.length && !pairs.length) {
    return (
      <>
        <strong>{data.gene}</strong> has no time series result.
      </>
    );
  }
  const ctx = largest ? seriesContext(largest) : null;
  return (
    <>
      <strong>{data.gene}</strong>
      {trends.length ? (
        higher.size || lower.size ? (
          <> rises over time in {higher.size} series and falls over time in {lower.size} series</>
        ) : (
          <> does not change over time</>
        )
      ) : null}
      {pairs.length ? (
        <>
          {trends.length ? ", and has" : " has"} a different time course between groups in {course} comparison{course === 1 ? "" : "s"} and an overall group difference in {group} comparison{group === 1 ? "" : "s"}
        </>
      ) : null}
      {" "}at FDR &lt; 0.05.
      {largest && ctx ? (
        <>
          {" "}The largest change is {changePhrase(largest)}
          {ctx.time ? <> across {ctx.time}</> : null}
          {ctx.model ? <> under {ctx.model}</> : null}
          {largest.comparison ? <> ({largest.comparison})</> : null}.
        </>
      ) : null}
    </>
  );
}

function prognosisSummary(data: GeneSearch) {
  const models = data.or_hr.filter((row) => row.effect != null && row.effect > 0);
  const sig = models.filter((row) => row.p_value != null && row.p_value < 0.05 && row.effect !== 1);
  const higher = new Set(sig.filter((row) => (row.effect ?? 0) > 1).map((row) => row.dataset));
  const lower = new Set(sig.filter((row) => (row.effect ?? 0) < 1).map((row) => row.dataset));
  const count = (n: number) => `${n} dataset${n === 1 ? "" : "s"}`;
  if (!models.length) {
    return (
      <>
        <strong>{data.gene}</strong> has no odds ratio or hazard ratio.
      </>
    );
  }
  return (
    <>
      <strong>{data.gene}</strong> has higher risk in {count(higher.size)} and lower risk in {count(lower.size)} at P &lt; 0.05.
    </>
  );
}

function stimulusSummary(
  data: GeneSearch,
  active: string,
  onPick: (name: string) => void,
  field: "stimulus" | "perturbation" = "stimulus",
) {
  const one = field === "stimulus" ? "stimulus" : "perturbation";
  const many = field === "stimulus" ? "stimuli" : "perturbations";
  const acc = new Map<string, {
    up: Set<string>;
    down: Set<string>;
    upN: number;
    downN: number;
    upSpecies: Set<string>;
    downSpecies: Set<string>;
  }>();
  for (const row of data.de) {
    const name = String(row[field] || "");
    if (row.fdr == null || row.fdr >= 0.05 || !name) continue;
    const slot = acc.get(name) ?? {
      up: new Set(), down: new Set(), upN: 0, downN: 0, upSpecies: new Set(), downSpecies: new Set(),
    };
    acc.set(name, slot);
    if ((row.logFC ?? 0) > 0) {
      slot.up.add(row.dataset);
      slot.upN += 1;
      if (row.species) slot.upSpecies.add(row.species);
    } else if ((row.logFC ?? 0) < 0) {
      slot.down.add(row.dataset);
      slot.downN += 1;
      if (row.species) slot.downSpecies.add(row.species);
    }
  }
  const rank = (a: { n: number; contrasts: number; name: string }, b: { n: number; contrasts: number; name: string }) =>
    b.contrasts - a.contrasts || b.n - a.n || a.name.localeCompare(b.name);
  const higher = [...acc.entries()]
    .filter(([, slot]) => slot.up.size > 0)
    .map(([name, slot]) => ({ name, n: slot.up.size, contrasts: slot.upN, species: speciesPhrase(slot.upSpecies) }))
    .sort(rank);
  const lower = [...acc.entries()]
    .filter(([, slot]) => slot.down.size > 0)
    .map(([name, slot]) => ({ name, n: slot.down.size, contrasts: slot.downN, species: speciesPhrase(slot.downSpecies) }))
    .sort(rank);
  if (!higher.length && !lower.length) {
    return (
      <>
        <strong>{data.gene}</strong> does not change under the tested {many} at FDR &lt; 0.05.
      </>
    );
  }
  return (
    <>
      <strong>{data.gene}</strong> changes under <strong>{acc.size}</strong> {acc.size === 1 ? one : many} at FDR &lt; 0.05.
      {higher.length ? (
        <>
          {" "}
          Higher expression: <StimulusFacts items={higher} active={active} onPick={onPick} />.
        </>
      ) : null}
      {lower.length ? (
        <>
          {" "}
          Lower expression: <StimulusFacts items={lower} active={active} onPick={onPick} />.
        </>
      ) : null}
    </>
  );
}

export function moduleBlurb(
  module: string,
  data: GeneSearch,
  names: string,
  s: NonNullable<GeneSearch["summary"]>,
  slopeSum: GeneSearch["summary"]["slope"],
  top: GeneSearch["summary"]["top"]
) {
  const who = names || data.gene;
  if (module === "Time series") {
    const st = slopeSum?.top;
    return (
      <>
        <strong>{who || data.gene}</strong> has time-course limma in <strong>{s.n_datasets}</strong> datasets
        {data.n_slope > 0 ? (
          <>
            {" "}
            and per-patient slopes in <strong>{slopeSum?.n_datasets ?? 0}</strong> datasets (
            {slopeSum?.n_up ?? 0} rising, {slopeSum?.n_down ?? 0} falling at FDR &lt; 0.05)
          </>
        ) : null}
        .{" "}
        {st ? (
          <>
            The steepest |slope| is in <strong>{st.dataset}</strong>
            {st.stratum ? ` · ${st.stratum}` : ""}
            {st.sample_detail ? `, ${st.sample_detail}` : ""}, mean slope = {fmtN(st.mean_slope, 4)}
            {st.slope_fdr != null ? `, FDR = ${fmtP(st.slope_fdr)}` : ""}.
          </>
        ) : top ? (
          <>
            The largest |logFC| is in <strong>{top.dataset}</strong>, logFC = {fmtN(top.logFC)}.
          </>
        ) : null}
      </>
    );
  }
  if (module === "Prognosis") {
    return (
      <>
        <strong>{who || data.gene}</strong> has {data.n_or_hr} logistic OR / Cox HR models for death.
      </>
    );
  }
  if (module === "Differential expression") {
    const places = s.sig_places || [];
    const countLabel = (n: number) => `${n} dataset${n === 1 ? "" : "s"}`;
    const named = (items: { sample_detail: string; n_datasets: number }[]) =>
      items.map((p) => `${p.sample_detail} (${countLabel(p.n_datasets)})`).join(" and ");
    const tissueItems = places.filter((p) => p.sample_type === "Tissue").slice(0, 2);
    const cellItems = places
      .filter((p) => p.sample_type === "Cell" && p.sample_detail.toLowerCase() !== "pbmc")
      .slice(0, 2);
    const bloodItems = ["Whole blood", "PBMC"]
      .map((name) => places.find((p) => p.sample_detail.toLowerCase() === name.toLowerCase()))
      .filter((p): p is NonNullable<typeof p> => Boolean(p));
    const largest = s.largest_abs;
    const smallest = s.smallest_abs;
    const sameExtreme =
      largest &&
      smallest &&
      largest.dataset === smallest.dataset &&
      largest.logFC === smallest.logFC &&
      largest.case_group === smallest.case_group &&
      largest.sample_detail === smallest.sample_detail;
    const groupBit = (hit: NonNullable<GeneSummary["top"]>) =>
      hit.case_group || hit.control_group
        ? ` (${hit.case_group || "Case"} vs ${hit.control_group || "Control"})`
        : "";
    const extreme = (label: string, hit: NonNullable<GeneSummary["top"]>) => (
      <>
        {" "}
        The {label} |logFC| at FDR &lt; 0.05 is in <strong>{hit.dataset}</strong>
        {hit.species ? ` (${hit.species})` : ""}
        {groupBit(hit)}
        {hit.sample_detail ? `, ${hit.sample_detail}` : ""}, logFC = {fmtN(hit.logFC)}
        {hit.fdr != null ? `, FDR = ${fmtP(hit.fdr)}` : ""}.
      </>
    );
    return (
      <>
        <strong>{data.gene}</strong> is up-regulated in <strong>{s.n_up_datasets}</strong> datasets and down-regulated
        in <strong>{s.n_down_datasets}</strong> datasets at FDR &lt; 0.05 ({s.n_de_datasets} of {s.n_datasets}{" "}
        datasets).
        {tissueItems.length ? (
          <>
            {" "}
            The {tissueItems.length === 1 ? "tissue" : "two tissues"} with the most datasets showing differential
            expression {tissueItems.length === 1 ? "is" : "are"} {named(tissueItems)}.
          </>
        ) : null}
        {cellItems.length ? (
          <>
            {" "}
            The {cellItems.length === 1 ? "cell type" : "two cell types"} with the most datasets showing differential
            expression {cellItems.length === 1 ? "is" : "are"} {named(cellItems)}.
          </>
        ) : null}
        {bloodItems.length ? (
          <>
            {" "}
            In blood, differential expression is present in {named(bloodItems)}.
          </>
        ) : null}
        {sameExtreme && largest ? (
          <>
            {" "}
            The only FDR &lt; 0.05 contrast is in <strong>{largest.dataset}</strong>
            {largest.species ? ` (${largest.species})` : ""}
            {groupBit(largest)}
            {largest.sample_detail ? `, ${largest.sample_detail}` : ""}, logFC = {fmtN(largest.logFC)}
            {largest.fdr != null ? `, FDR = ${fmtP(largest.fdr)}` : ""}.
          </>
        ) : (
          <>
            {largest ? extreme("largest", largest) : null}
            {smallest ? extreme("smallest", smallest) : null}
          </>
        )}
      </>
    );
  }
  const flavor =
    module === "External stimulus"
      ? "under external stimuli"
      : module === "Genetic perturbation"
        ? "under genetic perturbation"
        : "in case–control contrasts";
  return (
    <>
      <strong>{who || data.gene}</strong> is differentially expressed {flavor} (P &lt; 0.05) in{" "}
      <strong>{s.n_de_datasets}</strong> of <strong>{s.n_datasets}</strong> datasets ({s.n_contrasts} contrasts). It is
      up-regulated in <strong>{s.n_up_datasets}</strong> datasets and down-regulated in{" "}
      <strong>{s.n_down_datasets}</strong> datasets.
      {top ? (
        <>
          {" "}
          The largest |logFC| is in <strong>{top.dataset}</strong>
          {top.case_group || top.control_group
            ? ` (${top.case_group || "Case"} vs ${top.control_group || "Control"})`
            : ""}
          {top.sample_detail ? `, ${top.sample_detail}` : ""}
          {", "}
          logFC = {fmtN(top.logFC)}
          {top.p_value != null ? `, P = ${fmtP(top.p_value)}` : top.fdr != null ? `, FDR = ${fmtP(top.fdr)}` : ""}.
        </>
      ) : null}
    </>
  );
}
