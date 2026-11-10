# -*- coding: utf-8 -*-
"""
院校官网数据 批量打细分标签 —— gw 版
==========================================================================
和「专业标签处理_重构版.py」（招生计划大本版）的区别只在“取哪些字段”和“输出列叫什么”，
打标规则、否定语境、冲突裁决、兜底补标等全部逻辑完全一致。

本版取字段：
    省份                 —— 用来查规则表（相当于大本版的“生源地”）
    科类 + 批次 + 招生类型 + 计划性质 + 专业名称
                         —— 按这个顺序拼成“匹配文本”，再做规则匹配
输出：
    新增一列「标签」，命中多个用 ';' 分隔；没有命中就留空。

官网数据的特点（和招生计划大本不一样，处理时要注意）：
1. 颗粒度不一致：有的学校给到专业级，有的只给到专业组/投档线级，
   所以“专业名称”里会出现“院校投档线”“全部专业”这类非专业值。
2. 字段缺失多：批次、招生类型、计划性质大量为空，规则只能靠剩下的字段命中。
3. 字段取值很杂（科类 1500+ 种写法、批次 1500+ 种），所以一律按“包含”匹配，
   不做取值归一化——归一化会改变命中结果，需要你确认口径后再动。
4. 省份有 35 种，规则表只有 30 个省份，西藏、港澳台等没有规则，这些行不会打标。

性能：21 万行约 20~30 秒，内存峰值 200MB 左右，不需要临时文件。
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import zipfile
from typing import Iterable

# =========================================================================
# 一、配置区
# =========================================================================

TEMP_DIR = r"D:\Temp"
if os.path.isdir(TEMP_DIR):
    os.environ.setdefault("TEMP", TEMP_DIR)
    os.environ.setdefault("TMP", TEMP_DIR)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RULE_PATH = os.path.join(BASE_DIR, r"规则表/各省份升学路径细分.xlsx")

# 支持：单个文件 或 目录
INPUT_PATH = (r"C:\Users\kaopuai\Documents\WXWork\1688857750840631\Cache\File\2026-11"
              r"\抓取数据归档导出_17937961561793796186 - 副本.xlsx")
OUTPUT_DIR = os.path.join(BASE_DIR, r"output\官网打标版.xlsx")
OUTPUT_SUFFIX = "_gw"

# ---- 取字段配置（本版的核心差异）----
# 省份：用来查规则表，必须与规则表「省份」列的写法完全一致（如“内蒙古”不是“内蒙古自治区”）
DB_COL_PROVINCE = "省份"

# 拼成“匹配文本”的字段，按顺序拼接；某段如果已被前面拼进去的内容包含，会自动跳过
DB_COLS_TEXT = ("科类", "批次", "招生类型", "计划性质", "专业名称")

# 院校 / 学费：官网数据先不参与打标。若以后要启用“中外合作院校名单”“七所部属师范”等
# 依赖院校名称的逻辑，把这里改成 "院校"；学费列不存在就留空。
DB_COL_SCHOOL = ""
DB_COL_TUITION = ""

# ---- 输出 ----
# 是否额外输出一列“匹配文本”（调试用，默认关）
SW_SHOW_MATCH_TEXT = False
OUT_COL_AGG_LABELS = "标签"
OUT_COL_MATCH_TEXT = "匹配文本"

# 规则表列名
RULE_COL_PROVINCE = "省份"
RULE_COL_LABEL = "细分标签"
RULE_COL_KEYS = "提取字段"

# ---- 中外合作 JSON 兜底逻辑 ----
ENABLE_REMOVE_ZHONGWAI_BY_SCHOOL_JSON = True
ZHONGWAI_NEGATIVE_JSON_PATH = os.path.join(BASE_DIR, r"规则表/中外标签否定.json")

ENABLE_REMOVE_ZHONGWAI_BY_SCHOOL_TUITION_JSON = True
ZHONGWAI_TUITION_LIMIT_JSON_PATH = os.path.join(BASE_DIR, r"规则表/中外合作学费限制.json")

ENABLE_ADD_ZHONGWAI_BY_SCHOOL_JSON = True
ZHONGWAI_SCHOOL_JSON_PATH = os.path.join(BASE_DIR, r"规则表/中外合作办学院校.json")

# exact：院校名称归一化后完全一致才命中；contains：一方包含另一方也命中
ZHONGWAI_SCHOOL_JSON_MATCH_MODE = "exact"

# ---- 运行 / 性能参数 ----
PROGRESS_EVERY_ROWS = 50_000     # 每处理多少行打印一次进度，0=不打印
LIMIT_ROWS = 0                   # >0 时只处理前 N 行（抽样调试用），0=全部
OUTPUT_COMPRESS_LEVEL = 1        # 输出 xlsx 压缩级别 0~9，0=不压缩
TEXT_CACHE_MAX_ENTRIES = 200_000  # 文本→标签结果缓存上限，0=关闭
READ_CHUNK = 1 << 22             # 读 sheet XML 的块大小（4MB）

# =========================================================================
# 二、常量 / 正则（与大本版一致）
# =========================================================================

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
SPECIAL_SEGMENT_BREAK_SET = frozenset(SPECIAL_SEGMENT_BREAK_CHARS)

XINJIANG = "新疆"
FUJIAN = "福建"
LIAONING = "辽宁"
SHANXI = "山西"
HAINAN = "海南"

# 省份级排除规则
EXCLUDE_LABEL_BY_PATTERN = {
    "海南": [
        ("预科班", re.compile(r"预科班[（(]\s*民族班\s*[)）]")),
    ]
}

# 冲突裁决（keep > drop）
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

NEG_PREFIX_GONGFEI = frozenset({"非", "不"})
NEG_PREFIX_SHIFAN = frozenset({"非"})
SHIFAN_EXCLUDE_SUFFIXES = ("学院", "大学", "专科", "高等", "学校", "院校")
NEG_CONTEXT_SHIFAN = re.compile(
    r"(?:"
    r"(?:师范(?:专业|类)?)[^,，。；;:：()（）【】\[\]<>《》、/\\|+\-\s]{0,5}(?:除外|不含|不包括|不包含)"
    r")|(?:"
    r"(?:除外|不含|不包括|不包含|不招|不招收)[^,，。；;:：()（）【】\[\]<>《》、/\\|+\-\s]{0,5}师范(?:专业|类)?"
    r")"
)

# 校企合作：xx 可以包含括号，但不能跨越逗号/句号/分号/冒号/顿号/斜杠等
SCHOOL_ENTERPRISE_COMPANY_RE = re.compile(
    r"与(?P<company>[^,，。；;:：【】\[\]<>《》、/\|+\-\s]+?公司)(?P<action>合作|联合培养)"
)

# 南疆单列、对口援疆计划组合误判处理（作用于 norm_text_for_match 后的文本）
NANJIANG_DUIKOU_COMBO_RE = re.compile(r"南疆单列,?对口援疆计划")

# “含小语种、国家公费师范生”垃圾信息处理
XIAOYUZHONG_GUOJIA_GONGFEI_GARBAGE_RE = re.compile(r"含小语种,?国家公费师范生")

# 通用固定垃圾信息列表（后续发现新的固定文本往这里加一行即可）
GARBAGE_PHRASES = [
    "含综合评价",
    "不包含:公费师范生计划",
    "含预科",
    "师范分院",
    "国家及地方专项、南疆单列、对口援疆",
]

GONGFEI_BLOCK_LABELS = frozenset({
    "公费农科生",
    "国家公费师范生",
    "地方公费师范生",
    "省属公费师范生",
    "省属公费农科生",
})

# =========================================================================
# 三、文本归一化
# =========================================================================

_SYMBOL_MAP = {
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
_SYMBOL_TABLE = str.maketrans(_SYMBOL_MAP)

_RE_SYN_HAN_COLON = re.compile(r"含[：:]")
_RE_SYN_BAOHAN = re.compile(r"(包)*包含专业(专业)*")
_SPACE_RE = re.compile(r"\s+")


def get_str(v) -> str:
    return "" if v is None else str(v).strip()


def unify_symbols(s: str) -> str:
    if not s:
        return ""
    return str(s).translate(_SYMBOL_TABLE)


def apply_synonyms(s: str) -> str:
    if not s:
        return ""
    s = str(s)
    if "含" in s:
        s = _RE_SYN_HAN_COLON.sub("包含专业:", s)
    if "包含专业" in s:
        s = _RE_SYN_BAOHAN.sub("包含专业", s)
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
    return _SPACE_RE.sub("", s)


def norm_text_for_match(s: str) -> str:
    """归一化：同义词 → 全半角/标点统一 → 去空白。"""
    return remove_all_spaces(unify_symbols(apply_synonyms(s)))


_NORMALIZED_GARBAGE_PHRASES = [x for x in (norm_text_for_match(p) for p in GARBAGE_PHRASES) if x]
GENERIC_GARBAGE_RE = (
    re.compile("|".join(re.escape(x) for x in _NORMALIZED_GARBAGE_PHRASES))
    if _NORMALIZED_GARBAGE_PHRASES
    else None
)


def clean_garbage_from_text(text: str) -> str:
    """一次性清理三类垃圾片段（南疆组合 / 小语种公费组合 / 通用固定短语）。"""
    if not text:
        return text
    if "南疆" in text:
        text = NANJIANG_DUIKOU_COMBO_RE.sub("", text)
    if "小语种" in text:
        text = XIAOYUZHONG_GUOJIA_GONGFEI_GARBAGE_RE.sub("", text)
    if GENERIC_GARBAGE_RE is not None:
        text = GENERIC_GARBAGE_RE.sub("", text)
    return text


def build_match_text(values) -> tuple[str, str]:
    """把 DB_COLS_TEXT 那几个字段按顺序拼成匹配文本，返回 (展示用, 归一化后)。

    拼接时会去重：某一段如果已经被前面拼进去的内容包含，就跳过（与大本版逻辑一致）。
    """
    out_parts: list[str] = []
    joined_norm = ""
    for v in values:
        if not v:
            continue
        p_norm = norm_text_for_match(v)
        if not p_norm:
            continue
        if joined_norm and p_norm in joined_norm:
            continue
        out_parts.append(p_norm)
        joined_norm += p_norm
    full = "".join(out_parts)
    return full, norm_text_for_match(full)


# =========================================================================
# 四、规则构建
# =========================================================================

C_PLAIN = 0
C_SHIFAN = 1
C_GONGFEI = 2
C_GUOJIA = 3
C_DIFANG = 4
C_GAOXIAO = 5
C_YUKE = 6
C_XIAOQI = 7

K_LITERAL = 0
K_FREE_MEDICAL_DIRECTIONAL = 1
K_FREE_MEDICAL_YI = 2


def _literal_dispatch(lit: str) -> int:
    """按 has_non_negated_literal() 的 if 链顺序预先决定分支。"""
    if lit == CONFLICT_NORMAL_TEACHER_LABEL:
        return C_SHIFAN
    if "公费" in lit:
        return C_GONGFEI
    if CONFLICT_GUOJIA_SPECIAL_LABEL in lit:
        return C_GUOJIA
    if CONFLICT_DIFANG_SPECIAL_LABEL in lit:
        return C_DIFANG
    if CONFLICT_GAOXIAO_SPECIAL_LABEL in lit:
        return C_GAOXIAO
    if "预科" in lit:
        return C_YUKE
    if "校企联合" in lit:
        return C_XIAOQI
    return C_PLAIN


def split_multikey_cell(cell_text: str) -> list[str]:
    if not cell_text:
        return []
    s = str(cell_text).strip()
    if not s:
        return []
    keys: list[str] = []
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


def is_wildcard_key(key: str) -> bool:
    return ("XXX" in key) or ("xxx" in key) or ("X" in key) or ("x" in key)


_WILD_PLACEHOLDERS = (("XXX", r"(.+?)"), ("xxx", r"(.+?)"), ("X", r"(.+?)"), ("x", r"(.+?)"))


def compile_wildcard_regex(key: str) -> re.Pattern:
    esc = re.escape(key)
    for token, repl in _WILD_PLACEHOLDERS:
        esc = esc.replace(re.escape(token), repl)
    return re.compile(esc)


def _regex_gate_literals(key_norm: str) -> tuple[str, ...]:
    """通配符 key 去掉 X 占位后的字面片段：正则命中时必然都出现，可作闸门。"""
    return tuple(c for c in re.split(r"[Xx]+", key_norm) if c)


class RuleItem:
    """一条“提取字段”规则（预编译后）。"""

    __slots__ = ("label", "kind", "raw", "regex", "specs", "gate", "sort_key")

    def __init__(self, label, kind, raw, regex, specs, gate, sort_key):
        self.label = label
        self.kind = kind        # "single" / "and" / "regex"
        self.raw = raw          # 命中后输出的原文字段
        self.regex = regex      # 通配符规则用
        self.specs = specs      # [(检查器类型, 归一化字面量, 分支码), ...]
        self.gate = gate        # 必须出现的字面量元组；空表示无闸门
        self.sort_key = sort_key


def _make_specs(label: str, parts: list[str]):
    """把 [归一化字面量, ...] 变成 ([(检查器, 字面量, 分支码), ...], 闸门字面量元组)。"""
    specs = []
    gates = []
    for p in parts:
        p2 = norm_text_for_match(p)
        gates.append(p2)
        if label == FREE_MEDICAL_LABEL and p == FREE_MEDICAL_DIRECTIONAL_TOKEN:
            specs.append((K_FREE_MEDICAL_DIRECTIONAL, p2, C_PLAIN))
        elif label == FREE_MEDICAL_LABEL and p == "医":
            specs.append((K_FREE_MEDICAL_YI, p2, C_PLAIN))
        else:
            specs.append((K_LITERAL, p2, _literal_dispatch(p2)))
    return specs, tuple(gates)


def build_rules(rule_rows: Iterable[tuple]):
    """返回 (prov_rules, all_labels, label_keycount, label_index)。"""
    prov_map: dict[str, list[dict]] = {}
    label_keycount: dict[str, int] = {}

    for prov, label, keys_cell in rule_rows:
        prov = get_str(prov)
        label = get_str(label)
        if not prov or not label:
            continue

        if label == CONFLICT_NORMAL_TEACHER_LABEL:
            keys = [CONFLICT_NORMAL_TEACHER_LABEL]
        else:
            keys = split_multikey_cell(get_str(keys_cell))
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

        items: list[RuleItem] = []
        for k in keys2:
            parsed = parse_key_expr(k)
            if not parsed:
                continue
            kind, parts, raw = parsed
            match_raw = norm_text_for_match(raw)
            match_parts = [norm_text_for_match(p) for p in parts]
            sort_key = (len(match_raw), sum(len(p) for p in match_parts))
            specs, gate = _make_specs(label, match_parts)

            if is_wildcard_key(match_raw):
                items.append(RuleItem(
                    label, "regex", raw, compile_wildcard_regex(match_raw),
                    (), _regex_gate_literals(match_raw), sort_key,
                ))
                continue

            items.append(RuleItem(label, kind.lower(), raw, None, specs, gate, sort_key))

        items.sort(key=lambda it: it.sort_key, reverse=True)
        prov_map.setdefault(prov, []).append({"label": label, "items": items})

    all_labels = sorted(label_keycount.keys())
    label_index: dict[str, dict[str, list[RuleItem]]] = {}
    for prov, entries in prov_map.items():
        idx: dict[str, list[RuleItem]] = {}
        for entry in entries:
            idx.setdefault(entry["label"], entry["items"])
        label_index[prov] = idx
    return prov_map, all_labels, label_keycount, label_index


# =========================================================================
# 五、单行标签引擎
# =========================================================================

class RowCtx:
    """一行的匹配上下文：按需缓存否定语境正则的匹配区间。"""

    __slots__ = ("text", "memo")

    def __init__(self, text: str):
        self.text = text
        self.memo = None

    def spans(self, pattern: re.Pattern):
        memo = self.memo
        if memo is None:
            memo = self.memo = {}
        spans = memo.get(pattern)
        if spans is None:
            spans = [(m.start(), m.end()) for m in pattern.finditer(self.text)]
            memo[pattern] = spans
        return spans

    def in_span(self, pattern: re.Pattern, idx: int) -> bool:
        for s, e in self.spans(pattern):
            if s <= idx < e:
                return True
        return False

    def absent(self, pattern: re.Pattern) -> bool:
        return not self.spans(pattern)


def _literal_hit(text: str, ctx: RowCtx, code: int, lit: str) -> bool:
    """等价于 has_non_negated_literal(text, lit)，分支已预判、语境只扫一次。"""
    if code == C_PLAIN:
        return lit in text

    if code == C_GONGFEI:
        start = 0
        while True:
            idx = text.find(lit, start)
            if idx < 0:
                return False
            if idx == 0 or text[idx - 1] not in NEG_PREFIX_GONGFEI:
                return True
            start = idx + 1

    if code == C_SHIFAN:
        if NEG_CONTEXT_SHIFAN.search(text):
            return False
        start = 0
        lit_len = len(lit)
        while True:
            idx = text.find(lit, start)
            if idx < 0:
                return False
            prev_ok = idx == 0 or text[idx - 1] not in NEG_PREFIX_SHIFAN
            if prev_ok and not ctx.in_span(NEG_CONTEXT_PUBLIC_NORMAL_FOR_SHIFAN, idx):
                suffix = text[idx + lit_len: idx + lit_len + 2]
                if not any(suffix.startswith(x) for x in SHIFAN_EXCLUDE_SUFFIXES):
                    return True
            start = idx + 1

    if code == C_GUOJIA:
        if "含" not in text and ctx.absent(NEG_CONTEXT_GUOJIA_SPECIAL_WITH_HAN):
            return lit in text
        start = 0
        while True:
            idx = text.find(lit, start)
            if idx < 0:
                return False
            if not _has_invalid_han_prefix(text, ctx, idx):
                return True
            start = idx + 1

    if code == C_DIFANG:
        if ctx.absent(NEG_CONTEXT_DIFANG_SPECIAL_WITH_GUOJIA):
            return lit in text
        start = 0
        while True:
            idx = text.find(lit, start)
            if idx < 0:
                return False
            if not ctx.in_span(NEG_CONTEXT_DIFANG_SPECIAL_WITH_GUOJIA, idx):
                return True
            start = idx + 1

    if code == C_GAOXIAO:
        if ctx.absent(NEG_CONTEXT_GAOXIAO_SPECIAL_LIAONING):
            return lit in text
        start = 0
        while True:
            idx = text.find(lit, start)
            if idx < 0:
                return False
            if not ctx.in_span(NEG_CONTEXT_GAOXIAO_SPECIAL_LIAONING, idx):
                return True
            start = idx + 1

    if code == C_YUKE:
        if ctx.absent(NEG_CONTEXT_PREP_SPECIAL_INVALID):
            return lit in text
        start = 0
        while True:
            idx = text.find(lit, start)
            if idx < 0:
                return False
            if not ctx.in_span(NEG_CONTEXT_PREP_SPECIAL_INVALID, idx):
                return True
            start = idx + 1

    if code == C_XIAOQI:
        if ctx.absent(NEG_CONTEXT_SCHOOL_ENTERPRISE_UNION_INVALID):
            return lit in text
        start = 0
        while True:
            idx = text.find(lit, start)
            if idx < 0:
                return False
            if not ctx.in_span(NEG_CONTEXT_SCHOOL_ENTERPRISE_UNION_INVALID, idx):
                return True
            start = idx + 1

    return lit in text   # 理论上到不了这里


def _has_invalid_han_prefix(text: str, ctx: RowCtx, idx: int) -> bool:
    if ctx.in_span(NEG_CONTEXT_GUOJIA_SPECIAL_WITH_HAN, idx):
        return True
    seg_start = idx
    while seg_start > 0 and text[seg_start - 1] not in SPECIAL_SEGMENT_BREAK_SET:
        seg_start -= 1
    return "含" in text[seg_start:idx]


def _free_medical_directional(text: str, ctx: RowCtx) -> bool:
    lit = FREE_MEDICAL_DIRECTIONAL_TOKEN
    if lit not in text:
        return False
    invalid_follow = FREE_MEDICAL_INVALID_DIRECTIONAL_FOLLOW
    if "培养军" not in text and ctx.absent(NEG_CONTEXT_FREE_MEDICAL_DIRECTIONAL_INVALID):
        return True
    start = 0
    lit_len = len(lit)
    while True:
        idx = text.find(lit, start)
        if idx < 0:
            return False
        suffix = text[idx + lit_len: idx + lit_len + len(invalid_follow)]
        if not suffix.startswith(invalid_follow) and not ctx.in_span(
            NEG_CONTEXT_FREE_MEDICAL_DIRECTIONAL_INVALID, idx
        ):
            return True
        start = idx + 1


def _free_medical_yi(text: str, ctx: RowCtx) -> bool:
    if "医" not in text:
        return False
    if ctx.absent(NEG_CONTEXT_FREE_MEDICAL_YI_INVALID):
        return True
    start = 0
    while True:
        idx = text.find("医", start)
        if idx < 0:
            return False
        if not ctx.in_span(NEG_CONTEXT_FREE_MEDICAL_YI_INVALID, idx):
            return True
        start = idx + 1


def _check_spec(text: str, ctx: RowCtx, spec) -> bool:
    check_kind, lit, code = spec
    if check_kind == K_LITERAL:
        return _literal_hit(text, ctx, code, lit)
    if check_kind == K_FREE_MEDICAL_DIRECTIONAL:
        return _free_medical_directional(text, ctx)
    return _free_medical_yi(text, ctx)


def _match_item(text: str, ctx: RowCtx, item: RuleItem):
    """等价于原版 match_item()：返回 (是否命中, 原文字段)。"""
    gate = item.gate
    if gate:
        for g in gate:
            if g not in text:
                return False, None

    if item.kind == "regex":
        m = item.regex.search(text)
        if not m:
            return False, None
        return True, m.group(0)

    if item.kind == "single":
        ok = _check_spec(text, ctx, item.specs[0])
        return ok, (item.raw if ok else None)

    for spec in item.specs:
        if not _check_spec(text, ctx, spec):
            return False, None
    return True, item.raw


def _remove_labels(pairs: list[tuple[str, str]], remove_set) -> list[tuple[str, str]]:
    if not remove_set:
        return pairs
    return [(lbl, hk) for lbl, hk in pairs if lbl not in remove_set]


_PROV_NORM_CACHE: dict[str, str] = {}


def norm_prov_name(prov: str) -> str:
    """省份名归一化（结果缓存，30 个省份只会算 30 次）。"""
    cached = _PROV_NORM_CACHE.get(prov)
    if cached is not None:
        return cached
    p = get_str(prov)
    for suf in ("省", "市"):
        if p.endswith(suf):
            p = p[:-1]
    p = (p.replace("壮族自治区", "").replace("回族自治区", "")
          .replace("维吾尔自治区", "").replace("自治区", ""))
    p = p.strip()
    _PROV_NORM_CACHE[prov] = p
    return p


def _pairs_to_lists(pairs: list[tuple[str, str]]):
    if not pairs:
        return [], []
    return [p[0] for p in pairs], [p[1] for p in pairs]


class LabelEngine:
    """规则表 + JSON 名单 → 逐行标签。"""

    def __init__(self, prov_rules, all_labels, label_keycount, label_index,
                 zhongwai_negative_map, zhongwai_tuition_limit_map, zhongwai_school_items):
        self.prov_rules = prov_rules
        self.all_labels = all_labels
        self.label_keycount = label_keycount
        self.label_index = label_index
        self.zhongwai_negative_map = zhongwai_negative_map
        self.zhongwai_tuition_limit_map = zhongwai_tuition_limit_map

        self._school_norm_cache: dict[str, str] = {}
        self._text_cache: dict[tuple[str, str], tuple[tuple[str, ...], tuple[str, ...]]] = {}
        self._text_cache_max = TEXT_CACHE_MAX_ENTRIES

        mode = (get_str(ZHONGWAI_SCHOOL_JSON_MATCH_MODE) or "exact").lower()
        if mode not in ("exact", "contains"):
            raise ValueError(
                "ZHONGWAI_SCHOOL_JSON_MATCH_MODE 只能是 exact 或 contains，当前值："
                f"{ZHONGWAI_SCHOOL_JSON_MATCH_MODE}"
            )
        self.school_mode = mode
        self.school_exact: dict[str, str] = {}
        self.school_contains: list[tuple[str, str]] = []
        for it in zhongwai_school_items or ():
            key = it.get("norm", "")
            if not key:
                continue
            if mode == "exact":
                self.school_exact.setdefault(key, it.get("raw", key))
            else:
                self.school_contains.append((key, it.get("raw", key)))

    def school_norm(self, school: str) -> str:
        cached = self._school_norm_cache.get(school)
        if cached is None:
            cached = norm_text_for_match(school)
            if len(self._school_norm_cache) < 200_000:
                self._school_norm_cache[school] = cached
        return cached

    # ---- 主入口 ----
    def compute(self, prov_val: str, text: str, school: str = "", tuition_value=None):
        if not prov_val or not text:
            return [], []
        if prov_val not in self.prov_rules:
            return [], []

        cache_key = (prov_val, text)
        cached = self._text_cache.get(cache_key) if self._text_cache_max else None
        if cached is not None:
            labels = list(cached[0])
            hits = list(cached[1])
        else:
            labels, hits = self._compute_rule_stage(prov_val, text)
            if self._text_cache_max:
                if len(self._text_cache) >= self._text_cache_max:
                    self._text_cache.clear()
                self._text_cache[cache_key] = (tuple(labels), tuple(hits))

        return self._post_process(prov_val, text, school, tuition_value, labels, hits)

    # ---- 规则匹配阶段 ----
    def _compute_rule_stage(self, prov_val: str, text: str):
        entries = self.prov_rules.get(prov_val)
        if not entries:
            return [], []

        ctx = RowCtx(text)
        is_xinjiang = norm_prov_name(prov_val) == XINJIANG

        labels: list[str] = []
        hits: list[str] = []
        seen: set[str] = set()

        if is_xinjiang and RE_YOUSHI.search(text):
            m_job = RE_DINGXIANG_JOB.search(text)
            if m_job:
                labels.append("地方优师专项")
                hits.append(f"定向{m_job.group(1)}就业+优师专项")
                seen.add("地方优师专项")
            else:
                labels.append("国家优师专项")
                hits.append("优师专项")
                seen.add("国家优师专项")

        gongfei_neg = None
        for entry in entries:
            label = entry["label"]
            if is_xinjiang and (label == "国家优师专项" or label == "地方优师专项"):
                continue
            if label in seen:
                continue

            first_hit = None
            for item in entry["items"]:
                ok, hit_str = _match_item(text, ctx, item)
                if ok:
                    first_hit = hit_str
                    break

            if not first_hit:
                continue
            if "公费" in label:
                if gongfei_neg is None:
                    gongfei_neg = NEG_CONTEXT_GONGFEI.search(text) is not None
                if gongfei_neg:
                    continue

            labels.append(label)
            hits.append(first_hit)
            seen.add(label)

        return labels, hits

    # ---- 后处理阶段 ----
    def _post_process(self, prov_val, text, school, tuition_value, labels, hits):
        # 1) 校企合作兜底
        if (SCHOOL_ENTERPRISE_LABEL not in labels
                and "与" in text and "公司" in text):
            m = SCHOOL_ENTERPRISE_COMPANY_RE.search(text)
            if m:
                labels.append(SCHOOL_ENTERPRISE_LABEL)
                hits.append(m.group(0))

        # 2) 省份级排除规则
        rules = EXCLUDE_LABEL_BY_PATTERN.get(prov_val)
        if rules and labels:
            remove_set = {lbl for lbl, rg in rules if rg.search(text)}
            if remove_set:
                labels, hits = _pairs_to_lists(_remove_labels(list(zip(labels, hits)), remove_set))

        prov_norm = norm_prov_name(prov_val)

        # 3) 福建公费师范裁决
        if prov_norm == FUJIAN and labels:
            label_set = set(labels)
            has_public = _literal_hit(text, RowCtx(text), C_GONGFEI, "公费师范")
            has_national = "国家公费师范生" in label_set
            has_compound = "复合型公费师范" in label_set
            has_provincial = "省属公费师范生" in label_set
            if has_national or has_compound:
                if has_provincial:
                    labels, hits = _pairs_to_lists(
                        _remove_labels(list(zip(labels, hits)), {"省属公费师范生"}))
            elif has_public and not has_provincial:
                labels.append("省属公费师范生")
                hits.append("公费师范")

        # 4) 七所部属师范院校补标
        if school and "国家公费师范生" not in labels:
            school_norm = unify_symbols(school).strip()
            if school_norm in NATIONAL_GONGFEI_SCHOOLS:
                ok, hit_key = False, None
                for item in self.label_index.get(prov_val, {}).get("国家公费师范生", ()):
                    ok, hit_key = _match_item(text, RowCtx(text), item)
                    if ok:
                        break
                if not ok:
                    has_gongfei = ("公费师范生" in text) or ("公费师范" in text)
                    if has_gongfei and NEG_CONTEXT_GONGFEI.search(text) is None:
                        ok = True
                        hit_key = "公费师范生" if "公费师范生" in text else "公费师范"
                if ok and NEG_CONTEXT_GONGFEI.search(text):
                    ok = False
                if ok:
                    labels.append("国家公费师范生")
                    hits.append(hit_key)

        # 5) 目标脚本原有冲突裁决
        labels, hits = self._apply_target_original_conflicts(prov_norm, school, labels, hits)

        # 6) 通用否定 / JSON / 冲突裁决
        if HAINAN_PREP_LABEL in labels and NEG_CONTEXT_PREP_EXEMPT.search(text):
            labels, hits = _pairs_to_lists(
                _remove_labels(list(zip(labels, hits)), {HAINAN_PREP_LABEL}))

        if CONFLICT_ZHONGWAI_LABEL in labels and NEG_CONTEXT_ZHONGWAI.search(text):
            labels, hits = _pairs_to_lists(
                _remove_labels(list(zip(labels, hits)), {CONFLICT_ZHONGWAI_LABEL}))

        if CONFLICT_ZHONGWAI_LABEL in labels:
            labels, hits = self._remove_zhongwai_by_school_json(school, text, labels, hits)
        if CONFLICT_ZHONGWAI_LABEL in labels:
            labels, hits = self._remove_zhongwai_by_school_tuition(school, tuition_value, labels, hits)
        if labels:
            labels, hits = self._resolve_label_conflicts(prov_val, labels, hits, text)

        # 7) 中外合作院校 JSON 补标
        hit_school = self._match_zhongwai_school(school)
        if hit_school and CONFLICT_ZHONGWAI_LABEL not in labels:
            labels.append(CONFLICT_ZHONGWAI_LABEL)
            hits.append(f"中外合作院校JSON:{hit_school}")
        return labels, hits

    def _apply_target_original_conflicts(self, prov_norm, school, labels, hits):
        if not labels:
            return labels, hits
        pairs = list(zip(labels, hits))
        label_set = set(labels)

        if "边防军人子女预科班" in label_set:
            pairs = _remove_labels(pairs, {"少数民族预科班", "预科班"})
        elif "少数民族预科班" in label_set and "预科班" in label_set:
            pairs = _remove_labels(pairs, {"预科班"})
        label_set = {p[0] for p in pairs}

        if prov_norm == LIAONING and "地方专项" in label_set and "高校专项" in label_set:
            if "高校专项" in dict(pairs).get("地方专项", ""):
                pairs = _remove_labels(pairs, {"高校专项"})
                label_set = {p[0] for p in pairs}

        if prov_norm == SHANXI and "国家公费师范生" in label_set and "地方公费师范生" in label_set:
            pairs = _remove_labels(pairs, {"地方公费师范生"})
            label_set = {p[0] for p in pairs}

        for keep_label, drop_label in CONFLICT_KEEP_RULES:
            if keep_label in label_set and drop_label in label_set:
                pairs = _remove_labels(pairs, {drop_label})
                label_set = {p[0] for p in pairs}

        if "定向就业" in label_set:
            has_gongfei_block = any(lbl in label_set for lbl in GONGFEI_BLOCK_LABELS)
            if has_gongfei_block or "军" in (school or ""):
                pairs = _remove_labels(pairs, {"定向就业"})
                label_set = {p[0] for p in pairs}

        if "定向就业" in label_set and any("优师" in lbl for lbl in label_set):
            pairs = _remove_labels(pairs, {"定向就业"})

        return _pairs_to_lists(pairs)

    def _resolve_label_conflicts(self, prov_val, labels, hits, text):
        pairs = list(zip(labels, hits))
        label_set = {p[0] for p in pairs}
        prov_norm = norm_prov_name(prov_val)

        if prov_norm == HAINAN and HAINAN_ETHNIC_LABEL in label_set and HAINAN_PREP_LABEL in label_set:
            pairs = _remove_labels(pairs, {HAINAN_PREP_LABEL})
            label_set = {p[0] for p in pairs}

        youshi_labels = {lbl for lbl in label_set
                         if ("优师" in lbl or lbl == CONFLICT_YOUSHI_SPECIAL_LABEL)}
        public_normal_labels = {lbl for lbl in label_set
                                if ("公费师范" in lbl or lbl == CONFLICT_PUBLIC_NORMAL_LABEL)}
        normal_teacher_labels = {lbl for lbl in label_set if lbl == CONFLICT_NORMAL_TEACHER_LABEL}

        if youshi_labels and public_normal_labels:
            keep_public_normal = (
                "公费师范" in text
                and KEEP_PUBLIC_NORMAL_WITH_YOUSHI_CONTEXT.search(text) is not None
            )
            drop_set = (youshi_labels | normal_teacher_labels) if keep_public_normal \
                else (public_normal_labels | normal_teacher_labels)
            pairs = _remove_labels(pairs, drop_set)
            label_set = {p[0] for p in pairs}
        elif public_normal_labels and normal_teacher_labels:
            pairs = _remove_labels(pairs, normal_teacher_labels)
            label_set = {p[0] for p in pairs}
        elif youshi_labels and normal_teacher_labels:
            pairs = _remove_labels(pairs, normal_teacher_labels)
            label_set = {p[0] for p in pairs}

        if (CONFLICT_ZHONGWAI_LABEL in label_set
                and (CONFLICT_GAOXIAO_SPECIAL_LABEL in label_set
                     or CONFLICT_GUOJIA_SPECIAL_LABEL in label_set
                     or CONFLICT_DIFANG_SPECIAL_LABEL in label_set)):
            pairs = [(lbl, hk) for lbl, hk in pairs if lbl != CONFLICT_ZHONGWAI_LABEL]

        return _pairs_to_lists(pairs)

    def _remove_zhongwai_by_school_json(self, school, text, labels, hits):
        negative_map = self.zhongwai_negative_map
        if not ENABLE_REMOVE_ZHONGWAI_BY_SCHOOL_JSON or not negative_map or not school:
            return labels, hits
        phrases = negative_map.get(self.school_norm(school))
        if not phrases:
            return labels, hits
        for _raw, phrase_key in phrases:
            if phrase_key and phrase_key in text:
                return _pairs_to_lists(
                    _remove_labels(list(zip(labels, hits)), {CONFLICT_ZHONGWAI_LABEL}))
        return labels, hits

    def _remove_zhongwai_by_school_tuition(self, school, tuition_value, labels, hits):
        limit_map = self.zhongwai_tuition_limit_map
        if not ENABLE_REMOVE_ZHONGWAI_BY_SCHOOL_TUITION_JSON or not limit_map or not school:
            return labels, hits
        limit_amount = limit_map.get(self.school_norm(school))
        if limit_amount is None:
            return labels, hits
        amount = parse_concrete_tuition_amount(tuition_value)
        if amount is None:
            return labels, hits
        if amount <= limit_amount:
            return _pairs_to_lists(
                _remove_labels(list(zip(labels, hits)), {CONFLICT_ZHONGWAI_LABEL}))
        return labels, hits

    def _match_zhongwai_school(self, school):
        if not ENABLE_ADD_ZHONGWAI_BY_SCHOOL_JSON or not school:
            return None
        if not (self.school_exact or self.school_contains):
            return None
        key = self.school_norm(school)
        if not key:
            return None
        if self.school_mode == "exact":
            return self.school_exact.get(key)
        for item_key, raw in self.school_contains:
            if key == item_key or key in item_key or item_key in key:
                return raw
        return None


# =========================================================================
# 六、学费 / JSON 加载
# =========================================================================

def parse_concrete_tuition_amount(value):
    """解析“学费”字段中的具体单一数值（元）；区间/待定/按学分等返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)

    s = norm_text_for_match(str(value))
    if not s:
        return None
    if any(tok in s for tok in ("待定", "详见", "按照", "按", "标准", "审核",
                                 "审批", "另计", "咨询", "免费", "免学费")):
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


