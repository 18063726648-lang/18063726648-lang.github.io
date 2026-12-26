"""真实招聘大数据接入适配器（Excel 转换后的 JSONL 语料）。

数据流：scratch/import_excel.py（流式转换 xlsx）→ data/real/jobs.jsonl → 本模块
- iter_jobs / sample_jobs：流式读取与水塘抽样（内存 O(n)，与语料规模无关）
- job_document：结构化字段 → "字段：值" 模板文档，复用现有字段模板抽取链路
- job_triples：结构化字段直接映射本体三元组（Company-PUBLISH-Job-LOCATED-City 等），
  职位描述经技能词表扫描生成 REQUIRE 关系，保证每个职位都有技能证据
"""
from __future__ import annotations

import json
import os
import random
import re
from collections import Counter
from pathlib import Path

from . import config
from .extractor import normalize_salary
from .ontology import EDU_VOCAB, INDUSTRY_VOCAB, SKILL_VOCAB

JOBS_FILE = Path(os.getenv("REAL_JOBS_JSONL", str(config.DATA_DIR / "real" / "jobs.jsonl")))
DEFAULT_GRAPH_JOBS = int(os.getenv("REAL_JOBS_GRAPH", "8000"))      # 入图谱的职位数
DEFAULT_EXTRACT_DOCS = int(os.getenv("REAL_EXTRACT_DOCS", "2500"))  # 走抽取流水线的文档数
DESC_MAX_CHARS = 180               # Job.description 属性截断长度，控制状态文件体积
SKILL_SCAN_EXTRA = [               # 真实语料高频技能补充词表
    "数据挖掘", "大数据", "自然语言处理", "计算机视觉", "人脸识别", "自动驾驶",
    "虚拟现实", "人机交互", "语音识别", "推荐系统", "数据仓库", "数据治理",
    "数字孪生", "智能驾驶", "机器人", "深度学习", "机器学习", "强化学习",
]
_SKILL_SCAN = sorted({s.lower() for s in SKILL_VOCAB + SKILL_SCAN_EXTRA},
                     key=len, reverse=True)
_EDU_ORDER = sorted(EDU_VOCAB, key=len, reverse=True)


def available() -> bool:
    return JOBS_FILE.exists() and JOBS_FILE.stat().st_size > 0


def iter_jobs(limit: int | None = None):
    """逐行流式读取 JSONL，异常行跳过。"""
    if not available():
        return
    with JOBS_FILE.open(encoding="utf-8") as f:
        for i, line in enumerate(f):
            if limit is not None and i >= limit:
                break
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def sample_jobs(n: int, seed: int = 42) -> list[dict]:
    """按工作城市分层的水塘抽样（两遍扫描，内存 O(n)，固定种子可复现）。

    第一遍统计各城市语料占比并计算比例配额，第二遍对各层独立水塘抽样。
    相比均匀抽样，样本的城市分布与全量语料一致：既不稀释头部城市，
    也保证长尾城市按占比获得样本。"""
    rng = random.Random(seed)
    counts: Counter[str] = Counter()
    total = 0
    for job in iter_jobs():
        city = (job.get("工作城市") or "").strip() or "未知"
        counts[city] += 1
        total += 1
    if total == 0:
        return []
    if total <= n:
        return list(iter_jobs())
    # 比例配额，每层至少 1；超出 n 的部分从最大层依次扣减
    quotas = {c: max(1, round(n * cnt / total)) for c, cnt in counts.items()}
    excess = sum(quotas.values()) - n
    for city in sorted(quotas, key=lambda c: -quotas[c]):
        if excess <= 0:
            break
        cut = min(excess, quotas[city] - 1)
        quotas[city] -= cut
        excess -= cut
    reservoirs: dict[str, list[dict]] = {c: [] for c in quotas}
    seen: Counter[str] = Counter()
    for job in iter_jobs():
        city = (job.get("工作城市") or "").strip() or "未知"
        q = quotas.get(city)
        if not q:
            continue
        i = seen[city]
        seen[city] += 1
        res = reservoirs[city]
        if len(res) < q:
            res.append(job)
        else:
            j = rng.randint(0, i)
            if j < q:
                res[j] = job
    out = [job for res in reservoirs.values() for job in res]
    rng.shuffle(out)
    return out


