#!/usr/bin/env Rscript
# English clinical-info table for external-stimulus contrasts.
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

case_map <- zh(
  "A2aR拮抗剂" = "A2aR antagonist",
  "CLP+地塞米松+IgG" = "CLP+dexamethasone+IgG",
  "CLP+皮质酮" = "CLP+corticosterone",
  "D-半乳糖胺攻击+TCP预" = "D-galactosamine challenge + TCP pretreatment",
  "IFN-γ敲除+SEB" = "IFN-γ knockout + SEB",
  "IL-17敲除+SEB" = "IL-17 knockout + SEB",
  "LPS+黄芩苷" = "LPS+baicalin",
  "LPS后感染" = "Infection after LPS",
  "MEK抑制剂+LPS" = "MEK inhibitor+LPS",
  "Tpl-2抑制剂+LPS" = "Tpl-2 inhibitor+LPS",
  "万古霉素" = "Vancomycin",
  "中剂量ADSC" = "Medium-dose ADSC",
  "低剂量ADSC" = "Low-dose ADSC",
  "低反应者后" = "Low responder, after",
  "克拉霉素" = "Clarithromycin",
  "利奈唑胺" = "Linezolid",
  "卡铂" = "Carboplatin",
  "地塞米松" = "Dexamethasone",
  "抗ACBP/DBI单抗" = "Anti-ACBP/DBI mAb",
  "抗生素+CLP" = "Antibiotics+CLP",
  "橘皮素" = "Tangeretin",
  "没食子酸" = "Gallic acid",
  "溶血磷脂酸" = "Lysophosphatidic acid",
  "生酮饮食" = "Ketogenic diet",
  "胸腺素β4" = "Thymosin β4",
  "脓毒性休克患者Xigris治疗后" = "Septic shock, after Xigris",
  "苏拉明" = "Suramin",
  "血必净" = "Xuebijing",
  "西格列汀" = "Sitagliptin",
  "降钙素原" = "Procalcitonin",
  "青蒿琥酯" = "Artesunate",
  "高剂量ADSC" = "High-dose ADSC",
  "高反应者后" = "High responder, after"
)

ctrl_map <- zh(
  "CLP+盐水" = "CLP+saline",
  "IFN-γ敲除+PBS" = "IFN-γ knockout + PBS",
  "IL-17敲除+PBS" = "IL-17 knockout + PBS",
  "LPS+盐水" = "LPS+saline",
  "低反应者前" = "Low responder, before",
  "未处理" = "Untreated",
  "标准CLP" = "Standard CLP",
  "模型对照" = "Model control",
  "高反应者前" = "High responder, before"
)

type_map <- zh(
  "组织" = "Tissue",
  "细胞" = "Cell",
  "血液" = "Blood"
)

tissue_map <- zh(
  "小肠" = "Small intestine",
  "心" = "Heart",
  "海马" = "Hippocampus",
  "淋巴结" = "Lymph node",
  "皮肤" = "Skin",
  "结肠" = "Colon",
  "肝" = "Liver",
  "肠道" = "Intestine",
  "肺" = "Lung",
  "肾" = "Kidney",
  "胸腺" = "Thymus",
  "脑" = "Brain",
  "脾" = "Spleen",
  "腹腔" = "Peritoneum",
  "血液" = "Blood",
  "骨髓" = "Bone marrow"
)

cell_map <- zh(
  "T细胞" = "T cells",
  "上皮细胞" = "Epithelial cells",
  "中性粒细胞" = "Neutrophils",
  "内皮细胞" = "Endothelial cells",
  "单核细胞" = "Monocytes",
  "巨噬细胞" = "Macrophages"
)

