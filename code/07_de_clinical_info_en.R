#!/usr/bin/env Rscript
# English clinical-info table for differential-expression contrasts.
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
  "CD16bright/CD62Ldim 亚群" = "CD16bright/CD62Ldim subset",
  "CLP高LVEF" = "CLP, high LVEF",
  "LPS耐受" = "LPS tolerance",
  "Xigris阳性反应者" = "Xigris responder",
  "不应答" = "Non-responder",
  "光滑型大肠杆菌" = "Smooth E. coli",
  "全身性肺炎球菌病" = "Systemic pneumococcal disease",
  "创伤弧菌" = "V. vulnificus",
  "大肠杆菌" = "E. coli",
  "已缓解的SIRS" = "Resolved SIRS",
  "标准CLP" = "Standard CLP",
  "死亡" = "Dead",
  "猪链球菌" = "S. suis",
  "真菌感染" = "Fungal infection",
  "类鼻疽" = "Melioidosis",
  "粗糙型大肠杆菌" = "Rough E. coli",
  "细菌性脓毒症" = "Bacterial sepsis",
  "老年" = "Older",
  "耐甲氧西林金葡菌" = "MRSA",
  "肺炎链球菌" = "S. pneumoniae",
  "脑膜炎" = "Meningitis",
  "脑膜炎球菌败血症合并脑膜炎" = "Meningococcal sepsis with meningitis",
  "脓毒性休克" = "Septic shock",
  "脓毒性休克第1天" = "Septic shock, day 1",
  "脓毒症" = "Sepsis",
  "脓毒症DIC" = "Sepsis with DIC",
  "脓毒症免疫抑制" = "Sepsis-induced immunosuppression",
  "脓毒症创伤" = "Sepsis with trauma",
  "脓毒症心肌病" = "Septic cardiomyopathy",
  "脓毒症恢复" = "Sepsis recovery",
  "脓毒症恢复期" = "Sepsis recovery",
  "脓毒症未刺激" = "Sepsis, unstimulated",
  "血小板减少" = "Thrombocytopenia",
  "血流感染" = "Bloodstream infection",
  "轻度CLP" = "Mild CLP",
  "金葡菌" = "S. aureus",
  "雄性脓毒症" = "Sepsis, male",
  "雌性脓毒症" = "Sepsis, female",
  "非类鼻疽脓毒症" = "Non-melioidosis sepsis",
  "革兰阳性脓毒症" = "Gram-positive sepsis",
  "革兰阴性脓毒症" = "Gram-negative sepsis"
)

ctrl_map <- zh(
  "1型糖尿病" = "Type 1 diabetes",
  "B细胞缺陷" = "B-cell deficiency",
  "LPS耐受" = "LPS tolerance",
  "PCI第10天" = "PCI, day 10",
  "Xigris阴性反应者" = "Xigris non-responder",
  "低剂量耐甲氧西林金葡菌" = "Low-dose MRSA",
  "假手术" = "Sham",
  "健康对照" = "Healthy control",
  "健康未刺激" = "Healthy, unstimulated",
  "光滑型大肠杆菌" = "Smooth E. coli",
  "全身性肺炎球菌病" = "Systemic pneumococcal disease",
  "单次" = "Single dose",
  "发病期" = "Active disease",
  "呼吸道感染" = "Respiratory infection",
  "多发性硬化" = "Multiple sclerosis",
  "大肠杆菌" = "E. coli",
  "妊娠期" = "Pregnancy",
  "季节性冠状病毒" = "Seasonal coronavirus",
  "川崎病" = "Kawasaki disease",
  "年轻" = "Younger",
  "应答" = "Responder",
  "应答者" = "Responder",
  "心脏血管麻痹综合征" = "Cardiac vasoplegia",
  "急性胆管炎" = "Acute cholangitis",
  "慢性肝病" = "Chronic liver disease",
  "未处理" = "Untreated",
  "活动期SIRS" = "Active SIRS",
  "流感" = "Influenza",
  "稳定期肝硬化" = "Compensated cirrhosis",
  "类鼻疽" = "Melioidosis",
  "细菌-病毒混合感染" = "Mixed bacterial-viral infection",
  "绒毛膜羊膜炎" = "Chorioamnionitis",
  "结核病" = "Tuberculosis",
  "缺血性心脏病" = "Ischemic heart disease",
  "肝移植" = "Liver transplant",
  "肿瘤" = "Tumor",
  "脑膜炎" = "Meningitis",
  "脑膜炎球菌" = "Meningococcus",
  "脓毒性休克" = "Septic shock",
  "脓毒性休克第3天" = "Septic shock, day 3",
  "脓毒症" = "Sepsis",
  "脓毒症恢复" = "Sepsis recovery",
  "脓毒症期" = "Septic phase",
  "血小板不减少" = "No thrombocytopenia",
  "金葡菌" = "S. aureus",
  "雄性对照" = "Male control",
  "雌性对照" = "Female control",
  "雌性脓毒症" = "Sepsis, female",
  "青少年皮肌炎" = "Juvenile dermatomyositis",
  "非复杂性脓毒症" = "Uncomplicated sepsis",
  "非类鼻疽脓毒症" = "Non-melioidosis sepsis",
  "非细菌性脓毒症" = "Non-bacterial sepsis",
  "非缺血性扩张型心肌病" = "Non-ischemic dilated cardiomyopathy",
  "非脓毒性休克" = "Non-septic shock",
  "非脓毒症" = "Non-sepsis",
  "非脓毒症创伤" = "Non-septic trauma",
  "非衰竭供心" = "Non-failing donor heart",
  "革兰阳性" = "Gram-positive",
  "革兰阴性" = "Gram-negative",
  "黑色素瘤" = "Melanoma"
)

