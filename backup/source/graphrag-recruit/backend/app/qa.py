"""GraphRAG 智能问答链路。

流程：问题预处理 → 实体链接 → 意图识别 → 三路证据检索（实体详情 / 关系路径 / 社区摘要）
      → PageRank 证据排序 → Prompt 约束生成 → 溯源校验与低置信拒答。
"""
from __future__ import annotations

import re
import threading
import time
from collections import deque

from . import config
from .llm import INTENT_REL_ORDER, LLMClient, verify_citations
from .ontology import ENTITY_TYPES, PROCESS_STEPS
from .rank import rank_evidence
from .recommend import recommend
from .store import get_store
from .textproc import normalize

INTENT_RULES = [
    ("salary", ["薪资", "月薪", "工资", "待遇", "薪水", "年薪", "多少钱", "收入", "包吃", "福利",
                "五险一金", "年终奖", "薪酬", "期权", "加班"]),
    ("skill", ["技能", "要求什么", "需要什么", "熟悉", "掌握", "会用", "技术栈", "能力要求", "要求",
               "门槛"]),
    ("process", ["流程", "环节", "面试", "笔试", "步骤", "几轮", "多久", "入职", "背调",
                 "面经", "offer", "转正", "hc"]),
    ("company", ["企业", "公司", "哪家", "简介", "规模", "行业", "是谁", "介绍", "靠谱"]),
    ("recommend", ["推荐", "适合", "匹配", "应该投", "能投", "求职建议", "投递", "投什么"]),
    ("stat", ["多少", "统计", "一共", "总共", "哪些", "分布", "平均", "整体", "概况"]),
]

INTENT_LABELS = {
    "salary": "薪资查询", "skill": "技能要求", "process": "招聘流程",
    "company": "企业信息", "recommend": "职位推荐", "stat": "图谱统计",
    "other": "通用问答",
}

TYPE_PRIOR = {
    "salary": {"Job": 0.10, "Salary": 0.06},
    "skill": {"Job": 0.08, "Skill": 0.06},
    "process": {"Job": 0.08, "Process": 0.06},
    "company": {"Company": 0.10, "Job": 0.04},
    "recommend": {"Candidate": 0.10, "Job": 0.05},
    "stat": {},
    "other": {"Job": 0.05, "Company": 0.05},
}

# 语义兜底：关键词未命中时，按高分链接实体的类型反推意图
ENTITY_TYPE_INTENT = {
    "Salary": "salary", "Skill": "skill", "Company": "company",
    "Candidate": "recommend", "Process": "process",
}

# 对比问答触发词（多字词，避免"北京"中的"比"误触发）
COMPARE_MARKERS = ("哪个更", "还是", "对比", "相比", "比起来", "哪个好", "优于", "区别",
                   "更高", "更好", "更强")

# 轻量多轮指代词：当前问题链接不到实体时，复用上一轮实体
REFERENCE_WORDS = ("它", "这家", "该公司", "该企业", "这家公司", "那里", "那边",
                   "该职位", "这个岗位", "上述")


def detect_intent(question: str) -> dict:
    """规则意图识别：关键词加权计数 + 置信度。

    返回主意图与次意图（得分>0 的第二名），复合问题（如"薪资多少、需要什么技能"）
    由下游按双意图合并证据排序。"""
    scores = {}
    q_low = question.lower()          # 兼容 OFFER/HC 等英文口语词的大小写
    for intent, keywords in INTENT_RULES:
        hit = sum(1 for k in keywords if k in question or k in q_low)
        if hit:
            scores[intent] = hit
    if not scores:
        return {"intent": "other", "label": INTENT_LABELS["other"], "confidence": 0.55,
                "scores": {}, "secondary": None}
    ranked = sorted(scores.items(), key=lambda x: -x[1])
    best = ranked[0][0]
    secondary = ranked[1][0] if len(ranked) > 1 else None
    conf = min(0.96, 0.55 + 0.12 * scores[best])
    return {"intent": best, "label": INTENT_LABELS[best],
            "confidence": round(conf, 3), "scores": scores,
            "secondary": secondary}


STAT_SCOPE_WORDS = ("图谱", "职位", "企业", "公司", "实体", "关系", "技能",
                     "薪资", "流程", "城市", "行业", "学历", "岗位")


def _in_graph_scope(question: str) -> bool:
    return any(w in question for w in STAT_SCOPE_WORDS)


