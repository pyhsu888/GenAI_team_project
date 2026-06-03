import os
import json
import sys
from pprint import pprint
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL = 'https://timetable.nycu.edu.tw/'
HEADERS = {
    'Content-Type': 'application/x-www-form-urlencoded',
    'User-Agent': 'Mozilla/5.0',
    'Referer': BASE_URL,
}

def api_post(endpoint, data=None):
  """POST 到 BASE_URL?r=<endpoint>，使用 urllib 避免 requests 的相容性問題。"""
  url = BASE_URL + '?r=' + endpoint
  body = urlencode(data or {}).encode('utf-8')
  req = Request(url, data=body, headers=HEADERS, method='POST')
  with urlopen(req, timeout=30) as resp:
    raw = resp.read().decode('utf-8', errors='ignore')
  return json.loads(raw) if raw.strip() else []


class form_builder:
  def __init__(self):
    pass

  @staticmethod
  def fetch_acysem():
    '''回傳一系列可供查詢的acysem
    ex. [ '1151', '114X', '1142', '1141', ...]

    acy(學年);
    sem(學期)->(1:上,2:下,X:暑)
    '''
    response = api_post('main/get_acysem')
    return [li['T'] for li in response]

  @staticmethod
  def fetch_category(acy_sem, ftype):
    '''Depend on acysem
    ftype uid (取自 get_type):
      "870A5373-..." -> 學士班課程
      "D8E6F0E8-..." -> 研究所課程
      ...
    '''
    response = api_post('main/get_category', {
        'ftype': ftype, 'flang': 'zh-tw', 'acysem': acy_sem
    })
    if not response:
      return []
    if isinstance(response, dict):
      return list(response.keys())
    if isinstance(response, list):
      cat_dict = {}
      for obj in response:
        uid = obj.get('unit_id') or obj.get('uid', '')
        if uid and uid not in cat_dict:
          cat_dict[uid] = obj.get('unit_name', uid)
      return list(cat_dict.keys())
    return []

  @staticmethod
  def fetch_type_list():
    '''回傳所有課程類型 {uid: cname}'''
    response = api_post('main/get_type')
    if isinstance(response, list):
      return {t['uid']: t['cname'] for t in response if 'uid' in t}
    return {}

  @staticmethod
  def fetch_college(ftype, fcategory):
    '''Depend on type, category'''
    response = api_post('main/get_college', {
        'ftype': ftype, 'flang': 'zh-tw', 'fcategory': fcategory
    })
    result_dict = {}
    if isinstance(response, list):
      for item in response:
        no = item.get('CollegeNo') or item.get('uid', '')
        name = item.get('CollegeName') or item.get('cname', no)
        if no:
          result_dict[no] = name
    return list(result_dict.keys())

  @staticmethod
  def fetch_department(acysem, ftype, fcategory, fcollege):
    '''回傳 dep_uid 清單（UUID 格式）'''
    response = api_post('main/get_dep', {
        'acysem': acysem, 'acysemend': acysem,
        'ftype': ftype, 'fcategory': fcategory,
        'fcollege': fcollege, 'flang': 'zh-tw'
    })
    if not response:
      return []
    if isinstance(response, dict):
      return list(response.keys())
    if isinstance(response, list):
      cat_dict = {}
      for obj in response:
        uid = obj.get('unit_id') or obj.get('uid', '')
        if uid and uid not in cat_dict:
          cat_dict[uid] = obj.get('unit_name', uid)
      return list(cat_dict.keys())
    return []


def fetch_course_list(acy_sem="", dep_uid=""):
  acy = str(acy_sem[:-1]) if acy_sem else "**"
  sem = str(acy_sem[-1])  if acy_sem else "**"
  form = {
    "m_acy": acy, "m_sem": sem,
    "m_acyend": acy, "m_semend": sem,
    "m_dep_uid": dep_uid if dep_uid else "**",
    "m_group": "**", "m_grade": "**",
    "m_class": "**", "m_option": "**",
    "m_crsname": "**", "m_teaname": "**",
    "m_cos_id": "**", "m_cos_code": "**",
    "m_crstime": "**", "m_crsoutline": "**",
    "m_costype": "**", "m_selcampus": "**",
  }

  response = api_post('main/get_cos_list', form)
  if not response or not isinstance(response, dict):
    return {}

  course_dict = {}

  def register_course(item):
    if not isinstance(item, dict):
      return
    cos_id = item.get('cos_id', '')
    if not cos_id or cos_id in course_dict:
      return
    c = dict(item)
    try:
      c['cos_credit'] = float(c.get('cos_credit', 0))
      c['cos_hours']  = float(c.get('cos_hours', 0))
      c['num_limit']  = int(c.get('num_limit', 0))
      c['reg_num']    = int(c.get('reg_num', 0))
    except (ValueError, TypeError):
      pass
    c['unique_id'] = f"{c.get('acy','')}-{c.get('sem','')}-{cos_id}"
    for field in ['memo', 'TURL', 'brief']:
      if field in c and isinstance(c[field], str):
        c[field] = c[field].strip()
    course_dict[cos_id] = c

  def walk(obj, depth=0):
    """遞迴走訪 API 回傳的巢狀結構，找出所有有 cos_id 的課程物件。"""
    if depth > 6 or not isinstance(obj, (dict, list)):
      return
    if isinstance(obj, list):
      for item in obj:
        walk(item, depth + 1)
    elif isinstance(obj, dict):
      if obj.get('cos_id') and obj.get('cos_cname'):
        register_course(obj)
      else:
        for v in obj.values():
          walk(v, depth + 1)

  for dep_data in response.values():
    if not isinstance(dep_data, dict):
      continue
    # 跳過 brief/language/costype 的頂層 key，直接走訪課程區塊
    for key, val in dep_data.items():
      if key not in ('brief', 'language', 'costype', 'dep_id', 'dep_cname', 'dep_ename'):
        walk(val)

    # brief 補充
    for cid, content in dep_data.get('brief', {}).items():
      if cid in course_dict and isinstance(content, dict) and content:
        brief_val = list(content.values())[0]
        if isinstance(brief_val, dict):
          course_dict[cid]['brief'] = brief_val.get('brief', '')

    # 授課語言
    for cid, content in dep_data.get('language', {}).items():
      if cid in course_dict and isinstance(content, dict):
        course_dict[cid]['language'] = content.get('授課語言代碼', '')

  return course_dict