type_map <- zh(
  "尿液" = "Urine",
  "组织" = "Tissue",
  "细胞" = "Cell",
  "血液" = "Blood"
)

tissue_map <- zh(
  "主动脉" = "Aorta",
  "小肠" = "Small intestine",
  "尿液" = "Urine",
  "心" = "Heart",
  "淋巴结" = "Lymph node",
  "皮肤" = "Skin",
  "结肠" = "Colon",
  "肝" = "Liver",
  "肠道" = "Intestine",
  "肺" = "Lung",
  "肾" = "Kidney",
  "肾上腺" = "Adrenal gland",
  "胸腺" = "Thymus",
  "脂肪" = "Adipose",
  "脑" = "Brain",
  "脾" = "Spleen",
  "腹腔" = "Peritoneum",
  "血液" = "Blood",
  "骨骼肌" = "Skeletal muscle",
  "骨髓" = "Bone marrow"
)

cell_map <- zh(
  "B细胞" = "B cells",
  "NK细胞" = "NK cells",
  "T细胞" = "T cells",
  "上皮细胞" = "Epithelial cells",
  "中性粒细胞" = "Neutrophils",
  "全血" = "Whole blood",
  "内皮细胞" = "Endothelial cells",
  "单核细胞" = "Monocytes",
  "小胶质细胞" = "Microglia",
  "巨噬细胞" = "Macrophages",
  "干/祖细胞" = "Stem/progenitor cells",
  "树突状细胞" = "Dendritic cells",
  "白细胞" = "Leukocytes",
  "肝细胞" = "Hepatocytes",
  "血小板" = "Platelets",
  "间充质干细胞" = "Mesenchymal stem cells"
)

