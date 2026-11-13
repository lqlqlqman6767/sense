# -*- coding: utf-8 -*-
"""输入/输出契约自测（严格，O03）：列/行对应、A 范围预筛、状态与 R705 一致。

用法：python selftest_new_schema.py [--input-a ...] [--input-b ...] [--output ...]
成功仅在完整执行全部校验后打印 SELFTEST OK。
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import config
import conflict_check
import hard_rules
import hard_rules_pipeline as hrp
import loader
import normalizer
import resolver

REASON_COLUMNS = list(config.OUTPUT_REASON_COLUMNS)
NEW_COLUMNS = [name for name, _src in config.MATCH_NEW_COLUMNS]
MAINTENANCE = ("匹配状态", "关联e_id", "B_ID")
A_BUSINESS_COLUMNS = ("生源地", "院校名称", "专业名称") + tuple(config.INPUT_REQUIRED_A_COLUMNS)
B_BUSINESS_COLUMNS = ("院校", "省份", "专业名称", "数据颗粒度") + tuple(config.INPUT_REQUIRED_B_COLUMNS)
B_OPTIONAL_WARN = ("关键字", "软删除标记：0正常 1已删除", "当前有效标记：0历史 1当前有效", "批次备注")


def _read(path):
    if not Path(path).is_file():
        raise SystemExit(f"[错误] 文件不存在：{path}")
    return pd.read_excel(path, dtype=object, keep_default_na=False, na_values=[])


def _headers(df):
    return [str(c).strip() if c is not None else "" for c in df.columns]


def _orig_col(columns, logical):
    for c in columns:
        if str(c).strip() == logical:
            return c
    return None


def _check_business(headers, required, label):
    missing = [c for c in required if c not in headers]
    if missing:
        raise SystemExit(f"[错误] {label} 缺少业务必需列：{missing}")


def _out_number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    tx = normalizer.norm_text(value)
    if tx is None or not normalizer._NUMBER_RE.fullmatch(tx):
        return None
    return float(tx)


def _blank(value):
    return value is None or (isinstance(value, float) and value != value) or str(value) == ""


def _blanks(series):
    return series.map(_blank)


def _same(src, out, school_col=None):
    if pd.isna(src) and pd.isna(out):
        return True
    if school_col is not None:
        key = normalizer.norm_text(src) if src is not None else None
        target = config.SCHOOL_NAME_MAP.get(str(key)) if key is not None else None
        if target is not None:
            return str(out) == str(target)
    return type(src) is type(out) and str(src) == str(out)


def _expected_scope_positions(a_disp, b_disp):
    a_log = a_disp.copy()
    b_log = b_disp.copy()
    a_log.columns = _headers(a_disp)
    b_log.columns = _headers(b_disp)
    loader.check_columns(b_log, config.B_COLUMNS, "B")
    b_log = loader.assign_b_ids(b_log)
    b_kept, _ = loader.filter_b(b_log)
    a_batch = loader.read_a_batch_table(config.A_BATCH_TABLE)
    prov = loader.read_province_batch_list(config.PROVINCE_BATCH_LIST, config.PROVINCE_BATCH_SHEET)
    legal = normalizer.build_province_legal_sets(a_batch, prov)
    b_std, _ = normalizer.normalize_b(b_kept, legal, verbose=False)
    loader.check_columns(a_log, config.A_COLUMNS, "A")
    a_log = loader.add_a_derived_columns(a_log)
    a_scope, _ = normalizer.split_scope(a_log, normalizer.scope_keys(b_std), verbose=False)
    a_std, _ = normalizer.normalize_a(a_scope, a_batch, legal, verbose=False)
    a_std, b_std = hrp.attach_fields(a_std, b_std, a_log, b_kept, a_scope)
    return [int(i) for i in a_scope.index], a_std, b_std


def _prof_set(value):
    return hard_rules.prof_set(value)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--input-a", default=str(config.INPUT_A))
    p.add_argument("--input-b", default=str(config.INPUT_B))
    p.add_argument("--output", default=str(config.OUTPUT))
    args = p.parse_args(argv)

    a_disp = _read(args.input_a)
    b_disp = _read(args.input_b)
    a_header = _headers(a_disp)
    b_header = _headers(b_disp)
    a_orig = list(a_disp.columns)
    b_orig = list(b_disp.columns)
    try:
        loader.validate_input_contract(a_header, b_header)
    except Exception as err:  # FatalDataError
        raise SystemExit(f"[错误] {type(err).__name__}: {err}")
    _check_business(a_header, A_BUSINESS_COLUMNS, "A 输入")
    _check_business(b_header, B_BUSINESS_COLUMNS, "B 输入")
    for c in B_OPTIONAL_WARN:
        if c not in b_header:
            print(f"[警告] B 输入缺少可选列：{c}（继续）")

    out_path = Path(args.output)
    if not out_path.is_file():
        raise SystemExit(f"[错误] 输出文件不存在：{out_path}")
    out = pd.read_excel(out_path, sheet_name=None, dtype=object,
                        keep_default_na=False, na_values=[])
    if set(out) != {"ASHEET", "BSHEET", "匹配表"}:
        raise SystemExit(f"[错误] 输出 sheet 不符：{list(out)}")
    a, b, m = out["ASHEET"], out["BSHEET"], out["匹配表"]

    # 列集合：原始列 + 新增（同名维护列原位保留）
    if list(a.columns) != a_orig + REASON_COLUMNS:
        raise SystemExit("[错误] ASHEET 列不等于 A 原始列+7 原因列")
    b_extra = [c for c in MAINTENANCE if c not in b_header]
    if list(b.columns) != b_orig + b_extra:
        raise SystemExit("[错误] BSHEET 列不等于 B 原始列+3（同名维护列原位覆盖）")
    score_targets = [t for t, _s in config.MATCH_SCORE_TARGETS]
    target_cols = {t: (_orig_col(a_orig, t) or t) for t in score_targets}
    added_targets = [t for t in score_targets if _orig_col(a_orig, t) is None]
    if list(m.columns) != a_orig + added_targets + list(config.B_OUTPUT_META_COLUMNS) + list(config.MATCH_JUDGMENT_COLUMNS):
        raise SystemExit("[错误] 匹配表列不等于 A 原始列+缺失目标列+B四元数据+A四判定")
    score_out_cols = {target_cols[t] for t in score_targets}

    # BSHEET：全量 B、顺序与原值类型逐行对应（维护列/院校显示映射除外）
    if len(b) != len(b_disp):
        raise SystemExit(f"[错误] BSHEET 行数 {len(b)} != B 输入 {len(b_disp)}（不允许丢被过滤行）")
    b_school = _orig_col(b_orig, config.B_COLUMNS["school_id"])
    for i in range(len(b_disp)):
        for col in b_orig:
            if str(col).strip() in MAINTENANCE:
                continue
            src = b_disp.at[i, col]
            got = b.at[i, col]
            if not _same(src, got, b_school if col == b_school else None):
                raise SystemExit(f"[错误] BSHEET 第 {i+2} 行「{col}」原值/类型不保真：{src!r} != {got!r}")

    # ASHEET/匹配表：ASHEET 全量按 A_scope 原顺序；匹配表按 MATCH 子集对应
    positions, a_std, b_std = _expected_scope_positions(a_disp, b_disp)
    if len(a) != len(positions):
        raise SystemExit(f"[错误] ASHEET 行数({len(a)}) != A_scope({len(positions)})")
    a_school = _orig_col(a_orig, config.A_COLUMNS["school_id"])
    status = a["match_status"].astype(str)
    matched = status == "MATCH"
    match_rows = [i for i in range(len(a)) if bool(matched.iloc[i])]
    if len(m) != len(match_rows):
        raise SystemExit(f"[错误] 匹配表行数({len(m)}) != ASHEET MATCH 行数({len(match_rows)})")
    for row_i, src_i in enumerate(positions):
        for col in a_orig:
            src = a_disp.at[src_i, col]
            if not _same(src, a.at[row_i, col], a_school if col == a_school else None):
                raise SystemExit(f"[错误] ASHEET 第 {row_i+2} 行「{col}」未对应源第 {src_i+2} 行：{src!r} != {a.at[row_i, col]!r}")
    for j, row_i in enumerate(match_rows):
        src_i = positions[row_i]
        for col in a_orig:
            if col in score_out_cols:
                continue
            src = a_disp.at[src_i, col]
            if not _same(src, m.at[j, col], a_school if col == a_school else None):
                raise SystemExit(f"[错误] 匹配表第 {j+2} 行「{col}」未对应 ASHEET 第 {row_i+2} 行")

    # 状态/原因/B_ID 规范
    if not set(status.unique()) <= {"MATCH", "REVIEW", "UNMATCH"}:
        raise SystemExit(f"[错误] match_status 非法取值：{sorted(set(status) - {'MATCH','REVIEW','UNMATCH'})}")
    if _blanks(a.loc[matched, "match_rule"]).any():
        raise SystemExit("[错误] MATCH 行 match_rule 为空")
    if _blanks(a.loc[~matched, "reason"]).any():
        raise SystemExit("[错误] 非 MATCH 行 reason 为空")
    if (~_blanks(a.loc[matched, "reason"])).any():
        raise SystemExit("[错误] MATCH 行 reason 应为空")
    if _blanks(a.loc[matched, "B_ID"]).any() or not a.loc[matched, "B_ID"].is_unique:
        raise SystemExit("[错误] MATCH 行 B_ID 为空或重复")
    b_ids = set(b["B_ID"][~_blanks(b["B_ID"])])
    if not set(a.loc[matched, "B_ID"]).issubset(b_ids):
        raise SystemExit("[错误] MATCH 行 B_ID 在 BSHEET 中不存在")
    if (~_blanks(a.loc[~matched, "B_ID"])).any():
        raise SystemExit("[错误] 非 MATCH 行不应有 B_ID")

    # R705 与单侧空一致性（配置列，允许原始表头有空白）
    a_prof_col = _orig_col(a_orig, config.A_PROF_COLUMN)
    b_prof_col = _orig_col(b_orig, config.B_PROF_COLUMN)
    if a_prof_col is None or b_prof_col is None:
        raise SystemExit("[错误] 输出缺少专业标签/标签配置列")
    tag_by_b = dict(zip(b["B_ID"], b[b_prof_col]))
    for i in range(len(a)):
        if not bool(matched.iloc[i]):
            continue
        a_prof = _prof_set(a.at[i, a_prof_col])
        b_prof = _prof_set(tag_by_b.get(a.at[i, "B_ID"]))
        one_side = (not a_prof) != (not b_prof)
        rule = str(a.at[i, "match_rule"])
        risk = "" if _blank(a.at[i, "risk"]) else str(a.at[i, "risk"])
        desc = "" if _blank(a.at[i, "reason_desc"]) else str(a.at[i, "reason_desc"])
        if one_side:
            if rule != config.RULE_STAGE2:
                raise SystemExit(f"[错误] ASHEET 第 {i+2} 行单侧空未记 R705（{rule}）")
            if str(a.at[i, "match_level_cn"]) != "弱匹配":
                raise SystemExit(f"[错误] ASHEET 第 {i+2} 行 R705 等级非弱匹配")
            if config.RISK_PROF_EMPTY not in risk or config.RISK_PROF_EMPTY not in desc:
                raise SystemExit(f"[错误] ASHEET 第 {i+2} 行 R705 风险/说明缺失")
        else:
            if rule == config.RULE_STAGE2:
                raise SystemExit(f"[错误] ASHEET 第 {i+2} 行非单侧空却记 R705")
            if config.RISK_PROF_EMPTY in risk or config.RISK_PROF_EMPTY in desc:
                raise SystemExit(f"[错误] ASHEET 第 {i+2} 行非单侧空却带 R705 标签")

    # K03：BSHEET B_ID 稳定原行、状态/关联e_id 与 A_MATCH、过滤/缺字段互证
    b_log = b_disp.copy()
    b_log.columns = b_header
    loader.check_columns(b_log, config.B_COLUMNS, "B")
    b_log = loader.assign_b_ids(b_log)
    kept, _rep = loader.filter_b(b_log)
    kept_ids = set(kept["b_id"])
    all_ids = list(b_log["b_id"])
    filtered_ids = set(all_ids) - kept_ids
    missing_required = set(b_std.loc[
        b_std[["school_id", "province", "major_name"]].isna().any(axis=1), "b_id"])
    matched_map = {}
    a_num_col = _orig_col(a_orig, config.A_NUMBER_COLUMN)
    if a_num_col is None:
        raise SystemExit("[错误] A 输入缺少配置编号列")
    for i in range(len(a)):
        if str(a.at[i, "match_status"]) == "MATCH":
            matched_map[str(a.at[i, "B_ID"])] = a.at[i, a_num_col]
    if len(b) != len(all_ids):
        raise SystemExit("[错误] BSHEET 行数与 B 全量不一致")
    for i, bid in enumerate(all_ids):
        expect = f"B_{i + 2:08d}"
        if str(b.at[i, "B_ID"]) != expect:
            raise SystemExit(f"[错误] BSHEET 第 {i+2} 行 B_ID 非原行：{b.at[i,'B_ID']!r} != {expect!r}")
        st = str(b.at[i, "匹配状态"])
        eid = b.at[i, "关联e_id"]
        if bid in matched_map:
            if st != "已匹配":
                raise SystemExit(f"[错误] BSHEET B_ID={bid} 应为已匹配，实际 {st}")
            if not _same(matched_map[bid], eid):
                raise SystemExit(f"[错误] BSHEET B_ID={bid} 关联e_id={eid!r} != {matched_map[bid]!r}（值/类型不等价）")
        else:
            if st == "已匹配":
                raise SystemExit(f"[错误] BSHEET B_ID={bid} 非 A_MATCH 却标已匹配")
            if not _blank(eid):
                raise SystemExit(f"[错误] BSHEET B_ID={bid} 未匹配却有 e_id={eid!r}")
            if bid in filtered_ids:
                if not st.startswith("未参与匹配"):
                    raise SystemExit(f"[错误] BSHEET B_ID={bid} 被过滤但状态={st}")
            elif bid in missing_required:
                if st != "未参与匹配(必需字段缺失)":
                    raise SystemExit(f"[错误] BSHEET B_ID={bid} 缺必需字段但状态={st}")
            elif st != "未匹配":
                raise SystemExit(f"[错误] BSHEET B_ID={bid} 未占用且合法，状态必须为“未匹配”，实际 {st!r}")

    # K03：最终 MATCH 按 v3 共用硬规则复核，不得含硬冲突/弱冲突
    b_pos = dict(zip(b_std["b_id"], b_std["b_pos"]))
    for i in range(len(a)):
        if str(a.at[i, "match_status"]) != "MATCH":
            continue
        bid = str(a.at[i, "B_ID"])
        if bid not in b_pos:
            raise SystemExit(f"[错误] ASHEET 第 {i+2} 行 B_ID={bid} 不在标准化 B")
        bp = int(b_pos[bid])
        pair = conflict_check.check_pair(a_std, b_std, i, bp)
        if not pair.ok:
            raise SystemExit(f"[错误] ASHEET 第 {i+2} 行 B_ID={bid} 共用硬规则拒绝：{pair.unreleased}")
        ev = resolver.compare_edges(a_std, b_std, [i], [bp])
        if ev["weak_items"][0]:
            raise SystemExit(f"[错误] ASHEET 第 {i+2} 行 B_ID={bid} 为弱冲突 MATCH")

    # t24：匹配表 A 判定四列与 ASHEET 逐值/类型一致；B 四元数据跟随最终 B（非 MATCH 空）
    for col in config.MATCH_JUDGMENT_COLUMNS:
        for j, row_i in enumerate(match_rows):
            assert _same(a.at[row_i, col], m.at[j, col]), f"匹配表 {col} 与 ASHEET 不一致（行 {row_i+2}）"
    b_idx_by_id = dict(zip(b["B_ID"], b.index))
    for meta in config.B_OUTPUT_META_COLUMNS:
        src_col = _orig_col(b_orig, meta)
        for j, row_i in enumerate(match_rows):
            bi = b_idx_by_id.get(a.at[row_i, "B_ID"])
            if src_col is None:
                if not _blank(m.at[j, meta]):
                    raise SystemExit(f"[错误] 匹配表 {meta} 源列缺失却非空（行 {row_i+2}）")
            else:
                assert _same(b.at[bi, src_col], m.at[j, meta]), f"匹配表 {meta} 与最终 B 不一致（行 {row_i+2}）"

    # t25/t26：12 目标列逐行规则（MATCH 有 B 有效值覆盖，否则保留 A 原值；非 MATCH 保 A）
    for target, src in config.MATCH_SCORE_TARGETS:
        col = target_cols[target]
        src_col = _orig_col(b_orig, src)
        existed = col in a_orig
        for j, row_i in enumerate(match_rows):
            got = m.at[j, col]
            src_i = positions[row_i]
            old = a_disp.at[src_i, col] if existed else None
            bid = a.at[row_i, "B_ID"]
            bi = b_idx_by_id.get(bid)
            bv = _out_number(b.at[bi, src_col]) if (src_col is not None and bi is not None) else None
            if bv is not None:
                if not (_same(bv, got) or (isinstance(got, (int, float)) and float(got) == bv)):
                    raise SystemExit(f"[错误] MATCH 行 {col} 未按 B 回填（行 {row_i+2}）")
            else:
                if _blank(old) and _blank(got):
                    continue
                if not _same(old, got):
                    raise SystemExit(f"[错误] MATCH 行 {col} B 空时未保留 A 原值（行 {row_i+2}）")

    print(f"A 输入列: {len(a_header)}，B 输入列: {len(b_header)}")
    print(f"输出: ASHEET={len(a)}，BSHEET={len(b)}，匹配表={len(m)}")
    print(f"MATCH={int(matched.sum())}，REVIEW={int((status == 'REVIEW').sum())}，"
          f"UNMATCH={int((status == 'UNMATCH').sum())}")
    print("SELFTEST OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
