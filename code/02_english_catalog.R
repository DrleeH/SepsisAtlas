#!/usr/bin/env Rscript
# Build an English catalog xlsx and rewrite DuckDB catalog/analysis/views in English.
# Gene-level tables (de / or_hr / ts_slope) are numeric + gene symbols; not re-ingested.
# The original Chinese xlsx is copied to *.zh.xlsx once, then left unchanged.

suppressPackageStartupMessages({
  library(data.table)
  library(openxlsx)
  library(DBI)
  library(duckdb)
})

WH <- "SET_SEPSIS_WAREHOUSE"
XLSX_ZH <- file.path(WH, "manifests/warehouse_DE_contrast_glossary_zh_by_module.xlsx")
XLSX_ZH_KEEP <- file.path(WH, "manifests/warehouse_DE_contrast_glossary_zh_by_module.zh.xlsx")
XLSX_EN <- file.path(WH, "manifests/warehouse_DE_contrast_glossary_en_by_module.xlsx")
DB_PATH <- "SET_HAODOC_ROOT/SepsisDB/sepsis_mrna.duckdb"

has_han <- function(x) grepl("\\p{Han}", as.character(x), perl = TRUE)
nz <- function(x) {
  x <- as.character(x)
  x[is.na(x) | !nzchar(trimws(x))] <- NA_character_
  ifelse(is.na(x), NA_character_, trimws(x))
}

# longest-key-first substitution
apply_map <- function(x, mp) {
  x <- nz(x)
  if (!length(mp)) return(x)
  exact <- unname(mp[x])
  out <- ifelse(!is.na(exact), exact, x)
  keys <- names(mp)[order(nchar(names(mp)), decreasing = TRUE)]
  todo <- which(!is.na(out) & has_han(out))
  for (k in keys) {
    if (!length(todo)) break
    hit <- grepl(k, out[todo], fixed = TRUE)
    if (any(hit)) out[todo[hit]] <- gsub(k, mp[[k]], out[todo[hit]], fixed = TRUE)
    todo <- which(!is.na(out) & has_han(out))
  }
  out
}

MODULE_LABEL <- c(
  "差异表达" = "Differential expression",
  "外部刺激" = "External stimulus",
  "基因扰动" = "Genetic perturbation",
  "预后分析" = "Prognosis",
  "时间序列" = "Time series",
  "miRNA_ncRNA" = "miRNA/ncRNA",
  "Differential_expression" = "Differential expression",
  "External_stimulus" = "External stimulus",
  "Genetic_perturbation" = "Genetic perturbation",
  "Prognosis" = "Prognosis",
  "Timeseries" = "Time series",
  "miRNA_ncRNA" = "miRNA/ncRNA"
)

SAMPLE_TYPE <- c(
  "血液" = "Blood", "组织" = "Tissue", "细胞" = "Cell",
  "其他" = "Other", "未知" = "Unknown"
)

