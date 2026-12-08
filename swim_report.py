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
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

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
SCOREMEUP_ROOT = "https://www.scoremeup.com"
# The dashboard's own Recruiting Index is an estimate when Swimcloud can't be read.
# Calibrated once on 2026-12-07: Swimcloud showed 21.28 when the estimate from the
# same best times was 20.97. The ratio keeps the estimate in line as times change.
PI_CALIBRATION = round(21.28 / 20.97, 4)
PACSWIM_ROOT = "https://www.pacswim.org"
PACSWIM_CACHE_FILE = Path("data") / "pacswim_cache.json"
SCOREMEUP_BASE = f"{SCOREMEUP_ROOT}/countries/USA/rankings"
PSU_NEWS_URL = "https://gopsusports.com/sports/mens-swimming-and-diving/news"
SWIMSWAM_PSU_RSS_FEEDS = ["https://swimswam.com/tag/penn-state/feed/", "https://swimswam.com/tag/penn-state-nittany-lions/feed/"]
SWIMSWAM_BIGTEN_RSS = "https://swimswam.com/tag/big-ten/feed/"
SWIMSWAM_RECRUITING_RSS = "https://swimswam.com/tag/college-recruiting/feed/"

NEWS_MAX_AGE_DAYS = 45
SWIMSWAM_MAIN_RSS = "https://swimswam.com/feed/"
# Fastest believable 17-18 boys 100 Y Breast. Anything faster is a data error on the
# ranking site ( the NCAA record is about 49.5 ).
RADAR_MIN_SEC = 50.50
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

LSC_SCOREMEUP_NAMES: dict[str, str] = {
    "PC": "Pacific Swimming",
    "SC": "Southern California Swimming",
    "SI": "San Diego Imperial Swimming",
    "CC": "Central California Swimming",
    "SN": "Sierra Nevada Swimming",
    "PN": "Pacific Northwest Swimming",
    "OR": "Oregon Swimming",
    "AZ": "Arizona Swimming",
    "CO": "Colorado Swimming",
    "UT": "Utah Swimming",
    "PV": "Potomac Valley Swimming",
    "NC": "North Carolina Swimming",
    "GA": "Georgia Swimming",
    "FL": "Florida Swimming",
    "FG": "Florida Gold Coast Swimming",
    "GU": "Gulf Swimming",
    "NT": "North Texas Swimming",
    "ST": "South Texas Swimming",
    "IL": "Illinois Swimming",
    "IN": "Indiana Swimming",
    "OH": "Ohio Swimming",
    "MI": "Michigan Swimming",
    "MN": "Minnesota Swimming",
    "WI": "Wisconsin Swimming",
    "NE": "New England Swimming",
    "MR": "Metropolitan Swimming",
    "NJ": "New Jersey Swimming",
    "MA": "Middle Atlantic Swimming",
    "VA": "Virginia Swimming",
}

