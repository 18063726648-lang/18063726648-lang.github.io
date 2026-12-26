"""真实数据构建后的问答链路验证：直接进程内调用 QAService，不依赖服务。"""
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"C:\Users\郭家豪\Documents\Trae-CN\temp_20261024_01\graphrag-recruit\backend")

from app.build import load_report           # noqa: E402
from app.qa import get_qa                   # noqa: E402
from app.store import get_store             # noqa: E402

report = load_report()
print("=== 构建报告 ===")
print("source:", report.get("source"), "| 耗时:", report.get("elapsed_seconds"), "s")
print("graph:", {k: report["graph"][k] for k in ("entities", "relations", "documents")})
print("real_data:", report.get("real_data"))
print("extraction:", report.get("extraction"))
print("alignment:", {k: report["alignment"][k] for k in ("before", "after", "merged")}
      if report.get("alignment") else None)
print("apriori:", {k: report["apriori"][k] for k in
                   ("transactions", "frequent_itemsets", "rules")})

store = get_store()
print("\n实体类型分布:", store.stats()["entity_types"])
print("关系类型分布:", store.stats()["relation_types"])

qa = get_qa()
questions = [
    ("北京的Java开发工程师职位一般要求哪些技能？", "skill"),
    ("数据分析师的薪资范围是多少？", "salary"),
    ("机器学习相关岗位要求什么学历？", "other"),
    ("张伟适合什么职位？", "recommend"),
    ("招聘流程有哪些环节？", "process"),
    ("图谱里现在一共有多少个职位？", "stat"),
    ("量子计算岗位的任职要求是什么？", "reject-expected"),
]
print("\n=== 问答验证 ===")
for q, kind in questions:
    t0 = time.perf_counter()
    r = qa.answer(q, "real_test")
    dt = (time.perf_counter() - t0) * 1000
    ans = r["answer"].replace("\n", " ")[:150]
    print(f"\nQ: {q}")
    print(f"  intent={r['intent']} conf={r['confidence']} latency={dt:.0f}ms "
          f"evidence={len(r.get('evidence', []))} cited={r.get('citations', {}).get('cited')}")
    print(f"  A: {ans}")
    if kind == "reject-expected":
        print("  >>> 期望拒答：", "PASS" if r.get("rejected") else "FAIL(未拒答)")