SAMPLE_DETAIL <- c(
  "AT2细胞" = "AT2 cells",
  "BEAS-2B" = "BEAS-2B",
  "BMDM" = "BMDM",
  "BMMC" = "BMMC",
  "BV2" = "BV2",
  "B细胞" = "B cells",
  "CD11b+细胞" = "CD11b+ cells",
  "CD133+细胞" = "CD133+ cells",
  "CD14⁺ 巨噬细胞" = "CD14+ macrophages",
  "CD4 T细胞" = "CD4 T cells",
  "CD8 T细胞" = "CD8 T cells",
  "HT-29" = "HT-29",
  "HUVEC" = "HUVEC",
  "Kupffer细胞" = "Kupffer cells",
  "MDM" = "MDM",
  "MH-S" = "MH-S",
  "MSC" = "MSC",
  "NK细胞" = "NK cells",
  "PBMC" = "PBMC",
  "RAW264.7" = "RAW264.7",
  "TAM" = "TAM",
  "THP-1" = "THP-1",
  "Treg" = "Treg",
  "中性粒细胞" = "Neutrophils",
  "主动脉巨噬细胞" = "Aortic macrophages",
  "人巨噬细胞" = "Macrophages",
  "全血" = "Whole blood",
  "单核细胞" = "Monocytes",
  "外周粒细胞" = "Peripheral granulocytes",
  "外泌体" = "Exosomes",
  "大脑半球" = "Cerebral hemisphere",
  "大脑皮层" = "Cerebral cortex",
  "小肠" = "Small intestine",
  "小胶质细胞" = "Microglia",
  "尿液" = "Urine",
  "巨核细胞" = "Megakaryocytes",
  "心" = "Heart",
  "心巨噬细胞" = "Cardiac macrophages",
  "感染胫骨" = "Infected tibia",
  "损伤模型相关组织" = "Injury-model tissue",
  "星形胶质细胞" = "Astrocytes",
  "未知" = "Unknown",
  "树突状细胞" = "Dendritic cells",
  "毛细血管后微静脉" = "Postcapillary venules",
  "海马" = "Hippocampus",
  "淋巴结" = "Lymph node",
  "潘氏细胞" = "Paneth cells",
  "白细胞" = "Leukocytes",
  "皮肤" = "Skin",
  "盲肠" = "Cecum",
  "管周毛细血管" = "Peritubular capillaries",
  "红髓巨噬细胞" = "Red-pulp macrophages",
  "结肠" = "Colon",
  "肝" = "Liver",
  "肝巨噬细胞" = "Liver macrophages",
  "肠上皮细胞" = "Intestinal epithelial cells",
  "肠道组织" = "Intestinal tissue",
  "肺" = "Lung",
  "肺上皮细胞" = "Lung epithelial cells",
  "肺内皮细胞" = "Lung endothelial cells",
  "肺巨噬细胞" = "Lung macrophages",
  "肺泡巨噬细胞" = "Alveolar macrophages",
  "肾" = "Kidney",
  "肾上腺" = "Adrenal gland",
  "肾内皮细胞" = "Kidney endothelial cells",
  "肾小动脉" = "Renal arterioles",
  "肾小球" = "Glomeruli",
  "肾巨噬细胞" = "Kidney macrophages",
  "肾组织" = "Kidney tissue",
  "肾组织及静脉血" = "Kidney tissue and venous blood",
  "胸腺" = "Thymus",
  "脂肪" = "Adipose tissue",
  "脑" = "Brain",
  "脑内皮细胞" = "Brain endothelial cells",
  "脑巨噬细胞" = "Brain macrophages",
  "脑干" = "Brainstem",
  "脾" = "Spleen",
  "腹腔巨噬细胞" = "Peritoneal macrophages",
  "腹腔感染模型相关组织" = "Abdominal-infection model tissue",
  "血小板" = "Platelets",
  "血浆" = "Plasma",
  "血浆外泌体" = "Plasma exosomes",
  "血清" = "Serum",
  "边缘区B细胞" = "Marginal-zone B cells",
  "骨骼肌" = "Skeletal muscle",
  "骨髓" = "Bone marrow",
  "鼻咽拭子" = "Nasopharyngeal swab",
  "PAXgene全血RNA" = "PAXgene whole-blood RNA",
  "PBMC（全血分离）" = "PBMC",
  "PBMC中CD66b+细胞" = "CD66b+ cells from PBMC",
  "人肺微血管内皮细胞(HMEC)" = "Human lung microvascular endothelial cells (HMEC)",
  "全血(PAXgene)" = "Whole blood (PAXgene)",
  "全血来源RNA" = "Whole-blood RNA",
  "全血白细胞" = "Whole-blood leukocytes",
  "全血白细胞(PAXgene)" = "Whole-blood leukocytes (PAXgene)",
  "全血白细胞(PaxGene采集)" = "Whole-blood leukocytes (PAXgene)",
  "外周血" = "Peripheral blood",
  "外周血单个核细胞(PBMC)" = "PBMC",
  "外周血单核细胞与骨髓细胞(PBMC及BM scRNA-seq)" = "PBMC and bone-marrow cells",
  "外周血白细胞(PBL)" = "Peripheral blood leukocytes",
  "小鼠巨噬细胞和树突状细胞" = "Macrophages and dendritic cells",
  "小鼠脑组织分离的小胶质细胞" = "Brain microglia",
  "小鼠脾脏" = "Spleen",
  "循环白细胞（全血，PaxGene）" = "Circulating leukocytes (PAXgene whole blood)",
  "心脏" = "Heart",
  "心脏组织" = "Heart tissue",
  "海马组织" = "Hippocampus",
  "盲肠（SAHC+AC）" = "Cecum (SAHC+AC)",
  "盲肠（SAHC+FMT）" = "Cecum (SAHC+FMT)",
  "肝脏" = "Liver",
  "肝脏（SAHC+AC）" = "Liver (SAHC+AC)",
  "肝脏（SAHC+FMT）" = "Liver (SAHC+FMT)",
  "肺组织" = "Lung tissue",
  "肾脏" = "Kidney",
  "脾脏" = "Spleen",
  "脾脏（SAHC+AC）" = "Spleen (SAHC+AC)",
  "脾脏（SAHC+FMT）" = "Spleen (SAHC+FMT)",
  "脾脏记忆P14 CD8 T细胞" = "Splenic memory P14 CD8 T cells",
  "血液" = "Blood",
  "骨髓来源巨噬细胞（BMDM）" = "BMDM",
  "骨髓细胞" = "Bone-marrow cells"
)

STRATUM <- c(
  "小肠" = "Small intestine", "心脏" = "Heart", "淋巴结" = "Lymph node",
  "皮肤" = "Skin", "盲肠（SAHC+AC）" = "Cecum (SAHC+AC)",
  "盲肠（SAHC+FMT）" = "Cecum (SAHC+FMT)", "结肠" = "Colon",
  "肝脏" = "Liver", "肝脏（SAHC+AC）" = "Liver (SAHC+AC)",
  "肝脏（SAHC+FMT）" = "Liver (SAHC+FMT)", "肺" = "Lung",
  "肺部感染" = "Pulmonary infection", "肾脏" = "Kidney", "胸腺" = "Thymus",
  "脑" = "Brain", "脾脏" = "Spleen", "脾脏（SAHC+AC）" = "Spleen (SAHC+AC)",
  "脾脏（SAHC+FMT）" = "Spleen (SAHC+FMT)", "腹腔感染" = "Abdominal infection",
  "血液" = "Blood", "骨髓" = "Bone marrow",
  "BMDM（LPS）" = "BMDM (LPS)", "BMDM（Pam）" = "BMDM (Pam)", "PBMC" = "PBMC"
)

