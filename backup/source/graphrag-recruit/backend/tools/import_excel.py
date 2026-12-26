"""超大 xlsx → JSONL 流式转换器（内存安全两遍法）

Pass 1: sharedStrings.xml 逐条写入 SQLite（避免 1.2GB 字符串表整体进内存）
Pass 2: sheet1.xml 逐行 iterparse → 批量查 SQLite 解析字符串 → 规范化 → JSONL
同时输出数据画像 profile.json。

用法: python import_excel.py [xlsx路径] [输出目录]
"""
import json
import re
import sqlite3
import sys
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET
import zipfile

sys.stdout.reconfigure(encoding="utf-8")

XLSX = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(r"C:\Users\郭家豪\Desktop\人工智能招聘大数据.xlsx")
OUT_DIR = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).parent
JSONL = OUT_DIR / "jobs.jsonl"
DB = OUT_DIR / "sst.db"
PROFILE = OUT_DIR / "profile.json"

M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
EMPLOYMENT_TYPES = {"全职", "实习", "兼职", "校招", "社招", "劳务派遣"}
EXCEL_EPOCH = date(1899, 12, 30)  # Excel 序列号纪元（含 1900 闰年 bug 修正）


def col_letter(ref: str) -> str:
    return "".join(ch for ch in ref if ch.isalpha())


def serial_to_date(v: str):
    try:
        n = int(float(v))
        if 30000 <= n <= 60000:  # 1982~2064 年之间的合理序列号
            return (EXCEL_EPOCH + timedelta(days=n)).isoformat()
    except (TypeError, ValueError):
        pass
    return None


# ---------------- Pass 1: 共享字符串 → SQLite ----------------
def pass_shared_strings(z: zipfile.ZipFile, names: list[str]) -> int:
    if DB.exists():
        DB.unlink()
    con = sqlite3.connect(DB)
    con.execute("PRAGMA journal_mode=OFF")
    con.execute("PRAGMA synchronous=OFF")
    con.execute("CREATE TABLE sst (idx INTEGER PRIMARY KEY, txt TEXT)")
    ss = next(n for n in names if "sharedStrings" in n)
    t0, idx, batch = time.perf_counter(), -1, []
    with z.open(ss) as f:
        for event, elem in ET.iterparse(f, events=("end",)):
            if elem.tag != M + "si":
                continue
            idx += 1
            batch.append((idx, "".join(t.text or "" for t in elem.iter(M + "t"))))
            if len(batch) >= 50000:
                con.executemany("INSERT INTO sst VALUES (?,?)", batch)
                batch.clear()
            if idx % 2000000 == 0 and idx:
                con.commit()
                print(f"[pass1] {idx:,} 条字符串，{time.perf_counter()-t0:.0f}s", flush=True)
            elem.clear()
    if batch:
        con.executemany("INSERT INTO sst VALUES (?,?)", batch)
    con.commit()
    con.close()
    print(f"[pass1] 完成：{idx+1:,} 条字符串，耗时 {time.perf_counter()-t0:.0f}s", flush=True)
    return idx + 1


# ---------------- Pass 2: 行数据 → JSONL ----------------
def pass_rows(z: zipfile.ZipFile, names: list[str], total_strings: int):
    con = sqlite3.connect(DB)
    cur = con.cursor()
    cache: dict[int, str] = {}  # 高频字符串 LRU（简化为超限即清空）

    def resolve(idxs: set[int]) -> dict[int, str]:
        got = {i: cache[i] for i in idxs if i in cache}
        miss = [i for i in idxs if i not in cache]
        if miss:
            q = f"SELECT idx,txt FROM sst WHERE idx IN ({','.join('?'*len(miss))})"
            for i, t in cur.execute(q, miss):
                got[i] = t
            if len(cache) > 300_000:
                cache.clear()
            cache.update(got)
        return got

    sheet = next(n for n in names if "worksheets/sheet1" in n)
    header: dict[str, str] = {}
    out = JSONL.open("w", encoding="utf-8")
    stats = {
        "rows": 0, "bad_rows": 0, "shift_fixed": 0, "with_desc": 0,
        "col_fill": Counter(), "keyword": Counter(), "city": Counter(),
        "category": Counter(), "year": Counter(), "edu": Counter(),
        "salary_min": [], "salary_max": [],
    }
    t0, rownum = time.perf_counter(), 0

    with z.open(sheet) as f:
        for event, elem in ET.iterparse(f, events=("end",)):
            if elem.tag != M + "row":
                continue
            rownum += 1
            try:
                cells = {}  # col -> ('s', 字符串索引) | ('inline', 文本) | ('v', 原始值)
                shared_idx = set()
                for c in elem.iter(M + "c"):
                    col = col_letter(c.get("r") or "")
                    t = c.get("t") or "n"
                    if t == "inlineStr":
                        cells[col] = ("inline", "".join(x.text or "" for x in c.iter(M + "t")))
                    else:
                        v = c.find(M + "v")
                        raw = v.text if v is not None else ""
                        if raw:
                            if t == "s":
                                idx = int(raw)
                                cells[col] = ("s", idx)
                                shared_idx.add(idx)
                            else:
                                cells[col] = ("v", raw)
                if rownum == 1:  # 表头行
                    got = resolve(shared_idx)
                    header = {col: got.get(i, f"列{col}")
                              for col, (k, i) in cells.items() if k == "s"}
                    print("[header]", header, flush=True)
                else:
                    got = resolve(shared_idx)
                    rec = {}
                    for col, (k, val) in cells.items():
                        txt = got.get(val) if k == "s" else val
                        if txt:
                            rec[header.get(col, col)] = txt
                    if rec:
                        normalize(rec, stats)
                        out.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
                        stats["rows"] += 1
            except Exception:
                stats["bad_rows"] += 1
            elem.clear()
            if rownum % 100000 == 0:
                print(f"[pass2] 扫描 {rownum:,} 行 / 已写 {stats['rows']:,} 行，"
                      f"{time.perf_counter()-t0:.0f}s", flush=True)

    out.close()
    con.close()
    print(f"[pass2] 完成：扫描 {rownum:,} 行，有效 {stats['rows']:,} 行，"
          f"坏行 {stats['bad_rows']}，耗时 {time.perf_counter()-t0:.0f}s", flush=True)
    return stats


