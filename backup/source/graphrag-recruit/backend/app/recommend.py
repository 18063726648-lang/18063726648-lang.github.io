"""个性化职位推荐：协同过滤（Item-CF）+ Apriori 技能关联规则。"""
from __future__ import annotations

import itertools
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from . import config
from .build import REPORT_FILE

INTERACTION_FILE = config.STATE_DIR / "interactions.json"


# ----------------------------- 行为数据 -----------------------------
def load_interactions() -> dict[str, dict[str, float]]:
    if not INTERACTION_FILE.exists():
        return {}
    try:
        return json.loads(INTERACTION_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_interactions(data: dict[str, dict[str, float]]) -> None:
    INTERACTION_FILE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def record_interaction(user_id: str, job_id: str, weight: float = 1.0) -> dict:
    data = load_interactions()
    data.setdefault(user_id, {})
    data[user_id][job_id] = round(data[user_id].get(job_id, 0.0) + weight, 2)
    save_interactions(data)
    return data[user_id]


# ----------------------------- Item-CF -----------------------------
def _cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    common = set(a) & set(b)
    if not common:
        return 0.0
    dot = sum(a[u] * b[u] for u in common)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def item_cf(user_id: str, top_k: int = 5) -> list[dict]:
    """基于物品的协同过滤：用用户-职位交互矩阵计算职位相似度。"""
    data = load_interactions()
    if user_id not in data or not data[user_id]:
        return []
    # 转置为 职位 -> {用户: 权重}
    item_users: dict[str, dict[str, float]] = defaultdict(dict)
    for uid, items in data.items():
        for job_id, w in items.items():
            item_users[job_id][uid] = w
    liked = data[user_id]
    scores: dict[str, float] = defaultdict(float)
    for job_id, weight in liked.items():
        vec_a = item_users.get(job_id, {})
        for other_id, vec_b in item_users.items():
            if other_id in liked:
                continue
            sim = _cosine(vec_a, vec_b)
            if sim > 0:
                scores[other_id] += sim * weight
    ranked = sorted(scores.items(), key=lambda x: -x[1])[:top_k]
    total = sum(s for _, s in ranked) or 1.0
    return [{"job_id": j, "score": round(s, 4), "normalized": round(s / total, 3),
             "reason": "与你浏览/收藏的职位相似（Item-CF）"} for j, s in ranked]


# ----------------------------- Apriori -----------------------------
def apriori(transactions: list[set], min_support: float = 0.15,
            min_conf: float = 0.45, max_len: int = 3) -> dict:
    """自实现 Apriori：逐层生成候选、按支持度剪枝，再生成关联规则。

    支持度 support(X) = count(X) / |T|，置信度 conf(X→Y) = support(X∪Y) / support(X)。
    """
    n = len(transactions)
    if n == 0:
        return {"frequent": [], "rules": [], "n": 0}
    min_count = max(1, math.ceil(min_support * n))

    def count(itemset: frozenset) -> int:
        return sum(1 for t in transactions if itemset <= t)

    # 1-项集
    item_counts = Counter()
    for t in transactions:
        for item in t:
            item_counts[item] += 1
    freq: dict[frozenset, int] = {frozenset([i]): c for i, c in item_counts.items()
                                 if c >= min_count}
    all_freq = dict(freq)

    k = 2
    current = list(freq.keys())
    while current and k <= max_len:
        candidates = set()
        current_sorted = sorted(current, key=lambda s: sorted(s))
        for i in range(len(current_sorted)):
            for j in range(i + 1, len(current_sorted)):
                union = current_sorted[i] | current_sorted[j]
                if len(union) != k:
                    continue
                # 剪枝：任一 k-1 子集不频繁则丢弃
                if all(frozenset(sub) in all_freq
                       for sub in itertools.combinations(union, k - 1)):
                    candidates.add(union)
        next_freq = {}
        for cand in candidates:
            c = count(cand)
            if c >= min_count:
                next_freq[cand] = c
        all_freq.update(next_freq)
        current = list(next_freq.keys())
        k += 1

    rules = []
    for itemset, c in all_freq.items():
        if len(itemset) < 2:
            continue
        for r in range(1, len(itemset)):
            for antecedent in itertools.combinations(itemset, r):
                ant = frozenset(antecedent)
                cons = itemset - ant
                ant_count = all_freq.get(ant, 0)
                if not ant_count:
                    continue
                conf = c / ant_count
                if conf < min_conf:
                    continue
                cons_count = all_freq.get(cons, 0)
                lift = conf / (cons_count / n) if cons_count else 0.0
                rules.append({
                    "antecedent": sorted(ant),
                    "consequent": sorted(cons),
                    "support": round(c / n, 3),
                    "confidence": round(conf, 3),
                    "lift": round(lift, 3),
                })
    rules.sort(key=lambda r: (-r["confidence"], -r["support"]))
    return {
        "n": n,
        "min_support": min_support,
        "min_conf": min_conf,
        "frequent": [{"items": sorted(s), "count": c,
                      "support": round(c / n, 3)} for s, c in
                     sorted(all_freq.items(), key=lambda x: -x[1])],
        "rules": rules[:50],
    }


def skill_transactions(store) -> list[set]:
    """事务集合：每个职位的要求技能集合。"""
    txs = []
    for e in store.entities.values():
        if e["type"] != "Job":
            continue
        skills = {item["other"]["name"] for item in store.relations_of(e["id"], ["REQUIRE"])}
        if skills:
            txs.append(skills)
    return txs


_rules_cache: dict[tuple, dict] = {}
_job_skills_cache: dict[tuple, dict[str, set]] = {}


def _cache_key(store) -> tuple:
    """缓存键：实体数 + 关系数 + build_report mtime。

    单纯用实体/关系数在"先删一个再 upsert 回来"这类重建周期中会碰撞，
    加入 REPORT_FILE 的 mtime 后每次 build 都会产生不同的 key，彻底避免陈旧缓存。"""
    mtime = REPORT_FILE.stat().st_mtime_ns if REPORT_FILE.exists() else 0
    return (len(store.entities), len(store.relations), mtime)


def skill_rules(store) -> dict:
    key = _cache_key(store)
    if key not in _rules_cache:
        _rules_cache.clear()
        _rules_cache[key] = apriori(skill_transactions(store), min_support=0.1,
                                    min_conf=0.4, max_len=3)
    return _rules_cache[key]


def _job_skills(store) -> dict[str, set]:
    """职位 -> 要求技能集合。带缓存，避免每次推荐对数千职位逐个重建邻接。"""
    key = _cache_key(store)
    if key not in _job_skills_cache:
        _job_skills_cache.clear()
        _job_skills_cache[key] = {
            e["id"]: {item["other"]["name"]
                      for item in store.relations_of(e["id"], ["REQUIRE"])}
            for e in store.entities.values() if e["type"] == "Job"
        }
    return _job_skills_cache[key]


# ----------------------------- 融合推荐 -----------------------------
def recommend(store, user_id: str, top_k: int = 5) -> dict:
    jobs = {e["id"]: e for e in store.entities.values() if e["type"] == "Job"}
    if not jobs:
        return {"user_id": user_id, "items": [], "strategy": "none",
                "note": "知识图谱中暂无职位实体"}

    scores: dict[str, float] = defaultdict(float)
    reasons: dict[str, list[str]] = defaultdict(list)

    # 1) 协同过滤
    cf = item_cf(user_id, top_k=top_k * 2)
    for item in cf:
        if item["job_id"] in jobs:
            scores[item["job_id"]] += 1.2 * item["normalized"]
            reasons[item["job_id"]].append(item["reason"])

    # 2) 技能匹配（冷启动 / 补充）
    candidate = next((e for e in store.entities.values()
                      if e["type"] == "Candidate" and
                      (e["id"] == user_id or e.get("props", {}).get("user_id") == user_id)),
                     None)
    if candidate is None and user_id.startswith("c_"):
        candidate = store.get_entity(user_id)
    user_skills = set()
    if candidate:
        user_skills = {item["other"]["name"] for item in
                       store.relations_of(candidate["id"], ["HAS"])}
    job_skill_map = _job_skills(store)
    for job_id, job in jobs.items():
        job_skills = job_skill_map.get(job_id, set())
        if not job_skills:
            continue
        if user_skills:
            overlap = user_skills & job_skills
            jac = len(overlap) / len(user_skills | job_skills)
            if jac > 0:
                scores[job_id] += 1.5 * jac
                reasons[job_id].append(
                    f"技能匹配 {len(overlap)}/{len(user_skills | job_skills)}："
                    + "、".join(sorted(overlap)[:4]))
        else:
            scores[job_id] += 0.05 * store.degree(job_id) / 10  # 热度兜底

    # 3) Apriori 技能关联规则补充：用户已有技能 -> 关联技能所在职位
    rules = skill_rules(store)["rules"]
    related_skills = set()
    for rule in rules:
        if user_skills & set(rule["antecedent"]):
            related_skills.update(rule["consequent"])
    for job_id, job_skills in job_skill_map.items():
        hit = related_skills & job_skills
        if hit:
            scores[job_id] += 0.4 * len(hit)
            reasons[job_id].append("技能关联规则命中：" + "、".join(sorted(hit)[:3]))

    ranked = sorted(scores.items(), key=lambda x: -x[1])[:top_k]
    max_score = ranked[0][1] if ranked else 1.0
    items = []
    for job_id, score in ranked:
        job = jobs[job_id]
        salary = [it["other"]["name"] for it in store.relations_of(job_id, ["OFFER"])]
        company = [it["other"]["name"] for it in store.relations_of(job_id, ["PUBLISH"])]
        items.append({
            "job_id": job_id,
            "name": job["name"],
            "company": company[0] if company else "",
            "salary": salary[0] if salary else "",
            "score": round(score / (max_score or 1), 3),
            "reasons": list(dict.fromkeys(reasons[job_id])) or ["图谱热度推荐"],
        })
    strategy = "hybrid" if cf and user_skills else ("cf" if cf else
                                                    ("skill" if user_skills else "popularity"))
    return {
        "user_id": user_id,
        "strategy": strategy,
        "cold_start": not bool(user_skills),
        "items": items,
        "skill_rules": rules[:8],
    }
