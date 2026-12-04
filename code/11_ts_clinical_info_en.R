#!/usr/bin/env Rscript
# English clinical-info table for longitudinal series.
# One row per series. logFC, P and FDR stay out: they belong to each gene.

suppressPackageStartupMessages({
  library(readxl)
  library(data.table)
  library(openxlsx)
})

src <- "SET_SEPSIS_WAREHOUSE/脓毒症_GEO_纳入排除与数据清单/results/按模块差异表达解释_含建模条件_20261012.xlsx"
out_dir <- "SET_HAODOC_ROOT/SepsisDB/data/clinical_info"
dir.create(out_dir, recursive = TRUE, showWarnings = FALSE)

zh <- function(...) c(...)

type_map <- zh(
  "组织" = "Tissue",
  "细胞" = "Cell",
  "血液" = "Blood"
)

sample_map <- zh(
  "PBMC" = "PBMC",
  "中性粒细胞" = "Neutrophils",
  "人肺微血管内皮细胞(HMEC)" = "HMEC",
  "全血" = "Whole blood",
  "外周血" = "Peripheral blood",
  "外周血单核细胞与骨髓细胞(PBMC及BM scRNA-seq)" = "PBMC and bone marrow",
  "小肠" = "Small intestine",
  "心" = "Heart",
  "淋巴结" = "Lymph node",
  "白细胞" = "Leukocytes",
  "皮肤" = "Skin",
  "结肠" = "Colon",
  "肝" = "Liver",
  "肺" = "Lung",
  "肾" = "Kidney",
  "胸腺" = "Thymus",
  "脑" = "Brain",
  "脾" = "Spleen",
  "骨髓" = "Bone marrow",
  "骨髓来源巨噬细胞（BMDM）" = "BMDM",
  "骨髓细胞" = "Bone marrow cells"
)

cell_map <- zh(
  "PBMC" = "PBMC",
  "中性粒细胞" = "Neutrophils",
  "全血" = "Whole blood",
  "内皮细胞" = "Endothelial cells",
  "单核细胞" = "Monocytes",
  "巨噬细胞" = "Macrophages",
  "白细胞" = "Leukocytes"
)

pheno_map <- zh(
  "内毒素血症" = "Endotoxemia",
  "细菌性腹腔感染" = "Bacterial peritoneal infection",
  "脓毒性休克" = "Septic shock",
  "脓毒性休克/心源性休克" = "Septic shock or cardiogenic shock",
  "脓毒症" = "Sepsis",
  "脓毒症（肺部感染）" = "Sepsis (pulmonary infection)",
  "脓毒症（腹腔感染）" = "Sepsis (abdominal infection)",
  "脓毒症心功能障碍" = "Sepsis with cardiac dysfunction"
)

group_map <- zh(
  "Abdominal=103" = "Abdominal infection",
  "AJ=25" = "A/J",
  "all" = "",
  "Blood=11" = "Blood",
  "C57BL6J=25" = "C57BL/6J",
  "CLP=16" = "CLP",
  "Control=12; LPS=12" = "LPS versus control",
  "CS=16" = "CS",
  "dose10=15" = "10 ng/mL",
  "dose100=14" = "100 ng/mL",
  "dose1000=15" = "1000 ng/mL",
  "Dusp1_KO=9" = "Dusp1 knockout",
  "Ecoli=124" = "E. coli",
  "endotoxemia=16" = "Endotoxemia",
  "endotoxemia=30" = "Endotoxemia",
  "Liver=11" = "Liver",
  "LPS=20" = "LPS",
  "LPS=27" = "LPS",
  "LPS=28" = "LPS",
  "LPS=41" = "LPS",
  "Lung=11" = "Lung",
  "NonSurvivor=31" = "Non-survivors",
  "NonSurvivor=31; Survivor=96" = "Survivors vs non-survivors",
  "NonSurvivor=34" = "Non-survivors",
  "Old=21" = "Old",
  "placebo=41" = "Placebo",
  "Pulmonary=161" = "Pulmonary infection",
  "Saureus=147" = "S. aureus",
  "SEPSIS=21" = "Sepsis",
  "Sepsis=51" = "Sepsis",
  "Sepsis=57" = "Sepsis",
  "SepticShock=72" = "Septic shock",
  "Spleen=11" = "Spleen",
  "Survivor=68" = "Survivors",
  "Survivor=96" = "Survivors",
  "WT=9" = "Wild type",
  "Young=20" = "Young"
)

