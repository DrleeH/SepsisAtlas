#!/usr/bin/env Rscript
# Offline gene-expression warehouse.
# Limma-shaped results share one table: differential expression, external
# stimulus, genetic perturbation, prognosis Dead-vs-Alive, and the three
# time-series contrasts. Logistic OR / Cox HR and patient slopes stay separate
# because their columns differ. Values are stored as computed, not rounded.

suppressPackageStartupMessages({
  library(data.table)
  library(readxl)
  library(DBI)
  library(duckdb)
})

ROOT <- Sys.getenv("HAODOC_ROOT", unset = "SET_HAODOC_ROOT")
WH <- Sys.getenv(
  "SEPSIS_WAREHOUSE",
  unset = "SET_SEPSIS_WAREHOUSE"
)
OUT <- file.path(ROOT, "SepsisDB/sepsis_expr_offline_next.duckdb")
FINAL <- file.path(ROOT, "SepsisDB/sepsis_expr_offline.duckdb")
LOG_DIR <- file.path(ROOT, "SepsisDB/logs")
dir.create(LOG_DIR, recursive = TRUE, showWarnings = FALSE)
log_file <- file.path(LOG_DIR, paste0("offline_expr_", format(Sys.time(), "%Y%m%d_%H%M%S"), ".log"))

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

as_df <- function(obj) {
  if (is.data.frame(obj)) return(obj)
  if (is.list(obj)) {
    for (k in c("table", "topTable", "de", "res", "result")) {
      if (!is.null(obj[[k]]) && is.data.frame(obj[[k]])) return(obj[[k]])
    }
  }
  NULL
}

read_table <- function(path) {
  if (grepl("\\.csv$", path, ignore.case = TRUE)) {
    dt <- tryCatch(fread(path, encoding = "UTF-8"), error = function(e) NULL)
    if (is.null(dt)) return(NULL)
    return(dt)
  }
  obj <- tryCatch(readRDS(path), error = function(e) NULL)
  d <- as_df(obj)
  if (is.null(d) || !nrow(d)) return(NULL)
  rn <- rownames(d)
  dt <- as.data.table(d)
  if (!is.null(rn) && length(rn) == nrow(dt)) dt[, rn := rn]
  dt
}

limma_genes <- function(path) {
  dt <- read_table(path)
  if (is.null(dt) || !nrow(dt)) return(NULL)
  gene_col <- pick_col(names(dt), c("gene", "Gene", "symbol", "SYMBOL", "GeneSymbol", "gene_symbol"))
  if (!is.na(gene_col)) {
    gene <- safe_chr(dt[[gene_col]])
  } else if ("rn" %in% names(dt)) {
    gene <- safe_chr(dt$rn)
  } else {
    return(NULL)
  }
  logfc_col <- pick_col(names(dt), c("logFC", "log2FoldChange", "Log2FC", "log2FC"))
  p_col <- pick_col(names(dt), c("P.Value", "PValue", "pvalue", "p_value"))
  adj_col <- pick_col(names(dt), c("adj.P.Val", "FDR", "padj", "adj.P"))
  if (is.na(logfc_col) || is.na(p_col) || is.na(adj_col)) return(NULL)
  out <- data.table(
    gene = gene,
    logFC = as.numeric(dt[[logfc_col]]),
    p_value = as.numeric(dt[[p_col]]),
    fdr = as.numeric(dt[[adj_col]])
  )
  out <- out[!is.na(gene) & nzchar(gene)]
  out <- out[!(is.na(logFC) & is.na(p_value) & is.na(fdr))]
  if (!nrow(out)) return(NULL)
  out[, gene_key := toupper(gene)]
  out
}

