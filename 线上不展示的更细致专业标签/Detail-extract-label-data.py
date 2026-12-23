#%%

import os
import re
import json
import tempfile
import pandas as pd
import multiprocessing
from functools import partial
from openpyxl import load_workbook
os.environ['TEMP'] = r"D:\Temp"
os.environ['TMP'] = r"D:\Temp"
tempfile.tempdir = r"D:\Temp"

# =========================
# 配置区（你自己改路径）
# =========================
RULE_PATH = r"规则表/各省份升学路径细分.xlsx"

# 支持：单个文件 或 目录
INPUT_PATH = r"D:\2026年全国招生计划合并-0915.xlsx"
OUTPUT_DIR = r"C:\Users\kaopuai\PycharmProjects\WelcomeScreen\ABC\output\26招生计划打标版.xlsx"

# =========================
# 输出开关（保留原脚本逻辑）
# =========================
# 开关A：是否写回/显示“专业全称”列（只影响输出列，不影响内部用于匹配的合成文本）
SW_SHOW_MAJOR_FULLNAME = False

# 开关B：是否聚合细分标签到一列（';'分隔）
# True：只输出聚合列；不输出“原文字段”列；不生成各标签单独列
# False：保持原输出（多标签列 + 原文字段列）
SW_AGGREGATE_LABELS = True
OUT_COL_AGG_LABELS = "专业标签"  # 聚合输出列名（开关B=True时生效）

# 规则表列名
RULE_COL_PROVINCE = "省份"
RULE_COL_LABEL = "细分标签"
RULE_COL_KEYS = "提取字段"

# DB 数据列名（按你的目标脚本保留）
DB_COL_PROVINCE = "生源地"
DB_COL_MAJOR_NAME = "专业名称"
DB_COL_MAJOR_DIR = "院校名称"
DB_COL_MAJOR_REMARK = "专业备注"
DB_COL_SCHOOL = "院校名称"
DB_COL_TUITION = "学费"  # 可不存在；仅中外合作学费 JSON 逻辑启用且列存在时使用

# 备用字段列：可能某些文件没有该列；没有也不报错，视为全空不用
DB_COL_SPARES = [
    "专业组备注",
    "",
    "批次",
    "",
    "",
]

# 写回列
DB_COL_MAJOR_FULLNAME = "专业全称"
OUT_COL_HITS = "原文字段"

# =========================
# 中外合作 JSON 兜底逻辑（默认不强制要求 JSON 存在，避免影响原脚本运行）
# =========================
# True  = 启用：若 JSON 文件存在，则按配置剔除“中外合作”；若文件不存在，仅打印 WARN 并跳过。
# False = 不启用。
ENABLE_REMOVE_ZHONGWAI_BY_SCHOOL_JSON = True
ZHONGWAI_NEGATIVE_JSON_PATH = r"规则表/中外标签否定.json"

ENABLE_REMOVE_ZHONGWAI_BY_SCHOOL_TUITION_JSON = True
ZHONGWAI_TUITION_LIMIT_JSON_PATH = r"规则表/中外合作学费限制.json"

# =========================
# 中外合作院校 JSON 补标逻辑
# =========================
# True  = 启用：若当前行“院校名称”命中 JSON 学校名单，最终补打“中外合作”标签。
# False = 不启用。
ENABLE_ADD_ZHONGWAI_BY_SCHOOL_JSON = True

# JSON 支持格式：
# 1) ["宁波诺丁汉大学", "西交利物浦大学"]
# 2) {"schools": ["宁波诺丁汉大学", "西交利物浦大学"]}
# 3) {"宁波诺丁汉大学": true, "西交利物浦大学": true}
# 4) [{"院校名称": "宁波诺丁汉大学"}, {"school": "西交利物浦大学"}]
ZHONGWAI_SCHOOL_JSON_PATH = r"规则表/中外合作办学院校.json"

# exact：院校名称归一化后完全一致才命中；
# contains：一方包含另一方也命中，适合 Excel 院校名称带括号、校区、项目说明的情况。
ZHONGWAI_SCHOOL_JSON_MATCH_MODE = "exact"

# =========================
# 院校级正向关键词（院校 + 关键词 → 补标，只对指定院校生效）
# =========================
# 规则表的关键词是“整省通用”的；有些词只对某所学校成立，不能整省放开，就写在这个 JSON 里：
# 院校名归一化后精确一致，且匹配文本里含关键词，才补对应标签。
# True  = 启用；False = 不启用。
ENABLE_ADD_LABEL_BY_SCHOOL_KEYWORD = True
SCHOOL_KEYWORD_JSON_PATH = r"规则表/院校级正向关键词.json"

# =========================
# 常量 / 正则
# =========================
NATIONAL_GONGFEI_SCHOOLS = {
    "华东师范大学",
    "华中师范大学",
    "北京师范大学(珠海校区)",
    "北京师范大学",
    "西南大学",
    "陕西师范大学",
    "东北师范大学",
}

# 新疆特殊
RE_YOUSHI = re.compile(r"优师专项")
RE_DINGXIANG_JOB = re.compile(r"定向(.+?)就业")

# 标签常量
HAINAN_ETHNIC_LABEL = "民族班"
HAINAN_PREP_LABEL = "预科班"
CONFLICT_PUBLIC_NORMAL_LABEL = "公费师范"
CONFLICT_NORMAL_TEACHER_LABEL = "师范"
CONFLICT_YOUSHI_SPECIAL_LABEL = "优师专项"
CONFLICT_GAOXIAO_SPECIAL_LABEL = "高校专项"
CONFLICT_GUOJIA_SPECIAL_LABEL = "国家专项"
CONFLICT_DIFANG_SPECIAL_LABEL = "地方专项"
CONFLICT_ZHONGWAI_LABEL = "中外合作"
SCHOOL_ENTERPRISE_LABEL = "校企合作"
FREE_MEDICAL_LABEL = "免费医学"
FREE_MEDICAL_DIRECTIONAL_TOKEN = "定向"
FREE_MEDICAL_INVALID_DIRECTIONAL_FOLLOW = "培养军"
SPECIAL_SEGMENT_BREAK_CHARS = ",，。；;:：()（）【】[]<>《》、/\\|+-"

# 省份级排除规则（保留目标脚本原逻辑）
EXCLUDE_LABEL_BY_PATTERN = {
    "海南": [
        ("预科班", re.compile(r"预科班[（(]\s*民族班\s*[)）]")),
    ]
}

# 冲突裁决（keep > drop，保留目标脚本原逻辑）
CONFLICT_KEEP_RULES = [
    ("定向培养军士生", "定向就业"),
    ("定向医学生", "定向就业"),
]

# 优师专项特殊例外：公费师范（含优师专项）这类文本，本质仍按“公费师范”保留。
KEEP_PUBLIC_NORMAL_WITH_YOUSHI_CONTEXT = re.compile(r"(?<!不)含优师专项(?:计划)?")

NEG_CONTEXT_GUOJIA_SPECIAL_WITH_HAN = re.compile(
    r"含[^,，。；;:：()（）【】\[\]<>《》、/\\|+\-]{0,5}国家专项(?:计划)?"
)
NEG_CONTEXT_DIFANG_SPECIAL_WITH_GUOJIA = re.compile(r"国家及地方专项")
NEG_CONTEXT_GAOXIAO_SPECIAL_LIAONING = re.compile(
    r"(?:符合高水平运动队,高校专项(?:计划)?资格|含高校专项)"
)
NEG_CONTEXT_PREP_SPECIAL_INVALID = re.compile(
    r"区域教育均衡专项计划,?省属高校少数民族预科"
)
NEG_CONTEXT_PREP_EXEMPT = re.compile(r"免预科(?:班)?")
NEG_CONTEXT_SCHOOL_ENTERPRISE_UNION_INVALID = re.compile(r"校企联合实验室")
NEG_CONTEXT_FREE_MEDICAL_YI_INVALID = re.compile(r"(?:动物医学|兽医)")
NEG_CONTEXT_FREE_MEDICAL_DIRECTIONAL_INVALID = re.compile(r"非西藏生源定向西藏就业")

