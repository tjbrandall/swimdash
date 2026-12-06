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
SWIMCLOUD_SWIMMER_ID = os.environ.get("SWIMCLOUD_SWIMMER_ID", "2847057").strip()

SWIMSTANDARDS_URL = "https://swimstandards.com/swimmer/james-brandall"
SCOREMEUP_15_16_100BR = "https://www.scoremeup.com/countries/USA/rankings/100-y-breast-boys-15-16?page=1"
SCOREMEUP_17_18_100BR = "https://www.scoremeup.com/countries/USA/rankings/100-y-breast-boys-17-18?page=1"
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
# Swimcloud Class of 2028 Calibrated Base Times (1.00 = NCAA D1 Standard)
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
        "name": "2027 TYR Futures Championships (Long Course)",
        "date": date(2027, 7, 28),
        "location": "Multi-Site (West)",
        "status": "Qualified (50 / 100 / 200 Breast)",
        "highlight": False,
    },
    {
        "name": "2027 Speedo Summer Junior Nationals (Long Course)",
        "date": date(2027, 8, 2),
        "location": "Huntsville, AL",
        "status": "Qualified (50m & 100m Breast)",
        "highlight": False,
    },
    {
        "name": "2027 Speedo Winter Junior Championships (Short Course)",
        "date": date(2027, 12, 8),
        "location": "West Site (TBD)",
        "status": "0.43s away in 100y Breast (Main Senior Taper)",
        "highlight": False,
    },
    {
        "name": "2028 U.S. Olympic Trials Qualifying Window Closes",
        "date": date(2028, 5, 30),
        "location": "Window Open Now (Dec 2, 2026 – May 30, 2028)",
        "status": "1.11s away in 50m Breast (28.09 cut)",
        "highlight": True,
    },
    {
        "name": "2028 U.S. Olympic Team Trials (Long Course)",
        "date": date(2028, 6, 9),
        "location": "Indianapolis, IN (Lucas Oil Stadium)",
        "status": "June 9–17, 2028 (Summer Before Penn State)",
        "highlight": True,
    },
]

# ---------------------------------------------------------------------------
# Competition Cohorts & Penn State Depth (All 17 Swimmers Scraped Live)
# ---------------------------------------------------------------------------
NORCAL_CLUB_PEERS: list[dict[str, str]] = [
    {"name": "Shareef Elaydi", "team": "Santa Clara (PC)", "100br": "53.12", "splits": "24.95 / 28.17", "slug": "shareef-elaydi"},
    {"name": "Isaac Carsel", "team": "Dart Swimming (SN)", "100br": "53.75", "splits": "25.05 / 28.70", "slug": "isaac-carsel"},
    {"name": "Andrew Pham", "team": "Sunnyvale (PC)", "100br": "53.81", "splits": "—", "slug": "andrew-pham"},
    {"name": "Jack Cameron", "team": "QuickSilver (Teammate)", "100br": "53.96", "splits": "25.26 / 28.70", "slug": "jack-cameron"},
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
    {"name": "James Brandall", "specialty": "Breaststroke", "highlights": "55.92 (100 Br) · 2:05.48 (200 Br) · Sole 2028 Br commit"},
    {"name": "Cesare Gagiola", "specialty": "Backstroke (Italy)", "highlights": "Projected top-2 PSU backstroker · Medley Relay partner"},
    {"name": "Adam Giersch", "specialty": "Distance Free (VA)", "highlights": "4:27.73 (500 Free) · 15:35.75 (1650 Free)"},
    {"name": "Zack Pecora", "specialty": "Sprint / All-Around", "highlights": "2028 Verbal Commit"},
    {"name": "Isaac Waks", "specialty": "All-Around", "highlights": "2028 Verbal Commit"},
    {"name": "Connor Minear", "specialty": "All-Around", "highlights": "2028 Verbal Commit"},
    {"name": "Levente Varga", "specialty": "All-Around", "highlights": "2028 Verbal Commit"},
]

PSU_FALL_2028_ROSTER: list[dict[str, str]] = [
    {"name": "Vicente Villanueva", "year": "Senior ('28–29)", "t100": "52.64", "t200": "1:54.69"},
    {"name": "Gabriel Campos", "year": "Junior ('28–29)", "t100": "54.90", "t200": "2:01.20"},
    {"name": "Artur Vilela Queiroz", "year": "Senior ('28–29)", "t100": "55.80", "t200": "2:02.10"},
]

# ---------------------------------------------------------------------------
# Reference Standards (Appendix)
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
        "2028 U.S. Olympic Trials": "28.09",
    },
    "100 L Breast": {
        "Sectionals (LCM)": "1:09.89",
        "Futures (LCM)": "1:08.19",
        "Winter Juniors (LCM)": "1:05.89",
        "Summer Juniors (LCM)": "1:04.79",
        "U.S. Open (LCM)": "1:03.29",
        "2028 U.S. Olympic Trials": "1:01.89",
    },
    "200 L Breast": {
        "Sectionals (LCM)": "2:33.49",
        "Futures (LCM)": "2:29.09",
        "Winter Juniors (LCM)": "2:24.09",
        "Summer Juniors (LCM)": "2:22.39",
        "2028 U.S. Olympic Trials": "2:15.39",
    },
    "50 Y Free": {"Sectionals (SCY)": "21.69", "Futures (SCY)": "21.19", "Winter Juniors (SCY)": "20.49"},
    "100 Y Free": {"Sectionals (SCY)": "47.39", "Futures (SCY)": "46.39", "Winter Juniors (SCY)": "44.89"},
    "200 Y Free": {"Sectionals (SCY)": "1:43.49", "Futures (SCY)": "1:40.99", "Winter Juniors (SCY)": "1:38.29"},
    "200 Y IM": {"Sectionals (SCY)": "1:56.89", "Futures (SCY)": "1:53.89", "Winter Juniors (SCY)": "1:49.99"},
    "400 Y IM": {"Sectionals (SCY)": "4:10.49", "Futures (SCY)": "4:03.49", "Winter Juniors (SCY)": "3:55.19"},
    "100 Y Fly": {"Sectionals (SCY)": "51.89", "Futures (SCY)": "50.49", "Winter Juniors (SCY)": "48.89"},
    "100 Y Back": {"Sectionals (SCY)": "52.69", "Futures (SCY)": "51.19", "Winter Juniors (SCY)": "49.39"},
    "50 L Fly": {"2028 U.S. Olympic Trials": "23.99"},
    "100 L Free": {"2028 U.S. Olympic Trials": "49.79"},
    "200 L IM": {"2028 U.S. Olympic Trials": "2:02.59"},
}


# ---------------------------------------------------------------------------
# Time Parsing, Plain-English Formatters & Power Index Engine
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
    return re.sub(r"\s+[YLS]\s+", " ", event_name.strip(), flags=re.I)


def calc_swimcloud_event_points(event_name: str, time_sec: float | None) -> float | None:
    if time_sec is None or time_sec <= 0 or event_name not in SWIMCLOUD_2028_BASE_SECONDS:
        return None
    base = SWIMCLOUD_2028_BASE_SECONDS[event_name]
    raw = (((time_sec / base) ** 3) - 1.0) * 100.0 + 1.0
    return round(min(100.0, max(1.0, raw)), 2)


def calculate_composite_power_index(pbs: dict[str, dict[str, str]]) -> dict[str, Any]:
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
                    "event": "Unfilled",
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
    }


