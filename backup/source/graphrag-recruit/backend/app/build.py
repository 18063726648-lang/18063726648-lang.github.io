"""知识图谱构建流水线编排：文档 → 分块 → TF-IDF → 协同抽取 → 对齐融合 → 入库。

语料来源 source：
- sample：backend/data/sample_docs 下的 19 篇种子语料（默认，分钟级可复现）；
- real：data/real/jobs.jsonl 真实招聘大数据（水塘抽样 N 条），结构化字段直接映射
  三元组 + 抽样文档走完整抽取流水线，用于大规模验证。
"""
from __future__ import annotations

import json
import time

from . import config, mapreduce, realdata, recommend
from .align import align
from .extractor import extract
from .llm import LLMClient
from .store import get_store
from .textproc import load_documents

REPORT_FILE = config.STATE_DIR / "build_report.json"

# 真实模式下保留的种子文档（求职者/招聘流程），保证推荐与流程类问答可用
_REAL_KEEP_PREFIXES = ("求职者_",)
_REAL_KEEP_EXACT = {"招聘流程说明"}


def build_knowledge_graph(source: str = "sample", use_mapreduce: bool = True,
                          workers: int | None = None, reset: bool = True,
                          run_align: bool = True, use_llm: bool = False,
                          min_rule_conf: float = 0.6,
                          real_jobs: int = 0, extract_docs: int = 0) -> dict:
    t0 = time.perf_counter()
    store = get_store()
    store.autosave = False          # 构建期间批量写入，最后统一落盘
    real_report: dict = {}

    if source == "real" and realdata.available():
        n_jobs = real_jobs or realdata.DEFAULT_GRAPH_JOBS
        n_docs = extract_docs or realdata.DEFAULT_EXTRACT_DOCS
        n_docs = min(n_docs, n_jobs)
        jobs = realdata.sample_jobs(n_jobs)
        docs = [realdata.job_document(j, i) for i, j in enumerate(jobs[:n_docs])]
        # 保留求职者与流程种子文档
        keep = [d for d in load_documents()
                if d["doc_id"].startswith(_REAL_KEEP_PREFIXES) or d["doc_id"] in _REAL_KEEP_EXACT]
        docs.extend(keep)
        real_report = {"jobs_sampled": len(jobs), "extract_docs": n_docs,
                       "kept_seed_docs": [d["doc_id"] for d in keep],
                       "jsonl": str(realdata.JOBS_FILE)}
    else:
        source = "sample"
        docs = load_documents()
    if not docs:
        return {"ok": False, "error": f"语料为空：{config.DOC_DIR} / {realdata.JOBS_FILE}"}

    workers = workers or (4 if use_mapreduce else 1)
    pipeline = mapreduce.run_pipeline(docs, workers=workers,
                                      use_parallel=bool(use_mapreduce and workers > 1))
    chunks = pipeline["chunks"]

    llm = LLMClient() if use_llm else None
    extraction = extract(chunks, docs, llm)

    if reset:
        store.reset()
    for triple in extraction["triples"]:
        try:
            store.add_triple(triple)
        except ValueError:
            continue

    # 真实数据：结构化字段直接映射三元组（覆盖全部抽样职位，含未走抽取流水线的部分）
    direct_added = 0
    if source == "real":
        for i, job in enumerate(jobs):
            for triple in realdata.job_triples(job, i):
                try:
                    store.add_triple(triple)
                    direct_added += 1
                except ValueError:
                    continue
        real_report["direct_triples"] = direct_added

    align_report = None
    if run_align:
        # 真实数据下 Job 天然唯一（标题即身份），限定对齐类型防止误合并与超量计算
        only = None if source == "sample" else {"Skill", "Company", "City",
                                                "Education", "Industry"}
        align_report = align(store, only_types=only)

    # Apriori 挖掘技能关联，补充 RELATED 技能关系（创新点 3 的复用）
    apriori_report = recommend.skill_rules(store)
    related_added = 0
    for rule in apriori_report["rules"]:
        if rule["confidence"] < min_rule_conf or rule["lift"] < 1.0:
            continue
        if len(rule["antecedent"]) != 1 or len(rule["consequent"]) != 1:
            continue
        a, b = rule["antecedent"][0], rule["consequent"][0]
        ea = _find_skill(store, a)
        eb = _find_skill(store, b)
        if not ea or not eb or ea["id"] == eb["id"]:
            continue
        store.upsert_relation(ea["id"], eb["id"], "RELATED",
                              source={"doc_id": "apriori", "doc_title": "Apriori 技能关联挖掘",
                                      "chunk_index": -1,
                                      "quote": f"{a}→{b} conf={rule['confidence']}"},
                              confidence=rule["confidence"],
                              props={"support": rule["support"], "confidence": rule["confidence"],
                                     "lift": rule["lift"]},
                              weight=rule["confidence"])
        related_added += 1

    synced = {"synced": False, "reason": "未连接 Neo4j"}
    store.save()
    store.autosave = True
    if store.mirror:
        synced = store.mirror.sync_all(list(store.entities.values()),
                                       list(store.relations.values()))

    # 演示用历史行为：为每位求职者按其技能匹配写入交互，使 Item-CF 有可用矩阵
    # 真实数据重建时职位集合已变化，旧交互文件必须重置，否则推荐矩阵还是旧职位
    bootstrapped = _bootstrap_interactions(store, reset=(source == "real"))

    report = {
        "ok": True,
        "source": source,
        "real_data": real_report,
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
        "documents": len(docs),
        "doc_titles": [d["title"] for d in docs][:30],
        "mapreduce": pipeline["stats"],
        "extraction": extraction["stats"],
        "alignment": align_report,
        "graph": store.stats(),
        "apriori": {
            "transactions": apriori_report["n"],
            "frequent_itemsets": len(apriori_report["frequent"]),
            "rules": len(apriori_report["rules"]),
            "top_rules": apriori_report["rules"][:8],
            "related_relations_added": related_added,
        },
        "neo4j": synced,
        "chunks_preview": [
            {"doc_id": c["doc_id"], "title": c["title"], "score": c["score"],
             "keywords": [k["term"] for k in c["keywords"][:5]], "text": c["text"][:120]}
            for c in chunks[:10]
        ],
        "demo_interactions": bootstrapped,
        "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    REPORT_FILE.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def _find_skill(store, name: str):
    hits = store.search_entities(name, limit=5, types=["Skill"])
    for h in hits:
        if h["norm"] == name.lower().replace(" ", ""):
            return h
    return hits[0] if hits else None


def _bootstrap_interactions(store, reset: bool = False) -> int:
    """把求职者-期望职位作为初始交互；若无交互文件时执行一次。

    大规模图（数万职位）下先一次性建立 职位→技能 倒排，再按技能重合度
    为求职者生成轻量交互，整体 O(关系数 + 候选者×职位×平均技能数)。
    """
    if reset:
        recommend.save_interactions({})
    if recommend.load_interactions():
        return 0
    job_skills: dict[str, set[str]] = {}
    for r in store.relations.values():
        if r["type"] == "REQUIRE":
            obj = store.entities.get(r["object"])
            if obj and obj["type"] == "Skill":
                job_skills.setdefault(r["subject"], set()).add(obj["name"])

    data: dict[str, dict[str, float]] = {}
    for cand in [e for e in store.entities.values() if e["type"] == "Candidate"]:
        uid = cand["id"]
        data.setdefault(uid, {})
        for item in store.relations_of(cand["id"], ["EXPECT"]):
            if item["other"]["type"] == "Job":
                data[uid][item["other"]["id"]] = 1.0
        skills = {it["other"]["name"] for it in store.relations_of(cand["id"], ["HAS"])}
        if not skills:
            continue
        for job_id, jsk in job_skills.items():
            if job_id in data[uid]:
                continue
            if len(skills & jsk) >= 2:
                data[uid][job_id] = 0.5
    if not data:
        return 0
    recommend.save_interactions(data)
    return sum(len(v) for v in data.values())


def load_report() -> dict:
    if not REPORT_FILE.exists():
        return {"ok": False, "error": "尚未构建知识图谱"}
    return json.loads(REPORT_FILE.read_text(encoding="utf-8"))