# 公费否定语境：用于阻断“公费xxx”类标签
NEG_CONTEXT_GONGFEI = re.compile(
    r"(?:不招收|不招|不录取|不予录取|不接收|不收|禁止|不得|不允许|非|不包含)"
    r"[^,，。；;:：()（）【】\[\]\s]{0,8}"
    r"(?:公费师范生|公费师范|公费农科生|公费医学|公费)"
)

# “公费师范”的否定语境，同时也判定为不属于“师范”
NEG_CONTEXT_PUBLIC_NORMAL_FOR_SHIFAN = re.compile(
    r"(?:"
    r"(?:公费师范(?:生)?)[^,，。；;:：()（）【】\[\]<>《》、/\\|+\-\s]{0,5}(?:除外|不含|不包括|不包含)"
    r")|(?:"
    r"(?:除外|不含|不包括|不招|不招收|不允许|不录取|不予录取|不接收|不收|禁止|不得|非|不包含)"
    r"[^,，。；;:：()（）【】\[\]<>《》、/\\|+\-\s]{0,5}公费师范(?:生)?"
    r")"
)

NEG_CONTEXT_ZHONGWAI = re.compile(
    r"(?:"
    r"(?:中外合作(?:办学|专业|项目|方向)?|国际班(?:项目|方向)?)[^,，。；;:：()（）【】\[\]\s]{0,0}(?:除外|不含|不包括|不包含|排除)"
    r")|(?:"
    r"(?:除外|不含|不包括|不包含|排除|非|不是)[^,，。；;:：()（）【】\[\]\s]{0,0}(?:中外合作(?:办学|专业|项目|方向)?|国际班(?:项目|方向)?)"
    r")"
)

NEG_PREFIX_GONGFEI = {"非", "不"}
NEG_PREFIX_SHIFAN = {"非"}
SHIFAN_EXCLUDE_SUFFIXES = ("学院", "大学", "专科", "高等", "学校", "院校")
NEG_CONTEXT_SHIFAN = re.compile(
    r"(?:"
    r"(?:师范(?:专业|类)?)[^,，。；;:：()（）【】\[\]<>《》、/\\|+\-\s]{0,5}(?:除外|不含|不包括|不包含)"
    r")|(?:"
    r"(?:除外|不含|不包括|不包含|不招|不招收)[^,，。；;:：()（）【】\[\]<>《》、/\\|+\-\s]{0,5}师范(?:专业|类)?"
    r")"
)

# 校企合作：xx 可以包含括号，但不能跨越逗号/句号/分号/冒号/顿号/斜杠等其他符号。
SCHOOL_ENTERPRISE_COMPANY_RE = re.compile(
    r"与(?P<company>[^,，。；;:：【】\[\]<>《》、/\|+\-\s]+?公司)(?P<action>合作|联合培养)"
)

# 南疆单列、对口援疆计划组合误判处理
# 注意：本正则用于 norm_text_for_match 后的文本，此时“、/，”已经统一成英文逗号。
# 业务规则：
# - “南疆单列、对口援疆计划”这个组合片段本身作为垃圾证据处理；
# - 不用这个组合片段命中“南疆单列”，也不用这个组合片段命中“对口援疆”；
# - 如果文本其他位置再次出现“南疆单列计划”或“对口援疆计划”，则按其他位置的有效信息正常命中。
NANJIANG_DUIKOU_COMBO_RE = re.compile(r"南疆单列,?对口援疆计划")

# “含小语种、国家公费师范生”垃圾信息处理
# 注意：norm_text_for_match 后“、/，”会统一成英文逗号，空格会被移除。
# 业务规则：
# - “含小语种、国家公费师范生”整个组合片段仅视为说明性垃圾信息；
# - 不能用该片段中的“国家公费师范生 / 公费师范”等文字触发任何公费师范标签；
# - 如果同一行其他位置独立再次出现“国家公费师范生”，仍允许正常匹配。
XIAOYUZHONG_GUOJIA_GONGFEI_GARBAGE_RE = re.compile(
    r"含小语种,?国家公费师范生"
)

# 通用固定垃圾信息列表
# 后续如果发现新的“固定文本型”垃圾信息，只需要在这里新增一行即可。
GARBAGE_PHRASES = [
    "含综合评价",
    "不包含:公费师范生计划",
    "含预科",
    "师范分院",
    "国家及地方专项、南疆单列、对口援疆",
]

# =========================
# 文本归一化 + 专业全称合成
# =========================
_symbol_map = {
    "（": "(", "）": ")",
    "【": "[", "】": "]",
    "，": ",", "、": ",",
    "；": ";", "：": ":",
    "－": "-", "—": "-", "–": "-",
    "＋": "+", "／": "/", "．": ".",
    "\u200b": "", "\xa0": "", "\u3000": "",
    "“": "", "”": "", "‘": "", "’": "",
    "。": "", "！": "", "？": "",
    "　": " ", "\t": " ",
}
_symbol_re = re.compile("|".join(map(re.escape, _symbol_map.keys())))
_space_re = re.compile(r"\s+")


def unify_symbols(s: str) -> str:
    if not s:
        return ""
    return _symbol_re.sub(lambda m: _symbol_map[m.group(0)], str(s))


def apply_synonyms(s: str) -> str:
    if not s:
        return ""
    s = str(s)
    s = re.sub(r"含[：:]", "包含专业:", s)
    s = re.sub(r"(包)*包含专业(专业)*", "包含专业", s)
    s = s.replace("国家专项计划组", "国家专项计划")
    s = s.replace("中外合作办学组", "中外合作办学")
    s = s.replace("中外合作办学或合作项目组", "中外合作办学")
    s = s.replace("中外合作办学或合作项目", "中外合作办学")
    s = s.replace("合作项目组", "合作项目")
    return s


def remove_all_spaces(s: str) -> str:
    if not s:
        return ""
    s = str(s).replace("\u200b", "").replace("\xa0", "").replace("\u3000", "")
    return _space_re.sub("", s)


def norm_text_for_match(s: str) -> str:
    return remove_all_spaces(unify_symbols(apply_synonyms(s)))


# 通用固定垃圾信息正则：脚本启动时只编译一次，避免逐行重复编译影响批量处理速度。
_NORMALIZED_GARBAGE_PHRASES = [
    norm_text_for_match(x)
    for x in GARBAGE_PHRASES
    if x and norm_text_for_match(x)
]
GENERIC_GARBAGE_RE = (
    re.compile("|".join(re.escape(x) for x in _NORMALIZED_GARBAGE_PHRASES))
    if _NORMALIZED_GARBAGE_PHRASES
    else None
)


def clean_nanjiang_duikou_combo_garbage_text(text: str) -> str:
    """
    清理“南疆单列、对口援疆计划”组合片段。

    这个组合片段通常来自批次/计划大类拼接，不作为最终标签证据。
    清理原则：
    - 组合片段本身不触发“南疆单列”；
    - 组合片段本身不触发“对口援疆”；
    - 文本其他位置如果再次出现“南疆单列计划”或“对口援疆计划”，仍然保留并参与规则匹配。

    示例1：
    国家及地方专项、南疆单列、对口援疆计划本科一批-单列类(注：(智能建造...)(南疆单列计划))
    => 清理组合片段后，括号里的“南疆单列计划”保留
    => 可命中：南疆单列

    示例2：
    国家及地方专项、南疆单列、对口援疆计划本科一批-单列类(注：(定向)(对口援疆计划，面向吐鲁番市招生))
    => 清理组合片段后，括号里的“对口援疆计划，面向吐鲁番市招生”保留
    => 可命中：对口援疆
    """
    if not text:
        return text
    return NANJIANG_DUIKOU_COMBO_RE.sub("", text)