def normalize(rec: dict, st: dict):
    # 日期序列号 → ISO
    for k in ("招聘发布日期", "招聘结束日期"):
        if k in rec:
            d = serial_to_date(str(rec[k]))
            if d:
                rec[k] = d
            else:
                rec.pop(k)
    # 月薪 → int
    for k in ("最低月薪", "最高月薪"):
        if k in rec:
            try:
                rec[k] = int(float(rec[k]))
            except (TypeError, ValueError):
                rec.pop(k)
    # 列错位修复：招聘类别为空且初级分类是类别词
    cat = rec.get("招聘类别", "")
    junior = rec.get("初级分类", "")
    if not cat and junior in EMPLOYMENT_TYPES:
        rec["招聘类别"] = junior
        rec["初级分类"] = ""
        st["shift_fixed"] += 1
    if not rec.get("招聘类别") and rec.get("要求经验", "") in EMPLOYMENT_TYPES:
        rec["招聘类别"] = rec["要求经验"]
        rec.pop("要求经验", None)
        st["shift_fixed"] += 1

    for k in rec:
        st["col_fill"][k] += 1
    if rec.get("职位描述"):
        st["with_desc"] += 1
    if rec.get("人工智能关键词"):
        st["keyword"][rec["人工智能关键词"]] += 1
    if rec.get("工作城市"):
        st["city"][rec["工作城市"]] += 1
    if rec.get("招聘类别"):
        st["category"][rec["招聘类别"]] += 1
    if rec.get("招聘发布年份"):
        st["year"][str(rec["招聘发布年份"])] += 1
    if rec.get("学历要求"):
        st["edu"][rec["学历要求"]] += 1
    if isinstance(rec.get("最低月薪"), int):
        st["salary_min"].append(rec["最低月薪"])
    if isinstance(rec.get("最高月薪"), int):
        st["salary_max"].append(rec["最高月薪"])


def main():
    assert XLSX.exists(), f"文件不存在: {XLSX}"
    print(f"[start] {XLSX}  {XLSX.stat().st_size/1e9:.2f} GB", flush=True)
    z = zipfile.ZipFile(XLSX)
    names = z.namelist()
    n = pass_shared_strings(z, names)
    stats = pass_rows(z, names, n)

    # 汇总画像
    total = stats["rows"]
    profile = {
        "source_file": str(XLSX),
        "source_size_gb": round(XLSX.stat().st_size / 1e9, 2),
        "total_strings": n,
        "total_rows": total,
        "bad_rows": stats["bad_rows"],
        "column_shift_fixed": stats["shift_fixed"],
        "rows_with_description": stats["with_desc"],
        "columns": dict(stats["col_fill"].most_common()),
        "ai_keyword_top": dict(stats["keyword"].most_common(20)),
        "city_top20": dict(stats["city"].most_common(20)),
        "category": dict(stats["category"].most_common()),
        "publish_year": dict(sorted(stats["year"].items())),
        "education": dict(stats["edu"].most_common()),
        "salary_min_p50": sorted(stats["salary_min"])[total // 2] if stats["salary_min"] else None,
        "salary_max_p50": sorted(stats["salary_max"])[total // 2] if stats["salary_max"] else None,
    }
    PROFILE.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(profile, ensure_ascii=False, indent=2)[:2000], flush=True)
    print(f"[done] JSONL: {JSONL}  {JSONL.stat().st_size/1e9:.2f} GB", flush=True)


if __name__ == "__main__":
    main()
