"""FastAPI 接口层：图谱构建、问答、图谱维护、运营看板、推荐。"""
from __future__ import annotations

import re
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from . import config, mapreduce, ops, realdata, recommend
from .build import build_knowledge_graph, load_report
from .llm import LLMClient
from .ontology import ENTITY_TYPES, ontology_schema
from .qa import get_qa
from .store import get_store
from .textproc import load_documents

router = APIRouter(prefix="/api")


# ----------------------------- 请求模型 -----------------------------
class BuildRequest(BaseModel):
    use_mapreduce: bool = True
    workers: int = Field(default=4, ge=1, le=16)
    use_llm: bool = False
    reset: bool = True
    run_align: bool = True
    source: str = Field(default="sample", pattern="^(sample|real)$")
    real_jobs: int = Field(default=0, ge=0, le=100000)     # 0 = 用默认抽样数
    extract_docs: int = Field(default=0, ge=0, le=20000)


class QARequest(BaseModel):
    question: str
    user_id: str = "anonymous"


class EntityCreate(BaseModel):
    name: str
    type: str
    props: dict = Field(default_factory=dict)
    aliases: list[str] = Field(default_factory=list)


class EntityUpdate(BaseModel):
    name: str | None = None
    type: str | None = None
    props: dict | None = None
    aliases: list[str] | None = None


class RelationCreate(BaseModel):
    subject_id: str
    object_id: str
    type: str
    props: dict = Field(default_factory=dict)
    weight: float | None = None


class RelationUpdate(BaseModel):
    type: str | None = None
    props: dict | None = None
    weight: float | None = None


class FeedbackRequest(BaseModel):
    log_id: str
    rating: str = Field(pattern="^(like|dislike)$")
    comment: str = ""
    corrected_answer: str = ""
    user_id: str = "anonymous"


class InteractionRequest(BaseModel):
    user_id: str
    job_id: str
    weight: float = 1.0


class DocCreate(BaseModel):
    title: str
    content: str


class CypherRequest(BaseModel):
    query: str
    params: dict = Field(default_factory=dict)


# ----------------------------- 健康检查 -----------------------------
@router.get("/health")
def health():
    store = get_store()
    llm = LLMClient()
    report = load_report()
    return {
        "status": "ok",
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "graph_backend": store.backend,
        "neo4j": store.mirror.health() if store.mirror else {"available": False,
                                                             "error": "未配置"},
        "llm": {"available": llm.available, "model": config.QWEN_MODEL,
                "mode": "qwen" if llm.available else "offline-evidence-composer"},
        "graph": {"entities": len(store.entities), "relations": len(store.relations)},
        "built": report.get("ok", False),
        "built_at": report.get("built_at"),
    }


# ----------------------------- 知识图谱构建 -----------------------------
@router.post("/build")
def build(req: BuildRequest):
    report = build_knowledge_graph(
        use_mapreduce=req.use_mapreduce, workers=req.workers,
        reset=req.reset, run_align=req.run_align, use_llm=req.use_llm,
        source=req.source, real_jobs=req.real_jobs, extract_docs=req.extract_docs)
    if not report.get("ok"):
        raise HTTPException(status_code=400, detail=report.get("error"))
    return report


@router.get("/build/report")
def build_report():
    return load_report()


@router.get("/benchmark/mapreduce")
def benchmark(workers: int = Query(default=4, ge=1, le=16),
              copies: int = Query(default=10, ge=1, le=50),
              chunk_repeat: int = Query(default=1, ge=1, le=10),
              source: str = Query(default="sample", pattern="^(sample|real)$")):
    if source == "real" and realdata.available():
        docs = [realdata.job_document(j, i)
                for i, j in enumerate(realdata.sample_jobs(2000))]
    else:
        docs = load_documents()
    if not docs:
        raise HTTPException(status_code=400, detail="语料目录为空")
    return mapreduce.benchmark(docs, workers=workers, copies=copies,
                               chunk_repeat=chunk_repeat)


