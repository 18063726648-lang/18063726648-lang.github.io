"""MapReduce 并行文档处理（本地 multiprocessing 实现）。

阶段划分与 Hadoop 作业保持一致：
  Map-1      : 每篇文档 -> 文本块 + 分词结果（doc_id, chunk, tokens）
  Shuffle/Reduce-1 : 按词聚合文档频次 df，计算全局 IDF
  Map-2      : 每个文本块 -> TF-IDF 关键词与块评分
  Reduce-2   : 汇总、按评分排序，输出标准化的 ChunkRecord

同时提供 `hadoop/mapper.py`、`hadoop/reducer.py` 作为真实 Hadoop Streaming 形态的作业脚本。
Windows 下使用 spawn 启动子进程，所有 worker 函数均为模块级函数以保证可序列化。
"""
from __future__ import annotations

import math
import re
import time
from collections import Counter
from dataclasses import dataclass, asdict
from multiprocessing import Pool
from typing import Iterable

from . import config
from .textproc import split_chunks, tokenize

_IDF: dict = {}
# 纯数字 token（如 "777600000"、"720"）无语义价值，不计入词频与关键词
_NUMERIC = re.compile(r"^\d+(?:\.\d+)?$")


def _init_worker(idf: dict) -> None:
    global _IDF
    _IDF = idf


def map_score_with_idf(payload: tuple[dict, dict]) -> dict:
    """Mapper-2（并行版）：(文本块, IDF) -> 关键词与评分。"""
    global _IDF
    rec, idf = payload
    _IDF = idf
    return map_score(rec)


def map_document(doc: dict) -> dict:
    """Mapper-1：文档 -> (doc_id, [chunk 及分词])。"""
    chunks = split_chunks(doc["text"])
    records = []
    for idx, chunk in enumerate(chunks):
        toks = [t for t in tokenize(chunk) if not _NUMERIC.fullmatch(t)]
        records.append({
            "doc_id": doc["doc_id"],
            "title": doc["title"],
            "chunk_index": idx,
            "text": chunk,
            "tokens": toks,
            "term_set": sorted(set(toks)),
            "char_len": len(chunk),
        })
    return {"doc_id": doc["doc_id"], "records": records}


def reduce_df(mapped: Iterable[dict]) -> dict:
    """Reducer-1：聚合词文档频次，输出 {term: df}、总块数。"""
    df: Counter = Counter()
    n_chunks = 0
    for item in mapped:
        for rec in item["records"]:
            n_chunks += 1
            for term in rec["term_set"]:
                df[term] += 1
    return {"df": dict(df), "n_chunks": n_chunks}


def compute_idf(df: dict, n_chunks: int) -> dict:
    return {t: math.log((n_chunks + 1) / (c + 1)) + 1.0 for t, c in df.items()}


def map_score(rec: dict) -> dict:
    """Mapper-2：文本块 -> 关键词与评分（依赖全局 IDF）。"""
    counter = Counter(rec["tokens"])
    total = max(1, len(rec["tokens"]))
    vec = {t: (c / total) * _IDF.get(t, math.log(len(_IDF) + 1) + 1.0)
           for t, c in counter.items()}
    kws = sorted(vec.items(), key=lambda x: -x[1])[:config.TOP_KEYWORDS]
    score = round(sum(v for _, v in kws) / math.sqrt(total), 4) if kws else 0.0
    out = {k: v for k, v in rec.items() if k not in ("tokens", "term_set")}
    out["keywords"] = [{"term": t, "weight": round(w, 4)} for t, w in kws]
    out["score"] = score
    return out


@dataclass
class ChunkRecord:
    """统一的文本块记录，图谱构建流水线的输入。"""
    doc_id: str
    title: str
    chunk_index: int
    text: str
    char_len: int
    keywords: list
    score: float

    def to_dict(self) -> dict:
        return asdict(self)


def _serial_map(docs: list[dict]) -> list[dict]:
    return [map_document(d) for d in docs]


def _serial_map_score(records: list[dict], idf: dict) -> list[dict]:
    global _IDF
    _IDF = idf
    return [map_score(r) for r in records]


def _noop(x):
    return x