LABEL <- c(
  "3-HPA预" = "3-HPA pretreatment",
  "7%氢气" = "7% hydrogen",
  "A2aR拮抗剂" = "A2aR antagonist",
  "AAV1-VEGF-C脑池" = "AAV1-VEGF-C (cisterna magna)",
  "ARDS 合并异基因移植" = "ARDS with allogeneic transplant",
  "CD16bright/CD62Ldim 亚群" = "CD16bright/CD62Ldim subset",
  "D-半乳糖胺攻击+TCP预" = "D-galactosamine challenge + TCP pretreatment",
  "Itk/Btk双敲" = "Itk/Btk double knockout",
  "LPS耐受" = "LPS tolerance",
  "MEK抑制剂" = "MEK inhibitor",
  "Polg D257A/D257A突变" = "Polg D257A/D257A mutant",
  "α-乳糖" = "alpha-lactose",
  "不应答" = "Non-responder",
  "中剂量ADSC" = "Medium-dose ADSC",
  "临床脓毒症" = "Clinical sepsis",
  "乳酸" = "Lactate",
  "二次感染" = "Secondary infection",
  "伯克霍尔德菌" = "Burkholderia",
  "低剂量ADSC" = "Low-dose ADSC",
  "克拉霉素" = "Clarithromycin",
  "全身性肺炎球菌病" = "Systemic pneumococcal disease",
  "利奈唑胺" = "Linezolid",
  "卡铂" = "Carboplatin",
  "地塞米松" = "Dexamethasone",
  "已缓解的SIRS" = "Resolved SIRS",
  "感染" = "Infection",
  "抗ACBP/DBI单抗" = "Anti-ACBP/DBI antibody",
  "无应答" = "Non-responder",
  "未处理" = "Untreated",
  "橘皮素" = "Tangeretin",
  "死亡" = "Dead",
  "没食子酸" = "Gallic acid",
  "溶血磷脂酸" = "Lysophosphatidic acid",
  "热杀死MRSA" = "Heat-killed MRSA",
  "热灭活粗糙型大肠杆菌" = "Heat-killed rough E. coli",
  "生酮饮食" = "Ketogenic diet",
  "疟疾感染后CLP" = "CLP after malaria",
  "真菌感染" = "Fungal infection",
  "类鼻疽" = "Melioidosis",
  "细菌性脓毒症" = "Bacterial sepsis",
  "老年" = "Aged",
  "胸腺素β4" = "Thymosin beta-4",
  "脑膜炎" = "Meningitis",
  "脑膜炎球菌败血症合并脑膜炎" = "Meningococcal sepsis with meningitis",
  "脓毒性休克" = "Septic shock",
  "脓毒性休克Xigris阳性反应者" = "Septic shock, Xigris responder",
  "脓毒性休克患者Xigris治疗后" = "Septic shock after Xigris",
  "脓毒症" = "Sepsis",
  "脓毒症6个月" = "Sepsis, 6 months",
  "脓毒症DIC" = "Septic DIC",
  "脓毒症免疫抑制" = "Sepsis-induced immunosuppression",
  "脓毒症心肌(尸检)" = "Septic myocardium (autopsy)",
  "脓毒症心肌病" = "Septic cardiomyopathy",
  "脓毒症恢复" = "Sepsis recovery",
  "苏拉明" = "Suramin",
  "血小板减少" = "Thrombocytopenia",
  "血必净" = "Xuebijing",
  "血流感染" = "Bloodstream infection",
  "西格列汀" = "Sitagliptin",
  "轻症脑膜炎球菌血症" = "Mild meningococcemia",
  "重症COVID-19" = "Severe COVID-19",
  "野生型" = "Wild type",
  "降钙素原" = "Procalcitonin",
  "青蒿琥酯" = "Artesunate",
  "非类鼻疽脓毒症" = "Non-melioidosis sepsis",
  "革兰阳性脓毒症" = "Gram-positive sepsis",
  "革兰阴性脓毒症" = "Gram-negative sepsis",
  "预处理后再次" = "Rechallenge after priming",
  "高LVEF" = "High LVEF",
  "高剂量ADSC" = "High-dose ADSC",
  "高应答者" = "High responder",
  "麝香酮" = "Muscone",
  "1型糖尿病" = "Type 1 diabetes",
  "B细胞缺陷" = "B-cell deficiency",
  "Tpl-2抑制剂" = "Tpl-2 inhibitor",
  "Xigris治疗前" = "Before Xigris",
  "Xigris阴性反应者" = "Xigris non-responder",
  "万古霉素" = "Vancomycin",
  "低MRSA" = "Low-dose MRSA",
  "低热杀死MRSA" = "Low-dose heat-killed MRSA",
  "假手术" = "Sham",
  "健康对照" = "Healthy control",
  "光滑型大肠杆菌" = "Smooth E. coli",
  "免疫抑制" = "Immunosuppression",
  "单次" = "Single challenge",
  "发病期" = "Acute phase",
  "呼吸道感染" = "Respiratory infection",
  "基础状态(LD/MR条件)" = "Baseline (LD/MR)",
  "多发性硬化" = "Multiple sclerosis",
  "妊娠期" = "Pregnancy",
  "存活" = "Alive",
  "存活者" = "Survivor",
  "季节性冠状病毒" = "Seasonal coronavirus",
  "川崎病" = "Kawasaki disease",
  "年轻" = "Young",
  "应答" = "Responder",
  "应答者" = "Responder",
  "心脏未发生血管麻痹的外科对照" = "Surgical control without vasoplegia",
  "心脏血管麻痹综合征" = "Vasoplegic syndrome",
  "急性胆管炎" = "Acute cholangitis",
  "感染 6h" = "Infection, 6 h",
  "慢性肝病" = "Chronic liver disease",
  "无感染炎症" = "Sterile inflammation",
  "未治疗" = "Untreated",
  "治疗前" = "Pretreatment",
  "活动期SIRS" = "Active SIRS",
  "流感" = "Influenza",
  "疟疾感染" = "Malaria",
  "稳定期肝硬化" = "Stable cirrhosis",
  "细菌-病毒混合感染" = "Bacterial-viral coinfection",
  "绒毛膜羊膜炎" = "Chorioamnionitis",
  "结核病" = "Tuberculosis",
  "缺血性心脏病" = "Ischemic heart disease",
  "耐受" = "Tolerance",
  "肝移植" = "Liver transplant",
  "肺损伤" = "Lung injury",
  "肿瘤" = "Tumor",
  "脑膜炎球菌" = "Meningococcus",
  "血小板不减少" = "No thrombocytopenia",
  "青少年皮肌炎" = "Juvenile dermatomyositis",
  "非复杂性脓毒症" = "Uncomplicated sepsis",
  "非感染性死亡" = "Non-infectious death",
  "非细菌性脓毒症" = "Non-bacterial sepsis",
  "非缺血性扩张型心肌病" = "Non-ischemic dilated cardiomyopathy",
  "非脓毒性休克" = "Non-septic shock",
  "非脓毒症" = "Non-sepsis",
  "非衰竭供心" = "Non-failing donor heart",
  "非衰竭对照心肌" = "Non-failing control myocardium",
  "革兰阳性" = "Gram-positive",
  "革兰阴性" = "Gram-negative",
  "黑色素瘤" = "Melanoma"
)

