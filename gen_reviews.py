#!/usr/bin/env python3
"""
完整評價生成流程：
  1. 互動問答篩選系所 / 年級 / 學期
  2. 每門課用 DuckDuckGo 爬真實心得（不需要 API key）
  3. 結合課綱（outlines_cache.json）+ 搜尋結果，批次送 Gemini 生成有依據的評分
  4. 存進 data/professor_reviews.json

用法：
  python3 gen_reviews.py
  python3 gen_reviews.py --key YOUR_KEY
"""
import argparse, json, sys, time, glob, re
from pathlib import Path
from urllib.parse import quote_plus, urlencode
from urllib.request import Request, urlopen
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = Path(__file__).resolve().parent
GENERAL_CATS = {"general_domain", "general_basic", "english", "foreign_language", "pe"}

# ── 載入資料 ──────────────────────────────────────────────────────────

def load_all_courses():
    courses = []
    for f in glob.glob(str(ROOT / "data" / "*.json")):
        if any(x in f for x in ("professor_reviews", "outlines_cache")):
            continue
        try:
            d = json.loads(Path(f).read_text("utf-8"))
            if isinstance(d, list) and d and "name" in d[0]:
                courses.extend(d)
        except Exception:
            pass
    return courses

def load_outlines():
    p = ROOT / "data" / "outlines_cache.json"
    return json.loads(p.read_text("utf-8")) if p.exists() else {}

def load_reviews():
    p = ROOT / "data" / "professor_reviews.json"
    return json.loads(p.read_text("utf-8")) if p.exists() else []

def get_cos_id(course):
    if course.get("cos_id"):
        return str(course["cos_id"])
    url = course.get("outline_url", "")
    if "CrsNo=" in url:
        return url.split("CrsNo=")[-1].split("&")[0]
    return None

# ── 互動問答 ──────────────────────────────────────────────────────────

def ask(prompt, options=None):
    if options:
        for i, o in enumerate(options, 1):
            print(f"  {i}. {o}")
        while True:
            raw = input(f"{prompt} (輸入數字): ").strip()
            if raw.isdigit() and 1 <= int(raw) <= len(options):
                return options[int(raw) - 1]
            print("  請輸入有效數字")
    else:
        return input(f"{prompt}: ").strip()

def interactive_filter(all_courses):
    print("\n=== NYCU AI 排課助理：評價生成 ===\n")

    depts = sorted(set(
        c["department"] for c in all_courses
        if c.get("department") and c.get("category") in ("major_required", "program_elective")
    ))

    print("你是哪個系所？")
    while True:
        keyword = input("  輸入關鍵字（例如：資訊、電機、機械）: ").strip()
        matches = [d for d in depts if keyword in d]
        if not matches:
            print("  找不到符合的系所，請再試一次")
            continue
        if len(matches) == 1:
            dept = matches[0]
            print(f"  → 選定：{dept}")
            break
        dept = ask("請選擇", matches[:10])
        break

    grade       = int(ask("幾年級", ["1", "2", "3", "4"]))
    semester    = ask("學期", ["1（上學期）", "2（下學期）"]).split("（")[0]
    acad_year   = ask("學年度", ["115", "114"])

    prefs = {"dept": dept, "grade": grade, "semester": semester, "academic_year": acad_year}

    # 本系課（必修 + 選修）
    dept_courses = [
        c for c in all_courses
        if c.get("department") == dept
        and c.get("category") in ("major_required", "program_elective")
        and c.get("academic_year") == acad_year
        and c.get("semester") == semester
        and c.get("recommended_grade", 99) <= grade + 1
    ]

    # 通識 / 素養 / 英文 / 外語 / 體育
    general_courses = [
        c for c in all_courses
        if c.get("category") in GENERAL_CATS
        and c.get("academic_year") == acad_year
        and c.get("semester") == semester
        and c.get("recommended_grade", 99) <= grade + 1
    ]

    seen, candidates = set(), []
    for c in dept_courses + general_courses:
        key = (c["name"], c.get("teacher", ""))
        if key in seen:
            continue
        t = c.get("teacher", "").strip()
        if not t or t in ("待由官方課程時間表匯入", "官方未列教師", "官方課程時間表未對到"):
            continue
        seen.add(key)
        candidates.append(c)

    return candidates, prefs

# ── DuckDuckGo 搜尋 ───────────────────────────────────────────────────

def search_reviews(course_name, teacher, max_results=4):
    """搜尋課程心得，回傳 [(title, snippet), ...]"""
    short_teacher = teacher.split("、")[0].strip()
    query = f"NYCU {course_name} {short_teacher} 心得"
    url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
    req = Request(url, headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0",
        "Accept": "text/html",
        "Accept-Language": "zh-TW,zh;q=0.9",
    })
    try:
        with urlopen(req, timeout=12) as r:
            html = r.read().decode("utf-8")
        titles   = re.findall(r'class="result__a"[^>]*>(.*?)</a>', html, re.DOTALL)
        snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', html, re.DOTALL)
        def clean(s):
            return re.sub(r'<[^>]+>', '', s).strip()
        results = [(clean(t), clean(s)) for t, s in zip(titles, snippets)]
        return results[:max_results]
    except Exception:
        return []

