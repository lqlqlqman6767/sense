# -*- coding: utf-8 -*-
"""Global_Checker：一条 B 最多对应一条 A 的全局唯一检查（Req 9、13.6、13.7、14.1、14.3）。

执行“A 提议、B 择优、并列持有（H20）”的延迟接受分配：

* 只有首选结果为 MATCH 的 A 参与；其余结果原样保留（含 bi 为空的 REVIEW / UNMATCH）。
* 按 (院校ID, 省份, 专业名称) 用并查集分组（优先列表跨多个专业名称的 A 把这些组合并），
  各组独立运行；组内只用 dict / set 查找。
* B 只依据排序键 ``rank_code``（key_code + 备注关键词次级分）择优；不使用 A 行号、
  B_ID 大小、输入顺序或随机数做选择。行号 / B_ID 的排序只出现在生成说明文字时，与选择无关。
* 被更高相似度 A 挤出的 A 会继续使用自己剩余候选（回退），因此一条 A 最终最多持有
  一条 B；标为 MATCH 的结果中 B_ID 必须唯一，函数末尾有断言兜底。
"""

from collections import deque
from dataclasses import dataclass
from typing import Optional

import config
import rule_engine

# ============================================================
# 数据结构
# ============================================================


@dataclass(frozen=True)
class FinalResult:
    """Global_Checker 输出的最终结果（与输入 ResolveResult 一一对应、顺序一致）。"""

    a_pos: int
    a_row: int
    status: str
    bi: Optional[str]
    rule: Optional[str]
    level: Optional[str]
    evidence: Optional[dict]
    field_states: Optional[dict]
    risk: tuple
    reason: Optional[str]
    reason_detail: str = ""
    assignable: bool = False     # status == MATCH 且 level 在允许赋分等级内（Req 14.1）
    fallback: bool = False       # 是否使用次优候选


@dataclass(frozen=True)
class AllocationStats:
    participants: int = 0        # 参与分配的 A 数
    first_match: int = 0         # 获得首选 B 的 MATCH 数
    fallback_match: int = 0      # 经回退获得次优候选的 MATCH 数
    tie_u03: int = 0             # 因并列竞争输出 U03 的 A 数
    exhausted_u03: int = 0       # 因列表耗尽输出 U03 的 A 数
    tie_group_u02: int = 0       # 回退中遇到并列组输出 U02 的 A 数
    unassigned_b: int = 0        # 因并列竞争未分配的 B 数


# ============================================================
# 说明文字
# ============================================================


def _rows_text(rows):
    return ",".join(str(r) for r in sorted(rows))


def weak_text(weak):
    """把 Diagnostics.weak / CandidateEntry.weak 转成“弱冲突：…”说明。"""
    if not weak:
        return ""
    parts = []
    for item in weak:
        if isinstance(item, (tuple, list)):
            parts.append(":".join(str(x) for x in item if x not in (None, "")))
        else:
            parts.append(str(item))
    return "弱冲突：" + "、".join(p for p in parts if p)


def detail_text(result):
    """非参与结果（REVIEW/U02、UNMATCH/U04、U05 …）的明细文本，供原样保留的结果使用。"""
    d = result.diagnostics
    if result.reason == "U02" and d.tied:
        base = "TIED=" + ",".join(d.tied)
    elif result.reason == "U04" and d.conflicts:
        base = "CONFLICTS=" + "|".join(
            f"{b}:{','.join(config.FIELD_LABELS.get(f, f) for f in fields)}"
            for b, fields in d.conflicts
        )
    elif result.reason == "U05" and d.missing:
        base = "MISSING=" + ",".join(config.FIELD_LABELS.get(f, f) for f in d.missing)
    elif d.u03_detail:
        base = d.u03_detail
    else:
        base = ""
    wt = weak_text(d.weak)
    if wt:
        return (base + "；" + wt) if base else wt
    return base


def _risk_with_tags(risk, *extra):
    tags = set(risk) | set(extra)
    return tuple(t for t in config.RISK_TAGS if t in tags)


def _risk_with_fallback(risk):
    return _risk_with_tags(risk, config.RISK_FALLBACK)


# ============================================================
# 分组（并查集）
# ============================================================


class _UnionFind:
    def __init__(self):
        self._parent = {}

    def find(self, x):
        parent = self._parent
        parent.setdefault(x, x)
        root = x
        while parent[root] != root:
            root = parent[root]
        while parent[x] != root:       # 路径压缩
            parent[x], x = root, parent[x]
        return root

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self._parent[rb] = ra


