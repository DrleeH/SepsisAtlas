#!/usr/bin/env Rscript
# English clinical-info table for genetic-perturbation contrasts.
# One row per contrast. logFC, P and FDR stay out: they belong to each gene.

suppressPackageStartupMessages({
  library(readxl)
  library(data.table)
  library(openxlsx)
})

src <- "SET_SEPSIS_WAREHOUSE/脓毒症_GEO_纳入排除与数据清单/results/按模块差异表达解释_含建模条件_20261012.xlsx"
out_dir <- "SET_HAODOC_ROOT/SepsisDB/data/clinical_info"
dir.create(out_dir, recursive = TRUE, showWarnings = FALSE)

zh <- function(...) c(...)

method_map <- zh(
  "敲除" = "knockout",
  "条件性敲除" = "conditional knockout",
  "过表达" = "overexpression",
  "敲低/沉默" = "knockdown",
  "点突变" = "point mutation",
  "敲入+敲除" = "knock-in and knockout"
)

type_map <- zh(
  "组织" = "Tissue",
  "细胞" = "Cell",
  "血液" = "Blood",
  "未注明" = "Unspecified"
)

tissue_map <- zh(
  "大脑皮层" = "Cerebral cortex",
  "小肠" = "Small intestine",
  "心" = "Heart",
  "未注明" = "Unspecified",
  "细胞系" = "Cell line",
  "肝" = "Liver",
  "肺" = "Lung",
  "肾" = "Kidney",
  "脑" = "Brain",
  "脾" = "Spleen",
  "腹腔" = "Peritoneum",
  "腹膜" = "Peritoneum",
  "血液" = "Blood",
  "骨" = "Bone",
  "骨骼肌" = "Skeletal muscle",
  "骨髓" = "Bone marrow"
)

cell_map <- zh(
  "T细胞" = "T cells",
  "上皮细胞" = "Epithelial cells",
  "中性粒细胞" = "Neutrophils",
  "内皮细胞" = "Endothelial cells",
  "单核细胞" = "Monocytes",
  "巨噬细胞" = "Macrophages",
  "星形胶质细胞" = "Astrocytes",
  "肥大细胞" = "Mast cells",
  "骨髓来源巨噬细胞" = "Bone marrow-derived macrophages"
)

detail_map <- zh(
  "AT2细胞(肺泡上皮II型细胞)" = "AT2 cells",
  "BEAS-2B" = "BEAS-2B",
  "BMDM" = "BMDM",
  "CD4 T细胞" = "CD4 T cells",
  "FACS分选的腹腔细胞 CD11b+F4/80- 与 CD11b+F4/80+" = "FACS-sorted peritoneal cells, CD11b+F4/80- and CD11b+F4/80+",
  "HUVEC" = "HUVEC",
  "Raw264.7" = "Raw264.7",
  "RAW264.7" = "RAW264.7",
  "THP-1" = "THP-1",
  "中性粒细胞" = "Neutrophils",
  "全肾" = "Whole kidney",
  "全血" = "Whole blood",
  "大脑半球" = "Cerebral hemisphere",
  "大脑皮层" = "Cerebral cortex",
  "小肠" = "Small intestine",
  "巨噬细胞" = "Macrophages",
  "心" = "Heart",
  "感染胫骨" = "Infected tibia",
  "星形胶质细胞" = "Astrocytes",
  "未注明" = "Unspecified",
  "海马" = "Hippocampus",
  "肝" = "Liver",
  "肥大细胞" = "Mast cells",
  "肺" = "Lung",
  "肺上皮细胞" = "Lung epithelial cells",
  "肾" = "Kidney",
  "肾内皮" = "Kidney endothelium",
  "脑内皮细胞" = "Brain endothelial cells",
  "脾" = "Spleen",
  "脾中性粒细胞" = "Splenic neutrophils",
  "腹腔巨噬细胞" = "Peritoneal macrophages",
  "骨骼肌" = "Skeletal muscle",
  "骨髓" = "Bone marrow",
  "骨髓来源巨噬细胞（BMDM）" = "BMDM"
)

