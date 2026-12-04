#!/usr/bin/env python3
"""Build the callable meta-analysis filter catalog.

Outputs
  data/meta_filter/meta_filter_levels.csv     selection order
  data/meta_filter/meta_analysis_tags.csv     one row per analysis
  data/meta_filter/meta_filter_options.csv    dropdown values and dataset counts

An empty parent field means that level is still All.
Selecting treatment Fungal matches treatment_family == Fungal.
"""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "sepsis_expr_offline.duckdb"
TS_INFO = ROOT / "data" / "clinical_info" / "ts_clinical_info_en.csv"
OUT = ROOT / "data" / "meta_filter"
MIN_DATASETS = 3

SAMPLE = {
    "全血": "Whole blood",
    "全血 (腹腔)": "Whole blood",
    "全血 (肺部)": "Whole blood",
    "血液": "Whole blood",
    "全血来源RNA": "Whole blood",
    "全血白细胞(PAXgene)": "Whole blood",
    "外周血": "Peripheral blood",
    "血浆": "Plasma",
    "血清": "Serum",
    "外泌体": "Exosome",
    "尿液": "Urine",
    "PBMC": "PBMC",
    "单核细胞": "Monocyte",
    "CD14+单核细胞": "Monocyte",
    "CD68+单核细胞": "Monocyte",
    "中性粒细胞": "Neutrophil",
    "外周粒细胞": "Neutrophil",
    "多形核白细胞": "Neutrophil",
    "白细胞": "Leukocyte",
    "单核来源巨噬细胞": "Monocyte-derived macrophage",
    "人巨噬细胞": "Macrophage",
    "THP-1": "THP-1",
    "dTHP-1": "dTHP-1",
    "HUVEC": "HUVEC",
    "HT-29": "HT-29",
    "脂肪": "Adipose",
    "BMDM": "BMDM",
    "腹腔巨噬细胞": "Peritoneal macrophage",
    "腹腔细胞": "Peritoneal cell",
    "肺": "Lung",
    "肾": "Kidney",
    "全肾": "Kidney",
    "肝": "Liver",
    "肝组织": "Liver",
    "心": "Heart",
    "脾": "Spleen",
    "海马": "Hippocampus",
    "肺内皮细胞": "Lung endothelium",
    "树突状细胞": "Dendritic cell",
    "B细胞": "B cell",
    "CD4 T细胞": "CD4 T cell",
    "CD8 T细胞": "CD8 T cell",
    "NK细胞": "NK cell",
    "血小板": "Platelet",
    "肾上腺": "Adrenal",
    "骨骼肌": "Skeletal muscle",
    "脑": "Brain",
    "脑干": "Brainstem",
    "腓肠肌": "Gastrocnemius",
    "肠上皮细胞": "Intestinal epithelium",
    "小胶质细胞": "Microglia",
    "BV2": "BV2",
    "Kupffer细胞": "Kupffer cell",
    "肺泡巨噬细胞": "Alveolar macrophage",
    "中性粒细胞-骨髓": "Bone-marrow neutrophil",
    "中性粒细胞-外周血": "Blood neutrophil",
    "脾中性粒细胞": "Splenic neutrophil",
    "脾巨噬细胞": "Splenic macrophage",
    "骨髓": "Bone marrow",
    "结肠": "Colon",
    "胸腺": "Thymus",
    "淋巴结": "Lymph node",
    "小肠": "Small intestine",
    "皮肤": "Skin",
    "潘氏细胞": "Paneth cell",
    "肾内皮细胞": "Kidney endothelium",
    "肾内皮": "Kidney endothelium",
    "脑内皮细胞": "Brain endothelium",
    "RAW264.7": "RAW264.7",
    "MH-S": "MH-S",
    "MLE-12": "MLE-12",
    "MSC": "MSC",
}
CLASS = {
    "血液": "Blood",
    "细胞": "Cell",
    "组织": "Tissue",
    "尿液": "Urine",
    "Blood": "Blood",
    "Cell": "Cell",
    "Tissue": "Tissue",
}
STRATUM_SAMPLE = {
    "LU": "Lung",
    "BR": "Brain",
    "BM": "Bone marrow",
    "PBMC": "PBMC",
    "ILN": "Lymph node",
    "SI": "Small intestine",
    "SK": "Skin",
    "LI": "Liver",
    "CO": "Colon",
    "SP": "Spleen",
    "KI": "Kidney",
    "TH": "Thymus",
}
LPS_BROAD = {"Untreated", "Healthy control", "Saline", "Control", "Naive", "PBS"}
BAD_CASE = re.compile(r"耐受|tolerance|抑制剂|inhibitor|亚群|exosome|外泌体", re.I)


