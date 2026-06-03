#!/usr/bin/env python3
"""
將 temp.py 爬出的 JSON 轉換為 CSV。
用法：
  python3 to_csv.py course/crawl1151.json
  python3 to_csv.py course/crawl1151.json --out courses_115_1.csv
"""

import argparse
import csv
import json
from pathlib import Path

FIELDS = [
    "學院", "系所", "學期別", "課號", "永久課號", "摘要",
    "課程名稱", "英文課程名稱", "人數上限", "修課人數",
    "上課時間及教室", "學分", "時數", "開課教師", "選別",
]

SEM_LABEL = {"1": "上", "2": "下", "X": "暑"}


def to_row(c: dict) -> dict:
    acy = str(c.get("acy", ""))
    sem = SEM_LABEL.get(str(c.get("sem", "")), str(c.get("sem", "")))
    dep_id   = str(c.get("dep_id", "")).strip()
    dep_name = str(c.get("dep_cname", "")).strip()
    dept_col = f"{dep_id}({dep_name})" if dep_id and dep_name else dep_name or dep_id

    return {
        "學院":       c.get("college_name", ""),
        "系所":       dept_col,
        "學期別":     f"{acy}{sem}",
        "課號":       c.get("cos_id", ""),
        "永久課號":   c.get("cos_code", ""),
        "摘要":       str(c.get("brief", "") or "").strip(),
        "課程名稱":   c.get("cos_cname", ""),
        "英文課程名稱": c.get("cos_ename", ""),
        "人數上限":   c.get("num_limit", ""),
        "修課人數":   c.get("reg_num", ""),
        "上課時間及教室": c.get("cos_time", ""),
        "學分":       c.get("cos_credit", ""),
        "時數":       c.get("cos_hours", ""),
        "開課教師":   c.get("teacher", ""),
        "選別":       c.get("cos_type", ""),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("json_file", help="爬蟲產生的 JSON 檔案路徑")
    parser.add_argument("--out", default="", help="輸出 CSV 路徑（預設同名 .csv）")
    args = parser.parse_args()

    src = Path(args.json_file)
    out = Path(args.out) if args.out else src.with_suffix(".csv")

    data = json.loads(src.read_text(encoding="utf-8"))
    rows = [to_row(c) for c in data]
    rows.sort(key=lambda r: (r["學院"], r["系所"], r["課號"]))

    with out.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"輸出 {len(rows)} 筆 → {out.resolve()}")


if __name__ == "__main__":
    main()