detail_map <- zh(
  "B细胞" = "B cells",
  "CD133+细胞" = "CD133+ cells",
  "CD14+单核细胞; CD4 T细胞; CD8 T细胞; B细胞" = "CD14+ monocytes; CD4 T cells; CD8 T cells; B cells",
  "CD4 T细胞" = "CD4 T cells",
  "CD45+浸润细胞" = "CD45+ infiltrating cells",
  "CD68+单核细胞" = "CD68+ monocytes",
  "CD8 T细胞" = "CD8 T cells",
  "Kupffer细胞" = "Kupffer cells",
  "NK细胞" = "NK cells",
  "中性粒细胞" = "Neutrophils",
  "中性粒细胞-外周血" = "Peripheral-blood neutrophils",
  "中性粒细胞-骨髓" = "Bone-marrow neutrophils",
  "主动脉巨噬细胞,每样本18-20条主动脉混合" = "Aortic macrophages, 18-20 aortas pooled per sample",
  "人巨噬细胞" = "Human macrophages",
  "全肾" = "Whole kidney",
  "全血" = "Whole blood",
  "全血来源RNA" = "Whole-blood RNA",
  "全血白细胞(PAXgene)" = "Whole-blood leukocytes (PAXgene)",
  "单核来源巨噬细胞" = "Monocyte-derived macrophages",
  "单核细胞" = "Monocytes",
  "外周粒细胞" = "Peripheral granulocytes",
  "外周血" = "Peripheral blood",
  "外泌体" = "Exosomes",
  "小胶质细胞" = "Microglia",
  "小鼠脑组织分离的小胶质细胞" = "Microglia isolated from mouse brain",
  "尿液" = "Urine",
  "巨核细胞" = "Megakaryocytes",
  "心" = "Heart",
  "心巨噬细胞" = "Cardiac macrophages",
  "树突状细胞" = "Dendritic cells",
  "毛细血管后微静脉" = "Postcapillary venules",
  "海马" = "Hippocampus",
  "淋巴结" = "Lymph node",
  "白细胞" = "Leukocytes",
  "皮肤" = "Skin",
  "盲肠" = "Cecum",
  "管周毛细血管" = "Peritubular capillaries",
  "红髓巨噬细胞" = "Red-pulp macrophages",
  "结肠" = "Colon",
  "肝" = "Liver",
  "肝巨噬细胞" = "Hepatic macrophages",
  "肝星状细胞" = "Hepatic stellate cells",
  "肝窦内皮细胞" = "Liver sinusoidal endothelial cells",
  "肝组织" = "Liver tissue",
  "肝细胞" = "Hepatocytes",
  "肠上皮细胞" = "Intestinal epithelial cells",
  "肺" = "Lung",
  "肺内皮细胞" = "Lung endothelial cells",
  "肺巨噬细胞" = "Lung macrophages",
  "肺泡巨噬细胞" = "Alveolar macrophages",
  "肾" = "Kidney",
  "肾上腺" = "Adrenal gland",
  "肾内皮" = "Renal endothelium",
  "肾内皮细胞" = "Renal endothelial cells",
  "肾小动脉" = "Renal arterioles",
  "肾小球" = "Glomeruli",
  "肾巨噬细胞" = "Renal macrophages",
  "背侧海马" = "Dorsal hippocampus",
  "胸腺" = "Thymus",
  "脂肪" = "Adipose tissue",
  "脑" = "Brain",
  "脑内皮细胞" = "Brain endothelial cells",
  "脑巨噬细胞" = "Brain macrophages",
  "脑干" = "Brainstem",
  "脾" = "Spleen",
  "脾中性粒细胞" = "Splenic neutrophils",
  "脾巨噬细胞" = "Splenic macrophages",
  "脾脏记忆P14 CD8 T细胞" = "Splenic memory P14 CD8 T cells",
  "腓肠肌" = "Gastrocnemius",
  "腹侧海马" = "Ventral hippocampus",
  "腹腔巨噬细胞" = "Peritoneal macrophages",
  "腹腔细胞" = "Peritoneal cells",
  "血小板" = "Platelets",
  "血浆" = "Plasma",
  "血清" = "Serum",
  "骨骼肌" = "Skeletal muscle",
  "骨髓" = "Bone marrow"
)

model_map <- zh(
  "临床采样" = "Clinical sampling",
  "方式未注明" = "Method not specified",
  "混合菌" = "Mixed bacteria",
  "烟曲霉" = "A. fumigatus",
  "白色念珠菌" = "C. albicans",
  "盲肠浆液" = "Cecal slurry",
  "粪腹膜炎" = "Fecal peritonitis",
  "脓毒症血浆" = "Septic plasma",
  "链球菌" = "Streptococcus"
)