case_phrase <- zh(
  "Adap基因敲除脓毒症" = "ADAP knockout sepsis",
  "ADAP敲除LPS刺激" = "ADAP knockout with LPS",
  "Adrb2敲除且LPS" = "Adrb2 knockout plus LPS",
  "Adrb2敲除且去甲肾上腺素联合LPS" = "Adrb2 knockout plus norepinephrine and LPS",
  "Apt2敲除BMDM经LPS" = "Apt2-knockout BMDM treated with LPS",
  "Atg7骨骼肌特异性敲除，CLP术后6天" = "skeletal-muscle-specific Atg7 knockout, day 6 after CLP",
  "Btk基因敲除" = "Btk knockout",
  "B细胞特异性IL-10敲除，LPS诱导肺损伤" = "B-cell-specific IL-10 knockout in LPS-induced lung injury",
  "cGAS敲除LPS刺激1小时" = "cGAS knockout, LPS for 1 h",
  "CLP术后6小时SF1CreSRBIfl/fl相对肾上腺功能不全" = "SF1-Cre SR-BI fl/fl relative adrenal insufficiency, 6 h after CLP",
  "CLP脓毒症RAGE基因敲除" = "RAGE knockout in CLP sepsis",
  "CLP脓毒症后TLR2敲除CD8 T细胞过继转移" = "adoptive transfer of TLR2-knockout CD8 T cells after CLP sepsis",
  "CRAMP敲除+CLP" = "CRAMP knockout plus CLP",
  "DCLK1敲低+LPS刺激" = "DCLK1 knockdown plus LPS",
  "Dhhc7敲除BMDM经LPS" = "Dhhc7-knockout BMDM treated with LPS",
  "DOCK2基因敲除脓毒症" = "DOCK2 knockout sepsis",
  "Dusp1−/− 单敲，LPS 1 小时" = "Dusp1 single knockout, LPS for 1 h",
  "Dusp1−/− 单敲，LPS 4 小时" = "Dusp1 single knockout, LPS for 4 h",
  "Dusp1−/− 单敲，未刺激" = "Dusp1 single knockout, unstimulated",
  "Ezh2敲除CLP肺" = "Ezh2 knockout, CLP lung",
  "FtHKO CLP" = "FtH knockout plus CLP",
  "FtL髓系特异性敲除LPS处理24小时" = "myeloid-specific FtL knockout, LPS for 24 h",
  "Fto过表达Raw264.7经LPS" = "Fto overexpression in Raw264.7 treated with LPS",
  "Gaplinc敲除BMDM经LPS 200 ng/mL 6小时" = "Gaplinc-knockout BMDM, LPS 200 ng/mL for 6 h",
  "HDAC1cKO_D10" = "HDAC1 conditional knockout, day 10",
  "HDAC1cKO_D4" = "HDAC1 conditional knockout, day 4",
  "HDAC1cKO_D7" = "HDAC1 conditional knockout, day 7",
  "Hnf4a敲除CLP术后" = "Hnf4a knockout after CLP",
  "HSS9敲除LPS刺激6小时" = "HSS9 knockout, LPS for 6 h",
  "IL-27受体敲除且大肠杆菌感染24小时的肝" = "IL-27 receptor knockout, liver 24 h after E. coli infection",
  "IL-27受体敲除且大肠杆菌感染的脾" = "IL-27 receptor knockout, spleen after E. coli infection",
  "IL-36R敲除脓毒症急性肺损伤" = "IL-36R knockout in sepsis-induced acute lung injury",
  "IMD基因敲除脓毒症" = "IMD knockout sepsis",
  "InfectedHDAC1cKO" = "infected HDAC1 conditional knockout",
  "Itk/Btk双基因敲除" = "Itk and Btk double knockout",
  "Itk基因敲除" = "Itk knockout",
  "KO LPS" = "knockout plus LPS",
  "KO_CLP" = "knockout plus CLP",
  "KSRP敲除且LPS处理" = "KSRP knockout treated with LPS",
  "Lcn2敲除 LPS 8小时" = "Lcn2 knockout, LPS for 8 h",
  "LPS_24h_cKO" = "conditional knockout, LPS for 24 h",
  "LPS_6h_cKO" = "conditional knockout, LPS for 6 h",
  "LPS+IFNγ刺激的M1型，MDM2敲低" = "MDM2 knockdown in LPS plus IFN-γ M1 macrophages",
  "LPS刺激5小时HNRNPA2B1敲除" = "HNRNPA2B1 knockout, LPS for 5 h",
  "LPS刺激的FABP7敲减" = "FABP7 knockdown with LPS",
  "LPS刺激的LINC01857沉默BDM" = "LINC01857-silenced blood-derived macrophages with LPS",
  "LPS处理Piezo1髓系敲低" = "myeloid Piezo1 knockdown treated with LPS",
  "LPS处理SOCS3敲除" = "SOCS3 knockout treated with LPS",
  "LPS处理下USP2过表达" = "USP2 overexpression under LPS",
  "LPS攻毒后Casp11基因敲除" = "Casp11 knockout after LPS challenge",
  "LPS攻毒后Casp8/RIPK3双基因敲除" = "Casp8 and RIPK3 double knockout after LPS challenge",
  "LPS脓毒症AAV1-VEGF-C脑池注射治疗组" = "LPS sepsis treated with intracisternal AAV1-VEGF-C",
  "LPS诱导的KIAA1199敲除" = "KIAA1199 knockout after LPS",
  "METTL3敲除, LPS刺激" = "METTL3 knockout with LPS",
  "Mkp1KO Ecoli" = "Mkp1 knockout plus E. coli",
  "Nlrc3敲除且LPS处理" = "Nlrc3 knockout treated with LPS",
  "NOS2−/−，LPS 22小时" = "NOS2 knockout, LPS for 22 h",
  "NOS2−/−，LPS 7小时" = "NOS2 knockout, LPS for 7 h",
  "Notch2敲除且LPS" = "Notch2 knockout plus LPS",
  "p38γ/δ KIKO LPS 30 min" = "p38γ/δ knock-in/knockout, LPS for 30 min",
  "p38γ/δ KIKO LPS 60 min" = "p38γ/δ knock-in/knockout, LPS for 60 min",
  "Pacc1敲除BMDM经大肠杆菌" = "Pacc1-knockout BMDM treated with E. coli",
  "PAO1感染Polg D257A/D257A突变" = "Polg D257A/D257A mutant infected with PAO1",
  "Pim1敲除且LPS处理" = "Pim1 knockout treated with LPS",
  "RelAKO_Sp24h" = "RelA knockout, Sp 24 h",
  "RelAKO_Sp6h" = "RelA knockout, Sp 6 h",
  "RP105基因敲除CLP脓毒症" = "RP105 knockout in CLP sepsis",
  "RP11-284N8.3过表达" = "RP11-284N8.3 overexpression",
  "Salmonella感染的LINC01857沉默BDM" = "LINC01857-silenced blood-derived macrophages infected with Salmonella",
  "Samsn1敲除Raw264.7经大肠杆菌" = "Samsn1-knockout Raw264.7 treated with E. coli",
  "Smad3敲除且LPS处理" = "Smad3 knockout treated with LPS",
  "Stat1敲除且LPS，全肾" = "Stat1 knockout plus LPS, whole kidney",
  "Stat1敲除且LPS，肾内皮" = "Stat1 knockout plus LPS, kidney endothelium",
  "Sufu条件性敲除LPS刺激3小时" = "Sufu conditional knockout, LPS for 3 h",
  "TCRa敲除且感染的脾中性粒细胞" = "infected TCRa-knockout splenic neutrophils",
  "Tgr5敲除，李斯特菌刺激6小时" = "Tgr5 knockout, Listeria for 6 h",
  "TLR2敲除感染S. suis P1/7株" = "TLR2 knockout infected with S. suis P1/7",
  "TLR2敲除感染SC84" = "TLR2 knockout infected with SC84",
  "TLR4-K730R突变，LPS处理6小时" = "TLR4-K730R mutant, LPS for 6 h",
  "TLR4-K810R突变，LPS处理6小时" = "TLR4-K810R mutant, LPS for 6 h",
  "TSPO_KO_CLP" = "TSPO knockout plus CLP",
  "Tspo敲除CLP第17天脾" = "Tspo knockout, spleen on day 17 after CLP",
  "心肌Ppara敲除且LPS" = "cardiomyocyte Ppara knockout plus LPS",
  "白蛋白启动子介导肝细胞Rxra敲除且CLP" = "albumin-promoter hepatocyte Rxra knockout plus CLP",
  "脓毒症 rAAV-IL-27 过表达" = "sepsis with rAAV-IL-27 overexpression",
  "脓毒症MxCre诱导Fth敲除(MxCreFthD/D)肝脏" = "sepsis with MxCre-induced Fth knockout (MxCre Fth D/D), liver",
  "脓毒症心肌病+AAV-GATA4治疗" = "septic cardiomyopathy treated with AAV-GATA4"
)