def _json_path_ok(path: str, what: str) -> bool:
    path = get_str(path)
    if not path or not os.path.exists(path):
        print(f"[WARN] {what} JSON 不存在，已跳过：{path}")
        return False
    return True


def load_zhongwai_tuition_limit_json(json_path: str) -> dict:
    if not ENABLE_REMOVE_ZHONGWAI_BY_SCHOOL_TUITION_JSON:
        return {}
    if not _json_path_ok(json_path, "中外合作学费限制"):
        return {}
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    result: dict[str, float] = {}

    def add_item(school_name, limit_value):
        school_name = get_str(school_name)
        if not school_name:
            return
        school_key = norm_text_for_match(school_name)
        limit_amount = parse_concrete_tuition_amount(limit_value)
        if school_key and limit_amount is not None:
            result[school_key] = limit_amount

    if isinstance(data, dict):
        for school_name, limit_value in data.items():
            add_item(school_name, limit_value)
    elif isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            add_item(
                item.get("院校名称") or item.get("school") or item.get("school_name"),
                item.get("学费限制") or item.get("学费阈值") or item.get("limit")
                or item.get("tuition_limit"),
            )
    else:
        raise ValueError("中外合作学费限制 JSON 格式错误：只支持 dict 或 list[dict]")
    return result


