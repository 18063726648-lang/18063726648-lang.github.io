"""全局配置：路径、Neo4j 连接、Qwen 连接、算法阈值。"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent          # backend/
PROJECT_DIR = BASE_DIR.parent                              # graphrag-recruit/
DATA_DIR = BASE_DIR / "data"
DOC_DIR = DATA_DIR / "sample_docs"
# 状态目录支持环境变量覆盖：冒烟测试等场景可指向独立目录，避免污染真实图谱
STATE_DIR = Path(os.getenv("GRAPH_STATE_DIR", str(DATA_DIR / "state")))
LOG_DIR = DATA_DIR / "logs"
FRONTEND_DIR = PROJECT_DIR / "frontend"

for _d in (DATA_DIR, DOC_DIR, STATE_DIR, LOG_DIR):
    _d.mkdir(parents=True, exist_ok=True)

STATE_FILE = STATE_DIR / "graph_state.json"

# ---------- Neo4j ----------
NEO4J_URI = os.getenv("NEO4J_URI", "bolt://127.0.0.1:7687")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "neo4j")
NEO4J_ENABLED = os.getenv("NEO4J_ENABLED", "auto")   # auto / on / off
NEO4J_TIMEOUT = float(os.getenv("NEO4J_TIMEOUT", "2.0"))

# ---------- 通义千问（DashScope OpenAI 兼容模式） ----------
DASHSCOPE_API_KEY = os.getenv("DASHSCOPE_API_KEY", "").strip()
QWEN_BASE_URL = os.getenv(
    "QWEN_BASE_URL",
    "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
)
QWEN_MODEL = os.getenv("QWEN_MODEL", "qwen-plus")
QWEN_TIMEOUT = float(os.getenv("QWEN_TIMEOUT", "30"))

# ---------- 文本处理 / 图谱构建 ----------
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "200"))       # 目标字符数
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "40"))
TOP_KEYWORDS = 8

# ---------- 实体对齐 ----------
ALIGN_SIM_THRESHOLD = float(os.getenv("ALIGN_SIM_THRESHOLD", "0.72"))
ALIGN_MIN_CLUSTER = 1

# ---------- 问答 ----------
EVIDENCE_BUDGET = int(os.getenv("EVIDENCE_BUDGET", "10"))
PATH_MAX_HOPS = int(os.getenv("PATH_MAX_HOPS", "3"))
ANSWER_MIN_CONFIDENCE = float(os.getenv("ANSWER_MIN_CONFIDENCE", "0.28"))

# ---------- 服务 ----------
HOST = os.getenv("APP_HOST", "127.0.0.1")
PORT = int(os.getenv("APP_PORT", "8000"))
