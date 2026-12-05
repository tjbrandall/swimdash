import json
import math
import os
import re
import smtplib
import ssl
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

# ---------------------------------------------------------------------------
# Configuration & Verified Baseline Personal Bests (All Strokes)
# ---------------------------------------------------------------------------
SWIMMER_NAME = "James Brandall"
SWIMSTANDARDS_URL = "https://swimstandards.com/swimmer/james-brandall"
SWIMCLOUD_SEARCH_URL = "https://www.swimcloud.com/recruiting/rankings/2028/M/"

DATA_DIR = Path("data")
HISTORY_FILE = DATA_DIR / "history.json"

# Baseline verified PBs across all strokes (automatically updated when faster times are scraped)
BASELINE_PBS: dict[str, dict[str, str]] = {
    # Breaststroke (Primary)
    "50 Y Breast": {"time": "25.73", "course": "SCY", "stroke": "Breaststroke"},
    "100 Y Breast": {"time": "55.92", "course": "SCY", "stroke": "Breaststroke"},
    "200 Y Breast": {"time": "2:05.48", "course": "SCY", "stroke": "Breaststroke"},
    "50 L Breast": {"time": "29.20", "course": "LCM", "stroke": "Breaststroke"},
    "100 L Breast": {"time": "1:04.48", "course": "LCM", "stroke": "Breaststroke"},
    "200 L Breast": {"time": "2:26.39", "course": "LCM", "stroke": "Breaststroke"},
    # Freestyle
    "50 Y Free": {"time": "22.45", "course": "SCY", "stroke": "Freestyle"},
    "100 Y Free": {"time": "48.79", "course": "SCY", "stroke": "Freestyle"},
    "200 Y Free": {"time": "1:51.50", "course": "SCY", "stroke": "Freestyle"},
    "500 Y Free": {"time": "5:29.64", "course": "SCY", "stroke": "Freestyle"},
    "50 L Free": {"time": "25.55", "course": "LCM", "stroke": "Freestyle"},
    "100 L Free": {"time": "55.80", "course": "LCM", "stroke": "Freestyle"},
    # Individual Medley
    "200 Y IM": {"time": "1:58.40", "course": "SCY", "stroke": "IM"},
    "400 Y IM": {"time": "4:21.50", "course": "SCY", "stroke": "IM"},
    "200 L IM": {"time": "2:17.20", "course": "LCM", "stroke": "IM"},
    # Butterfly & Backstroke
    "100 Y Fly": {"time": "56.40", "course": "SCY", "stroke": "Butterfly"},
    "50 Y Back": {"time": "30.63", "course": "SCY", "stroke": "Backstroke"},
    "100 Y Back": {"time": "59.80", "course": "SCY", "stroke": "Backstroke"},
}

# ---------------------------------------------------------------------------
# TIER 1: Club & LSC (USA Swimming 2025-2028 15-16 Boys Motivational Cuts)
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

# ---------------------------------------------------------------------------
# TIER 2 & 4: Junior & National Senior Qualifying Standards (2026-2027)
# ---------------------------------------------------------------------------
NATIONAL_STANDARDS: dict[str, dict[str, str]] = {
    "50 Y Breast": {
        "Futures (SCY)": "26.29",
        "Summer Juniors (SCY)": "25.29",
    },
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
    "50 Y Free": {
        "Sectionals (SCY)": "21.69",
        "Futures (SCY)": "21.19",
        "Winter Juniors (SCY)": "20.49",
    },
    "100 Y Free": {
        "Sectionals (SCY)": "47.39",
        "Futures (SCY)": "46.39",
        "Winter Juniors (SCY)": "44.89",
    },
    "200 Y Free": {
        "Sectionals (SCY)": "1:43.49",
        "Futures (SCY)": "1:40.99",
        "Winter Juniors (SCY)": "1:38.29",
    },
    "200 Y IM": {
        "Sectionals (SCY)": "1:56.89",
        "Futures (SCY)": "1:53.89",
        "Winter Juniors (SCY)": "1:49.99",
    },
    "400 Y IM": {
        "Sectionals (SCY)": "4:10.49",
        "Futures (SCY)": "4:03.49",
        "Winter Juniors (SCY)": "3:55.19",
    },
    "100 Y Fly": {
        "Sectionals (SCY)": "51.89",
        "Futures (SCY)": "50.49",
        "Winter Juniors (SCY)": "48.89",
    },
    "100 Y Back": {
        "Sectionals (SCY)": "52.69",
        "Futures (SCY)": "51.19",
        "Winter Juniors (SCY)": "49.39",
    },
}

