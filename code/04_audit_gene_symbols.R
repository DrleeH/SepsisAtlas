#!/usr/bin/env Rscript
# Audit gene_key quality in sepsis_mrna.duckdb versus HGNC/MGI-like org.db symbols.

suppressPackageStartupMessages({
  library(data.table)
  library(DBI)
  library(duckdb)
  library(ggplot2)
  library(org.Hs.eg.db)
  library(org.Mm.eg.db)
  library(AnnotationDbi)
})

DB <- Sys.getenv(
  "SEPSIS_DUCKDB",
  unset = "SET_HAODOC_ROOT/SepsisDB/sepsis_mrna.duckdb"
)
OUT <- Sys.getenv(
  "SEPSIS_SYMBOL_AUDIT_DIR",
  unset = "SET_HAODOC_ROOT/SepsisDB/docs/gene_symbol_audit"
)
dir.create(OUT, recursive = TRUE, showWarnings = FALSE)

logmsg <- function(...) cat(format(Sys.time(), "%H:%M:%S"), "|", ..., "\n")

classify_key <- function(x) {
  x <- as.character(x)
  x[is.na(x)] <- ""
  n <- nchar(x)
  out <- rep("other", length(x))
  out[n == 0L] <- "empty"
  out[grepl("[[:space:]]", x)] <- "has_whitespace"
  out[out == "other" & grepl("[/,;]|///", x)] <- "multi_token"
  out[out == "other" & grepl("(_at$|_st$|^ILMN_|^AFFX|^A_[0-9]+_P|^TC[0-9]+)", x)] <- "probe_id"
  out[out == "other" & grepl("^ENS[A-Z]*[GT][0-9]+", x)] <- "ensembl_id"
  out[out == "other" & grepl("^(NM_|XM_|NR_|XR_|NP_|XP_)[0-9]", x)] <- "refseq_id"
  out[out == "other" & grepl("^(HSA|MMU|RNO)-MIR", x)] <- "mirna_id"
  out[out == "other" & grepl("^[0-9]+$", x)] <- "numeric_id"
  out[out == "other" & grepl("^(LOC|LINC)[0-9]+", x)] <- "loc_linc"
  out[out == "other" & grepl("(RIKEN|^GM[0-9]{4,}|^BC[0-9]{6,}|^AK[0-9]{6,})", x)] <- "clone_or_riken"
  out[out == "other" & grepl("PROTEIN|KINASE|HOMOLOG|PRECURSOR|HYPOTHETICAL|UNCHARACTERIZED|CDNA", x)] <- "description_word"
  out[out == "other" & n > 25L] <- "too_long"
  out[out == "other" & grepl("^[A-Z][A-Z0-9._-]*$", x)] <- "symbol_shaped"
  out
}

org_tables <- function(db, species) {
  logmsg("load", species, "org.db SYMBOL/ALIAS/GENENAME")
  sym <- unique(toupper(AnnotationDbi::keys(db, keytype = "SYMBOL")))
  alias <- AnnotationDbi::select(
    db,
    keys = AnnotationDbi::keys(db, keytype = "ALIAS"),
    columns = c("ALIAS", "SYMBOL"),
    keytype = "ALIAS"
  )
  setDT(alias)
  alias <- alias[!is.na(ALIAS) & nzchar(ALIAS) & !is.na(SYMBOL) & nzchar(SYMBOL)]
  alias[, `:=`(alias_key = toupper(ALIAS), approved = toupper(SYMBOL))]
  alias <- unique(alias, by = "alias_key")
  gnm <- AnnotationDbi::select(
    db,
    keys = AnnotationDbi::keys(db, keytype = "GENENAME"),
    columns = c("GENENAME", "SYMBOL"),
    keytype = "GENENAME"
  )
  setDT(gnm)
  gnm <- gnm[!is.na(GENENAME) & nzchar(GENENAME) & !is.na(SYMBOL) & nzchar(SYMBOL)]
  gnm[, `:=`(name_key = toupper(GENENAME), approved = toupper(SYMBOL))]
  gnm <- unique(gnm, by = "name_key")
  list(symbol = sym, alias = alias, genename = gnm)
}

logmsg("connect", DB)
con <- dbConnect(duckdb::duckdb(), DB, read_only = TRUE)