def load_zhongwai_negative_json(json_path: str) -> dict:
    if not ENABLE_REMOVE_ZHONGWAI_BY_SCHOOL_JSON:
        return {}
    if not _json_path_ok(json_path, "中外合作否定清单"):
        return {}
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    result: dict[str, list[tuple[str, str]]] = {}

    def add_item(school_name, phrase):
        school_name = get_str(school_name)
        phrase = get_str(phrase)
        if not school_name or not phrase:
            return
        school_key = norm_text_for_match(school_name)
        phrase_key = norm_text_for_match(phrase)
        if not school_key or not phrase_key:
            return
        bucket = result.setdefault(school_key, [])
        if all(phrase_key != existing[1] for existing in bucket):
            bucket.append((phrase, phrase_key))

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
            add_item(
                item.get("院校名称") or item.get("school") or item.get("school_name"),
                item.get("源字段") or item.get("源字段片段") or item.get("value") or item.get("text"),
            )
    else:
        raise ValueError("中外合作否定清单 JSON 格式错误：只支持 dict 或 list[dict]")
    return result


def load_zhongwai_school_json(json_path: str) -> list[dict]:
    """读取“中外合作院校名单”JSON，返回 [{"raw": 原名, "norm": 归一化名}]。"""
    if not ENABLE_ADD_ZHONGWAI_BY_SCHOOL_JSON:
        return []
    if not _json_path_ok(json_path, "中外合作院校"):
        return []
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    result: list[dict] = []
    seen: set[str] = set()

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
            add_school(
                value.get("院校名称") or value.get("学校名称") or value.get("school")
                or value.get("school_name") or value.get("name")
            )

    if isinstance(data, list):
        add_from_value(data)
    elif isinstance(data, dict):
        used_wrapped = False
        for key in ("schools", "school_names", "院校名称", "学校名称",
                    "中外合作院校", "data", "list"):
            if key in data:
                add_from_value(data.get(key))
                used_wrapped = True
        if not used_wrapped:
            for school_name in data.keys():
                add_school(school_name)
    else:
        raise ValueError("中外合作院校 JSON 格式错误：只支持 list 或 dict")
    return result


