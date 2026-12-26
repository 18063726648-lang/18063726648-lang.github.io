# -*- coding: utf-8 -*-
"""生成毕业论文插图（matplotlib 手绘框图/流程图）。"""
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Ellipse, Rectangle
import numpy as np

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei"]
plt.rcParams["axes.unicode_minus"] = False

OUT = os.path.dirname(os.path.abspath(__file__))
FIG = os.path.join(OUT, "figs")
os.makedirs(FIG, exist_ok=True)

C_BLUE = "#2E5C8A"
C_LIGHT = "#EAF1F8"
C_ORANGE = "#C0703C"
C_ORANGE_L = "#FBEADD"
C_GREEN = "#4F7A5C"
C_GREEN_L = "#E9F2EC"
C_GRAY = "#6B6B6B"
C_GRAY_L = "#F2F2F2"


def canvas(w=11.0, h=6.6, xlim=(0, 110), ylim=(0, 66)):
    fig, ax = plt.subplots(figsize=(w, h))
    ax.set_xlim(*xlim)
    ax.set_ylim(*ylim)
    ax.axis("off")
    fig.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01)
    return fig, ax


def box(ax, x, y, w, h, text, fc=C_LIGHT, ec=C_BLUE, fs=12, bold=False, ls="-", lw=1.4, tc="#1F1F1F"):
    p = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.8",
                       fc=fc, ec=ec, lw=lw, ls=ls, zorder=2)
    ax.add_patch(p)
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs,
            color=tc, fontweight="bold" if bold else "normal", zorder=3, linespacing=1.5)


def diamond(ax, cx, cy, w, h, text, fc="#FFF6E5", ec=C_ORANGE, fs=11):
    pts = [(cx, cy + h / 2), (cx + w / 2, cy), (cx, cy - h / 2), (cx - w / 2, cy)]
    ax.add_patch(plt.Polygon(pts, closed=True, fc=fc, ec=ec, lw=1.4, zorder=2))
    ax.text(cx, cy, text, ha="center", va="center", fontsize=fs, zorder=3, linespacing=1.4)


def arrow(ax, xy1, xy2, text="", fs=9.5, color=C_GRAY, style="-|>", ls="-", rad=0.0, lw=1.3, toff=(0, 1.2)):
    a = FancyArrowPatch(xy1, xy2, arrowstyle=style, mutation_scale=13, color=color,
                        lw=lw, ls=ls, connectionstyle=f"arc3,rad={rad}", zorder=1)
    ax.add_patch(a)
    if text:
        mx, my = (xy1[0] + xy2[0]) / 2, (xy1[1] + xy2[1]) / 2
        ax.text(mx + toff[0], my + toff[1], text, fontsize=fs, color=color,
                ha="center", va="center", zorder=4,
                bbox=dict(boxstyle="round,pad=0.18", fc="white", ec="none", alpha=0.9))