LSC_ZONE_NAMES: dict[str, str] = {
    "PC": "Western Zone",
    "SC": "Western Zone",
    "SI": "Western Zone",
    "CC": "Western Zone",
    "SN": "Western Zone",
    "PN": "Western Zone",
    "OR": "Western Zone",
    "AZ": "Western Zone",
    "CO": "Western Zone",
    "UT": "Western Zone",
    "IE": "Western Zone",
    "MT": "Western Zone",
    "NM": "Western Zone",
    "SR": "Western Zone",
    "WY": "Western Zone",
    "AK": "Western Zone",
    "HI": "Western Zone",
    "PV": "Eastern Zone",
    "NE": "Eastern Zone",
    "MR": "Eastern Zone",
    "NJ": "Eastern Zone",
    "MA": "Eastern Zone",
    "VA": "Eastern Zone",
    "MD": "Eastern Zone",
    "CT": "Eastern Zone",
    "AD": "Eastern Zone",
    "NI": "Eastern Zone",
    "AM": "Eastern Zone",
    "ME": "Eastern Zone",
    "NC": "Southern Zone",
    "GA": "Southern Zone",
    "FL": "Southern Zone",
    "FG": "Southern Zone",
    "GU": "Southern Zone",
    "NT": "Southern Zone",
    "ST": "Southern Zone",
    "WT": "Southern Zone",
    "BD": "Southern Zone",
    "KY": "Southern Zone",
    "LA": "Southern Zone",
    "MS": "Southern Zone",
    "SE": "Southern Zone",
    "SC_ZONE": "Southern Zone",
    "WV": "Southern Zone",
    "IL": "Central Zone",
    "IN": "Central Zone",
    "OH": "Central Zone",
    "MI": "Central Zone",
    "MN": "Central Zone",
    "WI": "Central Zone",
    "IA": "Central Zone",
    "LE": "Central Zone",
    "MV": "Central Zone",
    "MW": "Central Zone",
    "ND": "Central Zone",
    "OK": "Central Zone",
    "OZ": "Central Zone",
    "SD": "Central Zone",
    "AR": "Central Zone",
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
            "Winter Juniors Bonus (SCY)": "57.99",
            "Winter Juniors (SCY)": "55.49", "Summer Juniors (SCY)": "54.79",
            "U.S. Open (SCY)": "53.79", "Toyota Nationals (SCY)": "52.89",
        },
        "200 Y Breast": {
            "Sectionals (SCY)": "2:11.69", "Futures (SCY)": "2:07.99",
            "Winter Juniors Bonus (SCY)": "2:07.99", "Winter Juniors (SCY)": "2:01.59",
            "Summer Juniors (SCY)": "1:59.69",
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
            return explicit_goal, f"Lower = stronger (Goal: {explicit_goal:.2f}, {current_pi - explicit_goal:.2f} to go)"
        except (TypeError, ValueError):
            pass

    base_goal = 18.60
    if current_pi <= base_goal:
        return base_goal, f"Lower = stronger (Goal: {base_goal:.2f})"

    next_goal = round(max(base_goal, (int(current_pi * 2) / 2.0) - 0.50), 2)
    if next_goal >= current_pi:
        next_goal = round(max(base_goal, current_pi - 0.50), 2)
    return next_goal, f"Lower = stronger (Next step: {next_goal:.2f}; long-term goal: {base_goal:.2f})"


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
def _is_valid_club_name(val: str) -> bool:
    """Return True if a candidate string looks like a club/team rather than a time standard or date."""
    low = clean_leaderboard_text(val).lower()
    if not low or low.isdigit() or len(low) < 2:
        return False
    if re.match(r"^\d{1,2}/\d{1,2}/\d{2,4}$", low) or re.match(r"^\d{4}-\d{2}-\d{2}$", low):
        return False
    if re.match(r"^(aaaa|aaa|aa|a|bb|b)\s*:?\s*(min|max)?\b", low):
        return False
    standard_tokens = (
        "aaaa min", "aaa min", "aa min", "a min", "bb min", "b min",
        "to next standard", "time standard", "(+", "| ", "min)",
    )
    if any(tok in low for tok in standard_tokens):
        return False
    return True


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
    clean_self_club = clean_leaderboard_text(swimmer_club)

    for r in board:
        t_s = time_to_seconds(r.get("time", ""))
        if t_s is None:
            continue
        name_key = clean_leaderboard_text(r["name"]).lower()
        if name_key in seen_names:
            continue
        seen_names.add(name_key)

        is_self = swimmer_name.lower() in name_key
        raw_team = clean_leaderboard_text(r.get("team", ""))
        team_val = clean_self_club if (is_self and clean_self_club) else (raw_team if _is_valid_club_name(raw_team) else "—")

        entry = {
            "rank": r.get("rank", ""),
            "name": clean_leaderboard_text(r["name"]),
            "swimcloud_id": swimmer_id if is_self else r.get("swimcloud_id", ""),
            "team": team_val,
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
                "team": clean_self_club or "—",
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

    if "rank" in enabled and current_nat_rank is not None and previous_nat_rank is not None:
        if (previous_nat_rank - current_nat_rank) >= 3:
            changes["rank"].append(
                f"Climbed {previous_nat_rank - current_nat_rank} spots in the {primary_event_label} (#{previous_nat_rank} → #{current_nat_rank})"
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
# Live Scraping (Swimcloud, SwimStandards Profile & Rankings, ScoreMeUp LSC/Zone/USA)
# ---------------------------------------------------------------------------
def is_cloudflare_blocked(html_text: str) -> bool:
    """True only for Cloudflare's interstitial challenge page.

    Normal Swimcloud pages also load a /cdn-cgi/challenge-platform/ script, so
    that string must not count as a block ( it made every fetch look blocked ).
    """
    lower = html_text.lower()
    markers = [
        "<title>just a moment...</title>",
        "attention required! | cloudflare",
        "cf-browser-verification",
        "performing security verification",
    ]
    return any(m in lower for m in markers)


SWIMCLOUD_COURSE_CODES = {"SCY": "Y", "LCM": "L", "SCM": "S"}
SWIMCLOUD_STROKES = {
    "free": "Free", "freestyle": "Free", "back": "Back", "backstroke": "Back",
    "breast": "Breast", "breaststroke": "Breast", "fly": "Fly", "butterfly": "Fly", "im": "IM",
}


def normalize_swimcloud_event(raw_event: str, course_hint: str = "") -> str | None:
    """Turn Swimcloud event labels into this script's '100 Y Breast' form.

    Handles '100 Breast SCY' (current Swimcloud times table), '100 Y Breast',
    and '100 Breast' plus a separate course hint.
    """
    clean = " ".join(raw_event.strip().split())
    m_direct = re.match(r"^(\d+)\s+([YLS])\s+(Free|Back|Breast|Fly|IM)$", clean, re.I)
    if m_direct:
        dist, code, stroke = m_direct.groups()
        return f"{dist} {code.upper()} {SWIMCLOUD_STROKES[stroke.lower()]}"
    m_split = re.match(
        r"^(\d+)\s+(Free|Freestyle|Back|Backstroke|Breast|Breaststroke|Fly|Butterfly|IM)(?:\s+(SCY|LCM|SCM))?$",
        clean,
        re.I,
    )
    if m_split:
        dist, stroke_raw, course = m_split.groups()
        course = (course or "").upper()
        if not course:
            c_upper = course_hint.upper()
            course = "LCM" if ("LCM" in c_upper or "50M" in c_upper) else ("SCM" if "SCM" in c_upper else "SCY")
        return f"{dist} {SWIMCLOUD_COURSE_CODES[course]} {SWIMCLOUD_STROKES[stroke_raw.lower()]}"
    return None


def _course_for_event(norm_ev: str) -> str:
    code = norm_ev.split()[1]
    return {"Y": "SCY", "L": "LCM", "S": "SCM"}[code]


def parse_swimcloud_times(html_text: str) -> dict[str, dict[str, str]]:
    """Parse the personal bests table on swimcloud.com/swimmer/<id>/times/."""
    soup = BeautifulSoup(html_text, "lxml")
    times: dict[str, dict[str, str]] = {}
    for row in soup.select("table tbody tr"):
        cells = row.find_all("td")
        if len(cells) < 2:
            continue
        norm_ev = normalize_swimcloud_event(cells[0].get_text(" ", strip=True))
        time_txt = cells[1].get_text(" ", strip=True)
        if not norm_ev or time_to_seconds(time_txt) is None:
            continue
        entry = {
            "time": re.sub(r"[^\d:.]", "", time_txt),
            "course": _course_for_event(norm_ev),
            "stroke": detect_stroke(norm_ev),
            "source": "swimcloud",
        }
        if len(cells) >= 5:
            entry["meet"] = cells[3].get_text(" ", strip=True)
            entry["date"] = cells[4].get_text(" ", strip=True)
        tag = cells[2].get_text(" ", strip=True) if len(cells) >= 3 else ""
        if tag:
            entry["tag"] = tag
        prev = times.get(norm_ev)
        if prev is None or time_to_seconds(entry["time"]) < time_to_seconds(prev["time"]):
            times[norm_ev] = entry
    return times


def _ordinal_to_int(text: str) -> int | None:
    m = re.search(r"(\d[\d,]*)\s*(?:st|nd|rd|th)?", text or "")
    return int(m.group(1).replace(",", "")) if m else None


def parse_swimcloud_profile(html_text: str) -> dict[str, Any]:
    """Pull Power Index and recruiting class ranks from a Swimcloud swimmer profile."""
    soup = BeautifulSoup(html_text, "lxml")
    out: dict[str, Any] = {"power_index": None, "class_rank": None, "state_rank": None, "class_year": None, "state": None}

    pi_link = soup.select_one('a[href*="/powerindex"]')
    if pi_link:
        m = re.search(r"\d{1,3}\.\d{2}", pi_link.get_text(" ", strip=True))
        if m:
            out["power_index"] = float(m.group(0))
    if out["power_index"] is None:
        m_pi = re.search(r"Power\s*Index\s*[:\-]?\s*(\d{1,3}\.\d{2})", soup.get_text(" ", strip=True), re.I)
        if m_pi:
            out["power_index"] = float(m_pi.group(1))

    for link in soup.select('a[href*="/recruiting/rankings/"]'):
        m = re.search(r"/recruiting/rankings/(\d{4})/[MF]/(?:([A-Z]{2})/)?", link.get("href", ""))
        if not m:
            continue
        rank = _ordinal_to_int(link.get_text(" ", strip=True))
        if rank is None:
            continue
        out["class_year"] = int(m.group(1))
        if m.group(2):
            out["state"], out["state_rank"] = m.group(2), rank
        else:
            out["class_rank"] = rank
    return out


def try_scrape_swimcloud(page: Any, swimmer_id: str, id_cache: dict[str, str]) -> dict[str, Any]:
    """Fetch a swimmer's Swimcloud profile and best times.

    Returns a dict with ok, times, power_index, class_rank, state_rank and error.
    ok is False when Swimcloud could not be reached or returned no usable data,
    so callers can fall back to last known values instead of guessing.
    """
    result: dict[str, Any] = {
        "ok": False, "times": {}, "power_index": None, "class_rank": None,
        "state_rank": None, "class_year": None, "state": None, "error": "",
    }
    if not swimmer_id or swimmer_id == "0000000":
        result["error"] = "no Swimcloud ID"
        return result
    try:
        resp_prof = page.goto(f"{SWIMCLOUD_BASE}/swimmer/{swimmer_id}/", wait_until="domcontentloaded", timeout=25000)
        try:
            page.wait_for_selector('a[href*="/powerindex"]', timeout=8000)
        except Exception:
            pass
        prof_html = page.content()
        if (resp_prof and resp_prof.status in {403, 429, 503}) or is_cloudflare_blocked(prof_html):
            result["error"] = f"profile blocked (status {resp_prof.status if resp_prof else '?'})"
            return _report_swimcloud(result, swimmer_id)
        harvest_swimcloud_links_from_soup(BeautifulSoup(prof_html, "lxml"), id_cache)
        result.update(parse_swimcloud_profile(prof_html))

        resp_times = page.goto(f"{SWIMCLOUD_BASE}/swimmer/{swimmer_id}/times/", wait_until="domcontentloaded", timeout=25000)
        try:
            page.wait_for_selector("table tbody tr", timeout=10000)
        except Exception:
            pass
        times_html = page.content()
        if (resp_times and resp_times.status in {403, 429, 503}) or is_cloudflare_blocked(times_html):
            result["error"] = f"times blocked (status {resp_times.status if resp_times else '?'})"
            return _report_swimcloud(result, swimmer_id)
        harvest_swimcloud_links_from_soup(BeautifulSoup(times_html, "lxml"), id_cache)
        result["times"] = parse_swimcloud_times(times_html)
        result["ok"] = bool(result["times"])
        if not result["ok"]:
            result["error"] = "times table empty"
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    return _report_swimcloud(result, swimmer_id)


def _report_swimcloud(result: dict[str, Any], swimmer_id: str) -> dict[str, Any]:
    if result["ok"]:
        print(f"[OK] Swimcloud {swimmer_id}: {len(result['times'])} best times, PI {result['power_index']}, class rank {result['class_rank']}", flush=True)
    else:
        print(f"[WARN] Swimcloud fetch failed for {swimmer_id}: {result['error']}", flush=True)
    return result


SCOREMEUP_STROKES = {"free": "Free", "back": "Back", "breast": "Breast", "fly": "Fly", "im": "IM"}


def normalize_scoremeup_event(raw_event: str) -> str | None:
    """'Breast 100 Y' -> '100 Y Breast'; 'IM 200 M' -> '200 L IM' ( M = long course meters )."""
    m = re.match(r"^(Free|Back|Breast|Fly|IM)\s+(\d+)\s+([YMS])$", " ".join(raw_event.split()), re.I)
    if not m:
        return None
    stroke, dist, course = m.groups()
    code = {"Y": "Y", "M": "L", "S": "S"}[course.upper()]
    return f"{dist} {code} {SCOREMEUP_STROKES[stroke.lower()]}"


def _scoremeup_rank(cell_text: str) -> int | None:
    txt = cell_text.strip().replace(",", "")
    return int(txt) if txt.isdigit() else None


def parse_scoremeup_swimmer(html_text: str) -> dict[str, dict[str, Any]]:
    """Parse the Personal Best tables on scoremeup.com/swimmers/<slug>.

    Each event carries time, date, standard and unofficial ranks for the
    swimmer's age group: team, LSC, zone and USA.
    """
    soup = BeautifulSoup(html_text, "lxml")
    out: dict[str, dict[str, Any]] = {}
    for table in soup.find_all("table"):
        header = [th.get_text(" ", strip=True) for th in table.find_all("th")]
        if not header or header[0] != "Event" or "USA" not in header:
            continue
        for row in table.find_all("tr"):
            cells = row.find_all("td", recursive=False)
            if len(cells) < 11:
                continue
            norm_ev = normalize_scoremeup_event(cells[0].get_text(" ", strip=True))
            time_txt = cells[1].get_text(" ", strip=True)
            if not norm_ev or time_to_seconds(time_txt) is None:
                continue
            out[norm_ev] = {
                "time": re.sub(r"[^\d:.]", "", time_txt),
                "course": _course_for_event(norm_ev),
                "stroke": detect_stroke(norm_ev),
                "date": cells[4].get_text(" ", strip=True),
                "standard": cells[5].get_text(" ", strip=True),
                "source": "scoremeup",
                "ranks": {
                    "team": _scoremeup_rank(cells[7].get_text(" ", strip=True)),
                    "lsc": _scoremeup_rank(cells[8].get_text(" ", strip=True)),
                    "zone": _scoremeup_rank(cells[9].get_text(" ", strip=True)),
                    "usa": _scoremeup_rank(cells[10].get_text(" ", strip=True)),
                },
            }
    return out


def scoremeup_slug_for(swimmer: dict[str, Any]) -> str:
    if swimmer.get("scoremeup_slug"):
        return swimmer["scoremeup_slug"]
    return re.sub(r"[^a-z0-9]+", "-", swimmer.get("name", "").lower()).strip("-")


def fetch_scoremeup_swimmer(page: Any, slug: str, attempts: int = 2) -> dict[str, Any]:
    """ScoreMeUp is sometimes slow to answer, so a timeout is retried once."""
    for attempt in range(1, attempts + 1):
        result = _fetch_scoremeup_once(page, slug)
        if result["ok"] or "Timeout" not in result["error"] or attempt == attempts:
            break
        print(f"[INFO] ScoreMeUp {slug} timed out; retrying ( attempt {attempt + 1} of {attempts} )", flush=True)
        page.wait_for_timeout(5000)
    if result["ok"]:
        print(f"[OK] ScoreMeUp {slug}: {len(result['times'])} best times", flush=True)
    else:
        print(f"[WARN] ScoreMeUp fetch failed for {slug}: {result['error']}", flush=True)
    return result


def _fetch_scoremeup_once(page: Any, slug: str) -> dict[str, Any]:
    result: dict[str, Any] = {"ok": False, "times": {}, "error": ""}
    try:
        resp = page.goto(f"{SCOREMEUP_ROOT}/swimmers/{slug}", wait_until="domcontentloaded", timeout=30000)
        html_text = page.content()
        if (resp and resp.status >= 400) or is_cloudflare_blocked(html_text):
            result["error"] = f"blocked or missing (status {resp.status if resp else '?'})"
        else:
            result["times"] = parse_scoremeup_swimmer(html_text)
            result["ok"] = bool(result["times"])
            if not result["ok"]:
                result["error"] = "no personal best table"
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


# ---------------------------------------------------------------------------
# Pacific Swimming official results ( SDIF .cl2 files inside the "SD3" zips )
# ---------------------------------------------------------------------------
SDIF_STROKES = {"1": "Free", "2": "Back", "3": "Breast", "4": "Fly", "5": "IM"}
SDIF_COURSES = {"Y": "Y", "1": "Y", "S": "S", "2": "S", "L": "L", "3": "L"}
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_pacswim_results_index(html_text: str, year: int) -> list[dict[str, str]]:
    """List meets with an SD3 zip on pacswim.org/swim-meet-results?year=YYYY."""
    soup = BeautifulSoup(html_text, "lxml")
    meets: list[dict[str, str]] = []
    for row in soup.select("tr"):
        zip_link = next((a for a in row.find_all("a", href=True) if a["href"].lower().endswith(".zip")), None)
        if not zip_link:
            continue
        date_cell = row.find("td", class_="date")
        meet_cell = row.find("td", class_="meet")
        end_date = ""
        if date_cell:
            parts = re.findall(r"([A-Za-z]{3})\.?\s+(\d{1,2})", date_cell.get_text(" ", strip=True))
            if parts:
                mon, day = parts[-1]
                if mon.lower() in MONTHS:
                    end_date = date(year, MONTHS[mon.lower()], int(day)).isoformat()
        meets.append({
            "url": urllib.parse.urljoin(PACSWIM_ROOT + "/", zip_link["href"]),
            "meet": meet_cell.get_text(" ", strip=True) if meet_cell else "",
            "end_date": end_date,
        })
    return meets


def _sdif_field(line: str, start: int, length: int) -> str:
    return line[start - 1:start - 1 + length]


def _sdif_time(raw: str) -> str | None:
    txt = raw.strip()
    return txt if re.fullmatch(r"(\d{1,2}:)?\d{1,2}\.\d{2}", txt) else None


def parse_sdif_swims(text: str, last_name: str, first_name: str) -> list[dict[str, Any]]:
    """Individual swims for one swimmer from an SDIF ( .cl2 / .sd3 ) results file.

    Uses D0 records: name at 12, age at 64, event distance at 68, stroke at 72, swim date at
    81, prelim time at 98 and finals time at 116 ( the seed time at 89 is ignored ).
    """
    meet_name = ""
    target = f"{last_name}, {first_name}".lower()
    swims: list[dict[str, Any]] = []
    current: dict[str, dict[str, Any]] = {}  # round code -> swim, for the swimmer's last D0
    for line in text.splitlines():
        if line.startswith("B1") and not meet_name:
            meet_name = _sdif_field(line, 12, 30).strip()
        if line.startswith("G0"):
            # G0: split count 57/2, split distance 59/4, code 63 ( C cumulative, I interval ),
            # up to 10 times of 8 at 64, prelim/final code at 144.
            swim = current.get(_sdif_field(line, 144, 1).strip() or "F")
            if swim is None:
                continue
            code = _sdif_field(line, 63, 1)
            for k in range(10):
                t = _sdif_time(_sdif_field(line, 64 + 8 * k, 8))
                if t:
                    swim.setdefault("_raw_splits", []).append(time_to_seconds(t) or 0.0)
            swim["_split_code"] = code
            swim["split_distance"] = int(_sdif_field(line, 59, 4).strip() or 0)
            continue
        if line.startswith(("D0", "D3", "E0", "F0", "C1")):
            current = {}
        if not line.startswith("D0"):
            continue
        name = _sdif_field(line, 12, 28).strip().lower()
        if name != target and not name.startswith(target + " "):
            continue
        dist = _sdif_field(line, 68, 4).strip()
        stroke = SDIF_STROKES.get(_sdif_field(line, 72, 1))
        swim_date = _sdif_field(line, 81, 8)
        if not dist.isdigit() or not stroke:
            continue
        for t_start, c_start, rnd in ((98, 106, "P"), (116, 124, "F")):
            t = _sdif_time(_sdif_field(line, t_start, 8))
            course = SDIF_COURSES.get(_sdif_field(line, c_start, 1).strip())
            if not t or not course:
                continue
            iso = f"{swim_date[4:8]}-{swim_date[0:2]}-{swim_date[2:4]}" if swim_date.isdigit() else ""
            swim = {"event": f"{dist} {course} {stroke}", "time": t, "date": iso, "meet": meet_name, "round": rnd}
            age = _sdif_field(line, 64, 2).strip()
            if age.isdigit() and 5 <= int(age) <= 25:
                swim["age"] = int(age)
            swims.append(swim)
            current[rnd] = swim
    for swim in swims:
        raw = swim.pop("_raw_splits", None)
        code = swim.pop("_split_code", "C")
        if not raw:
            continue
        cumulative = raw if code != "I" else [round(sum(raw[: i + 1]), 2) for i in range(len(raw))]
        total = time_to_seconds(swim["time"]) or 0.0
        if cumulative and abs(cumulative[-1] - total) > 0.05 and len(cumulative) * swim.get("split_distance", 0) < int(swim["event"].split()[0]):
            cumulative.append(total)
        if cumulative and abs(cumulative[-1] - total) <= 0.05:
            swim["splits"] = [round(c, 2) for c in cumulative]
        swim.pop("split_distance", None)
    return swims


def read_results_zip(blob: bytes) -> str:
    import io
    import zipfile

    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        for name in zf.namelist():
            if name.lower().endswith((".cl2", ".sd3")):
                return zf.read(name).decode("latin-1")
    return ""


PACSWIM_CACHE_VERSION = 2  # 2: swims carry round and splits


def load_pacswim_cache() -> dict[str, Any]:
    if PACSWIM_CACHE_FILE.exists():
        cache = json.loads(PACSWIM_CACHE_FILE.read_text(encoding="utf-8"))
        if cache.get("version") == PACSWIM_CACHE_VERSION:
            return cache
    # Older cache: read the meet files again so swims gain splits.
    return {"version": PACSWIM_CACHE_VERSION, "seen": {}}


def fetch_pacswim_swims(
    page: Any,
    swimmer: dict[str, Any],
    cache: dict[str, Any],
    today: date | None = None,
    backfill_days: int | None = None,
    max_downloads: int = 600,
) -> dict[str, Any]:
    """Check Pacific Swimming's results list for new meet files and pull the swimmer's swims.

    Each zip is read once; only this swimmer's swims are kept in the cache.
    """
    today = today or date.today()
    if backfill_days is None:
        # Read every year since he started racing seriously, so old best times count too.
        since = date.fromisoformat(swimmer.get("results_since") or "2022-01-01")
        backfill_days = (today - since).days
    parts = swimmer.get("name", "").split()
    first, last = (parts[0], parts[-1]) if len(parts) >= 2 else ("", "")
    seen: dict[str, Any] = cache.setdefault("seen", {})
    result: dict[str, Any] = {"ok": False, "new_meets": 0, "error": ""}
    try:
        index: list[dict[str, str]] = []
        for year in range((today - timedelta(days=backfill_days)).year, today.year + 1):
            resp = page.goto(f"{PACSWIM_ROOT}/swim-meet-results?year={year}", wait_until="domcontentloaded", timeout=30000)
            html_text = page.content()
            if (resp and resp.status >= 400) or is_cloudflare_blocked(html_text):
                raise RuntimeError(f"results list blocked (status {resp.status if resp else '?'})")
            index.extend(parse_pacswim_results_index(html_text, year))
        cutoff = (today - timedelta(days=backfill_days)).isoformat()
        todo = [m for m in index if m["url"] not in seen and m["end_date"] and m["end_date"] >= cutoff]
        for meet in sorted(todo, key=lambda m: m["end_date"], reverse=True)[:max_downloads]:
            resp = page.request.get(meet["url"], timeout=30000)
            if not resp.ok:
                continue
            swims = parse_sdif_swims(read_results_zip(resp.body()), last, first)
            seen[meet["url"]] = {"meet": meet["meet"], "end_date": meet["end_date"], "swims": swims}
            result["new_meets"] += 1
        result["ok"] = True
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    if result["ok"]:
        print(f"[OK] Pacific Swimming: {result['new_meets']} new meet files checked", flush=True)
    else:
        print(f"[WARN] Pacific Swimming fetch failed: {result['error']}", flush=True)
    return result


# Other swimming organizations ( LSCs ) that post Hy-Tek result zips for meets he travels to.
# Each page is read for zip links; a zip's SDIF file is read once, like Pacific Swimming's.
OTHER_LSC_RESULT_PAGES = {
    "Sierra Nevada": "https://www.gomotionapp.com/team/snslsc/page/meet-results",
}


def fetch_other_lsc_swims(page: Any, swimmer: dict[str, Any], cache: dict[str, Any], max_downloads: int = 40) -> None:
    parts = swimmer.get("name", "").split()
    first, last = (parts[0], parts[-1]) if len(parts) >= 2 else ("", "")
    seen: dict[str, Any] = cache.setdefault("seen", {})
    for lsc_name, url in OTHER_LSC_RESULT_PAGES.items():
        new = with_swims = 0
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1500)
            links = page.eval_on_selector_all(
                "a[href]",
                "els => els.filter(e => /\\.zip(\\?|$)/i.test(e.href)).map(e => [e.href, (e.closest('tr') || e.parentElement).innerText])",
            )
            for href, row_text in [lnk for lnk in links if lnk[0] not in seen][:max_downloads]:
                resp = page.request.get(href, timeout=60000)
                if not resp.ok:
                    continue
                try:
                    text = read_results_zip(resp.body())
                except Exception:
                    text = ""
                swims = parse_sdif_swims(text, last, first) if text else []
                name = " ".join((row_text or "").split())[:80] or href.rsplit("/", 1)[-1]
                end = max((sw["date"] for sw in swims if sw.get("date")), default="")
                seen[href] = {"meet": f"{name} ({lsc_name})", "end_date": end, "swims": swims, "lsc": lsc_name, "sdif": bool(text)}
                new += 1
                with_swims += bool(swims)
            print(f"[OK] {lsc_name} results: {len(links)} files listed, {new} new read, {with_swims} with {first}'s swims", flush=True)
        except Exception as exc:
            print(f"[WARN] {lsc_name} results skipped: {type(exc).__name__}: {exc}", flush=True)


def pacswim_best_times(cache: dict[str, Any]) -> dict[str, dict[str, str]]:
    best: dict[str, dict[str, str]] = {}
    for meet in cache.get("seen", {}).values():
        for swim in meet.get("swims", []):
            ev = swim["event"]
            if time_to_seconds(swim["time"]) is None:
                continue
            if ev not in best or time_to_seconds(swim["time"]) < time_to_seconds(best[ev]["time"]):
                best[ev] = {
                    "time": swim["time"], "course": _course_for_event(ev), "stroke": detect_stroke(ev),
                    "date": swim["date"], "meet": swim["meet"], "source": "pacswim",
                }
    return best


def pacswim_recent_meets(cache: dict[str, Any], limit: int = 4) -> list[str]:
    meets = [m for m in cache.get("seen", {}).values() if m.get("swims")]
    meets.sort(key=lambda m: m.get("end_date", ""), reverse=True)
    return [f"{m['meet']} ({m['end_date']})" for m in meets[:limit]]


def progress_series(cache: dict[str, Any]) -> dict[str, list[dict[str, str]]]:
    """Every official swim per event ( course kept separate ), oldest first.

    Where prelims and finals fall on the same day, only the faster swim is kept.
    """
    by_event: dict[str, dict[str, dict[str, str]]] = {}
    for meet in cache.get("seen", {}).values():
        for swim in meet.get("swims", []):
            sec = time_to_seconds(swim.get("time", ""))
            if sec is None or not swim.get("date"):
                continue
            day = by_event.setdefault(swim["event"], {})
            cur = day.get(swim["date"])
            if cur is None or sec < (time_to_seconds(cur["time"]) or 9e9):
                day[swim["date"]] = swim
    return {ev: [days[d] for d in sorted(days)] for ev, days in by_event.items()}


def _fmt_secs(sec: float) -> str:
    if sec >= 60:
        return f"{int(sec // 60)}:{sec - int(sec // 60) * 60:05.2f}"
    return f"{sec:.2f}"


def render_progress_chart(event: str, swims: list[dict[str, str]]) -> str:
    """Small inline SVG line chart for one event. Faster times plot higher."""
    import html as _html

    w, h, left, right, top, bottom = 320, 150, 46, 12, 14, 26
    pts = [(date.fromisoformat(s["date"]), time_to_seconds(s["time"]) or 0.0, s) for s in swims]
    d0, d1 = pts[0][0], pts[-1][0]
    span_days = max((d1 - d0).days, 1)
    lo, hi = min(p[1] for p in pts), max(p[1] for p in pts)
    pad = max((hi - lo) * 0.15, 0.3)
    lo, hi = lo - pad, hi + pad

    def x(d: date) -> float:
        return left + (w - left - right) * ((d - d0).days / span_days if len(pts) > 1 else 0.5)

    def y(sec: float) -> float:  # faster ( smaller ) is higher on the chart
        return top + (h - top - bottom) * ((sec - lo) / (hi - lo))

    best = min(p[1] for p in pts)
    path = " ".join(f"{'M' if i == 0 else 'L'}{x(d):.1f},{y(t):.1f}" for i, (d, t, _) in enumerate(pts))
    dots = "".join(
        f"<circle cx='{x(d):.1f}' cy='{y(t):.1f}' r='{5 if t == best else 4}' fill='#4338ca' stroke='#fff' stroke-width='2'>"
        f"<title>{_html.escape(sw['time'])} on {d.strftime('%b %d, %Y')} at {_html.escape(sw.get('meet', ''))}</title></circle>"
        for d, t, sw in pts
    )
    grid = "".join(
        f"<line x1='{left}' x2='{w - right}' y1='{y(v):.1f}' y2='{y(v):.1f}' stroke='#e5e7eb' stroke-width='1'/>"
        f"<text x='{left - 6}' y='{y(v) + 4:.1f}' font-size='10' fill='#6b7280' text-anchor='end'>{_fmt_secs(v)}</text>"
        for v in (lo + pad, hi - pad) if hi - lo > 0
    )
    axis = (
        f"<text x='{left}' y='{h - 6}' font-size='10' fill='#6b7280'>{d0.strftime('%b %Y')}</text>"
        f"<text x='{w - right}' y='{h - 6}' font-size='10' fill='#6b7280' text-anchor='end'>{d1.strftime('%b %Y')}</text>"
    )
    last = pts[-1]
    note = f"Best {_fmt_secs(best)} &bull; last {last[2]['time']} ({last[0].strftime('%b %d')}) &bull; {len(pts)} swims"
    return (
        f"<div class='stat'><div class='lbl'>{_html.escape(event)}</div>"
        f"<svg viewBox='0 0 {w} {h}' width='100%' role='img' aria-label='{_html.escape(event)} times over time, higher is faster'>"
        f"{grid}<path d='{path}' fill='none' stroke='#4338ca' stroke-width='2' stroke-linejoin='round'/>{dots}{axis}</svg>"
        f"<div class='hint'>{note}</div></div>"
    )


def render_progress_section(series: dict[str, list[dict[str, str]]], first_name: str, primary_event: str = "") -> str:
    """One chart at a time, picked from a row of event buttons ( CSS only, no script )."""
    import html as _html

    events = [ev for ev, swims in sorted(series.items(), key=lambda kv: (-len(kv[1]), kv[0])) if len(swims) >= 2][:9]
    if not events:
        return ""
    if primary_event in events:
        events.remove(primary_event)
        events.insert(0, primary_event)
    year_ago = (datetime.now(PACIFIC).date() - timedelta(days=365)).isoformat()
    inputs, labels, panels, rules = [], [], [], []
    for i, ev in enumerate(events):
        swims = series[ev]
        best = min(time_to_seconds(s["time"]) or 9e9 for s in swims)
        older = [time_to_seconds(s["time"]) or 9e9 for s in swims if s["date"] <= year_ago]
        change = ""
        if older:
            d = best - min(older)
            change = "no change" if round(d, 2) == 0 else f"{d:+.2f}s"
            color = "#15803d" if round(d, 2) < 0 else "#6b7280"
            change = f"<span style='color:{color};font-weight:700;'>{change}</span>"
        short = _html.escape(ev.replace(" Y ", " ").replace(" L ", " LCM ").replace(" S ", " SCM "))
        inputs.append(f"<input type='radio' name='ptab' id='pt{i}'{' checked' if i == 0 else ''}>")
        labels.append(f"<label for='pt{i}'>{short}{(' ' + change) if change else ''}</label>")
        panels.append(f"<div class='ppanel' id='pp{i}'>{render_progress_chart(ev, swims)}</div>")
        rules.append(f"#pt{i}:checked~.ptabs label[for=pt{i}]{{background:#4338ca;color:#fff;border-color:#4338ca}}"
                     f"#pt{i}:checked~.ptabs label[for=pt{i}] span{{color:#fff!important}}"
                     f"#pt{i}:checked~.ppanels #pp{i}{{display:block}}")
    style = (
        "<style>.progress-tabs>input{position:absolute;opacity:0;pointer-events:none}"
        ".ptabs{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px}"
        ".ptabs label{cursor:pointer;border:1px solid #d1d5db;border-radius:999px;padding:5px 11px;font-size:13px;background:#fff}"
        ".ptabs label span{font-size:12px}.ppanel{display:none;max-width:640px}"
        + "".join(rules)
        + "</style>"
    )
    return (
        f"<h2 id='progress'>Progress by Event (Official Pacific Swimming Results)</h2>"
        f"<div class='muted small' style='margin-bottom:8px;'>Pick an event. The figure on each button is the change in "
        f"{first_name}'s best official time over the last year. Each dot is his fastest official swim that day; higher is faster. "
        f"Tap a dot for the meet.</div>"
        f"{style}<div class='progress-tabs'>{''.join(inputs)}<div class='ptabs'>{''.join(labels)}</div>"
        f"<div class='ppanels'>{''.join(panels)}</div></div>"
    )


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


def _event_to_swimstandards_slug(event_name: str, gender: str, age_group: str, lsc: str = "") -> str:
    parts = event_name.strip().split()
    dist = parts[0]
    course = "lcm" if parts[1].upper() == "L" else ("scm" if parts[1].upper() == "S" else "scy")
    stroke_code = {
        "free": "fr",
        "back": "bk",
        "breast": "br",
        "fly": "fl",
        "im": "im",
    }.get(parts[2].lower(), parts[2].lower()[:2])
    g_slug = "male" if gender.upper() == "M" else "female"
    scope = lsc.strip().lower() if lsc.strip() else "usa"
    return f"{dist}{stroke_code}-{course}-{age_group}-{g_slug}-{scope}"


def scrape_swimstandards_rankings(
    page: Any,
    event_name: str,
    gender: str,
    age_group: str,
    lsc: str = "",
    target_pb_str: str = "",
    above: int = 5,
    max_pages: int = 4,
    blocked_state: dict[str, bool] | None = None,
) -> list[dict[str, str]]:
    """Scrape public unpaywalled rankings starting at #1 from SwimStandards, short-circuiting on 403/Cloudflare."""
    if blocked_state and blocked_state.get("swimstandards_rankings"):
        return []

    base_slug = _event_to_swimstandards_slug(event_name, gender, age_group, lsc=lsc)
    rows: list[dict[str, str]] = []
    seen_entries: set[tuple[str, str, str]] = set()
    pb_sec = time_to_seconds(target_pb_str)

    for pg in range(1, max_pages + 1):
        if pb_sec is not None:
            faster_count = sum(1 for r in rows if (time_to_seconds(r.get("time", "")) or 999.0) <= pb_sec)
            slower_count = sum(1 for r in rows if (time_to_seconds(r.get("time", "")) or 0.0) > pb_sec)
            if faster_count >= (above + 2) and slower_count >= (above + 2):
                break

        url = f"{SWIMSTANDARDS_BASE}/rankings/{base_slug}" + (f"?page={pg}" if pg > 1 else "")
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(1200)
            html = page.content()
            status_code = resp.status if resp else 0
            if status_code in {403, 503} or is_cloudflare_blocked(html):
                if blocked_state is not None:
                    blocked_state["swimstandards_rankings"] = True
                print(f"[INFO] SwimStandards rankings blocked (status={status_code}); skipping remaining /rankings/ calls.")
                return []

            soup = BeautifulSoup(html, "lxml")
            page_added = 0

            for tr in soup.select("table tr"):
                cells = [clean_leaderboard_text(c.get_text(" ", strip=True)) for c in tr.find_all(["td", "th"])]
                if len(cells) < 4:
                    continue
                rank_digits = re.sub(r"[^\d]", "", cells[0])
                if not rank_digits:
                    continue

                raw_name = re.sub(r"^Name\s+", "", cells[1], flags=re.I).strip()
                raw_name = re.sub(r"\s+\d{1,2}$", "", raw_name).strip()

                time_val = ""
                team_val = ""
                date_val = ""
                for cell in cells[2:]:
                    clean_c = re.sub(r"^(Time|Team|Meet Start)\s+", "", cell, flags=re.I).strip()
                    if not time_val and re.match(r"^\d{1,2}:\d{2}\.\d{2}$|^\d{2}\.\d{2}$", clean_c):
                        time_val = clean_c
                    elif not date_val and re.match(r"^\d{4}-\d{2}-\d{2}$|^\d{1,2}/\d{1,2}/\d{2,4}$", clean_c):
                        date_val = clean_c
                    elif not team_val and _is_valid_club_name(clean_c) and not clean_c.startswith("<"):
                        team_val = clean_c

                if raw_name and time_to_seconds(time_val) is not None:
                    sig = (rank_digits, raw_name.lower(), time_val)
                    if sig not in seen_entries:
                        seen_entries.add(sig)
                        rows.append(
                            {
                                "rank": rank_digits,
                                "name": raw_name,
                                "time": time_val,
                                "lsc": lsc.upper(),
                                "team": team_val or "—",
                                "date": date_val,
                            }
                        )
                        page_added += 1

            if page_added == 0:
                break
        except Exception as exc:
            print(f"[WARN] SwimStandards rankings scrape skipped ({base_slug} p{pg}): {exc}")
            break

    return rows


def _build_scoremeup_base_url(scope: str = "usa", lsc: str = "", zone: str = "") -> str:
    """Resolve ScoreMeUp rankings base URL for USA, an LSC (e.g., PC -> Pacific Swimming), or a Zone."""
    sc = scope.strip().lower()
    if sc == "lsc" and lsc.strip():
        code = lsc.strip().upper()
        lsc_full = LSC_SCOREMEUP_NAMES.get(code, lsc.strip())
        return f"{SCOREMEUP_ROOT}/lsc/{urllib.parse.quote(lsc_full)}/rankings"
    if sc == "zone":
        zone_full = zone.strip() or LSC_ZONE_NAMES.get(lsc.strip().upper(), "")
        if zone_full:
            return f"{SCOREMEUP_ROOT}/zones/{urllib.parse.quote(zone_full)}/rankings"
    return SCOREMEUP_BASE


def _parse_scoremeup_table(soup: BeautifulSoup, lsc_code: str = "") -> list[dict[str, str]]:
    """Deterministically parse ScoreMeUp ranking tables using header indices while skipping time standards."""
    parsed: list[dict[str, str]] = []

    for table in soup.select("table"):
        headers = [clean_leaderboard_text(th.get_text(" ", strip=True)).lower() for th in table.select("thead th, tr th")]
        team_col_idx = next((i for i, h in enumerate(headers) if h in {"team", "club"}), None)
        date_col_idx = next((i for i, h in enumerate(headers) if h == "date"), None)

        for row in table.select("tr"):
            cells = [clean_leaderboard_text(c.get_text(" ", strip=True)) for c in row.find_all("td")]
            if len(cells) < 4:
                continue
            rank_digits = re.sub(r"[^\d]", "", cells[0])
            if not rank_digits or time_to_seconds(cells[2]) is None:
                continue

            name_val = cells[1]
            time_val = cells[2]

            club_val = ""
            if team_col_idx is not None and team_col_idx < len(cells) and _is_valid_club_name(cells[team_col_idx]):
                club_val = cells[team_col_idx]
            elif len(cells) >= 8 and re.match(r"^\d{1,2}/\d{1,2}/\d{2,4}$", cells[6]) and _is_valid_club_name(cells[5]):
                club_val = cells[5]
            elif len(cells) >= 9 and re.match(r"^\d{1,2}/\d{1,2}/\d{2,4}$", cells[7]) and _is_valid_club_name(cells[6]):
                club_val = cells[6]

            if not club_val:
                for extra in cells[3:]:
                    if _is_valid_club_name(extra):
                        club_val = extra
                        break

            date_val = ""
            if date_col_idx is not None and date_col_idx < len(cells):
                date_val = cells[date_col_idx]
            else:
                date_val = next((c for c in cells[3:] if re.match(r"^\d{1,2}/\d{1,2}/\d{2,4}$", c)), "")

            if name_val:
                parsed.append(
                    {
                        "rank": rank_digits,
                        "name": name_val,
                        "time": time_val,
                        "lsc": lsc_code.upper(),
                        "team": club_val or "—",
                        "date": date_val,
                    }
                )
    return parsed


def scrape_scoremeup_fallback(
    page: Any,
    event_name: str,
    gender: str,
    age_group: str,
    target_pb_str: str = "",
    above: int = 5,
    scope: str = "usa",
    lsc: str = "",
    zone: str = "",
    max_pages: int = 12,
) -> list[dict[str, str]]:
    """Scrape ScoreMeUp age-group rankings across USA, LSC (/lsc/Pacific%20Swimming/rankings/...), or Zone."""
    ev_slug = "-".join(event_name.lower().split())
    g_word = "boys" if gender.upper() == "M" else "girls"
    slug = f"{ev_slug}-{g_word}-{age_group}"
    base_url = _build_scoremeup_base_url(scope=scope, lsc=lsc, zone=zone)
    lsc_tag = lsc.upper() if scope.strip().lower() == "lsc" else ""

    rows: list[dict[str, str]] = []
    seen_entries: set[tuple[str, str, str]] = set()
    pb_sec = time_to_seconds(target_pb_str)

    for pg in range(1, max_pages + 1):
        if pb_sec is not None:
            faster_count = sum(1 for r in rows if (time_to_seconds(r.get("time", "")) or 999.0) <= pb_sec)
            slower_count = sum(1 for r in rows if (time_to_seconds(r.get("time", "")) or 0.0) > pb_sec)
            if faster_count >= (above + 2) and slower_count >= (above + 2):
                break
        try:
            url = f"{base_url}/{slug}" + (f"?page={pg}" if pg > 1 else "")
            page.goto(url, wait_until="domcontentloaded", timeout=18000)
            page.wait_for_timeout(1300)
            soup = BeautifulSoup(page.content(), "lxml")
            parsed_page = _parse_scoremeup_table(soup, lsc_code=lsc_tag)
            page_rows = 0
            for item in parsed_page:
                sig = (item["rank"], item["name"].lower(), item["time"])
                if sig not in seen_entries:
                    seen_entries.add(sig)
                    rows.append(item)
                    page_rows += 1
            if page_rows == 0:
                break
        except Exception as exc:
            print(f"[WARN] ScoreMeUp {scope} scrape skipped ({slug} p{pg}): {exc}")
            break
    return rows


def normalize_seed_entries(
    raw_seed: Any,
    default_lsc: str = "",
) -> list[dict[str, str]]:
    """Normalize optional seed rows from swimmers.json into ranking board format."""
    if not isinstance(raw_seed, list):
        return []
    normalized: list[dict[str, str]] = []
    for item in raw_seed:
        if not isinstance(item, dict):
            continue
        name_val = clean_leaderboard_text(str(item.get("name") or ""))
        time_val = clean_leaderboard_text(_extract_time_string(item.get("time")))
        if not name_val or time_to_seconds(time_val) is None:
            continue
        rank_val = str(item.get("rank") or "").strip()
        rank_digits = re.sub(r"[^\d]", "", rank_val) or rank_val
        raw_team = clean_leaderboard_text(str(item.get("team") or ""))
        team_val = raw_team if _is_valid_club_name(raw_team) else "—"
        lsc_val = str(item.get("lsc") or default_lsc or "").strip().upper()
        sc_id_val = str(item.get("swimcloud_id") or "").strip()
        date_val = clean_leaderboard_text(str(item.get("date") or ""))
        normalized.append(
            {
                "rank": rank_digits,
                "name": name_val,
                "time": time_val,
                "lsc": lsc_val,
                "team": team_val,
                "date": date_val,
                "swimcloud_id": sc_id_val,
            }
        )
    return normalized


def merge_ranking_boards(
    primary_rows: list[dict[str, str]],
    supplemental_rows: list[dict[str, str]],
) -> list[dict[str, str]]:
    """Combine ranking sources without duplicating swimmers, keeping the fastest time and best metadata."""
    merged_by_name: dict[str, dict[str, str]] = {}
    for row in list(primary_rows) + list(supplemental_rows):
        n_key = clean_leaderboard_text(row.get("name", "")).lower()
        if not n_key:
            continue
        cand_sec = time_to_seconds(row.get("time", "")) or 999.0
        existing = merged_by_name.get(n_key)
        if existing is None:
            merged_by_name[n_key] = dict(row)
        else:
            ex_sec = time_to_seconds(existing.get("time", "")) or 999.0
            if cand_sec < ex_sec:
                updated = dict(row)
                if not updated.get("swimcloud_id") and existing.get("swimcloud_id"):
                    updated["swimcloud_id"] = existing["swimcloud_id"]
                if not _is_valid_club_name(updated.get("team", "")) and _is_valid_club_name(existing.get("team", "")):
                    updated["team"] = existing["team"]
                merged_by_name[n_key] = updated
            else:
                if not existing.get("swimcloud_id") and row.get("swimcloud_id"):
                    existing["swimcloud_id"] = row["swimcloud_id"]
                if not _is_valid_club_name(existing.get("team", "")) and _is_valid_club_name(row.get("team", "")):
                    existing["team"] = row["team"]

    merged = list(merged_by_name.values())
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
        print(f"[WARN] RSS fetch skipped for {feed_url}: {exc}", flush=True)
        return items
    print(f"[INFO] RSS {feed_url}: {len(items)} recent items", flush=True)
    return items


# ---------------------------------------------------------------------------
# College team depth chart ( official roster + meet result PDFs on the team site )
# ---------------------------------------------------------------------------
COLLEGE_SOURCES: dict[str, dict[str, Any]] = {
    "Penn State": {
        "base": "https://gopsusports.com/sports/mens-swimming-and-diving",
        "aliases": ("Pennsylvania State University", "Penn State", "Penn St"),
    },
}
COLLEGE_CACHE_FILE = Path("data") / "college_cache.json"
CLASS_ORDER = {"freshman": 1, "sophomore": 2, "junior": 3, "senior": 4, "graduate": 5, "fifth year": 5}
CLASS_NAMES = {1: "Freshman", 2: "Sophomore", 3: "Junior", 4: "Senior"}
STROKE_WORDS = {"Freestyle": "Free", "Backstroke": "Back", "Breaststroke": "Breast", "Butterfly": "Fly", "IM": "IM"}
EVENT_RE = re.compile(r"Event\s+\d+\s+(Men|Women)\s+(\d+)\s+Yard\s+(Freestyle|Backstroke|Breaststroke|Butterfly|IM)\b(.*)")
NAME_RE = re.compile(r"([A-Z][A-Za-z'\-]+(?: [A-Z][A-Za-z'\-]+)*), ([A-Z][A-Za-z'\-]+)(?: [A-Z]\b\.?)?")
TIME_RE = re.compile(r"(?<![\d:.])x?((?:\d{1,2}:)?\d{2}\.\d{2})")

def parse_college_results(text, school_aliases=("Pennsylvania State University", "Penn State", "Penn St")):
    out = []
    event = None
    for raw in text.splitlines():
        line = raw.strip()
        m = re.search(r"Event\s+\d+\s", line)
        if m:
            em = EVENT_RE.search(line)
            event = f"{em.group(2)} Y {STROKE_WORDS[em.group(3)]}" if (em and em.group(1) == "Men" and "Relay" not in em.group(4)) else None
            continue
        if not event or not line.startswith(school_aliases):
            continue
        for alias in school_aliases:
            if line.startswith(alias):
                line = line[len(alias):]
                break
        line = re.sub(r"^-\w+\s+\d{3,4}\s+", " ", line)            # -LSC and age+place
        line = re.sub(r"^\s*(?:FR|SO|JR|SR|GR|5Y)(?=[A-Z][a-z])", " ", line)  # class glued to name
        nm = NAME_RE.search(line)
        if not nm:
            continue
        rest = line[:nm.start()] + " " + line[nm.end():]
        tm = TIME_RE.search(rest)
        if not tm:
            continue
        out.append({"event": event, "last": nm.group(1), "first": nm.group(2), "time": tm.group(1)})
    return out


def parse_roster_text(text: str) -> list[dict[str, str]]:
    """Roster cards as text lines: NAME / POSITION / height / class / hometown."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    roster = []
    for i, ln in enumerate(lines):
        cls = ln.lower().replace("redshirt ", "").replace("r-", "")
        if cls in CLASS_ORDER and i >= 3 and any(mark in lines[i - 1] for mark in ("\u2032", "'", "-")):
            name, position = lines[i - 3], lines[i - 2]
            if name.isupper() and position.isupper():
                roster.append({"name": name.title(), "position": position, "class": cls})
    return roster


def _college_pdf_text(blob: bytes) -> str:
    import io

    from pypdf import PdfReader

    return "\n".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(blob)).pages)


def fetch_college_depth(page: Any, commit: str, cache: dict[str, Any]) -> dict[str, Any]:
    """Roster and men's results from the college's own site. Each results file is read once."""
    src = COLLEGE_SOURCES.get(commit)
    out: dict[str, Any] = {"ok": False, "error": ""}
    if not src:
        out["error"] = f"no source for {commit}"
        return out
    try:
        page.goto(f"{src['base']}/roster", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1500)
        roster = parse_roster_text(page.inner_text("body"))
        if roster:
            cache["roster"] = roster
        page.goto(f"{src['base']}/stats", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1500)
        doc_links = page.eval_on_selector_all(
            "a[href*='/documents/']",
            "els => els.filter(e => /result/i.test(e.innerText)).map(e => e.href.split('#')[0])",
        )
        files = cache.setdefault("files", {})
        for link in dict.fromkeys(doc_links):
            if link in files:
                continue
            html_text = page.request.get(link, timeout=30000).text()
            m = re.search(r"https://storage\.googleapis\.com/[^\"'\s\\]+\.pdf", html_text)
            pdf_url = m.group(0) if m else link
            resp = page.request.get(pdf_url, timeout=60000)
            if not resp.ok:
                continue
            body = resp.body()
            if not body.startswith(b"%PDF"):
                continue
            files[link] = parse_college_results(_college_pdf_text(body), src["aliases"])
        out["ok"] = bool(cache.get("roster"))
        print(f"[OK] {commit} roster: {len(cache.get('roster', []))} swimmers, {len(files)} results files", flush=True)
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
        print(f"[WARN] {commit} depth chart fetch failed: {out['error']}", flush=True)
    return out


def college_depth_rows(
    cache: dict[str, Any], stroke: str, swimmer: dict[str, Any], current_pbs: dict[str, dict[str, str]], today: date,
    projections: dict[str, tuple[float, float]] | None = None,
) -> tuple[list[dict[str, Any]], list[str], str, str]:
    """Projected depth chart for the swimmer's freshman year in one stroke.

    Returns rows, names of current swimmers who will have graduated, and the two event names.
    """
    ev1, ev2 = f"100 Y {stroke}", f"200 Y {stroke}"
    grad_year = int(swimmer.get("grad_year") or today.year)
    season_start = today.year if today.month >= 8 else today.year - 1
    years_ahead = max(0, grad_year - season_start)
    best: dict[tuple[str, str], dict[str, float]] = {}
    for results in cache.get("files", {}).values():
        for r in results:
            if r["event"] not in (ev1, ev2):
                continue
            key = (r["last"].lower(), r["first"][:1].lower())
            sec = time_to_seconds(r["time"])
            if sec is not None and sec < best.setdefault(key, {}).get(r["event"], 9e9):
                best[key][r["event"]] = sec
    rows, gone = [], []
    for p in cache.get("roster", []):
        if stroke.upper() not in p["position"].split("/") and not (stroke == "IM" and "IM" in p["position"]):
            continue
        cls_now = CLASS_ORDER.get(p["class"], 0)
        cls_then = cls_now + years_ahead
        if cls_then > 4:
            gone.append(p["name"])
            continue
        parts = p["name"].split()
        times = next((best[k] for k in best if k[1] == parts[0][:1].lower() and k[0] in [x.lower() for x in parts[1:]]), {})
        rows.append({"name": p["name"], "class": CLASS_NAMES.get(cls_then, ""), "t1": times.get(ev1), "t2": times.get(ev2), "self": False})
    for rec in cache.get("commits", {}).values():
        pbs = recruit_best_times(rec)
        t1 = time_to_seconds(pbs.get(ev1, {}).get("time", ""))
        t2 = time_to_seconds(pbs.get(ev2, {}).get("time", ""))
        if t1 or t2:
            rows.append({"name": rec["name"], "class": "Freshman", "self": False, "incoming": True, "t1": t1, "t2": t2})
    rows.append({
        "name": swimmer["name"], "class": "Freshman", "self": True,
        "t1": time_to_seconds(current_pbs.get(ev1, {}).get("time", "")),
        "t2": time_to_seconds(current_pbs.get(ev2, {}).get("time", "")),
    })
    rows.sort(key=lambda r: (r["t1"] is None, r["t1"] or 0.0))
    # The fall projection rides on his own row, with the rank it would earn there.
    proj = projections or {}
    me = next(r for r in rows if r["self"])
    if proj.get(ev1):
        mid1 = round(sum(proj[ev1]) / 2, 2)
        me["proj1"], me["proj2"] = proj.get(ev1), proj.get(ev2)
        me["proj_rank"] = 1 + sum(1 for r in rows if not r["self"] and r["t1"] is not None and r["t1"] < mid1)
    return rows, gone, ev1, ev2


def render_college_depth(
    commit: str, cache: dict[str, Any], stroke: str, swimmer: dict[str, Any], current_pbs: dict[str, dict[str, str]], today: date,
    projections: dict[str, tuple[float, float]] | None = None,
) -> str:
    import html as _html

    if not cache.get("roster"):
        return ""
    rows, gone, ev1, ev2 = college_depth_rows(cache, stroke, swimmer, current_pbs, today, projections)
    if len(rows) < 2:
        return ""
    gy = int(swimmer.get("grad_year") or today.year)
    first = swimmer["name"].split()[0]
    trs = []
    you_badge = "<span class='badge badge-blue'>YOU</span>"
    for i, r in enumerate(rows, 1):
        t1 = _fmt_secs(r["t1"]) if r["t1"] else "—"
        t2 = _fmt_secs(r["t2"]) if r["t2"] else "—"
        gap = ""
        if r.get("proj1"):
            def proj_txt(rng: tuple[float, float]) -> str:
                return (f"<div class='muted' style='font-weight:400;color:#5b21b6;'>fall {gy}: ~{_fmt_secs(sum(rng) / 2)}"
                        f"<br>({_fmt_secs(rng[0])}&ndash;{_fmt_secs(rng[1])})</div>")
            t1 += proj_txt(r["proj1"])
            if r.get("proj2"):
                t2 += proj_txt(r["proj2"])
        if not r["self"] and r["t1"] and rows and any(x["self"] for x in rows):
            me = next(x for x in rows if x["self"])
            if me["t1"]:
                gap = gap_badge(r["t1"] - me["t1"])
        name = _html.escape(r["name"]) + (
            " (incoming)" if r["self"] or r.get("incoming") else ""
        )
        trs.append(
            f"<tr class='{'highlight-row' if r['self'] else ''}'><td>#{i}</td><td>{name}</td><td>{r['class']}</td>"
            f"<td class='mono'>{t1}</td><td class='mono'>{t2}</td><td class='mono'>{gap or (you_badge if r['self'] else '—')}"
            + (f"<div class='muted' style='color:#5b21b6;'>projected #{r['proj_rank']}</div>" if r.get("proj_rank") else "")
            + "</td></tr>"
        )
    gone_txt = f" Leaving before then: {', '.join(_html.escape(g) for g in gone)}." if gone else ""
    return (
        f"<h2 id='college'>{_html.escape(commit)} Men's Swimming: Where {first} Fits in Fall {gy}</h2>"
        f"<div class='muted' style='margin-bottom:8px;'>Projected {gy}&ndash;{str(gy + 1)[-2:]} {stroke.lower()}stroke group from the official roster, "
        f"plus announced incoming freshmen, with each swimmer's fastest {ev1.replace(' Y ', ' ')} and {ev2.replace(' Y ', ' ')} in results posted on the team site or their commitment article.{gone_txt}</div>"
        f"<div class='table-wrap'><table><thead><tr><th>Rank</th><th>Swimmer</th><th>Class ({str(gy)[-2:]}&ndash;{str(gy + 1)[-2:]})</th>"
        f"<th>{ev1.replace(' Y ', ' ')}</th><th>{ev2.replace(' Y ', ' ')}</th><th>Gap vs. {first} (100)</th></tr></thead>"
        f"<tbody>{''.join(trs)}</tbody></table></div>"
        f"<div class='muted'>College times are from this and last season, swum in college. {first}'s are his club best times. Gap is their time minus {first}'s: orange means faster than {first}. "
        f"The purple fall {gy} figures extend {first}'s last 12 months of improvement to August {gy}: the fast end keeps last year's rate, the slow end halves it. "
        f"College swimmers improve too, so read it as a range, not a promise.</div>"
    )


# ---------------------------------------------------------------------------
# Incoming college class ( verbal commitment articles on SwimSwam and Swimming World )
# ---------------------------------------------------------------------------
COMMIT_SEARCH_SOURCES = (
    ("swimmingworld", "json", "https://www.swimmingworldmagazine.com/news/wp-json/wp/v2/posts?search={q}&per_page=50&_fields=date,link,title,content"),
    ("swimswam", "json", "https://swimswam.com/wp-json/wp/v2/posts?search={q}&per_page=50&_fields=date,link,title,content"),
    ("swimswam", "rss", "https://swimswam.com/?s={q}&feed=rss2"),
)
COMMIT_TITLE_WORDS = ("verbal", "commit", "pledge", "picks up", "lands", "earns", "kicks off", "joins", "adds")
NAME_STOPWORDS = {
    "Penn", "State", "State's", "State’s", "Class", "Of", "Fall", "For", "To", "From", "The", "With", "And", "In",
    "European", "Junior", "Juniors", "Championships", "Championship", "Finalist", "Qualifier", "Summer", "Winter",
    "Sectionals", "Sectional", "Distance", "Ace", "Verbal", "Verbals", "Pledge", "Pledges", "Commits", "Commit",
    "Sends", "Lends", "Gives", "Earns", "Splashes", "Into", "Recruiting", "Picks", "Up", "Kicks", "Off", "Lands",
    "National", "Nationals", "Champion", "High", "School", "Futures", "Olympic", "Trials", "Big", "Ten", "Nittany",
    "Lions", "Breaststroker", "Freestyler", "Backstroker", "Butterflier", "IMer", "Sprinter", "Swimmer", "Top",
    "US", "USA", "Open", "Club", "YMCA", "State", "Speedo", "Joins", "Adds", "Announces", "Head", "Coach",
}
ARTICLE_TIME_RE = re.compile(
    r"\b(50|100|200|400|500|800|1000|1500|1650)\s*(?:y(?:ard)?s?\s+|m\s+)?(free(?:style)?|back(?:stroke)?|breast(?:stroke)?|fly|butterfly|im|i\.m\.)\b(.*)",
    re.I,
)
ARTICLE_STROKES = {"free": "Free", "back": "Back", "breast": "Breast", "fly": "Fly", "butterfly": "Fly", "im": "IM", "i.m.": "IM"}


def _http_get(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; SwimDigestBot/2.0)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _plain_text(html_text: str) -> str:
    import html as _html

    return _html.unescape(BeautifulSoup(html_text or "", "lxml").get_text("\n", strip=True))


def search_commit_articles(commit: str, entry_year: int) -> list[dict[str, str]]:
    """Recruiting articles that mention the school and the entering year, from each news site."""
    queries = [f"{commit} {entry_year}", f"{commit} class of {entry_year + 4}"]
    found: dict[str, dict[str, str]] = {}
    for source, kind, template in COMMIT_SEARCH_SOURCES:
        count = 0
        for q in queries:
            url = template.format(q=urllib.parse.quote_plus(q))
            try:
                body = _http_get(url)
                if kind == "json":
                    posts = json.loads(body)
                    items = [
                        {"title": _plain_text(p["title"]["rendered"]), "link": p["link"], "date": p["date"][:10],
                         "text": _plain_text(p["content"]["rendered"])}
                        for p in posts if isinstance(p, dict)
                    ]
                else:
                    root = ET.fromstring(body)
                    items = []
                    for it in root.findall(".//item"):
                        content = it.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or it.findtext("description") or ""
                        try:
                            when = parsedate_to_datetime(it.findtext("pubDate") or "").date().isoformat()
                        except Exception:
                            when = ""
                        items.append({"title": _plain_text(it.findtext("title") or ""), "link": (it.findtext("link") or "").strip(),
                                      "date": when, "text": _plain_text(content)})
            except Exception as exc:
                print(f"[WARN] {source} search skipped ( {kind}, '{q}' ): {type(exc).__name__}: {exc}", flush=True)
                continue
            for item in items:
                if item["link"] and item["link"] not in found:
                    item["source"] = source
                    found[item["link"]] = item
                    count += 1
        print(f"[INFO] {source} {kind} search: {count} articles", flush=True)
    return list(found.values())


def is_commit_article(title: str, text: str, commit: str, entry_year: int, gender: str) -> bool:
    t = title.replace("’", "'").lower()
    if commit.lower() not in t or not any(w in t for w in COMMIT_TITLE_WORDS):
        return False
    body = f"{t} {text.replace('’', chr(39)).lower()[:3000]}"
    nxt = f"{(entry_year + 1) % 100:02d}"
    year_marks = (
        f"class of {entry_year + 4}", f"fall {entry_year}", f"fall of {entry_year}", f"{entry_year}-{nxt}",
        f"{entry_year} verbal", f"{entry_year} pledge", f"{entry_year} commit", f"{entry_year} recruiting",
    )
    if not any(m in body for m in year_marks):
        return False
    return is_gender_matched_article(title, text[:2000], [], gender)


def extract_recruit_name(title: str, text: str) -> str:
    """The pair of capitalized title words that the article body repeats most."""
    words = [w.strip(",:;()!?\"") for w in title.replace("’", "'").split()]
    body = text.replace("’", "'")
    best, best_score = "", 0
    for a, b in zip(words, words[1:]):
        if not (a[:1].isupper() and b[:1].isupper()) or a in NAME_STOPWORDS or b in NAME_STOPWORDS:
            continue
        if not re.fullmatch(r"[A-Z][\w'\-.]+", a) or not re.fullmatch(r"[A-Z][\w'\-.]+", b) or any(c.isdigit() for c in a + b):
            continue
        full = body.count(f"{a} {b}")
        if text and not full:
            continue
        score = full * 3 + body.count(b)
        if score > best_score:
            best, best_score = f"{a} {b}", score
    return best


def parse_article_times(text: str) -> dict[str, str]:
    """Short course yards best times listed in a commitment article."""
    out: dict[str, str] = {}
    section = "SCY"
    for raw in text.splitlines():
        line = raw.strip()
        low = line.lower()
        m = ARTICLE_TIME_RE.search(line)
        if not m:
            if re.search(r"\b(lcm|long course|scm|short course meters)\b", low):
                section = "other"
            elif re.search(r"\b(scy|yards|short course yards)\b", low):
                section = "SCY"
            continue
        dist, stroke, rest = m.group(1), ARTICLE_STROKES[_stroke_key(m.group(2))], m.group(3)
        tagged = re.findall(r"((?:\d{1,2}:)?\d{2}\.\d{2})\s*\(?\s*(SCY|LCM|SCM|Y|L|S)?\b", rest)
        pick = next((t for t, c in tagged if c in ("SCY", "Y")), None)
        if pick is None:
            if section != "SCY" or any(c for _, c in tagged):
                continue
            pick = tagged[0][0] if tagged else None
        if pick is None:
            continue
        if stroke == "Free":
            dist = {"400": "500", "800": "1000", "1500": "1650"}.get(dist, dist)  # metric distances convert to the yards event
        ev = f"{dist} Y {stroke}"
        sec = time_to_seconds(pick)
        if sec and (ev not in out or sec < (time_to_seconds(out[ev]) or 9e9)):
            out[ev] = pick
    return out


def _stroke_key(word: str) -> str:
    w = word.lower()
    for key in ("breast", "back", "free", "fly", "butterfly"):
        if w.startswith(key):
            return "fly" if key == "butterfly" else key
    return "im"


def _name_slug(name: str) -> str:
    import unicodedata

    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")


def scoremeup_matches_article(smu_times: dict[str, dict[str, Any]], article_times: dict[str, str]) -> bool:
    """ScoreMeUp's page is the same swimmer if a best time there is at or just under one in the article."""
    for ev, t in article_times.items():
        a = time_to_seconds(t)
        s = time_to_seconds((smu_times.get(ev) or {}).get("time", ""))
        if a and s and a * 0.95 <= s <= a + 0.01:
            return True
    return False


def fetch_incoming_class(page: Any, commit: str, swimmer: dict[str, Any], cache: dict[str, Any], today: date) -> None:
    """Keep cache['commits'] up to date with announced verbal commitments for the swimmer's entering year."""
    entry_year = int(swimmer.get("grad_year") or today.year)
    gender = swimmer.get("gender", "M").upper()
    commits = cache.setdefault("commits", {})
    me = swimmer["name"].lower()
    try:
        for art in search_commit_articles(commit, entry_year):
            if not is_commit_article(art["title"], art["text"], commit, entry_year, gender):
                continue
            name = extract_recruit_name(art["title"], art["text"])
            if not name or name.lower() == me:
                continue
            key = name.lower()
            rec = commits.setdefault(key, {"name": name, "articles": [], "article_times": {}})
            if art["link"] not in [a["link"] for a in rec["articles"]]:
                rec["articles"].append({"title": art["title"], "link": art["link"], "date": art["date"], "source": art["source"]})
            rec["articles"].sort(key=lambda a: a["date"] or "9999")
            rec["announced"] = rec["articles"][0]["date"]
            for ev, t in parse_article_times(art["text"]).items():
                old = time_to_seconds(rec["article_times"].get(ev, ""))
                if old is None or (time_to_seconds(t) or 9e9) < old:
                    rec["article_times"][ev] = t
    except Exception as exc:
        print(f"[WARN] commit article search failed: {type(exc).__name__}: {exc}", flush=True)
    for rec in commits.values():
        checked = rec.get("scoremeup_checked", "")
        if checked and (today - date.fromisoformat(checked)).days < 3:
            continue
        rec["scoremeup_checked"] = today.isoformat()
        if not rec.get("article_times"):
            continue
        smu = fetch_scoremeup_swimmer(page, _name_slug(rec["name"]))
        if smu["ok"] and scoremeup_matches_article(smu["times"], rec["article_times"]):
            rec["scoremeup_times"] = {ev: v["time"] for ev, v in smu["times"].items() if " Y " in ev}
    print(f"[OK] {commit} incoming {entry_year} class: {len(commits)} announced commitments", flush=True)


def recruit_best_times(rec: dict[str, Any]) -> dict[str, dict[str, str]]:
    return fastest_pbs({ev: {"time": t} for ev, t in rec.get("article_times", {}).items()},
                       {ev: {"time": t} for ev, t in rec.get("scoremeup_times", {}).items()})


def top_two_points(pbs: dict[str, dict[str, str]], gender: str) -> tuple[float | None, list[dict[str, Any]]]:
    """Average power points of the best two events ( same points as the Recruiting Index; lower is better )."""
    ranked = [r for r in calculate_power_index(pbs, gender)["ranked_distinct"] if r["points"] < 100]
    if len(ranked) < 2:
        return None, ranked
    return round((ranked[0]["points"] + ranked[1]["points"]) / 2, 2), ranked


def specialty_label(event: str) -> str:
    dist, _, stroke = event.split()
    d = int(dist)
    if stroke == "Free":
        return "Distance free" if d >= 500 else ("Sprint free" if d <= 100 else "Middle free")
    return {"Breast": "Breaststroke", "Back": "Backstroke", "Fly": "Butterfly", "IM": "IM"}[stroke]


def incoming_class_rows(cache: dict[str, Any], swimmer: dict[str, Any], current_pbs: dict[str, dict[str, str]]) -> list[dict[str, Any]]:
    gender = swimmer.get("gender", "M").upper()
    rows = []
    for rec in cache.get("commits", {}).values():
        pbs = recruit_best_times(rec)
        score, ranked = top_two_points(pbs, gender)
        rows.append({"name": rec["name"], "self": False, "score": score, "ranked": ranked, "pbs": pbs,
                     "announced": rec.get("announced", ""), "article": rec["articles"][0] if rec.get("articles") else None})
    mine = {ev: v for ev, v in current_pbs.items() if " Y " in ev}
    score, ranked = top_two_points(mine, gender)
    rows.append({"name": swimmer["name"], "self": True, "score": score, "ranked": ranked, "pbs": mine, "announced": "", "article": None})
    rows.sort(key=lambda r: (r["score"] is None, r["score"] or 0.0))
    return rows


def render_incoming_class(commit: str, cache: dict[str, Any], swimmer: dict[str, Any], current_pbs: dict[str, dict[str, str]], stroke: str) -> str:
    import html as _html

    if not cache.get("commits"):
        return ""
    rows = incoming_class_rows(cache, swimmer, current_pbs)
    gy = int(swimmer.get("grad_year") or 0)
    first = swimmer["name"].split()[0]
    n_others = len(rows) - 1
    my_rank = next(i for i, r in enumerate(rows, 1) if r["self"])
    trs = []
    for i, r in enumerate(rows, 1):
        events = ", ".join(f"{_html.escape(x['event'].replace(' Y ', ' '))} {x['time']}" for x in r["ranked"][:3]) or "No times listed yet"
        focus = specialty_label(r["ranked"][0]["event"]) if r["ranked"] else "—"
        score = f"{r['score']:.2f}" if r["score"] is not None else "—"
        if r["article"]:
            src = "SwimSwam" if r["article"]["source"] == "swimswam" else "Swimming World"
            when = r["announced"] and datetime.fromisoformat(r["announced"]).strftime("%b %Y")
            link = f"<a href='{_html.escape(r['article']['link'])}' target='_blank' rel='noopener'>{src}</a>{(' · ' + when) if when else ''}"
        else:
            link = "<span class='badge badge-blue'>YOU</span>"
        trs.append(
            f"<tr class='{'highlight-row' if r['self'] else ''}'><td>{i if r['score'] is not None else '—'}</td><td>{_html.escape(r['name'])}</td>"
            f"<td>{focus}</td><td class='mono'>{events}</td><td class='mono'>{score}</td><td>{link}</td></tr>"
        )
    same_stroke = [r for r in rows if not r["self"] and r["ranked"] and r["ranked"][0]["event"].endswith(stroke)]
    mix: dict[str, int] = {}
    for r in rows:
        if r["ranked"]:
            lbl = specialty_label(r["ranked"][0]["event"])
            mix[lbl] = mix.get(lbl, 0) + 1
    notes = [f"{n_others} other {'man has' if n_others == 1 else 'men have'} announced a verbal commitment to {_html.escape(commit)} for fall {gy} so far."]
    if rows[my_rank - 1]["score"] is not None:
        notes.append(f"On their best two events, {first} ranks #{my_rank} of {len(rows)} in the class.")
    if same_stroke:
        notes.append(f"{stroke}stroke classmates: {', '.join(_html.escape(r['name']) for r in same_stroke)}. They also appear in the depth chart above.")
    else:
        notes.append(f"No other {stroke.lower()}stroker has announced yet, so {first} is the class's only {stroke.lower()} specialist for now.")
    if mix:
        notes.append("Class mix by top event: " + ", ".join(f"{k} {v}" for k, v in sorted(mix.items(), key=lambda kv: -kv[1])) + ".")
    return (
        f"<h3 id='classmates' style='margin-top:22px;'>Incoming Class of {gy + 4}: {first}'s Future Classmates</h3>"
        f"<div class='callout' style='line-height:1.6;'>{' '.join(notes)}</div>"
        f"<div class='table-wrap'><table><thead><tr><th>Rank</th><th>Swimmer</th><th>Focus</th><th>Best yards times</th>"
        f"<th>Points (best 2)</th><th>Announced</th></tr></thead><tbody>{''.join(trs)}</tbody></table></div>"
        f"<div class='muted'>Found automatically in SwimSwam and Swimming World commitment articles. Times are from each article, "
        f"updated from ScoreMeUp when its page matches. Points use the Recruiting Index scale, averaged over each swimmer's best two yards events; lower is better. "
        f"Recruits announce through {gy}, so this list will grow.</div>"
    )


def scrape_gopsusports_mens_news(page: Any) -> list[dict[str, Any]]:
    """Men's swimming stories from the team site. Story links look like /news/2026/11/20/<slug>."""
    official_items: list[dict[str, Any]] = []
    try:
        page.goto(PSU_NEWS_URL, wait_until="domcontentloaded", timeout=18000)
        page.wait_for_timeout(2200)
        soup = BeautifulSoup(page.content(), "lxml")
        seen_urls: set[str] = set()
        for a in soup.select("a[href*='/news/20']"):
            href = a.get("href", "").strip()
            full_url = href if href.startswith("http") else f"https://gopsusports.com{href}"
            m_date = re.search(r"/news/(20\d{2})/(\d{1,2})/(\d{1,2})/", full_url)
            if not m_date or full_url in seen_urls or not re.search(r"swim|diving", full_url, re.I):
                continue
            title = a.get_text(" ", strip=True)
            if len(title) < 20 or title.lower().startswith("read more"):
                continue
            pub = datetime(int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3)), 12, tzinfo=timezone.utc)
            if pub < datetime.now(timezone.utc) - timedelta(days=NEWS_MAX_AGE_DAYS):
                continue
            seen_urls.add(full_url)
            official_items.append(
                {
                    "title": title,
                    "link": full_url,
                    "date": pub.strftime("%b %d, %Y"),
                    "summary": "Official Penn State Men's Swimming & Diving release.",
                    "sort_ts": pub.timestamp(),
                    "tag": "Penn State",
                }
            )
    except Exception as exc:
        print(f"[WARN] GoPSUsports news scrape skipped: {exc}", flush=True)
    print(f"[INFO] GoPSUsports: {len(official_items)} news items", flush=True)
    return official_items


