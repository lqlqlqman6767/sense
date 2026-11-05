# -*- coding: utf-8 -*-
"""计划标签：从 data/Detail-sort.xlsx 的封闭词典识别 A/B 计划类别。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np
import pandas as pd

import config
import normalizer
from errors import ConfigError

_DIGITS = "0123456789"


def split_alias_parts(alias: str) -> tuple[str, ...]:
    parts, buf = [], []
    for i, ch in enumerate(alias):
        if ch == "+":
            literal = 0 < i < len(alias) - 1 and alias[i - 1] in _DIGITS and alias[i + 1] in _DIGITS
            if not literal:
                parts.append("".join(buf))
                buf = []
                continue
        buf.append(ch)
    parts.append("".join(buf))
    return tuple(p for p in parts if p)


@dataclass(frozen=True)
class AliasEntry:
    alias_id: int
    province: str
    tag_id: int
    text: str
    parts: tuple[str, ...]


@dataclass(frozen=True)
class PlanTagResult:
    mask: np.ndarray
    text: np.ndarray
    alias_ids: np.ndarray
    missing_sources: tuple[str, ...]
    unknown_provinces: tuple[str, ...]


@dataclass(frozen=True)
class PlanTagDict:
    tag_names: tuple[str, ...]
    aliases: dict[str, tuple[AliasEntry, ...]]
    tag_order: dict[str, tuple[int, ...]]
    alias_table: tuple[AliasEntry, ...]
    provinces: frozenset[str]

    def compute(self, df: pd.DataFrame, province: pd.Series, sources: Iterable[str], table: str) -> PlanTagResult:
        cols = []
        for key in sources:
            mapping = config.A_COLUMNS if table == "A" else config.B_COLUMNS
            cols.append(mapping.get(key, key))
        missing = tuple(dict.fromkeys(c for c in cols if c not in df.columns))
        if missing:
            print(f"[警告] {table} 表缺少计划标签来源列：{list(missing)}")

        n = len(df)
        texts = [""] * n
        for col in cols:
            if col not in df.columns:
                continue
            vals = [
                normalizer.strip_quotes(normalizer.norm_text(v)) or ""
                for v in df[col].tolist()
            ]
            for i, s in enumerate(vals):
                if s:
                    texts[i] = f"{texts[i]}{config.REMARK_SEPARATOR}{s}" if texts[i] else s

        cache: dict[tuple[str | None, str], tuple[int, str, tuple[int, ...]]] = {}
        mask = np.zeros(n, dtype=np.int64)
        plan_text = np.empty(n, dtype=object)
        alias_ids = np.empty(n, dtype=object)
        provinces = [normalizer.norm_province_name(p) for p in province.tolist()]
        for i, (p, text) in enumerate(zip(provinces, texts)):
            key = (p, text)
            hit = cache.get(key)
            if hit is None:
                hit = self._hit(p, text)
                cache[key] = hit
            mask[i] = hit[0]
            plan_text[i] = hit[1] or None
            alias_ids[i] = hit[2]

        unknown = sorted({p for p in provinces if p is not None and p not in self.provinces})
        return PlanTagResult(mask, plan_text, alias_ids, missing, tuple(unknown))

    def _hit(self, province, text):
        if province is None or province not in self.aliases or not text:
            return 0, "", ()
        hits = [a for a in self.aliases[province] if all(part in text for part in a.parts)]
        tags = {a.tag_id for a in hits}
        mask = 0
        for tag in tags:
            mask |= (1 << tag)
        names = ";".join(
            self.tag_names[t] for t in self.tag_order[province] if t in tags
        )
        return mask, names, tuple(sorted(a.alias_id for a in hits))


def load_plan_tag_dict(path=None) -> PlanTagDict:
    path = config.resolve_path(path or config.PLAN_TAG_FILE)
    if not path.is_file():
        raise ConfigError(f"计划标签词典不存在：{path}")
    try:
        df = pd.read_excel(path, sheet_name=0, dtype=object, keep_default_na=False,
                           na_values=[], engine="openpyxl")
    except Exception as e:  # noqa: BLE001
        raise ConfigError(f"计划标签词典无法读取：{path}，{type(e).__name__}: {e}") from e
    df.columns = [str(c).strip() for c in df.columns]
    need = ("省份", "细分标签", "提取字段")
    missing = [c for c in need if c not in df.columns]
    if missing or len(df) == 0:
        raise ConfigError(f"计划标签词典缺少列或数据：{path}，缺列={missing}")

    tag_names: list[str] = []
    tag_ids: dict[str, int] = {}
    tag_order: dict[str, list[int]] = {}
    aliases: dict[str, list[AliasEntry]] = {}
    alias_table: list[AliasEntry] = []
    alias_id = 0
    seen: set[tuple[str, str, str]] = set()

    def add_alias(prov, tag, word):
        nonlocal alias_id
        text = normalizer.strip_quotes(normalizer.norm_text(word))
        if text is None or text == "":
            return
        parts = split_alias_parts(text)
        if not parts:
            return
        if config.REMARK_SEPARATOR in text:
            raise ConfigError(f"计划标签别名含分隔符：省份={prov}，标签={tag}，别名={word}")
        key = (prov, tag, text)
        if key in seen:
            return
        seen.add(key)
        entry = AliasEntry(alias_id, prov, tag_ids[tag], text, parts)
        alias_id += 1
        aliases[prov].append(entry)
        alias_table.append(entry)

    for pos, row in df.iterrows():
        line = pos + 2
        raw_prov = str(row["省份"]).strip()
        raw_tag = str(row["细分标签"]).strip()
        prov = normalizer.norm_province_name(raw_prov)
        tag = normalizer.strip_quotes(normalizer.norm_text(raw_tag))
        if not prov or not tag:
            raise ConfigError(f"计划标签词典第 {line} 行省份/标签为空：{raw_prov!r}/{raw_tag!r}")
        if tag not in tag_ids:
            tag_ids[tag] = len(tag_names)
            tag_names.append(tag)
            tag_order.setdefault(prov, []).append(tag_ids[tag])
        elif tag_ids[tag] not in tag_order.setdefault(prov, []):
            tag_order[prov].append(tag_ids[tag])
        aliases.setdefault(prov, [])

        raw = str(row["提取字段"]).strip()
        pieces: list[str] = []
        if raw:
            for line_part in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
                pieces.extend(line_part.split("/"))
        pieces = [p for p in pieces if p.strip()]
        if not pieces:
            pieces = [tag]
        for piece in pieces:
            add_alias(prov, tag, piece)

    for prov, items in aliases.items():
        for i, a in enumerate(items):
            for b in items[i + 1:]:
                if a.tag_id != b.tag_id and frozenset(a.parts) == frozenset(b.parts):
                    # 分省词典允许同省两个细分标签共享同一别名（例如上海
                    # 地方专项/地方农村专项）；两个 bit 都保留，由比较阶段处理。
                    continue
    if len(tag_names) > 62:
        raise ConfigError(f"计划标签数量超过 62：{len(tag_names)}")

    return PlanTagDict(
        tag_names=tuple(tag_names),
        aliases={p: tuple(v) for p, v in aliases.items()},
        tag_order={p: tuple(v) for p, v in tag_order.items()},
        alias_table=tuple(alias_table),
        provinces=frozenset(aliases),
    )
