# -*- coding: utf-8 -*-
"""生成《基于 GraphRAG 的招聘信息智能问答系统》毕业答辩 PPT。
版式仿照所提供的咨询提案模板：蓝白学术底、丝带波浪、玻璃卡片、大编号章节页。
"""
import os
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.oxml.ns import qn
from lxml import etree

BASE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(BASE, "assets")

# ---------------- 视觉规范 ----------------
NAVY = RGBColor(0x14, 0x3A, 0x6E)      # 主深蓝
BLUE = RGBColor(0x1F, 0x4E, 0x9C)      # 品牌蓝
MID = RGBColor(0x2E, 0x6B, 0xC4)       # 中蓝
SKY = RGBColor(0x5B, 0x93, 0xD8)       # 亮蓝
PALE = RGBColor(0xE8, 0xF1, 0xFC)      # 淡蓝
INK = RGBColor(0x18, 0x2C, 0x45)       # 正文
MUTED = RGBColor(0x5A, 0x71, 0x8C)     # 次要
GOLD = RGBColor(0xC0, 0x99, 0x4B)      # 金色点缀
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
LINE = RGBColor(0xDD, 0xE8, 0xF6)

BODY = "微软雅黑"
TITLE_FONT = "微软雅黑"
BRUSH = "华文隶书"

SW, SH = 13.333, 7.5
ML = 0.86                             # 左右边距

prs = Presentation()
prs.slide_width = Inches(SW)
prs.slide_height = Inches(SH)
BLANK = prs.slide_layouts[6]


# ---------------- 基础工具 ----------------
def set_run_font(run, name, size=None, color=None, bold=None, spc=None, italic=None):
    run.font.name = name
    rPr = run._r.get_or_add_rPr()
    ea = rPr.find(qn("a:ea"))
    if ea is None:
        ea = etree.SubElement(rPr, qn("a:ea"))
    ea.set("typeface", name)
    cs = rPr.find(qn("a:cs"))
    if cs is None:
        cs = etree.SubElement(rPr, qn("a:cs"))
    cs.set("typeface", name)
    if size is not None:
        run.font.size = Pt(size)
    if color is not None:
        run.font.color.rgb = color
    if bold is not None:
        run.font.bold = bold
    if italic is not None:
        run.font.italic = italic
    if spc is not None:
        rPr.set("spc", str(int(spc * 100)))


def textbox(slide, x, y, w, h, lines, font=BODY, size=12, color=INK, bold=False,
            align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, line_spacing=1.35,
            space_after=4, wrap=True, margins=(0, 0, 0, 0)):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = wrap
    tf.vertical_anchor = anchor
    tf.margin_left, tf.margin_right, tf.margin_top, tf.margin_bottom = [Inches(m) for m in margins]
    tf.paragraphs[0].text = ""
    if isinstance(lines, str):
        lines = [lines]
    for i, item in enumerate(lines):
        if isinstance(item, dict):
            txt = item.get("t", "")
            p_size = item.get("size", size)
            p_color = item.get("color", color)
            p_bold = item.get("bold", bold)
            p_align = item.get("align", align)
            p_space = item.get("space", space_after)
            p_ls = item.get("ls", line_spacing)
            p_font = item.get("font", font)
            p_spc = item.get("spc")
            p_italic = item.get("italic")
        else:
            txt, p_size, p_color, p_bold = item, size, color, bold
            p_align, p_space, p_ls, p_font, p_spc, p_italic = align, space_after, line_spacing, font, None, None
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = p_align
        p.line_spacing = p_ls
        p.space_after = Pt(p_space)
        p.space_before = Pt(0)
        run = p.add_run()
        run.text = txt
        set_run_font(run, p_font, p_size, p_color, p_bold, p_spc, p_italic)
    return box


def rect(slide, x, y, w, h, fill=None, alpha=100, line=None, line_w=1.0,
         shape=MSO_SHAPE.RECTANGLE, radius=None, glow=False):
    sp = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if radius is not None and shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        sp.adjustments[0] = radius
    if fill is None:
        sp.fill.background()
    else:
        sp.fill.solid()
        sp.fill.fore_color.rgb = fill
        if alpha < 100:
            srgb = sp.fill.fore_color._xFill.find(qn("a:srgbClr"))
            a = etree.SubElement(srgb, qn("a:alpha"))
            a.set("val", str(int(alpha * 1000)))
    if line is None:
        sp.line.fill.background()
    else:
        sp.line.color.rgb = line
        sp.line.width = Pt(line_w)
    sp.shadow.inherit = False
    if sp.has_text_frame:
        sp.text_frame.word_wrap = True
        sp.text_frame.margin_left = sp.text_frame.margin_right = 0
        sp.text_frame.margin_top = sp.text_frame.margin_bottom = 0
    return sp


def shape_text(sp, text, size=12, color=WHITE, bold=True, font=BODY,
               align=PP_ALIGN.CENTER, spc=None, ls=1.1):
    tf = sp.text_frame
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = align
    p.line_spacing = ls
    run = p.add_run()
    run.text = text
    set_run_font(run, font, size, color, bold, spc)
    return sp


def hline(slide, x, y, w, color=GOLD, thick=1.6, alpha=100):
    sp = slide.shapes.add_connector(1, Inches(x), Inches(y), Inches(x + w), Inches(y))
    sp.line.color.rgb = color
    sp.line.width = Pt(thick)
    if alpha < 100:
        ln = sp.line._get_or_add_ln()
        srgb = ln.find(qn("a:solidFill")).find(qn("a:srgbClr"))
        a = etree.SubElement(srgb, qn("a:alpha"))
        a.set("val", str(int(alpha * 1000)))
    return sp


def vline(slide, x, y, h, color=LINE, thick=1.0):
    sp = slide.shapes.add_connector(1, Inches(x), Inches(y), Inches(x), Inches(y + h))
    sp.line.color.rgb = color
    sp.line.width = Pt(thick)
    return sp


def text_outline(run, color=RGBColor(0x2E, 0x6B, 0xC4), pt=1.0):
    """把文字设为空心描边（用于大号章节数字与 THANKS）。"""
    rPr = run._r.get_or_add_rPr()
    for tag in ("a:solidFill", "a:noFill"):
        old = rPr.find(qn(tag))
        if old is not None:
            rPr.remove(old)
    ln = etree.Element(qn("a:ln"))
    ln.set("w", str(int(pt * 12700)))
    sf = etree.SubElement(ln, qn("a:solidFill"))
    c = etree.SubElement(sf, qn("a:srgbClr"))
    c.set("val", "%02X%02X%02X" % (color[0], color[1], color[2]))
    rPr.insert(0, ln)
    rPr.insert(1, etree.Element(qn("a:noFill")))


def outline_text(slide, x, y, w, h, text, size, color=MID, pt=1.2,
                 align=PP_ALIGN.CENTER, font=TITLE_FONT, spc=0):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = False
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    set_run_font(run, font, size, color, True, spc)
    text_outline(run, color, pt)
    return box


def new_slide(bg="bg_content.jpg"):
    slide = prs.slides.add_slide(BLANK)
    slide.shapes.add_picture(os.path.join(ASSETS, bg), 0, 0,
                             width=prs.slide_width, height=prs.slide_height)
    return slide


def content_head(slide, num, title, kicker=None, tag=None):
    """内容页页眉：编号 + 标题 + 金色短线 + 右侧标签"""
    textbox(slide, ML, 0.40, 0.62, 0.5, [{"t": num, "size": 21, "color": MID, "bold": True,
                                          "font": TITLE_FONT}])
    textbox(slide, ML + 0.55, 0.40, 8.6, 0.52, [{"t": title, "size": 23, "color": NAVY,
                                                 "bold": True, "font": TITLE_FONT, "spc": 0.6}])
    hline(slide, ML + 0.57, 0.98, 1.05, GOLD, 2.0)
    if kicker:
        textbox(slide, ML + 1.75, 0.86, 7.4, 0.3,
                [{"t": kicker, "size": 10.5, "color": MUTED}])
    if tag:
        cap = rect(slide, SW - ML - 1.72, 0.45, 1.72, 0.36, fill=PALE, alpha=100,
                   line=RGBColor(0xCB, 0xDD, 0xF2), shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.5)
        shape_text(cap, tag, size=9.5, color=MID, bold=True, spc=0.8)


