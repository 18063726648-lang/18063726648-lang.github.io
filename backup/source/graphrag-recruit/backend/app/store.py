"""图谱存储层：内存图为主查询副本，Neo4j 为持久化镜像。

设计说明：
- 所有读写走统一 `GraphStore` 接口，保证无 Neo4j 环境也能完整演示；
- 当 Neo4j 可连接时，每次写操作同步镜像到 Neo4j（节点标签为实体类型，关系类型为关系编码），
  可通过 `/api/graph/cypher` 直接执行 Cypher；连接失败自动降级为纯内存模式并在健康检查中标注。
"""
from __future__ import annotations

import difflib
import json
import shutil
import threading
import time
import uuid
from collections import deque
from pathlib import Path

import networkx as nx

from . import config
from .extractor import canonical_name, norm_name
from .ontology import ENTITY_TYPES, SKILL_SYNONYMS, entity_label, relation_label
from .textproc import tokenize


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def _merge_sources(old: list[dict], new: list[dict]) -> list[dict]:
    seen = {(s.get("doc_id"), s.get("chunk_index")) for s in old}
    out = list(old)
    for s in new or []:
        key = (s.get("doc_id"), s.get("chunk_index"))
        if key not in seen:
            out.append(s)
            seen.add(key)
    return out[:20]   # 控制单实体来源数量，避免状态文件膨胀


