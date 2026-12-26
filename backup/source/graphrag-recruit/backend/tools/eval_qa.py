"""问答链路量化评测：意图识别准确率 / 可答问题应答率 / 拒答正确率 / 溯源合法率 / 答案命中率。

评测集为数据驱动生成：从当前图谱中选取带有相应关系的真实实体构造问题，
避免与具体数据集耦合；另含 5 道超纲问题检验低置信拒答。

另设约 20 题"答案级标注集"：每题带 expected 要点列表（取自图谱真实关系，
相当于标注真值），答案命中率 = 答案文本命中要点的比例，用于衡量答案内容质量
而非仅"是否作答"。

运行：python tools/eval_qa.py
报告输出：data/logs/eval_report.json
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config           # noqa: E402
from app.qa import get_qa        # noqa: E402
from app.store import get_store  # noqa: E402

# 超纲问题：期望一律拒答
REJECT_QUESTIONS = [
    "量子计算机的低温制冷原理是什么？",
    "红烧肉怎么做才好吃？",
    "拿破仑在哪一年加冕称帝？",
    "马拉松世界纪录是多少公里？",
    "如何给自行车更换轮胎？",
]

PROCESS_QUESTIONS = [
    "招聘流程有哪些环节？",
    "面试之前一般要经过哪些步骤？",
    "从投递简历到入职的流程是什么？",
    "技术面试后面还有什么环节？",
]

STAT_QUESTIONS = [
    "图谱里现在一共有多少个职位？",
    "知识图谱中一共有多少家企业？",
    "图谱里都有哪些类型的实体？",
    "目前图谱的整体规模是多少？",
]


def _jobs_with(store, rtype: str, n: int) -> list[dict]:
    """选取带有指定出边关系的职位实体，按关联数降序后均匀取样。"""
    cand = []
    for e in store.entities.values():
        if e["type"] != "Job":
            continue
        cnt = sum(1 for item in store.relations_of(e["id"])
                  if item["relation"]["type"] == rtype and item["direction"] == "out")
        if cnt:
            cand.append((e, cnt))
    cand.sort(key=lambda x: -x[1])
    step = max(1, len(cand) // n)
    return [e for e, _ in cand[::step][:n]]


def _companies_with_jobs(store, n: int) -> list[dict]:
    cand = []
    for e in store.entities.values():
        if e["type"] != "Company":
            continue
        cnt = sum(1 for item in store.relations_of(e["id"])
                  if item["relation"]["type"] == "PUBLISH" and item["direction"] == "out")
        if cnt:
            cand.append((e, cnt))
    cand.sort(key=lambda x: -x[1])
    step = max(1, len(cand) // n)
    return [e for e, _ in cand[::step][:n]]


def build_cases(store) -> list[dict]:
    cases: list[dict] = []
    for job in _jobs_with(store, "REQUIRE", 5):
        cases.append({"q": f"{job['name']}需要掌握哪些技能？",
                      "expect_intent": "skill", "should_answer": True,
                      "category": "skill"})
    for job in _jobs_with(store, "OFFER", 5):
        cases.append({"q": f"{job['name']}的薪资是多少？",
                      "expect_intent": "salary", "should_answer": True,
                      "category": "salary"})
    for job in _jobs_with(store, "NEED_EDU", 4):
        cases.append({"q": f"{job['name']}要求什么学历？",
                      "expect_intent": None, "should_answer": True,
                      "category": "education"})
    for comp in _companies_with_jobs(store, 4):
        cases.append({"q": f"{comp['name']}是一家什么公司？请介绍一下",
                      "expect_intent": "company", "should_answer": True,
                      "category": "company"})
    candidates = [e for e in store.entities.values() if e["type"] == "Candidate"]
    for c in candidates[:4]:
        cases.append({"q": f"{c['name']}适合投什么职位？",
                      "expect_intent": "recommend", "should_answer": True,
                      "category": "recommend"})
    for q in PROCESS_QUESTIONS:
        cases.append({"q": q, "expect_intent": "process", "should_answer": True,
                      "category": "process"})
    for q in STAT_QUESTIONS:
        cases.append({"q": q, "expect_intent": "stat", "should_answer": True,
                      "category": "stat"})
    for q in REJECT_QUESTIONS:
        cases.append({"q": q, "expect_intent": None, "should_answer": False,
                      "category": "reject"})
    return cases


def _rel_names(store, ent: dict, rtype: str, n: int = 3) -> list[str]:
    """实体指定出边关系的对端名称（作为人工标注要点真值）。"""
    return [it["other"]["name"] for it in store.relations_of(ent["id"])
            if it["relation"]["type"] == rtype and it["direction"] == "out"][:n]


def build_annotated_cases(store) -> list[dict]:
    """答案级标注集约 20 题：expected 为答案必须覆盖的要点（实体名/薪资区间/数字）。

    覆盖：技能/薪资/企业要点、双实体对比、流程要点、推荐、统计数字、多轮指代。"""
    cases: list[dict] = []
    for job in _jobs_with(store, "REQUIRE", 4):
        cases.append({"q": f"{job['name']}需要掌握哪些技能？",
                      "expected": _rel_names(store, job, "REQUIRE", 3),
                      "category": "anno_skill"})
    for job in _jobs_with(store, "OFFER", 4):
        cases.append({"q": f"{job['name']}的薪资待遇怎么样？",
                      "expected": _rel_names(store, job, "OFFER", 1),
                      "category": "anno_salary"})
    for comp in _companies_with_jobs(store, 4):
        expected = _rel_names(store, comp, "BELONG", 1) + _rel_names(store, comp, "LOCATED", 1)
        scale = comp.get("props", {}).get("scale")
        if scale:
            expected.append(str(scale))
        cases.append({"q": f"{comp['name']}是一家什么公司？",
                      "expected": expected[:2], "category": "anno_company"})
    pair = _jobs_with(store, "OFFER", 2)
    if len(pair) >= 2:
        cases.append({"q": f"{pair[0]['name']}和{pair[1]['name']}哪个薪资更高？",
                      "expected": [pair[0]["name"], pair[1]["name"]],
                      "category": "anno_compare"})
        cases.append({"q": f"对比一下{pair[0]['name']}与{pair[1]['name']}",
                      "expected": [pair[0]["name"], pair[1]["name"]],
                      "category": "anno_compare"})
    cases.append({"q": "招聘流程一般先经过哪些环节？",
                  "expected": ["简历筛选", "笔试"], "category": "anno_process"})
    cases.append({"q": "面试之前有哪些步骤？",
                  "expected": ["简历筛选"], "category": "anno_process"})
    candidates = [e for e in store.entities.values() if e["type"] == "Candidate"]
    for c in candidates[:2]:
        cases.append({"q": f"{c['name']}适合投什么职位？",
                      "expected": [c["name"]], "category": "anno_recommend"})
    job_count = sum(1 for e in store.entities.values() if e["type"] == "Job")
    cases.append({"q": "图谱中一共有多少个职位？",
                  "expected": [str(job_count)], "category": "anno_stat"})
    if pair:
        cases.append({"q": "那它的薪资呢？", "pre_q": f"{pair[0]['name']}需要掌握哪些技能？",
                      "expected": _rel_names(store, pair[0], "OFFER", 1),
                      "category": "anno_multiturn"})
    return [c for c in cases if c.get("expected")]


def main() -> int:
    store = get_store()
    qa = get_qa()
    cases = build_cases(store)
    annotated = build_annotated_cases(store)
    all_cases = cases + annotated
    print(f"图谱规模：{len(store.entities)} 实体 / {len(store.relations)} 关系")
    print(f"评测题目：{len(cases)} 道基础 + {len(annotated)} 道标注\n")
    # 预热：建立推荐缓存（职位技能表 / Apriori 规则），避免冷启动计入时延
    qa.answer("图谱里现在一共有多少个职位？", user_id="eval-warmup")
    cands = [e for e in store.entities.values() if e["type"] == "Candidate"]
    if cands:
        qa.answer(f"{cands[0]['name']}适合投什么职位？", user_id="eval-warmup")

    results = []
    for idx, case in enumerate(all_cases):
        if case.get("pre_q"):
            # 多轮场景：先问前置问题建立上下文，再问指代问题（同一 user_id）
            qa.answer(case["pre_q"], user_id=f"eval-mt-{idx}")
            t0 = time.perf_counter()
            r = qa.answer(case["q"], user_id=f"eval-mt-{idx}")
        else:
            t0 = time.perf_counter()
            r = qa.answer(case["q"], user_id="eval")
        latency = (time.perf_counter() - t0) * 1000
        expected = case.get("expected") or []
        hits = sum(1 for k in expected if k in r["answer"])
        hit_rate = round(hits / len(expected), 3) if expected else None
        results.append({
            **case,
            "intent": r["intent"],
            "rejected": r["rejected"],
            "confidence": r["confidence"],
            "latency_ms": round(latency, 1),
            "citation_invalid": r["citations"]["invalid"],
            "unverified_numbers": r.get("unverified_numbers", []),
            "hit_rate": hit_rate,
            "answer": r["answer"][:120],
        })
        mark = []
        if case.get("expect_intent"):
            mark.append("意图✓" if r["intent"] == case["expect_intent"]
                        else f"意图✗({r['intent']})")
        if "should_answer" in case:
            if case["should_answer"]:
                mark.append("应答✓" if not r["rejected"] else "应答✗(被拒)")
            else:
                mark.append("拒答✓" if r["rejected"] else "拒答✗(未拒)")
        if expected:
            mark.append(f"命中{hits}/{len(expected)}")
        print(f"[{case['category']:<8}] {case['q'][:26]:<28} {' '.join(mark)}")

    with_intent = [r for r in results if r.get("expect_intent")]
    answerable = [r for r in results if r.get("should_answer") is True]
    rejects = [r for r in results if r.get("should_answer") is False]
    answered = [r for r in answerable if not r["rejected"]]
    anno = [r for r in results if r.get("hit_rate") is not None]

    metrics = {
        "total": len(results),
        "intent_accuracy": round(
            sum(1 for r in with_intent if r["intent"] == r["expect_intent"])
            / max(1, len(with_intent)), 3),
        "answer_rate": round(
            len(answered) / max(1, len(answerable)), 3),
        "reject_accuracy": round(
            sum(1 for r in rejects if r["rejected"]) / max(1, len(rejects)), 3),
        "citation_valid_rate": round(
            sum(1 for r in answered if not r["citation_invalid"])
            / max(1, len(answered)), 3),
        "number_valid_rate": round(
            sum(1 for r in answered if not r["unverified_numbers"])
            / max(1, len(answered)), 3),
        "avg_confidence": round(
            sum(r["confidence"] for r in answered) / max(1, len(answered)), 3),
        "answer_hit_rate": round(
            sum(r["hit_rate"] for r in anno) / max(1, len(anno)), 3),
        "avg_latency_ms": round(
            sum(r["latency_ms"] for r in results) / max(1, len(results)), 1),
        "by_category": {},
    }
    for cat in sorted({r["category"] for r in results}):
        group = [r for r in results if r["category"] == cat]
        if cat == "reject":
            ok = sum(1 for r in group if r["rejected"])
        else:
            ok = sum(1 for r in group if not r["rejected"])
        metrics["by_category"][cat] = {"n": len(group), "correct": ok,
                                       "rate": round(ok / len(group), 3)}

    print("\n===== 评测指标 =====")
    for k, v in metrics.items():
        if k != "by_category":
            print(f"  {k}: {v}")
    print("  by_category:", json.dumps(metrics["by_category"], ensure_ascii=False))

    report = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
              "graph": {"entities": len(store.entities),
                        "relations": len(store.relations)},
              "metrics": metrics, "cases": results}
    out = config.LOG_DIR / "eval_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n报告已写入 {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