def news_relevance(item: dict[str, Any], swimmer: dict[str, Any], classmates: list[str]) -> str:
    """Why a story matters to this swimmer, or '' when it doesn't."""
    text = f" {item['title']} {item.get('summary', '')} ".lower().replace("’", "'")
    commit = (swimmer.get("college_commit") or "").lower()
    name = swimmer.get("name", "").lower()
    club = (swimmer.get("club") or "").lower()
    if name and name in text:
        return swimmer["name"].split()[0]
    if any(c.lower() in text for c in classmates):
        return "Classmate"
    if commit and (commit in text or (commit == "penn state" and "nittany" in text)):
        return commit.title() if commit != "penn state" else "Penn State"
    if "big ten" in text or "b1g" in text:
        return "Big Ten"
    if club and len(club) > 3 and club in text:
        return "Club"
    if re.search(r"breaststroke|breaststroker", text):
        return "Breaststroke"
    if "pacific swimming" in text:
        return "Pacific Swimming"
    return ""


def gather_news(
    swimmer: dict[str, Any], gender: str, official: list[dict[str, Any]], college_cache: dict[str, Any]
) -> list[dict[str, Any]]:
    """Only stories tied to the swimmer, his college, its conference, his stroke or his club."""
    classmates = [rec["name"] for rec in (college_cache or {}).get("commits", {}).values()]
    feeds = [SWIMSWAM_MAIN_RSS, SWIMSWAM_RECRUITING_RSS]
    if swimmer.get("college_commit") == "Penn State":
        feeds = SWIMSWAM_PSU_RSS_FEEDS + [SWIMSWAM_BIGTEN_RSS] + feeds
    pool: list[dict[str, Any]] = list(official)
    for feed in feeds:
        pool.extend(fetch_rss_items(feed, gender=gender, max_items=60))
    cutoff = datetime.now(timezone.utc) - timedelta(days=NEWS_MAX_AGE_DAYS)
    for rec in (college_cache or {}).get("commits", {}).values():
        for art in rec.get("articles", []):
            try:
                pub = datetime.fromisoformat(art["date"]).replace(tzinfo=timezone.utc)
            except (KeyError, ValueError):
                continue
            if pub >= cutoff:
                pool.append({"title": art["title"], "link": art["link"], "date": pub.strftime("%b %d, %Y"),
                             "summary": f"{rec['name']} commits to {swimmer.get('college_commit', '')} for fall {swimmer.get('grad_year', '')}.",
                             "sort_ts": pub.timestamp(), "tag": "Classmate"})
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in sorted(pool, key=lambda x: x.get("sort_ts", 0), reverse=True):
        key = re.sub(r"\W+", " ", item["title"].lower()).strip()
        if key in seen:
            continue
        tag = item.get("tag") or news_relevance(item, swimmer, classmates)
        if not tag:
            continue
        seen.add(key)
        out.append({**item, "tag": tag})
    print(f"[INFO] News: {len(out)} relevant of {len(pool)} stories", flush=True)
    return out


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
    """Combine best times from the live scrape, the last run and swimmers.json.

    Live Swimcloud times are the source of truth for every event they cover,
    even when a hand-typed or older value is faster, so typos and stale
    numbers get corrected. Earlier runs and baseline_pbs only fill in events
    the live scrape did not return.
    """
    def fastest(sources: list[Any]) -> dict[str, dict[str, str]]:
        out: dict[str, dict[str, str]] = {}
        for source in sources:
            if not isinstance(source, dict):
                continue
            for ev, raw_info in source.items():
                norm = _normalize_pb_entry(ev, raw_info)
                if not norm:
                    continue
                cand_s = time_to_seconds(norm.get("time"))
                curr_s = time_to_seconds(out.get(ev, {}).get("time"))
                if cand_s is not None and (curr_s is None or cand_s <= curr_s):
                    out[ev] = norm
        return out

    live = fastest([scraped or {}])
    fallback = fastest([seed_map or {}, prev_pbs or {}])
    merged = dict(fallback)
    merged.update(live)
    return merged