match_group_map <- zh(
  "Abdominal infection" = "abdominal",
  "Pulmonary infection" = "pulmonary",
  "Non-survivors" = "nonsurvivor",
  "Survivors" = "survivor",
  "Survivors vs non-survivors" = "interaction",
  "Wild type" = "wild type",
  "Dusp1 knockout" = "dusp1",
  "A/J" = "a/j",
  "C57BL/6J" = "c57bl",
  "Old" = "old",
  "Young" = "young",
  "CLP" = "clp",
  "CS" = "cs",
  "10 ng/mL" = "dose10",
  "100 ng/mL" = "dose100",
  "1000 ng/mL" = "dose1000",
  "E. coli" = "ecoli",
  "S. aureus" = "saureus"
)

match_sample_map <- zh(
  "Whole blood" = "blood",
  "Peripheral blood" = "peripheral blood",
  "PBMC" = "pbmc",
  "Neutrophils" = "neutrophil",
  "HMEC" = "hmec",
  "PBMC and bone marrow" = "pbmc",
  "Small intestine" = "small intestine",
  "Heart" = "heart",
  "Lymph node" = "lymph node",
  "Leukocytes" = "leukocyte",
  "Skin" = "skin",
  "Colon" = "colon",
  "Liver" = "liver",
  "Lung" = "lung",
  "Kidney" = "kidney",
  "Thymus" = "thymus",
  "Brain" = "brain",
  "Spleen" = "spleen",
  "Bone marrow" = "bone marrow",
  "BMDM" = "bmdm",
  "Bone marrow cells" = "bone marrow"
)

has_zh <- function(x) {
  !is.na(x) & grepl("\\p{Han}", x, perl = TRUE)
}

blank <- function(x) {
  x <- trimws(as.character(x))
  x[is.na(x) | !nzchar(x) | x %in% c("NA", "未注明")] <- NA_character_
  x
}

translate <- function(x, map, field) {
  raw <- blank(x)
  out <- raw
  hit <- !is.na(raw) & raw %in% names(map)
  out[hit] <- unname(map[raw[hit]])
  miss <- !is.na(raw) & !hit
  if (any(miss)) {
    stop(field, " unmapped: ", paste(unique(raw[miss]), collapse = " | "))
  }
  bad <- !is.na(out) & has_zh(out)
  if (any(bad)) {
    stop(field, " untranslated: ", paste(unique(raw[bad]), collapse = " | "))
  }
  out
}

hour_named <- c(
  "S.aureus，1e7 CFU/g，腹腔（C57BL/6J）",
  "LPS，10 ng/mL，体外，时间序列",
  "LPS，12 mg/kg，腹腔，时间序列",
  "E.coli，腹腔，时间序列",
  "S.aureus Sanger476，1e7 CFU/g，腹腔，时间序列"
)
mixed_day_named <- c(
  "CLP 时间序列（Old）",
  "CLP 时间序列（Young）",
  "CLP 时间序列（YNG）",
  "CS 时间序列（YNG）"
)

time_unit <- function(condition) {
  if (condition %in% hour_named) return("hour")
  if (condition %in% mixed_day_named) return("mixed-day")
  if (grepl("6个月", condition)) return("mixed")
  if (grepl("2h、1d", condition)) return("mixed-day")
  if (grepl("小时|[0-9]h", condition)) return("hour")
  if (grepl("天|[0-9]d", condition)) return("day")
  NA_character_
}