ctrl_phrase <- zh(
  "Apt2野生型BMDM经LPS" = "wild-type Apt2 BMDM treated with LPS",
  "Atg7f/f同窝对照，CLP术后6天" = "Atg7 fl/fl littermate control, day 6 after CLP",
  "Btk基因敲除" = "Btk knockout",
  "CLP术后6小时SRBIfl/fl对照" = "SR-BI fl/fl control, 6 h after CLP",
  "CLP脓毒症后野生型CD8 T细胞过继转移" = "adoptive transfer of wild-type CD8 T cells after CLP sepsis",
  "CLP脓毒症野生型" = "wild-type CLP sepsis",
  "Dhhc7野生型BMDM经LPS" = "wild-type Dhhc7 BMDM treated with LPS",
  "InfectedWT" = "infected wild type",
  "Itk基因敲除" = "Itk knockout",
  "LPS_24h_ctl" = "control, LPS for 24 h",
  "LPS_6h_ctl" = "control, LPS for 6 h",
  "LPS+IFNγ刺激的M1型，siScramble对照" = "siScramble control in LPS plus IFN-γ M1 macrophages",
  "LPS刺激5小时野生型(loxp/loxp对照)" = "wild type (loxP/loxP), LPS for 5 h",
  "LPS刺激的BDM对照" = "control blood-derived macrophages with LPS",
  "LPS刺激的对照shRNA" = "control shRNA with LPS",
  "LPS处理下空载对照" = "empty-vector control under LPS",
  "LPS处理对照" = "LPS-treated control",
  "LPS急性处理野生型" = "wild type with acute LPS",
  "LPS攻毒后野生型" = "wild type after LPS challenge",
  "LPS脓毒症未治疗组" = "untreated LPS sepsis",
  "LPS诱导的对照(FL)" = "LPS-induced control (FL)",
  "PAO1感染野生型" = "wild type infected with PAO1",
  "Ppara-Flox且LPS" = "Ppara-flox plus LPS",
  "Salmonella感染的BDM对照" = "control blood-derived macrophages infected with Salmonella",
  "Wild-type CLP" = "wild-type CLP",
  "Wild-type Ecoli" = "wild-type E. coli",
  "Wild-type LPS" = "wild-type LPS",
  "WT_CLP" = "wild-type CLP",
  "WT_D10" = "wild type, day 10",
  "WT_D4" = "wild type, day 4",
  "WT_D7" = "wild type, day 7",
  "WT_Sp24h" = "wild type, Sp 24 h",
  "WT_Sp6h" = "wild type, Sp 6 h",
  "对照" = "control",
  "对照Raw264.7经LPS" = "control Raw264.7 treated with LPS",
  "对照shRNA+LPS刺激" = "control shRNA plus LPS",
  "脓毒症 rAAV-GFP 对照" = "sepsis with rAAV-GFP control",
  "脓毒症Fth基因flox对照(Fthlox/lox)肝脏" = "sepsis, Fth flox control (Fth lox/lox), liver",
  "脓毒症心肌病(CLP模型)" = "septic cardiomyopathy (CLP)",
  "野生型" = "wild type",
  "野生型 LPS 30 min" = "wild type, LPS for 30 min",
  "野生型 LPS 60 min" = "wild type, LPS for 60 min",
  "野生型 LPS 8小时" = "wild type, LPS for 8 h",
  "野生型, LPS刺激" = "wild type with LPS",
  "野生型，LPS 1 小时" = "wild type, LPS for 1 h",
  "野生型，LPS 22小时" = "wild type, LPS for 22 h",
  "野生型，LPS 4 小时" = "wild type, LPS for 4 h",
  "野生型，LPS 7小时" = "wild type, LPS for 7 h",
  "野生型，LPS处理6小时" = "wild type, LPS for 6 h",
  "野生型，LPS诱导肺损伤" = "wild type, LPS-induced lung injury",
  "野生型，未刺激" = "wild type, unstimulated",
  "野生型，李斯特菌刺激6小时" = "wild type, Listeria for 6 h",
  "野生型+CLP" = "wild type plus CLP",
  "野生型BMDM经LPS" = "wild-type BMDM treated with LPS",
  "野生型BMDM经LPS 200 ng/mL 6小时" = "wild-type BMDM, LPS 200 ng/mL for 6 h",
  "野生型BMDM经大肠杆菌" = "wild-type BMDM treated with E. coli",
  "野生型CLP" = "wild-type CLP",
  "野生型CLP术后" = "wild type after CLP",
  "野生型CLP第17天脾" = "wild type, spleen on day 17 after CLP",
  "野生型CLP肺" = "wild-type CLP lung",
  "野生型CLP脓毒症" = "wild-type CLP sepsis",
  "野生型LPS刺激" = "wild type with LPS",
  "野生型LPS刺激1小时" = "wild type, LPS for 1 h",
  "野生型LPS刺激3小时" = "wild type, LPS for 3 h",
  "野生型LPS刺激6小时" = "wild type, LPS for 6 h",
  "野生型LPS处理24小时" = "wild type, LPS for 24 h",
  "野生型Raw264.7经大肠杆菌" = "wild-type Raw264.7 treated with E. coli",
  "野生型且LPS" = "wild type plus LPS",
  "野生型且LPS，全肾" = "wild type plus LPS, whole kidney",
  "野生型且LPS，肾内皮" = "wild type plus LPS, kidney endothelium",
  "野生型且LPS处理" = "wild type treated with LPS",
  "野生型且去甲肾上腺素联合LPS" = "wild type plus norepinephrine and LPS",
  "野生型且大肠杆菌感染24小时的肝" = "wild type, liver 24 h after E. coli infection",
  "野生型且大肠杆菌感染的脾" = "wild type, spleen after E. coli infection",
  "野生型且感染的脾中性粒细胞" = "infected wild-type splenic neutrophils",
  "野生型感染S. suis P1/7株" = "wild type infected with S. suis P1/7",
  "野生型感染SC84" = "wild type infected with SC84",
  "野生型脓毒症" = "wild-type sepsis",
  "野生型脓毒症急性肺损伤" = "wild-type sepsis-induced acute lung injury"
)

