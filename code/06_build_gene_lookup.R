#!/usr/bin/env Rscript
# Two lookup tables for gene search.
# gene_name: approved symbols and aliases for human and mouse.
# ortholog: high-confidence Ensembl Compara one-to-one symbol pairs.
# An alias that is identical, ignoring case, to an approved symbol in the
# same species is omitted, so the official symbol is the only hit.
# A name that still points at more than one approved symbol is kept and
# marked ambiguous.

suppressPackageStartupMessages({
  library(data.table)
  library(DBI)
  library(duckdb)
  library(AnnotationDbi)
  library(org.Hs.eg.db)
  library(org.Mm.eg.db)
})

ROOT <- Sys.getenv("HAODOC_ROOT", unset = "SET_HAODOC_ROOT")
OUT_DIR <- file.path(ROOT, "SepsisDB/data/gene_lookup")
RAW <- file.path(OUT_DIR, "raw/compara_hs_mm_e115.tsv")
DB <- file.path(ROOT, "SepsisDB/sepsis_expr_offline.duckdb")
dir.create(OUT_DIR, recursive = TRUE, showWarnings = FALSE)

SOURCE_NAME <- "org.Hs.eg.db"
SOURCE_MOUSE <- "org.Mm.eg.db"
COMPARA_SOURCE <- "Ensembl Compara release 115; sep2025 archive BioMart; ortholog_one2one; high confidence"

logmsg <- function(...) cat(format(Sys.time(), "%H:%M:%S"), "|", paste0(...), "\n")

clean_name <- function(x) {
  x <- as.character(x)
  x[is.na(x)] <- ""
  x <- trimws(x)
  x[!nzchar(x) | x %in% c("-", "NA", "null")] <- NA_character_
  x
}

symbol_table <- function(db, species, source) {
  sym <- AnnotationDbi::keys(db, keytype = "SYMBOL")
  al <- as.data.table(AnnotationDbi::select(
    db, keys = sym, columns = c("SYMBOL", "ALIAS", "ENSEMBL"), keytype = "SYMBOL"
  ))
  al[, SYMBOL := clean_name(SYMBOL)]
  al[, ALIAS := clean_name(ALIAS)]
  al[, ENSEMBL := clean_name(ENSEMBL)]
  al <- al[!is.na(SYMBOL)]

  sym_rows <- unique(al[, .(
    species = species,
    name = SYMBOL,
    approved_symbol = SYMBOL,
    name_type = "symbol",
    source = source
  )])
  al_rows <- unique(al[!is.na(ALIAS), .(
    species = species,
    name = ALIAS,
    approved_symbol = SYMBOL,
    name_type = "alias",
    source = source
  )])
  al_rows <- al_rows[toupper(name) != toupper(approved_symbol)]
  official <- unique(toupper(sym_rows$name))
  al_rows <- al_rows[!toupper(name) %in% official]

  out <- rbind(sym_rows, al_rows)
  out[, name_key := toupper(name)]
  nmap <- out[, .(n_approved = uniqueN(approved_symbol)), by = .(species, name_key)]
  out <- nmap[out, on = c("species", "name_key")]
  out[, ambiguous := n_approved > 1L]
  setcolorder(out, c(
    "species", "name", "name_key", "approved_symbol", "name_type",
    "ambiguous", "n_approved", "source"
  ))
  ens <- unique(al[!is.na(ENSEMBL), .(ensembl = ENSEMBL, approved_symbol = SYMBOL)])
  ens_n <- ens[, .(n_sym = uniqueN(approved_symbol)), by = ensembl]
  ens <- ens_n[ens, on = "ensembl"][n_sym == 1L, .(ensembl, approved_symbol)]
  list(names = out, ensembl = ens)
}

logmsg("building gene-name tables from ", packageVersion("org.Hs.eg.db"), " and ", packageVersion("org.Mm.eg.db"))
hs <- symbol_table(org.Hs.eg.db, "Human", paste0("org.Hs.eg.db ", packageVersion("org.Hs.eg.db")))
mm <- symbol_table(org.Mm.eg.db, "Mouse", paste0("org.Mm.eg.db ", packageVersion("org.Mm.eg.db")))
gene_name <- rbind(hs$names, mm$names)
setorder(gene_name, species, name_type, name_key, approved_symbol)

if (!file.exists(RAW) || file.info(RAW)$size < 1000) {
  stop("Compara download is missing: ", RAW)
}
raw <- fread(RAW, sep = "\t", quote = "", na.strings = c("", "NA"))
setnames(raw, c(
  "human_ensembl", "human_name", "mouse_ensembl", "mouse_name",
  "homology_type", "confidence"
))
raw[, human_ensembl := clean_name(human_ensembl)]
raw[, mouse_ensembl := clean_name(mouse_ensembl)]
raw[, human_name := clean_name(human_name)]
raw[, mouse_name := clean_name(mouse_name)]
raw[, homology_type := clean_name(homology_type)]
raw[, confidence := as.integer(confidence)]
logmsg("Compara rows downloaded: ", nrow(raw))

