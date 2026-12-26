"""招聘领域本体定义：实体类型、关系类型、约束、词表与可视化配色。

本文件是"规则约束"的唯一来源：抽取阶段所有三元组都要做 (主体类型, 关系, 客体类型) 校验。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class EntityType:
    code: str          # 内部编码
    label: str         # 中文名称
    color: str         # 前端可视化颜色
    key_props: tuple = field(default_factory=tuple)


ENTITY_TYPES: dict[str, EntityType] = {
    "Job": EntityType("Job", "职位", "#4f7cff", ("company", "city", "salary")),
    "Company": EntityType("Company", "企业", "#ff8b3d", ("industry", "scale")),
    "Skill": EntityType("Skill", "技能", "#22c58b", ()),
    "Salary": EntityType("Salary", "薪资", "#f2b01e", ("min", "max", "unit")),
    "Candidate": EntityType("Candidate", "求职者", "#a855f7", ("experience",)),
    "Process": EntityType("Process", "招聘流程", "#38bdf8", ("order",)),
    "Rule": EntityType("Rule", "招聘规范", "#ef4444", ()),
    "Industry": EntityType("Industry", "行业", "#94a3b8", ()),
    "City": EntityType("City", "城市", "#64748b", ()),
    "Education": EntityType("Education", "学历要求", "#0ea5e9", ()),
}

# 关系类型: (中文名, 允许的主体类型集合, 允许的客体类型集合)
RELATIONS: dict[str, dict] = {
    "PUBLISH": {"label": "发布", "domain": {"Company"}, "range": {"Job"}},
    "REQUIRE": {"label": "要求", "domain": {"Job"}, "range": {"Skill"}},
    "OFFER": {"label": "提供", "domain": {"Job"}, "range": {"Salary"}},
    "FOLLOW": {"label": "遵循", "domain": {"Job"}, "range": {"Process"}},
    "APPLY": {"label": "适用", "domain": {"Company"}, "range": {"Rule"}},
    "HAS": {"label": "具备", "domain": {"Candidate"}, "range": {"Skill"}},
    "EXPECT": {"label": "期望", "domain": {"Candidate"}, "range": {"Job", "City"}},
    "RELATED": {"label": "关联", "domain": {"Skill"}, "range": {"Skill"}},
    "BELONG": {"label": "属于行业", "domain": {"Company"}, "range": {"Industry"}},
    "LOCATED": {"label": "位于", "domain": {"Job", "Company", "Candidate"}, "range": {"City"}},
    "NEED_EDU": {"label": "学历要求", "domain": {"Job"}, "range": {"Education"}},
    "NEXT": {"label": "后继环节", "domain": {"Process"}, "range": {"Process"}},
    "SIMILAR": {"label": "相似职位", "domain": {"Job"}, "range": {"Job"}},
}

# 反向查询时使用的中文别名（供前端展示 / 意图规则使用）
RELATION_ALIASES = {
    "发布": "PUBLISH", "招聘": "PUBLISH",
    "要求": "REQUIRE", "需要": "REQUIRE", "要求技能": "REQUIRE",
    "提供": "OFFER", "薪资": "OFFER", "月薪": "OFFER",
    "遵循": "FOLLOW", "流程": "FOLLOW",
    "适用": "APPLY", "规范": "APPLY", "制度": "APPLY",
    "具备": "HAS", "掌握": "HAS", "技能": "HAS",
    "期望": "EXPECT",
    "关联": "RELATED",
    "行业": "BELONG",
    "城市": "LOCATED", "位于": "LOCATED",
    "学历": "NEED_EDU",
}

# ----------------- 领域词表（模板匹配用） -----------------
# 注意：词表参与 jieba 词典与技能模板匹配，条目会直接影响抽取出的 Skill 实体；
# 避免收录单字母或高歧义短词（如 "R"/"Go" 会因子串匹配产生大量误识）。
SKILL_VOCAB = [
    # 编程语言
    "Java", "Python", "Golang", "C++", "C#", "JavaScript", "TypeScript", "PHP",
    "Swift", "Kotlin", "Objective-C", "Scala", "MATLAB", "Shell", "Rust",
    "Groovy", "Perl", "Dart", "Lua",
    # 后端框架与中间件
    "Spring Boot", "Spring Cloud", "Spring", "MyBatis", "Django", "Flask",
    "FastAPI", "Gin", "Beego", "Node.js", "Express", ".NET", "Dubbo", "gRPC",
    "Netty", "Nginx", "Tomcat", "RabbitMQ", "RocketMQ", "Kafka", "Pulsar",
    "Zookeeper", "Nacos", "Sentinel", "ShardingSphere",
    # 前端与客户端
    "Vue", "React", "Angular", "jQuery", "HTML", "CSS", "Sass", "Less",
    "Webpack", "Vite", "Next.js", "uni-app", "Taro", "微信小程序", "Electron",
    "Three.js", "D3.js", "Echarts", "Ant Design", "Element UI", "Axios",
    "Redux", "Pinia", "GraphQL", "Android", "iOS", "Flutter", "Web开发",
    # 数据库与存储
    "MySQL", "PostgreSQL", "Oracle", "SQL Server", "SQLite", "MongoDB",
    "Redis", "Elasticsearch", "ClickHouse", "HBase", "Cassandra", "TiDB",
    "Doris", "StarRocks", "Neo4j", "图数据库", "Cypher", "SQL",
    # 大数据
    "Hadoop", "Spark", "Flink", "Hive", "HDFS", "MapReduce", "Storm",
    "Presto", "Trino", "Impala", "Kylin", "Druid", "Kudu", "Hudi", "Iceberg",
    "Delta Lake", "Sqoop", "Flume", "DataX", "Canal", "Airflow",
    "DolphinScheduler", "数据仓库", "数据湖", "ETL", "数据中台", "数据采集",
    "数据分析", "数据可视化", "数据挖掘", "Superset", "Tableau", "PowerBI",
    "FineBI",
    # AI 与大模型
    "机器学习", "深度学习", "强化学习", "自然语言处理", "计算机视觉",
    "语音识别", "知识图谱", "推荐算法", "搜索算法", "大语言模型", "AIGC",
    "LLM", "LangChain", "LlamaIndex", "RAG", "Prompt工程", "模型微调",
    "LoRA", "BERT", "GPT", "Transformer", "Hugging Face", "Stable Diffusion",
    "Midjourney", "ControlNet", "多模态", "向量数据库", "Milvus", "Faiss",
    "Chroma", "Embedding", "知识蒸馏", "模型量化", "ONNX", "TensorRT",
    "vLLM", "Ollama", "智能体", "PyTorch", "TensorFlow", "Keras",
    "PaddlePaddle", "MindSpore", "Scikit-learn", "XGBoost", "LightGBM",
    "Pandas", "NumPy", "OpenCV", "YOLO",
    # 云原生与运维
    "Linux", "Docker", "Kubernetes", "K8s", "OpenStack", "VMware", "阿里云",
    "腾讯云", "华为云", "AWS", "Azure", "Serverless", "Terraform", "Ansible",
    "Helm", "Istio", "ArgoCD", "Harbor", "Prometheus", "Grafana", "ELK",
    "Skywalking", "Git", "GitLab", "Jenkins", "CI/CD", "DevOps", "Maven",
    "Gradle", "SonarQube", "微服务", "分布式系统", "高并发", "高可用",
    "负载均衡", "低代码",
    # 测试与安全
    "接口测试", "自动化测试", "性能测试", "Selenium", "Appium", "Pytest",
    "JMeter", "Postman", "渗透测试", "安全攻防", "等保", "WAF",
    # 设计与产品
    "Figma", "Sketch", "Photoshop", "Axure", "墨刀", "MasterGo", "蓝湖",
    "即时设计", "Blender", "After Effects", "Premiere", "AutoCAD",
    "SolidWorks", "Unity", "Unreal", "交互设计", "用户研究", "原型设计",
    "需求分析", "产品设计", "项目管理", "PMP", "敏捷开发", "Scrum",
    # 运营与职能
    "新媒体运营", "电商运营", "用户增长", "活动策划", "文案策划",
    "短视频剪辑", "直播运营", "跨境电商", "SEO", "SEM", "信息流投放",
    "Excel", "SPSS", "财务分析", "供应链管理", "采购", "质量管理",
    "RPA", "OKR", "沟通能力", "团队协作", "英语",
]

INDUSTRY_VOCAB = ["互联网", "人工智能", "金融科技", "电子商务", "大数据", "企业服务",
                  "在线教育", "医疗健康", "智能制造", "云计算", "游戏", "物流"]

# 技能缩写/俗称 -> 领域标准词：实体链接与检索时对查询词做同义扩展
SKILL_SYNONYMS = {
    "ml": "机器学习", "nlp": "自然语言处理", "cv": "计算机视觉",
    "dl": "深度学习", "ai": "人工智能", "llm": "大语言模型",
    "大模型": "大语言模型", "aigc": "AIGC", "py": "Python",
    "go": "Golang", "ts": "TypeScript", "js": "JavaScript",
    "k8s": "Kubernetes", "es": "Elasticsearch", "ck": "ClickHouse",
    "etl": "ETL", "bi": "数据分析", "数仓": "数据仓库",
    "推荐算法": "机器学习", "爬虫": "数据采集", "前后端": "Web开发",
    "prompt": "Prompt工程", "提示词": "Prompt工程",
    "vue3": "Vue", "reactjs": "React", "vuejs": "Vue",
}

CITY_VOCAB = ["北京", "上海", "深圳", "杭州", "广州", "成都", "武汉", "南京", "西安",
              "苏州", "长沙", "重庆", "厦门", "合肥", "郑州", "天津"]

EDU_VOCAB = ["博士", "硕士", "本科", "大专", "不限"]

PROCESS_STEPS = ["简历筛选", "笔试", "技术一面", "技术二面", "HR面", "录用审批",
                 "背景调查", "发放offer", "入职"]

RULE_KEYWORDS = ["招聘管理规定", "招聘规范", "考勤制度", "薪酬制度", "背调规范",
                 "信息安全规范", "面试官行为规范"]

# 无业务意义的泛化名词：若被识别为实体，视为误识，直接过滤（规则约束的一部分）
GENERIC_NOUNS = {
    "能力", "经验", "工作", "岗位", "职位", "公司", "企业", "要求", "负责", "熟悉",
    "掌握", "精通", "良好", "优先", "以上", "相关", "专业", "以上学历", "薪资",
    "福利", "职责", "描述", "内容", "流程", "规范", "技能", "城市", "行业",
}

STOPWORDS = {
    "的", "了", "和", "与", "及", "或", "在", "是", "有", "为", "对", "等", "中",
    "我们", "公司", "进行", "通过", "以及", "根据", "可以", "能够", "负责", "参与",
    "任职", "要求", "岗位", "职责", "工作", "相关", "以上", "优先", "熟悉", "掌握",
    "精通", "具备", "具有", "良好", "一定", "其他", "完成", "协助", "配合",
}


def allowed(relation: str, subj_type: str, obj_type: str) -> bool:
    """规则约束：判断三元组类型是否符合本体定义。"""
    spec = RELATIONS.get(relation)
    if not spec:
        return False
    return subj_type in spec["domain"] and obj_type in spec["range"]


def relation_label(code: str) -> str:
    spec = RELATIONS.get(code)
    return spec["label"] if spec else code


def entity_label(code: str) -> str:
    et = ENTITY_TYPES.get(code)
    return et.label if et else code


def entity_color(code: str) -> str:
    et = ENTITY_TYPES.get(code)
    return et.color if et else "#94a3b8"


def ontology_schema() -> dict:
    """供前端展示本体结构。"""
    return {
        "entities": [
            {"code": k, "label": v.label, "color": v.color, "props": list(v.key_props)}
            for k, v in ENTITY_TYPES.items()
        ],
        "relations": [
            {"code": k, "label": v["label"],
             "domain": sorted(v["domain"]), "range": sorted(v["range"])}
            for k, v in RELATIONS.items()
        ],
    }