slope_genes <- function(path) {
  dt <- read_table(path)
  if (is.null(dt) || !nrow(dt)) return(NULL)
  gene_col <- pick_col(names(dt), c("gene", "Gene", "symbol"))
  if (is.na(gene_col)) return(NULL)
  num <- function(cands) {
    col <- pick_col(names(dt), cands)
    if (is.na(col)) rep(NA_real_, nrow(dt)) else as.numeric(dt[[col]])
  }
  npat <- pick_col(names(dt), c("n_patients", "n"))
  out <- data.table(
    gene = safe_chr(dt[[gene_col]]),
    mean_slope = num(c("mean_slope")),
    n_patients = if (is.na(npat)) NA_integer_ else as.integer(dt[[npat]]),
    slope_p = num(c("slope_p", "P.Value", "P")),
    slope_fdr = num(c("slope_FDR", "slope_fdr", "adj.P.Val", "FDR"))
  )
  out <- out[!is.na(gene) & nzchar(gene)]
  out <- out[!(is.na(mean_slope) & is.na(slope_p) & is.na(slope_fdr))]
  if (!nrow(out)) return(NULL)
  out[, gene_key := toupper(gene)]
  out
}

orhr_genes <- function(path, kind) {
  dt <- read_table(path)
  if (is.null(dt) || !nrow(dt)) return(NULL)
  gene_col <- pick_col(names(dt), c("gene", "Gene"))
  eff_col <- if (identical(kind, "HR")) {
    pick_col(names(dt), c("HR", "effect"))
  } else {
    pick_col(names(dt), c("OR", "effect"))
  }
  if (is.na(gene_col) || is.na(eff_col)) return(NULL)
  numcol <- function(cands) {
    col <- pick_col(names(dt), cands)
    if (is.na(col)) rep(NA_real_, nrow(dt)) else as.numeric(dt[[col]])
  }
  out <- data.table(
    gene = safe_chr(dt[[gene_col]]),
    effect = as.numeric(dt[[eff_col]]),
    ci_low = numcol(c("CI_low", "ci_low")),
    ci_high = numcol(c("CI_high", "ci_high")),
    p_value = numcol(c("P", "P.Value", "p_value")),
    fdr = numcol(c("FDR", "adj.P.Val", "fdr"))
  )
  out <- out[!is.na(gene) & nzchar(gene) & !is.na(effect)]
  if (!nrow(out)) return(NULL)
  out[, gene_key := toupper(gene)]
  out
}

find_contrast_file <- function(folder, contrast) {
  if (is.na(folder) || is.na(contrast) || !nzchar(folder) || !nzchar(contrast)) {
    return(NA_character_)
  }
  for (ext in c(".Rds", ".rds", ".csv", ".CSV")) {
    p <- file.path(folder, paste0(contrast, ext))
    if (file.exists(p)) return(p)
  }
  NA_character_
}

mod_zh <- c(
  Differential_expression = "差异表达",
  External_stimulus = "外部刺激",
  Genetic_perturbation = "基因扰动",
  Prognosis = "预后分析"
)
mod_en <- c(
  "差异表达" = "Differential expression",
  "外部刺激" = "External stimulus",
  "基因扰动" = "Genetic perturbation",
  "预后分析" = "Prognosis",
  "时间序列" = "Time series"
)
type_label <- c(
  contrast = "Contrast",
  time_trend = "Change over time",
  time_x_group = "Difference in time course",
  group_main = "Group difference",
  patient_slope = "Patient-level slope",
  logistic_or = "Logistic OR",
  cox_hr = "Cox HR"
)

wb_path <- file.path(
  WH,
  "脓毒症_GEO_纳入排除与数据清单/results/按模块差异表达解释_含建模条件_20261012.xlsx"
)
ann_path <- file.path(
  ROOT,
  "MappedDat/脓毒症_GEO_LLM注释与汇总/results/脓毒症_GEO_全量注释汇总.csv"
)
clin_path <- file.path(ROOT, "SepsisDB/data/clinical_info/de_clinical_info_en.csv")

