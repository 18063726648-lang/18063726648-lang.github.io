"""运营反馈与日志：问答日志、点赞/纠错、错例回流、统计看板。"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from collections import Counter, deque
from pathlib import Path

from . import config

LOCK = threading.RLock()
LOG_FILE = config.LOG_DIR / "qa_log.jsonl"
FEEDBACK_FILE = config.LOG_DIR / "feedback.json"
MAX_LOG = 2000
# 日志文件体积轮转：超过 5MB 时仅保留尾部 1MB（首行可能不完整，丢弃）
MAX_LOG_BYTES = 5 * 1024 * 1024
KEEP_LOG_BYTES = 1 * 1024 * 1024
QUESTION_CHAR = re.compile(r"[A-Za-z0-9\u4e00-\u9fff]")


def is_meaningful_question(text: str) -> bool:
    """至少包含一个汉字、字母或数字，避免纯符号输入污染问答日志。"""
    return bool(QUESTION_CHAR.search(text or ""))


def _rotate_log() -> None:
    if LOG_FILE.stat().st_size <= MAX_LOG_BYTES:
        return
    tail = LOG_FILE.read_bytes()[-KEEP_LOG_BYTES:]
    lines = tail.decode("utf-8", errors="ignore").splitlines()
    if lines:
        lines = lines[1:]                    # 丢弃可能截断的首行
    LOG_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def log_qa(record: dict) -> dict:
    """写入问答日志，返回带 log_id 的记录。"""
    record = {**record, "log_id": f"q_{uuid.uuid4().hex[:10]}",
              "ts": time.time()}
    with LOCK:
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        # 体积守卫：超过 5MB 时截断保留尾部 1MB（_rotate_log 会丢弃首行防截断）
        if LOG_FILE.stat().st_size > MAX_LOG_BYTES:
            _rotate_log()
        # 行数守卫：超过 MAX_LOG 行时仅保留尾部 MAX_LOG（deque 截断 O(1) 内存开销）
        else:
            dq: deque[str] = deque(maxlen=MAX_LOG)
            with LOG_FILE.open("r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        dq.append(line.rstrip("\n"))
            if len(dq) >= MAX_LOG:
                LOG_FILE.write_text("\n".join(dq) + "\n", encoding="utf-8")
    return record


def _read_feedback() -> list[dict]:
    if not FEEDBACK_FILE.exists():
        return []
    try:
        return json.loads(FEEDBACK_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def _write_feedback(items: list[dict]) -> None:
    FEEDBACK_FILE.write_text(json.dumps(items[-MAX_LOG:], ensure_ascii=False),
                             encoding="utf-8")


def read_logs(limit: int = 50, only_rejected: bool = False) -> list[dict]:
    if not LOG_FILE.exists():
        return []
    records = []
    for line in LOG_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not is_meaningful_question(str(item.get("question") or "")):
            continue
        if only_rejected and not item.get("rejected"):
            continue
        records.append(item)
    return list(reversed(records))[:limit]


def add_feedback(log_id: str, rating: str, comment: str = "",
                 corrected_answer: str = "", user_id: str = "anonymous") -> dict:
    with LOCK:
        items = _read_feedback()
        target = None
        for log in read_logs(limit=MAX_LOG):
            if log.get("log_id") == log_id:
                target = log
                break
        item = {
            "feedback_id": f"f_{uuid.uuid4().hex[:8]}",
            "log_id": log_id,
            "rating": rating,                      # like / dislike
            "comment": comment,
            "corrected_answer": corrected_answer,
            "question": (target or {}).get("question", ""),
            "answer": (target or {}).get("answer", ""),
            "user_id": user_id,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        items.append(item)
        _write_feedback(items)
    return item


def wrong_cases(limit: int = 50) -> list[dict]:
    """错例回流：点踩、带纠错答案、或低置信拒答的记录。"""
    feedback = _read_feedback()
    disliked = {f["log_id"]: f for f in feedback if f["rating"] == "dislike"}
    cases = []
    for log in read_logs(limit=MAX_LOG):
        if log.get("log_id") in disliked or log.get("rejected"):
            fb = disliked.get(log.get("log_id"), {})
            cases.append({
                "log_id": log.get("log_id"),
                "question": log.get("question"),
                "answer": log.get("answer"),
                "rejected": log.get("rejected", False),
                "reject_reason": log.get("reject_reason", ""),
                "confidence": log.get("confidence"),
                "comment": fb.get("comment", ""),
                "corrected_answer": fb.get("corrected_answer", ""),
                "created_at": log.get("created_at"),
            })
        if len(cases) >= limit:
            break
    return cases


def stats() -> dict:
    logs = read_logs(limit=MAX_LOG)
    feedback = _read_feedback()
    total = len(logs)
    rejected = sum(1 for x in logs if x.get("rejected"))
    likes = sum(1 for f in feedback if f["rating"] == "like")
    dislikes = sum(1 for f in feedback if f["rating"] == "dislike")
    intents = Counter(x.get("intent_label", "未知") for x in logs)
    latencies = [x.get("latency_ms", 0) for x in logs if x.get("latency_ms")]
    citations = [x.get("confidence", 0) for x in logs if not x.get("rejected")]
    top_questions = Counter(x.get("question", "") for x in logs).most_common(8)
    recent = logs[:10]
    return {
        "total_qa": total,
        "rejected": rejected,
        "reject_rate": round(rejected / total, 3) if total else 0.0,
        "avg_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else 0.0,
        "avg_confidence": round(sum(citations) / len(citations), 3) if citations else 0.0,
        "likes": likes,
        "dislikes": dislikes,
        "like_rate": round(likes / (likes + dislikes), 3) if (likes + dislikes) else 0.0,
        "intent_distribution": dict(intents),
        "top_questions": [{"question": q, "count": c} for q, c in top_questions],
        "recent": recent,
        "wrong_case_count": len(wrong_cases(limit=MAX_LOG)),
    }