detail_map <- zh(
  "CD8 T细胞" = "CD8 T cells",
  "THP-1巨噬细胞" = "THP-1 macrophages",
  "中性粒细胞" = "Neutrophils",
  "中性粒细胞-脾" = "Splenic neutrophils",
  "中性粒细胞-血液" = "Blood neutrophils",
  "中性粒细胞-骨髓" = "Bone-marrow neutrophils",
  "人巨噬细胞" = "Human macrophages",
  "全血" = "Whole blood",
  "单核细胞" = "Monocytes",
  "小肠" = "Small intestine",
  "心" = "Heart",
  "海马" = "Hippocampus",
  "淋巴结" = "Lymph node",
  "潘氏细胞" = "Paneth cells",
  "皮肤" = "Skin",
  "结肠" = "Colon",
  "肝" = "Liver",
  "肠道组织" = "Intestinal tissue",
  "肺" = "Lung",
  "肺内皮细胞" = "Lung endothelial cells",
  "肾" = "Kidney",
  "肾上腺" = "Adrenal gland",
  "肾组织" = "Kidney tissue",
  "背侧海马" = "Dorsal hippocampus",
  "胸腺" = "Thymus",
  "脑" = "Brain",
  "脑干" = "Brainstem",
  "脾" = "Spleen",
  "腹侧海马" = "Ventral hippocampus",
  "腹股沟淋巴结" = "Inguinal lymph node",
  "腹腔巨噬细胞" = "Peritoneal macrophages",
  "骨髓" = "Bone marrow"
)

