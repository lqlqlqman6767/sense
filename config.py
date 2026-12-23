# -*- coding: utf-8 -*-
"""招生计划匹配系统配置。

所有路径、列名映射、规则表、编码表、词表集中在本文件维护；
其它模块只 ``import config`` 读取，不定义同类常量。
备注标签表与否定前缀放在 ``remark_tags.json``，由 :func:`load_remark_tags` 加载。
"""

import json
import os
from pathlib import Path

# ============================================================
# 1. 路径与读取
# ============================================================

BASE_DIR = Path(__file__).resolve().parent  # ABC/ 目录，与启动目录无关


def resolve_path(p):
    """相对路径以 BASE_DIR 为基准解析为绝对路径；绝对路径原样返回。"""
    path = Path(p)
    return path if path.is_absolute() else BASE_DIR / path


INPUT_A = resolve_path(r"C:\Users\kaopuai\PycharmProjects\WelcomeScreen\ABC\output\广东打标版\XX_eric.xlsx")
INPUT_B = resolve_path(r"C:\Users\kaopuai\Documents\WXWork\1688857750840631\Cache\File\2026-12\1214新增_已处理(1).xlsx")
INPUT_A_ENCODING = "utf-8-sig"
SCHOOL_NAME_MAP_FILE = resolve_path("school_name_map.json")
OUTPUT = resolve_path("output/12.14匹配结果.xlsx")
KEYWORD_REPORT = resolve_path("output/备注关键词候选.csv")
SHEET_A = 0
SHEET_B = 0

EXCEL_READ_ENGINE = "calamine"  # 未安装 python-calamine 时由 loader 回退 openpyxl 并警告
EXCEL_MAX_DATA_ROWS = 1_048_575

# A 批次对照表（GBK，读 province_id / batch_name / batch_type，忽略 year）
A_BATCH_TABLE = resolve_path("data/批次.csv")
A_BATCH_TABLE_ENCODING = "gbk"
A_BATCH_TABLE_COLUMNS = ("province_id", "batch_name", "batch_type")

# 各省批次清单（只用于按省核查）
PROVINCE_BATCH_LIST = resolve_path("data/各省批次映射.xlsx")
PROVINCE_BATCH_SHEET = "各省批次映射"
PROVINCE_BATCH_COLUMNS = ("province_id", "batch_name")

# B 批次清洗预览工具输出目录
PREVIEW_OUTPUT_DIR = resolve_path("output")

# ============================================================
# 2. 列映射
# ============================================================

# 标准字段 -> A 真实列名（2026 合并计划表）
A_COLUMNS = {
    "school_id": "院校名称",
    "province": "生源地",
    "major_name": "专业名称",
    "major_code": "专业代码",
    "subject": "科类",
    "batch": "批次",
    "major_group": "专业组代码",
    "remark_major": "专业备注",
    "remark_direction": "专业方向",
    "remark_group": "专业组备注",
}

# 2026 新表新增的五个展示列：输出列 -> 源列；值必须与源列完全一致。
A_DERIVED_COLUMNS = (
    ("最低一年录取人数", "录取人数"),
    ("最近一年录取人数", "录取人数"),
    ("最近一年最低分", "最低分"),
    ("最近一年最低位次", "最低位次"),
    ("最近一年最高分", "最高分"),
    ("最近一年最高位次", "最高位次"),
)

# A 备注来源（顺序即提取顺序）；batch_remark / batch_body 为批次清洗派生字段
A_REMARK_SOURCES = (
    "remark_major",
    "remark_direction",
    "remark_group",
)

# v3 关键词排序只认：A 专业备注/专业组备注 vs B 关键字
A_KEYWORD_SOURCES = ("remark_major", "remark_group")
B_KEYWORD_SOURCES = ("remark_major",)

# 标准字段 -> B 真实列名（江西清洗结果）
B_COLUMNS = {
    "school_id": "院校",
    "province": "省份",
    "major_name": "专业名称",
    "major_code": "专业代码",
    "subject": "科类",
    "batch": "批次",
    "major_group": "专业组代码",
    "layer_primary": "层次",
    "layer_secondary": "层级",
    "granularity": "数据颗粒度",
    "soft_delete": "软删除标记：0正常 1已删除",
    "is_current": "当前有效标记：0历史 1当前有效",
    "remark_major": "关键字",
    "remark_batch": "批次备注",
}

# B 备注来源；batch_remark_merged = “批次备注”列 + 批次括号/“-后缀”片段
B_REMARK_SOURCES = (
    "remark_major",
    "batch_remark_merged",
    "batch_body",
)

# B 源列 -> 输出列（有序，7 项）
SCORE_COLUMNS = [
    ("最低分", "B_最低分"),
    ("最高分", "B_最高分"),
    ("平均分", "B_平均分"),
    ("最低分位次", "B_最低分位次"),
    ("平均分位次", "B_平均分位次"),
    ("最高分位次", "B_最高分位次"),
    ("录取人数", "B_录取人数"),
]