def load_rule_rows(path: str) -> list[tuple]:
    """只读规则表前 3 列（约 500 行，用 openpyxl 只读模式足够快）。"""
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb.active
        rows = ws.iter_rows(values_only=True)
        header = next(rows)
        header_map = {}
        for idx, v in enumerate(header):
            if v is not None:
                header_map[str(v).strip()] = idx
        for need in (RULE_COL_PROVINCE, RULE_COL_LABEL, RULE_COL_KEYS):
            if need not in header_map:
                raise ValueError(f"规则表缺少列：{need}")
        i_p = header_map[RULE_COL_PROVINCE]
        i_l = header_map[RULE_COL_LABEL]
        i_k = header_map[RULE_COL_KEYS]
        out = []
        for row in rows:
            if row is None:
                continue
            out.append((
                row[i_p] if i_p < len(row) else None,
                row[i_l] if i_l < len(row) else None,
                row[i_k] if i_k < len(row) else None,
            ))
        return out
    finally:
        wb.close()


# =========================================================================
# 七、流式 XLSX 读写层
# =========================================================================

def col_letters(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n


def xml_escape(s: str) -> str:
    if "&" in s or "<" in s or ">" in s or '"' in s:
        s = (s.replace("&", "&amp;").replace("<", "&lt;")
              .replace(">", "&gt;").replace('"', "&quot;"))
    return s


def load_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    """解析 sharedStrings.xml，取值方式与 openpyxl 一致（忽略 rPh 注音）。"""
    try:
        raw = zf.read("xl/sharedStrings.xml")
    except KeyError:
        return []
    import xml.etree.ElementTree as ET

    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    root = ET.fromstring(raw)
    t_tag, r_tag = ns + "t", ns + "r"
    out: list[str] = []
    for si in root:
        if len(si) == 1 and si[0].tag == t_tag:
            out.append(si[0].text or "")
            continue
        parts = []
        for child in si:
            if child.tag == t_tag:
                parts.append(child.text or "")
            elif child.tag == r_tag:
                t = child.find(t_tag)
                if t is not None:
                    parts.append(t.text or "")
        out.append("".join(parts))
    return out


def workbook_sheet_members(zf: zipfile.ZipFile) -> list[str]:
    """按 workbook.xml 里的 sheet 顺序返回 worksheet 的 zip 成员名。"""
    names = zf.namelist()
    try:
        wb_xml = zf.read("xl/workbook.xml").decode("utf-8", "ignore")
        rels_xml = zf.read("xl/_rels/workbook.xml.rels").decode("utf-8", "ignore")
    except KeyError:
        return sorted(n for n in names if n.startswith("xl/worksheets/") and n.endswith(".xml"))

    rid_target: dict[str, str] = {}
    for m in re.finditer(r'<Relationship\b[^>]*?Id="([^"]+)"[^>]*?Target="([^"]+)"', rels_xml):
        rid_target[m.group(1)] = m.group(2)
    for m in re.finditer(r'<Relationship\b[^>]*?Target="([^"]+)"[^>]*?Id="([^"]+)"', rels_xml):
        rid_target.setdefault(m.group(2), m.group(1))

    members: list[str] = []
    for m in re.finditer(r"<sheet\b[^>]*?/>", wb_xml):
        rid = re.search(r'r:[iI]d="([^"]+)"', m.group(0))
        if not rid:
            continue
        target = rid_target.get(rid.group(1))
        if not target:
            continue
        target = target.lstrip("/")
        if not target.startswith("xl/"):
            target = "xl/" + target
        target = target.replace("/./", "/")
        if target in names:
            members.append(target)
    if members:
        return members
    return sorted(n for n in names if n.startswith("xl/worksheets/") and n.endswith(".xml"))


class SheetStreamError(RuntimeError):
    pass


def iter_sheet_parts(zf: zipfile.ZipFile, member: str, chunk_size: int = READ_CHUNK):
    """产出 ("head"|"row"|"tail", bytes)，全程常量内存。"""
    raw = zf.open(member)
    buf = b""
    empty = False
    while True:
        chunk = raw.read(chunk_size)
        if chunk:
            buf += chunk
        i = buf.find(b"<sheetData>")
        if i >= 0:
            yield "head", buf[:i + len(b"<sheetData>")]
            buf = buf[i + len(b"<sheetData>"):]
            break
        i = buf.find(b"<sheetData/>")
        if i >= 0:
            yield "head", buf[:i + len(b"<sheetData/>")]
            buf = buf[i + len(b"<sheetData/>"):]
            empty = True
            break
        if not chunk:
            raise SheetStreamError(f"{member} 中未找到 <sheetData>")

    if not empty:
        while True:
            chunk = raw.read(chunk_size)
            if chunk:
                buf += chunk
            pos = 0
            while True:
                j = buf.find(b"</row>", pos)
                if j < 0:
                    break
                piece = buf[pos:j + 6]
                start = 0
                while True:
                    k = piece.find(b"<row ", start)
                    if k < 0:
                        break
                    nxt = piece.find(b"<row ", k + 5)
                    if nxt < 0:
                        yield "row", piece[k:]
                        break
                    yield "row", piece[k:nxt]
                    start = nxt
                pos = j + 6
            if not chunk:
                break
            buf = buf[pos:]

    if buf:
        yield "tail", buf
    while True:
        chunk = raw.read(chunk_size)
        if not chunk:
            break
        yield "tail", chunk


def row_number(unit: bytes):
    i = unit.find(b'r="')
    if i < 0:
        return None
    j = unit.find(b'"', i + 3)
    if j < 0:
        return None
    return unit[i + 3:j]


def _decode_cell(tag: bytes, body: bytes, strings: list[str]):
    """单元格 → str（字符串）或 bytes（数字原文），与 openpyxl 取值一致。"""
    if b't="s"' in tag:
        v = body.find(b"<v>")
        if v < 0:
            return b""
        e = body.find(b"</v>", v)
        try:
            return strings[int(body[v + 3:e])]
        except (ValueError, IndexError):
            return b""
    if b"inlineStr" in tag:
        ts = re.findall(rb"<t[^>]*>(.*?)</t>", body, re.S)
        if not ts:
            return b""
        return b"".join(ts).decode("utf-8", "replace")
    if b"<f" in body:
        fs = body.find(b"<f")
        gt = body.find(b">", fs)
        if gt >= 0 and body[gt - 1:gt] != b"/":
            fe = body.find(b"</f>", gt)
            if fe >= 0:
                return "=" + body[gt + 1:fe].decode("utf-8", "replace")
    v = body.find(b"<v>")
    if v < 0:
        return b""
    e = body.find(b"</v>", v)
    return body[v + 3:e] if e >= 0 else b""


def cell_value_bytes(unit: bytes, ref: bytes, strings: list[str]):
    pos = unit.find(b'<c r="' + ref + b'"')
    if pos < 0:
        return None
    gt = unit.find(b">", pos)
    if gt < 0:
        return None
    if unit[gt - 1:gt] == b"/":
        return b""
    end = unit.find(b"</c>", gt)
    if end < 0:
        return b""
    return _decode_cell(unit[pos:gt], unit[gt + 1:end], strings)


def iter_cells(unit: bytes):
    """遍历一行里的 (列字母 bytes, tag, body)。"""
    pos = 0
    n = len(unit)
    while pos < n:
        i = unit.find(b"<c ", pos)
        if i < 0:
            return
        gt = unit.find(b">", i)
        if gt < 0:
            return
        tag = unit[i:gt]
        m = re.match(rb'<c r="([A-Z]+)(\d+)"', tag)
        if not m:
            pos = gt + 1
            continue
        if tag.endswith(b"/"):
            yield m.group(1), tag, b""
            pos = gt + 1
            continue
        end = unit.find(b"</c>", gt)
        if end < 0:
            return
        yield m.group(1), tag, unit[gt + 1:end]
        pos = end + 4


_DIM_RANGE_RE = re.compile(rb'<dimension ref="([A-Z]+)(\d+):([A-Z]+)(\d+)"')
_DIM_SINGLE_RE = re.compile(rb'<dimension ref="[A-Z]+\d+"\s*(?:/>|>\s*</dimension>)')


def scan_last_row(zf: zipfile.ZipFile, member: str, chunk_size: int = READ_CHUNK) -> int:
    """快速扫一遍 sheet，返回最后一个 <row r="N"> 的行号。

    官网导出的文件里 <dimension ref="A1"> 是常事（没有范围），openpyxl/pandas 会以为
    整张表只有 1 行 1 列。所以在写输出前先扫一遍，把真实的末行号补进 dimension。
    """
    raw = zf.open(member)
    last = 0
    tail = b""
    while True:
        chunk = raw.read(chunk_size)
        if not chunk:
            break
        data = tail + chunk
        found = re.findall(rb'<row r="(\d+)"', data)
        if found:
            last = int(found[-1])
        tail = data[-64:]
    return last


def patch_dimension(head: bytes, new_col: str, last_row: int = 0) -> bytes:
    """把 <dimension> 的右边界改成新列；原来没有范围（如 ref="A1"）就补成 A1:新列+末行。"""
    size = str(last_row or 1).encode()
    m = _DIM_RANGE_RE.search(head)
    if m:
        if col_index(new_col) <= col_index(m.group(3).decode()):
            return head
        new_ref = (b'<dimension ref="' + m.group(1) + m.group(2) + b":"
                   + new_col.encode() + m.group(4) + b'"')
        return head[:m.start()] + new_ref + head[m.end():]

    new_tag = b'<dimension ref="A1:' + new_col.encode() + size + b'"/>'
    m = _DIM_SINGLE_RE.search(head)
    if m:
        return head[:m.start()] + new_tag + head[m.end():]

    i = head.find(b"<sheetData")
    if i < 0:
        return head
    return head[:i] + new_tag + head[i:]


def build_cell(ref: bytes, text: str) -> bytes:
    return (b'<c r="' + ref + b'" t="inlineStr"><is><t>'
            + xml_escape(text).encode("utf-8") + b"</t></is></c>")


def decode_value(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bytes):
        return v.decode("utf-8", "replace").strip()
    return str(v).strip()


# =========================================================================
# 八、单表处理
# =========================================================================

REQUIRED_COLS = (DB_COL_PROVINCE, *DB_COLS_TEXT)


class ExtraCol:
    """要追加到输出表末尾的列。kind: label / match_text"""

    __slots__ = ("kind", "name", "index", "ref_prefix")

    def __init__(self, kind: str, name: str, index: int):
        self.kind = kind
        self.name = name
        self.index = index
        self.ref_prefix = col_letters(index).encode()


class SheetPlan:
    __slots__ = ("col_of", "extras", "max_col")

    def __init__(self, col_of, extras, max_col):
        self.col_of = col_of
        self.extras = extras
        self.max_col = max_col


def parse_header(header_unit: bytes, strings: list[str]):
    """返回 (列名→列号（1 基，重名取最后一个）, 最大列号)。"""
    col_of: dict[str, int] = {}
    max_col = 0
    for letters, tag, body in iter_cells(header_unit):
        idx = col_index(letters.decode())
        max_col = max(max_col, idx)
        name = decode_value(_decode_cell(tag, body, strings))
        if name:
            col_of[name] = idx
    return col_of, max_col


def make_plan(header_unit: bytes, strings: list[str], head: bytes = b""):
    col_of, max_col = parse_header(header_unit, strings)
    if any(c not in col_of for c in REQUIRED_COLS):
        return None
    m = re.search(rb'<dimension ref="[A-Z]+\d+:([A-Z]+)\d+"', head) if head else None
    if m:
        max_col = max(max_col, col_index(m.group(1).decode()))

    extras: list[ExtraCol] = []
    idx = max_col + 1
    if SW_SHOW_MATCH_TEXT:
        extras.append(ExtraCol("match_text", OUT_COL_MATCH_TEXT, idx))
        idx += 1
    extras.append(ExtraCol("label", OUT_COL_AGG_LABELS, idx))
    return SheetPlan(col_of, extras, max_col)


class RowReader:
    """按需解析一行里需要的那几列。"""

    __slots__ = ("prov", "text_prefixes", "school", "tuition", "strings")

    def __init__(self, plan: SheetPlan, strings: list[str]):
        col_of = plan.col_of
        self.strings = strings
        self.prov = col_letters(col_of[DB_COL_PROVINCE]).encode()
        self.text_prefixes = [col_letters(col_of[c]).encode() for c in DB_COLS_TEXT]
        school_idx = col_of.get(DB_COL_SCHOOL) if DB_COL_SCHOOL else None
        self.school = col_letters(school_idx).encode() if school_idx else None
        tuition_idx = col_of.get(DB_COL_TUITION) if DB_COL_TUITION else None
        self.tuition = col_letters(tuition_idx).encode() if tuition_idx else None

    def read(self, unit: bytes, rn: bytes):
        strings = self.strings
        prov = decode_value(cell_value_bytes(unit, self.prov + rn, strings))
        values = [decode_value(cell_value_bytes(unit, p + rn, strings))
                  for p in self.text_prefixes]
        school = (decode_value(cell_value_bytes(unit, self.school + rn, strings))
                  if self.school else "")
        tuition = (decode_value(cell_value_bytes(unit, self.tuition + rn, strings))
                   if self.tuition else None)
        return prov, values, school, tuition


def evaluate_row(engine: LabelEngine, reader: RowReader, unit: bytes, rn: bytes):
    """计算一行的标签，返回 (labels, hits, 匹配文本)。"""
    prov, values, school, tuition = reader.read(unit, rn)
    full, text = build_match_text(values)
    if text:
        text = clean_garbage_from_text(text)
    labels, hits = engine.compute(prov, text, school, tuition)
    return labels, hits, full


def build_extra_cells(extras: list[ExtraCol], rn: bytes, labels, full) -> bytes:
    if not extras:
        return b""
    chunks = []
    for ex in extras:
        if ex.kind == "label":
            if labels:
                chunks.append(build_cell(ex.ref_prefix + rn, ";".join(labels)))
        elif full:
            chunks.append(build_cell(ex.ref_prefix + rn, full))
    return b"".join(chunks)


class Progress:
    __slots__ = ("rows", "labeled", "t0", "last")

    def __init__(self):
        self.rows = 0
        self.labeled = 0
        self.t0 = time.time()
        self.last = 0

    def tick(self, labeled: bool):
        self.rows += 1
        if labeled:
            self.labeled += 1
        if PROGRESS_EVERY_ROWS and self.rows - self.last >= PROGRESS_EVERY_ROWS:
            self.last = self.rows
            dt = time.time() - self.t0
            print(f"    ... 已处理 {self.rows:,} 行，命中 {self.labeled:,} 行，"
                  f"{self.rows / dt:,.0f} 行/秒", flush=True)


def _open_first_row(parts):
    """取出 (head, 第一行或 None, 若没有数据行则返回其后的内容)。"""
    head = None
    for kind, payload in parts:
        if kind == "head":
            head = payload
        elif kind == "row":
            return head, payload, b""
        else:
            return head, None, payload
    return head, None, b""


def process_sheet(zf_in: zipfile.ZipFile, zout: zipfile.ZipFile, member: str,
                  strings: list[str], engine: LabelEngine, progress: Progress) -> int:
    """流式改写一张工作表，返回处理的数据行数。"""
    parts = iter_sheet_parts(zf_in, member)
    head, first_row, rest = _open_first_row(parts)

    if first_row is None:
        with zout.open(member, "w") as out:
            if head:
                out.write(head)
            if rest:
                out.write(rest)
            for _kind, payload in parts:
                out.write(payload)
        return 0

    plan = make_plan(first_row, strings, head)
    if plan is None:
        col_of, _ = parse_header(first_row, strings)
        missing = [c for c in REQUIRED_COLS if c not in col_of]
        print(f"[WARN] {member} 缺少必要列 {missing}，该表原样复制。")
        with zout.open(member, "w") as out:
            out.write(head)
            out.write(first_row)
            for _kind, payload in parts:
                out.write(payload)
        return 0

    reader = RowReader(plan, strings)
    extras = plan.extras
    header_cells = b"".join(build_cell(ex.ref_prefix + b"1", ex.name) for ex in extras)
    if first_row.endswith(b"</row>"):
        header_row = first_row[:-6] + header_cells + b"</row>"
    else:
        header_row = first_row + header_cells
    if extras:
        # 原表 <dimension> 若不是 A1:XX 这种范围（官网导出常见只有 ref="A1"），
        # 先扫一遍拿到真实末行号，否则 openpyxl/pandas 只认 1 行。
        last_row = 0 if _DIM_RANGE_RE.search(head or b"") else scan_last_row(zf_in, member)
        head = patch_dimension(head, col_letters(extras[-1].index), last_row)

    rows = 0
    limited = False
    with zout.open(member, "w") as out:
        out.write(head)
        out.write(header_row)
        buf = bytearray()
        for kind, unit in parts:
            if kind != "row":
                buf += unit
                continue
            if not unit.endswith(b"</row>"):
                buf += unit           # 自闭合空行：无数据，原样保留
                continue
            rn = row_number(unit)
            if rn is None:
                buf += unit
                continue
            labels, _hits, full = evaluate_row(engine, reader, unit, rn)
            rows += 1
            progress.tick(bool(labels))
            extra = build_extra_cells(extras, rn, labels, full)
            if extra:
                buf += unit[:-6] + extra + b"</row>"
            else:
                buf += unit
            if LIMIT_ROWS and rows >= LIMIT_ROWS:
                limited = True
                break
            if len(buf) >= READ_CHUNK:
                out.write(buf)
                buf.clear()
        out.write(buf)
        if limited:
            out.write(b"</sheetData></worksheet>")
    return rows


# =========================================================================
# 九、文件级处理 / 主入口
# =========================================================================

def process_workbook(src: str, dst: str, engine: LabelEngine) -> Progress:
    zf_in = zipfile.ZipFile(src)
    try:
        strings = load_shared_strings(zf_in)
        sheets = set(workbook_sheet_members(zf_in))
        print(f"[INFO] {os.path.basename(src)}：共享字符串 {len(strings):,} 条，"
              f"工作表 {len(sheets)} 个", flush=True)
        progress = Progress()
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED,
                             compresslevel=OUTPUT_COMPRESS_LEVEL) as zout:
            for item in zf_in.infolist():
                if item.filename in sheets and item.filename.endswith(".xml"):
                    process_sheet(zf_in, zout, item.filename, strings, engine, progress)
                else:
                    with zout.open(item.filename, "w") as out:
                        with zf_in.open(item.filename) as srcf:
                            for chunk in iter(lambda: srcf.read(1 << 20), b""):
                                out.write(chunk)
        return progress
    finally:
        zf_in.close()


