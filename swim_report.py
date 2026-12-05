import json
import os
import re
import smtplib
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

# ---------------------------------------------------------------------------
# Configuration & Official Benchmarks (Men's SCY / LCM)
# ---------------------------------------------------------------------------
SWIMMER_NAME = "James Brandall"
SWIMSTANDARDS_URL = "https://swimstandards.com/swimmer/james-brandall"
SWIMCLOUD_SEARCH_URL = "https://www.swimcloud.com/recruiting/rankings/2028/M/"

DATA_DIR = Path("data")
HISTORY_FILE = DATA_DIR / "history.json"

# Baseline verified PBs (used as fallback if a site blocks headless requests)
BASELINE_PBS = {
    "50 Y Breast": {"time": "25.73", "course": "SCY"},
    "100 Y Breast": {"time": "55.92", "course": "SCY"},
    "200 Y Breast": {"time": "2:05.48", "course": "SCY"},
    "50 L Breast": {"time": "29.20", "course": "LCM"},
    "100 L Breast": {"time": "1:04.48", "course": "LCM"},
    "200 L Breast": {"time": "2:26.39", "course": "LCM"},
    "100 Y Free": {"time": "48.79", "course": "SCY"},
    "200 Y Free": {"time": "1:51.50", "course": "SCY"},
    "200 Y IM": {"time": "1:58.40", "course": "SCY"},
}

# USA Swimming Qualifying Standards (Men)
STANDARDS = {
    "100 Y Breast": {
        "2027 Futures (SCY)": "57.99",
        "2026 Winter Juniors (SCY)": "55.49",
        "2027 Summer Juniors (SCY)": "54.79",
    },
    "200 Y Breast": {
        "2027 Futures (SCY)": "2:07.99",
        "2026 Winter Juniors (SCY)": "2:01.59",
        "2027 Summer Juniors (SCY)": "1:59.69",
    },
    "50 Y Breast": {
        "2027 Futures (SCY)": "26.29",
        "2027 Summer Juniors (SCY)": "25.29",
    },
    "50 L Breast": {
        "2027 Futures (LCM)": "30.89",
        "2027 Summer Juniors (LCM)": "29.59",
    },
    "100 L Breast": {
        "2027 Futures (LCM)": "1:08.19",
        "2026 Winter Juniors (LCM)": "1:05.89",
        "2027 Summer Juniors (LCM)": "1:04.79",
    },
    "200 L Breast": {
        "2027 Futures (LCM)": "2:29.09",
        "2026 Winter Juniors (LCM)": "2:24.09",
        "2027 Summer Juniors (LCM)": "2:22.39",
    },
    "100 Y Free": {
        "2027 Futures (SCY)": "46.39",
    },
    "200 Y IM": {
        "2027 Futures (SCY)": "1:53.89",
    },
}

# Penn State Men's Swimming 2026-27 Breaststroke Roster Depth (SCY reference)
PENN_STATE_DEPTH = {
    "100 Y Breast": [
        ("Vicente Villanueva (So.)", "52.64"),
        ("Alex Karahalis (Sr.)", "57.30"),
        ("Gabriel Campos (Fr.)", "54.90"),
        ("Toni Slavica (Sr.)", "55.45"),
    ],
    "200 Y Breast": [
        ("Vicente Villanueva (So.)", "1:54.69"),
        ("Alex Karahalis (Sr.)", "2:00.03"),
        ("Gabriel Campos (Fr.)", "2:01.20"),
    ],
}


# ---------------------------------------------------------------------------
# Time Parsing & Math Helpers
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


def format_delta(diff_seconds: float) -> str:
    """Format delta vs cut: negative means faster than cut (qualified)."""
    if diff_seconds <= 0:
        return f"<span style='color:#15803d;font-weight:600;'>QUALIFIED ({diff_seconds:+.2f}s)</span>"
    return f"<span style='color:#b45309;font-weight:600;'>+{diff_seconds:.2f}s to cut</span>"


