"""Neo4j 镜像存储。

内存图是主查询副本，本模块负责把写操作同步到 Neo4j（真实图数据库），
并提供 Cypher 直查能力。连接失败时 `available=False`，系统自动降级为纯内存模式。
"""
from __future__ import annotations

import json
import re

from . import config
from .ontology import ENTITY_TYPES, RELATIONS

try:
    from neo4j import GraphDatabase
except Exception:  # pragma: no cover
    GraphDatabase = None


class Neo4jMirror:
    def __init__(self) -> None:
        self.available = False
        self.error = ""
        self.driver = None
        self.enabled = config.NEO4J_ENABLED.lower() in ("1", "true", "on", "auto")
        if not self.enabled or GraphDatabase is None:
            self.error = "未启用或未安装 neo4j 驱动"
            return
        try:
            self.driver = GraphDatabase.driver(
                config.NEO4J_URI,
                auth=(config.NEO4J_USER, config.NEO4J_PASSWORD),
                connection_timeout=config.NEO4J_TIMEOUT,
            )
            self.driver.verify_connectivity()
            self.available = True
            self._init_constraints()
        except Exception as exc:  # 连接失败 -> 内存降级
            self.error = f"{type(exc).__name__}: {exc}"
            self.driver = None

    def _run(self, cypher: str, params: dict | None = None):
        with self.driver.session() as session:
            return list(session.run(cypher, params or {}))

    def _init_constraints(self) -> None:
        try:
            self._run("CREATE CONSTRAINT entity_id IF NOT EXISTS "
                      "FOR (e:Entity) REQUIRE e.id IS UNIQUE")
        except Exception:
            pass

    @staticmethod
    def _label(etype: str) -> str:
        return etype if etype in ENTITY_TYPES else "Entity"

    @staticmethod
    def _rtype(rtype: str) -> str:
        return rtype if rtype in RELATIONS else "RELATED"

    @staticmethod
    def _split_props(props: dict) -> tuple[dict, dict]:
        """属性结构化：标量值（str/int/float/bool）写为独立节点属性，键名清洗为
        合法 Cypher 标识符；嵌套结构（dict/list）保留在 props_json 中。"""
        flat: dict[str, object] = {}
        nested: dict[str, object] = {}
        for k, v in (props or {}).items():
            if isinstance(v, (str, int, float, bool)):
                key = re.sub(r"[^0-9A-Za-z_]", "_", str(k)).strip("_") or "x"
                if not key[0].isalpha():
                    key = "p_" + key
                flat[key] = v
            else:
                nested[str(k)] = v
        return flat, nested

    def push_entity(self, entity: dict) -> bool:
        if not self.available:
            return False
        label = self._label(entity["type"])
        flat, nested = self._split_props(entity.get("props") or {})
        try:
            self._run(
                f"MERGE (e:Entity {{id: $id}}) SET e:{label} "
                "SET e.name=$name, e.type=$type, e.norm=$norm, e.confidence=$confidence, "
                "e.aliases=$aliases, e.updated_at=$updated_at, "
                "e += $flat_props, e.props_json=$props_json",
                {
                    "id": entity["id"], "name": entity["name"], "type": entity["type"],
                    "norm": entity["norm"], "confidence": entity["confidence"],
                    "aliases": entity.get("aliases", []),
                    "flat_props": flat,
                    "props_json": json.dumps(nested, ensure_ascii=False),
                    "updated_at": entity.get("updated_at", ""),
                },
            )
            return True
        except Exception as exc:
            self.error = str(exc)
            return False

    def push_relation(self, relation: dict) -> bool:
        if not self.available:
            return False
        rtype = self._rtype(relation["type"])
        flat, nested = self._split_props(relation.get("props") or {})
        try:
            self._run(
                "MATCH (a:Entity {id: $s}), (b:Entity {id: $o}) "
                f"MERGE (a)-[r:{rtype}]->(b) "
                "SET r.id=$id, r.type=$type, r.confidence=$confidence, "
                "r.weight=$weight, r += $flat_props, r.props_json=$props_json",
                {
                    "s": relation["subject"], "o": relation["object"],
                    "id": relation["id"], "type": relation["type"],
                    "confidence": relation["confidence"], "weight": relation["weight"],
                    "flat_props": flat,
                    "props_json": json.dumps(nested, ensure_ascii=False),
                },
            )
            return True
        except Exception as exc:
            self.error = str(exc)
            return False

    def push_delete_entity(self, entity_id: str) -> bool:
        if not self.available:
            return False
        try:
            self._run("MATCH (e:Entity {id: $id}) DETACH DELETE e", {"id": entity_id})
            return True
        except Exception as exc:
            self.error = str(exc)
            return False

    def push_delete_relation(self, relation_id: str) -> bool:
        if not self.available:
            return False
        try:
            self._run("MATCH ()-[r {id: $id}]->() DELETE r", {"id": relation_id})
            return True
        except Exception as exc:
            self.error = str(exc)
            return False

    def clear(self) -> None:
        if not self.available:
            return
        try:
            self._run("MATCH (n:Entity) DETACH DELETE n")
        except Exception as exc:
            self.error = str(exc)

    def sync_all(self, entities: list[dict], relations: list[dict]) -> dict:
        """全量重建（用于知识图谱构建完成后一次性落库）。

        聚合统计 push_entity / push_relation 成功失败数——即使连接中途失败，
        调用方也能看到真实进度，不再盲目宣称 sync 成功。
        """
        if not self.available:
            return {"synced": False, "reason": self.error}
        self.clear()
        e_ok = sum(1 for e in entities if self.push_entity(e))
        r_ok = sum(1 for r in relations if self.push_relation(r))
        e_fail = len(entities) - e_ok
        r_fail = len(relations) - r_ok
        all_ok = (e_fail == 0 and r_fail == 0)
        result = {
            "synced": all_ok,
            "entities_total": len(entities), "entities_synced": e_ok,
            "relations_total": len(relations), "relations_synced": r_ok,
            "entities_failed": e_fail, "relations_failed": r_fail,
        }
        if not all_ok:
            result["reason"] = self.error or f"entities={e_fail}, relations={r_fail} push 失败"
        return result

    def query(self, cypher: str, params: dict | None = None) -> dict:
        if not self.available:
            return {"ok": False, "error": f"Neo4j 未连接：{self.error}"}
        try:
            records = self._run(cypher, params)
            return {"ok": True, "rows": [dict(rec) for rec in records]}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def health(self) -> dict:
        return {
            "available": self.available,
            "uri": config.NEO4J_URI,
            "error": self.error,
        }