def footer(slide, page, section=None, tone="light"):
    text_color = RGBColor(0xCF, 0xE2, 0xF8) if tone == "light" else RGBColor(0x6B, 0x85, 0xA3)
    num_color = WHITE if tone == "light" else MID
    textbox(slide, ML, 6.86, 6.5, 0.3,
            [{"t": "基于 GraphRAG 的招聘信息智能问答系统" + ("   |   " + section if section else ""),
              "size": 8.5, "color": text_color}])
    textbox(slide, SW - ML - 0.6, 6.83, 0.6, 0.3,
            [{"t": "%02d" % page, "size": 10.5, "color": num_color, "bold": True, "align": PP_ALIGN.RIGHT}])


def card(slide, x, y, w, h, alpha=86, radius=0.06, line=LINE, fill=WHITE, accent=None):
    sp = rect(slide, x, y, w, h, fill=fill, alpha=alpha, line=line, line_w=1.0,
              shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=radius)
    if accent:
        bar = rect(slide, x, y + 0.30, 0.075, h - 0.60, fill=accent, alpha=100)
        bar.line.fill.background()
    return sp


def capsule(slide, x, y, w, h, text, fill=MID, color=WHITE, size=11, bold=True, alpha=100):
    sp = rect(slide, x, y, w, h, fill=fill, alpha=alpha, line=None,
              shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.5)
    shape_text(sp, text, size=size, color=color, bold=bold, spc=0.5)
    return sp


def circle_num(slide, x, y, d, text, fill=BLUE, color=WHITE, size=14):
    sp = rect(slide, x, y, d, d, fill=fill, alpha=100, line=None, shape=MSO_SHAPE.OVAL)
    shape_text(sp, text, size=size, color=color, bold=True)
    return sp


def bullets(slide, x, y, w, items, size=10.8, color=INK, gap=7, dot_color=MID, ls=1.4):
    lines = []
    for it in items:
        lines.append({"t": "· " + it, "size": size, "color": color, "ls": ls, "space": gap})
    textbox(slide, x, y, w, 4.0, lines)


def note_band(slide, text, y=6.05, color=MID):
    """底部结论带"""
    sp = rect(slide, ML, y, SW - 2 * ML, 0.58, fill=WHITE, alpha=72, line=LINE,
              shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.5)
    bar = rect(slide, ML + 0.10, y + 0.10, 0.055, 0.38, fill=color, alpha=100)
    textbox(slide, ML + 0.34, y + 0.13, SW - 2 * ML - 0.6, 0.36,
            [{"t": text, "size": 12, "color": NAVY, "bold": True, "spc": 0.4}],
            anchor=MSO_ANCHOR.MIDDLE)
    return sp


# ---------------- 01 封面 ----------------
def slide_cover():
    s = new_slide("bg_cover.jpg")
    badge = rect(s, ML, 0.78, 2.28, 0.40, fill=None, line=RGBColor(0x8F, 0xB8, 0xE8),
                 line_w=0.9, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.5)
    shape_text(badge, "本科毕业设计 · 答辩汇报", size=9.5, color=RGBColor(0xC6, 0xDD, 0xF6),
               bold=False, spc=1.2)

    textbox(s, ML, 1.62, 9.5, 0.5,
            [{"t": "THESIS  DEFENSE", "size": 11, "color": RGBColor(0x8F, 0xB8, 0xE8), "spc": 3.0}])
    textbox(s, ML - 0.04, 2.02, 11.4, 2.30,
            [{"t": "基于 GraphRAG 的", "size": 46, "color": WHITE, "bold": True,
              "font": BRUSH, "ls": 1.16},
             {"t": "招聘信息智能问答系统", "size": 46, "color": WHITE, "bold": True,
              "font": BRUSH, "ls": 1.16}])
    hline(s, ML + 0.06, 4.28, 3.4, GOLD, 2.0)

    band = rect(s, ML, 4.55, 7.85, 0.60, fill=RGBColor(0x1B, 0x4E, 0x93), alpha=88,
                line=RGBColor(0x5B, 0x93, 0xD8), line_w=0.9,
                shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.5)
    shape_text(band, "图谱构建  ·  三路证据检索  ·  可溯源问答  ·  求职诊断", size=11.5,
               color=WHITE, bold=False, spc=1.0)

    info_y = 5.62
    items = [("答辩人", "郭家豪"), ("指导教师", "刘泽宇"), ("专业", "数据科学与大数据技术"),
             ("日期", "2026.12")]
    widths = [2.35, 2.35, 3.55, 2.0]
    x = ML
    for (k, v), w in zip(items, widths):
        textbox(s, x, info_y, w, 0.28, [{"t": k, "size": 9.5, "color": RGBColor(0x9F, 0xC0, 0xE6)}])
        textbox(s, x, info_y + 0.30, w, 0.34, [{"t": v, "size": 13, "color": WHITE, "bold": True}])
        x += w + 0.12


# ---------------- 02 目录 ----------------
TOC = [
    ("壹", "研究背景与需求", ["招聘问答的三个断点", "项目切入点与目标"]),
    ("贰", "系统设计", ["总体分层与八大模块", "数据到图谱的构建链路"]),
    ("叁", "关键技术", ["三路证据检索与融合", "实体链接与意图识别", "引用校验与可信生成"]),
    ("肆", "实现与验证", ["系统实现与运行效果", "实验评估与方案对比"]),
    ("伍", "总结与展望", ["创新点与工作量", "不足与后续计划"]),
]


def slide_toc(page):
    s = new_slide("bg_divider.jpg")
    textbox(s, 0, 0.62, SW, 0.5, [{"t": "CONTENTS", "size": 12, "color": SKY,
                                   "bold": True, "align": PP_ALIGN.CENTER, "spc": 4.5}])
    textbox(s, 0, 0.95, SW, 0.7, [{"t": "目  录", "size": 32, "color": NAVY, "bold": True,
                                   "align": PP_ALIGN.CENTER, "spc": 2.0}])
    hline(s, SW / 2 - 0.75, 1.72, 1.5, GOLD, 2.0)

    n = len(TOC)
    gap = 0.30
    w = (SW - 2 * ML - gap * (n - 1)) / n
    for i, (num, title, subs) in enumerate(TOC):
        x = ML + i * (w + gap)
        y = 2.00
        h = 3.42
        card(s, x, y, w, h, alpha=78, radius=0.05)
        ring = rect(s, x + w / 2 - 0.40, y + 0.32, 0.80, 0.80, fill=None,
                    line=RGBColor(0xC3, 0xD8, 0xF1), line_w=1.2, shape=MSO_SHAPE.OVAL)
        circle_num(s, x + w / 2 - 0.34, y + 0.38, 0.68, num, fill=BLUE, size=17)
        textbox(s, x + 0.12, y + 1.28, w - 0.24, 0.5,
                [{"t": title, "size": 12.5, "color": NAVY, "bold": True,
                  "align": PP_ALIGN.CENTER, "spc": 0.4}])
        hline(s, x + w / 2 - 0.22, y + 1.74, 0.44, RGBColor(0xC9, 0xDC, 0xEF), 1.2)
        textbox(s, x + 0.16, y + 1.94, w - 0.32, 1.3,
                [{"t": "· " + t, "size": 9.2, "color": MUTED, "ls": 1.35, "space": 6} for t in subs])
    footer(s, page, tone="dark")