# Longer wording from 对比说明. English-only phrases are left unchanged.
case_phrase <- zh(
  "CLP+中剂量ADSC, PBMC" = "CLP plus medium-dose ADSC, PBMC",
  "CLP+中剂量ADSC, 肝" = "CLP plus medium-dose ADSC, liver",
  "CLP+低剂量ADSC, PBMC" = "CLP plus low-dose ADSC, PBMC",
  "CLP+低剂量ADSC, 肝" = "CLP plus low-dose ADSC, liver",
  "CLP+高剂量ADSC, PBMC" = "CLP plus high-dose ADSC, PBMC",
  "CLP+高剂量ADSC, 肝" = "CLP plus high-dose ADSC, liver",
  "CLP且地塞米松/IgG脾" = "CLP with dexamethasone/IgG, spleen",
  "CLP加皮质酮，背侧海马" = "CLP plus corticosterone, dorsal hippocampus",
  "CLP加皮质酮，腹侧海马" = "CLP plus corticosterone, ventral hippocampus",
  "CLP术后地塞米松处理" = "dexamethasone after CLP",
  "CLP联合二氯乙酸的肝" = "CLP combined with dichloroacetate, liver",
  "CLP脓毒症,Bexarotene处理" = "CLP sepsis treated with bexarotene",
  "CLP脓毒症（TCPOBOP处理）" = "CLP sepsis treated with TCPOBOP",
  "CLP脓毒症+CCLF黄酮给药" = "CLP sepsis given CCLF flavonoid",
  "CLP脓毒症+GW7647" = "CLP sepsis plus GW7647",
  "CLP脓毒症+IL-4处理组" = "CLP sepsis treated with IL-4",
  "CLP脓毒症+地塞米松" = "CLP sepsis plus dexamethasone",
  "CLP脓毒症+抗ACBP/DBI单抗" = "CLP sepsis plus anti-ACBP/DBI monoclonal antibody",
  "CLP脓毒症+西格列汀治疗" = "CLP sepsis treated with sitagliptin",
  "CLP脓毒症+重组GDF11治疗(24 h)" = "CLP sepsis treated with recombinant GDF11 (24 h)",
  "CLP脓毒症5-MTP治疗" = "CLP sepsis treated with 5-MTP",
  "CLP脓毒症ACTH处理" = "CLP sepsis treated with ACTH",
  "CLP脓毒症GW9662处理" = "CLP sepsis treated with GW9662",
  "CLP脓毒症模型+A2aR拮抗剂ZM241385" = "CLP sepsis plus A2aR antagonist ZM241385",
  "CLP脓毒症模型没食子酸治疗肝脏" = "CLP sepsis treated with gallic acid, liver",
  "G-CDs+LPS联合处理" = "G-CDs combined with LPS",
  "H-CDs联合LPS处理" = "H-CDs combined with LPS",
  "IFN-γ敲除 + SEB" = "IFN-γ knockout plus SEB",
  "IL-17敲除 + SEB" = "IL-17 knockout plus SEB",
  "IMP处理脂多糖诱导内毒素血症" = "IMP in LPS-induced endotoxemia",
  "LPS/D-半乳糖胺攻击+TCP预处理" = "LPS/D-galactosamine challenge after TCP pretreatment",
  "LPS/IFN-γ 刺激" = "LPS/IFN-γ stimulation",
  "LPS+iECM, 小鼠心" = "LPS plus iECM, mouse heart",
  "LPS+iECM, 小鼠肺" = "LPS plus iECM, mouse lung",
  "LPS+iECM, 小鼠肾" = "LPS plus iECM, mouse kidney",
  "LPS+iECM, 小鼠脑" = "LPS plus iECM, mouse brain",
  "LPS+iECM, 小鼠血液" = "LPS plus iECM, mouse blood",
  "LPS+地塞米松, 小肠" = "LPS plus dexamethasone, small intestine",
  "LPS+地塞米松, 心" = "LPS plus dexamethasone, heart",
  "LPS+地塞米松, 皮肤" = "LPS plus dexamethasone, skin",
  "LPS+地塞米松, 结肠" = "LPS plus dexamethasone, colon",
  "LPS+地塞米松, 肝" = "LPS plus dexamethasone, liver",
  "LPS+地塞米松, 肺" = "LPS plus dexamethasone, lung",
  "LPS+地塞米松, 肾" = "LPS plus dexamethasone, kidney",
  "LPS+地塞米松, 胸腺" = "LPS plus dexamethasone, thymus",
  "LPS+地塞米松, 脑" = "LPS plus dexamethasone, brain",
  "LPS+地塞米松, 脾" = "LPS plus dexamethasone, spleen",
  "LPS+地塞米松, 腹股沟淋巴结" = "LPS plus dexamethasone, inguinal lymph node",
  "LPS+地塞米松, 骨髓" = "LPS plus dexamethasone, bone marrow",
  "LPS+溶血磷脂酸, 心" = "LPS plus lysophosphatidic acid, heart",
  "LPS+溶血磷脂酸, 结肠" = "LPS plus lysophosphatidic acid, colon",
  "LPS+溶血磷脂酸, 肝" = "LPS plus lysophosphatidic acid, liver",
  "LPS+溶血磷脂酸, 肺" = "LPS plus lysophosphatidic acid, lung",
  "LPS+溶血磷脂酸, 肾" = "LPS plus lysophosphatidic acid, kidney",
  "LPS+溶血磷脂酸, 胸腺" = "LPS plus lysophosphatidic acid, thymus",
  "LPS+溶血磷脂酸, 脾" = "LPS plus lysophosphatidic acid, spleen",
  "LPS+溶血磷脂酸, 骨髓" = "LPS plus lysophosphatidic acid, bone marrow",
  "LPS刺激加胸腺素β4处理" = "LPS plus thymosin β4",
  "LPS刺激后第3天VT-109处理" = "VT-109 on day 3 after LPS",
  "LPS刺激后第5天VT-109处理" = "VT-109 on day 5 after LPS",
  "LPS后给人重组血栓调节蛋白的心" = "human recombinant thrombomodulin after LPS, heart",
  "LPS后给人重组血栓调节蛋白的肺" = "human recombinant thrombomodulin after LPS, lung",
  "LPS耐受后卡铂处理" = "carboplatin after LPS tolerance",
  "LPS联合XJDHT干预" = "LPS combined with XJDHT",
  "LPS联合黄芩苷的心" = "LPS combined with baicalin, heart",
  "LPS脓毒症+HY209(GPR19激动剂)处理" = "LPS sepsis treated with HY209 (GPR19 agonist)",
  "LPS诱导ARDS，重组抗凝血酶治疗" = "LPS-induced ARDS treated with recombinant antithrombin",
  "LPS诱导急性肺损伤橘皮素预处理" = "tangeretin pretreatment in LPS-induced acute lung injury",
  "LPS预处理+IFNγ刺激" = "LPS pretreatment plus IFN-γ",
  "MRP8-MRP14预处理后LPS刺激" = "LPS after MRP8-MRP14 pretreatment",
  "PAM3CSK4处理(P5,给药后3小时)" = "PAM3CSK4 (postnatal day 5, 3 h after dosing)",
  "rNAMPT处理" = "rNAMPT",
  "rNAPRT处理" = "rNAPRT",
  "SCH772984+CLP" = "SCH772984 plus CLP",
  "SMD 100 mg/kg吸入+LPS攻击" = "inhaled SMD 100 mg/kg plus LPS challenge",
  "SMD 200 mg/kg吸入+LPS攻击" = "inhaled SMD 200 mg/kg plus LPS challenge",
  "SMD 300 mg/kg吸入+LPS攻击" = "inhaled SMD 300 mg/kg plus LPS challenge",
  "TGF-β预处理24小时后LPS刺激6小时" = "LPS for 6 h after 24 h TGF-β pretreatment",
  "TNF处理15小时" = "TNF for 15 h",
  "低反应者 LPS后" = "low responder after LPS",
  "初次LPS刺激后卡铂处理" = "carboplatin after the first LPS stimulation",
  "感染+ 万古霉素 24h" = "infection plus vancomycin, 24 h",
  "感染+ 利奈唑胺 24h" = "infection plus linezolid, 24 h",
  "抗生素联合标准CLP全血" = "antibiotics combined with standard CLP, whole blood",
  "盲肠结扎穿孔脓毒症模型西格列汀治疗" = "CLP sepsis treated with sitagliptin",
  "肝脏LPS+MIC-1联合处理组" = "liver treated with LPS plus MIC-1",
  "脓毒症休克患者Xigris治疗后" = "septic shock after Xigris",
  "脓毒症心肌病，青蒿琥酯治疗" = "septic cardiomyopathy treated with artesunate",
  "脓毒症生酮饮食第14天" = "sepsis on a ketogenic diet, day 14",
  "脓毒症第1天克拉霉素治疗" = "sepsis treated with clarithromycin on day 1",
  "脓毒症第5天克拉霉素治疗" = "sepsis treated with clarithromycin on day 5",
  "脓毒症经Amlexanox治疗" = "sepsis treated with amlexanox",
  "脾 LPS后感染" = "spleen, infection after LPS",
  "苏拉明+LPS" = "suramin plus LPS",
  "血必净预处理后LPS刺激" = "LPS after Xuebijing pretreatment",
  "血液 LPS后感染" = "blood, infection after LPS",
  "野生型二甲双胍预处理后单次LPS (MET TS)" = "wild-type, single LPS after metformin pretreatment (MET TS)",
  "降钙素原抗体处理的CLP脓毒症" = "CLP sepsis treated with a procalcitonin antibody",
  "骨髓 LPS后感染" = "bone marrow, infection after LPS",
  "高反应者 LPS后" = "high responder after LPS"
)

