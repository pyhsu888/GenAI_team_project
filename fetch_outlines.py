#!/usr/bin/env python3
"""
從 NYCU 課程時間表 API 抓所有課程的課綱，存進 data/outlines_cache.json。
純爬蟲，不需要任何 API key。

用法：
  python3 fetch_outlines.py
  python3 fetch_outlines.py --limit 20   # 測試用
"""
import argparse, json, time, glob, sys
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
NYCU_BASE = "https://timetable.nycu.edu.tw"

def get_cos_id(course: dict) -> str | None:
    if course.get("cos_id"):
        return str(course["cos_id"])
    url = course.get("outline_url", "")
    if "CrsNo=" in url:
        return url.split("CrsNo=")[-1].split("&")[0]
    return None

def fetch_outline(cos_id: str) -> dict:
    url = f"{NYCU_BASE}/?r=main/getCrsOutlineDescription"
    data = urlencode({"acy": "115", "sem": "1", "cos_id": cos_id,
                      "user": "", "_token": "", "lang": "zh-tw"}).encode()
    req = Request(url, data=data, headers={
        "User-Agent": "Mozilla/5.0",
        "Content-Type": "application/x-www-form-urlencoded",
        "X-Requested-With": "XMLHttpRequest",
    })
    try:
        with urlopen(req, timeout=10) as r:
            raw = r.read().decode("utf-8")
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return {}
        # 只保留有用的欄位
        return {k: parsed[k] for k in
                ("crs_outline", "crs_prerequisite", "crs_exam_score", "crs_teach_method")
                if k in parsed and parsed[k] and str(parsed[k]).strip()}
    except Exception as e:
        return {}

def load_all_courses() -> list[dict]:
    all_courses = []
    for f in glob.glob(str(ROOT / "data" / "*.json")):
        if "professor_reviews" in f or "outlines_cache" in f:
            continue
        try:
            d = json.loads(Path(f).read_text("utf-8"))
            if isinstance(d, list) and d and "name" in d[0]:
                all_courses.extend(d)
        except Exception:
            pass
    return all_courses

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--delay", type=float, default=0.3)
    parser.add_argument("--out", default="data/outlines_cache.json")
    args = parser.parse_args()

    out_path = ROOT / args.out
    cache: dict = {}
    if out_path.exists():
        cache = json.loads(out_path.read_text("utf-8"))

    # 收集所有有 cos_id 的課程（去重）
    all_courses = load_all_courses()
    seen, to_fetch = set(), []
    for c in all_courses:
        cos_id = get_cos_id(c)
        if not cos_id or cos_id in seen or cos_id in cache:
            continue
        t = c.get("teacher", "").strip()
        if not t or t in ("待由官方課程時間表匯入", "官方未列教師", "官方課程時間表未對到"):
            continue
        seen.add(cos_id)
        to_fetch.append((cos_id, c["name"]))

    if args.limit > 0:
        to_fetch = to_fetch[:args.limit]

    total = len(to_fetch)
    print(f"需要抓取：{total} 門（已快取：{len(cache)} 門）\n")

    success = 0
    for i, (cos_id, name) in enumerate(to_fetch, 1):
        outline = fetch_outline(cos_id)
        cache[cos_id] = outline
        has = bool(outline)
        if has:
            success += 1
        print(f"[{i:4}/{total}] {'✓' if has else '✗'} {name[:30]}")

        # 每 50 筆存一次，避免中途意外
        if i % 50 == 0:
            out_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), "utf-8")
            print(f"  >>> 已儲存進度 ({i}/{total})")

        time.sleep(args.delay)

    out_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), "utf-8")
    print(f"\n完成！有課綱：{success}/{total}，快取總計 {len(cache)} 筆 → {out_path}")

if __name__ == "__main__":
    main()
