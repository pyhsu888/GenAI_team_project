#!/usr/bin/env python3
"""NYCU AI scheduler crawler prototype.

This script keeps the demo project honest: it has a real crawler interface,
but defaults to conservative parsing so the presentation can run offline.
Fill data/crawler_sources.json with official pages or review search pages, then
run this script to produce normalized JSON that the web app can consume.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass, asdict
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable
from urllib.error import URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
SOURCE_FILE = ROOT / "data" / "crawler_sources.json"


@dataclass
class CrawledCourse:
    id: str
    name: str
    department: str
    category: str
    credits: int
    teacher: str
    time: list[str]
    campus: str
    difficulty: int
    workload: int
    sweetness: int
    coolness: int
    tags: list[str]
    review: str
    review_source: str
    assessment: dict[str, str]
    syllabus: dict[str, str | bool]
    source: str


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        text = " ".join(data.split())
        if text:
            self.parts.append(text)

    def text(self) -> str:
        return "\n".join(self.parts)


def fetch(url: str, timeout: int = 12) -> str:
    request = Request(url, headers={"User-Agent": "NYCU-AI-Scheduler-Demo/1.0"})
    with urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="ignore")


def extract_text(html: str) -> str:
    parser = TextExtractor()
    parser.feed(html)
    return parser.text()


def infer_review_scores(text: str) -> tuple[int, int, int, int, list[str]]:
    lower = text.lower()
    sweetness = 3
    coolness = 3
    difficulty = 3
    workload = 3
    tags: list[str] = []

    for word in ["甜", "好過", "分數高"]:
        if word in text:
            sweetness += 1
            tags.append("甜")
    for word in ["涼", "輕鬆", "作業少"]:
        if word in text:
            coolness += 1
            workload -= 1
            tags.append("涼")
    for word in ["硬", "難", "loading", "重", "爆肝"]:
        if word in lower or word in text:
            difficulty += 1
            workload += 1
            tags.append("硬")

    clamp = lambda value: max(1, min(5, value))
    return clamp(difficulty), clamp(workload), clamp(sweetness), clamp(coolness), sorted(set(tags))


def infer_assessment(text: str) -> tuple[dict[str, str], dict[str, str | bool], str]:
    lower = text.lower()
    exam_hits = sum(word in lower for word in ["exam", "quiz", "midterm", "final"]) + sum(word in text for word in ["考試", "期中", "期末", "小考", "測驗"])
    homework_hits = sum(word in lower for word in ["homework", "assignment", "project", "programming"]) + sum(word in text for word in ["作業", "程式作業", "專題", "報告"])
    group_hits = sum(word in lower for word in ["group", "team"]) + sum(word in text for word in ["分組", "小組", "團隊"])
    syllabus_like = any(word in lower for word in ["syllabus", "grading", "assessment"]) or any(word in text for word in ["課程綱要", "評分方式", "課程目標"])

    assessment = {
        "exam_load": "考試多" if exam_hits >= 2 else ("有考試" if exam_hits == 1 else "未註記"),
        "homework_load": "作業多" if homework_hits >= 2 else ("有作業" if homework_hits == 1 else "未註記"),
        "group_work": "需要分組" if group_hits else "未註記",
    }
    syllabus = {
        "available": syllabus_like,
        "title": "公開課程綱要或評分資訊" if syllabus_like else "未找到",
        "summary": "由網頁文字偵測 exam/homework/project/group 等課綱或心得關鍵字。",
    }
    if any(word in text for word in ["心得", "甜", "涼", "硬", "loading", "好過"]):
        review_source = "心得文章"
    elif syllabus_like:
        review_source = "課程綱要"
    else:
        review_source = "網頁文字推估"
    return assessment, syllabus, review_source


def parse_course_like_lines(text: str, source: str) -> Iterable[CrawledCourse]:
    pattern = re.compile(
        r"(?P<id>[A-Z]{2,5}\d{2,4})\s+"
        r"(?P<name>[\u4e00-\u9fffA-Za-z0-9：:（）() ]{2,40})\s+"
        r"(?P<credits>[0-4])\s*(?:學分|credits?)?",
        re.IGNORECASE,
    )
    for match in pattern.finditer(text):
        name = match.group("name").strip(" ：:")
        difficulty, workload, sweetness, coolness, tags = infer_review_scores(text[max(0, match.start() - 160):match.end() + 260])
        nearby_text = text[max(0, match.start() - 300):match.end() + 520]
        assessment, syllabus, review_source = infer_assessment(nearby_text)
        yield CrawledCourse(
            id=match.group("id"),
            name=name,
            department="待分類",
            category="major_elective",
            credits=int(match.group("credits")),
            teacher="待補",
            time=[],
            campus="待補",
            difficulty=difficulty,
            workload=workload,
            sweetness=sweetness,
            coolness=coolness,
            tags=tags or ["爬蟲匯入"],
            review="由公開網頁文字初步擷取，建議人工確認課名、教師、時間、評價與課綱負擔。",
            review_source=review_source,
            assessment=assessment,
            syllabus=syllabus,
            source=source,
        )


def crawl_sources(limit: int = 5, polite_delay: float = 1.0) -> list[CrawledCourse]:
    sources = json.loads(SOURCE_FILE.read_text(encoding="utf-8"))
    crawled: list[CrawledCourse] = []
    all_sources = sources.get("currently_crawled_by_demo", []) + sources.get("review_sources_for_future", [])
    for source in all_sources[:limit]:
        url = source["url"]
        try:
            html = fetch(url)
        except URLError as exc:
            print(f"[skip] {url}: {exc}", file=sys.stderr)
            continue
        text = extract_text(html)
        crawled.extend(parse_course_like_lines(text, url))
        time.sleep(polite_delay)
    return crawled


def main() -> int:
    parser = argparse.ArgumentParser(description="Crawl NYCU course and review pages into normalized JSON.")
    parser.add_argument("--out", default=str(ROOT / "data" / "crawled_courses.json"))
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args()

    courses = crawl_sources(limit=args.limit)
    out = Path(args.out)
    out.write_text(json.dumps([asdict(course) for course in courses], ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(courses)} crawled course records to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
