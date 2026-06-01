#!/usr/bin/env python3
"""Import official NYCU CS timetable data.

This uses the public endpoints called by https://timetable.nycu.edu.tw/.
It intentionally keeps teacher/time fields tied to the official response so
the demo does not invent instructor names.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
API_URL = "https://timetable.nycu.edu.tw/?r=main/get_cos_list"
CS_UNDERGRAD_DEP_UID = "E2D47D2E-B529-4449-8619-8561D3401D32"


def post_json(url: str, payload: dict[str, str]) -> dict:
    data = urlencode(payload).encode("utf-8")
    request = Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "NYCU-AI-Scheduler-Demo/1.0",
        },
        method="POST",
    )
    with urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_cs_courses(academic_year: str, semester: str) -> list[dict]:
    payload = {
        "m_acy": academic_year,
        "m_sem": semester,
        "m_acyend": academic_year,
        "m_semend": semester,
        "m_dep_uid": CS_UNDERGRAD_DEP_UID,
        "m_group": "**",
        "m_grade": "**",
        "m_class": "**",
        "m_option": "**",
        "m_crsname": "**",
        "m_teaname": "**",
        "m_cos_id": "**",
        "m_cos_code": "**",
        "m_crstime": "**",
        "m_crsoutline": "**",
        "m_costype": "**",
        "m_selcampus": "**",
    }
    raw = post_json(API_URL, payload)
    dep = raw.get(CS_UNDERGRAD_DEP_UID, {})
    courses: list[dict] = []
    seen_course_ids: set[str] = set()
    for grade_group in dep.values():
        if not isinstance(grade_group, dict):
            continue
        for key, item in grade_group.items():
            if not isinstance(item, dict) or not item.get("cos_id") or not item.get("cos_cname"):
                continue
            if item["cos_id"] in seen_course_ids:
                continue
            seen_course_ids.add(item["cos_id"])
            courses.append(normalize_course(item))
    return sorted(courses, key=lambda item: (item["name"], item["course_id"]))


def normalize_course(item: dict) -> dict:
    return {
        "academic_year": item.get("acy", ""),
        "semester": item.get("sem", ""),
        "course_id": item.get("cos_id", ""),
        "permanent_code": item.get("cos_code", ""),
        "name": item.get("cos_cname", ""),
        "english_name": item.get("cos_ename", ""),
        "credits": item.get("cos_credit", ""),
        "hours": item.get("cos_hours", ""),
        "teacher": item.get("teacher", ""),
        "time_and_room": item.get("cos_time", ""),
        "course_type": item.get("cos_type", ""),
        "registered": item.get("reg_num", ""),
        "memo": item.get("memo", ""),
        "outline_url": (
            "https://timetable.nycu.edu.tw/"
            f"?r=main/crsoutline&Acy={item.get('acy', '')}&Sem={item.get('sem', '')}"
            f"&CrsNo={item.get('cos_id', '')}&lang=zh-tw"
        ),
        "source": "NYCU 課程時間表官方 get_cos_list API",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import official NYCU CS undergraduate timetable JSON.")
    parser.add_argument("--academic-year", default="114")
    parser.add_argument("--semester", default="1", choices=["1", "2", "X"])
    parser.add_argument("--out", default=str(ROOT / "data" / "official_cs_timetable.json"))
    args = parser.parse_args()

    courses = fetch_cs_courses(args.academic_year, args.semester)
    Path(args.out).write_text(json.dumps(courses, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(courses)} official CS courses to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