fmt_one <- function(v, unit) {
  if (unit == "mixed") {
    if (abs(v - 4) < 1e-6) return("day 4")
    if (abs(v - 14) < 1e-6) return("day 14")
    if (abs(v - 180) < 1e-6) return("6 months")
  }
  if (unit %in% c("mixed-day", "day") && abs(v - 0.0833333333333333) < 0.01) {
    return(if (unit == "mixed-day") "2 h" else "2 h")
  }
  if (unit == "mixed-day" && abs(v - round(v)) < 1e-6 && round(v) > 0) {
    return(paste0(as.integer(round(v)), " d"))
  }
  if (abs(v - round(v)) < 1e-6) return(as.character(as.integer(round(v))))
  sub("0+$", "", sprintf("%.3f", v))
}

join_times <- function(labs, unit) {
  labs <- labs[nzchar(labs)]
  if (!length(labs)) return(NA_character_)
  body <- if (length(labs) == 1L) {
    labs
  } else if (length(labs) == 2L) {
    paste(labs, collapse = " and ")
  } else {
    paste0(paste(labs[-length(labs)], collapse = ", "), " and ", labs[length(labs)])
  }
  if (unit == "hour") body <- paste0(body, " h")
  else if (unit == "day") body <- paste0("days ", body)
  paste0(toupper(substr(body, 1, 1)), substr(body, 2, nchar(body)))
}

raw <- as.data.table(read_excel(src, sheet = "时间序列"))
stopifnot(nrow(raw) == 53L)

sample_en <- translate(raw$具体样本, sample_map, "sample")
type_en <- translate(raw$样本类型, type_map, "sample type")
cell_en <- translate(raw$细胞类型, cell_map, "cell")
pheno_en <- translate(raw$临床表型, pheno_map, "phenotype")
group_en <- translate(raw$分析分组, group_map, "group")
group_en[is.na(group_en)] <- ""

units <- vapply(raw$建模条件, time_unit, "")
if (any(is.na(units) | !nzchar(units))) {
  stop("time unit unmapped: ", paste(unique(raw$建模条件[is.na(units) | !nzchar(units)]), collapse = " | "))
}
max_time <- vapply(raw$时间点, function(x) {
  nums <- as.numeric(strsplit(as.character(x), ",", fixed = TRUE)[[1]])
  if (!any(is.finite(nums))) return(NA_real_)
  max(nums[is.finite(nums)])
}, 0)
# A "0 to 5 days" label can still store the sampled times in hours (0, 6, ..., 120).
units[units == "day" & max_time >= 48] <- "hour"

time_label <- vapply(seq_len(nrow(raw)), function(i) {
  nums <- as.numeric(strsplit(as.character(raw$时间点[i]), ",", fixed = TRUE)[[1]])
  nums <- nums[is.finite(nums)]
  labs <- vapply(nums, fmt_one, "", unit = units[i])
  join_times(labs, units[i])
}, "")
if (any(!nzchar(time_label) | has_zh(time_label))) stop("time label failed")

time_values <- vapply(raw$时间点, function(x) {
  nums <- as.numeric(strsplit(as.character(x), ",", fixed = TRUE)[[1]])
  nums <- nums[is.finite(nums)]
  paste(format(signif(nums, 6), trim = TRUE, scientific = FALSE), collapse = ",")
}, "")

raw[, sample_en := sample_en]
raw[, group_en := group_en]
raw[, series := ""]
raw[, match_group := ""]
for (gse in unique(raw$数据集ID)) {
  idx <- which(raw$数据集ID == gse)
  samples <- unique(raw$sample_en[idx])
  groups <- unique(raw$group_en[idx])
  groups <- groups[nzchar(groups)]
  if (length(samples) > 1L) {
    raw$series[idx] <- raw$sample_en[idx]
  } else if (length(groups) > 1L) {
    raw$series[idx] <- raw$group_en[idx]
    raw$match_group[idx] <- ifelse(
      raw$group_en[idx] %in% names(match_group_map),
      unname(match_group_map[raw$group_en[idx]]),
      ""
    )
  } else {
    raw$series[idx] <- raw$sample_en[idx]
  }
}
stopifnot(!any(!nzchar(raw$series)))