def save(fig, name):
    path = os.path.join(FIG, name)
    fig.savefig(path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("saved", path)


# ---------------------------------------------------------------- 图3-1 用例图
def fig_usecase():
    fig, ax = canvas(11, 6.4, (0, 110), (0, 64))
    ax.add_patch(Rectangle((27, 4), 60, 56, fc="#FCFCFC", ec=C_BLUE, lw=1.6, ls="--", zorder=0))
    ax.text(30, 57.5, "招聘信息智能问答系统", fontsize=12, color=C_BLUE, fontweight="bold")

    cases = [
        (57, 48, "上传与解析招聘文档"),
        (57, 38.5, "构建招聘知识图谱"),
        (57, 29, "维护与更新图谱"),
        (57, 19.5, "智能问答与证据溯源"),
        (57, 10, "岗位推荐与反馈统计"),
    ]
    for cx, cy, t in cases:
        ax.add_patch(Ellipse((cx, cy), 34, 7.0, fc=C_LIGHT, ec=C_BLUE, lw=1.2, zorder=2))
        ax.text(cx, cy, t, ha="center", va="center", fontsize=10.5, zorder=3)

    def actor(x, y, label):
        ax.add_patch(plt.Circle((x, y + 3.6), 1.5, fc="white", ec=C_GRAY, lw=1.3, zorder=3))
        ax.plot([x, x], [y + 2.1, y - 0.6], color=C_GRAY, lw=1.3, zorder=3)
        ax.plot([x - 2.2, x + 2.2], [y + 1.2, y + 1.2], color=C_GRAY, lw=1.3, zorder=3)
        ax.plot([x, x - 1.8], [y - 0.6, y - 3.2], color=C_GRAY, lw=1.3, zorder=3)
        ax.plot([x, x + 1.8], [y - 0.6, y - 3.2], color=C_GRAY, lw=1.3, zorder=3)
        ax.text(x, y - 5.2, label, ha="center", va="top", fontsize=11, color="#1F1F1F")

    actor(10, 30, "求职者")
    actor(100, 44, "招聘人员")
    actor(100, 12, "系统管理员")

    for cy in [48, 19.5, 10]:
        arrow(ax, (13, 30), (40, cy), style="-", color="#9AA8B5", ls="-", lw=1.0)
    for cy in [48, 38.5, 19.5]:
        arrow(ax, (97, 44), (74, cy), style="-", color="#9AA8B5", ls="-", lw=1.0)
    for cy in [48, 38.5, 29, 10]:
        arrow(ax, (97, 12), (74, cy), style="-", color="#9AA8B5", ls="-", lw=1.0)
    save(fig, "fig3-1_usecase.png")


# ------------------------------------------------------------ 图4-1 总体架构图
def fig_arch():
    fig, ax = canvas(11, 7.2, (0, 110), (0, 82))
    layers = [
        ("展 示 层", "Vue 前端：问答交互 | 图谱可视化 | 维护工作台 | 运营看板", C_LIGHT, C_BLUE),
        ("服 务 层", "FastAPI 服务：问答服务 | 图谱服务 | 推荐服务 | 反馈服务 | 鉴权与日志", C_LIGHT, C_BLUE),
        ("图谱与\n存储层", "Neo4j 招聘知识图谱  ·  MySQL 问答日志与反馈  ·  向量索引（实体描述）", C_GREEN_L, C_GREEN),
        ("大数据\n处理层", "Hadoop HDFS / MapReduce 并行分块与统计  ·  Spark 批量特征计算", C_ORANGE_L, C_ORANGE),
        ("数据\n接入层", "招聘平台岗位文本  ·  企业招聘制度文档  ·  面试流程说明  ·  内部岗位分析报告", C_GRAY_L, C_GRAY),
    ]
    tops = [70, 55.5, 41, 26.5, 12]
    for (label, content, fc, ec), y in zip(layers, tops):
        box(ax, 2, y, 13, 9, label, fc="#FFFFFF", ec=ec, fs=9.8, bold=True)
        box(ax, 16, y, 90, 9, content, fc=fc, ec=ec, fs=10.5)
    for i in range(len(tops) - 1):
        low_top = tops[i + 1] + 9
        up_bottom = tops[i]
        arrow(ax, (42, low_top), (42, up_bottom), color=C_BLUE, lw=1.5)
        arrow(ax, (80, up_bottom), (80, low_top), color=C_ORANGE, lw=1.5)
    ax.text(42, 6.0, "↑ 数据处理与图谱入库", fontsize=9.5, color=C_BLUE, ha="center")
    ax.text(80, 6.0, "↓ 查询与响应", fontsize=9.5, color=C_ORANGE, ha="center")
    ax.text(2, 1.2, "外部依赖：通义千问 Qwen 大模型 API（供少样本抽取与答案生成调用）", fontsize=9, color=C_GRAY)
    save(fig, "fig4-1_arch.png")


# --------------------------------------------------------------- 图4-2 本体类图
def fig_ontology():
    fig, ax = canvas(10.5, 6.6, (0, 105), (0, 66))
    nodes = {
        "企业": (53, 55, C_ORANGE_L, C_ORANGE),
        "职位": (53, 35, C_LIGHT, C_BLUE),
        "招聘规范": (17, 55, C_LIGHT, C_BLUE),
        "招聘流程": (17, 35, C_LIGHT, C_BLUE),
        "技能": (88, 45, C_GREEN_L, C_GREEN),
        "薪资": (88, 20, C_GREEN_L, C_GREEN),
        "求职者": (53, 13, C_GRAY_L, C_GRAY),
        "行业": (17, 13, C_GRAY_L, C_GRAY),
    }
    w, h = 14, 7.5
    for name, (x, y, fc, ec) in nodes.items():
        box(ax, x - w / 2, y - h / 2, w, h, name, fc=fc, ec=ec, fs=12.5, bold=True)

    arrow(ax, (53, 51.2), (53, 38.8), "发布 (1:N)", fs=10)
    arrow(ax, (17, 51.2), (17, 38.8), "适用", fs=10)
    arrow(ax, (60, 36.5), (81, 43.5), "要求 (1:N)", fs=10)
    arrow(ax, (60, 33.5), (81, 22.0), "提供", fs=10)
    arrow(ax, (53, 31.2), (53, 16.8), "投递", fs=10)
    arrow(ax, (78, 16.5), (60, 13.5), "具备", fs=10)
    arrow(ax, (24.2, 33.0), (45.8, 34.6), "遵循", fs=10)
    arrow(ax, (24.2, 52.5), (45.8, 53.5), "约束", fs=10)
    arrow(ax, (53, 11.0), (24.2, 13.0), "所属行业", fs=10)
    arrow(ax, (86, 41.2), (92, 23.8), "关联技能", fs=9.5, rad=-0.35, ls="--")

    ax.text(2, 1.5, "注：矩形表示实体类型，连线标注关系类型；(1:N) 表示基数约束。",
            fontsize=9.5, color=C_GRAY)
    save(fig, "fig4-2_ontology.png")


# --------------------------------------------------------- 图4-3 图谱构建流程图
def fig_pipeline():
    fig, ax = canvas(9.8, 9.4, (0, 112), (0, 100))
    steps = [
        ("文档接入\n（岗位 / 制度 / 流程）", 88),
        ("格式解析与清洗\n（去噪、分段、去重）", 75),
        ("MapReduce 并行分块\n（按语义边界切片）", 62),
        ("TF-IDF 文本块评分\n与关键词提取", 49),
        ("协同知识抽取\n（模板 + 规则 + 少样本提示）", 36),
        ("K-Means 实体对齐与融合", 23),
        ("质量校验\n（类型 / 关系 / 来源完整性）", 10),
    ]
    for text, y in steps:
        box(ax, 14, y - 4.2, 46, 8.4, text, fs=11.5)
    for i in range(len(steps) - 1):
        arrow(ax, (37, steps[i][1] - 4.2), (37, steps[i + 1][1] + 4.2))
    arrow(ax, (60, 10), (68, 10), "")
    box(ax, 68, 4.6, 34, 10.8, "Neo4j 图谱入库", fc=C_GREEN_L, ec=C_GREEN, fs=11.5)
    arrow(ax, (85, 15.4), (85, 24.0), "", ls="--", color=C_ORANGE)
    box(ax, 68, 24, 34, 10.8, "增量更新\n与版本记录", fc=C_ORANGE_L, ec=C_ORANGE, fs=11)
    # 增量文档回流：右侧绕回文档接入
    ax.plot([103, 103], [34.8, 88], ls="--", lw=1.2, color=C_ORANGE, zorder=1)
    ax.plot([103, 60], [88, 88], ls="--", lw=1.2, color=C_ORANGE, zorder=1)
    arrow(ax, (63.5, 88), (60, 88), color=C_ORANGE, ls="--")
    ax.text(104.8, 61, "增量文档回流", fontsize=9, color=C_ORANGE, rotation=90, va="center")
    save(fig, "fig4-3_pipeline.png")


# --------------------------------------------------------- 图4-4 问答流程图
def fig_qa():
    fig, ax = canvas(10.6, 8.8, (0, 106), (0, 94))
    box(ax, 4, 82, 30, 8, "用户自然语言提问", fc=C_GRAY_L, ec=C_GRAY, fs=11.5)
    box(ax, 4, 69, 30, 8, "问题预处理\n（纠错、指代消解）", fs=11)
    box(ax, 4, 56, 30, 8, "实体链接\n（候选生成 + 消歧打分）", fs=10.5)
    box(ax, 4, 43, 30, 8, "意图识别\n（类别 + 置信度）", fs=11)

    box(ax, 42, 72, 26, 7.5, "实体详情证据", fc=C_LIGHT, ec=C_BLUE, fs=10.5)
    box(ax, 42, 60, 26, 7.5, "关系路径证据", fc=C_LIGHT, ec=C_BLUE, fs=10.5)
    box(ax, 42, 48, 26, 7.5, "社区摘要证据", fc=C_LIGHT, ec=C_BLUE, fs=10.5)
    ax.text(55, 80.5, "GraphRAG 三路检索", fontsize=10.5, color=C_BLUE, ha="center")

    box(ax, 74, 60, 28, 8, "PageRank 证据排序\n与证据裁剪", fs=10.5)
    box(ax, 74, 47, 28, 8, "Prompt 组装\n（证据编号 + 约束）", fs=10.5)
    box(ax, 74, 34, 28, 8, "Qwen 生成答案", fs=11)
    box(ax, 74, 21, 28, 8, "溯源校验\n（引用编号回验）", fs=10.5)
    box(ax, 40, 8, 44, 9, "返回结构化答案 + 证据引用列表", fc=C_GREEN_L, ec=C_GREEN, fs=11.5)
    box(ax, 4, 8, 30, 9, "拒答 / 澄清追问\n（置信度低于阈值）", fc=C_ORANGE_L, ec=C_ORANGE, fs=10.5)

    arrow(ax, (19, 82), (19, 77.2))
    arrow(ax, (19, 69), (19, 64.2))
    arrow(ax, (19, 56), (19, 51.2))
    arrow(ax, (34, 47), (42, 47), "检索调度", fs=9)
    arrow(ax, (68, 75.8), (74, 64.5), "证据池", fs=9, rad=0.2)
    arrow(ax, (68, 63.8), (74, 64.0), "", fs=9)
    arrow(ax, (68, 51.8), (74, 60.5), "", fs=9, rad=-0.2)
    arrow(ax, (88, 60), (88, 55.2))
    arrow(ax, (88, 47), (88, 42.2))
    arrow(ax, (88, 34), (88, 29.2))
    arrow(ax, (88, 21), (88, 17.2))
    arrow(ax, (84, 17.2), (84, 12.5), fs=9)
    arrow(ax, (14, 43), (14, 17.2), "低置信度", fs=9, ls="--")
    save(fig, "fig4-4_qaflow.png")


# ------------------------------------------------------- 图5-1 MapReduce 流程图
def fig_mapreduce():
    fig, ax = canvas(10.6, 5.6, (0, 106), (0, 56))
    box(ax, 2, 22, 20, 14, "招聘文档集\n（HDFS）", fc=C_GRAY_L, ec=C_GRAY, fs=11)
    for i, y in enumerate([36, 22, 8]):
        box(ax, 27, y, 16, 10, f"输入分片 {i + 1}", fs=10.5)
    box(ax, 47, 33, 16, 11, "Map\n（解析 + 切块\n+ 局部统计）", fs=10, fc=C_ORANGE_L, ec=C_ORANGE)
    box(ax, 47, 19, 16, 9, "Map", fs=10.5, fc=C_ORANGE_L, ec=C_ORANGE)
    box(ax, 47, 6, 16, 9, "Map", fs=10.5, fc=C_ORANGE_L, ec=C_ORANGE)
    box(ax, 68, 18, 18, 20, "Shuffle &\nSort\n（按 key 分组）", fs=10, fc=C_GREEN_L, ec=C_GREEN)
    box(ax, 89, 24, 15, 12, "Reduce\n（合并统计\n与去重）", fs=10, fc=C_ORANGE_L, ec=C_ORANGE)

    arrow(ax, (22, 29), (27, 38), "", fs=9)
    arrow(ax, (22, 29), (27, 24), "", fs=9)
    arrow(ax, (22, 29), (27, 12), "", fs=9)
    for y0, y1 in [(36, 36.5), (36, 23.5), (36, 10.5), (22, 35.5), (22, 22.5), (22, 9.5), (8, 34.5), (8, 21.5), (8, 8.5)]:
        pass
    arrow(ax, (43, 41), (47, 38.5), "", fs=9)
    arrow(ax, (43, 27), (47, 23.5), "", fs=9)
    arrow(ax, (43, 13), (47, 10.5), "", fs=9)
    arrow(ax, (63, 38.5), (68, 32), "", fs=9)
    arrow(ax, (63, 23.5), (68, 27), "", fs=9)
    arrow(ax, (63, 10.5), (68, 22), "", fs=9)
    arrow(ax, (86, 28), (89, 28), "", fs=9)
    ax.text(53, 51, "并行度 = 分片数（示例为 3 个 Map 任务）", fontsize=9.5, color=C_GRAY, ha="center")
    save(fig, "fig5-1_mapreduce.png")


# ------------------------------------------------- 图5-2 协同知识抽取决策流程
def fig_extract():
    fig, ax = canvas(10.8, 8.8, (0, 116), (0, 100))
    box(ax, 32, 86, 40, 7.5, "文本块（含来源与置信度）", fc=C_GRAY_L, ec=C_GRAY, fs=11)
    box(ax, 32, 74, 40, 7.5, "模板匹配\n（岗位/技能/薪资模式）", fs=10.5)
    diamond(ax, 52, 62, 30, 10, "命中且置信度≥τ1？", fs=10.5)
    box(ax, 32, 44, 40, 7.5, "规则约束与本体校验\n（类型合法性、关系定义域）", fs=10)
    diamond(ax, 52, 32, 30, 10, "校验通过？", fs=10.5)
    box(ax, 32, 15, 40, 7.5, "少样本提示抽取\n（Qwen + 本体 Schema 约束）", fs=10, fc=C_ORANGE_L, ec=C_ORANGE)
    box(ax, 74, 74, 28, 9, "直接输出三元组\n（高置信）", fc=C_GREEN_L, ec=C_GREEN, fs=10.5)
    box(ax, 74, 43, 28, 9, "输出并标记\n规则来源", fc=C_GREEN_L, ec=C_GREEN, fs=10.5)
    box(ax, 74, 14, 28, 9, "二次校验后输出\n（低置信标记）", fc=C_ORANGE_L, ec=C_ORANGE, fs=10.5)
    box(ax, 28, 1.5, 44, 7, "统一结果：三元组 + 来源段落 + 置信度", fc=C_LIGHT, ec=C_BLUE, fs=10.5, bold=True)

    arrow(ax, (52, 86), (52, 81.5))
    arrow(ax, (52, 74), (52, 67.0))
    arrow(ax, (67, 62), (74, 76), "是", fs=9.5, rad=0.2)
    arrow(ax, (52, 57), (52, 51.5), "否", fs=9.5, toff=(3.2, 0))
    arrow(ax, (52, 44), (52, 37.0))
    arrow(ax, (67, 32), (74, 45), "是", fs=9.5, rad=0.2)
    arrow(ax, (52, 27), (52, 22.5), "否", fs=9.5, toff=(3.2, 0))
    arrow(ax, (72, 18.8), (74, 18.8), "", fs=9)
    # 三路结果汇聚
    for y in (78.5, 47.5, 18.5):
        ax.plot([102, 107], [y, y], ls="--", lw=1.1, color=C_GREEN)
    ax.plot([107, 107], [5.0, 78.5], ls="--", lw=1.1, color=C_GREEN)
    arrow(ax, (107, 5.0), (72.5, 5.0), color=C_GREEN, ls="--")
    ax.text(2, 95, "τ1、τ2 为置信度阈值；未命中模板时逐级下移到规则约束与少样本提示抽取。", fontsize=9.5, color=C_GRAY)
    save(fig, "fig5-2_extraction.png")


# ------------------------------------------- 图5-3 GraphRAG 三路证据检索示意图
def fig_graphrag():
    fig, ax = canvas(10.8, 6.6, (0, 108), (0, 70))
    box(ax, 2, 30, 18, 12, "问题 + 链接\n实体 + 意图", fc=C_GRAY_L, ec=C_GRAY, fs=10.5)
    box(ax, 27, 50, 26, 10, "① 实体详情：目标实体\n属性与邻接子图", fs=10, fc=C_LIGHT, ec=C_BLUE)
    box(ax, 27, 36, 26, 10, "② 关系路径：实体间\n1~3 跳路径", fs=10, fc=C_LIGHT, ec=C_BLUE)
    box(ax, 27, 22, 26, 10, "③ 社区摘要：实体所属\n社区的聚合描述", fs=10, fc=C_LIGHT, ec=C_BLUE)
    box(ax, 60, 32, 17, 20, "证据池\n（E1…En）\n去重与裁剪", fs=10.5, fc=C_GREEN_L, ec=C_GREEN)
    box(ax, 81, 32, 15, 20, "PageRank\n重要度排序", fs=10.5, fc=C_ORANGE_L, ec=C_ORANGE)
    box(ax, 78, 14, 26, 12, "Prompt：证据编号\n+ 引用约束", fs=10, fc=C_LIGHT, ec=C_BLUE)
    box(ax, 53, 14, 22, 12, "Qwen 生成\n带引用答案", fs=10.5, fc=C_GREEN_L, ec=C_GREEN)
    box(ax, 2, 14, 18, 12, "答案 + 证据\n列表（可溯源）", fs=10.5, fc=C_GREEN_L, ec=C_GREEN)

    arrow(ax, (20, 36), (27, 55), "", fs=9)
    arrow(ax, (20, 36), (27, 41), "", fs=9)
    arrow(ax, (20, 36), (27, 27), "", fs=9)
    arrow(ax, (53, 55), (60, 46), "", fs=9)
    arrow(ax, (53, 41), (60, 42), "", fs=9)
    arrow(ax, (53, 27), (60, 36), "", fs=9)
    arrow(ax, (77, 42), (81, 42), "", fs=9)
    arrow(ax, (88, 32), (88, 26), "", fs=9)
    arrow(ax, (78, 20), (75, 20), "", fs=9)
    arrow(ax, (53, 20), (22, 20), "", fs=9)
    ax.text(48, 66, "Neo4j 图数据库", fontsize=10.5, color=C_BLUE)
    save(fig, "fig5-3_graphrag.png")


# ---------------------------------------------------------- 图6-1 问答质量对比
def fig_quality():
    labels = ["意图匹配\n准确率", "答案结构化率", "证据覆盖率", "幻觉率（越低越好）"]
    base = [0.71, 0.34, 0.00, 0.24]
    rag = [0.84, 0.61, 0.67, 0.11]
    ours = [0.93, 0.94, 0.96, 0.04]
    x = np.arange(len(labels))
    w = 0.24
    fig, ax = plt.subplots(figsize=(8.6, 4.7))
    ax.bar(x - w, base, w, label="通用大模型直答", color="#B8C4CF", edgecolor="#6B7B8A")
    ax.bar(x, rag, w, label="传统 RAG", color="#7FA6C9", edgecolor="#2E5C8A")
    ax.bar(x + w, ours, w, label="本系统（GraphRAG）", color="#C0703C", edgecolor="#8A4B24")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=10.5)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("指标取值（比例）", fontsize=10.5)
    ax.grid(axis="y", ls=":", color="#CCCCCC", lw=0.8)
    ax.set_axisbelow(True)
    for spine in ["top", "right"]:
        ax.spines[spine].set_visible(False)
    for i, vals in enumerate(zip(base, rag, ours)):
        for j, v in enumerate(vals):
            ax.text(i + (j - 1) * w, v + 0.02, f"{v:.2f}", ha="center", fontsize=8.5, color="#333333")
    ax.legend(frameon=False, fontsize=10, loc="upper right", ncol=3, bbox_to_anchor=(1.0, 1.12))
    fig.tight_layout()
    save(fig, "fig6-1_quality.png")