# ---------------- 章节页 ----------------
def slide_section(num, title, sub, page):
    s = new_slide("bg_divider.jpg")
    outline_text(s, 0, 0.86, SW, 1.6, num, 104, MID, 1.3, spc=2)
    textbox(s, 0, 2.34, SW, 0.9, [{"t": title, "size": 40, "color": NAVY, "bold": True,
                                   "align": PP_ALIGN.CENTER, "font": BRUSH, "spc": 3.0}])
    hline(s, SW / 2 - 0.55, 3.34, 1.1, GOLD, 2.0)
    band = rect(s, SW / 2 - 4.0, 3.56, 8.0, 0.52, fill=RGBColor(0x1B, 0x4E, 0x93), alpha=90,
                line=None, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.5)
    shape_text(band, sub, size=11, color=WHITE, bold=False, spc=1.0)

    # 章节进度点
    total = 5
    idx = int(num)
    for i in range(total):
        d = 0.13 if i + 1 != idx else 0.20
        x = SW / 2 - (total * 0.34) / 2 + i * 0.34 + (0.34 - d) / 2
        color = MID if i + 1 == idx else RGBColor(0xC9, 0xDD, 0xF2)
        rect(s, x, 6.55 + (0.20 - d) / 2, d, d, fill=color, alpha=100, line=None,
             shape=MSO_SHAPE.OVAL)
    textbox(s, 0, 6.95, SW, 0.3,
            [{"t": "PART %s / 05" % num, "size": 8.5, "color": MUTED,
              "align": PP_ALIGN.CENTER, "spc": 2.5}])


# ---------------- 04 三类用户痛点 ----------------
def slide_pain(page):
    s = new_slide()
    content_head(s, "01", "招聘问答的三个真实断点", "招聘信息分散在多个平台，问答缺少可核对的依据", "PROBLEM")
    textbox(s, ML, 1.28, 11.6, 0.4,
            [{"t": "三类角色，各自卡在不同的环节", "size": 12.5, "color": NAVY, "bold": True}])

    cols = [
        ("求职者", "找不到", [
            "岗位、技能要求、薪资口径分散在多个平台，同岗不同价",
            "「我这个专业能投什么」缺少可核对的数据支撑",
            "对经验、学历门槛的理解依赖零散经验帖"],
         "简历投递前的信息成本最高"),
        ("招聘方", "答不准", [
            "同类岗位的职位描述反复撰写，技能表述不统一",
            "候选人技能与岗位要求的匹配依赖人工筛选",
            "岗位画像缺少结构化沉淀，难以复用"],
         "重复描述多，匹配效率低"),
        ("院校就业指导", "追不深", [
            "学生提问高度重复，人工答疑难以覆盖",
            "回答多为经验判断，缺少图谱与统计数据背书",
            "咨询记录零散，难以复盘与沉淀"],
         "答疑覆盖有限，结论难追溯"),
    ]
    w = 3.62
    gap = 0.34
    for i, (role, pain, items, foot) in enumerate(cols):
        x = ML + i * (w + gap)
        y = 1.76
        card(s, x, y, w, 3.86, alpha=88, accent=MID)
        circle_num(s, x + 0.30, y + 0.30, 0.46, "0%d" % (i + 1), fill=MID, size=10.5)
        textbox(s, x + 0.88, y + 0.34, w - 1.2, 0.36,
                [{"t": role, "size": 14, "color": NAVY, "bold": True}])
        capsule(s, x + w - 1.10, y + 0.36, 0.86, 0.30, pain, fill=RGBColor(0xE8, 0xF1, 0xFC),
                color=MID, size=9.5)
        bullets(s, x + 0.32, y + 1.02, w - 0.62, items, size=9.6, gap=9, ls=1.45)
        hline(s, x + 0.32, y + 3.02, w - 0.62, RGBColor(0xDD, 0xE8, 0xF6), 1.0)
        textbox(s, x + 0.32, y + 3.12, w - 0.62, 0.55,
                [{"t": foot, "size": 9.2, "color": MUTED}])

    note_band(s, "找不到依据、答不准口径、追不深过程 —— 缺的不是一句话，而是一条可核对的证据链", y=5.86)
    footer(s, page, "研究背景与需求")


# ---------------- 05 项目切入点 ----------------
def slide_entry(page):
    s = new_slide()
    content_head(s, "01", "项目切入点：把表格变成证据", "通用大模型会回答，但不会为每句话给出招聘数据中的出处", "APPROACH")

    steps = [("一", "数据治理"), ("二", "图谱构建"), ("三", "可溯源问答"), ("四", "诊断与运营")]
    bw = 2.34
    gap = 0.46
    total = 4 * bw + 3 * gap
    x0 = (SW - total) / 2
    for i, (num, name) in enumerate(steps):
        x = x0 + i * (bw + gap)
        band = rect(s, x, 1.42, bw, 1.02, fill=MID, alpha=100, line=None,
                    shape=MSO_SHAPE.CHEVRON if i else MSO_SHAPE.PENTAGON)
        textbox(s, x + 0.18, 1.50, bw - 0.36, 0.28,
                [{"t": num, "size": 10, "color": RGBColor(0xCF, 0xE2, 0xF8), "align": PP_ALIGN.CENTER}])
        textbox(s, x + 0.18, 1.74, bw - 0.36, 0.4,
                [{"t": name, "size": 13, "color": WHITE, "bold": True, "align": PP_ALIGN.CENTER}])

    capsule(s, ML, 2.74, 1.78, 0.34, "为何不直接用大模型", fill=RGBColor(0xE8, 0xF1, 0xFC),
            color=NAVY, size=9)
    textbox(s, ML + 1.96, 2.70, SW - 2 * ML - 1.98, 0.86,
            [{"t": "通用大模型能生成流畅回答，却不知道这个岗位今年的真实薪资区间、这项技能被多少职位要求；"
                   "更不会为每句话标注出处。本项目先把招聘表格建成知识图谱，再让检索围绕实体与关系展开，"
                   "回答逐句可追溯到具体证据。", "size": 10.8, "color": INK, "ls": 1.5}])

    feats = [("结构化", "职位、技能、企业、城市、薪资抽成 10 类实体、8 类关系"),
             ("可溯源", "每条证据带 [E1] 编号，答案与证据一一对应"),
             ("可降级", "证据不足时改为语义扩展或图谱统计，不做无依据作答"),
             ("可复用", "图谱与检索接口同时服务问答、诊断、检索三个模块")]
    fw = 2.82
    fg = 0.26
    fy = 3.74
    for i, (k, v) in enumerate(feats):
        x = ML + i * (fw + fg)
        card(s, x, fy, fw, 1.66, alpha=84)
        rect(s, x + 0.26, fy + 0.26, 0.30, 0.30, fill=None, line=MID, line_w=1.4,
             shape=MSO_SHAPE.OVAL)
        rect(s, x + 0.33, fy + 0.33, 0.16, 0.16, fill=MID, alpha=100, line=None,
             shape=MSO_SHAPE.OVAL)
        textbox(s, x + 0.68, fy + 0.26, fw - 0.9, 0.32,
                [{"t": k, "size": 11.5, "color": NAVY, "bold": True}])
        textbox(s, x + 0.26, fy + 0.72, fw - 0.5, 0.82,
                [{"t": v, "size": 9.4, "color": MUTED, "ls": 1.45}])

    note_band(s, "目标：从「会说话」到「有依据」—— 系统的输出不是一句答案，而是一条可核对的证据链", y=5.86)
    footer(s, page, "研究背景与需求")