PHRASE <- c(
  LABEL,
  SAMPLE_DETAIL,
  SAMPLE_TYPE,
  STRATUM,
  "同个体重复测量（连续时间）" = "Repeated measures (continuous time)",
  "同个体配对（limma + duplicateCorrelation）" = "Paired within subject (limma + duplicateCorrelation)",
  "非配对连续时间（limma）" = "Unpaired time course (limma)",
  "小时" = "hours",
  "天" = "days",
  "脓毒性休克" = "septic shock",
  "脓毒症休克" = "septic shock",
  "脓毒症" = "sepsis",
  "健康对照" = "healthy control",
  "假手术" = "sham",
  "野生型" = "wild type",
  "未处理" = "untreated",
  "未治疗" = "untreated",
  "死亡" = "dead",
  "存活者" = "survivor",
  "存活" = "alive",
  "小鼠" = "mouse",
  "人源" = "",
  "患者" = "patients",
  "患儿" = "pediatric patients",
  "儿童" = "pediatric",
  "全血" = "whole blood",
  "白细胞" = "leukocytes",
  "一人一份样本" = "One sample per patient",
  "逻辑回归 glm(死亡 ~ 表达)。终点：" = "Logistic glm(death ~ expression). Endpoint: ",
  "逻辑回归：死亡 vs 存活（" = "Logistic regression: dead vs alive (",
  "Cox 回归（随访时间单位：days）：死亡 vs 存活。" = "Cox regression (time unit: days): dead vs alive. ",
  "HR>1 表示表达升高与死亡风险增加相关。" = "HR>1 means higher expression associates with death.",
  "OR>1 表示表达升高与死亡风险增加相关。" = "OR>1 means higher expression associates with death.",
  "正 logFC 表示 Case 更高。" = "Positive logFC means higher in Case.",
  "此对比不是死亡/存活。" = "This contrast is not dead vs alive.",
  "不是患者随访死亡/存活。" = "Not a patient-level mortality follow-up.",
  "心脏组织疾病类型比较，不是患者预后随访，故未做逻辑回归或 Cox。" = "Heart-tissue disease comparison, not patient-level follow-up; logistic/Cox not run.",
  "表型为 Responder / Non-Responder，不是死亡结局，故未做逻辑回归或 Cox。" = "Phenotype is responder vs non-responder, not mortality; logistic/Cox not run.",
  "全队列一人一份样本的逻辑回归见 LogisticOR 行。" = "Cohort-level one-sample-per-patient logistic regression is the LogisticOR row.",
  "28天死亡" = "28-day mortality",
  "30天死亡" = "30-day mortality",
  "院内死亡" = "in-hospital mortality",
  "ICU死亡" = "ICU mortality",
  "住院期间死亡(EXP)" = "in-hospital death (EXP)",
  "死亡/存活" = "dead/alive",
  "严重脓毒症" = "severe sepsis",
  "感染性休克" = "septic shock",
  "心源性休克" = "cardiogenic shock",
  "社区获得性肺炎" = "community-acquired pneumonia",
  "内毒素血症" = "endotoxemia",
  "多器官功能障碍综合征" = "MODS",
  "呼吸衰竭" = "respiratory failure",
  "免疫抑制" = "immunosuppression",
  "系统性炎症" = "systemic inflammation",
  "多发伤" = "polytrauma",
  "继发脓毒症" = "secondary sepsis",
  "纵向研究" = "longitudinal study",
  "入院第1天和第3天" = "hospital day 1 and day 3",
  "多菌种致死性脓毒症模型" = "polymicrobial lethal sepsis model",
  "盲肠结扎穿孔模型" = "CLP model",
  "心功能障碍模型" = "cardiac dysfunction model",
  "巨噬细胞炎症反应" = "macrophage inflammatory response",
  "脓毒症相关性脑病" = "sepsis-associated encephalopathy",
  "脓毒症相关脑病" = "sepsis-associated encephalopathy",
  "脓毒症相关" = "sepsis-related",
  "合并" = " with ",
  "对照" = "control",
  "脓毒症死亡 vs 其他SIRS/脓毒症结局" = "sepsis death vs other SIRS/sepsis outcomes",
  "脓毒症结局" = "sepsis outcome",
  "结局" = "outcome",
  "脓毒性休克患者" = "septic shock patients",
  "（" = "(",
  "）" = ")",
  "。" = ".",
  "，" = ",",
  "；" = ";"
)