def _key_lookup(edge_keys):
    """edge_keys -> 函数 b_id -> 分组键。

    支持：dict / Series（b_id -> 分组键）、含 b_id、school_id、province、major_base 列的
    DataFrame、None（此时每条 B 自成一个键；仍保证正确，因为争抢同一 B 的 A 必然同组）。
    """
    if edge_keys is None:
        return lambda b: ("B", b)
    if hasattr(edge_keys, "columns"):   # DataFrame
        cols = ("school_id", "province", "major_base")
        mapping = dict(zip(
            edge_keys["b_id"].tolist(),
            zip(*(edge_keys[c].tolist() for c in cols)),
        ))
    else:
        mapping = dict(edge_keys)
    return lambda b: mapping.get(b, ("B", b))


# ============================================================
# 组内延迟接受
# ============================================================


def _expand_slot(a, ridx, g, sim_fn, tie_fn=None):
    """按需展开单层候选组 g，返回槽位 (entries_tuple, orig_rank_idx, sim_val, broken_by_sim) 或 None。

    - 无 sim_fn 时保持原样；
    - 单候选若双方都有文本但相似度 <= 0，返回 None（调用方记入 rejected 并推进到下一层）；
    - 并列组（len >= 2）若有相似度 > 0 的候选：
      * 先经 tie_fn 检出 1 对多 / 同局部泛词伪破平（若命中则保持并列 TIE）；
      * 否则仅提取最高相似度梯队（唯一最高则以 broken_by_sim=True 提议，同最高分仍触发 TIE）；
    - 并列组无任何相似度 > 0 的候选时保留原组 -> 触发 TIE（U02）。
    """
    if sim_fn is None:
        return (g, ridx, None, False)
    if len(g) == 1:
        e = g[0]
        s = sim_fn(a, e.bi)
        if s is not None and s <= 0:
            return None
        return ((e,), ridx, (float(s) if s is not None else None), False)
    scored = [(sim_fn(a, e.bi), e) for e in g]
    pos = [(float(s), e) for s, e in scored if s is not None and s > 0]
    if pos:
        if tie_fn is not None and len(pos) >= 2 and tie_fn(a, [e.bi for _s, e in pos]):
            return (tuple(e for _s, e in pos), ridx, None, False)
        top_s = max(s for s, _e in pos)
        top = tuple(e for s, e in pos if s == top_s)
        return (top, ridx, top_s, True)
    return (g, ridx, None, False)


def _run_group(members, priorities, sim_fn=None, tie_fn=None):
    """members: 参与 A 的下标列表；priorities[i]: 该 A 的优先列表（并列组序列）。

    sim_fn(a_idx, b_id) -> 相似度或 None：
    - None 表示“双方没有可比文本”，不参与判断；
    - 数值 <= 0 表示双方都有文本但毫无共同点，该候选不可配；
    - 并列组仅提取最高相似度梯队提议，同分或 1 对多/泛词伪破平仍保持 TIE；
    - 按层惰性展开：仅在提议推进到对应优先层时才调用 sim_fn / tie_fn，
      避免对从未触及的次优层做无效相似度计算；
    - B 择优键：结构化唯一候选 (1, rank_code, 0.0) 严优先于并列组相似度
      破平候选 (0, sim_key, rank_code)；同为结构化且 rank_code 相等时保持并列 U03，
      同为相似度破平时按相似度优先、rank_code 次之。

    返回 (ptr, state, holders, best, rejected, chosen)：
    state[a] ∈ {"HOLD", "EXHAUSTED", ("TIE", group)}；
    chosen[a] = (CandidateEntry, orig_rank_idx, sim_val, broken_by_sim)。
    """
    ptr = {a: 0 for a in members}
    rejected = {a: [] for a in members}
    state = {}
    holders = {}
    best = {}
    chosen = {}
    free = deque(members)

    while free:
        a = free.popleft()
        groups = priorities[a]
        slot = None
        while ptr[a] < len(groups):
            ridx = ptr[a]
            g = groups[ridx]
            slot = _expand_slot(a, ridx, g, sim_fn, tie_fn=tie_fn)
            if slot is None:
                rejected[a].append(g[0].bi)
                ptr[a] += 1
                continue
            break
        if slot is None:
            state[a] = "EXHAUSTED"
            continue
        sub, orig_ridx, sim_val, broken_by_sim = slot
        if len(sub) >= 2:
            state[a] = ("TIE", sub)
            continue
        sel = sub[0]
        b = sel.bi
        sim_key = sim_val if (sim_val is not None and sim_val > 0) else 0.0
        k = (0, sim_key, sel.rank_code) if broken_by_sim else (1, sel.rank_code, 0.0)
        chosen[a] = (sel, orig_ridx, sim_val, broken_by_sim)
        if b not in best or k > best[b]:
            # 严格更优：原并列持有者全部被拒并回退
            for x in holders.get(b, ()):
                rejected[x].append(b)
                ptr[x] += 1
                free.append(x)
            holders[b] = {a}
            best[b] = k
            state[a] = "HOLD"
        elif k == best[b]:
            holders[b].add(a)
            state[a] = "HOLD"
        else:
            rejected[a].append(b)
            ptr[a] += 1
            free.append(a)
    return ptr, state, holders, best, rejected, chosen