def format_plain_gap(pb_sec: float | None, cut_sec: float | None) -> str:
    if pb_sec is None or cut_sec is None:
        return "—"
    diff = pb_sec - cut_sec
    if diff <= 0:
        under = abs(diff)
        label = f"QUALIFIED ({under:.2f}s under)" if under >= 0.01 else "QUALIFIED (on cut)"
        return (
            f"<span style='background:#dcfce7;color:#166534;padding:2px 7px;"
            f"border-radius:4px;font-size:11px;font-weight:700;'>{label}</span>"
        )
    return f"<span style='color:#b45309;font-weight:700;'>{diff:.2f}s away</span>"


def render_progress_row(label: str, cut_str: str, pb_sec: float, start_sec: float, target_sec: float) -> str:
    is_qualified = pb_sec <= target_sec
    if is_qualified:
        pct = 100
        bar_color = "#16a34a"
        status_html = (
            f"<span style='background:#dcfce7;color:#166534;padding:2px 6px;border-radius:4px;"
            f"font-size:11px;font-weight:700;'>QUALIFIED ({abs(pb_sec - target_sec):.2f}s under)</span>"
        )
    else:
        span = max(0.5, start_sec - target_sec)
        raw_pct = ((start_sec - pb_sec) / span) * 100.0
        pct = int(min(96, max(12, round(raw_pct))))
        bar_color = "#0284c7"
        status_html = f"<span style='color:#b45309;font-weight:700;font-size:12px;'>{pb_sec - target_sec:.2f}s away</span>"

    return f"""
    <div style="margin-bottom:9px;">
      <table style="width:100%;border-collapse:collapse;font-size:12px;margin-bottom:3px;">
        <tr>
          <td style="color:#1e293b;font-weight:600;">{label} <span style="color:#64748b;font-weight:400;">({cut_str})</span></td>
          <td style="text-align:right;">{status_html}</td>
        </tr>
      </table>
      <table style="width:100%;border-collapse:collapse;background:#e2e8f0;height:7px;border-radius:4px;overflow:hidden;">
        <tr>
          <td style="width:{pct}%;background:{bar_color};height:7px;"></td>
          <td style="height:7px;"></td>
        </tr>
      </table>
    </div>
    """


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


def normalize_swimcloud_event(raw_event: str, course_hint: str = "") -> str | None:
    clean = " ".join(raw_event.strip().split())
    m_direct = re.match(r"^(\d+)\s+([YLS])\s+(Free|Back|Breast|Fly|IM)$", clean, re.I)
    if m_direct:
        dist, code, stroke = m_direct.groups()
        return f"{dist} {code.upper()} {stroke.title() if stroke.upper() != 'IM' else 'IM'}"

    m_split = re.match(r"^(\d+)\s+(Free|Freestyle|Back|Backstroke|Breast|Breaststroke|Fly|Butterfly|IM)$", clean, re.I)
    if m_split:
        dist, stroke_raw = m_split.groups()
        s_map = {
            "free": "Free",
            "freestyle": "Free",
            "back": "Back",
            "backstroke": "Back",
            "breast": "Breast",
            "breaststroke": "Breast",
            "fly": "Fly",
            "butterfly": "Fly",
            "im": "IM",
        }
        stroke_norm = s_map.get(stroke_raw.lower(), stroke_raw.title())
        c_upper = course_hint.upper()
        c_code = "L" if ("LCM" in c_upper or "50M" in c_upper) else ("S" if "SCM" in c_upper else "Y")
        return f"{dist} {c_code} {stroke_norm}"
    return None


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
                        "summary": desc_clean[:165] + ("..." if len(desc_clean) > 165 else ""),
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
    return matched[:4] if matched else boys_items[:3]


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
                if len(psu_items) >= 5:
                    break
    except Exception as exc:
        print(f"[WARN] GoPSUsports news scrape skipped: {exc}")

    return psu_items[:4]


# ---------------------------------------------------------------------------
# Swimcloud Attempt + SwimStandards & ScoreMeUp Scrapers (Playwright)
# ---------------------------------------------------------------------------
def is_cloudflare_blocked(html_text: str) -> bool:
    markers = [
        "just a moment...",
        "attention required! | cloudflare",
        "cf-browser-verification",
        "challenge-platform",
        "verify you are human",
    ]
    lower = html_text.lower()
    return any(m in lower for m in markers)