has_zh <- function(x) {
  !is.na(x) & grepl("\\p{Han}", x, perl = TRUE)
}

blank <- function(x) {
  x <- trimws(as.character(x))
  x[is.na(x) | !nzchar(x) | x == "NA"] <- NA_character_
  x
}

translate <- function(x, map, field) {
  raw <- blank(x)
  out <- raw
  hit <- !is.na(raw) & raw %in% names(map)
  out[hit] <- unname(map[raw[hit]])
  bad <- !is.na(out) & has_zh(out)
  if (any(bad)) {
    stop(field, " untranslated: ", paste(unique(raw[bad]), collapse = " | "))
  }
  out
}

sample_name <- function(type, tissue, cell, detail) {
  name <- detail
  if (is.na(name) || !nzchar(name)) name <- cell
  if (is.na(name) || !nzchar(name)) name <- tissue
  if (is.na(name) || !nzchar(name)) name <- tolower(type)
  add_cell <- !is.na(cell) && nzchar(cell) && !grepl(tolower(cell), tolower(name), fixed = TRUE)
  if (add_cell) name <- paste0(name, " (", tolower(cell), ")")
  tissue_key <- if (is.na(tissue)) "" else substr(tolower(tissue), 1, 6)
  add_tissue <- !is.na(tissue) && nzchar(tissue) &&
    tolower(tissue) != tolower(type) &&
    !grepl(tolower(tissue), tolower(name), fixed = TRUE) &&
    !grepl(tissue_key, tolower(name), fixed = TRUE)
  if (add_tissue) {
    joiner <- if (!is.na(type) && type == "Cell") " from " else ", "
    name <- paste0(name, joiner, tolower(tissue))
  }
  first <- sub("[, ].*", "", name)
  keep_case <- grepl("^[A-Z0-9]", first) && (grepl("[0-9-]", first) || grepl("^[A-Z]{2,}", first))
  if (!keep_case) name <- paste0(tolower(substr(name, 1, 1)), substr(name, 2, nchar(name)))
  name
}

