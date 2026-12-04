#!/usr/bin/env Rscript
# One row per human or mouse Entrez gene: official symbol, name, type, aliases.

suppressPackageStartupMessages({
  library(AnnotationDbi)
  library(org.Hs.eg.db)
  library(org.Mm.eg.db)
  library(data.table)
})

out <- file.path("data", "gene_catalog_hs_mm.tsv")

one_species <- function(db, species) {
  id <- keys(db, keytype = "ENTREZID")
  dt <- as.data.table(AnnotationDbi::select(
    db, id, c("SYMBOL", "GENENAME", "GENETYPE", "ALIAS"), "ENTREZID"
  ))
  dt <- dt[!is.na(SYMBOL) & SYMBOL != ""]
  dt[, alias := fifelse(is.na(ALIAS) | toupper(ALIAS) == toupper(SYMBOL), "", ALIAS)]
  dt[, GENENAME := fifelse(is.na(GENENAME), "", GENENAME)]
  dt[, GENETYPE := fifelse(is.na(GENETYPE), "", GENETYPE)]
  out_dt <- dt[, .(
    genename = GENENAME[1],
    genetype = GENETYPE[1],
    aliases = paste(head(unique(alias[alias != ""]), 12), collapse = "|")
  ), by = .(entrez = ENTREZID, symbol = SYMBOL)]
  out_dt[, species := species]
  out_dt[, .(species, entrez, symbol, genename, genetype, aliases)]
}

hs <- one_species(org.Hs.eg.db, "human")
mm <- one_species(org.Mm.eg.db, "mouse")
fwrite(rbind(hs, mm), out, sep = "\t", quote = FALSE)
message("wrote ", nrow(hs) + nrow(mm), " genes to ", out)
