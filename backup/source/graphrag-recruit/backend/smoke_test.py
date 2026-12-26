"""端到端冒烟测试：构建 → 问答 → 推荐 → 图谱维护 → 加速比。

运行：python smoke_test.py

说明：本测试使用独立状态目录 data/state_smoke（通过 GRAPH_STATE_DIR 环境变量
在导入 app 之前设置），构建与 CRUD 测试不会污染 data/state 下的正式图谱。
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

# 必须在导入 app.* 之前设置，config 在首次导入时确定 STATE_DIR
os.environ["GRAPH_STATE_DIR"] = str(Path(__file__).parent / "data" / "state_smoke")

from app.build import build_knowledge_graph
from app.mapreduce import benchmark
from app.qa import get_qa
from app.recommend import recommend
from app.store import get_store
from app.textproc import load_documents

PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        PASS.append(name)
        print(f"[PASS] {name} {detail}")
    else:
        FAIL.append(name)
        print(f"[FAIL] {name} {detail}")


def main() -> int:
    t0 = time.perf_counter()
    report = build_knowledge_graph(use_mapreduce=True, workers=2, reset=True,
                                   run_align=True, use_llm=False)
    check("知识图谱构建", report.get("ok") and report["graph"]["entities"] >= 60,
          f"实体 {report['graph']['entities']} / 关系 {report['graph']['relations']}")
    check("MapReduce 分块", report["mapreduce"]["chunks"] >= report["documents"],
          f"文档 {report['documents']} → 文本块 {report['mapreduce']['chunks']}")
    check("K-Means 实体对齐", report["alignment"] is not None,
          f"合并 {report['alignment']['merged']} 个重复实体")
    check("Apriori 关联规则", report["apriori"]["rules"] > 0,
          f"规则 {report['apriori']['rules']} 条，新增关联 {report['apriori']['related_relations_added']}")

    qa = get_qa()
    questions = [
        "星辰科技有限公司发布了哪些职位？",
        "Java后端开发工程师需要掌握哪些技能？",
        "Java后端开发工程师的薪资是多少？",
        "数据分析师的招聘流程是什么？",
        "云启数据科技有限公司适用什么招聘规范？",
        "张伟具备哪些技能？",
        "知识图谱里一共有多少个职位？",
    ]
    answers = {}
    for q in questions:
        res = qa.answer(q)
        answers[q] = res
        check(f"问答：{q[:18]}", not res["rejected"] and bool(res["answer"]),
              f"意图={res['intent_label']} 置信度={res['confidence']} "
              f"证据={len(res['evidence'])} 引用={res['citations']['cited']}")
        if not res["rejected"]:
            check(f"  溯源：{q[:14]}", res["citations"]["invalid"] == [],
                  f"非法引用 {res['citations']['invalid']}")
            check(f"  数值校验：{q[:14]}", res["unverified_numbers"] == [],
                  f"未验证数字 {res['unverified_numbers']}")

    reject = qa.answer("量子计算机的低温制冷原理是什么？")
    check("低置信拒答", reject["rejected"], reject.get("reject_reason", ""))

    store = get_store()
    candidates = [e for e in store.entities.values() if e["type"] == "Candidate"]
    check("求职者实体", len(candidates) >= 3, f"{len(candidates)} 人")
    if candidates:
        rec = recommend(store, candidates[0]["id"], top_k=5)
        check("个性化推荐", bool(rec["items"]),
              f"策略={rec['strategy']} 推荐 {len(rec['items'])} 个，"
              f"首项={rec['items'][0]['name'] if rec['items'] else '-'}")

    # 图谱维护 CRUD
    temp = store.upsert_entity("测试技能实体", "Skill", {"note": "smoke"}, ["测试别名"],
                               source={"doc_id": "smoke", "chunk_index": -1, "quote": "test"})
    job = next((e for e in store.entities.values() if e["type"] == "Job"), None)
    rel = store.upsert_relation(job["id"], temp["id"], "REQUIRE",
                                source={"doc_id": "smoke", "chunk_index": -1, "quote": "test"})
    updated = store.update_entity(temp["id"], {"props": {"note": "updated"}})
    check("实体/关系增改", updated["props"]["note"] == "updated" and rel["type"] == "REQUIRE")
    removed = store.delete_entity(temp["id"])
    check("实体级联删除", removed >= 2 and temp["id"] not in store.entities,
          f"删除节点与 {removed - 1} 条关系")

    conflicts = store.conflicts()
    check("冲突检测", isinstance(conflicts, dict) and "total" in conflicts,
          f"检测项 {conflicts['total']}")

    docs = load_documents()
    bench = benchmark(docs, workers=4, copies=20, chunk_repeat=4)
    check("MapReduce 加速比", bench["speedup"] > 0,
          f"串行 {bench['serial_seconds']}s / 并行计算 {bench['parallel_compute_seconds']}s "
          f"= {bench['speedup']}x（{bench['docs']} 文档、{bench['chunks']} 块，"
          f"启动开销 {bench['startup_seconds']}s）")

    print("\n" + "=" * 60)
    print(f"通过 {len(PASS)} 项，失败 {len(FAIL)} 项，总耗时 {time.perf_counter() - t0:.1f}s")
    if FAIL:
        print("失败项：" + "、".join(FAIL))
    print("=" * 60)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
