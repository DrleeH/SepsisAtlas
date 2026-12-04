#!/usr/bin/env Rscript
# Replace the Prognosis module in the offline warehouse.
# Existing prognosis rows are deleted, then the current workbook sheet and
# result tables are inserted. Other modules are left in place.

suppressPackageStartupMessages({
  library(data.table)
  library(readxl)
  library(DBI)
  library(duckdb)
})

ROOT <- "SET_HAODOC_ROOT"
WH <- "SET_SEPSIS_WAREHOUSE"
DB <- file.path(ROOT, "SepsisDB/sepsis_expr_offline.duckdb")
wb_path <- file.path(WH, "脓毒症_GEO_纳入排除与数据清单/results/按模块差异表达解释_含建模条件_20261012.xlsx")
ann_path <- file.path(ROOT, "MappedDat/脓毒症_GEO_LLM注释与汇总/results/脓毒症_GEO_全量注释汇总.csv")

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
  if (!is.na(gene_col)) gene <- safe_chr(dt[[gene_col]]) else if ("rn" %in% names(dt)) gene <- safe_chr(dt$rn) else return(NULL)
  logfc_col <- pick_col(names(dt), c("logFC", "log2FoldChange", "Log2FC", "log2FC"))
  p_col <- pick_col(names(dt), c("P.Value", "PValue", "pvalue", "p_value"))
  adj_col <- pick_col(names(dt), c("adj.P.Val", "FDR", "padj", "adj.P"))
  if (is.na(logfc_col) || is.na(p_col) || is.na(adj_col)) return(NULL)
  out <- data.table(gene = gene, logFC = as.numeric(dt[[logfc_col]]), p_value = as.numeric(dt[[p_col]]), fdr = as.numeric(dt[[adj_col]]))
  out <- out[!is.na(gene) & nzchar(gene)]
  out <- out[!(is.na(logFC) & is.na(p_value) & is.na(fdr))]
  if (!nrow(out)) return(NULL)
  out[, gene_key := toupper(gene)]
  out
}
orhr_genes <- function(path, kind) {
  dt <- read_table(path)
  if (is.null(dt) || !nrow(dt)) return(NULL)
  gene_col <- pick_col(names(dt), c("gene", "Gene"))
  eff_col <- if (identical(kind, "HR")) pick_col(names(dt), c("HR", "effect")) else pick_col(names(dt), c("OR", "effect"))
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
  folder <- gsub("/Users/haoli/", path.expand("~/"), folder, fixed = TRUE)
  for (ext in c(".Rds", ".rds", ".csv", ".CSV")) {
    p <- file.path(folder, paste0(contrast, ext))
    if (file.exists(p)) return(p)
  }
  NA_character_
}

sheet <- as.data.table(read_excel(wb_path, sheet = "预后分析"))
limma <- data.table(
  accession = nz(sheet[["数据集ID"]]),
  contrast = nz(sheet[["差异对比名"]]),
  species = nz(sheet[["物种"]]),
  sample_type = nz(sheet[["样本类型"]]),
  sample_detail = nz(sheet[["具体样本"]]),
  case_group = nz(sheet[["Case组"]]),
  control_group = nz(sheet[["Control组"]]),
  n_case = suppressWarnings(as.integer(sheet[["Case样本量"]])),
  n_control = suppressWarnings(as.integer(sheet[["Control样本量"]])),
  folder = nz(sheet[["文件夹路径"]]),
  model_zh = nz(sheet[["刺激_模型"]])
)
limma <- limma[!is.na(accession) & !is.na(contrast)]
limma[, source_file := mapply(find_contrast_file, folder, contrast)]
if (any(is.na(limma$source_file))) {
  print(limma[is.na(source_file), .(accession, contrast, folder)])
  stop("a prognosis contrast file is missing")
}
limma[, `:=`(
  module = "Prognosis",
  result_kind = "limma",
  contrast_type = "contrast",
  contrast_label = "Contrast",
  stratum = NA_character_
)]