# B 过滤：(标准字段, 保留值)，按此顺序执行
B_FLAG_FILTERS = [("soft_delete", "0"), ("is_current", "1")]
GRANULARITY_FIELD = "granularity"
GRANULARITY_MAJOR = "专业分"
# 颗粒度扩展入口，默认不启用
GRANULARITY_EXTENSIONS = {"专业组分": False, "院校分": False}

# ============================================================
# 3. 映射表与词表
# ============================================================

MISSING_TOKENS = frozenset({"", "nan", "none", "null", "无", "未知", "不详", "-", "--", "/"})

# 国标省级 2 位码 -> 省份简称（31 项）
PROVINCE_PREFIX_MAP = {
    "11": "北京", "12": "天津", "13": "河北", "14": "山西", "15": "内蒙古",
    "21": "辽宁", "22": "吉林", "23": "黑龙江",
    "31": "上海", "32": "江苏", "33": "浙江", "34": "安徽", "35": "福建",
    "36": "江西", "37": "山东",
    "41": "河南", "42": "湖北", "43": "湖南", "44": "广东", "45": "广西",
    "46": "海南",
    "50": "重庆", "51": "四川", "52": "贵州", "53": "云南", "54": "西藏",
    "61": "陕西", "62": "甘肃", "63": "青海", "64": "宁夏", "65": "新疆",
}
# 长后缀在前，只删除第一个匹配到的后缀一次
PROVINCE_SUFFIXES = ("维吾尔自治区", "壮族自治区", "回族自治区", "自治区", "省", "市")
PROVINCE_NAMES = frozenset(PROVINCE_PREFIX_MAP.values())


def province_from_filename(path):
    """从上传文件名中提取省份关键词；优先取最长匹配。"""
    stem = Path(path).stem
    for name in sorted(PROVINCE_NAMES, key=len, reverse=True):
        if name in stem:
            return name
    return None


def default_output_path(input_a=None, input_b=None):
    """按 A/B 文件名中的省份生成输出名，避免不同省份互相覆盖。"""
    province = province_from_filename(input_a or INPUT_A) or \
        province_from_filename(input_b or INPUT_B)
    suffix = f"_{province}" if province else ""
    return resolve_path(f"output/匹配结果{suffix}.xlsx")


# 人工路径只在文件顶部定义一次；不要在下方再用默认省名覆盖 OUTPUT / KEYWORD_REPORT。
TESTTMP_DIR = resolve_path("output/_testtmp")
BASELINE_DIR = resolve_path("output/_baseline")
PROTECT_FORMAL = os.environ.get("ABC_PROTECT_FORMAL") == "1"


def is_formal_result_path(path):
    """是否为正式结果文件（测试环境禁止写入）。"""
    path = Path(path)
    if path.parent != (BASE_DIR / "output"):
        return False
    if path.stem == "匹配结果":
        return True
    return path.stem in {f"匹配结果_{p}" for p in PROVINCE_NAMES}


# KEYWORD_REPORT 同样只在文件顶部定义一次，不按默认省名覆盖。

# 选科：A、B 共用，整体相等查表
SUBJECT_MAP = {
    "物理": "物理类", "物理类": "物理类", "理科": "物理类",
    "历史": "历史类", "历史类": "历史类", "文科": "历史类",
    "蒙授理科": "物理类", "蒙授文科": "历史类",
    "综合": "综合", "不限": "综合",
}
SUBJECT_COMPREHENSIVE = "综合"
COMPREHENSIVE_PROVINCES = frozenset({"北京", "天津", "上海", "浙江", "山东", "海南"})

# 专业组标准化：按此顺序删除全部出现（Req 3.7）
MAJOR_GROUP_STRIP_TOKENS = ("第", "专业组", "组")
# A 专业名称 -> B 专业名称（标准化后），默认空
MAJOR_NAME_ALIAS = {}

# ============================================================
# 4. 批次
# ============================================================