norm_path <- function(p) {
  p <- as.character(p)
  p[is.na(p)] <- NA_character_
  gsub("/Users/haoli/", path.expand("~/"), p, fixed = TRUE)
}
sheet_dt <- function(sheet) as.data.table(read_excel(wb_path, sheet = sheet))
mod_sheets <- c("差异表达", "外部刺激", "基因扰动", "预后分析")
gl <- rbindlist(lapply(mod_sheets, function(sh) {
  d <- sheet_dt(sh)
  data.table(
    accession = nz(d[["数据集ID"]]),
    case_group = nz(d[["Case组"]]),
    control_group = nz(d[["Control组"]]),
    species = nz(d[["物种"]]),
    sample_type = nz(d[["样本类型"]]),
    sample_detail = nz(d[["具体样本"]]),
    contrast = nz(d[["差异对比名"]]),
    module_zh = sh,
    n_case = suppressWarnings(as.integer(d[["Case样本量"]])),
    n_control = suppressWarnings(as.integer(d[["Control样本量"]])),
    folder = norm_path(d[["文件夹路径"]]),
    model_zh = nz(d[["刺激_模型"]])
  )
}), fill = TRUE)
gl <- gl[!is.na(accession) & nzchar(accession) & !is.na(contrast) & nzchar(contrast)]
gl[, source_file := mapply(find_contrast_file, folder, contrast)]
logmsg(
  "workbook contrasts ", nrow(gl),
  " files found ", sum(!is.na(gl$source_file)),
  " missing ", sum(is.na(gl$source_file))
)
if (any(is.na(gl$source_file))) {
  miss <- gl[is.na(source_file), .(accession, module_zh, contrast, folder)]
  logmsg("missing files ", nrow(miss))
  print(miss)
}

ann <- fread(ann_path, encoding = "UTF-8", select = c(1, 9))
setnames(ann, c("accession", "gpl"))
ann <- unique(ann, by = "accession")
ann[, gpl := nz(gpl)]

clin <- fread(clin_path, encoding = "UTF-8")
setnames(clin, c(
  "GSE ID", "Contrast", "Case", "Control", "Species", "Model", "Note"
), c(
  "accession", "contrast", "case_en", "control_en", "species_en", "model", "note"
))
clin <- unique(clin, by = c("accession", "contrast"))

analysis <- gl[!is.na(source_file), .(
  module = unname(mod_en[module_zh]),
  result_kind = "limma",
  contrast_type = "contrast",
  accession,
  contrast = nz(contrast),
  stratum = NA_character_,
  species = nz(species),
  sample_type = nz(sample_type),
  sample_detail = nz(sample_detail),
  case_group = nz(case_group),
  control_group = nz(control_group),
  n_case = as.integer(n_case),
  n_control = as.integer(n_control),
  time_unit = NA_character_,
  gpl = NA_character_,
  model_zh = nz(model_zh),
  source_file
)]
analysis <- merge(analysis, clin[, .(accession, contrast, case_en, control_en, model, note)],
  by = c("accession", "contrast"), all.x = TRUE)
logmsg(
  "english clinical rows ",
  sum(analysis$module == "Differential expression" & !is.na(analysis$note))
)

# Prognosis regression files. One file is one analysis.
prog_gse <- unique(gl[module_zh == "预后分析", accession])
prog_files <- list.files(
  file.path(WH, "Prognosis"),
  pattern = "_(OR|HR)_stats\\.csv$",
  recursive = TRUE,
  full.names = TRUE
)
prog_files <- prog_files[!grepl("top200", basename(prog_files), ignore.case = TRUE)]
prog_dt <- rbindlist(lapply(prog_files, function(p) {
  bn <- basename(p)
  acc <- regmatches(bn, regexpr("^GSE[0-9]+", bn))
  if (!length(acc) || !(acc %in% prog_gse)) return(NULL)
  kind <- if (grepl("_HR_stats\\.csv$", bn)) "HR" else "OR"
  stratum <- sub("^GSE[0-9]+_?", "", bn)
  stratum <- sub("_(OR|HR)_stats\\.csv$", "", stratum)
  if (!nzchar(stratum) || stratum == bn) stratum <- NA_character_
  data.table(
    module = "Prognosis",
    result_kind = kind,
    contrast_type = if (kind == "HR") "cox_hr" else "logistic_or",
    accession = acc,
    contrast = if (kind == "HR") "CoxHR" else "LogisticOR",
    stratum = stratum,
    species = if (grepl("/Human/", p)) "Human" else if (grepl("/Mouse/", p)) "Mouse" else NA_character_,
    sample_type = NA_character_,
    sample_detail = NA_character_,
    case_group = NA_character_,
    control_group = NA_character_,
    n_case = NA_integer_,
    n_control = NA_integer_,
    time_unit = NA_character_,
    gpl = NA_character_,
    source_file = p
  )
}), fill = TRUE)
if (nrow(prog_dt)) analysis <- rbind(analysis, prog_dt, fill = TRUE)
logmsg("prognosis OR/HR files ", nrow(prog_dt))

