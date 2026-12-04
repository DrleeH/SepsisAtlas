#!/usr/bin/env Rscript
# Build one DuckDB serving warehouse from MappedDat analysis results.
# Catalog comes from warehouse_DE_contrast_glossary_zh_by_module.xlsx
# (English column names/values; miRNA_ncRNA sheet is excluded).
#
# Tables
#   catalog_de          Excel sheets Differential expression / External stimulus /
#                       Genetic perturbation / Prognosis
#   catalog_timeseries  Excel sheet Time series
#   analysis            one row per ingestible result (limma / OR / HR / slope)
#   de                  limma-style stats (DE + stimulus + perturbation +
#                       prognosis DeadVsAlive + timeseries TimeTrend/TimexGroup/GroupMain)
#   or_hr               prognosis logistic OR and Cox HR
#   ts_slope            timeseries patient slopes
#   tm_edge / tm_text   PubMed gene–gene regulation and supporting sentences
#
# Locate a dataset in SQL the same way as in the English xlsx:
#   SELECT * FROM catalog_de WHERE Dataset = 'GSE54514';
#   SELECT * FROM catalog_timeseries WHERE Dataset = 'GSE54514';
# Gene search:
#   SELECT * FROM v_de WHERE gene_key = 'TNF';
#   SELECT * FROM v_or_hr WHERE gene_key = 'TNF';
#   SELECT * FROM v_ts_slope WHERE gene_key = 'RNF180';
#   SELECT * FROM tm_text WHERE gene_key = 'TNF';

suppressPackageStartupMessages({
  library(data.table)
  library(openxlsx)
  library(DBI)
  library(duckdb)
})

ROOT <- Sys.getenv("HAODOC_ROOT", unset = "SET_HAODOC_ROOT")
WH <- Sys.getenv(
  "SEPSIS_WAREHOUSE",
  unset = "SET_SEPSIS_WAREHOUSE"
)
XLSX <- file.path(WH, "manifests/warehouse_DE_contrast_glossary_zh_by_module.xlsx")
OUT_DIR <- file.path(ROOT, "SepsisDB")
DB_PATH <- Sys.getenv("SEPSIS_DUCKDB", unset = file.path(OUT_DIR, "sepsis_mrna.duckdb"))
TM_DIR <- Sys.getenv("SEPSIS_TEXTMINING", unset = file.path(dirname(OUT_DIR), "TextMining"))
LOG_DIR <- file.path(OUT_DIR, "logs")
dir.create(LOG_DIR, recursive = TRUE, showWarnings = FALSE)

MAX_DE <- suppressWarnings(as.integer(Sys.getenv("SEPSIS_DUCKDB_MAX_DE", unset = "")))
if (is.na(MAX_DE)) MAX_DE <- Inf

log_file <- file.path(LOG_DIR, paste0("build_", format(Sys.time(), "%Y%m%d_%H%M%S"), ".log"))
logmsg <- function(...) {
  msg <- paste0(format(Sys.time(), "%H:%M:%S"), " | ", paste0(..., collapse = ""))
  cat(msg, "\n")
  cat(msg, "\n", file = log_file, append = TRUE)
}

nz <- function(x) {
  x <- as.character(x)
  x[is.na(x) | !nzchar(trimws(x))] <- NA_character_
  trimws(x)
}

safe_chr <- function(x) {
  x <- as.character(x)
  x <- iconv(x, from = "", to = "UTF-8", sub = "")
  x[is.na(x)] <- NA_character_
  x
}

pick_col <- function(nm, candidates) {
  hit <- intersect(candidates, nm)
  if (length(hit)) return(hit[1])
  low <- tolower(nm)
  for (cand in candidates) {
    i <- match(tolower(cand), low)
    if (!is.na(i)) return(nm[i])
  }
  NA_character_
}