ZH = {
    "未处理": "Untreated",
    "健康对照": "Healthy control",
    "假手术": "Sham",
    "模型对照": "Model control",
    "盐水": "Saline",
    "地塞米松": "Dexamethasone",
    "西格列汀": "Sitagliptin",
    "非脓毒症": "Non-sepsis",
    "脓毒症": "Sepsis",
    "脓毒性休克": "Septic shock",
}


PHRASES = {
    "主动脉巨噬细胞,每样本18-20条主动脉混合": "Aortic macrophages (18-20 aortas pooled per sample)",
    "脾脏记忆P14 CD8 T细胞": "Splenic memory P14 CD8 T cells",
    "脓毒性休克患者Xigris治疗后": "Septic shock after Xigris",
    "小鼠脑组织分离的小胶质细胞": "Microglia isolated from mouse brain",
    "CD14+单核细胞; CD4 T细胞; CD8 T细胞; B细胞": "CD14+ monocytes; CD4 T cells; CD8 T cells; B cells",
    "脑膜炎球菌败血症合并脑膜炎": "Meningococcal sepsis with meningitis",
    "非缺血性扩张型心肌病": "Non-ischemic dilated cardiomyopathy",
    "CD16bright/CD62Ldim 亚群": "CD16bright/CD62Ldim subset",
    "低剂量耐甲氧西林金葡菌": "Low-dose MRSA",
    "D-半乳糖胺攻击+TCP预": "D-galactosamine challenge with TCP pretreatment",
    "心脏血管麻痹综合征": "Cardiac vasoplegia syndrome",
    "CLP+地塞米松+IgG": "CLP+dexamethasone+IgG",
    "抗ACBP/DBI单抗": "Anti-ACBP/DBI monoclonal antibody",
    "毛细血管后微静脉": "Postcapillary venules",
    "肝窦内皮细胞": "Liver sinusoidal endothelial cells",
    "全身性肺炎球菌病": "Systemic pneumococcal disease",
    "细菌-病毒混合感染": "Mixed bacterial-viral infection",
    "青少年皮肌炎": "Juvenile dermatomyositis",
    "粗糙型大肠杆菌": "Rough E. coli",
    "光滑型大肠杆菌": "Smooth E. coli",
    "革兰阴性脓毒症": "Gram-negative sepsis",
    "革兰阳性脓毒症": "Gram-positive sepsis",
    "非类鼻疽脓毒症": "Non-melioidosis sepsis",
    "非细菌性脓毒症": "Non-bacterial sepsis",
    "细菌性脓毒症": "Bacterial sepsis",
    "非脓毒症创伤": "Non-septic trauma",
    "脓毒症心肌病": "Septic cardiomyopathy",
    "脓毒症免疫抑制": "Sepsis immunosuppression",
    "脓毒症恢复期": "Sepsis recovery",
    "非复杂性脓毒症": "Uncomplicated sepsis",
    "脓毒性休克第1天": "Septic shock day 1",
    "脓毒性休克第3天": "Septic shock day 3",
    "非脓毒性休克": "Non-septic shock",
    "稳定期肝硬化": "Stable cirrhosis",
    "急性胆管炎": "Acute cholangitis",
    "慢性肝病": "Chronic liver disease",
    "绒毛膜羊膜炎": "Chorioamnionitis",
    "季节性冠状病毒": "Seasonal coronavirus",
    "呼吸道感染": "Respiratory infection",
    "血流感染": "Bloodstream infection",
    "红髓巨噬细胞": "Red-pulp macrophages",
    "肝星状细胞": "Hepatic stellate cells",
    "肝巨噬细胞": "Hepatic macrophages",
    "肺巨噬细胞": "Lung macrophages",
    "心巨噬细胞": "Cardiac macrophages",
    "脑巨噬细胞": "Brain macrophages",
    "肾巨噬细胞": "Kidney macrophages",
    "管周毛细血管": "Peritubular capillaries",
    "CD45+浸润细胞": "CD45+ infiltrating cells",
    "THP-1巨噬细胞": "THP-1 macrophages",
    "中性粒细胞-外周血": "Peripheral-blood neutrophils",
    "中性粒细胞-骨髓": "Bone-marrow neutrophils",
    "中性粒细胞-血液": "Blood neutrophils",
    "中性粒细胞-脾": "Splenic neutrophils",
    "脾中性粒细胞": "Splenic neutrophils",
    "脾巨噬细胞": "Splenic macrophages",
    "单核来源巨噬细胞": "Monocyte-derived macrophages",
    "腹腔巨噬细胞": "Peritoneal macrophages",
    "肺泡巨噬细胞": "Alveolar macrophages",
    "肠上皮细胞": "Intestinal epithelial cells",
    "树突状细胞": "Dendritic cells",
    "肾内皮细胞": "Kidney endothelial cells",
    "脑内皮细胞": "Brain endothelial cells",
    "肺内皮细胞": "Lung endothelial cells",
    "肝细胞": "Hepatocytes",
    "Kupffer细胞": "Kupffer cells",
    "潘氏细胞": "Paneth cells",
    "巨核细胞": "Megakaryocytes",
    "小胶质细胞": "Microglia",
    "人巨噬细胞": "Macrophages",
    "CD133+细胞": "CD133+ cells",
    "CD14+单核细胞": "CD14+ monocytes",
    "CD68+单核细胞": "CD68+ monocytes",
    "CD4 T细胞": "CD4 T cells",
    "CD8 T细胞": "CD8 T cells",
    "B细胞缺陷": "B-cell deficiency",
    "B细胞": "B cells",
    "NK细胞": "NK cells",
    "多形核白细胞": "Neutrophils",
    "外周粒细胞": "Granulocytes",
    "中性粒细胞": "Neutrophils",
    "单核细胞": "Monocytes",
    "白细胞": "Leukocytes",
    "血小板不减少": "Without thrombocytopenia",
    "血小板减少": "Thrombocytopenia",
    "血小板": "Platelets",
    "全血白细胞(PAXgene)": "PAXgene whole-blood leukocytes",
    "全血来源RNA": "Whole-blood RNA",
    "全血 (肺部)": "Whole blood (lung)",
    "全血 (腹腔)": "Whole blood (abdominal)",
    "全血": "Whole blood",
    "外周血": "Peripheral blood",
    "血浆": "Plasma",
    "血清": "Serum",
    "外泌体": "Exosomes",
    "尿液": "Urine",
    "背侧海马": "Dorsal hippocampus",
    "腹侧海马": "Ventral hippocampus",
    "海马": "Hippocampus",
    "肾小动脉": "Renal arterioles",
    "肾小球": "Glomeruli",
    "肾组织": "Kidney tissue",
    "肾内皮": "Kidney endothelium",
    "全肾": "Whole kidney",
    "肾上腺": "Adrenal gland",
    "肝组织": "Liver tissue",
    "肠道组织": "Intestinal tissue",
    "骨骼肌": "Skeletal muscle",
    "腓肠肌": "Gastrocnemius",
    "脑干": "Brainstem",
    "淋巴结": "Lymph node",
    "胸腺": "Thymus",
    "结肠": "Colon",
    "小肠": "Small intestine",
    "皮肤": "Skin",
    "脂肪": "Adipose",
    "骨髓": "Bone marrow",
    "盲肠": "Cecum",
    "肿瘤": "Tumor",
    "脑": "Brain",
    "肺": "Lung",
    "肝": "Liver",
    "肾": "Kidney",
    "心": "Heart",
    "脾": "Spleen",
    "IFN-γ敲除+SEB": "IFN-γ knockout + SEB",
    "IFN-γ敲除+PBS": "IFN-γ knockout + PBS",
    "IL-17敲除+SEB": "IL-17 knockout + SEB",
    "IL-17敲除+PBS": "IL-17 knockout + PBS",
    "MEK抑制剂+LPS": "MEK inhibitor + LPS",
    "Tpl-2抑制剂+LPS": "Tpl-2 inhibitor + LPS",
    "A2aR拮抗剂": "A2aR antagonist",
    "LPS+黄芩苷": "LPS+baicalin",
    "LPS后感染": "Infection after LPS",
    "LPS+盐水": "LPS+saline",
    "CLP+皮质酮": "CLP+corticosterone",
    "CLP+盐水": "CLP+saline",
    "抗生素+CLP": "Antibiotics+CLP",
    "标准CLP": "Standard CLP",
    "轻度CLP": "Mild CLP",
    "CLP高LVEF": "CLP with high LVEF",
    "LPS耐受": "LPS tolerance",
    "中剂量ADSC": "Medium-dose ADSC",
    "低剂量ADSC": "Low-dose ADSC",
    "高剂量ADSC": "High-dose ADSC",
    "低反应者前": "Low responders, before",
    "低反应者后": "Low responders, after",
    "高反应者前": "High responders, before",
    "高反应者后": "High responders, after",
    "Xigris阳性反应者": "Xigris responders",
    "Xigris阴性反应者": "Xigris non-responders",
    "耐甲氧西林金葡菌": "MRSA",
    "金葡菌": "S. aureus",
    "大肠杆菌": "E. coli",
    "肺炎链球菌": "S. pneumoniae",
    "猪链球菌": "S. suis",
    "创伤弧菌": "V. vulnificus",
    "真菌感染": "Fungal infection",
    "万古霉素": "Vancomycin",
    "克拉霉素": "Clarithromycin",
    "利奈唑胺": "Linezolid",
    "卡铂": "Carboplatin",
    "地塞米松": "Dexamethasone",
    "西格列汀": "Sitagliptin",
    "橘皮素": "Tangeretin",
    "没食子酸": "Gallic acid",
    "溶血磷脂酸": "Lysophosphatidic acid",
    "青蒿琥酯": "Artesunate",
    "苏拉明": "Suramin",
    "血必净": "Xuebijing",
    "降钙素原": "Procalcitonin",
    "胸腺素β4": "Thymosin beta-4",
    "生酮饮食": "Ketogenic diet",
    "健康未刺激": "Healthy, unstimulated",
    "健康对照": "Healthy control",
    "未处理": "Untreated",
    "假手术": "Sham",
    "模型对照": "Model control",
    "盐水": "Saline",
    "雄性对照": "Male control",
    "雌性对照": "Female control",
    "雄性脓毒症": "Male sepsis",
    "雌性脓毒症": "Female sepsis",
    "脓毒症未刺激": "Sepsis, unstimulated",
    "脓毒症创伤": "Septic trauma",
    "脓毒症恢复": "Sepsis recovery",
    "脓毒症DIC": "Sepsis with DIC",
    "脓毒症期": "Sepsis phase",
    "脓毒性休克": "Septic shock",
    "非脓毒症": "Non-sepsis",
    "脓毒症": "Sepsis",
    "类鼻疽": "Melioidosis",
    "已缓解的SIRS": "Resolved SIRS",
    "活动期SIRS": "Active SIRS",
    "多发性硬化": "Multiple sclerosis",
    "1型糖尿病": "Type 1 diabetes",
    "川崎病": "Kawasaki disease",
    "结核病": "Tuberculosis",
    "黑色素瘤": "Melanoma",
    "肝移植": "Liver transplant",
    "流感": "Influenza",
    "妊娠期": "Pregnancy",
    "脑膜炎球菌": "Meningococcus",
    "脑膜炎": "Meningitis",
    "缺血性心脏病": "Ischemic heart disease",
    "非衰竭供心": "Non-failing donor heart",
    "革兰阳性": "Gram-positive",
    "革兰阴性": "Gram-negative",
    "发病期": "Disease phase",
    "年轻": "Young",
    "老年": "Older",
    "存活": "Alive",
    "死亡": "Dead",
    "应答者": "Responders",
    "不应答": "Non-responders",
    "应答": "Response",
    "单次": "Single dose",
    "PCI第10天": "PCI day 10",
}