def link_entities(store, question: str, intent: str,
                  secondary: str | None = None) -> list[dict]:
    prior = dict(TYPE_PRIOR.get(intent, {}))
    if secondary:
        # 次意图类型先验减半叠加，兼顾复合问题中的两类实体
        for t, w in TYPE_PRIOR.get(secondary, {}).items():
            prior[t] = prior.get(t, 0.0) + w * 0.5
    candidates = store.search_entities(question, limit=8, type_prior=prior)
    # 同一规范化名称只保留最高分候选
    seen, out = set(), []
    for c in candidates:
        if c["norm"] in seen:
            continue
        seen.add(c["norm"])
        out.append(c)
    return out[:4]


def _props_text(entity: dict) -> str:
    props = entity.get("props") or {}
    bits = []
    for key, label in (("city", "城市"), ("scale", "规模"), ("experience", "经验"),
                       ("min", "最低"), ("max", "最高"), ("unit", "单位")):
        if key in props and props[key] not in ("", None):
            bits.append(f"{label}{props[key]}")
    if props.get("description"):
        bits.append(str(props["description"])[:80])
    return "，".join(bits)


def entity_evidence(store, entities: list[dict],
                    rel_order: list[str] | None = None) -> list[dict]:
    """通道一：实体详情（属性 + 一跳关系）。"""
    evidence = []
    for ent in entities:
        rels = store.relations_of(ent["id"])
        if rel_order:
            # 意图相关的关系类型优先保留（如薪资意图下 OFFER 先于 PUBLISH 进入截断窗口）
            rels = sorted(rels, key=lambda item: (
                rel_order.index(item["relation"]["type_label"])
                if item["relation"]["type_label"] in rel_order else 99,
                -item["relation"]["weight"]))
        if not rels and not ent.get("props"):
            continue
        items = [{
            "id": item["other"]["id"],
            "relation": item["relation"]["type"],
            "relation_label": item["relation"]["type_label"],
            "direction": item["direction"],
            "name": item["other"]["name"],
            "type": item["other"]["type"],
            "type_label": item["other"]["type_label"],
            "weight": item["relation"]["weight"],
        } for item in rels[:12]]   # 与证据文本展示范围一致，保证答案内容均可溯源
        bits = [f"{it['relation'] if it['direction']=='out' else it['relation']}"
                + f"{'→' if it['direction']=='out' else '←'}{it['name']}"
                for it in items[:12]]
        text = f"{ent['name']}（{ent['type_label']}）"
        props = _props_text(ent)
        if props:
            text += f" 属性：{props}"
        if bits:
            text += "；直接关系：" + "，".join(bits)
        evidence.append({
            "channel": "entity",
            "channel_label": "实体详情",
            "text": text,
            "node_ids": [ent["id"]] + [it["id"] for it in items[:8]],
            "items": items,
            "focus": {"id": ent["id"], "name": ent["name"], "type": ent["type"],
                      "type_label": ent["type_label"]},
            "relevance": round(0.5 + 0.5 * ent.get("link_score", 0.5), 3),
            "sources": ent.get("sources", [])[:3],
        })
    return evidence


def path_evidence(store, entities: list[dict], max_hops: int | None = None) -> list[dict]:
    """通道二：关系路径（多跳证据）。"""
    max_hops = max_hops or config.PATH_MAX_HOPS
    evidence = []
    pairs = []
    if len(entities) >= 2:
        pairs = [(entities[0], entities[1]), (entities[0], entities[2])] if len(entities) >= 3 \
            else [(entities[0], entities[1])]
    elif len(entities) == 1:
        focus = entities[0]
        # 单实体多跳：取二跳邻居，构造 focus -> mid -> target 路径
        mids = store.neighbors(focus["id"])[:6]
        for mid in mids:
            for second in store.neighbors(mid["id"])[:4]:
                if second["id"] in (focus["id"], mid["id"]):
                    continue
                paths = store.find_paths(focus["id"], second["id"], max_hops=2, limit=1)
                for p in paths:
                    evidence.append(_path_to_evidence(store, p, focus))
                if len(evidence) >= 3:
                    break
            if len(evidence) >= 3:
                break
    for a, b in pairs:
        if a is None:
            continue
        for p in store.find_paths(a["id"], b["id"], max_hops=max_hops, limit=2):
            evidence.append(_path_to_evidence(store, p, a, b))
    return evidence