raw <- as.data.table(read_excel(src, sheet = "基因扰动"))
stopifnot(nrow(raw) == 90L)

method_en <- translate(raw$处理方式, method_map, "method")
type_en <- translate(raw$样本类型, type_map, "sample type")
tissue_en <- translate(raw$组织来源, tissue_map, "tissue")
cell_en <- translate(raw$细胞类型, cell_map, "cell")
detail_en <- translate(raw$具体样本, detail_map, "detail")
note_case <- sub(".*Case「([^」]*)」.*", "\\1", raw$对比说明, perl = TRUE)
note_ctrl <- sub(".*Control「([^」]*)」.*", "\\1", raw$对比说明, perl = TRUE)
stopifnot(!any(note_case == raw$对比说明), !any(note_ctrl == raw$对比说明))
case_long <- translate(note_case, case_phrase, "case phrase")
ctrl_long <- translate(note_ctrl, ctrl_phrase, "control phrase")

gene <- trimws(as.character(raw$基因名))
stopifnot(!any(is.na(gene) | !nzchar(gene) | has_zh(gene)))
perturbation <- paste(gene, method_en)

sample <- mapply(sample_name, type_en, tissue_en, cell_en, detail_en, USE.NAMES = FALSE)
cap1 <- function(x) paste0(toupper(substr(x, 1, 1)), substr(x, 2, nchar(x)))
note <- paste0(raw$物种, " ", sample, ". ", cap1(case_long), " versus ", ctrl_long, ".")