STRATUM_EN <- c(
  BM = "Bone marrow", BR = "Brain", CO = "Colon", HE = "Heart", KI = "Kidney",
  LI = "Liver", LU = "Lung", PBMC = "PBMC", SI = "Small intestine", SK = "Skin",
  SP = "Spleen", TH = "Thymus", iLN = "Lymph node",
  Abdominal = "Abdominal infection", Pulmonary = "Pulmonary infection",
  Blood = "Blood", Liver = "Liver", Lung = "Lung", Spleen = "Spleen",
  Cecum = "Cecum", BMDM_LPS = "BMDM (LPS)", BMDM_Pam = "BMDM (Pam)",
  Cecum_SAHCAC = "Cecum (SAHC+AC)", Cecum_SAHCFMT = "Cecum (SAHC+FMT)",
  Liver_SAHCAC = "Liver (SAHC+AC)", Liver_SAHCFMT = "Liver (SAHC+FMT)",
  Spleen_SAHCAC = "Spleen (SAHC+AC)", Spleen_SAHCFMT = "Spleen (SAHC+FMT)"
)

TS_KIND <- c(
  time_trend = "TimeTrend",
  day_trend = "TimeTrend",
  time_x_group = "TimexGroup",
  day_x_group = "TimexGroup",
  group_main = "GroupMain",
  patient_slope = "PatientSlope",
  patient_spearman_slope = "PatientSlope"
)

as_df <- function(obj) {
  if (is.data.frame(obj)) return(obj)
  if (is.list(obj)) {
    for (k in c("table", "topTable", "de", "res", "result")) {
      if (!is.null(obj[[k]]) && is.data.frame(obj[[k]])) return(obj[[k]])
    }
  }
  NULL
}

limma_from_obj <- function(obj) {
  d <- as_df(obj)
  if (is.null(d) || !nrow(d)) return(NULL)
  rn <- rownames(d)
  dt <- as.data.table(d)
  dt[, rn := if (is.null(rn)) NA_character_ else rn]
  gene_col <- pick_col(names(dt), c("gene", "Gene", "symbol", "SYMBOL", "GeneSymbol", "gene_symbol"))
  seq_rn <- length(rn) == nrow(dt) && mean(grepl("^[0-9]+$", rn)) > 0.95
  if (!is.na(gene_col)) {
    dt[, gene := safe_chr(dt[[gene_col]])]
    if (!isTRUE(seq_rn) && length(rn) == nrow(dt)) {
      blank <- is.na(dt$gene) | !nzchar(dt$gene)
      if (any(blank)) dt[blank, gene := rn[blank]]
    }
  } else if (isTRUE(seq_rn) || is.null(rn)) {
    dt[, gene := NA_character_]
  } else {
    dt[, gene := safe_chr(rn)]
  }
  logfc_col <- pick_col(names(dt), c("logFC", "log2FoldChange", "Log2FC", "log2FC"))
  p_col <- pick_col(names(dt), c("P.Value", "PValue", "pvalue", "p_value"))
  adj_col <- pick_col(names(dt), c("adj.P.Val", "FDR", "padj", "adj.P"))
  if (is.na(logfc_col) || is.na(p_col) || is.na(adj_col)) return(NULL)
  out <- data.table(
    gene = dt$gene,
    gene_key = toupper(dt$gene),
    logFC = as.numeric(dt[[logfc_col]]),
    p_value = as.numeric(dt[[p_col]]),
    fdr = as.numeric(dt[[adj_col]])
  )
  out <- out[!is.na(gene) & nzchar(gene)]
  out
}

limma_from_csv <- function(path) {
  dt <- tryCatch(fread(path, encoding = "UTF-8"), error = function(e) NULL)
  if (is.null(dt) || !nrow(dt)) return(NULL)
  limma_from_obj(as.data.frame(dt))
}

slope_from_csv <- function(path) {
  dt <- tryCatch(fread(path, encoding = "UTF-8"), error = function(e) NULL)
  if (is.null(dt) || !nrow(dt)) return(NULL)
  gene_col <- pick_col(names(dt), c("gene", "Gene", "symbol"))
  if (is.na(gene_col)) return(NULL)
  num <- function(cands) {
    col <- pick_col(names(dt), cands)
    if (is.na(col)) NA_real_ else as.numeric(dt[[col]])
  }
  npat <- pick_col(names(dt), c("n_patients", "n"))
  out <- data.table(
    gene = safe_chr(dt[[gene_col]]),
    gene_key = toupper(safe_chr(dt[[gene_col]])),
    mean_slope = num(c("mean_slope")),
    n_patients = if (is.na(npat)) NA_integer_ else as.integer(dt[[npat]]),
    slope_t = num(c("slope_t")),
    slope_p = num(c("slope_p")),
    slope_fdr = num(c("slope_FDR", "slope_fdr", "FDR")),
    mean_rho = num(c("mean_rho")),
    median_rho = num(c("median_rho"))
  )
  out[!is.na(gene) & nzchar(gene)]
}

