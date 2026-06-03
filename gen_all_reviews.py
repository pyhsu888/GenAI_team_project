#!/usr/bin/env python3
"""
全量評價生成：DuckDuckGo + 課綱 RAG + Gemini 批次評分。
用法：
  python3 gen_all_reviews.py --key YOUR_KEY
  python3 gen_all_reviews.py --key YOUR_KEY --skip-search   # 跳過搜尋直接 Gemini
  python3 gen_all_reviews.py --key YOUR_KEY --limit 20      # 測試
"""
import argparse, json, sys, time, glob, re
from pathlib import Path
from urllib.parse import quote_plus
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = Path(__file__).resolve().parent

def load_all_courses():
    courses = []
    for f in glob.glob(str(ROOT / "data" / "*.json")):
        if any(x in f for x in ("professor_reviews", "outlines_cache", "search_cache")):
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

def load_search_cache():
    p = ROOT / "data" / "search_cache.json"
    return json.loads(p.read_text("utf-8")) if p.exists() else {}

def save_search_cache(cache):
    (ROOT / "data" / "search_cache.json").write_text(
        json.dumps(cache, ensure_ascii=False), "utf-8")

def get_cos_id(c):
    if c.get("cos_id"): return str(c["cos_id"])
    url = c.get("outline_url", "")
    if "CrsNo=" in url: return url.split("CrsNo=")[-1].split("&")[0]
    return None

def search_ddg(name, teacher):
    short = teacher.split("、")[0].strip()
    q = f"NYCU {name} {short} 心得"
    url = f"https://html.duckduckgo.com/html/?q={quote_plus(q)}"
    req = Request(url, headers={
        "User-Agent": "Mozilla/5.0 Chrome/120.0",
        "Accept": "text/html",
    })
    try:
        with urlopen(req, timeout=12) as r:
            html = r.read().decode("utf-8")
        titles   = re.findall(r'class="result__a"[^>]*>(.*?)</a>', html, re.DOTALL)
        snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', html, re.DOTALL)
        def clean(s): return re.sub(r'<[^>]+>', '', s).strip()
        pairs = [(clean(t), clean(s)) for t, s in zip(titles, snippets) if clean(s)]
        return "\n".join(f"• {t}: {s}" for t, s in pairs[:3])
    except Exception:
        return ""

def outline_to_text(d):
    if not isinstance(d, dict): return ""
    parts = []
    if d.get("crs_outline"):      parts.append(d["crs_outline"][:180])
    if d.get("crs_exam_score"):   parts.append(d["crs_exam_score"][:180])
    if d.get("crs_prerequisite"): parts.append(d["crs_prerequisite"][:100])
    return " | ".join(parts)

CAT = {
    "major_required": "必修", "program_elective": "選修",
    "general_domain": "通識", "general_basic": "素養",
    "english": "英文", "foreign_language": "外語", "pe": "體育",
}

RUBRIC = ("評分標準（不可全給3）：甜度5=輕鬆高分 1=高當率；"
          "難度5=極難 1=無難度；涼度5=無作業 1=爆滿；作業5=無 1=持續大量；"
          "推薦=甜≥4難≤3，偏甜涼=甜≥4涼≥4，普通=中等，偏難=難≥4")

