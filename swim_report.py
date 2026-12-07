import argparse
import hashlib
import json
import os
import re
import smtplib
import ssl
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

# ---------------------------------------------------------------------------
# Paths & Core Endpoints
# ---------------------------------------------------------------------------
CONFIG_FILE = Path("swimmers.json")
DATA_DIR = Path("data")
HISTORY_DIR = DATA_DIR / "history"
SWIMCLOUD_IDS_FILE = DATA_DIR / "swimcloud_ids.json"
SITE_DIR = Path("docs")

SWIMCLOUD_BASE = "https://www.swimcloud.com"
SWIMSTANDARDS_BASE = "https://swimstandards.com"
USAS_EVENT_RANK_URL = "https://data.usaswimming.org/datahub/usas/timeseventrank"
SCOREMEUP_BASE = "https://www.scoremeup.com/countries/USA/rankings"
PSU_NEWS_URL = "https://gopsusports.com/sports/mens-swimming-and-diving/news"
SWIMSWAM_PSU_RSS = "https://swimswam.com/tag/penn-state-swimming-and-diving/feed/"
SWIMSWAM_BIGTEN_RSS = "https://swimswam.com/tag/big-ten/feed/"
SWIMSWAM_RECRUITING_RSS = "https://swimswam.com/tag/college-recruiting/feed/"

NEWS_MAX_AGE_DAYS = 45
DEFAULT_TRIGGERS = ["pb", "cut", "pi", "rank", "rival"]

LSC_CLUB_KEYWORDS: dict[str, list[str]] = {
    "PC": [
        "quicksilver", "qss", "santa clara", "scsc", "de anza", "daca",
        "palo alto", "pasa", "alto", "crow canyon", "crow", "terrapins", "tera",
        "pleasanton", "pls", "orinda", "oaq", "san ramon", "srva", "walnut creek",
        "wcab", "almaden", "peak", "south bay", "morgan hill", "mako", "neptune",
        "north bay", "marin", "sunnyvale", "los altos", "menlo", "burlingame",
        "san mateo", "fog city", "pacific", "california capital", "cca", "sierra marlins",
        "smst", "dart", "davis", "woodland", "napa", "vallejo", "el cerrito",
    ],
}

# ---------------------------------------------------------------------------
# Swimcloud Power Index Base Standards (Boys & Girls 2028 Standards)
# ---------------------------------------------------------------------------
SWIMCLOUD_BASE_SECONDS: dict[str, dict[str, float]] = {
    "M": {
        "50 Y Breast": 24.35, "100 Y Breast": 52.39, "200 Y Breast": 113.99,
        "50 L Breast": 27.69, "100 L Breast": 60.89, "200 L Breast": 131.49,
        "50 Y Free": 19.49, "100 Y Free": 42.39, "200 Y Free": 93.19, "500 Y Free": 256.89,
        "1000 Y Free": 534.99, "1650 Y Free": 895.99,
        "50 L Free": 22.39, "100 L Free": 48.79, "200 L Free": 107.49, "400 L Free": 229.99,
        "100 Y IM": 49.49, "200 Y IM": 103.89, "400 Y IM": 223.19, "200 L IM": 119.39, "400 L IM": 255.49,
        "50 L Fly": 23.59, "100 Y Fly": 46.09, "200 Y Fly": 102.39, "100 L Fly": 52.49, "200 L Fly": 116.89,
        "50 Y Back": 21.89, "50 L Back": 25.19, "100 Y Back": 46.69, "100 L Back": 53.89, "200 Y Back": 102.39, "200 L Back": 117.49,
    },
    "F": {
        "50 Y Breast": 27.49, "100 Y Breast": 59.39, "200 Y Breast": 128.49,
        "50 L Breast": 31.19, "100 L Breast": 68.19, "200 L Breast": 147.29,
        "50 Y Free": 22.09, "100 Y Free": 47.99, "200 Y Free": 104.29, "500 Y Free": 284.99,
        "1000 Y Free": 589.99, "1650 Y Free": 985.99,
        "50 L Free": 25.19, "100 L Free": 54.69, "200 L Free": 118.69, "400 L Free": 250.49,
        "100 Y IM": 55.29, "200 Y IM": 116.29, "400 Y IM": 248.49, "200 L IM": 131.89, "400 L IM": 280.49,
        "50 L Fly": 26.29, "100 Y Fly": 51.89, "200 Y Fly": 114.69, "100 L Fly": 58.69, "200 L Fly": 129.89,
        "50 Y Back": 24.49, "50 L Back": 28.19, "100 Y Back": 52.19, "100 L Back": 59.89, "200 Y Back": 113.49, "200 L Back": 129.69,
    },
}

# ---------------------------------------------------------------------------
# USA Swimming Motivational, National, Big Ten & 2028 Olympic Trials Cuts
# ---------------------------------------------------------------------------
MOTIVATIONAL_CUTS: dict[tuple[str, str], dict[str, dict[str, str]]] = {
    ("M", "13-14"): {
        "50 Y Free": {"AAAA": "22.29", "AAA": "23.39", "AA": "24.39", "A": "25.49"},
        "100 Y Free": {"AAAA": "48.69", "AAA": "50.99", "AA": "53.29", "A": "55.59"},
        "200 Y Free": {"AAAA": "1:46.59", "AAA": "1:51.69", "AA": "1:56.79", "A": "2:01.79"},
        "500 Y Free": {"AAAA": "4:48.49", "AAA": "5:02.19", "AA": "5:15.99", "A": "5:29.69"},
        "100 Y Back": {"AAAA": "53.99", "AAA": "56.49", "AA": "59.09", "A": "1:01.69"},
        "200 Y Back": {"AAAA": "1:57.29", "AAA": "2:02.89", "AA": "2:08.49", "A": "2:14.09"},
        "100 Y Breast": {"AAAA": "1:00.89", "AAA": "1:03.79", "AA": "1:06.69", "A": "1:09.59"},
        "200 Y Breast": {"AAAA": "2:12.69", "AAA": "2:18.99", "AA": "2:25.29", "A": "2:31.59"},
        "100 Y Fly": {"AAAA": "53.19", "AAA": "55.69", "AA": "58.29", "A": "1:00.79"},
        "200 Y Fly": {"AAAA": "1:58.59", "AAA": "2:04.29", "AA": "2:09.89", "A": "2:15.59"},
        "200 Y IM": {"AAAA": "1:58.99", "AAA": "2:04.69", "AA": "2:10.39", "A": "2:15.99"},
        "400 Y IM": {"AAAA": "4:14.49", "AAA": "4:26.59", "AA": "4:38.69", "A": "4:50.89"},
    },
    ("M", "15-16"): {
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
        "200 Y Fly": {"AAAA": "1:52.29", "AAA": "1:57.69", "AA": "2:02.99", "A": "2:08.39"},
        "100 Y Back": {"AAAA": "51.09", "AAA": "53.49", "AA": "55.99", "A": "58.39"},
        "200 Y Back": {"AAAA": "1:51.39", "AAA": "1:56.69", "AA": "2:01.99", "A": "2:07.29"},
    },
    ("M", "17-18"): {
        "50 Y Breast": {"AAAA": "25.89", "AAA": "27.09", "AA": "28.29", "A": "29.49"},
        "100 Y Breast": {"AAAA": "56.19", "AAA": "58.79", "AA": "1:01.49", "A": "1:04.09"},
        "200 Y Breast": {"AAAA": "2:02.49", "AAA": "2:08.29", "AA": "2:14.09", "A": "2:19.99"},
        "100 L Breast": {"AAAA": "1:04.49", "AAA": "1:07.49", "AA": "1:10.59", "A": "1:13.69"},
        "200 L Breast": {"AAAA": "2:20.89", "AAA": "2:27.59", "AA": "2:34.29", "A": "2:40.99"},
    },
    ("F", "13-14"): {
        "50 Y Free": {"AAAA": "24.09", "AAA": "25.19", "AA": "26.39", "A": "27.49"},
        "100 Y Free": {"AAAA": "52.19", "AAA": "54.69", "AA": "57.19", "A": "59.69"},
        "200 Y Free": {"AAAA": "1:53.19", "AAA": "1:58.59", "AA": "2:03.99", "A": "2:09.39"},
        "500 Y Free": {"AAAA": "5:02.39", "AAA": "5:16.79", "AA": "5:31.19", "A": "5:45.59"},
        "100 Y Back": {"AAAA": "57.49", "AAA": "1:00.19", "AA": "1:02.89", "A": "1:05.69"},
        "200 Y Back": {"AAAA": "2:04.29", "AAA": "2:10.19", "AA": "2:16.09", "A": "2:21.99"},
        "100 Y Breast": {"AAAA": "1:05.69", "AAA": "1:08.79", "AA": "1:11.89", "A": "1:14.99"},
        "200 Y Breast": {"AAAA": "2:21.79", "AAA": "2:28.59", "AA": "2:35.29", "A": "2:42.09"},
        "100 Y Fly": {"AAAA": "56.99", "AAA": "59.69", "AA": "1:02.39", "A": "1:05.09"},
        "200 Y Fly": {"AAAA": "2:06.29", "AAA": "2:12.29", "AA": "2:18.29", "A": "2:24.29"},
        "200 Y IM": {"AAAA": "2:06.69", "AAA": "2:12.69", "AA": "2:18.69", "A": "2:24.79"},
        "400 Y IM": {"AAAA": "4:29.59", "AAA": "4:42.39", "AA": "4:55.19", "A": "5:08.09"},
    },
    ("F", "15-16"): {
        "50 Y Free": {"AAAA": "23.59", "AAA": "24.69", "AA": "25.79", "A": "26.89"},
        "100 Y Free": {"AAAA": "50.99", "AAA": "53.39", "AA": "55.89", "A": "58.29"},
        "200 Y Free": {"AAAA": "1:50.29", "AAA": "1:55.49", "AA": "2:00.79", "A": "2:05.99"},
        "500 Y Free": {"AAAA": "4:55.49", "AAA": "5:09.59", "AA": "5:23.59", "A": "5:37.69"},
        "100 Y Back": {"AAAA": "55.59", "AAA": "58.19", "AA": "1:00.89", "A": "1:03.49"},
        "200 Y Back": {"AAAA": "2:00.39", "AAA": "2:06.09", "AA": "2:11.89", "A": "2:17.59"},
        "100 Y Breast": {"AAAA": "1:03.89", "AAA": "1:06.89", "AA": "1:09.99", "A": "1:12.99"},
        "200 Y Breast": {"AAAA": "2:17.99", "AAA": "2:24.49", "AA": "2:31.09", "A": "2:37.69"},
        "100 Y Fly": {"AAAA": "55.29", "AAA": "57.89", "AA": "1:00.49", "A": "1:03.19"},
        "200 Y Fly": {"AAAA": "2:02.49", "AAA": "2:08.29", "AA": "2:14.09", "A": "2:19.99"},
        "200 Y IM": {"AAAA": "2:03.39", "AAA": "2:09.19", "AA": "2:15.09", "A": "2:20.99"},
        "400 Y IM": {"AAAA": "4:22.49", "AAA": "4:34.99", "AA": "4:47.49", "A": "4:59.99"},
    },
}

DEFAULT_NATIONAL_STANDARDS: dict[str, dict[str, dict[str, str]]] = {
    "M": {
        "50 Y Breast": {"Futures (SCY)": "26.29", "Summer Juniors (SCY)": "25.29"},
        "100 Y Breast": {
            "Sectionals (SCY)": "59.89", "Futures (SCY)": "57.99",
            "Winter Juniors Bonus (SCY)": "57.99", "Big Ten Recruiting Benchmark": "55.60",
            "Winter Juniors (SCY)": "55.49", "Summer Juniors (SCY)": "54.79",
            "U.S. Open (SCY)": "53.79", "Toyota Nationals (SCY)": "52.89",
        },
        "200 Y Breast": {
            "Sectionals (SCY)": "2:11.69", "Futures (SCY)": "2:07.99",
            "Winter Juniors Bonus (SCY)": "2:07.99", "Winter Juniors (SCY)": "2:01.59",
            "Big Ten Recruiting Benchmark": "2:00.50", "Summer Juniors (SCY)": "1:59.69",
            "U.S. Open (SCY)": "1:57.49", "Toyota Nationals (SCY)": "1:55.49",
        },
        "50 L Breast": {
            "Futures (LCM)": "30.89", "Summer Juniors (LCM)": "29.59",
            "U.S. Open (LCM)": "28.79", "2028 U.S. Olympic Trials": "28.09",
        },
        "100 L Breast": {
            "Sectionals (LCM)": "1:09.89", "Futures (LCM)": "1:08.19",
            "Winter Juniors (LCM)": "1:05.89", "Summer Juniors (LCM)": "1:04.79",
            "U.S. Open (LCM)": "1:03.29", "2028 U.S. Olympic Trials": "1:01.89",
        },
        "200 L Breast": {
            "Sectionals (LCM)": "2:33.49", "Futures (LCM)": "2:29.09",
            "Winter Juniors (LCM)": "2:24.09", "Summer Juniors (LCM)": "2:22.39",
            "2028 U.S. Olympic Trials": "2:15.39",
        },
        "50 Y Free": {"Sectionals (SCY)": "21.69", "Futures (SCY)": "21.19", "Winter Juniors (SCY)": "20.49"},
        "100 Y Free": {"Sectionals (SCY)": "47.39", "Futures (SCY)": "46.39", "Winter Juniors (SCY)": "44.89"},
        "200 Y Free": {"Sectionals (SCY)": "1:43.49", "Futures (SCY)": "1:40.99", "Winter Juniors (SCY)": "1:38.29"},
        "500 Y Free": {"Sectionals (SCY)": "4:41.99", "Futures (SCY)": "4:34.99", "Winter Juniors (SCY)": "4:27.99"},
        "100 L Free": {"2028 U.S. Olympic Trials": "49.79"},
        "100 Y Fly": {"Sectionals (SCY)": "51.89", "Futures (SCY)": "50.49", "Winter Juniors (SCY)": "48.89"},
        "200 Y Fly": {"Sectionals (SCY)": "1:55.49", "Futures (SCY)": "1:52.19", "Winter Juniors (SCY)": "1:48.49"},
        "50 L Fly": {"2028 U.S. Olympic Trials": "23.99"},
        "100 Y Back": {"Sectionals (SCY)": "52.69", "Futures (SCY)": "51.19", "Winter Juniors (SCY)": "49.39"},
        "200 Y Back": {"Sectionals (SCY)": "1:54.89", "Futures (SCY)": "1:51.49", "Winter Juniors (SCY)": "1:47.69"},
        "200 Y IM": {"Sectionals (SCY)": "1:56.89", "Futures (SCY)": "1:53.89", "Winter Juniors (SCY)": "1:49.99"},
        "400 Y IM": {"Sectionals (SCY)": "4:10.49", "Futures (SCY)": "4:03.49", "Winter Juniors (SCY)": "3:55.19"},
        "200 L IM": {"2028 U.S. Olympic Trials": "2:02.59"},
    },
    "F": {
        "50 Y Free": {"Sectionals (SCY)": "24.19", "Futures (SCY)": "23.59", "Winter Juniors (SCY)": "22.89"},
        "100 Y Free": {"Sectionals (SCY)": "52.49", "Futures (SCY)": "51.19", "Winter Juniors (SCY)": "49.69"},
        "200 Y Free": {"Sectionals (SCY)": "1:53.49", "Futures (SCY)": "1:50.69", "Winter Juniors (SCY)": "1:47.49"},
        "500 Y Free": {"Sectionals (SCY)": "5:04.49", "Futures (SCY)": "4:56.99", "Winter Juniors (SCY)": "4:48.49"},
        "100 Y Back": {"Sectionals (SCY)": "57.69", "Futures (SCY)": "56.09", "Winter Juniors (SCY)": "54.29"},
        "200 Y Back": {"Sectionals (SCY)": "2:04.89", "Futures (SCY)": "2:01.29", "Winter Juniors (SCY)": "1:57.29"},
        "100 Y Breast": {"Sectionals (SCY)": "1:06.29", "Futures (SCY)": "1:04.29", "Winter Juniors (SCY)": "1:01.99"},
        "200 Y Breast": {"Sectionals (SCY)": "2:23.49", "Futures (SCY)": "2:19.19", "Winter Juniors (SCY)": "2:14.29"},
        "100 Y Fly": {"Sectionals (SCY)": "57.19", "Futures (SCY)": "55.59", "Winter Juniors (SCY)": "53.79"},
        "200 Y Fly": {"Sectionals (SCY)": "2:06.89", "Futures (SCY)": "2:03.19", "Winter Juniors (SCY)": "1:59.19"},
        "200 Y IM": {"Sectionals (SCY)": "2:07.49", "Futures (SCY)": "2:03.89", "Winter Juniors (SCY)": "1:59.79"},
        "400 Y IM": {"Sectionals (SCY)": "4:31.99", "Futures (SCY)": "4:24.19", "Winter Juniors (SCY)": "4:15.49"},
        "100 L Breast": {"Futures (LCM)": "1:13.89", "Winter Juniors (LCM)": "1:11.49", "2028 U.S. Olympic Trials": "1:08.49"},
        "100 L Free": {"Futures (LCM)": "58.19", "Winter Juniors (LCM)": "56.49", "2028 U.S. Olympic Trials": "54.79"},
    },
}