def _parallel_stage(pool, docs: list[dict]) -> tuple[list[dict], dict, float, float]:
    """在已有进程池上执行两阶段 MapReduce，返回 (结果, idf, 阶段耗时1, 阶段耗时2)。"""
    t0 = time.perf_counter()
    mapped = pool.map(map_document, docs, chunksize=1)
    t_map1 = time.perf_counter() - t0
    reduced = reduce_df(mapped)
    idf = compute_idf(reduced["df"], reduced["n_chunks"])
    t1 = time.perf_counter()
    records = [r for item in mapped for r in item["records"]]
    scored = pool.map(map_score_with_idf, [(r, idf) for r in records], chunksize=8)
    t_map2 = time.perf_counter() - t1
    return scored, idf, t_map1, t_map2


def run_pipeline(docs: list[dict], workers: int | None = None,
                 use_parallel: bool = True) -> dict:
    """执行完整两阶段 MapReduce，返回 {chunks, idf, stats}。"""
    t0 = time.perf_counter()
    workers = workers or 1
    if use_parallel and workers > 1 and len(docs) >= 2:
        # 单进程池复用两个阶段，减少 Windows spawn 启动开销
        with Pool(processes=workers) as pool:
            scored, idf, t_map1, t_map2 = _parallel_stage(pool, docs)
        mode = "parallel"
    else:
        mapped = _serial_map(docs)
        t_map1 = time.perf_counter() - t0
        t1 = time.perf_counter()
        reduced = reduce_df(mapped)
        idf = compute_idf(reduced["df"], reduced["n_chunks"])
        records = [r for item in mapped for r in item["records"]]
        scored = _serial_map_score(records, idf)
        t_map2 = time.perf_counter() - t1
        mode = "serial"

    total = time.perf_counter() - t0
    scored.sort(key=lambda x: -x["score"])
    stats = {
        "mode": mode,
        "workers": workers,
        "docs": len(docs),
        "chunks": len(scored),
        "vocab": len(idf),
        "map_stage_seconds": round(t_map1, 4),
        "score_stage_seconds": round(t_map2, 4),
        "total_seconds": round(total, 4),
    }
    return {"chunks": scored, "idf": idf, "stats": stats}


def benchmark(docs: list[dict], workers: int = 4, copies: int = 10,
              chunk_repeat: int = 1) -> dict:
    """加速比实验：同一份语料复制 copies 份，比较串行与并行的计算阶段耗时。

    进程池启动开销单独计量（startup_seconds），speedup 仅比较计算阶段，
    speedup_total 为含启动开销的端到端加速比（小语料时通常 < 1，属正常现象）。
    """
    workload = []
    for i in range(copies):
        for d in docs:
            text = d["text"]
            if chunk_repeat > 1:
                text = (text + "\n") * chunk_repeat
            workload.append({**d, "doc_id": f"{d['doc_id']}__c{i}", "text": text})

    serial = run_pipeline(workload, workers=1, use_parallel=False)
    ts = serial["stats"]["total_seconds"]

    with Pool(processes=workers) as pool:
        t_start = time.perf_counter()
        pool.map(_noop, range(workers))          # 预热：触发 worker 导入 jieba 等依赖
        startup = time.perf_counter() - t_start
        t0 = time.perf_counter()
        scored, idf, t_map1, t_map2 = _parallel_stage(pool, workload)
        parallel_compute = time.perf_counter() - t0

    speedup = round(ts / parallel_compute, 3) if parallel_compute else 0.0
    total_parallel = round(startup + parallel_compute, 4)
    return {
        "docs": len(workload),
        "chunks": len(scored),
        "workers": workers,
        "serial_seconds": ts,
        "parallel_compute_seconds": round(parallel_compute, 4),
        "startup_seconds": round(startup, 4),
        "parallel_total_seconds": total_parallel,
        "speedup": speedup,
        "speedup_total": round(ts / total_parallel, 3) if total_parallel else 0.0,
        "note": "speedup 为计算阶段加速比；speedup_total 含 Windows 进程池启动开销，"
                "小语料下启动开销占主导，语料规模增大后加速比上升。",
        "serial_stats": serial["stats"],
        "parallel_stats": {"map_stage_seconds": round(t_map1, 4),
                           "score_stage_seconds": round(t_map2, 4),
                           "chunks": len(scored), "vocab": len(idf)},
    }