BATCH_NAME_NORMALIZE = ("高职(专科)", "专科(高职)", "高职高专", "高职专科", "高职")
BATCH_NORMALIZE_TARGET = "专科"
BATCH_KEYWORDS = ("本科", "专科", "提前", "普通", "批", "段", "一批", "二批", "三批")
BATCH_ORDERS = {"一批": "一", "二批": "二", "三批": "三"}
SEGMENT_CN_DIGITS = "一二三四五六七八九十"
BATCH_NAME_TEMPLATE = "{prefix}{early}{order}批{segment}段"
B_EARLY_IMPLICIT_NO_PROVINCES = frozenset()
B_EARLY_NORMAL_WORDS = ("普通", "常规")
A_GENDER_COLUMN = "性别要求"
B_GENDER_COLUMN = "招生性别"
B_COLLECT_COLUMN = "是否征集"
GENDER_A_MAP = {"1": "男", "2": "女", "3": "原则上男", "4": "原则上女", "0": "不限"}
CLAIM_MODE = "on"
CLAIM_RELEASE = {
    "plan_tag": False, "remark_tag": False, "keyword_group": False,
    "major_group": False, "major_code": False,
}
SIMILARITY_FALLBACK_ENABLED = True
SIMILARITY_THRESHOLD = 0.000001
SIMILARITY_GAP = 0.0
# (标准省份或 "*", 批次主体) -> 规范批次名
BATCH_ALIAS = {
    ("*", "本科普通批"): "本科批",
    ("*", "普通本科批"): "本科批",
    ("*", "普通批"): "本科批",
    ("*", "普通类"): "本科批",
    ("*", "本科批-蒙授"): "本科批",
    ("*", "专科普通批"): "专科批",
    ("*", "高职高专普通批"): "专科批",
    # 特殊类型批次没有显式“本科/专科”字样；这些批次按本科批归并，
    # 保证层次可识别，同时不丢失“本科批”这一层信息。
    ("*", "地方专项"): "本科批",
    ("*", "地方专项计划"): "本科批",
    ("*", "国家专项计划"): "本科批",
    ("*", "高校专项"): "本科批",
    ("*", "高校专项计划"): "本科批",
    ("*", "高水平运动队"): "本科批",
    ("*", "高水平运动队招生"): "本科批",
    ("*", "高水平运动队志愿"): "本科批",
    ("*", "特殊类型招生"): "本科批",
    ("*", "特殊类型志愿"): "本科批",
}

# ============================================================
# 5. 备注标签
# ============================================================

def load_school_name_map(path=SCHOOL_NAME_MAP_FILE):
    """院校旧名 -> 当前名。文件不存在时返回空映射。"""
    p = resolve_path(path)
    if not p.exists():
        return {}
    with open(p, "r", encoding="utf-8") as f:
        return {str(k): str(v) for k, v in json.load(f).items()}


SCHOOL_NAME_MAP = load_school_name_map()

REMARK_TAGS_FILE = resolve_path(os.environ.get("REMARK_TAGS_FILE", "remark_tags.json"))
REMARK_SEPARATOR = "|"
PLAN_TAG_FILE = resolve_path(os.environ.get("PLAN_TAG_FILE", "data/Detail-sort.xlsx"))
QUOTE_CHARS = ('"', "'", "\u201c", "\u201d", "\u2018", "\u2019", "\u300c", "\u300d")


def load_remark_tags(path=REMARK_TAGS_FILE):
    """加载备注标签表。

    返回 (tags, negation_prefixes)：tags 为保持文件顺序的 dict[标签 -> 关键词元组]，
    negation_prefixes 为否定前缀元组。
    """
    with open(resolve_path(path), "r", encoding="utf-8") as f:
        data = json.load(f)
    tags = {str(k): tuple(str(w) for w in v) for k, v in data.get("tags", {}).items()}
    prefixes = tuple(str(p) for p in data.get("negation_prefixes", []))
    return tags, prefixes


REMARK_TAGS, NEGATION_PREFIXES = load_remark_tags(REMARK_TAGS_FILE)


def load_remark_extras(path=REMARK_TAGS_FILE):
    with open(resolve_path(path), "r", encoding="utf-8") as f:
        data = json.load(f)
    return {
        "groups": data.get("groups", {}),
        "generic": data.get("generic", []),
        "gender": data.get("gender", {"male": [], "female": []}),
    }


REMARK_EXTRAS_RAW = load_remark_extras(REMARK_TAGS_FILE)


# ============================================================
# 6. 规则表与编码
# ============================================================

# 用列表而非 dict，便于检测重复编号
RULE_TABLE = [
    ("R101", "院校+省份+专业", "NORMAL"),
    ("R201", "院校+省份+专业+选科", "STRONG"),
    ("R301", "院校+省份+专业+专业组", "STRONG"),
    ("R302", "院校+省份+专业+选科+专业组", "STRONG"),
    ("R401", "院校+省份+专业代码（含其它任意核心证据）", "STRONG"),
    ("R501", "键1–4与下一组并列、由键5–7决出，只有备注更优", "WEAK"),
    ("R601", "键1–4与下一组并列、由键5–7决出，只有标准批次更优", "WEAK"),
    ("R602", "键1–4与下一组并列、由键5–7决出，备注与标准批次都更优", "WEAK"),
    ("R701", "初版 REVIEW 二次匹配", "WEAK"),
    ("R702", "末位一对一匹配", "WEAK"),
    ("R703", "唯一对唯一认领", "WEAK"),
    ("R704", "相似度兜底", "WEAK"),
    ("R705", "专业标签单侧为空", "WEAK"),
]