# 初级分类里的噪声特征：职位词/类别词泄漏，不能作为行业
_INDUSTRY_REJECT = re.compile(
    r"工程师|分析师|架构师|设计师|专员|经理|开发|测试|运维|产品|管理员|师<|全职|实习|兼职|不限|招聘")
_INDUSTRY_MAX_LEN = 14


def _industry_of(job: dict) -> str:
    """行业取值：优先干净的初级分类，否则回退到人工智能关键词首段。"""
    raw = (job.get("初级分类") or "").strip()
    if raw:
        if "<" in raw:                       # 形如 "数据分析师<数据库管理" 的脏值
            raw = raw.split("<")[0].strip()
        if (raw and len(raw) <= _INDUSTRY_MAX_LEN
                and not _INDUSTRY_REJECT.search(raw)):
            return raw
    kw = (job.get("人工智能关键词") or "").strip()
    seg = kw.split("，")[0].strip()
    if seg and len(seg) <= _INDUSTRY_MAX_LEN and not _INDUSTRY_REJECT.search(seg):
        return seg
    return ""


def _salary_raw(job: dict) -> str | None:
    """薪资口径归一：统一输出"元/月"。

    源数据字段名为最低/最高月薪，但存在年包混入（如 240000-480000）：
    最低值 ≥ 10万的记录按年包折算为月薪（÷12），保证聚合时量纲一致。
    """
    mn, mx = job.get("最低月薪"), job.get("最高月薪")
    if not isinstance(mn, int) or not 0 < mn < 10 ** 6:
        return None
    if not isinstance(mx, int) or mx < mn or mx >= 10 ** 6:
        mx = None
    if mn >= 100000:                 # 年包折算
        mn = mn // 12
        mx = mx // 12 if isinstance(mx, int) else None
    if isinstance(mx, int):
        return f"{mn}-{mx}元/月"
    return f"{mn}元/月"


def scan_skills(text: str) -> list[str]:
    """技能词表扫描（大小写不敏感，长词优先避免 'spring boot' 被 'spring' 截断）。"""
    if not text:
        return []
    low = text.lower()
    hits = [s for s in _SKILL_SCAN if s in low]
    # 恢复词表原大小写（保持 Java/Spring Boot 等展示形式）
    canon = {s.lower(): s for s in SKILL_VOCAB + SKILL_SCAN_EXTRA}
    return [canon.get(s, s) for s in hits]


def job_document(job: dict, idx: int) -> dict:
    """结构化行 → 字段模板文档（与 sample_docs 的职位文档同构）。"""
    lines = []
    if job.get("招聘岗位"):
        lines.append(f"职位：{job['招聘岗位']}")
    if job.get("企业名称"):
        lines.append(f"企业名称：{job['企业名称']}")
    if job.get("工作城市"):
        lines.append(f"工作城市：{job['工作城市']}")
    raw = _salary_raw(job)
    if raw:
        lines.append(f"薪资范围：{raw}")
    if job.get("学历要求"):
        lines.append(f"学历要求：{job['学历要求']}")
    if job.get("要求经验"):
        lines.append(f"经验要求：{job['要求经验']}")
    if job.get("招聘人数"):
        lines.append(f"招聘人数：{job['招聘人数']}")
    if job.get("招聘类别"):
        lines.append(f"招聘类别：{job['招聘类别']}")
    ind = _industry_of(job)
    if ind:
        lines.append(f"所属行业：{ind}")
    desc = re.sub(r"\s+", " ", str(job.get("职位描述", ""))).strip()
    if desc:
        lines.append(f"职位描述：{desc[:DESC_MAX_CHARS]}{'…' if len(desc) > DESC_MAX_CHARS else ''}")
    title = f"真实职位_{idx}_{(job.get('招聘岗位') or '未知岗位')[:24]}"
    text = "\n".join(lines)
    return {"doc_id": f"real_{idx}", "title": title, "path": str(JOBS_FILE),
            "text": text, "chars": len(text)}