prog_files <- list.files(file.path(WH, "Prognosis"), pattern = "_(OR|HR)_stats\\.csv$", recursive = TRUE, full.names = TRUE)
prog_files <- prog_files[!grepl("top200", basename(prog_files), ignore.case = TRUE)]
orhr <- rbindlist(lapply(prog_files, function(p) {
  bn <- basename(p)
  acc <- regmatches(bn, regexpr("^GSE[0-9]+", bn))
  if (!length(acc) || !(acc %in% limma$accession)) return(NULL)
  kind <- if (grepl("_HR_stats\\.csv$", bn)) "HR" else "OR"
  stratum <- sub("^GSE[0-9]+_?", "", bn)
  stratum <- sub("_(OR|HR)_stats\\.csv$", "", stratum)
  if (!nzchar(stratum) || stratum %in% c("OR_stats.csv", "HR_stats.csv", bn)) stratum <- NA_character_
  same <- limma[accession == acc]
  if (!is.na(stratum)) {
    hit <- same[grepl(stratum, contrast, fixed = TRUE)]
    if (!nrow(hit)) return(NULL)
  } else {
    hit <- same
  }
  one <- function(col) if (uniqueN(hit[[col]]) == 1L) hit[[col]][1] else NA
  data.table(
    module = "Prognosis",
    result_kind = kind,
    contrast_type = if (kind == "HR") "cox_hr" else "logistic_or",
    contrast_label = if (kind == "HR") "Cox HR" else "Logistic OR",
    accession = acc,
    contrast = if (kind == "HR") "CoxHR" else "LogisticOR",
    stratum = stratum,
    species = one("species"),
    sample_type = one("sample_type"),
    sample_detail = one("sample_detail"),
    case_group = one("case_group"),
    control_group = one("control_group"),
    n_case = if (uniqueN(hit$n_case) == 1L) hit$n_case[1] else NA_integer_,
    n_control = if (uniqueN(hit$n_control) == 1L) hit$n_control[1] else NA_integer_,
    model_zh = one("model_zh"),
    source_file = p
  )
}), fill = TRUE)

ann <- fread(ann_path, encoding = "UTF-8", select = c(1, 9))
setnames(ann, c("accession", "gpl"))
ann <- unique(ann[!is.na(accession)], by = "accession")
ann[, gpl := nz(gpl)]

analysis <- rbind(limma, orhr, fill = TRUE)
analysis <- merge(analysis, ann, by = "accession", all.x = TRUE)
analysis[, `:=`(
  time_unit = NA_character_,
  case_en = NA_character_,
  control_en = NA_character_,
  model = NA_character_,
  note = NA_character_
)]
setorder(analysis, accession, result_kind, contrast, stratum)
analysis[, analysis_id := NA_integer_]

cat("limma", nrow(limma), "or/hr", nrow(orhr), "\n")
print(analysis[, .(accession, result_kind, contrast, stratum, sample_type, sample_detail, n_case, n_control)])

con <- dbConnect(duckdb(), DB)
on.exit(try(dbDisconnect(con, shutdown = TRUE), silent = TRUE), add = TRUE)
dbExecute(con, "BEGIN TRANSACTION")
old_ids <- dbGetQuery(con, "SELECT analysis_id FROM analysis WHERE module = 'Prognosis'")$analysis_id
cat("deleting prognosis analyses", length(old_ids), "\n")
dbExecute(con, "DELETE FROM expr WHERE analysis_id IN (SELECT analysis_id FROM analysis WHERE module = 'Prognosis')")
dbExecute(con, "DELETE FROM or_hr WHERE analysis_id IN (SELECT analysis_id FROM analysis WHERE module = 'Prognosis')")
dbExecute(con, "DELETE FROM ingest_log WHERE analysis_id IN (SELECT analysis_id FROM analysis WHERE module = 'Prognosis')")
dbExecute(con, "DELETE FROM analysis WHERE module = 'Prognosis'")
next_id <- dbGetQuery(con, "SELECT coalesce(max(analysis_id), 0) AS n FROM analysis")$n + 1L
analysis[, analysis_id := next_id + seq_len(.N) - 1L]

