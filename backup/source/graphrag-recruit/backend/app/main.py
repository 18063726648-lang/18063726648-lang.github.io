"""FastAPI 应用入口：挂载 API 与 Vue 静态前端。"""
from __future__ import annotations

import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from . import config
from .api import router
from .build import build_knowledge_graph, load_report
from .store import get_store


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 首次启动时若图谱为空，自动构建一次，保证打开页面即可问答
    store = get_store()
    if not store.entities and config.DOC_DIR.exists():
        t0 = time.perf_counter()
        report = build_knowledge_graph(use_mapreduce=True, workers=4, reset=True,
                                       run_align=True, use_llm=False)
        print(f"[startup] 自动构建知识图谱：{report.get('graph')} "
              f"耗时 {time.perf_counter() - t0:.2f}s")
    yield


app = FastAPI(title="基于 GraphRAG 的招聘信息智能问答系统", version="1.0.0",
              description="知识图谱构建 · GraphRAG 可溯源问答 · 图谱维护 · 运营反馈",
              lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)

if config.FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(config.FRONTEND_DIR), html=True),
              name="frontend")


@app.get("/api/build/status")
def build_status():
    report = load_report()
    return {"built": report.get("ok", False), "built_at": report.get("built_at"),
            "graph": get_store().stats()}