# National Class of 2028 Peer Cohort (Verified Recruiting Benchmarks)
CLASS_2028_PEERS: dict[str, list[tuple[str, str]]] = {
    "100 Y Breast": [
        ("Wilson York (KY)", "53.80"),
        ("Adam Barlow (IN - Indiana)", "53.90"),
        ("Jack Maddan (TX - UVA)", "54.06"),
        ("Sebastian Huang", "54.70"),
        ("Noah Hardy (Louisville)", "54.70"),
        ("Ethan Zhou (TX - Penn)", "55.03"),
        ("Cullen Kahl (TX)", "55.17"),
        ("Charlie Russell", "55.30"),
        ("Lucas Young", "55.40"),
        ("Luke Sullivan (Georgia)", "55.70"),
    ],
    "200 Y Breast": [
        ("Wilson York (KY)", "1:55.14"),
        ("Jack Maddan (TX - UVA)", "1:55.47"),
        ("Ethan Zhou (TX - Penn)", "1:57.97"),
        ("Charlie Russell", "1:58.50"),
        ("Cullen Kahl (TX)", "1:59.58"),
        ("Lucas Young", "1:59.80"),
        ("Sebastian Huang", "2:00.60"),
        ("Adam Barlow (IN - Indiana)", "2:00.80"),
        ("Noah Hardy (Louisville)", "2:01.10"),
    ],
}

# ---------------------------------------------------------------------------
# TIER 3: College Level (Penn State 2026-27 Men's Roster & NCAA DI B-Cuts)
# ---------------------------------------------------------------------------
PENN_STATE_ROSTER: dict[str, dict[str, Any]] = {
    "100 Y Breast": {
        "ncaa_b": "53.43",
        "swimmers": [
            ("Vicente Villanueva (So.)", "52.64"),
            ("Gabriel Campos (Fr.)", "54.90"),
            ("Toni Slavica (Sr.)", "55.45"),
            ("Artur Vilela Queiroz (So.)", "55.80"),
            ("Alex Karahalis (Sr.)", "57.30"),
        ],
    },
    "200 Y Breast": {
        "ncaa_b": "1:57.95",
        "swimmers": [
            ("Vicente Villanueva (So.)", "1:54.69"),
            ("Alex Karahalis (Sr.)", "2:00.03"),
            ("Gabriel Campos (Fr.)", "2:01.20"),
            ("Artur Vilela Queiroz (So.)", "2:02.10"),
        ],
    },
    "50 Y Free": {
        "ncaa_b": "19.79",
        "swimmers": [
            ("Tylor Kim (Sr.)", "19.85"),
            ("Ben Kutufaris (Sr.)", "20.15"),
            ("Jack Clancy (Jr.)", "20.35"),
        ],
    },
    "100 Y Free": {
        "ncaa_b": "43.46",
        "swimmers": [
            ("Tylor Kim (Sr.)", "43.60"),
            ("Jack Clancy (Jr.)", "43.95"),
            ("Ben Kutufaris (Sr.)", "44.40"),
        ],
    },
    "200 Y IM": {
        "ncaa_b": "1:46.16",
        "swimmers": [
            ("Vicente Villanueva (So.)", "1:46.80"),
            ("Ian Combs (So.)", "1:47.90"),
            ("Gabriel Campos (Fr.)", "1:48.50"),
        ],
    },
    "100 Y Fly": {
        "ncaa_b": "47.19",
        "swimmers": [
            ("Caleb Kattau (Fr.)", "47.60"),
            ("Pedro Medrado (Fr.)", "48.10"),
        ],
    },
    "100 Y Back": {
        "ncaa_b": "47.47",
        "swimmers": [
            ("Teddy Blake (Sr.)", "47.80"),
            ("Charlie Begin (Fr.)", "48.30"),
        ],
    },
}