PHENO <- c(
  "LPS诱导的内皮细胞炎症反应(脓毒症/感染性休克相关)" = "LPS-induced endothelial inflammation (sepsis/septic shock)",
  "SIRS;脓毒性休克;28天死亡" = "SIRS; septic shock; 28-day mortality",
  "严重脓毒症/脓毒性休克" = "Severe sepsis / septic shock",
  "儿童脓毒性休克（纵向研究，入院第1天和第3天）" = "Pediatric septic shock (longitudinal, hospital day 1 and 3)",
  "多发伤（ISS≥17）；继发脓毒症" = "Polytrauma (ISS>=17); secondary sepsis",
  "感染性休克与心源性休克" = "Septic shock and cardiogenic shock",
  "社区获得性肺炎引起的脓毒症" = "Sepsis secondary to community-acquired pneumonia",
  "系统性炎症(内毒素血症)/脓毒症相关免疫抑制" = "Systemic inflammation (endotoxemia) / sepsis-related immunosuppression",
  "脓毒性休克" = "Septic shock",
  "脓毒性休克;28天死亡" = "Septic shock; 28-day mortality",
  "脓毒症" = "Sepsis",
  "脓毒症；脓毒性休克；SIRS" = "Sepsis; septic shock; SIRS",
  "脓毒症(Sepsis)" = "Sepsis",
  "脓毒症（多菌种致死性脓毒症模型）" = "Sepsis (polymicrobial lethal model)",
  "脓毒症（小鼠模型）" = "Sepsis (mouse model)",
  "脓毒症(小鼠盲肠结扎穿孔模型)" = "Sepsis (mouse CLP)",
  "脓毒症/内毒素血症" = "Sepsis / endotoxemia",
  "脓毒症/内毒素血症心功能障碍模型" = "Sepsis / endotoxemia cardiac dysfunction",
  "脓毒症休克" = "Septic shock",
  "脓毒症休克模型(LPS诱导的感染性休克)" = "Septic shock model (LPS)",
  "脓毒症合并呼吸衰竭及多器官功能障碍综合征" = "Sepsis with respiratory failure and MODS",
  "脓毒症相关（LPS内毒素血症模型）" = "Sepsis-related (LPS endotoxemia)",
  "脓毒症相关内毒素血症模型（巨噬细胞炎症反应）" = "Sepsis-related endotoxemia (macrophage inflammation)",
  "脓毒症相关性脑病（脓毒症模型）" = "Sepsis-associated encephalopathy",
  "脓毒症相关脑病（SAE）" = "Sepsis-associated encephalopathy (SAE)"
)

DESIGN <- c(
  "同个体重复测量（连续时间）" = "Repeated measures (continuous time)",
  "同个体配对（limma + duplicateCorrelation）" = "Paired within subject (limma + duplicateCorrelation)",
  "非配对连续时间（limma）" = "Unpaired time course (limma)"
)

TIME_UNIT <- c("小时" = "hours", "天" = "days")

DE_COLS_ZH <- c(
  "数据集ID", "Case组", "Control组", "物种", "样本类型", "具体样本",
  "差异对比名", "模块", "Case样本量", "Control样本量",
  "Case组_原名", "Control组_原名", "对比说明", "数据集标题",
  "显著基因数_adjP0.05", "备注", "文件夹路径"
)
DE_COLS_EN <- c(
  "Dataset", "Case", "Control", "Species", "Sample_type", "Sample_detail",
  "Contrast", "Module", "N_case", "N_control",
  "Case_original", "Control_original", "Interpretation", "Title",
  "N_significant", "Note", "Folder"
)

TS_COLS_ZH <- c(
  "数据集ID", "分层", "物种", "测序类型", "GPL", "样本类型", "具体样本",
  "临床表型", "分析分组", "时间单位", "时间点", "时序样本数", "时序个体数",
  "检测基因数", "分析设计", "时间主效应显著基因数_FDR005",
  "时间与分组交互显著基因数_FDR005", "备注", "分析说明", "数据集标题",
  "PubMed", "文件夹路径"
)
TS_COLS_EN <- c(
  "Dataset", "Stratum", "Species", "Assay", "GPL", "Sample_type", "Sample_detail",
  "Phenotype", "Groups", "Time_unit", "Timepoints", "N_samples", "N_individuals",
  "N_genes", "Design", "N_sig_time", "N_sig_interaction", "Note", "Analysis_note",
  "Title", "PubMed", "Folder"
)

style_sheet <- function(wb, sheet, dtx) {
  nc <- ncol(dtx); nr <- nrow(dtx)
  freezePane(wb, sheet, firstRow = TRUE)
  if (nr >= 1L) addFilter(wb, sheet, rows = 1, cols = seq_len(nc))
  header <- createStyle(textDecoration = "bold", wrapText = TRUE, valign = "center",
                        fgFill = "#DCE6F1")
  wrap <- createStyle(wrapText = TRUE, valign = "top")
  addStyle(wb, sheet, header, rows = 1, cols = seq_len(nc), gridExpand = TRUE)
  if (nr >= 1L) {
    addStyle(wb, sheet, wrap, rows = 2:(nr + 1L), cols = seq_len(nc),
             gridExpand = TRUE, stack = TRUE)
  }
  nms <- names(dtx)
  widths <- pmax(12, nchar(nms) + 2)
  widths[nms %in% c("Note", "Interpretation", "Analysis_note")] <- 56
  widths[nms %in% c("Title", "Folder", "Phenotype")] <- 40
  widths[nms %in% c("Case", "Control", "Sample_detail")] <- 28
  setColWidths(wb, sheet, cols = seq_len(nc), widths = widths)
  setRowHeights(wb, sheet, rows = 1, heights = 22)
}

