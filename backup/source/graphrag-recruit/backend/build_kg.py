"""一键构建知识图谱（命令行入口）。

用法：
    python build_kg.py                    # 默认种子语料 + MapReduce 4 进程并行
    python build_kg.py --serial           # 串行执行，便于对比加速比
    python build_kg.py --workers 8 --no-align
    python build_kg.py --source real      # 真实招聘大数据（水塘抽样 8000 条）
    python build_kg.py --source real --real-jobs 20000 --extract-docs 5000
"""
from __future__ import annotations

import argparse
import json
import sys

from app.build import build_knowledge_graph


def main() -> int:
    parser = argparse.ArgumentParser(description="构建招聘领域知识图谱")
    parser.add_argument("--serial", action="store_true", help="串行处理（不使用进程池）")
    parser.add_argument("--workers", type=int, default=4, help="并行进程数")
    parser.add_argument("--no-align", action="store_true", help="跳过 K-Means 实体对齐")
    parser.add_argument("--use-llm", action="store_true", help="启用 Qwen 少样本抽取（需 API Key）")
    parser.add_argument("--keep", action="store_true", help="保留已有图谱（增量更新）")
    parser.add_argument("--source", choices=["sample", "real"], default="sample",
                        help="语料来源：sample=种子语料，real=真实招聘大数据")
    parser.add_argument("--real-jobs", type=int, default=0, help="真实数据抽样职位数（0=默认）")
    parser.add_argument("--extract-docs", type=int, default=0, help="走抽取流水线的文档数（0=默认）")
    args = parser.parse_args()

    report = build_knowledge_graph(
        use_mapreduce=not args.serial,
        workers=1 if args.serial else args.workers,
        reset=not args.keep,
        run_align=not args.no_align,
        use_llm=args.use_llm,
        source=args.source,
        real_jobs=args.real_jobs,
        extract_docs=args.extract_docs,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
