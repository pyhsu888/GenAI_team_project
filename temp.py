import json
import time
import requests
import pandas as pd

def fetch_nycu_courses():
    # 填入目標學年與學期
    target_acy = "114"
    target_sem = "2"
    
    print(f"🚀 開始爬取 陽明交大 {target_acy}學年度第{target_sem}學期 所有課程資料...")
    
    # 修正後的最新 API 基礎路徑
    base_url = "https://timetable.nycu.edu.tw"
    dep_list_url = f"{base_url}/api/get_dep_list"  # 如果依舊 404，請見下方手動測試說明
    course_list_url = f"{base_url}/api/get_cos_list"
    
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "X-Requested-With": "XMLHttpRequest",
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Referer": "https://timetable.nycu.edu.tw/"
    }
    
    payload_dep = {
        "acy": target_acy,
        "sem": target_sem
    }
    
    try:
        response_dep = requests.post(dep_list_url, data=payload_dep, headers=headers, timeout=10)
        
        # 遇到 404 或其他錯誤時拋出詳細訊息
        if response_dep.status_code == 404:
            print(f"❌ 錯誤：API 路徑不存在 (404)。學校可能更改了 API 路由，或是 {target_acy}{target_sem} 資料尚未開放。")
            print(f"💡 建議：請先嘗試將代碼中的 target_acy 改為 \"114\"、target_sem 改為 \"2\" 測試校方 API 是否正常運作。")
            return
        elif response_dep.status_code != 200:
            print(f"❌ 無法取得系所清單，HTTP 狀態碼: {response_dep.status_code}")
            return
            
        dep_data = response_dep.json()
    except Exception as e:
        print(f"❌ 請求系所清單時發生非預期錯誤: {e}")
        return

    # 解析系所 ID
    target_keys = []
    def extract_keys(data_node):
        if isinstance(data_node, dict):
            if "id" in data_node and data_node["id"]:
                target_keys.append(data_node["id"])
            for key, value in data_node.items():
                extract_keys(value)
        elif isinstance(data_node, list):
            for item in data_node:
                extract_keys(item)

    extract_keys(dep_data)
    target_keys = list(set(target_keys))
    
    if not target_keys:
        print("⚠️ 警告：抓取到的系所分類清單為空，請確認該學期資料是否已建立。")
        return
        
    print(f"📋 成功分析出 {len(target_keys)} 個系所/課程分類群組。開始下載課程...")

    all_courses = {}
    for idx, key in enumerate(target_keys, 1):
        print(f"⏳ [{idx}/{len(target_keys)}] 正在下載分類 [{key}] 的課程...", end="\r")
        
        payload_course = {
            "acy": target_acy,
            "sem": target_sem,
            "dep_id": key
        }
        
        try:
            res = requests.post(course_list_url, data=payload_course, headers=headers, timeout=10)
            if res.status_code == 200:
                course_dict = res.json()
                if isinstance(course_dict, dict):
                    all_courses.update(course_dict)
            time.sleep(0.1)
        except Exception:
            continue

    print(f"\n✨ 課程下載完成！全校共去重抓取到 {len(all_courses)} 門課程。")

    # 欄位清洗與資料結構化
    cleaned_data = []
    for cos_id, info in all_courses.items():
        if not isinstance(info, dict): 
            continue
        course_item = {
            "當期課號": info.get("cos_code", ""),
            "永久課號": info.get("permanent_code", ""),
            "課程中文名稱": info.get("cos_cname", ""),
            "課程英文名稱": info.get("cos_ename", ""),
            "授課教師": info.get("teacher", ""),
            "學分數": info.get("cos_credit", ""),
            "必選修": info.get("cos_type", ""),
            "上課時間": info.get("cos_time", ""),
            "上課教室": info.get("cos_room", ""),
            "開課單位": info.get("dep_cname", ""),
            "適修年級": info.get("cos_year", ""),
            "選課人數上限": info.get("num_limit", ""),
            "目前選上人數": info.get("reg_num", ""),
            "備註": info.get("memo", ""),
            "S_ID": cos_id
        }
        cleaned_data.append(course_item)

    if not cleaned_data:
        print("❌ 未抓取到任何課程資料，不生成 CSV。")
        return

    df = pd.DataFrame(cleaned_data)
    df = df.sort_values(by=["開課單位", "當期課號"]).reset_index(drop=True)
    
    output_filename = f"nycu_courses_{target_acy}{target_sem}.csv"
    df.to_csv(output_filename, index=False, encoding="utf-8-sig")
    print(f"🎉 成功生成 CSV 檔案: 【{output_filename}】")

if __name__ == "__main__":
    fetch_nycu_courses()