def job_triples(job: dict, idx: int) -> list[dict]:
    """结构化字段 → 本体三元组（类型合法性与 store 的本体校验一致）。"""
    src = {"doc_id": f"real_{idx}", "doc_title": f"真实招聘数据第{idx + 1}条",
           "chunk_index": 0, "quote": f"{job.get('企业名称', '')} {job.get('招聘岗位', '')}"}
    triples: list[dict] = []
    job_name = (job.get("招聘岗位") or "").strip()
    company_name = (job.get("企业名称") or "").strip()
    if not job_name:
        return triples

    job_props = {"experience": job.get("要求经验", ""),
                 "description": (job.get("职位描述") or "")[:DESC_MAX_CHARS],
                 "headcount": job.get("招聘人数", ""),
                 "employment_type": job.get("招聘类别", ""),
                 "district": job.get("工作区域", ""),
                 "publish_date": job.get("招聘发布日期", ""),
                 "close_date": job.get("招聘结束日期", ""),
                 "keyword": job.get("人工智能关键词", ""),
                 "from_platform": job.get("来源平台") or job.get("来源", "")}
    job_ent = {"name": job_name, "type": "Job", "props": job_props,
               "aliases": [], "sources": [src], "confidence": 0.98}

    if company_name:
        comp_ent = {"name": company_name, "type": "Company",
                    "props": {"location": job.get("公司地点", "")},
                    "aliases": [], "sources": [src], "confidence": 0.98}
        triples.append({"subject": comp_ent["name"], "subject_type": "Company",
                        "subject_props": comp_ent["props"], "relation": "PUBLISH",
                        "object": job_ent["name"], "object_type": "Job",
                        "object_props": job_props, "source": src,
                        "method": "structured_mapping", "confidence": 0.98})
        ind = _industry_of(job)
        if ind:
            industry = next((i for i in INDUSTRY_VOCAB if i in ind), ind)
            triples.append({"subject": company_name, "subject_type": "Company",
                            "subject_props": comp_ent["props"], "relation": "BELONG",
                            "object": industry, "object_type": "Industry",
                            "object_props": {}, "source": src,
                            "method": "structured_mapping", "confidence": 0.93})

    city = (job.get("工作城市") or "").strip()
    if city:
        triples.append({"subject": job_name, "subject_type": "Job",
                        "subject_props": job_props, "relation": "LOCATED",
                        "object": city, "object_type": "City", "object_props": {},
                        "source": src, "method": "structured_mapping", "confidence": 0.95})

    raw = _salary_raw(job)
    if raw:
        name, props = normalize_salary(raw)
        triples.append({"subject": job_name, "subject_type": "Job",
                        "subject_props": job_props, "relation": "OFFER",
                        "object": name, "object_type": "Salary",
                        "object_props": props, "source": src,
                        "method": "structured_mapping", "confidence": 0.96})

    edu_raw = (job.get("学历要求") or "").strip()
    if edu_raw:
        edu = next((e for e in _EDU_ORDER if e in edu_raw), edu_raw[:6])
        triples.append({"subject": job_name, "subject_type": "Job",
                        "subject_props": job_props, "relation": "NEED_EDU",
                        "object": edu, "object_type": "Education", "object_props": {},
                        "source": src, "method": "structured_mapping", "confidence": 0.93})

    for skill in dict.fromkeys(scan_skills(str(job.get("职位描述", "")))):
        triples.append({"subject": job_name, "subject_type": "Job",
                        "subject_props": job_props, "relation": "REQUIRE",
                        "object": skill, "object_type": "Skill", "object_props": {},
                        "source": src, "method": "skill_lexicon", "confidence": 0.85})
    return triples