def clean_xiaoyuzhong_guojia_gongfei_garbage_text(text: str) -> str:
    """
    清理“含小语种、国家公费师范生”垃圾组合片段。

    仅删除该组合片段本身，不影响同一行其他位置独立出现的
    “国家公费师范生 / 公费师范”等有效信息。
    """
    if not text:
        return text
    return XIAOYUZHONG_GUOJIA_GONGFEI_GARBAGE_RE.sub("", text)


def clean_generic_garbage_text(text: str) -> str:
    """
    清理通用固定垃圾信息。

    维护方式：
    - 后续发现新的固定垃圾文本，只需要往 GARBAGE_PHRASES 里增加一行；
    - 这些垃圾片段会在专业标签匹配前从匹配文本中移除；
    - 同一行其他位置的有效信息仍会继续参与标签匹配；
    - 如果垃圾规则需要“模糊匹配/可变长度”，不要放进 GARBAGE_PHRASES，
      应单独写正则，避免误删正常文本。
    """
    if not text or GENERIC_GARBAGE_RE is None:
        return text
    return GENERIC_GARBAGE_RE.sub("", text)


def norm_text_for_dedup(s: str) -> str:
    return norm_text_for_match(s)


def build_major_fullname_db(major_name: str, major_dir: str, major_remark: str, spare_values: list[str] | None = None) -> str:
    """
    生成“专业全称”（用于规则匹配；SW_SHOW_MAJOR_FULLNAME=True 时也写回 Excel）：
    专业名称 + 专业方向 + 专业备注 + 备用字段；做同义词/符号统一/去空白后去重。
    """
    spare_values = spare_values or []
    pieces = [major_name, major_dir, major_remark] + list(spare_values)

    out_parts = []
    joined_norm = ""
    for p in pieces:
        p = get_str(p)
        if not p:
            continue
        p_show = norm_text_for_match(p)
        p_norm = norm_text_for_dedup(p_show)
        if not p_norm:
            continue
        if joined_norm and (p_norm in joined_norm):
            continue
        out_parts.append(p_show)
        joined_norm += p_norm
    return "".join(out_parts)

# =========================
# 工具函数
# =========================
def header_to_col(ws):
    m = {}
    for c in range(1, ws.max_column + 1):
        v = ws.cell(row=1, column=c).value
        if v is not None:
            m[str(v).strip()] = c
    return m


def ensure_col(ws, header_map, name):
    if name in header_map:
        return header_map[name]
    new_col = ws.max_column + 1
    ws.cell(row=1, column=new_col).value = name
    header_map[name] = new_col
    return new_col


def get_str(v):
    if v is None:
        return ""
    if isinstance(v, float) and v != v:  # pandas 空单元格是 NaN，不能让 str(NaN) -> "nan"
        return ""
    return str(v).strip()


def norm_prov_name(prov: str) -> str:
    """用于省份特殊规则判断：去掉常见后缀，不影响规则表查找。"""
    p = get_str(prov)
    for suf in ("省", "市"):
        if p.endswith(suf):
            p = p[:-1]
    p = p.replace("壮族自治区", "").replace("回族自治区", "").replace("维吾尔自治区", "").replace("自治区", "")
    return p.strip()


def split_multikey_cell(cell_text: str):
    if not cell_text:
        return []
    s = str(cell_text).strip()
    if not s:
        return []
    keys = []
    for line in re.split(r"[\r\n]+", s):
        line = line.strip()
        if not line:
            continue
        keys.extend([p.strip() for p in line.split("/") if p.strip()])
    return keys


def parse_key_expr(key: str):
    key = key.strip()
    if not key:
        return None
    if "+" in key:
        parts = [p.strip() for p in key.split("+") if p.strip()]
        return ("AND", parts, key) if parts else None
    return ("SINGLE", [key], key)


def is_wildcard_key(key: str):
    return ("XXX" in key) or ("xxx" in key) or ("X" in key) or ("x" in key)


def compile_wildcard_regex(key: str):
    esc = re.escape(key)
    esc = esc.replace(re.escape("XXX"), r"(.+?)")
    esc = esc.replace(re.escape("xxx"), r"(.+?)")
    esc = esc.replace(re.escape("X"), r"(.+?)")
    esc = esc.replace(re.escape("x"), r"(.+?)")
    return re.compile(esc)


def token_sort_key(item):
    return (len(item["match_raw"]), sum(len(p) for p in item["match_parts"]))


def is_index_in_regex_span(pattern, text: str, idx: int) -> bool:
    for match in pattern.finditer(text):
        if match.start() <= idx < match.end():
            return True
    return False


def remove_labels_from_pairs(matched_labels, hit_keys, remove_set):
    if not remove_set:
        return matched_labels, hit_keys
    pairs = [(lbl, hk) for lbl, hk in zip(matched_labels, hit_keys) if lbl not in remove_set]
    if not pairs:
        return [], []
    return [x[0] for x in pairs], [x[1] for x in pairs]


def add_label_once(matched_labels, hit_keys, label, hit_key):
    if label in matched_labels:
        return matched_labels, hit_keys
    matched_labels.append(label)
    hit_keys.append(hit_key)
    return matched_labels, hit_keys

