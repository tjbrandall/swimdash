import json
import math
import os
import re
import smtplib
import ssl
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

# ---------------------------------------------------------------------------
# Configuration & Verified Baseline Personal Bests (Calibrated to Swimcloud)
# ---------------------------------------------------------------------------
SWIMMER_NAME = "James Brandall"
SWIMSTANDARDS_URL = "https://swimstandards.com/swimmer/james-brandall"
SCOREMEUP_15_16_100BR = "https://www.scoremeup.com/countries/USA/rankings/100-y-breast-boys-15-16?page=1"
PSU_NEWS_URL = "https://gopsusports.com/sports/mens-swimming-and-diving/news"
SWIMSWAM_PSU_RSS = "https://swimswam.com/tag/penn-state/feed/"
SWIMSWAM_RECRUITING_RSS = "https://swimswam.com/tag/college-recruiting/feed/"

DATA_DIR = Path("data")
HISTORY_FILE = DATA_DIR / "history.json"

# Verified PBs across all strokes (auto-updated whenever faster times are scraped)
BASELINE_PBS: dict[str, dict[str, str]] = {
    # Breaststroke (Primary)
    "50 Y Breast": {"time": "25.73", "course": "SCY", "stroke": "Breaststroke", "canonical": "50 Breast"},
    "100 Y Breast": {"time": "55.92", "course": "SCY", "stroke": "Breaststroke", "canonical": "100 Breast"},
    "200 Y Breast": {"time": "2:05.48", "course": "SCY", "stroke": "Breaststroke", "canonical": "200 Breast"},
    "50 L Breast": {"time": "29.20", "course": "LCM", "stroke": "Breaststroke", "canonical": "50 Breast"},
    "100 L Breast": {"time": "1:04.48", "course": "LCM", "stroke": "Breaststroke", "canonical": "100 Breast"},
    "200 L Breast": {"time": "2:26.39", "course": "LCM", "stroke": "Breaststroke", "canonical": "200 Breast"},
    # Freestyle
    "50 Y Free": {"time": "22.47", "course": "SCY", "stroke": "Freestyle", "canonical": "50 Free"},
    "100 Y Free": {"time": "48.79", "course": "SCY", "stroke": "Freestyle", "canonical": "100 Free"},
    "200 Y Free": {"time": "1:51.50", "course": "SCY", "stroke": "Freestyle", "canonical": "200 Free"},
    "500 Y Free": {"time": "5:29.64", "course": "SCY", "stroke": "Freestyle", "canonical": "500 Free"},
    "50 L Free": {"time": "25.55", "course": "LCM", "stroke": "Freestyle", "canonical": "50 Free"},
    "100 L Free": {"time": "55.80", "course": "LCM", "stroke": "Freestyle", "canonical": "100 Free"},
    # Individual Medley
    "100 Y IM": {"time": "1:01.96", "course": "SCY", "stroke": "IM", "canonical": "100 IM"},
    "200 Y IM": {"time": "1:58.40", "course": "SCY", "stroke": "IM", "canonical": "200 IM"},
    "400 Y IM": {"time": "4:33.52", "course": "SCY", "stroke": "IM", "canonical": "400 IM"},
    "200 L IM": {"time": "2:17.20", "course": "LCM", "stroke": "IM", "canonical": "200 IM"},
    # Butterfly
    "50 L Fly": {"time": "26.92", "course": "LCM", "stroke": "Butterfly", "canonical": "50 Fly"},
    "100 Y Fly": {"time": "54.04", "course": "SCY", "stroke": "Butterfly", "canonical": "100 Fly"},
    "200 Y Fly": {"time": "2:13.48", "course": "SCY", "stroke": "Butterfly", "canonical": "200 Fly"},
    # Backstroke
    "50 Y Back": {"time": "30.63", "course": "SCY", "stroke": "Backstroke", "canonical": "50 Back"},
    "50 L Back": {"time": "34.56", "course": "LCM", "stroke": "Backstroke", "canonical": "50 Back"},
    "100 Y Back": {"time": "59.80", "course": "SCY", "stroke": "Backstroke", "canonical": "100 Back"},
    "100 L Back": {"time": "1:11.86", "course": "LCM", "stroke": "Backstroke", "canonical": "100 Back"},
    "200 Y Back": {"time": "2:25.22", "course": "SCY", "stroke": "Backstroke", "canonical": "200 Back"},
}

# ---------------------------------------------------------------------------
# Swimcloud Class of 2028 Calibrated Base Times (Reverse-Engineered to 0.01)
# Formula: Points = min(100.0, (((Time / Base)^3) - 1) * 100 + 1)
# ---------------------------------------------------------------------------
SWIMCLOUD_2028_BASE_SECONDS: dict[str, float] = {
    "50 Y Breast": 24.35,
    "100 Y Breast": 52.39,
    "200 Y Breast": 113.99,
    "50 L Breast": 27.69,
    "100 L Breast": 60.89,
    "200 L Breast": 131.49,
    "50 Y Free": 19.49,
    "100 Y Free": 42.39,
    "200 Y Free": 93.19,
    "500 Y Free": 256.89,
    "50 L Free": 22.39,
    "100 L Free": 48.79,
    "100 Y IM": 49.49,
    "200 Y IM": 103.89,
    "400 Y IM": 223.19,
    "200 L IM": 119.39,
    "50 L Fly": 23.59,
    "100 Y Fly": 46.09,
    "200 Y Fly": 102.39,
    "50 Y Back": 21.89,
    "50 L Back": 25.19,
    "100 Y Back": 46.69,
    "100 L Back": 53.89,
    "200 Y Back": 102.39,
}

# ---------------------------------------------------------------------------
# 2027–2028 Championship Qualifying Windows & Meet Countdowns
# ---------------------------------------------------------------------------
KEY_CHAMPIONSHIP_MEETS: list[dict[str, Any]] = [
    {
        "name": "2027 TYR Futures Championships (LCM)",
        "date": date(2027, 7, 28),
        "location": "Multi-Site (West)",
        "notes": "Qualified in 50/100/200 Breast (SCY & LCM)",
    },
    {
        "name": "2027 Speedo Summer Junior Nationals (LCM)",
        "date": date(2027, 8, 2),
        "location": "Huntsville, AL",
        "notes": "Qualified in 50 L Breast (29.20) & 100 L Breast (1:04.48); 100 Y Breast is 0.43s off Winter Jr cut",
    },
    {
        "name": "2027 Speedo Winter Junior Championships (SCY)",
        "date": date(2027, 12, 8),
        "location": "West Site (TBD)",
        "notes": "Primary senior-year SCY taper target before Penn State enrollment",
    },
    {
        "name": "2028 U.S. Olympic Trials Qualifying Deadline (LCM)",
        "date": date(2028, 5, 30),
        "location": "Window Open (Dec 2, 2026 – May 30, 2028)",
        "notes": "50 L Breast (28.09, +1.11s away) & 100 L Breast (1:01.89, +2.59s away)",
    },
    {
        "name": "2028 U.S. Olympic Team Trials (LCM)",
        "date": date(2028, 6, 9),
        "location": "Indianapolis, IN (Lucas Oil Stadium)",
        "notes": "June 9–17, 2028 (Post-Senior Year / Pre-Penn State)",
    },
]

# ---------------------------------------------------------------------------
# College Recruiting & Conference Scoring Standards (Men's SCY)
# ---------------------------------------------------------------------------
RECRUITING_STANDARDS: dict[str, dict[str, str]] = {
    "100 Y Breast": {
        "DII / Top DIII": "57.80",
        "Mid-Major DI / Ivy": "55.99",
        "Power 4 / Big Ten Recruit": "55.60",
        "Big Ten C-Final (Top 24)": "53.58",
        "Big Ten A-Final / NCAA": "51.58",
    },
    "200 Y Breast": {
        "DII / Top DIII": "2:06.50",
        "Mid-Major DI / Ivy": "2:00.49",
        "Power 4 / Big Ten Recruit": "2:00.50",
        "Big Ten C-Final (Top 24)": "1:56.53",
        "Big Ten A-Final / NCAA": "1:52.89",
    },
    "200 Y IM": {
        "DII / Top DIII": "1:55.50",
        "Mid-Major DI / Ivy": "1:50.50",
        "Power 4 / Big Ten Recruit": "1:49.50",
        "Big Ten C-Final (Top 24)": "1:46.38",
        "Big Ten A-Final / NCAA": "1:43.91",
    },
    "100 Y Free": {
        "DII / Top DIII": "46.80",
        "Mid-Major DI / Ivy": "44.49",
        "Power 4 / Big Ten Recruit": "44.50",
        "Big Ten C-Final (Top 24)": "43.46",
        "Big Ten A-Final / NCAA": "42.33",
    },
    "50 Y Free": {
        "DII / Top DIII": "21.40",
        "Mid-Major DI / Ivy": "20.50",
        "Power 4 / Big Ten Recruit": "20.40",
        "Big Ten C-Final (Top 24)": "20.03",
        "Big Ten A-Final / NCAA": "19.27",
    },
    "100 Y Fly": {
        "DII / Top DIII": "50.80",
        "Mid-Major DI / Ivy": "48.49",
        "Power 4 / Big Ten Recruit": "48.20",
        "Big Ten C-Final (Top 24)": "46.72",
        "Big Ten A-Final / NCAA": "45.12",
    },
    "100 Y Back": {
        "DII / Top DIII": "51.50",
        "Mid-Major DI / Ivy": "49.10",
        "Power 4 / Big Ten Recruit": "48.60",
        "Big Ten C-Final (Top 24)": "46.80",
        "Big Ten A-Final / NCAA": "45.42",
    },
}

