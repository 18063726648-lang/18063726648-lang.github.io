"""大模型层：通义千问（DashScope OpenAI 兼容接口）+ 离线抽取式生成器。

无 DASHSCOPE_API_KEY 时自动使用离线生成器：直接依据排序后的图谱证据拼装带 [E#] 引用的答案，
保证答辩演示环境零外部依赖也能完成端到端问答。
"""
from __future__ import annotations

import json
import re

import requests

from . import config
from .ontology import RELATIONS


SYSTEM_PROMPT = """你是招聘领域知识图谱问答助手。必须遵守以下约束：
1. 只能使用【证据】中给出的事实作答，不得引入证据外的信息，不得编造数字、公司或技能；
2. 每个结论句后必须用 [E1]、[E2] 形式标注证据编号，编号必须来自【证据】；
3. 若证据不足以回答，直接回答"根据现有知识图谱无法确定该问题"，并说明缺少哪类信息；
4. 回答使用中文，先给结论，再给依据，控制在 200 字以内。"""

FEW_SHOT_PROMPT = """你是招聘领域信息抽取器。实体类型：Job(职位)、Company(企业)、Skill(技能)、Salary(薪资)、Candidate(求职者)、Process(招聘流程)、Rule(招聘规范)、Industry(行业)、City(城市)、Education(学历)。
关系类型：PUBLISH(企业-发布-职位)、REQUIRE(职位-要求-技能)、OFFER(职位-提供-薪资)、FOLLOW(职位-遵循-流程)、APPLY(企业-适用-规范)、HAS(求职者-具备-技能)、EXPECT(求职者-期望-职位/城市)、BELONG(企业-属于-行业)、LOCATED(职位/企业-位于-城市)、NEED_EDU(职位-学历要求)。

示例输入：字节跳动发布了后端开发工程师岗位，要求熟练掌握 Go 与 MySQL，月薪 25k-40k，工作地点北京。
示例输出：[{"subject":"字节跳动","subject_type":"Company","relation":"PUBLISH","object":"后端开发工程师","object_type":"Job"},{"subject":"后端开发工程师","subject_type":"Job","relation":"REQUIRE","object":"Go","object_type":"Skill"},{"subject":"后端开发工程师","subject_type":"Job","relation":"REQUIRE","object":"MySQL","object_type":"Skill"},{"subject":"后端开发工程师","subject_type":"Job","relation":"OFFER","object":"25k-40k","object_type":"Salary"},{"subject":"后端开发工程师","subject_type":"Job","relation":"LOCATED","object":"北京","object_type":"City"}]

只输出 JSON 数组，不要解释。没有可抽取事实时输出 []。"""


def build_prompt(question: str, evidence: list[dict]) -> str:
    lines = [SYSTEM_PROMPT, "", "【证据】"]
    for ev in evidence:
        lines.append(f"[{ev['id']}]（{ev['channel_label']}）{ev['text']}")
    lines += ["", f"【问题】{question}", "", "请按约束作答。"]
    return "\n".join(lines)


def verify_citations(answer: str, evidence: list[dict]) -> dict:
    """溯源校验：抽取答案中的引用编号，检查是否都存在于证据集合。"""
    cited = re.findall(r"\[E(\d+)\]", answer)
    valid_ids = {ev["id"] for ev in evidence}
    cited_ids = {f"E{int(c)}" for c in cited}
    invalid = sorted(cited_ids - valid_ids)
    return {
        "cited": sorted(cited_ids, key=lambda x: int(x[1:])),
        "invalid": invalid,
        "citation_rate": round(len(cited_ids & valid_ids) / max(1, len(valid_ids)), 3),
        "hallucinated_citation": len(invalid) > 0,
    }