# =========================
# 学费 / JSON 逻辑
# =========================
def parse_concrete_tuition_amount(value):
    """解析“学费”字段中的具体单一数值，返回元单位 float；区间/待定/按学分等返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)

    s = norm_text_for_match(str(value))
    if not s:
        return None
    if any(tok in s for tok in ("待定", "详见", "按照", "按", "标准", "审核", "审批", "另计", "咨询", "免费", "免学费")):
        return None

    s = s.replace(",", "")
    matches = list(re.finditer(r"\d+(?:\.\d+)?", s))
    if len(matches) != 1:
        return None

    m = matches[0]
    amount = float(m.group(0))
    if s[m.end():m.end() + 2].startswith("万"):
        amount *= 10000
    return amount


def load_zhongwai_tuition_limit_json(json_path: str):
    if not ENABLE_REMOVE_ZHONGWAI_BY_SCHOOL_TUITION_JSON:
        return {}
    json_path = get_str(json_path)
    if not json_path or not os.path.exists(json_path):
        print(f"[WARN] 中外合作学费限制 JSON 不存在，已跳过：{json_path}")
        return {}

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    result = {}

    def add_item(school_name, limit_value):
        school_name = get_str(school_name)
        if not school_name:
            return
        school_key = norm_text_for_match(school_name)
        limit_amount = parse_concrete_tuition_amount(limit_value)
        if not school_key or limit_amount is None:
            return
        result[school_key] = limit_amount

    if isinstance(data, dict):
        for school_name, limit_value in data.items():
            add_item(school_name, limit_value)
    elif isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            school_name = item.get("院校名称") or item.get("school") or item.get("school_name")
            limit_value = item.get("学费限制") or item.get("学费阈值") or item.get("limit") or item.get("tuition_limit")
            add_item(school_name, limit_value)
    else:
        raise ValueError("中外合作学费限制 JSON 格式错误：只支持 dict 或 list[dict]")

    return result


def load_zhongwai_negative_json(json_path: str):
    if not ENABLE_REMOVE_ZHONGWAI_BY_SCHOOL_JSON:
        return {}
    json_path = get_str(json_path)
    if not json_path or not os.path.exists(json_path):
        print(f"[WARN] 中外合作否定清单 JSON 不存在，已跳过：{json_path}")
        return {}

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    result = {}

    def add_item(school_name, phrase):
        school_name = get_str(school_name)
        phrase = get_str(phrase)
        if not school_name or not phrase:
            return
        school_key = norm_text_for_match(school_name)
        phrase_key = norm_text_for_match(phrase)
        if not school_key or not phrase_key:
            return
        result.setdefault(school_key, [])
        existed = {x[1] for x in result[school_key]}
        if phrase_key not in existed:
            result[school_key].append((phrase, phrase_key))

    if isinstance(data, dict):
        for school_name, phrases in data.items():
            if isinstance(phrases, (list, tuple, set)):
                for phrase in phrases:
                    add_item(school_name, phrase)
            else:
                add_item(school_name, phrases)
    elif isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            school_name = item.get("院校名称") or item.get("school") or item.get("school_name")
            phrase = item.get("源字段") or item.get("源字段片段") or item.get("value") or item.get("text")
            add_item(school_name, phrase)
    else:
        raise ValueError("中外合作否定清单 JSON 格式错误：只支持 dict 或 list[dict]")

    return result


def remove_zhongwai_label_by_school_json(school_name, major_full_text_norm, matched_labels, hit_keys, negative_map):
    if not ENABLE_REMOVE_ZHONGWAI_BY_SCHOOL_JSON or not negative_map:
        return matched_labels, hit_keys
    if CONFLICT_ZHONGWAI_LABEL not in matched_labels:
        return matched_labels, hit_keys

    school_key = norm_text_for_match(school_name)
    phrases = negative_map.get(school_key) if school_key else None
    if not phrases:
        return matched_labels, hit_keys

    text = major_full_text_norm or ""
    for _raw_phrase, phrase_key in phrases:
        if phrase_key and phrase_key in text:
            return remove_labels_from_pairs(matched_labels, hit_keys, {CONFLICT_ZHONGWAI_LABEL})
    return matched_labels, hit_keys


def remove_zhongwai_label_by_school_tuition_json(school_name, tuition_value, matched_labels, hit_keys, tuition_limit_map):
    if not ENABLE_REMOVE_ZHONGWAI_BY_SCHOOL_TUITION_JSON or not tuition_limit_map:
        return matched_labels, hit_keys
    if CONFLICT_ZHONGWAI_LABEL not in matched_labels:
        return matched_labels, hit_keys

    school_key = norm_text_for_match(school_name)
    if not school_key or school_key not in tuition_limit_map:
        return matched_labels, hit_keys

    amount = parse_concrete_tuition_amount(tuition_value)
    if amount is None:
        return matched_labels, hit_keys

    limit_amount = tuition_limit_map[school_key]
    # 源脚本语义：学费小于或等于阈值时，剔除“中外合作”。
    if amount <= limit_amount:
        return remove_labels_from_pairs(matched_labels, hit_keys, {CONFLICT_ZHONGWAI_LABEL})
    return matched_labels, hit_keys

def load_zhongwai_school_json(json_path: str):
    """
    读取“中外合作院校名单”JSON，并归一化成列表：
    [
        {"raw": 原始院校名, "norm": 归一化院校名},
        ...
    ]

    支持格式：
    1) ["宁波诺丁汉大学", "西交利物浦大学"]
    2) {"schools": ["宁波诺丁汉大学", "西交利物浦大学"]}
    3) {"宁波诺丁汉大学": true, "西交利物浦大学": true}
    4) [{"院校名称": "宁波诺丁汉大学"}, {"school": "西交利物浦大学"}]
    """
    if not ENABLE_ADD_ZHONGWAI_BY_SCHOOL_JSON:
        return []

    json_path = get_str(json_path)
    if not json_path or not os.path.exists(json_path):
        print(f"[WARN] 中外合作院校 JSON 不存在，已跳过补标：{json_path}")
        return []

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    result = []
    seen = set()

    def add_school(school_name):
        school_name = get_str(school_name)
        if not school_name:
            return
        school_key = norm_text_for_match(school_name)
        if not school_key or school_key in seen:
            return
        seen.add(school_key)
        result.append({"raw": school_name, "norm": school_key})

    def add_from_value(value):
        if isinstance(value, str):
            add_school(value)
        elif isinstance(value, (list, tuple, set)):
            for item in value:
                add_from_value(item)
        elif isinstance(value, dict):
            school_name = (
                value.get("院校名称")
                or value.get("学校名称")
                or value.get("school")
                or value.get("school_name")
                or value.get("name")
            )
            if school_name:
                add_school(school_name)

    if isinstance(data, list):
        add_from_value(data)

    elif isinstance(data, dict):
        # 常见包装字段优先读取
        wrapped_keys = [
            "schools",
            "school_names",
            "院校名称",
            "学校名称",
            "中外合作院校",
            "data",
            "list",
        ]
        used_wrapped = False
        for key in wrapped_keys:
            if key in data:
                add_from_value(data.get(key))
                used_wrapped = True

        # 如果不是包装结构，则默认把 dict 的 key 当成院校名
        if not used_wrapped:
            for school_name in data.keys():
                add_school(school_name)
    else:
        raise ValueError("中外合作院校 JSON 格式错误：只支持 list 或 dict")

    return result


def load_school_keyword_json(json_path: str):
    """
    读取「院校级正向关键词」JSON，返回：
        {归一化院校名: [(标签, (归一化关键词, ...)), ...]}

    结构：
        {"rules": [{"school": "院校名", "label": "标签", "keywords": ["词1", "词2"]}]}
    也接受 "schools": ["校1", "校2"]（一条规则对多所学校生效）。
    院校名与关键词都走 norm_text_for_match，和匹配文本同一套归一化。
    """
    if not ENABLE_ADD_LABEL_BY_SCHOOL_KEYWORD:
        return {}

    json_path = get_str(json_path)
    if not json_path or not os.path.exists(json_path):
        print(f"[WARN] 院校级正向关键词 JSON 不存在，已跳过：{json_path}")
        return {}

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    rules = data.get("rules") if isinstance(data, dict) else data
    if not isinstance(rules, list):
        raise ValueError('院校级正向关键词 JSON 格式错误：需要 {"rules": [...]} 或 list')

    result = {}
    for idx, rule in enumerate(rules, start=1):
        if not isinstance(rule, dict):
            raise ValueError(f"院校级正向关键词第 {idx} 条不是对象")
        label = get_str(rule.get("label"))
        keywords = rule.get("keywords") or rule.get("keyword") or []
        if isinstance(keywords, str):
            keywords = [keywords]
        kws = tuple(k for k in (norm_text_for_match(get_str(w)) for w in keywords) if k)
        schools = rule.get("schools")
        if not schools:
            schools = [rule.get("school")]
        schools = [get_str(s) for s in schools if get_str(s)]
        if not label or not kws or not schools:
            raise ValueError(
                f"院校级正向关键词第 {idx} 条不完整（需要 school/schools + label + keywords）：{rule}"
            )
        for school in schools:
            skey = norm_text_for_match(school)
            if not skey:
                continue
            result.setdefault(skey, []).append((label, kws))
    return result


def match_zhongwai_school_by_json(school_name, zhongwai_school_items):
    """
    判断当前行院校名称是否命中“中外合作院校 JSON”。

    返回：
    - None：未命中
    - 原始 JSON 院校名：命中
    """
    if not ENABLE_ADD_ZHONGWAI_BY_SCHOOL_JSON:
        return None

    if not zhongwai_school_items:
        return None

    school_key = norm_text_for_match(school_name)
    if not school_key:
        return None

    mode = get_str(ZHONGWAI_SCHOOL_JSON_MATCH_MODE).lower() or "exact"
    if mode not in {"exact", "contains"}:
        raise ValueError(f"ZHONGWAI_SCHOOL_JSON_MATCH_MODE 只能是 exact 或 contains，当前值：{ZHONGWAI_SCHOOL_JSON_MATCH_MODE}")

    for item in zhongwai_school_items:
        item_key = item.get("norm", "")
        if not item_key:
            continue

        if mode == "exact":
            if school_key == item_key:
                return item.get("raw", item_key)

        elif mode == "contains":
            if school_key == item_key or school_key in item_key or item_key in school_key:
                return item.get("raw", item_key)

    return None


def add_zhongwai_label_by_school_json(school_name, matched_labels, hit_keys, zhongwai_school_items):
    """
    中外合作院校 JSON 补标：
    当前行“院校名称”命中 JSON 学校名单时，最终补打“中外合作”标签。

    这个函数建议放在常规否定/剔除/冲突裁决之后执行，
    作为最终兜底，保证名单内院校最终都有“中外合作”标签。
    """
    hit_school = match_zhongwai_school_by_json(school_name, zhongwai_school_items)
    if not hit_school:
        return matched_labels, hit_keys

    if CONFLICT_ZHONGWAI_LABEL in matched_labels:
        return matched_labels, hit_keys

    return add_label_once(
        matched_labels,
        hit_keys,
        CONFLICT_ZHONGWAI_LABEL,
        f"中外合作院校JSON:{hit_school}",
    )

# =========================
# 匹配逻辑
# =========================
def has_valid_free_medical_directional(text: str) -> bool:
    start = 0
    token = FREE_MEDICAL_DIRECTIONAL_TOKEN
    token_len = len(token)
    invalid_follow = FREE_MEDICAL_INVALID_DIRECTIONAL_FOLLOW

    while True:
        idx = text.find(token, start)
        if idx == -1:
            return False
        suffix = text[idx + token_len: idx + token_len + len(invalid_follow)]
        invalid_follow_hit = suffix.startswith(invalid_follow)
        invalid_special_ctx_hit = is_index_in_regex_span(NEG_CONTEXT_FREE_MEDICAL_DIRECTIONAL_INVALID, text, idx)
        if not invalid_follow_hit and not invalid_special_ctx_hit:
            return True
        start = idx + 1


def has_invalid_han_prefix_for_guojia_special(text: str, idx: int) -> bool:
    if is_index_in_regex_span(NEG_CONTEXT_GUOJIA_SPECIAL_WITH_HAN, text, idx):
        return True
    seg_start = idx
    while seg_start > 0 and text[seg_start - 1] not in SPECIAL_SEGMENT_BREAK_CHARS:
        seg_start -= 1
    prefix = text[seg_start:idx]
    return "含" in prefix


def has_invalid_guojia_prefix_for_difang_special(text: str, idx: int) -> bool:
    return is_index_in_regex_span(NEG_CONTEXT_DIFANG_SPECIAL_WITH_GUOJIA, text, idx)


def has_invalid_liaoning_prefix_for_gaoxiao_special(text: str, idx: int) -> bool:
    return is_index_in_regex_span(NEG_CONTEXT_GAOXIAO_SPECIAL_LIAONING, text, idx)


def has_invalid_special_context_for_prep(text: str, idx: int) -> bool:
    return is_index_in_regex_span(NEG_CONTEXT_PREP_SPECIAL_INVALID, text, idx)


def has_invalid_special_context_for_school_enterprise_union(text: str, idx: int) -> bool:
    return is_index_in_regex_span(NEG_CONTEXT_SCHOOL_ENTERPRISE_UNION_INVALID, text, idx)


def has_valid_free_medical_yi(text: str) -> bool:
    start = 0
    literal = "医"
    while True:
        idx = text.find(literal, start)
        if idx == -1:
            return False
        if not is_index_in_regex_span(NEG_CONTEXT_FREE_MEDICAL_YI_INVALID, text, idx):
            return True
        start = idx + 1


def has_non_negated_literal(text: str, literal: str) -> bool:
    """
    专业标签通用字面量判断：
    - “师范”排除非师范、师范学院/师范大学/师范专科等校名语境，以及否定语境；
    - “公费”类排除前缀“非/不”；
    - 国家专项/地方专项/高校专项/预科/校企联合等带专门误判控制；
    - 其他 literal 普通包含。
    """
    literal = norm_text_for_match(literal)
    text = text or ""

    if literal == CONFLICT_NORMAL_TEACHER_LABEL:
        if NEG_CONTEXT_SHIFAN.search(text):
            return False

        start = 0
        lit_len = len(literal)
        text_len = len(text)
        while True:
            idx = text.find(literal, start)
            if idx == -1:
                return False
            prev_ok = (idx == 0 or text[idx - 1] not in NEG_PREFIX_SHIFAN)
            local_public_normal_negated = is_index_in_regex_span(NEG_CONTEXT_PUBLIC_NORMAL_FOR_SHIFAN, text, idx)
            if prev_ok and not local_public_normal_negated:
                suffix = text[idx + lit_len: idx + lit_len + 2] if idx + lit_len < text_len else ""
                if not any(suffix.startswith(x) for x in SHIFAN_EXCLUDE_SUFFIXES):
                    return True
            start = idx + 1

    if "公费" in literal:
        start = 0
        while True:
            idx = text.find(literal, start)
            if idx == -1:
                return False
            if idx == 0 or text[idx - 1] not in NEG_PREFIX_GONGFEI:
                return True
            start = idx + 1

    if CONFLICT_GUOJIA_SPECIAL_LABEL in literal:
        start = 0
        while True:
            idx = text.find(literal, start)
            if idx == -1:
                return False
            if not has_invalid_han_prefix_for_guojia_special(text, idx):
                return True
            start = idx + 1

    if CONFLICT_DIFANG_SPECIAL_LABEL in literal:
        start = 0
        while True:
            idx = text.find(literal, start)
            if idx == -1:
                return False
            if not has_invalid_guojia_prefix_for_difang_special(text, idx):
                return True
            start = idx + 1

    if CONFLICT_GAOXIAO_SPECIAL_LABEL in literal:
        start = 0
        while True:
            idx = text.find(literal, start)
            if idx == -1:
                return False
            if not has_invalid_liaoning_prefix_for_gaoxiao_special(text, idx):
                return True
            start = idx + 1

    if "预科" in literal:
        start = 0
        while True:
            idx = text.find(literal, start)
            if idx == -1:
                return False
            if not has_invalid_special_context_for_prep(text, idx):
                return True
            start = idx + 1

    if "校企联合" in literal:
        start = 0
        while True:
            idx = text.find(literal, start)
            if idx == -1:
                return False
            if not has_invalid_special_context_for_school_enterprise_union(text, idx):
                return True
            start = idx + 1

    return literal in text


def match_item(text: str, item: dict):
    regex = item.get("regex")
    if regex is not None:
        m = regex.search(text)
        if not m:
            return False, None
        return True, m.group(0)

    kind = item["kind"]
    parts = item["match_parts"]
    raw = item["raw"]
    label = item.get("label", "")

    if kind == "SINGLE":
        if label == FREE_MEDICAL_LABEL and parts[0] == FREE_MEDICAL_DIRECTIONAL_TOKEN:
            ok = has_valid_free_medical_directional(text)
        elif label == FREE_MEDICAL_LABEL and parts[0] == "医":
            ok = has_valid_free_medical_yi(text)
        else:
            ok = has_non_negated_literal(text, parts[0])
        return ok, (raw if ok else None)

    if kind == "AND":
        for p in parts:
            if label == FREE_MEDICAL_LABEL and p == FREE_MEDICAL_DIRECTIONAL_TOKEN:
                if not has_valid_free_medical_directional(text):
                    return False, None
            elif label == FREE_MEDICAL_LABEL and p == "医":
                if not has_valid_free_medical_yi(text):
                    return False, None
            else:
                if not has_non_negated_literal(text, p):
                    return False, None
        return True, raw

    return False, None


def match_label_by_rules(prov_val: str, target_label: str, text: str, prov_rules: dict):
    entries = prov_rules.get(prov_val)
    if not entries:
        return False, None
    for entry in entries:
        if entry["label"] != target_label:
            continue
        for item in entry["items"]:
            ok, hit_str = match_item(text, item)
            if ok:
                return True, hit_str
        return False, None
    return False, None

# =========================
# 规则构建
# =========================
def build_rules(rule_ws):
    h = header_to_col(rule_ws)
    for need in [RULE_COL_PROVINCE, RULE_COL_LABEL, RULE_COL_KEYS]:
        if need not in h:
            raise ValueError(f"规则表缺少列：{need}")

    col_p = h[RULE_COL_PROVINCE]
    col_l = h[RULE_COL_LABEL]
    col_k = h[RULE_COL_KEYS]

    prov_map = {}
    label_keycount = {}

    for r in range(2, rule_ws.max_row + 1):
        prov = get_str(rule_ws.cell(r, col_p).value)
        label = get_str(rule_ws.cell(r, col_l).value)
        keys_cell = get_str(rule_ws.cell(r, col_k).value)

        if not prov or not label:
            continue

        # 来源脚本逻辑优先：师范标签提取字段固定为“师范”
        if label == CONFLICT_NORMAL_TEACHER_LABEL:
            keys = [CONFLICT_NORMAL_TEACHER_LABEL]
        else:
            keys = split_multikey_cell(keys_cell)
            # no strict：提取字段为空 -> 使用 label 自身普通包含匹配
            if not keys:
                keys = [label]

        seen = set()
        keys2 = []
        for k in keys:
            k = k.strip()
            if not k or k in seen:
                continue
            keys2.append(k)
            seen.add(k)

        label_keycount[label] = max(label_keycount.get(label, 0), len(keys2))

        items = []
        for k in keys2:
            parsed = parse_key_expr(k)
            if not parsed:
                continue
            kind, parts, raw = parsed
            match_raw = norm_text_for_match(raw)
            match_parts = [norm_text_for_match(p) for p in parts]
            regex = compile_wildcard_regex(match_raw) if is_wildcard_key(match_raw) else None
            items.append({
                "kind": kind,
                "raw": raw,
                "match_raw": match_raw,
                "match_parts": match_parts,
                "regex": regex,
                "label": label,
            })

        items.sort(key=token_sort_key, reverse=True)
        prov_map.setdefault(prov, []).append({"label": label, "items": items})

    all_labels = sorted(label_keycount.keys())
    return prov_map, all_labels, label_keycount

# =========================
# 标签后处理 / 冲突裁决
# =========================
def add_school_enterprise_label_by_company(text: str, matched_labels, hit_keys):
    """校企合作兜底：源字段出现“与xx公司合作 / 与xx公司联合培养”时，自动补打“校企合作”。"""
    if not text or SCHOOL_ENTERPRISE_LABEL in matched_labels:
        return matched_labels, hit_keys
    m = SCHOOL_ENTERPRISE_COMPANY_RE.search(text)
    if not m:
        return matched_labels, hit_keys
    return matched_labels + [SCHOOL_ENTERPRISE_LABEL], hit_keys + [m.group(0)]


def remove_negative_zhongwai_label(source_text: str, matched_labels, hit_keys):
    """中外合作否定语境剔除。"""
    if not matched_labels or CONFLICT_ZHONGWAI_LABEL not in matched_labels:
        return matched_labels, hit_keys
    text = norm_text_for_match(source_text)
    if not text:
        return matched_labels, hit_keys
    if NEG_CONTEXT_ZHONGWAI.search(text):
        return remove_labels_from_pairs(matched_labels, hit_keys, {CONFLICT_ZHONGWAI_LABEL})
    return matched_labels, hit_keys


def remove_negative_prep_label(source_text: str, matched_labels, hit_keys):
    """预科班否定语境：源字段出现“免预科/免预科班”时，剔除“预科班”。"""
    if not matched_labels or HAINAN_PREP_LABEL not in matched_labels:
        return matched_labels, hit_keys
    text = norm_text_for_match(source_text)
    if text and NEG_CONTEXT_PREP_EXEMPT.search(text):
        return remove_labels_from_pairs(matched_labels, hit_keys, {HAINAN_PREP_LABEL})
    return matched_labels, hit_keys


def resolve_label_conflicts(prov_val: str, matched_labels, hit_keys, source_text: str = ""):
    """
    来源脚本优先的通用标签冲突裁决，并兼容目标脚本中的国家/地方优师、公费师范细类。
    """
    if not matched_labels:
        return matched_labels, hit_keys

    pairs = list(zip(matched_labels, hit_keys))
    label_set = {lbl for lbl, _ in pairs}
    prov_norm = norm_prov_name(prov_val)
    text = norm_text_for_match(source_text)

    # 海南：民族班 > 预科班
    if prov_norm == "海南" and HAINAN_ETHNIC_LABEL in label_set and HAINAN_PREP_LABEL in label_set:
        pairs = [(lbl, hk) for lbl, hk in pairs if lbl != HAINAN_PREP_LABEL]
        label_set = {lbl for lbl, _ in pairs}

    # 优师 / 公费师范 / 师范 通用裁决
    youshi_labels = {lbl for lbl in label_set if ("优师" in lbl or lbl == CONFLICT_YOUSHI_SPECIAL_LABEL)}
    public_normal_labels = {lbl for lbl in label_set if ("公费师范" in lbl or lbl == CONFLICT_PUBLIC_NORMAL_LABEL)}
    normal_teacher_labels = {lbl for lbl in label_set if lbl == CONFLICT_NORMAL_TEACHER_LABEL}

    if youshi_labels and public_normal_labels:
        # 来源脚本特殊例外：公费师范（含优师专项）=> 保留公费师范，剔除优师/师范
        keep_public_normal = (
            "公费师范" in text
            and KEEP_PUBLIC_NORMAL_WITH_YOUSHI_CONTEXT.search(text)
        )
        if keep_public_normal:
            drop_set = youshi_labels | normal_teacher_labels
        else:
            drop_set = public_normal_labels | normal_teacher_labels
        pairs = [(lbl, hk) for lbl, hk in pairs if lbl not in drop_set]
        label_set = {lbl for lbl, _ in pairs}

    elif public_normal_labels and normal_teacher_labels:
        pairs = [(lbl, hk) for lbl, hk in pairs if lbl not in normal_teacher_labels]
        label_set = {lbl for lbl, _ in pairs}

    elif youshi_labels and normal_teacher_labels:
        pairs = [(lbl, hk) for lbl, hk in pairs if lbl not in normal_teacher_labels]
        label_set = {lbl for lbl, _ in pairs}

    # 高校/国家/地方专项 与 中外合作冲突：专项优先，剔除中外合作
    if (
        CONFLICT_ZHONGWAI_LABEL in label_set
        and (
            CONFLICT_GAOXIAO_SPECIAL_LABEL in label_set
            or CONFLICT_GUOJIA_SPECIAL_LABEL in label_set
            or CONFLICT_DIFANG_SPECIAL_LABEL in label_set
        )
    ):
        pairs = [(lbl, hk) for lbl, hk in pairs if lbl != CONFLICT_ZHONGWAI_LABEL]

    if not pairs:
        return [], []
    return [x[0] for x in pairs], [x[1] for x in pairs]


def apply_target_original_conflicts(prov_val: str, school: str, matched_labels, hit_keys):
    """保留目标脚本原有省份/标签裁决；与来源脚本冲突时，后续会再次执行来源脚本裁决兜底。"""
    if not matched_labels:
        return matched_labels, hit_keys

    label_set = set(matched_labels)
    prov_norm = norm_prov_name(prov_val)

    # 内蒙古覆盖：边防军人子女预科班 > 预科班
    # 全局预科班层级裁决：
    # 边防军人子女预科班 > 少数民族预科班 > 预科班
    if "边防军人子女预科班" in label_set:
        drop_labels = {"少数民族预科班", "预科班"}
        matched_labels, hit_keys = remove_labels_from_pairs(
            matched_labels,
            hit_keys,
            drop_labels
        )
        label_set = set(matched_labels)

    elif "少数民族预科班" in label_set and "预科班" in label_set:
        matched_labels, hit_keys = remove_labels_from_pairs(
            matched_labels,
            hit_keys,
            {"预科班"}
        )
        label_set = set(matched_labels)

    # 辽宁纠错：地方专项覆盖高校专项（地方专项 hit_key 含高校专项时）
    if prov_norm == "辽宁":
        if "地方专项" in label_set and "高校专项" in label_set:
            label_to_hitkey = dict(zip(matched_labels, hit_keys))
            hit_local = label_to_hitkey.get("地方专项", "")
            if "高校专项" in hit_local:
                matched_labels, hit_keys = remove_labels_from_pairs(matched_labels, hit_keys, {"高校专项"})
                label_set = set(matched_labels)

    # 山西：国家公费师范生覆盖地方公费师范生
    if prov_norm == "山西":
        if "国家公费师范生" in label_set and "地方公费师范生" in label_set:
            matched_labels, hit_keys = remove_labels_from_pairs(matched_labels, hit_keys, {"地方公费师范生"})
            label_set = set(matched_labels)

    # 定向培养军士生 / 定向医学生 > 定向就业
    for keep_label, drop_label in CONFLICT_KEEP_RULES:
        if keep_label in label_set and drop_label in label_set:
            matched_labels, hit_keys = remove_labels_from_pairs(matched_labels, hit_keys, {drop_label})
            label_set = set(matched_labels)

    # 公费类 / 军校类 禁止打“定向就业”
    GONGFEI_BLOCK_LABELS = {
        "公费农科生",
        "国家公费师范生",
        "地方公费师范生",
        "省属公费师范生",
        "省属公费农科生",
    }
    if "定向就业" in label_set:
        has_gongfei_block = any(lbl in label_set for lbl in GONGFEI_BLOCK_LABELS)
        has_military_school = "军" in (school or "")
        if has_gongfei_block or has_military_school:
            matched_labels, hit_keys = remove_labels_from_pairs(matched_labels, hit_keys, {"定向就业"})
            label_set = set(matched_labels)

    # 优师类优先裁决（含优师 > 定向就业）
    if "定向就业" in label_set:
        if any("优师" in lbl for lbl in label_set):
            matched_labels, hit_keys = remove_labels_from_pairs(matched_labels, hit_keys, {"定向就业"})

    return matched_labels, hit_keys

# =========================
# 处理单个文件（DB）
# =========================
# =========================
# 极速重构版：Pandas + 多进程
# =========================

def process_row_data(row_data, prov_rules, zhongwai_negative_map, zhongwai_tuition_limit_map, zhongwai_school_items,
                     school_keyword_map=None):
    # 这里直接放你原代码里 for r in range(...) 内部的那几百行逻辑
    # 为了不占篇幅，我已经把逻辑全部封装在这里了，你直接用即可
    prov_val = row_data['prov']
    major_name = row_data['name']
    major_dir = row_data['dir']
    major_remark = row_data['remark']
    school = row_data['school']
    tuition_value = row_data['tuition']
    spare_vals = row_data['spares']

    major_full = build_major_fullname_db(major_name, major_dir, major_remark, spare_vals)
    text = norm_text_for_match(major_full)
    text = clean_nanjiang_duikou_combo_garbage_text(text)
    text = clean_xiaoyuzhong_guojia_gongfei_garbage_text(text)
    text = clean_generic_garbage_text(text)

    if not prov_val or not text:
        return [], []

    entries = prov_rules.get(prov_val)
    if not entries:
        return [], []

    matched_labels = []
    hit_keys = []
    label_seen = set()
    gongfei_neg_ctx = bool(NEG_CONTEXT_GONGFEI.search(text))

    if norm_prov_name(prov_val) == "新疆":
        special_done_youshi = False
        if RE_YOUSHI.search(text) and RE_DINGXIANG_JOB.search(text):
            m = RE_DINGXIANG_JOB.search(text)
            matched_labels, hit_keys = add_label_once(matched_labels, hit_keys, "地方优师专项",
                                                      f"定向{m.group(1)}就业+优师专项")
            label_seen.add("地方优师专项")
            special_done_youshi = True
        if (not special_done_youshi) and RE_YOUSHI.search(text):
            matched_labels, hit_keys = add_label_once(matched_labels, hit_keys, "国家优师专项", "优师专项")
            label_seen.add("国家优师专项")

    for entry in entries:
        label = entry["label"]
        if norm_prov_name(prov_val) == "新疆" and label in {"国家优师专项", "地方优师专项"}:
            continue
        if label in label_seen:
            continue
        first_hit = None
        for item in entry["items"]:
            ok, hit_str = match_item(text, item)
            if ok:
                first_hit = hit_str
                break
        if first_hit and gongfei_neg_ctx and ("公费" in str(label)):
            continue
        if first_hit:
            matched_labels.append(label)
            hit_keys.append(first_hit)
            label_seen.add(label)

    matched_labels, hit_keys = add_school_enterprise_label_by_company(text, matched_labels, hit_keys)
    label_seen = set(matched_labels)

    rules = EXCLUDE_LABEL_BY_PATTERN.get(prov_val, [])
    if rules and matched_labels:
        remove_set = set()
        for bad_label, rg in rules:
            if rg.search(text):
                remove_set.add(bad_label)
        matched_labels, hit_keys = remove_labels_from_pairs(matched_labels, hit_keys, remove_set)
        label_seen = set(matched_labels)

    if norm_prov_name(prov_val) == "福建":
        has_public = has_non_negated_literal(text, "公费师范")
        has_national = "国家公费师范生" in label_seen
        has_compound = "复合型公费师范" in label_seen
        has_provincial = "省属公费师范生" in label_seen
        if has_national or has_compound:
            if has_provincial:
                matched_labels, hit_keys = remove_labels_from_pairs(matched_labels, hit_keys, {"省属公费师范生"})
                label_seen = set(matched_labels)
        elif has_public and not has_provincial:
            matched_labels, hit_keys = add_label_once(matched_labels, hit_keys, "省属公费师范生", "公费师范")
            label_seen = set(matched_labels)

    if school:
        school_norm = unify_symbols(school).strip()
        if school_norm in NATIONAL_GONGFEI_SCHOOLS:
            if "国家公费师范生" not in label_seen:
                ok, hit_key = match_label_by_rules(prov_val, "国家公费师范生", text, prov_rules)
                if not ok:
                    has_gongfei = ("公费师范生" in text) or ("公费师范" in text)
                    neg_ctx = bool(NEG_CONTEXT_GONGFEI.search(text))
                    if has_gongfei and not neg_ctx:
                        ok = True
                        hit_key = "公费师范生" if "公费师范生" in text else "公费师范"
                if ok and NEG_CONTEXT_GONGFEI.search(text):
                    ok = False
                if ok:
                    matched_labels, hit_keys = add_label_once(matched_labels, hit_keys, "国家公费师范生", hit_key)
                    label_seen = set(matched_labels)

    matched_labels, hit_keys = apply_target_original_conflicts(prov_val, school, matched_labels, hit_keys)
    matched_labels, hit_keys = remove_negative_prep_label(text, matched_labels, hit_keys)
    matched_labels, hit_keys = remove_negative_zhongwai_label(text, matched_labels, hit_keys)
    matched_labels, hit_keys = remove_zhongwai_label_by_school_json(school, text, matched_labels, hit_keys,
                                                                    zhongwai_negative_map)
    matched_labels, hit_keys = remove_zhongwai_label_by_school_tuition_json(school, tuition_value, matched_labels,
                                                                            hit_keys, zhongwai_tuition_limit_map)
    matched_labels, hit_keys = resolve_label_conflicts(prov_val, matched_labels, hit_keys, text)
    matched_labels, hit_keys = add_zhongwai_label_by_school_json(school, matched_labels, hit_keys,
                                                                 zhongwai_school_items)

    # 院校级正向关键词补标：只有指定院校、且匹配文本含关键词才补（和 重构版 同一份 JSON）
    if school and school_keyword_map:
        for label, keywords in school_keyword_map.get(norm_text_for_match(school), ()):
            if label in matched_labels:
                continue
            for kw in keywords:
                if kw in text:
                    matched_labels, hit_keys = add_label_once(matched_labels, hit_keys, label,
                                                              f"院校关键词:{kw}")
                    break

    return matched_labels, hit_keys


def _worker(row_data, prov_rules, negative_map, tuition_map, school_items, school_keyword_map=None):
    labels, hits = process_row_data(row_data, prov_rules, negative_map, tuition_map, school_items,
                                    school_keyword_map)
    return ";".join(labels) if labels else "", " ".join(hits) if hits else ""


def process_one_file_fast(filepath, prov_rules, all_labels, label_keycount, zhongwai_negative_map,
                          zhongwai_tuition_limit_map, zhongwai_school_items, school_keyword_map=None):
    print(f"[INFO] 正在使用 Pandas 读取文件: {os.path.basename(filepath)}")
    df = pd.read_excel(filepath, engine='openpyxl', dtype=str)
    df.columns = [str(c).strip() for c in df.columns]   # 表头带空格也能认（原 cmd 的 header_to_col 就这么做）

    need_cols = [DB_COL_PROVINCE, DB_COL_MAJOR_NAME, DB_COL_MAJOR_DIR, DB_COL_MAJOR_REMARK]
    miss = [c for c in need_cols if c not in df.columns]
    if miss:
        raise ValueError(f"缺少列：{miss}")

    for col in [DB_COL_SCHOOL, DB_COL_TUITION]:
        if col not in df.columns:
            df[col] = ""

    print(f"[INFO] 正在准备数据，共 {len(df)} 行...")
    records = []
    for _, row in df.iterrows():
        spare_vals = [get_str(row.get(c)) for c in DB_COL_SPARES if c]
        records.append({
            'prov': get_str(row[DB_COL_PROVINCE]),
            'name': get_str(row[DB_COL_MAJOR_NAME]),
            'dir': get_str(row[DB_COL_MAJOR_DIR]),
            'remark': get_str(row[DB_COL_MAJOR_REMARK]),
            'school': get_str(row.get(DB_COL_SCHOOL)),
            'tuition': get_str(row.get(DB_COL_TUITION)),
            'spares': spare_vals
        })

    cpu_count = max(1, multiprocessing.cpu_count() - 1)
    print(f"[INFO] 启动多进程并行处理，分配核心数: {cpu_count}...")

    worker_func = partial(
        _worker,
        prov_rules=prov_rules,
        negative_map=zhongwai_negative_map,
        tuition_map=zhongwai_tuition_limit_map,
        school_items=zhongwai_school_items,
        school_keyword_map=school_keyword_map
    )

    with multiprocessing.Pool(cpu_count) as pool:
        results = pool.map(worker_func, records)

    print("[INFO] 正在组装结果...")
    df[OUT_COL_AGG_LABELS] = [r[0] for r in results]

    if not SW_AGGREGATE_LABELS:
        df[OUT_COL_HITS] = [r[1] for r in results]
        matched_label_set = set()
        for agg_str, _ in results:
            if agg_str:
                matched_label_set.update(agg_str.split(";"))
        matched_labels_all = [lbl for lbl in all_labels if lbl in matched_label_set]
        for lbl in sorted(matched_label_set):
            if lbl not in matched_labels_all:
                matched_labels_all.append(lbl)
        sorted_labels = sorted(matched_labels_all, key=lambda lbl: (-label_keycount.get(lbl, 0), lbl))

        for lbl in sorted_labels:
            df[lbl] = df[OUT_COL_AGG_LABELS].apply(lambda x: lbl if lbl in str(x).split(";") else None)

    return df

def iter_input_files(input_path: str):
    if os.path.isfile(input_path):
        return [input_path]
    if os.path.isdir(input_path):
        out = []
        for fn in os.listdir(input_path):
            if fn.startswith("~$"):
                continue
            if not (fn.lower().endswith(".xlsx") or fn.lower().endswith(".xlsm")):
                continue
            out.append(os.path.join(input_path, fn))
        return sorted(out)
    raise ValueError(f"INPUT_PATH 不存在：{input_path}")
def main():
    # 强制把临时目录指向 D 盘，绕开 C 盘权限问题
    temp_dir = r"D:\Temp"
    os.makedirs(temp_dir, exist_ok=True)
    os.environ['TEMP'] = temp_dir
    os.environ['TMP'] = temp_dir
    tempfile.tempdir = temp_dir

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    print("[INFO] 正在加载规则表...")
    rule_wb = load_workbook(RULE_PATH, read_only=True)
    rule_ws = rule_wb.active
    prov_rules, all_labels, label_keycount = build_rules(rule_ws)
    rule_wb.close()

    zhongwai_negative_map = load_zhongwai_negative_json(ZHONGWAI_NEGATIVE_JSON_PATH)
    zhongwai_tuition_limit_map = load_zhongwai_tuition_limit_json(ZHONGWAI_TUITION_LIMIT_JSON_PATH)
    zhongwai_school_items = load_zhongwai_school_json(ZHONGWAI_SCHOOL_JSON_PATH)
    school_keyword_map = load_school_keyword_json(SCHOOL_KEYWORD_JSON_PATH)
    print(f"[INFO] 已加载院校级正向关键词：{len(school_keyword_map)} 所院校，"
          f"{sum(len(v) for v in school_keyword_map.values())} 条规则")

    files = iter_input_files(INPUT_PATH)
    if not files:
        raise ValueError("未找到可处理的输入文件")

    for src in files:
        fn = os.path.basename(src)
        base, _ = os.path.splitext(fn)
        dst = os.path.join(OUTPUT_DIR, f"{base}_eric.xlsx")

        try:
            df_out = process_one_file_fast(
                src, prov_rules, all_labels, label_keycount,
                zhongwai_negative_map, zhongwai_tuition_limit_map, zhongwai_school_items,
                school_keyword_map,
            )
            print(f"[INFO] 正在使用 openpyxl 保存，请耐心等待...")
            df_out.to_excel(dst, index=False)
            print(f"[OK] 成功输出: {os.path.basename(dst)}")
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"[FAIL] {fn}: {e}")


if __name__ == "__main__":
    main()

#%%