# ---------------------------------------------------------------------------
# Competition Cohorts: Club/NorCal, Big Ten '28, National '28, & PSU '28 Class
# ---------------------------------------------------------------------------
NORCAL_CLUB_PEERS: list[dict[str, str]] = [
    {"name": "Shareef Elaydi", "team": "Santa Clara (PC)", "100br": "53.12", "splits": "24.95 / 28.17", "slug": "shareef-elaydi"},
    {"name": "Isaac Carsel", "team": "Dart Swimming (SN)", "100br": "53.75", "splits": "25.05 / 28.70", "slug": "isaac-carsel"},
    {"name": "Andrew Pham", "team": "Sunnyvale (PC)", "100br": "53.81", "splits": "—", "slug": "andrew-pham"},
    {"name": "Jack Cameron", "team": "QuickSilver (PC - Clubmate)", "100br": "53.96", "splits": "25.26 / 28.70", "slug": "jack-cameron"},
    {"name": "Jordan Ragland", "team": "Life Time NorCal (PC)", "100br": "54.07", "splits": "25.18 / 28.89", "slug": "jordan-ragland"},
]

NATIONAL_2028_PEERS: list[dict[str, str]] = [
    {"name": "Wilson York", "commit": "Cal (Big Ten)", "100br": "53.35", "200br": "1:55.14", "200im": "1:46.19", "slug": "wilson-york"},
    {"name": "Adam Barlow", "commit": "Indiana (Big Ten)", "100br": "53.90", "200br": "2:00.80", "200im": "—", "slug": "adam-barlow"},
    {"name": "Jack Maddan", "commit": "Virginia", "100br": "54.06", "200br": "1:55.47", "200im": "1:47.37", "slug": "jack-maddan"},
    {"name": "Sebastian Huang", "commit": "Uncommitted", "100br": "54.70", "200br": "2:00.60", "200im": "1:49.60", "slug": "sebastian-huang"},
    {"name": "Noah Hardy", "commit": "Louisville", "100br": "54.70", "200br": "2:01.10", "200im": "1:50.70", "slug": "noah-hardy"},
    {"name": "Josiah Collins", "commit": "Indiana (Big Ten)", "100br": "54.94", "200br": "1:57.94", "200im": "1:47.77", "slug": "josiah-collins"},
    {"name": "Ethan Zhou", "commit": "Penn", "100br": "55.03", "200br": "1:57.97", "200im": "1:50.28", "slug": "ethan-zhou"},
    {"name": "Cullen Kahl", "commit": "Cal (Big Ten)", "100br": "55.17", "200br": "1:59.58", "200im": "1:47.78", "slug": "cullen-kahl"},
    {"name": "Charlie Russell", "commit": "Uncommitted", "100br": "55.30", "200br": "1:58.50", "200im": "1:49.30", "slug": "charlie-russell"},
    {"name": "Lucas Young", "commit": "Uncommitted", "100br": "55.40", "200br": "1:59.80", "200im": "—", "slug": "lucas-young"},
    {"name": "Luke Sullivan", "commit": "Georgia", "100br": "55.70", "200br": "—", "200im": "1:47.40", "slug": "luke-sullivan"},
    {"name": "Joshua Carmichael", "commit": "North Carolina", "100br": "56.40", "200br": "1:59.70", "200im": "1:49.50", "slug": "joshua-carmichael"},
]

PSU_2028_INCOMING_CLASS: list[dict[str, str]] = [
    {"name": "James Brandall", "specialty": "Breaststroke", "highlights": "55.92 100 Br / 2:05.48 200 Br / 29.20 LCM 50 Br (Sole 2028 Br commit)"},
    {"name": "Cesare Gagiola", "specialty": "Backstroke (Italy)", "highlights": "Projected top-2 PSU backstroker; Medley Relay partner"},
    {"name": "Adam Giersch", "specialty": "Distance Free (VA)", "highlights": "4:27.73 500 Free / 15:35.75 1650 Free"},
    {"name": "Zack Pecora", "specialty": "All-Around / Sprint", "highlights": "2028 Men's Verbal Commit"},
    {"name": "Isaac Waks", "specialty": "All-Around", "highlights": "2028 Men's Verbal Commit"},
    {"name": "Connor Minear", "specialty": "All-Around", "highlights": "2028 Men's Verbal Commit"},
    {"name": "Levente Varga", "specialty": "All-Around", "highlights": "2028 Men's Verbal Commit"},
]

PSU_FALL_2028_BREAST_ROOM: dict[str, list[dict[str, str]]] = {
    "100 Y Breast": [
        {"name": "Vicente Villanueva", "grad_year": "2029 (Sr. in '28-29)", "time": "52.64", "status": "Returning"},
        {"name": "Gabriel Campos", "grad_year": "2030 (Jr. in '28-29)", "time": "54.90", "status": "Returning"},
        {"name": "Artur Vilela Queiroz", "grad_year": "2029 (Sr. in '28-29)", "time": "55.80", "status": "Returning"},
        {"name": "Toni Slavica", "grad_year": "2027 (Graduates '27)", "time": "55.45", "status": "Graduates Before '28"},
        {"name": "Alex Karahalis", "grad_year": "2027 (Graduates '27)", "time": "57.30", "status": "Graduates Before '28"},
    ],
    "200 Y Breast": [
        {"name": "Vicente Villanueva", "grad_year": "2029 (Sr. in '28-29)", "time": "1:54.69", "status": "Returning"},
        {"name": "Gabriel Campos", "grad_year": "2030 (Jr. in '28-29)", "time": "2:01.20", "status": "Returning"},
        {"name": "Artur Vilela Queiroz", "grad_year": "2029 (Sr. in '28-29)", "time": "2:02.10", "status": "Returning"},
        {"name": "Alex Karahalis", "grad_year": "2027 (Graduates '27)", "time": "2:00.03", "status": "Graduates Before '28"},
    ],
}

NCAA_DI_B_CUTS: dict[str, str] = {
    "100 Y Breast": "53.43",
    "200 Y Breast": "1:57.95",
    "100 Y Free": "43.46",
    "200 Y IM": "1:46.16",
    "100 Y Fly": "47.19",
    "100 Y Back": "47.47",
}

# ---------------------------------------------------------------------------
# Reference Standards (Bottom Section: Motivational, Junior, National, Int'l)
# ---------------------------------------------------------------------------
MOTIVATIONAL_15_16: dict[str, dict[str, str]] = {
    "50 Y Breast": {"AAAA": "26.69", "AAA": "27.99", "AA": "29.19", "A": "30.49"},
    "100 Y Breast": {"AAAA": "57.79", "AAA": "1:00.49", "AA": "1:03.29", "A": "1:05.99"},
    "200 Y Breast": {"AAAA": "2:06.19", "AAA": "2:12.19", "AA": "2:18.19", "A": "2:24.19"},
    "50 L Breast": {"AAAA": "30.59", "AAA": "31.99", "AA": "33.49", "A": "34.89"},
    "100 L Breast": {"AAAA": "1:06.49", "AAA": "1:09.69", "AA": "1:12.79", "A": "1:15.99"},
    "200 L Breast": {"AAAA": "2:25.19", "AAA": "2:32.09", "AA": "2:38.99", "A": "2:45.89"},
    "50 Y Free": {"AAAA": "21.19", "AAA": "22.19", "AA": "23.19", "A": "24.19"},
    "100 Y Free": {"AAAA": "46.29", "AAA": "48.49", "AA": "50.69", "A": "52.89"},
    "200 Y Free": {"AAAA": "1:41.29", "AAA": "1:46.09", "AA": "1:50.89", "A": "1:55.69"},
    "500 Y Free": {"AAAA": "4:34.99", "AAA": "4:48.09", "AA": "5:01.19", "A": "5:14.29"},
    "200 Y IM": {"AAAA": "1:53.09", "AAA": "1:58.49", "AA": "2:03.89", "A": "2:09.19"},
    "400 Y IM": {"AAAA": "4:02.19", "AAA": "4:13.69", "AA": "4:25.29", "A": "4:36.79"},
    "100 Y Fly": {"AAAA": "50.49", "AAA": "52.89", "AA": "55.29", "A": "57.69"},
    "100 Y Back": {"AAAA": "51.09", "AAA": "53.49", "AA": "55.99", "A": "58.39"},
}