def fetch_course_list_with_meta(acy_sem, dep_uid, college_name=""):
  result = fetch_course_list(acy_sem=acy_sem, dep_uid=dep_uid)
  if college_name:
    for c in result.values():
      c['college_name'] = college_name
  print(f'  [{acy_sem}] {dep_uid[:8]}... -> {len(result)} 門')
  return result

def fetch_mapper(arg_tuple):
  acy_sem, dep_uid, college_name = arg_tuple
  return fetch_course_list_with_meta(acy_sem, dep_uid, college_name)

def dfs_courses(acysem):
  '''回傳所有 (acysem, dep_uid, college_name) 組合，供後續平行爬取。'''
  q = form_builder()
  result = []
  seen_deps = set()

  type_list = q.fetch_type_list()
  if not type_list:
    print('[warn] 無法取得課程類型，使用預設清單')
    type_list = {
      '870A5373-5B3A-415A-AF8F-BB01B733444F': '學士班課程',
      'D8E6F0E8-126D-4C2F-A0AC-F9A96A5F6D5D': '研究所課程',
    }

  for ftype_uid in type_list:
    categories = q.fetch_category(acysem, ftype_uid)
    if not categories:
      categories = ['*']

    for fcategory in categories:
      colleges = q.fetch_college(ftype_uid, fcategory)
      # colleges 是學院代碼清單，抓對應名稱需另呼叫，暫用代碼本身
      if not colleges:
        colleges = ['']

      for fcollege in colleges:
        deps = q.fetch_department(acysem, ftype_uid, fcategory, fcollege)
        for dep_uid in deps:
          if dep_uid not in seen_deps:
            seen_deps.add(dep_uid)
            result.append({'facysem': acysem, 'fdep': dep_uid, 'fcollege': fcollege})

  print(f'共找到 {len(result)} 個系所')
  return result

def _fetch_college_names():
  '''回傳 {學院代碼: 學院中文名稱} 對應表。'''
  try:
    response = api_post('main/get_college', {'ftype': '870A5373-5B3A-415A-AF8F-BB01B733444F', 'flang': 'zh-tw', 'fcategory': '*'})
    if isinstance(response, list):
      return {item.get('CollegeNo', ''): item.get('CollegeName', '') for item in response if item.get('CollegeNo')}
  except Exception:
    pass
  return {}

def main():
  q = form_builder()
  acysem = q.fetch_acysem()
  if not( len(sys.argv)>=2 and sys.argv[1] in acysem):
    print( "Please provide a valid semester code")
    print(f" suggested semesters:{acysem[:5]}")
    print( " Example:")
    print(f"  python3.6 main.py {acysem[0]}")
    exit(1)
    
  # "343" -> 一般學士班:外文系
  # "353" -> 一般學士班:人社系
  # "0U9" -> 學士班共同課程:體育 
  # "0U5" -> 學士班共同課程:校共同:通識  (回傳的是多個學院開的課)
  #result = fetch_course_list(acy_sem="1062", dep="2XT")
  #pprint(result)
  #exit(0)

  facysem=sys.argv[1]
  qs = dfs_courses(facysem)

  # 先查一次學院中文名稱
  college_name_map = _fetch_college_names()

  courses = dict()
  arg_tuples = [
    (d['facysem'], d['fdep'], college_name_map.get(d['fcollege'], d['fcollege']))
    for d in qs
  ]
  with ThreadPoolExecutor(max_workers=7) as executor:
    results = executor.map(fetch_mapper, arg_tuples)
    for r in results:
      courses.update(r)

  print(f'total courses:{len(courses)}')


  if not os.path.exists("./course"):
      os.makedirs("./course")

  with open(f'./course/crawl{facysem}.json', "w") as f:
    json.dump( list(courses.values()),f,ensure_ascii=False, indent=2) 


if __name__ == "__main__":
  main()