phrase <- function(x) {
  x <- as.character(x)
  first <- sub("[, ].*", "", x)
  keep <- first == toupper(first) & grepl("[A-Z]", first)
  ifelse(keep, x, paste0(tolower(substr(x, 1, 1)), substr(x, 2, nchar(x))))
}

model_map <- zh(
  "LPS，10 ng，体外，4h、8h和24h" = "LPS, 10 ng, in vitro",
  "临床采样，0h、1h和3h" = "Clinical sampling",
  "志愿者LPS，placebo，静脉，0h至24h" = "Volunteer LPS, placebo, intravenous",
  "临床采样，脓毒性休克，16h、48h和168h" = "Clinical sampling, septic shock",
  "临床采样，脓毒症，第4天、第14天和6个月" = "Clinical sampling, sepsis",
  "临床采样，第0、1、7、28天" = "Clinical sampling",
  "临床采样，存活，第1至5天" = "Clinical sampling, survivors",
  "临床采样，死亡，第1至5天" = "Clinical sampling, non-survivors",
  "LPS，10 ng/mL，体外，野生型，0h、1h和4h" = "LPS, 10 ng/mL, in vitro, wild type",
  "LPS，10 ng/mL，体外，Dusp1敲除，0h、1h和4h" = "LPS, 10 ng/mL, in vitro, Dusp1 knockout",
  "临床采样，存活，第1至3天" = "Clinical sampling, survivors",
  "临床采样，死亡，第1至3天" = "Clinical sampling, non-survivors",
  "LPS，2e-06 mg/kg，静脉，0h、2h、4h、6h和24h" = "LPS, 2e-06 mg/kg, intravenous",
  "LPS，2e-06 mg/kg，静脉，0h、2h、4h和6h" = "LPS, 2e-06 mg/kg, intravenous",
  "S.aureus，A/J，腹腔，0至12h" = "S. aureus, A/J, intraperitoneal",
  "S.aureus，1e7 CFU/g，腹腔（C57BL/6J）" = "S. aureus, 1e7 CFU/g, intraperitoneal, C57BL/6J",
  "CLP，25G贯穿穿刺，2h、1d和3d" = "CLP, 25G through-and-through puncture",
  "ExPEC，剂量未注明，腹腔，3h、6h和12h" = "ExPEC, dose not stated, intraperitoneal",
  "志愿者LPS，剂量未注明，静脉，0h至168h" = "Volunteer LPS, dose not stated, intravenous",
  "poly(I:C)+LPS，剂量未注明，途径未注明，0h、4h和14h" = "poly(I:C) plus LPS, dose not stated, route not stated",
  "CLP，0至6d" = "CLP",
  "临床采样，第1、2、5天" = "Clinical sampling",
  "粪腹膜炎，0h、6h和24h" = "Fecal peritonitis",
  "临床采样，第1天和第3天" = "Clinical sampling",
  "临床采样，0h、24h和48h" = "Clinical sampling",
  "CLP 时间序列（Old）" = "CLP time series, old",
  "CLP 时间序列（Young）" = "CLP time series, young",
  "CLP 时间序列（YNG）" = "CLP time series, young",
  "CS 时间序列（YNG）" = "CS time series, young",
  "LPS，10 ng/mL，体外，时间序列" = "LPS, 10 ng/mL, in vitro",
  "LPS，12 mg/kg，腹腔，时间序列" = "LPS, 12 mg/kg, intraperitoneal",
  "E.coli，腹腔，时间序列" = "E. coli, intraperitoneal",
  "S.aureus Sanger476，1e7 CFU/g，腹腔，时间序列" = "S. aureus Sanger476, 1e7 CFU/g, intraperitoneal",
  "LPS，剂量未注明，途径未注明，0至5天" = "LPS, dose not stated, route not stated",
  "临床采样，存活vs死亡时间交互，第1至5天" = "Clinical sampling, survivors versus non-survivors"
)
model_key <- trimws(as.character(raw$建模条件))
model_en <- unname(model_map[model_key])
if (any(is.na(model_en) | !nzchar(model_en))) {
  stop("model unmapped: ", paste(unique(model_key[is.na(model_en) | !nzchar(model_en)]), collapse = " | "))
}
time_mid <- time_label
time_mid <- sub("^Days ", "days ", time_mid)
time_mid <- sub("^Day ", "day ", time_mid)
n_samp <- as.integer(raw$时序样本数)
n_ind <- as.integer(raw$时序个体数)
if (any(is.na(n_samp) | n_samp < 1L)) stop("time-series sample count missing")
if (any(is.na(n_ind) | n_ind < 1L)) stop("time-series individual count missing")
group_name <- c(
  Control = "control", LPS = "LPS", Survivor = "survivors", NonSurvivor = "non-survivors",
  placebo = "placebo", SepticShock = "septic shock", SEPSIS = "sepsis", Sepsis = "sepsis",
  WT = "wild type", Dusp1_KO = "Dusp1 knockout", endotoxemia = "endotoxemia",
  AJ = "A/J", C57BL6J = "C57BL/6J", CLP = "CLP", CS = "CS", Old = "old", Young = "young",
  dose10 = "10 ng/mL", dose100 = "100 ng/mL", dose1000 = "1000 ng/mL",
  Ecoli = "E. coli", Saureus = "S. aureus", Abdominal = "abdominal infection",
  Pulmonary = "pulmonary infection", Blood = "blood", Liver = "liver", Lung = "lung", Spleen = "spleen"
)
group_clause <- function(x) {
  x <- trimws(as.character(x))
  if (is.na(x) || !nzchar(x) || x == "all") return("")
  parts <- strsplit(x, ";", fixed = TRUE)[[1]]
  bits <- character()
  for (part in trimws(parts)) {
    kv <- strsplit(part, "=", fixed = TRUE)[[1]]
    if (length(kv) != 2L) next
    token <- trimws(kv[[1]])
    name <- if (token %in% names(group_name)) unname(group_name[[token]]) else token
    n <- suppressWarnings(as.integer(trimws(kv[[2]])))
    if (!nzchar(name) || is.na(n)) next
    bits <- c(bits, paste0(name, " n=", n))
  }
  if (!length(bits)) return("")
  paste0(" (", paste(bits, collapse = " and "), ")")
}
groups <- vapply(raw$分析分组, group_clause, "")
note <- paste0(
  model_en, ", ", n_samp, " samples from ", n_ind, " individuals", groups,
  ", with time points at ", time_mid, "."
)
if (any(has_zh(note) | has_zh(raw$series))) stop("Chinese remains in the note or series")

