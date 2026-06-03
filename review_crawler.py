#!/usr/bin/env python3
"""
用 Gemini 為課程產生評價摘要，並附上 Dcard / PTT / HackMD 搜尋連結。
輸出到 data/professor_reviews.json（增量更新）。

用法：
  python3 review_crawler.py
  python3 review_crawler.py --courses data/courses_cs_115_1.json
  python3 review_crawler.py --batch-size 5   # 每次處理幾門課
"""
import argparse, json, sys, time
from pathlib import Path
from urllib.parse import quote_plus, urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
DEFAULT_KEY = "AQ.Ab8RN6KUiQMAJpIleU9DyjIZztoWUWiH4qTWLC_zirUFF1K9yw"

# ── 搜尋連結產生器 ─────────────────────────────────────────────────────

def make_search_links(course_name: str, teacher: str) -> list[dict]:
    short = teacher.split("、")[0].strip()
    q_full  = f"NYCU {course_name} {short} 心得"
    q_nycu  = f"陽明交通大學 {course_name} 修課心得"

    return [
        {
            "name": f"Dcard 搜尋：{course_name}",
            "url": f"https://www.dcard.tw/search?query={quote_plus(q_full)}"
        },
        {

        {
            "name": f"HackMD 搜尋：{course_name}",
            "url": f"https://www.google.com/search?q={quote_plus('site:hackmd.io ' + q_full)}"
        },
        {
            "name": f"Google 全站搜尋：{course_name}",
            "url": f"https://www.google.com/search?q={quote_plus(q_full + ' 評價 甜涼難')}"
        },
    ]

# ── Gemini ────────────────────────────────────────────────────────────

def call_gemini(prompt: str, api_key: str) -> str | None:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.3}
    }).encode("utf-8")
    req = Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(req, timeout=30) as r:
            data = json.loads(r.read())
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except Exception as e:
        print(f"  [Gemini 錯誤] {e}", file=sys.stderr)
        return None

SCORING_RUBRIC = """
【評分標準】請嚴格依照以下定義打分，不可全部給中間值。

─ 甜度（分數好不好拿）─────────────────────────
5 分：幾乎不會當人，出席＋交作業就能拿高分，無期中/期末考
4 分：評量寬鬆，期末報告或開卷考，拿 B+ 以上不難
3 分：正常評量，認真念書可過，但有競爭性考試
2 分：評量嚴格，需要花時間準備，平均分不高
1 分：高當率，期末考很難，分數分布集中在 C 以下

─ 難度（課程內容難不難懂）────────────────────
5 分：需要強力前修知識（如：數理推導、演算法、艱深理論），很多人跟不上
4 分：概念較深，需要課後反覆複習，有些地方看不懂很正常
3 分：大學標準難度，認真聽課能跟上
2 分：內容淺顯，概念不複雜，上課不費力
1 分：幾乎沒有難度，只需常識或基本理解

─ 涼度（上課輕不輕鬆/loading 低不低）──────────
5 分：幾乎不用做功課，上課輕鬆，loading 極低
4 分：偶爾有小作業，課後時間需求少，不佔生活
3 分：需要定期做作業，課後需投入時間，但不到爆炸
2 分：每週都有作業或 project，課後負擔重
1 分：全學期 loading 滿載，幾乎無法同時修其他重課

─ 作業量（作業/project 多不多）────────────────
5 分：整學期幾乎沒有作業，只有出席或報告
4 分：1-2 次小作業，輕鬆
3 分：每 2-3 週一次作業，正常
2 分：每週都有作業或大型 project
1 分：持續性大量作業＋期末大 project，非常累

─ 推薦標準 ─────────────────────────────────
"推薦"   → 甜度 ≥ 4 且難度 ≤ 3，或課程內容充實有收穫
"偏甜涼" → 甜度 ≥ 4 且涼度 ≥ 4，主要推薦給想輕鬆修學分的人
"普通"   → 各項中等，無明顯優缺
"偏難"   → 難度 ≥ 4 或作業量 ≤ 2，適合想挑戰的學生
"""