class LLMClient:
    def __init__(self) -> None:
        self.api_key = config.DASHSCOPE_API_KEY
        self.available = bool(self.api_key)
        self.last_error = ""

    # ------------------------- 通用对话 -------------------------
    def chat(self, messages: list[dict], temperature: float = 0.2,
             max_tokens: int = 600) -> str:
        if not self.available:
            return ""
        try:
            resp = requests.post(
                config.QWEN_BASE_URL,
                headers={"Authorization": f"Bearer {self.api_key}",
                         "Content-Type": "application/json"},
                json={"model": config.QWEN_MODEL, "messages": messages,
                      "temperature": temperature, "max_tokens": max_tokens},
                timeout=config.QWEN_TIMEOUT,
            )
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"].strip()
        except Exception as exc:
            self.last_error = str(exc)
            return ""

    # ------------------------- 少样本抽取 -------------------------
    def few_shot_extract(self, text: str) -> list[dict]:
        content = self.chat([
            {"role": "system", "content": "你是严格按示例输出 JSON 的信息抽取器。"},
            {"role": "user", "content": f"{FEW_SHOT_PROMPT}\n\n输入：{text[:600]}\n输出："},
        ], temperature=0.0, max_tokens=700)
        if not content:
            return []
        match = re.search(r"\[[\s\S]*\]", content)
        if not match:
            return []
        try:
            raw = json.loads(match.group(0))
        except json.JSONDecodeError:
            return []
        triples = []
        for item in raw:
            rel = item.get("relation")
            if rel not in RELATIONS:
                continue
            triples.append({
                "subject": str(item.get("subject", "")).strip(),
                "subject_type": str(item.get("subject_type", "")),
                "relation": rel,
                "object": str(item.get("object", "")).strip(),
                "object_type": str(item.get("object_type", "")),
                "source": {"doc_id": "llm", "doc_title": "少样本提示抽取",
                           "chunk_index": -1, "quote": text[:160]},
                "method": "few_shot",
                "confidence": 0.75,
            })
        return [t for t in triples if t["subject"] and t["object"]]

    # ------------------------- 答案生成 -------------------------
    def answer(self, question: str, evidence: list[dict], intent,
               focus: dict | None = None, store=None) -> dict:
        """优先调用 Qwen；失败或无 Key 时走离线抽取式生成。

        intent 支持字符串或字符串列表（多意图时按序合并关系优先级）。"""
        if self.available:
            text = self.chat([{"role": "user",
                               "content": build_prompt(question, evidence)}])
            if text:
                return {"answer": text, "generator": f"qwen:{config.QWEN_MODEL}"}
        return {"answer": offline_answer(question, evidence, intent, focus, store),
                "generator": "offline-evidence-composer"}


# 各意图优先关注的关系类型标签（拼装时置前，弱相关关系置后）
INTENT_REL_ORDER = {
    "salary": ["提供"],
    "skill": ["要求"],
    "process": ["遵循", "后继环节"],
    "company": ["发布", "属于行业", "位于"],
    "recommend": ["期望", "具备", "要求"],
}

# 入边（other→focus）时的反向表述，避免"笔试 后继环节：简历筛选"这类方向颠倒
INVERSE_LABELS = {
    "后继环节": "前驱环节",
    "发布": "发布方",
    "提供": "提供方",
    "要求": "要求方",
    "期望": "被期望",
    "具备": "被谁具备",
}

_SALARY_RANGE = re.compile(r"(\d+(?:\.\d+)?)\s*[-~—–]\s*(\d+(?:\.\d+)?)")


def _parse_salary_range(name: str) -> tuple[float, float] | None:
    """从薪资实体名（如 "11000-20000元/月"、"25k-40k"）解析数值区间。"""
    m = _SALARY_RANGE.search(name)
    if not m:
        return None
    lo, hi = float(m.group(1)), float(m.group(2))
    if re.search(r"\d\s*[kK]", name):
        lo, hi = lo * 1000, hi * 1000
    elif "万" in name:
        lo, hi = lo * 10000, hi * 10000
    return (lo, hi)


def _salary_aggregate(evidence: list[dict]) -> str | None:
    """薪资意图的聚合表述：汇总证据中的薪资区间，给出整体跨度。

    输出只引用证据中出现过的实体名，保证后续数值溯源校验可通过。
    """
    seen: dict[str, tuple[float, float]] = {}
    ev_id = None
    for ev in evidence:
        for it in ev.get("items") or []:
            if it.get("type") != "Salary":
                continue
            parsed = _parse_salary_range(it["name"])
            if parsed:
                seen.setdefault(it["name"], parsed)
                ev_id = ev_id or ev["id"]
    if len(seen) < 2 or ev_id is None:
        return None
    lo_name = min(seen, key=lambda n: seen[n][0])
    hi_name = max(seen, key=lambda n: seen[n][1])
    if lo_name == hi_name:
        return None
    # 聚合产生的数字（样本数）必须能在证据文本中找到，否则会被数值溯源判为幻觉
    ev_text = " ".join(ev["text"] for ev in evidence)
    if str(len(seen)) in ev_text:
        head = f"薪资证据共覆盖 {len(seen)} 个不同区间"
    else:
        head = "薪资证据覆盖多个不同区间"
    return f"{head}，低端为 {lo_name}，高端为 {hi_name} [{ev_id}]"