def en_text(value: str | None) -> str:
    text = re.sub(r"\(\d+\)", "", value or "")
    text = re.sub(r"\s+", " ", text).strip(" .")
    if not text:
        return ""
    if text in ZH:
        return ZH[text]
    for src, dest in sorted(PHRASES.items(), key=lambda item: len(item[0]), reverse=True):
        text = text.replace(src, dest)
    return text


def clean_label(value: str | None) -> str:
    return en_text(value)


def sample_name(raw: str | None) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    return SAMPLE.get(text, en_text(text))


def sample_class(raw: str | None) -> str:
    return CLASS.get((raw or "").strip(), "")


def route_of(note: str, family: str) -> str:
    text = note or ""
    if family == "Clinical":
        return "in vivo"
    if re.search(r"in vitro", text, re.I):
        return "in vitro"
    if re.search(r"intraperitoneal|intravenous|in vivo|clinical study", text, re.I):
        return "in vivo"
    if family in {"CLP", "Polymicrobial"}:
        return "in vivo"
    return "unspecified"


def time_bin_of(note: str, contrast: str) -> str:
    text = f"{note or ''} {contrast or ''}"
    if re.search(r"\b\d+(?:\.\d+)?\s*d(?:ays?)?\b|\bday\s*\d+", text, re.I):
        return "late"
    note_h = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*h\b", note or "", re.I) if float(x) > 0]
    con_h = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)h\b", contrast or "", re.I) if float(x) > 0]
    con_h += [
        float(x)
        for x in re.findall(r"(?:^|[_\.])t(\d+(?:\.\d+)?)\b", contrast or "", re.I)
        if float(x) > 0
    ]
    hours = con_h or note_h
    if not hours:
        return "unspecified"
    if all(h <= 6 for h in hours):
        return "early"
    if all(h >= 12 for h in hours):
        return "late"
    if len(set(hours)) == 1:
        h = hours[0]
        if h <= 6:
            return "early"
        if h >= 12:
            return "late"
        return "intermediate"
    return "mixed"