# 核心证据 (code, subject, major_group) -> 规则
CORE_RULE_TABLE = {
    (True, True, True): "R401",
    (True, True, False): "R401",
    (True, False, True): "R401",
    (True, False, False): "R401",
    (False, True, True): "R302",
    (False, True, False): "R201",
    (False, False, True): "R301",
    (False, False, False): "R101",
}
# (备注更优, 标准批次更优) -> 规则
SOFT_RULE_TABLE = {
    (True, False): "R501",
    (False, True): "R601",
    (True, True): "R602",
}

LEVEL_CN = {"STRONG": "强匹配", "NORMAL": "普通匹配", "WEAK": "弱匹配"}
NOT_MATCH_CN = "不能匹配"
ALLOW_ASSIGN_LEVELS = frozenset({"STRONG", "NORMAL", "WEAK"})

# 参与三态比较的核心字段；顺序即 U04 冲突字段名的输出顺序
CONFLICT_FIELDS = ("layer", "subject", "major_group", "code")

# 哪些核心字段是硬冲突：True 时双方都有值且不同 -> 直接淘汰（U04）；
# False 时只作为未命中（不提高 key_code）并记录“xxx不一致”风险，不淘汰候选。
# code 不是硬冲突；layer、subject、major_group 是硬冲突（2026-12-11：本科/专科层次不一致直接淘汰）。
# 批次性质与专业标签由 Hard_Rule_Filter 判定（不在本表，也不在 compare_edges 中判定）；
# 计划标签与“提前”成分已删除，不再参与任何判定；结构化备注（remark_struct）仍由
# resolver.compare_edges 判定为硬冲突。
HARD_CONFLICT = {
    "layer": True,
    "subject": True,
    "major_group": True,
    "code": False,
}

REASON_CODES = {
    "U01": "无候选B",
    "U02": "多候选无法区分",
    "U03": "B资源冲突",
    "U04": "硬字段冲突",
    "U05": "证据不足",
}

# 顺序即输出顺序
RISK_TAGS = (
    "选科缺失",
    "专业组缺失",
    "批次缺失",
    "批次不一致",
    "专业代码缺失",
    "备注不一致",
    "层次缺失",
    "辅助证据消歧",
    "使用次优候选",
    "层次不一致",
    "选科不一致",
    "专业组不一致",
    "专业代码不一致",
    "备注关键词多余",
    "备注关键词不一致",
    "弱匹配补救",
    "专业标签单侧为空",
    "批次性质缺失",
)
RISK_BY_STATE = {
    ("layer", "UNKNOWN"): "层次缺失",
    ("subject", "UNKNOWN"): "选科缺失",
    ("major_group", "UNKNOWN"): "专业组缺失",
    ("code", "UNKNOWN"): "专业代码缺失",
    ("batch", "UNKNOWN"): "批次缺失",
    ("batch", "CONFLICT"): "批次不一致",
    ("remark", "CONFLICT"): "备注不一致",
    ("layer", "CONFLICT"): "层次不一致",
    ("subject", "CONFLICT"): "选科不一致",
    ("major_group", "CONFLICT"): "专业组不一致",
    ("code", "CONFLICT"): "专业代码不一致",
    ("major_tag", "UNKNOWN"): "备注关键词多余",
    ("major_tag", "CONFLICT"): "备注关键词不一致",
}
RISK_WEAK = "辅助证据消歧"
RISK_FALLBACK = "使用次优候选"

# 位 0、位 1；字符串输出按此顺序用“|”连接
RECALL_SOURCES = ("基础召回", "映射召回")

FIELD_LABELS = {
    "layer": "层次",
    "subject": "选科",
    "major_group": "专业组",
    "code": "专业代码",
    "remark": "备注",
    "batch": "标准批次",
    "plan_tag": "计划标签",
    "school_id": "院校ID",
    "province": "省份",
    "major_name": "专业名称",
    "major_base": "专业名称主体",
    "major_tag": "备注关键词",
}

U03_MARK = "B_MULTI_USED"

# ============================================================
# 7. 配置校验
# ============================================================

_GLOSSARY_RISK_TAGS = (
    "选科缺失", "专业组缺失", "批次缺失", "批次不一致", "专业代码缺失",
    "备注不一致", "层次缺失", "辅助证据消歧", "使用次优候选",
    "层次不一致", "选科不一致", "专业组不一致", "专业代码不一致",
    "备注关键词多余", "备注关键词不一致", "弱匹配补救",
    "专业标签单侧为空", "批次性质缺失",
)
_MAX_REMARK_TAGS = 1024  # 掩码用 Python int，不受 int64 位数限制
_FORBIDDEN_SEPARATORS = frozenset({"(", ")", "（", "）", "-"})