translate_de <- function(d) {
  d <- copy(d)
  d[, Case := apply_map(Case组, LABEL)]
  d[, Control := apply_map(Control组, LABEL)]
  d[, Sample_type := apply_map(样本类型, SAMPLE_TYPE)]
  d[, Sample_detail := apply_map(具体样本, SAMPLE_DETAIL)]
  d[, Case := apply_map(Case, PHRASE)]
  d[, Control := apply_map(Control, PHRASE)]
  d[, Sample_detail := apply_map(Sample_detail, PHRASE)]
  d[, Case_original := apply_map(Case组_原名, LABEL)]
  d[, Case_original := apply_map(Case_original, PHRASE)]
  d[, Control_original := apply_map(Control组_原名, LABEL)]
  d[, Control_original := apply_map(Control_original, PHRASE)]
  interp <- sprintf("Case '%s' vs Control '%s'. Positive logFC means higher in Case.", d$Case, d$Control)
  or_i <- which(d$差异对比名 == "LogisticOR")
  hr_i <- which(d$差异对比名 == "CoxHR")
  if (length(or_i)) interp[or_i] <- apply_map(d$对比说明[or_i], PHRASE)
  if (length(hr_i)) interp[hr_i] <- apply_map(d$对比说明[hr_i], PHRASE)
  d[, Interpretation := apply_map(interp, PHRASE)]
  note <- sprintf("Case: %s, %s. Control: %s, %s.", d$Case, d$Sample_detail, d$Control, d$Sample_detail)
  if (length(or_i)) {
    note[or_i] <- paste0(
      "One sample per patient; logistic glm(death ~ expression). ",
      apply_map(d$对比说明[or_i], PHRASE)
    )
  }
  if (length(hr_i)) {
    note[hr_i] <- paste0(
      "One sample per patient; coxph(Surv(time, event) ~ expression). ",
      apply_map(d$对比说明[hr_i], PHRASE)
    )
  }
  note[d$数据集ID == "GSE216902"] <- paste0(
    sprintf("Case: %s, %s. Control: %s, %s. ", d$Case, d$Sample_detail, d$Control, d$Sample_detail)[d$数据集ID == "GSE216902"],
    "Phenotype is responder vs non-responder, not mortality; logistic/Cox not run."
  )
  note[d$数据集ID == "GSE79962"] <- paste0(
    sprintf("Case: %s, %s. Control: %s, %s. ", d$Case, d$Sample_detail, d$Control, d$Sample_detail)[d$数据集ID == "GSE79962"],
    "Heart-tissue disease comparison, not patient-level follow-up; logistic/Cox not run."
  )
  d[, Note := apply_map(note, PHRASE)]
  out <- data.table(
    Dataset = d$数据集ID,
    Case = d$Case,
    Control = d$Control,
    Species = d$物种,
    Sample_type = d$Sample_type,
    Sample_detail = d$Sample_detail,
    Contrast = d$差异对比名,
    Module = d$模块,
    N_case = d$Case样本量,
    N_control = d$Control样本量,
    Case_original = d$Case_original,
    Control_original = d$Control_original,
    Interpretation = d$Interpretation,
    Title = d$数据集标题,
    N_significant = d$显著基因数_adjP0.05,
    Note = d$Note,
    Folder = d$文件夹路径,
    analysis_id = d$analysis_id,
    result_kind = d$result_kind,
    Module_label = unname(MODULE_LABEL[as.character(d$中文模块)])
  )
  out[is.na(Module_label), Module_label := unname(MODULE_LABEL[as.character(Module)])]
  out
}

translate_ts <- function(d) {
  d <- copy(d)
  d[, Stratum := apply_map(分层, STRATUM)]
  d[, Sample_type := apply_map(样本类型, SAMPLE_TYPE)]
  d[, Sample_detail := apply_map(具体样本, SAMPLE_DETAIL)]
  d[, Phenotype := apply_map(临床表型, PHENO)]
  d[, Phenotype := apply_map(Phenotype, PHRASE)]
  d[, Time_unit := apply_map(时间单位, TIME_UNIT)]
  d[, Design := apply_map(分析设计, DESIGN)]
  grp <- nz(d$分析分组)
  n_int <- d$时间与分组交互显著基因数_FDR005
  note <- sprintf(
    "Longitudinal analysis of %s %s at %s %s (n=%s individuals, %s samples)%s. Design: %s. Time-main-effect genes (FDR<0.05): %s; time x group interaction genes: %s.",
    ifelse(is.na(d$Phenotype), "samples", d$Phenotype),
    ifelse(is.na(d$Sample_detail), "", d$Sample_detail),
    ifelse(is.na(d$时间点), "", d$时间点),
    ifelse(is.na(d$Time_unit), "", d$Time_unit),
    ifelse(is.na(d$时序个体数), "NA", as.character(d$时序个体数)),
    ifelse(is.na(d$时序样本数), "NA", as.character(d$时序样本数)),
    ifelse(is.na(grp) | !nzchar(grp), "", paste0(", groups: ", grp)),
    ifelse(is.na(d$Design), "time-course limma", d$Design),
    ifelse(is.na(d$时间主效应显著基因数_FDR005), "NA", as.character(d$时间主效应显著基因数_FDR005)),
    ifelse(is.na(n_int), "NA", as.character(n_int))
  )
  data.table(
    Dataset = d$数据集ID,
    Stratum = d$Stratum,
    Species = d$物种,
    Assay = d$测序类型,
    GPL = d$GPL,
    Sample_type = d$Sample_type,
    Sample_detail = d$Sample_detail,
    Phenotype = d$Phenotype,
    Groups = apply_map(apply_map(d$分析分组, LABEL), PHRASE),
    Time_unit = d$Time_unit,
    Timepoints = d$时间点,
    N_samples = d$时序样本数,
    N_individuals = d$时序个体数,
    N_genes = d$检测基因数,
    Design = d$Design,
    N_sig_time = d$时间主效应显著基因数_FDR005,
    N_sig_interaction = d$时间与分组交互显著基因数_FDR005,
    Note = note,
    Analysis_note = note,
    Title = d$数据集标题,
    PubMed = d$PubMed,
    Folder = d$文件夹路径,
    ts_id = d$ts_id
  )
}

stopifnot(file.exists(XLSX_ZH), file.exists(DB_PATH))
if (!file.exists(XLSX_ZH_KEEP)) {
  file.copy(XLSX_ZH, XLSX_ZH_KEEP)
  cat("backed up Chinese xlsx ->", XLSX_ZH_KEEP, "\n")
}

con_meta <- dbConnect(duckdb::duckdb(), dbdir = DB_PATH, read_only = TRUE)
old_an <- as.data.table(dbGetQuery(con_meta, "SELECT * FROM analysis"))
dbDisconnect(con_meta, shutdown = TRUE)