ctrl_phrase <- zh(
  "CLP+溶剂" = "CLP plus vehicle",
  "CLP+溶剂对照, PBMC" = "CLP plus vehicle, PBMC",
  "CLP+溶剂对照, 肝" = "CLP plus vehicle, liver",
  "CLP且PBS/IgG脾" = "CLP with PBS/IgG, spleen",
  "CLP加盐水，背侧海马" = "CLP plus saline, dorsal hippocampus",
  "CLP加盐水，腹侧海马" = "CLP plus saline, ventral hippocampus",
  "CLP术后PBS处理" = "PBS after CLP",
  "CLP脓毒症" = "CLP sepsis",
  "CLP脓毒症,DMSO处理" = "CLP sepsis treated with DMSO",
  "CLP脓毒症(24 h)" = "CLP sepsis (24 h)",
  "CLP脓毒症（溶剂对照）" = "CLP sepsis, vehicle",
  "CLP脓毒症+DMSO" = "CLP sepsis plus DMSO",
  "CLP脓毒症+IgG同型对照" = "CLP sepsis plus IgG isotype control",
  "CLP脓毒症+PBS" = "CLP sepsis plus PBS",
  "CLP脓毒症PBS对照" = "CLP sepsis, PBS control",
  "CLP脓毒症模型" = "CLP sepsis model",
  "CLP脓毒症模型载体处理肝脏" = "CLP sepsis, vehicle, liver",
  "CLP脓毒症溶剂处理" = "CLP sepsis, vehicle",
  "CLP脓毒症组" = "CLP sepsis",
  "IFN-γ敲除 + PBS" = "IFN-γ knockout plus PBS",
  "IL-17敲除 + PBS" = "IL-17 knockout plus PBS",
  "LPS, 小肠" = "LPS, small intestine",
  "LPS, 心" = "LPS, heart",
  "LPS, 皮肤" = "LPS, skin",
  "LPS, 结肠" = "LPS, colon",
  "LPS, 肝" = "LPS, liver",
  "LPS, 肺" = "LPS, lung",
  "LPS, 肾" = "LPS, kidney",
  "LPS, 胸腺" = "LPS, thymus",
  "LPS, 脑" = "LPS, brain",
  "LPS, 脾" = "LPS, spleen",
  "LPS, 腹股沟淋巴结" = "LPS, inguinal lymph node",
  "LPS, 骨髓" = "LPS, bone marrow",
  "LPS/D-半乳糖胺攻击+Vehicle预处理" = "LPS/D-galactosamine challenge after vehicle pretreatment",
  "LPS+生理盐水, 小鼠心" = "LPS plus saline, mouse heart",
  "LPS+生理盐水, 小鼠肺" = "LPS plus saline, mouse lung",
  "LPS+生理盐水, 小鼠肾" = "LPS plus saline, mouse kidney",
  "LPS+生理盐水, 小鼠脑" = "LPS plus saline, mouse brain",
  "LPS+生理盐水, 小鼠血液" = "LPS plus saline, mouse blood",
  "LPS刺激" = "LPS",
  "LPS刺激6小时" = "LPS for 6 h",
  "LPS刺激后第3天载体处理" = "vehicle on day 3 after LPS",
  "LPS刺激后第5天载体处理" = "vehicle on day 5 after LPS",
  "LPS单独处理" = "LPS alone",
  "LPS后给盐水的心" = "saline after LPS, heart",
  "LPS后给盐水的肺" = "saline after LPS, lung",
  "LPS处理" = "LPS",
  "LPS处理(P5,给药后3小时)" = "LPS (postnatal day 5, 3 h after dosing)",
  "LPS攻击" = "LPS challenge",
  "LPS耐受" = "LPS tolerance",
  "LPS脓毒症+PBS对照" = "LPS sepsis plus PBS",
  "LPS诱导ARDS，生理盐水处理" = "LPS-induced ARDS treated with saline",
  "LPS诱导急性肺损伤" = "LPS-induced acute lung injury",
  "LPS预处理" = "LPS pretreatment",
  "LPS预处理后LPS再刺激" = "LPS restimulation after LPS pretreatment",
  "PBS处理15小时" = "PBS for 15 h",
  "仅CLP的肝" = "CLP only, liver",
  "仅LPS" = "LPS only",
  "仅LPS的心" = "LPS only, heart",
  "低反应者 LPS前" = "low responder before LPS",
  "初次LPS刺激" = "first LPS stimulation",
  "对照(d0)" = "control, day 0",
  "感染未治疗 24h" = "untreated infection, 24 h",
  "未处理" = "untreated",
  "标准CLP全血" = "standard CLP, whole blood",
  "盲肠结扎穿孔脓毒症模型" = "CLP sepsis",
  "肝脏LPS单独处理组" = "liver treated with LPS alone",
  "脓毒症休克患者Xigris治疗前" = "septic shock before Xigris",
  "脓毒症心肌病" = "septic cardiomyopathy",
  "脓毒症标准高碳水饮食第14天" = "sepsis on a standard high-carbohydrate diet, day 14",
  "脓毒症第1天安慰剂治疗" = "sepsis treated with placebo on day 1",
  "脓毒症第5天安慰剂治疗" = "sepsis treated with placebo on day 5",
  "脓毒症经载体对照治疗" = "sepsis treated with vehicle",
  "脾 盐水后感染" = "spleen, infection after saline",
  "血液 盐水后感染" = "blood, infection after saline",
  "载体处理脂多糖诱导内毒素血症" = "vehicle in LPS-induced endotoxemia",
  "野生型单次LPS (TS)" = "wild-type, single LPS (TS)",
  "骨髓 盐水后感染" = "bone marrow, infection after saline",
  "高反应者 LPS前" = "high responder before LPS"
)

