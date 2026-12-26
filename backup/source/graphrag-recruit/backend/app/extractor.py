"""协同知识抽取：模板匹配 + 规则约束 + 少样本提示。

三层结构：
  1) 模板匹配：结构化字段模板 + 中文句式模板，负责高精度召回；
  2) 规则约束：用本体做 (主体类型, 关系, 客体类型) 校验，并过滤泛化名词；
  3) 少样本提示：在配置了 DASHSCOPE_API_KEY 时调用 Qwen，补充模板覆盖不到的隐含关系；
     无 Key 时该层自动跳过，不影响系统运行。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import ontology
from .ontology import (CITY_VOCAB, EDU_VOCAB, GENERIC_NOUNS, INDUSTRY_VOCAB,
                       PROCESS_STEPS, SKILL_VOCAB, allowed)
from .textproc import normalize, parse_fields, doc_kind


# ------------------------- 实体识别（模板/词表） -------------------------
COMPANY_RE = re.compile(r"([\u4e00-\u9fa5A-Za-z0-9]{2,20}?(?:股份有限公司|有限公司|集团|公司))")
JOB_SUFFIX = ("工程师", "经理", "专员", "主管", "分析师", "设计师", "顾问", "架构师",
              "实习生", "研究员", "运营", "产品经理", "开发工程师", "管培生")
SALARY_RE = re.compile(
    r"(\d{1,3}(?:\.\d)?\s*[kK千]\s*(?:-|~|到|至)\s*\d{1,3}(?:\.\d)?\s*[kK千])"
    r"|(\d{3,6}\s*(?:-|~|到|至)\s*\d{3,6}\s*元)"
    r"|(\d{1,3}(?:\.\d)?\s*[kK千])")
EXPERIENCE_RE = re.compile(r"(\d+\s*(?:-|~|到)?\s*\d*\s*年以上|\d+\s*年以下|经验不限|应届生)")
ORDER_RE = re.compile(r"(\d+)")


def norm_name(name: str) -> str:
    """实体规范化：去空格、全角转半角、英文小写、去尾部标点。"""
    name = normalize(name)
    name = name.translate({ord("（"): "(", ord("）"): ")", ord("　"): " "})
    name = re.sub(r"\s+", "", name)
    name = re.sub(r"[。，,；;：:、]+$", "", name)
    return name.lower()


def canonical_name(name: str) -> str:
    name = re.sub(r"\s+", " ", normalize(name))
    return name.strip()


def find_companies(text: str) -> list[str]:
    return [canonical_name(m.group(1)) for m in COMPANY_RE.finditer(text)]


def trim_job(name: str) -> str:
    """清洗句式模板捕获的职位名：去掉误吞的企业名与动词前缀。"""
    name = canonical_name(name)
    for sep in ("招聘", "诚聘", "诚招", "发布", "在招"):
        if sep in name:
            name = name.split(sep)[-1]
    if "公司" in name:
        name = name.rsplit("公司", 1)[-1]
    return name.strip(" 的")


def find_jobs(text: str) -> list[str]:
    out = []
    for m in re.finditer(r"[\u4e00-\u9fa5A-Za-z0-9\+\#\.]{2,18}", text):
        cand = m.group(0)
        if cand.endswith(JOB_SUFFIX) and not cand.startswith(("负责", "熟悉", "招聘")):
            cand = trim_job(cand)
            if cand and cand not in GENERIC_NOUNS and len(cand) >= 2:
                out.append(cand)
    return list(dict.fromkeys(out))


def find_vocab(text: str, vocab: list[str], ignore_case: bool = True) -> list[str]:
    low = text.lower()
    hits = []
    for word in vocab:
        target = word.lower() if ignore_case else word
        if target in low:
            hits.append(word)
    # 去掉被更长命中包含的短词（如 Java 与 JavaScript 同时命中时保留长词）
    hits = sorted(set(hits), key=len, reverse=True)
    kept = []
    for h in hits:
        if not any(h.lower() in k.lower() and h != k for k in kept):
            kept.append(h)
    return kept


def normalize_salary(raw: str) -> tuple[str, dict]:
    """把 18k-30k / 8000-15000元 统一为规范名称与数值属性。"""
    raw = raw.replace(" ", "")
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d)?", raw)]
    unit = "K/月" if ("k" in raw.lower() or "千" in raw) else "元/月"
    if len(nums) >= 2:
        lo, hi = nums[0], nums[1]
        name = f"{lo:g}-{hi:g}K/月" if unit.startswith("K") else f"{lo:g}-{hi:g}元/月"
        return name, {"min": lo, "max": hi, "unit": unit}
    if nums:
        v = nums[0]
        name = f"{v:g}K/月" if unit.startswith("K") else f"{v:g}元/月"
        return name, {"min": v, "max": v, "unit": unit}
    return raw, {}


def make_entity(name: str, etype: str, source: dict, props: dict | None = None,
                confidence: float = 0.9) -> dict:
    return {
        "name": canonical_name(name),
        "type": etype,
        "props": props or {},
        "aliases": [],
        "sources": [source],
        "confidence": confidence,
    }


def make_triple(subj: dict, rel: str, obj: dict, source: dict,
                method: str, confidence: float) -> dict:
    return {
        "subject": subj["name"], "subject_type": subj["type"], "subject_props": subj["props"],
        "relation": rel,
        "object": obj["name"], "object_type": obj["type"], "object_props": obj["props"],
        "source": source, "method": method, "confidence": confidence,
    }


def _source(doc: dict, chunk: dict | None, quote: str) -> dict:
    return {
        "doc_id": doc["doc_id"],
        "doc_title": doc["title"],
        "chunk_index": chunk["chunk_index"] if chunk else -1,
        "quote": (quote or "")[:160],
    }


# ------------------------- 结构化字段抽取 -------------------------
def extract_from_fields(doc: dict) -> list[dict]:
    """结构化模板：处理"职位名称：xxx"这类字段化文档。"""
    fields = parse_fields(doc["text"])
    kind = doc_kind(fields, doc["text"])
    src = _source(doc, None, doc["title"])
    triples: list[dict] = []

    if kind == "job":
        job = make_entity(fields["job_name"], "Job", src, {
            "city": fields.get("city", ""),
            "experience": fields.get("experience", ""),
            "description": fields.get("description", ""),
        }, 0.97)
        if fields.get("company"):
            comp = make_entity(fields["company"], "Company", src, {}, 0.97)
            triples.append(make_triple(comp, "PUBLISH", job, src, "field_template", 0.97))
        for skill in fields.get("skills", []):
            triples.append(make_triple(job, "REQUIRE", make_entity(skill, "Skill", src, {}, 0.95),
                                       src, "field_template", 0.95))
        if fields.get("salary"):
            name, props = normalize_salary(fields["salary"])
            triples.append(make_triple(job, "OFFER", make_entity(name, "Salary", src, props, 0.95),
                                       src, "field_template", 0.95))
        if fields.get("city"):
            triples.append(make_triple(job, "LOCATED", make_entity(fields["city"], "City", src),
                                       src, "field_template", 0.93))
        if fields.get("education"):
            edu = next((e for e in EDU_VOCAB if e in fields["education"]), fields["education"])
            triples.append(make_triple(job, "NEED_EDU", make_entity(edu, "Education", src),
                                       src, "field_template", 0.93))
        for step in fields.get("process", []):
            triples.append(make_triple(job, "FOLLOW", make_entity(step, "Process", src),
                                       src, "field_template", 0.92))

    elif kind == "company":
        comp = make_entity(fields["company"], "Company", src,
                           {"scale": fields.get("scale", "")}, 0.97)
        if fields.get("industry"):
            industry = next((i for i in INDUSTRY_VOCAB if i in fields["industry"]),
                            fields["industry"])
            triples.append(make_triple(comp, "BELONG", make_entity(industry, "Industry", src),
                                       src, "field_template", 0.93))
        if fields.get("city"):
            triples.append(make_triple(comp, "LOCATED", make_entity(fields["city"], "City", src),
                                       src, "field_template", 0.93))
        if fields.get("rule"):
            triples.append(make_triple(comp, "APPLY", make_entity(fields["rule"], "Rule", src),
                                       src, "field_template", 0.94))
        for job_name in fields.get("open_jobs", []):
            job = make_entity(job_name, "Job", src, {}, 0.9)
            triples.append(make_triple(comp, "PUBLISH", job, src, "field_template", 0.9))

    elif kind == "candidate":
        cand = make_entity(fields.get("candidate", "求职者"), "Candidate", src,
                           {"experience": fields.get("experience", "")}, 0.95)
        for skill in fields.get("candidate_skills", []):
            triples.append(make_triple(cand, "HAS", make_entity(skill, "Skill", src),
                                       src, "field_template", 0.93))
        if fields.get("expect_job"):
            triples.append(make_triple(cand, "EXPECT", make_entity(fields["expect_job"], "Job", src),
                                       src, "field_template", 0.9))
        if fields.get("expect_city"):
            triples.append(make_triple(cand, "EXPECT", make_entity(fields["expect_city"], "City", src),
                                       src, "field_template", 0.9))

    elif kind == "rule":
        comps = find_companies(doc["text"])
        rules = [r for r in ontology.RULE_KEYWORDS if r in doc["text"]]
        for rule in rules:
            for comp in comps:
                triples.append(make_triple(make_entity(comp, "Company", src),
                                           "APPLY", make_entity(rule, "Rule", src),
                                           src, "field_template", 0.88))

    elif kind == "process":
        steps = [s for s in PROCESS_STEPS if s in doc["text"]]
        for a, b in zip(steps, steps[1:]):
            triples.append(make_triple(make_entity(a, "Process", src), "NEXT",
                                       make_entity(b, "Process", src), src,
                                       "field_template", 0.85))
    return triples


# ------------------------- 句式模板抽取 -------------------------
PUBLISH_PAT = re.compile(
    r"([\u4e00-\u9fa5A-Za-z0-9]{2,20}?(?:股份有限公司|有限公司|集团|公司))"
    r"[^。；\n]{0,10}(?:发布|招聘|诚聘|在招)[^。；\n]{0,6}?"
    r"([\u4e00-\u9fa5A-Za-z0-9\+\#\.]{2,18}?(?:工程师|经理|专员|主管|分析师|设计师|顾问|架构师|实习生|研究员|运营))")
RULE_PAT = re.compile(
    r"([\u4e00-\u9fa5A-Za-z0-9]{2,20}?(?:股份有限公司|有限公司|集团|公司))"
    r"[^。；\n]{0,12}(?:适用|执行|遵循)[^。；\n]{0,6}?"
    r"([\u4e00-\u9fa5]{2,20}?(?:规范|制度|规定|条例))")
SALARY_PAT = re.compile(
    r"([\u4e00-\u9fa5A-Za-z0-9\+\#\.]{2,18}?(?:工程师|经理|专员|主管|分析师|设计师|顾问))"
    r"[^。；\n]{0,12}?(?:月薪|薪资|年薪|提供)[^。；\n]{0,6}?"
    r"(\d{1,3}(?:\.\d)?\s*[kK千]\s*(?:-|~|到|至)\s*\d{1,3}(?:\.\d)?\s*[kK千]|\d{3,6}\s*(?:-|~|到|至)\s*\d{3,6}\s*元)")
CANDIDATE_PAT = re.compile(
    r"求职者[：:]?\s*([\u4e00-\u9fa5]{2,4})[^。；\n]{0,20}?(?:具备|掌握|熟悉)[^。；\n]{0,4}?"
    r"([^。；\n]{2,60})")
# 以下三条为保守模式：仅在文本块中能唯一识别职位、且捕获值命中领域词表时才生成三元组，
# 宁缺毋滥，避免引入噪声
WORK_CITY_PAT = re.compile(r"工作地点[:：]?\s*([\u4e00-\u9fa5]{2,4})(?![\u4e00-\u9fa5])")
SKILL_PREFER_PAT = re.compile(r"熟悉\s*([\u4e00-\u9fa5A-Za-z0-9\+\#\.]{2,15}?)\s*优先")
EDU_REQ_PAT = re.compile(r"学历(?:要求)?[:：]?\s*(博士|硕士|本科|大专)")


def extract_from_chunk(chunk: dict, doc: dict) -> list[dict]:
    """句式模板：对自由文本句子做关系抽取。"""
    text = chunk["text"]
    src = _source(doc, chunk, text)
    triples: list[dict] = []

    for m in PUBLISH_PAT.finditer(text):
        comp, job = canonical_name(m.group(1)), trim_job(m.group(2))
        if not job:
            continue
        triples.append(make_triple(make_entity(comp, "Company", src),
                                   "PUBLISH", make_entity(job, "Job", src),
                                   src, "sentence_template", 0.86))
    for m in RULE_PAT.finditer(text):
        comp, rule = canonical_name(m.group(1)), canonical_name(m.group(2))
        triples.append(make_triple(make_entity(comp, "Company", src),
                                   "APPLY", make_entity(rule, "Rule", src),
                                   src, "sentence_template", 0.84))
    for m in SALARY_PAT.finditer(text):
        job, raw = trim_job(m.group(1)), m.group(2)
        if not job:
            continue
        name, props = normalize_salary(raw)
        triples.append(make_triple(make_entity(job, "Job", src),
                                   "OFFER", make_entity(name, "Salary", src, props),
                                   src, "sentence_template", 0.84))
    for m in CANDIDATE_PAT.finditer(text):
        cand, tail = canonical_name(m.group(1)), m.group(2)
        skills = find_vocab(tail, SKILL_VOCAB)
        for skill in skills:
            triples.append(make_triple(make_entity(cand, "Candidate", src),
                                       "HAS", make_entity(skill, "Skill", src),
                                       src, "sentence_template", 0.8))

    # 技能共现：同一句出现 >=2 个技能时，可用于后续 Apriori 候选（弱关系，仅标记）
    jobs_in_text = find_jobs(text)
    skills_in_text = find_vocab(text, SKILL_VOCAB)

    # 保守句式补充：仅在能唯一确定职位主体时，抽取工作地点/优先技能/学历要求
    if len(jobs_in_text) == 1:
        job_entity = make_entity(jobs_in_text[0], "Job", src)
        for m in WORK_CITY_PAT.finditer(text):
            city = next((c for c in CITY_VOCAB if c in m.group(1)), None)
            if city:
                triples.append(make_triple(job_entity, "LOCATED",
                                           make_entity(city, "City", src),
                                           src, "sentence_template", 0.8))
        for m in SKILL_PREFER_PAT.finditer(text):
            for skill in find_vocab(m.group(1), SKILL_VOCAB):
                triples.append(make_triple(job_entity, "REQUIRE",
                                           make_entity(skill, "Skill", src),
                                           src, "sentence_template", 0.78))
        for m in EDU_REQ_PAT.finditer(text):
            triples.append(make_triple(job_entity, "NEED_EDU",
                                       make_entity(m.group(1), "Education", src),
                                       src, "sentence_template", 0.8))

    for job in jobs_in_text[:2]:
        for skill in skills_in_text:
            triples.append(make_triple(make_entity(job, "Job", src),
                                       "REQUIRE", make_entity(skill, "Skill", src),
                                       src, "sentence_template", 0.72))
    return triples


# ------------------------- 规则约束 -------------------------
def validate_triple(t: dict) -> tuple[bool, str]:
    """本体校验：类型合法性 + 泛化名词过滤 + 自环过滤。"""
    s, o = t["subject"], t["object"]
    if norm_name(s) == norm_name(o):
        return False, "自环"
    if any(norm_name(x) in GENERIC_NOUNS for x in (s, o)):
        return False, "泛化名词"
    if len(norm_name(s)) < 2 or len(norm_name(o)) < 2:
        return False, "名称过短"
    # 仅由职位后缀构成的实体（如"工程师""经理"）属于泛化误识
    for name, etype in ((s, t["subject_type"]), (o, t["object_type"])):
        if etype == "Job" and norm_name(name) in {x.lower() for x in JOB_SUFFIX}:
            return False, "泛化职位名"
    if not allowed(t["relation"], t["subject_type"], t["object_type"]):
        return False, "类型约束不满足"
    if t["relation"] == "PUBLISH" and not COMPANY_RE.search(s):
        return False, "发布主体非企业"
    return True, ""


def dedupe(triples: list[dict]) -> list[dict]:
    seen = {}
    for t in triples:
        key = (t["subject_type"], norm_name(t["subject"]), t["relation"],
               t["object_type"], norm_name(t["object"]))
        old = seen.get(key)
        if old is None or t["confidence"] > old["confidence"]:
            if old:
                t = {**t, "sources": old.get("sources", []) + [t["source"]]}
            seen[key] = t
        else:
            old.setdefault("sources", [old["source"]]).append(t["source"])
    for t in seen.values():
        t.setdefault("sources", [t["source"]])
    return list(seen.values())


def extract(chunks: list[dict], docs: list[dict], llm=None) -> dict:
    """协同抽取入口：返回三元组、统计与三层贡献计数。"""
    doc_map = {d["doc_id"]: d for d in docs}
    triples: list[dict] = []
    stats = {"field": 0, "sentence": 0, "fewshot": 0, "rejected": 0, "reject_reasons": {}}

    for doc in docs:
        field_triples = extract_from_fields(doc)
        stats["field"] += len(field_triples)
        triples.extend(field_triples)

    for chunk in chunks:
        doc = doc_map.get(chunk["doc_id"])
        if not doc:
            continue
        sent_triples = extract_from_chunk(chunk, doc)
        stats["sentence"] += len(sent_triples)
        triples.extend(sent_triples)

    if llm is not None and getattr(llm, "available", False):
        for chunk in chunks[:20]:
            doc = doc_map.get(chunk["doc_id"])
            got = llm.few_shot_extract(chunk["text"])
            for t in got:
                triples.append(t)
                stats["fewshot"] += 1

    valid = []
    for t in triples:
        ok, reason = validate_triple(t)
        if ok:
            valid.append(t)
        else:
            stats["rejected"] += 1
            stats["reject_reasons"][reason] = stats["reject_reasons"].get(reason, 0) + 1

    merged = dedupe(valid)
    stats["raw"] = len(triples)
    stats["kept"] = len(merged)
    return {"triples": merged, "stats": stats}