class GraphStore:
    def __init__(self, state_file: Path | None = None, mirror=None):
        self.state_file = state_file or config.STATE_FILE
        self.lock = threading.RLock()
        self.entities: dict[str, dict] = {}
        self.relations: dict[str, dict] = {}
        # 大规模数据下的查询索引（不落盘，load/reset 后重建）
        self._by_key: dict[tuple[str, str], str] = {}    # (类型, 规范名) -> 实体 id
        self._by_edge: dict[tuple[str, str, str], str] = {}  # (主体, 客体, 类型) -> 关系 id
        self._adj: dict[str, set[str]] = {}              # 实体 id -> 关联关系 id 集合
        # 实体链接倒排索引：特征键（规范名/别名/token/字符bigram） -> 实体 id 集合。
        # search_entities 先用它把候选从全量 1.3 万收窄到数百，再逐一算相似度，
        # 避免每次问答对全图做 difflib/jieba 的 O(N) 扫描。
        self._inv: dict[str, set[str]] = {}
        self._inv_keys: dict[str, set[str]] = {}         # 实体 id -> 其特征键（增量维护用）
        self.mirror = mirror
        self.backend = "memory"
        self.autosave = False          # 批量构建时关闭，避免每次写入全量落盘
        self._communities: list[dict] | None = None
        self.load()
        if self.mirror and getattr(self.mirror, "available", False):
            self.backend = "neo4j+memory"

    def _rebuild_indices(self) -> None:
        self._by_key = {(e["type"], e["norm"]): eid for eid, e in self.entities.items()}
        self._by_edge = {(r["subject"], r["object"], r["type"]): rid
                         for rid, r in self.relations.items()}
        self._adj = {}
        for rid, r in self.relations.items():
            self._adj.setdefault(r["subject"], set()).add(rid)
            self._adj.setdefault(r["object"], set()).add(rid)
        self._inv = {}
        self._inv_keys = {}
        for e in self.entities.values():
            self._index_entity(e)

    # ------------------------- 实体链接倒排索引 -------------------------
    @staticmethod
    def _index_keys(e: dict) -> set[str]:
        """实体的索引特征键：规范名/别名整串 + jieba token + 字符 bigram。

        bigram 能同时覆盖"name 是 query 子串"与"query 是 name 子串"两种情形，
        与 search_entities 的打分口径保持一致。"""
        keys: set[str] = set()
        for nm in [e["name"], *e.get("aliases", [])]:
            n = norm_name(nm)
            if not n:
                continue
            keys.add("n:" + n)
            for tok in tokenize(nm):
                keys.add("t:" + tok)
            if len(n) == 1:
                keys.add("b:" + n)
            else:
                for i in range(len(n) - 1):
                    keys.add("b:" + n[i:i + 2])
        return keys

    def _index_entity(self, e: dict) -> None:
        self._unindex_entity(e["id"])
        keys = self._index_keys(e)
        self._inv_keys[e["id"]] = keys
        for k in keys:
            self._inv.setdefault(k, set()).add(e["id"])

    def _unindex_entity(self, entity_id: str) -> None:
        old = self._inv_keys.pop(entity_id, None)
        for k in old or ():
            bucket = self._inv.get(k)
            if bucket is not None:
                bucket.discard(entity_id)
                if not bucket:
                    self._inv.pop(k, None)

    def _candidate_ids(self, q: str, q_tokens: set[str],
                       syn_norms: set[str], cap: int = 300) -> list[str]:
        """用倒排索引召回候选实体 id，按命中特征权重截断到 cap 个。"""
        hits: dict[str, float] = {}

        def _add(key: str, w: float) -> None:
            for eid in self._inv.get(key, ()):
                hits[eid] = hits.get(eid, 0.0) + w

        _add("n:" + q, 8.0)
        for s in syn_norms:
            _add("n:" + s, 8.0)
        for t in q_tokens:
            _add("t:" + t, 2.0)
        if len(q) == 1:
            _add("b:" + q, 1.0)
        else:
            for i in range(len(q) - 1):
                _add("b:" + q[i:i + 2], 1.0)
        ranked = sorted(hits.items(), key=lambda x: -x[1])
        return [eid for eid, _ in ranked[:cap]]

    # ------------------------- 持久化 -------------------------
    def load(self) -> bool:
        if not self.state_file.exists():
            return False
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            self.entities = data.get("entities", {})
            self.relations = data.get("relations", {})
            self._rebuild_indices()
            return True
        except Exception:
            self.entities, self.relations = {}, {}
            self._rebuild_indices()
            return False

    def save(self) -> None:
        with self.lock:
            payload = {
                "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "entities": self.entities,
                "relations": self.relations,
            }
            text = json.dumps(payload, ensure_ascii=False)
            tmp = self.state_file.with_suffix(".tmp")
            tmp.write_text(text, encoding="utf-8")
            try:
                tmp.replace(self.state_file)
            except OSError:
                # Windows 下目标文件可能被占用，退化为直接覆盖
                shutil.copyfile(tmp, self.state_file)
                tmp.unlink(missing_ok=True)

    def _maybe_save(self) -> None:
        if self.autosave:
            self.save()

    def reset(self) -> None:
        with self.lock:
            self.entities.clear()
            self.relations.clear()
            self._rebuild_indices()
            self._communities = None
        self.save()
        if self.mirror:
            self.mirror.clear()

    # ------------------------- 写操作 -------------------------
    def upsert_entity(self, name: str, etype: str, props: dict | None = None,
                      aliases: list[str] | None = None, source: dict | None = None,
                      confidence: float = 0.9) -> dict:
        name = canonical_name(name)
        key = norm_name(name)
        if etype not in ENTITY_TYPES or not key:
            raise ValueError(f"非法实体类型或名称: {etype}/{name}")
        with self.lock:
            found = self.entities.get(self._by_key.get((etype, key)))
            now = time.strftime("%Y-%m-%d %H:%M:%S")
            if found:
                entity = found
                entity["sources"] = _merge_sources(entity["sources"], [source] if source else [])
                entity["confidence"] = round(max(entity["confidence"], confidence), 3)
                for a in aliases or []:
                    a = canonical_name(a)
                    if a and norm_name(a) != key and a not in entity["aliases"]:
                        entity["aliases"].append(a)
                for pk, pv in (props or {}).items():
                    if pv in (None, "", []):
                        continue
                    if pk in entity["props"] and entity["props"][pk] not in (None, "", pv):
                        versions = entity.setdefault("_prop_versions", [])
                        versions.append({"prop": pk, "old": entity["props"][pk], "new": pv,
                                         "source": (source or {}).get("doc_id", "")})
                        if len(versions) > 20:   # 控制属性冲突版本数量
                            del versions[:-20]
                    entity["props"][pk] = pv
                entity["updated_at"] = now
            else:
                entity = {
                    "id": _new_id("e"),
                    "name": name,
                    "norm": key,
                    "type": etype,
                    "type_label": entity_label(etype),
                    "aliases": [canonical_name(a) for a in (aliases or []) if canonical_name(a)],
                    "props": {k: v for k, v in (props or {}).items() if v not in (None, "", [])},
                    "sources": [source] if source else [],
                    "confidence": round(confidence, 3),
                    "created_at": now,
                    "updated_at": now,
                    "version": 1,
                }
                self.entities[entity["id"]] = entity
                self._by_key[(etype, key)] = entity["id"]
            self._index_entity(entity)   # 名称/别名可能变化，增量重建该实体的索引项
            self._communities = None
            self._maybe_save()
        if self.mirror:
            self.mirror.push_entity(entity)
        return entity

    def upsert_relation(self, subject_id: str, object_id: str, rtype: str,
                        source: dict | None = None, confidence: float = 0.9,
                        props: dict | None = None, weight: float | None = None) -> dict:
        if subject_id == object_id:
            raise ValueError("不允许自环关系")
        with self.lock:
            if subject_id not in self.entities or object_id not in self.entities:
                raise ValueError("关系端点不存在")
            found = self.relations.get(self._by_edge.get((subject_id, object_id, rtype)))
            now = time.strftime("%Y-%m-%d %H:%M:%S")
            if found:
                rel = found
                rel["sources"] = _merge_sources(rel["sources"], [source] if source else [])
                rel["confidence"] = round(max(rel["confidence"], confidence), 3)
                rel["props"].update({k: v for k, v in (props or {}).items() if v is not None})
                rel["updated_at"] = now
            else:
                rel = {
                    "id": _new_id("r"),
                    "subject": subject_id,
                    "object": object_id,
                    "type": rtype,
                    "type_label": relation_label(rtype),
                    "props": props or {},
                    "sources": [source] if source else [],
                    "confidence": round(confidence, 3),
                    "weight": weight if weight is not None else round(confidence, 3),
                    "created_at": now,
                    "updated_at": now,
                }
                self.relations[rel["id"]] = rel
                self._by_edge[(subject_id, object_id, rtype)] = rel["id"]
                self._adj.setdefault(subject_id, set()).add(rel["id"])
                self._adj.setdefault(object_id, set()).add(rel["id"])
            self._communities = None
            self._maybe_save()
        if self.mirror:
            self.mirror.push_relation(rel)
        return rel

    def add_triple(self, t: dict) -> dict:
        """由抽取结果写入图谱（自动 upsert 两端实体）。"""
        subj = self.upsert_entity(t["subject"], t["subject_type"], t.get("subject_props"),
                                  source=t.get("source"), confidence=t["confidence"])
        obj = self.upsert_entity(t["object"], t["object_type"], t.get("object_props"),
                                 source=t.get("source"), confidence=t["confidence"])
        return self.upsert_relation(subj["id"], obj["id"], t["relation"],
                                    source=t.get("source"), confidence=t["confidence"])

    def delete_entity(self, entity_id: str) -> int:
        with self.lock:
            e = self.entities.get(entity_id)
            if not e:
                return 0
            rel_ids = list(self._adj.get(entity_id, ()))
            for rid in rel_ids:
                r = self.relations.pop(rid, None)
                if r:
                    self._by_edge.pop((r["subject"], r["object"], r["type"]), None)
                    other = r["object"] if r["subject"] == entity_id else r["subject"]
                    if other != entity_id:
                        self._adj.get(other, set()).discard(rid)
            self._adj.pop(entity_id, None)
            self._by_key.pop((e["type"], e["norm"]), None)
            del self.entities[entity_id]
            self._unindex_entity(entity_id)
            self._communities = None
        self._maybe_save()
        if self.mirror:
            self.mirror.push_delete_entity(entity_id)
        return len(rel_ids) + 1

    def delete_relation(self, relation_id: str) -> bool:
        with self.lock:
            r = self.relations.pop(relation_id, None)
            if not r:
                return False
            self._by_edge.pop((r["subject"], r["object"], r["type"]), None)
            self._adj.get(r["subject"], set()).discard(relation_id)
            self._adj.get(r["object"], set()).discard(relation_id)
            self._communities = None
        self._maybe_save()
        if self.mirror:
            self.mirror.push_delete_relation(relation_id)
        return True

    def update_entity(self, entity_id: str, patch: dict) -> dict | None:
        with self.lock:
            e = self.entities.get(entity_id)
            if not e:
                return None
            old_key = (e["type"], e["norm"])
            if "name" in patch and patch["name"]:
                e["name"] = canonical_name(patch["name"])
                e["norm"] = norm_name(e["name"])
            if "type" in patch and patch["type"] in ENTITY_TYPES:
                e["type"] = patch["type"]
                e["type_label"] = entity_label(patch["type"])
            if (e["type"], e["norm"]) != old_key:
                self._by_key.pop(old_key, None)
                self._by_key[(e["type"], e["norm"])] = entity_id
            if "props" in patch and isinstance(patch["props"], dict):
                e["props"].update({k: v for k, v in patch["props"].items() if v is not None})
            if "aliases" in patch and isinstance(patch["aliases"], list):
                e["aliases"] = [canonical_name(a) for a in patch["aliases"] if canonical_name(a)]
            e["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            e["version"] = e.get("version", 1) + 1
            self._index_entity(e)
            self._communities = None
        self._maybe_save()
        if self.mirror:
            self.mirror.push_entity(e)
        return e

    def update_relation(self, relation_id: str, patch: dict) -> dict | None:
        with self.lock:
            r = self.relations.get(relation_id)
            if not r:
                return None
            if "type" in patch and patch["type"]:
                self._by_edge.pop((r["subject"], r["object"], r["type"]), None)
                r["type"] = patch["type"]
                r["type_label"] = relation_label(patch["type"])
                self._by_edge[(r["subject"], r["object"], r["type"])] = relation_id
            if "props" in patch and isinstance(patch["props"], dict):
                r["props"].update(patch["props"])
            if "weight" in patch and patch["weight"] is not None:
                r["weight"] = float(patch["weight"])
            r["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self._maybe_save()
        if self.mirror:
            self.mirror.push_relation(r)
        return r

    # ------------------------- 读操作 -------------------------
    def get_entity(self, entity_id: str) -> dict | None:
        return self.entities.get(entity_id)

    def list_entities(self, etype: str | None = None, q: str | None = None,
                      limit: int = 50, offset: int = 0) -> dict:
        items = list(self.entities.values())
        if etype:
            items = [e for e in items if e["type"] == etype]
        if q:
            qn = norm_name(q)
            items = [e for e in items if qn in e["norm"]
                     or any(qn in norm_name(a) for a in e["aliases"])]
        items.sort(key=lambda e: -e["confidence"])
        total = len(items)
        page = items[offset:offset + limit]
        return {
            "total": total,
            "items": [{**e, "degree": self.degree(e["id"])} for e in page],
        }

    def degree(self, entity_id: str) -> int:
        return len(self._adj.get(entity_id, ()))

    def search_entities(self, text: str, limit: int = 10,
                        types: list[str] | None = None,
                        type_prior: dict | None = None) -> list[dict]:
        """实体链接的候选生成：名称/别名命中 + 字符相似 + 词重合 + 度数先验。"""
        q = norm_name(text)
        if not q:
            return []
        q_tokens = set(tokenize(text))
        # 技能缩写同义扩展（如查询含 "nlp" 时可命中"自然语言处理"实体）
        syn_norms = {norm_name(SKILL_SYNONYMS[t]) for t in q_tokens
                     if t in SKILL_SYNONYMS}
        if syn_norms:
            q_tokens |= syn_norms
        # 倒排索引先收窄候选（全量 1.3 万 -> 数百），相似度只在候选上计算
        pool = [self.entities[i] for i in self._candidate_ids(q, q_tokens, syn_norms)
                if i in self.entities]
        results = []
        for e in pool:
            if types and e["type"] not in types:
                continue
            score = 0.0
            lexical = 0.0
            name = e["norm"]
            if syn_norms and any(s == name or (len(s) >= 2 and s in name)
                                 for s in syn_norms):
                score = 0.85
                lexical = 0.85
            if name == q:
                score = 1.0
                lexical = 1.0
            elif name in q or q in name:
                sub = 0.55 + 0.35 * min(len(name), len(q)) / max(len(name), len(q))
                score = max(score, sub)
                lexical = max(lexical, sub)
            else:
                # 大规模实体下的剪枝：长度悬殊的字符串跳过昂贵的 difflib 计算
                if min(len(q), len(name)) / max(len(q), len(name)) >= 0.4:
                    sim = 0.65 * difflib.SequenceMatcher(None, q, name).ratio()
                    score = max(score, sim)
                    lexical = max(lexical, sim)
            for a in e["aliases"]:
                an = norm_name(a)
                if an and (an == q or an in q):
                    score = max(score, 0.9)
                    lexical = max(lexical, 0.9)
            e_tokens = set(tokenize(e["name"]))
            if q_tokens and e_tokens:
                overlap = len(q_tokens & e_tokens) / len(q_tokens)
                token_score = 0.5 * overlap + 0.25
                score = max(score, token_score)
                lexical = max(lexical, token_score)
            if type_prior and e["type"] in type_prior:
                score += type_prior[e["type"]]
            score += min(0.08, 0.008 * self.degree(e["id"]))
            if score >= 0.35:
                results.append({**e, "link_score": round(min(score, 1.0), 3),
                                "lexical_score": round(min(lexical, 1.0), 3)})
        results.sort(key=lambda x: (-x["link_score"], -self.degree(x["id"])))
        return results[:limit]

    def relations_of(self, entity_id: str, rtypes: list[str] | None = None) -> list[dict]:
        out = []
        for rid in self._adj.get(entity_id, ()):
            r = self.relations.get(rid)
            if not r:
                continue
            if rtypes and r["type"] not in rtypes:
                continue
            other_id = r["object"] if r["subject"] == entity_id else r["subject"]
            other = self.entities.get(other_id)
            if not other:
                continue
            out.append({
                "relation": r,
                "direction": "out" if r["subject"] == entity_id else "in",
                "other": {"id": other["id"], "name": other["name"],
                          "type": other["type"], "type_label": other["type_label"]},
            })
        out.sort(key=lambda x: -x["relation"]["weight"])
        return out

    def neighbors(self, entity_id: str, rtypes: list[str] | None = None) -> list[dict]:
        return [{**item["other"], "relation": item["relation"]["type"],
                 "relation_label": item["relation"]["type_label"],
                 "direction": item["direction"],
                 "weight": item["relation"]["weight"]}
                for item in self.relations_of(entity_id, rtypes)]

    def find_paths(self, src_id: str, dst_id: str, max_hops: int = 3,
                   limit: int = 20) -> list[dict]:
        """关系路径检索：BFS 求简单路径（不重复节点），返回节点与关系序列。"""
        if src_id == dst_id or src_id not in self.entities or dst_id not in self.entities:
            return []

        def adjacent(node_id: str) -> list[tuple[str, str, float]]:
            out = []
            for rid in self._adj.get(node_id, ()):
                r = self.relations.get(rid)
                if r:
                    other = r["object"] if r["subject"] == node_id else r["subject"]
                    out.append((other, rid, r["weight"]))
            return out

        paths: list[list[str]] = []
        path_rids: list[list[str]] = []
        queue = deque([([src_id], [])])
        while queue and len(paths) < limit:
            node_path, rid_path = queue.popleft()
            if len(node_path) - 1 >= max_hops:
                continue
            for nxt, rid, _w in adjacent(node_path[-1]):
                if nxt in node_path:
                    continue
                if nxt == dst_id:
                    paths.append(node_path + [nxt])
                    path_rids.append(rid_path + [rid])
                    break                     # 同层命中即止，控制路径数量
                queue.append((node_path + [nxt], rid_path + [rid]))
        out = []
        for p, rids in zip(paths, path_rids):
            nodes = [self.entities[n] for n in p if n in self.entities]
            edges = [self.relations[rid] for rid in rids if rid in self.relations]
            out.append({"nodes": nodes, "edges": edges, "hops": len(edges)})
        return out

    def subgraph(self, entity_ids: list[str], hops: int = 1,
                 max_nodes: int = 60) -> dict:
        """k 跳子图，供前端可视化与 PageRank 排序使用。"""
        keep = set(entity_ids)
        frontier = set(entity_ids)
        for _ in range(hops):
            nxt = set()
            for r in self.relations.values():
                if r["subject"] in frontier and r["object"] not in keep:
                    nxt.add(r["object"])
                elif r["object"] in frontier and r["subject"] not in keep:
                    nxt.add(r["subject"])
            keep |= nxt
            frontier = nxt
            if len(keep) > max_nodes:
                break
        keep = list(keep)[:max_nodes]
        keep_set = set(keep)
        nodes = [{**self.entities[i], "degree": self.degree(i)} for i in keep
                 if i in self.entities]
        edges = [r for r in self.relations.values()
                 if r["subject"] in keep_set and r["object"] in keep_set]
        return {"nodes": nodes, "edges": edges}

    def export_graph(self, limit: int = 120) -> dict:
        """总览图导出：按实体类型分组 + 组内度数降序，轮询取样。

        保证大规模图谱下各类型（职位/企业/技能/城市…）都有代表节点，
        避免总览图被单一高连通类型（如职位）占满而丧失代表性。"""
        by_type: dict[str, list[dict]] = {}
        for e in self.entities.values():
            by_type.setdefault(e["type"], []).append(e)
        for items in by_type.values():
            items.sort(key=lambda e: -self.degree(e["id"]))
        picked: list[dict] = []
        # 轮询各类型取度数最高者，直到达到 limit 或所有类型取尽
        while len(picked) < limit:
            progressed = False
            for items in by_type.values():
                if items and len(picked) < limit:
                    picked.append(items.pop(0))
                    progressed = True
            if not progressed:
                break
        keep = {e["id"] for e in picked}
        edges = [r for r in self.relations.values()
                 if r["subject"] in keep and r["object"] in keep]
        return {
            "nodes": [{**e, "degree": self.degree(e["id"])} for e in picked],
            "edges": edges,
            "truncated": len(self.entities) > limit,
        }

    # ------------------------- 社区摘要（GraphRAG 第三路证据） -------------------------
    def communities(self, force: bool = False) -> list[dict]:
        with self.lock:
            if self._communities is not None and not force:
                return self._communities
            g = nx.Graph()
            for e in self.entities.values():
                g.add_node(e["id"])
            for r in self.relations.values():
                if g.has_node(r["subject"]) and g.has_node(r["object"]):
                    if g.has_edge(r["subject"], r["object"]):
                        g[r["subject"]][r["object"]]["weight"] += r["weight"]
                    else:
                        g.add_edge(r["subject"], r["object"], weight=r["weight"])
            if g.number_of_nodes() == 0:
                self._communities = []
                return []
            try:
                groups = list(nx.algorithms.community.label_propagation_communities(g))
            except Exception:
                groups = [set(g.nodes)]
            communities = []
            for idx, group in enumerate(groups):
                nodes = [self.entities[n] for n in group if n in self.entities]
                if not nodes:
                    continue
                rel_counter: dict[str, int] = {}
                for n in group:
                    for item in self.relations_of(n):
                        rel_counter[item["relation"]["type_label"]] = \
                            rel_counter.get(item["relation"]["type_label"], 0) + 1
                top_rels = sorted(rel_counter.items(), key=lambda x: -x[1])[:4]
                type_counter: dict[str, int] = {}
                for n in nodes:
                    type_counter[n["type_label"]] = type_counter.get(n["type_label"], 0) + 1
                top_nodes = sorted(nodes, key=lambda n: -self.degree(n["id"]))[:6]
                summary = (
                    f"该社区包含 {len(nodes)} 个实体，类型分布为"
                    + "、".join(f"{k}{v}个" for k, v in
                                sorted(type_counter.items(), key=lambda x: -x[1]))
                    + "；主要关系为"
                    + "、".join(f"{k}({v})" for k, v in top_rels)
                    + "；代表性实体："
                    + "、".join(n["name"] for n in top_nodes[:4])
                    + "。"
                )
                communities.append({
                    "id": f"c{idx}",
                    "size": len(nodes),
                    "node_ids": list(group),
                    "type_dist": type_counter,
                    "relation_dist": dict(top_rels),
                    "summary": summary,
                    "top_nodes": [{"id": n["id"], "name": n["name"], "type": n["type"]}
                                  for n in top_nodes],
                })
            communities.sort(key=lambda c: -c["size"])
            self._communities = communities
            return communities

    # ------------------------- 冲突检测 -------------------------
    def conflicts(self) -> dict:
        """冲突检测：同名异类型、属性多版本、关系重复、孤立实体。"""
        by_norm: dict[str, list[dict]] = {}
        for e in self.entities.values():
            by_norm.setdefault(e["norm"], []).append(e)
        same_name = [
            {"norm": k, "entities": [{"id": e["id"], "name": e["name"], "type": e["type"]}
                                     for e in v]}
            for k, v in by_norm.items() if len({e["type"] for e in v}) > 1
        ]
        prop_conflicts = [
            {"entity_id": e["id"], "name": e["name"], "versions": e["_prop_versions"]}
            for e in self.entities.values() if e.get("_prop_versions")
        ]
        isolated = [{"id": e["id"], "name": e["name"], "type": e["type"]}
                    for e in self.entities.values() if self.degree(e["id"]) == 0]
        dup_rels = []
        seen = set()
        for r in self.relations.values():
            key = (r["subject"], r["object"], r["type"])
            if key in seen:
                dup_rels.append(r["id"])
            seen.add(key)
        return {
            "same_name_different_type": same_name,
            "prop_conflicts": prop_conflicts,
            "isolated_entities": isolated,
            "duplicate_relations": dup_rels,
            "total": len(same_name) + len(prop_conflicts) + len(isolated) + len(dup_rels),
        }

    # ------------------------- 统计 -------------------------
    def stats(self) -> dict:
        type_counter: dict[str, int] = {}
        for e in self.entities.values():
            type_counter[e["type_label"]] = type_counter.get(e["type_label"], 0) + 1
        rel_counter: dict[str, int] = {}
        for r in self.relations.values():
            rel_counter[r["type_label"]] = rel_counter.get(r["type_label"], 0) + 1
        sources = set()
        for e in self.entities.values():
            for s in e["sources"]:
                if s.get("doc_id"):
                    sources.add(s["doc_id"])
        return {
            "backend": self.backend,
            "entities": len(self.entities),
            "relations": len(self.relations),
            "entity_types": type_counter,
            "relation_types": rel_counter,
            "documents": len(sources),
            "avg_degree": round(
                sum(self.degree(e["id"]) for e in self.entities.values())
                / max(1, len(self.entities)), 2),
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }

    # ------------------------- 对齐合并 -------------------------
    def merge_entities(self, groups: list[list[str]]) -> dict:
        """按对齐结果合并实体：保留度数最高（其次来源最多、名称最长）者为主实体。"""
        merged_count = 0
        for group in groups:
            members = [self.entities[i] for i in group if i in self.entities]
            if len(members) < 2:
                continue
            members.sort(key=lambda e: (-self.degree(e["id"]), -len(e["sources"]),
                                        -len(e["name"])))
            keep = members[0]
            aliases = set(keep["aliases"])
            for other in members[1:]:
                if other["name"] != keep["name"]:
                    aliases.add(other["name"])
                aliases.update(other["aliases"])
                keep["sources"] = _merge_sources(keep["sources"], other["sources"])
                keep["confidence"] = max(keep["confidence"], other["confidence"])
                for k, v in other["props"].items():
                    keep["props"].setdefault(k, v)
                # 关系重连（基于邻接索引，避免全表扫描）
                for rid in list(self._adj.get(other["id"], ())):
                    r = self.relations.get(rid)
                    if not r:
                        continue
                    self._by_edge.pop((r["subject"], r["object"], r["type"]), None)
                    if r["subject"] == other["id"]:
                        r["subject"] = keep["id"]
                    if r["object"] == other["id"]:
                        r["object"] = keep["id"]
                    self._adj[keep["id"]].add(rid)
                    if r["subject"] == r["object"]:      # 重连后出现自环，删除
                        self.relations.pop(rid, None)
                        self._adj[keep["id"]].discard(rid)
                    else:
                        self._by_edge[(r["subject"], r["object"], r["type"])] = rid
                self._adj.pop(other["id"], None)
                self._by_key.pop((other["type"], other["norm"]), None)
                del self.entities[other["id"]]
                self._unindex_entity(other["id"])
                merged_count += 1
            keep["aliases"] = sorted(a for a in aliases if a and norm_name(a) != keep["norm"])
            self._index_entity(keep)
            self._dedupe_relations()
        self._communities = None
        self._maybe_save()
        return {"merged": merged_count, "entities": len(self.entities),
                "relations": len(self.relations)}

    def _dedupe_relations(self) -> None:
        seen: dict[tuple, str] = {}
        changed = False
        for rid, r in list(self.relations.items()):
            key = (r["subject"], r["object"], r["type"])
            if key in seen:
                base = self.relations[seen[key]]
                base["sources"] = _merge_sources(base["sources"], r["sources"])
                base["confidence"] = max(base["confidence"], r["confidence"])
                del self.relations[rid]
                changed = True
            else:
                seen[key] = rid
        if changed:
            self._rebuild_indices()


_store: GraphStore | None = None


def get_store() -> GraphStore:
    global _store
    if _store is None:
        mirror = None
        try:
            from .neo4j_store import Neo4jMirror
            mirror = Neo4jMirror()
            if not mirror.available:
                mirror = None
        except Exception:
            mirror = None
        _store = GraphStore(mirror=mirror)
    return _store
