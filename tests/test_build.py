"""Offline tests using trimmed copies of real API responses (captured 2026-11-30)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_feeds as b  # noqa: E402

ESPN_MIA = {
    "season": {"year": 2026}, "team": {"id": "15"},
    "events": [
        {"id": "401872928", "date": "2026-09-13T20:25Z", "name": "Miami Dolphins at Las Vegas Raiders",
         "timeValid": True,
         "competitions": [{"neutralSite": False,
                           "venue": {"fullName": "Allegiant Stadium", "address": {"city": "Las Vegas", "state": "NV"}},
                           "competitors": [
                               {"id": "13", "homeAway": "home", "winner": True,
                                "team": {"id": "13", "shortDisplayName": "Raiders"}, "score": {"displayValue": "27"}},
                               {"id": "15", "homeAway": "away", "winner": False,
                                "team": {"id": "15", "shortDisplayName": "Dolphins"}, "score": {"displayValue": "13"}}],
                           "notes": [], "broadcasts": [{"media": {"shortName": "Fox"}}],
                           "status": {"type": {"name": "STATUS_FINAL", "state": "post", "completed": True}}}],
         "links": [{"rel": ["summary", "desktop", "event"], "href": "https://www.espn.com/nfl/game/_/gameId/401872928/dolphins-raiders"}]},
        {"id": "401873103", "date": "2026-12-06T21:05Z", "name": "Miami Dolphins at Denver Broncos",
         "timeValid": True,
         "competitions": [{"neutralSite": False,
                           "venue": {"fullName": "Empower Field at Mile High", "address": {"city": "Denver", "state": "CO"}},
                           "competitors": [
                               {"id": "7", "homeAway": "home", "team": {"id": "7", "shortDisplayName": "Broncos"}},
                               {"id": "15", "homeAway": "away", "team": {"id": "15", "shortDisplayName": "Dolphins"}}],
                           "notes": [], "broadcasts": [{"media": {"shortName": "Fox"}}],
                           "status": {"type": {"name": "STATUS_SCHEDULED", "state": "pre", "completed": False}}}],
         "links": []},
        {"id": "401873180", "date": "2027-01-10T05:00Z", "name": "Miami Dolphins at New England Patriots",
         "timeValid": False,
         "competitions": [{"timeValid": False, "neutralSite": False,
                           "venue": {"fullName": "Gillette Stadium", "address": {"city": "Foxborough", "state": "MA"}},
                           "competitors": [
                               {"id": "17", "homeAway": "home", "team": {"id": "17", "shortDisplayName": "Patriots"}},
                               {"id": "15", "homeAway": "away", "team": {"id": "15", "shortDisplayName": "Dolphins"}}],
                           "notes": [{"headline": "Flex Game: 1/9 or 1/10"}], "broadcasts": [],
                           "status": {"type": {"name": "STATUS_SCHEDULED", "state": "pre", "completed": False}}}],
         "links": []},
    ]}

PURDUE = {"data": [
    {"id": 17359, "promo_title": "NCAA Tournament Third Round", "location": "Columbus, Ohio",
     "opponent_name": "Ohio St.", "neutral_event": False, "neutral_event_preposition": "vs",
     "datetime": "2026-11-30T23:00:00.000000Z", "is_all_day": False, "tba": None,
     "venue_type": "away", "venue": "Jesse Owens Memorial Stadium", "is_exhibition": False,
     "status": "as_scheduled", "box_score_url": "https://purduesports.com/boxscore/17359"}]}

NASCAR = [
    {"race_id": 5697, "race_name": "Wheatley Vodka Clash", "race_type_id": 2,
     "track_name": "Daytona International Speedway", "date_scheduled": "2027-02-13T00:00:00",
     "race_date": "2027-02-13T00:00:00", "scheduled_distance": 1, "scheduled_laps": 1,
     "radio_broadcaster": "MRN", "television_broadcaster": ""},
    {"race_id": 5000, "race_name": "DAYTONA 500", "race_type_id": 1,
     "track_name": "Daytona International Speedway", "date_scheduled": "2026-02-15T13:30:00",
     "race_date": "2026-02-15T14:30:00", "scheduled_distance": 500, "scheduled_laps": 200,
     "radio_broadcaster": "MRN", "television_broadcaster": "FOX"}]

INDY = """<div class="event-card event-card-small event-card-completed"> <div class="event-card-header-date">May 24</div>
<div class="event-card-header-time">10:00 AM ET</div> <div class="event-card-header-network"> <img src="x" alt="Fox" /> <img src="y" alt="FOX One Logo" /> </div>
</div> <a href="/Schedule/2026/Indianapolis-500" class="event-card-link"> <h3 class="event-card-title">110th Running of the Indianapolis 500</h3>
<div class="event-card-track-name">Indianapolis Motor Speedway</div> <div class="event-card-track-location">Indianapolis, Indiana</div></a>
<div class="event-card-bottom-container">
<div class="event-card event-card-small event-card-upcoming"> <div class="event-card-header-date">Mar 7</div>
<div class="event-card-header-time">TBD</div> <a href="/Schedule/2027/St-Petersburg" class="event-card-link"><h3 class="event-card-title">Streets of St. Petersburg</h3></a>
<div class="event-card-bottom-container">
<div class="event-card event-card-small event-card-completed"> <div class="event-card-header-date">Mar 29</div>
<div class="event-card-header-time">1:00 PM ET</div> <a href="/Schedule/2026/Barber" class="event-card-link"> <h3 class="event-card-title">Children&#39;s of Alabama Indy Grand Prix</h3></a>
<div class="event-card-bottom-container">"""


def fake_fetch(url, as_json=True):
    if "site.api.espn.com" in url:
        return ESPN_MIA if "seasontype" not in url and "season=" not in url else {"events": []}
    if "purduesports" in url:
        return PURDUE if "upcoming" in url else {"data": []}
    if "nascar" in url:
        return NASCAR if "/2026/" in url else []
    if "indycar" in url:
        return INDY if "2026" in url else ""
    raise AssertionError(url)


def test_all(tmp_path=None):
    b.fetch = fake_fetch
    cfg = {f["slug"]: f for f in json.loads((b.ROOT / "feeds.json").read_text())["feeds"]}

    ev = {e["uid"].split("@")[0]: e for e in b.espn_events(cfg["miami-dolphins"])}
    assert ev["espn-401872928"]["summary"] == "Dolphins @ Raiders (L 13-27)", ev["espn-401872928"]["summary"]
    assert ev["espn-401873103"]["summary"] == "Dolphins @ Broncos (Fox)", ev["espn-401873103"]["summary"]
    tbd = ev["espn-401873180"]
    assert tbd["all_day"] and str(tbd["start"]) == "2027-01-10", tbd
    assert "Flex Game" in tbd["description"]

    p = b.purdue_events(cfg["purdue-womens-soccer"])
    assert p[0]["summary"] == "Purdue WSOC @ Ohio St.", p[0]["summary"]

    n = {e["uid"].split("@")[0]: e for e in b.nascar_events(cfg["nascar-cup"])}
    d500 = n["nascar-5000"]
    assert not d500["all_day"] and b.utc(d500["start"]) == "20260215T193000Z", d500
    assert n["nascar-5697"]["all_day"]
    assert "(non-points)" in n["nascar-5697"]["summary"]

    races = b.parse_indycar(INDY, 2026)
    assert [r["summary"] for r in races] == ["110th Running of the Indianapolis 500",
                                            "Children's of Alabama Indy Grand Prix"], races
    assert b.utc(races[0]["start"]) == "20260524T140000Z"
    assert "TV: Fox, FOX One" in races[0]["description"], races[0]["description"]

    ics = b.to_ics(cfg["miami-dolphins"], list(ev.values()), "20261130T000000Z")
    assert ics.count("BEGIN:VEVENT") == 3
    assert ics.count("TRIGGER:-PT60M") == 2  # not on the TBD all-day game
    assert "DTSTART;VALUE=DATE:20270110" in ics
    assert all(len(l.encode()) <= 75 for l in ics.split("\r\n"))
    print(ics[:900])
    print("ALL TESTS PASSED")


if __name__ == "__main__":
    test_all()