def experimental_family(model: str, case_en: str) -> tuple[str, str] | None:
    blob = f"{model} {case_en}".lower()
    model_l = (model or "").lower()
    if model in {"Fecal peritonitis", "Cecal slurry", "CASP"} or "fecal peritonitis" in blob:
        return "Polymicrobial", "Polymicrobial"
    if model == "CLP" or model_l.startswith("clp") or case_en == "CLP":
        return "CLP", "CLP"
    if model == "LPS" or case_en == "LPS" or model_l.startswith("lps"):
        return "LPS", "LPS"
    if "fumigatus" in blob or "a. fumigatus" in blob:
        return "Fungal", "A. fumigatus"
    if "albicans" in blob or "c. albicans" in blob or "candida" in blob:
        return "Fungal", "C. albicans"
    if model_l.startswith("s.aureus") or "s. aureus" in blob or "aureus" in blob:
        return "Bacterial", "S. aureus"
    if model in {"E.coli", "E. coli"} or case_en in {"E. coli", "E.coli"}:
        return "Bacterial", "E. coli"
    if model == "S.pneumoniae" or "pneumoniae" in blob:
        return "Bacterial", "S. pneumoniae"
    if model == "V.vulnificus" or "vulnificus" in blob:
        return "Bacterial", "V. vulnificus"
    if model == "Streptococcus":
        return "Bacterial", "Streptococcus"
    if model == "Mixed bacteria":
        return "Bacterial", "Mixed bacteria"
    return None