# ---------------------------------------------------------------------------
# Scraping Layer (Playwright)
# ---------------------------------------------------------------------------
def scrape_swimstandards() -> dict[str, Any]:
    """Fetch James Brandall's latest times and metadata from SwimStandards."""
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
            html = page.content()
            soup = BeautifulSoup(html, "lxml")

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
        "CA Class of 2028": "#15 (100 Breast SCY)",
        "National Class of 2028": "#68 (100 Breast SCY)",
        "Pacific LSC (15-16 / '28)": "#4 (100 Breast SCY)",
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
                    ranks["CA Class of 2028"] = f"#{idx} Overall Recruiting Index"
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
# HTML Report Builder
# ---------------------------------------------------------------------------
def build_html_report(
    current_pbs: dict[str, dict[str, str]],
    previous_pbs: dict[str, dict[str, str]],
    ranks: dict[str, str],
    recent_meets: list[str],
) -> str:
    report_date = datetime.now(timezone.utc).strftime("%A, %b %d, %Y")

    # Detect week-over-week drops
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

    # Event comparison table rows
    priority_events = [
        "100 Y Breast",
        "200 Y Breast",
        "50 Y Breast",
        "100 L Breast",
        "200 L Breast",
        "50 L Breast",
        "100 Y Free",
        "200 Y IM",
    ]
    rows_html = []
    for event in priority_events:
        if event not in current_pbs:
            continue
        pb_str = current_pbs[event]["time"]
        pb_sec = time_to_seconds(pb_str)
        event_standards = STANDARDS.get(event, {})

        cut_cells = []
        for std_name, std_time in event_standards.items():
            std_sec = time_to_seconds(std_time)
            if pb_sec is not None and std_sec is not None:
                delta = pb_sec - std_sec
                cut_cells.append(f"<div><strong>{std_name}:</strong> {std_time} &mdash; {format_delta(delta)}</div>")

        standards_block = "".join(cut_cells) if cut_cells else "<em>No active national cut tracked</em>"

        rows_html.append(
            f"""
            <tr>
              <td style="padding:10px;border-bottom:1px solid #e5e7eb;font-weight:600;">{event}</td>
              <td style="padding:10px;border-bottom:1px solid #e5e7eb;font-family:monospace;font-size:14px;"><strong>{pb_str}</strong></td>
              <td style="padding:10px;border-bottom:1px solid #e5e7eb;font-size:13px;line-height:1.45;">{standards_block}</td>
            </tr>
            """
        )

    # Penn State comparison block
    psu_rows = []
    for event, roster in PENN_STATE_DEPTH.items():
        james_str = current_pbs.get(event, {}).get("time", "N/A")
        james_sec = time_to_seconds(james_str)
        faster_count = sum(
            1 for _, t in roster if time_to_seconds(t) is not None and james_sec is not None and time_to_seconds(t) < james_sec
        )
        projected_rank = faster_count + 1
        roster_list = ", ".join(f"{name} ({t})" for name, t in roster)
        psu_rows.append(
            f"""
            <tr>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;font-weight:600;">{event}</td>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;"><strong>{james_str}</strong></td>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;">Projected <strong>#{projected_rank}</strong> on active roster</td>
              <td style="padding:8px;border-bottom:1px solid #e5e7eb;font-size:12px;color:#4b5563;">{roster_list}</td>
            </tr>
            """
        )

    ranks_html = "".join(f"<li><strong>{k}:</strong> {v}</li>" for k, v in ranks.items())

    return f"""
    <!DOCTYPE html>
    <html>
    <body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#111827;background:#f9fafb;padding:20px;">
      <div style="max-width:720px;margin:0 auto;background:#ffffff;border:1px solid #e5e7eb;border-radius:10px;overflow:hidden;">
        <div style="background:#0f172a;color:#ffffff;padding:20px 24px;">
          <h1 style="margin:0;font-size:20px;">Weekly Competitive Swim Report: {SWIMMER_NAME}</h1>
          <p style="margin:6px 0 0;font-size:13px;color:#cbd5e1;">
            QuickSilver Swimming (PC) &bull; Leland High School '28 &bull; Penn State Verbal Commit &bull; {report_date}
          </p>
        </div>

        <div style="padding:20px 24px;">
          <h2 style="font-size:16px;margin-top:0;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
            1. Week-over-Week Movement
          </h2>
          <ul style="font-size:14px;line-height:1.6;padding-left:20px;">
            {drops_html}
          </ul>

          <h2 style="font-size:16px;margin-top:24px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
            2. Multi-Level Rankings Snapshot
          </h2>
          <ul style="font-size:14px;line-height:1.6;padding-left:20px;">
            {ranks_html}
          </ul>

          <h2 style="font-size:16px;margin-top:24px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
            3. Personal Bests vs. USA Swimming Standards
          </h2>
          <table style="width:100%;border-collapse:collapse;font-size:14px;text-align:left;">
            <thead>
              <tr style="background:#f1f5f9;">
                <th style="padding:10px;border-bottom:1px solid #cbd5e1;">Event</th>
                <th style="padding:10px;border-bottom:1px solid #cbd5e1;">James PB</th>
                <th style="padding:10px;border-bottom:1px solid #cbd5e1;">National Standard Gaps</th>
              </tr>
            </thead>
            <tbody>
              {''.join(rows_html)}
            </tbody>
          </table>

          <h2 style="font-size:16px;margin-top:24px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
            4. College Depth Check: Penn State (Fall 2028)
          </h2>
          <table style="width:100%;border-collapse:collapse;font-size:13px;text-align:left;">
            <thead>
              <tr style="background:#f1f5f9;">
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">Event</th>
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">James PB</th>
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">Roster Standing</th>
                <th style="padding:8px;border-bottom:1px solid #cbd5e1;">2026-27 PSU Depth</th>
              </tr>
            </thead>
            <tbody>
              {''.join(psu_rows)}
            </tbody>
          </table>

          <p style="margin-top:24px;font-size:12px;color:#6b7280;">
            Sources: SwimStandards, Swimcloud, and USA Swimming 2026–2027 National Time Standards.
          </p>
        </div>
      </div>
    </body>
    </html>
    """


# ---------------------------------------------------------------------------
# Email Delivery
# ---------------------------------------------------------------------------
def send_email(html_body: str) -> None:
    smtp_host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_user = os.environ["SMTP_USER"]
    smtp_pass = os.environ["SMTP_PASS"]
    recipient = os.environ["REPORT_RECIPIENT"]

    msg = MIMEMultipart("alternative")
    date_label = datetime.now(timezone.utc).strftime("%b %d")
    msg["Subject"] = f"Weekly Swim Report: {SWIMMER_NAME} ({date_label})"
    msg["From"] = smtp_user
    msg["To"] = recipient

    msg.attach(MIMEText("View this report in an HTML-capable email client.", "plain"))
    msg.attach(MIMEText(html_body, "html"))

    with smtplib.SMTP(smtp_host, smtp_port) as server:
        server.starttls()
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