out <- data.table(
  `GSE ID` = raw$数据集ID,
  Contrast = raw$差异对比名,
  Perturbation = perturbation,
  Species = raw$物种,
  `Sample class` = type_en,
  Sample = detail_en,
  `Cell type` = cell_en,
  Note = note
)

bad <- out[has_zh(Perturbation) | has_zh(Sample) | has_zh(`Cell type`) | has_zh(Note) | has_zh(`Sample class`)]
if (nrow(bad)) {
  print(bad[1:min(8, .N), .(Perturbation, Sample, Note)])
  stop("Chinese text remains in ", nrow(bad), " rows")
}

csv_path <- file.path(out_dir, "perturb_clinical_info_en.csv")
xlsx_path <- file.path(out_dir, "perturb_clinical_info_en.xlsx")
fwrite(out, csv_path)
wb <- createWorkbook()
addWorksheet(wb, "Genetic perturbation")
writeData(wb, 1, out)
setColWidths(wb, 1, cols = 1:8, widths = c(14, 48, 42, 12, 16, 42, 32, 140))
freezePane(wb, 1, firstActiveRow = 2)
saveWorkbook(wb, xlsx_path, overwrite = TRUE)

cat("rows", nrow(out), "\n")
cat("perturbations", uniqueN(out$Perturbation), "\n")
cat("wrote", xlsx_path, "\n")