def load_ts_info() -> dict[str, list[dict[str, str]]]:
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    if not TS_INFO.exists():
        return grouped
    with TS_INFO.open(newline="") as handle:
        for row in csv.DictReader(handle):
            grouped[row["GSE ID"]].append(row)
    return grouped


def ts_treatment(note: str) -> tuple[str, str]:
    head = (note or "").split(",")[0].strip().lower()
    if head.startswith("clinical"):
        return "Clinical", "Clinical"
    if "fecal peritonitis" in head or head.startswith("cs "):
        return "Polymicrobial", "Polymicrobial"
    if head.startswith("clp"):
        return "CLP", "CLP"
    if "s. aureus" in head or "aureus" in head:
        return "Bacterial", "S. aureus"
    if "e. coli" in head or "expec" in head:
        return "Bacterial", "E. coli"
    if "poly" in head and "lps" in head:
        return "Stimulus", "Poly(I:C)+LPS"
    if "lps" in head:
        return "LPS", "LPS"
    if "tnf" in head:
        return "Stimulus", "TNF"
    return "Other", clean_label(note.split(",")[0]) or "Unspecified"


def ts_route(note: str, family: str) -> str:
    text = note or ""
    if re.search(r"in vitro", text, re.I):
        return "in vitro"
    if re.search(r"intravenous|intraperitoneal|in vivo", text, re.I):
        return "in vivo"
    if family == "Clinical":
        return "in vivo"
    return "unspecified"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB), read_only=True)
    columns = [
        "analysis_id",
        "module",
        "contrast_type",
        "contrast",
        "accession",
        "species",
        "sample_type",
        "sample_detail",
        "case_group",
        "control_group",
        "case_en",
        "control_en",
        "model",
        "note",
        "stratum",
        "n_case",
        "n_control",
    ]
    raw = con.execute(
        f"""
        SELECT {", ".join(columns)}
        FROM analysis
        WHERE module IN (
            'Differential expression',
            'External stimulus',
            'Time series',
            'Prognosis'
        )
        """
    ).fetchall()
    ts_info = load_ts_info()
    tags: list[dict[str, str]] = []

    for record in raw:
        row = dict(zip(columns, record))
        tagged = tag_row(row, ts_info)
        if tagged:
            tags.append(tagged)

    write_levels()
    write_tags(tags)
    options = build_options(tags)
    write_options(options)
    print(f"tags {len(tags)}")
    print(f"options {len(options)}")
    leftover = sorted(
        {
            value
            for row in tags + options
            for value in row.values()
            if any("\u4e00" <= ch <= "\u9fff" for ch in str(value))
        }
    )
    if leftover:
        print("remaining Chinese:")
        for value in leftover:
            print(" ", value)
    print(f"eligible treatment contrasts {sum(1 for row in options if row['choice_level']=='contrast' and row['eligible']=='1' and row['species']=='' and row['sample']=='')}")


def tag_row(row: dict, ts_info: dict[str, list[dict[str, str]]]) -> dict[str, str] | None:
    module = row["module"]
    if module == "Differential expression":
        return tag_de(row)
    if module == "External stimulus":
        return tag_stimulus(row)
    if module == "Prognosis":
        return tag_prognosis(row)
    if module == "Time series":
        return tag_time(row, ts_info)
    return None


def base_tag(row: dict) -> dict[str, str]:
    return {
        "analysis_id": str(row["analysis_id"]),
        "accession": row["accession"] or "",
        "module": row["module"],
        "treatment_family": "",
        "treatment": "",
        "contrast": "",
        "contrast_broad": "",
        "species": row["species"] or "",
        "sample_class": sample_class(row["sample_type"]),
        "sample": sample_name(row["sample_detail"]),
        "route": "unspecified",
        "time_bin": "unspecified",
        "effect_table": "de",
        "effect_field": "logFC",
        "effect_type": "logFC",
    }