NATIONAL_STANDARDS: dict[str, dict[str, str]] = {
    "50 Y Breast": {"Futures (SCY)": "26.29", "Summer Juniors (SCY)": "25.29"},
    "100 Y Breast": {
        "Sectionals (SCY)": "59.89",
        "Futures (SCY)": "57.99",
        "Winter Juniors (SCY)": "55.49",
        "Summer Juniors (SCY)": "54.79",
        "U.S. Open (SCY)": "53.79",
        "Toyota Nationals (SCY)": "52.89",
    },
    "200 Y Breast": {
        "Sectionals (SCY)": "2:11.69",
        "Futures (SCY)": "2:07.99",
        "Winter Juniors (SCY)": "2:01.59",
        "Summer Juniors (SCY)": "1:59.69",
        "U.S. Open (SCY)": "1:57.49",
        "Toyota Nationals (SCY)": "1:55.49",
    },
    "50 L Breast": {
        "Futures (LCM)": "30.89",
        "Summer Juniors (LCM)": "29.59",
        "U.S. Open (LCM)": "28.79",
        "Toyota Nationals (LCM)": "28.19",
    },
    "100 L Breast": {
        "Sectionals (LCM)": "1:09.89",
        "Futures (LCM)": "1:08.19",
        "Winter Juniors (LCM)": "1:05.89",
        "Summer Juniors (LCM)": "1:04.79",
        "U.S. Open (LCM)": "1:03.29",
        "Toyota Nationals (LCM)": "1:02.19",
    },
    "200 L Breast": {
        "Sectionals (LCM)": "2:33.49",
        "Futures (LCM)": "2:29.09",
        "Winter Juniors (LCM)": "2:24.09",
        "Summer Juniors (LCM)": "2:22.39",
        "U.S. Open (LCM)": "2:18.69",
        "Toyota Nationals (LCM)": "2:16.49",
    },
    "50 Y Free": {"Sectionals (SCY)": "21.69", "Futures (SCY)": "21.19", "Winter Juniors (SCY)": "20.49"},
    "100 Y Free": {"Sectionals (SCY)": "47.39", "Futures (SCY)": "46.39", "Winter Juniors (SCY)": "44.89"},
    "200 Y Free": {"Sectionals (SCY)": "1:43.49", "Futures (SCY)": "1:40.99", "Winter Juniors (SCY)": "1:38.29"},
    "200 Y IM": {"Sectionals (SCY)": "1:56.89", "Futures (SCY)": "1:53.89", "Winter Juniors (SCY)": "1:49.99"},
    "400 Y IM": {"Sectionals (SCY)": "4:10.49", "Futures (SCY)": "4:03.49", "Winter Juniors (SCY)": "3:55.19"},
    "100 Y Fly": {"Sectionals (SCY)": "51.89", "Futures (SCY)": "50.49", "Winter Juniors (SCY)": "48.89"},
    "100 Y Back": {"Sectionals (SCY)": "52.69", "Futures (SCY)": "51.19", "Winter Juniors (SCY)": "49.39"},
}

WORLD_AQUATICS_LCM_BASE: dict[str, float] = {
    "50 L Free": 20.91,
    "100 L Free": 46.40,
    "200 L Free": 102.00,
    "50 L Back": 23.55,
    "100 L Back": 51.60,
    "50 L Breast": 25.95,
    "100 L Breast": 56.88,
    "200 L Breast": 125.48,
    "50 L Fly": 22.27,
    "100 L Fly": 49.45,
    "200 L IM": 114.00,
}

# 2028 U.S. Olympic Team Trials (LCM) + World Junior & World Aquatics Standards
INTERNATIONAL_STANDARDS: dict[str, dict[str, str]] = {
    "50 L Breast": {
        "2028 U.S. Olympic Trials": "28.09",
        "World Junior Champs Est.": "28.35",
        "World Aquatics 'B' Cut": "28.05",
    },
    "100 L Breast": {
        "2028 U.S. Olympic Trials": "1:01.89",
        "World Junior Champs Est.": "1:01.85",
        "World Aquatics 'B' Cut": "1:01.56",
    },
    "200 L Breast": {
        "2028 U.S. Olympic Trials": "2:15.39",
        "World Junior Champs Est.": "2:14.90",
        "World Aquatics 'B' Cut": "2:14.06",
    },
    "50 L Fly": {
        "2028 U.S. Olympic Trials": "23.99",
    },
    "100 L Free": {
        "2028 U.S. Olympic Trials": "49.79",
        "World Junior Champs Est.": "50.40",
        "World Aquatics 'B' Cut": "50.03",
    },
    "200 L IM": {
        "2028 U.S. Olympic Trials": "2:02.59",
        "World Junior Champs Est.": "2:03.40",
        "World Aquatics 'B' Cut": "2:02.63",
    },
}


# ---------------------------------------------------------------------------
# Time Parsing, Power Index Engine & Analytics Helpers
# ---------------------------------------------------------------------------
def time_to_seconds(time_str: str) -> float | None:
    if not time_str:
        return None
    cleaned = re.sub(r"[^\d:.]", "", time_str.strip())
    if not cleaned:
        return None
    parts = cleaned.split(":")
    try:
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        return float(parts[0])
    except ValueError:
        return None


def get_canonical_event(event_name: str) -> str:
    """Normalize '100 Y Breast' / '100 L Breast' -> '100 Breast' for Swimcloud deduplication."""
    return re.sub(r"\s+[YLS]\s+", " ", event_name.strip(), flags=re.I)


def calc_swimcloud_event_points(event_name: str, time_sec: float | None) -> float | None:
    """Compute Swimcloud Class of 2028 event points (1.00 = NCAA base, capped at 100.00)."""
    if time_sec is None or time_sec <= 0 or event_name not in SWIMCLOUD_2028_BASE_SECONDS:
        return None
    base = SWIMCLOUD_2028_BASE_SECONDS[event_name]
    raw = (((time_sec / base) ** 3) - 1.0) * 100.0 + 1.0
    return round(min(100.0, max(1.0, raw)), 2)


def calculate_composite_power_index(pbs: dict[str, dict[str, str]]) -> dict[str, Any]:
    """
    Reproduce Swimcloud's Class of 2026+ composite Power Index:
    - Deduplicates identical distances across SCY/SCM/LCM (keeps lowest point score)
    - Weights top 4 distinct events: #1 (100%), #2 (100%), #3 (25%), #4 (2%) / 2.27
    """
    best_by_canonical: dict[str, dict[str, Any]] = {}
    all_scored: list[dict[str, Any]] = []

    for ev, info in pbs.items():
        t_sec = time_to_seconds(info.get("time", ""))
        pts = calc_swimcloud_event_points(ev, t_sec)
        if pts is None:
            continue
        canon = info.get("canonical") or get_canonical_event(ev)
        entry = {
            "event": ev,
            "canonical": canon,
            "time": info["time"],
            "time_sec": t_sec,
            "points": pts,
        }
        all_scored.append(entry)
        if canon not in best_by_canonical or pts < best_by_canonical[canon]["points"]:
            best_by_canonical[canon] = entry

    ranked_distinct = sorted(best_by_canonical.values(), key=lambda x: x["points"])
    all_scored.sort(key=lambda x: x["points"])

    weights = [1.00, 1.00, 0.25, 0.02]
    total_weight = sum(weights)
    weighted_sum = 0.0
    slots = []

    for idx, w in enumerate(weights):
        if idx < len(ranked_distinct):
            item = ranked_distinct[idx]
            slots.append(
                {
                    "slot": idx + 1,
                    "event": item["event"],
                    "time": item["time"],
                    "points": item["points"],
                    "weight_pct": int(w * 100),
                }
            )
            weighted_sum += item["points"] * w
        else:
            slots.append(
                {
                    "slot": idx + 1,
                    "event": "Unfilled Slot",
                    "time": "—",
                    "points": 100.00,
                    "weight_pct": int(w * 100),
                }
            )
            weighted_sum += 100.00 * w

    composite = round(weighted_sum / total_weight, 2)
    return {
        "composite": composite,
        "slots": slots,
        "all_scored": all_scored,
        "best_by_canonical": best_by_canonical,
    }


def calculate_aqua_points(event: str, time_sec: float | None) -> int | None:
    if time_sec is None or time_sec <= 0 or event not in WORLD_AQUATICS_LCM_BASE:
        return None
    base = WORLD_AQUATICS_LCM_BASE[event]
    return math.floor(1000.0 * ((base / time_sec) ** 3))


def format_delta(diff_seconds: float) -> str:
    if diff_seconds <= 0:
        return f"<span style='color:#15803d;font-weight:600;'>QUALIFIED ({diff_seconds:+.2f}s)</span>"
    return f"<span style='color:#b45309;font-weight:600;'>+{diff_seconds:.2f}s</span>"


def detect_stroke(event_name: str) -> str:
    upper = event_name.upper()
    if "BREAST" in upper:
        return "Breaststroke"
    if "FREE" in upper:
        return "Freestyle"
    if "IM" in upper:
        return "IM"
    if "FLY" in upper:
        return "Butterfly"
    if "BACK" in upper:
        return "Backstroke"
    return "Other"


def evaluate_recruiting_tier(event: str, pb_sec: float | None) -> str:
    if pb_sec is None or event not in RECRUITING_STANDARDS:
        return "—"
    tiers = RECRUITING_STANDARDS[event]
    ordered_tiers = [
        ("Big Ten A-Final / NCAA", "#7e22ce", "Big Ten A-Final / NCAA"),
        ("Big Ten C-Final (Top 24)", "#15803d", "Big Ten Scorer (Top 24)"),
        ("Power 4 / Big Ten Recruit", "#1d4ed8", "Power 4 / Big Ten Recruit"),
        ("Mid-Major DI / Ivy", "#0284c7", "Mid-Major DI / Ivy"),
        ("DII / Top DIII", "#475569", "DII / Top DIII"),
    ]
    for key, color, label in ordered_tiers:
        cut_s = time_to_seconds(tiers[key])
        if cut_s is not None and pb_sec <= cut_s:
            return (
                f"<span style='background:{color};color:#fff;padding:2px 7px;"
                f"border-radius:4px;font-size:11px;font-weight:700;white-space:nowrap;'>{label}</span>"
            )
    d2_s = time_to_seconds(tiers["DII / Top DIII"])
    if d2_s is not None:
        return f"<span style='color:#6b7280;font-size:12px;'>+{pb_sec - d2_s:.2f}s to DII/DIII</span>"
    return "—"