route_map <- zh(
  "临床" = "Clinical",
  "体外" = "In vitro",
  "手术" = "Surgical",
  "气道/口咽" = "Airway/oropharyngeal",
  "盲肠" = "Cecal",
  "腹腔" = "Intraperitoneal",
  "静脉" = "Intravenous"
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

fmt_n <- function(x) {
  n <- suppressWarnings(as.numeric(x))
  ifelse(is.na(n), NA_character_, ifelse(abs(n - round(n)) < 1e-8, as.character(as.integer(round(n))), format(n, trim = TRUE)))
}

group_label <- function(name, n) {
  ifelse(is.na(n), name, paste0(name, "(", n, ")"))
}

tr_time <- function(x) {
  x <- blank(x)
  x <- sub("^第7天(ZT[0-9]+)$", "day 7, \\1", x, perl = TRUE)
  x <- sub("^([0-9]+)h$", "\\1 h", x, perl = TRUE)
  x <- sub("^([0-9]+)d$", "\\1 d", x, perl = TRUE)
  x[x == "入院16h内"] <- "within 16 h of admission"
  if (any(has_zh(x))) stop("time untranslated: ", paste(unique(x[has_zh(x)]), collapse = " | "))
  x
}

tr_dose <- function(x) {
  x <- blank(x)
  x[x == "亚致死"] <- "sublethal"
  x[x == "25G单次穿刺"] <- "25G single puncture"
  x[x == "25G贯穿穿刺"] <- "25G through-and-through puncture"
  x <- sub("μg/只", "μg/mouse", x, fixed = TRUE)
  if (any(has_zh(x))) stop("dose untranslated: ", paste(unique(x[has_zh(x)]), collapse = " | "))
  x
}

join_bit <- function(base, add) {
  add <- ifelse(is.na(add), "", add)
  ifelse(!nzchar(add), base, ifelse(!nzchar(base), add, paste0(base, ", ", add)))
}

model_phrase <- function(model) {
  say <- c(
    "Fecal peritonitis" = "fecal peritonitis",
    "Cecal slurry" = "cecal slurry",
    "Mixed bacteria" = "mixed bacteria",
    "Septic plasma" = "septic plasma",
    "Method not specified" = "an unspecified stimulus",
    "Streptococcus" = "Streptococcus",
    "Clinical sampling" = "clinical sampling"
  )
  model <- trimws(gsub("\\s+\\)", ")", model))
  ifelse(model %in% names(say), unname(say[model]), model)
}

sample_phrase <- function(type, tissue, cell, detail) {
  name <- detail
  if (is.na(name) || !nzchar(name)) name <- cell
  if (is.na(name) || !nzchar(name)) name <- tissue
  if (is.na(name) || !nzchar(name)) name <- tolower(type)
  first <- sub("[, ].*", "", name)
  keep_case <- grepl("^[A-Z0-9]", first) && (grepl("[0-9]|-", first) || grepl("^[A-Z]{2,}$", first))
  if (!keep_case) name <- paste0(tolower(substr(name, 1, 1)), substr(name, 2, nchar(name)))
  already_cell <- grepl("cell|PBMC|BMDM|macrophage|neutrophil|monocyte|microglia|leukocyte|platelet|hepatocyte", name, ignore.case = TRUE)
  if (!is.na(type) && type == "Cell" && !already_cell) name <- paste0(name, " cells")
  organs <- c(
    "liver", "lung", "kidney", "heart", "brain", "spleen", "thymus", "colon",
    "skin", "aorta", "peritoneum", "intestine", "small intestine", "adrenal gland",
    "bone marrow", "lymph node"
  )
  add_tissue <- !is.na(tissue) && nzchar(tissue) &&
    tolower(tissue) != tolower(type) &&
    !grepl(tolower(tissue), tolower(name), fixed = TRUE)
  if (add_tissue) {
    organ <- tolower(tissue)
    article <- if (organ %in% organs) "the " else ""
    name <- paste0(name, " from ", article, organ)
  }
  add_cell <- !is.na(cell) && nzchar(cell) && !grepl(tolower(cell), tolower(name), fixed = TRUE)
  if (add_cell) name <- paste0(name, " (", tolower(cell), ")")
  name
}

dose_phrase <- function(dose) {
  if (is.na(dose) || !nzchar(dose)) return("")
  if (dose == "sublethal") return("at a sublethal dose")
  if (grepl("puncture", dose, fixed = TRUE)) return(paste0("using a ", dose))
  paste0("at ", dose)
}

one_note <- function(species, type, tissue, cell, detail, model, route, time, dose) {
  sample <- sample_phrase(type, tissue, cell, detail)
  plural <- (!is.na(type) && type == "Cell") ||
    grepl("cells|macrophages|neutrophils|monocytes|microglia|platelets|leukocytes|hepatocytes|PBMC|BMDM", sample, ignore.case = TRUE)
  verb <- if (plural) "were" else "was"
  stim <- model_phrase(model)
  when <- if (is.na(time) || !nzchar(time)) "" else time
  dose_bit <- dose_phrase(dose)
  say <- function(action) {
    gap <- if (grepl(",", sample, fixed = TRUE)) ", " else " "
    sprintf("%s %s%s%s %s.", species, sample, gap, verb, action)
  }
  if (!is.na(model) && model == "Clinical sampling") {
    tail <- "in a clinical study"
    if (nzchar(when) && grepl("^within ", when)) tail <- paste(tail, when)
    else if (nzchar(when) && grepl("^day ", when)) tail <- paste0(tail, " on ", when)
    else if (nzchar(when)) tail <- paste(tail, "at", when)
    return(say(paste("collected", tail)))
  }
  if (!is.na(route) && route == "In vitro") {
    bits <- c(paste0("with ", stim))
    if (nzchar(dose_bit)) bits <- c(bits, dose_bit)
    if (nzchar(when) && grepl("^day ", when)) bits <- c(bits, paste0("on ", when))
    else if (nzchar(when)) bits <- c(bits, paste("for", when))
    return(say(paste("treated in vitro", paste(bits, collapse = " "))))
  }
  route_word <- c(
    Intraperitoneal = "intraperitoneal ",
    Intravenous = "intravenous ",
    Surgical = "surgical ",
    "Airway/oropharyngeal" = "airway ",
    Cecal = ""
  )
  route_prefix <- if (!is.na(route) && route %in% names(route_word)) unname(route_word[route]) else ""
  cecal <- !is.na(route) && route == "Cecal"
  stimulus <- paste0(route_prefix, stim)
  if (cecal) stimulus <- paste0(stim, " given into the cecum")
  tail <- if (nzchar(when) && grepl("^day ", when)) {
    paste0("on ", when, " after ", stimulus)
  } else if (nzchar(when) && grepl("^within ", when)) {
    paste0("after ", stimulus, " ", when)
  } else if (nzchar(when)) {
    paste0(when, " after ", stimulus)
  } else {
    paste0("after ", stimulus)
  }
  if (nzchar(dose_bit)) tail <- paste(tail, dose_bit)
  say(paste("collected", tail))
}

note_of <- function(species, type, tissue, cell, detail, model, route, time, dose) {
  mapply(
    one_note, species, type, tissue, cell, detail, model, route, time, dose,
    USE.NAMES = FALSE
  )
}

raw <- as.data.table(read_excel(src, sheet = "差异表达"))
stopifnot(nrow(raw) == 654L)

out <- data.table(
  `GSE ID` = raw$数据集ID,
  Contrast = raw$差异对比名,
  Case = group_label(translate(raw$Case组, case_map, "Case"), fmt_n(raw$Case样本量)),
  Control = group_label(translate(raw$Control组, ctrl_map, "Control"), fmt_n(raw$Control样本量)),
  Species = raw$物种,
  Model = trimws(gsub("\\s+\\)", ")", translate(raw$刺激_模型, model_map, "Model"))),
  `Sample class` = translate(raw$样本类型, type_map, "sample type"),
  Sample = translate(raw$具体样本, detail_map, "detail"),
  `Cell type` = translate(raw$细胞类型, cell_map, "cell"),
  Note = note_of(
    raw$物种,
    translate(raw$样本类型, type_map, "sample type"),
    translate(raw$组织来源, tissue_map, "tissue"),
    translate(raw$细胞类型, cell_map, "cell"),
    translate(raw$具体样本, detail_map, "detail"),
    translate(raw$刺激_模型, model_map, "Model"),
    translate(raw$途径, route_map, "route"),
    tr_time(raw$时间_规范),
    tr_dose(raw$剂量_规范)
  )
)

bad_note <- out[has_zh(Note) | has_zh(Case) | has_zh(Control) | has_zh(Model)]
if (nrow(bad_note)) {
  print(bad_note[1:min(10, .N)])
  stop("Chinese text remains in ", nrow(bad_note), " rows")
}

csv_path <- file.path(out_dir, "de_clinical_info_en.csv")
xlsx_path <- file.path(out_dir, "de_clinical_info_en.xlsx")
fwrite(out, csv_path)
wb <- createWorkbook()
addWorksheet(wb, "Differential expression")
writeData(wb, 1, out)
setColWidths(wb, 1, cols = 1:10, widths = c(14, 36, 28, 28, 12, 22, 16, 36, 24, 110))
freezePane(wb, 1, firstActiveRow = 2)
saveWorkbook(wb, xlsx_path, overwrite = TRUE)

cat("rows", nrow(out), "\n")
cat("case without n", sum(!grepl("\\([0-9]", out$Case)), "\n")
cat("control without n", sum(!grepl("\\([0-9]", out$Control)), "\n")
cat("wrote", xlsx_path, "\n")