def reject_pair(case_en: str, ctrl_en: str, case_raw: str) -> bool:
    if not case_en or not ctrl_en or case_en == ctrl_en:
        return True
    if BAD_CASE.search(case_en) or BAD_CASE.search(case_raw or ""):
        return True
    if re.search(r"\blps\b", ctrl_en, re.I) and case_en == "LPS":
        return True
    return False


def tag_de(row: dict) -> dict[str, str] | None:
    case_en = clean_label(row["case_en"]) or clean_label(row["case_group"])
    ctrl_en = clean_label(row["control_en"]) or clean_label(row["control_group"])
    model = row["model"] or ""
    if model == "Clinical sampling" or (not model and case_en in {"Sepsis", "Septic shock", "SIRS"}):
        if reject_pair(case_en, ctrl_en, row["case_group"] or ""):
            return None
        tag = base_tag(row)
        tag["treatment_family"] = "Clinical"
        tag["treatment"] = "Clinical"
        tag["contrast"] = f"{case_en} vs {ctrl_en}"
        broad_ctrl = {"Healthy control", "Untreated", "Non-sepsis"}
        if case_en == "Sepsis" and ctrl_en in broad_ctrl:
            tag["contrast_broad"] = "Sepsis vs control"
        elif case_en == "Septic shock" and ctrl_en in {"Healthy control", "Untreated"}:
            tag["contrast_broad"] = "Septic shock vs control"
        else:
            tag["contrast_broad"] = tag["contrast"]
        tag["route"] = "in vivo"
        return tag

    found = experimental_family(model, case_en)
    if not found:
        return None
    if reject_pair(case_en, ctrl_en, row["case_group"] or ""):
        return None
    family, treatment = found
    tag = base_tag(row)
    tag["treatment_family"] = family
    tag["treatment"] = treatment
    tag["contrast"] = f"{treatment} vs {ctrl_en}"
    if family == "Fungal" and ctrl_en in LPS_BROAD:
        tag["contrast_broad"] = "Fungal vs control"
    elif family in {"LPS", "Bacterial", "Stimulus"} and ctrl_en in LPS_BROAD:
        tag["contrast_broad"] = f"{treatment} vs control"
    elif family == "CLP" and ctrl_en == "Sham":
        tag["contrast_broad"] = "CLP vs Sham"
    elif family == "Polymicrobial" and ctrl_en in LPS_BROAD | {"Sham"}:
        tag["contrast_broad"] = "Polymicrobial vs control"
    else:
        tag["contrast_broad"] = tag["contrast"]
    tag["route"] = route_of(row["note"] or "", family)
    tag["time_bin"] = time_bin_of(row["note"] or "", row["contrast"] or "")
    return tag


def tag_stimulus(row: dict) -> dict[str, str] | None:
    case_en = clean_label(row["case_en"]) or clean_label(row["case_group"])
    ctrl_en = clean_label(row["control_en"]) or clean_label(row["control_group"])
    if reject_pair(case_en, ctrl_en, row["case_group"] or ""):
        return None
    found = experimental_family(row["model"] or "", case_en)
    if found and found[0] in {"LPS", "CLP", "Bacterial", "Fungal", "Polymicrobial"}:
        family, treatment = found
    else:
        family, treatment = "Stimulus", case_en
    tag = base_tag(row)
    tag["treatment_family"] = family
    tag["treatment"] = treatment
    tag["contrast"] = f"{treatment} vs {ctrl_en}"
    if ctrl_en in LPS_BROAD | {"Model control", "Sham"}:
        tag["contrast_broad"] = f"{treatment} vs control"
    else:
        tag["contrast_broad"] = tag["contrast"]
    tag["route"] = route_of(row["note"] or "", family)
    tag["time_bin"] = time_bin_of(row["note"] or "", row["contrast"] or "")
    return tag


def tag_prognosis(row: dict) -> dict[str, str] | None:
    kind = row["contrast_type"]
    effect = {
        "contrast": ("de", "logFC", "logFC", "Dead vs Alive"),
        "logistic_or": ("or_hr", "effect", "logOR", "Dead vs Alive (odds ratio)"),
        "cox_hr": ("or_hr", "effect", "logHR", "Dead vs Alive (hazard ratio)"),
    }.get(kind)
    if not effect:
        return None
    table, field, effect_type, contrast = effect
    tag = base_tag(row)
    tag["treatment_family"] = "Mortality"
    tag["treatment"] = "Mortality"
    tag["contrast"] = contrast
    tag["contrast_broad"] = contrast
    tag["route"] = "in vivo"
    tag["effect_table"] = table
    tag["effect_field"] = field
    tag["effect_type"] = effect_type
    if not tag["sample"]:
        tag["sample_class"] = tag["sample_class"] or "Blood"
    return tag


