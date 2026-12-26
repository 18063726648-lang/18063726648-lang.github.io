"""基于 K-Means 的实体对齐与融合。

流程：
  1) 按实体类型分组（不同类型永不合并）；
  2) 名称字符 n-gram TF-IDF 向量化，K-Means 聚类得到候选簇（k = ceil(n/3)，上限 n）；
  3) 簇内计算余弦相似度，>= 阈值 或 规范化名称相同 的实体进入同一合并组；
  4) 交由 GraphStore 合并（别名合并、关系重连、属性补齐）。
"""
from __future__ import annotations

import math
from collections import defaultdict

from sklearn.cluster import KMeans
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from . import config
from .extractor import norm_name


def _company_cities(store, entity: dict) -> set[str]:
    """企业实体的城市线索：city 属性 + LOCATED 关系指向的城市。"""
    cities: set[str] = set()
    city = (entity.get("props") or {}).get("city")
    if city:
        cities.add(norm_name(str(city)))
    for item in store.relations_of(entity["id"], rtypes=["LOCATED"]):
        cities.add(norm_name(item["other"]["name"]))
    return {c for c in cities if c}


def _union_find_groups(items: list[dict], sim, threshold: float,
                       allow_containment: bool = False,
                       compat=None) -> list[list[str]]:
    parent = {e["id"]: e["id"] for e in items}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    def should_merge(a: dict, b: dict, s: float) -> bool:
        if a["norm"] == b["norm"]:
            return True
        if s >= threshold:
            return True
        # 名称包含且相似度合理（如 "算法工程师（NLP）" 与 "算法工程师"）
        if allow_containment:
            x, y = a["norm"], b["norm"]
            if x in y or y in x:
                short = min(len(x), len(y))
                long_ = max(len(x), len(y))
                if short >= 3 and short / long_ >= 0.5 and s >= 0.45:
                    return True
        return False

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if compat is not None and not compat(items[i], items[j]):
                continue
            if should_merge(items[i], items[j], sim[i][j]):
                union(items[i]["id"], items[j]["id"])

    grouped = defaultdict(list)
    for e in items:
        grouped[find(e["id"])].append(e["id"])
    return [g for g in grouped.values() if len(g) > 1]


def align(store, threshold: float | None = None, use_kmeans: bool = True,
          only_types: set[str] | None = None) -> dict:
    """实体对齐。only_types 限定参与对齐的实体类型（大规模真实数据下
    建议排除 Job 等天然唯一的类型，防止误合并并控制计算量）。"""
    threshold = config.ALIGN_SIM_THRESHOLD if threshold is None else threshold
    by_type: dict[str, list[dict]] = defaultdict(list)
    for e in store.entities.values():
        if only_types and e["type"] not in only_types:
            continue
        by_type[e["type"]].append(e)

    merge_groups: list[list[str]] = []
    details = []
    clusters_total = 0

    for etype, items in by_type.items():
        if len(items) < 2:
            continue
        names = [e["name"].lower() for e in items]
        try:
            vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(1, 2),
                                  lowercase=True).fit_transform(names)
        except ValueError:
            continue

        if use_kmeans and len(items) > 2:
            # 簇数上限 300：真实数据十万级实体时防止 K-Means 退化（k=n/3 会爆炸）
            k = min(len(items), max(2, math.ceil(len(items) / 3)))
            if len(items) > 900:
                k = min(300, k)
            labels = KMeans(n_clusters=k, n_init=10, random_state=42).fit_predict(vec)
            clusters_total += k
        else:
            labels = [0] * len(items)

        allow_containment = etype in ("Job", "Company", "Candidate")
        # 同名异地企业（如"中国电信XX分公司"）禁止合并：双方都有明确城市且无交集时否决
        compat = None
        if etype == "Company":
            city_map = {e["id"]: _company_cities(store, e) for e in items}

            def _city_compat(a, b, _cm=city_map):
                ca, cb = _cm.get(a["id"], set()), _cm.get(b["id"], set())
                return not (ca and cb and ca.isdisjoint(cb))

            compat = _city_compat
        if len(items) <= 200:
            # 小规模类型直接做全量相似度复核，避免 K-Means 把近似实体分到不同簇而漏合并
            sim = cosine_similarity(vec)
            groups = _union_find_groups(items, sim, threshold, allow_containment, compat)
        else:
            groups = []
            for label in sorted(set(labels)):
                idx = [i for i, v in enumerate(labels) if v == label]
                if len(idx) < 2:
                    continue
                groups.extend(_union_find_groups([items[i] for i in idx],
                                                 cosine_similarity(vec[idx]), threshold,
                                                 allow_containment, compat))

        for group in groups:
            merge_groups.append(group)
            details.append({
                "type": etype,
                "names": [store.entities[i]["name"] for i in group
                          if i in store.entities],
                "size": len(group),
            })

    before = len(store.entities)
    result = store.merge_entities(merge_groups)
    return {
        "before": before,
        "after": result["entities"],
        "merged": result["merged"],
        "relations_after": result["relations"],
        "clusters": clusters_total,
        "groups": details[:50],
        "threshold": threshold,
    }