def generate_review(course_name: str, teacher: str, department: str, category: str, api_key: str) -> dict:
    type_label = {
        "major_required": "系所必修",
        "program_elective": "系所選修",
        "general_domain": "通識",
        "foreign_language": "外語",
        "english": "英文",
        "pe": "體育",
    }.get(category, "選修")

    prompt = f"""你是熟悉 NYCU（國立陽明交通大學）課程的修課心得分析助手。

{SCORING_RUBRIC}

請依照上方評分標準，評估以下課程：
- 課程名稱：{course_name}
- 授課教師：{teacher}
- 系所：{department}
- 類型：{type_label}

評分原則：
1. 若你對此課有具體了解（教學風格、評量比重、歷年難度），直接依據事實評分
2. 若不熟悉，請根據課程類型與名稱推斷，但必須參考標準，不可全給中間值 3
3. 通識/藝文課 ≠ 一定甜，需根據課名判斷是否有大量閱讀或報告
4. 理工必修課 ≠ 一定難，有些教授給分很好

回傳純 JSON（不加 markdown）：
{{
  "recommendation": "推薦" 或 "偏甜涼" 或 "普通" 或 "偏難",
  "summary": "2-3 句中文，說明：①課程主要評量方式（考試/報告/出席比重）②內容難易 ③修課建議。若為推估請結尾加（AI 推估）",
  "sweetness": 依標準的1到5整數,
  "coolness": 依標準的1到5整數,
  "difficulty": 依標準的1到5整數,
  "workload": 依標準的1到5整數
}}"""

    raw = call_gemini(prompt, api_key)
    if not raw:
        return {"recommendation": "普通", "summary": "暫無評價資料。", "sweetness": 3, "coolness": 3, "difficulty": 3, "workload": 3}

    try:
        text = raw.replace("```json", "").replace("```", "").strip()
        result = json.loads(text)
        # 確保數值在合理範圍
        for k in ("sweetness", "coolness", "difficulty", "workload"):
            result[k] = max(1, min(5, int(result.get(k, 3))))
        return result
    except Exception:
        return {"recommendation": "普通", "summary": "暫無評價資料。", "sweetness": 3, "coolness": 3, "difficulty": 3, "workload": 3}

# ── 主流程 ────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--key",        default=DEFAULT_KEY)
    parser.add_argument("--courses",    default="data/courses_115_1.json,data/courses_cs_115_1.json")
    parser.add_argument("--out",        default="data/professor_reviews.json")
    parser.add_argument("--batch-size", type=int, default=0, help="0=全部")
    parser.add_argument("--delay",      type=float, default=1.0)
    args = parser.parse_args()

    # 載入現有評價（增量更新）
    out_path = ROOT / args.out
    existing: list[dict] = []
    if out_path.exists():
        existing = json.loads(out_path.read_text("utf-8"))
    existing_keys = {(r["course_name"], r["teacher"]) for r in existing}

    # 載入課程清單（支援多個來源）
    course_files = args.courses.split(",")
    all_courses: list[dict] = []
    for cf in course_files:
        path = ROOT / cf.strip()
        if path.exists():
            all_courses.extend(json.loads(path.read_text("utf-8")))

    # 去重（同名同師）
    seen, unique = set(), []
    for c in all_courses:
        key = (c["name"], c.get("teacher", ""))
        if key not in seen:
            seen.add(key)
            unique.append(c)

    # 過濾掉已有評價、或教師不明的課
    to_process = [
        c for c in unique
        if (c["name"], c.get("teacher","")) not in existing_keys
        and c.get("teacher","").strip()
        and c.get("teacher") not in ("待由官方課程時間表匯入", "官方未列教師", "官方課程時間表未對到")
    ]

    if args.batch_size > 0:
        to_process = to_process[:args.batch_size]

    print(f"共 {len(to_process)} 門課需要產生評價（已有 {len(existing)} 筆）\n")

    new_reviews = []
    for i, course in enumerate(to_process, 1):
        name    = course["name"]
        teacher = course.get("teacher", "").strip()
        dept    = course.get("department", "")
        cat     = course.get("category", "")

        print(f"[{i}/{len(to_process)}] {name} / {teacher[:15]}", end=" ... ", flush=True)

        review = generate_review(name, teacher, dept, cat, args.key)
        links  = make_search_links(name, teacher)

        entry = {
            "course_name":    name,
            "teacher":        teacher,
            "recommendation": review["recommendation"],
            "summary":        review["summary"],
            "sweetness":      review["sweetness"],
            "coolness":       review["coolness"],
            "difficulty":     review["difficulty"],
            "workload":       review["workload"],
            "sources":        links,
            "ai_generated":   True,
        }
        new_reviews.append(entry)
        existing_keys.add((name, teacher))
        print(f"{review['recommendation']} | 甜{review['sweetness']} 難{review['difficulty']}")
        time.sleep(args.delay)

    merged = existing + new_reviews
    out_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), "utf-8")
    print(f"\n完成！新增 {len(new_reviews)} 筆，共 {len(merged)} 筆 → {out_path}")

if __name__ == "__main__":
    main()
