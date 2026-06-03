#!/usr/bin/env python3
"""
RAG 課綱爬蟲：先從 NYCU 課程時間表 API 抓真實課綱，再批次丟 Gemini 生成評價。
比純 AI 推測更準確，且 5 門課共用一次 API call，token 消耗低。

用法：
  python3 outline_rag_crawler.py                        # 全部跑
  python3 outline_rag_crawler.py --limit 20             # 只跑前 20 門（測試用）
  python3 outline_rag_crawler.py --batch-size 3         # 每批幾門課（預設 5）
  python3 outline_rag_crawler.py --no-outline           # 不抓課綱，純 AI 推估（fallback）
"""
import argparse, json, sys, time, glob
from pathlib import Path
from urllib.parse import urlencode, quote_plus
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

ROOT = Path(__file__).resolve().parent
DEFAULT_KEY = "AQ.Ab8RN6KUiQMAJpIleU9DyjIZztoWUWiH4qTWLC_zirUFF1K9yw"
NYCU_BASE = "https://timetable.nycu.edu.tw"

# ── NYCU 課綱 API ──────────────────────────────────────────────────────

def fetch_outline(cos_id: str) -> dict:
    """抓課程的課綱描述（目標、評量、前修）回傳 dict，抓不到回 {}"""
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
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return {}

def outline_to_text(d) -> str:
    """把課綱 dict 壓成 Gemini 看得懂的純文字"""
    if not isinstance(d, dict):
        return ""
    parts = []
    if d.get("crs_outline"):
        parts.append(f"課程簡介：{d['crs_outline'][:300]}")
    if d.get("crs_prerequisite"):
        parts.append(f"先修條件：{d['crs_prerequisite'][:200]}")
    if d.get("crs_exam_score"):
        parts.append(f"評量方式：{d['crs_exam_score'][:300]}")
    if d.get("crs_teach_method"):
        parts.append(f"教學備注：{d['crs_teach_method'][:150]}")
    return "\n".join(parts)

# ── Gemini ────────────────────────────────────────────────────────────

def call_gemini(prompt: str, api_key: str) -> str | None:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.3},
    }).encode("utf-8")
    req = Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(req, timeout=40) as r:
            data = json.loads(r.read())
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except Exception as e:
        print(f"  [Gemini 錯誤] {e}", file=sys.stderr)
        return None

SCORING_RUBRIC = """【評分標準】請嚴格依照以下定義，不可全給中間值 3。
甜度（分數好不好拿）：5=出席就高分 4=評量寬鬆 3=正常 2=嚴格 1=高當率
難度（內容難不難）：5=需強力前修 4=需課後複習 3=正常 2=淺顯 1=幾乎沒難度
涼度（Loading 低不低）：5=幾乎不用做功課 4=偶爾小作業 3=每週有作業 2=負擔重 1=爆滿
作業量：5=整學期無作業 4=1-2次 3=每2-3週 2=每週 1=持續大量
推薦標準："推薦"=甜度≥4且難度≤3或充實有收穫 "偏甜涼"=甜度≥4且涼度≥4 "普通"=各項中等 "偏難"=難度≥4或作業量≤2"""

def batch_generate(courses_with_outline: list[dict], api_key: str) -> list[dict]:
    """
    courses_with_outline: list of {"name","teacher","department","category","outline_text","cos_id"}
    回傳相同順序的 review dict list
    """
    type_map = {
        "major_required": "系所必修", "program_elective": "系所選修",
        "general_domain": "通識", "general_basic": "基本素養",
        "foreign_language": "外語", "english": "英文", "pe": "體育",
    }

    blocks = []
    for i, c in enumerate(courses_with_outline, 1):
        type_label = type_map.get(c["category"], "選修")
        outline_section = ""
        if c.get("outline_text", "").strip():
            outline_section = f"\n  【課綱資料（RAG 擷取）】\n  {c['outline_text']}"
        blocks.append(
            f"課程{i}：{c['name']} / {c['teacher'][:20]} / {c['department'][:10]} / {type_label}"
            f"{outline_section}"
        )

    prompt = f"""你是 NYCU 修課心得分析助手。{SCORING_RUBRIC}

以下 {len(courses_with_outline)} 門課，有課綱資料的請優先依課綱判斷，否則依課名推估。

{chr(10).join(blocks)}

請回傳純 JSON 陣列（不加 markdown），按課程順序，每筆格式：
{{"recommendation":"推薦/偏甜涼/普通/偏難","summary":"2句中文說明評量方式與修課建議，若為推估請結尾加（AI推估）","sweetness":1-5整數,"coolness":1-5整數,"difficulty":1-5整數,"workload":1-5整數}}"""

    raw = call_gemini(prompt, api_key)
    if not raw:
        return [_default_review() for _ in courses_with_outline]

    try:
        text = raw.replace("```json", "").replace("```", "").strip()
        results = json.loads(text)
        if not isinstance(results, list):
            results = [results]
        out = []
        for r in results:
            for k in ("sweetness", "coolness", "difficulty", "workload"):
                r[k] = max(1, min(5, int(r.get(k, 3))))
            out.append(r)
        while len(out) < len(courses_with_outline):
            out.append(_default_review())
        return out[:len(courses_with_outline)]
    except Exception as e:
        print(f"  [JSON 解析失敗] {e}", file=sys.stderr)
        return [_default_review() for _ in courses_with_outline]