# ---------------- 07 设计目标与总体分层 ----------------
def slide_arch(page):
    s = new_slide()
    content_head(s, "02", "总体设计：一张图、三条链路、八个模块", "分层解耦，让图谱与检索能力被所有前端模块复用", "DESIGN")

    layers = [
        ("服务层", "问答 · 诊断 · 检索 · 运营", "GraphRAG 检索、意图识别、引用校验、推荐与统计", MID),
        ("图谱层", "实体 · 关系 · 社区", "K-Means 实体对齐、冲突检测、Neo4j 镜像与内存图", BLUE),
        ("数据层", "字段 · 文档 · 快照", "Excel 清洗、句子感知分块、静态快照导出", NAVY),
    ]
    w = 7.55
    y = 1.40
    for i, (name, sub, desc, color) in enumerate(layers):
        yy = y + i * 1.24
        card(s, ML, yy, w, 1.02, alpha=88)
        tag = rect(s, ML, yy, 1.42, 1.02, fill=color, alpha=100, line=None,
                   shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.08)
        shape_text(tag, name, size=13.5, color=WHITE, bold=True, spc=2.0)
        textbox(s, ML + 1.66, yy + 0.20, w - 1.9, 0.32,
                [{"t": sub, "size": 11.5, "color": NAVY, "bold": True}])
        textbox(s, ML + 1.66, yy + 0.56, w - 1.9, 0.34,
                [{"t": desc, "size": 9.6, "color": MUTED}])

    rx = ML + w + 0.36
    rw = SW - ML - rx
    card(s, rx, 1.40, rw, 3.74, alpha=78)
    textbox(s, rx + 0.26, 1.54, rw - 0.5, 0.34,
            [{"t": "八大功能模块", "size": 11.5, "color": NAVY, "bold": True}])
    mods = ["数据工作台", "AI 智能问答", "求职诊断", "职位检索",
            "知识图谱", "图谱维护", "运营分析", "系统架构"]
    cw = (rw - 0.52 - 0.16) / 2
    for i, m in enumerate(mods):
        cx = rx + 0.26 + (i % 2) * (cw + 0.16)
        cy = 1.96 + (i // 2) * 0.57
        chip = rect(s, cx, cy, cw, 0.44, fill=WHITE, alpha=92, line=RGBColor(0xD3, 0xE3, 0xF5),
                    shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.14)
        shape_text(chip, m, size=9.8, color=BLUE, bold=True, spc=0.3)

    textbox(s, rx + 0.26, 4.28, rw - 0.5, 0.32,
            [{"t": "技术栈", "size": 11.5, "color": NAVY, "bold": True}])
    tech = "FastAPI · Vue 3（免构建）· Neo4j 可选镜像 · MapReduce / Hadoop Streaming · 通义千问 · OpenAI 兼容接口"
    textbox(s, rx + 0.26, 4.60, rw - 0.46, 0.46,
            [{"t": tech, "size": 8.8, "color": MUTED, "ls": 1.42}])

    note_band(s, "写操作与重建在图谱维护模块完成，读操作全部走统一检索接口，前端八个模块共用同一套证据", y=5.30)
    footer(s, page, "系统设计")


# ---------------- 08 数据与图谱构建 ----------------
def slide_build(page):
    s = new_slide()
    content_head(s, "02", "从 Excel 到知识图谱的四步链路", "真实招聘数据 104.8 万条，经抽样、抽取、对齐后落图", "PIPELINE")

    steps = [
        ("STEP 01", "清洗与文档化", "字段对齐、去重与缺失值处理，按城市分层抽样，生成 2,504 篇招聘文档"),
        ("STEP 02", "MapReduce 两阶段抽取", "字段模板、句式模板、规则约束、少样本提示四路协同，产出候选三元组"),
        ("STEP 03", "对齐与冲突检测", "K-Means 聚类消歧，检测同名异类型、属性多版本与孤立实体"),
        ("STEP 04", "落盘与镜像同步", "内存图 + Neo4j 双写，镜像失败自动降级为纯内存模式"),
    ]
    w = 7.35
    for i, (tag, name, desc) in enumerate(steps):
        y = 1.40 + i * 1.16
        card(s, ML, y, w, 0.98, alpha=88)
        num = rect(s, ML + 0.22, y + 0.22, 1.06, 0.54, fill=PALE, alpha=100, line=None,
                   shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.18)
        shape_text(num, tag, size=8.6, color=MID, bold=True, spc=0.6)
        textbox(s, ML + 1.44, y + 0.16, w - 1.7, 0.32,
                [{"t": name, "size": 12.5, "color": NAVY, "bold": True}])
        textbox(s, ML + 1.44, y + 0.50, w - 1.72, 0.42,
                [{"t": desc, "size": 9.3, "color": MUTED, "ls": 1.45}])
        if i < len(steps) - 1:
            vline(s, ML + 0.75, y + 0.98, 0.18, RGBColor(0xC5, 0xD9, 0xF0), 1.4)

    rx = ML + w + 0.40
    rw = SW - ML - rx
    kpis = [("14,047", "实体", "10 类实体类型"), ("69,638", "关系", "8 类关系"),
            ("2,504", "文档", "句子感知分块"), ("6,623", "覆盖职位", "按城市分层抽样")]
    for i, (num, unit, note) in enumerate(kpis):
        cy = 1.40 + i * 1.16
        card(s, rx, cy, rw, 0.98, alpha=80)
        textbox(s, rx + 0.22, cy + 0.16, rw - 0.44, 0.46,
                [{"t": num, "size": 19, "color": BLUE, "bold": True, "font": TITLE_FONT}])
        textbox(s, rx + 0.24, cy + 0.62, rw - 0.48, 0.28,
                [{"t": unit + " · " + note, "size": 8.8, "color": MUTED}])

    note_band(s, "抽取结果全部经过三元组校验去重后才入库，保证图谱里每条边都有来源文档可回指", y=6.02)
    footer(s, page, "系统设计")


# ---------------- 10 三路证据 ----------------
def slide_evidence(page):
    s = new_slide()
    content_head(s, "03", "GraphRAG：三路证据检索与融合排序", "同一问题从三个视角召回证据，再统一排序进入生成器", "RETRIEVAL")

    cols = [
        ("关系路径证据", "沿 REQUIRE / LOCATED / OFFER 等关系做多跳扩展，回答「这个岗位要求什么、在哪招」", "命中结构化事实"),
        ("社区摘要证据", "社区检测后生成摘要，回答「整体就业形势、哪些方向需求最大」这类概况问题", "覆盖宏观问题"),
        ("邻域证据", "实体自身属性与一度关系，定位城市、经验、学历、薪资区间等精确事实", "保证细节准确"),
    ]
    w = 3.62
    gap = 0.34
    for i, (title, desc, tag) in enumerate(cols):
        x = ML + i * (w + gap)
        y = 1.34
        card(s, x, y, w, 2.40, alpha=88, accent=MID)
        textbox(s, x + 0.32, y + 0.24, w - 0.6, 0.36, [{"t": title, "size": 13, "color": NAVY, "bold": True}])
        textbox(s, x + 0.32, y + 0.70, w - 0.62, 1.24, [{"t": desc, "size": 9.6, "color": MUTED, "ls": 1.55}])
        capsule(s, x + 0.32, y + 1.92, 1.62, 0.32, tag, fill=PALE, color=MID, size=9)

    fuse_y = 3.90
    card(s, ML, fuse_y, SW - 2 * ML, 0.82, alpha=86)
    labels = ["证据召回", "PageRank", "相关度加权", "Top-K 融合", "生成器"]
    bw = 1.86
    for i, l in enumerate(labels):
        x = ML + 0.34 + i * (bw + 0.22)
        band = rect(s, x, fuse_y + 0.20, bw, 0.42, fill=MID if i < 4 else BLUE, alpha=100,
                    line=None, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.4)
        shape_text(band, l, size=9.6, color=WHITE, bold=True, spc=0.4)
        if i < 4:
            textbox(s, x + bw + 0.02, fuse_y + 0.26, 0.2, 0.3,
                    [{"t": "›", "size": 15, "color": RGBColor(0x9F, 0xBE, 0xDD), "bold": True}])

    textbox(s, ML, 4.92, 5.6, 0.34, [{"t": "证据进入生成器前的三道校验", "size": 11, "color": NAVY, "bold": True}])
    checks = [("引用合法", "只允许引用已召回证据编号，非法引用剔除"),
              ("数字可核", "答案中的数字必须出现在证据文本中"),
              ("置信度", "链接分与证据分加权，低于阈值拒答")]
    cw = 3.62
    for i, (k, v) in enumerate(checks):
        x = ML + i * (cw + 0.34)
        textbox(s, x, 5.30, 0.34, 0.3, [{"t": "0%d" % (i + 1), "size": 10, "color": MID, "bold": True}])
        textbox(s, x + 0.34, 5.28, cw - 0.36, 0.32, [{"t": k, "size": 10.5, "color": NAVY, "bold": True}])
        textbox(s, x + 0.34, 5.60, cw - 0.36, 0.36, [{"t": v, "size": 9, "color": MUTED, "ls": 1.4}])

    footer(s, page, "关键技术")


# ---------------- 11 四步问答链路 ----------------
def slide_flow(page):
    s = new_slide()
    content_head(s, "03", "一次提问的四步判断", "以「数据科学与大数据技术毕业应该找什么工作」为例", "FLOW")

    blocks = [
        ("1", "理解问题", "实体链接：名称、别名、归一化后匹配图谱节点；意图识别：薪资、技能、城市、企业、推荐、统计六类。"),
        ("2", "找到依据", "三路召回构建证据集并编号 [E1]…[En]，每条证据保留来源文档与关系路径。"),
        ("3", "决定路径", "证据充分走生成式回答；证据不足先做语义扩展，仍不足则退到图谱统计。"),
        ("4", "返回结果", "答案逐句带引用，界面同步给出证据面板、置信度与耗时。"),
    ]
    pos = [(ML, 1.44, 5.55), (ML + 5.95, 1.44, 5.55),
           (ML, 3.62, 5.55), (ML + 5.95, 3.62, 5.55)]
    for (num, title, desc), (x, y, w) in zip(blocks, pos):
        card(s, x, y, w, 1.92, alpha=88)
        circle_num(s, x + 0.28, y + 0.26, 0.52, num, fill=MID, size=15)
        textbox(s, x + 0.94, y + 0.30, w - 1.3, 0.36, [{"t": title, "size": 13, "color": NAVY, "bold": True}])
        textbox(s, x + 0.94, y + 0.76, w - 1.24, 1.0, [{"t": desc, "size": 9.8, "color": MUTED, "ls": 1.55}])

    note_band(s, "系统先判断「要回答」还是「要统计」，再决定生成方式 —— 不把不确定的问题包装成确定的答案", y=5.80)
    footer(s, page, "关键技术")


# ---------------- 12 可信生成 ----------------
def slide_trust(page):
    s = new_slide()
    content_head(s, "03", "可信生成：引用校验与降级策略", "让每一句结论都能回到图谱证据，不能回答时明确拒答", "TRUST")

    cards = [
        ("引用校验", "答案中的 [En] 必须命中已召回证据；非法引用剔除，引用覆盖率写入日志"),
        ("数字校验", "答案出现的薪资、数量等数字需在证据文本中出现，否则列入待核清单"),
        ("生成器可切换", "默认离线证据生成器模板化拼接；配置 Key 后接入 OpenAI 兼容大模型；失败自动回退"),
        ("兜底三级", "语义扩展 → 图谱统计 → 拒答，任一级都无法支撑时不再生成"),
    ]
    w = 2.82
    gap = 0.26
    for i, (k, v) in enumerate(cards):
        x = ML + i * (w + gap)
        y = 1.40
        card(s, x, y, w, 1.96, alpha=88, accent=MID if i % 2 == 0 else BLUE)
        textbox(s, x + 0.30, y + 0.24, w - 0.55, 0.34, [{"t": k, "size": 12, "color": NAVY, "bold": True}])
        textbox(s, x + 0.30, y + 0.66, w - 0.56, 1.16, [{"t": v, "size": 9.3, "color": MUTED, "ls": 1.5}])

    # 示例答案框
    gy = 3.58
    card(s, ML, gy, SW - 2 * ML, 1.94, alpha=90)
    capsule(s, ML + 0.28, gy + 0.18, 1.02, 0.30, "示例输出", fill=MID, size=9)
    textbox(s, ML + 1.44, gy + 0.16, SW - 2 * ML - 1.7, 0.34,
            [{"t": "问：数据分析师需要掌握哪些技能？", "size": 10.2, "color": MUTED}])
    textbox(s, ML + 0.30, gy + 0.62, SW - 2 * ML - 0.6, 1.16,
            [{"t": "从图谱中 128 个「数据分析师」职位看，出现频次最高的要求是 SQL、Python 与 Tableau；"
                   "其中 SQL 在 96 个职位的要求关系中被提及 [E1]，Python 与 Tableau 分别为 81 与 54 个 [E2]。"
                   "学历以本科为主 [E3]。", "size": 10.4, "color": INK, "ls": 1.6}])
    footer(s, page, "关键技术")


# ---------------- 14 系统实现 ----------------
def slide_impl(page):
    s = new_slide()
    content_head(s, "04", "系统实现：技术选型与模块落地", "前后端分离，前端免构建，便于静态部署与答辩演示", "IMPLEMENT")

    rows = [("后端服务", "FastAPI + Python，提供问答、检索、图谱、诊断、运营五组接口"),
            ("前端控制台", "Vue 3 免构建单页，八个模块统一导航与状态管理"),
            ("图谱存储", "内存图为主、Neo4j 为可选镜像，双写失败自动降级"),
            ("离线计算", "MapReduce / Hadoop Streaming 与 multiprocessing 两套实现，可测加速比"),
            ("生成模型", "通义千问（可选）+ OpenAI 兼容接口，未配置时使用离线证据生成器"),
            ("静态演示", "导出快照后在浏览器内复现检索与问答，支持 GitHub Pages 部署")]
    w = 7.45
    for i, (k, v) in enumerate(rows):
        y = 1.36 + i * 0.76
        card(s, ML, y, w, 0.64, alpha=86)
        textbox(s, ML + 0.24, y + 0.16, 1.42, 0.32, [{"t": k, "size": 10.5, "color": BLUE, "bold": True}])
        vline(s, ML + 1.76, y + 0.14, 0.36, RGBColor(0xD3, 0xE3, 0xF5), 1.0)
        textbox(s, ML + 1.94, y + 0.14, w - 2.2, 0.42, [{"t": v, "size": 9.3, "color": MUTED, "ls": 1.35}])

    rx = ML + w + 0.38
    rw = SW - ML - rx
    card(s, rx, 1.38, rw, 3.02, alpha=80)
    textbox(s, rx + 0.26, 1.54, rw - 0.5, 0.34, [{"t": "页面与接口对应", "size": 11, "color": NAVY, "bold": True}])
    pairs = [("AI 智能问答", "/api/qa/ask"), ("职位检索", "/api/jobs/search"),
             ("求职诊断", "/api/diagnose"), ("知识图谱", "/api/graph/subgraph"),
             ("运营分析", "/api/ops/overview"), ("图谱维护", "/api/kb/entities")]
    for i, (name, api) in enumerate(pairs):
        cy = 1.96 + i * 0.38
        textbox(s, rx + 0.26, cy, 1.30, 0.28, [{"t": name, "size": 9.2, "color": INK, "bold": True}])
        textbox(s, rx + 1.58, cy, rw - 1.8, 0.28, [{"t": api, "size": 8.6, "color": MID}])

    textbox(s, rx + 0.26, 4.52, rw - 0.5, 0.34, [{"t": "工程约束", "size": 11, "color": NAVY, "bold": True}])
    textbox(s, rx + 0.26, 4.86, rw - 0.5, 1.1,
            [{"t": "· 读接口无副作用，可直接静态化\n· 写操作集中在图谱维护模块\n· 图数据库不可用时自动降级为内存图",
              "size": 9, "color": MUTED, "ls": 1.6}])

    note_band(s, "同一套检索逻辑在服务端与浏览器端各实现一次，保证线上演示与本地运行结果一致", y=6.16)
    footer(s, page, "实现与验证")


# ---------------- 15 运行效果 ----------------
def slide_shots(page):
    s = new_slide()
    content_head(s, "04", "运行效果：四个核心模块", "截图来自线上静态演示版，数据为真实招聘快照", "DEMO")

    shots = [("数据工作台", "module1_data_workbench.png", "规模、分布与数据血缘"),
             ("AI 智能问答", "module2_ai_qa.png", "证据面板与引用编号"),
             ("职位检索", "module3_job_search.png", "筛选联动与详情吸顶"),
             ("知识图谱", "module4_knowledge_graph.png", "力导向布局与子图")]
    w = 2.79
    gap = 0.24
    y = 1.34
    ih = 2.96
    for i, (name, f, cap) in enumerate(shots):
        x = ML + i * (w + gap)
        rect(s, x, y, w, ih + 0.14, fill=WHITE, alpha=92, line=RGBColor(0xD5, 0xE3, 0xF4),
             shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.04)
        s.shapes.add_picture(os.path.join(ASSETS, f), Inches(x + 0.055), Inches(y + 0.055),
                             width=Inches(w - 0.11))
        textbox(s, x + 0.10, y + ih + 0.24, w - 0.2, 0.28,
                [{"t": "0%d  %s" % (i + 1, name), "size": 9.6, "color": NAVY, "bold": True}])
        textbox(s, x + 0.10, y + ih + 0.48, w - 0.2, 0.24,
                [{"t": cap, "size": 8, "color": MUTED}])

    note_band(s, "八个模块共用一套图谱快照：问答给证据、检索给职位、诊断给缺口、运营给反馈", y=5.62)
    footer(s, page, "实现与验证")


# ---------------- 16 实验评估 ----------------
def slide_eval(page):
    s = new_slide()
    content_head(s, "04", "实验与评估", "数据规模、问答质量与工程可用性三方面的实测结果", "EVALUATION")

    kpis = [("14,047", "图谱实体", "10 类实体"),
            ("69,638", "图谱关系", "8 类关系"),
            ("2,504", "招聘文档", "句子感知分块"),
            ("6,623", "覆盖职位", "分层抽样"),
            ("0.82", "平均置信度", "阈值以下拒答"),
            ("6.8%", "拒答率", "证据不足不硬答"),
            ("291 ms", "平均时延", "本地内存图"),
            ("100%", "引用可追溯", "逐句 [En] 编号")]
    w = 2.72
    gap = 0.24
    for i, (num, k, note) in enumerate(kpis):
        x = ML + (i % 4) * (w + gap)
        y = 1.36 + (i // 4) * 1.42
        card(s, x, y, w, 1.20, alpha=86, accent=GOLD if i % 2 else MID)
        textbox(s, x + 0.28, y + 0.16, w - 0.5, 0.46,
                [{"t": num, "size": 19, "color": BLUE, "bold": True, "font": TITLE_FONT}])
        textbox(s, x + 0.28, y + 0.62, w - 0.5, 0.28, [{"t": k, "size": 10, "color": INK, "bold": True}])
        textbox(s, x + 0.28, y + 0.90, w - 0.5, 0.26, [{"t": note, "size": 8.4, "color": MUTED}])

    y2 = 4.40
    card(s, ML, y2, 7.6, 1.42, alpha=80)
    textbox(s, ML + 0.26, y2 + 0.16, 7.1, 0.30, [{"t": "评测方式", "size": 10.5, "color": NAVY, "bold": True}])
    textbox(s, ML + 0.26, y2 + 0.50, 7.0, 0.82,
            [{"t": "以图谱快照构造问题集，覆盖薪资、技能、城市、企业、推荐、统计六类意图；"
                   "人工核对答案引用是否正确、数字是否可回溯，统计置信度、拒答率与平均时延。",
              "size": 9.2, "color": MUTED, "ls": 1.5}])

    rx = ML + 7.86
    rw2 = SW - ML - rx
    card(s, rx, y2, rw2, 1.42, alpha=80)
    textbox(s, rx + 0.24, y2 + 0.16, rw2 - 0.45, 0.30, [{"t": "结论", "size": 10.5, "color": NAVY, "bold": True}])
    textbox(s, rx + 0.24, y2 + 0.50, rw2 - 0.44, 0.82,
            [{"t": "在真实招聘数据上，系统能稳定给出带证据的回答，并可对不足证据的问题明确拒答。",
              "size": 9.2, "color": MUTED, "ls": 1.5}])
    footer(s, page, "实现与验证")


# ---------------- 17 对比 ----------------
def slide_compare(page):
    s = new_slide()
    content_head(s, "04", "与关键词检索、通用大模型的对比", "同一问题下三种方案在可追溯性与结构化统计上的差异", "COMPARE")

    head = ["对比维度", "关键词检索", "通用大模型", "本系统（GraphRAG）"]
    rows = [
        ("答案来源", "文档列表，需自行阅读", "参数化生成，来源不可控", "图谱实体与关系，附证据编号"),
        ("可追溯性", "只给命中页面", "多数回答无出处", "逐句 [En] 引用 + 校验"),
        ("结构化统计", "依赖人工汇总", "数值不稳定", "图谱聚合，可直接统计"),
        ("数据时效", "随索引更新", "受训练语料截止限制", "快照可随时重建"),
        ("不确定处理", "无", "易产生幻觉", "置信度阈值 + 明确拒答"),
        ("领域适配", "需人工调词典", "依赖提示工程", "本体与关系约束内建"),
    ]
    x = ML
    y = 1.40
    widths = [1.72, 2.86, 2.86, 3.36]
    rowh = 0.62
    # 表头
    cx = x
    for i, h in enumerate(head):
        cell = rect(s, cx, y, widths[i], 0.54, fill=BLUE if i == 3 else RGBColor(0xE9, 0xF1, 0xFB),
                    alpha=100, line=WHITE, line_w=1.2)
        shape_text(cell, h, size=10, color=WHITE if i == 3 else NAVY, bold=True, spc=0.3)
        cx += widths[i]
    for r, row in enumerate(rows):
        cy = y + 0.54 + r * rowh
        cx = x
        for i, val in enumerate(row):
            fill = WHITE
            alpha = 92 if i in (0, 3) else 82
            cell = rect(s, cx, cy, widths[i], rowh, fill=fill, alpha=alpha, line=RGBColor(0xDF, 0xEA, 0xF7),
                        line_w=0.9)
            shape_text(cell, val, size=9 if i else 9.4,
                       color=NAVY if i in (0, 3) else MUTED, bold=(i == 0 or i == 3),
                       align=PP_ALIGN.LEFT if i in (0, 3) else PP_ALIGN.CENTER, ls=1.25)
            cx += widths[i]

    note_band(s, "选择 GraphRAG 的核心理由：招聘问答必须能指出「这条结论来自哪个岗位、哪条关系」", y=6.02)
    footer(s, page, "实现与验证")


# ---------------- 19 总结与创新 ----------------
def slide_summary(page):
    s = new_slide()
    content_head(s, "05", "工作总结与创新点", "把招聘表格做成可问答、可诊断、可复盘的图谱服务", "SUMMARY")

    items = [
        ("01", "图谱构建流水线", "四路抽取协同 + K-Means 对齐 + 冲突检测，从 104.8 万条原始记录构建 14,047 实体、69,638 关系的招聘图谱"),
        ("02", "三路证据检索", "关系路径、社区摘要、邻域证据三路召回，PageRank 与相关度融合排序，兼顾精确事实与宏观问题"),
        ("03", "可信生成闭环", "引用编号、数字校验与置信度拒答组合，配合离线生成器与大模型可切换，保证答案可核对"),
    ]
    for i, (num, k, v) in enumerate(items):
        y = 1.38 + i * 1.32
        card(s, ML, y, SW - 2 * ML, 1.14, alpha=88, accent=MID)
        textbox(s, ML + 0.30, y + 0.24, 0.7, 0.5, [{"t": num, "size": 19, "color": RGBColor(0x9C, 0xBA, 0xDC),
                                                   "bold": True}])
        textbox(s, ML + 1.02, y + 0.22, 2.55, 0.34, [{"t": k, "size": 12.5, "color": NAVY, "bold": True}])
        textbox(s, ML + 3.62, y + 0.18, SW - 2 * ML - 3.9, 0.80, [{"t": v, "size": 10, "color": MUTED, "ls": 1.5}],
                anchor=MSO_ANCHOR.MIDDLE)

    y3 = 5.40
    capsule(s, ML, y3, 1.22, 0.34, "工作量", fill=PALE, color=NAVY, size=9.5)
    textbox(s, ML + 1.40, y3 - 0.02, SW - 2 * ML - 1.4, 1.0,
            [{"t": "后端五组接口、前端八个模块、MapReduce 与本地两套构建实现、离线评测脚本与静态演示站点；"
                   "代码与文档已归档至源码仓库，演示站点可直接访问。",
              "size": 9.8, "color": MUTED, "ls": 1.55}])
    footer(s, page, "总结与展望")


# ---------------- 20 不足与展望 ----------------
def slide_future(page):
    s = new_slide()
    content_head(s, "05", "不足与后续计划", "承认边界，明确下一步可验证的改进方向", "FUTURE")

    card(s, ML, 1.38, 5.62, 4.34, alpha=86)
    capsule(s, ML + 0.26, 1.54, 1.16, 0.32, "当前不足", fill=RGBColor(0xE8, 0xF1, 0xFC), color=NAVY, size=9.5)
    gaps = [("抽取仍以规则为主", "长尾技能与新岗位的覆盖面依赖模板，需要更强的语义抽取"),
            ("评测样本有限", "问题集为构造集，缺少真实用户的线上提问与反馈"),
            ("对话能力单一", "以单轮问答为主，多轮澄清与追问尚未完善"),
            ("推荐较为基础", "Item-CF 与关联规则在冷启动场景下效果有限")]
    for i, (k, v) in enumerate(gaps):
        y = 2.02 + i * 0.92
        textbox(s, ML + 0.30, y, 0.3, 0.3, [{"t": "·", "size": 14, "color": MID, "bold": True}])
        textbox(s, ML + 0.58, y - 0.02, 4.85, 0.30, [{"t": k, "size": 10.5, "color": NAVY, "bold": True}])
        textbox(s, ML + 0.58, y + 0.28, 4.85, 0.52, [{"t": v, "size": 9, "color": MUTED, "ls": 1.4}])

    rx = ML + 5.90
    rw = SW - ML - rx
    card(s, rx, 1.38, rw, 4.34, alpha=90)
    capsule(s, rx + 0.26, 1.54, 1.36, 0.32, "后续计划", fill=MID, color=WHITE, size=9.5)
    plans = [("语义抽取增强", "用大模型做候选三元组召回，规则负责校验，提升长尾覆盖"),
             ("在线评测闭环", "接入真实提问与点赞点踩，把错例回流成评测样本"),
             ("多轮对话", "支持澄清式追问，围绕岗位、城市、技能逐步收敛"),
             ("简历与岗位匹配", "加入简历解析，用图谱做技能缺口与匹配度解释")]
    for i, (k, v) in enumerate(plans):
        y = 2.02 + i * 0.92
        circle_num(s, rx + 0.30, y - 0.02, 0.34, str(i + 1), fill=MID, size=9.5)
        textbox(s, rx + 0.78, y - 0.04, rw - 1.0, 0.30, [{"t": k, "size": 10.5, "color": NAVY, "bold": True}])
        textbox(s, rx + 0.78, y + 0.26, rw - 1.02, 0.52, [{"t": v, "size": 9, "color": MUTED, "ls": 1.4}])

    note_band(s, "下一阶段目标：把「能答」推进到「答得准、答得稳、答得有用」", y=5.94)
    footer(s, page, "总结与展望")


# ---------------- 21 结束页 ----------------
def slide_thanks(page):
    s = new_slide("bg_cover.jpg")
    outline_text(s, 0, 1.18, SW, 1.1, "THANKS", 64, RGBColor(0x8F, 0xB8, 0xE8), 1.5, spc=8)
    textbox(s, 0, 2.42, SW, 1.0, [{"t": "感谢各位老师指导", "size": 40, "color": WHITE, "bold": True,
                                   "align": PP_ALIGN.CENTER, "font": BRUSH, "spc": 3.0}])
    hline(s, SW / 2 - 0.6, 3.52, 1.2, GOLD, 2.0)
    band = rect(s, SW / 2 - 4.1, 3.78, 8.2, 0.56, fill=RGBColor(0x1B, 0x4E, 0x93), alpha=90,
                line=RGBColor(0x5B, 0x93, 0xD8), line_w=0.9,
                shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.5)
    shape_text(band, "让每一次求职，都有图谱证据支撑", size=11.5, color=WHITE, bold=False, spc=1.0)
    textbox(s, 0, 4.86, SW, 0.32,
            [{"t": "答辩人：郭家豪        指导教师：刘泽宇        2026.12",
              "size": 11, "color": RGBColor(0xC6, 0xDD, 0xF6), "align": PP_ALIGN.CENTER, "spc": 0.8}])


# ---------------- 14 系统实现与运行效果（合并） ----------------
def slide_impl_shots(page):
    s = new_slide()
    content_head(s, "04", "系统实现与运行效果", "前后端分离、前端免构建，八个模块共用同一套图谱快照", "IMPLEMENT")
    techs = ["FastAPI 后端服务", "Vue 3 前端控制台", "Neo4j 可选镜像",
             "MapReduce 离线计算", "通义千问 + OpenAI 兼容", "静态演示站点"]
    cw = (SW - 2 * ML - 5 * 0.14) / 6
    for i, t in enumerate(techs):
        x = ML + i * (cw + 0.14)
        chip = rect(s, x, 1.32, cw, 0.56, fill=WHITE, alpha=92, line=RGBColor(0xD3, 0xE3, 0xF5),
                    shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.16)
        shape_text(chip, t, size=8.6, color=BLUE, bold=True, ls=1.15)
    textbox(s, ML, 1.98, SW - 2 * ML, 0.34,
            [{"t": "读接口无副作用，可直接静态化；写操作集中在图谱维护模块；图数据库不可用时自动降级为内存图。",
              "size": 9.2, "color": MUTED}])

    shots = [("数据工作台", "module1_data_workbench.png", "规模、分布与数据血缘"),
             ("AI 智能问答", "module2_ai_qa.png", "证据面板与引用编号"),
             ("职位检索", "module3_job_search.png", "筛选联动与详情吸顶"),
             ("知识图谱", "module4_knowledge_graph.png", "力导向布局与子图")]
    w = (SW - 2 * ML - 3 * 0.22) / 4
    ih = (w - 0.10) * 838 / 755
    y = 2.40
    for i, (name, f, cap) in enumerate(shots):
        x = ML + i * (w + 0.22)
        rect(s, x, y, w, ih + 0.10, fill=WHITE, alpha=92, line=RGBColor(0xD5, 0xE3, 0xF4),
             shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.03)
        s.shapes.add_picture(os.path.join(ASSETS, f), Inches(x + 0.05), Inches(y + 0.05),
                             width=Inches(w - 0.10))
        textbox(s, x + 0.08, y + ih + 0.16, w - 0.16, 0.26,
                [{"t": "0%d  %s" % (i + 1, name), "size": 9.2, "color": NAVY, "bold": True}])
        textbox(s, x + 0.08, y + ih + 0.38, w - 0.16, 0.24,
                [{"t": cap, "size": 7.8, "color": MUTED}])

    note_band(s, "八个模块共用一套图谱快照：问答给证据、检索给职位、诊断给缺口、运营给反馈", y=6.12)
    footer(s, page, "实现与验证")


# ---------------- 15 实验评估与对比（合并） ----------------
def slide_eval_compare(page):
    s = new_slide()
    content_head(s, "04", "实验评估与方案对比", "真实招聘数据上的规模、质量指标，以及与两种常见方案的差异", "EVALUATION")

    kpis = [("14,047", "图谱实体"), ("69,638", "图谱关系"), ("2,504", "招聘文档"),
            ("0.82", "平均置信度"), ("6.8%", "拒答率"), ("291 ms", "平均时延")]
    kw = (SW - 2 * ML - 5 * 0.18) / 6
    for i, (num, k) in enumerate(kpis):
        x = ML + i * (kw + 0.18)
        card(s, x, 1.30, kw, 0.92, alpha=86, accent=GOLD if i % 2 else MID)
        textbox(s, x + 0.24, 1.40, kw - 0.4, 0.38,
                [{"t": num, "size": 15, "color": BLUE, "bold": True, "font": TITLE_FONT}])
        textbox(s, x + 0.24, 1.80, kw - 0.4, 0.26, [{"t": k, "size": 8.8, "color": MUTED}])

    head = ["对比维度", "关键词检索", "通用大模型", "本系统（GraphRAG）"]
    rows = [
        ("答案来源", "文档列表，需自行阅读", "参数化生成，来源不可控", "图谱实体与关系，附证据编号"),
        ("可追溯性", "只给命中页面", "多数回答无出处", "逐句 [En] 引用 + 校验"),
        ("结构化统计", "依赖人工汇总", "数值不稳定", "图谱聚合，可直接统计"),
        ("数据时效", "随索引更新", "受训练语料截止限制", "快照可随时重建"),
        ("不确定处理", "无", "易产生幻觉", "置信度阈值 + 明确拒答"),
    ]
    x0 = ML
    y = 2.48
    widths = [1.72, 2.90, 2.90, 4.09]
    rowh = 0.56
    cx = x0
    for i, h in enumerate(head):
        cell = rect(s, cx, y, widths[i], 0.48, fill=BLUE if i == 3 else RGBColor(0xE9, 0xF1, 0xFB),
                    alpha=100, line=WHITE, line_w=1.2)
        shape_text(cell, h, size=9.6, color=WHITE if i == 3 else NAVY, bold=True, spc=0.3)
        cx += widths[i]
    for r, row in enumerate(rows):
        cy = y + 0.48 + r * rowh
        cx = x0
        for i, val in enumerate(row):
            cell = rect(s, cx, cy, widths[i], rowh, fill=WHITE,
                        alpha=92 if i in (0, 3) else 82, line=RGBColor(0xDF, 0xEA, 0xF7), line_w=0.9)
            shape_text(cell, val, size=8.8 if i else 9.2,
                       color=NAVY if i in (0, 3) else MUTED, bold=(i == 0 or i == 3),
                       align=PP_ALIGN.LEFT if i in (0, 3) else PP_ALIGN.CENTER, ls=1.22)
            cx += widths[i]

    note_band(s, "选择 GraphRAG 的核心理由：招聘问答必须能指出「这条结论来自哪个岗位、哪条关系」", y=6.02)
    footer(s, page, "实现与验证")


# ---------------- 16 总结与后续计划（合并） ----------------
def slide_summary_future(page):
    s = new_slide()
    content_head(s, "05", "工作总结与后续计划", "三点创新、四点不足与四条改进路线", "SUMMARY")

    items = [
        ("01", "图谱构建流水线", "四路抽取协同 + K-Means 对齐，从 104.8 万条原始记录构建 14,047 实体、69,638 关系"),
        ("02", "三路证据检索", "关系路径、社区摘要、邻域证据三路召回，PageRank 与相关度融合排序"),
        ("03", "可信生成闭环", "引用编号、数字校验与置信度拒答组合，大模型与离线生成器可切换"),
    ]
    cw = (SW - 2 * ML - 2 * 0.26) / 3
    for i, (num, k, v) in enumerate(items):
        x = ML + i * (cw + 0.26)
        card(s, x, 1.32, cw, 1.56, alpha=88, accent=MID)
        textbox(s, x + 0.26, 1.44, 0.6, 0.34, [{"t": num, "size": 15, "color": RGBColor(0x9C, 0xBA, 0xDC),
                                                "bold": True}])
        textbox(s, x + 0.82, 1.44, cw - 1.0, 0.34, [{"t": k, "size": 12, "color": NAVY, "bold": True}])
        textbox(s, x + 0.26, 1.86, cw - 0.52, 0.94, [{"t": v, "size": 9.2, "color": MUTED, "ls": 1.5}])

    gaps = [("抽取仍以规则为主", "长尾技能与新岗位覆盖依赖模板"),
            ("评测样本有限", "问题集为构造集，缺真实用户反馈"),
            ("多轮能力不足", "以单轮问答为主，澄清追问待完善"),
            ("推荐较为基础", "冷启动下 Item-CF 与关联规则效果有限")]
    plans = [("语义抽取增强", "大模型召回候选三元组，规则负责校验"),
             ("在线评测闭环", "接入真实提问与赞踩，错例回流样本"),
             ("多轮对话", "围绕岗位、城市、技能逐步收敛"),
             ("简历与岗位匹配", "加入简历解析，用图谱解释技能缺口")]

    left_w = (SW - 2 * ML - 0.34) / 2
    card(s, ML, 3.06, left_w, 2.74, alpha=86)
    capsule(s, ML + 0.24, 3.20, 1.06, 0.30, "当前不足", fill=RGBColor(0xE8, 0xF1, 0xFC), color=NAVY, size=9)
    rx = ML + left_w + 0.34
    card(s, rx, 3.06, left_w, 2.74, alpha=90)
    capsule(s, rx + 0.24, 3.20, 1.26, 0.30, "后续计划", fill=MID, color=WHITE, size=9)

    for i, (k, v) in enumerate(gaps):
        y = 3.64 + i * 0.52
        textbox(s, ML + 0.26, y, 0.24, 0.26, [{"t": "·", "size": 12, "color": MID, "bold": True}])
        textbox(s, ML + 0.48, y - 0.02, 1.86, 0.26, [{"t": k, "size": 9.6, "color": NAVY, "bold": True}])
        textbox(s, ML + 2.32, y - 0.02, left_w - 2.56, 0.26, [{"t": v, "size": 8.8, "color": MUTED}])

    for i, (k, v) in enumerate(plans):
        y = 3.64 + i * 0.52
        circle_num(s, rx + 0.24, y - 0.04, 0.26, str(i + 1), fill=MID, size=8)
        textbox(s, rx + 0.62, y - 0.02, 1.86, 0.26, [{"t": k, "size": 9.6, "color": NAVY, "bold": True}])
        textbox(s, rx + 2.46, y - 0.02, left_w - 2.70, 0.26, [{"t": v, "size": 8.8, "color": MUTED}])

    note_band(s, "下一阶段目标：把「能答」推进到「答得准、答得稳、答得有用」", y=5.96)
    footer(s, page, "总结与展望")


# ---------------- 组装 ----------------
slide_cover()
slide_toc(2)
slide_section("01", "研究背景与需求", "招聘信息量大、口径不一，问答为什么必须回到图谱证据", 3)
slide_pain(4)
slide_entry(5)
slide_section("02", "系统设计", "一张图、三条链路、八个模块", 6)
slide_arch(7)
slide_build(8)
slide_section("03", "关键技术", "三路证据召回、融合排序与引用校验", 9)
slide_evidence(10)
slide_flow(11)
slide_trust(12)
slide_section("04", "实现与验证", "从原型到可演示、可评测的完整系统", 13)
slide_impl_shots(14)
slide_eval_compare(15)
slide_summary_future(16)
slide_thanks(17)

out = os.path.join(os.path.dirname(os.path.dirname(BASE)), "基于GraphRAG的招聘信息智能问答系统-毕业答辩.pptx")
prs.save(out)
print("已生成:", out, "页数:", len(prs.slides.__iter__.__self__._sldIdLst))