CHAMPIONSHIP_MEET_DEFINITIONS: list[dict[str, Any]] = [
    {"id": "winter_jr_2026", "name": "2026 Speedo Winter Junior Championships – West", "date": date(2026, 12, 9), "end_date": date(2026, 12, 12), "location": "Austin, TX", "status": "Qualified (100m Breast)"},
    {"id": "futures_2027", "name": "2027 TYR Futures Championships (Long Course)", "date": date(2027, 7, 28), "end_date": date(2027, 7, 31), "location": "Multi-Site (West)", "status": "Qualified (50 / 100 / 200 Breast)"},
    {"id": "summer_jr_2027", "name": "2027 Speedo Summer Junior Nationals (Long Course)", "date": date(2027, 8, 2), "end_date": date(2027, 8, 6), "location": "Huntsville, AL", "status": "Qualified (50m & 100m Breast)"},
    {"id": "winter_jr_2027", "name": "2027 Speedo Winter Junior Championships (Short Course)", "date": date(2027, 12, 8), "end_date": date(2027, 12, 11), "location": "West Site (TBD)", "status": "0.43s away in 100y Breast (Senior Taper)"},
    {"id": "trials_window_2028", "name": "2028 U.S. Olympic Trials Qualifying Window Closes", "date": date(2028, 5, 30), "end_date": date(2028, 5, 30), "location": "Window Open (Dec 2, 2026 – May 30, 2028)", "status": "1.11s away in 50m Breast (28.09 cut)"},
    {"id": "olympic_trials_2028", "name": "2028 U.S. Olympic Team Trials (Long Course)", "date": date(2028, 6, 9), "end_date": date(2028, 6, 17), "location": "Indianapolis, IN (Lucas Oil Stadium)", "status": "Summer Before Penn State"},
]


# ---------------------------------------------------------------------------
# Dynamic Swimcloud ID Cache & Table-Time Lookup
# ---------------------------------------------------------------------------
def normalize_swimmer_key(name: str) -> str:
    cleaned = re.sub(r"\(.*?\)", "", name or "")
    cleaned = re.sub(r"[^a-zA-Z\s\-']", "", cleaned)
    return " ".join(cleaned.lower().split()).strip()


