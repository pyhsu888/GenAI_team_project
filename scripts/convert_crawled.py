#!/usr/bin/env python3
"""
將 course/crawl1151.json 轉換成 app 使用的 courses 格式（全校所有科系）。
輸出到 data/courses_115_1.json。
"""
import json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC  = ROOT / "course" / "crawl1151.json"
OUT  = ROOT / "data" / "courses_115_1.json"

TYPE_MAP = {
    '必修': 'major_required',
    '核心': 'major_required',
    '選修': 'program_elective',
    '通識': 'general_domain',
    '語言溝通': 'foreign_language',
    '體育': 'pe',
    '藝文賞析': 'general_basic',
    '教育': 'general_domain',
    '軍訓': None,
}

DAY_MAP = {'M': 'Mon', 'T': 'Tue', 'W': 'Wed', 'R': 'Thu', 'F': 'Fri'}

def parse_time(cos_time: str) -> tuple[list[str], str]:
    slots, campus = [], ''
    for part in str(cos_time or '').split(','):
        part = part.strip()
        if not campus:
            if '[YM]' in part: campus = '陽明'
            elif '[GF]' in part: campus = '光復'
        for m in re.finditer(r'([MTWRF])(\d+)', part.split('-')[0]):
            day = DAY_MAP.get(m.group(1))
            if day:
                for p in m.group(2):
                    if '1' <= p <= '9':
                        slots.append(f'{day}-{p}')
    return list(dict.fromkeys(slots)), campus or '光復'

def convert(c: dict) -> dict | None:
    cos_type = c.get('cos_type', '')
    category = TYPE_MAP.get(cos_type)
    if category is None:
        return None

    name = c.get('cos_cname', '').strip()
    if not name:
        return None

    try:
        credits = int(float(c.get('cos_credit', 2)))
    except (ValueError, TypeError):
        credits = 2

    time_slots, campus = parse_time(c.get('cos_time', ''))
    acy = str(c.get('acy', '115'))
    sem = str(c.get('sem', '1'))

    # 英文課細分
    if category == 'foreign_language':
        ename = c.get('cos_ename', '').lower()
        if any(kw in ename or kw in name.lower() for kw in ['english', '英文', '英語']):
            category = 'english'

    dep = c.get('dep_cname', '')

    return {
        'id': f"crawl-{c.get('unique_id', c.get('cos_id',''))}",
        'name': name,
        'department': dep,
        'category': category,
        'credits': credits,
        'teacher': c.get('teacher', '').strip(),
        'time': time_slots,
        'campus': campus,
        'academic_year': acy,
        'semester': sem,
        'recommended_grade': 1,
        'freshman_only': False,
        'difficulty': 3,
        'workload': 3,
        'sweetness': 3,
        'coolness': 3,
        'tags': ['爬蟲匯入'],
        'review': '',
        'review_source': '官方課程時間表',
        'assessment': {'exam_load': '未註記', 'homework_load': '未註記', 'group_work': '未註記'},
        'syllabus': {'available': False, 'title': '未找到', 'summary': ''},
        'source': f'NYCU 課程時間表 {acy} 學年第 {sem} 學期',
        'cos_id': str(c.get('cos_id', '')),
        'cos_code': str(c.get('cos_code', '')),
        'reg_num': int(c.get('reg_num', 0)),
        'num_limit': int(c.get('num_limit', 9999)),
        'cos_ename': c.get('cos_ename', ''),
    }

def main():
    raw = json.loads(SRC.read_text(encoding='utf-8'))
    converted, seen = [], set()
    for c in raw:
        row = convert(c)
        # 同課號只取一次（不同班次保留，同 cos_id 去重）
        if row and row['cos_id'] not in seen:
            seen.add(row['cos_id'])
            converted.append(row)

    OUT.write_text(json.dumps(converted, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'轉換完成：{len(converted)} 筆 → {OUT}')

    from collections import Counter
    cats = Counter(r['category'] for r in converted)
    deps = Counter(r['department'] for r in converted)
    print('分類:', dict(cats))
    print('系所（前10）:', dict(deps.most_common(10)))

if __name__ == '__main__':
    main()
