#!/usr/bin/env python3
"""
爬取 NYCU 課程時間表所有課程並輸出 CSV。
使用官方 API: https://timetable.nycu.edu.tw/?r=main/get_cos_list

用法：
  python3 fetch_all_courses.py                           # 115 學年第 1 學期
  python3 fetch_all_courses.py --year 115 --sem 2        # 第 2 學期
  python3 fetch_all_courses.py --out my_output.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path
from urllib.error import URLError, HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API_URL = "https://timetable.nycu.edu.tw/?r=main/get_cos_list"
DEP_LIST_URL = "https://timetable.nycu.edu.tw/?r=main/get_dep_list"

CSV_FIELDS = [
    "academic_year", "semester",
    "course_id", "permanent_code",
    "name_zh", "name_en",
    "credits", "hours",
    "teacher", "time_and_room",
    "course_type", "course_type_name",
    "grade", "class_group",
    "campus",
    "registered", "reg_limit", "withdraw_count",
    "memo", "note",
    "department_uid", "department_name",
    "college",
    "outline_url",
]


def post_form(url: str, payload: dict, timeout: int = 40) -> object:
    data = urlencode(payload).encode("utf-8")
    req = Request(
        url, data=data,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "Mozilla/5.0 (compatible; NYCU-Fetcher/1.0)",
            "Referer": "https://timetable.nycu.edu.tw/",
            "Accept": "application/json, */*",
        },
        method="POST",
    )
    with urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="ignore")
        return json.loads(raw)


def fetch_dep_list(year: str, sem: str) -> list[dict]:
    """取得所有系所清單（uid + 名稱）。"""
    payload = {"m_acy": year, "m_sem": sem, "m_acyend": year, "m_semend": sem}
    try:
        raw = post_form(DEP_LIST_URL, payload)
        deps: list[dict] = []
        if isinstance(raw, list):
            return raw
        if isinstance(raw, dict):
            for uid, info in raw.items():
                if isinstance(info, dict):
                    deps.append({"uid": uid, "name": info.get("dep_cname", uid),
                                 "college": info.get("col_cname", "")})
                elif isinstance(info, str):
                    deps.append({"uid": uid, "name": info, "college": ""})
        return deps
    except Exception as exc:
        print(f"[warn] 無法取得系所清單: {exc}", file=sys.stderr)
        return []


def fetch_all_at_once(year: str, sem: str) -> dict:
    """嘗試用 ** 一次抓全部系所。"""
    payload = {
        "m_acy": year, "m_sem": sem,
        "m_acyend": year, "m_semend": sem,
        "m_dep_uid": "**",
        "m_group": "**", "m_grade": "**",
        "m_class": "**", "m_option": "**",
        "m_crsname": "**", "m_teaname": "**",
        "m_cos_id": "**", "m_cos_code": "**",
        "m_crstime": "**", "m_crsoutline": "**",
        "m_costype": "**", "m_selcampus": "**",
    }
    return post_form(API_URL, payload)


def fetch_one_dept(year: str, sem: str, dep_uid: str) -> dict:
    payload = {
        "m_acy": year, "m_sem": sem,
        "m_acyend": year, "m_semend": sem,
        "m_dep_uid": dep_uid,
        "m_group": "**", "m_grade": "**",
        "m_class": "**", "m_option": "**",
        "m_crsname": "**", "m_teaname": "**",
        "m_cos_id": "**", "m_cos_code": "**",
        "m_crstime": "**", "m_crsoutline": "**",
        "m_costype": "**", "m_selcampus": "**",
    }
    return post_form(API_URL, payload)


def normalize(item: dict, dep_uid: str = "", dep_name: str = "", college: str = "") -> dict:
    acy = item.get("acy", "")
    sem = item.get("sem", "")
    cos_id = item.get("cos_id", "")
    return {
        "academic_year":    acy,
        "semester":         sem,
        "course_id":        cos_id,
        "permanent_code":   item.get("cos_code", ""),
        "name_zh":          item.get("cos_cname", ""),
        "name_en":          item.get("cos_ename", ""),
        "credits":          item.get("cos_credit", ""),
        "hours":            item.get("cos_hours", ""),
        "teacher":          item.get("teacher", ""),
        "time_and_room":    item.get("cos_time", ""),
        "course_type":      item.get("cos_type", ""),
        "course_type_name": item.get("cos_type_name", ""),
        "grade":            item.get("cos_grade", ""),
        "class_group":      item.get("cos_class", ""),
        "campus":           item.get("selcampus", ""),
        "registered":       item.get("reg_num", ""),
        "reg_limit":        item.get("reg_limit", ""),
        "withdraw_count":   item.get("withdraw_cnt", ""),
        "memo":             item.get("memo", ""),
        "note":             item.get("cos_note", ""),
        "department_uid":   dep_uid,
        "department_name":  dep_name or item.get("dep_cname", ""),
        "college":          college or item.get("col_cname", ""),
        "outline_url": (
            "https://timetable.nycu.edu.tw/"
            f"?r=main/crsoutline&Acy={acy}&Sem={sem}&CrsNo={cos_id}&lang=zh-tw"
        ) if cos_id else "",
    }


def extract_from_dept_blob(blob: dict, dep_uid: str, dep_name: str, college: str) -> list[dict]:
    """從單一系所的 API 回傳解析所有課程（三層巢狀結構）。"""
    courses: list[dict] = []
    seen: set[str] = set()

    def add(item: dict) -> None:
        cid = item.get("cos_id", "")
        if cid and cid not in seen:
            seen.add(cid)
            courses.append(normalize(item, dep_uid, dep_name, college))

    def walk(obj: object, depth: int = 0) -> None:
        if depth > 5:
            return
        if isinstance(obj, dict):
            if obj.get("cos_id") and obj.get("cos_cname"):
                add(obj)
            else:
                for v in obj.values():
                    walk(v, depth + 1)
        elif isinstance(obj, list):
            for v in obj:
                walk(v, depth + 1)

    walk(blob)
    return courses


def gather_all_courses(year: str, sem: str) -> list[dict]:
    all_courses: list[dict] = []
    seen_ids: set[str] = set()

    def merge(new_courses: list[dict]) -> int:
        count = 0
        for c in new_courses:
            if c["course_id"] and c["course_id"] not in seen_ids:
                seen_ids.add(c["course_id"])
                all_courses.append(c)
                count += 1
        return count

    # 先嘗試一次抓全部
    print("嘗試一次取得所有科系課程…", flush=True)
    try:
        raw = fetch_all_at_once(year, sem)
        if isinstance(raw, dict) and raw:
            for dep_uid, blob in raw.items():
                if not isinstance(blob, dict):
                    continue
                dep_name = blob.get("dep_cname", dep_uid) if isinstance(blob.get("dep_cname"), str) else dep_uid
                college = blob.get("col_cname", "") if isinstance(blob.get("col_cname"), str) else ""
                found = extract_from_dept_blob(blob, dep_uid, dep_name, college)
                count = merge(found)
                if count:
                    print(f"  {dep_name or dep_uid}: {count} 門", flush=True)
            if all_courses:
                print(f"一次取得成功，共 {len(all_courses)} 門課程。", flush=True)
                return all_courses
    except Exception as exc:
        print(f"[warn] 一次取得失敗: {exc}，改逐系所抓取。", file=sys.stderr, flush=True)

    # fallback：逐系所抓取
    print("改為逐系所抓取…", flush=True)
    deps = fetch_dep_list(year, sem)
    if not deps:
        print("[error] 無法取得系所清單，請確認網路連線或手動提供 dep_uid 清單。", file=sys.stderr)
        sys.exit(1)

    print(f"共 {len(deps)} 個系所，開始逐一爬取…", flush=True)
    for i, dep in enumerate(deps, 1):
        uid = dep.get("uid", dep.get("dep_uid", ""))
        name = dep.get("name", dep.get("dep_cname", uid))
        college = dep.get("college", dep.get("col_cname", ""))
        if not uid:
            continue
        try:
            raw = fetch_one_dept(year, sem, uid)
            blob = raw.get(uid, raw)
            found = extract_from_dept_blob(blob, uid, name, college)
            count = merge(found)
            print(f"  [{i}/{len(deps)}] {name}: {count} 門 (累計 {len(all_courses)})", flush=True)
        except (URLError, HTTPError, json.JSONDecodeError) as exc:
            print(f"  [{i}/{len(deps)}] {name}: 失敗 ({exc})", file=sys.stderr, flush=True)
        time.sleep(0.3)

    return all_courses


def write_csv(courses: list[dict], out_path: Path) -> None:
    with out_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(courses)


def main() -> int:
    parser = argparse.ArgumentParser(description="爬取 NYCU 課程時間表並輸出 CSV")
    parser.add_argument("--year", default="115", help="學年度（預設 115）")
    parser.add_argument("--sem", default="1", choices=["1", "2", "X"], help="學期（預設 1）")
    parser.add_argument("--out", default="nycu_courses_115_1.csv", help="輸出 CSV 檔名")
    args = parser.parse_args()

    print(f"=== NYCU 課程爬蟲：{args.year} 學年第 {args.sem} 學期 ===", flush=True)
    courses = gather_all_courses(args.year, args.sem)

    if not courses:
        print("[error] 未爬到任何課程，請確認學年/學期是否正確。", file=sys.stderr)
        return 1

    out = Path(args.out)
    write_csv(courses, out)
    print(f"\n完成！共 {len(courses)} 門課程 → {out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