def validate_config():
    """基础配置校验；失败抛 ConfigError，消息指明出错项。读取模块全局变量。"""
    from errors import ConfigError

    g = globals()

    bad_prov = [p for p in g["B_EARLY_IMPLICIT_NO_PROVINCES"] if p not in g["PROVINCE_NAMES"]]
    if bad_prov:
        raise ConfigError(f"B_EARLY_IMPLICIT_NO_PROVINCES 含非法省份: {bad_prov}")
    for i, w in enumerate(g["B_EARLY_NORMAL_WORDS"]):
        if not str(w).strip():
            raise ConfigError(f"B_EARLY_NORMAL_WORDS 第 {i} 个元素为空")

    extras = g["REMARK_EXTRAS_RAW"]
    tags = g["REMARK_TAGS"]
    if not tags:
        extras = {"groups": {}, "generic": [], "gender": {"male": [], "female": []}}
    groups = extras.get("groups", {})
    if not isinstance(groups, dict):
        raise ConfigError("REMARK_EXTRAS_RAW.groups 必须是对象")
    seen_groups = {}
    for gname, members in groups.items():
        if not isinstance(gname, str) or not gname.strip() or not isinstance(members, list):
            raise ConfigError(f"关键词组结构错误: {gname!r}")
        for tag in members:
            if tag not in tags:
                raise ConfigError(f"关键词组 {gname!r} 含不存在的标签: {tag!r}")
            if tag in seen_groups and seen_groups[tag] != gname:
                raise ConfigError(f"标签 {tag!r} 同时属于组 {seen_groups[tag]!r} 和 {gname!r}")
            seen_groups[tag] = gname
    generic = extras.get("generic", [])
    for tag in generic:
        if tag not in tags:
            raise ConfigError(f"泛化标签不存在: {tag!r}")
        if tag in seen_groups:
            raise ConfigError(f"泛化标签不能属于关键词组: {tag!r}")
    gender = extras.get("gender", {})
    male, female = set(gender.get("male", [])), set(gender.get("female", []))
    for tag in male | female:
        if tag not in tags:
            raise ConfigError(f"性别标签不存在: {tag!r}")
    if male & female:
        raise ConfigError(f"性别标签同时属于男/女: {sorted(male & female)}")

    expected = {"U01", "U02", "U03", "U04", "U05"}
    if set(g["REASON_CODES"]) != expected:
        raise ConfigError(
            f"REASON_CODES 键必须恰为 U01–U05，实际为 {sorted(g['REASON_CODES'])}")

    risk_tags = list(g["RISK_TAGS"])
    dup = sorted({t for t in risk_tags if risk_tags.count(t) > 1})
    if dup:
        raise ConfigError(f"RISK_TAGS 存在重复项: {dup}")
    missing = [t for t in _GLOSSARY_RISK_TAGS if t not in risk_tags]
    if missing:
        raise ConfigError(f"RISK_TAGS 缺少术语表标签: {missing}")

    for state, tag in g["RISK_BY_STATE"].items():
        if tag not in risk_tags:
            raise ConfigError(f"RISK_BY_STATE[{state!r}] 的值 {tag!r} 不在 RISK_TAGS 中")

    bad_levels = set(g["ALLOW_ASSIGN_LEVELS"]) - {"STRONG", "NORMAL", "WEAK"}
    if bad_levels:
        raise ConfigError(f"ALLOW_ASSIGN_LEVELS 含非法等级: {sorted(bad_levels)}")

    conflict_fields = tuple(g["CONFLICT_FIELDS"])
    if len(conflict_fields) != len(set(conflict_fields)):
        raise ConfigError(f"CONFLICT_FIELDS 存在重复项: {conflict_fields}")
    if set(conflict_fields) != {"layer", "subject", "major_group", "code"}:
        raise ConfigError(
            f"CONFLICT_FIELDS 必须恰为 layer/subject/major_group/code，实际为 {conflict_fields}")

    hard_conflict = g["HARD_CONFLICT"]
    if set(hard_conflict) != set(conflict_fields):
        raise ConfigError(
            f"HARD_CONFLICT 的键必须与 CONFLICT_FIELDS 一致，实际为 {sorted(hard_conflict)}")
    for field, is_hard in hard_conflict.items():
        if not isinstance(is_hard, bool):
            raise ConfigError(
                f"HARD_CONFLICT[{field!r}] 必须是 bool，实际为 {type(is_hard).__name__}")

    subject_map = g["SUBJECT_MAP"]
    for src, target in subject_map.items():
        if subject_map.get(target) != target:
            raise ConfigError(
                f"SUBJECT_MAP 不幂等: {src!r} -> {target!r}，"
                f"但 {target!r} 再映射为 {subject_map.get(target)!r}")

    tags = g["REMARK_TAGS"]
    if len(tags) > _MAX_REMARK_TAGS:
        raise ConfigError(f"备注标签数 {len(tags)} 超过上限 {_MAX_REMARK_TAGS}")

    sep = g["REMARK_SEPARATOR"]
    if not isinstance(sep, str) or not sep:
        raise ConfigError("REMARK_SEPARATOR 不能为空")
    if sep.strip() == "":
        raise ConfigError(f"REMARK_SEPARATOR 不能是空白字符: {sep!r}")
    if sep in _FORBIDDEN_SEPARATORS:
        raise ConfigError(f"REMARK_SEPARATOR 不能是括号或 '-': {sep!r}")
    for tag, words in tags.items():
        for w in words:
            if sep in w:
                raise ConfigError(
                    f"REMARK_SEPARATOR {sep!r} 出现在标签 {tag!r} 的关键词 {w!r} 中")
    for p in g["NEGATION_PREFIXES"]:
        if sep in p:
            raise ConfigError(f"REMARK_SEPARATOR {sep!r} 出现在否定前缀 {p!r} 中")

    # ---- 依赖 normalizer 的校验（函数内导入，避免循环导入）----
    import normalizer

    _validate_remark_words_normalized(normalizer, g)
    _validate_batch_alias(normalizer, g["BATCH_ALIAS"])

    # ---- 本规格新增配置校验（Requirement 18 第 3 条）----
    def _nonempty_str(name, value):
        if not isinstance(value, str) or not value or not value.strip():
            raise ConfigError(f"{name} 必须是非空字符串，实际为 {value!r}")

    # (a) R704 开关与阈值
    sim_enabled = g["SIMILARITY_FALLBACK_ENABLED"]
    if not isinstance(sim_enabled, bool):
        raise ConfigError(f"SIMILARITY_FALLBACK_ENABLED 必须是 bool，实际为 {type(sim_enabled).__name__}")
    if sim_enabled:
        v = g["SIMILARITY_THRESHOLD"]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not (0 < v <= 1):
            raise ConfigError(f"SIMILARITY_THRESHOLD 必须在 (0, 1] 内，实际为 {v!r}")
        v = g["SIMILARITY_GAP"]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not (0 <= v <= 1):
            raise ConfigError(f"SIMILARITY_GAP 必须在 [0, 1] 内，实际为 {v!r}")

    # (b) 专业标签多值分隔符
    prof_sep = g["PROF_SEPARATOR"]
    if not isinstance(prof_sep, str) or not prof_sep or any(ch.isspace() for ch in prof_sep):
        raise ConfigError(f"PROF_SEPARATOR 必须是非空且不含空白的字符串，实际为 {prof_sep!r}")

    # (c) 批次性质合法取值与映射
    for side in ("A", "B"):
        legal = g[f"{side}_BATCH_LEGAL"]
        mapping = g[f"{side}_BATCH_MAP"]
        if not isinstance(legal, (set, frozenset)) or len(legal) < 2:
            raise ConfigError(f"{side}_BATCH_LEGAL 必须至少含 2 个元素，实际为 {legal!r}")
        if len(set(legal)) != len(legal):
            raise ConfigError(f"{side}_BATCH_LEGAL 含重复元素: {legal!r}")
        for value in legal:
            if not isinstance(value, str) or not value:
                raise ConfigError(f"{side}_BATCH_LEGAL 含非字符串或空值: {value!r}")
        if not isinstance(mapping, dict):
            raise ConfigError(f"{side}_BATCH_MAP 必须是字典")
        if not set(mapping) <= set(legal):
            raise ConfigError(f"{side}_BATCH_MAP 的键必须在合法取值内: {sorted(mapping)}")
        for k, v in mapping.items():
            if not isinstance(v, str) or not v:
                raise ConfigError(f"{side}_BATCH_MAP[{k!r}] 必须是非空字符串")
    mapped_a = {g["A_BATCH_MAP"].get(v, v) for v in g["A_BATCH_LEGAL"]}
    mapped_b = {g["B_BATCH_MAP"].get(v, v) for v in g["B_BATCH_LEGAL"]}
    if mapped_a != mapped_b or len(mapped_a) != 2:
        raise ConfigError(
            f"两侧批次性质映射后的取值集合必须相同且恰含 2 个元素：A={sorted(mapped_a)} B={sorted(mapped_b)}")

    # (d) 列名配置项
    for name in ("A_PROF_COLUMN", "B_PROF_COLUMN", "A_BATCH_NATURE_COLUMN",
                 "B_BATCH_NATURE_COLUMN", "A_LAYER_COLUMN", "A_NUMBER_COLUMN",
                 "B_KEYWORD_COLUMN", "B_COLLECT_COLUMN"):
        _nonempty_str(name, g[name])
    for name, _src in g["MATCH_NEW_COLUMNS"]:
        _nonempty_str(name, name)

    # (e) U04 B_ID 上限
    limit = g["U04_B_ID_LIMIT"]
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ConfigError(f"U04_B_ID_LIMIT 必须是不小于 1 的整数，实际为 {limit!r}")

    # (f) 风险标签与规则编号登记
    for tag in (g["RISK_PROF_EMPTY"], g["RISK_BATCH_MISSING"]):
        if risk_tags.count(tag) != 1:
            raise ConfigError(f"RISK_TAGS 必须恰含一次 {tag!r}")
    rules = [r[0] for r in g["RULE_TABLE"]]
    for rule in (g["RULE_UNIQUE_CLAIM"], g["RULE_SIMILARITY"], g["RULE_STAGE2"]):
        if rules.count(rule) != 1:
            raise ConfigError(f"RULE_TABLE 必须恰含一次 {rule!r}")

    # (g) R703 运行模式与放行开关
    if g["CLAIM_MODE"] not in ("off", "dry_run", "on"):
        raise ConfigError(f"CLAIM_MODE 取值非法: {g['CLAIM_MODE']!r}")
    release = g["CLAIM_RELEASE"]
    expected_keys = {"plan_tag", "remark_tag", "keyword_group", "major_group", "major_code"}
    if not isinstance(release, dict) or set(release) != expected_keys:
        raise ConfigError(f"CLAIM_RELEASE 键必须恰为 {sorted(expected_keys)}")
    for k, v in release.items():
        if not isinstance(v, bool):
            raise ConfigError(f"CLAIM_RELEASE[{k!r}] 必须是 bool，实际为 {type(v).__name__}")

    # (h) A 批次开关
    if not isinstance(g["A_BATCH_PARTICIPATES_AS_REMARK"], bool):
        raise ConfigError("A_BATCH_PARTICIPATES_AS_REMARK 必须是 bool")

    # (i) 按专业标签归并内部专业名称主体规则校验
    prof_major_map = g["PROF_TAG_MAJOR_BASE_MAP"]
    if not isinstance(prof_major_map, (tuple, list)):
        raise ConfigError("PROF_TAG_MAJOR_BASE_MAP 必须是 tuple 或 list")
    for idx, item in enumerate(prof_major_map):
        if not isinstance(item, (tuple, list)) or len(item) != 3:
            raise ConfigError(f"PROF_TAG_MAJOR_BASE_MAP[{idx}] 必须是长度为 3 的元组: {item!r}")
        for part_name, val in zip(("专业标签", "名称必含词", "目标专业名"), item):
            _nonempty_str(f"PROF_TAG_MAJOR_BASE_MAP[{idx}].{part_name}", val)

    # 规则表校验（延迟导入，避免 config 与 rule_engine 循环导入）
    import rule_engine

    rule_engine.validate_rules()