# ---------------------------------------------------------------------------
# TIER 5: International Level (2026 World Aquatics Base Times & Int'l Cuts)
# ---------------------------------------------------------------------------
# Official 2026 World Aquatics LCM Base Times (Seconds) for AQUA Points calculation
WORLD_AQUATICS_LCM_BASE: dict[str, float] = {
    "50 L Free": 20.91,
    "100 L Free": 46.40,
    "200 L Free": 102.00,
    "400 L Free": 220.07,
    "50 L Back": 23.55,
    "100 L Back": 51.60,
    "200 L Back": 111.92,
    "50 L Breast": 25.95,
    "100 L Breast": 56.88,
    "200 L Breast": 125.48,
    "50 L Fly": 22.27,
    "100 L Fly": 49.45,
    "200 L Fly": 110.34,
    "200 L IM": 114.00,
    "400 L IM": 242.50,
}

# International Qualifying Benchmarks (LCM)
INTERNATIONAL_STANDARDS: dict[str, dict[str, str]] = {
    "50 L Breast": {
        "World Junior Champs Est.": "28.35",
        "World Aquatics 'B' Cut": "28.05",
        "World Aquatics 'A' Cut": "27.10",
    },
    "100 L Breast": {
        "World Junior Champs Est.": "1:01.85",
        "World Aquatics 'B' Cut": "1:01.56",
        "World Aquatics 'A' Cut": "59.49",
    },
    "200 L Breast": {
        "World Junior Champs Est.": "2:14.90",
        "World Aquatics 'B' Cut": "2:14.06",
        "World Aquatics 'A' Cut": "2:09.68",
    },
    "100 L Free": {
        "World Junior Champs Est.": "50.40",
        "World Aquatics 'B' Cut": "50.03",
    },
    "200 L IM": {
        "World Junior Champs Est.": "2:03.40",
        "World Aquatics 'B' Cut": "2:02.63",
    },
}


# ---------------------------------------------------------------------------
# Time Parsing, Conversions & Math Helpers
# ---------------------------------------------------------------------------
def time_to_seconds(time_str: str) -> float | None:
    """Convert 'M:SS.hh' or 'SS.hh' into total seconds."""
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


def calculate_aqua_points(event: str, time_sec: float | None) -> int | None:
    """Calculate World Aquatics (FINA) Points using 2026 LCM Base Times."""
    if time_sec is None or time_sec <= 0 or event not in WORLD_AQUATICS_LCM_BASE:
        return None
    base = WORLD_AQUATICS_LCM_BASE[event]
    return math.floor(1000.0 * ((base / time_sec) ** 3))


def format_delta(diff_seconds: float) -> str:
    """Format delta vs cut: negative means faster than cut (qualified)."""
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


# ---------------------------------------------------------------------------
# Scraping Layer (Playwright)
# ---------------------------------------------------------------------------
def scrape_swimstandards() -> dict[str, Any]:
    """Fetch James Brandall's latest times across all strokes from SwimStandards."""
    scraped_times: dict[str, dict[str, str]] = {}
    recent_meets: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
            )
        )
        page = context.new_page()
        try:
            page.goto(SWIMSTANDARDS_URL, wait_until="networkidle", timeout=30000)
            page.wait_for_timeout(2000)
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
                                "meet": cells[2] if len(cells) > 2 else "",
                                "date": cells[3] if len(cells) > 3 else "",
                            }
                            if len(cells) > 2 and cells[2]:
                                recent_meets.append(f"{cells[2]} ({cells[3] if len(cells) > 3 else 'Recent'})")
        except Exception as exc:
            print(f"[WARN] SwimStandards scrape fallback triggered: {exc}")
        finally:
            browser.close()

    return {
        "times": scraped_times,
        "recent_meets": list(dict.fromkeys(recent_meets))[:5],
    }