def iter_input_files(input_path: str) -> list[str]:
    if os.path.isfile(input_path):
        return [input_path]
    if os.path.isdir(input_path):
        out = []
        for fn in sorted(os.listdir(input_path)):
            if fn.startswith("~$"):
                continue
            if not (fn.lower().endswith(".xlsx") or fn.lower().endswith(".xlsm")):
                continue
            out.append(os.path.join(input_path, fn))
        return out
    raise ValueError(f"INPUT_PATH 不存在：{input_path}")


def build_engine() -> LabelEngine:
    rule_rows = load_rule_rows(RULE_PATH)
    prov_rules, all_labels, label_keycount, label_index = build_rules(rule_rows)
    print(f"[INFO] 规则：{len(prov_rules)} 个省份，{len(all_labels)} 个细分标签")

    zhongwai_negative_map = load_zhongwai_negative_json(ZHONGWAI_NEGATIVE_JSON_PATH)
    if ENABLE_REMOVE_ZHONGWAI_BY_SCHOOL_JSON:
        total_phrases = sum(len(v) for v in zhongwai_negative_map.values())
        print(f"[INFO] 已加载中外合作否定清单：{len(zhongwai_negative_map)} 所院校，"
              f"{total_phrases} 条片段")

    zhongwai_tuition_limit_map = load_zhongwai_tuition_limit_json(ZHONGWAI_TUITION_LIMIT_JSON_PATH)
    if ENABLE_REMOVE_ZHONGWAI_BY_SCHOOL_TUITION_JSON:
        print(f"[INFO] 已加载中外合作学费限制：{len(zhongwai_tuition_limit_map)} 所院校")

    zhongwai_school_items = load_zhongwai_school_json(ZHONGWAI_SCHOOL_JSON_PATH)
    if ENABLE_ADD_ZHONGWAI_BY_SCHOOL_JSON:
        print(f"[INFO] 已加载中外合作院校补标名单：{len(zhongwai_school_items)} 所院校，"
              f"匹配模式：{ZHONGWAI_SCHOOL_JSON_MATCH_MODE}")

    return LabelEngine(
        prov_rules, all_labels, label_keycount, label_index,
        zhongwai_negative_map, zhongwai_tuition_limit_map, zhongwai_school_items,
    )


