#!/usr/bin/env python
"""Hadoop Streaming Reducer：按 key 聚合文本块，输出统一的块记录。

实际生产中 reducer 还承担词频汇总（df）计算；本地演示路径见 app/mapreduce.py。
"""
import json
import sys


def main():
    current_key = None
    for line in sys.stdin:
        line = line.rstrip("\n")
        if not line:
            continue
        key, _, value = line.partition("\t")
        if key != current_key:
            if current_key is not None:
                print("---")
            current_key = key
        print(value)


if __name__ == "__main__":
    main()