keep_cols <- c(
  "analysis_id", "module", "result_kind", "contrast_type", "contrast_label",
  "accession", "contrast", "stratum", "species", "sample_type", "sample_detail",
  "case_group", "control_group", "n_case", "n_control", "time_unit", "gpl",
  "model_zh", "case_en", "control_en", "model", "note", "source_file"
)
duckdb::duckdb_register(con, "_tmp_analysis", as.data.frame(analysis[, ..keep_cols]), overwrite = TRUE)
dbExecute(con, "INSERT INTO analysis BY NAME SELECT * FROM _tmp_analysis")
duckdb::duckdb_unregister(con, "_tmp_analysis")

insert_named <- function(table, dt) {
  duckdb::duckdb_register(con, "_tmp_ins", as.data.frame(dt), overwrite = TRUE)
  dbExecute(con, sprintf("INSERT INTO %s BY NAME SELECT * FROM _tmp_ins", table))
  duckdb::duckdb_unregister(con, "_tmp_ins")
  nrow(dt)
}

ingest <- vector("list", nrow(analysis))
for (i in seq_len(nrow(analysis))) {
  row <- analysis[i]
  cat(sprintf("ingest %s %s %s\n", row$accession, row$result_kind, row$contrast))
  n_add <- 0L
  err <- NA_character_
  ok <- TRUE
  tryCatch({
    if (identical(row$result_kind, "limma")) {
      dt <- limma_genes(row$source_file)
      if (is.null(dt)) stop("empty or unrecognized limma table")
      dt[, analysis_id := row$analysis_id]
      n_add <- insert_named("expr", dt[, .(analysis_id, gene, gene_key, logFC, p_value, fdr)])
    } else {
      dt <- orhr_genes(row$source_file, row$result_kind)
      if (is.null(dt)) stop("empty or unrecognized OR/HR table")
      dt[, analysis_id := row$analysis_id]
      n_add <- insert_named("or_hr", dt[, .(analysis_id, gene, gene_key, effect, ci_low, ci_high, p_value, fdr)])
    }
  }, error = function(e) {
    ok <<- FALSE
    err <<- conditionMessage(e)
  })
  if (!ok) {
    dbExecute(con, "ROLLBACK")
    stop(paste("failed", row$accession, row$contrast, err))
  }
  ingest[[i]] <- data.table(
    analysis_id = row$analysis_id,
    accession = row$accession,
    contrast_type = row$contrast_type,
    n_rows = n_add,
    ok = ok,
    error = err
  )
}
ingest_dt <- rbindlist(ingest)
duckdb::duckdb_register(con, "_tmp_log", as.data.frame(ingest_dt), overwrite = TRUE)
dbExecute(con, "INSERT INTO ingest_log BY NAME SELECT * FROM _tmp_log")
duckdb::duckdb_unregister(con, "_tmp_log")
dbExecute(con, "COMMIT")
dbExecute(con, "CHECKPOINT")

cat("\n== prognosis now ==\n")
print(dbGetQuery(con, "
SELECT result_kind, count(*) n_analysis, count(DISTINCT accession) n_gse
FROM analysis WHERE module = 'Prognosis'
GROUP BY 1 ORDER BY 1
"))
print(dbGetQuery(con, "
SELECT
  (SELECT count(*) FROM expr e JOIN analysis a USING (analysis_id) WHERE a.module = 'Prognosis') n_expr,
  (SELECT count(*) FROM or_hr o JOIN analysis a USING (analysis_id) WHERE a.module = 'Prognosis') n_or_hr,
  (SELECT count(*) FROM analysis WHERE module <> 'Prognosis') n_other
"))
print(dbGetQuery(con, "
SELECT accession, contrast, sample_detail, n_case, n_control
FROM analysis
WHERE module = 'Prognosis' AND result_kind = 'limma'
ORDER BY accession, contrast
"))
cat("done\n")