def tag_time(row: dict, ts_info: dict[str, list[dict[str, str]]]) -> dict[str, str] | None:
    endpoint = {
        "time_trend": ("Time trend", "de", "logFC", "logFC"),
        "patient_slope": ("Patient slope", "patient_slope", "mean_slope", "slope"),
        "group_main": ("Group main effect", "de", "logFC", "logFC"),
        "time_x_group": ("Time by group", "de", "logFC", "logFC"),
    }.get(row["contrast_type"])
    if not endpoint:
        return None
    contrast, table, field, effect_type = endpoint
    series = ts_info.get(row["accession"] or "", [])
    note = ""
    sample = ""
    sample_cls = ""
    species = row["species"] or ""
    stratum_sample = STRATUM_SAMPLE.get((row["stratum"] or "").upper(), "")
    if stratum_sample:
        matched = [item for item in series if item.get("Sample") == stratum_sample]
        chosen = matched[0] if matched else None
    elif len({item.get("Sample") for item in series}) == 1 and series:
        chosen = series[0]
    else:
        chosen = series[0] if len(series) == 1 else None
    if chosen:
        note = chosen.get("Note") or ""
        sample = chosen.get("Sample") or ""
        sample_cls = chosen.get("Sample class") or ""
        species = chosen.get("Species") or species
        family, treatment = ts_treatment(note)
    elif series:
        family, treatment = ts_treatment(series[0].get("Note") or "")
        note = series[0].get("Note") or ""
    else:
        family, treatment = "Other", "Unspecified"
    tag = base_tag(row)
    tag["species"] = species
    tag["sample_class"] = sample_cls or tag["sample_class"]
    tag["sample"] = sample or stratum_sample or tag["sample"]
    tag["treatment_family"] = family
    tag["treatment"] = treatment
    tag["contrast"] = contrast
    tag["contrast_broad"] = contrast
    tag["route"] = ts_route(note, family)
    tag["time_bin"] = "unspecified"
    tag["effect_table"] = table
    tag["effect_field"] = field
    tag["effect_type"] = effect_type
    return tag


def write_levels() -> None:
    levels = [
        ("1", "module", "Analysis", "yes", "", "Differential expression, External stimulus, Time series, or Prognosis"),
        ("2", "treatment", "Treatment", "yes", "", "Unselected lower levels stay All and are pooled. Fungal matches every fungal agent."),
        ("3", "contrast", "Contrast", "yes", "largest contrast", "Sets the direction of the effect. Odds ratios and hazard ratios stay separate from logFC."),
        ("4", "species", "Species", "no", "All", "Human or Mouse. All pools both."),
        ("5", "sample", "Sample", "no", "All", "Organ, tissue, or cell type. All pools every sample still in the pool."),
        ("6", "route", "Route", "no", "All", "in vivo or in vitro. Hidden when the current pool has only one route."),
        ("7", "time_bin", "Time", "no", "All", "early is <=6 h; late is >=12 h or measured in days. Hidden for clinical, prognosis, and time series."),
        ("8", "gene", "Gene", "yes", "", "Entered by the user. Not stored in this catalog."),
    ]
    path = OUT / "meta_filter_levels.csv"
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["step", "level_key", "label", "required", "default", "rule"])
        writer.writerows(levels)


def write_tags(tags: list[dict[str, str]]) -> None:
    fields = [
        "analysis_id",
        "accession",
        "module",
        "treatment_family",
        "treatment",
        "contrast",
        "contrast_broad",
        "species",
        "sample_class",
        "sample",
        "route",
        "time_bin",
        "effect_table",
        "effect_field",
        "effect_type",
    ]
    path = OUT / "meta_analysis_tags.csv"
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in sorted(tags, key=lambda item: int(item["analysis_id"])):
            writer.writerow(row)


def count_rows(rows: list[dict[str, str]]) -> tuple[int, int]:
    return len({row["accession"] for row in rows if row["accession"]}), len(rows)


def option_row(parent: dict[str, str], level: str, value: str, rows: list[dict[str, str]], match_field: str) -> dict[str, str]:
    datasets, analyses = count_rows(rows)
    item = {
        "module": parent.get("module", ""),
        "treatment": parent.get("treatment", ""),
        "contrast": parent.get("contrast", ""),
        "species": parent.get("species", ""),
        "sample": parent.get("sample", ""),
        "route": parent.get("route", ""),
        "time_bin": parent.get("time_bin", ""),
        "choice_level": level,
        "choice_value": value,
        "match_field": match_field,
        "n_datasets": str(datasets),
        "n_analyses": str(analyses),
        "eligible": "1" if datasets >= MIN_DATASETS else "0",
    }
    return item