# ----------------------------- 智能问答 -----------------------------
@router.post("/qa")
def qa(req: QARequest):
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="问题不能为空")
    if not ops.is_meaningful_question(req.question):
        raise HTTPException(status_code=400, detail="问题需包含至少一个汉字、字母或数字")
    result = get_qa().answer(req.question, req.user_id)
    result["user_id"] = req.user_id
    logged = ops.log_qa(result)
    result["log_id"] = logged["log_id"]
    return result


@router.get("/logs")
def logs(limit: int = Query(default=30, ge=1, le=200), only_rejected: bool = False):
    return {"items": ops.read_logs(limit=limit, only_rejected=only_rejected)}


@router.post("/feedback")
def feedback(req: FeedbackRequest):
    return ops.add_feedback(req.log_id, req.rating, req.comment,
                            req.corrected_answer, req.user_id)


@router.get("/feedback/wrong-cases")
def wrong_cases(limit: int = Query(default=30, ge=1, le=200)):
    return {"items": ops.wrong_cases(limit=limit)}


@router.get("/stats")
def stats():
    return ops.stats()


# ----------------------------- 图谱查询与维护 -----------------------------
@router.get("/ontology")
def ontology():
    return ontology_schema()


@router.get("/graph")
def graph(limit: int = Query(default=120, ge=10, le=500)):
    return get_store().export_graph(limit=limit)


@router.get("/graph/subgraph")
def subgraph(ids: str, hops: int = Query(default=1, ge=1, le=3)):
    id_list = [x.strip() for x in re.split(r"[,，]", ids) if x.strip()]
    if not id_list:
        raise HTTPException(status_code=400, detail="ids 不能为空")
    return get_store().subgraph(id_list, hops=hops)


@router.get("/graph/entity/{entity_id}")
def entity_detail(entity_id: str):
    store = get_store()
    ent = store.get_entity(entity_id)
    if not ent:
        raise HTTPException(status_code=404, detail="实体不存在")
    relations = store.relations_of(entity_id)
    communities = [c for c in store.communities() if entity_id in c["node_ids"]]
    return {
        "entity": {**ent, "degree": store.degree(entity_id)},
        "relations": relations,
        "communities": [{"id": c["id"], "size": c["size"], "summary": c["summary"]}
                        for c in communities],
    }


@router.get("/entities")
def entities(type: str | None = None,
             q: str | None = None,
             limit: int = Query(default=50, ge=1, le=300),
             offset: int = Query(default=0, ge=0)):
    return get_store().list_entities(etype=type, q=q, limit=limit, offset=offset)


@router.post("/entities")
def create_entity(req: EntityCreate):
    if req.type not in ENTITY_TYPES:
        raise HTTPException(status_code=400, detail=f"未知实体类型：{req.type}")
    try:
        return get_store().upsert_entity(req.name, req.type, req.props, req.aliases,
                                         source={"doc_id": "manual", "doc_title": "人工录入",
                                                 "chunk_index": -1, "quote": "人工维护"},
                                         confidence=1.0)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/entities/{entity_id}")
def update_entity(entity_id: str, req: EntityUpdate):
    result = get_store().update_entity(entity_id, req.model_dump(exclude_none=True))
    if not result:
        raise HTTPException(status_code=404, detail="实体不存在")
    return result


@router.delete("/entities/{entity_id}")
def delete_entity(entity_id: str):
    removed = get_store().delete_entity(entity_id)
    if not removed:
        raise HTTPException(status_code=404, detail="实体不存在")
    return {"deleted": removed}


@router.post("/relations")
def create_relation(req: RelationCreate):
    try:
        return get_store().upsert_relation(req.subject_id, req.object_id, req.type,
                                            source={"doc_id": "manual", "doc_title": "人工录入",
                                                    "chunk_index": -1, "quote": "人工维护"},
                                            confidence=1.0, props=req.props,
                                            weight=req.weight)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/relations/{relation_id}")