find_de_file <- function(folder, contrast) {
  if (is.na(folder) || is.na(contrast) || !nzchar(folder) || !nzchar(contrast)) {
    return(NA_character_)
  }
  for (ext in c(".Rds", ".rds", ".csv", ".CSV")) {
    p <- file.path(folder, paste0(contrast, ext))
    if (file.exists(p)) return(p)
  }
  NA_character_
}

find_or_hr_file <- function(folder, accession, kind) {
  suffix <- if (identical(kind, "OR")) "_OR_stats.csv" else "_HR_stats.csv"
  p <- file.path(folder, paste0(accession, suffix))
  if (file.exists(p)) return(p)
  NA_character_
}

match_ts_id <- function(folder, prefix, ts_cat) {
  cand <- ts_cat[folder_key == folder]
  if (!nrow(cand)) return(NA_integer_)
  if (is.na(prefix) || !nzchar(prefix)) {
    hit <- cand[is.na(Stratum) | !nzchar(Stratum)]
    if (!nrow(hit) && nrow(cand) == 1L) hit <- cand
    if (nrow(hit)) return(hit$ts_id[1])
    return(cand$ts_id[1])
  }
  en <- unname(STRATUM_EN[prefix])
  hit <- cand[Stratum == prefix | (!is.na(en) & Stratum == en)]
  if (nrow(hit) == 1L) return(hit$ts_id[1])
  if (!nrow(hit)) {
    hit <- cand[
      grepl(prefix, Stratum, fixed = TRUE) | grepl(prefix, Sample_detail, fixed = TRUE)
    ]
  }
  if (nrow(hit)) return(hit$ts_id[1])
  NA_integer_
}

stopifnot(file.exists(XLSX))
logmsg("xlsx ", XLSX)
logmsg("db   ", DB_PATH)

# ----- catalog from English Excel -----
de_sheets <- c(
  "Differential expression", "External stimulus",
  "Genetic perturbation", "Prognosis"
)
catalog_de <- rbindlist(lapply(de_sheets, function(sh) {
  d <- as.data.table(read.xlsx(XLSX, sheet = sh))
  d[, Module_label := sh]
  d
}), fill = TRUE)
catalog_de[, analysis_id := .I]
catalog_de[, result_kind := fcase(
  Contrast == "LogisticOR", "OR",
  Contrast == "CoxHR", "HR",
  default = "limma"
)]
catalog_de[, source_file := NA_character_]
for (i in seq_len(nrow(catalog_de))) {
  if (catalog_de$result_kind[i] == "limma") {
    catalog_de$source_file[i] <- find_de_file(
      catalog_de$Folder[i], catalog_de$Contrast[i]
    )
  } else {
    catalog_de$source_file[i] <- find_or_hr_file(
      catalog_de$Folder[i], catalog_de$Dataset[i], catalog_de$result_kind[i]
    )
  }
}

catalog_ts <- as.data.table(read.xlsx(XLSX, sheet = "Time series"))
catalog_ts[, ts_id := .I]
catalog_ts[, folder_key := Folder]

logmsg(
  "catalog_de ", nrow(catalog_de),
  " limma_files ", sum(catalog_de$result_kind == "limma" & !is.na(catalog_de$source_file)),
  " or_hr_files ", sum(catalog_de$result_kind %in% c("OR", "HR") & !is.na(catalog_de$source_file)),
  " missing ", sum(is.na(catalog_de$source_file))
)
logmsg("catalog_timeseries ", nrow(catalog_ts))

analysis <- catalog_de[, .(
  analysis_id,
  result_kind,
  module = Module,
  module_label = Module_label,
  accession = Dataset,
  contrast = Contrast,
  stratum = NA_character_,
  species = Species,
  sample_type = Sample_type,
  sample_detail = Sample_detail,
  case_group = Case,
  control_group = Control,
  n_case = as.integer(N_case),
  n_control = as.integer(N_control),
  source_file,
  folder = Folder,
  ts_id = NA_integer_
)]

