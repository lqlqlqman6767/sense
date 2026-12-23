# -*- coding: utf-8 -*-
"""硬规则：专业标签集合与批次性质（本规格 Requirement 1–4 的纯函数实现）。

不读写文件、不做匹配判断以外的逻辑；供 Normalizer、Hard_Rule_Filter、
Shared_Conflict_Check 复用。所有比较只做字面相等（经 norm_text 后）。
"""
import config
from normalizer import norm_text

# ---------- 专业标签集合 ----------

def prof_values(raw):
    """原文 -> 规范化后的非空值列表（按分隔符拆分、逐段 norm_text、去重保序）。"""
    s = norm_text(raw)
    if s is None:
        return []
    sep = config.PROF_SEPARATOR
    out = []
    for part in s.split(sep):
        v = norm_text(part)
        if v is not None and v not in out:
            out.append(v)
    return out


def prof_set(raw):
    """原文 -> frozenset（空集合表示空 A / 空 B）。"""
    return frozenset(prof_values(raw))


def prof_category(sa, sb):
    """返回 'both_empty' | 'one_empty' | 'consistent' | 'eliminate'（v3 规则 + 2026-12-09 补充）。

    2026-12-09：**B 有专业标签、A 没有 → eliminate**（不允许无标签的 A 去配带标签的 B）；
    A 有标签、B 无标签仍为 'one_empty'（允许匹配，结果记 R705）。
    """
    if not sa and not sb:
        return "both_empty"
    if not sa:
        return "eliminate"   # A 空、B 有标签：不配
    if not sb:
        return "one_empty"   # A 有标签、B 空：允许
    small, big = (sa, sb) if len(sa) <= len(sb) else (sb, sa)
    return "consistent" if small <= big else "eliminate"


def prof_pref(sa, sb):
    """排序用：3=双方非空且完全相同，2=一方为另一方真子集，1=双方都空，0=仅一方为空。"""
    cat = prof_category(sa, sb)
    if cat == "consistent":
        return 3 if sa == sb else 2
    if cat == "both_empty":
        return 1
    return 0


def map_major_base_by_prof(major_base, prof_set_val, rules=None):
    """按专业标签与名称必含子串归并内部匹配键 major_base；不满足条件时原样返回。"""
    if major_base is None or not isinstance(major_base, str) or not prof_set_val:
        return major_base
    if rules is None:
        rules = getattr(config, "PROF_TAG_MAJOR_BASE_MAP", ())
    for req_tag, name_substr, target_base in rules:
        if req_tag in prof_set_val and name_substr in major_base:
            return target_base
    return major_base


# ---------- 批次性质 ----------

def batch_nature(raw, legal=None, mapping=None):
    """原文 -> 合法取值（映射后）或 None（未知）。"""
    s = norm_text(raw)
    if s is None:
        return None
    legal = config.A_BATCH_LEGAL if legal is None else legal
    mapping = config.A_BATCH_MAP if mapping is None else mapping
    if s not in legal:
        return None
    return mapping.get(s, s)


def batch_nature_a(raw):
    return batch_nature(raw, config.A_BATCH_LEGAL, config.A_BATCH_MAP)


def batch_nature_b(raw):
    return batch_nature(raw, config.B_BATCH_LEGAL, config.B_BATCH_MAP)


def _missing(value):
    """None / NaN / pd.NA 统一视为缺失（不引入 pandas 依赖）。"""
    if value is None:
        return True
    try:
        return value != value  # NaN
    except Exception:  # noqa: BLE001 - pd.NA 等比较会抛错
        return True


def batch_conflict(a_nature, b_nature):
    """True=两侧合法且不同（淘汰）；未知/缺失不判冲突。"""
    if _missing(a_nature) or _missing(b_nature):
        return False
    return a_nature != b_nature


def pair_verdict(sa, sb, a_nature, b_nature):
    """返回 (是否淘汰, 冲突字段名列表)。淘汰条件见 Requirement 2 第 6 条、Requirement 4 第 1 条。"""
    fields = []
    cat = prof_category(sa, sb)
    if cat == "eliminate":
        fields.append("专业标签")
    if batch_conflict(a_nature, b_nature):
        fields.append("批次性质")
    return bool(fields), fields