def _validate_remark_words_normalized(normalizer, g):
    """备注关键词与否定前缀经 norm_text 后必须非空，且不含备注分隔符（Req 3.10、3.16）。"""
    from errors import ConfigError

    sep = g["REMARK_SEPARATOR"]
    seps = {sep, normalizer.norm_text(sep)} - {None}

    def check(kind, owner, word):
        norm = normalizer.norm_text(word)
        if norm is None:
            raise ConfigError(f"{kind} {word!r}{owner} 经标准化后为空")
        for s in seps:
            if s in norm:
                raise ConfigError(
                    f"REMARK_SEPARATOR {sep!r} 出现在{kind} {word!r}{owner} 标准化后的 {norm!r} 中")

    for tag, words in g["REMARK_TAGS"].items():
        for w in words:
            check("备注关键词", f"（标签 {tag!r}）", w)
    for p in g["NEGATION_PREFIXES"]:
        check("否定前缀", "", p)


def _validate_batch_alias(normalizer, raw):
    """批次别名表校验（Req 3.20）：

    1. 同省份内键清洗（步骤①–④）后相同而值不同 -> ConfigError；
    2. 每个值在其键的省份下（"*" 键在 "*" 及别名表出现的每个省份下），
       经步骤①–⑤、成分抽取、合成后必须等于自身 -> ConfigError。
    """
    from errors import ConfigError

    # 1) 冲突检测
    seen = {}  # (省份, 清洗后主体) -> (首个原键文本, 值)
    entries = []  # (省份, 原键文本, 值)
    for (province, text), value in raw.items():
        entries.append((province, text, value))
        body, _ = normalizer.clean_batch_steps_1_4(text)
        if body is None:
            continue
        key = (province, body)
        if key in seen and seen[key][1] != value:
            first_text, first_value = seen[key]
            raise ConfigError(
                f"BATCH_ALIAS 冲突: 省份 {province!r} 下键 {first_text!r} 与 {text!r} "
                f"清洗后同为 {body!r}，但值不同: {first_value!r} vs {value!r}")
        seen.setdefault(key, (text, value))

    # 2) 值的自洽检测
    table = normalizer.build_alias_table(raw)
    named_provinces = sorted({p for p, _, _ in entries if p != "*"})
    for province, text, value in entries:
        targets = ["*"] + named_provinces if province == "*" else [province]
        for target in targets:
            body, _ = normalizer.clean_batch(value, target, table)
            name = normalizer.compose_batch_name(normalizer.extract_components(body))
            if name != value:
                raise ConfigError(
                    f"BATCH_ALIAS 值不自洽: 键 ({province!r}, {text!r}) 的值 {value!r} "
                    f"在省份 {target!r} 下处理后为 {name!r}，不等于自身")