# timeseries files (optional stratum prefix)
ts_files <- list.files(
  file.path(WH, "Timeseries"),
  pattern = "continuity_.*\\.csv$",
  recursive = TRUE,
  full.names = TRUE
)
ts_files <- ts_files[!grepl("Fig_", basename(ts_files))]
ts_meta <- rbindlist(lapply(ts_files, function(p) {
  bn <- basename(p)
  m <- regexec("^(?:(.+)_)?continuity_(.+)\\.csv$", bn, perl = TRUE)
  g <- regmatches(bn, m)[[1]]
  if (!length(g)) return(NULL)
  prefix <- if (length(g) >= 2L && nzchar(g[2])) g[2] else NA_character_
  kind_raw <- if (length(g) >= 3L) g[3] else NA_character_
  contrast <- unname(TS_KIND[kind_raw])
  if (is.na(contrast)) return(NULL)
  folder <- dirname(p)
  acc <- basename(folder)
  data.table(
    folder = folder,
    accession = acc,
    prefix = prefix,
    kind_raw = kind_raw,
    contrast = contrast,
    result_kind = if (identical(contrast, "PatientSlope")) "slope" else "limma",
    source_file = p
  )
}), fill = TRUE)
ts_meta[, ts_id := mapply(match_ts_id, folder, prefix, MoreArgs = list(ts_cat = catalog_ts))]
ts_meta <- merge(
  ts_meta,
  catalog_ts[, .(
    ts_id,
    Stratum, Species, Sample_type, Sample_detail, Dataset
  )],
  by = "ts_id",
  all.x = TRUE
)

next_id <- if (nrow(analysis)) max(analysis$analysis_id) + 1L else 1L
ts_analysis <- ts_meta[, .(
  analysis_id = next_id + .I - 1L,
  result_kind,
  module = "Timeseries",
  module_label = "Time series",
  accession = fifelse(!is.na(Dataset), Dataset, accession),
  contrast,
  stratum = Stratum,
  species = Species,
  sample_type = Sample_type,
  sample_detail = Sample_detail,
  case_group = NA_character_,
  control_group = NA_character_,
  n_case = NA_integer_,
  n_control = NA_integer_,
  source_file,
  folder,
  ts_id
)]
analysis <- rbind(analysis, ts_analysis, fill = TRUE)
logmsg(
  "analysis ", nrow(analysis),
  " ts_files ", nrow(ts_meta),
  " ts unmatched ", sum(is.na(ts_meta$ts_id))
)

# ----- DuckDB -----
if (file.exists(DB_PATH)) {
  unlink(DB_PATH)
  unlink(paste0(DB_PATH, ".wal"))
}
con <- dbConnect(
  duckdb::duckdb(),
  dbdir = DB_PATH,
  config = list(threads = "8", memory_limit = "12GB")
)
on.exit({
  try(dbExecute(con, "CHECKPOINT"), silent = TRUE)
  try(dbDisconnect(con, shutdown = TRUE), silent = TRUE)
}, add = TRUE)

dbExecute(con, "PRAGMA enable_progress_bar=false")

write_tbl <- function(name, dt) {
  if (dbExistsTable(con, name)) dbRemoveTable(con, name)
  dbWriteTable(con, name, as.data.frame(dt), overwrite = TRUE)
}

# catalogs keep Excel column names so dataset lookup matches the xlsx
drop_cols <- function(dt, cols) dt[, setdiff(names(dt), cols), with = FALSE]
write_tbl("catalog_de", catalog_de)
write_tbl("catalog_timeseries", drop_cols(catalog_ts, "folder_key"))
write_tbl("analysis", analysis)