def call_gemini(prompt, api_key):
    api_key = re.sub(r'\s+', '', api_key)
    url = ("https://generativelanguage.googleapis.com/v1beta/"
           f"models/gemini-2.5-flash:generateContent?key={api_key}")
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.3, "maxOutputTokens": 4096},
    }).encode("utf-8")
    req = Request(url, data=body,
                  headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(req, timeout=60) as r:
            data = json.loads(r.read())
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except HTTPError as e:
        try:
            msg = json.loads(e.read())["error"]["message"]
        except Exception:
            msg = str(e)
        print(f"  [Gemini 錯誤] {msg[:120]}", file=sys.stderr)
        return None
    except Exception as e:
        print(f"  [Gemini 錯誤] {e}", file=sys.stderr)
        return None

def batch_generate(batch, api_key, retries=2):
    lines = []
    for i, c in enumerate(batch, 1):
        cat = CAT.get(c.get("category", ""), "選修")
        ctx = ""
        if c.get("outline_text"): ctx += f" 課綱:{c['outline_text'][:150]}"
        if c.get("search_text"):  ctx += f" 心得:{c['search_text'][:150]}"
        lines.append(f"{i}.{c['name']}/{c.get('teacher','')[:15]}/{cat}{ctx}")

    prompt = (f"{RUBRIC}\n\n以下{len(batch)}門NYCU課程：\n\n"
              + "\n".join(lines)
              + '\n\n回傳純JSON陣列（不加markdown），每筆：'
                '[{"recommendation":"推薦/偏甜涼/普通/偏難",'
                '"summary":"2句繁中，推估請加(AI推估)",'
                '"sweetness":整數1-5,"coolness":整數1-5,'
                '"difficulty":整數1-5,"workload":整數1-5}]')

    for attempt in range(retries + 1):
        if attempt > 0:
            time.sleep(3 * attempt)
        raw = call_gemini(prompt, api_key)
        if not raw:
            continue
        try:
            text = raw.replace("```json", "").replace("```", "").strip()
            # 找第一個 [ 開始的 JSON
            start = text.find("[")
            if start >= 0: text = text[start:]
            results = json.loads(text)
            if not isinstance(results, list): results = [results]
            out = []
            for r in results:
                for k in ("sweetness", "coolness", "difficulty", "workload"):
                    r[k] = max(1, min(5, int(r.get(k, 3))))
                out.append(r)
            while len(out) < len(batch): out.append(_default())
            return out[:len(batch)]
        except Exception:
            continue
    return [_default() for _ in batch]

def _default():
    return {"recommendation": "普通", "summary": "暫無評價資料。",
            "sweetness": 3, "coolness": 3, "difficulty": 3, "workload": 3}

def make_links(name, teacher):
    q = f"NYCU {name} {teacher.split('、')[0].strip()} 心得"
    return [
        {"name": f"Dcard：{name}", "url": f"https://www.dcard.tw/search?query={quote_plus(q)}"},
        {"name": f"Google：{name}", "url": f"https://www.google.com/search?q={quote_plus(q)}"},
    ]

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--key", required=True)
    parser.add_argument("--workers",     type=int,   default=15)
    parser.add_argument("--batch-size",  type=int,   default=8)
    parser.add_argument("--api-delay",   type=float, default=1.2)
    parser.add_argument("--limit",       type=int,   default=0)
    parser.add_argument("--skip-search", action="store_true")
    parser.add_argument("--out", default="data/professor_reviews.json")
    args = parser.parse_args()

    outlines     = load_outlines()
    reviews      = load_reviews()
    search_cache = load_search_cache()
    existing     = {(r["course_name"], r["teacher"]) for r in reviews}

    seen, to_process = set(), []
    for c in load_all_courses():
        key = (c["name"], c.get("teacher", ""))
        if key in seen or key in existing: continue
        t = c.get("teacher", "").strip()
        if not t or t in ("待由官方課程時間表匯入", "官方未列教師", "官方課程時間表未對到"): continue
        seen.add(key)
        to_process.append(c)

    if args.limit > 0:
        to_process = to_process[:args.limit]

    total   = len(to_process)
    batches = (total + args.batch_size - 1) // args.batch_size
    print(f"待處理：{total} 門　已有評價：{len(reviews)} 筆　快取：{len(search_cache)} 筆")
    print(f"批次：{args.batch_size} 門/批，共 {batches} 批\n")

    out_path = ROOT / args.out

    # Step 1: 搜尋
    if not args.skip_search:
        need = [(c["name"], c.get("teacher","")) for c in to_process
                if str((c["name"], c.get("teacher",""))) not in search_cache]
        need_courses = [c for c in to_process
                        if str((c["name"], c.get("teacher",""))) not in search_cache]
        print(f"── Step 1：搜尋 {len(need_courses)} 門 ──")
        t0 = time.time()

        def do_search(c):
            k = str((c["name"], c.get("teacher","")))
            return k, search_ddg(c["name"], c.get("teacher",""))

        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futures = {ex.submit(do_search, c): i for i, c in enumerate(need_courses)}
            done = 0
            for future in as_completed(futures):
                k, result = future.result()
                search_cache[k] = result
                done += 1
                if done % 50 == 0 or done == len(need_courses):
                    save_search_cache(search_cache)
                    print(f"  [{done:4}/{len(need_courses)}] 耗時 {time.time()-t0:.0f}s")

        save_search_cache(search_cache)
        has_hit = sum(1 for c in to_process if search_cache.get(str((c["name"],c.get("teacher","")))))
        print(f"搜尋完成，有心得：{has_hit}/{total} 門\n")
    else:
        print("── Step 1：跳過（使用快取）──\n")

    # Step 2: Gemini
    print(f"── Step 2：Gemini 評分 ──")
    new_reviews = []
    t1 = time.time()

    for i in range(0, total, args.batch_size):
        batch     = to_process[i:i + args.batch_size]
        batch_num = i // args.batch_size + 1

        enriched = []
        for c in batch:
            cos_id       = get_cos_id(c)
            outline_text = outline_to_text(outlines.get(cos_id, {})) if cos_id else ""
            search_text  = search_cache.get(str((c["name"], c.get("teacher",""))), "")
            enriched.append({**c, "outline_text": outline_text, "search_text": search_text})

        results = batch_generate(enriched, args.key)

        for c, r in zip(enriched, results):
            new_reviews.append({
                "course_name":    c["name"],
                "teacher":        c.get("teacher", ""),
                "recommendation": r["recommendation"],
                "summary":        r["summary"],
                "sweetness":      r["sweetness"],
                "coolness":       r["coolness"],
                "difficulty":     r["difficulty"],
                "workload":       r["workload"],
                "sources":        make_links(c["name"], c.get("teacher", "")),
                "ai_generated":   True,
                "has_outline":    bool(c.get("outline_text")),
                "has_search":     bool(c.get("search_text")),
            })

        if batch_num % 10 == 0 or i + args.batch_size >= total:
            out_path.write_text(
                json.dumps(reviews + new_reviews, ensure_ascii=False, indent=2), "utf-8")
            elapsed = time.time() - t1
            eta = elapsed / batch_num * (batches - batch_num) if batch_num < batches else 0
            print(f"  [{batch_num:3}/{batches}] 已完成 {len(new_reviews)} 筆　剩餘約 {eta:.0f}s")

        if i + args.batch_size < total:
            time.sleep(args.api_delay)

    print(f"\n完成！新增 {len(new_reviews)} 筆，共 {len(reviews)+len(new_reviews)} 筆")

if __name__ == "__main__":
    main()