rest_map <- zh(
  "仅6h，心。" = "6 h only, heart",
  "仅6h，肝。" = "6 h only, liver",
  "仅6h，肺。" = "6 h only, lung",
  "仅6h，肾。" = "6 h only, kidney"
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

raw <- as.data.table(read_excel(src, sheet = "外部刺激"))
stopifnot(nrow(raw) == 208L)

case_en <- translate(raw$Case组, case_map, "Case")
ctrl_en <- translate(raw$Control组, ctrl_map, "Control")
type_en <- translate(raw$样本类型, type_map, "sample type")
tissue_en <- translate(raw$组织来源, tissue_map, "tissue")
cell_en <- translate(raw$细胞类型, cell_map, "cell")
detail_en <- translate(raw$具体样本, detail_map, "detail")
note_case <- sub(".*Case「([^」]*)」.*", "\\1", raw$对比说明, perl = TRUE)
note_ctrl <- sub(".*Control「([^」]*)」.*", "\\1", raw$对比说明, perl = TRUE)
note_rest <- trimws(sub(".*正 logFC 表示 Case 更高。?", "", raw$对比说明, perl = TRUE))
note_rest[note_rest == ""] <- NA_character_
stopifnot(!any(note_case == raw$对比说明), !any(note_ctrl == raw$对比说明))

case_long <- translate(note_case, case_phrase, "case phrase")
ctrl_long <- translate(note_ctrl, ctrl_phrase, "control phrase")
rest_en <- translate(note_rest, rest_map, "note tail")

sample <- mapply(sample_name, type_en, tissue_en, cell_en, detail_en, USE.NAMES = FALSE)
cap1 <- function(x) paste0(toupper(substr(x, 1, 1)), substr(x, 2, nchar(x)))
note <- paste0(raw$物种, " ", sample, ". ", cap1(case_long), " versus ", ctrl_long, ".")
extra <- ifelse(is.na(rest_en), "", paste0(" ", rest_en, "."))
note <- paste0(note, extra)

out <- data.table(
  `GSE ID` = raw$数据集ID,
  Contrast = raw$差异对比名,
  Stimulus = case_en,
  Species = raw$物种,
  `Sample class` = type_en,
  Sample = detail_en,
  `Cell type` = cell_en,
  Note = note
)

bad <- out[has_zh(Stimulus) | has_zh(Sample) | has_zh(`Cell type`) | has_zh(Note)]
if (nrow(bad)) {
  print(bad[1:min(8, .N), .(Stimulus, Note)])
  stop("Chinese text remains in ", nrow(bad), " rows")
}

csv_path <- file.path(out_dir, "stimulus_clinical_info_en.csv")
xlsx_path <- file.path(out_dir, "stimulus_clinical_info_en.xlsx")
fwrite(out, csv_path)
wb <- createWorkbook()
addWorksheet(wb, "External stimulus")
writeData(wb, 1, out)
setColWidths(wb, 1, cols = 1:8, widths = c(14, 42, 36, 12, 16, 36, 24, 120))
freezePane(wb, 1, firstActiveRow = 2)
saveWorkbook(wb, xlsx_path, overwrite = TRUE)

cat("rows", nrow(out), "\n")
cat("stimulus with n", sum(grepl("\\([0-9]", out$Stimulus)), "\n")
cat("wrote", xlsx_path, "\n")