# ============================================================
# 入口
# ============================================================


def _keep(r):
    """原样保留的非参与结果。"""
    return FinalResult(
        a_pos=r.a_pos, a_row=r.a_row, status=r.status, bi=r.bi, rule=r.rule,
        level=r.level, evidence=r.evidence, field_states=r.field_states,
        risk=tuple(r.risk), reason=r.reason, reason_detail=detail_text(r),
        assignable=_assignable(r.status, r.level), fallback=False,
    )


def _assignable(status, level):
    return status == "MATCH" and level in config.ALLOW_ASSIGN_LEVELS


def _unmatched(r, reason, detail):
    return FinalResult(
        a_pos=r.a_pos, a_row=r.a_row, status="REVIEW", bi=None, rule=None,
        level=None, evidence=None, field_states=None, risk=(), reason=reason,
        reason_detail=detail, assignable=False, fallback=False,
    )


def allocate(results, edge_keys=None, sim_fn=None, tie_fn=None):
    """延迟接受分配。返回 (list[FinalResult], AllocationStats)，条数与顺序同输入。

    sim_fn(a_pos, b_id) 见 _run_group：用于并列组消歧与“双方都有文本但相似度 0”的拒绝。
    tie_fn(a_pos, b_ids) 可选：检测并列组内的 1 对多/同局部泛词伪破平，命中时保留 U02。
    注意：_run_group 内部用的是 results 的下标，这里统一换算成 A 的 a_pos 再回调。
    """
    results = list(results)
    key_of = _key_lookup(edge_keys)

    if sim_fn is not None:
        _sim = sim_fn
        _results = results

        def sim_by_index(i, b_id):
            return _sim(int(_results[i].a_pos), b_id)
    else:
        sim_by_index = None

    if tie_fn is not None:
        _tie = tie_fn
        _results_t = results

        def tie_by_index(i, b_ids):
            return _tie(int(_results_t[i].a_pos), b_ids)
    else:
        tie_by_index = None

    participants = [
        i for i, r in enumerate(results)
        if r.priority and (
            r.status == "MATCH"
            or (sim_by_index is not None and r.status == "REVIEW" and r.reason == "U02")
        )
    ]
    priorities = {i: results[i].priority for i in participants}

    # 并查集：同一 A 优先列表里所有 B 的分组键合并
    uf = _UnionFind()
    root_of_member = {}
    for i in participants:
        first_key = None
        for grp in priorities[i]:
            for e in grp:
                k = key_of(e.bi)
                if first_key is None:
                    first_key = k
                    uf.find(k)
                else:
                    uf.union(first_key, k)
        root_of_member[i] = first_key
    buckets = {}
    for i in participants:
        buckets.setdefault(uf.find(root_of_member[i]), []).append(i)

    out = [None] * len(results)
    first_match = fallback_match = tie_u03 = exhausted_u03 = tie_group_u02 = 0
    unassigned_b = 0

    for members in buckets.values():
        ptr, state, holders, _best, rejected, chosen = _run_group(
            members, priorities, sim_fn=sim_by_index, tie_fn=tie_by_index)
        # B 最终持有者行号（只在生成说明文字时使用）
        holder_rows = {
            b: [results[a].a_row for a in hs] for b, hs in holders.items()
        }
        for b, hs in holders.items():
            if len(hs) >= 2:
                unassigned_b += 1
                detail = f"{config.U03_MARK};B_ID={b};A_ROWS={_rows_text(holder_rows[b])}"
                for a in hs:
                    out[a] = _unmatched(results[a], "U03", detail)
                    tie_u03 += 1
            else:
                (a,) = tuple(hs)
                r = results[a]
                picked = chosen.get(a)
                if picked is not None:
                    e, orig_ridx, sim_val, broken_by_sim = picked
                else:
                    e, orig_ridx, sim_val, broken_by_sim = None, 0, None, False
                if e is not None and e.weak:
                    out[a] = _unmatched(results[a], "U02", weak_text(e.weak))
                    tie_group_u02 += 1
                    continue
                is_fallback = orig_ridx > 0
                if broken_by_sim:
                    rule = config.RULE_SIMILARITY
                    level = rule_engine.level_of(rule)
                    extra = (config.RISK_WEAK, config.RISK_FALLBACK) if is_fallback else (config.RISK_WEAK,)
                    risk = _risk_with_tags(e.risk, *extra)
                    detail = f"并列组相似度{sim_val:.6f}"
                else:
                    rule = e.rule if e is not None else r.rule
                    level = e.level if e is not None else r.level
                    base_risk = tuple(e.risk) if e is not None else tuple(r.risk)
                    risk = _risk_with_fallback(base_risk) if is_fallback else base_risk
                    detail = ""
                out[a] = FinalResult(
                    a_pos=r.a_pos, a_row=r.a_row, status="MATCH",
                    bi=(e.bi if e is not None else r.bi),
                    rule=rule, level=level,
                    evidence=(dict(e.evidence) if e is not None else r.evidence),
                    field_states=(dict(e.field_states) if e is not None else r.field_states),
                    risk=risk, reason=None, reason_detail=detail,
                    assignable=_assignable("MATCH", level),
                    fallback=is_fallback,
                )
                if is_fallback:
                    fallback_match += 1
                else:
                    first_match += 1
        for a in members:
            st = state[a]
            if st == "EXHAUSTED":
                parts = [
                    f"{b}[A_ROWS={_rows_text(holder_rows.get(b, ()))}]"
                    for b in rejected[a]
                ]
                detail = f"{config.U03_MARK};REJECTED=" + ",".join(parts)
                out[a] = _unmatched(results[a], "U03", detail)
                exhausted_u03 += 1
            elif st != "HOLD":
                tied = sorted(e.bi for e in st[1])
                out[a] = FinalResult(
                    a_pos=results[a].a_pos, a_row=results[a].a_row, status="REVIEW",
                    bi=None, rule=None, level=None, evidence=None, field_states=None,
                    risk=(), reason="U02", reason_detail="TIED=" + ",".join(tied),
                    assignable=False, fallback=False,
                )
                tie_group_u02 += 1

    for i, r in enumerate(results):
        if out[i] is None:
            out[i] = _keep(r)

    stats = AllocationStats(
        participants=len(participants), first_match=first_match,
        fallback_match=fallback_match, tie_u03=tie_u03,
        exhausted_u03=exhausted_u03, tie_group_u02=tie_group_u02,
        unassigned_b=unassigned_b,
    )
    assert stats.participants == (
        stats.first_match + stats.fallback_match + stats.tie_u03
        + stats.exhausted_u03 + stats.tie_group_u02
    ), "Global_Checker 统计不守恒"
    assert len(out) == len(results)
    # 一条 B 最多对应一条 A：任何路径都不得把同一 B_ID 写成多条 MATCH。
    used_bis = [r.bi for r in out if r.status == "MATCH"]
    assert len(used_bis) == len(set(used_bis)), "Global_Checker 破坏了 B 唯一性"
    print_stats(stats)
    return out, stats


def print_stats(stats):
    print(f"[全局唯一检查] 参与分配的 A 记录数: {stats.participants}")
    print(f"  获得首选 B 的 MATCH: {stats.first_match}")
    print(f"  经回退获得次优候选的 MATCH: {stats.fallback_match}")
    print(f"  因并列竞争输出 U03: {stats.tie_u03}")
    print(f"  因列表耗尽输出 U03: {stats.exhausted_u03}")
    print(f"  回退中遇到并列组输出 U02: {stats.tie_group_u02}")
    print(f"  因并列竞争未分配的 B 记录数: {stats.unassigned_b}")