def _path_to_evidence(store, path: dict, src: dict, dst: dict | None = None) -> dict:
    nodes, edges = path["nodes"], path["edges"]
    segments = []
    for i, edge in enumerate(edges):
        a, b = nodes[i], nodes[i + 1]
        arrow = "→" if edge["subject"] == a["id"] else "←"
        segments.append(f"{a['name']} -{edge['type_label']}{arrow}- {b['name']}")
    text = "关系路径：" + "；".join(segments)
    return {
        "channel": "path",
        "channel_label": "关系路径",
        "text": text,
        "node_ids": [n["id"] for n in nodes],
        "hops": path["hops"],
        "relevance": round(0.6 + 0.1 * (3 - min(3, path["hops"])), 3),
        "focus": {"id": src["id"], "name": src["name"], "type": src["type"],
                  "type_label": src["type_label"]},
        "sources": (nodes[0].get("sources") or [])[:2],
    }


def community_evidence(store, entities: list[dict], intent: str,
                       question: str) -> list[dict]:
    """通道三：社区摘要（聚类整体信息，用于聚合/统计类问题）。"""
    evidence = []
    communities = store.communities()
    focus_ids = {e["id"] for e in entities}
    chosen = [c for c in communities if focus_ids & set(c["node_ids"])]
    if intent == "stat":
        chosen = communities[:2] + chosen
    seen = set()
    for c in chosen:
        if c["id"] in seen:
            continue
        seen.add(c["id"])
        evidence.append({
            "channel": "community",
            "channel_label": "社区摘要",
            "text": c["summary"],
            "node_ids": c["node_ids"][:20],
            "community_id": c["id"],
            "relevance": round(0.55 + min(0.35, c["size"] / 40), 3),
            "focus": None,
            "sources": [],
        })
    if intent == "stat":
        stats = store.stats()
        type_text = "、".join(f"{k}{v}个" for k, v in stats["entity_types"].items())
        rel_text = "、".join(f"{k}{v}条" for k, v in stats["relation_types"].items())
        evidence.append({
            "channel": "community",
            "channel_label": "图谱统计",
            "text": f"知识图谱当前共 {stats['entities']} 个实体、{stats['relations']} 条关系；"
                    f"实体类型分布：{type_text}；关系类型分布：{rel_text}。",
            "node_ids": [],
            "relevance": 0.9,
            "focus": None,
            "sources": [],
        })
    return evidence[:3]