def search_results_to_text(results):
    if not results:
        return ""
    lines = []
    for title, snippet in results:
        if snippet:
            lines.append(f"• {title}: {snippet}")
    return "\n".join(lines)

# ── 課綱轉文字 ────────────────────────────────────────────────────────

def outline_to_text(d):
    if not isinstance(d, dict):
        return ""
    parts = []
    if d.get("crs_outline"):
        parts.append(f"課程簡介：{d['crs_outline'][:250]}")
    if d.get("crs_prerequisite"):
        parts.append(f"先修/注意：{d['crs_prerequisite'][:150]}")
    if d.get("crs_exam_score"):
        parts.append(f"評量方式：{d['crs_exam_score'][:250]}")
    return "\n".join(parts)

# ── Gemini ────────────────────────────────────────────────────────────

SCORING_RUBRIC = """【評分標準】嚴格依照定義，不可全給中間值 3。
甜度（分數好拿）：5=出席就高分無考試 4=評量寬鬆 3=正常 2=嚴格 1=高當率
難度（內容難度）：5=需強力前修 4=需課後複習 3=正常 2=淺顯 1=無難度
涼度（Loading）： 5=幾乎無作業 4=偶爾小作業 3=每週作業 2=負擔重 1=爆滿
作業量：          5=無作業 4=1-2次 3=每2-3週 2=每週 1=持續大量
推薦："推薦"甜≥4且難≤3或充實有收穫；"偏甜涼"甜≥4且涼≥4；"普通"各項中等；"偏難"難≥4或作業≤2"""

def call_gemini(prompt, api_key):
    api_key = re.sub(r'\s+', '', api_key)  # 移除所有空白/換行
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.3},
    }).encode()
    req = Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(req, timeout=40) as r:
            data = json.loads(r.read())
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except Exception as e:
        print(f"  [Gemini 錯誤] {e}", file=sys.stderr)
        return None

CAT_LABEL = {
    "major_required": "系所必修", "program_elective": "系所選修",
    "general_domain": "通識領域", "general_basic": "基本素養",
    "english": "英文", "foreign_language": "外語", "pe": "體育",
}

def batch_generate(batch, api_key):
    """batch: list of dict with keys: name, teacher, category, outline_text, search_text"""
    blocks = []
    for i, c in enumerate(batch, 1):
        type_label = CAT_LABEL.get(c.get("category", ""), "選修")
        sections = [f"課程{i}：{c['name']} / {c['teacher'][:20]} / {type_label}"]
        if c.get("outline_text"):
            sections.append(f"  【課綱】{c['outline_text']}")
        if c.get("search_text"):
            sections.append(f"  【網路心得】{c['search_text']}")
        if not c.get("outline_text") and not c.get("search_text"):
            sections.append("  （無課綱及網路心得，請依課名推估）")
        blocks.append("\n".join(sections))

    prompt = f"""你是 NYCU 修課心得分析助手。{SCORING_RUBRIC}

以下 {len(batch)} 門課，請優先根據「網路心得」判斷甜涼難，再參考課綱，都沒有才純推估。

{chr(10).join(blocks)}

回傳純 JSON 陣列（不加 markdown），按課程順序，每筆格式：
{{"recommendation":"推薦/偏甜涼/普通/偏難","summary":"2句繁體中文，說明主要評量方式與修課建議，若為推估請結尾加（AI推估）","sweetness":整數1-5,"coolness":整數1-5,"difficulty":整數1-5,"workload":整數1-5}}"""

    raw = call_gemini(prompt, api_key)
    if not raw:
        return [_default() for _ in batch]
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
        while len(out) < len(batch):
            out.append(_default())
        return out[:len(batch)]
    except Exception as e:
        print(f"  [JSON 解析失敗] {e}", file=sys.stderr)
        return [_default() for _ in batch]

def _default():
    return {"recommendation": "普通", "summary": "暫無評價資料。",
            "sweetness": 3, "coolness": 3, "difficulty": 3, "workload": 3}

def make_search_links(name, teacher):
    short = teacher.split("、")[0].strip()
    q = f"NYCU {name} {short} 心得"
    return [
        {"name": f"Dcard：{name}", "url": f"https://www.dcard.tw/search?query={quote_plus(q)}"},
        {"name": f"Google：{name}","url": f"https://www.google.com/search?q={quote_plus(q + ' 評價')}"},
    ]