# ============================================================
# 硬规则（本规格新增，Requirement 1–4、18）
# ============================================================

# 专业标签：A/B 列名、多值分隔符
A_PROF_COLUMN = "专业标签"
B_PROF_COLUMN = "标签"
PROF_SEPARATOR = ";"

# 按专业标签归并内部专业名称主体：(要求包含的专业标签, 原专业名称主体必含子串, 归并后的标准专业名称主体)
# 仅作用于内部匹配键 major_base，不修改输出表原始“专业名称”列，也不影响其它专业精确同名匹配。
PROF_TAG_MAJOR_BASE_MAP = (
    ("边防军人子女预科班", "预科", "边防军人子女预科班"),
)

# 批次性质：A/B 列名、合法取值集合、取值映射（B 侧“普通批”→“普通类”）
A_BATCH_NATURE_COLUMN = "批次类型"
B_BATCH_NATURE_COLUMN = "批次"
A_BATCH_LEGAL = frozenset({"普通类", "提前批"})
B_BATCH_LEGAL = frozenset({"普通类", "普通批", "提前批"})
A_BATCH_MAP = {}
B_BATCH_MAP = {"普通批": "普通类"}

# A 侧层次改读该列；A 的编号列（BSHEET 关联e_id 来源）
A_LAYER_COLUMN = "专业层次"
A_NUMBER_COLUMN = "编号"