# Always translate from the Chinese backup so this script is re-runnable
# analysis_id / ts_id follow the original DuckDB ingest order
zh_de <- rbindlist(lapply(
  c("差异表达", "外部刺激", "基因扰动", "预后分析"),
  function(sh) {
    d <- as.data.table(read.xlsx(XLSX_ZH_KEEP, sheet = sh))
    d[, 中文模块 := sh]
    d
  }
), fill = TRUE)
zh_de[, analysis_id := .I]
zh_de[, result_kind := fcase(
  差异对比名 == "LogisticOR", "OR",
  差异对比名 == "CoxHR", "HR",
  default = "limma"
)]
en_de <- translate_de(zh_de)

zh_ts <- as.data.table(read.xlsx(XLSX_ZH_KEEP, sheet = "时间序列"))
zh_ts[, ts_id := .I]
en_ts <- translate_ts(zh_ts)

xlsx_de <- rbindlist(lapply(
  c("差异表达", "外部刺激", "基因扰动", "预后分析", "miRNA_ncRNA"),
  function(sh) {
    d <- as.data.table(read.xlsx(XLSX_ZH_KEEP, sheet = sh))
    d[, 中文模块 := sh]
    d[, analysis_id := NA_integer_]
    d[, result_kind := NA_character_]
    translate_de(d)[, `:=`(sheet = sh, analysis_id = NULL, result_kind = NULL)]
  }
), fill = TRUE)
xlsx_ts <- copy(en_ts)[, ts_id := NULL]

# Overlay DuckDB-aligned IDs for the four mRNA DE-like sheets
for (sh in c("差异表达", "外部刺激", "基因扰动", "预后分析")) {
  lab <- unname(MODULE_LABEL[sh])
  sub <- en_de[Module_label == lab]
  if (nrow(sub)) {
    xlsx_de <- rbind(
      xlsx_de[sheet != sh],
      sub[, `:=`(sheet = sh, analysis_id = NULL, result_kind = NULL)],
      fill = TRUE
    )
  }
}

note <- data.table(
  Item = c(
    "generated", "language", "Case / Control", "Sample columns", "logFC",
    "Time series", "Chinese source"
  ),
  Description = c(
    as.character(Sys.time()),
    "English catalog for the online mRNA database. miRNA/ncRNA is listed here but not loaded into DuckDB.",
    "Case is the treatment/disease/focal arm; Control is the baseline. Labels omit species and biosample when those have their own columns.",
    "Species / Sample_type / Sample_detail",
    "limma contrast is Case minus Control; positive logFC means higher in Case.",
    "Time-course analyses (time main effect, time x group, group main, patient slope), not two-group DE.",
    basename(XLSX_ZH_KEEP)
  )
)
sum_mod <- xlsx_de[, {
  lab <- unname(MODULE_LABEL[sheet[1]])
  if (is.na(lab) || !nzchar(lab)) lab <- sheet[1]
  .(
    Module_label = lab,
    Module = Module[1],
    N_contrasts = .N,
    N_GSE = uniqueN(Dataset),
    Human = uniqueN(Dataset[Species == "Human"]),
    Mouse = uniqueN(Dataset[Species == "Mouse"]),
    Median_N_significant = as.numeric(median(N_significant, na.rm = TRUE)),
    Mean_N_significant = round(mean(N_significant, na.rm = TRUE), 1)
  )
}, by = sheet]
sum_mod[, sheet := NULL]
sum_ts <- data.table(
  Module_label = "Time series",
  Module = "Timeseries",
  N_contrasts = nrow(xlsx_ts),
  N_GSE = uniqueN(xlsx_ts$Dataset),
  Human = uniqueN(xlsx_ts$Dataset[xlsx_ts$Species == "Human"]),
  Mouse = uniqueN(xlsx_ts$Dataset[xlsx_ts$Species == "Mouse"]),
  Median_N_significant = as.numeric(median(xlsx_ts$N_sig_time, na.rm = TRUE)),
  Mean_N_significant = round(mean(xlsx_ts$N_sig_time, na.rm = TRUE), 1)
)
sum_mod <- rbind(sum_mod, sum_ts, fill = TRUE)

wb <- createWorkbook()
add_df <- function(name, dt) {
  addWorksheet(wb, name)
  writeData(wb, name, dt)
  style_sheet(wb, name, dt)
}
add_df("Notes", note)
add_df("Summary", sum_mod)
all_de <- copy(xlsx_de)
all_de[, sheet := NULL]
setcolorder(all_de, intersect(DE_COLS_EN, names(all_de)))
add_df("All contrasts", all_de)

sheet_map <- c(
  "差异表达" = "Differential expression",
  "外部刺激" = "External stimulus",
  "基因扰动" = "Genetic perturbation",
  "预后分析" = "Prognosis",
  "miRNA_ncRNA" = "miRNA_ncRNA"
)
for (zh in names(sheet_map)) {
  sub <- xlsx_de[sheet == zh]
  sub[, sheet := NULL]
  setcolorder(sub, intersect(DE_COLS_EN, names(sub)))
  add_df(sheet_map[[zh]], sub)
}
ts_out <- copy(xlsx_ts)
setcolorder(ts_out, intersect(TS_COLS_EN, names(ts_out)))
add_df("Time series", ts_out)
saveWorkbook(wb, XLSX_EN, overwrite = TRUE)
# Serving copy used by the English website: same content, original filename
file.copy(XLSX_EN, XLSX_ZH, overwrite = TRUE)
cat("wrote", XLSX_EN, "and replaced", XLSX_ZH, "with English\n")

left_han <- function(dt, cols) {
  rbindlist(lapply(cols, function(cn) {
    if (!cn %in% names(dt)) return(NULL)
    v <- unique(nz(dt[[cn]]))
    v <- v[has_han(v)]
    if (!length(v)) return(NULL)
    data.table(column = cn, n = length(v), example = paste(head(v, 5), collapse=" | "))
  }), fill = TRUE)
}
cat("remaining Han in EN DE:\n"); print(left_han(xlsx_de, names(xlsx_de)))
cat("remaining Han in EN TS:\n"); print(left_han(xlsx_ts, setdiff(names(xlsx_ts), "Folder")))