# Time series. Identical file contents are kept once; the prefixed name wins.
ts_sheet <- sheet_dt("时间序列")
ts_gse <- unique(nz(ts_sheet[["数据集ID"]]))
ts_gse <- ts_gse[!is.na(ts_gse) & nzchar(ts_gse)]
ts_root <- file.path(WH, "Timeseries")
ts_files <- list.files(ts_root, pattern = "continuity_.*\\.csv$", recursive = TRUE, full.names = TRUE)
ts_files <- ts_files[!grepl("Fig_", basename(ts_files))]
ts_role <- c(
  time_trend = "time_trend",
  day_trend = "time_trend",
  time_x_group = "time_x_group",
  day_x_group = "time_x_group",
  group_main = "group_main",
  patient_slope = "patient_slope",
  patient_spearman_slope = "patient_slope"
)
ts_dt <- rbindlist(lapply(ts_files, function(p) {
  bn <- basename(p)
  acc <- basename(dirname(p))
  if (!(acc %in% ts_gse)) return(NULL)
  kind <- sub(".*continuity_", "", bn)
  kind <- sub("\\.csv$", "", kind, ignore.case = TRUE)
  role <- unname(ts_role[kind])
  if (is.na(role) || !nzchar(role)) return(NULL)
  prefix <- sub("continuity_.*$", "", bn)
  prefix <- sub("_$", "", prefix)
  data.table(
    module = "Time series",
    result_kind = if (role == "patient_slope") "slope" else "limma",
    contrast_type = role,
    accession = acc,
    contrast = kind,
    stratum = if (nzchar(prefix)) prefix else NA_character_,
    species = if (grepl("/Human/", p)) "Human" else if (grepl("/Mouse/", p)) "Mouse" else NA_character_,
    sample_type = NA_character_,
    sample_detail = NA_character_,
    case_group = NA_character_,
    control_group = NA_character_,
    n_case = NA_integer_,
    n_control = NA_integer_,
    time_unit = NA_character_,
    gpl = NA_character_,
    source_file = p,
    file_hash = unname(tools::md5sum(p))
  )
}), fill = TRUE)
if (nrow(ts_dt)) {
  setorder(ts_dt, file_hash, -stratum)
  ts_dt <- ts_dt[!duplicated(file_hash)]
  ts_dt[, file_hash := NULL]
  analysis <- rbind(analysis, ts_dt, fill = TRUE)
}
logmsg("time-series files ", if (nrow(ts_dt)) nrow(ts_dt) else 0L)

analysis <- merge(analysis, ann, by = "accession", all.x = TRUE, suffixes = c("", "_ann"))
if ("gpl_ann" %in% names(analysis)) {
  analysis[is.na(gpl) | !nzchar(gpl), gpl := gpl_ann]
  analysis[, gpl_ann := NULL]
}
analysis[, analysis_id := .I]
analysis[, contrast_label := unname(type_label[contrast_type])]
setcolorder(analysis, c(
  "analysis_id", "module", "result_kind", "contrast_type", "contrast_label",
  "accession", "contrast", "stratum", "species", "sample_type", "sample_detail",
  "case_group", "control_group", "n_case", "n_control", "time_unit", "gpl",
  "model_zh", "case_en", "control_en", "model", "note", "source_file"
))
logmsg("analyses ", nrow(analysis))