# ── 主流程 ────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--key", default="")
    parser.add_argument("--batch-size", type=int, default=5)
    parser.add_argument("--search-delay", type=float, default=0.8, help="每次搜尋間隔（秒）")
    parser.add_argument("--api-delay",    type=float, default=1.5, help="每次 Gemini 間隔（秒）")
    parser.add_argument("--out", default="data/professor_reviews.json")
    args = parser.parse_args()

    all_courses = load_all_courses()
    outlines    = load_outlines()
    reviews     = load_reviews()
    existing_keys = {(r["course_name"], r["teacher"]) for r in reviews}

    # Step 1：互動篩選
    candidates, prefs = interactive_filter(all_courses)

    dept_count    = sum(1 for c in candidates if c.get("category") in ("major_required", "program_elective"))
    general_count = sum(1 for c in candidates if c.get("category") in GENERAL_CATS)

    print(f"\n篩選結果：共 {len(candidates)} 門課")
    print(f"  {prefs['academic_year']} 學年 {'上' if prefs['semester']=='1' else '下'}學期，{prefs['dept']}，大{prefs['grade']}年級")
    print(f"  本系課程：{dept_count} 門　通識/素養/英文/體育：{general_count} 門")

    need_review = [c for c in candidates if (c["name"], c.get("teacher", "")) not in existing_keys]
    print(f"  已有評價：{len(candidates)-len(need_review)} 門（跳過）")
    print(f"  需要生成：{len(need_review)} 門")

    batches = (len(need_review) + args.batch_size - 1) // args.batch_size
    print(f"  預計搜尋：{len(need_review)} 次　Gemini 呼叫：{batches} 次")

    if not need_review:
        print("\n所有課程都已有評價，不需要呼叫 API。")
        return

    confirm = input("\n確認開始？(y/n): ").strip().lower()
    if confirm != "y":
        print("已取消。")
        return

    raw_key = args.key or input("請輸入 Gemini API Key: ")
    api_key = re.sub(r'\s+', '', raw_key)
    if not api_key:
        print("未提供 API Key，已取消。")
        return

    out_path = ROOT / args.out
    new_reviews = []

    # Step 2：爬網路心得 + 讀課綱（並行）
    print(f"\n── Step 2：爬取心得與課綱（{len(need_review)} 門，5 條線程並行）──")

    def enrich_one(c):
        cos_id = get_cos_id(c)
        outline_text = outline_to_text(outlines.get(cos_id, {})) if cos_id else ""
        search_results = search_reviews(c["name"], c.get("teacher", ""))
        search_text    = search_results_to_text(search_results)
        return {**c, "outline_text": outline_text, "search_text": search_text}

    enriched_map = {}
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {executor.submit(enrich_one, c): i for i, c in enumerate(need_review)}
        done = 0
        for future in as_completed(futures):
            idx = futures[future]
            result = future.result()
            enriched_map[idx] = result
            done += 1
            tag = ("課綱+搜尋" if result.get("outline_text") and result.get("search_text")
                   else "課綱" if result.get("outline_text")
                   else "搜尋" if result.get("search_text")
                   else "推估")
            print(f"  [{done:3}/{len(need_review)}] [{tag:<7}] {result['name'][:22]}")

    enriched = [enriched_map[i] for i in range(len(need_review))]

    # Step 3：批次 Gemini 生成評分
    print(f"\n── Step 3：Gemini 批次評分（{batches} 批）──")
    for i in range(0, len(enriched), args.batch_size):
        batch = enriched[i:i + args.batch_size]
        batch_num = i // args.batch_size + 1
        names = "、".join(c["name"][:6] for c in batch)
        print(f"  批次 {batch_num}/{batches}：{names}")

        results = batch_generate(batch, api_key)

        for c, r in zip(batch, results):
            cos_id = get_cos_id(c)
            entry = {
                "course_name":    c["name"],
                "teacher":        c.get("teacher", ""),
                "recommendation": r["recommendation"],
                "summary":        r["summary"],
                "sweetness":      r["sweetness"],
                "coolness":       r["coolness"],
                "difficulty":     r["difficulty"],
                "workload":       r["workload"],
                "sources":        make_search_links(c["name"], c.get("teacher", "")),
                "ai_generated":   True,
                "has_outline":    bool(c.get("outline_text")),
                "has_search":     bool(c.get("search_text")),
            }
            new_reviews.append(entry)
            print(f"    {r['recommendation']:<5} 甜{r['sweetness']} 難{r['difficulty']} 涼{r['coolness']}  {c['name'][:20]}")

        merged = reviews + new_reviews
        out_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), "utf-8")

        if i + args.batch_size < len(enriched):
            time.sleep(args.api_delay)

    print(f"\n完成！新增 {len(new_reviews)} 筆，共 {len(reviews)+len(new_reviews)} 筆 → {out_path}")

if __name__ == "__main__":
    main()