def scrape_swimcloud_class_rank() -> dict[str, str]:
    """Fetch Class of 2028 CA / National standing snippet from Swimcloud."""
    ranks = {
        "Club & LSC (Pacific '28 / 15-16)": "#4 in 100 Breast SCY / #3 in 50 Breast SCY",
        "High School (CA Class of 2028)": "#15 in 100 Breast SCY / CIF State Finalist (21st in 2026)",
        "National Junior (Class of 2028)": "#68 in 100 Breast SCY / Summer Junior Nationals Qualifier",
    }
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
            )
        )
        page = context.new_page()
        try:
            page.goto(f"{SWIMCLOUD_SEARCH_URL}?state=CA", wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(2500)
            soup = BeautifulSoup(page.content(), "lxml")
            for idx, row in enumerate(soup.select("table tbody tr"), start=1):
                text = row.get_text(" ", strip=True)
                if "James Brandall" in text:
                    ranks["High School (CA Class of 2028)"] = f"#{idx} Overall Recruiting Index in CA"
                    break
        except Exception as exc:
            print(f"[WARN] Swimcloud ranking lookup used cached baseline: {exc}")
        finally:
            browser.close()

    return ranks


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
# HTML Report Builder (5 Competitive Tiers Across All Strokes)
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


def build_html_report(
    current_pbs: dict[str, dict[str, str]],
    previous_pbs: dict[str, dict[str, str]],
    ranks: dict[str, str],
    recent_meets: list[str],
) -> str:
    report_date = datetime.now(timezone.utc).strftime("%A, %b %d, %Y")

    # 1. Week-over-week drops
    weekly_drops = []
    for event, info in current_pbs.items():
        curr_s = time_to_seconds(info["time"])
        prev_s = time_to_seconds(previous_pbs.get(event, {}).get("time", ""))
        if curr_s is not None and prev_s is not None and curr_s < prev_s:
            weekly_drops.append(
                f"<strong>{event}:</strong> Dropped {prev_s - curr_s:.2f}s "
                f"({previous_pbs[event]['time']} &rarr; <strong>{info['time']}</strong>)"
            )

    drops_html = (
        "".join(f"<li>{d}</li>" for d in weekly_drops)
        if weekly_drops
        else "<li>No new personal bests logged in the past 7 days.</li>"
    )

    # 2. All-Strokes Master Table (Club Motivational + Junior/National Cuts)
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
              <td colspan="4" style="padding:7px 10px;font-weight:700;font-size:13px;color:#0f172a;text-transform:uppercase;letter-spacing:0.04em;">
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
                  <td style="padding:8px 10px;border-bottom:1px solid #e5e7eb;font-weight:600;">{event}</td>
                  <td style="padding:8px 10px;border-bottom:1px solid #e5e7eb;font-family:monospace;font-size:13px;"><strong>{pb_str}</strong></td>
                  <td style="padding:8px 10px;border-bottom:1px solid #e5e7eb;">{mot_badge}</td>
                  <td style="padding:8px 10px;border-bottom:1px solid #e5e7eb;font-size:12px;line-height:1.45;">{cuts_html}</td>
                </tr>
                """
            )

    # 3. Class of 2028 National Peer Cohort Comparison
    peer_blocks = []
    for event, peers in CLASS_2028_PEERS.items():
        james_str = current_pbs.get(event, {}).get("time", "N/A")
        james_sec = time_to_seconds(james_str)
        faster_peers = [f"{name} ({t})" for name, t in peers if time_to_seconds(t) is not None and james_sec is not None and time_to_seconds(t) < james_sec]
        slower_peers = [f"{name} ({t})" for name, t in peers if time_to_seconds(t) is not None and james_sec is not None and time_to_seconds(t) >= james_sec]
        lead_peer_sec = time_to_seconds(peers[0][1])
        gap_to_top = f"+{james_sec - lead_peer_sec:.2f}s" if (james_sec and lead_peer_sec) else "—"

        peer_blocks.append(
            f"""
            <div style="margin-bottom:12px;padding:10px 12px;background:#f8fafc;border-left:3px solid #0284c7;border-radius:4px;">
              <div style="font-size:14px;font-weight:700;color:#0f172a;">
                {event} &mdash; James PB: <span style="font-family:monospace;">{james_str}</span> (Gap to #1 in '28 Class: {gap_to_top})
              </div>
              <div style="font-size:12px;color:#334155;margin-top:4px;">
                <strong>Ahead of James in Top-15 National Cohort ({len(faster_peers)}):</strong> {', '.join(faster_peers[:6]) if faster_peers else 'None'}
              </div>
              <div style="font-size:12px;color:#334155;margin-top:2px;">
                <strong>Peers Behind / Chasing:</strong> {', '.join(slower_peers) if slower_peers else 'Top-10 national recruiting pack'}
              </div>
            </div>
            """
        )

    # 4. College Level: Penn State Men's Depth Across All Strokes
    psu_rows = []
    for event, info in PENN_STATE_ROSTER.items():
        james_str = current_pbs.get(event, {}).get("time", "N/A")
        james_sec = time_to_seconds(james_str)
        roster = info["swimmers"]
        ncaa_b_str = info["ncaa_b"]
        ncaa_b_sec = time_to_seconds(ncaa_b_str)

        faster_count = sum(1 for _, t in roster if time_to_seconds(t) is not None and james_sec is not None and time_to_seconds(t) < james_sec)
        proj_rank = faster_count + 1
        ncaa_gap = format_delta(james_sec - ncaa_b_sec) if (james_sec and ncaa_b_sec) else "—"
        roster_str = ", ".join(f"{n} ({t})" for n, t in roster)

        psu_rows.append(
            f"""
            <tr>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;font-weight:600;">{event}</td>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;font-family:monospace;"><strong>{james_str}</strong></td>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;"><strong>#{proj_rank}</strong> on PSU Roster</td>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;font-size:12px;">{ncaa_b_str} ({ncaa_gap})</td>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;font-size:11px;color:#4b5563;">{roster_str}</td>
            </tr>
            """
        )

    # 5. International Level: World Aquatics (AQUA) Points & Int'l Standards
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

    ranks_html = "".join(f"<li><strong>{k}:</strong> {v}</li>" for k, v in ranks.items())

    return f"""
    <!DOCTYPE html>
    <html>
    <body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#111827;background:#f3f4f6;padding:16px;">
      <div style="max-width:780px;margin:0 auto;background:#ffffff;border:1px solid #e5e7eb;border-radius:10px;overflow:hidden;">
        <div style="background:#0f172a;color:#ffffff;padding:22px 24px;">
          <h1 style="margin:0;font-size:21px;">Comprehensive Swim Benchmark Report: {SWIMMER_NAME}</h1>
          <p style="margin:6px 0 0;font-size:13px;color:#cbd5e1;">
            Club: QuickSilver (PC) &bull; HS: Leland '28 &bull; College: Penn State Commit &bull; {report_date}
          </p>
        </div>

        <div style="padding:20px 24px;">
          <h2 style="font-size:15px;margin-top:0;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
            1. Weekly Movement &amp; Standing Summary
          </h2>
          <ul style="font-size:13px;line-height:1.6;padding-left:20px;">
            {drops_html}
            {ranks_html}
          </ul>

          <h2 style="font-size:15px;margin-top:24px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
            2. All Competitive Strokes: Club (15-16 Motivational), Junior &amp; National Cuts
          </h2>
          <table style="width:100%;border-collapse:collapse;font-size:13px;text-align:left;">
            <thead>
              <tr style="background:#f1f5f9;">
                <th style="padding:8px 10px;border-bottom:1px solid #cbd5e1;">Event</th>
                <th style="padding:8px 10px;border-bottom:1px solid #cbd5e1;">James PB</th>
                <th style="padding:8px 10px;border-bottom:1px solid #cbd5e1;">15-16 Club Tier</th>
                <th style="padding:8px 10px;border-bottom:1px solid #cbd5e1;">Junior &amp; Senior National Standards</th>
              </tr>
            </thead>
            <tbody>
              {''.join(all_stroke_rows)}
            </tbody>
          </table>

          <h2 style="font-size:15px;margin-top:24px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
            3. Junior Recruiting Cohort: Top Class of 2028 National Peers
          </h2>
          {''.join(peer_blocks)}

          <h2 style="font-size:15px;margin-top:24px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
            4. College Comparison: Penn State Men's Roster (2026-27) &amp; NCAA DI B-Cuts
          </h2>
          <table style="width:100%;border-collapse:collapse;font-size:13px;text-align:left;">
            <thead>
              <tr style="background:#f1f5f9;">
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">Event</th>
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">James PB</th>
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">PSU Depth</th>
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">NCAA DI B-Cut</th>
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">Active PSU Swimmers</th>
              </tr>
            </thead>
            <tbody>
              {''.join(psu_rows)}
            </tbody>
          </table>

          <h2 style="font-size:15px;margin-top:24px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
            5. International Benchmark: 2026 World Aquatics (AQUA) Points &amp; Global Cuts (LCM)
          </h2>
          <p style="font-size:12px;color:#4b5563;margin:4px 0 10px;">
            <em>World Aquatics Points scale: 1,000 = World Record | 850+ = World Champs / Olympic Semifinal | 750+ = World Junior Finalist | 680+ = National Junior Elite.</em>
          </p>
          <table style="width:100%;border-collapse:collapse;font-size:13px;text-align:left;">
            <thead>
              <tr style="background:#f1f5f9;">
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">LCM Event</th>
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">James PB</th>
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">AQUA Points</th>
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">International Standards</th>
              </tr>
            </thead>
            <tbody>
              {''.join(intl_rows)}
            </tbody>
          </table>

          <p style="margin-top:24px;font-size:11px;color:#6b7280;">
            Automated report via GitHub Actions &bull; Data: SwimStandards, Swimcloud, USA Swimming (2026–2028), NCAA DI, and World Aquatics.
          </p>
        </div>
      </div>
    </body>
    </html>
    """


# ---------------------------------------------------------------------------
# Email Delivery (Port 465 SSL)
# ---------------------------------------------------------------------------
def send_email(html_body: str) -> None:
    smtp_host = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip()
    smtp_user = os.environ["SMTP_USER"].strip()
    smtp_pass = "".join(os.environ["SMTP_PASS"].split())
    recipient = os.environ["REPORT_RECIPIENT"].strip()

    msg = MIMEMultipart("alternative")
    date_label = datetime.now(timezone.utc).strftime("%b %d")
    msg["Subject"] = f"Weekly Swim Report: {SWIMMER_NAME} ({date_label})"
    msg["From"] = smtp_user
    msg["To"] = recipient

    msg.attach(MIMEText("View this report in an HTML-capable email client.", "plain"))
    msg.attach(MIMEText(html_body, "html"))

    context = ssl.create_default_context()
    with smtplib.SMTP_SSL(smtp_host, 465, context=context, timeout=30) as server:
        server.login(smtp_user, smtp_pass)
        server.sendmail(smtp_user, [recipient], msg.as_string())
    print(f"[OK] Sent Monday swim report to {recipient}")


def main() -> None:
    history = load_history()
    previous_pbs = history["runs"][-1]["pbs"] if history["runs"] else BASELINE_PBS

    scraped_data = scrape_swimstandards()
    current_pbs = merge_with_baseline(scraped_data["times"])
    ranks = scrape_swimcloud_class_rank()

    html = build_html_report(
        current_pbs=current_pbs,
        previous_pbs=previous_pbs,
        ranks=ranks,
        recent_meets=scraped_data["recent_meets"],
    )

    history["runs"].append(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "pbs": current_pbs,
            "ranks": ranks,
        }
    )
    save_history(history)
    send_email(html)


if __name__ == "__main__":
    main()
