#!/usr/bin/env Rscript
# Map Ensembl gene IDs that have one gene symbol, then reload those result
# files into the offline database. Reload every time-series file that is
# still on disk. Drop rows whose identifier is still an Ensembl ID, a probe,
# a RefSeq accession, or a bare number. Gene symbols stay as they are.

suppressPackageStartupMessages({
  library(data.table)
  library(DBI)
  library(duckdb)
  library(AnnotationDbi)
  library(org.Hs.eg.db)
  library(org.Mm.eg.db)
  library(readxl)
})

ROOT <- Sys.getenv("HAODOC_ROOT", unset = "SET_HAODOC_ROOT")
DB <- file.path(ROOT, "SepsisDB/sepsis_expr_offline.duckdb")
LOG_DIR <- file.path(ROOT, "SepsisDB/logs")
dir.create(LOG_DIR, recursive = TRUE, showWarnings = FALSE)
log_file <- file.path(LOG_DIR, paste0("symbol_reload_", format(Sys.time(), "%Y%m%d_%H%M%S"), ".log"))

logmsg <- function(...) {
  msg <- paste0(format(Sys.time(), "%H:%M:%S"), " | ", paste0(..., collapse = ""))
  cat(msg, "\n")
  cat(msg, "\n", file = log_file, append = TRUE)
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
  out
}

other_id <- function(x) {
  grepl("^(ENSG|ENSMUSG|ENST|ENSMUST)[0-9]", x) |
    grepl("^ILMN_[0-9]", x) |
    grepl("^AFFX-", x) |
    grepl("^[0-9]+$", x) |
    grepl("^[0-9].*_at$", x) |
    grepl("^(NM|NR|XM|XR)_[0-9]", x)
}

symbol_map <- function(db) {
  hit <- as.data.table(suppressMessages(
    AnnotationDbi::select(db, keys = AnnotationDbi::keys(db, "ENSEMBL"), columns = "SYMBOL", keytype = "ENSEMBL")
  ))
  hit <- hit[!is.na(SYMBOL) & nzchar(SYMBOL)]
  n <- hit[, .(n_sym = uniqueN(SYMBOL)), by = ENSEMBL]
  one <- unique(hit[n[n_sym == 1L], on = "ENSEMBL"], by = "ENSEMBL")
  setNames(one$SYMBOL, one$ENSEMBL)
}

logmsg("building Ensembl maps")
hs_map <- symbol_map(org.Hs.eg.db)
mm_map <- symbol_map(org.Mm.eg.db)
logmsg("human symbols ", length(hs_map), " mouse symbols ", length(mm_map))

apply_symbols <- function(dt, p_cols) {
  base <- sub("\\.[0-9]+$", "", dt$gene)
  mapped <- rep(NA_character_, nrow(dt))
  hs <- grepl("^ENSG[0-9]", base)
  mm <- grepl("^ENSMUSG[0-9]", base)
  if (any(hs)) mapped[hs] <- unname(hs_map[base[hs]])
  if (any(mm)) mapped[mm] <- unname(mm_map[base[mm]])
  n_mapped <- sum(!is.na(mapped))
  gene <- dt$gene
  gene[!is.na(mapped)] <- mapped[!is.na(mapped)]
  set(dt, j = "gene", value = gene)
  drop <- other_id(dt$gene)
  n_drop <- sum(drop)
  dt <- dt[!drop]
  before <- nrow(dt)
  dt[, gene_key := toupper(gene)]
  setorderv(dt, p_cols, na.last = TRUE)
  dt <- unique(dt, by = "gene_key")
  list(dt = dt, n_mapped = n_mapped, n_drop = n_drop, n_collapse = before - nrow(dt))
}

con <- dbConnect(duckdb::duckdb(), dbdir = DB)
on.exit(dbDisconnect(con, shutdown = TRUE), add = TRUE)