def offline_answer(question: str, evidence: list[dict], intent,
                   focus: dict | None = None, store=None) -> str:
    """离线生成：不做自由创作，只做证据聚合与模板化表述，从机制上避免幻觉。"""
    if not evidence:
        return "根据现有知识图谱无法确定该问题：未检索到相关实体或关系证据。"

    # 多意图：主意图决定答案结构，关系优先级取所有意图的并集
    intent_list = [intent] if isinstance(intent, str) else list(intent)
    primary = intent_list[0] if intent_list else "other"
    rel_order: list[str] = []
    for it in intent_list:
        for lbl in INTENT_REL_ORDER.get(it, []):
            if lbl not in rel_order:
                rel_order.append(lbl)

    name = (focus or {}).get("name", "")
    type_label = (focus or {}).get("type_label", "实体")
    parts: list[str] = []

    # 统计类问题：图谱统计证据置顶
    if primary == "stat":
        stat_ev = next((ev for ev in evidence if ev.get("channel_label") == "图谱统计"),
                       None)
        if stat_ev:
            parts.append(f"图谱统计：{stat_ev['text']} [{stat_ev['id']}]")

    # 薪资类问题：先给区间聚合结论，再列明细
    if "salary" in intent_list:
        agg = _salary_aggregate(evidence)
        if agg:
            parts.append(agg)

    # 推荐意图：混合推荐算法结果置顶，与 /api/recommend 结论一致
    if primary == "recommend":
        for ev in [ev for ev in evidence if ev["channel"] == "recommend"][:1]:
            parts.append(ev["text"] + f" [{ev['id']}]")

    # 对比问答：对比证据并排表述置顶（数值已在证据文本中，可过溯源校验）
    cmp_evs = [ev for ev in evidence if ev["channel"] == "compare"]
    if cmp_evs:
        parts.append(f"对比分析：{cmp_evs[0]['text']} [{cmp_evs[0]['id']}]")

    ent_groups = [ev for ev in evidence if ev["channel"] == "entity" and ev.get("items")]

    if ent_groups:
        # 按证据（实体）分组聚合同关系项，前缀使用各证据自己的实体名
        order = rel_order

        def rel_rank(label: str) -> tuple:
            return (order.index(label) if label in order else 99, label)

        for ev in ent_groups[:2]:
            fname = (ev.get("focus") or {}).get("name") or name or "该"
            ftype = (ev.get("focus") or {}).get("type_label") or type_label
            buckets: dict[str, list[str]] = {}
            for it in ev["items"]:
                # 入边用反向标签表述，保证"主体 谓语 宾语"语义方向正确
                label = it["relation_label"] if it.get("direction") == "out" else \
                    INVERSE_LABELS.get(it["relation_label"], "←" + it["relation_label"])
                buckets.setdefault(label, [])
                if it["name"] not in buckets[label]:
                    buckets[label].append(it["name"])
            for rel_label in sorted(buckets, key=rel_rank):
                names = buckets[rel_label][:6]
                parts.append(f"{fname}（{ftype}）{rel_label}：" + "、".join(names)
                             + f" [{ev['id']}]")
    elif name and primary != "stat":
        parts.append(f"命中的实体为{name}（{type_label}）。")

    # 路径证据
    path_evs = [ev for ev in evidence if ev["channel"] == "path"][:2]
    for ev in path_evs:
        parts.append(f"关系路径证据：{ev['text']} [{ev['id']}]")

    # 社区摘要证据（聚合类问题 / 无实体证据时兜底）
    comm_evs = [ev for ev in evidence if ev["channel"] == "community"][:1]
    if primary == "stat" or not parts:
        for ev in comm_evs:
            parts.append(f"图谱社区统计：{ev['text']} [{ev['id']}]")

    if not parts:
        return "根据现有知识图谱无法确定该问题：证据不足。"
    lead = "根据知识图谱检索到的证据："
    return lead + "；".join(parts[:6]) + "。"
