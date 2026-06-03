#!/usr/bin/env python3
"""
為指定系所抓取 115-1 課程，輸出為 app 格式 JSON。

用法：
  python3 scripts/fetch_dept.py --dept "電機工程學系"
  python3 scripts/fetch_dept.py --dept "機械工程學系" --out data/courses_me_115_1.json
  python3 scripts/fetch_dept.py --list           # 列出已知系所 UID
"""
import argparse, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# ── 已知系所 UID（可持續補充）──────────────────────────────────────────
# 格式：中文系所名稱 → dep_uid
KNOWN_DEPT_UIDS: dict[str, str] = {
    "資訊工程學系":       "E2D47D2E-B529-4449-8619-8561D3401D32",
    # 以下待補：在瀏覽器開 https://timetable.nycu.edu.tw/
    # 選系所後按 F12 → Network → 找 get_cos_list 的 m_dep_uid 即可
}

DAY_MAP = {'M': 'Mon', 'T': 'Tue', 'W': 'Wed', 'R': 'Thu', 'F': 'Fri'}

TYPE_CATEGORY = {
    '必修': 'major_required', '核心': 'major_required',
    '選修': 'program_elective',
    '通識': 'general_domain', '語言溝通': 'foreign_language',
    '體育': 'pe', '藝文賞析': 'general_basic',
}


def parse_time(cos_time: str) -> tuple[list[str], str]:
    slots, campus = [], ''
    for part in str(cos_time or '').split(','):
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


def fetch_dept_courses(dep_uid: str, acy: str = '115', sem: str = '1') -> list[dict]:
    """使用 official_timetable_import 邏輯抓指定系所課程。"""
    from urllib.parse import urlencode
    from urllib.request import Request, urlopen

    url = 'https://timetable.nycu.edu.tw/?r=main/get_cos_list'
    payload = {
        'm_acy': acy, 'm_sem': sem, 'm_acyend': acy, 'm_semend': sem,
        'm_dep_uid': dep_uid,
        'm_group': '**', 'm_grade': '**', 'm_class': '**', 'm_option': '**',
        'm_crsname': '**', 'm_teaname': '**', 'm_cos_id': '**', 'm_cos_code': '**',
        'm_crstime': '**', 'm_crsoutline': '**', 'm_costype': '**', 'm_selcampus': '**',
    }
    req = Request(url, data=urlencode(payload).encode(), headers={
        'Content-Type': 'application/x-www-form-urlencoded', 'User-Agent': 'Mozilla/5.0'})
    with urlopen(req, timeout=30) as r:
        raw = json.loads(r.read().decode('utf-8'))

    courses, seen = [], set()
    dep_blob = raw.get(dep_uid, {})
    if not isinstance(dep_blob, dict):
        return []

    def walk(obj, depth=0):
        if depth > 6 or not obj: return
        if isinstance(obj, dict):
            if obj.get('cos_id') and obj.get('cos_cname'):
                cos_id = obj['cos_id']
                if cos_id in seen: return
                seen.add(cos_id)
                time_slots, campus = parse_time(obj.get('cos_time', ''))
                if not time_slots: return
                category = TYPE_CATEGORY.get(obj.get('cos_type', ''), 'program_elective')
                try:
                    credits = int(float(obj.get('cos_credit', 2)))
                except: credits = 2
                dep_name = obj.get('dep_cname', '')
                courses.append({
                    'id': f"dept-{acy}{sem}-{cos_id}",
                    'name': obj.get('cos_cname', '').strip(),
                    'department': dep_name,
                    'category': category,
                    'credits': credits,
                    'teacher': obj.get('teacher', '').strip(),
                    'time': time_slots,
                    'campus': campus,
                    'academic_year': acy,
                    'semester': sem,
                    'recommended_grade': 1,
                    'freshman_only': False,
                    'difficulty': 3, 'workload': 3, 'sweetness': 3, 'coolness': 3,
                    'tags': ['爬蟲匯入'],
                    'review': '', 'review_source': '官方課程時間表',
                    'assessment': {'exam_load': '未註記', 'homework_load': '未註記', 'group_work': '未註記'},
                    'syllabus': {'available': False, 'title': '未找到', 'summary': ''},
                    'source': f'NYCU 課程時間表 {acy} 學年第 {sem} 學期',
                    'cos_id': str(cos_id),
                    'cos_code': obj.get('cos_code', ''),
                    'cos_ename': obj.get('cos_ename', ''),
                    'reg_num': int(obj.get('reg_num', 0)),
                    'num_limit': int(obj.get('num_limit', 9999)),
                    'outline_url': f"https://timetable.nycu.edu.tw/?r=main/crsoutline&Acy={acy}&Sem={sem}&CrsNo={cos_id}&lang=zh-tw",
                })
            else:
                for v in obj.values(): walk(v, depth+1)
        elif isinstance(obj, list):
            for v in obj: walk(v, depth+1)

    walk(dep_blob)
    return sorted(courses, key=lambda c: (c['name'], c['teacher']))


def find_uid_by_name(name: str) -> str | None:
    """模糊比對系所名稱，回傳 UID。"""
    for known_name, uid in KNOWN_DEPT_UIDS.items():
        if name in known_name or known_name in name:
            return uid
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dept', default='', help='系所名稱（中文），例如：電機工程學系')
    parser.add_argument('--uid',  default='', help='直接指定 dep_uid')
    parser.add_argument('--acy',  default='115')
    parser.add_argument('--sem',  default='1', choices=['1','2','X'])
    parser.add_argument('--out',  default='', help='輸出路徑，預設自動命名')
    parser.add_argument('--list', action='store_true', help='列出已知系所 UID')
    args = parser.parse_args()

    if args.list:
        print('已知系所 UID：')
        for name, uid in KNOWN_DEPT_UIDS.items():
            print(f'  {name}: {uid}')
        print()
        print('若要新增系所：')
        print('  1. 開啟 https://timetable.nycu.edu.tw/')
        print('  2. 選擇系所後按 F12 → Network')
        print('  3. 找 get_cos_list 請求 → 查看 m_dep_uid 欄位')
        print('  4. 加入 scripts/fetch_dept.py 的 KNOWN_DEPT_UIDS 字典')
        return

    dep_uid = args.uid or (find_uid_by_name(args.dept) if args.dept else '')
    if not dep_uid:
        print(f'找不到「{args.dept}」的 UID。', file=sys.stderr)
        print('已知系所：', list(KNOWN_DEPT_UIDS.keys()), file=sys.stderr)
        print('或使用 --uid 直接指定。', file=sys.stderr)
        sys.exit(1)

    dept_name = args.dept or next((k for k,v in KNOWN_DEPT_UIDS.items() if v==dep_uid), dep_uid[:8])
    print(f'抓取 {dept_name} {args.acy} 學年第 {args.sem} 學期課程…')
    courses = fetch_dept_courses(dep_uid, args.acy, args.sem)
    print(f'共 {len(courses)} 門（有固定時段）')

    out_name = args.out or str(ROOT / 'data' / f"courses_{dept_name.replace('/','_')}_{args.acy}_{args.sem}.json")
    Path(out_name).write_text(json.dumps(courses, ensure_ascii=False, indent=2), 'utf-8')
    print(f'已存到 {out_name}')
    print()
    print('下一步：在 app.js boot() 加入以下行以載入這個系所：')
    print(f"  fetch('data/courses_{dept_name.replace('/','_')}_{args.acy}_{args.sem}.json')")


if __name__ == '__main__':
    main()