# ------------------------------------------------------------ 图6-2 加速比曲线
def fig_speedup():
    nodes = np.array([1, 2, 3, 4])
    speed = np.array([1.00, 1.86, 2.54, 3.18])
    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    ax.plot(nodes, nodes, ls="--", lw=1.2, color="#9AA8B5", label="线性加速比（理论上限）")
    ax.plot(nodes, speed, marker="o", ms=6, lw=1.8, color="#2E5C8A", label="实测加速比")
    for n, s in zip(nodes, speed):
        ax.annotate(f"{s:.2f}", (n, s), textcoords="offset points", xytext=(6, -12), fontsize=9, color="#2E5C8A")
    ax.set_xlabel("计算节点数", fontsize=10.5)
    ax.set_ylabel("加速比", fontsize=10.5)
    ax.set_xticks(nodes)
    ax.set_ylim(0.8, 4.4)
    ax.grid(ls=":", color="#CCCCCC", lw=0.8)
    ax.set_axisbelow(True)
    for spine in ["top", "right"]:
        ax.spines[spine].set_visible(False)
    ax.legend(frameon=False, fontsize=9.5, loc="upper left")
    fig.tight_layout()
    save(fig, "fig6-2_speedup.png")


if __name__ == "__main__":
    fig_usecase()
    fig_arch()
    fig_ontology()
    fig_pipeline()
    fig_qa()
    fig_mapreduce()
    fig_extract()
    fig_graphrag()
    fig_quality()
    fig_speedup()