def load_swimcloud_id_cache() -> dict[str, str]:
    if SWIMCLOUD_IDS_FILE.exists():
        try:
            data = json.loads(SWIMCLOUD_IDS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {normalize_swimmer_key(k): str(v).strip() for k, v in data.items() if str(v).strip().isdigit()}
        except Exception:
            pass
    return {}


def save_swimcloud_id_cache(id_cache: dict[str, str]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    clean_map = {k: v for k, v in sorted(id_cache.items()) if k and str(v).isdigit() and str(v) != "0000000"}
    SWIMCLOUD_IDS_FILE.write_text(json.dumps(clean_map, indent=2), encoding="utf-8")


def register_swimcloud_id(id_cache: dict[str, str], name: str, sc_id: str | int | None) -> None:
    sid = str(sc_id or "").strip()
    key = normalize_swimmer_key(name)
    if key and sid.isdigit() and sid != "0000000":
        id_cache[key] = sid


def harvest_swimcloud_links_from_soup(soup: BeautifulSoup, id_cache: dict[str, str]) -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    for a in soup.select("a[href*='/swimmer/']"):
        href = a.get("href", "")
        m = re.search(r"/swimmer/(\d+)/?", href)
        if not m:
            continue
        sid = m.group(1)
        txt = " ".join(a.get_text(" ", strip=True).split())
        if len(txt) < 3 or txt.isdigit():
            continue
        parent_txt = " ".join((a.parent.get_text(" ", strip=True) if a.parent else "").split())
        register_swimcloud_id(id_cache, txt, sid)
        found.append((normalize_swimmer_key(txt), sid, parent_txt.lower()))
    return found


def lookup_swimcloud_id_for_swimmer(
    page: Any,
    name: str,
    club_hint: str,
    id_cache: dict[str, str],
) -> str | None:
    clean_name = " ".join(re.sub(r"\(.*?\)", "", name or "").split()).strip()
    key = normalize_swimmer_key(clean_name)
    if not key:
        return None
    if key in id_cache:
        return id_cache[key]

    queries: list[str] = []
    clean_club = " ".join(re.sub(r"\(.*?\)", "", club_hint or "").split()).strip()
    if clean_club and clean_club.lower() not in {"usa swimming", "—"}:
        queries.append(f"{clean_name} {clean_club}")
    queries.append(clean_name)

    name_tokens = [t for t in key.split() if len(t) > 1]
    club_tokens = [t for t in re.sub(r"[^a-z0-9\s]", "", clean_club.lower()).split() if len(t) > 2]

    for q_str in queries:
        try:
            q_enc = urllib.parse.quote(q_str)
            resp = page.goto(f"{SWIMCLOUD_BASE}/search/?q={q_enc}", wait_until="domcontentloaded", timeout=12000)
            page.wait_for_timeout(1200)
            html = page.content()
            if (resp and resp.status in {403, 503}) or is_cloudflare_blocked(html):
                return None

            soup = BeautifulSoup(html, "lxml")
            candidates = harvest_swimcloud_links_from_soup(soup, id_cache)

            best_sid: str | None = None
            best_score = -1
            for cand_key, cand_sid, ctx_text in candidates:
                if not all(tok in cand_key for tok in name_tokens):
                    continue
                score = 10 if cand_key == key else 5
                if club_tokens:
                    score += sum(3 for ctok in club_tokens if ctok in ctx_text)
                if score > best_score:
                    best_score = score
                    best_sid = cand_sid

            if best_sid:
                id_cache[key] = best_sid
                return best_sid
        except Exception:
            continue

    return id_cache.get(key)


def resolve_table_swimmer_ids(
    page: Any,
    candidates: list[dict[str, str]],
    id_cache: dict[str, str],
    max_lookups: int = 25,
) -> None:
    """Resolve Swimcloud IDs specifically for swimmers appearing in rendered tables."""
    lookups_done = 0
    seen_keys: set[str] = set()

    for c in candidates:
        raw_name = c.get("name", "")
        explicit_id = str(c.get("swimcloud_id") or "").strip()
        if explicit_id.isdigit() and explicit_id != "0000000":
            register_swimcloud_id(id_cache, raw_name, explicit_id)
            continue

        key = normalize_swimmer_key(raw_name)
        if not key or key in seen_keys or key in id_cache:
            continue
        seen_keys.add(key)

        if lookups_done >= max_lookups:
            break

        found = lookup_swimcloud_id_for_swimmer(page, raw_name, c.get("club", ""), id_cache)
        lookups_done += 1
        if found:
            print(f"[ID] Matched Swimcloud ID {found} for '{raw_name}'")


def render_swimmer_link(
    display_name: str,
    id_cache: dict[str, str],
    explicit_id: str | int | None = None,
    bold: bool = True,
) -> str:
    sid = str(explicit_id or "").strip()
    if not (sid.isdigit() and sid != "0000000"):
        sid = id_cache.get(normalize_swimmer_key(display_name), "")
    inner = f"<strong>{display_name}</strong>" if bold else display_name
    if sid.isdigit() and sid != "0000000":
        return f"<a class='swimmer-link' href='{SWIMCLOUD_BASE}/swimmer/{sid}/' target='_blank' rel='noopener noreferrer'>{inner}</a>"
    return inner


# ---------------------------------------------------------------------------
# Time Math, Points & Event Auto-Detection
# ---------------------------------------------------------------------------
def clean_leaderboard_text(raw: str) -> str:
    cleaned = re.sub(r"\\+", "", raw or "")
    return " ".join(cleaned.split()).strip()


def _extract_time_string(raw_value: Any) -> str:
    """Extract a clean time string from a str, int/float, or nested dict."""
    if raw_value is None:
        return ""
    if isinstance(raw_value, dict):
        return _extract_time_string(raw_value.get("time"))
    if isinstance(raw_value, (int, float)):
        return str(raw_value)
    if isinstance(raw_value, str):
        return raw_value.strip()
    return ""


def time_to_seconds(time_str: Any) -> float | None:
    raw = _extract_time_string(time_str)
    if not raw:
        return None
    cleaned = re.sub(r"[^\d:.]", "", raw)
    if not cleaned:
        return None
    parts = cleaned.split(":")
    try:
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        return float(parts[0])
    except ValueError:
        return None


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


def get_canonical_event(event_name: str) -> str:
    return re.sub(r"\s+[YLS]\s+", " ", event_name.strip(), flags=re.I)


def resolve_swimmer_age_group(swimmer: dict[str, Any], ref_date: date | None = None) -> str:
    dob_str = (swimmer.get("dob") or "").strip()
    if dob_str:
        try:
            dob = date.fromisoformat(dob_str)
            today = ref_date or date.today()
            age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
            if age <= 10:
                return "9-10"
            if age <= 12:
                return "11-12"
            if age <= 14:
                return "13-14"
            if age <= 16:
                return "15-16"
            return "17-18"
        except ValueError:
            pass
    return str(swimmer.get("age_group", "15-16"))


def event_to_usas_label(event_name: str) -> tuple[str, str]:
    parts = event_name.strip().split()
    dist = parts[0]
    course = "LCM" if parts[1].upper() == "L" else ("SCM" if parts[1].upper() == "S" else "SCY")
    stroke_map = {
        "free": "Freestyle", "back": "Backstroke",
        "breast": "Breaststroke", "fly": "Butterfly", "im": "Individual Medley",
    }
    stroke = stroke_map.get(parts[2].lower(), parts[2].title())
    return f"{dist} {stroke}", course


def calc_event_points(event_name: str, time_sec: float | None, gender: str) -> float | None:
    base_map = SWIMCLOUD_BASE_SECONDS.get(gender.upper(), SWIMCLOUD_BASE_SECONDS["M"])
    if time_sec is None or time_sec <= 0 or event_name not in base_map:
        return None
    base = base_map[event_name]
    raw = (((time_sec / base) ** 3) - 1.0) * 100.0 + 1.0
    return round(min(100.0, max(1.0, raw)), 2)


def calculate_power_index(pbs: dict[str, dict[str, str]], gender: str) -> dict[str, Any]:
    best_by_canonical: dict[str, dict[str, Any]] = {}
    for ev, info in pbs.items():
        t_sec = time_to_seconds(info.get("time", ""))
        pts = calc_event_points(ev, t_sec, gender)
        if pts is None:
            continue
        canon = get_canonical_event(ev)
        entry = {"event": ev, "canonical": canon, "time": info["time"], "time_sec": t_sec, "points": pts}
        if canon not in best_by_canonical or pts < best_by_canonical[canon]["points"]:
            best_by_canonical[canon] = entry

    ranked = sorted(best_by_canonical.values(), key=lambda x: x["points"])
    weights = [1.00, 1.00, 0.25, 0.02]
    w_sum = 0.0
    slots: list[dict[str, Any]] = []
    for idx, w in enumerate(weights):
        if idx < len(ranked):
            item = ranked[idx]
            w_sum += item["points"] * w
            slots.append({"slot": idx + 1, "weight": f"{int(w * 100)}%", "event": item["event"], "time": item["time"], "points": item["points"]})
        else:
            w_sum += 100.00 * w
            slots.append({"slot": idx + 1, "weight": f"{int(w * 100)}%", "event": "—", "time": "—", "points": 100.00})
    return {"composite": round(w_sum / sum(weights), 2), "ranked_distinct": ranked, "slots": slots}


def resolve_pi_goal(swimmer: dict[str, Any], current_pi: float) -> tuple[float, str]:
    """Compute an active Recruiting Index goal (lower is stronger) that stays ahead of current_pi."""
    raw_goal = swimmer.get("pi_goal")
    if raw_goal is not None:
        try:
            explicit_goal = round(float(raw_goal), 2)
            if current_pi <= explicit_goal:
                return explicit_goal, f"Lower = stronger (Goal: {explicit_goal:.2f})"
            next_tier = round(max(1.0, explicit_goal - 0.50), 2)
            return next_tier, f"Lower = stronger (Beat {explicit_goal:.2f} goal; next: {next_tier:.2f})"
        except (TypeError, ValueError):
            pass

    base_goal = 18.60
    if current_pi <= base_goal:
        return base_goal, f"Lower = stronger (Goal: {base_goal:.2f})"

    next_goal = round(max(1.0, (int(current_pi * 2) / 2.0) - 0.50), 2)
    if next_goal >= current_pi:
        next_goal = round(max(1.0, current_pi - 0.50), 2)
    return next_goal, f"Lower = stronger (Beat {base_goal:.2f} goal; next: {next_goal:.2f})"


def select_hero_events(pbs: dict[str, dict[str, str]], gender: str) -> list[dict[str, Any]]:
    pi_info = calculate_power_index(pbs, gender)
    ranked = pi_info["ranked_distinct"]

    def _hero_sort_key(item: dict[str, Any]) -> tuple[int, float]:
        dist_str = item["canonical"].split(" ", 1)[0]
        is_non_50 = 0 if dist_str != "50" else 1
        return (is_non_50, item["points"])

    prioritized = sorted(ranked, key=_hero_sort_key)
    top_canons = [item["canonical"] for item in prioritized[:3]]
    if not top_canons:
        top_canons = [get_canonical_event(ev) for ev in list(pbs.keys())[:3]]

    hero_cards: list[dict[str, Any]] = []
    for idx, canon in enumerate(top_canons):
        parts = canon.split(" ", 1)
        dist, stroke_short = parts[0], parts[1] if len(parts) > 1 else ""
        scy_ev = f"{dist} Y {stroke_short}"
        lcm_ev = f"{dist} L {stroke_short}"
        hero_cards.append(
            {
                "rank": idx + 1,
                "canonical": canon,
                "scy_ev": scy_ev,
                "lcm_ev": lcm_ev,
                "scy_time": pbs.get(scy_ev, {}).get("time", "—"),
                "lcm_time": pbs.get(lcm_ev, {}).get("time", "—"),
                "scy_sec": time_to_seconds(pbs.get(scy_ev, {}).get("time", "")),
                "lcm_sec": time_to_seconds(pbs.get(lcm_ev, {}).get("time", "")),
            }
        )
    return hero_cards


def find_closest_olympic_trials_shot(pbs: dict[str, dict[str, str]], gender: str) -> dict[str, Any] | None:
    nat_table = DEFAULT_NATIONAL_STANDARDS.get(gender.upper(), DEFAULT_NATIONAL_STANDARDS["M"])
    best_shot: dict[str, Any] | None = None
    for ev, info in pbs.items():
        ot_str = nat_table.get(ev, {}).get("2028 U.S. Olympic Trials")
        if not ot_str:
            continue
        pb_s = time_to_seconds(info.get("time", ""))
        ot_s = time_to_seconds(ot_str)
        if pb_s is not None and ot_s is not None:
            gap = round(pb_s - ot_s, 2)
            if best_shot is None or gap < best_shot["gap"]:
                best_shot = {"event": ev, "pb": info["time"], "cut": ot_str, "gap": gap}
    return best_shot


def compute_achieved_cuts(
    pbs: dict[str, dict[str, str]],
    gender: str,
    age_group: str,
) -> set[str]:
    achieved: set[str] = set()
    mot_table = MOTIVATIONAL_CUTS.get((gender.upper(), age_group), {})
    nat_table = DEFAULT_NATIONAL_STANDARDS.get(gender.upper(), DEFAULT_NATIONAL_STANDARDS["M"])

    for ev, info in pbs.items():
        pb_s = time_to_seconds(info.get("time", ""))
        if pb_s is None:
            continue
        for tier, c_str in mot_table.get(ev, {}).items():
            c_s = time_to_seconds(c_str)
            if c_s is not None and pb_s <= c_s:
                achieved.add(f"{ev}|{tier}")
        for label, c_str in nat_table.get(ev, {}).items():
            if "Bonus" in label or "Benchmark" in label:
                continue
            c_s = time_to_seconds(c_str)
            if c_s is not None and pb_s <= c_s:
                achieved.add(f"{ev}|{label}")
    return achieved


# ---------------------------------------------------------------------------
# Head-to-Head Competition Window (Directly Above & Below Swimmer)
# ---------------------------------------------------------------------------
def build_competition_window(
    board: list[dict[str, str]],
    swimmer_name: str,
    swimmer_club: str,
    swimmer_pb_str: str,
    swimmer_id: str = "",
    above: int = 5,
    below: int = 5,
) -> tuple[list[dict[str, Any]], int | None]:
    pb_sec = time_to_seconds(swimmer_pb_str)
    if not board or pb_sec is None:
        return [], None

    deduped: list[dict[str, Any]] = []
    seen_names: set[str] = set()

    for r in board:
        t_s = time_to_seconds(r.get("time", ""))
        if t_s is None:
            continue
        name_key = clean_leaderboard_text(r["name"]).lower()
        if name_key in seen_names:
            continue
        seen_names.add(name_key)

        is_self = swimmer_name.lower() in name_key
        entry = {
            "rank": r.get("rank", ""),
            "name": clean_leaderboard_text(r["name"]),
            "swimcloud_id": swimmer_id if is_self else r.get("swimcloud_id", ""),
            "team": clean_leaderboard_text(r.get("team", "")),
            "lsc": r.get("lsc", ""),
            "time": r["time"],
            "time_sec": t_s,
            "date": r.get("date", ""),
            "is_self": is_self,
        }
        if is_self and pb_sec < t_s:
            entry["time"] = swimmer_pb_str
            entry["time_sec"] = pb_sec
        deduped.append(entry)

    deduped.sort(key=lambda x: x["time_sec"])

    first_raw_rank = int(re.sub(r"[^\d]", "", str(deduped[0]["rank"])) or 1)
    self_idx = next((i for i, e in enumerate(deduped) if e["is_self"]), None)

    if self_idx is None:
        insert_pos = next((i for i, e in enumerate(deduped) if e["time_sec"] > pb_sec), len(deduped))
        if insert_pos == 0 and first_raw_rank > 1:
            est_rank = f"#{max(1, first_raw_rank - 1)}"
        elif insert_pos < len(deduped):
            est_rank = f"~{first_raw_rank + insert_pos}"
        else:
            est_rank = f">{first_raw_rank + len(deduped) - 1}"
        deduped.insert(
            insert_pos,
            {
                "rank": est_rank,
                "name": swimmer_name,
                "swimcloud_id": swimmer_id,
                "team": swimmer_club,
                "lsc": "",
                "time": swimmer_pb_str,
                "time_sec": pb_sec,
                "date": "Current PB",
                "is_self": True,
            },
        )
        self_idx = insert_pos

    for idx, e in enumerate(deduped):
        raw_str = str(e["rank"])
        if raw_str.startswith(("Faster than ", "~", ">")):
            e["display_rank"] = raw_str
        elif raw_str.lstrip("#").isdigit():
            e["display_rank"] = f"#{raw_str.lstrip('#')}"
        else:
            e["display_rank"] = f"~{idx + 1}"
        e["delta_sec"] = round(e["time_sec"] - pb_sec, 2)

    faster_entries = [e for e in deduped[:self_idx] if not e["is_self"]]
    slower_entries = [e for e in deduped[self_idx + 1 :] if not e["is_self"]]

    take_above = min(above, len(faster_entries))
    take_below = min(below, len(slower_entries))
    if take_above < above and len(slower_entries) > take_below:
        take_below = min(len(slower_entries), above + below - take_above)
    elif take_below < below and len(faster_entries) > take_above:
        take_above = min(len(faster_entries), above + below - take_below)

    above_slice = faster_entries[-take_above:] if take_above > 0 else []
    below_slice = slower_entries[:take_below] if take_below > 0 else []
    window = above_slice + [deduped[self_idx]] + below_slice

    self_raw = str(deduped[self_idx]["rank"]).lstrip("#")
    true_rank = int(self_raw) if self_raw.isdigit() else None
    return window, true_rank


# ---------------------------------------------------------------------------
# Multi-Trigger Change Detection Engine
# ---------------------------------------------------------------------------
def detect_swimmer_changes(
    swimmer: dict[str, Any],
    current_pbs: dict[str, dict[str, str]],
    previous_pbs: dict[str, dict[str, str]],
    current_pi: float,
    previous_pi: float | None,
    current_cuts: set[str],
    previous_cuts: set[str],
    current_nat_rank: int | None,
    previous_nat_rank: int | None,
    current_lsc_peers: dict[str, str],
    previous_lsc_peers: dict[str, str],
    primary_event_label: str,
) -> dict[str, list[str]]:
    enabled = {t.strip().lower() for t in swimmer.get("notify_triggers", DEFAULT_TRIGGERS)}
    pi_threshold = float(swimmer.get("pi_threshold", 0.25))
    changes: dict[str, list[str]] = {"pb": [], "cut": [], "pi": [], "rank": [], "rival": []}

    if "pb" in enabled and previous_pbs:
        for ev, info in current_pbs.items():
            curr_s = time_to_seconds(info.get("time", ""))
            prev_s = time_to_seconds(previous_pbs.get(ev, {}).get("time", ""))
            if curr_s is not None and prev_s is not None and curr_s < prev_s:
                changes["pb"].append(
                    f"{ev}: {previous_pbs[ev]['time']} → {info['time']} (-{prev_s - curr_s:.2f}s)"
                )

    if "cut" in enabled and previous_pbs:
        for cut_token in sorted(current_cuts - previous_cuts):
            ev, label = cut_token.split("|", 1)
            pb_t = current_pbs.get(ev, {}).get("time", "")
            changes["cut"].append(f"{ev} ({pb_t}) — Unlocked {label} standard")

    if "pi" in enabled and previous_pi is not None:
        pi_drop = previous_pi - current_pi
        if pi_drop >= pi_threshold:
            changes["pi"].append(
                f"Recruiting Power Index improved by {pi_drop:.2f} pts ({previous_pi:.2f} → {current_pi:.2f})"
            )

    if "rank" in enabled and current_nat_rank is not None:
        if previous_nat_rank is None:
            changes["rank"].append(
                f"Ranked #{current_nat_rank} nationally in {primary_event_label}"
            )
        elif (previous_nat_rank - current_nat_rank) >= 3:
            changes["rank"].append(
                f"Climbed {previous_nat_rank - current_nat_rank} spots in USA National Rankings ({primary_event_label}: #{previous_nat_rank} → #{current_nat_rank})"
            )

    if "rival" in enabled and previous_lsc_peers:
        lsc = swimmer.get("lsc", "LSC").upper()
        for peer_name, new_t in current_lsc_peers.items():
            old_t = previous_lsc_peers.get(peer_name)
            if not old_t:
                continue
            new_s = time_to_seconds(new_t)
            old_s = time_to_seconds(old_t)
            if new_s is not None and old_s is not None and new_s < old_s:
                changes["rival"].append(
                    f"{lsc} Peer {peer_name} ({primary_event_label}): {old_t} → {new_t} (-{old_s - new_s:.2f}s)"
                )

    return {k: v for k, v in changes.items() if v}


# ---------------------------------------------------------------------------
# Live Scraping (Swimcloud, SwimStandards Profile, USA Swimming Data Hub, Fallback)
# ---------------------------------------------------------------------------
def is_cloudflare_blocked(html_text: str) -> bool:
    markers = ["just a moment...", "attention required! | cloudflare", "cf-browser-verification", "challenge-platform"]
    lower = html_text.lower()
    return any(m in lower for m in markers)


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
            "free": "Free", "freestyle": "Free", "back": "Back", "backstroke": "Back",
            "breast": "Breast", "breaststroke": "Breast", "fly": "Fly", "butterfly": "Fly", "im": "IM",
        }
        stroke_norm = s_map.get(stroke_raw.lower(), stroke_raw.title())
        c_upper = course_hint.upper()
        c_code = "L" if ("LCM" in c_upper or "50M" in c_upper) else ("S" if "SCM" in c_upper else "Y")
        return f"{dist} {c_code} {stroke_norm}"
    return None


def try_scrape_swimcloud(
    page: Any, swimmer_id: str, id_cache: dict[str, str]
) -> tuple[dict[str, dict[str, str]], float | None, str]:
    scraped_times: dict[str, dict[str, str]] = {}
    official_pi: float | None = None
    try:
        if not swimmer_id or swimmer_id == "0000000":
            return {}, None, "Live SwimStandards"

        resp_prof = page.goto(f"{SWIMCLOUD_BASE}/swimmer/{swimmer_id}/", wait_until="domcontentloaded", timeout=18000)
        page.wait_for_timeout(1800)
        prof_html = page.content()
        if (resp_prof and resp_prof.status in {403, 503}) or is_cloudflare_blocked(prof_html):
            return {}, None, "Live SwimStandards"

        prof_soup = BeautifulSoup(prof_html, "lxml")
        harvest_swimcloud_links_from_soup(prof_soup, id_cache)

        m_pi = re.search(r"Power\s*Index\s*[:\-]?\s*(\d{1,3}\.\d{2})", prof_soup.get_text(" ", strip=True), re.I)
        if m_pi:
            official_pi = float(m_pi.group(1))

        resp_times = page.goto(f"{SWIMCLOUD_BASE}/swimmer/{swimmer_id}/times/", wait_until="domcontentloaded", timeout=18000)
        page.wait_for_timeout(1800)
        times_html = page.content()
        if not ((resp_times and resp_times.status in {403, 503}) or is_cloudflare_blocked(times_html)):
            times_soup = BeautifulSoup(times_html, "lxml")
            harvest_swimcloud_links_from_soup(times_soup, id_cache)
            for row in times_soup.select("table tr"):
                cells = [c.get_text(" ", strip=True) for c in row.find_all(["td", "th"])]
                if len(cells) >= 2:
                    joined = " ".join(cells).upper()
                    c_hint = "LCM" if "LCM" in joined else ("SCM" if "SCM" in joined else "SCY")
                    norm_ev = normalize_swimcloud_event(cells[0], c_hint)
                    if norm_ev:
                        for cell in cells[1:4]:
                            if time_to_seconds(cell) is not None and re.search(r"\d+\.\d{2}", cell):
                                scraped_times[norm_ev] = {
                                    "time": re.sub(r"[^\d:.]", "", cell),
                                    "course": "LCM" if " L " in f" {norm_ev} " else "SCY",
                                    "stroke": detect_stroke(norm_ev),
                                }
                                break

        if scraped_times or official_pi is not None:
            return scraped_times, official_pi, f"Live Swimcloud (ID {swimmer_id})"
    except Exception as exc:
        print(f"[WARN] Swimcloud scrape skipped for {swimmer_id}: {exc}")
    return {}, None, "Live SwimStandards"


def parse_swimstandards_profile(page: Any, slug: str) -> tuple[dict[str, dict[str, str]], list[str]]:
    scraped_times: dict[str, dict[str, str]] = {}
    recent_meets: list[str] = []
    if not slug:
        return scraped_times, recent_meets
    try:
        page.goto(f"{SWIMSTANDARDS_BASE}/swimmer/{slug}", wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2000)
        soup = BeautifulSoup(page.content(), "lxml")
        for row in soup.select("table tr"):
            cells = [clean_leaderboard_text(c.get_text(" ", strip=True)) for c in row.find_all(["td", "th"])]
            if len(cells) >= 2:
                ev_raw, t_raw = cells[0], cells[1]
                if re.match(r"^\d+\s+[YLS]\s+(Free|Back|Breast|Fly|IM)$", ev_raw, re.I) and time_to_seconds(t_raw) is not None:
                    meet_name = cells[2] if len(cells) > 2 else ""
                    meet_date = cells[3] if len(cells) > 3 else ""
                    scraped_times[ev_raw] = {
                        "time": t_raw,
                        "course": "LCM" if " L " in f" {ev_raw.upper()} " else "SCY",
                        "stroke": detect_stroke(ev_raw),
                        "meet": meet_name,
                        "date": meet_date,
                    }
                    if meet_name:
                        recent_meets.append(f"{meet_name} ({meet_date or 'Recent'})")
    except Exception as exc:
        print(f"[WARN] SwimStandards scrape skipped for {slug}: {exc}")
    return scraped_times, list(dict.fromkeys(recent_meets))[:4]


def _extract_ranking_rows_from_html(html_text: str, lsc: str) -> list[dict[str, str]]:
    extracted: list[dict[str, str]] = []
    for tr in BeautifulSoup(html_text, "lxml").select("table tr, [role='row']"):
        cells = [clean_leaderboard_text(c.get_text(" ", strip=True)) for c in tr.find_all(["td", "th"])]
        if not cells:
            cells = [clean_leaderboard_text(c.get_text(" ", strip=True)) for c in tr.select("[role='gridcell'], [role='cell']")]
        if len(cells) < 4:
            continue
        rank_digits = re.sub(r"[^\d]", "", cells[0])
        if not rank_digits:
            continue
        time_val = ""
        name_val = cells[1]
        team_val = ""
        date_val = ""
        for cell in cells[2:]:
            if not time_val and re.match(r"^\d{1,2}:\d{2}\.\d{2}$|^\d{2}\.\d{2}$", cell):
                time_val = cell
            elif not date_val and re.match(r"^\d{1,2}/\d{1,2}/\d{2,4}$", cell):
                date_val = cell
            elif not team_val and not cell.isdigit() and len(cell) > 2:
                team_val = cell
        if name_val and time_to_seconds(time_val) is not None:
            extracted.append(
                {
                    "rank": rank_digits,
                    "name": name_val,
                    "time": time_val,
                    "lsc": lsc.upper(),
                    "team": team_val or "USA Swimming",
                    "date": date_val,
                }
            )
    return extracted


def _collect_virtualized_grid_rows(page: Any, lsc: str, max_scroll_steps: int = 18) -> list[dict[str, str]]:
    """Scroll a virtualized Data Hub table from top to bottom so off-screen rows are captured."""
    collected: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()

    def _harvest() -> int:
        added = 0
        for item in _extract_ranking_rows_from_html(page.content(), lsc):
            sig = (item["rank"], item["name"].lower(), item["time"])
            if sig not in seen:
                seen.add(sig)
                collected.append(item)
                added += 1
        return added

    try:
        page.evaluate(
            """() => {
                document.querySelectorAll('div, table, [role="grid"]').forEach(el => {
                    if (el.scrollHeight > el.clientHeight + 20) el.scrollTop = 0;
                });
                window.scrollTo(0, 0);
            }"""
        )
        page.wait_for_timeout(400)
    except Exception:
        pass

    _harvest()
    for _ in range(max_scroll_steps):
        try:
            moved = page.evaluate(
                """() => {
                    let scrolled = false;
                    document.querySelectorAll('div, table, [role="grid"]').forEach(el => {
                        if (el.scrollHeight > el.clientHeight + 20 && el.scrollTop + el.clientHeight < el.scrollHeight - 5) {
                            el.scrollTop += Math.max(280, Math.floor(el.clientHeight * 0.75));
                            scrolled = true;
                        }
                    });
                    if (!scrolled && (window.innerHeight + window.scrollY) < document.body.scrollHeight - 20) {
                        window.scrollBy(0, 500);
                        scrolled = true;
                    }
                    return scrolled;
                }"""
            )
            page.wait_for_timeout(350)
            _harvest()
            if not moved:
                break
        except Exception:
            break

    return collected


def scrape_usaswimming_rankings(
    page: Any,
    event_name: str,
    gender: str,
    age_group: str,
    lsc: str = "",
    target_pb_str: str = "",
    above: int = 5,
    max_pages: int = 8,
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    seen_entries: set[tuple[str, str, str]] = set()
    ev_label, course_label = event_to_usas_label(event_name)
    g_label = "Male" if gender.upper() == "M" else "Female"
    pb_sec = time_to_seconds(target_pb_str)

    def _add_rows(new_batch: list[dict[str, str]]) -> int:
        added = 0
        for item in new_batch:
            sig = (item["rank"], item["name"].lower(), item["time"])
            if sig not in seen_entries:
                seen_entries.add(sig)
                rows.append(item)
                added += 1
        return added

    try:
        page.goto(USAS_EVENT_RANK_URL, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(2500)

        selects = page.locator("select")
        sel_count = selects.count()
        for i in range(sel_count):
            sel = selects.nth(i)
            opts_text = " | ".join(sel.locator("option").all_inner_texts())
            if "100 Breaststroke" in opts_text or "50 Freestyle" in opts_text:
                sel.select_option(label=ev_label)
            elif "SCY" in opts_text and "LCM" in opts_text:
                sel.select_option(label=course_label)
            elif "15-16" in opts_text and "13-14" in opts_text:
                sel.select_option(label=age_group)
            elif "Male" in opts_text and "Female" in opts_text:
                sel.select_option(label=g_label)
            elif lsc and f"({lsc.upper()})" in opts_text:
                for opt in sel.locator("option").all_inner_texts():
                    if f"({lsc.upper()})" in opt:
                        sel.select_option(label=opt.strip())
                        break

        search_btn = page.locator("button:has-text('Search'), button:has-text('Apply')").first
        if search_btn.count() > 0:
            search_btn.click()
        page.wait_for_timeout(2800)

        # Ensure Time column is sorted ascending (fastest first) if clickable
        time_hdr = page.locator("th:has-text('Time'), [role='columnheader']:has-text('Time')").first
        if time_hdr.count() > 0:
            aria_sort = (time_hdr.get_attribute("aria-sort") or "").lower()
            if aria_sort != "ascending":
                try:
                    time_hdr.click()
                    page.wait_for_timeout(1200)
                except Exception:
                    pass

        _add_rows(_collect_virtualized_grid_rows(page, lsc))

        for _ in range(1, max_pages):
            faster_count = (
                sum(1 for r in rows if (time_to_seconds(r.get("time", "")) or 999.0) <= pb_sec)
                if pb_sec is not None
                else len(rows)
            )
            if pb_sec is not None and faster_count >= (above + 2):
                break

            next_btn = page.locator(
                "button:has-text('Next'), a:has-text('Next'), button[aria-label*='Next'], a[aria-label*='Next']"
            ).first
            if next_btn.count() == 0 or not next_btn.is_enabled():
                break
            next_btn.click()
            page.wait_for_timeout(1800)
            added = _add_rows(_collect_virtualized_grid_rows(page, lsc))
            if added == 0:
                break
    except Exception as exc:
        print(f"[WARN] USA Swimming Data Hub scrape skipped ({event_name}, {lsc or 'USA'}): {exc}")
    return rows


def scrape_scoremeup_fallback(
    page: Any,
    event_name: str,
    gender: str,
    age_group: str,
    target_pb_str: str = "",
    above: int = 5,
) -> list[dict[str, str]]:
    ev_slug = "-".join(event_name.lower().split())
    g_word = "boys" if gender.upper() == "M" else "girls"
    slug = f"{ev_slug}-{g_word}-{age_group}"
    rows: list[dict[str, str]] = []
    seen_entries: set[tuple[str, str, str]] = set()
    cut_tokens = {"aaaa", "aaa", "aa", "a", "bb", "b", "min", "jr", "fut", "sec", "ot"}
    pb_sec = time_to_seconds(target_pb_str)

    for pg in range(1, 12):
        if pb_sec is not None:
            faster_count = sum(1 for r in rows if (time_to_seconds(r.get("time", "")) or 999.0) <= pb_sec)
            slower_count = sum(1 for r in rows if (time_to_seconds(r.get("time", "")) or 0.0) > pb_sec)
            if faster_count >= (above + 2) and slower_count >= (above + 2):
                break
        try:
            page.goto(f"{SCOREMEUP_BASE}/{slug}?page={pg}", wait_until="domcontentloaded", timeout=18000)
            page.wait_for_timeout(1300)
            page_rows = 0
            for row in BeautifulSoup(page.content(), "lxml").select("table tr"):
                cells = [clean_leaderboard_text(c.get_text(" ", strip=True)) for c in row.find_all(["td", "th"])]
                if len(cells) >= 4 and cells[0].isdigit() and time_to_seconds(cells[2]) is not None:
                    club_val = ""
                    for extra in cells[3:]:
                        low = extra.lower()
                        if any(tok == low.split()[0] for tok in cut_tokens if low):
                            continue
                        if len(extra) > 2 and not re.match(r"^\d{1,2}/\d{1,2}/\d{2,4}$", extra):
                            club_val = extra
                            break
                    sig = (cells[0], cells[1].lower(), cells[2])
                    if sig not in seen_entries:
                        seen_entries.add(sig)
                        rows.append(
                            {
                                "rank": cells[0],
                                "name": cells[1],
                                "time": cells[2],
                                "lsc": "",
                                "team": club_val or "USA Swimming",
                                "date": "",
                            }
                        )
                        page_rows += 1
            if page_rows == 0:
                break
        except Exception:
            break
    return rows


def merge_ranking_boards(
    primary_rows: list[dict[str, str]],
    supplemental_rows: list[dict[str, str]],
) -> list[dict[str, str]]:
    """Combine Data Hub and ScoreMeUp rows without duplicating swimmers."""
    merged: list[dict[str, str]] = []
    seen_names: set[str] = set()
    for row in list(primary_rows) + list(supplemental_rows):
        n_key = clean_leaderboard_text(row.get("name", "")).lower()
        if not n_key or n_key in seen_names:
            continue
        seen_names.add(n_key)
        merged.append(row)
    merged.sort(key=lambda r: time_to_seconds(r.get("time", "")) or 999.0)
    return merged


# ---------------------------------------------------------------------------
# Recency-Filtered News Scrapers (<= 45 Days)
# ---------------------------------------------------------------------------
def is_gender_matched_article(title: str, summary: str, categories: list[str], gender: str) -> bool:
    cats_lower = [c.strip().lower() for c in categories]
    text_lower = f" {title} {summary} ".lower()
    female_markers = ["girls", "girl ", "women", "woman ", "female", " she ", " her ", "hers ", "lady lions"]
    male_markers = ["boys", "boy ", "men's", "mens", " men ", " he ", " his ", "him ", "penn state men"]

    if gender.upper() == "M":
        if any(c in {"girls", "women", "women's swimming", "girls recruiting"} for c in cats_lower):
            return False
        if any(m in text_lower for m in female_markers) and not any(m in text_lower for m in male_markers):
            return False
        return True
    else:
        if any(c in {"boys", "men", "men's swimming", "boys recruiting"} for c in cats_lower):
            return False
        if any(m in text_lower for m in male_markers) and not any(m in text_lower for m in female_markers):
            return False
        return True


def fetch_rss_items(
    feed_url: str,
    gender: str,
    max_items: int = 35,
    max_age_days: int = NEWS_MAX_AGE_DAYS,
    required_keywords: list[str] | None = None,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cutoff_dt = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    req = urllib.request.Request(feed_url, headers={"User-Agent": "Mozilla/5.0 (compatible; SwimDigestBot/2.0)"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            root = ET.fromstring(resp.read())
        for item in root.findall(".//item")[:max_items]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub_raw = (item.findtext("pubDate") or "").strip()
            if not pub_raw:
                continue
            try:
                pub_dt = parsedate_to_datetime(pub_raw)
                if pub_dt.tzinfo is None:
                    pub_dt = pub_dt.replace(tzinfo=timezone.utc)
                if pub_dt < cutoff_dt:
                    continue
            except Exception:
                continue

            desc_clean = BeautifulSoup(item.findtext("description") or "", "lxml").get_text(" ", strip=True)
            cats = [(c.text or "").strip() for c in item.findall("category") if c.text]
            if required_keywords and not any(kw in f"{title} {desc_clean}".lower() for kw in required_keywords):
                continue
            if title and link and is_gender_matched_article(title, desc_clean, cats, gender):
                items.append(
                    {
                        "title": title,
                        "link": link,
                        "date": pub_dt.strftime("%b %d, %Y"),
                        "summary": desc_clean[:155] + ("..." if len(desc_clean) > 155 else ""),
                        "sort_ts": pub_dt.timestamp(),
                    }
                )
    except Exception as exc:
        print(f"[WARN] RSS fetch skipped for {feed_url}: {exc}")
    return items


def scrape_gopsusports_mens_news(page: Any) -> list[dict[str, str]]:
    official_items: list[dict[str, str]] = []
    try:
        page.goto(PSU_NEWS_URL, wait_until="domcontentloaded", timeout=18000)
        page.wait_for_timeout(2200)
        soup = BeautifulSoup(page.content(), "lxml")
        seen_urls: set[str] = set()
        for a in soup.select("a[href*='/sports/mens-swimming-and-diving/news/']"):
            href = a.get("href", "").strip()
            if not href or href.rstrip("/") == "/sports/mens-swimming-and-diving/news":
                continue
            full_url = href if href.startswith("http") else f"https://gopsusports.com{href}"
            if full_url in seen_urls:
                continue
            m_year = re.search(r"/news/(20\d{2})/", full_url)
            if m_year and int(m_year.group(1)) < (date.today().year - 1):
                continue
            title = a.get_text(" ", strip=True)
            if len(title) < 20 or title.lower().startswith("read more"):
                continue
            seen_urls.add(full_url)
            official_items.append(
                {
                    "title": title,
                    "link": full_url,
                    "date": "GoPSUsports",
                    "summary": "Official Penn State Men's Swimming & Diving release.",
                }
            )
            if len(official_items) >= 4:
                break
    except Exception as exc:
        print(f"[WARN] GoPSUsports news scrape skipped: {exc}")
    return official_items


# ---------------------------------------------------------------------------
# Per-Swimmer History & HTML Dashboard Renderer
# ---------------------------------------------------------------------------
def load_swimmer_history(swimmer_id: str) -> dict[str, Any]:
    path = HISTORY_DIR / f"{swimmer_id}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"runs": []}


def save_swimmer_history(swimmer_id: str, history: dict[str, Any]) -> None:
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    path = HISTORY_DIR / f"{swimmer_id}.json"
    path.write_text(json.dumps(history, indent=2), encoding="utf-8")


def record_history_run(
    history: dict[str, Any],
    run_entry: dict[str, Any],
    has_meaningful_change: bool,
) -> None:
    runs = history.setdefault("runs", [])
    today_str = date.today().isoformat()

    if not runs:
        runs.append(run_entry)
        return

    last_run = runs[-1]
    last_day = (last_run.get("timestamp") or "")[:10]
    if last_day == today_str:
        runs[-1] = run_entry
    elif has_meaningful_change:
        runs.append(run_entry)


def _normalize_pb_entry(ev: str, raw_entry: Any) -> dict[str, Any] | None:
    """Return a normalized PB record dict if a valid time exists, else None."""
    if isinstance(raw_entry, dict):
        t_str = _extract_time_string(raw_entry.get("time"))
        if time_to_seconds(t_str) is None:
            return None
        cleaned = re.sub(r"[^\d:.]", "", t_str)
        entry = dict(raw_entry)
        entry["time"] = cleaned
        entry["course"] = entry.get("course") or ("LCM" if " L " in f" {ev} " else "SCY")
        entry["stroke"] = entry.get("stroke") or detect_stroke(ev)
        return entry

    t_str = _extract_time_string(raw_entry)
    if time_to_seconds(t_str) is None:
        return None
    cleaned = re.sub(r"[^\d:.]", "", t_str)
    return {
        "time": cleaned,
        "course": "LCM" if " L " in f" {ev} " else "SCY",
        "stroke": detect_stroke(ev),
    }


def merge_pbs(
    seed_map: dict[str, Any],
    scraped: dict[str, Any],
    prev_pbs: dict[str, Any],
) -> dict[str, dict[str, str]]:
    merged: dict[str, dict[str, str]] = {}

    for source in (seed_map or {}, prev_pbs or {}, scraped or {}):
        if not isinstance(source, dict):
            continue
        for ev, raw_info in source.items():
            norm = _normalize_pb_entry(ev, raw_info)
            if not norm:
                continue
            cand_s = time_to_seconds(norm.get("time"))
            curr_s = time_to_seconds(merged.get(ev, {}).get("time"))
            if cand_s is not None and (curr_s is None or cand_s <= curr_s):
                merged[ev] = norm

    return merged


def get_motivational_badge(event: str, pb_sec: float | None, gender: str, age_group: str) -> str:
    table = MOTIVATIONAL_CUTS.get((gender.upper(), age_group), {})
    if pb_sec is None or event not in table:
        return "—"
    cuts = table[event]
    for tier in ["AAAA", "AAA", "AA", "A"]:
        c_sec = time_to_seconds(cuts[tier])
        if c_sec is not None and pb_sec <= c_sec:
            color = "#15803d" if tier == "AAAA" else "#0369a1"
            return f"<span class='badge' style='background:{color};color:#fff;'>{tier}</span>"
    a_sec = time_to_seconds(cuts["A"])
    return f"<span class='muted'>{pb_sec - a_sec:.2f}s to A</span>" if a_sec else "—"


def render_progress_bar(label: str, cut_str: str, pb_sec: float, start_sec: float, target_sec: float, override_badge: str = "") -> str:
    is_qual = pb_sec <= target_sec
    if is_qual:
        pct = 100
        color = "#16a34a"
        status = f"<span class='badge badge-green'>QUALIFIED ({abs(pb_sec - target_sec):.2f}s under)</span>"
    elif override_badge:
        span = max(0.5, start_sec - target_sec)
        pct = int(min(96, max(12, round(((start_sec - pb_sec) / span) * 100.0))))
        color = "#16a34a"
        status = f"<span class='badge badge-green'>{override_badge}</span> <span class='muted'>({pb_sec - target_sec:.2f}s to SCY)</span>"
    else:
        span = max(0.5, start_sec - target_sec)
        pct = int(min(96, max(12, round(((start_sec - pb_sec) / span) * 100.0))))
        color = "#0284c7"
        status = f"<span class='warn'>{pb_sec - target_sec:.2f}s away</span>"

    return f"""
    <div class="prog-item">
      <div class="prog-header">
        <span><strong>{label}</strong> <span class="muted">({cut_str})</span></span>
        <span>{status}</span>
      </div>
      <div class="prog-track">
        <div class="prog-fill" style="width:{pct}%;background:{color};"></div>
      </div>
    </div>
    """


def render_competition_table_rows(
    window_rows: list[dict[str, Any]],
    empty_msg: str,
    id_cache: dict[str, str],
) -> str:
    if not window_rows:
        return f"<tr><td colspan='5' class='muted'>{empty_msg}</td></tr>"
    out = []
    for r in window_rows:
        if r["is_self"]:
            delta_badge = "<span class='badge badge-blue'>YOU</span>"
        elif r["delta_sec"] < 0:
            delta_badge = f"<span class='warn'>{r['delta_sec']:.2f}s</span>"
        elif r["delta_sec"] > 0:
            delta_badge = f"<span style='color:#15803d;font-weight:700;'>+{r['delta_sec']:.2f}s</span>"
        else:
            delta_badge = "<span class='muted'>TIE (0.00s)</span>"

        linked_name = render_swimmer_link(r["name"], id_cache, explicit_id=r.get("swimcloud_id"), bold=True)
        out.append(
            f"<tr class='{'highlight-row' if r['is_self'] else ''}'>"
            f"<td><strong>{r['display_rank']}</strong></td>"
            f"<td>{linked_name}</td>"
            f"<td>{r['team']}</td>"
            f"<td class='mono'><strong>{r['time']}</strong></td>"
            f"<td class='mono'>{delta_badge}</td>"
            f"</tr>"
        )
    return "".join(out)


def build_web_dashboard(
    swimmer: dict[str, Any],
    current_pbs: dict[str, dict[str, str]],
    detected_changes: dict[str, list[str]],
    history_runs: list[dict[str, Any]],
    nat_window: list[dict[str, Any]],
    lsc_window: list[dict[str, Any]],
    radar_older: list[dict[str, str]],
    recent_meets: list[str],
    news_items: list[dict[str, str]],
    pi_info: dict[str, Any],
    current_pi: float,
    data_source_label: str,
    id_cache: dict[str, str],
) -> str:
    today = date.today()
    report_date = datetime.now(timezone.utc).strftime("%A, %b %d, %Y")
    sid = str(swimmer["id"]).strip()
    first_name = swimmer["name"].split()[0]
    gender = swimmer.get("gender", "M").upper()
    age_group = resolve_swimmer_age_group(swimmer, today)
    lsc = swimmer.get("lsc", "PC").upper()
    college_commit = swimmer.get("college_commit")
    nat_standards = DEFAULT_NATIONAL_STANDARDS.get(gender, DEFAULT_NATIONAL_STANDARDS["M"])
    active_pi_goal, pi_goal_hint = resolve_pi_goal(swimmer, current_pi)

    hero_events = select_hero_events(current_pbs, gender)
    primary_hero = hero_events[0] if hero_events else None
    ot_shot = find_closest_olympic_trials_shot(current_pbs, gender)

    wj_qual_events: list[str] = []
    for ev, info in current_pbs.items():
        pb_s = time_to_seconds(info["time"])
        cuts = nat_standards.get(ev, {})
        for k in ("Winter Juniors (SCY)", "Winter Juniors (LCM)"):
            c_s = time_to_seconds(cuts.get(k, ""))
            if pb_s is not None and c_s is not None and pb_s <= c_s:
                wj_qual_events.append(f"{ev} ({info['time']})")

    primary_scy_ev = primary_hero["scy_ev"] if primary_hero else "100 Y Free"
    primary_scy_sec = primary_hero["scy_sec"] if (primary_hero and primary_hero["scy_sec"]) else None
    primary_pb_str = current_pbs.get(primary_scy_ev, {}).get("time", "—")

    distinct_points: list[dict[str, Any]] = []
    seen_dates: set[str] = set()
    for r in history_runs[-20:]:
        day = (r.get("timestamp") or "")[:10]
        if not day or day in seen_dates:
            continue
        seen_dates.add(day)
        ev_sec = time_to_seconds(r.get("pbs", {}).get(primary_scy_ev, {}).get("time", ""))
        distinct_points.append({
            "date": day,
            "pi": r.get("power_index", current_pi),
            "sec": ev_sec if ev_sec is not None else primary_scy_sec,
        })

    today_iso = today.isoformat()
    if not distinct_points or distinct_points[-1]["date"] != today_iso:
        distinct_points.append({"date": today_iso, "pi": current_pi, "sec": primary_scy_sec})
    else:
        distinct_points[-1] = {"date": today_iso, "pi": current_pi, "sec": primary_scy_sec}

    has_real_trend = len(distinct_points) >= 2 and (
        len({round(pt["pi"], 2) for pt in distinct_points}) > 1
        or len({round(pt["sec"], 2) for pt in distinct_points if pt["sec"] is not None}) > 1
    )

    trend_chart_html = ""
    if has_real_trend:
        chart_labels = [pt["date"] for pt in distinct_points]
        chart_pi = [pt["pi"] for pt in distinct_points]
        chart_ev_times = [pt["sec"] for pt in distinct_points]
        trend_chart_html = f"""
        <div class="chart-box">
          <div class="small" style="font-weight:700;margin-bottom:6px;">Season Progression Trend ({primary_scy_ev} &amp; Power Index)</div>
          <canvas id="trendChart" height="100"></canvas>
        </div>
        <script>
          const ctx = document.getElementById('trendChart');
          new Chart(ctx, {{
            type: 'line',
            data: {{
              labels: {json.dumps(chart_labels)},
              datasets: [
                {{
                  label: 'Recruiting Power Index (Lower = Faster)',
                  data: {json.dumps(chart_pi)},
                  borderColor: '#4338ca',
                  backgroundColor: 'rgba(67,56,202,0.1)',
                  yAxisID: 'y',
                  tension: 0.25
                }},
                {{
                  label: '{primary_scy_ev} (Seconds)',
                  data: {json.dumps(chart_ev_times)},
                  borderColor: '#0284c7',
                  backgroundColor: 'rgba(2,132,199,0.1)',
                  yAxisID: 'y1',
                  tension: 0.25
                }}
              ]
            }},
            options: {{
              responsive: true,
              interaction: {{ mode: 'index', intersect: false }},
              scales: {{
                y: {{ type: 'linear', position: 'left', title: {{ display: true, text: 'Power Index' }} }},
                y1: {{ type: 'linear', position: 'right', grid: {{ drawOnChartArea: false }}, title: {{ display: true, text: 'Seconds' }} }}
              }}
            }}
          }});
        </script>
        """

    role_tags = ["Primary Event", "Closest Olympic Trials Cut", "Biggest Power Index Upside"]
    hero_cards_html = []
    for idx, h in enumerate(hero_events):
        scy_ev, lcm_ev = h["scy_ev"], h["lcm_ev"]
        scy_cuts = nat_standards.get(scy_ev, {})
        lcm_cuts = nat_standards.get(lcm_ev, {})
        bars = []

        if h["lcm_sec"] is not None:
            for cut_label in ("Winter Juniors (LCM)", "Summer Juniors (LCM)", "2028 U.S. Olympic Trials"):
                if cut_label in lcm_cuts:
                    c_sec = time_to_seconds(lcm_cuts[cut_label])
                    if c_sec:
                        bars.append(render_progress_bar(cut_label, lcm_cuts[cut_label], h["lcm_sec"], c_sec + 3.5, c_sec))

        if h["scy_sec"] is not None:
            if scy_ev == "200 Y Breast":
                s100_y = time_to_seconds(current_pbs.get("100 Y Breast", {}).get("time", ""))
                if s100_y:
                    pace_target = round(s100_y * 2.20, 2)
                    mins = int(pace_target // 60)
                    rem = pace_target - mins * 60
                    pace_str = f"{mins}:{rem:05.2f}"
                    bars.append(render_progress_bar("Big Ten Pace Goal (2.20x of current 100)", pace_str, h["scy_sec"], pace_target + 4.5, pace_target))

            for cut_label in ("Sectionals (SCY)", "Futures (SCY)", "Big Ten Recruiting Benchmark", "Winter Juniors (SCY)", "Summer Juniors (SCY)"):
                if cut_label in scy_cuts:
                    c_sec = time_to_seconds(scy_cuts[cut_label])
                    if c_sec:
                        override = ""
                        if cut_label == "Winter Juniors (SCY)" and wj_qual_events and h["scy_sec"] > c_sec:
                            override = f"MEET QUALIFIED (via {wj_qual_events[0]})"
                        bars.append(render_progress_bar(cut_label, scy_cuts[cut_label], h["scy_sec"], c_sec + 4.5, c_sec, override))

        bars_block = "".join(bars) if bars else "<p class='muted'>Building national standard baseline for this event.</p>"
        tag_lbl = role_tags[idx] if idx < len(role_tags) else "Top Event"
        hero_cards_html.append(
            f"""
            <div class="card">
              <div class="card-header">
                <div>
                  <span class="race-title">#{h['rank']} {h['canonical']}</span>
                  <span class="badge badge-blue">{tag_lbl}</span>
                </div>
                <div class="race-times">
                  Short Course (Yards): <strong>{h['scy_time']}</strong> &nbsp;|&nbsp; Long Course (Meters): <strong>{h['lcm_time']}</strong>
                </div>
              </div>
              {bars_block}
            </div>
            """
        )

    coach_bullets: list[str] = []
    if primary_hero and primary_hero["scy_sec"] and primary_hero["lcm_sec"]:
        scy_pts = calc_event_points(primary_hero["scy_ev"], primary_hero["scy_sec"], gender)
        lcm_pts = calc_event_points(primary_hero["lcm_ev"], primary_hero["lcm_sec"], gender)
        if scy_pts and lcm_pts and lcm_pts < scy_pts:
            coach_bullets.append(
                f"<strong>1. Turns &amp; Pullouts Are &ldquo;Free&rdquo; Time:</strong> {first_name}'s Long Course {primary_hero['canonical']} "
                f"(<strong>{primary_hero['lcm_time']}</strong>, {lcm_pts:.2f} recruiting pts) actually rates stronger than Short Course {primary_hero['canonical']} "
                f"(<strong>{primary_hero['scy_time']}</strong>, {scy_pts:.2f} pts). Because Short Course has twice as many walls, tightening underwater pullouts and turns is the fastest way to drop."
            )
    s100_br = time_to_seconds(current_pbs.get("100 Y Breast", {}).get("time", ""))
    s200_br = time_to_seconds(current_pbs.get("200 Y Breast", {}).get("time", ""))
    if s100_br and s200_br:
        ratio = s200_br / s100_br
        proj_200 = round(s100_br * 2.20, 2)
        p_mins = int(proj_200 // 60)
        p_rem = proj_200 - p_mins * 60
        coach_bullets.append(
            f"<strong>2. Carrying 100 Speed Into the 200:</strong> Right now {first_name}'s 200 Breast (<strong>{current_pbs['200 Y Breast']['time']}</strong>) "
            f"runs at <strong>{ratio:.2f}x</strong> 100 pace. Big Ten scoring breaststrokers typically hold 2.18x–2.21x—which means at current 100 speed, "
            f"improved back-half endurance projects to <strong>{p_mins}:{p_rem:05.2f}</strong> in the 200 Breast."
        )
    if "200 Y IM" in current_pbs:
        coach_bullets.append(
            f"<strong>3. Building a 3-Event College Lineup:</strong> Pairing the 100/200 Breast with a drop in the 200 IM (currently <strong>{current_pbs['200 Y IM']['time']}</strong>) "
            f"creates a three-event conference scorer alongside Medley Relay breaststroke legs."
        )

    meet_rows = []
    for m in CHAMPIONSHIP_MEET_DEFINITIONS:
        if m["end_date"] < today:
            continue
        days_left = (m["date"] - today).days
        cd = "THIS WEEK" if days_left <= 0 else f"{days_left // 7} wks ({days_left}d)"
        meet_rows.append(
            f"<tr><td><strong>{m['name']}</strong></td><td>{m['date'].strftime('%b %d, %Y')} &bull; {m['location']}</td>"
            f"<td class='accent'>{cd}</td><td class='small'>{m.get('status', '')}</td></tr>"
        )

    coach_box_html = (
        f"<div class='callout' style='line-height:1.6;'>{'<br><br>'.join(coach_bullets)}</div>"
        if coach_bullets else ""
    )

    college_depth_cfg = swimmer.get("college_depth") or {}
    depth_tile_val = "QUALIFIED" if wj_qual_events else "In Pursuit"
    depth_tile_hint = wj_qual_events[0] if wj_qual_events else "Tracking SCY/LCM cuts"

    if college_commit and college_depth_cfg.get("roster"):
        ev_headers = college_depth_cfg.get("events", ["Primary 1", "Primary 2"])
        ev1_label = ev_headers[0] if len(ev_headers) > 0 else "Event 1"
        ev2_label = ev_headers[1] if len(ev_headers) > 1 else "Event 2"

        self_t1 = current_pbs.get(f"{ev1_label.split()[0]} Y {ev1_label.split()[-1]}", {}).get("time", primary_pb_str)
        self_t2 = current_pbs.get(f"{ev2_label.split()[0]} Y {ev2_label.split()[-1]}", {}).get("time", "—")
        self_t1_sec = time_to_seconds(self_t1) or 999.0

        combined_roster = [
            {
                "name": r["name"],
                "swimcloud_id": r.get("swimcloud_id", ""),
                "year": r.get("year", ""),
                "t1": r.get("t1", "—"),
                "t2": r.get("t2", "—"),
                "note": r.get("note", "Returning Varsity"),
                "is_self": False,
            }
            for r in college_depth_cfg["roster"]
        ] + [
            {
                "name": f"{swimmer['name']} (Incoming Commit)",
                "swimcloud_id": sid,
                "year": f"Freshman ('{str(swimmer.get('grad_year', ''))[-2:]})",
                "t1": self_t1,
                "t2": self_t2,
                "note": "Incoming Commit",
                "is_self": True,
            }
        ]
        combined_roster.sort(key=lambda x: time_to_seconds(x["t1"]) or 999.0)

        self_pos = next((i for i, r in enumerate(combined_roster, 1) if r["is_self"]), None)
        if self_pos is not None:
            depth_tile_val = f"#{self_pos} in {ev1_label}"
            if self_pos > 1:
                ahead_sec = time_to_seconds(combined_roster[self_pos - 2]["t1"])
                if ahead_sec is not None and self_t1_sec < 999.0:
                    gap_ahead = round(self_t1_sec - ahead_sec, 2)
                    combined_roster[self_pos - 1]["note"] = f"Only {gap_ahead:.2f}s behind #{self_pos - 1} spot"
                    depth_tile_hint = f"Only {gap_ahead:.2f}s behind #{self_pos - 1}"
            else:
                depth_tile_hint = "Projected #1 on depth chart"

        rows = []
        for i, r in enumerate(combined_roster, 1):
            linked = render_swimmer_link(r["name"], id_cache, explicit_id=r.get("swimcloud_id"), bold=True)
            rows.append(
                f"<tr class='{'highlight-row' if r['is_self'] else ''}'>"
                f"<td>#{i}</td><td>{linked}</td><td>{r['year']}</td>"
                f"<td class='mono'>{r['t1']}</td><td class='mono'>{r['t2']}</td><td class='small'>{r['note']}</td></tr>"
            )

        incoming_list = college_depth_cfg.get("incoming_class", [])
        incoming_html = ""
        if incoming_list:
            pills = " &bull; ".join(
                f"{render_swimmer_link(m['name'], id_cache, explicit_id=m.get('swimcloud_id'), bold=True)} ({m.get('specialty', '')})"
                for m in incoming_list
                if normalize_swimmer_key(m["name"]) != normalize_swimmer_key(swimmer["name"])
            )
            incoming_html = f"<div class='callout'><strong>Incoming '{str(swimmer.get('grad_year', ''))[-2:]} Classmates:</strong> {pills}</div>"

        sub_note = college_depth_cfg.get("subtitle", "")
        section_4_html = f"""
        <h2>4. {college_commit} Men's Swimming: Where {first_name} Fits in Fall {swimmer.get('grad_year', '')}</h2>
        {f"<div class='muted' style='margin-bottom:8px;'>{sub_note}</div>" if sub_note else ""}
        <div class="table-wrap">
          <table>
            <thead><tr><th>Rank</th><th>Swimmer</th><th>Class</th><th>{ev1_label}</th><th>{ev2_label}</th><th>Context</th></tr></thead>
            <tbody>{''.join(rows)}</tbody>
          </table>
        </div>
        {incoming_html}
        """
    elif college_commit:
        section_4_html = f"""
        <h2>4. College Commitment: {college_commit} (Class of {swimmer.get('grad_year', '')})</h2>
        <div class="callout">Committed to <strong>{college_commit}</strong>. Tracking top events and national championship progression leading into freshman year.</div>
        """
    else:
        section_4_html = ""

    custom_watchlists_html = ""
    tracked_peers_cfg = swimmer.get("tracked_peers") or []
    class_rivals_cfg = swimmer.get("class_rivals") or []

    if tracked_peers_cfg and primary_scy_sec is not None:
        peers_combined = [
            {
                "name": p["name"],
                "swimcloud_id": p.get("swimcloud_id", ""),
                "club": p.get("club", ""),
                "time": p.get("time", "—"),
                "splits": p.get("splits", "—"),
                "is_self": False,
            }
            for p in tracked_peers_cfg
        ] + [
            {
                "name": swimmer["name"],
                "swimcloud_id": sid,
                "club": f"{swimmer.get('club', '')} / {swimmer.get('high_school', '')} '{str(swimmer.get('grad_year', ''))[-2:]}",
                "time": primary_pb_str,
                "splits": "—",
                "is_self": True,
            }
        ]
        peers_combined.sort(key=lambda x: time_to_seconds(x["time"]) or 999.0)
        peer_rows = []
        for idx, p in enumerate(peers_combined, 1):
            p_sec = time_to_seconds(p["time"]) or primary_scy_sec
            if p["is_self"]:
                vs_lbl = f"<span class='badge badge-blue'>{first_name} (Anchor)</span>"
            elif p_sec < primary_scy_sec:
                vs_lbl = f"<span class='warn'>{primary_scy_sec - p_sec:.2f}s faster than {first_name}</span>"
            else:
                vs_lbl = f"<span style='color:#15803d;font-weight:700;'>{p_sec - primary_scy_sec:.2f}s behind {first_name}</span>"
            linked = render_swimmer_link(p["name"], id_cache, explicit_id=p.get("swimcloud_id"), bold=True)
            peer_rows.append(
                f"<tr class='{'highlight-row' if p['is_self'] else ''}'><td>#{idx}</td><td>{linked}</td><td>{p['club']}</td>"
                f"<td class='mono'><strong>{p['time']}</strong></td><td class='mono small'>{p['splits']}</td><td>{vs_lbl}</td></tr>"
            )
        custom_watchlists_html += f"""
        <div class="small" style="font-weight:700;margin:8px 0 6px;">A. {lsc} / Regional Tracked Peers ({primary_scy_ev} — Live Tracked)</div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Rank</th><th>Swimmer</th><th>Club</th><th>{primary_scy_ev}</th><th>Splits</th><th>vs. {first_name} ({primary_pb_str})</th></tr></thead>
            <tbody>{''.join(peer_rows)}</tbody>
          </table>
        </div>
        """

    if class_rivals_cfg and primary_scy_sec is not None:
        ev_headers = college_depth_cfg.get("events", ["100 Breast", "200 Breast"])
        ev1_lbl = ev_headers[0] if len(ev_headers) > 0 else primary_scy_ev
        ev2_lbl = ev_headers[1] if len(ev_headers) > 1 else "Secondary"
        self_t2 = current_pbs.get(f"{ev2_lbl.split()[0]} Y {ev2_lbl.split()[-1]}", {}).get("time", "—")

        rivals_combined = [
            {
                "name": r["name"],
                "swimcloud_id": r.get("swimcloud_id", ""),
                "commit": r.get("commit", "Uncommitted"),
                "highlight": bool(r.get("highlight")),
                "t1": r.get("t1", "—"),
                "t2": r.get("t2", "—"),
                "is_self": False,
            }
            for r in class_rivals_cfg
        ] + [
            {
                "name": swimmer["name"],
                "swimcloud_id": sid,
                "commit": f"{college_commit} (Big Ten)" if college_commit == "Penn State" else (college_commit or "Uncommitted"),
                "highlight": False,
                "t1": primary_pb_str,
                "t2": self_t2,
                "is_self": True,
            }
        ]
        rivals_combined.sort(key=lambda x: time_to_seconds(x["t1"]) or 999.0)
        rival_rows = []
        for idx, p in enumerate(rivals_combined, 1):
            p_sec = time_to_seconds(p["t1"]) or primary_scy_sec
            if p["is_self"]:
                row_cls = "highlight-row"
                vs_lbl = f"<span class='badge badge-blue'>{first_name} (Anchor)</span>"
            else:
                row_cls = "bigten-row" if p.get("highlight") else ""
                if p_sec < primary_scy_sec:
                    vs_lbl = f"<span class='warn'>{primary_scy_sec - p_sec:.2f}s faster</span>"
                else:
                    vs_lbl = f"<span style='color:#15803d;font-weight:700;'>{p_sec - primary_scy_sec:.2f}s behind {first_name}</span>"
            linked = render_swimmer_link(p["name"], id_cache, explicit_id=p.get("swimcloud_id"), bold=True)
            rival_rows.append(
                f"<tr class='{row_cls}'><td>#{idx}</td><td>{linked}</td><td>{p['commit']}</td>"
                f"<td class='mono'><strong>{p['t1']}</strong></td><td class='mono'>{p['t2']}</td><td>{vs_lbl}</td></tr>"
            )
        custom_watchlists_html += f"""
        <div class="small" style="font-weight:700;margin:14px 0 6px;">B. National Class of {swimmer.get('grad_year', '')} Peers (Live Tracked &bull; <span style="background:#fef9c3;padding:1px 5px;border-radius:4px;">Yellow = Conference Rival</span>)</div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Rank</th><th>Swimmer</th><th>College Commit</th><th>{ev1_lbl}</th><th>{ev2_lbl}</th><th>{ev1_lbl} vs. {first_name}</th></tr></thead>
            <tbody>{''.join(rival_rows)}</tbody>
          </table>
        </div>
        """

    nat_rows_html = render_competition_table_rows(
        nat_window, "National competition window temporarily unavailable.", id_cache
    )
    lsc_rows_html = render_competition_table_rows(
        lsc_window, f"No {lsc} LSC peers found for {primary_scy_ev}.", id_cache
    )

    radar_rows_html = ""
    if radar_older:
        r_trs = "".join(
            f"<tr><td>{render_swimmer_link(r['name'], id_cache, explicit_id=r.get('swimcloud_id'), bold=True)}</td>"
            f"<td class='mono'><strong>{r['time']}</strong></td><td>17–18 (#{r['rank']})</td><td>{r['team']}</td><td>National 17–18 Sub-56.00</td></tr>"
            for r in radar_older[:10]
        )
        radar_rows_html = f"""
        <div class="small" style="font-weight:700;margin:14px 0 6px;">E. Automatic Breakout Radar (17–18 Sub-56.00 National Field)</div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Swimmer</th><th>{primary_scy_ev}</th><th>Bracket</th><th>Club</th><th>Trigger</th></tr></thead>
            <tbody>{r_trs}</tbody>
          </table>
        </div>
        """

    news_html = "".join(
        f"<li><a href='{n['link']}' target='_blank' rel='noopener noreferrer'>{n['title']}</a> <span class='muted'>({n['date']})</span><div class='muted'>{n['summary']}</div></li>"
        for n in news_items
    ) or f"<li class='muted'>No new swimming headlines matched in the last {NEWS_MAX_AGE_DAYS} days.</li>"

    slot_cards = "".join(
        f"<div class='stat'><div class='lbl'>Slot #{s['slot']} ({s['weight']} Weight)</div><div class='val' style='font-size:17px;'>{s['event']}</div>"
        f"<div class='hint'><strong>{s['time']}</strong> &rarr; {s['points']:.2f} pts</div></div>"
        for s in pi_info.get("slots", [])
    )

    stroke_accordions = []
    for stroke in ("Breaststroke", "Freestyle", "IM", "Butterfly", "Backstroke"):
        evs = [(ev, info) for ev, info in current_pbs.items() if info.get("stroke", detect_stroke(ev)) == stroke]
        if not evs:
            continue
        is_open = "open" if (primary_hero and stroke.lower().startswith(primary_hero["canonical"].split()[-1].lower())) else ""
        ev_rows = []
        for ev, info in evs:
            pb_s = time_to_seconds(info["time"])
            badge = get_motivational_badge(ev, pb_s, gender, age_group)
            cuts = nat_standards.get(ev, {})
            cut_str = " &bull; ".join(f"{k}: <strong>{v}</strong>" for k, v in cuts.items() if "Bonus" not in k) or "Secondary / High School Dual Event"
            ev_rows.append(f"<tr><td><strong>{ev}</strong></td><td class='mono'><strong>{info['time']}</strong></td><td>{badge}</td><td class='small'>{cut_str}</td></tr>")
        stroke_accordions.append(
            f"""
            <details {is_open} class="accordion">
              <summary>{stroke} ({len(evs)} events)</summary>
              <div class="table-wrap">
                <table>
                  <thead><tr><th>Event</th><th>Best Time</th><th>{age_group} Tier</th><th>Championship &amp; Olympic Trials Cuts</th></tr></thead>
                  <tbody>{''.join(ev_rows)}</tbody>
                </table>
              </div>
            </details>
            """
        )

    all_change_lines = [line for group in detected_changes.values() for line in group]
    pulse_summary = (
        " &bull; ".join(f"<strong>{d}</strong>" for d in all_change_lines)
        if all_change_lines
        else "Quiet on the clock—no new personal bests, cuts, or ranking shifts since last check."
    )

    next_big_meet = next((m for m in CHAMPIONSHIP_MEET_DEFINITIONS if m["end_date"] >= today), None)
    next_meet_line = ""
    if next_big_meet:
        d_left = (next_big_meet["date"] - today).days
        when_str = "THIS WEEK" if d_left <= 0 else f"{d_left // 7} weeks away"
        next_meet_line = f"<strong>Next Big Championship:</strong> {next_big_meet['name']} &mdash; {when_str} ({next_big_meet['date'].strftime('%b %d, %Y')})."

    ot_tile_val = ot_shot["pb"] if ot_shot else "—"
    ot_tile_hint = (
        f"{ot_shot['gap']:.2f}s away in {ot_shot['event']} ({ot_shot['cut']} cut)"
        if (ot_shot and ot_shot["gap"] > 0)
        else ("QUALIFIED" if ot_shot else "Tracking LCM cuts")
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta name="robots" content="noindex, nofollow" />
  <title>{swimmer['name']} — Swim &amp; Recruiting Dashboard</title>
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
  <style>
    :root {{ --bg:#f1f5f9; --card:#ffffff; --ink:#0f172a; --muted:#64748b; --line:#e2e8f0; --accent:#0284c7; --navy:#0f172a; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; background:var(--bg); color:var(--ink); line-height:1.5; }}
    .wrap {{ max-width:900px; margin:0 auto; padding:16px; }}
    .hero {{ background:var(--navy); color:#fff; padding:24px; border-radius:14px; margin-bottom:18px; }}
    .hero .kicker {{ font-size:11px; text-transform:uppercase; letter-spacing:.08em; color:#38bdf8; font-weight:700; }}
    .hero h1 {{ margin:4px 0; font-size:24px; }}
    .hero h1 a {{ color:#fff; text-decoration:none; }}
    .hero h1 a:hover {{ text-decoration:underline; }}
    .hero .sub {{ font-size:13px; color:#cbd5e1; }}
    .grid-4 {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(185px, 1fr)); gap:10px; margin-bottom:16px; }}
    .stat {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:12px 14px; }}
    .stat .lbl {{ font-size:11px; font-weight:700; color:var(--muted); text-transform:uppercase; }}
    .stat .val {{ font-size:22px; font-weight:800; margin:2px 0; font-family:ui-monospace,SFMono-Regular,Menlo,monospace; }}
    .stat .hint {{ font-size:12px; color:#475569; }}
    .briefing {{ background:#f8fafc; border:1px solid #cbd5e1; border-left:4px solid var(--accent); border-radius:10px; padding:16px; margin-bottom:22px; }}
    h2 {{ font-size:17px; margin:26px 0 10px; padding-bottom:6px; border-bottom:2px solid var(--line); }}
    .card {{ background:var(--card); border:1px solid #cbd5e1; border-radius:10px; padding:14px 16px; margin-bottom:12px; }}
    .card-header {{ display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:8px; margin-bottom:10px; }}
    .race-title {{ font-size:16px; font-weight:700; }}
    .race-times {{ font-size:13px; }}
    .prog-item {{ margin-bottom:9px; }}
    .prog-header {{ display:flex; justify-content:space-between; font-size:12.5px; margin-bottom:3px; gap:8px; }}
    .prog-track {{ width:100%; height:8px; background:#e2e8f0; border-radius:99px; overflow:hidden; }}
    .prog-fill {{ height:100%; border-radius:99px; }}
    .badge {{ display:inline-block; padding:2px 7px; border-radius:5px; font-size:11px; font-weight:700; }}
    .badge-blue {{ background:#e0f2fe; color:#0369a1; }}
    .badge-green {{ background:#dcfce7; color:#166534; }}
    .warn {{ color:#b45309; font-weight:700; }}
    .accent {{ color:#0369a1; font-weight:700; }}
    .muted {{ color:var(--muted); font-size:12px; }}
    .small {{ font-size:12px; }}
    .mono {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; }}
    .table-wrap {{ overflow-x:auto; background:var(--card); border:1px solid var(--line); border-radius:10px; margin-bottom:12px; }}
    table {{ width:100%; border-collapse:collapse; font-size:13px; text-align:left; }}
    th, td {{ padding:8px 10px; border-bottom:1px solid var(--line); }}
    th {{ background:#f8fafc; font-size:12px; color:#334155; }}
    .highlight-row {{ background:#eff6ff; font-weight:700; }}
    .bigten-row {{ background:#fefce8; }}
    a.swimmer-link {{ color:#0369a1; text-decoration:none; border-bottom:1px dotted #0369a1; }}
    a.swimmer-link:hover {{ color:#0c4a6e; border-bottom-style:solid; }}
    .callout {{ background:#f8fafc; border:1px solid var(--line); border-radius:8px; padding:12px 14px; font-size:13px; margin-bottom:14px; }}
    .accordion {{ background:var(--card); border:1px solid var(--line); border-radius:10px; margin-bottom:8px; overflow:hidden; }}
    .accordion summary {{ padding:11px 14px; font-weight:700; cursor:pointer; background:#f8fafc; }}
    .news-list {{ padding-left:18px; font-size:13px; }}
    .news-list li {{ margin-bottom:8px; }}
    .news-list a {{ color:#0369a1; font-weight:600; text-decoration:none; }}
    .chart-box {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px; margin-bottom:18px; }}
    footer {{ margin-top:26px; font-size:11.5px; color:var(--muted); text-align:center; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="hero">
      <div class="kicker">Swim &amp; Recruiting Dashboard &bull; Feed: {data_source_label}</div>
      <h1><a href="{SWIMCLOUD_BASE}/swimmer/{sid}/" target="_blank" rel="noopener noreferrer">{swimmer['name']}</a></h1>
      <div class="sub">
        {swimmer.get('club', '')} &bull; {swimmer.get('high_school', '')} '{str(swimmer.get('grad_year', ''))[-2:]}
        {f" &bull; {college_commit} Commit" if college_commit else ""} &bull; {report_date}
      </div>
    </div>

    <div class="briefing">
      <div class="grid-4">
        <div class="stat">
          <div class="lbl">Recruiting Index</div>
          <div class="val" style="color:#4338ca;">{current_pi:.2f}</div>
          <div class="hint">{pi_goal_hint}</div>
        </div>
        <div class="stat">
          <div class="lbl">Main Event ({primary_hero['canonical'] if primary_hero else 'Primary'})</div>
          <div class="val">{primary_hero['scy_time'] if primary_hero else '—'}</div>
          <div class="hint">LCM: {primary_hero['lcm_time'] if primary_hero else '—'}</div>
        </div>
        <div class="stat">
          <div class="lbl">{f"{college_commit} '{str(swimmer.get('grad_year', ''))[-2:]} Depth" if college_commit else "Winter Juniors"}</div>
          <div class="val" style="font-size:18px;color:#166534;">{depth_tile_val}</div>
          <div class="hint">{depth_tile_hint}</div>
        </div>
        <div class="stat">
          <div class="lbl">Olympic Trials Shot</div>
          <div class="val">{ot_tile_val}</div>
          <div class="hint">{ot_tile_hint}</div>
        </div>
      </div>
      <div style="font-size:13px;line-height:1.6;">
        <div><strong>Latest Changes:</strong> {pulse_summary}</div>
        {f"<div>{next_meet_line}</div>" if next_meet_line else ""}
        {f"<div><strong>2028 Olympic Trials Window:</strong> Open now through May 30, 2028. Closest shot is {ot_shot['event']} ({ot_shot['cut']} cut &mdash; {ot_shot['gap']:.2f}s away).</div>" if ot_shot else ""}
        {f"<div class='muted' style='margin-top:4px;'>Recent Meets: {', '.join(recent_meets[:3])}</div>" if recent_meets else ""}
      </div>
    </div>

    {trend_chart_html}

    <h2>2. {first_name}'s 3 Core Races &amp; Goal Progress</h2>
    {''.join(hero_cards_html)}

    <h2>3. Coach's Corner: Where the Next Time Drops Will Come From</h2>
    {coach_box_html}
    <div class="table-wrap">
      <table>
        <thead><tr><th>Target Meet / Deadline</th><th>Date &amp; Location</th><th>Countdown</th><th>Where {first_name} Stands</th></tr></thead>
        <tbody>{''.join(meet_rows)}</tbody>
      </table>
    </div>

    {section_4_html}

    <h2>5. Who to Watch: Local {lsc}, Class of {swimmer.get('grad_year', '')} &amp; National Rivals</h2>
    {custom_watchlists_html}

    <div class="small" style="font-weight:700;margin:14px 0 6px;">C. Live USA {age_group} National Field Around {first_name} ({primary_scy_ev})</div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Nat Rank</th><th>Swimmer</th><th>Club</th><th>Best Time</th><th>Gap vs. {first_name}</th></tr></thead>
        <tbody>{nat_rows_html}</tbody>
      </table>
    </div>

    <div class="small" style="font-weight:700;margin:14px 0 6px;">D. Live {lsc} LSC Peers Around {first_name} ({primary_scy_ev})</div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>{lsc} Rank</th><th>Swimmer</th><th>Club</th><th>Best Time</th><th>Gap vs. {first_name}</th></tr></thead>
        <tbody>{lsc_rows_html}</tbody>
      </table>
    </div>

    {radar_rows_html}

    <h2>6. Recent Headlines (Last {NEWS_MAX_AGE_DAYS} Days)</h2>
    <ul class="news-list">{news_html}</ul>

    <h2>Appendix: Reference Math &amp; Full Event Sheet</h2>
    <div class="callout">
      <strong>How Swimcloud Recruiting Index ({current_pi:.2f}) Is Calculated:</strong> Swimcloud scores every event on a 1–100 scale (lower = faster; 1.00 = NCAA D1 standard)
      and combines a swimmer's top 4 distinct events. Active target benchmark is <strong>{active_pi_goal:.2f}</strong>; dropping 100 Y Breast to 55.00 and 200 Y Breast to 2:02.50 further improves the composite score.
    </div>
    <div class="grid-4">{slot_cards}</div>

    <div class="small" style="font-weight:700;margin:14px 0 8px;">Complete Personal Best &amp; National Cut Sheet (All 5 Strokes)</div>
    {''.join(stroke_accordions)}

    <footer>
      Private Family Dashboard &bull; Data from Swimcloud (ID {sid}), SwimSwam, GoPSUsports, SwimStandards, ScoreMeUp &amp; USA Swimming (2026–2028 &amp; 2028 Olympic Trials).
    </footer>
  </div>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Email Delivery (Real-Time Multi-Trigger Alerts + Monday Weekly Digest)
# ---------------------------------------------------------------------------
TRIGGER_LABELS = {
    "pb": "New Personal Bests",
    "cut": "New Time Standards Unlocked",
    "pi": "Recruiting Power Index Milestone",
    "rank": "National Ranking Jump",
    "rival": "Local LSC Peer Activity",
}


def parse_recipients(raw_recipients: str | list[str] | None) -> list[str]:
    if isinstance(raw_recipients, list):
        return [str(r).strip() for r in raw_recipients if str(r).strip()]
    if isinstance(raw_recipients, str):
        return [r.strip() for r in raw_recipients.split(",") if r.strip()]
    return []


def dispatch_smtp_email(recipient: str | list[str], subject: str, plain_body: str, html_body: str, log_tag: str) -> None:
    recipients = parse_recipients(recipient)
    smtp_host = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip()
    smtp_user = os.environ.get("SMTP_USER", "").strip()
    smtp_pass = "".join(os.environ.get("SMTP_PASS", "").split())
    if not (recipients and smtp_user and smtp_pass):
        return

    recipients_header = ", ".join(recipients)
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = smtp_user
    msg["To"] = recipients_header
    msg.attach(MIMEText(plain_body, "plain"))
    msg.attach(MIMEText(html_body, "html"))

    context = ssl.create_default_context()
    try:
        with smtplib.SMTP(smtp_host, 587, timeout=30) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(smtp_user, smtp_pass)
            server.sendmail(smtp_user, recipients, msg.as_string())
        print(f"[OK] Sent {log_tag} to {recipients_header}")
    except Exception as exc_587:
        try:
            with smtplib.SMTP_SSL(smtp_host, 465, context=context, timeout=30) as server:
                server.ehlo()
                server.login(smtp_user, smtp_pass)
                server.sendmail(smtp_user, recipients, msg.as_string())
            print(f"[OK] Sent {log_tag} via SSL to {recipients_header}")
        except Exception as exc_465:
            print(f"[WARN] {log_tag} skipped (587: {exc_587} | 465: {exc_465})")


def send_multi_trigger_alert(
    swimmer: dict[str, Any],
    dashboard_url: str,
    current_pi: float,
    detected_changes: dict[str, list[str]],
) -> None:
    recipient = (swimmer.get("notify_email") or "").strip()
    if not recipient or not detected_changes:
        return

    if "cut" in detected_changes:
        headline = f"New Cut Unlocked! {swimmer['name']}"
    elif "pb" in detected_changes:
        headline = f"New PB Drop! {swimmer['name']}"
    elif "rank" in detected_changes:
        headline = f"National Ranking Move! {swimmer['name']}"
    elif "pi" in detected_changes:
        headline = f"Recruiting Index Improved! {swimmer['name']}"
    else:
        headline = f"Swim Alert: {swimmer['name']}"

    sections_html = []
    plain_lines = [f"{swimmer['name']} — New Swim Alert (Index {current_pi:.2f}):", ""]
    for key in ("cut", "pb", "pi", "rank", "rival"):
        items = detected_changes.get(key, [])
        if not items:
            continue
        label = TRIGGER_LABELS[key]
        lis = "".join(f"<li style='margin-bottom:4px;'><strong>{it}</strong></li>" for it in items)
        sections_html.append(
            f"""
            <div style="margin-bottom:12px;">
              <div style="font-size:12px;font-weight:700;text-transform:uppercase;color:#0369a1;margin-bottom:4px;">{label}</div>
              <ul style="margin:0;padding-left:18px;font-size:13.5px;color:#1e293b;">{lis}</ul>
            </div>
            """
        )
        plain_lines.append(f"{label}:")
        plain_lines.extend(f"  - {it}" for it in items)

    plain_lines.append(f"\nView full dashboard: {dashboard_url}")

    html_body = f"""
    <div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:580px;background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;">
      <div style="background:#0f172a;color:#ffffff;padding:16px 20px;">
        <div style="font-size:11px;text-transform:uppercase;letter-spacing:0.06em;color:#38bdf8;font-weight:700;">Swim Milestone Alert</div>
        <h2 style="margin:4px 0 0;font-size:18px;">{swimmer['name']} &bull; Index {current_pi:.2f}</h2>
      </div>
      <div style="padding:18px 20px;">
        {''.join(sections_html)}
        <div style="margin-top:18px;">
          <a href="{dashboard_url}" style="display:inline-block;background:#0284c7;color:#ffffff;padding:10px 18px;border-radius:6px;text-decoration:none;font-weight:700;font-size:13.5px;">
            Open Interactive Swim Dashboard &rarr;
          </a>
        </div>
      </div>
    </div>
    """

    dispatch_smtp_email(
        recipient=recipient,
        subject=f"{headline} (Index {current_pi:.2f})",
        plain_body="\n".join(plain_lines),
        html_body=html_body,
        log_tag=f"multi-trigger alert ({', '.join(detected_changes.keys())})",
    )


def send_weekly_monday_digest(
    swimmer: dict[str, Any],
    dashboard_url: str,
    current_pi: float,
    current_pbs: dict[str, dict[str, str]],
    history_runs: list[dict[str, Any]],
    current_nat_rank: int | None,
) -> None:
    """Guaranteed Monday morning summary email regardless of overnight changes."""
    recipient = (swimmer.get("notify_email") or "").strip()
    if not recipient:
        return

    today = date.today()
    gender = swimmer.get("gender", "M").upper()
    hero_events = select_hero_events(current_pbs, gender)
    ot_shot = find_closest_olympic_trials_shot(current_pbs, gender)

    week_ago_iso = (today - timedelta(days=7)).isoformat()
    baseline_run = None
    for r in history_runs:
        ts = (r.get("timestamp") or "")[:10]
        if ts and ts <= week_ago_iso:
            baseline_run = r
    if baseline_run is None and history_runs:
        baseline_run = history_runs[0]

    weekly_drops: list[str] = []
    if baseline_run:
        old_pbs = baseline_run.get("pbs", {})
        for ev, info in current_pbs.items():
            curr_s = time_to_seconds(info.get("time", ""))
            old_s = time_to_seconds(old_pbs.get(ev, {}).get("time", ""))
            if curr_s is not None and old_s is not None and curr_s < old_s:
                weekly_drops.append(f"{ev}: {old_pbs[ev]['time']} → {info['time']} (-{old_s - curr_s:.2f}s)")

    next_meet = next((m for m in CHAMPIONSHIP_MEET_DEFINITIONS if m["end_date"] >= today), None)
    next_meet_txt = "None scheduled"
    if next_meet:
        d_left = (next_meet["date"] - today).days
        when_str = "THIS WEEK" if d_left <= 0 else f"in {d_left // 7} wks ({d_left}d)"
        next_meet_txt = f"{next_meet['name']} — {when_str} ({next_meet['date'].strftime('%b %d, %Y')})"

    hero_rows_html = "".join(
        f"<tr><td style='padding:6px 8px;border-bottom:1px solid #e2e8f0;'><strong>{h['canonical']}</strong></td>"
        f"<td style='padding:6px 8px;border-bottom:1px solid #e2e8f0;font-family:monospace;'>{h['scy_time']}</td>"
        f"<td style='padding:6px 8px;border-bottom:1px solid #e2e8f0;font-family:monospace;'>{h['lcm_time']}</td></tr>"
        for h in hero_events
    )

    weekly_summary_html = (
        "<ul style='margin:4px 0 0;padding-left:18px;'>" + "".join(f"<li><strong>{d}</strong></li>" for d in weekly_drops) + "</ul>"
        if weekly_drops
        else "<span style='color:#64748b;'>No new personal best drops recorded over the past 7 days.</span>"
    )

    nat_rank_line = (
        f"#{current_nat_rank} nationally in {hero_events[0]['scy_ev']}"
        if (current_nat_rank and hero_events)
        else "Tracking national rankings"
    )
    ot_line = (
        f"{ot_shot['event']}: {ot_shot['pb']} ({ot_shot['gap']:.2f}s away from {ot_shot['cut']} cut)"
        if (ot_shot and ot_shot["gap"] > 0)
        else ("QUALIFIED" if ot_shot else "Tracking LCM cuts")
    )

    weekly_lines = (
        [f"  - {d}" for d in weekly_drops]
        if weekly_drops
        else ["  - No new personal bests over the past 7 days."]
    )

    plain_lines = [
        f"Monday Swim Digest: {swimmer['name']} (Recruiting Index {current_pi:.2f})",
        f"National Standing: {nat_rank_line}",
        f"Next Big Meet: {next_meet_txt}",
        f"2028 Olympic Trials Shot: {ot_line}",
        "",
        "Past 7 Days Highlights:",
        *weekly_lines,
        "",
        f"Open full dashboard: {dashboard_url}",
    ]

    html_body = f"""
    <div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:600px;background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;">
      <div style="background:#0f172a;color:#ffffff;padding:18px 20px;">
        <div style="font-size:11px;text-transform:uppercase;letter-spacing:0.06em;color:#38bdf8;font-weight:700;">Monday Morning Weekly Digest &bull; {today.strftime('%b %d, %Y')}</div>
        <h2 style="margin:4px 0 0;font-size:19px;">{swimmer['name']} &bull; Index {current_pi:.2f}</h2>
      </div>
      <div style="padding:18px 20px;font-size:13.5px;color:#1e293b;line-height:1.55;">
        <div style="margin-bottom:12px;">
          <div><strong>National Standing:</strong> {nat_rank_line}</div>
          <div><strong>Next Big Meet:</strong> {next_meet_txt}</div>
          <div><strong>2028 Olympic Trials Shot:</strong> {ot_line}</div>
        </div>

        <div style="margin-bottom:14px;">
          <div style="font-size:12px;font-weight:700;text-transform:uppercase;color:#0369a1;margin-bottom:4px;">Past 7 Days Movement</div>
          {weekly_summary_html}
        </div>

        <table style="width:100%;border-collapse:collapse;font-size:13px;margin-bottom:16px;">
          <thead>
            <tr style="background:#f8fafc;text-align:left;">
              <th style="padding:6px 8px;border-bottom:1px solid #cbd5e1;">Core Event</th>
              <th style="padding:6px 8px;border-bottom:1px solid #cbd5e1;">SCY Best</th>
              <th style="padding:6px 8px;border-bottom:1px solid #cbd5e1;">LCM Best</th>
            </tr>
          </thead>
          <tbody>{hero_rows_html}</tbody>
        </table>

        <a href="{dashboard_url}" style="display:inline-block;background:#0284c7;color:#ffffff;padding:10px 18px;border-radius:6px;text-decoration:none;font-weight:700;font-size:13.5px;">
          Open Full Interactive Swim Dashboard &rarr;
        </a>
      </div>
    </div>
    """

    dispatch_smtp_email(
        recipient=recipient,
        subject=f"Monday Swim Digest: {swimmer['name']} (Index {current_pi:.2f})",
        plain_body="\n".join(plain_lines),
        html_body=html_body,
        log_tag="weekly Monday digest",
    )


# ---------------------------------------------------------------------------
# Main Batch Runner
# ---------------------------------------------------------------------------
def _resolve_swimmer_token(sid: str, secret_entry: dict[str, Any], swimmer: dict[str, Any]) -> str:
    token = str(secret_entry.get("token") or swimmer.get("token") or "").strip()
    if token:
        return token
    fallback = hashlib.sha256(f"swimdash-{sid}".encode("utf-8")).hexdigest()[:16]
    print(f"[WARN] No token found for swimmer {sid}; using fallback token {fallback}.")
    return fallback


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate swim dashboards and send alerts/digests.")
    parser.add_argument(
        "--weekly-digest",
        action="store_true",
        help="Force send the Monday morning weekly summary email even if no new changes occurred.",
    )
    args = parser.parse_args()

    if not CONFIG_FILE.exists():
        raise FileNotFoundError("swimmers.json not found.")

    config = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    site_base_url = config.get("site_base_url", "").rstrip("/")
    secrets_map = json.loads(os.environ.get("SWIMMER_SECRETS_JSON") or "{}")
    swimmers = [s for s in config.get("swimmers", []) if s.get("id") and s.get("id") != "0000000"]

    id_cache = load_swimcloud_id_cache()
    for s in swimmers:
        register_swimcloud_id(id_cache, s.get("name", ""), s.get("id"))

    SITE_DIR.mkdir(parents=True, exist_ok=True)
    (SITE_DIR / "index.html").write_text(
        """<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="robots" content="noindex, nofollow"><title>Swim Digest</title></head>
<body style="font-family:sans-serif;color:#475569;padding:40px;text-align:center;">
  <h3>Private Swim &amp; Recruiting Dashboards</h3>
  <p>Please use your family's direct bookmark link to view your swimmer's dashboard.</p>
</body></html>
""",
        encoding="utf-8",
    )

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        context = browser.new_context(
            viewport={"width": 1440, "height": 900},
            locale="en-US",
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        )
        context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        page = context.new_page()

        official_psu_news = scrape_gopsusports_mens_news(page)
        leaderboard_cache: dict[tuple[str, str], list[dict[str, str]]] = {}

        for swimmer in swimmers:
            sid = str(swimmer["id"]).strip()
            secret_entry = secrets_map.get(sid, {}) if isinstance(secrets_map, dict) else {}
            token = _resolve_swimmer_token(sid, secret_entry, swimmer)
            if isinstance(secret_entry, dict) and secret_entry.get("email"):
                swimmer["notify_email"] = secret_entry["email"]

            gender = swimmer.get("gender", "M").upper()
            age_group = resolve_swimmer_age_group(swimmer)
            lsc = swimmer.get("lsc", "PC").upper()

            print(f"[INFO] Processing {swimmer['name']} (ID {sid}, age group {age_group})...")
            history = load_swimmer_history(sid)
            last_run = history["runs"][-1] if history["runs"] else {}

            prev_pbs = last_run.get("pbs", {})
            prev_pi = last_run.get("power_index")
            prev_cuts = set(last_run.get("achieved_cuts", []))
            prev_nat_rank = last_run.get("nat_rank")
            prev_lsc_peers = last_run.get("lsc_peers", {})

            sc_times, official_pi, source_label = try_scrape_swimcloud(page, sid, id_cache)
            ss_times, recent_meets = parse_swimstandards_profile(page, swimmer.get("swimstandards_slug", ""))
            current_pbs = merge_pbs(swimmer.get("baseline_pbs", {}), {**ss_times, **sc_times}, prev_pbs)

            pi_info = calculate_power_index(current_pbs, gender)
            current_pi = official_pi if official_pi is not None else pi_info["composite"]
            current_cuts = compute_achieved_cuts(current_pbs, gender, age_group)

            hero_events = select_hero_events(current_pbs, gender)
            primary_scy_ev = hero_events[0]["scy_ev"] if hero_events else "100 Y Free"
            primary_pb_str = current_pbs.get(primary_scy_ev, {}).get("time", "")
            pb_sec = time_to_seconds(primary_pb_str)

            usa_key = (f"{primary_scy_ev}|{gender}|{age_group}", "usa")
            if usa_key not in leaderboard_cache:
                usas_rows = scrape_usaswimming_rankings(
                    page, primary_scy_ev, gender, age_group, lsc="", target_pb_str=primary_pb_str, above=5
                )
                faster_in_usas = (
                    sum(1 for r in usas_rows if (time_to_seconds(r.get("time", "")) or 999.0) <= pb_sec)
                    if pb_sec is not None
                    else len(usas_rows)
                )
                if not usas_rows or faster_in_usas < 5:
                    smu_rows = scrape_scoremeup_fallback(
                        page, primary_scy_ev, gender, age_group, target_pb_str=primary_pb_str, above=5
                    )
                    usas_rows = merge_ranking_boards(usas_rows, smu_rows)
                leaderboard_cache[usa_key] = usas_rows
            full_board = leaderboard_cache[usa_key]

            lsc_key = (f"{primary_scy_ev}|{gender}|{age_group}", lsc.lower())
            if lsc_key not in leaderboard_cache:
                lsc_rows = scrape_usaswimming_rankings(
                    page, primary_scy_ev, gender, age_group, lsc=lsc, target_pb_str=primary_pb_str, above=5
                )
                kws = LSC_CLUB_KEYWORDS.get(lsc, [])
                board_lsc_matches = [
                    r for r in full_board
                    if any(kw in r.get("team", "").lower() for kw in kws)
                    or swimmer["name"].lower() in r["name"].lower()
                ]
                lsc_rows = merge_ranking_boards(lsc_rows, board_lsc_matches)
                leaderboard_cache[lsc_key] = lsc_rows
            lsc_board = leaderboard_cache[lsc_key]

            radar_older: list[dict[str, str]] = []
            if primary_scy_ev == "100 Y Breast" and gender == "M":
                key_1718 = (f"{primary_scy_ev}|M|17-18", "usa")
                if key_1718 not in leaderboard_cache:
                    r17 = scrape_usaswimming_rankings(page, primary_scy_ev, "M", "17-18", lsc="")
                    if not r17:
                        r17 = scrape_scoremeup_fallback(page, primary_scy_ev, "M", "17-18")
                    leaderboard_cache[key_1718] = r17
                radar_older = [
                    r for r in leaderboard_cache[key_1718]
                    if (time_to_seconds(r.get("time", "")) or 99) < 56.00
                ]

            nat_window, current_nat_rank = build_competition_window(
                board=full_board,
                swimmer_name=swimmer["name"],
                swimmer_club=swimmer.get("club", ""),
                swimmer_pb_str=primary_pb_str,
                swimmer_id=sid,
                above=5,
                below=5,
            )

            lsc_window, _ = build_competition_window(
                board=lsc_board,
                swimmer_name=swimmer["name"],
                swimmer_club=swimmer.get("club", ""),
                swimmer_pb_str=primary_pb_str,
                swimmer_id=sid,
                above=5,
                below=5,
            )
            current_lsc_peers_map = {
                r["name"]: r["time"] for r in lsc_board if swimmer["name"].lower() not in r["name"].lower()
            }

            table_candidates: list[dict[str, str]] = []
            for r in (swimmer.get("college_depth") or {}).get("roster", []):
                table_candidates.append({"name": r.get("name", ""), "club": swimmer.get("college_commit", ""), "swimcloud_id": r.get("swimcloud_id", "")})
            for m in (swimmer.get("college_depth") or {}).get("incoming_class", []):
                table_candidates.append({"name": m.get("name", ""), "club": m.get("specialty", ""), "swimcloud_id": m.get("swimcloud_id", "")})
            for p in swimmer.get("tracked_peers") or []:
                table_candidates.append({"name": p.get("name", ""), "club": p.get("club", ""), "swimcloud_id": p.get("swimcloud_id", "")})
            for r in swimmer.get("class_rivals") or []:
                table_candidates.append({"name": r.get("name", ""), "club": r.get("commit", ""), "swimcloud_id": r.get("swimcloud_id", "")})
            for row in nat_window:
                table_candidates.append({"name": row.get("name", ""), "club": row.get("team", ""), "swimcloud_id": row.get("swimcloud_id", "")})
            for row in lsc_window:
                table_candidates.append({"name": row.get("name", ""), "club": row.get("team", ""), "swimcloud_id": row.get("swimcloud_id", "")})
            for row in radar_older[:10]:
                table_candidates.append({"name": row.get("name", ""), "club": row.get("team", ""), "swimcloud_id": row.get("swimcloud_id", "")})

            resolve_table_swimmer_ids(page, table_candidates, id_cache, max_lookups=25)
            save_swimcloud_id_cache(id_cache)

            detected_changes = detect_swimmer_changes(
                swimmer=swimmer,
                current_pbs=current_pbs,
                previous_pbs=prev_pbs,
                current_pi=current_pi,
                previous_pi=prev_pi,
                current_cuts=current_cuts,
                previous_cuts=prev_cuts,
                current_nat_rank=current_nat_rank,
                previous_nat_rank=prev_nat_rank,
                current_lsc_peers=current_lsc_peers_map,
                previous_lsc_peers=prev_lsc_peers,
                primary_event_label=primary_scy_ev,
            )

            rss_recruiting = fetch_rss_items(SWIMSWAM_RECRUITING_RSS, gender=gender, max_items=40)
            keywords = [swimmer["name"].lower(), str(swimmer.get("grad_year", "")), lsc.lower(), swimmer.get("club", "").lower()]
            if swimmer.get("college_commit"):
                keywords.append(swimmer["college_commit"].lower())
            matched_news = [n for n in rss_recruiting if any(k and k in f"{n['title']} {n['summary']}".lower() for k in keywords)]

            combined_news: list[dict[str, str]] = []
            if swimmer.get("college_commit") == "Penn State" and gender == "M":
                combined_news.extend(official_psu_news)
                rss_psu = fetch_rss_items(SWIMSWAM_PSU_RSS, gender="M", max_items=20)
                rss_bigten = fetch_rss_items(SWIMSWAM_BIGTEN_RSS, gender="M", max_items=25, required_keywords=["penn state", "nittany"])
                combined_news.extend(sorted(rss_psu + rss_bigten, key=lambda x: x["sort_ts"], reverse=True))
            combined_news.extend(matched_news or rss_recruiting[:3])

            seen_titles: set[str] = set()
            deduped_news: list[dict[str, str]] = []
            for item in combined_news:
                if item["title"].lower() not in seen_titles:
                    seen_titles.add(item["title"].lower())
                    deduped_news.append(item)

            html = build_web_dashboard(
                swimmer=swimmer,
                current_pbs=current_pbs,
                detected_changes=detected_changes,
                history_runs=history["runs"],
                nat_window=nat_window,
                lsc_window=lsc_window,
                radar_older=radar_older,
                recent_meets=recent_meets,
                news_items=deduped_news[:5],
                pi_info=pi_info,
                current_pi=current_pi,
                data_source_label=source_label,
                id_cache=id_cache,
            )

            out_filename = f"{sid}-{token}.html"
            (SITE_DIR / out_filename).write_text(html, encoding="utf-8")

            has_meaningful_change = bool(
                detected_changes.get("pb")
                or detected_changes.get("cut")
                or detected_changes.get("pi")
                or prev_pi is None
                or abs(current_pi - prev_pi) >= 0.01
            )
            record_history_run(
                history=history,
                run_entry={
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "power_index": current_pi,
                    "nat_rank": current_nat_rank,
                    "achieved_cuts": sorted(current_cuts),
                    "lsc_peers": current_lsc_peers_map,
                    "pbs": current_pbs,
                },
                has_meaningful_change=has_meaningful_change,
            )
            save_swimmer_history(sid, history)

            if site_base_url:
                dash_url = f"{site_base_url}/{out_filename}"
                if args.weekly_digest:
                    send_weekly_monday_digest(
                        swimmer=swimmer,
                        dashboard_url=dash_url,
                        current_pi=current_pi,
                        current_pbs=current_pbs,
                        history_runs=history["runs"],
                        current_nat_rank=current_nat_rank,
                    )
                elif detected_changes:
                    send_multi_trigger_alert(swimmer, dash_url, current_pi, detected_changes)

            page.wait_for_timeout(2000)

        save_swimcloud_id_cache(id_cache)
        browser.close()


if __name__ == "__main__":
    main()
