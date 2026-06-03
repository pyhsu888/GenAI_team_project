#!/usr/bin/env python3
"""
從 data/official_cs_1151.json 生成 data/courses_cs_115_1.json（app 格式）。
搭配 course/crawl1151.json 取得 cos_type（必修/選修）。
"""
import json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OFFICIAL = ROOT / "data" / "official_cs_1151.json"
CRAWL    = ROOT / "course" / "crawl1151.json"
OUT      = ROOT / "data" / "courses_cs_115_1.json"

DAY_MAP = {'M': 'Mon', 'T': 'Tue', 'W': 'Wed', 'R': 'Thu', 'F': 'Fri'}

# 已知必修課程關鍵字（課號前綴 or 課名）
REQUIRED_CODES = {'CSEE', 'CSCS', 'CSDC', 'MATH', 'PHYS'}
REQUIRED_NAMES = {'微積分', '線性代數', '機率', '離散數學', '計算機組織', '作業系統',
                  '資料結構', '演算法', '計算機網路', '程式設計', '電路學', '電子學',
                  '數位電路', '計算機概論', '資訊工程研討', '專題', '生涯規劃'}

def parse_time(cos_time: str) -> tuple[list[str], str]:
    slots, campus = [], ''
    for part in str(cos_time or '').split(','):
        part = part.strip()
        if not campus:
            if '[YM]' in part: campus = '陽明'
            elif '[GF]' in part: campus = '光復'
        time_part = part.split('-')[0]
        for m in re.finditer(r'([MTWRF])(\d+)', time_part):
            day = DAY_MAP.get(m.group(1))
            if day:
                for p in m.group(2):
                    if '1' <= p <= '9':
                        slots.append(f'{day}-{p}')
    return list(dict.fromkeys(slots)), campus or '光復'

def guess_category(name: str, code: str, cos_type: str) -> str:
    if cos_type == '必修' or any(kw in name for kw in REQUIRED_NAMES):
        return 'major_required'
    if code[:4] in REQUIRED_CODES:
        return 'major_required'
    return 'program_elective'

def guess_grade(name: str, code: str) -> int:
    # 課號後四碼 1xxx→大一, 2xxx→大二, etc.
    m = re.search(r'(\d{5})$', code)
    if m:
        lvl = int(m.group(1)[0])
        if 1 <= lvl <= 4:
            return lvl
    # 關鍵字推測
    for kw, g in [('概論', 1), ('概念', 1), ('基礎', 1), ('入門', 1),
                  ('(一)', 1), ('(二)', 2), ('(三)', 3), ('進階', 3),
                  ('專題', 3), ('研討', 3)]:
        if kw in name:
            return g
    return 1

def main():
    official = json.loads(OFFICIAL.read_text('utf-8'))
    crawl    = json.loads(CRAWL.read_text('utf-8'))

    # 建立爬蟲 cos_type 對照（課名 → cos_type）
    type_map = {c['cos_cname']: c.get('cos_type', '選修')
                for c in crawl if '資訊工程' in c.get('dep_cname', '')}

    result = []

    for c in official:
        name = c['name']

        time_slots, campus = parse_time(c.get('time_and_room', ''))
        if not time_slots:
            continue   # 無固定時段，略過

        code     = c.get('permanent_code', '')
        cos_type = type_map.get(name, c.get('course_type', '選修'))
        category = guess_category(name, code, cos_type)
        grade    = guess_grade(name, code)

        try:
            credits = int(float(c.get('credits', 3)))
        except (ValueError, TypeError):
            credits = 3

        result.append({
            'id':               f"cs115-{c['course_id']}-{c.get('permanent_code','')}",
            'name':             name,
            'department':       '資訊工程學系',
            'category':         category,
            'credits':          credits,
            'teacher':          c.get('teacher', '').strip(),
            'time':             time_slots,
            'campus':           campus,
            'academic_year':    '115',
            'semester':         c.get('semester', '1'),
            'recommended_grade': grade,
            'freshman_only':    False,
            'difficulty':       3,
            'workload':         3,
            'sweetness':        3,
            'coolness':         3,
            'tags':             ['資工', cos_type],
            'review':           '',
            'review_source':    '官方課程時間表',
            'assessment':       {'exam_load': '未註記', 'homework_load': '未註記', 'group_work': '未註記'},
            'syllabus':         {'available': False, 'title': '未找到', 'summary': ''},
            'source':           f'NYCU 課程時間表官方 API，115 學年第 1 學期，{code}',
            'cos_code':         code,
            'cos_ename':        c.get('english_name', ''),
            'outline_url':      c.get('outline_url', ''),
        })

    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf-8')
    from collections import Counter
    cats = Counter(r['category'] for r in result)
    print(f'生成 {len(result)} 門資工課 → {OUT}')
    print('分類:', dict(cats))
    for r in result[:5]:
        print(f"  {r['name']} | {r['category']} | {r['teacher'][:16]} | {r['time']}")

if __name__ == '__main__':
    main()
