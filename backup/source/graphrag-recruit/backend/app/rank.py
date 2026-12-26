"""证据排序：PageRank（幂迭代自实现）+ 通道先验 + 相关度融合。

PageRank 迭代式：
    PR(v) = (1-d)/N + d * Σ_{u∈In(v)} w(u,v)/Σ_{v'} w(u,v') * PR(u)
其中 d=0.85，N 为子图节点数，w 为关系权重。
"""
from __future__ import annotations

CHANNEL_PRIOR = {"entity": 0.20, "path": 0.25, "community": 0.15,
                 "recommend": 0.28, "compare": 0.26}

INTENT_CHANNEL_BOOST = {
    "salary": {"entity": 1.0, "path": 0.6, "community": 0.4, "compare": 1.3},
    "skill": {"entity": 1.0, "path": 0.8, "community": 0.5, "compare": 1.2},
    "company": {"entity": 1.0, "path": 0.7, "community": 0.5, "compare": 1.3},
    "process": {"entity": 0.7, "path": 1.0, "community": 0.6},
    "recommend": {"entity": 0.8, "path": 0.9, "community": 0.8, "recommend": 1.3},
    "stat": {"entity": 0.6, "path": 0.5, "community": 1.0},
    "other": {"entity": 1.0, "path": 0.8, "community": 0.6, "compare": 1.2},
}


def pagerank(node_ids: list[str], edges: list[dict], damping: float = 0.85,
             iterations: int = 40, tol: float = 1e-8) -> dict[str, float]:
    nodes = list(dict.fromkeys(node_ids))
    n = len(nodes)
    if n == 0:
        return {}
    index = {nid: i for i, nid in enumerate(nodes)}
    out_weight = [0.0] * n
    out_edges: list[list[tuple[int, float]]] = [[] for _ in range(n)]
    for e in edges:
        s, o = e.get("subject"), e.get("object")
        if s not in index or o not in index or s == o:
            continue
        w = float(e.get("weight", 1.0) or 1.0)
        out_edges[index[s]].append((index[o], w))
        out_weight[index[s]] += w
    pr = [1.0 / n] * n
    for _ in range(iterations):
        new = [(1.0 - damping) / n] * n
        dangling = sum(pr[i] for i in range(n) if out_weight[i] == 0.0)
        for i in range(n):
            if out_weight[i] == 0.0:
                continue
            for j, w in out_edges[i]:
                new[j] += damping * pr[i] * w / out_weight[i]
        if dangling > 0:
            share = damping * dangling / n
            new = [v + share for v in new]
        delta = sum(abs(new[i] - pr[i]) for i in range(n))
        pr = new
        if delta < tol:
            break
    total = sum(pr) or 1.0
    return {nodes[i]: round(pr[i] / total, 6) for i in range(n)}


def normalize(values: list[float]) -> list[float]:
    if not values:
        return []
    lo, hi = min(values), max(values)
    if hi - lo < 1e-9:
        return [1.0 if hi > 0 else 0.0 for _ in values]
    return [(v - lo) / (hi - lo) for v in values]


def rank_evidence(evidence: list[dict], store, intent: str = "other") -> list[dict]:
    """融合相关度、PageRank、通道先验，返回按最终得分排序并重编号的证据列表。"""
    if not evidence:
        return []
    node_ids = []
    for ev in evidence:
        node_ids.extend(ev.get("node_ids", []))
    # 只把证据子图内的边送入 PageRank，避免每次问答遍历全图数万条关系
    node_set = set(node_ids)
    sub_edges = [r for r in store.relations.values()
                 if r["subject"] in node_set and r["object"] in node_set]
    pg = pagerank(node_ids, sub_edges)
    boosts = INTENT_CHANNEL_BOOST.get(intent, INTENT_CHANNEL_BOOST["other"])
    rel_norm = normalize([float(ev.get("relevance", 0.0)) for ev in evidence])
    pg_vals = []
    for ev in evidence:
        ids = ev.get("node_ids", [])
        pg_vals.append(sum(pg.get(i, 0.0) for i in ids) / max(1, len(ids)))
    pg_norm = normalize(pg_vals)

    for i, ev in enumerate(evidence):
        channel = ev.get("channel", "entity")
        score = (0.50 * rel_norm[i]
                 + 0.30 * pg_norm[i]
                 + 0.20 * CHANNEL_PRIOR.get(channel, 0.15) * boosts.get(channel, 1.0))
        ev["pagerank"] = round(pg_vals[i], 6)
        ev["final_score"] = round(score, 4)
    evidence.sort(key=lambda e: -e["final_score"])
    for rank, ev in enumerate(evidence, start=1):
        ev["rank"] = rank
        ev["id"] = f"E{rank}"
    return evidence