out <- data.table(
  `GSE ID` = raw$数据集ID,
  Series = raw$series,
  Species = raw$物种,
  `Sample class` = type_en,
  Sample = sample_en,
  `Cell type` = cell_en,
  `Time points` = time_label,
  `Time values` = time_values,
  `Match sample` = unname(match_sample_map[sample_en]),
  `Match group` = raw$match_group,
  Note = note
)
stopifnot(!any(is.na(out$`Match sample`) | !nzchar(out$`Match sample`)))

csv_path <- file.path(out_dir, "ts_clinical_info_en.csv")
xlsx_path <- file.path(out_dir, "ts_clinical_info_en.xlsx")
fwrite(out, csv_path)
wb <- createWorkbook()
addWorksheet(wb, "Time series")
writeData(wb, 1, out)
setColWidths(wb, 1, cols = 1:11, widths = c(14, 28, 12, 16, 28, 22, 36, 28, 18, 16, 88))
freezePane(wb, 1, firstActiveRow = 2)
saveWorkbook(wb, xlsx_path, overwrite = TRUE)

cat("rows", nrow(out), "\n")
cat("gse", uniqueN(out$`GSE ID`), "\n")
cat("series", uniqueN(out$Series), "\n")
cat("wrote", xlsx_path, "\n")