# ----- DuckDB catalogs in English -----
con <- dbConnect(duckdb::duckdb(), dbdir = DB_PATH)
on.exit(try(dbDisconnect(con, shutdown = TRUE), silent = TRUE), add = TRUE)

cat_de_db <- copy(en_de)
cat_de_db[, `:=`(analysis_id = NULL)] # keep analysis_id actually - useful
# keep analysis_id in catalog for joins
if (dbExistsTable(con, "catalog_de")) dbRemoveTable(con, "catalog_de")
if (dbExistsTable(con, "catalog_timeseries")) dbRemoveTable(con, "catalog_timeseries")
dbWriteTable(con, "catalog_de", as.data.frame(en_de), overwrite = TRUE)
dbWriteTable(con, "catalog_timeseries", as.data.frame(en_ts), overwrite = TRUE)

an <- copy(old_an)
if ("module_label" %in% names(an) && !"module_zh" %in% names(an)) {
  setnames(an, c("module_label", "case_group", "control_group"),
           c("module_zh", "case_zh", "control_zh"), skip_absent = TRUE)
}
an <- merge(
  an,
  en_de[, .(
    analysis_id,
    module_label_new = Module_label,
    sample_type_new = Sample_type,
    sample_detail_new = Sample_detail,
    case_new = Case,
    control_new = Control
  )],
  by = "analysis_id",
  all.x = TRUE
)
an <- merge(
  an,
  en_ts[, .(
    ts_id,
    stratum_new = Stratum,
    ts_sample_type = Sample_type,
    ts_sample_detail = Sample_detail
  )],
  by = "ts_id",
  all.x = TRUE
)
an[!is.na(module_label_new), module_zh := module_label_new]
an[!is.na(sample_type_new), sample_type := sample_type_new]
an[!is.na(sample_detail_new), sample_detail := sample_detail_new]
an[!is.na(case_new), case_zh := case_new]
an[!is.na(control_new), control_zh := control_new]
an[!is.na(stratum_new), stratum := stratum_new]
an[!is.na(ts_sample_type) & is.na(sample_type_new), sample_type := ts_sample_type]
an[!is.na(ts_sample_detail) & is.na(sample_detail_new), sample_detail := ts_sample_detail]
an[module == "Timeseries", module_zh := "Time series"]

setnames(an, c("module_zh", "case_zh", "control_zh"),
         c("module_label", "case_group", "control_group"), skip_absent = TRUE)
drop <- intersect(c(
  "module_label_new", "sample_type_new", "sample_detail_new", "case_new",
  "control_new", "stratum_new", "ts_sample_type", "ts_sample_detail"
), names(an))
if (length(drop)) an[, (drop) := NULL]

if (dbExistsTable(con, "analysis")) dbRemoveTable(con, "analysis")
dbWriteTable(con, "analysis", as.data.frame(an), overwrite = TRUE)
dbExecute(con, "CREATE INDEX idx_analysis_acc ON analysis (accession)")
dbExecute(con, "CREATE INDEX idx_catalog_de_acc ON catalog_de (Dataset)")
dbExecute(con, "CREATE INDEX idx_catalog_ts_acc ON catalog_timeseries (Dataset)")

dbExecute(con, "DROP VIEW IF EXISTS v_de")
dbExecute(con, "DROP VIEW IF EXISTS v_or_hr")
dbExecute(con, "DROP VIEW IF EXISTS v_ts_slope")
dbExecute(con, "
CREATE VIEW v_de AS
SELECT
  a.module_label AS module,
  a.module AS module_key,
  a.accession AS dataset,
  a.contrast,
  a.stratum,
  a.species,
  a.sample_type,
  a.sample_detail,
  a.case_group,
  a.control_group,
  a.n_case,
  a.n_control,
  d.gene, d.gene_key, d.logFC, d.p_value, d.fdr,
  a.analysis_id
FROM de d
JOIN analysis a USING (analysis_id)
")
dbExecute(con, "
CREATE VIEW v_or_hr AS
SELECT
  a.module_label AS module,
  a.accession AS dataset,
  a.contrast,
  a.species,
  a.sample_type,
  a.sample_detail,
  a.case_group,
  a.control_group,
  a.n_case,
  a.n_control,
  o.gene, o.gene_key, o.effect, o.ci_low, o.ci_high, o.p_value, o.fdr, o.status,
  a.analysis_id, a.result_kind
FROM or_hr o
JOIN analysis a USING (analysis_id)
")
dbExecute(con, "
CREATE VIEW v_ts_slope AS
SELECT
  a.accession AS dataset,
  a.stratum,
  a.species,
  a.sample_type,
  a.sample_detail,
  s.gene, s.gene_key, s.mean_slope, s.n_patients, s.slope_t, s.slope_p, s.slope_fdr,
  s.mean_rho, s.median_rho, a.analysis_id
FROM ts_slope s
JOIN analysis a USING (analysis_id)
")

chk <- dbGetQuery(con, "
SELECT module_label, sample_type, sample_detail, case_group, control_group, stratum
FROM analysis LIMIT 8
")
print(chk)
han_an <- dbGetQuery(con, "
SELECT count(*) AS n FROM analysis
WHERE regexp_matches(coalesce(module_label,'') || coalesce(sample_type,'') ||
      coalesce(sample_detail,'') || coalesce(case_group,'') ||
      coalesce(control_group,'') || coalesce(stratum,''), '\\\\p{Han}')
")
cat("analysis rows still containing Han:", han_an$n, "\n")
tnf <- dbGetQuery(con, "
SELECT module, dataset, contrast, sample_type, sample_detail, case_group, control_group, logFC, fdr
FROM v_de WHERE gene_key='TNF' ORDER BY fdr NULLS LAST LIMIT 5
")
print(tnf)
dbExecute(con, "CHECKPOINT")
cat("done\n")