class QAService:
    def __init__(self) -> None:
        self.llm = LLMClient()
        # 轻量多轮记忆：user_id -> 最近几轮成功链接的实体（仅保留 3 轮，deque 原子截断）
        self._history: dict[str, deque[list[dict]]] = {}
        self._history_lock = threading.Lock()

    def _compare_evidence(self, store, pair: list[dict]) -> list[dict]:
        """对比问答专用证据：并排汇总两个同类实体的薪资/城市/规模/技能维度。

        数值直接写进证据文本，保证 _verify_numbers 溯源校验可通过。"""
        segs = []
        node_ids: list[str] = []
        for ent in pair[:2]:
            rels = store.relations_of(ent["id"])
            node_ids.append(ent["id"])
            dims = []
            salary = next((i["other"]["name"] for i in rels
                           if i["relation"]["type"] == "OFFER"
                           and i["direction"] == "out"), "")
            if salary:
                dims.append(f"薪资{salary}")
            city = (ent.get("props") or {}).get("city") or next(
                (i["other"]["name"] for i in rels
                 if i["relation"]["type"] == "LOCATED"), "")
            if city:
                dims.append(f"城市{city}")
            scale = (ent.get("props") or {}).get("scale")
            if scale:
                dims.append(f"规模{scale}")
            skills = [i["other"]["name"] for i in rels
                      if i["relation"]["type"] == "REQUIRE"
                      and i["direction"] == "out"][:5]
            if skills:
                dims.append("要求技能：" + "、".join(skills))
            segs.append(f"{ent['name']}（{ent['type_label']}）："
                        + ("；".join(dims) if dims else "暂无结构化属性"))
        text = "对比维度汇总 | " + " | ".join(segs)
        return [{
            "channel": "compare",
            "channel_label": "对比分析",
            "text": text,
            "node_ids": node_ids,
            "items": [],
            "relevance": 0.92,
            "focus": None,
            "sources": [],
        }]

    def _recommend_evidence(self, store, intent: str, entities: list[dict]) -> list[dict]:
        """推荐意图专用证据：直接调用混合推荐算法（Item-CF + 技能匹配 + Apriori 规则），
        保证问答答案与 /api/recommend 接口结论一致。"""
        if intent != "recommend":
            return []
        cand = next((e for e in entities if e["type"] == "Candidate"), None)
        if cand is None:
            return []
        rec = recommend(store, cand["id"], top_k=5)
        if not rec["items"]:
            return []
        lines = []
        for i, it in enumerate(rec["items"], 1):
            seg = f"{i}. {it['name']}"
            if it.get("company"):
                seg += f"（{it['company']}）"
            if it.get("salary"):
                seg += f" {it['salary']}"
            lines.append(seg)
        text = f"为{cand['name']}推荐职位：" + "；".join(lines)
        first_reasons = rec["items"][0].get("reasons") or []
        if first_reasons:
            text += f"。首推理由：{first_reasons[0]}"
        return [{
            "channel": "recommend",
            "channel_label": "混合推荐",
            "text": text,
            "node_ids": [cand["id"]] + [it["job_id"] for it in rec["items"]],
            "items": [],
            "relevance": 0.95,
            "focus": {"id": cand["id"], "name": cand["name"],
                      "type": "Candidate", "type_label": "求职者"},
            "sources": cand.get("sources", [])[:2],
        }]

    def answer(self, question: str, user_id: str = "anonymous") -> dict:
        store = get_store()
        t0 = time.perf_counter()
        question = normalize(question)
        guard = {"rejected": False, "reason": ""}

        if not question or len(question) < 2:
            return self._reject(question, "问题为空或过短", t0)

        intent_info = detect_intent(question)
        intent = intent_info["intent"]
        secondary = intent_info.get("secondary")
        intents = [intent] + ([secondary] if secondary else [])
        entities = link_entities(store, question, intent, secondary)

        # 语义兜底：关键词未命中（other）但实体链接词法分较高时，按实体类型反推意图
        if intent == "other" and entities:
            lex0 = entities[0].get("lexical_score",
                                   entities[0].get("link_score", 0.0))
            mapped = ENTITY_TYPE_INTENT.get(entities[0]["type"]) if lex0 >= 0.60 else None
            if mapped:
                intent = mapped
                intent_info = {**intent_info, "intent": mapped,
                               "label": INTENT_LABELS[mapped], "confidence": 0.6}
                intents = [intent]

        stat_bypass = intent == "stat" and _in_graph_scope(question)
        ev_intent = intent if (intent != "stat" or stat_bypass) else "other"
        if stat_bypass:
            # 统计意图仅在面向图谱本身时跳过实体链接守卫，超纲统计问题照常走链接守卫
            entities = []
        elif intent == "process":
            # 流程类问题优先使用流程实体链（简历筛选→笔试→…），避免被泛化词带偏
            procs = [e for e in store.entities.values() if e["type"] == "Process"]

            def _step_rank(e: dict) -> tuple:
                order = e["props"].get("order")
                if order is not None:
                    return (0, order, "")
                idx = PROCESS_STEPS.index(e["name"]) if e["name"] in PROCESS_STEPS else 99
                return (1, idx, e["name"])

            procs.sort(key=_step_rank)
            if procs:
                entities = [{**e, "link_score": 0.75, "lexical_score": 0.75}
                            for e in procs[:4]]

        # 轻量多轮：含指代词时复用该用户上一轮链接的实体。
        # 仅当本轮链接到近精确实体（lexical≥0.90）时才以本轮为准——
        # 否则像“那它的薪资呢？”中“薪资”二字经 bigram 命中职位名的噪声链接会盖过指代。
        if (not stat_bypass and user_id != "anonymous"
                and any(w in question for w in REFERENCE_WORDS)):
            with self._history_lock:
                hist = self._history.get(user_id) or deque()
            if hist:
                top_lex = (entities[0].get("lexical_score",
                                           entities[0].get("link_score", 0.0))
                           if entities else 0.0)
                if top_lex < 0.90:
                    entities = hist[-1]

        if not entities and not stat_bypass:
            return self._reject(question, "未在知识图谱中链接到相关实体", t0,
                                intent_info=intent_info)
        # 实体链接过于勉强时直接拒答（词法分不含类型先验与度数加成，防止伪召回）
        if entities and not stat_bypass:
            lexical = entities[0].get("lexical_score",
                                      entities[0].get("link_score", 0.0))
            if lexical < 0.50:
                return self._reject(
                    question,
                    f"实体链接置信度不足（最高候选词法分 {lexical}）", t0,
                    intent_info=intent_info, entities=entities)

        rel_order: list[str] = []
        for _it in intents:
            for _lbl in INTENT_REL_ORDER.get(_it, []):
                if _lbl not in rel_order:
                    rel_order.append(_lbl)
        # 对比问答：含对比触发词且链接到 >=2 个同类实体时，生成并排对比证据
        ev_cmp: list[dict] = []
        if any(m in question for m in COMPARE_MARKERS):
            by_type: dict[str, list[dict]] = {}
            for e in entities:
                by_type.setdefault(e["type"], []).append(e)
            pair = None
            for t in ("Job", "Company", "Salary"):
                if len(by_type.get(t, [])) >= 2:
                    pair = by_type[t][:2]
                    break
            if pair:
                ev_cmp = self._compare_evidence(store, pair)
        ev_entities = entity_evidence(store, entities[:2], rel_order)
        ev_paths = path_evidence(store, entities)
        ev_comm = community_evidence(store, entities, ev_intent, question)
        ev_rec = self._recommend_evidence(store, intent, entities)
        all_evidence = ev_cmp + ev_rec + ev_entities + ev_paths + ev_comm
        if not all_evidence:
            return self._reject(question, "实体存在但没有可用的关系或属性证据", t0,
                                intent_info=intent_info, entities=entities)

        ranked = rank_evidence(all_evidence, store, intent)
        budget = config.EVIDENCE_BUDGET
        ranked = ranked[:budget]

        generated = self.llm.answer(question, ranked, intents,
                                    entities[0] if entities else None, store)
        answer = generated["answer"]
        verification = verify_citations(answer, ranked)
        numbers_ok, unverified_numbers = self._verify_numbers(answer, ranked)

        top_score = ranked[0]["final_score"] if ranked else 0.0
        evidence_density = min(1.0, len(ranked) / 4)
        confidence = (0.40 * (entities[0].get("link_score", 0.4) if entities else 0.6)
                      + 0.30 * top_score
                      + 0.18 * evidence_density
                      + 0.12 * (1.0 if verification["invalid"] == [] else 0.0))
        if not numbers_ok:
            confidence *= 0.85
        confidence = round(min(0.98, confidence), 3)

        if confidence < config.ANSWER_MIN_CONFIDENCE:
            return self._reject(question, f"证据置信度不足（{confidence}）", t0,
                                intent_info=intent_info, entities=entities,
                                evidence=ranked, confidence=confidence)

        elapsed = round((time.perf_counter() - t0) * 1000, 1)
        # 记录本轮实体，供下一轮指代消解复用（仅成功作答且非匿名用户时更新）
        # deque(maxlen=3) append 原子截断，加锁保护多线程并发写入同一 user_id
        if entities and user_id != "anonymous":
            with self._history_lock:
                hist = self._history.setdefault(user_id, deque(maxlen=3))
                hist.append(entities[:2])
        return {
            "question": question,
            "answer": answer,
            "rejected": False,
            "intent": intent,
            "intent_label": intent_info["label"],
            "intent_confidence": intent_info["confidence"],
            "entities": [{"id": e["id"], "name": e["name"], "type": e["type"],
                          "type_label": e["type_label"],
                          "link_score": e.get("link_score")} for e in entities],
            "evidence": ranked,
            "citations": verification,
            "unverified_numbers": unverified_numbers,
            "confidence": confidence,
            "generator": generated["generator"],
            "latency_ms": elapsed,
            "user_id": user_id,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }

    @staticmethod
    def _verify_numbers(answer: str, evidence: list[dict]) -> tuple[bool, list[str]]:
        """溯源校验：答案中的数字必须能在证据文本中找到（防止数值幻觉）。"""
        ev_text = " ".join(ev["text"] for ev in evidence)
        body = re.sub(r"\[E\d+\]", "", answer)  # 证据引用编号不是数值，不参与校验
        nums = re.findall(r"\d+(?:\.\d+)?", body)
        bad = [n for n in nums if n not in ev_text]
        return len(bad) == 0, bad[:5]

    def _reject(self, question: str, reason: str, t0: float,
                intent_info: dict | None = None, entities: list | None = None,
                evidence: list | None = None, confidence: float = 0.0) -> dict:
        intent_info = intent_info or {"intent": "other", "label": INTENT_LABELS["other"],
                                      "confidence": 0.0}
        return {
            "question": question,
            "answer": f"根据现有知识图谱无法确定该问题：{reason}。",
            "rejected": True,
            "reject_reason": reason,
            "intent": intent_info["intent"],
            "intent_label": intent_info["label"],
            "intent_confidence": intent_info.get("confidence", 0.0),
            "entities": [{"id": e["id"], "name": e["name"], "type": e["type"],
                          "type_label": e["type_label"],
                          "link_score": e.get("link_score")} for e in (entities or [])],
            "evidence": evidence or [],
            "citations": {"cited": [], "invalid": [], "citation_rate": 0.0},
            "unverified_numbers": [],
            "confidence": confidence,
            "generator": "guard",
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "user_id": "anonymous",
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }


_qa: QAService | None = None


def get_qa() -> QAService:
    global _qa
    if _qa is None:
        _qa = QAService()
    return _qa
