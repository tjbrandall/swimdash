"""Parser and logic tests. Fixtures are trimmed copies of Swimcloud markup
( December 2026 ) with made-up meet names, so a layout change fails here
instead of silently emptying the dashboard."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import swim_report as sr  # noqa: E402

FIX = Path(__file__).parent / "fixtures"


def test_normalize_event_formats():
    assert sr.normalize_swimcloud_event("100 Breast SCY") == "100 Y Breast"
    assert sr.normalize_swimcloud_event("200 Breast LCM") == "200 L Breast"
    assert sr.normalize_swimcloud_event("200 IM SCY") == "200 Y IM"
    assert sr.normalize_swimcloud_event("100 Y Fly") == "100 Y Fly"
    assert sr.normalize_swimcloud_event("100 Butterfly", "LCM") == "100 L Fly"
    assert sr.normalize_swimcloud_event("Team Rankings") is None


def test_parse_swimcloud_times():
    times = sr.parse_swimcloud_times((FIX / "swimcloud_times.html").read_text())
    assert set(times) == {"50 Y Free", "50 Y Back", "100 Y Breast", "100 L Breast", "200 Y IM"}
    assert times["100 L Breast"]["time"] == "1:04.48"
    assert times["100 L Breast"]["course"] == "LCM"
    assert times["100 Y Breast"]["meet"] == "Example Section Championship"
    assert times["100 Y Breast"]["date"] == "May 8, 2026"
    assert times["100 Y Breast"]["tag"] == "FTR-18U"


def test_parse_swimcloud_profile():
    prof = sr.parse_swimcloud_profile((FIX / "swimcloud_profile.html").read_text())
    assert prof["power_index"] == 21.28
    assert prof["class_rank"] == 302
    assert prof["state_rank"] == 25
    assert prof["class_year"] == 2028
    assert prof["state"] == "CA"


def test_parse_empty_page():
    assert sr.parse_swimcloud_times("<html><body>Just a moment...</body></html>") == {}
    prof = sr.parse_swimcloud_profile("<html></html>")
    assert prof["power_index"] is None and prof["class_rank"] is None


def test_live_times_override_faster_typed_baseline():
    baseline = {"200 Y IM": {"time": "1:54.10"}, "1650 Y Free": {"time": "17:30.00"}}
    prev = {"200 Y IM": {"time": "1:54.10"}}
    live = {"200 Y IM": {"time": "1:58.40", "meet": "Example"}}
    merged = sr.merge_pbs(baseline, live, prev)
    assert merged["200 Y IM"]["time"] == "1:58.40"
    assert merged["1650 Y Free"]["time"] == "17:30.00"  # gap filled from baseline


def test_merge_without_live_keeps_fastest_known():
    merged = sr.merge_pbs({"100 Y Breast": {"time": "56.50"}}, {}, {"100 Y Breast": {"time": "55.92"}})
    assert merged["100 Y Breast"]["time"] == "55.92"


def _changes(**kw):
    base = dict(
        swimmer={"notify_triggers": ["rank", "pi"]},
        current_pbs={}, previous_pbs={}, current_pi=21.0, previous_pi=21.0,
        current_cuts=set(), previous_cuts=set(),
        current_nat_rank=None, previous_nat_rank=None,
        current_lsc_peers={}, previous_lsc_peers={}, primary_event_label="x",
    )
    base.update(kw)
    return sr.detect_swimmer_changes(**base)


def test_rank_alert_needs_a_previous_rank():
    assert _changes(current_nat_rank=302, previous_nat_rank=None) == {}
    assert "rank" in _changes(current_nat_rank=295, previous_nat_rank=302)
    assert _changes(current_nat_rank=301, previous_nat_rank=302) == {}


def test_freshness_label():
    assert sr.freshness_label(True, "2026-12-07T19:30:00+00:00") == "Swimcloud, updated Mon Dec 7, 11:30 AM PT"
    assert "last confirmed never" in sr.freshness_label(False, None)


def test_cloudflare_check_ignores_normal_pages():
    normal = '<html><head><title>Swimmer | Swimcloud</title></head><body><script src="/cdn-cgi/challenge-platform/scripts/jsd/main.js"></script></body></html>'
    challenge = '<html><head><title>Just a moment...</title></head><body>Performing security verification</body></html>'
    assert not sr.is_cloudflare_blocked(normal)
    assert sr.is_cloudflare_blocked(challenge)


def test_parse_scoremeup_swimmer():
    times = sr.parse_scoremeup_swimmer((FIX / "scoremeup_swimmer.html").read_text())
    assert set(times) == {"50 Y Free", "100 Y Breast", "500 Y Free", "200 L IM"}
    br = times["100 Y Breast"]
    assert br["time"] == "56.02" and br["date"] == "12/10/2025" and br["source"] == "scoremeup"
    assert br["ranks"] == {"team": 1, "lsc": 2, "zone": 9, "usa": 20}
    assert times["500 Y Free"]["ranks"]["usa"] is None  # "1,000+"
    assert times["200 L IM"]["course"] == "LCM"


def test_fastest_pbs_keeps_high_school_time_missing_from_scoremeup():
    merged = sr.fastest_pbs({"100 Y Breast": {"time": "55.92"}}, {}, {"100 Y Breast": {"time": "56.02", "source": "scoremeup"}})
    assert merged["100 Y Breast"]["time"] == "55.92"
    merged = sr.fastest_pbs({"100 Y Breast": {"time": "55.92"}}, {}, {"100 Y Breast": {"time": "55.50", "source": "scoremeup"}})
    assert merged["100 Y Breast"]["time"] == "55.50"


def test_scoremeup_slug():
    assert sr.scoremeup_slug_for({"name": "Jane Q. Doe"}) == "jane-q-doe"
    assert sr.scoremeup_slug_for({"name": "x", "scoremeup_slug": "jane-doe-1"}) == "jane-doe-1"


def test_parse_pacswim_results_index():
    meets = sr.parse_pacswim_results_index((FIX / "pacswim_index.html").read_text(), 2026)
    assert meets == [{
        "url": "https://www.pacswim.org/userfiles/meets/documents/1/example-senior-08nov2026-wodob.zip",
        "meet": "Example Senior SCY Meet (host: EXA)",
        "end_date": "2026-11-08",
    }]


def test_parse_sdif_swims_uses_prelim_and_final_not_seed():
    text = (FIX / "pacswim_meet.cl2").read_text()
    swims = sr.parse_sdif_swims(text, "Swimmer", "Test")
    assert swims == [
        {"event": "100 Y Breast", "time": "57.10", "date": "2026-11-08", "meet": "Test Valley Winter Invite", "round": "P", "age": 16, "splits": [27.0, 57.1]},
        {"event": "100 Y Breast", "time": "56.80", "date": "2026-11-08", "meet": "Test Valley Winter Invite", "round": "F", "age": 16, "splits": [26.7, 56.8]},
        {"event": "200 Y IM", "time": "2:03.40", "date": "2026-11-07", "meet": "Test Valley Winter Invite", "round": "F", "age": 16},
    ]


def test_read_results_zip_and_best_times():
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("meet.hy3", "ignored")
        zf.writestr("meet.cl2", (FIX / "pacswim_meet.cl2").read_bytes())
    text = sr.read_results_zip(buf.getvalue())
    cache = {"seen": {"u": {"meet": "M", "end_date": "2026-11-08", "swims": sr.parse_sdif_swims(text, "Swimmer", "Test")}}}
    best = sr.pacswim_best_times(cache)
    assert best["100 Y Breast"]["time"] == "56.80"
    assert best["100 Y Breast"]["source"] == "pacswim"
    assert best["200 Y IM"]["course"] == "SCY"
    assert sr.pacswim_recent_meets(cache) == ["M (2026-11-08)"]


def test_pi_goal_hint_is_not_inverted():
    goal, hint = sr.resolve_pi_goal({}, 20.97)
    assert 18.60 <= goal < 20.97
    assert "Beat" not in hint
    goal, hint = sr.resolve_pi_goal({"pi_goal": 18.6}, 20.97)
    assert goal == 18.6 and "to go" in hint


def test_progress_series_and_chart():
    cache = {"seen": {
        "a": {"swims": [
            {"event": "100 Y Breast", "time": "57.10", "date": "2026-11-08", "meet": "A"},
            {"event": "100 Y Breast", "time": "56.80", "date": "2026-11-08", "meet": "A"},
        ]},
        "b": {"swims": [{"event": "100 Y Breast", "time": "57.50", "date": "2026-10-01", "meet": "B & C"}]},
        "c": {"swims": [{"event": "100 L Breast", "time": "1:05.00", "date": "2026-07-01", "meet": "C"}]},
    }}
    series = sr.progress_series(cache)
    assert [s["time"] for s in series["100 Y Breast"]] == ["57.50", "56.80"]
    html = sr.render_progress_section(series, "Test")
    assert "100 Y Breast" in html and "100 L Breast" not in html  # one swim is not a chart
    assert "B &amp; C" in html and "Best 56.80" in html
    assert sr.render_progress_section({}, "Test") == ""


def test_countdown_and_latest_meet():
    assert [sr.countdown_text(d) for d in (-1, 0, 1, 5, 30)] == ["Under way", "Today", "Tomorrow", "In 5 days", "In 4 weeks"]
    cache = {"seen": {
        "a": {"meet": "Old", "end_date": "2026-10-01", "swims": [{"event": "100 Y Breast", "time": "58.00", "date": "2026-10-01", "meet": "Old"}]},
        "b": {"meet": "New", "end_date": "2026-11-08", "swims": [
            {"event": "100 Y Breast", "time": "57.10", "date": "2026-11-08", "meet": "New"},
            {"event": "100 Y Breast", "time": "56.80", "date": "2026-11-08", "meet": "New"},
        ]},
    }}
    html = sr.latest_meet_html(cache, {"100 Y Breast": {"time": "56.90"}})
    assert "New (Nov 08)" in html and "56.80" in html and "BEST TIME" in html and "57.10" not in html
    assert sr.latest_meet_html({"seen": {}}, {}) == ""


def test_coaching_insights_use_the_data():
    from datetime import date
    def br(t, d, rnd, first):
        return {"event": "100 Y Breast", "time": t, "date": d, "meet": "M" + d, "round": rnd, "splits": [first, float(t)]}
    swims = [
        br("59.00", "2025-06-01", "F", 28.0), br("58.50", "2025-10-01", "F", 27.8),
        br("57.10", "2026-11-08", "P", 27.0), br("56.80", "2026-11-08", "F", 26.7),
        br("57.40", "2026-05-01", "P", 27.2), br("57.00", "2026-05-01", "F", 27.0),
        {"event": "100 Y Free", "time": "52.00", "date": "2025-06-01", "meet": "A", "round": "F"},
        {"event": "100 Y Free", "time": "51.00", "date": "2026-01-01", "meet": "B", "round": "F"},
        {"event": "100 Y Free", "time": "50.00", "date": "2026-11-07", "meet": "C", "round": "P"},
        {"event": "100 Y Free", "time": "49.50", "date": "2026-11-07", "meet": "C", "round": "F"},
    ]
    pbs = {"100 Y Breast": {"time": "55.92"}, "200 Y Breast": {"time": "2:05.48"}, "100 Y Free": {"time": "48.79"}}
    window = [
        {"is_self": False, "time_sec": 55.71, "display_rank": "#14"},
        {"is_self": True, "time_sec": 55.92, "display_rank": "#20"},
    ]
    cards = sr.coaching_insights("Test", pbs, swims, window, "100 Y Breast", "M", date(2026, 12, 7))
    by = {c["label"]: c for c in cards}
    assert by["Where his 100 Breast is won"]["stat"] == "26.70 / 30.10"   # splits of the fastest swim
    assert "a faster first 50" in by["Where his 100 Breast is won"]["text"]
    assert by["Prelims to finals"]["stat"] == "Faster 3 of 3"
    assert "from #20" in by["National rank, 100 Breast"]["text"]
    assert by["200 vs 100"]["stat"] == "2.24x"
    assert by["Fastest-improving event"]["stat"].startswith("100 Free")
    assert "Best-time rate, last 12 months" in by
    html = sr.render_coach_cards(cards)
    assert html.count("coach-card'") == len(cards)


def test_event_outlook_taper_and_pace():
    from datetime import date
    swims = [
        {"event": "100 Y Breast", "time": "59.00", "date": "2025-11-01", "meet": "Fall Open"},
        {"event": "100 Y Breast", "time": "58.00", "date": "2025-12-01", "meet": "Winter Open"},
        {"event": "100 Y Breast", "time": "57.00", "date": "2026-03-01", "meet": "Far Western Championships"},
        {"event": "100 Y Breast", "time": "60.00", "date": "2026-02-01", "meet": "Dual Meet"},
        {"event": "100 Y Breast", "time": "57.50", "date": "2026-11-15", "meet": "Senior Open"},
    ]
    std = {"100 Y Breast": {"Winter Juniors (SCY)": "55.49", "Futures (SCY)": "57.99"}}
    rows = sr.event_outlook({"100 Y Breast": {"time": "56.00"}}, swims, std, date(2026, 12, 7))
    r = rows[0]
    assert round(r["taper_pct"], 4) == round(58.00 / 57.00 - 1, 4)  # vs fastest unrested in prior 90 days
    assert r["unrested_change"] == 57.50 - 58.00                     # this Nov/Dec vs last Nov/Dec
    assert r["gain"] == 58.00 - 56.00                                 # best a year ago vs best now
    assert r["next_cut"] == (55.49, "Winter Juniors (SCY)")
    assert r["cut_when"] == "Mar 2027"                                # 0.51s at 2.00s a year
    html = sr.render_outlook(rows)
    assert "Outlook by event" in html and "-2.00s" in html


COLLEGE_TEXT = """Event 3  Women 100 Yard Breaststroke
Example State University-MA 191 Doe, Jane 1:01.00 9NT
Event 8  Men 100 Yard Breaststroke
Example State University-MA 205 Fast, Adam Q 55.10 2NT
Example State University SRSlow, Ben 56.40 q  56.1230
Example St-MA 186 2:05.18Other, Carl
Rival University-MA 194 Fast, Zed 50.00 9NT
Event 9  Men 200 Yard Breaststroke
Example State University FRFast, Adam Q 2:00.50  2:01.7116
Event 10  Men 200 Yard Medley Relay
Example State University-MA 205 Fast, Adam 1:30.00 2NT
"""

ROSTER_TEXT = """DOWNLOAD
ADAM FAST
BREAST/IM
6′0″
Freshman
Somewhere, Ca.
BEN SLOW
BREAST/FLY
6′2″
Senior
Elsewhere, Pa.
CARL OTHER
FREE
6′1″
Sophomore
Town, Va.
COACHING STAFF
"""


def test_college_results_and_depth_chart():
    from datetime import date
    aliases = ("Example State University", "Example St")
    res = sr.parse_college_results(COLLEGE_TEXT, aliases)
    assert ("Fast", "Adam", "100 Y Breast", "55.10") in [(r["last"], r["first"], r["event"], r["time"]) for r in res]
    assert ("Slow", "Ben", "100 Y Breast", "56.40") in [(r["last"], r["first"], r["event"], r["time"]) for r in res]
    assert ("Other", "Carl", "100 Y Breast", "2:05.18") in [(r["last"], r["first"], r["event"], r["time"]) for r in res]
    assert not any(r["last"] == "Doe" or r["last"] == "Fast" and r["first"] == "Zed" for r in res)  # women, other school
    assert not any(r["time"] == "1:30.00" for r in res)  # relay
    roster = sr.parse_roster_text(ROSTER_TEXT)
    assert [p["name"] for p in roster] == ["Adam Fast", "Ben Slow", "Carl Other"]
    cache = {"roster": roster, "files": {"x": res}}
    me = {"name": "Test Swimmer", "grad_year": 2028}
    rows, gone, ev1, ev2 = sr.college_depth_rows(cache, "Breast", me, {"100 Y Breast": {"time": "55.92"}}, date(2026, 12, 7))
    assert gone == ["Ben Slow"]
    assert [(r["name"], r["class"], r["t1"], r["t2"]) for r in rows] == [
        ("Adam Fast", "Junior", 55.10, 120.50),
        ("Test Swimmer", "Freshman", 55.92, None),
    ]
    html = sr.render_college_depth("Example State", cache, "Breast", me, {"100 Y Breast": {"time": "55.92"}}, date(2026, 12, 7))
    assert "Where Test Fits in Fall 2028" in html and "Leaving before then: Ben Slow" in html


ARTICLE_TEXT = """Alex Sample has verbally committed to Example State for fall 2028, joining the Class of 2032.
Alex Sample swims for Made Up Aquatics. Sample is a breaststroker.
Top SCY times:
100 breast – 55.40
200 breast – 2:01.20
200 IM – 1:52.00
LCM:
100 breast – 1:05.00
"""

EURO_TEXT = """Erik Testman will join Example State in fall 2028. Testman trains in Europe.
200 IM: 2:05.80 LCM / 2:06.90 SCM (1:50.45 SCY)
1500 free: 15:56.45 LCM / 15:28.98 SCM (15:23.43 SCY)
"""


def test_incoming_class_articles():
    from datetime import date
    t1 = "Sectionals Finalist Alex Sample Verbals To Example State’s Class Of 2032"
    t2 = "Example State Earns 2028 Verbal Pledge From Distance Ace Erik Testman"
    assert sr.is_commit_article(t1, ARTICLE_TEXT, "Example State", 2028, "M")
    assert sr.is_commit_article(t2, EURO_TEXT, "Example State", 2028, "M")
    assert not sr.is_commit_article("Breaststroker Jane Roe Pledges 2028 Verbal to Example State",
                                    "Jane Roe will join in fall 2028. She swims for her club.", "Example State", 2028, "M")
    assert not sr.is_commit_article("Example State Lands Verbal From Bo Old", "Bo Old joins for fall 2027.", "Example State", 2028, "M")
    assert sr.extract_recruit_name(t1, ARTICLE_TEXT) == "Alex Sample"
    assert sr.extract_recruit_name(t2, EURO_TEXT) == "Erik Testman"
    assert sr.parse_article_times(ARTICLE_TEXT) == {"100 Y Breast": "55.40", "200 Y Breast": "2:01.20", "200 Y IM": "1:52.00"}
    assert sr.parse_article_times(EURO_TEXT) == {"200 Y IM": "1:50.45", "1650 Y Free": "15:23.43"}
    assert sr.scoremeup_matches_article({"100 Y Breast": {"time": "55.10"}}, {"100 Y Breast": "55.40"})
    assert not sr.scoremeup_matches_article({"100 Y Breast": {"time": "59.90"}}, {"100 Y Breast": "55.40"})

    cache = {"commits": {
        "alex sample": {"name": "Alex Sample", "announced": "2026-09-07", "article_times": sr.parse_article_times(ARTICLE_TEXT),
                        "articles": [{"title": t1, "link": "https://example.com/a", "date": "2026-09-07", "source": "swimswam"}]},
    }}
    me = {"name": "Test Swimmer", "grad_year": 2028, "gender": "M"}
    pbs = {"100 Y Breast": {"time": "55.92"}, "200 Y Breast": {"time": "2:02.00"}, "100 L Breast": {"time": "1:04.00"}}
    rows = sr.incoming_class_rows(cache, me, pbs)
    assert [r["name"] for r in rows] == ["Alex Sample", "Test Swimmer"]
    html = sr.render_incoming_class("Example State", cache, me, pbs, "Breast")
    assert "Class of 2032" in html and "ranks #2 of 2" in html and "Breaststroke classmates: Alex Sample" in html
    depth, _, _, _ = sr.college_depth_rows(cache, "Breast", me, pbs, date(2026, 12, 7))
    assert [r["name"] for r in depth] == ["Alex Sample", "Test Swimmer"]


def test_news_relevance_filters_random_stories():
    me = {"name": "Test Swimmer", "college_commit": "Penn State", "club": "Made Up Aquatics", "grad_year": 2028}
    rel = lambda t, s="": sr.news_relevance({"title": t, "summary": s}, me, ["Alex Sample"])
    assert rel("Nittany Lions Sweep Army In Dual Meet") == "Penn State"
    assert rel("Penn State’s Class Of 2032 Adds IMer") == "Penn State"
    assert rel("Alex Sample Breaks Meet Record") == "Classmate"
    assert rel("Big Ten Swimmers Of The Week") == "Big Ten"
    assert rel("World Record In 100 Breaststroke") == "Breaststroke"
    assert rel("Made Up Aquatics Wins Winter Champs") == "Club"
    assert rel("LA 2028 Venue Announced") == ""
    assert rel("Texas Beats Florida In Dual Meet") == ""


def test_scoremeup_retries_a_timeout(monkeypatch):
    calls = []

    def fake_once(page, slug):
        calls.append(slug)
        if len(calls) == 1:
            return {"ok": False, "times": {}, "error": "TimeoutError: Page.goto: Timeout 30000ms exceeded."}
        return {"ok": True, "times": {"100 Y Breast": {"time": "55.92"}}, "error": ""}

    class Page:
        def wait_for_timeout(self, ms):
            pass

    monkeypatch.setattr(sr, "_fetch_scoremeup_once", fake_once)
    assert sr.fetch_scoremeup_swimmer(Page(), "x")["ok"] and len(calls) == 2
    calls.clear()
    monkeypatch.setattr(sr, "_fetch_scoremeup_once", lambda p, s: calls.append(s) or {"ok": False, "times": {}, "error": "blocked"})
    assert not sr.fetch_scoremeup_swimmer(Page(), "x")["ok"] and len(calls) == 1   # only timeouts are retried


def test_projection_heatmap_rivals_recap():
    from datetime import date
    fast, slow = sr.project_time(55.92, 1.73, 1.68)
    assert 52.5 < fast < slow < 55.92
    assert sr.project_time(55.92, 0.0, 1.68) is None

    hm = sr.render_standards_heatmap(
        {"100 Y Breast": {"time": "55.92"}, "500 Y Free": {"time": "5:29.64"}},
        {"100 Y Breast": {"A": "1:09.59", "AAAA": "1:00.89"}, "500 Y Free": {"A": "4:30.00"}},
        {"100 Y Breast": {"Winter Juniors (SCY)": "55.49"}},
        "Test",
    )
    assert "100 Breast" in hm and "500 Free" not in hm and "hm-near" in hm and "Win Jr" in hm and "Trials" not in hm

    moves = sr.rival_moves(55.92, "USA", {"A": "55.71", "B": "58.00", "C": "56.10"}, {"A": "55.95", "B": "58.50", "C": "56.10"}, date(2026, 12, 7))
    assert [(m["name"], m["passed"]) for m in moves] == [("A", True)]   # B is too far away, C didn't change
    hist = {}
    sr.update_rival_log(hist, moves, date(2026, 12, 7))
    sr.update_rival_log(hist, moves, date(2026, 12, 8))                 # same move isn't logged twice
    assert len(hist["rival_log"]) == 1
    assert "PASSED TEST" in sr.render_rival_moves(hist["rival_log"], "Test", "100 Y Breast")

    cache = {"seen": {
        "old": {"meet": "Old", "end_date": "2026-10-01", "swims": [{"event": "100 Y Breast", "time": "56.10", "date": "2026-10-01"}]},
        "new": {"meet": "New", "end_date": "2026-11-08", "swims": [
            {"event": "100 Y Breast", "time": "55.70", "date": "2026-11-08", "round": "P"},
            {"event": "100 Y Breast", "time": "55.40", "date": "2026-11-08", "round": "F"},
        ]},
    }}
    recap = sr.meet_recap(cache, {"100 Y Breast": {"Winter Juniors (SCY)": "55.49"}}, {})
    text = " ".join(recap["bullets"])
    assert "1 best time: 100 Breast 55.40 (-0.70s)" in text and "Winter Juniors in the 100 Breast" in text and "1 of 1" in text


def test_weekly_digest_content():
    from datetime import date
    swimmer = {"name": "Test Swimmer", "gender": "M", "age_group": "15-16", "college_commit": "Example State", "grad_year": 2028}
    pbs = {"100 Y Breast": {"time": "55.92"}, "50 Y Fly": {"time": "24.24"}}
    swims = [{"event": "50 Y Fly", "time": "24.24", "date": "2026-11-08", "meet": "M"}]
    runs = [{"timestamp": "2026-11-01T00:00:00", "power_index": 21.50}]
    cache = {"commits": {"a": {"name": "Alex Sample", "announced": "2026-11-05"}}}
    subj, plain, html = sr.build_weekly_digest(
        swimmer, "https://example.com", 21.28, pbs, runs, date(2026, 11, 10),
        official_swims=swims, college_cache=cache, news_items=[{"title": "Example State Wins", "date": "Nov 08"}],
        rival_log=[{"date": "2026-11-07", "scope": "USA", "name": "Rival One", "old": "56.00", "new": "55.80", "passed": True}],
    )
    assert subj.startswith("Test's week: 1 best time, 0.43s from Winter Juniors")
    assert "50 Fly 24.24 ( best time )" in plain and "-0.22, lower is better" in plain
    assert "passing Test" in plain and "New Class of 2032 commitment: Alex Sample" in plain and "Example State Wins" in plain
    assert "Winter Juniors, 100 Breast: 0.43s to go" in plain and "<ul" in html


def test_other_lsc_results_are_read_once():
    import io
    import zipfile

    cl2 = (FIX / "pacswim_meet.cl2").read_bytes()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("results.cl2", cl2)
    blob = buf.getvalue()

    class Resp:
        ok = True
        def body(self):
            return blob

    class Req:
        calls = 0
        def get(self, url, timeout=0):
            Req.calls += 1
            return Resp()

    class Page:
        request = Req()
        def goto(self, *a, **k):
            pass
        def wait_for_timeout(self, ms):
            pass
        def eval_on_selector_all(self, sel, js):
            return [["https://example.com/meet1.zip", "Summer Sanders  Jun 12-14"]]

    swimmer = {"name": "Test Swimmer"}
    cache = {}
    sr.fetch_other_lsc_swims(Page(), swimmer, cache)
    sr.fetch_other_lsc_swims(Page(), swimmer, cache)
    assert Req.calls == len(sr.OTHER_LSC_RESULT_PAGES)       # second run reads nothing new
    meet = cache["seen"]["https://example.com/meet1.zip"]
    assert meet["sdif"] and meet["meet"].startswith("Summer Sanders Jun 12-14")
    assert len(meet["swims"]) == 3 and meet["end_date"] == "2026-11-08"


def test_season_summary_counts_best_times_per_season():
    from datetime import date
    swims = [
        {"event": "100 Y Breast", "time": "1:02.00", "date": "2024-10-05", "meet": "A"},
        {"event": "100 Y Breast", "time": "1:01.00", "date": "2025-03-01", "meet": "B"},
        {"event": "100 Y Breast", "time": "59.90", "date": "2025-10-04", "meet": "C"},
        {"event": "100 Y Breast", "time": "1:00.50", "date": "2025-11-01", "meet": "D"},
        {"event": "200 Y Breast", "time": "2:10.00", "date": "2025-11-01", "meet": "D"},
    ]
    rows = sr.season_summary(swims, "M", date(2026, 12, 8))
    assert [r["season"] for r in rows] == ["2025-26", "2024-25"]
    assert rows[1]["best_times"] is None  # nothing earlier to compare with
    assert rows[0]["best_times"] == 1 and rows[0]["swims"] == 3 and rows[0]["meets"] == 2
    assert rows[0]["change"] < 0  # faster season, lower score
    assert sr.season_label("2026-08-31") == "2025-26"
    assert "Season by season" in sr.render_season_history(rows)


def test_birthday_window_and_bests_by_age():
    from datetime import date
    swims = [
        {"event": "100 Y Breast", "time": "1:05.00", "date": "2023-03-01", "age": 13},
        {"event": "100 Y Breast", "time": "1:01.00", "date": "2024-03-01", "age": 14},
        {"event": "100 Y Breast", "time": "1:02.00", "date": "2024-07-01", "age": 15},
        {"event": "100 Y Breast", "time": "58.00", "date": "2025-02-01"},
    ]
    w = sr.birthday_window(swims)
    assert w[0] <= date(2009, 6, 1) <= w[1]  # 14 on 2024-03-01, 15 by 2024-07-01
    by_age = sr.bests_by_age(swims, w, ["100 Y Breast"])
    assert by_age["100 Y Breast"] == {13: 65.0, 14: 61.0, 15: 58.0}
    html = sr.render_age_table(by_age, "James", 15, "100 Y Breast")
    assert "Age 15" in html and "-3.00s" in html


def test_race_day_plan_uses_full_and_bonus_cuts():
    from datetime import date
    meet = {"id": "winter_jr_2026", "name": "WJ", "date": date(2026, 12, 9), "end_date": date(2026, 12, 12), "location": "Austin"}
    std = {
        "100 Y Breast": {"Winter Juniors (SCY)": "55.49", "Winter Juniors Bonus (SCY)": "57.99"},
        "100 L Breast": {"Winter Juniors (LCM)": "1:05.89"},
        "200 Y Breast": {"Winter Juniors (SCY)": "2:01.59", "Winter Juniors Bonus (SCY)": "2:07.99"},
        "200 Y Fly": {"Winter Juniors (SCY)": "1:48.00"},
    }
    pbs = {"100 Y Breast": {"time": "55.92"}, "100 L Breast": {"time": "1:04.48"},
           "200 Y Breast": {"time": "2:05.48"}, "200 Y Fly": {"time": "2:13.48"}}
    plan = sr.race_day_plan(meet, pbs, [], std, [], date(2026, 12, 8))
    assert [(r["event"], r["bonus"]) for r in plan] == [("100 Y Breast", False), ("200 Y Breast", True)]
    assert plan[0]["how"] == "LCM cut 1:05.89" and plan[0]["next"] == (55.49, "Winter Juniors (SCY)")
    assert "tomorrow" in sr.render_race_day_plan(meet, plan, "James", date(2026, 12, 8))