analysis <- as.data.table(dbGetQuery(con, "
  SELECT analysis_id, module, accession, species, result_kind, contrast_type,
         coalesce(stratum, '') AS stratum, source_file
  FROM analysis
"))
ENS_ACCESSIONS <- c(
  "GSE112099", "GSE115094", "GSE131411", "GSE134347", "GSE138712", "GSE150707",
  "GSE160795", "GSE164697", "GSE167277", "GSE171546", "GSE185150", "GSE185754",
  "GSE189847", "GSE196117", "GSE198699", "GSE198861", "GSE198862", "GSE207328",
  "GSE218347", "GSE222805", "GSE222808", "GSE225141", "GSE225192", "GSE227162",
  "GSE234930", "GSE236391", "GSE236892", "GSE237960", "GSE240861", "GSE243269",
  "GSE249010", "GSE260635", "GSE267790", "GSE267927", "GSE279612", "GSE281047",
  "GSE282723", "GSE283511", "GSE285318", "GSE290066", "GSE291300", "GSE294204",
  "GSE294514", "GSE297509", "GSE298411", "GSE299503", "GSE304860", "GSE311976",
  "GSE315421", "GSE315992", "GSE319754", "GSE327789", "GSE336039", "GSE88959"
)

WH <- Sys.getenv(
  "SEPSIS_WAREHOUSE",
  unset = "SET_SEPSIS_WAREHOUSE"
)
wb_path <- file.path(WH, "脓毒症_GEO_纳入排除与数据清单/results/按模块差异表达解释_含建模条件_20261012.xlsx")
find_contrast_file <- function(folder, contrast) {
  if (is.na(folder) || is.na(contrast) || !nzchar(folder) || !nzchar(contrast)) return(NA_character_)
  for (ext in c(".Rds", ".rds", ".csv", ".CSV")) {
    p <- file.path(folder, paste0(contrast, ext))
    if (file.exists(p)) return(p)
  }
  NA_character_
}
sheet_rows <- rbindlist(lapply(c("差异表达", "外部刺激", "基因扰动", "预后分析"), function(sh) {
  d <- as.data.table(read_excel(wb_path, sheet = sh))
  data.table(
    module = c("差异表达" = "Differential expression", "外部刺激" = "External stimulus", "基因扰动" = "Genetic perturbation", "预后分析" = "Prognosis")[[sh]],
    accession = trimws(as.character(d[["数据集ID"]])),
    contrast = trimws(as.character(d[["差异对比名"]])),
    species = trimws(as.character(d[["物种"]])),
    sample_type = trimws(as.character(d[["样本类型"]])),
    sample_detail = trimws(as.character(d[["具体样本"]])),
    case_group = trimws(as.character(d[["Case组"]])),
    control_group = trimws(as.character(d[["Control组"]])),
    n_case = suppressWarnings(as.integer(d[["Case样本量"]])),
    n_control = suppressWarnings(as.integer(d[["Control样本量"]])),
    folder = gsub("/Users/haoli/", path.expand("~/"), as.character(d[["文件夹路径"]]), fixed = TRUE),
    model_zh = trimws(as.character(d[["刺激_模型"]]))
  )
}), fill = TRUE)
sheet_rows <- sheet_rows[accession %in% ENS_ACCESSIONS]
sheet_rows[, source_file := mapply(find_contrast_file, folder, contrast)]
sheet_rows <- sheet_rows[!is.na(source_file) & !source_file %in% analysis$source_file]
sheet_rows[, species := fifelse(grepl("/Human/", source_file), "Human", fifelse(grepl("/Mouse/", source_file), "Mouse", fifelse(species %in% c("人", "Human"), "Human", fifelse(species %in% c("小鼠", "Mouse"), "Mouse", species))))]
sheet_rows[, `:=`(
  result_kind = "limma",
  contrast_type = "contrast",
  contrast_label = "Contrast",
  stratum = ""
)]

ts_role <- c(
  time_trend = "time_trend", day_trend = "time_trend",
  time_x_group = "time_x_group", day_x_group = "time_x_group",
  group_main = "group_main",
  patient_slope = "patient_slope", patient_spearman_slope = "patient_slope"
)
ts_label <- c(
  time_trend = "Change over time", time_x_group = "Difference in time course",
  group_main = "Group difference", patient_slope = "Patient-level slope"
)
ts_root <- file.path(WH, "Timeseries")
ts_files <- list.files(ts_root, pattern = "continuity_.*\\.csv$", recursive = TRUE, full.names = TRUE)
ts_files <- ts_files[!grepl("Fig_", basename(ts_files))]
ts_new <- rbindlist(lapply(ts_files, function(p) {
  acc <- basename(dirname(p))
  if (!acc %in% ENS_ACCESSIONS || p %in% analysis$source_file) return(NULL)
  bn <- basename(p)
  kind <- sub("\\.csv$", "", sub(".*continuity_", "", bn), ignore.case = TRUE)
  role <- unname(ts_role[kind])
  if (is.na(role) || !nzchar(role)) return(NULL)
  prefix <- sub("_$", "", sub("continuity_.*$", "", bn))
  data.table(
    module = "Time series",
    result_kind = if (role == "patient_slope") "slope" else "limma",
    contrast_type = role,
    contrast_label = unname(ts_label[role]),
    accession = acc,
    contrast = kind,
    stratum = prefix,
    species = if (grepl("/Human/", p)) "Human" else if (grepl("/Mouse/", p)) "Mouse" else NA_character_,
    source_file = p
  )
}), fill = TRUE)
if (nrow(ts_new)) {
  have <- analysis[module == "Time series", .(source_file, file_hash = unname(tools::md5sum(source_file)))]
  ts_new[, file_hash := unname(tools::md5sum(source_file))]
  ts_new <- ts_new[!file_hash %in% have$file_hash]
  ts_new[, file_hash := NULL]
}

add <- rbind(sheet_rows, ts_new, fill = TRUE)
if (nrow(add)) {
  next_id <- dbGetQuery(con, "SELECT coalesce(max(analysis_id), 0) FROM analysis")[[1]]
  add[, analysis_id := next_id + seq_len(.N)]
  fields <- dbListFields(con, "analysis")
  for (col in setdiff(fields, names(add))) add[, (col) := NA]
  dbWriteTable(con, "_add_analysis", as.data.frame(add[, fields, with = FALSE]), temporary = TRUE, overwrite = TRUE)
  dbExecute(con, sprintf(
    "INSERT INTO analysis (%s) SELECT %s FROM _add_analysis",
    paste(fields, collapse = ","), paste(fields, collapse = ",")
  ))
  dbExecute(con, "
    INSERT INTO ingest_log
    SELECT analysis_id, accession, contrast_type, 0, TRUE, NULL FROM _add_analysis
  ")
  dbExecute(con, "DROP TABLE _add_analysis")
  logmsg("restored analyses ", nrow(add), " : ", paste(unique(add$accession), collapse = ", "))
}

analysis <- as.data.table(dbGetQuery(con, "
  SELECT analysis_id, module, accession, species, result_kind, contrast_type,
         coalesce(stratum, '') AS stratum, source_file
  FROM analysis
"))
missing_ts <- analysis[module == "Time series" & !file.exists(source_file)]
reload <- analysis[accession %in% ENS_ACCESSIONS & file.exists(source_file)]
reload <- unique(reload, by = "analysis_id")
logmsg("reload ", nrow(reload), " missing time-series files ", nrow(missing_ts))

if (nrow(missing_ts)) {
  ids <- paste(missing_ts$analysis_id, collapse = ",")
  for (table in c("expr", "or_hr", "patient_slope", "ingest_log")) {
    dbExecute(con, sprintf("DELETE FROM %s WHERE analysis_id IN (%s)", table, ids))
  }
  dbExecute(con, sprintf("DELETE FROM analysis WHERE analysis_id IN (%s)", ids))
  logmsg("removed analyses whose files are gone: ", paste(paste(missing_ts$accession, missing_ts$contrast_type, missing_ts$stratum), collapse = " | "))
}

read_genes <- function(row) {
  if (identical(row$result_kind, "limma")) return(limma_genes(row$source_file))
  if (identical(row$result_kind, "slope")) return(slope_genes(row$source_file))
  if (row$result_kind %in% c("OR", "HR")) return(orhr_genes(row$source_file, row$result_kind))
  NULL
}

p_cols_for <- function(kind) {
  if (identical(kind, "slope")) c("slope_p", "slope_fdr") else c("p_value", "fdr")
}

table_for <- function(kind) {
  if (identical(kind, "slope")) "patient_slope" else if (kind %in% c("OR", "HR")) "or_hr" else "expr"
}

insert_rows <- function(table, dt) {
  if (!nrow(dt)) return(0L)
  duckdb::duckdb_register(con, "_tmp_ins", as.data.frame(dt), overwrite = TRUE)
  on.exit(duckdb::duckdb_unregister(con, "_tmp_ins"), add = TRUE)
  dbExecute(con, sprintf("INSERT INTO %s BY NAME SELECT * FROM _tmp_ins", table))
  nrow(dt)
}

n_mapped <- 0L
n_drop <- 0L
n_collapse <- 0L
n_ok <- 0L
n_empty <- 0L
n_fail <- 0L
empty_ids <- integer()

for (i in seq_len(nrow(reload))) {
  row <- reload[i]
  if (i %% 25L == 0L || i == 1L || i == nrow(reload)) {
    logmsg(sprintf("reload %d/%d %s %s", i, nrow(reload), row$accession, row$contrast_type))
  }
  table <- table_for(row$result_kind)
  parsed <- tryCatch(read_genes(row), error = function(e) {
    logmsg("FAIL read ", row$accession, " ", row$source_file, " : ", conditionMessage(e))
    NULL
  })
  if (is.null(parsed)) {
    n_fail <- n_fail + 1L
    next
  }
  cleaned <- apply_symbols(parsed, p_cols_for(row$result_kind))
  n_mapped <- n_mapped + cleaned$n_mapped
  n_drop <- n_drop + cleaned$n_drop
  n_collapse <- n_collapse + cleaned$n_collapse
  dt <- cleaned$dt
  dbExecute(con, sprintf("DELETE FROM %s WHERE analysis_id = %d", table, row$analysis_id))
  if (!nrow(dt)) {
    n_empty <- n_empty + 1L
    empty_ids <- c(empty_ids, row$analysis_id)
    dbExecute(con, sprintf(
      "UPDATE ingest_log SET n_rows = 0, ok = TRUE, error = 'no gene symbols left' WHERE analysis_id = %d",
      row$analysis_id
    ))
    next
  }
  dt[, analysis_id := row$analysis_id]
  keep <- intersect(names(dt), dbListFields(con, table))
  n_add <- insert_rows(table, dt[, keep, with = FALSE])
  dbExecute(con, sprintf(
    "UPDATE ingest_log SET n_rows = %d, ok = TRUE, error = NULL WHERE analysis_id = %d",
    n_add, row$analysis_id
  ))
  n_ok <- n_ok + 1L
}

if (length(empty_ids)) {
  ids <- paste(empty_ids, collapse = ",")
  dbExecute(con, sprintf("DELETE FROM analysis WHERE analysis_id IN (%s)", ids))
  dbExecute(con, sprintf("DELETE FROM ingest_log WHERE analysis_id IN (%s)", ids))
  logmsg("removed empty analyses ", length(empty_ids))
}

id_where <- paste(
  "gene LIKE 'ENSG%' OR gene LIKE 'ENSMUSG%' OR gene LIKE 'ENST%' OR gene LIKE 'ENSMUST%'",
  "OR gene LIKE 'ILMN\\_%' ESCAPE '\\'",
  "OR gene LIKE 'AFFX-%'",
  "OR regexp_matches(gene, '^[0-9]+$')",
  "OR regexp_matches(gene, '^[0-9].*_at$')",
  "OR regexp_matches(gene, '^(NM|NR|XM|XR)_[0-9]')",
  sep = " "
)
purged <- 0L
for (table in c("expr", "or_hr", "patient_slope")) {
  n <- dbExecute(con, sprintf("DELETE FROM %s WHERE %s", table, id_where))
  purged <- purged + n
  logmsg("purged ", table, " ", n)
}

dbExecute(con, "CHECKPOINT")
logmsg(sprintf(
  "done ok=%d empty=%d fail=%d mapped=%d dropped=%d collapsed=%d purged=%d",
  n_ok, n_empty, n_fail, n_mapped, n_drop, n_collapse, purged
))
