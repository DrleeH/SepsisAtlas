export const MODULES = [
  "Differential expression",
  "External stimulus",
  "Genetic perturbation",
  "Prognosis",
  "Time series",
] as const;

export const SEARCH_MODULES = [
  "Differential expression",
  "External stimulus",
  "Genetic perturbation",
  "Prognosis",
  "Time series",
] as const;

export type ModuleName = (typeof MODULES)[number];

export const FINDER_MODULES = ["All modules", ...SEARCH_MODULES, "Literature evidence"] as const;

export const DOWNLOADS_ENABLED = false;

export type OverviewHit = {
  gene: string;
  gene_key: string;
  human_gene: string | null;
  mouse_gene: string | null;
  former_names: string[];
  papers: number;
  differential_expression: number;
  external_stimulus: number;
  genetic_perturbation: number;
  prognosis: number;
  time_series: number;
};

export type OverviewSearch = {
  q: string;
  gene_key: string;
  match: "exact" | "alias" | "prefix" | "none";
  genes: OverviewHit[];
};

export type GenePage = {
  gene: string;
  gene_key: string;
  aliases?: Record<string, string>;
  literature: {
    summary?: string;
    nodes: { id: string; label: string; query?: boolean; n?: number }[];
    edges: {
      source: string;
      source_key: string;
      target: string;
      target_key: string;
      relation: string;
      n: number;
      confidence: number;
    }[];
    drug_nodes?: { id: string; label: string; query?: boolean; n?: number }[];
    drug_edges?: {
      source: string;
      source_key: string;
      target: string;
      target_key: string;
      relation: string;
      n: number;
      confidence: number;
    }[];
  };
  differential: { summary: GeneSummary; points: Record<string, unknown>[] };
  stimulus: { points: Record<string, unknown>[] };
  perturbation: { points: Record<string, unknown>[] };
  prognosis: { points: Record<string, unknown>[] };
  time_series: { points: Record<string, unknown>[] };
};

export type AskAnswer = {
  gene: string;
  gene_key: string;
  focus?: "gene" | "dataset" | "catalog" | "query" | "literature";
  question: string;
  answer: string;
  datasets: string[];
  sql?: string;
  model: string;
  cached: boolean;
  also_mentioned: string[];
};