one <- raw[
  homology_type == "ortholog_one2one" & confidence == 1L &
    !is.na(human_ensembl) & !is.na(mouse_ensembl)
]
one <- unique(one, by = c("human_ensembl", "mouse_ensembl"))
logmsg("high-confidence one-to-one Ensembl pairs: ", nrow(one))

map_symbol <- function(ids, ensembl_map, fallback) {
  m <- ensembl_map[data.table(ensembl = ids), on = "ensembl", approved_symbol]
  ifelse(!is.na(m), m, fallback)
}
one[, human_symbol := map_symbol(human_ensembl, hs$ensembl, human_name)]
one[, mouse_symbol := map_symbol(mouse_ensembl, mm$ensembl, mouse_name)]
one <- one[!is.na(human_symbol) & !is.na(mouse_symbol)]

# Prefer the org.db symbol. If several Ensembl genes collapse onto the same
# symbol pair, keep one. Pairs that are no longer one-to-one at symbol level
# are removed.
one <- unique(one, by = c("human_symbol", "mouse_symbol", "human_ensembl", "mouse_ensembl"))
one[, n_mouse := uniqueN(mouse_symbol), by = human_symbol]
one[, n_human := uniqueN(human_symbol), by = mouse_symbol]
dropped <- one[n_mouse > 1L | n_human > 1L]
one <- one[n_mouse == 1L & n_human == 1L]
one <- unique(one, by = c("human_symbol", "mouse_symbol"))

ortholog <- one[, .(
  human_symbol, mouse_symbol, human_ensembl, mouse_ensembl,
  homology_type, high_confidence = confidence,
  source = COMPARA_SOURCE
)]
setorder(ortholog, human_symbol)

# Make every ortholog symbol searchable, including Ensembl names absent from org.db.
extra_names <- function(symbols, species, present) {
  need <- setdiff(unique(symbols), present)
  if (!length(need)) return(gene_name[0])
  data.table(
    species = species,
    name = need,
    name_key = toupper(need),
    approved_symbol = need,
    name_type = "symbol",
    ambiguous = FALSE,
    n_approved = 1L,
    source = COMPARA_SOURCE
  )
}
have_h <- gene_name[species == "Human" & name_type == "symbol", unique(approved_symbol)]
have_m <- gene_name[species == "Mouse" & name_type == "symbol", unique(approved_symbol)]
gene_name <- rbind(
  gene_name,
  extra_names(ortholog$human_symbol, "Human", have_h),
  extra_names(ortholog$mouse_symbol, "Mouse", have_m)
)

fwrite(gene_name, file.path(OUT_DIR, "gene_name.csv"))
fwrite(ortholog, file.path(OUT_DIR, "ortholog.csv"))

logmsg("gene_name rows: ", nrow(gene_name),
       " | human symbols ", gene_name[species == "Human" & name_type == "symbol", .N],
       " aliases ", gene_name[species == "Human" & name_type == "alias", .N],
       " | mouse symbols ", gene_name[species == "Mouse" & name_type == "symbol", .N],
       " aliases ", gene_name[species == "Mouse" & name_type == "alias", .N])
logmsg("ambiguous name rows: ", gene_name[ambiguous == TRUE, .N])
logmsg("ortholog pairs: ", nrow(ortholog),
       " | symbol pairs dropped because they were not 1:1: ",
       uniqueN(dropped$human_symbol))
logmsg("TP53 pair: ", paste(ortholog[human_symbol == "TP53", mouse_symbol], collapse = ","))

con <- dbConnect(duckdb(), DB)
on.exit(dbDisconnect(con, shutdown = TRUE), add = TRUE)
dbWriteTable(con, "gene_name", as.data.frame(gene_name), overwrite = TRUE)
dbWriteTable(con, "ortholog", as.data.frame(ortholog), overwrite = TRUE)
invisible(dbExecute(con, "CREATE INDEX IF NOT EXISTS idx_gene_name_key ON gene_name(name_key)"))
invisible(dbExecute(con, "CREATE INDEX IF NOT EXISTS idx_ortholog_human ON ortholog(human_symbol)"))
invisible(dbExecute(con, "CREATE INDEX IF NOT EXISTS idx_ortholog_mouse ON ortholog(mouse_symbol)"))
logmsg("wrote tables into ", DB)