dbExecute(con, "
CREATE TABLE de (
  analysis_id INTEGER,
  gene VARCHAR,
  gene_key VARCHAR,
  logFC DOUBLE,
  p_value DOUBLE,
  fdr DOUBLE
)")
dbExecute(con, "
CREATE TABLE or_hr (
  analysis_id INTEGER,
  gene VARCHAR,
  gene_key VARCHAR,
  effect DOUBLE,
  ci_low DOUBLE,
  ci_high DOUBLE,
  p_value DOUBLE,
  fdr DOUBLE,
  status VARCHAR
)")
dbExecute(con, "
CREATE TABLE ts_slope (
  analysis_id INTEGER,
  gene VARCHAR,
  gene_key VARCHAR,
  mean_slope DOUBLE,
  n_patients INTEGER,
  slope_t DOUBLE,
  slope_p DOUBLE,
  slope_fdr DOUBLE,
  mean_rho DOUBLE,
  median_rho DOUBLE
)")

insert_named <- function(table, dt) {
  if (is.null(dt) || !nrow(dt)) return(0L)
  duckdb::duckdb_register(con, "_tmp_ins", as.data.frame(dt), overwrite = TRUE)
  dbExecute(con, sprintf("INSERT INTO %s BY NAME SELECT * FROM _tmp_ins", table))
  duckdb::duckdb_unregister(con, "_tmp_ins")
  nrow(dt)
}

ingest_log <- list()
n_de <- 0L
n_or <- 0L
n_sl <- 0L
n_fail <- 0L

jobs <- analysis[!is.na(source_file)]
if (is.finite(MAX_DE)) {
  limma_jobs <- jobs[result_kind == "limma"]
  keep_limma <- head(limma_jobs, MAX_DE)
  jobs <- rbind(keep_limma, jobs[result_kind != "limma"])
}
logmsg("jobs ", nrow(jobs))

for (i in seq_len(nrow(jobs))) {
  row <- jobs[i]
  aid <- row$analysis_id
  path <- row$source_file
  kind <- row$result_kind
  contrast <- row$contrast
  if (i %% 25L == 0L || i == 1L || i == nrow(jobs)) {
    logmsg(sprintf("ingest %d/%d  %s %s %s", i, nrow(jobs), row$accession, contrast, kind))
  }
  ok <- TRUE
  n_add <- 0L
  err <- NA_character_
  tryCatch({
    if (identical(kind, "limma")) {
      if (grepl("\\.csv$", path, ignore.case = TRUE)) {
        dt <- limma_from_csv(path)
      } else {
        obj <- readRDS(path)
        dt <- limma_from_obj(obj)
      }
      if (is.null(dt) || !nrow(dt)) stop("empty or unrecognized limma table")
      dt[, analysis_id := aid]
      n_add <- insert_named("de", dt[, .(analysis_id, gene, gene_key, logFC, p_value, fdr)])
      n_de <<- n_de + n_add
    } else if (kind %in% c("OR", "HR")) {
      raw <- fread(path, encoding = "UTF-8")
      gene_col <- pick_col(names(raw), c("gene", "Gene"))
      eff_col <- pick_col(names(raw), c("OR", "HR", "effect"))
      if (is.na(gene_col) || is.na(eff_col)) stop("OR/HR columns missing")
      dt <- data.table(
        analysis_id = aid,
        gene = safe_chr(raw[[gene_col]]),
        gene_key = toupper(safe_chr(raw[[gene_col]])),
        effect = as.numeric(raw[[eff_col]]),
        ci_low = as.numeric(raw[[pick_col(names(raw), c("CI_low", "ci_low"))]]),
        ci_high = as.numeric(raw[[pick_col(names(raw), c("CI_high", "ci_high"))]]),
        p_value = as.numeric(raw[[pick_col(names(raw), c("P", "P.Value", "p_value"))]]),
        fdr = as.numeric(raw[[pick_col(names(raw), c("FDR", "adj.P.Val", "fdr"))]]),
        status = if ("status" %in% names(raw)) safe_chr(raw$status) else NA_character_
      )
      dt <- dt[!is.na(gene) & nzchar(gene)]
      n_add <- insert_named("or_hr", dt)
      n_or <<- n_or + n_add
    } else if (identical(kind, "slope")) {
      dt <- slope_from_csv(path)
      if (is.null(dt) || !nrow(dt)) stop("empty slope table")
      dt[, analysis_id := aid]
      n_add <- insert_named(
        "ts_slope",
        dt[, .(analysis_id, gene, gene_key, mean_slope, n_patients, slope_t, slope_p, slope_fdr, mean_rho, median_rho)]
      )
      n_sl <<- n_sl + n_add
    } else {
      stop(paste("unknown kind", kind))
    }
  }, error = function(e) {
    ok <<- FALSE
    n_fail <<- n_fail + 1L
    err <<- conditionMessage(e)
    logmsg("FAIL ", row$accession, " ", contrast, " : ", err)
  })
  ingest_log[[length(ingest_log) + 1L]] <- data.table(
    analysis_id = aid, accession = row$accession, contrast = contrast,
    result_kind = kind, n_rows = n_add, ok = ok, error = err, source_file = path
  )
}

ingest_dt <- rbindlist(ingest_log, fill = TRUE)
write_tbl("ingest_log", ingest_dt)

logmsg("creating indexes")
dbExecute(con, "CREATE INDEX idx_de_gene ON de (gene_key)")
dbExecute(con, "CREATE INDEX idx_de_aid ON de (analysis_id)")
dbExecute(con, "CREATE INDEX idx_or_gene ON or_hr (gene_key)")
dbExecute(con, "CREATE INDEX idx_or_aid ON or_hr (analysis_id)")
dbExecute(con, "CREATE INDEX idx_slope_gene ON ts_slope (gene_key)")
dbExecute(con, "CREATE INDEX idx_analysis_acc ON analysis (accession)")
dbExecute(con, "CREATE INDEX idx_catalog_de_acc ON catalog_de (Dataset)")
dbExecute(con, "CREATE INDEX idx_catalog_ts_acc ON catalog_timeseries (Dataset)")

dbExecute(con, "DROP VIEW IF EXISTS v_de")
dbExecute(con, "DROP VIEW IF EXISTS v_or_hr")
dbExecute(con, "DROP VIEW IF EXISTS v_ts_slope")
dbExecute(con, "
CREATE VIEW v_de AS
SELECT
  a.module_label AS module,
  a.module AS module_key,
  a.accession AS dataset,
  a.contrast,
  a.stratum,
  a.species,
  a.sample_type,
  a.sample_detail,
  a.case_group,
  a.control_group,
  a.n_case,
  a.n_control,
  d.gene, d.gene_key, d.logFC, d.p_value, d.fdr,
  a.analysis_id
FROM de d
JOIN analysis a USING (analysis_id)
")
dbExecute(con, "
CREATE VIEW v_or_hr AS
SELECT
  a.module_label AS module,
  a.accession AS dataset,
  a.contrast,
  a.species,
  a.sample_type,
  a.sample_detail,
  a.case_group,
  a.control_group,
  a.n_case,
  a.n_control,
  o.gene, o.gene_key, o.effect, o.ci_low, o.ci_high, o.p_value, o.fdr, o.status,
  a.analysis_id, a.result_kind
FROM or_hr o
JOIN analysis a USING (analysis_id)
")
dbExecute(con, "
CREATE VIEW v_ts_slope AS
SELECT
  a.accession AS dataset,
  a.stratum,
  a.species,
  a.sample_type,
  a.sample_detail,
  s.gene, s.gene_key, s.mean_slope, s.n_patients, s.slope_t, s.slope_p, s.slope_fdr,
  s.mean_rho, s.median_rho, a.analysis_id
FROM ts_slope s
JOIN analysis a USING (analysis_id)
")

n_de_db <- dbGetQuery(con, "SELECT count(*) AS n FROM de")$n
n_or_db <- dbGetQuery(con, "SELECT count(*) AS n FROM or_hr")$n
n_sl_db <- dbGetQuery(con, "SELECT count(*) AS n FROM ts_slope")$n
logmsg("de rows ", n_de_db, " or_hr ", n_or_db, " ts_slope ", n_sl_db, " fail ", n_fail)

dbExecute(con, "CHECKPOINT")
try(dbDisconnect(con, shutdown = TRUE), silent = TRUE)

py <- file.path(OUT_DIR, "web/.venv/bin/python")
tm_script <- file.path(OUT_DIR, "code/03_ingest_textmining.py")
if (file.exists(py) && file.exists(tm_script) && dir.exists(TM_DIR)) {
  logmsg("textmining ingest ", TM_DIR)
  st <- system2(py, c(tm_script, "--db", DB_PATH, "--tm", TM_DIR), stdout = TRUE, stderr = TRUE)
  logmsg(paste(st, collapse = "\n"))
} else {
  logmsg("skip textmining ingest (python, script, or TM_DIR missing)")
}

info <- file.info(DB_PATH)
logmsg(sprintf("db size %.1f MB  %s", info$size / 1024^2, DB_PATH))
logmsg("done")