if (file.exists(OUT)) unlink(OUT)
if (file.exists(paste0(OUT, ".wal"))) unlink(paste0(OUT, ".wal"))
con <- dbConnect(
  duckdb::duckdb(),
  dbdir = OUT,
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
insert_named <- function(table, dt) {
  if (is.null(dt) || !nrow(dt)) return(0L)
  duckdb::duckdb_register(con, "_tmp_ins", as.data.frame(dt), overwrite = TRUE)
  dbExecute(con, sprintf("INSERT INTO %s BY NAME SELECT * FROM _tmp_ins", table))
  duckdb::duckdb_unregister(con, "_tmp_ins")
  nrow(dt)
}

write_tbl("analysis", analysis)
dbExecute(con, "
CREATE TABLE expr (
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
  fdr DOUBLE
)")
dbExecute(con, "
CREATE TABLE patient_slope (
  analysis_id INTEGER,
  gene VARCHAR,
  gene_key VARCHAR,
  mean_slope DOUBLE,
  n_patients INTEGER,
  slope_p DOUBLE,
  slope_fdr DOUBLE
)")

ingest <- vector("list", nrow(analysis))
n_ok <- 0L
n_fail <- 0L
for (i in seq_len(nrow(analysis))) {
  row <- analysis[i]
  if (i %% 50L == 0L || i == 1L || i == nrow(analysis)) {
    logmsg(sprintf("ingest %d/%d  %s %s", i, nrow(analysis), row$accession, row$contrast_type))
  }
  n_add <- 0L
  err <- NA_character_
  ok <- TRUE
  tryCatch({
    if (identical(row$result_kind, "limma")) {
      dt <- limma_genes(row$source_file)
      if (is.null(dt)) stop("empty or unrecognized limma table")
      dt[, analysis_id := row$analysis_id]
      n_add <- insert_named("expr", dt[, .(analysis_id, gene, gene_key, logFC, p_value, fdr)])
    } else if (row$result_kind %in% c("OR", "HR")) {
      dt <- orhr_genes(row$source_file, row$result_kind)
      if (is.null(dt)) stop("empty or unrecognized OR/HR table")
      dt[, analysis_id := row$analysis_id]
      n_add <- insert_named("or_hr", dt[, .(analysis_id, gene, gene_key, effect, ci_low, ci_high, p_value, fdr)])
    } else if (identical(row$result_kind, "slope")) {
      dt <- slope_genes(row$source_file)
      if (is.null(dt)) stop("empty or unrecognized slope table")
      dt[, analysis_id := row$analysis_id]
      n_add <- insert_named(
        "patient_slope",
        dt[, .(analysis_id, gene, gene_key, mean_slope, n_patients, slope_p, slope_fdr)]
      )
    } else {
      stop(paste("unknown kind", row$result_kind))
    }
    n_ok <- n_ok + 1L
  }, error = function(e) {
    ok <<- FALSE
    n_fail <<- n_fail + 1L
    err <<- conditionMessage(e)
    logmsg("FAIL ", row$accession, " ", row$contrast, " : ", err)
  })
  ingest[[i]] <- data.table(
    analysis_id = row$analysis_id,
    accession = row$accession,
    contrast_type = row$contrast_type,
    n_rows = n_add,
    ok = ok,
    error = err
  )
}

ingest_dt <- rbindlist(ingest, fill = TRUE)
write_tbl("ingest_log", ingest_dt)
logmsg("indexing")
dbExecute(con, "CREATE INDEX idx_expr_gene ON expr (gene_key)")
dbExecute(con, "CREATE INDEX idx_expr_aid ON expr (analysis_id)")
dbExecute(con, "CREATE INDEX idx_or_gene ON or_hr (gene_key)")
dbExecute(con, "CREATE INDEX idx_or_aid ON or_hr (analysis_id)")
dbExecute(con, "CREATE INDEX idx_slope_gene ON patient_slope (gene_key)")
dbExecute(con, "CREATE INDEX idx_slope_aid ON patient_slope (analysis_id)")
dbExecute(con, "CREATE INDEX idx_analysis_acc ON analysis (accession)")

dbExecute(con, "
CREATE VIEW v_expr AS
SELECT
  a.analysis_id, a.module, a.contrast_type, a.contrast_label,
  a.accession, a.contrast, a.stratum, a.species, a.sample_type,
  a.case_group, a.control_group, a.n_case, a.n_control, a.gpl,
  a.model_zh, a.case_en, a.control_en, a.model, a.note,
  e.gene, e.gene_key, e.logFC, e.p_value, e.fdr
FROM expr e
JOIN analysis a USING (analysis_id)
")
dbExecute(con, "
CREATE VIEW v_or_hr AS
SELECT
  a.analysis_id, a.module, a.contrast_type, a.contrast_label,
  a.accession, a.contrast, a.stratum, a.species, a.gpl,
  o.gene, o.gene_key, o.effect, o.ci_low, o.ci_high, o.p_value, o.fdr
FROM or_hr o
JOIN analysis a USING (analysis_id)
")
dbExecute(con, "
CREATE VIEW v_patient_slope AS
SELECT
  a.analysis_id, a.module, a.contrast_type, a.contrast_label,
  a.accession, a.contrast, a.stratum, a.species,
  s.gene, s.gene_key, s.mean_slope, s.n_patients, s.slope_p, s.slope_fdr
FROM patient_slope s
JOIN analysis a USING (analysis_id)
")

summary_dt <- dbGetQuery(con, "
SELECT module, contrast_type, count(*) AS n_analysis
FROM analysis
GROUP BY 1, 2
ORDER BY 1, 2
")
print(summary_dt)
counts <- dbGetQuery(con, "
SELECT
  (SELECT count(*) FROM expr) AS n_expr,
  (SELECT count(*) FROM or_hr) AS n_or_hr,
  (SELECT count(*) FROM patient_slope) AS n_slope,
  (SELECT count(*) FROM analysis) AS n_analysis,
  (SELECT count(DISTINCT accession) FROM analysis) AS n_datasets
")
print(counts)
logmsg("restoring gene lookup tables")
gn <- fread(file.path(ROOT, "SepsisDB/data/gene_lookup/gene_name.csv"), encoding = "UTF-8")
og <- fread(file.path(ROOT, "SepsisDB/data/gene_lookup/ortholog.csv"), encoding = "UTF-8")
write_tbl("gene_name", gn)
write_tbl("ortholog", og)
dbExecute(con, "CREATE INDEX idx_gene_name_key ON gene_name(name_key)")
dbExecute(con, "CREATE INDEX idx_ortholog_human ON ortholog(human_symbol)")
dbExecute(con, "CREATE INDEX idx_ortholog_mouse ON ortholog(mouse_symbol)")
logmsg("gene_name ", nrow(gn), " ortholog ", nrow(og))

logmsg(
  "ok ", n_ok, " fail ", n_fail,
  " expr ", counts$n_expr, " or_hr ", counts$n_or_hr,
  " slope ", counts$n_slope, " datasets ", counts$n_datasets
)
logmsg("wrote ", OUT)
try(dbExecute(con, "CHECKPOINT"), silent = TRUE)
try(dbDisconnect(con, shutdown = TRUE), silent = TRUE)
if (n_fail == 0L) {
  prev <- paste0(FINAL, ".prev")
  if (file.exists(prev)) unlink(prev)
  if (file.exists(FINAL)) file.rename(FINAL, prev)
  file.rename(OUT, FINAL)
  if (file.exists(prev)) unlink(prev)
  logmsg("replaced ", FINAL)
  cat("replaced ", FINAL, "\n")
} else {
  logmsg("kept previous warehouse; new file is ", OUT)
  cat("new file left at ", OUT, " because ", n_fail, " analyses failed\n")
}