def update_relation(relation_id: str, req: RelationUpdate):
    result = get_store().update_relation(relation_id, req.model_dump(exclude_none=True))
    if not result:
        raise HTTPException(status_code=404, detail="关系不存在")
    return result


@router.delete("/relations/{relation_id}")
def delete_relation(relation_id: str):
    if not get_store().delete_relation(relation_id):
        raise HTTPException(status_code=404, detail="关系不存在")
    return {"deleted": True}


@router.get("/conflicts")
def conflicts():
    return get_store().conflicts()


_CYPHER_WRITE = re.compile(
    r"\b(CREATE|DELETE|DETACH|SET|MERGE|DROP|REMOVE|CALL|LOAD|FOREACH|GRANT|REVOKE)\b",
    re.IGNORECASE)


def _validate_readonly_cypher(query: str) -> None:
    """Cypher 只读白名单：仅允许 MATCH 开头的单条读查询，拒绝一切写关键字。"""
    q = query.strip()
    if not re.match(r"(?i)^(OPTIONAL\s+)?MATCH\b", q):
        raise HTTPException(status_code=400, detail="仅允许以 MATCH 开头的只读查询")
    if ";" in q:
        raise HTTPException(status_code=400, detail="仅允许单条语句，不支持分号多语句")
    if _CYPHER_WRITE.search(q):
        raise HTTPException(status_code=400,
                            detail="检测到写操作关键字（CREATE/DELETE/SET/MERGE 等），已拒绝")


@router.post("/graph/cypher")
def cypher(req: CypherRequest):
    store = get_store()
    if not store.mirror or not store.mirror.available:
        raise HTTPException(status_code=503,
                            detail="Neo4j 未连接，Cypher 直查不可用（当前为内存模式）")
    _validate_readonly_cypher(req.query)
    return store.mirror.query(req.query, req.params)


# ----------------------------- 文档管理 -----------------------------
@router.get("/docs")
def docs():
    items = load_documents()
    report = load_report()
    return {
        "dir": str(config.DOC_DIR),
        "total": len(items),
        "items": [{"doc_id": d["doc_id"], "title": d["title"], "chars": d["chars"]}
                  for d in items],
        "build": {"built_at": report.get("built_at"),
                  "chunks": report.get("mapreduce", {}).get("chunks"),
                  "documents": report.get("documents")},
    }


@router.post("/docs")
def create_doc(req: DocCreate):
    safe = re.sub(r"[^\w\u4e00-\u9fa5\-]", "_", req.title)[:40] or "doc"
    path = config.DOC_DIR / f"{safe}.txt"
    if path.exists():
        raise HTTPException(status_code=400, detail="同名文档已存在")
    path.write_text(req.content, encoding="utf-8")
    return {"doc_id": path.stem, "title": req.title, "chars": len(req.content)}


@router.delete("/docs/{doc_id}")
def delete_doc(doc_id: str):
    path = config.DOC_DIR / f"{doc_id}.txt"
    if not path.exists():
        raise HTTPException(status_code=404, detail="文档不存在")
    path.unlink()
    return {"deleted": doc_id}


# ----------------------------- 推荐 -----------------------------
@router.get("/recommend")
def get_recommend(user_id: str = Query(default="c_demo"), top_k: int = Query(default=5, ge=1, le=20)):
    return recommend.recommend(get_store(), user_id, top_k=top_k)


@router.post("/interactions")
def add_interaction(req: InteractionRequest):
    return recommend.record_interaction(req.user_id, req.job_id, req.weight)


@router.get("/candidates")
def candidates():
    store = get_store()
    items = []
    for e in store.entities.values():
        if e["type"] != "Candidate":
            continue
        items.append({
            "id": e["id"], "name": e["name"],
            "skills": [it["other"]["name"] for it in store.relations_of(e["id"], ["HAS"])],
            "expect": [it["other"]["name"] for it in store.relations_of(e["id"], ["EXPECT"])],
        })
    return {"items": items}


@router.get("/skill-rules")
def skill_rules():
    return recommend.skill_rules(get_store())