def _default_review():
    return {"recommendation": "普通", "summary": "暫無評價資料。", "sweetness": 3, "coolness": 3, "difficulty": 3, "workload": 3}

# ── 搜尋連結 ──────────────────────────────────────────────────────────

def make_search_links(name: str, teacher: str) -> list[dict]:
    short = teacher.split("、")[0].strip()
    q = f"NYCU {name} {short} 心得"
    return [
        {"name": f"Dcard 搜尋：{name}", "url": f"https://www.dcard.tw/search?query={quote_plus(q)}"},

        {"name": f"HackMD 搜尋：{name}", "url": f"https://www.google.com/search?q={quote_plus('site:hackmd.io ' + q)}"},
        {"name": f"Google 全站：{name}", "url": f"https://www.google.com/search?q={quote_plus(q + ' 評價 甜涼難')}"},
    ]

# ── 主流程 ────────────────────────────────────────────────────────────

def load_all_courses() -> list[dict]:
    all_courses = []
    for f in glob.glob(str(ROOT / "data" / "*.json")):
        if "professor_reviews" in f:
            continue
        try:
            d = json.loads(Path(f).read_text("utf-8"))
            if isinstance(d, list) and d and "name" in d[0]:
                all_courses.extend(d)
        except Exception:
            pass
    return all_courses

def get_cos_id(course: dict) -> str | None:
    if course.get("cos_id"):
        return str(course["cos_id"])
    url = course.get("outline_url", "")
    if "CrsNo=" in url:
        return url.split("CrsNo=")[-1].split("&")[0]
    return None

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--key", default=DEFAULT_KEY)
    parser.add_argument("--out", default="data/professor_reviews.json")
    parser.add_argument("--batch-size", type=int, default=5, help="每批幾門課送 Gemini（預設 5）")
    parser.add_argument("--limit", type=int, default=0, help="最多處理幾門課，0=全部")
    parser.add_argument("--delay", type=float, default=1.5, help="批次間隔秒數")
    parser.add_argument("--no-outline", action="store_true", help="跳過課綱抓取，純 AI 推估")
    args = parser.parse_args()

    out_path = ROOT / args.out
    existing: list[dict] = []
    if out_path.exists():
        existing = json.loads(out_path.read_text("utf-8"))
    existing_keys = {(r["course_name"], r["teacher"]) for r in existing}

    all_courses = load_all_courses()

    # 去重（同名同師），過濾已有評價
    seen, to_process = set(), []
    for c in all_courses:
        key = (c["name"], c.get("teacher", ""))
        if key in seen or key in existing_keys:
            continue
        teacher = c.get("teacher", "").strip()
        if not teacher or teacher in ("待由官方課程時間表匯入", "官方未列教師", "官方課程時間表未對到"):
            continue
        if not get_cos_id(c):
            continue
        seen.add(key)
        to_process.append(c)

    if args.limit > 0:
        to_process = to_process[:args.limit]

    total = len(to_process)
    print(f"共 {total} 門課需要處理（已有評價 {len(existing)} 筆）")
    if not args.no_outline:
        print("模式：先抓 NYCU 課綱（RAG），再批次送 Gemini")
    else:
        print("模式：純 AI 推估（--no-outline）")
    print()

    new_reviews = []
    batches = [to_process[i:i+args.batch_size] for i in range(0, total, args.batch_size)]

    for batch_idx, batch in enumerate(batches):
        print(f"── 批次 {batch_idx+1}/{len(batches)} ({'、'.join(c['name'][:6] for c in batch)}) ──")

        # Step 1: 抓課綱（RAG retrieval）
        enriched = []
        for c in batch:
            outline_text = ""
            if not args.no_outline:
                cos_id = get_cos_id(c)
                raw_outline = fetch_outline(cos_id) if cos_id else {}
                outline_text = outline_to_text(raw_outline)
                has_outline = bool(outline_text.strip())
                print(f"  {'✓' if has_outline else '✗'} 課綱 {c['name'][:14]}", end="  ")
            enriched.append({**c, "outline_text": outline_text})
        if not args.no_outline:
            print()

        # Step 2: 批次送 Gemini 生成評價
        print(f"  → Gemini 批次生成 {len(batch)} 筆評價...", end=" ", flush=True)
        reviews = batch_generate(enriched, args.key)
        print("完成")

        # Step 3: 組合結果
        for c, review in zip(batch, reviews):
            entry = {
                "course_name":    c["name"],
                "teacher":        c.get("teacher", ""),
                "recommendation": review["recommendation"],
                "summary":        review["summary"],
                "sweetness":      review["sweetness"],
                "coolness":       review["coolness"],
                "difficulty":     review["difficulty"],
                "workload":       review["workload"],
                "sources":        make_search_links(c["name"], c.get("teacher", "")),
                "ai_generated":   True,
                "has_outline":    bool(enriched[batch.index(c)].get("outline_text", "").strip()),
            }
            new_reviews.append(entry)
            print(f"  {c['name'][:16]:<16} {review['recommendation']:<5} 甜{review['sweetness']} 難{review['difficulty']} 涼{review['coolness']}")

        merged = existing + new_reviews
        out_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), "utf-8")

        if batch_idx < len(batches) - 1:
            time.sleep(args.delay)

    print(f"\n完成！新增 {len(new_reviews)} 筆，共 {len(existing)+len(new_reviews)} 筆 → {out_path}")

if __name__ == "__main__":
    main()