async function get<T>(path: string): Promise<T> {
  const res = await fetch(path);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = j.detail || detail;
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = j.detail || detail;
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export type Stats = {
  n_analyses: number;
  n_datasets: number;
  n_de_rows: number;
  n_or_hr_rows: number;
  n_slope_rows: number;
  n_human_datasets: number;
  n_mouse_datasets: number;
  n_samples?: number;
  n_tm_edges?: number;
  n_tm_texts?: number;
  n_tm_genes?: number;
  description: string;
  module_names: string[];
  modules: { module: string; result_kind: string; n_analyses: number; n_datasets: number }[];
  species: { species: string; n_datasets: number }[];
  sample_types: { sample_type: string; n_datasets: number }[];
};

export type Filters = {
  modules: string[];
  search_modules?: string[];
  species: string[];
  sample_type: string[];
  sample_detail: string[];
};

export type GeneSummary = {
  n_contrasts: number;
  n_datasets: number;
  n_de_datasets: number;
  n_up_datasets: number;
  n_down_datasets: number;
  n_up_contrasts: number;
  n_down_contrasts: number;
  n_ns_contrasts: number;
  top: {
    dataset: string;
    case_group: string | null;
    control_group: string | null;
    stimulus?: string | null;
    sample_detail: string | null;
    sample_type: string | null;
    species?: string | null;
    logFC: number | null;
    fdr: number | null;
    p_value: number | null;
  } | null;
  largest_abs?: GeneSummary["top"];
  smallest_abs?: GeneSummary["top"];
  sig_places?: {
    sample_type: string;
    sample_detail: string;
    n_datasets: number;
    n_up: number;
    n_down: number;
  }[];
  by_sample_type: { sample_type: string; n_up: number; n_down: number; n_ns: number }[];
  by_model?: { sample_type: string; n_up: number; n_down: number; n_ns: number }[];
  pie: { up: number; down: number; ns: number };
  slope?: {
    n_rows: number;
    n_datasets: number;
    n_up: number;
    n_down: number;
    n_ns: number;
    top: {
      dataset: string;
      stratum: string | null;
      sample_detail: string | null;
      sample_type: string | null;
      mean_slope: number | null;
      slope_fdr: number | null;
    } | null;
    by_sample_type: { sample_type: string; n_up: number; n_down: number; n_ns: number }[];
    pie: { up: number; down: number; ns: number };
  };
};

export type DeRow = {
  module: string;
  dataset: string;
  contrast: string;
  stratum: string | null;
  species: string;
  sample_type: string;
  sample_detail: string;
  cell_type?: string;
  stimulus?: string | null;
  perturbation?: string | null;
  series?: string | null;
  time_points?: string | null;
  time_values?: string | null;
  comparison?: string | null;
  effect_kind?: string | null;
  case_group: string | null;
  control_group: string | null;
  model?: string | null;
  n_case: number | null;
  n_control: number | null;
  gene: string;
  logFC: number | null;
  p_value: number | null;
  fdr: number | null;
  analysis_id: number;
  note?: string;
};

export type OrRow = {
  module: string;
  dataset: string;
  contrast: string;
  species: string;
  sample_type: string;
  sample_detail: string;
  case_group: string | null;
  control_group: string | null;
  gene: string;
  effect: number | null;
  ci_low: number | null;
  ci_high: number | null;
  p_value: number | null;
  fdr: number | null;
  status: string | null;
  analysis_id: number;
  result_kind: string;
  note?: string;
};

export type SlopeRow = {
  dataset: string;
  stratum: string | null;
  species: string;
  sample_type: string;
  sample_detail: string;
  gene: string;
  mean_slope: number | null;
  n_patients: number | null;
  slope_t: number | null;
  slope_p: number | null;
  slope_fdr: number | null;
  mean_rho: number | null;
  median_rho: number | null;
  analysis_id: number;
  note?: string;
};

export type GeneSearch = {
  gene: string;
  gene_key: string;
  aliases?: Record<string, string>;
  module: string;
  de: DeRow[];
  or_hr: OrRow[];
  slope: SlopeRow[];
  n_de: number;
  n_or_hr: number;
  n_slope: number;
  summary: GeneSummary;
};

export type BrowseItem = {
  dataset: string;
  module: string;
  species: string;
  sample_type: string;
  sample_detail: string;
  case_group: string | null;
  control_group: string | null;
  n_analyses: number;
  n_limma: number;
  n_or_hr: number;
  n_slope: number;
  title: string | null;
};

export type Analysis = {
  analysis_id: number;
  result_kind: string;
  module: string;
  module_label: string;
  accession: string;
  contrast: string;
  stratum: string | null;
  species: string;
  sample_type: string;
  sample_detail: string;
  case_group: string | null;
  control_group: string | null;
  n_case: number | null;
  n_control: number | null;
  model?: string | null;
  note?: string | null;
};

export const api = {
  stats: () => get<Stats>("/api/stats"),
  filters: (p: Record<string, string | undefined> = {}) => {
    const q = new URLSearchParams();
    Object.entries(p).forEach(([k, v]) => {
      if (v) q.set(k, v);
    });
    const s = q.toString();
    return get<Filters>(`/api/filters${s ? `?${s}` : ""}`);
  },
  searchGene: (gene: string, module: string) =>
    get<GeneSearch>(`/api/search/gene?gene=${encodeURIComponent(gene)}&module=${encodeURIComponent(module)}`),
  searchOverview: (q: string) => get<OverviewSearch>(`/api/search/overview?q=${encodeURIComponent(q)}`),
  genePage: (gene: string) => get<GenePage>(`/api/gene/page?gene=${encodeURIComponent(gene)}`),
  ask: (
    question: string,
    gene?: string,
    history: {
      question: string;
      answer: string;
      sql?: string;
      focus?: string;
      gene?: string;
      datasets?: string[];
    }[] = [],
  ) => post<AskAnswer>("/api/ask", { question, gene: gene || "", history }),
  geneCsvUrl: (gene: string, module: string) =>
    `/api/search/gene.csv?gene=${encodeURIComponent(gene)}&module=${encodeURIComponent(module)}`,
  datasetCsvUrl: (accession: string, module?: string) =>
    `/api/download/dataset/${encodeURIComponent(accession)}.csv${
      module ? `?module=${encodeURIComponent(module)}` : ""
    }`,
  browse: (p: Record<string, string | number | undefined>) => {
    const q = new URLSearchParams();
    Object.entries(p).forEach(([k, v]) => {
      if (v !== undefined && v !== "") q.set(k, String(v));
    });
    return get<{ total: number; items: BrowseItem[]; limit: number; offset: number }>(`/api/browse?${q}`);
  },
  dataset: (accession: string, module?: string) =>
    get<{ meta: Record<string, string | null>; analyses: Analysis[] }>(
      `/api/dataset/${encodeURIComponent(accession)}${module ? `?module=${encodeURIComponent(module)}` : ""}`
    ),
  table: (aid: number, p: Record<string, string | number | undefined>) => {
    const q = new URLSearchParams();
    Object.entries(p).forEach(([k, v]) => {
      if (v !== undefined && v !== "") q.set(k, String(v));
    });
    return get<{
      analysis: Analysis;
      columns: string[];
      rows: Record<string, unknown>[];
      total: number;
      limit: number;
      offset: number;
      sort: string;
      dir: string;
    }>(`/api/analysis/${aid}/table?${q}`);
  },
  plot: (aid: number) =>
    get<{
      type: "volcano" | "forest" | "slope";
      analysis: Analysis;
      points: Record<string, unknown>[];
      n_sig?: number;
      n_all?: number;
    }>(`/api/analysis/${aid}/plot`),
  manifest: () => get<{ n: number; rows: Analysis[] }>("/api/download/manifest"),
  textmining: (gene: string) =>
    get<{
      gene: string;
      gene_key: string;
      n_edges: number;
      n_texts: number;
      n_partners: number;
      nodes: { id: string; label: string; query?: boolean; n?: number }[];
      edges: {
        source: string;
        source_key: string;
        target: string;
        target_key: string;
        relation: string;
        n: number;
        confidence: number;
      }[];
      interactions?: Record<string, unknown>[];
      drug_nodes?: { id: string; label: string; query?: boolean; n?: number }[];
      drug_edges?: {
        source: string;
        source_key: string;
        target: string;
        target_key: string;
        relation: string;
        n: number;
        confidence: number;
      }[];
      n_drugs: number;
      drugs: Record<string, unknown>[];
      n_context: number;
      contexts: Record<string, unknown>[];
      n_records?: number;
      records?: Record<string, unknown>[];
      texts: Record<string, unknown>[];
      summary?: string;
      error?: string;
    }>(`/api/textmining/gene?gene=${encodeURIComponent(gene)}`),
  textminingCsvUrl: (gene: string) => `/api/textmining/gene.csv?gene=${encodeURIComponent(gene)}`,
  metaCohorts: () => get<{ cohorts: MetaCohort[] }>("/api/meta/cohorts"),
  metaRun: (p: Record<string, string | number | undefined> = {}) => {
    const q = new URLSearchParams();
    Object.entries(p).forEach(([k, v]) => {
      if (v !== undefined && v !== "") q.set(k, String(v));
    });
    if (!q.has("cohort")) q.set("cohort", "clinical_sepsis_whole_blood");
    return get<MetaRun>(`/api/meta/run?${q}`);
  },
  metaGene: (gene: string, cohort = "clinical_sepsis_whole_blood") =>
    get<MetaGeneForest>(
      `/api/meta/gene?gene=${encodeURIComponent(gene)}&cohort=${encodeURIComponent(cohort)}`
    ),
  metaFilters: (selection: MetaSelection) => {
    const q = new URLSearchParams();
    Object.entries(selection).forEach(([key, value]) => {
      if (value) q.set(key, value);
    });
    return get<MetaFilterState>(`/api/meta/filters?${q}`);
  },
  metaSelect: (gene: string, selection: MetaSelection) => {
    const q = new URLSearchParams({ gene });
    Object.entries(selection).forEach(([key, value]) => {
      if (value) q.set(key, value);
    });
    return get<MetaGeneForest>(`/api/meta/select?${q}`);
  },
};

export type MetaCohort = {
  id: string;
  label: string;
  module: string;
  species: string;
  sample_class: string;
  sample: string;
  description: string;
  n_datasets: number;
};

export type MetaGeneRow = {
  gene: string;
  gene_key: string;
  logFC: number;
  se: number;
  ci_low: number;
  ci_high: number;
  p_value: number;
  fdr: number;
  I2: number;
  n_studies: number;
  sig?: boolean;
};

export type MetaRun = {
  cohort: MetaCohort & { min_n: number; method: string };
  studies: {
    analysis_id: number;
    accession: string;
    contrast: string;
    n_case: number | null;
    n_control: number | null;
    case: string;
    control: string;
    note: string;
  }[];
  summary: { n_genes: number; n_up: number; n_down: number; n_ns: number; n_sig_fdr: number };
  volcano: Record<string, unknown>[];
  forest_up: MetaGeneRow[];
  forest_down: MetaGeneRow[];
  table: {
    rows: MetaGeneRow[];
    total: number;
    limit: number;
    offset: number;
    sort: string;
    dir: string;
  };
};

export type MetaSelection = {
  module: string;
  treatment: string;
  contrast: string;
  species: string;
  sample: string;
  route: string;
  time_bin: string;
};

export type MetaChoice = {
  value: string;
  n_datasets: number;
  n_analyses: number;
  eligible: boolean;
  match_field: string;
};

export type MetaFilterState = {
  levels: { step: string; level_key: string; label: string; required: string; default: string; rule: string }[];
  choices: Record<string, MetaChoice[]>;
  pool: {
    n_datasets: number;
    n_analyses: number;
    eligible: boolean;
    effect_type: string;
    effect_label: string;
    min_datasets: number;
  };
};

export type MetaGeneForest = {
  gene: string;
  gene_key: string;
  resolution?: string;
  effect_type?: string;
  effect_label?: string;
  method?: string;
  n_datasets?: number;
  points: Record<string, unknown>[];
  meta: MetaGeneRow | null;
};

const genePageReady = new Map<string, GenePage>();
const genePagePending = new Map<string, Promise<GenePage>>();

export function peekGenePage(gene: string): GenePage | null {
  return genePageReady.get(gene.trim()) ?? null;
}

export function loadGenePage(gene: string): Promise<GenePage> {
  const key = gene.trim();
  const ready = genePageReady.get(key);
  if (ready) return Promise.resolve(ready);
  let pending = genePagePending.get(key);
  if (!pending) {
    pending = api
      .genePage(key)
      .then((page) => {
        genePageReady.set(key, page);
        genePagePending.delete(key);
        return page;
      })
      .catch((err) => {
        genePagePending.delete(key);
        throw err;
      });
    genePagePending.set(key, pending);
  }
  return pending;
}

export function fmtP(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  if (n === 0) return "0";
  if (n < 0.001) return n.toExponential(2);
  return n.toFixed(3);
}

export function fmtN(v: unknown, d = 3): string {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return n.toFixed(d);
}

export function fmtInt(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return Math.round(n).toLocaleString("en-US");
}