# B 的专业备注改读关键词列
B_KEYWORD_COLUMN = "关键字"

# A 的批次列是否作为备注来源（默认不参与匹配）
A_BATCH_PARTICIPATES_AS_REMARK = False

# U04 原因说明里列出的 B_ID 数量上限
U04_B_ID_LIMIT = 5

# 旧“三个新列”仅保留名称用于撞名兼容/历史测试，匹配表已不再生成
MATCH_NEW_COLUMNS = (
    ("新最高", "最高分"),
    ("新最低", "最低分"),
    ("新最低位次", "最低分位次"),
)

# 输入契约（Requirement 10）：这些配置列必须存在于原始表头，缺失即 FatalDataError。
INPUT_REQUIRED_A_COLUMNS = (A_PROF_COLUMN, A_BATCH_NATURE_COLUMN, A_NUMBER_COLUMN)
INPUT_REQUIRED_B_COLUMNS = (B_PROF_COLUMN, B_BATCH_NATURE_COLUMN)

# t24 匹配表新增：B 元数据四列（按模板顺序）与 A 判定四列
B_OUTPUT_META_COLUMNS = ("入库ID", "轮次编号", "任务编号", "单元编号")
# t25/t26：匹配表赋值目标列 -> B 源列（7 基础 + 5 最近一年，共 12）
# MATCH 有效 B 覆盖；B 空保留 A 原值；非 MATCH 保留 A 原值。
MATCH_SCORE_TARGETS = (
    ("录取人数", "录取人数"),
    ("最近一年录取人数", "录取人数"),
    ("最低分", "最低分"),
    ("最近一年最低分", "最低分"),
    ("最低位次", "最低分位次"),
    ("最近一年最低位次", "最低分位次"),
    ("最高分", "最高分"),
    ("最近一年最高分", "最高分"),
    ("最高位次", "最高分位次"),
    ("最近一年最高位次", "最高分位次"),
    ("平均分", "平均分"),
    ("平均位次", "平均分位次"),
)
MATCH_JUDGMENT_COLUMNS = ("match_status", "match_rule", "match_level_cn", "risk")

# A 原始表头与输出原因列/新列重名时禁止继续（Requirement 10）。
OUTPUT_REASON_COLUMNS = (
    "match_status", "match_rule", "match_level_cn", "reason", "reason_desc", "risk", "B_ID",
)
OUTPUT_RESERVED_A_COLUMNS = (OUTPUT_REASON_COLUMNS
    + tuple(name for name, _src in MATCH_NEW_COLUMNS)
    + B_OUTPUT_META_COLUMNS)

# 风险标签
RISK_PROF_EMPTY = "专业标签单侧为空"
RISK_BATCH_MISSING = "批次性质缺失"

# 规则编号
RULE_UNIQUE_CLAIM = "R703"
RULE_SIMILARITY = "R704"
RULE_STAGE2 = "R705"
