"""文本处理：文档解析、句子切分、MapReduce 文本块生成、TF-IDF 评分。

该模块只做纯文本计算，不涉及图谱存储，便于单独测试。
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import jieba

from . import config
from .ontology import CITY_VOCAB, INDUSTRY_VOCAB, PROCESS_STEPS, SKILL_VOCAB, STOPWORDS

# 加载招聘领域词典，防止 "Spring Boot"、"自然语言处理" 等领域词被 jieba 切碎
for _w in (*SKILL_VOCAB, *INDUSTRY_VOCAB, *CITY_VOCAB, *PROCESS_STEPS):
    jieba.add_word(_w)

# 结构化字段标签 -> 规范键名
FIELD_ALIASES = {
    "职位名称": "job_name", "职位": "job_name", "岗位名称": "job_name",
    "所属企业": "company", "企业名称": "company", "公司": "company",
    "企业": "company", "招聘企业": "company",
    "工作城市": "city", "城市": "city", "工作地点": "city", "总部城市": "city",
    "薪资范围": "salary", "薪资": "salary", "月薪": "salary",
    "学历要求": "education", "学历": "education",
    "经验要求": "experience", "工作经验": "experience",
    "技能要求": "skills", "技能": "skills", "任职要求": "skills",
    "招聘流程": "process", "流程": "process",
    "企业规模": "scale", "规模": "scale",
    "所属行业": "industry", "行业": "industry",
    "招聘规范": "rule", "适用规范": "rule", "规范": "rule",
    "在招职位": "open_jobs",
    "求职者": "candidate", "姓名": "candidate",
    "具备技能": "candidate_skills",
    "期望职位": "expect_job", "期望城市": "expect_city",
    "职位描述": "description", "岗位职责": "description", "工作内容": "description",
}

FIELD_LINE = re.compile(r"^\s*([\u4e00-\u9fa5A-Za-z]{2,8})\s*[:：]\s*(.+?)\s*$")
LIST_SPLIT = re.compile(r"[、，,;；/|]|→|->")


def normalize(text: str) -> str:
    """统一标点与空白，便于模板匹配。"""
    text = text.replace("\u3000", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def load_documents(doc_dir: Path | None = None) -> list[dict]:
    """读取语料目录下所有 .txt（UTF-8）。"""
    doc_dir = doc_dir or config.DOC_DIR
    docs = []
    for path in sorted(doc_dir.glob("*.txt")):
        text = path.read_text(encoding="utf-8")
        title = text.splitlines()[0].strip() if text.strip() else path.stem
        docs.append({
            "doc_id": path.stem,
            "title": title.lstrip("# ").strip() or path.stem,
            "path": str(path),
            "text": text,
            "chars": len(text),
        })
    return docs


def split_sentences(text: str) -> list[str]:
    """按中英文句末标点切句，保留句子内容。"""
    parts = re.split(r"(?<=[。！？!?；;])\s*|\n+", text)
    return [p.strip() for p in parts if p and p.strip()]


def split_chunks(text: str, size: int | None = None, overlap: int | None = None) -> list[str]:
    """句子感知的定长分块（带重叠），避免把一句话截断。

    这是 Mapper 的核心逻辑：输入一段文档文本，输出若干文本块。
    """
    size = size or config.CHUNK_SIZE
    overlap = overlap if overlap is not None else config.CHUNK_OVERLAP
    sents = split_sentences(text)
    chunks: list[str] = []
    buf = ""
    for sent in sents:
        if len(sent) > size:                     # 超长句按窗口硬切
            if buf:
                chunks.append(buf)
                buf = ""
            step = max(1, size - overlap)
            for i in range(0, len(sent), step):
                chunks.append(sent[i:i + size])
            continue
        if len(buf) + len(sent) + 1 <= size:
            buf = f"{buf}{sent}" if not buf else f"{buf} {sent}"
        else:
            chunks.append(buf)
            tail = buf[-overlap:] if overlap > 0 else ""
            buf = f"{tail} {sent}".strip()
    if buf:
        chunks.append(buf)
    return [c for c in (normalize(x) for x in chunks) if len(c) >= 8]


def tokenize(text: str) -> list[str]:
    """jieba 分词 + 停用词过滤 + 英文小写化。"""
    tokens = []
    for w in jieba.lcut(text):
        w = w.strip().lower()
        if len(w) < 2 or w in STOPWORDS:
            continue
        if re.fullmatch(r"[\W_]+", w):
            continue
        tokens.append(w)
    return tokens


def parse_fields(text: str) -> dict:
    """解析"字段：值"形态的半结构化文档，返回规范字段字典。

    技能、在招职位等列表字段切分为 list；其余为字符串。
    """
    result: dict = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        m = FIELD_LINE.match(line)
        if not m:
            continue
        label, value = m.group(1), m.group(2).strip()
        key = FIELD_ALIASES.get(label)
        if not key:
            continue
        if key in {"skills", "candidate_skills", "open_jobs"}:
            items = [normalize(x) for x in LIST_SPLIT.split(value) if normalize(x)]
            if items:
                result[key] = items
        elif key in {"process"}:
            items = [normalize(x) for x in LIST_SPLIT.split(value) if normalize(x)]
            if items:
                result[key] = items
        else:
            if value and key not in result:
                result[key] = value
    return result


def doc_kind(fields: dict, text: str) -> str:
    """判断文档类型，用于选择不同的抽取模板。"""
    if "candidate" in fields or "candidate_skills" in fields:
        return "candidate"
    if "job_name" in fields:
        return "job"
    if "company" in fields and "open_jobs" in fields:
        return "company"
    if "rule" in fields or "招聘规范" in text or "制度" in text:
        return "rule"
    if any(step in text for step in ("简历筛选", "面试", "录用")):
        return "process"
    return "article"


# ----------------------------- TF-IDF -----------------------------
@dataclass
class TFIDFModel:
    """极简 TF-IDF：idf 由全语料统计，score 用于文本块排序与关键词提取。"""
    n_docs: int = 0
    df: Counter = field(default_factory=Counter)
    idf: dict = field(default_factory=dict)
    avg_len: float = 1.0

    def fit(self, texts: list[str]) -> "TFIDFModel":
        self.df.clear()
        tokenized = []
        total = 0
        for text in texts:
            toks = set(tokenize(text))
            tokenized.append(toks)
            total += max(1, len(tokenize(text)))
            for t in toks:
                self.df[t] += 1
        self.n_docs = len(texts)
        self.avg_len = total / max(1, len(texts))
        self.idf = {t: math.log((self.n_docs + 1) / (c + 1)) + 1.0
                    for t, c in self.df.items()}
        return self

    def idf_of(self, token: str) -> float:
        return self.idf.get(token, math.log(self.n_docs + 1) + 1.0)

    def vector(self, text: str) -> dict:
        toks = tokenize(text)
        if not toks:
            return {}
        counter = Counter(toks)
        total = len(toks)
        return {t: (c / total) * self.idf_of(t) for t, c in counter.items()}

    def keywords(self, text: str, top_k: int | None = None) -> list[tuple[str, float]]:
        vec = self.vector(text)
        top_k = top_k or config.TOP_KEYWORDS
        return sorted(vec.items(), key=lambda x: -x[1])[:top_k]

    def score(self, text: str) -> float:
        """文本块评分：关键词权重之和 / sqrt(长度)，抑制长文本优势。

        公式：score(d) = Σ_{t∈topK(d)} tfidf(t,d) / sqrt(|d|)
        """
        kws = self.keywords(text)
        if not kws:
            return 0.0
        return round(sum(v for _, v in kws) / math.sqrt(max(1, len(tokenize(text)))), 4)
