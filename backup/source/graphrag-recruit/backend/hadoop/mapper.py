#!/usr/bin/env python
"""Hadoop Streaming Mapper：文档 -> 文本块记录（JSON Lines）。

用法（真实集群）：
    hadoop jar hadoop-streaming.jar \
      -input /recruit/docs -output /recruit/chunks \
      -mapper "python3 mapper.py" -reducer "python3 reducer.py"

输入：每行一条原始文本（或整篇文档以 \n 分隔）
输出：key="chunk" value=JSON（doc_id, chunk_index, text, char_len）
"""
import json
import os
import re
import sys


def split_chunks(text, size=360, overlap=60):
    parts = [p.strip() for p in re.split(r"(?<=[。！？!?；;])\s*|\n+", text) if p.strip()]
    chunks, buf = [], ""
    for sent in parts:
        if len(buf) + len(sent) + 1 <= size:
            buf = f"{buf} {sent}".strip()
        else:
            if buf:
                chunks.append(buf)
            buf = (buf[-overlap:] + " " + sent).strip() if overlap else sent
    if buf:
        chunks.append(buf)
    return chunks


def main():
    doc_id = os.environ.get("mapreduce_map_input_file", "stdin")
    raw = sys.stdin.read()
    idx = 0
    for chunk in split_chunks(raw):
        print(f"chunk\t{json.dumps({'doc_id': doc_id, 'chunk_index': idx, 'text': chunk, 'char_len': len(chunk)}, ensure_ascii=False)}")
        idx += 1


if __name__ == "__main__":
    main()