def try_scrape_swimcloud(page: Any) -> tuple[dict[str, dict[str, str]], float | None, str]:
    swimmer_id = SWIMCLOUD_SWIMMER_ID
    scraped_times: dict[str, dict[str, str]] = {}
    official_pi: float | None = None

    try:
        if not swimmer_id:
            search_url = "https://www.swimcloud.com/swimmer/search/?q=James+Brandall"
            resp = page.goto(search_url, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(2000)
            content = page.content()
            if (resp and resp.status in {403, 503}) or is_cloudflare_blocked(content):
                print("[INFO] Swimcloud search blocked by Cloudflare; falling back to SwimStandards.")
                return {}, None, "Live SwimStandards"

            soup = BeautifulSoup(content, "lxml")
            for a in soup.select("a[href*='/swimmer/']"):
                href = a.get("href", "")
                m_id = re.search(r"/swimmer/(\d+)/?", href)
                card_text = a.parent.get_text(" ", strip=True) if a.parent else a.get_text(" ", strip=True)
                if m_id and "brandall" in card_text.lower():
                    swimmer_id = m_id.group(1)
                    if any(k in card_text.lower() for k in ("quicksilver", "leland", "san jose", "ca")):
                        break

        if not swimmer_id:
            return {}, None, "Live SwimStandards"

        profile_url = f"https://www.swimcloud.com/swimmer/{swimmer_id}/"
        resp_prof = page.goto(profile_url, wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2000)
        prof_html = page.content()
        if (resp_prof and resp_prof.status in {403, 503}) or is_cloudflare_blocked(prof_html):
            print("[INFO] Swimcloud profile blocked by Cloudflare; falling back to SwimStandards.")
            return {}, None, "Live SwimStandards"

        prof_soup = BeautifulSoup(prof_html, "lxml")
        prof_text = prof_soup.get_text(" ", strip=True)
        m_pi = re.search(r"Power\s*Index\s*[:\-]?\s*(\d{1,3}\.\d{2})", prof_text, re.I)
        if m_pi:
            official_pi = float(m_pi.group(1))
            print(f"[OK] Scraped live Swimcloud Power Index: {official_pi:.2f}")

        times_url = f"https://www.swimcloud.com/swimmer/{swimmer_id}/times/"
        resp_times = page.goto(times_url, wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2000)
        times_html = page.content()
        if not ((resp_times and resp_times.status in {403, 503}) or is_cloudflare_blocked(times_html)):
            t_soup = BeautifulSoup(times_html, "lxml")
            for row in t_soup.select("table tr"):
                cells = [c.get_text(" ", strip=True) for c in row.find_all(["td", "th"])]
                if len(cells) >= 2:
                    row_joined = " ".join(cells)
                    course_hint = "LCM" if "LCM" in row_joined.upper() else ("SCM" if "SCM" in row_joined.upper() else "SCY")
                    norm_ev = normalize_swimcloud_event(cells[0], course_hint)
                    if norm_ev:
                        for cell in cells[1:4]:
                            if time_to_seconds(cell) is not None and re.search(r"\d+\.\d{2}", cell):
                                scraped_times[norm_ev] = {
                                    "time": re.sub(r"[^\d:.]", "", cell),
                                    "course": "LCM" if " L " in f" {norm_ev} " else "SCY",
                                    "stroke": detect_stroke(norm_ev),
                                    "canonical": get_canonical_event(norm_ev),
                                }
                                break

        if scraped_times or official_pi is not None:
            print(f"[OK] Live Swimcloud scrape succeeded ({len(scraped_times)} events, PI={official_pi}).")
            return scraped_times, official_pi, f"Live Swimcloud (ID {swimmer_id})"

    except Exception as exc:
        print(f"[WARN] Swimcloud scrape attempt failed ({exc}); falling back to SwimStandards.")

    return {}, None, "Live SwimStandards"


def parse_swimmer_profile_page(page: Any, url: str) -> tuple[dict[str, dict[str, str]], list[str]]:
    scraped_times: dict[str, dict[str, str]] = {}
    recent_meets: list[str] = []
    try:
        page.goto(url, wait_until="networkidle", timeout=25000)
        page.wait_for_timeout(1200)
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
    return scraped_times, list(dict.fromkeys(recent_meets))[:4]


def scrape_scoremeup_leaderboard(page: Any, url: str, age_group_label: str, limit: int = 50) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(1500)
        soup = BeautifulSoup(page.content(), "lxml")
        for row in soup.select("table tr"):
            cells = [c.get_text(" ", strip=True) for c in row.find_all(["td", "th"])]
            if len(cells) >= 6 and cells[0].isdigit() and time_to_seconds(cells[2]) is not None:
                rows.append(
                    {
                        "rank": cells[0],
                        "name": cells[1],
                        "time": cells[2],
                        "age": cells[3],
                        "lsc": cells[4] if len(cells) > 4 else "",
                        "team": cells[5],
                        "date": cells[6] if len(cells) > 6 else "",
                        "age_group": age_group_label,
                    }
                )
                if len(rows) >= limit:
                    break
    except Exception as exc:
        print(f"[WARN] ScoreMeUp {age_group_label} scrape skipped: {exc}")
    return rows


def detect_breakout_rivals(
    board_15_16: list[dict[str, str]],
    board_17_18: list[dict[str, str]],
) -> list[dict[str, str]]:
    """
    Automatically flag swimmers outside James's 17-person watchlist who post
    a sub-56.00 100 Y Breast or swim for Pacific Swimming (PC).
    """
    known_names = {SWIMMER_NAME.lower()}
    for p in NORCAL_CLUB_PEERS:
        known_names.add(p["name"].strip().lower())
    for p in NATIONAL_2028_PEERS:
        known_names.add(p["name"].strip().lower())

    discovered: dict[str, dict[str, str]] = {}
    for entry in board_15_16 + board_17_18:
        norm_name = " ".join(entry["name"].strip().split()).lower()
        if not norm_name or norm_name in known_names:
            continue

        t_sec = time_to_seconds(entry["time"])
        if t_sec is None:
            continue

        lsc_upper = entry.get("lsc", "").upper()
        team_upper = entry.get("team", "").upper()
        is_pacific = lsc_upper == "PC" or "(PC)" in team_upper or "PACIFIC" in lsc_upper
        is_sub_56 = t_sec < 56.00

        if not (is_pacific or is_sub_56):
            continue

        reason = (
            "Pacific Swimming + Sub-56.00"
            if (is_pacific and is_sub_56)
            else ("Pacific Swimming (NorCal)" if is_pacific else f"National {entry['age_group']} Sub-56.00")
        )

        existing = discovered.get(norm_name)
        existing_sec = time_to_seconds(existing["time"]) if existing else None
        if existing is None or (existing_sec is not None and t_sec < existing_sec):
            discovered[norm_name] = {
                "name": entry["name"].strip(),
                "time": entry["time"],
                "age_group": entry["age_group"],
                "rank": entry["rank"],
                "team": entry["team"],
                "lsc": entry.get("lsc", ""),
                "date": entry.get("date", ""),
                "reason": reason,
            }

    return sorted(discovered.values(), key=lambda x: time_to_seconds(x["time"]) or 999)[:10]


def build_full_rival_watchlist() -> list[dict[str, str]]:
    """Collect all 17 unique swimmers across Section 5A and Section 5B for live weekly scraping."""
    seen_slugs: set[str] = set()
    watchlist: list[dict[str, str]] = []
    for peer in NORCAL_CLUB_PEERS:
        if peer["slug"] not in seen_slugs:
            seen_slugs.add(peer["slug"])
            watchlist.append({"name": peer["name"], "label": f"{peer['name']} ({peer['team']})", "slug": peer["slug"]})
    for peer in NATIONAL_2028_PEERS:
        if peer["slug"] not in seen_slugs:
            seen_slugs.add(peer["slug"])
            watchlist.append({"name": peer["name"], "label": f"{peer['name']} ({peer['commit']})", "slug": peer["slug"]})
    return watchlist


def scrape_all_competitive_data() -> dict[str, Any]:
    james_times: dict[str, dict[str, str]] = {}
    recent_meets: list[str] = []
    live_top_15_16: list[dict[str, str]] = []
    breakout_rivals: list[dict[str, str]] = []
    rival_pbs: dict[str, dict[str, str]] = {}
    official_swimcloud_pi: float | None = None
    data_source_label = "Live SwimStandards"

    rivals_watchlist = build_full_rival_watchlist()

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = browser.new_context(
            viewport={"width": 1440, "height": 900},
            locale="en-US",
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            extra_http_headers={
                "Accept-Language": "en-US,en;q=0.9",
                "Sec-CH-UA": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
                "Sec-CH-UA-Mobile": "?0",
                "Sec-CH-UA-Platform": '"macOS"',
            },
        )
        context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        page = context.new_page()

        # 1. Try Swimcloud first for official Power Index & times
        sc_times, official_swimcloud_pi, data_source_label = try_scrape_swimcloud(page)

        # 2. Always scrape SwimStandards for meet history & fallback times
        ss_times, recent_meets = parse_swimmer_profile_page(page, SWIMSTANDARDS_URL)
        james_times = {**ss_times, **sc_times}

        # 3. Scrape live USA Boys 15-16 and 17-18 Top 50 Leaderboards for Top 10 + Breakout Radar
        board_15_16 = scrape_scoremeup_leaderboard(page, SCOREMEUP_15_16_100BR, "15–16", limit=50)
        board_17_18 = scrape_scoremeup_leaderboard(page, SCOREMEUP_17_18_100BR, "17–18", limit=50)
        live_top_15_16 = board_15_16[:10]
        breakout_rivals = detect_breakout_rivals(board_15_16, board_17_18)

        # 4. Live Scrape All 17 Tracked Rivals (5 NorCal + 12 Class of 2028)
        for rival in rivals_watchlist:
            r_times, _ = parse_swimmer_profile_page(page, f"https://swimstandards.com/swimmer/{rival['slug']}")
            if r_times:
                rival_pbs[rival["slug"]] = {
                    "label": rival["label"],
                    **{
                        ev: info["time"]
                        for ev, info in r_times.items()
                        if ev in {"100 Y Breast", "200 Y Breast", "200 Y IM"}
                    },
                }

        browser.close()

    return {
        "james_times": james_times,
        "recent_meets": recent_meets,
        "live_top_15_16": live_top_15_16,
        "breakout_rivals": breakout_rivals,
        "rival_pbs": rival_pbs,
        "official_swimcloud_pi": official_swimcloud_pi,
        "data_source_label": data_source_label,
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
# HTML Report Builder (User-Friendly Narrative & Visual Layout)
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
        return f"<span style='color:#6b7280;font-size:12px;'>{pb_sec - a_sec:.2f}s to A</span>"
    return "—"


def render_news_list(items: list[dict[str, str]], empty_msg: str) -> str:
    if not items:
        return f"<p style='font-size:13px;color:#64748b;margin:6px 0;'>{empty_msg}</p>"
    lis = []
    for it in items:
        lis.append(
            f"""
            <li style="margin-bottom:8px;">
              <a href="{it['link']}" style="color:#0369a1;font-weight:600;text-decoration:none;">{it['title']}</a>
              <span style="font-size:11px;color:#64748b;"> ({it['date']})</span>
              <div style="font-size:12px;color:#475569;margin-top:2px;">{it['summary']}</div>
            </li>
            """
        )
    return f"<ul style='font-size:13px;line-height:1.5;padding-left:18px;margin:8px 0;'>{''.join(lis)}</ul>"


def get_best_rival_time(current_rivals: dict[str, dict[str, str]], slug: str, event_name: str, fallback_str: str) -> str:
    scraped_t = current_rivals.get(slug, {}).get(event_name)
    if not scraped_t:
        return fallback_str
    s_new = time_to_seconds(scraped_t)
    s_old = time_to_seconds(fallback_str)
    if s_new is not None and (s_old is None or s_new <= s_old):
        return scraped_t
    return fallback_str


def build_html_report(
    current_pbs: dict[str, dict[str, str]],
    previous_pbs: dict[str, dict[str, str]],
    current_rivals: dict[str, dict[str, str]],
    previous_rivals: dict[str, dict[str, str]],
    live_top_15_16: list[dict[str, str]],
    breakout_rivals: list[dict[str, str]],
    previous_breakouts: list[str],
    recent_meets: list[str],
    comp_news: list[dict[str, str]],
    psu_news: list[dict[str, str]],
    previous_pi: float | None,
    official_swimcloud_pi: float | None,
    data_source_label: str,
) -> tuple[str, float]:
    today = date.today()
    report_date = datetime.now(timezone.utc).strftime("%A, %b %d, %Y")

    # Swimcloud Power Index (use live scraped PI if Swimcloud succeeded, else local model)
    pi_data = calculate_composite_power_index(current_pbs)
    current_pi = official_swimcloud_pi if official_swimcloud_pi is not None else pi_data["composite"]
    pi_delta_badge = ""
    if previous_pi is not None and abs(current_pi - previous_pi) >= 0.01:
        diff = current_pi - previous_pi
        bg = "#dcfce7" if diff < 0 else "#fef3c7"
        fg = "#166534" if diff < 0 else "#92400e"
        direction = "improved" if diff < 0 else "shifted"
        pi_delta_badge = (
            f"<span style='background:{bg};color:{fg};padding:2px 6px;border-radius:4px;"
            f"font-size:11px;font-weight:700;'>{direction} {abs(diff):.2f}</span>"
        )

    sim_pbs = {k: dict(v) for k, v in current_pbs.items()}
    sim_pbs["100 Y Breast"]["time"] = "55.00"
    sim_pbs["200 Y Breast"]["time"] = "2:02.50"
    sim_pi = calculate_composite_power_index(sim_pbs)["composite"]

    # Weekly PB Drops (James + All 17 Rivals)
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
    for rival_key, data in current_rivals.items():
        display_name = data.get("label", rival_key)
        prev_ev_map = previous_rivals.get(rival_key) or previous_rivals.get(display_name, {})
        for ev in ("100 Y Breast", "200 Y Breast", "200 Y IM"):
            new_t = data.get(ev)
            old_t = prev_ev_map.get(ev)
            if not new_t or not old_t:
                continue
            new_s = time_to_seconds(new_t)
            old_s = time_to_seconds(old_t)
            if new_s is not None and old_s is not None and new_s < old_s:
                rival_alerts.append(
                    f"<strong>Rival Drop &mdash; {display_name} ({ev}):</strong> {old_t} &rarr; <strong>{new_t}</strong> ({old_s - new_s:.2f}s faster)"
                )

    prev_breakout_set = {n.lower() for n in previous_breakouts}
    new_breakout_alerts = []
    if prev_breakout_set:
        for b in breakout_rivals:
            if b["name"].lower() not in prev_breakout_set:
                new_breakout_alerts.append(
                    f"<strong>New Breakout Radar Swimmer:</strong> {b['name']} ({b['team']}) posted <strong>{b['time']}</strong> in 100 Y Breast ({b['reason']})."
                )

    # Core Breaststroke Metrics
    pb_50y_str = current_pbs["50 Y Breast"]["time"]
    pb_100y_str = current_pbs["100 Y Breast"]["time"]
    pb_200y_str = current_pbs["200 Y Breast"]["time"]
    pb_50l_str = current_pbs["50 L Breast"]["time"]
    pb_100l_str = current_pbs["100 L Breast"]["time"]
    pb_200l_str = current_pbs["200 L Breast"]["time"]

    s_50y = time_to_seconds(pb_50y_str) or 25.73
    s_100y = time_to_seconds(pb_100y_str) or 55.92
    s_200y = time_to_seconds(pb_200y_str) or 125.48
    s_50l = time_to_seconds(pb_50l_str) or 29.20
    s_100l = time_to_seconds(pb_100l_str) or 64.48

    pts_100y = calc_swimcloud_event_points("100 Y Breast", s_100y) or 22.61
    pts_100l = calc_swimcloud_event_points("100 L Breast", s_100l) or 19.75

    pace_ratio = s_200y / s_100y
    target_200_sec = s_100y * 2.20
    target_200_str = f"{int(target_200_sec // 60)}:{target_200_sec % 60:05.2f}"

    # Penn State Fall '28 Rank Calculation
    psu_100_rank = sum(1 for r in PSU_FALL_2028_ROSTER if (time_to_seconds(r["t100"]) or 999) < s_100y) + 1
    gap_to_psu_3 = max(0.0, s_100y - 55.80)
    gap_trials_50br = max(0.0, s_50l - 28.09)
    gap_winter_jr_100 = max(0.0, s_100y - 55.49)

    upcoming_meets = [m for m in KEY_CHAMPIONSHIP_MEETS if (m["date"] - today).days >= 0]
    next_meet = upcoming_meets[0] if upcoming_meets else None
    next_meet_label = "2027 TYR Futures" if next_meet else "Next Season"
    next_meet_when = (
        f"<strong>{(next_meet['date'] - today).days // 7} weeks away</strong> ({next_meet['date'].strftime('%b %d, %Y')})"
        if next_meet
        else "TBD"
    )

    pulse_line = (
        " ".join(weekly_drops + rival_alerts + new_breakout_alerts)
        if (weekly_drops or rival_alerts or new_breakout_alerts)
        else "Quiet week on the clock—no new personal bests posted for James or his 17 tracked rivals."
    )

    # Progress Bars for the 3 Core Races
    bars_100 = "".join(
        [
            render_progress_row("Summer Junior Nationals (Long Course)", "1:04.79", s_100l, 68.19, 64.79),
            render_progress_row("Big Ten Recruiting Benchmark (Short Course)", "55.60", s_100y, 59.89, 55.60),
            render_progress_row("Winter Junior Nationals (Short Course)", "55.49", s_100y, 59.89, 55.49),
            render_progress_row("2028 U.S. Olympic Trials (Long Course)", "1:01.89", s_100l, 66.50, 61.89),
        ]
    )

    bars_50 = "".join(
        [
            render_progress_row("Summer Junior Nationals (Long Course)", "29.59", s_50l, 31.50, 29.59),
            render_progress_row("Summer Junior Nationals (Short Course)", "25.29", s_50y, 27.50, 25.29),
            render_progress_row("2028 U.S. Olympic Trials (Long Course)", "28.09", s_50l, 30.89, 28.09),
        ]
    )

    bars_200 = "".join(
        [
            render_progress_row("TYR Futures (Short Course)", "2:07.99", s_200y, 134.0, 127.99),
            render_progress_row("Big Ten Pace Goal (2.20x of current 100)", target_200_str, s_200y, 131.69, target_200_sec),
            render_progress_row("Winter Junior Nationals (Short Course)", "2:01.59", s_200y, 131.69, 121.59),
            render_progress_row("Big Ten Recruiting Benchmark (Short Course)", "2:00.50", s_200y, 131.69, 120.50),
        ]
    )

    # Penn State Unified Depth Ladder
    psu_ladder_rows = []
    combined_psu = [
        {"name": r["name"], "year": r["year"], "t100": r["t100"], "t200": r["t200"], "is_james": False}
        for r in PSU_FALL_2028_ROSTER
    ] + [
        {"name": "James Brandall (Incoming Commit)", "year": "Freshman ('28–29)", "t100": pb_100y_str, "t200": pb_200y_str, "is_james": True}
    ]
    combined_psu.sort(key=lambda x: time_to_seconds(x["t100"]) or 999)

    for idx, swimmer in enumerate(combined_psu, start=1):
        row_style = "background:#eff6ff;font-weight:700;" if swimmer["is_james"] else ""
        note = (
            f"<span style='color:#1d4ed8;'>Only {gap_to_psu_3:.2f}s behind #3 spot</span>"
            if swimmer["is_james"]
            else ("NCAA D1 B-Cut pace" if idx == 1 else "Returning Varsity")
        )
        psu_ladder_rows.append(
            f"""
            <tr style="{row_style}">
              <td style="padding:8px;border-bottom:1px solid #e2e8f0;">#{idx}</td>
              <td style="padding:8px;border-bottom:1px solid #e2e8f0;">{swimmer['name']}</td>
              <td style="padding:8px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;">{swimmer['year']}</td>
              <td style="padding:8px;border-bottom:1px solid #e2e8f0;font-family:monospace;">{swimmer['t100']}</td>
              <td style="padding:8px;border-bottom:1px solid #e2e8f0;font-family:monospace;">{swimmer['t200']}</td>
              <td style="padding:8px;border-bottom:1px solid #e2e8f0;font-size:12px;">{note}</td>
            </tr>
            """
        )

    psu_class_pills = " &bull; ".join(
        f"<strong>{m['name']}</strong> ({m['specialty']})" for m in PSU_2028_INCOMING_CLASS if m["name"] != "James Brandall"
    )

    # 5A: NorCal Peers + James Highlighted Anchor Row (Sorted by 100 Y Breast)
    norcal_cohort = [
        {
            "name": peer["name"],
            "team": peer["team"],
            "100br": get_best_rival_time(current_rivals, peer["slug"], "100 Y Breast", peer["100br"]),
            "splits": peer["splits"],
            "is_james": False,
        }
        for peer in NORCAL_CLUB_PEERS
    ] + [
        {
            "name": "James Brandall",
            "team": "QuickSilver / Leland '28",
            "100br": pb_100y_str,
            "splits": "—",
            "is_james": True,
        }
    ]
    norcal_cohort.sort(key=lambda x: time_to_seconds(x["100br"]) or 999)

    norcal_rows = []
    for idx, peer in enumerate(norcal_cohort, start=1):
        if peer["is_james"]:
            row_bg = "background:#eff6ff;font-weight:700;"
            comp_str = "<span style='color:#1d4ed8;'>James (Anchor)</span>"
        else:
            row_bg = ""
            p_sec = time_to_seconds(peer["100br"]) or 0.0
            diff = s_100y - p_sec
            comp_str = (
                f"<span style='color:#b45309;font-weight:600;'>{diff:.2f}s faster than James</span>"
                if diff > 0
                else f"<span style='color:#15803d;font-weight:600;'>{abs(diff):.2f}s behind James</span>"
            )
        norcal_rows.append(
            f"""
            <tr style="{row_bg}">
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;">#{idx}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-weight:600;">{peer['name']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;">{peer['team']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-family:monospace;">{peer['100br']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#64748b;">{peer['splits']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-size:12px;">{comp_str}</td>
            </tr>
            """
        )

    # 5B: National Class of 2028 Peers + James Highlighted Anchor Row (Sorted by 100 Y Breast)
    nat28_cohort = [
        {
            "name": peer["name"],
            "commit": peer["commit"],
            "100br": get_best_rival_time(current_rivals, peer["slug"], "100 Y Breast", peer["100br"]),
            "200br": get_best_rival_time(current_rivals, peer["slug"], "200 Y Breast", peer["200br"]),
            "is_james": False,
        }
        for peer in NATIONAL_2028_PEERS
    ] + [
        {
            "name": "James Brandall",
            "commit": "Penn State (Big Ten)",
            "100br": pb_100y_str,
            "200br": pb_200y_str,
            "is_james": True,
        }
    ]
    nat28_cohort.sort(key=lambda x: time_to_seconds(x["100br"]) or 999)

    nat28_rows = []
    for idx, peer in enumerate(nat28_cohort, start=1):
        if peer["is_james"]:
            row_bg = "background:#eff6ff;font-weight:700;"
            comp_str = "<span style='color:#1d4ed8;'>James (Anchor)</span>"
        else:
            is_big_ten = "Big Ten" in peer["commit"]
            row_bg = "background:#fefce8;" if is_big_ten else ""
            p_sec = time_to_seconds(peer["100br"]) or 0.0
            diff = s_100y - p_sec
            comp_str = (
                f"<span style='color:#b45309;'>{diff:.2f}s faster</span>"
                if diff > 0
                else f"<span style='color:#15803d;font-weight:600;'>{abs(diff):.2f}s behind James</span>"
            )
        nat28_rows.append(
            f"""
            <tr style="{row_bg}">
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;">#{idx}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-weight:600;">{peer['name']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-size:12px;">{peer['commit']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-family:monospace;">{peer['100br']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-family:monospace;">{peer['200br']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-size:12px;">{comp_str}</td>
            </tr>
            """
        )

    # 5C: Automatic Breakout Radar (New Pacific Swimming or Sub-56.00 Swimmers Outside Watchlist)
    if breakout_rivals:
        b_rows = []
        for b in breakout_rivals:
            is_new = prev_breakout_set and (b["name"].lower() not in prev_breakout_set)
            new_badge = (
                "<span style='background:#dc2626;color:#fff;padding:1px 5px;border-radius:3px;font-size:10px;font-weight:700;margin-left:5px;'>NEW</span>"
                if is_new
                else ""
            )
            b_rows.append(
                f"""
                <tr>
                  <td style="padding:6px 8px;border-bottom:1px solid #e2e8f0;font-weight:600;">{b['name']}{new_badge}</td>
                  <td style="padding:6px 8px;border-bottom:1px solid #e2e8f0;font-family:monospace;font-weight:700;">{b['time']}</td>
                  <td style="padding:6px 8px;border-bottom:1px solid #e2e8f0;font-size:12px;">{b['age_group']} (#{b['rank']})</td>
                  <td style="padding:6px 8px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;">{b['team']}</td>
                  <td style="padding:6px 8px;border-bottom:1px solid #e2e8f0;font-size:11.5px;color:#0369a1;font-weight:600;">{b['reason']}</td>
                </tr>
                """
            )
        breakout_html = f"""
        <div style="background:#f0f9ff;border:1px solid #bae6fd;border-radius:8px;padding:12px 14px;margin:14px 0;">
          <div style="font-size:13px;font-weight:700;color:#0369a1;margin-bottom:4px;">
            C. Automatic Breakout Radar (Pacific Swimming &amp; Sub-56.00 Outside Watchlist)
          </div>
          <p style="font-size:12px;color:#334155;margin:0 0 8px;">
            Auto-discovered from USA Boys 15–16 &amp; 17–18 national top-50 rankings (swimmers not in 5A/5B):
          </p>
          <table style="width:100%;border-collapse:collapse;font-size:12px;text-align:left;background:#ffffff;">
            <thead>
              <tr style="background:#e0f2fe;">
                <th style="padding:6px 8px;">Swimmer</th>
                <th style="padding:6px 8px;">100 Breast</th>
                <th style="padding:6px 8px;">Bracket</th>
                <th style="padding:6px 8px;">Club</th>
                <th style="padding:6px 8px;">Trigger</th>
              </tr>
            </thead>
            <tbody>{''.join(b_rows)}</tbody>
          </table>
        </div>
        """
    else:
        breakout_html = """
        <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:6px;padding:10px 12px;font-size:12px;color:#475569;margin:12px 0;">
          <strong>C. Automatic Breakout Radar:</strong> Scanned USA Boys 15–16 &amp; 17–18 top-50 rankings—no new Pacific Swimming or sub-56.00 swimmers outside James's 17-person watchlist this week.
        </div>
        """

    live_1516_html = ""
    if live_top_15_16:
        top_items = "".join(
            f"<tr><td style='padding:5px 8px;border-bottom:1px solid #e2e8f0;'>#{r['rank']}</td>"
            f"<td style='padding:5px 8px;border-bottom:1px solid #e2e8f0;font-weight:600;'>{r['name']}</td>"
            f"<td style='padding:5px 8px;border-bottom:1px solid #e2e8f0;font-family:monospace;'>{r['time']}</td>"
            f"<td style='padding:5px 8px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;'>{r['team']} ({r['date']})</td></tr>"
            for r in live_top_15_16[:10]
        )
        live_1516_html = f"""
        <div style="font-size:13px;font-weight:700;color:#0f172a;margin:16px 0 6px;">
          Live USA Boys 15–16 National Top 10 (100 Y Breast)
        </div>
        <table style="width:100%;border-collapse:collapse;font-size:12px;text-align:left;">
          <thead>
            <tr style="background:#f1f5f9;">
              <th style="padding:6px 8px;">Rank</th>
              <th style="padding:6px 8px;">Swimmer</th>
              <th style="padding:6px 8px;">Time</th>
              <th style="padding:6px 8px;">Club &amp; Date</th>
            </tr>
          </thead>
          <tbody>{top_items}</tbody>
        </table>
        """

    # Championship Meet Countdown Rows
    countdown_rows = []
    for meet in KEY_CHAMPIONSHIP_MEETS:
        days_left = (meet["date"] - today).days
        if days_left < 0:
            continue
        weeks_left = days_left // 7
        bg = "background:#eff6ff;" if meet["highlight"] else ""
        countdown_rows.append(
            f"""
            <tr style="{bg}">
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-weight:600;">{meet['name']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-size:12px;color:#475569;">{meet['date'].strftime('%b %d, %Y')} &bull; {meet['location']}</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-weight:700;color:#0369a1;white-space:nowrap;">{weeks_left} wks ({days_left}d)</td>
              <td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-size:12px;">{meet['status']}</td>
            </tr>
            """
        )

    # Appendix A: Power Index Slot Breakdown
    slot_cards = "".join(
        f"""
        <td style="padding:8px 10px;border:1px solid #cbd5e1;background:#ffffff;width:25%;vertical-align:top;">
          <div style="font-size:10px;color:#64748b;font-weight:700;">SLOT #{s['slot']} ({s['weight_pct']}% WEIGHT)</div>
          <div style="font-size:13px;font-weight:700;color:#0f172a;margin:3px 0;">{s['event']}</div>
          <div style="font-size:12px;font-family:monospace;color:#4338ca;">{s['time']} &rarr; <strong>{s['points']:.2f} pts</strong></div>
        </td>
        """
        for s in pi_data["slots"]
    )

    # Appendix B: Complete Stroke Reference Sheet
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
              <td colspan="4" style="padding:6px 10px;font-weight:700;font-size:11px;color:#0f172a;text-transform:uppercase;letter-spacing:0.05em;">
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
                    cut_lines.append(f"<div><strong>{label}:</strong> {cut_str} &mdash; {format_plain_gap(pb_sec, cut_sec)}</div>")
            cuts_html = "".join(cut_lines) if cut_lines else "<span style='color:#64748b;'>Secondary / High School Dual Event</span>"

            all_stroke_rows.append(
                f"""
                <tr>
                  <td style="padding:7px 10px;border-bottom:1px solid #e2e8f0;font-weight:600;">{event}</td>
                  <td style="padding:7px 10px;border-bottom:1px solid #e2e8f0;font-family:monospace;font-size:13px;"><strong>{pb_str}</strong></td>
                  <td style="padding:7px 10px;border-bottom:1px solid #e2e8f0;">{mot_badge}</td>
                  <td style="padding:7px 10px;border-bottom:1px solid #e2e8f0;font-size:12px;line-height:1.45;">{cuts_html}</td>
                </tr>
                """
            )

    meets_note = (
        f"<div style='font-size:12px;color:#475569;margin-top:6px;'><strong>Recent Meets on File:</strong> {', '.join(recent_meets[:3])}</div>"
        if recent_meets
        else ""
    )

    html = f"""
    <!DOCTYPE html>
    <html>
    <body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#1e293b;background:#f1f5f9;padding:16px;margin:0;">
      <div style="max-width:820px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;overflow:hidden;">

        <!-- HEADER BANNER -->
        <div style="background:#0f172a;color:#ffffff;padding:22px 24px;">
          <div style="font-size:11px;text-transform:uppercase;letter-spacing:0.08em;color:#38bdf8;font-weight:700;">
            Monday Swim &amp; Recruiting Digest
          </div>
          <h1 style="margin:4px 0 0;font-size:22px;font-weight:700;">
            <a href="https://www.swimcloud.com/swimmer/{SWIMCLOUD_SWIMMER_ID}/" style="color:#ffffff;text-decoration:none;">{SWIMMER_NAME}</a>
          </h1>
          <p style="margin:6px 0 0;font-size:13px;color:#cbd5e1;">
            QuickSilver Swimming &bull; Leland High School '28 &bull; Penn State Men's Commit &bull; {report_date}
          </p>
        </div>

        <div style="padding:22px 24px;">

          <!-- 1. THE 15-SECOND WEEKLY BRIEFING -->
          <div style="background:#f8fafc;border:1px solid #cbd5e1;border-left:4px solid #0284c7;border-radius:8px;padding:16px;margin-bottom:24px;">
            <table style="width:100%;border-collapse:collapse;margin-bottom:12px;">
              <tr>
                <td style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.05em;color:#0369a1;">
                  1. The 15-Second Weekly Briefing
                </td>
                <td style="text-align:right;font-size:11px;color:#64748b;">
                  Feed: <strong>{data_source_label}</strong>
                </td>
              </tr>
            </table>
            <table style="width:100%;border-collapse:collapse;margin-bottom:12px;">
              <tr>
                <td style="padding:10px;background:#ffffff;border:1px solid #e2e8f0;border-radius:6px;width:25%;vertical-align:top;">
                  <div style="font-size:11px;color:#64748b;font-weight:600;">RECRUITING INDEX</div>
                  <div style="font-size:20px;font-weight:700;font-family:monospace;color:#4338ca;margin:3px 0;">{current_pi:.2f} {pi_delta_badge}</div>
                  <div style="font-size:11px;color:#475569;">Lower = stronger (Goal: <strong>{sim_pi:.2f}</strong>)</div>
                </td>
                <td style="padding:10px;background:#ffffff;border:1px solid #e2e8f0;border-radius:6px;width:25%;vertical-align:top;">
                  <div style="font-size:11px;color:#64748b;font-weight:600;">MAIN EVENT (100 BR)</div>
                  <div style="font-size:20px;font-weight:700;font-family:monospace;color:#0f172a;margin:3px 0;">{pb_100y_str}</div>
                  <div style="font-size:11px;color:#475569;"><strong>{gap_winter_jr_100:.2f}s away</strong> from Winter Jr</div>
                </td>
                <td style="padding:10px;background:#ffffff;border:1px solid #e2e8f0;border-radius:6px;width:25%;vertical-align:top;">
                  <div style="font-size:11px;color:#64748b;font-weight:600;">PENN STATE '28 DEPTH</div>
                  <div style="font-size:20px;font-weight:700;color:#1e3a8a;margin:3px 0;">#{psu_100_rank} <span style="font-size:13px;font-weight:600;">in 100 Br</span></div>
                  <div style="font-size:11px;color:#475569;">Only <strong>{gap_to_psu_3:.2f}s</strong> behind #3</div>
                </td>
                <td style="padding:10px;background:#ffffff;border:1px solid #e2e8f0;border-radius:6px;width:25%;vertical-align:top;">
                  <div style="font-size:11px;color:#64748b;font-weight:600;">OLYMPIC TRIALS SHOT</div>
                  <div style="font-size:20px;font-weight:700;font-family:monospace;color:#0f172a;margin:3px 0;">{pb_50l_str}</div>
                  <div style="font-size:11px;color:#475569;"><strong>{gap_trials_50br:.2f}s away</strong> in 50m Br</div>
                </td>
              </tr>
            </table>
            <ul style="font-size:13px;line-height:1.55;color:#1e293b;padding-left:18px;margin:0;">
              <li><strong>This Week's Clock:</strong> {pulse_line}</li>
              <li><strong>Next Big Championship:</strong> {next_meet_label} &mdash; {next_meet_when}.</li>
              <li><strong>2028 Olympic Trials Window:</strong> Open now through May 30, 2028. James's closest shot is the <strong>50m Breaststroke</strong> (<code>28.09</code> cut &mdash; <strong>{gap_trials_50br:.2f}s away</strong>).</li>
            </ul>
            {meets_note}
          </div>

          <!-- 2. JAMES'S 3 CORE RACES & GOAL PROGRESS -->
          <h2 style="font-size:16px;margin:0 0 12px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
            2. James's 3 Core Races &amp; Goal Progress
          </h2>

          <!-- RACE CARD 1: 100 BREAST -->
          <div style="border:1px solid #cbd5e1;border-radius:8px;padding:14px 16px;margin-bottom:12px;">
            <table style="width:100%;border-collapse:collapse;margin-bottom:10px;">
              <tr>
                <td>
                  <span style="font-size:15px;font-weight:700;color:#0f172a;">100 Breaststroke</span>
                  <span style="background:#e0f2fe;color:#0369a1;padding:2px 7px;border-radius:4px;font-size:11px;font-weight:700;margin-left:6px;">Primary Event</span>
                </td>
                <td style="text-align:right;font-size:13px;">
                  Short Course (Yards): <strong style="font-family:monospace;font-size:15px;">{pb_100y_str}</strong> &nbsp;|&nbsp;
                  Long Course (Meters): <strong style="font-family:monospace;font-size:15px;">{pb_100l_str}</strong>
                </td>
              </tr>
            </table>
            {bars_100}
          </div>

          <!-- RACE CARD 2: 50 BREAST -->
          <div style="border:1px solid #cbd5e1;border-radius:8px;padding:14px 16px;margin-bottom:12px;">
            <table style="width:100%;border-collapse:collapse;margin-bottom:10px;">
              <tr>
                <td>
                  <span style="font-size:15px;font-weight:700;color:#0f172a;">50 Breaststroke</span>
                  <span style="background:#eef2ff;color:#4338ca;padding:2px 7px;border-radius:4px;font-size:11px;font-weight:700;margin-left:6px;">Closest Olympic Trials Cut</span>
                </td>
                <td style="text-align:right;font-size:13px;">
                  Short Course (Yards): <strong style="font-family:monospace;font-size:15px;">{pb_50y_str}</strong> &nbsp;|&nbsp;
                  Long Course (Meters): <strong style="font-family:monospace;font-size:15px;">{pb_50l_str}</strong>
                </td>
              </tr>
            </table>
            {bars_50}
          </div>

          <!-- RACE CARD 3: 200 BREAST -->
          <div style="border:1px solid #cbd5e1;border-radius:8px;padding:14px 16px;margin-bottom:18px;">
            <table style="width:100%;border-collapse:collapse;margin-bottom:10px;">
              <tr>
                <td>
                  <span style="font-size:15px;font-weight:700;color:#0f172a;">200 Breaststroke</span>
                  <span style="background:#f0fdf4;color:#166534;padding:2px 7px;border-radius:4px;font-size:11px;font-weight:700;margin-left:6px;">Biggest Power Index Upside</span>
                </td>
                <td style="text-align:right;font-size:13px;">
                  Short Course (Yards): <strong style="font-family:monospace;font-size:15px;">{pb_200y_str}</strong> &nbsp;|&nbsp;
                  Long Course (Meters): <strong style="font-family:monospace;font-size:15px;">{pb_200l_str}</strong>
                </td>
              </tr>
            </table>
            {bars_200}
          </div>

          <!-- 3. COACH'S CORNER (PLAIN ENGLISH) -->
          <h2 style="font-size:16px;margin:24px 0 10px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
            3. Coach's Corner: Where the Next Time Drops Will Come From
          </h2>
          <div style="background:#fffbeb;border:1px solid #fde68a;border-radius:8px;padding:14px 16px;font-size:13px;line-height:1.6;margin-bottom:14px;">
            <div style="margin-bottom:8px;">
              <strong>1. Turns &amp; Pullouts Are "Free" Time:</strong> James's Long Course 100 Breast (<code>{pb_100l_str}</code>, {pts_100l:.2f} recruiting pts) actually rates higher than his Short Course 100 Breast (<code>{pb_100y_str}</code>, {pts_100y:.2f} pts). Because Short Course has twice as many walls, tightening his underwater pullouts and turns is the fastest way to break <code>55.50</code>.
            </div>
            <div style="margin-bottom:8px;">
              <strong>2. Carrying 100 Speed Into the 200:</strong> Right now James's 200 Breast (<code>{pb_200y_str}</code>) runs at <code>{pace_ratio:.2f}x</code> his 100 pace. Big Ten scoring breaststrokers typically hold <code>2.18x–2.21x</code>—which means at his <em>current</em> 100 speed, improved back-half endurance projects to a <strong>{target_200_str}</strong> in the 200 Breast.
            </div>
            <div>
              <strong>3. Building a 3-Event College Lineup:</strong> Pairing the 100/200 Breast with a drop in the <strong>200 IM</strong> (currently <code>1:58.40</code>) gives Penn State a three-event Big Ten scorer alongside Medley Relay breaststroke legs.
            </div>
          </div>

          <!-- UPCOMING TARGET MEETS -->
          <table style="width:100%;border-collapse:collapse;font-size:12px;text-align:left;margin-bottom:22px;">
            <thead>
              <tr style="background:#f1f5f9;">
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">Target Meet / Deadline</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">Date &amp; Location</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">Countdown</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">Where James Stands</th>
              </tr>
            </thead>
            <tbody>{''.join(countdown_rows)}</tbody>
          </table>

          <!-- 4. PENN STATE FALL 2028 DEPTH & NEWS -->
          <h2 style="font-size:16px;margin:24px 0 10px;color:#0f172a;border-bottom:2px solid #1e3a8a;padding-bottom:6px;">
            4. Penn State Men's Swimming: Where James Fits in Fall 2028
          </h2>
          <p style="font-size:12.5px;color:#475569;margin:0 0 10px;">
            Projected Fall 2028 breaststroke depth chart (excluding Spring '27 graduates Toni Slavica and Alex Karahalis):
          </p>
          <table style="width:100%;border-collapse:collapse;font-size:13px;text-align:left;margin-bottom:10px;">
            <thead>
              <tr style="background:#eff6ff;">
                <th style="padding:8px;border-bottom:1px solid #bfdbfe;">Rank</th>
                <th style="padding:8px;border-bottom:1px solid #bfdbfe;">Swimmer</th>
                <th style="padding:8px;border-bottom:1px solid #bfdbfe;">Class ('28–29)</th>
                <th style="padding:8px;border-bottom:1px solid #bfdbfe;">100 Breast</th>
                <th style="padding:8px;border-bottom:1px solid #bfdbfe;">200 Breast</th>
                <th style="padding:8px;border-bottom:1px solid #bfdbfe;">Context</th>
              </tr>
            </thead>
            <tbody>{''.join(psu_ladder_rows)}</tbody>
          </table>
          <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:6px;padding:10px 12px;font-size:12px;color:#334155;margin-bottom:12px;">
            <strong>Incoming Fall '28 Classmates:</strong> {psu_class_pills}
          </div>
          {render_news_list(psu_news, "No new Penn State Men's Swimming releases posted this week.")}

          <!-- 5. WHO TO WATCH: NORCAL, BIG TEN & NATIONAL RIVALS -->
          <h2 style="font-size:16px;margin:24px 0 10px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
            5. Who to Watch: Local NorCal &amp; Class of 2028 Rivals
          </h2>

          <div style="font-size:13px;font-weight:700;color:#0f172a;margin:10px 0 6px;">
            A. NorCal / Pacific Swimming Peers (100 Y Breast &mdash; Live Tracked)
          </div>
          <table style="width:100%;border-collapse:collapse;font-size:12px;text-align:left;margin-bottom:16px;">
            <thead>
              <tr style="background:#f1f5f9;">
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">Rank</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">Swimmer</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">Club</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">100 Breast</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">50 / 50 Splits</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">vs. James ({pb_100y_str})</th>
              </tr>
            </thead>
            <tbody>{''.join(norcal_rows)}</tbody>
          </table>

          <div style="font-size:13px;font-weight:700;color:#0f172a;margin:12px 0 6px;">
            B. National Class of 2028 Peers (Live Tracked &bull; Yellow = Future Big Ten Rival)
          </div>
          <table style="width:100%;border-collapse:collapse;font-size:12px;text-align:left;margin-bottom:14px;">
            <thead>
              <tr style="background:#f1f5f9;">
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">Rank</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">Swimmer</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">College Commit</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">100 Breast</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">200 Breast</th>
                <th style="padding:7px 8px;border-bottom:1px solid #cbd5e1;">100 Br vs. James</th>
              </tr>
            </thead>
            <tbody>{''.join(nat28_rows)}</tbody>
          </table>

          {breakout_html}

          {live_1516_html}

          <div style="font-size:13px;font-weight:700;color:#0f172a;margin:16px 0 6px;">
            Boys Recruiting &amp; Pacific Swimming Headlines
          </div>
          {render_news_list(comp_news, "No new boys' recruiting headlines matched this week.")}

          <!-- APPENDIX: REFERENCE TABLES -->
          <div style="margin-top:28px;padding-top:18px;border-top:2px dashed #cbd5e1;">
            <div style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#64748b;margin-bottom:10px;">
              Appendix: Reference Math &amp; Full Event Sheet
            </div>

            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:12px 14px;margin-bottom:16px;">
              <div style="font-size:13px;font-weight:700;color:#0f172a;margin-bottom:4px;">
                How Swimcloud Recruiting Index ({current_pi:.2f}) Is Calculated
              </div>
              <p style="font-size:12px;color:#475569;margin:0 0 10px;line-height:1.45;">
                Swimcloud scores every event on a 1–100 scale (<strong>lower = faster</strong>; 1.00 = NCAA D1 standard) and combines a swimmer's top 4 distinct events. Dropping <code>100 Y Breast</code> to <code>55.00</code> and <code>200 Y Breast</code> to <code>2:02.50</code> improves James's composite score from <strong>{current_pi:.2f}</strong> to <strong>{sim_pi:.2f}</strong>.
              </p>
              <table style="width:100%;border-collapse:collapse;">
                <tr>{slot_cards}</tr>
              </table>
            </div>

            <div style="font-size:13px;font-weight:700;color:#0f172a;margin-bottom:6px;">
              Complete Personal Best &amp; National Cut Sheet (All 5 Strokes)
            </div>
            <table style="width:100%;border-collapse:collapse;font-size:12.5px;text-align:left;">
              <thead>
                <tr style="background:#f1f5f9;">
                  <th style="padding:8px 10px;border-bottom:1px solid #cbd5e1;">Event</th>
                  <th style="padding:8px 10px;border-bottom:1px solid #cbd5e1;">Best Time</th>
                  <th style="padding:8px 10px;border-bottom:1px solid #cbd5e1;">15–16 Tier</th>
                  <th style="padding:8px 10px;border-bottom:1px solid #cbd5e1;">Championship &amp; Olympic Trials Cuts</th>
                </tr>
              </thead>
              <tbody>{''.join(all_stroke_rows)}</tbody>
            </table>
          </div>

          <p style="margin-top:20px;font-size:11px;color:#94a3b8;">
            Automated Monday Digest &bull; Data from Swimcloud (ID {SWIMCLOUD_SWIMMER_ID}), SwimSwam (Boys/Men's), GoPSUsports, SwimStandards, ScoreMeUp, and USA Swimming (2026–2028 &amp; 2028 Olympic Trials).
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
    msg["Subject"] = f"Weekly Swim & PSU Report: {SWIMMER_NAME} | Index {current_pi:.2f} ({date_label})"
    msg["From"] = smtp_user
    msg["To"] = recipient

    msg.attach(MIMEText("View this report in an HTML-capable email client.", "plain"))
    msg.attach(MIMEText(html_body, "html"))

    context = ssl.create_default_context()
    with smtplib.SMTP_SSL(smtp_host, 465, context=context, timeout=30) as server:
        server.login(smtp_user, smtp_pass)
        server.sendmail(smtp_user, [recipient], msg.as_string())
    print(f"[OK] Sent redesigned Monday swim report (Index {current_pi:.2f}) to {recipient}")


def main() -> None:
    history = load_history()
    last_run = history["runs"][-1] if history["runs"] else {}
    previous_pbs = last_run.get("pbs", BASELINE_PBS)
    previous_rivals = last_run.get("rivals", {})
    previous_breakouts = last_run.get("breakouts", [])
    previous_pi = last_run.get("power_index")

    scraped = scrape_all_competitive_data()
    current_pbs = merge_with_baseline(scraped["james_times"])
    current_rivals = scraped["rival_pbs"]
    breakout_rivals = scraped["breakout_rivals"]
    comp_news = gather_competition_news()
    psu_news = gather_penn_state_news()

    html, current_pi = build_html_report(
        current_pbs=current_pbs,
        previous_pbs=previous_pbs,
        current_rivals=current_rivals,
        previous_rivals=previous_rivals,
        live_top_15_16=scraped["live_top_15_16"],
        breakout_rivals=breakout_rivals,
        previous_breakouts=previous_breakouts,
        recent_meets=scraped["recent_meets"],
        comp_news=comp_news,
        psu_news=psu_news,
        previous_pi=previous_pi,
        official_swimcloud_pi=scraped["official_swimcloud_pi"],
        data_source_label=scraped["data_source_label"],
    )

    history["runs"].append(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "power_index": current_pi,
            "pbs": current_pbs,
            "rivals": current_rivals,
            "breakouts": [b["name"] for b in breakout_rivals],
        }
    )
    save_history(history)
    send_email(html, current_pi)


if __name__ == "__main__":
    main()