def _tune_stdio() -> None:
    """个别生僻字在 GBK 控制台可能打印失败；改成替换字符，别让打印拖垮整批任务。"""
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    _tune_stdio()
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    t_start = time.time()

    print(f"[INFO] 取字段：省份={DB_COL_PROVINCE}；匹配文本={'+'.join(DB_COLS_TEXT)}")
    engine = build_engine()
    files = iter_input_files(INPUT_PATH)
    if not files:
        raise ValueError("未找到可处理的输入文件")

    failed = 0
    for src in files:
        fn = os.path.basename(src)
        base, _ = os.path.splitext(fn)
        dst = os.path.join(OUTPUT_DIR, f"{base}{OUTPUT_SUFFIX}.xlsx")
        t0 = time.time()
        try:
            progress = process_workbook(src, dst, engine)
            size_mb = os.path.getsize(dst) / 1048576
            print(f"[OK] {fn} -> {os.path.basename(dst)}  "
                  f"共 {progress.rows:,} 行，命中标签 {progress.labeled:,} 行，"
                  f"{size_mb:.1f}MB，耗时 {time.time() - t0:.1f}s", flush=True)
        except Exception as e:  # noqa: BLE001
            failed += 1
            import traceback
            print(f"[FAIL] {fn}: {e}")
            traceback.print_exc()

    print(f"[DONE] 全部完成，总耗时 {time.time() - t_start:.1f}s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