def fastest_pbs(*sources: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Fastest time per event across sources; on a tie the later source wins."""
    out: dict[str, dict[str, str]] = {}
    for source in sources:
        for ev, raw_info in (source or {}).items():
            norm = _normalize_pb_entry(ev, raw_info)
            if not norm:
                continue
            new = time_to_seconds(norm.get("time"))
            cur = time_to_seconds(out.get(ev, {}).get("time"))
            if new is not None and (cur is None or new <= cur):
                out[ev] = norm
    return out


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


def _splits_50(splits: list[float]) -> list[float]:
    return [round(b - a, 2) for a, b in zip([0.0] + splits[:-1], splits)]


def _short(ev: str) -> str:
    return ev.replace(" Y ", " ").replace(" L ", " LCM ").replace(" S ", " SCM ")


def _median(xs: list[float]) -> float:
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def coaching_insights(
    first_name: str,
    current_pbs: dict[str, dict[str, str]],
    official_swims: list[dict[str, Any]],
    nat_window: list[dict[str, Any]],
    primary_event: str,
    gender: str,
    today: date,
) -> list[dict[str, str]]:
    """Short cards computed from the data on the page: a label, one headline number and one plain sentence.

    tone is good ( green ), watch ( amber ) or info ( blue ).
    """
    cards: list[dict[str, str]] = []
    by_event: dict[str, list[dict[str, Any]]] = {}
    for sw in official_swims:
        if time_to_seconds(sw.get("time", "")) is not None and sw.get("date"):
            by_event.setdefault(sw["event"], []).append(sw)
    for swims in by_event.values():
        swims.sort(key=lambda s: s["date"])
    sec = lambda s: time_to_seconds(s["time"]) or 9e9  # noqa: E731
    p_short = _short(primary_event)
    ev200 = primary_event.replace("100 ", "200 ", 1)

    # Momentum: best times in the last 12 months, and the last one.
    year_ago = (today - timedelta(days=365)).isoformat()
    pb_swims, raced = [], 0
    for ev, swims in by_event.items():
        best = None
        for s in swims:
            if best is not None and s["date"] >= year_ago:
                raced += 1
                if sec(s) < best:
                    pb_swims.append((s["date"], ev, s))
            best = sec(s) if best is None else min(best, sec(s))
    if raced >= 5:
        pb_swims.sort(key=lambda x: x[0])
        last = pb_swims[-1] if pb_swims else None
        days = (today - date.fromisoformat(last[0])).days if last else None
        cards.append({
            "label": "Best-time rate, last 12 months",
            "stat": f"{len(pb_swims)} of {raced} swims",
            "text": (f"About 1 in {max(1, round(raced / len(pb_swims)))} official swims was a best time. "
                     f"Most recent: {_short(last[1])} {last[2]['time']}, {days} days ago.") if last else "No best times in official results this year.",
            "tone": "good" if pb_swims and days is not None and days <= 60 else "info",
        })

    # Fastest-improving event over 12 months ( percent, so events compare fairly ).
    trends = []
    for ev, swims in by_event.items():
        old = [sec(s) for s in swims if s["date"] <= year_ago]
        new = [sec(s) for s in swims if s["date"] > year_ago]
        if old and new and len(swims) >= 4:
            trends.append(((min(old) - min(new)) / min(old), ev, min(old) - min(new)))
    if len(trends) >= 2:
        trends.sort(reverse=True)
        top, low = trends[0], trends[-1]
        cards.append({
            "label": "Fastest-improving event",
            "stat": f"{_short(top[1])} {top[0] * 100:.1f}%",
            "text": f"{top[2]:.2f}s faster than a year ago. "
                    + (f"One event slipped: {_short(low[1])}, {abs(low[0]) * 100:.1f}% slower." if low[0] < 0
                       else f"Slowest progress: {_short(low[1])}, {low[0] * 100:.1f}% faster."),
            "tone": "good",
        })

    # Where the 100 is won: first 50 or the fade.
    with2 = [s for s in by_event.get(primary_event, []) if len(s.get("splits") or []) == 2]
    if len(with2) >= 5:
        with2.sort(key=sec)
        top3, rest = with2[:3], with2[3:]
        f_top = sum(_splits_50(s["splits"])[0] for s in top3) / 3
        f_rest = sum(_splits_50(s["splits"])[0] for s in rest) / len(rest)
        d_top = sum(_splits_50(s["splits"])[1] - _splits_50(s["splits"])[0] for s in top3) / 3
        d_rest = sum(_splits_50(s["splits"])[1] - _splits_50(s["splits"])[0] for s in rest) / len(rest)
        front_gain, back_gain = f_rest - f_top, d_rest - d_top
        driver = "a faster first 50" if front_gain >= back_gain else "holding on better on the second 50"
        best_laps = _splits_50(with2[0]["splits"])
        cards.append({
            "label": f"Where his {p_short} is won",
            "stat": f"{best_laps[0]:.2f} / {best_laps[1]:.2f}",
            "text": (f"Splits of his best swim. Compared with his other {len(rest)} swims, his 3 fastest came mostly from {driver}: "
                     f"the first 50 was {abs(front_gain):.2f}s {'quicker' if front_gain >= 0 else 'slower'}, and the second-50 fade was "
                     + ("about the same." if abs(back_gain) < 0.15 else f"{abs(back_gain):.2f}s {'smaller' if back_gain > 0 else 'bigger'}.")),
            "tone": "info",
        })

    # 200 pacing: the 50 that costs the most.
    with4 = [s for s in by_event.get(ev200, []) if len(s.get("splits") or []) >= 4]
    if with4 and ev200 != primary_event:
        fastest = min(with4, key=sec)
        laps = _splits_50(fastest["splits"])
        worst = max(range(2, len(laps)), key=lambda i: laps[i] - laps[i - 1])
        cost = laps[worst] - laps[worst - 1]
        cards.append({
            "label": f"{_short(ev200)} pacing",
            "stat": " / ".join(f"{x:.2f}" for x in laps[:4]),
            "text": (f"Splits of his best {_short(ev200)} ({fastest['time']}). The biggest drop-off is 50 #{worst + 1}, "
                     f"{cost:.2f}s slower than the one before. Matching the previous 50 there is worth about {cost:.1f}s."),
            "tone": "watch" if cost >= 1.0 else "info",
        })

    # 100 speed into the 200.
    s100 = time_to_seconds(current_pbs.get(primary_event, {}).get("time", ""))
    s200 = time_to_seconds(current_pbs.get(ev200, {}).get("time", ""))
    if s100 and s200 and ev200 != primary_event:
        cards.append({
            "label": "200 vs 100",
            "stat": f"{s200 / s100:.2f}x",
            "text": f"His {_short(ev200)} ({_fmt_secs(s200)}) is {s200 / s100:.2f} times his {p_short} ({_fmt_secs(s100)}). Each 0.01 off that ratio is {s100 * 0.01:.2f}s in the 200.",
            "tone": "info",
        })

    # Prelims vs finals.
    pairs = []
    for swims in by_event.values():
        rounds: dict[tuple[str, str], dict[str, float]] = {}
        for s in swims:
            rounds.setdefault((s.get("meet", ""), s["date"]), {})[s.get("round", "F")] = sec(s)
        pairs += [r["F"] - r["P"] for r in rounds.values() if "P" in r and "F" in r]
    if len(pairs) >= 3:
        faster = sum(1 for d in pairs if d < 0)
        med = _median(pairs)
        cards.append({
            "label": "Prelims to finals",
            "stat": f"Faster {faster} of {len(pairs)}",
            "text": (f"Typical change at night: {abs(med):.2f}s {'faster' if med < 0 else 'slower'} than the morning swim. "
                     + ("He tends to step up in finals." if faster * 2 > len(pairs) and med < 0 else "Finals aren't reliably faster yet.")),
            "tone": "good" if faster * 2 > len(pairs) and med < 0 else "watch",
        })

    # Current form: last 120 days against best.
    cutoff = (today - timedelta(days=120)).isoformat()
    form = []
    for ev, swims in by_event.items():
        pb = time_to_seconds(current_pbs.get(ev, {}).get("time", "")) or min(sec(s) for s in swims)
        recent = [sec(s) for s in swims if s["date"] >= cutoff]
        if recent:
            form.append((min(recent) / pb - 1.0, ev))
    if len(form) >= 2:
        form.sort()
        cards.append({
            "label": "Form, last 120 days",
            "stat": f"{_short(form[0][1])} " + ("at best" if form[0][0] < 0.0005 else f"{form[0][0] * 100:.1f}% off"),
            "text": (f"Closest to his best right now. Furthest: {_short(form[-1][1])} at {form[-1][0] * 100:.1f}% off. "
                     "In-season swims usually run a few percent slower than taper."),
            "tone": "info",
        })

    # Ranking math in the primary event.
    me = next((r for r in nat_window if r.get("is_self")), None)
    if me:
        ahead = [r for r in nat_window if not r.get("is_self") and 0 < me["time_sec"] - r["time_sec"] <= 0.5]
        if ahead:
            top = min(ahead, key=lambda r: r["time_sec"])
            cards.append({
                "label": f"National rank, {p_short}",
                "stat": f"-{me['time_sec'] - top['time_sec'] + 0.01:.2f}s",
                "text": f"That drop would move {first_name} from {me.get('display_rank', '')} to about {top.get('display_rank', '')} in the national age-group rankings.",
                "tone": "good",
            })

    # Yards vs meters.
    lcm_ev = primary_event.replace(" Y ", " L ")
    y, l = time_to_seconds(current_pbs.get(primary_event, {}).get("time", "")), time_to_seconds(current_pbs.get(lcm_ev, {}).get("time", ""))
    yp, lp = calc_event_points(primary_event, y, gender), calc_event_points(lcm_ev, l, gender)
    if yp and lp and abs(yp - lp) >= 1.0:
        lcm_better = lp < yp
        cards.append({
            "label": "Yards vs meters",
            "stat": "Meters stronger" if lcm_better else "Yards stronger",
            "text": (f"His {_short(lcm_ev)} rates {abs(yp - lp):.1f} index points better than his {p_short}. "
                     + ("Yards adds walls, so turns and underwaters are the likely gap." if lcm_better else "Long course leans on stroke rate and endurance.")),
            "tone": "watch" if lcm_better else "info",
        })
    return cards


def render_coach_cards(cards: list[dict[str, str]]) -> str:
    if not cards:
        return ""
    colors = {"good": "#15803d", "watch": "#b45309", "info": "#4338ca"}
    items = "".join(
        f"<div class='coach-card' style='border-left:4px solid {colors.get(c['tone'], '#4338ca')};'>"
        f"<div class='lbl'>{c['label']}</div><div class='val'>{c['stat']}</div><div class='txt'>{c['text']}</div></div>"
        for c in cards
    )
    return (
        "<style>.coach-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:10px;margin-bottom:8px}"
        ".coach-card{background:var(--card,#fff);border:1px solid var(--line,#e5e7eb);border-radius:10px;padding:11px 13px}"
        ".coach-card .lbl{font-size:12px;color:#6b7280;text-transform:uppercase;letter-spacing:.03em}"
        ".coach-card .val{font-size:20px;font-weight:800;margin:3px 0 4px;font-variant-numeric:tabular-nums}"
        ".coach-card .txt{font-size:13.5px;line-height:1.45;color:#374151}</style>"
        f"<div class='coach-grid'>{items}</div>"
        "<div class='muted' style='margin-bottom:14px;'>From official Pacific Swimming results, best times and rankings on this page. "
        "Green is going well, amber is worth a look. Not coaching advice.</div>"
    )


# ---------------------------------------------------------------------------
# Rival moves, meet recap, standards heat map, projection
# ---------------------------------------------------------------------------
def rival_moves(
    me_sec: float | None, scope: str, current: dict[str, str], previous: dict[str, str], today: date
) -> list[dict[str, Any]]:
    """Swimmers near the top of a ranking board whose best time dropped since the last run."""
    out = []
    for name, new_t in current.items():
        old_t = previous.get(name)
        new_s, old_s = time_to_seconds(new_t), time_to_seconds(old_t or "")
        if new_s is None or old_s is None or new_s >= old_s:
            continue
        if me_sec and new_s > me_sec + 1.5:  # only swimmers close to him
            continue
        out.append({
            "date": today.isoformat(), "scope": scope, "name": name, "old": old_t, "new": new_t,
            "passed": bool(me_sec and old_s > me_sec >= new_s),
        })
    return out


def update_rival_log(history: dict[str, Any], moves: list[dict[str, Any]], today: date, keep_days: int = 60) -> list[dict[str, Any]]:
    log = history.setdefault("rival_log", [])
    seen = {(m["name"], m["scope"], m["new"]) for m in log}
    log.extend(m for m in moves if (m["name"], m["scope"], m["new"]) not in seen)
    cutoff = (today - timedelta(days=keep_days)).isoformat()
    history["rival_log"] = [m for m in log if m["date"] >= cutoff]
    return history["rival_log"]


def render_rival_moves(log: list[dict[str, Any]], first_name: str, event: str) -> str:
    import html as _html

    if not log:
        return ""
    rows = []
    for m in sorted(log, key=lambda m: m["date"], reverse=True)[:8]:
        drop = (time_to_seconds(m["old"]) or 0) - (time_to_seconds(m["new"]) or 0)
        flag = f" <span class='badge' style='background:#fef3c7;color:#92400e;'>PASSED {first_name.upper()}</span>" if m["passed"] else ""
        rows.append(
            f"<tr><td>{date.fromisoformat(m['date']).strftime('%b %d')}</td><td>{_html.escape(m['name'])}{flag}</td>"
            f"<td>{m['scope']}</td><td class='mono'>{m['old']} &rarr; <strong>{m['new']}</strong></td><td class='mono'>-{drop:.2f}s</td></tr>"
        )
    return (
        f"<div class='small' style='font-weight:700;margin:14px 0 6px;'>Rival moves, last 60 days ({_html.escape(event)})</div>"
        f"<div class='table-wrap'><table><thead><tr><th>Seen</th><th>Swimmer</th><th>Board</th><th>Best time</th><th>Drop</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
        f"<div class='muted' style='margin-bottom:12px;'>Swimmers within 1.5s of {first_name} who posted a new best, found by comparing the ranking boards between runs.</div>"
    )


def meet_recap(
    cache: dict[str, Any], standards: dict[str, dict[str, str]], mot_cuts: dict[str, dict[str, str]]
) -> dict[str, Any] | None:
    """Plain-language summary of the latest official meet, measured against official swims before it."""
    meets = [m for m in cache.get("seen", {}).values() if m.get("swims")]
    if not meets:
        return None
    meet = max(meets, key=lambda m: m.get("end_date", ""))
    start = min(s["date"] for s in meet["swims"] if s.get("date")) if any(s.get("date") for s in meet["swims"]) else meet.get("end_date", "")
    prior: dict[str, float] = {}
    for m in meets:
        if m is meet:
            continue
        for s in m["swims"]:
            sec = time_to_seconds(s.get("time", ""))
            if sec and s.get("date", "9999") < start:
                prior[s["event"]] = min(prior.get(s["event"], 9e9), sec)
    best: dict[str, float] = {}
    rounds: dict[str, dict[str, float]] = {}
    for s in meet["swims"]:
        sec = time_to_seconds(s.get("time", ""))
        if sec:
            best[s["event"]] = min(best.get(s["event"], 9e9), sec)
            rounds.setdefault(s["event"], {})[s.get("round", "F")] = sec
    pbs, cuts, near = [], [], []
    for ev, sec in best.items():
        before = prior.get(ev)
        if before is None:
            continue
        if sec < before:
            pbs.append(f"{_short(ev)} {_fmt_secs(sec)} (-{before - sec:.2f}s)")
            all_cuts = {**{k: v for k, v in (mot_cuts.get(ev) or {}).items()}, **(standards.get(ev) or {})}
            for name, t in all_cuts.items():
                c = time_to_seconds(t)
                if c and sec <= c < before:
                    cuts.append(f"{name.replace(' (SCY)', '').replace(' (LCM)', '')} in the {_short(ev)}")
        else:
            near.append((sec - before, ev))
    pf = [(r["F"] - r["P"]) for r in rounds.values() if "P" in r and "F" in r]
    bullets = []
    bullets.append(f"{len(pbs)} best time{'s' if len(pbs) != 1 else ''}: {', '.join(pbs)}." if pbs else "No best times at this meet.")
    if cuts:
        bullets.append("New cuts: " + ", ".join(cuts) + ".")
    if near:
        gap, ev = min(near)
        bullets.append(f"Closest to a best: {_short(ev)}, {gap:.2f}s off.")
    if pf:
        faster = sum(1 for d in pf if d < 0)
        bullets.append(f"Finals faster than prelims in {faster} of {len(pf)} events.")
    return {"meet": meet.get("meet", ""), "end_date": meet.get("end_date", ""), "bullets": bullets, "pb_count": len(pbs)}


STANDARD_COLUMNS = (
    ("A", lambda n: n == "A"), ("AA", lambda n: n == "AA"), ("AAA", lambda n: n == "AAA"), ("AAAA", lambda n: n == "AAAA"),
    ("Sect", lambda n: n.startswith("Sectionals")), ("Futures", lambda n: n.startswith("Futures")),
    ("Win Jr", lambda n: n.startswith("Winter Juniors") and "Bonus" not in n), ("Sum Jr", lambda n: n.startswith("Summer Juniors")),
    ("US Open", lambda n: n.startswith("U.S. Open")), ("Nationals", lambda n: "Nationals" in n), ("Trials", lambda n: "Olympic Trials" in n),
)


def render_standards_heatmap(
    current_pbs: dict[str, dict[str, str]], mot_cuts: dict[str, dict[str, str]], standards: dict[str, dict[str, str]], first_name: str
) -> str:
    """Events by standards: made, close ( within 2% ) or further off. Empty rows and columns are dropped."""
    order = {"Free": 0, "Back": 1, "Breast": 2, "Fly": 3, "IM": 4}
    grid: dict[str, list[tuple[str, str] | None]] = {}
    for ev, info in current_pbs.items():
        pb = time_to_seconds(info.get("time", ""))
        if not pb:
            continue
        cuts = {**(mot_cuts.get(ev) or {}), **(standards.get(ev) or {})}
        cells: list[tuple[str, str] | None] = []
        for _, match in STANDARD_COLUMNS:
            t = next((v for k, v in cuts.items() if match(k)), None)
            c = time_to_seconds(t or "")
            if not c:
                cells.append(None)
            elif pb <= c:
                cells.append(("hm-made", f"<td class='hm-made' title='{t}'>&#10003;</td>"))
            elif pb / c - 1 <= 0.02:
                cells.append(("hm-near", f"<td class='hm-near' title='{t}'>{pb - c:.1f}</td>"))
            else:
                cells.append(("hm-far", f"<td class='hm-far' title='{t}: {pb - c:.1f}s to go'></td>"))
        if any(c and c[0] != "hm-far" for c in cells):  # skip events where every standard is far off
            grid[ev] = cells
    if not grid:
        return ""
    keep = [i for i in range(len(STANDARD_COLUMNS)) if any(cells[i] for cells in grid.values())]
    events = sorted(grid, key=lambda e: (e.split()[1] != "Y", order.get(e.split()[2], 9), int(e.split()[0])))
    head = "".join(f"<th>{STANDARD_COLUMNS[i][0]}</th>" for i in keep)
    rows = []
    for ev in events:
        tds = "".join((grid[ev][i] or ("", "<td class='hm-none'></td>"))[1] for i in keep)
        rows.append(f"<tr><td class='hm-ev'>{_short(ev)}<div class='muted'>{current_pbs[ev]['time']}</div></td>{tds}</tr>")
    return (
        "<style>.hm td,.hm th{text-align:center;padding:6px 3px;font-size:11.5px}.hm .hm-ev{text-align:left;white-space:nowrap;font-weight:700;"
        "position:sticky;left:0;background:var(--card,#fff)}.hm th:first-child{position:sticky;left:0}"
        ".hm-made{background:#dcfce7;color:#166534;font-weight:800}.hm-near{background:#fef3c7;color:#92400e;font-weight:700}"
        ".hm-far{background:#e2e8f0}.hm-none{background:#fff}</style>"
        "<div class='small' style='font-weight:700;margin:12px 0 6px;'>Standards at a glance</div>"
        f"<div class='table-wrap'><table class='hm'><thead><tr><th style='text-align:left;'>Event</th>{head}</tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
        f"<div class='muted' style='margin-bottom:12px;'>Green &#10003; is made. Amber is within 2%, showing the seconds still to drop. "
        f"Gray is further off; blank means no standard. Events far from every standard are left out. A&ndash;AAAA are USA Swimming motivational times for {first_name}'s age group.</div>"
    )


def project_time(pb: float, yearly_gain: float, years: float) -> tuple[float, float] | None:
    """Range for a future best time from last year's rate of improvement.

    Fast end: last year's percentage rate continues. Slow end: the rate halves, since gains
    usually shrink with age. Both are estimates, not predictions.
    """
    if yearly_gain <= 0.05 or years <= 0:
        return None
    rate = yearly_gain / (pb + yearly_gain)
    fast = pb * (1 - rate) ** years
    slow = pb * (1 - rate / 2) ** years
    return round(fast, 2), round(slow, 2)


CHAMPIONSHIP_WORDS = ("championship", "champs", "sectional", "junior", "futures", "far western", "jo ", "junior olympic", "zone", "nationals", "speedo", "ccs", "league finals")


def is_championship_meet(name: str) -> bool:
    low = f" {name.lower()} "
    return any(w in low for w in CHAMPIONSHIP_WORDS)


def event_outlook(
    current_pbs: dict[str, dict[str, str]],
    official_swims: list[dict[str, Any]],
    standards: dict[str, dict[str, str]],
    today: date,
) -> list[dict[str, Any]]:
    """Per event: taper drop, year-over-year change and when the next unmade cut comes on that pace.

    Everything compares like with like: championship swims against unrested swims
    shortly before them, and this year's best against the best as of a year ago.
    """
    by_event: dict[str, list[tuple[date, float, bool]]] = {}
    for sw in official_swims:
        sec = time_to_seconds(sw.get("time", ""))
        if sec is None or not sw.get("date"):
            continue
        by_event.setdefault(sw["event"], []).append(
            (date.fromisoformat(sw["date"]), sec, is_championship_meet(sw.get("meet", "")))
        )
    year_ago = today - timedelta(days=365)
    rows = []
    for ev, swims in by_event.items():
        # Taper drop: championship swim against the fastest unrested swim in the 90 days before it.
        drops = []
        for d, sec, champ in swims:
            if champ:
                before = [s for dd, s, c in swims if not c and 0 < (d - dd).days <= 90]
                if before and min(before) > sec:
                    drops.append(min(before) / sec - 1.0)
        taper_pct = sum(drops) / len(drops) if drops else None
        recent_unrested = [s for d, s, c in swims if not c and (today - d).days <= 90]
        then_unrested = [s for d, s, c in swims if not c and 0 <= (year_ago - d).days <= 90]
        unrested_change = (min(recent_unrested) - min(then_unrested)) if (recent_unrested and then_unrested) else None
        taper_target = min(recent_unrested) / (1.0 + taper_pct) if (recent_unrested and taper_pct) else None
        # Best-time gain over 12 months, and the pace that implies for the next cut.
        pb = time_to_seconds(current_pbs.get(ev, {}).get("time", "")) or min(s for _, s, _ in swims)
        older = [s for d, s, _ in swims if d <= year_ago]
        gain = (min(older) - pb) if older else None
        open_cuts = sorted(
            ((time_to_seconds(t), name) for name, t in standards.get(ev, {}).items() if (time_to_seconds(t) or 0) < pb),
            reverse=True,
        )
        next_cut = open_cuts[0] if open_cuts else None
        cut_when = ""
        if next_cut and gain is not None:
            if gain > 0.05:
                years = (pb - next_cut[0]) / gain
                cut_when = (today + timedelta(days=365 * years)).strftime("%b %Y") if years <= 2.5 else "more than 2 years at this pace"
            else:
                cut_when = "no best-time gain in the last year"
        # Why a cell is empty, in a few words.
        mon = lambda d: d.strftime("%b %Y")  # noqa: E731
        unrested_dates = [d for d, _, c in swims if not c]
        champs = [d for d, _, c in swims if c]
        why = {
            "gain": "" if older else f"first swum {mon(min(d for d, _, _ in swims))}",
            "unrested": (
                "" if unrested_change is not None
                else (f"no in-season swim since {mon(max(unrested_dates))}" if unrested_dates and not recent_unrested
                      else ("no in-season swims" if not unrested_dates else "none a year ago"))
            ),
            "taper": (
                "" if taper_pct is not None
                else ("no championship swim" if not champs
                      else ("no in-season swim before champs"
                            if not any(0 < (cd - ud).days <= 90 for cd in champs for ud in unrested_dates)
                            else "champs not faster than in-season"))
            ),
            "target": "" if taper_target else ("needs a taper drop" if taper_pct is None else "no recent in-season swim"),
        }
        rows.append({
            "event": ev, "pb": pb, "swims": len(swims), "taper_pct": taper_pct, "taper_target": taper_target,
            "unrested_change": unrested_change, "gain": gain, "next_cut": next_cut, "cut_when": cut_when, "why": why,
        })
    rows.sort(key=lambda r: -r["swims"])
    return rows


def render_outlook(rows: list[dict[str, Any]]) -> str:
    rows = [r for r in rows if r["swims"] >= 3][:8]
    if not rows:
        return ""

    def signed(v: float | None, why: str = "") -> str:
        if v is None:
            return blank(why)
        if round(v, 2) == 0:
            return "<span class='muted'>0.00s</span>"
        color = "#15803d" if v < 0 else "#b45309"
        return f"<span style='color:{color};font-weight:700;'>{v:+.2f}s</span>"

    def blank(why: str) -> str:
        return f"<span title='{why}'>—</span>" if why else "—"

    trs = []
    for r in rows:
        why = r.get("why", {})
        gain = signed(-r["gain"]) if r["gain"] is not None else blank(why.get("gain", ""))
        taper = f"{r['taper_pct'] * 100:.1f}%" if r["taper_pct"] is not None else blank(why.get("taper", ""))
        target = _fmt_secs(r["taper_target"]) if r["taper_target"] else blank(why.get("target", ""))
        cut = (
            f"{r['next_cut'][1]} ({_fmt_secs(r['next_cut'][0])})<div class='muted'>{r['cut_when'] or 'needs a year of results'}</div>"
            if r["next_cut"] else "<span class='muted'>all tracked cuts made</span>"
        )
        trs.append(
            f"<tr><td><strong>{r['event']}</strong></td><td class='mono'>{_fmt_secs(r['pb'])}</td><td class='mono'>{gain}</td>"
            f"<td class='mono'>{signed(r['unrested_change'], why.get('unrested', ''))}</td><td class='mono'>{taper}</td><td class='mono'>{target}</td><td>{cut}</td></tr>"
        )
    return (
        "<div class='small' style='font-weight:700;margin:12px 0 6px;'>Outlook by event</div>"
        "<div class='table-wrap'><table><thead><tr><th>Event</th><th>Best</th><th>Best vs a year ago</th>"
        "<th>In-season vs a year ago</th><th>Taper drop</th><th>Taper target</th><th>Next cut &amp; when at this pace</th></tr></thead>"
        f"<tbody>{''.join(trs)}</tbody></table></div>"
        "<div class='muted' style='margin-bottom:12px;'>Green is faster. &ldquo;In-season&rdquo; compares his fastest unrested swim of the last 90 days "
        "with the same 90 days a year earlier. Taper drop is how much faster his championship swims were than his fastest unrested swim in the 90 days "
        "before; the taper target applies that to his current in-season best. The cut date assumes he keeps dropping best times at last year's rate. "
        "Official Pacific Swimming results only; estimates, not predictions.</div>"
    )


def season_label(d: str) -> str:
    """Swim seasons run Sep 1 to Aug 31, like Swimcloud's: 2025-11-07 is in 2025-26."""
    y, m = int(d[:4]), int(d[5:7])
    start = y if m >= 9 else y - 1
    return f"{start}-{str(start + 1)[2:]}"


def season_summary(official_swims: list[dict[str, Any]], gender: str, today: date) -> list[dict[str, Any]]:
    """One row per season from official results, newest first.

    score is the Recruiting Index formula applied to that season's best swims ( lower is stronger ).
    best_times counts swims faster than anything earlier in the results; it is None for the first
    season, which has nothing earlier to compare with.
    """
    swims = sorted(
        (s for s in official_swims if s.get("date") and time_to_seconds(s.get("time", "")) is not None),
        key=lambda s: s["date"],
    )
    if not swims:
        return []
    first_season = season_label(swims[0]["date"])
    best_so_far: dict[str, float] = {}
    seasons: dict[str, dict[str, Any]] = {}
    for s in swims:
        label = season_label(s["date"])
        row = seasons.setdefault(label, {"season": label, "meets": set(), "swims": 0, "best_times": 0, "bests": {}})
        sec = time_to_seconds(s["time"])
        row["meets"].add(s.get("meet", ""))
        row["swims"] += 1
        prev = best_so_far.get(s["event"])
        if prev is not None and sec < prev - 0.001:
            row["best_times"] += 1
        best_so_far[s["event"]] = sec if prev is None else min(prev, sec)
        if s["event"] not in row["bests"] or sec < time_to_seconds(row["bests"][s["event"]]["time"]):
            row["bests"][s["event"]] = {"time": s["time"]}
    current = season_label(today.isoformat())
    out = []
    for label in sorted(seasons):
        row = seasons[label]
        pi = calculate_power_index(row["bests"], gender)
        top = pi["ranked_distinct"][0] if pi["ranked_distinct"] else None
        out.append({
            "season": label,
            "in_progress": label == current,
            "meets": len(row["meets"]),
            "swims": row["swims"],
            "best_times": None if label == first_season else row["best_times"],
            "score": round(pi["composite"] * PI_CALIBRATION, 2) if top else None,
            "top_event": f"{top['event']} {top['time']}" if top else "",
        })
    for i, row in enumerate(out):
        prev = out[i - 1]["score"] if i else None
        row["change"] = round(row["score"] - prev, 2) if prev is not None and row["score"] is not None else None
    return list(reversed(out))


def render_season_history(rows: list[dict[str, Any]]) -> str:
    if len(rows) < 2:
        return ""
    trs = []
    for r in rows:
        if r["change"] is None or r["in_progress"]:
            change = "—"
        elif round(r["change"], 2) == 0:
            change = "<span class='muted'>0.00</span>"
        else:
            color = "#15803d" if r["change"] < 0 else "#b45309"
            change = f"<span style='color:{color};font-weight:700;'>{r['change']:+.2f}</span>"
        label = f"{r['season']}<div class='muted'>{r['meets']} meets{', so far' if r['in_progress'] else ''}</div>"
        bt = f"{r['best_times']}/{r['swims']}" if r["best_times"] is not None else f"—/{r['swims']}"
        score = f"{r['score']:.2f}" if r["score"] is not None else "—"
        trs.append(
            f"<tr><td><strong>{label}</strong></td><td class='mono'>{score}</td><td class='mono'>{change}</td>"
            f"<td class='mono'>{bt}</td><td>{r['top_event']}</td></tr>"
        )
    return (
        "<div class='small' style='font-weight:700;margin:12px 0 6px;'>Season by season</div>"
        "<div class='table-wrap'><table><thead><tr><th>Season</th><th>Score</th><th>Change</th>"
        "<th>Best times / swims</th><th>Top swim</th></tr></thead>"
        f"<tbody>{''.join(trs)}</tbody></table></div>"
        "<div class='muted' style='margin-bottom:12px;'>Seasons run September to August. The season score applies the Recruiting Index "
        "formula to that season's best swims only ( lower is stronger; green means stronger than the season before ). "
        "Best times counts swims faster than any earlier official result in that event ( — for the first season on record ). Official Pacific Swimming and Sierra Nevada results only, "
        "so high school and Futures meets are not included.</div>"
    )


def birthday_window(swims: list[dict[str, Any]], dob: str = "") -> tuple[date, date] | None:
    """Earliest and latest possible birth date, from a configured dob or the ages in results files.

    A swim at age a on day d means the birthday is after d minus a+1 years and on or before d minus a years.
    """
    if dob:
        try:
            d = date.fromisoformat(dob)
            return d, d
        except ValueError:
            pass
    lo, hi = None, None
    for s in swims:
        if not s.get("age") or not s.get("date"):
            continue
        d = date.fromisoformat(s["date"])
        a = int(s["age"])
        try:
            early = d.replace(year=d.year - a - 1) + timedelta(days=1)
            late = d.replace(year=d.year - a)
        except ValueError:  # Feb 29
            early = d.replace(day=28, year=d.year - a - 1) + timedelta(days=1)
            late = d.replace(day=28, year=d.year - a)
        lo = early if lo is None else max(lo, early)
        hi = late if hi is None else min(hi, late)
    if lo is None or hi is None or lo > hi:
        return None
    return lo, hi


def age_on(day: date, window: tuple[date, date]) -> int:
    """Age on a day, using the middle of the birthday window when it is not exact."""
    mid = window[0] + (window[1] - window[0]) / 2
    return day.year - mid.year - ((day.month, day.day) < (mid.month, mid.day))


def bests_by_age(official_swims: list[dict[str, Any]], window: tuple[date, date] | None, events: list[str]) -> dict[str, dict[int, float]]:
    """Fastest official swim per event at each age."""
    out: dict[str, dict[int, float]] = {}
    if window is None:
        return out
    for s in official_swims:
        sec = time_to_seconds(s.get("time", ""))
        if sec is None or not s.get("date") or s.get("event") not in events:
            continue
        a = int(s["age"]) if s.get("age") else age_on(date.fromisoformat(s["date"]), window)
        row = out.setdefault(s["event"], {})
        row[a] = min(row.get(a, 9e9), sec)
    return out


def render_age_table(by_age: dict[str, dict[int, float]], first_name: str, today_age: int | None, primary_event: str = "") -> str:
    ages = sorted({a for row in by_age.values() for a in row})
    rows = {ev: r for ev, r in by_age.items() if len(r) >= 2}
    if len(ages) < 2 or not rows:
        return ""
    ages = ages[-4:]
    order = sorted(rows, key=lambda ev: (ev != primary_event, "Breast" not in ev, -len(rows[ev]), ev))[:8]
    head = "".join(f"<th>Age {a}{' <span class=muted>so far</span>' if a == today_age else ''}</th>" for a in ages)
    trs = []
    for ev in order:
        r = rows[ev]
        cells = []
        for a in ages:
            if a not in r:
                cells.append("<td class='mono'>—</td>")
                continue
            prev = max((p for p in r if p < a), default=None)
            delta = ""
            if prev is not None:
                d = r[a] - r[prev]
                if round(d, 2) != 0:
                    color = "#15803d" if d < 0 else "#b45309"
                    delta = f"<div style='color:{color};font-size:12px;font-weight:700;'>{d:+.2f}s</div>"
            cells.append(f"<td class='mono'>{_fmt_secs(r[a])}{delta}</td>")
        trs.append(f"<tr><td><strong>{_short(ev)}</strong></td>{''.join(cells)}</tr>")
    return (
        f"<div class='small' style='font-weight:700;margin:14px 0 6px;'>{first_name}'s best at each age</div>"
        f"<div class='table-wrap'><table><thead><tr><th>Event</th>{head}</tr></thead><tbody>{''.join(trs)}</tbody></table></div>"
        "<div class='muted' style='margin-bottom:12px;'>Fastest official swim at each age; green is faster than his best at the age before. "
        "Ages come from the results files. For swimmers his own age, see the Penn State incoming class, who graduate high school the same year.</div>"
    )


MEET_STANDARD_PREFIX = {"winter_jr": ("Winter Juniors", "Y"), "futures": ("Futures", "L"), "summer_jr": ("Summer Juniors", "L")}


def race_day_plan(
    meet: dict[str, Any],
    current_pbs: dict[str, dict[str, str]],
    official_swims: list[dict[str, Any]],
    standards: dict[str, dict[str, str]],
    outlook_rows: list[dict[str, Any]],
    today: date,
) -> list[dict[str, Any]]:
    """Events he can swim at a meet, from his best times and the meet's cuts, with seed, recent form and target."""
    prefix = next((v for k, v in MEET_STANDARD_PREFIX.items() if meet["id"].startswith(k)), None)
    if not prefix:
        return []
    name, course = prefix
    course_label = {"Y": "SCY", "L": "LCM"}
    families: dict[str, dict[str, Any]] = {}
    for ev, std in standards.items():
        dist, crs, stroke = ev.split(" ", 2)
        fam = families.setdefault(f"{dist} {stroke}", {"full": None, "bonus": None})
        pb = time_to_seconds(current_pbs.get(ev, {}).get("time", ""))
        if pb is None:
            continue
        for kind, key in (("full", f"{name} ({course_label[crs]})"), ("bonus", f"{name} Bonus ({course_label[crs]})")):
            cut = time_to_seconds(std.get(key, ""))
            if cut and pb <= cut and not fam[kind]:
                fam[kind] = f"{'bonus' if kind == 'bonus' else ''} {course_label[crs]} cut {std[key]}".strip()
    has_full = any(f["full"] for f in families.values())
    outlook = {r["event"]: r for r in outlook_rows}
    plan = []
    for fam, f in families.items():
        how = f["full"] or (f["bonus"] if has_full else None)
        if not how:
            continue
        dist, stroke = fam.split(" ", 1)
        ev = f"{dist} {course} {stroke}"
        seed = time_to_seconds(current_pbs.get(ev, {}).get("time", ""))
        recent = [
            time_to_seconds(s["time"]) for s in official_swims
            if s.get("event") == ev and s.get("date") and not is_championship_meet(s.get("meet", ""))
            and 0 <= (today - date.fromisoformat(s["date"])).days <= 90 and time_to_seconds(s["time"])
        ]
        target = (outlook.get(ev) or {}).get("taper_target")
        faster = sorted(
            ((time_to_seconds(t), k) for k, t in standards.get(ev, {}).items() if seed and (time_to_seconds(t) or 0) < seed),
            reverse=True,
        )
        plan.append({
            "event": ev, "how": how, "bonus": not f["full"], "seed": seed,
            "recent": min(recent) if recent else None, "target": target,
            "next": faster[0] if faster else None,
        })
    plan.sort(key=lambda r: (r["bonus"], "Breast" not in r["event"], r["event"]))
    return plan


def render_race_day_plan(meet: dict[str, Any], plan: list[dict[str, Any]], first_name: str, today: date) -> str:
    if not plan:
        return ""
    days = (meet["date"] - today).days
    when = "under way" if days <= 0 else ("tomorrow" if days == 1 else f"in {days} days")
    trs = []
    for r in plan:
        seed = _fmt_secs(r["seed"]) if r["seed"] else "—"
        recent = _fmt_secs(r["recent"]) if r["recent"] else "—"
        target = _fmt_secs(r["target"]) if r["target"] else "—"
        nxt = (f"{r['next'][1].replace(' (SCY)', '').replace(' (LCM)', '')} {_fmt_secs(r['next'][0])}"
               f"<div class='muted'>{r['seed'] - r['next'][0]:.2f}s to drop</div>") if r["next"] and r["seed"] else "—"
        trs.append(
            f"<tr><td><strong>{_short(r['event'])}</strong><div class='muted'>{r['how']}</div></td>"
            f"<td class='mono'>{seed}</td><td class='mono'>{recent}</td><td class='mono'>{target}</td><td>{nxt}</td></tr>"
        )
    return (
        f"<h2 id='raceday'>Race-Day Plan: {meet['name']}</h2>"
        f"<div class='muted' style='margin-bottom:6px;'>Starts {meet['date'].strftime('%b %d')} ( {when} ) &bull; {meet['location']}</div>"
        "<div class='table-wrap'><table><thead><tr><th>Event &amp; how he got in</th><th>Best</th><th>Last 90 days</th><th>Taper target</th><th>Next line</th></tr></thead>"
        f"<tbody>{''.join(trs)}</tbody></table></div>"
        f"<div class='muted' style='margin-bottom:12px;'>Events {first_name} can swim, worked out from his best times and the meet's cuts, not from the entry list. "
        "Last 90 days is his fastest in-season swim; the taper target applies his usual championship drop to it. "
        "Next line is the next faster standard in that event.</div>"
    )


def countdown_text(days_left: int) -> str:
    if days_left < 0:
        return "Under way"
    if days_left == 0:
        return "Today"
    if days_left == 1:
        return "Tomorrow"
    if days_left < 14:
        return f"In {days_left} days"
    return f"In {days_left // 7} weeks"


def latest_meet_html(cache: dict[str, Any], current_pbs: dict[str, dict[str, str]], recap: dict[str, Any] | None = None) -> str:
    """Card for the most recent official meet: each swim against the current best time."""
    import html as _html

    meets = [m for m in cache.get("seen", {}).values() if m.get("swims")]
    if not meets:
        return ""
    meet = max(meets, key=lambda m: m.get("end_date", ""))
    best_by_event: dict[str, dict[str, str]] = {}
    for sw in meet["swims"]:
        cur = best_by_event.get(sw["event"])
        if cur is None or (time_to_seconds(sw["time"]) or 9e9) < (time_to_seconds(cur["time"]) or 9e9):
            best_by_event[sw["event"]] = sw
    rows = []
    for ev, sw in best_by_event.items():
        t = time_to_seconds(sw["time"]) or 0.0
        pb = current_pbs.get(ev, {}).get("time", "")
        pb_s = time_to_seconds(pb)
        if pb_s is None:
            vs = "<span class='muted'>no best on file</span>"
        elif t <= pb_s:
            vs = "<span class='badge badge-green'>BEST TIME</span>"
        else:
            vs = f"<span class='muted'>+{t - pb_s:.2f}s vs best ({pb})</span>"
        rows.append(f"<tr><td>{_html.escape(ev)}</td><td class='mono'><strong>{_html.escape(sw['time'])}</strong></td><td>{vs}</td></tr>")
    when = date.fromisoformat(meet["end_date"]).strftime("%b %d") if meet.get("end_date") else ""
    return (
        f"<div class='small' style='font-weight:700;margin:12px 0 6px;'>Latest official meet: {_html.escape(meet.get('meet', ''))} ({when})</div>"
        + (f"<div class='callout' style='line-height:1.55;'><strong>Recap:</strong> {' '.join(_html.escape(b) for b in recap['bullets'])}</div>" if recap else "")
        + f"<div class='table-wrap'><table><thead><tr><th>Event</th><th>Time</th><th>Compared with best</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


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


def gap_badge(delta: float) -> str:
    """Their time minus the swimmer's, the same way in every table: orange and minus when
    they are faster, green and plus when the swimmer is."""
    if round(delta, 2) < 0:
        return f"<span class='warn'>{delta:.2f}s</span>"
    if round(delta, 2) > 0:
        return f"<span style='color:#15803d;font-weight:700;'>+{delta:.2f}s</span>"
    return "<span class='muted'>TIE (0.00s)</span>"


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
        else:
            delta_badge = gap_badge(r["delta_sec"])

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


PACIFIC = ZoneInfo("America/Los_Angeles")


def format_pacific(iso_ts: str | None) -> str:
    if not iso_ts:
        return "never"
    try:
        dt = datetime.fromisoformat(iso_ts)
    except ValueError:
        return iso_ts
    return dt.astimezone(PACIFIC).strftime("%a %b %-d, %-I:%M %p PT")


def freshness_label(
    sc_ok: bool,
    fetched_at: str | None,
    error: str = "",
    smu_ok: bool = False,
    smu_fetched_at: str | None = None,
) -> str:
    if sc_ok:
        return f"Swimcloud, updated {format_pacific(fetched_at)}"
    if smu_ok:
        note = f" ( Swimcloud last {format_pacific(fetched_at)} )" if fetched_at else ""
        return f"ScoreMeUp, updated {format_pacific(smu_fetched_at)}{note}"
    return f"no live source this run; times last confirmed {format_pacific(fetched_at or smu_fetched_at)}"


def rank_summary(
    class_rank: int | None,
    state_rank: int | None,
    class_year: Any,
    state_code: str,
    usa_event_rank: int | None = None,
    event: str = "",
    age_group: str = "",
) -> str:
    parts = []
    if usa_event_rank:
        parts.append(f"#{usa_event_rank} in the USA, {age_group} {event}")
    if class_rank:
        parts.append(f"#{class_rank} in the {class_year} class")
    if state_rank:
        parts.append(f"#{state_rank} in {state_code}")
    return " &bull; ".join(parts) if parts else ""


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
    swimcloud_ok: bool = True,
    rank_line: str = "",
    pi_is_estimate: bool = False,
    progress_html: str = "",
    latest_meet: str = "",
    official_swims: list[dict[str, Any]] | None = None,
    college_cache: dict[str, Any] | None = None,
    rival_log: list[dict[str, Any]] | None = None,
) -> str:
    official_swims = official_swims or []
    today = datetime.now(PACIFIC).date()
    report_date = datetime.now(PACIFIC).strftime("%A, %b %d, %Y")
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

    role_tags = ["Primary Event", "Closest Olympic Trials Cut", "Biggest Power Index Upside"]
    hero_cards_html = []
    for idx, h in enumerate(hero_events):
        scy_ev, lcm_ev = h["scy_ev"], h["lcm_ev"]
        scy_cuts = nat_standards.get(scy_ev, {})
        lcm_cuts = nat_standards.get(lcm_ev, {})
        bars: list[str] = []
        made_bars: list[str] = []

        def add_bar(html_bar: str, made: bool) -> None:
            (made_bars if made else bars).append(html_bar)

        if h["lcm_sec"] is not None:
            for cut_label in ("Winter Juniors (LCM)", "Summer Juniors (LCM)", "2028 U.S. Olympic Trials"):
                if cut_label in lcm_cuts:
                    c_sec = time_to_seconds(lcm_cuts[cut_label])
                    if c_sec:
                        add_bar(render_progress_bar(cut_label, lcm_cuts[cut_label], h["lcm_sec"], c_sec + 3.5, c_sec), h["lcm_sec"] <= c_sec)

        if h["scy_sec"] is not None:
            for cut_label in ("Sectionals (SCY)", "Futures (SCY)", "Winter Juniors (SCY)", "Summer Juniors (SCY)"):
                if cut_label in scy_cuts:
                    c_sec = time_to_seconds(scy_cuts[cut_label])
                    if c_sec:
                        override = ""
                        if cut_label == "Winter Juniors (SCY)" and wj_qual_events and h["scy_sec"] > c_sec:
                            override = f"MEET QUALIFIED (via {wj_qual_events[0]})"
                        add_bar(render_progress_bar(cut_label, scy_cuts[cut_label], h["scy_sec"], c_sec + 4.5, c_sec, override), h["scy_sec"] <= c_sec)

        bars_block = "".join(bars)
        if made_bars:
            bars_block += (
                f"<details class='made'><summary>{len(made_bars)} cut{'s' if len(made_bars) != 1 else ''} already made</summary>"
                f"{''.join(made_bars)}</details>"
            )
        if not bars_block:
            bars_block = "<p class='muted'>No national cuts on file for this event.</p>"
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

    coach_bullets = coaching_insights(
        first_name, current_pbs, official_swims, nat_window, primary_scy_ev, gender, today
    )

    meet_rows = []
    for m in CHAMPIONSHIP_MEET_DEFINITIONS:
        if m["end_date"] < today:
            continue
        days_left = (m["date"] - today).days
        cd = countdown_text(days_left)
        meet_rows.append(
            f"<tr><td><strong>{m['name']}</strong></td><td>{m['date'].strftime('%b %d, %Y')} &bull; {m['location']}</td>"
            f"<td class='accent'>{cd}</td></tr>"
        )

    coach_box_html = render_coach_cards(coach_bullets)

    outlook_rows = event_outlook(current_pbs, official_swims, nat_standards, today)
    next_meet = next((m for m in CHAMPIONSHIP_MEET_DEFINITIONS if m["end_date"] >= today and (m["date"] - today).days <= 21), None)
    race_day_html = render_race_day_plan(
        next_meet, race_day_plan(next_meet, current_pbs, official_swims, nat_standards, outlook_rows, today), first_name, today
    ) if next_meet else ""
    window = birthday_window(official_swims, str(swimmer.get("dob") or ""))
    age_events = sorted({s["event"] for s in official_swims if s.get("event") in nat_standards})
    age_html = render_age_table(
        bests_by_age(official_swims, window, age_events), first_name, age_on(today, window) if window else None, primary_scy_ev
    )
    outlook_html = render_outlook(outlook_rows) + render_season_history(season_summary(official_swims, gender, today))
    grad_year = int(swimmer.get("grad_year") or today.year)
    years_to_college = max(0.0, (date(grad_year, 8, 15) - today).days / 365.0)
    projections = {
        r["event"]: rng for r in outlook_rows
        if r["gain"] is not None and (rng := project_time(r["pb"], r["gain"], years_to_college))
    }
    mot_cuts = MOTIVATIONAL_CUTS.get((gender, age_group), {})
    heatmap_html = render_standards_heatmap(current_pbs, mot_cuts, nat_standards, first_name)
    rival_html = render_rival_moves(rival_log or [], first_name, primary_scy_ev)

    depth_tile_val = "QUALIFIED" if wj_qual_events else "In Pursuit"
    depth_tile_hint = wj_qual_events[0] if wj_qual_events else "Tracking SCY/LCM cuts"

    college_html = render_college_depth(
        college_commit or "", college_cache or {}, primary_scy_ev.split()[-1], swimmer, current_pbs, today, projections
    ) if college_commit else ""
    if college_commit:
        classmates_html = render_incoming_class(college_commit, college_cache or {}, swimmer, current_pbs, primary_scy_ev.split()[-1])
        if classmates_html and not college_html:
            college_html = f"<h2 id='college'>{college_commit} Men's Swimming</h2>"
        college_html += classmates_html
    if college_html:
        section_4_html = college_html
    elif college_commit:
        section_4_html = f"""
        <h2 id="college">College Commitment: {college_commit} (Class of {swimmer.get('grad_year', '')})</h2>
        <div class="callout">Committed to <strong>{college_commit}</strong>. Tracking top events and national championship progression leading into freshman year.</div>
        """
    else:
        section_4_html = ""

    custom_watchlists_html = ""
    tracked_peers_cfg = swimmer.get("tracked_peers") or []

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
        <div class="small" style="font-weight:700;margin:8px 0 6px;">{lsc} / Regional Peers You Chose ({primary_scy_ev}, times from your settings file)</div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Rank</th><th>Swimmer</th><th>Club</th><th>{primary_scy_ev}</th><th>Splits</th><th>vs. {first_name} ({primary_pb_str})</th></tr></thead>
            <tbody>{''.join(peer_rows)}</tbody>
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
            f"<td class='mono'><strong>{r['time']}</strong></td><td>17–18 (#{r['rank']})</td><td>{r['team'] if _is_valid_club_name(r.get('team', '')) else '—'}</td><td>National 17–18 Sub-56.00</td></tr>"
            for r in radar_older[:10]
        )
        radar_rows_html = f"""
        <div class="small" style="font-weight:700;margin:14px 0 6px;">Breakout Radar (17–18 Sub-56.00 National Field)</div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Swimmer</th><th>{primary_scy_ev}</th><th>Bracket</th><th>Club</th><th>Trigger</th></tr></thead>
            <tbody>{r_trs}</tbody>
          </table>
        </div>
        """

    news_html = "".join(
        f"<li><span class='badge badge-blue'>{n.get('tag', '')}</span> <a href='{n['link']}' target='_blank' rel='noopener noreferrer'>{n['title']}</a> <span class='muted'>({n['date']})</span><div class='muted'>{n['summary']}</div></li>"
        for n in news_items
    ) or f"<li class='muted'>No Penn State, Big Ten, breaststroke or club news in the last {NEWS_MAX_AGE_DAYS} days.</li>"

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
        when_str = countdown_text(d_left).lower()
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
    .hero .kicker {{ text-transform:none; letter-spacing:0; font-size:12px; }}
    .jump {{ position:sticky; top:0; z-index:5; display:flex; gap:6px; overflow-x:auto; padding:8px 0; margin:-6px 0 12px; background:var(--bg); }}
    .jump a {{ flex:0 0 auto; padding:5px 12px; border-radius:99px; background:var(--card); border:1px solid var(--line); color:var(--ink); font-size:13px; font-weight:600; text-decoration:none; }}
    .jump a:hover {{ border-color:var(--accent); color:var(--accent); }}
    details.made summary {{ cursor:pointer; font-size:12.5px; color:#166534; font-weight:700; margin:4px 0 8px; }}
    h2 {{ scroll-margin-top:52px; }}
    @media (max-width:600px) {{
      .wrap {{ padding:10px; }}
      .hero {{ padding:16px; }}
      .hero h1 {{ font-size:21px; }}
      .briefing {{ padding:10px; }}
      .briefing .grid-4 {{ grid-template-columns:1fr 1fr; gap:8px; }}
      .stat {{ padding:10px; }}
      .stat .val {{ font-size:19px; }}
      .race-times {{ font-size:12px; }}
    }}
    .insights {{ margin:0 0 8px; padding-left:18px; }}
    .insights li {{ margin-bottom:8px; }}
    footer {{ margin-top:26px; font-size:11.5px; color:var(--muted); text-align:center; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="hero">
      <div class="kicker">Swim &amp; Recruiting Dashboard &bull; Data: {data_source_label}</div>
      <h1><a href="{SWIMCLOUD_BASE}/swimmer/{sid}/" target="_blank" rel="noopener noreferrer">{swimmer['name']}</a></h1>
      <div class="sub">
        {swimmer.get('club', '')} &bull; {swimmer.get('high_school', '')} '{str(swimmer.get('grad_year', ''))[-2:]}
        {f" &bull; {college_commit} Commit" if college_commit else ""} &bull; {report_date}
      </div>
      {f'<div class="sub">Rank: {rank_line}</div>' if rank_line else ""}
      {"" if swimcloud_ok else '<div class="sub" style="color:#fca5a5;font-weight:700;">No live data source could be reached on this run, so times and ranks may be out of date.</div>'}
    </div>
    <nav class="jump">
      {'<a href="#raceday">Race day</a>' if race_day_html else ''}<a href="#races">Races</a>{'<a href="#college">College</a>' if college_commit else ''}{'<a href="#progress">Progress</a>' if progress_html else ''}<a href="#meets">Meets</a><a href="#field">Rivals</a><a href="#news">News</a><a href="#all">All times</a>
    </nav>

    <div class="briefing">
      <div class="grid-4">
        <div class="stat">
          <div class="lbl">Recruiting Index{" (estimate)" if pi_is_estimate else ""}</div>
          <div class="val" style="color:#4338ca;">{current_pi:.2f}</div>
          <div class="hint">{pi_goal_hint}</div>
        </div>
        <div class="stat">
          <div class="lbl">Main Event ({primary_hero['canonical'] if primary_hero else 'Primary'})</div>
          <div class="val">{primary_hero['scy_time'] if primary_hero else '—'}</div>
          <div class="hint">LCM: {primary_hero['lcm_time'] if primary_hero else '—'}</div>
        </div>
        <div class="stat">
          <div class="lbl">Winter Juniors</div>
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
        {f"<div><strong>2028 Olympic Trials:</strong> Closest shot is {ot_shot['event']} ({ot_shot['cut']} cut &mdash; {ot_shot['gap']:.2f}s away).</div>" if ot_shot else ""}
        {f"<div class='muted' style='margin-top:4px;'>Recent Meets: {', '.join(recent_meets[:3])}</div>" if recent_meets else ""}
      </div>
    </div>

    {latest_meet}

    {race_day_html}

    <h2 id="races">{first_name}'s Top 3 Races &amp; Next Cuts</h2>
    {''.join(hero_cards_html)}

    {progress_html}
    {age_html}

    <h2 id="meets">Coach's Corner: What the Numbers Say</h2>
    {coach_box_html}
    {outlook_html}
    <div class="table-wrap">
      <table>
        <thead><tr><th>Target Meet / Deadline</th><th>Date &amp; Location</th><th>Countdown</th></tr></thead>
        <tbody>{''.join(meet_rows)}</tbody>
      </table>
    </div>
    <div class="muted small">Meet dates are set in the code, not pulled live. Check the meet's own site before planning travel.</div>

    {section_4_html}

    <h2 id="field">Who to Watch: Local {lsc} &amp; National Field</h2>
    {custom_watchlists_html}

    <div class="small" style="font-weight:700;margin:14px 0 6px;">USA {age_group} National Field Around {first_name} ({primary_scy_ev})</div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Nat Rank</th><th>Swimmer</th><th>Club</th><th>Best Time</th><th>Gap vs. {first_name}</th></tr></thead>
        <tbody>{nat_rows_html}</tbody>
      </table>
    </div>

    <div class="small" style="font-weight:700;margin:14px 0 6px;">{lsc} Peers Around {first_name} ({primary_scy_ev})</div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>{lsc} Rank</th><th>Swimmer</th><th>Club</th><th>Best Time</th><th>Gap vs. {first_name}</th></tr></thead>
        <tbody>{lsc_rows_html}</tbody>
      </table>
    </div>

    {rival_html}

    {radar_rows_html}

    <h2 id="news">Recent Headlines (Last {NEWS_MAX_AGE_DAYS} Days)</h2>
    <ul class="news-list">{news_html}</ul>

    <h2 id="all">All Best Times &amp; Cuts</h2>
    {heatmap_html}
    <div class="callout">
      <strong>About the Recruiting Index ({current_pi:.2f}):</strong> {"This is the dashboard's own estimate, because Swimcloud could not be reached. It scores each event from 1 to 100 ( lower is faster ) against fixed reference times and weights the top 4 distinct events, then scales the result to match Swimcloud's 21.28 on Dec 7, 2026. It tracks his times automatically but can drift from Swimcloud's exact figure." if pi_is_estimate else "This is Swimcloud's Power Index ( lower is stronger )."}
      Active target is <strong>{active_pi_goal:.2f}</strong>.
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
    smtp_host = os.environ.get("SMTP_HOST", "").strip() or "smtp.gmail.com"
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


def closest_cuts(
    current_pbs: dict[str, dict[str, str]], mot_cuts: dict[str, dict[str, str]], standards: dict[str, dict[str, str]],
    limit: int = 3, within: float = 0.03,
) -> list[dict[str, Any]]:
    """Unmade standards closest to his best times, by percentage still to drop."""
    found = []
    for ev, info in current_pbs.items():
        pb = time_to_seconds(info.get("time", ""))
        if not pb:
            continue
        for table, national in ((standards, True), (mot_cuts, False)):
            nearest = None
            for name, t in (table.get(ev) or {}).items():
                c = time_to_seconds(t)
                if c and pb > c and pb / c - 1 <= within and (nearest is None or c > nearest[1]):
                    nearest = (name, c, t)
            if nearest:
                found.append({"event": ev, "cut": nearest[0].replace(" (SCY)", "").replace(" (LCM)", ""), "time": nearest[2],
                              "gap": pb - nearest[1], "pct": pb / nearest[1] - 1, "pb": info["time"], "national": national})
    # National cuts ( Sectionals and up ) matter more than motivational times, so they lead.
    nat = sorted((f for f in found if f["national"]), key=lambda x: x["pct"])
    mot = sorted((f for f in found if not f["national"]), key=lambda x: x["pct"])
    return (nat[:2] + mot)[:limit]


def build_weekly_digest(
    swimmer: dict[str, Any],
    dashboard_url: str,
    current_pi: float,
    current_pbs: dict[str, dict[str, str]],
    history_runs: list[dict[str, Any]],
    today: date,
    rank_line: str = "",
    rival_log: list[dict[str, Any]] | None = None,
    recap: dict[str, Any] | None = None,
    official_swims: list[dict[str, Any]] | None = None,
    news_items: list[dict[str, Any]] | None = None,
    college_cache: dict[str, Any] | None = None,
    coach_cards: list[dict[str, str]] | None = None,
) -> tuple[str, str, str]:
    """Subject, plain text and HTML for the Monday email. Every line comes from data on the dashboard."""
    import html as _html

    esc = _html.escape
    first = swimmer["name"].split()[0]
    gender = swimmer.get("gender", "M").upper()
    age_group = resolve_swimmer_age_group(swimmer, today)
    week_ago = (today - timedelta(days=7)).isoformat()
    sections: list[tuple[str, list[str]]] = []  # ( title, plain lines ); HTML is built from the same lines

    # This week: official swims, best times among them, and the meet recap.
    swims = [s for s in (official_swims or []) if s.get("date", "") >= week_ago]
    week_lines = []
    if swims:
        best_by_ev: dict[str, dict[str, Any]] = {}
        for s in swims:
            if s["event"] not in best_by_ev or (time_to_seconds(s["time"]) or 9e9) < (time_to_seconds(best_by_ev[s["event"]]["time"]) or 9e9):
                best_by_ev[s["event"]] = s
        for ev, s in sorted(best_by_ev.items()):
            pb = current_pbs.get(ev, {}).get("time", "")
            tag = " ( best time )" if pb and s["time"] == pb else (f" ( best {pb} )" if pb else "")
            week_lines.append(f"{_short(ev)} {s['time']}{tag}")
    if recap and recap.get("end_date", "") >= (today - timedelta(days=8)).isoformat():
        week_lines.insert(0, f"{recap['meet']}: " + " ".join(recap["bullets"]))
    sections.append(("This week", week_lines or ["No official swims posted this week."]))

    # Closest cuts.
    cuts = closest_cuts(current_pbs, MOTIVATIONAL_CUTS.get((gender, age_group), {}),
                        DEFAULT_NATIONAL_STANDARDS.get(gender, DEFAULT_NATIONAL_STANDARDS["M"]))
    if cuts:
        sections.append(("Closest cuts", [f"{c['cut']}, {_short(c['event'])}: {c['gap']:.2f}s to go ( {c['pb']} vs {c['time']} )" for c in cuts]))

    # Movement since last week: index, rank, rivals.
    base = None
    for r in history_runs:
        if (r.get("timestamp") or "")[:10] <= week_ago:
            base = r
    move_lines = []
    if base and base.get("power_index") is not None:
        d = current_pi - base["power_index"]
        move_lines.append(f"Recruiting Index {current_pi:.2f} ( {'no change' if abs(d) < 0.005 else f'{d:+.2f}, lower is better'} )")
    else:
        move_lines.append(f"Recruiting Index {current_pi:.2f}")
    if rank_line:
        move_lines.append(_html.unescape(rank_line).replace(" • ", "; "))
    for m in [m for m in (rival_log or []) if m["date"] >= week_ago]:
        move_lines.append(f"{m['name']} ( {m['scope']} ) dropped {m['old']} to {m['new']}" + (f", passing {first}" if m["passed"] else ""))
    sections.append(("Movement", move_lines))

    # Next meet.
    nxt = next((m for m in CHAMPIONSHIP_MEET_DEFINITIONS if m["end_date"] >= today), None)
    if nxt:
        days = (nxt["date"] - today).days
        when = "under way" if days < 0 else ("today" if days == 0 else f"{nxt['date'].strftime('%A, %b %d')}, in {days} day{'s' if days != 1 else ''}")
        sections.append(("Next big meet", [f"{nxt['name']}: {when}"]))

    # College: new commitments and headlines from the last week.
    commit = swimmer.get("college_commit")
    if commit:
        col = []
        for rec in (college_cache or {}).get("commits", {}).values():
            if (rec.get("announced") or "") >= week_ago:
                col.append(f"New Class of {int(swimmer.get('grad_year') or 0) + 4} commitment: {rec['name']}")
        for n in (news_items or [])[:2]:
            col.append(f"{n['title']} ( {n.get('date', '')} )")
        if col:
            sections.append((commit, col))

    # Two coach cards, the ones flagged good or worth a look first.
    cards = sorted(coach_cards or [], key=lambda c: {"watch": 0, "good": 1}.get(c.get("tone", ""), 2))[:2]
    if cards:
        sections.append(("From Coach's Corner", [f"{c['label']}: {c['stat']}. {c['text']}" for c in cards]))

    subject = f"{first}'s week: " + (
        (lambda n: f"{n} best time{'' if n == 1 else 's'}")(sum(1 for x in week_lines if "best time )" in x)) if swims else f"Index {current_pi:.2f}"
    ) + (f", {cuts[0]['gap']:.2f}s from {cuts[0]['cut']}" if cuts else "")
    plain = [f"Monday digest for {swimmer['name']}, {today.strftime('%b %d, %Y')}", ""]
    for title, lines in sections:
        plain += [title.upper(), *[f"  - {x}" for x in lines], ""]
    plain.append(f"Full dashboard: {dashboard_url}")

    head_css = "font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:#0369a1;margin:0 0 4px;"
    body = "".join(
        f"<div style='margin-bottom:14px;'><div style='{head_css}'>{esc(title)}</div>"
        f"<ul style='margin:0;padding-left:18px;'>{''.join(f'<li style=margin-bottom:3px>{esc(x)}</li>' for x in lines)}</ul></div>"
        for title, lines in sections
    )
    html_body = (
        "<div style=\"font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:600px;background:#fff;"
        "border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;\">"
        f"<div style='background:#0f172a;color:#fff;padding:16px 20px;'><div style='font-size:11px;text-transform:uppercase;letter-spacing:.06em;"
        f"color:#38bdf8;font-weight:700;'>Monday digest &bull; {today.strftime('%b %d, %Y')}</div>"
        f"<div style='font-size:19px;font-weight:700;margin-top:4px;'>{esc(swimmer['name'])}</div></div>"
        f"<div style='padding:16px 20px;font-size:14px;color:#1e293b;line-height:1.5;'>{body}"
        f"<a href='{esc(dashboard_url)}' style='display:inline-block;background:#0284c7;color:#fff;padding:10px 18px;border-radius:6px;"
        "text-decoration:none;font-weight:700;'>Open the dashboard &rarr;</a></div></div>"
    )
    return subject, "\n".join(plain), html_body


def send_weekly_monday_digest(swimmer: dict[str, Any], dashboard_url: str, **kwargs: Any) -> None:
    """Monday morning summary email, sent whether or not anything changed."""
    recipient = (swimmer.get("notify_email") or "").strip()
    if not recipient:
        return
    subject, plain, html_body = build_weekly_digest(swimmer, dashboard_url, today=datetime.now(PACIFIC).date(), **kwargs)
    dispatch_smtp_email(recipient=recipient, subject=subject, plain_body=plain, html_body=html_body, log_tag="weekly Monday digest")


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

    from playwright.sync_api import sync_playwright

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
        # SwimStandards /rankings/ sits behind a Cloudflare bot check (even in a normal
        # browser as of 2026-12), so skip it unless explicitly turned back on.
        pacswim_cache = load_pacswim_cache()
        college_cache: dict[str, Any] = (
            json.loads(COLLEGE_CACHE_FILE.read_text(encoding="utf-8")) if COLLEGE_CACHE_FILE.exists() else {}
        )
        blocked_state: dict[str, bool] = {
            "swimstandards_rankings": os.environ.get("SWIMSTANDARDS_RANKINGS", "") != "1"
        }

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
            last_run = history.get("latest") or (history["runs"][-1] if history["runs"] else {})

            prev_pbs = last_run.get("pbs", {})
            prev_pi = last_run.get("power_index")
            prev_cuts = set(last_run.get("achieved_cuts", []))
            prev_nat_rank = last_run.get("nat_rank")
            prev_lsc_peers = last_run.get("lsc_peers", {})
            prev_class_rank = last_run.get("class_rank")
            prev_official_pi = last_run.get("official_pi")

            sc = try_scrape_swimcloud(page, sid, id_cache)
            smu = fetch_scoremeup_swimmer(page, scoremeup_slug_for(swimmer))
            pac = {"ok": False}
            if swimmer.get("lsc", "PC").upper() == "PC":
                pac = fetch_pacswim_swims(page, swimmer, pacswim_cache)
                fetch_other_lsc_swims(page, swimmer, pacswim_cache)
                PACSWIM_CACHE_FILE.write_text(json.dumps(pacswim_cache, indent=1), encoding="utf-8")
            pac_times = pacswim_best_times(pacswim_cache)
            if swimmer.get("college_commit") in COLLEGE_SOURCES:
                fetch_college_depth(page, swimmer["college_commit"], college_cache)
                fetch_incoming_class(page, swimmer["college_commit"], swimmer, college_cache, datetime.now(PACIFIC).date())
                COLLEGE_CACHE_FILE.write_text(json.dumps(college_cache, indent=1), encoding="utf-8")
            sc_ok = sc["ok"]
            run_time = datetime.now(timezone.utc)
            sc_fetched_at = run_time.isoformat() if sc_ok else last_run.get("swimcloud_fetched_at")
            smu_fetched_at = run_time.isoformat() if smu["ok"] else last_run.get("scoremeup_fetched_at")
            # Live source for this run: Swimcloud when it answers, else ScoreMeUp.
            live_source = "swimcloud" if sc_ok else ("scoremeup" if smu["ok"] else "")
            live_ok = bool(live_source)
            recent_meets: list[str] = pacswim_recent_meets(pacswim_cache)
            # Only previous values that came from a live source are trusted; older
            # unsourced entries were copies of hand-typed baseline times.
            prev_sourced = {ev: v for ev, v in (prev_pbs or {}).items() if isinstance(v, dict) and v.get("source")}
            if sc_ok:
                current_pbs = merge_pbs(swimmer.get("baseline_pbs", {}), fastest_pbs(sc["times"], pac_times), prev_sourced)
            else:
                # ScoreMeUp misses some meets ( e.g. high school ), so take the fastest of
                # ScoreMeUp, earlier live values and the baseline.
                live_times = {ev: {k: v for k, v in info.items() if k != "ranks"} for ev, info in smu["times"].items()}
                current_pbs = fastest_pbs(swimmer.get("baseline_pbs", {}), prev_sourced, live_times, pac_times)

            pi_info = calculate_power_index(current_pbs, gender)
            official_pi = sc["power_index"] if sc["power_index"] is not None else prev_official_pi
            current_pi = official_pi if official_pi is not None else round(pi_info["composite"] * PI_CALIBRATION, 2)
            class_rank = sc["class_rank"] if sc_ok and sc["class_rank"] else last_run.get("class_rank")
            state_rank = sc["state_rank"] if sc_ok and sc["state_rank"] else last_run.get("state_rank")
            class_year = sc["class_year"] or last_run.get("class_year") or swimmer.get("grad_year")
            state_code = sc["state"] or last_run.get("state") or "State"
            source_label = freshness_label(sc_ok, sc_fetched_at, sc["error"], smu["ok"], smu_fetched_at)
            current_cuts = compute_achieved_cuts(current_pbs, gender, age_group)

            hero_events = select_hero_events(current_pbs, gender)
            primary_scy_ev = hero_events[0]["scy_ev"] if hero_events else "100 Y Free"
            primary_pb_str = current_pbs.get(primary_scy_ev, {}).get("time", "")
            pb_sec = time_to_seconds(primary_pb_str)

            nat_seed_rows = normalize_seed_entries(swimmer.get("national_top_seed"), default_lsc="")
            lsc_seed_rows = normalize_seed_entries(swimmer.get("lsc_top_seed"), default_lsc=lsc)

            # 1. LSC Board (Section D): SwimStandards LSC -> ScoreMeUp /lsc/{LSC}/rankings -> USA club-filtered fallback
            lsc_key = (f"{primary_scy_ev}|{gender}|{age_group}", f"lsc:{lsc.lower()}")
            if lsc_key not in leaderboard_cache:
                lsc_rows = scrape_swimstandards_rankings(
                    page,
                    primary_scy_ev,
                    gender,
                    age_group,
                    lsc=lsc,
                    target_pb_str=primary_pb_str,
                    above=5,
                    blocked_state=blocked_state,
                )
                slower_in_lsc = (
                    sum(1 for r in lsc_rows if (time_to_seconds(r.get("time", "")) or 0.0) > pb_sec)
                    if pb_sec is not None
                    else len(lsc_rows)
                )
                if not lsc_rows or slower_in_lsc < 5:
                    smu_lsc_rows = scrape_scoremeup_fallback(
                        page,
                        primary_scy_ev,
                        gender,
                        age_group,
                        target_pb_str=primary_pb_str,
                        above=5,
                        scope="lsc",
                        lsc=lsc,
                        max_pages=4,
                    )
                    lsc_rows = merge_ranking_boards(lsc_rows, smu_lsc_rows)
                leaderboard_cache[lsc_key] = lsc_rows

            # 2. National Board (Section C): SwimStandards USA -> ScoreMeUp USA + Zone + LSC rows
            usa_key = (f"{primary_scy_ev}|{gender}|{age_group}", "usa")
            if usa_key not in leaderboard_cache:
                usas_rows = scrape_swimstandards_rankings(
                    page,
                    primary_scy_ev,
                    gender,
                    age_group,
                    lsc="",
                    target_pb_str=primary_pb_str,
                    above=5,
                    blocked_state=blocked_state,
                )
                slower_in_usas = (
                    sum(1 for r in usas_rows if (time_to_seconds(r.get("time", "")) or 0.0) > pb_sec)
                    if pb_sec is not None
                    else len(usas_rows)
                )
                if not usas_rows or slower_in_usas < 5:
                    smu_usa_rows = scrape_scoremeup_fallback(
                        page,
                        primary_scy_ev,
                        gender,
                        age_group,
                        target_pb_str=primary_pb_str,
                        above=5,
                        scope="usa",
                        max_pages=12,
                    )
                    usas_rows = merge_ranking_boards(usas_rows, smu_usa_rows)

                zone_name = LSC_ZONE_NAMES.get(lsc, "")
                if zone_name:
                    smu_zone_rows = scrape_scoremeup_fallback(
                        page,
                        primary_scy_ev,
                        gender,
                        age_group,
                        target_pb_str=primary_pb_str,
                        above=5,
                        scope="zone",
                        lsc=lsc,
                        zone=zone_name,
                        max_pages=4,
                    )
                    usas_rows = merge_ranking_boards(usas_rows, smu_zone_rows)

                leaderboard_cache[usa_key] = usas_rows

            combined_usa_rows = merge_ranking_boards(
                leaderboard_cache[usa_key],
                leaderboard_cache[lsc_key],
            )
            full_board = merge_ranking_boards(nat_seed_rows, combined_usa_rows)

            kws = LSC_CLUB_KEYWORDS.get(lsc, [])
            board_lsc_matches = [
                r for r in combined_usa_rows
                if r.get("lsc", "").upper() == lsc
                or any(kw in r.get("team", "").lower() for kw in kws)
                or swimmer["name"].lower() in r["name"].lower()
            ]
            combined_lsc_rows = merge_ranking_boards(leaderboard_cache[lsc_key], board_lsc_matches)
            lsc_board = merge_ranking_boards(lsc_seed_rows, combined_lsc_rows)
            # Rows found through the USA board carry USA ranks. Show only true LSC ranks.
            lsc_ranks = {
                clean_leaderboard_text(r.get("name", "")).lower(): r.get("rank", "")
                for r in list(lsc_seed_rows) + list(leaderboard_cache[lsc_key])
            }
            lsc_board = [dict(r, rank=lsc_ranks.get(clean_leaderboard_text(r.get("name", "")).lower(), "")) for r in lsc_board]

            radar_older: list[dict[str, str]] = []
            if primary_scy_ev == "100 Y Breast" and gender == "M":
                key_1718 = (f"{primary_scy_ev}|M|17-18", "usa")
                if key_1718 not in leaderboard_cache:
                    r17 = scrape_swimstandards_rankings(
                        page, primary_scy_ev, "M", "17-18", lsc="", blocked_state=blocked_state
                    )
                    if not r17:
                        r17 = scrape_scoremeup_fallback(page, primary_scy_ev, "M", "17-18", scope="usa", max_pages=6)
                    leaderboard_cache[key_1718] = r17
                radar_older = [
                    r for r in leaderboard_cache[key_1718]
                    if RADAR_MIN_SEC <= (time_to_seconds(r.get("time", "")) or 99) < 56.00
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
            current_nat_peers_map = {
                r["name"]: r["time"] for r in full_board if swimmer["name"].lower() not in r.get("name", "").lower()
            }
            today_pt = datetime.now(PACIFIC).date()
            me_sec = time_to_seconds(primary_pb_str)
            moves = []
            if last_run.get("nat_peers"):
                moves += rival_moves(me_sec, "USA", current_nat_peers_map, last_run["nat_peers"], today_pt)
            if prev_lsc_peers:
                moves += rival_moves(me_sec, lsc, current_lsc_peers_map, prev_lsc_peers, today_pt)
            rival_log = update_rival_log(history, moves, today_pt)
            print(f"[INFO] Rival moves this run: {len(moves)}; last 60 days: {len(rival_log)}", flush=True)
            recap = meet_recap(
                pacswim_cache, DEFAULT_NATIONAL_STANDARDS.get(gender, DEFAULT_NATIONAL_STANDARDS["M"]),
                MOTIVATIONAL_CUTS.get((gender, age_group), {}),
            )

            # Rank to track and alert on: Swimcloud class rank when available, else
            # ScoreMeUp's USA age group rank in the primary event. Only compare like with like.
            smu_primary = smu["times"].get(primary_scy_ev, {}) if smu["ok"] else {}
            smu_usa_rank = (smu_primary.get("ranks") or {}).get("usa")
            if class_rank and sc_ok:
                rank_metric, rank_value = "swimcloud_class", class_rank
                rank_label = f"Swimcloud {class_year} class rankings"
            elif smu_usa_rank:
                rank_metric, rank_value = f"scoremeup_usa:{primary_scy_ev}", smu_usa_rank
                rank_label = f"USA {age_group} rankings, {primary_scy_ev} ( ScoreMeUp )"
            else:
                rank_metric, rank_value, rank_label = "", None, ""
            prev_rank_value = last_run.get("rank_value") if last_run.get("rank_metric") == rank_metric else None
            if smu_usa_rank and not current_nat_rank:
                current_nat_rank = smu_usa_rank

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
                current_nat_rank=rank_value,
                previous_nat_rank=prev_rank_value,
                current_lsc_peers=current_lsc_peers_map,
                previous_lsc_peers=prev_lsc_peers,
                primary_event_label=rank_label,
            )
            if not live_ok:
                # Never alert on fallback data: only rival moves come from other sources.
                detected_changes = {k: v for k, v in detected_changes.items() if k == "rival"}
            elif not last_run.get(f"{live_source}_fetched_at"):
                # First successful Swimcloud run: it re-baselines times that were typed by
                # hand or came from other sites, so differences are corrections, not news.
                print(f"[INFO] First {live_source} baseline for this swimmer; skipping PB/cut/PI/rank alerts once.", flush=True)
                detected_changes = {k: v for k, v in detected_changes.items() if k == "rival"}
            elif official_pi is None or prev_official_pi is None:
                detected_changes.pop("pi", None)

            psu_official = official_psu_news if swimmer.get("college_commit") == "Penn State" and gender == "M" else []
            deduped_news = gather_news(swimmer, gender, psu_official, college_cache)

            html = build_web_dashboard(
                swimmer=swimmer,
                current_pbs=current_pbs,
                detected_changes=detected_changes,
                history_runs=history["runs"],
                nat_window=nat_window,
                lsc_window=lsc_window,
                radar_older=radar_older,
                recent_meets=recent_meets,
                news_items=deduped_news[:8],
                pi_info=pi_info,
                current_pi=current_pi,
                data_source_label=source_label,
                id_cache=id_cache,
                swimcloud_ok=live_ok,
                rank_line=rank_summary(class_rank, state_rank, class_year, state_code, smu_usa_rank, primary_scy_ev, age_group),
                pi_is_estimate=official_pi is None,
                progress_html=render_progress_section(progress_series(pacswim_cache), swimmer["name"].split()[0], primary_scy_ev),
                latest_meet=latest_meet_html(pacswim_cache, current_pbs, recap),
                rival_log=rival_log,
                college_cache=college_cache,
                official_swims=[sw for m in pacswim_cache.get("seen", {}).values() for sw in m.get("swims", [])],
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
            run_entry = {
                "timestamp": run_time.isoformat(),
                "power_index": current_pi,
                "official_pi": official_pi,
                "nat_rank": current_nat_rank,
                "class_rank": class_rank,
                "state_rank": state_rank,
                "class_year": class_year,
                "state": state_code if state_code != "State" else None,
                "swimcloud_ok": sc_ok,
                "swimcloud_fetched_at": sc_fetched_at,
                "scoremeup_fetched_at": smu_fetched_at,
                "rank_metric": rank_metric,
                "rank_value": rank_value,
                "achieved_cuts": sorted(current_cuts),
                "lsc_peers": current_lsc_peers_map,
                "nat_peers": current_nat_peers_map,
                "pbs": current_pbs,
            }
            # "latest" always holds the last run so change detection compares
            # against it; "runs" stays a one-per-day log for charts and digests.
            history["latest"] = run_entry
            record_history_run(
                history=history,
                run_entry=run_entry,
                has_meaningful_change=has_meaningful_change or rank_value != prev_rank_value,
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
                        rank_line=rank_summary(class_rank, state_rank, class_year, state_code, smu_usa_rank, primary_scy_ev, age_group),
                        rival_log=rival_log,
                        recap=recap,
                        official_swims=[sw for m in pacswim_cache.get("seen", {}).values() for sw in m.get("swims", [])],
                        news_items=deduped_news,
                        college_cache=college_cache,
                        coach_cards=coaching_insights(
                            swimmer["name"].split()[0], current_pbs,
                            [sw for m in pacswim_cache.get("seen", {}).values() for sw in m.get("swims", [])],
                            nat_window, primary_scy_ev, gender, datetime.now(PACIFIC).date(),
                        ),
                    )
                elif detected_changes:
                    send_multi_trigger_alert(swimmer, dash_url, current_pi, detected_changes)

            page.wait_for_timeout(2000)

        save_swimcloud_id_cache(id_cache)
        browser.close()


if __name__ == "__main__":
    main()