# ---------------------------------------------------------------------------
# Live News Scrapers (Strictly Boys / Men's Swimming Only)
# ---------------------------------------------------------------------------
def is_boys_or_mens_article(title: str, summary: str, categories: list[str] | None = None) -> bool:
    cats_lower = [c.strip().lower() for c in (categories or [])]
    text_lower = f" {title} {summary} ".lower()

    has_female_cat = any(c in {"girls", "women", "women's swimming", "girls recruiting"} for c in cats_lower)
    has_male_cat = any(c in {"boys", "men", "men's swimming", "boys recruiting"} for c in cats_lower)

    if has_female_cat and not has_male_cat:
        return False

    female_markers = [
        "girls",
        "girl ",
        "women",
        "woman ",
        "female",
        " she ",
        " her ",
        "hers ",
        "lady lions",
        "penn state women",
    ]
    if any(marker in text_lower for marker in female_markers) and not has_male_cat:
        return False

    male_markers = [
        "boys",
        "boy ",
        "men's",
        "mens",
        " men ",
        " he ",
        " his ",
        "him ",
        "brandall",
        "penn state men",
        "nittany lion men",
    ]
    return has_male_cat or any(marker in text_lower for marker in male_markers)


def fetch_rss_items(feed_url: str, max_items: int = 35) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    req = urllib.request.Request(
        feed_url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; SwimReportBot/1.0)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            xml_bytes = resp.read()
        root = ET.fromstring(xml_bytes)
        for item in root.findall(".//item")[:max_items]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub_date = (item.findtext("pubDate") or "").strip()
            desc_raw = item.findtext("description") or ""
            desc_clean = BeautifulSoup(desc_raw, "lxml").get_text(" ", strip=True)
            categories = [(c.text or "").strip() for c in item.findall("category") if c.text]
            short_date = pub_date[:16] if pub_date else ""

            if title and link and is_boys_or_mens_article(title, desc_clean, categories):
                items.append(
                    {
                        "title": title,
                        "link": link,
                        "date": short_date,
                        "summary": desc_clean[:180] + ("..." if len(desc_clean) > 180 else ""),
                    }
                )
    except Exception as exc:
        print(f"[WARN] RSS fetch failed for {feed_url}: {exc}")
    return items


def gather_competition_news() -> list[dict[str, str]]:
    boys_items = fetch_rss_items(SWIMSWAM_RECRUITING_RSS, max_items=45)
    keywords = [
        "brandall",
        "2028",
        "breast",
        "penn state",
        "quicksilver",
        "pacific",
        "california",
        "cif",
        "junior nationals",
        "olympic trials",
        "york",
        "maddan",
        "barlow",
        "collins",
        "zhou",
        "kahl",
        "russell",
        "huang",
        "sullivan",
        "elaydi",
    ]
    matched = [
        it
        for it in boys_items
        if any(kw in f"{it['title']} {it['summary']}".lower() for kw in keywords)
    ]
    return matched[:5] if matched else boys_items[:4]