logmsg("aggregate gene_key x species")
keys <- as.data.table(dbGetQuery(con, "
  SELECT a.species,
         d.gene,
         d.gene_key,
         count(*) AS n_rows,
         count(DISTINCT d.analysis_id) AS n_analyses
  FROM de d
  JOIN analysis a USING (analysis_id)
  GROUP BY 1, 2, 3
"))
logmsg("key rows", nrow(keys), "distinct gene_key", uniqueN(keys$gene_key))

keys[, class := classify_key(gene_key)]
keys[, nchar_key := nchar(gene_key)]

hs <- org_tables(org.Hs.eg.db, "Human")
mm <- org_tables(org.Mm.eg.db, "Mouse")

match_org <- function(dt, org) {
  dt[, approved := NA_character_]
  dt[org$alias, on = .(gene_key = alias_key), alias_approved := i.approved]
  dt[org$genename, on = .(gene_key = name_key), name_approved := i.approved]
  dt[, org_status := fcase(
    gene_key %chin% org$symbol, "approved_symbol",
    !is.na(alias_approved) & nzchar(alias_approved), "alias",
    !is.na(name_approved) & nzchar(name_approved), "gene_name",
    default = "unmatched"
  )]
  dt[, approved := fcase(
    org_status == "approved_symbol", gene_key,
    org_status == "alias", alias_approved,
    org_status == "gene_name", name_approved,
    default = NA_character_
  )]
  dt[, c("alias_approved", "name_approved") := NULL]
  dt
}

hs_keys <- keys[species == "Human"]
mm_keys <- keys[species == "Mouse"]
hs_keys[, approved := NA_character_]
mm_keys[, approved := NA_character_]
hs_keys <- match_org(hs_keys, hs)
mm_keys <- match_org(mm_keys, mm)
keys2 <- rbindlist(list(hs_keys, mm_keys), use.names = TRUE, fill = TRUE)

# If a Human key is also an approved mouse symbol only, leave unmatched for that species.

sum_class <- keys2[, .(
  n_keys = uniqueN(gene_key),
  n_rows = sum(n_rows),
  n_analyses = uniqueN(paste(species, gene_key))
), by = .(species, class)][order(species, -n_rows)]

sum_org <- keys2[, .(
  n_keys = uniqueN(gene_key),
  n_rows = sum(n_rows)
), by = .(species, org_status)][order(species, -n_rows)]

sum_cross <- keys2[, .(
  n_keys = uniqueN(gene_key),
  n_rows = sum(n_rows)
), by = .(species, class, org_status)][order(species, class, org_status)]

space_ex <- keys2[class == "has_whitespace"][order(-n_rows)]
space_top <- head(space_ex, 40)

logmsg("per-analysis dirty fraction")
an_dirty <- as.data.table(dbGetQuery(con, "
  SELECT a.analysis_id, a.accession, a.module_label, a.species, a.sample_type,
         a.contrast, a.source_file,
         count(*) AS n_rows,
         count(DISTINCT d.gene_key) AS n_keys,
         sum(CASE WHEN regexp_matches(d.gene_key, '[[:space:]]') THEN 1 ELSE 0 END) AS n_space_rows,
         count(DISTINCT CASE WHEN regexp_matches(d.gene_key, '[[:space:]]') THEN d.gene_key END) AS n_space_keys
  FROM de d
  JOIN analysis a USING (analysis_id)
  GROUP BY 1,2,3,4,5,6,7
"))
an_dirty[, frac_space_rows := n_space_rows / n_rows]
an_dirty[, frac_space_keys := n_space_keys / n_keys]

seleno <- as.data.table(dbGetQuery(con, "
  SELECT a.species, a.accession, a.module_label, a.contrast, a.source_file,
         d.gene, d.gene_key, d.logFC, d.p_value
  FROM de d
  JOIN analysis a USING (analysis_id)
  WHERE d.gene_key = 'SELENOPROTEIN 15'
  ORDER BY a.species, a.accession
"))

# Peek one original RDS if present
peek <- list()
if (nrow(seleno) && file.exists(seleno$source_file[1])) {
  f <- seleno$source_file[1]
  logmsg("peek RDS", f)
  obj <- tryCatch(readRDS(f), error = function(e) NULL)
  d <- if (is.data.frame(obj)) obj else if (is.list(obj)) {
    hit <- NULL
    for (k in c("table", "topTable", "de", "res", "result")) {
      if (!is.null(obj[[k]]) && is.data.frame(obj[[k]])) {
        hit <- obj[[k]]
        break
      }
    }
    hit
  } else NULL
  if (!is.null(d)) {
    genes <- if ("gene" %in% names(d)) as.character(d$gene) else rownames(d)
    peek$source_file <- f
    peek$n_rows <- nrow(d)
    peek$cols <- paste(names(d), collapse = ", ")
    peek$n_space <- sum(grepl("[[:space:]]", genes), na.rm = TRUE)
    peek$space_examples <- paste(unique(head(genes[grepl("[[:space:]]", genes)], 15)), collapse = " | ")
    peek$seleno_in_file <- any(grepl("SELENOPROTEIN 15", genes, ignore.case = TRUE))
  }
}

# Dataset-level: unique keys vs approved
ds <- keys2[, .(
  n_keys = uniqueN(gene_key),
  n_approved_keys = uniqueN(gene_key[org_status == "approved_symbol"]),
  n_alias_keys = uniqueN(gene_key[org_status == "alias"]),
  n_name_keys = uniqueN(gene_key[org_status == "gene_name"]),
  n_unmatched_keys = uniqueN(gene_key[org_status == "unmatched"]),
  n_space_keys = uniqueN(gene_key[class == "has_whitespace"]),
  n_rows = sum(n_rows),
  n_approved_rows = sum(n_rows[org_status == "approved_symbol"]),
  n_alias_rows = sum(n_rows[org_status == "alias"]),
  n_unmatched_rows = sum(n_rows[org_status == "unmatched"])
), by = species]

fwrite(keys2[, .(species, gene, gene_key, class, org_status, approved, n_rows, n_analyses, nchar_key)],
       file.path(OUT, "gene_key_inventory.csv.gz"))
fwrite(sum_class, file.path(OUT, "summary_by_class.csv"))
fwrite(sum_org, file.path(OUT, "summary_by_org_status.csv"))
fwrite(sum_cross, file.path(OUT, "summary_class_x_org.csv"))
fwrite(space_top, file.path(OUT, "top_whitespace_keys.csv"))
fwrite(an_dirty[order(-frac_space_rows, -n_space_rows)], file.path(OUT, "analysis_whitespace.csv"))
fwrite(seleno, file.path(OUT, "SELENOPROTEIN_15_rows.csv"))
fwrite(ds, file.path(OUT, "species_orgdb_coverage.csv"))

# Compact plots
theme_audit <- theme_classic(base_size = 14) +
  theme(
    axis.text = element_text(size = 14, colour = "black"),
    axis.title = element_text(size = 14, colour = "black"),
    legend.text = element_text(size = 14),
    legend.title = element_text(size = 14),
    legend.position = "right"
  )

p1_dat <- copy(sum_class)
p1_dat[, class := factor(class, levels = rev(unique(class[order(-n_keys)])))]
p1 <- ggplot(p1_dat, aes(x = n_keys / 1000, y = class, fill = species)) +
  geom_col(position = position_dodge(width = 0.8), width = 0.7) +
  scale_fill_manual(values = c(Human = "#C0392B", Mouse = "#2471A3"), name = "Species") +
  labs(x = "Distinct gene_key (thousands)", y = NULL) +
  theme_audit
ggsave(file.path(OUT, "fig_gene_key_class.pdf"), p1, width = 8.2, height = 5.6)

p2_dat <- copy(sum_org)
p2_dat[, org_status := factor(
  org_status,
  levels = c("unmatched", "gene_name", "alias", "approved_symbol")
)]
p2 <- ggplot(p2_dat, aes(x = species, y = n_rows / 1e6, fill = org_status)) +
  geom_col(width = 0.65) +
  scale_fill_manual(
    values = c(
      approved_symbol = "#1B7A4A",
      alias = "#F4A261",
      gene_name = "#E76F51",
      unmatched = "#6C757D"
    ),
    labels = c(
      approved_symbol = "org.db SYMBOL",
      alias = "org.db ALIAS",
      gene_name = "org.db GENENAME",
      unmatched = "Unmatched"
    ),
    name = NULL
  ) +
  labs(x = NULL, y = "DE rows (millions)") +
  theme_audit
ggsave(file.path(OUT, "fig_orgdb_row_coverage.pdf"), p2, width = 7.2, height = 4.8)

# Headline numbers
n_key <- uniqueN(keys2$gene_key)
n_key_hs <- uniqueN(keys2[species == "Human", gene_key])
n_key_mm <- uniqueN(keys2[species == "Mouse", gene_key])
n_space_key <- uniqueN(keys2[class == "has_whitespace", gene_key])
n_space_row <- keys2[class == "has_whitespace", sum(n_rows)]
n_shape <- uniqueN(keys2[class == "symbol_shaped", gene_key])
cov_hs <- ds[species == "Human"]
cov_mm <- ds[species == "Mouse"]

sink(file.path(OUT, "AUDIT_SUMMARY.txt"))
cat("Sepsis Atlas gene_key audit\n")
cat("Date:", format(Sys.time()), "\n")
cat("DuckDB:", DB, "\n\n")
cat("org.Hs.eg.db SYMBOL n =", length(hs$symbol), "\n")
cat("org.Mm.eg.db SYMBOL n =", length(mm$symbol), "\n\n")
cat("distinct gene_key total / Human / Mouse:", n_key, "/", n_key_hs, "/", n_key_mm, "\n")
cat("DE rows total:", format(sum(keys2$n_rows), big.mark = ","), "\n\n")
cat("Whitespace keys / rows:", n_space_key, "/", format(n_space_row, big.mark = ","), "\n")
cat("symbol_shaped keys:", n_shape, "\n\n")
cat("Human coverage (keys): approved", cov_hs$n_approved_keys,
    "alias", cov_hs$n_alias_keys,
    "gene_name", cov_hs$n_name_keys,
    "unmatched", cov_hs$n_unmatched_keys, "\n")
cat("Human coverage (rows): approved", cov_hs$n_approved_rows,
    "alias", cov_hs$n_alias_rows,
    "unmatched", cov_hs$n_unmatched_rows,
    "frac_approved_rows", round(cov_hs$n_approved_rows / cov_hs$n_rows, 4), "\n")
cat("Mouse coverage (keys): approved", cov_mm$n_approved_keys,
    "alias", cov_mm$n_alias_keys,
    "gene_name", cov_mm$n_name_keys,
    "unmatched", cov_mm$n_unmatched_keys, "\n")
cat("Mouse coverage (rows): approved", cov_mm$n_approved_rows,
    "alias", cov_mm$n_alias_rows,
    "unmatched", cov_mm$n_unmatched_rows,
    "frac_approved_rows", round(cov_mm$n_approved_rows / cov_mm$n_rows, 4), "\n\n")
cat("If keep approved SYMBOL only, remaining rows:",
    format(sum(ds$n_approved_rows), big.mark = ","),
    sprintf("(%.1f%%)\n", 100 * sum(ds$n_approved_rows) / sum(ds$n_rows)))
cat("If keep approved + alias remapped, remaining rows:",
    format(sum(ds$n_approved_rows + ds$n_alias_rows), big.mark = ","),
    sprintf("(%.1f%%)\n\n", 100 * sum(ds$n_approved_rows + ds$n_alias_rows) / sum(ds$n_rows)))
cat("Analyses with any whitespace gene_key:", an_dirty[n_space_rows > 0, .N],
    "/", nrow(an_dirty), "\n")
cat("Top 8 analyses by whitespace row fraction:\n")
print(head(an_dirty[n_space_rows > 0][order(-frac_space_rows)], 8)[
  , .(accession, species, module_label, contrast, n_rows, n_space_rows, frac_space_rows)
])
cat("\nSELENOPROTEIN 15: rows", nrow(seleno),
    "accessions", uniqueN(seleno$accession),
    "species", paste(unique(seleno$species), collapse = ","), "\n")
if (nrow(seleno)) {
  cat("Example files:\n")
  print(unique(seleno[, .(species, accession, module_label, source_file)])[1:min(8, .N)])
}
cat("\nHGNC/MGI note: org.*.eg.db SYMBOL is used as a proxy for approved symbol.\n")
cat("True HGNC/MGI dump would be slightly stricter (withdrawn symbols, species mix-ups).\n")
if (length(peek)) {
  cat("\nPeek first SELENOPROTEIN 15 RDS:\n")
  print(peek)
}
cat("\nClass table:\n")
print(sum_class)
cat("\nOrg status:\n")
print(sum_org)
sink()

dbDisconnect(con, shutdown = TRUE)
logmsg("wrote", OUT)
cat(readLines(file.path(OUT, "AUDIT_SUMMARY.txt")), sep = "\n")