def subgroup(rows: list[dict[str, str]], **filters: str) -> list[dict[str, str]]:
    kept = []
    for row in rows:
        if all(row.get(key, "") == value for key, value in filters.items()):
            kept.append(row)
    return kept


def build_options(tags: list[dict[str, str]]) -> list[dict[str, str]]:
    options: list[dict[str, str]] = []
    modules = sorted({row["module"] for row in tags})
    for module in modules:
        module_rows = subgroup(tags, module=module)
        options.append(option_row({}, "module", module, module_rows, "module"))
        treatments = sorted({row["treatment"] for row in module_rows})
        families = sorted({row["treatment_family"] for row in module_rows if row["treatment_family"] == "Fungal"})
        for treatment in treatments:
            treatment_rows = subgroup(module_rows, treatment=treatment)
            options.append(option_row({"module": module}, "treatment", treatment, treatment_rows, "treatment"))
            add_contrast_options(options, {"module": module, "treatment": treatment}, treatment_rows)
        for family in families:
            family_rows = subgroup(module_rows, treatment_family=family)
            options.append(option_row({"module": module}, "treatment", "Fungal", family_rows, "treatment_family"))
            add_contrast_options(options, {"module": module, "treatment": "Fungal"}, family_rows)
    return options


def add_contrast_options(options: list[dict[str, str]], parent: dict[str, str], rows: list[dict[str, str]]) -> None:
    broad_values = sorted({row["contrast_broad"] for row in rows})
    specific_values = sorted({row["contrast"] for row in rows})
    seen = set()
    for value in broad_values:
        matched = [row for row in rows if row["contrast_broad"] == value]
        options.append(option_row(parent, "contrast", value, matched, "contrast_broad"))
        seen.add(value)
        add_optional_levels(options, {**parent, "contrast": value}, matched)
    for value in specific_values:
        if value in seen:
            continue
        matched = [row for row in rows if row["contrast"] == value]
        datasets, _ = count_rows(matched)
        broad_n = max(
            (count_rows([row for row in rows if row["contrast_broad"] == row0["contrast_broad"]])[0] for row0 in matched[:1]),
            default=0,
        )
        if datasets < MIN_DATASETS or datasets == broad_n:
            continue
        options.append(option_row(parent, "contrast", value, matched, "contrast"))
        add_optional_levels(options, {**parent, "contrast": value}, matched)


def add_optional_levels(options: list[dict[str, str]], parent: dict[str, str], rows: list[dict[str, str]]) -> None:
    for level, field in (
        ("species", "species"),
        ("sample", "sample"),
        ("route", "route"),
        ("time_bin", "time_bin"),
    ):
        values = sorted({row[field] for row in rows if row[field] and row[field] != "unspecified"})
        if level == "route":
            values = sorted({row[field] for row in rows if row[field] in {"in vivo", "in vitro"}})
        if level == "time_bin":
            values = sorted({row[field] for row in rows if row[field] in {"early", "late", "intermediate"}})
        for value in values:
            matched = [row for row in rows if row[field] == value]
            options.append(option_row(parent, level, value, matched, field))
    for species in sorted({row["species"] for row in rows if row["species"]}):
        species_rows = [row for row in rows if row["species"] == species]
        species_parent = {**parent, "species": species}
        for field, level in (("sample", "sample"), ("route", "route"), ("time_bin", "time_bin")):
            if field == "route":
                values = sorted({row[field] for row in species_rows if row[field] in {"in vivo", "in vitro"}})
            elif field == "time_bin":
                values = sorted({row[field] for row in species_rows if row[field] in {"early", "late", "intermediate"}})
            else:
                values = sorted({row[field] for row in species_rows if row[field]})
            for value in values:
                matched = [row for row in species_rows if row[field] == value]
                options.append(option_row(species_parent, level, value, matched, field))
        for sample in sorted({row["sample"] for row in species_rows if row["sample"]}):
            sample_rows = [row for row in species_rows if row["sample"] == sample]
            sample_parent = {**species_parent, "sample": sample}
            for field, level, allowed in (
                ("route", "route", {"in vivo", "in vitro"}),
                ("time_bin", "time_bin", {"early", "late", "intermediate"}),
            ):
                values = sorted({row[field] for row in sample_rows if row[field] in allowed})
                for value in values:
                    matched = [row for row in sample_rows if row[field] == value]
                    options.append(option_row(sample_parent, level, value, matched, field))


def write_options(options: list[dict[str, str]]) -> None:
    fields = [
        "module",
        "treatment",
        "contrast",
        "species",
        "sample",
        "route",
        "time_bin",
        "choice_level",
        "choice_value",
        "match_field",
        "n_datasets",
        "n_analyses",
        "eligible",
    ]
    path = OUT / "meta_filter_options.csv"
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in options:
            writer.writerow(row)


if __name__ == "__main__":
    main()