def gather_penn_state_news() -> list[dict[str, str]]:
    psu_items = fetch_rss_items(SWIMSWAM_PSU_RSS, max_items=15)

    req = urllib.request.Request(
        PSU_NEWS_URL,
        headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            soup = BeautifulSoup(resp.read().decode("utf-8", errors="ignore"), "lxml")
        seen_titles = {it["title"].lower() for it in psu_items}
        for a in soup.select("a[href*='/sports/mens-swimming-and-diving/news/']"):
            title = a.get_text(" ", strip=True)
            href = a.get("href", "")
            if (
                len(title) > 18
                and title.lower() not in seen_titles
                and is_boys_or_mens_article(title, "Penn State Men's Swimming", ["Men"])
            ):
                full_url = href if href.startswith("http") else f"https://gopsusports.com{href}"
                psu_items.append(
                    {
                        "title": title,
                        "link": full_url,
                        "date": "GoPSUsports",
                        "summary": "Official Penn State Men's Swimming & Diving release.",
                    }
                )
                seen_titles.add(title.lower())
                if len(psu_items) >= 6:
                    break
    except Exception as exc:
        print(f"[WARN] GoPSUsports news scrape skipped: {exc}")

    return psu_items[:5]


# ---------------------------------------------------------------------------
# Swim Times, Rival Watchlist & Live Leaderboard Scraper (Playwright)
# ---------------------------------------------------------------------------
def parse_swimmer_profile_page(page: Any, url: str) -> tuple[dict[str, dict[str, str]], list[str]]:
    scraped_times: dict[str, dict[str, str]] = {}
    recent_meets: list[str] = []
    try:
        page.goto(url, wait_until="networkidle", timeout=25000)
        page.wait_for_timeout(1500)
        soup = BeautifulSoup(page.content(), "lxml")
        for row in soup.select("table tr"):
            cells = [c.get_text(" ", strip=True) for c in row.find_all(["td", "th"])]
            if len(cells) >= 2:
                event_raw = cells[0]
                time_raw = cells[1]
                if re.match(r"^\d+\s+[YLS]\s+(Free|Back|Breast|Fly|IM)$", event_raw, re.I):
                    if time_to_seconds(time_raw) is not None:
                        course = "LCM" if " L " in f" {event_raw.upper()} " else "SCY"
                        scraped_times[event_raw] = {
                            "time": time_raw,
                            "course": course,
                            "stroke": detect_stroke(event_raw),
                            "canonical": get_canonical_event(event_raw),
                            "meet": cells[2] if len(cells) > 2 else "",
                            "date": cells[3] if len(cells) > 3 else "",
                        }
                        if len(cells) > 2 and cells[2]:
                            recent_meets.append(f"{cells[2]} ({cells[3] if len(cells) > 3 else 'Recent'})")
    except Exception as exc:
        print(f"[WARN] Profile scrape skipped for {url}: {exc}")
    return scraped_times, list(dict.fromkeys(recent_meets))[:5]


def scrape_all_competitive_data() -> dict[str, Any]:
    james_times: dict[str, dict[str, str]] = {}
    recent_meets: list[str] = []
    live_top_15_16: list[dict[str, str]] = []
    rival_pbs: dict[str, dict[str, str]] = {}

    priority_rivals = [
        ("Shareef Elaydi (Santa Clara)", "shareef-elaydi"),
        ("Jack Cameron (QuickSilver)", "jack-cameron"),
        ("Wilson York (Cal '28)", "wilson-york"),
        ("Adam Barlow (Indiana '28)", "adam-barlow"),
        ("Josiah Collins (Indiana '28)", "josiah-collins"),
        ("Ethan Zhou (Penn '28)", "ethan-zhou"),
        ("Cullen Kahl (Cal '28)", "cullen-kahl"),
    ]

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
            )
        )
        page = context.new_page()

        # 1. James Brandall profile
        james_times, recent_meets = parse_swimmer_profile_page(page, SWIMSTANDARDS_URL)

        # 2. Live USA Boys 15-16 100 Y Breast Top Leaderboard
        try:
            page.goto(SCOREMEUP_15_16_100BR, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(1500)
            soup = BeautifulSoup(page.content(), "lxml")
            for row in soup.select("table tr"):
                cells = [c.get_text(" ", strip=True) for c in row.find_all(["td", "th"])]
                if len(cells) >= 6 and cells[0].isdigit() and time_to_seconds(cells[2]) is not None:
                    live_top_15_16.append(
                        {
                            "rank": cells[0],
                            "name": cells[1],
                            "time": cells[2],
                            "age": cells[3],
                            "team": cells[5],
                            "date": cells[6] if len(cells) > 6 else "",
                        }
                    )
                    if len(live_top_15_16) >= 12:
                        break
        except Exception as exc:
            print(f"[WARN] Live 15-16 leaderboard scrape skipped: {exc}")

        # 3. Priority Rival Watchlist
        for label, slug in priority_rivals:
            r_times, _ = parse_swimmer_profile_page(page, f"https://swimstandards.com/swimmer/{slug}")
            if r_times:
                rival_pbs[label] = {
                    ev: info["time"]
                    for ev, info in r_times.items()
                    if ev in {"100 Y Breast", "200 Y Breast", "200 Y IM"}
                }

        browser.close()

    return {
        "james_times": james_times,
        "recent_meets": recent_meets,
        "live_top_15_16": live_top_15_16,
        "rival_pbs": rival_pbs,
    }


# ---------------------------------------------------------------------------
# History & Delta Engine
# ---------------------------------------------------------------------------
def load_history() -> dict[str, Any]:
    if HISTORY_FILE.exists():
        return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
    return {"runs": []}


def save_history(history: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    HISTORY_FILE.write_text(json.dumps(history, indent=2), encoding="utf-8")


def merge_with_baseline(scraped: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    merged = {k: dict(v) for k, v in BASELINE_PBS.items()}
    for event, info in scraped.items():
        current_sec = time_to_seconds(info["time"])
        base_sec = time_to_seconds(merged.get(event, {}).get("time", ""))
        if current_sec is not None and (base_sec is None or current_sec <= base_sec):
            merged[event] = info
    return merged


# ---------------------------------------------------------------------------
# HTML Report Builder
# ---------------------------------------------------------------------------
def get_motivational_badge(event: str, pb_sec: float | None) -> str:
    if pb_sec is None or event not in MOTIVATIONAL_15_16:
        return "—"
    cuts = MOTIVATIONAL_15_16[event]
    for tier in ["AAAA", "AAA", "AA", "A"]:
        cut_sec = time_to_seconds(cuts[tier])
        if cut_sec is not None and pb_sec <= cut_sec:
            color = "#15803d" if tier == "AAAA" else "#0369a1"
            return f"<span style='background:{color};color:#fff;padding:2px 6px;border-radius:4px;font-size:11px;font-weight:700;'>{tier}</span>"
    a_sec = time_to_seconds(cuts["A"])
    if a_sec is not None:
        return f"<span style='color:#6b7280;font-size:12px;'>+{pb_sec - a_sec:.2f}s to A</span>"
    return "—"


def render_news_list(items: list[dict[str, str]], empty_msg: str) -> str:
    if not items:
        return f"<p style='font-size:13px;color:#6b7280;'>{empty_msg}</p>"
    lis = []
    for it in items:
        lis.append(
            f"""
            <li style="margin-bottom:8px;">
              <a href="{it['link']}" style="color:#0369a1;font-weight:600;text-decoration:none;">{it['title']}</a>
              <span style="font-size:11px;color:#6b7280;"> ({it['date']})</span>
              <div style="font-size:12px;color:#374151;margin-top:2px;">{it['summary']}</div>
            </li>
            """
        )
    return f"<ul style='font-size:13px;line-height:1.5;padding-left:18px;margin:8px 0;'>{''.join(lis)}</ul>"


def build_html_report(
    current_pbs: dict[str, dict[str, str]],
    previous_pbs: dict[str, dict[str, str]],
    current_rivals: dict[str, dict[str, str]],
    previous_rivals: dict[str, dict[str, str]],
    live_top_15_16: list[dict[str, str]],
    recent_meets: list[str],
    comp_news: list[dict[str, str]],
    psu_news: list[dict[str, str]],
    previous_pi: float | None,
) -> tuple[str, float]:
    today = date.today()
    report_date = datetime.now(timezone.utc).strftime("%A, %b %d, %Y")

    # Calculate Swimcloud Power Index & What-If Projections
    pi_data = calculate_composite_power_index(current_pbs)
    current_pi = pi_data["composite"]
    pi_delta_str = ""
    if previous_pi is not None and abs(current_pi - previous_pi) >= 0.01:
        diff = current_pi - previous_pi
        color = "#15803d" if diff < 0 else "#b45309"
        pi_delta_str = f" <span style='color:{color};font-weight:700;'>({diff:+.2f} vs last week)</span>"

    sim_pbs = {k: dict(v) for k, v in current_pbs.items()}
    sim_pbs["100 Y Breast"]["time"] = "55.00"
    sim_pbs["200 Y Breast"]["time"] = "2:02.50"
    sim_pi = calculate_composite_power_index(sim_pbs)["composite"]

    # Weekly Drops (James + Tracked Rivals)
    weekly_drops = []
    for event, info in current_pbs.items():
        curr_s = time_to_seconds(info["time"])
        prev_s = time_to_seconds(previous_pbs.get(event, {}).get("time", ""))
        if curr_s is not None and prev_s is not None and curr_s < prev_s:
            weekly_drops.append(
                f"<strong>James &mdash; {event}:</strong> Dropped {prev_s - curr_s:.2f}s "
                f"({previous_pbs[event]['time']} &rarr; <strong>{info['time']}</strong>)"
            )

    rival_alerts = []
    for rival_name, events in current_rivals.items():
        prev_ev_map = previous_rivals.get(rival_name, {})
        for ev, new_t in events.items():
            old_t = prev_ev_map.get(ev)
            new_s = time_to_seconds(new_t)
            old_s = time_to_seconds(old_t) if old_t else None
            if new_s is not None and old_s is not None and new_s < old_s:
                rival_alerts.append(
                    f"<strong>Rival Drop &mdash; {rival_name} ({ev}):</strong> {old_t} &rarr; <strong>{new_t}</strong> (-{old_s - new_s:.2f}s)"
                )

    # Core Analytics Metrics (used in both At-a-Glance and Section 4)
    pb_100y_str = current_pbs.get("100 Y Breast", {}).get("time", "55.92")
    pb_200y_str = current_pbs.get("200 Y Breast", {}).get("time", "2:05.48")
    pb_50l_str = current_pbs.get("50 L Breast", {}).get("time", "29.20")
    b100_sec = time_to_seconds(pb_100y_str)
    b200_sec = time_to_seconds(pb_200y_str)
    b50l_sec = time_to_seconds(pb_50l_str)

    pts_50y = calc_swimcloud_event_points("50 Y Breast", time_to_seconds(current_pbs["50 Y Breast"]["time"])) or 0.0
    pts_50l = calc_swimcloud_event_points("50 L Breast", b50l_sec) or 0.0
    pts_100y = calc_swimcloud_event_points("100 Y Breast", b100_sec) or 0.0
    pts_100l = calc_swimcloud_event_points("100 L Breast", time_to_seconds(current_pbs["100 L Breast"]["time"])) or 0.0

    if b100_sec and b200_sec:
        pace_ratio = b200_sec / b100_sec
        target_200_at_220 = b100_sec * 2.20
        mins = int(target_200_at_220 // 60)
        secs = target_200_at_220 % 60
        target_200_str = f"{mins}:{secs:05.2f}"
        ratio_insight = (
            f"<strong>200-to-100 Breast Pace Ratio:</strong> <code>{pace_ratio:.3f}x</code> "
            f"(Current: {pb_200y_str} vs. {pb_100y_str}). "
            f"Big Ten scoring breaststrokers average <code>2.18x–2.21x</code>—at James's current 100 speed, "
            f"a <code>2.20x</code> ratio projects to <strong>{target_200_str}</strong> in the 200 Breast."
        )
    else:
        pace_ratio = 0.0
        target_200_str = "2:03.02"
        ratio_insight = "<strong>200-to-100 Breast Pace Ratio:</strong> Pending updated 100/200 SCY marks."

    # Dynamic At-a-Glance Snapshot Values
    returning_100 = [s for s in PSU_FALL_2028_BREAST_ROOM["100 Y Breast"] if s["status"] == "Returning"]
    psu_100_rank = (
        sum(
            1
            for s in returning_100
            if time_to_seconds(s["time"]) is not None and b100_sec is not None and time_to_seconds(s["time"]) < b100_sec
        )
        + 1
    )
    gap_b10_recruit = max(0.0, (b100_sec or 55.92) - 55.60)
    gap_winter_jr = max(0.0, (b100_sec or 55.92) - 55.49)
    gap_trials_50br = max(0.0, (b50l_sec or 29.20) - 28.09)

    upcoming_meets = [m for m in KEY_CHAMPIONSHIP_MEETS if (m["date"] - today).days >= 0]
    if upcoming_meets:
        next_meet = upcoming_meets[0]
        next_days = (next_meet["date"] - today).days
        next_wks = next_days // 7
        next_meet_title = next_meet["name"].replace(" Championships (LCM)", "").replace(" Championships (SCY)", "")
        next_meet_sub = f"<strong>{next_wks} wks</strong> ({next_meet['date'].strftime('%b %d, %Y')})"
    else:
        next_meet_title = "2027–28 Season"
        next_meet_sub = "Schedule Pending"

    if weekly_drops or rival_alerts:
        pulse_movement = " ".join(weekly_drops + rival_alerts)
    else:
        pulse_movement = "No new PBs posted for James or the 7 tracked rivals in the past 7 days."

    # 1. Radar Lists
    drops_html = (
        "".join(f"<li>{d}</li>" for d in weekly_drops)
        if weekly_drops
        else "<li>No new personal bests posted for James in the last 7 days.</li>"
    )
    rival_alerts_html = "".join(f"<li style='color:#b45309;'>{r}</li>" for r in rival_alerts)
    meets_line = (
        f"<li><strong>Latest Logged Meets on Profile:</strong> {', '.join(recent_meets[:3])}</li>"
        if recent_meets
        else ""
    )

    # 2. Swimcloud Power Index & SCY-vs-LCM Turn Diagnostic Section
    slot_cards = "".join(
        f"""
        <td style="padding:8px 10px;border:1px solid #cbd5e1;background:#f8fafc;width:25%;vertical-align:top;">
          <div style="font-size:11px;color:#475569;font-weight:700;">SLOT #{s['slot']} ({s['weight_pct']}% WEIGHT)</div>
          <div style="font-size:14px;font-weight:700;color:#0f172a;margin:3px 0;">{s['event']}</div>
          <div style="font-size:12px;font-family:monospace;color:#1e3a8a;">{s['time']} &rarr; <strong>{s['points']:.2f} pts</strong></div>
        </td>
        """
        for s in pi_data["slots"]
    )

    top_pi_rows = "".join(
        f"""
        <tr>
          <td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;font-weight:600;">{item['event']}</td>
          <td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;font-family:monospace;">{item['time']}</td>
          <td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;font-weight:700;color:#1d4ed8;">{item['points']:.2f}</td>
          <td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;font-size:12px;color:#4b5563;">
            {'Active in Composite Score' if any(s['event'] == item['event'] for s in pi_data['slots']) else 'Deduplicated / Reserve Event'}
          </td>
        </tr>
        """
        for item in pi_data["all_scored"][:10]
    )

    # 3. Penn State News + Fall 2028 Roster & Recruiting Class
    psu_rows = []
    for event, swimmers in PSU_FALL_2028_BREAST_ROOM.items():
        james_str = current_pbs.get(event, {}).get("time", "N/A")
        james_sec = time_to_seconds(james_str)
        returning = [s for s in swimmers if s["status"] == "Returning"]
        graduating = [s for s in swimmers if s["status"] != "Returning"]

        faster_returning = sum(
            1 for s in returning if time_to_seconds(s["time"]) is not None and james_sec is not None and time_to_seconds(s["time"]) < james_sec
        )
        proj_fall_2028_rank = faster_returning + 1

        ret_str = ", ".join(f"{s['name']} ({s['time']}, {s['grad_year']})" for s in returning)
        grad_str = ", ".join(f"{s['name']} ({s['time']})" for s in graduating)
        ncaa_b = NCAA_DI_B_CUTS.get(event, "—")
        ncaa_b_s = time_to_seconds(ncaa_b)
        b_gap = format_delta(james_sec - ncaa_b_s) if (james_sec and ncaa_b_s) else "—"

        psu_rows.append(
            f"""
            <tr>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;font-weight:600;">{event}</td>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;font-family:monospace;"><strong>{james_str}</strong></td>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;"><strong>#{proj_fall_2028_rank}</strong> in Fall '28 Room</td>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;font-size:12px;">{ncaa_b} ({b_gap})</td>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;font-size:11px;color:#374151;">
                <div><strong>2028-29 Returners:</strong> {ret_str}</div>
                <div style="color:#6b7280;margin-top:2px;"><em>Graduating Spring '27: {grad_str}</em></div>
              </td>
            </tr>
            """
        )

    psu_2028_class_rows = "".join(
        f"""
        <tr>
          <td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;font-weight:600;">{m['name']}</td>
          <td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;font-size:12px;">{m['specialty']}</td>
          <td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;font-size:12px;color:#374151;">{m['highlights']}</td>
        </tr>
        """
        for m in PSU_2028_INCOMING_CLASS
    )

    # 4. 2027–2028 Meet & Trials Countdowns
    countdown_rows = []
    for meet in KEY_CHAMPIONSHIP_MEETS:
        days_left = (meet["date"] - today).days
        if days_left < 0:
            continue
        weeks_left = days_left // 7
        is_trials = "Olympic" in meet["name"]
        row_bg = "background:#eff6ff;" if is_trials else ""
        countdown_rows.append(
            f"""
            <tr style="{row_bg}">
              <td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;font-weight:600;">{meet['name']}</td>
              <td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;font-size:12px;">{meet['date'].strftime('%b %d, %Y')} ({meet['location']})</td>
              <td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;font-weight:700;color:#0369a1;">{weeks_left} wks ({days_left}d)</td>
              <td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;font-size:12px;color:#374151;">{meet['notes']}</td>
            </tr>
            """
        )

    # 5. College Recruiting & Big Ten Scoring Standards
    recruiting_rows = []
    for ev, tiers in RECRUITING_STANDARDS.items():
        pb_str = current_pbs.get(ev, {}).get("time", "—")
        pb_sec = time_to_seconds(pb_str)
        tier_badge = evaluate_recruiting_tier(ev, pb_sec)

        p4_str = tiers["Power 4 / Big Ten Recruit"]
        p4_sec = time_to_seconds(p4_str)
        p4_gap = format_delta(pb_sec - p4_sec) if (pb_sec and p4_sec) else "—"

        b10_c_str = tiers["Big Ten C-Final (Top 24)"]
        b10_c_sec = time_to_seconds(b10_c_str)
        b10_c_gap = format_delta(pb_sec - b10_c_sec) if (pb_sec and b10_c_sec) else "—"

        recruiting_rows.append(
            f"""
            <tr>
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;font-weight:600;">{ev}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;font-family:monospace;"><strong>{pb_str}</strong></td>
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;">{tier_badge}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;font-size:12px;">{tiers['Mid-Major DI / Ivy']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;font-size:12px;"><strong>{p4_str}</strong> ({p4_gap})</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;font-size:12px;"><strong>{b10_c_str}</strong> ({b10_c_gap})</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;font-size:12px;color:#4b5563;">{tiers['Big Ten A-Final / NCAA']}</td>
            </tr>
            """
        )

    # 6. Competition Breakdown: NorCal/Club Peers + National '28 Cohort + Live 15-16 Top 10 + Olympic Trials/Int'l
    james_100br_s = b100_sec or 55.92
    norcal_rows = []
    for peer in NORCAL_CLUB_PEERS:
        p_sec = time_to_seconds(peer["100br"]) or 0.0
        gap = james_100br_s - p_sec
        norcal_rows.append(
            f"""
            <tr>
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;font-weight:600;">{peer['name']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;font-size:12px;">{peer['team']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;font-family:monospace;">{peer['100br']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;font-size:12px;color:#4b5563;">{peer['splits']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;font-size:12px;color:#b45309;">+{gap:.2f}s ahead of James</td>
            </tr>
            """
        )

    nat28_rows = []
    for peer in NATIONAL_2028_PEERS:
        live_map = next((v for k, v in current_rivals.items() if peer["name"].lower() in k.lower()), {})
        t100 = live_map.get("100 Y Breast", peer["100br"])
        t200 = live_map.get("200 Y Breast", peer["200br"])
        t200im = live_map.get("200 Y IM", peer["200im"])
        is_big_ten = "Big Ten" in peer["commit"]
        row_bg = "background:#fefce8;" if is_big_ten else ""
        nat28_rows.append(
            f"""
            <tr style="{row_bg}">
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;font-weight:600;">{peer['name']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;font-size:12px;">{peer['commit']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;font-family:monospace;">{t100}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;font-family:monospace;">{t200}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e5e7eb;font-family:monospace;">{t200im}</td>
            </tr>
            """
        )

    live_1516_html = ""
    if live_top_15_16:
        top_items = "".join(
            f"<tr><td style='padding:5px 8px;border-bottom:1px solid #e5e7eb;'>#{r['rank']}</td>"
            f"<td style='padding:5px 8px;border-bottom:1px solid #e5e7eb;font-weight:600;'>{r['name']}</td>"
            f"<td style='padding:5px 8px;border-bottom:1px solid #e5e7eb;font-family:monospace;'>{r['time']}</td>"
            f"<td style='padding:5px 8px;border-bottom:1px solid #e5e7eb;font-size:12px;'>{r['team']} ({r['date']})</td></tr>"
            for r in live_top_15_16[:10]
        )
        live_1516_html = f"""
        <h3 style="font-size:13px;margin:16px 0 6px;color:#0f172a;">Live USA Boys 15–16 National Top-10 Snapshot (100 Y Breast)</h3>
        <table style="width:100%;border-collapse:collapse;font-size:12px;text-align:left;">
          <thead>
            <tr style="background:#f1f5f9;">
              <th style="padding:6px 8px;">Rank</th>
              <th style="padding:6px 8px;">Swimmer</th>
              <th style="padding:6px 8px;">Time</th>
              <th style="padding:6px 8px;">Club &amp; Meet Date</th>
            </tr>
          </thead>
          <tbody>{top_items}</tbody>
        </table>
        """

    intl_rows = []
    for event, stds in INTERNATIONAL_STANDARDS.items():
        pb_str = current_pbs.get(event, {}).get("time", "N/A")
        pb_sec = time_to_seconds(pb_str)
        aqua_pts = calculate_aqua_points(event, pb_sec)
        pts_display = f"<strong>{aqua_pts} pts</strong>" if aqua_pts else "—"
        intl_gaps = []
        for std_name, std_time in stds.items():
            std_sec = time_to_seconds(std_time)
            if pb_sec is not None and std_sec is not None:
                intl_gaps.append(f"<div><strong>{std_name}:</strong> {std_time} ({format_delta(pb_sec - std_sec)})</div>")

        intl_rows.append(
            f"""
            <tr>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;font-weight:600;">{event}</td>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;font-family:monospace;"><strong>{pb_str}</strong></td>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;color:#1d4ed8;">{pts_display}</td>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;font-size:12px;line-height:1.45;">{''.join(intl_gaps)}</td>
            </tr>
            """
        )

    # 7. BOTTOM REFERENCE SECTION: All Competitive Strokes
    stroke_order = ["Breaststroke", "Freestyle", "IM", "Butterfly", "Backstroke"]
    all_stroke_rows = []
    for stroke in stroke_order:
        stroke_events = [
            (ev, data)
            for ev, data in current_pbs.items()
            if data.get("stroke", detect_stroke(ev)) == stroke
        ]
        if not stroke_events:
            continue
        all_stroke_rows.append(
            f"""
            <tr style="background:#e2e8f0;">
              <td colspan="4" style="padding:6px 10px;font-weight:700;font-size:12px;color:#0f172a;text-transform:uppercase;letter-spacing:0.04em;">
                {stroke}
              </td>
            </tr>
            """
        )
        for event, data in stroke_events:
            pb_str = data["time"]
            pb_sec = time_to_seconds(pb_str)
            mot_badge = get_motivational_badge(event, pb_sec)
            nat_cuts = NATIONAL_STANDARDS.get(event, {})
            cut_lines = []
            for label, cut_str in nat_cuts.items():
                cut_sec = time_to_seconds(cut_str)
                if pb_sec is not None and cut_sec is not None:
                    cut_lines.append(f"<div><strong>{label}:</strong> {cut_str} ({format_delta(pb_sec - cut_sec)})</div>")
            cuts_html = "".join(cut_lines) if cut_lines else "<span style='color:#6b7280;'>Secondary / Dual-Meet Event</span>"

            all_stroke_rows.append(
                f"""
                <tr>
                  <td style="padding:7px 10px;border-bottom:1px solid #e5e7eb;font-weight:600;">{event}</td>
                  <td style="padding:7px 10px;border-bottom:1px solid #e5e7eb;font-family:monospace;font-size:13px;"><strong>{pb_str}</strong></td>
                  <td style="padding:7px 10px;border-bottom:1px solid #e5e7eb;">{mot_badge}</td>
                  <td style="padding:7px 10px;border-bottom:1px solid #e5e7eb;font-size:12px;line-height:1.4;">{cuts_html}</td>
                </tr>
                """
            )

    html = f"""
    <!DOCTYPE html>
    <html>
    <body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#111827;background:#f3f4f6;padding:16px;">
      <div style="max-width:850px;margin:0 auto;background:#ffffff;border:1px solid #e5e7eb;border-radius:10px;overflow:hidden;">
        <div style="background:#0f172a;color:#ffffff;padding:22px 24px;">
          <h1 style="margin:0;font-size:21px;">Weekly Swim, Power Index &amp; PSU Report: {SWIMMER_NAME}</h1>
          <p style="margin:6px 0 0;font-size:13px;color:#cbd5e1;">
            QuickSilver Swimming (PC) &bull; Leland High School '28 &bull; Penn State Men's Fall '28 Commit &bull; {report_date}
          </p>
        </div>

        <div style="padding:20px 24px;">

          <!-- AT-A-GLANCE EXECUTIVE SUMMARY -->
          <div style="background:#f8fafc;border:1px solid #cbd5e1;border-left:4px solid #0284c7;border-radius:8px;padding:14px 16px;margin-bottom:22px;">
            <div style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.05em;color:#0369a1;margin-bottom:10px;">
              At a Glance &bull; Monday Executive Snapshot
            </div>
            <table style="width:100%;border-collapse:collapse;margin-bottom:10px;">
              <tr>
                <td style="padding:8px 10px;background:#ffffff;border:1px solid #e2e8f0;border-radius:6px;width:25%;vertical-align:top;">
                  <div style="font-size:11px;color:#64748b;font-weight:600;">POWER INDEX</div>
                  <div style="font-size:18px;font-weight:700;font-family:monospace;color:#4338ca;margin:2px 0;">{current_pi:.2f}</div>
                  <div style="font-size:11px;color:#475569;">What-If Target: <strong>{sim_pi:.2f}</strong></div>
                </td>
                <td style="padding:8px 10px;background:#ffffff;border:1px solid #e2e8f0;border-radius:6px;width:25%;vertical-align:top;">
                  <div style="font-size:11px;color:#64748b;font-weight:600;">100 Y BREAST</div>
                  <div style="font-size:18px;font-weight:700;font-family:monospace;color:#0f172a;margin:2px 0;">{pb_100y_str}</div>
                  <div style="font-size:11px;color:#475569;"><strong>#{psu_100_rank}</strong> Fall '28 PSU &bull; +{gap_b10_recruit:.2f}s B1G</div>
                </td>
                <td style="padding:8px 10px;background:#ffffff;border:1px solid #e2e8f0;border-radius:6px;width:25%;vertical-align:top;">
                  <div style="font-size:11px;color:#64748b;font-weight:600;">OLYMPIC TRIALS (50L)</div>
                  <div style="font-size:18px;font-weight:700;font-family:monospace;color:#0f172a;margin:2px 0;">{pb_50l_str}</div>
                  <div style="font-size:11px;color:#475569;"><strong>+{gap_trials_50br:.2f}s</strong> to 28.09 Trials cut</div>
                </td>
                <td style="padding:8px 10px;background:#ffffff;border:1px solid #e2e8f0;border-radius:6px;width:25%;vertical-align:top;">
                  <div style="font-size:11px;color:#64748b;font-weight:600;">NEXT TARGET MEET</div>
                  <div style="font-size:13px;font-weight:700;color:#0f172a;margin:3px 0;">{next_meet_title}</div>
                  <div style="font-size:11px;color:#0369a1;">{next_meet_sub}</div>
                </td>
              </tr>
            </table>
            <ul style="font-size:12.5px;line-height:1.55;color:#1e293b;padding-left:18px;margin:0;">
              <li><strong>Weekly Pulse:</strong> {pulse_movement}</li>
              <li><strong>Biggest Training Lever:</strong> <code>100 L Breast</code> ({pts_100l:.2f} PI pts) outscores <code>100 Y Breast</code> ({pts_100y:.2f} PI pts) by {pts_100y - pts_100l:.2f} pts—tightening SCY walls/pullouts and improving his <code>200 Y Breast</code> pace ratio from <code>{pace_ratio:.3f}x</code> ({pb_200y_str}) toward <code>2.20x</code> ({target_200_str}) drives the biggest jump.</li>
              <li><strong>Cut Proximity:</strong> Within <strong>+{gap_b10_recruit:.2f}s</strong> of the Big Ten Recruit target (<code>55.60</code>), <strong>+{gap_winter_jr:.2f}s</strong> of Winter Juniors (<code>55.49</code>), and <strong>+{gap_trials_50br:.2f}s</strong> of the 2028 U.S. Olympic Trials <code>50m Breast</code> cut (<code>28.09</code>).</li>
            </ul>
          </div>

          <!-- SECTION 1: NEWS & COMPETITION RADAR -->
          <h2 style="font-size:15px;margin-top:0;color:#0f172a;border-bottom:2px solid #0284c7;padding-bottom:6px;">
            1. News &amp; Competition Radar (James, Rivals &amp; Boys '28 Recruiting)
          </h2>
          <ul style="font-size:13px;line-height:1.55;padding-left:18px;margin-bottom:10px;">
            {drops_html}
            {rival_alerts_html}
            {meets_line}
          </ul>
          {render_news_list(comp_news, "No new boys' recruiting headlines matched this week.")}

          <!-- SECTION 2: SWIMCLOUD POWER INDEX & SCY-VS-LCM DIAGNOSTIC -->
          <h2 style="font-size:15px;margin-top:24px;color:#0f172a;border-bottom:2px solid #4f46e5;padding-bottom:6px;">
            2. Swimcloud Recruiting Power Index &amp; What-If Simulator (Lower = Stronger)
          </h2>
          <div style="background:#eef2ff;border:1px solid #c7d2fe;border-radius:6px;padding:12px 14px;margin-bottom:10px;">
            <div style="font-size:16px;font-weight:700;color:#1e1b4b;">
              Composite Power Index: <span style="font-family:monospace;font-size:18px;color:#4338ca;">{current_pi:.2f}</span>{pi_delta_str}
            </div>
            <div style="font-size:12px;color:#312e81;margin-top:4px;">
              <strong>What-If Target:</strong> Dropping <code>100 Y Breast</code> to <code>55.00</code> (~16.71 pts) and <code>200 Y Breast</code> to <code>2:02.50</code> (~25.13 pts) lowers his composite Power Index from <strong>{current_pi:.2f}</strong> to <strong>{sim_pi:.2f}</strong>.
            </div>
          </div>
          <table style="width:100%;border-collapse:collapse;margin-bottom:12px;">
            <tr>{slot_cards}</tr>
          </table>
          <table style="width:100%;border-collapse:collapse;font-size:12px;text-align:left;">
            <thead>
              <tr style="background:#f1f5f9;">
                <th style="padding:6px 8px;border-bottom:1px solid #cbd5e1;">Top Events</th>
                <th style="padding:6px 8px;border-bottom:1px solid #cbd5e1;">Best Time</th>
                <th style="padding:6px 8px;border-bottom:1px solid #cbd5e1;">Swimcloud Points</th>
                <th style="padding:6px 8px;border-bottom:1px solid #cbd5e1;">Composite Role</th>
              </tr>
            </thead>
            <tbody>{top_pi_rows}</tbody>
          </table>

          <!-- SECTION 3: PENN STATE MEN'S SWIM NEWS, ROSTER & FALL '28 CLASS -->
          <h2 style="font-size:15px;margin-top:24px;color:#0f172a;border-bottom:2px solid #1e3a8a;padding-bottom:6px;">
            3. Penn State Men's Swimming News, Fall '28 Roster &amp; Incoming Class
          </h2>
          {render_news_list(psu_news, "No new Penn State Men's Swimming releases posted this week.")}

          <h3 style="font-size:13px;margin:14px 0 6px;color:#1e3a8a;">Penn State Men's Fall 2028 Breaststroke Depth</h3>
          <table style="width:100%;border-collapse:collapse;font-size:13px;text-align:left;">
            <thead>
              <tr style="background:#eff6ff;">
                <th style="padding:8px;border-bottom:1px solid #bfdbfe;">Event</th>
                <th style="padding:8px;border-bottom:1px solid #bfdbfe;">James PB</th>
                <th style="padding:8px;border-bottom:1px solid #bfdbfe;">Fall '28 Standing</th>
                <th style="padding:8px;border-bottom:1px solid #bfdbfe;">NCAA DI B-Cut</th>
                <th style="padding:8px;border-bottom:1px solid #bfdbfe;">Penn State Men's Depth</th>
              </tr>
            </thead>
            <tbody>{''.join(psu_rows)}</tbody>
          </table>

          <h3 style="font-size:13px;margin:16px 0 6px;color:#1e3a8a;">Confirmed Penn State Men's Fall 2028 Recruiting Class</h3>
          <table style="width:100%;border-collapse:collapse;font-size:12px;text-align:left;">
            <thead>
              <tr style="background:#f8fafc;">
                <th style="padding:6px 8px;border-bottom:1px solid #cbd5e1;">Commit</th>
                <th style="padding:6px 8px;border-bottom:1px solid #cbd5e1;">Primary Focus</th>
                <th style="padding:6px 8px;border-bottom:1px solid #cbd5e1;">Notes &amp; Relay Fit</th>
              </tr>
            </thead>
            <tbody>{psu_2028_class_rows}</tbody>
          </table>

          <!-- SECTION 4: COACH ANALYTICS, TURN EFFICIENCY & 2027–2028 MEET COUNTDOWNS -->
          <h2 style="font-size:15px;margin-top:24px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
            4. Coach Analytics: Pace Ratio, Turn Efficiency &amp; 2027–2028 Meet Countdowns
          </h2>
          <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:6px;padding:12px 14px;font-size:13px;line-height:1.6;margin-bottom:10px;">
            <div style="margin-bottom:6px;">{ratio_insight}</div>
            <div style="margin-bottom:6px;">
              <strong>SCY-vs-LCM Turn &amp; Pullout Efficiency:</strong>
              <code>50 Y Breast</code> ({pts_50y:.2f} pts) vs. <code>50 L Breast</code> ({pts_50l:.2f} pts) &bull;
              <code>100 Y Breast</code> ({pts_100y:.2f} pts) vs. <code>100 L Breast</code> ({pts_100l:.2f} pts).
              <em>Because his LCM 100 Breast outscores his SCY 100 Breast by {pts_100y - pts_100l:.2f} PI pts, short-course pullouts and wall transitions offer immediate time-drop upside.</em>
            </div>
            <div><strong>College Lineup Leverage:</strong> Improving the <strong>200 Breast</strong> and <strong>200 IM (1:58.40)</strong> builds a 3-event Big Ten scoring lineup alongside 200/400 Medley Relay legs (pairing with incoming backstroker Cesare Gagiola).</div>
          </div>
          <table style="width:100%;border-collapse:collapse;font-size:12px;text-align:left;">
            <thead>
              <tr style="background:#f1f5f9;">
                <th style="padding:6px 8px;border-bottom:1px solid #cbd5e1;">Target Championship Meet</th>
                <th style="padding:6px 8px;border-bottom:1px solid #cbd5e1;">Date &amp; Site</th>
                <th style="padding:6px 8px;border-bottom:1px solid #cbd5e1;">Countdown</th>
                <th style="padding:6px 8px;border-bottom:1px solid #cbd5e1;">Qualifying Status</th>
              </tr>
            </thead>
            <tbody>{''.join(countdown_rows)}</tbody>
          </table>

          <!-- SECTION 5: COLLEGE RECRUITING & BIG TEN SCORING STANDARDS -->
          <h2 style="font-size:15px;margin-top:24px;color:#0f172a;border-bottom:2px solid #0f766e;padding-bottom:6px;">
            5. College Recruiting &amp; Big Ten Championships Progression Standards (Men's SCY)
          </h2>
          <table style="width:100%;border-collapse:collapse;font-size:12px;text-align:left;">
            <thead>
              <tr style="background:#f0fdfa;">
                <th style="padding:7px 8px;border-bottom:1px solid #99f6e4;">Event</th>
                <th style="padding:7px 8px;border-bottom:1px solid #99f6e4;">James PB</th>
                <th style="padding:7px 8px;border-bottom:1px solid #99f6e4;">Current Tier</th>
                <th style="padding:7px 8px;border-bottom:1px solid #99f6e4;">Mid-Major DI / Ivy</th>
                <th style="padding:7px 8px;border-bottom:1px solid #99f6e4;">Power 4 / Big Ten Recruit</th>
                <th style="padding:7px 8px;border-bottom:1px solid #99f6e4;">Big Ten Scorer (Top 24)</th>
                <th style="padding:7px 8px;border-bottom:1px solid #99f6e4;">Big Ten A-Final / NCAA</th>
              </tr>
            </thead>
            <tbody>{''.join(recruiting_rows)}</tbody>
          </table>

          <!-- SECTION 6: DEEP COMPETITION BREAKDOWN -->
          <h2 style="font-size:15px;margin-top:24px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
            6. Multi-Level Competition Breakdown (Club/NorCal, Big Ten '28, National &amp; Int'l)
          </h2>

          <h3 style="font-size:13px;margin:12px 0 6px;color:#0f172a;">A. Club &amp; NorCal / Pacific Swimming Peers (100 Y Breast Pacing &amp; Splits)</h3>
          <table style="width:100%;border-collapse:collapse;font-size:12px;text-align:left;">
            <thead>
              <tr style="background:#f1f5f9;">
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">Swimmer</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">Club / LSC</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">100 Breast</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">50 / 50 Splits</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">Gap vs. James (55.92)</th>
              </tr>
            </thead>
            <tbody>{''.join(norcal_rows)}</tbody>
          </table>

          <h3 style="font-size:13px;margin:16px 0 6px;color:#0f172a;">B. Boys Class of 2028 National &amp; Big Ten Rivals (Yellow = Future Big Ten Conference Rival)</h3>
          <table style="width:100%;border-collapse:collapse;font-size:12px;text-align:left;">
            <thead>
              <tr style="background:#f1f5f9;">
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">Swimmer</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">College Commit</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">100 Breast</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">200 Breast</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">200 IM</th>
              </tr>
            </thead>
            <tbody>{''.join(nat28_rows)}</tbody>
          </table>

          {live_1516_html}

          <h3 style="font-size:13px;margin:16px 0 6px;color:#0f172a;">C. 2028 U.S. Olympic Trials &amp; World Aquatics (AQUA) Points (LCM)</h3>
          <table style="width:100%;border-collapse:collapse;font-size:13px;text-align:left;">
            <thead>
              <tr style="background:#f1f5f9;">
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">LCM Event</th>
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">James PB</th>
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">AQUA Points</th>
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">2028 Olympic Trials &amp; International Standards</th>
              </tr>
            </thead>
            <tbody>{''.join(intl_rows)}</tbody>
          </table>

          <!-- SECTION 7 (BOTTOM): STATIC REFERENCE TABLE FOR ALL STROKES -->
          <h2 style="font-size:15px;margin-top:28px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
            7. Reference: All Competitive Strokes (Boys 15–16 Motivational, Junior &amp; National Cuts)
          </h2>
          <table style="width:100%;border-collapse:collapse;font-size:13px;text-align:left;">
            <thead>
              <tr style="background:#f1f5f9;">
                <th style="padding:8px 10px;border-bottom:1px solid #cbd5e1;">Event</th>
                <th style="padding:8px 10px;border-bottom:1px solid #cbd5e1;">James PB</th>
                <th style="padding:8px 10px;border-bottom:1px solid #cbd5e1;">15–16 Club Tier</th>
                <th style="padding:8px 10px;border-bottom:1px solid #cbd5e1;">Junior &amp; Senior National Standards</th>
              </tr>
            </thead>
            <tbody>{''.join(all_stroke_rows)}</tbody>
          </table>

          <p style="margin-top:22px;font-size:11px;color:#6b7280;">
            Automated Monday Digest &bull; Sources: Swimcloud Class of 2028 Power Index, SwimSwam (Boys/Men's), GoPSUsports Men's Swimming, SwimStandards, ScoreMeUp, USA Swimming (2026–2028 &amp; 2028 Olympic Team Trials), Big Ten Championships, NCAA DI, and World Aquatics.
          </p>
        </div>
      </div>
    </body>
    </html>
    """
    return html, current_pi


# ---------------------------------------------------------------------------
# Email Delivery (Port 465 SSL)
# ---------------------------------------------------------------------------
def send_email(html_body: str, current_pi: float) -> None:
    smtp_host = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip()
    smtp_user = os.environ["SMTP_USER"].strip()
    smtp_pass = "".join(os.environ["SMTP_PASS"].split())
    recipient = os.environ["REPORT_RECIPIENT"].strip()

    msg = MIMEMultipart("alternative")
    date_label = datetime.now(timezone.utc).strftime("%b %d")
    msg["Subject"] = f"Weekly Swim & PSU Report: {SWIMMER_NAME} | PI {current_pi:.2f} ({date_label})"
    msg["From"] = smtp_user
    msg["To"] = recipient

    msg.attach(MIMEText("View this report in an HTML-capable email client.", "plain"))
    msg.attach(MIMEText(html_body, "html"))

    context = ssl.create_default_context()
    with smtplib.SMTP_SSL(smtp_host, 465, context=context, timeout=30) as server:
        server.login(smtp_user, smtp_pass)
        server.sendmail(smtp_user, [recipient], msg.as_string())
    print(f"[OK] Sent Monday swim report (PI {current_pi:.2f}) to {recipient}")


def main() -> None:
    history = load_history()
    last_run = history["runs"][-1] if history["runs"] else {}
    previous_pbs = last_run.get("pbs", BASELINE_PBS)
    previous_rivals = last_run.get("rivals", {})
    previous_pi = last_run.get("power_index")

    scraped = scrape_all_competitive_data()
    current_pbs = merge_with_baseline(scraped["james_times"])
    current_rivals = scraped["rival_pbs"]
    comp_news = gather_competition_news()
    psu_news = gather_penn_state_news()

    html, current_pi = build_html_report(
        current_pbs=current_pbs,
        previous_pbs=previous_pbs,
        current_rivals=current_rivals,
        previous_rivals=previous_rivals,
        live_top_15_16=scraped["live_top_15_16"],
        recent_meets=scraped["recent_meets"],
        comp_news=comp_news,
        psu_news=psu_news,
        previous_pi=previous_pi,
    )

    history["runs"].append(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "power_index": current_pi,
            "pbs": current_pbs,
            "rivals": current_rivals,
        }
    )
    save_history(history)
    send_email(html, current_pi)


if __name__ == "__main__":
    main()
