#!/usr/bin/env python3
"""Build iCalendar (.ics) feeds for the teams and series in feeds.json.

Runs daily from GitHub Actions. Standard library only.
If a source fails or comes back empty, the previous .ics file is kept,
so one bad fetch never wipes a calendar.
"""
import hashlib
import html
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "docs"
EASTERN = ZoneInfo("America/New_York")
UA = "Mozilla/5.0 (sports-calendars; +https://github.com/KPMonkey/sports-calendars)"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/"


# ---------------------------------------------------------------- helpers

def fetch(url, as_json=True):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read().decode("utf-8", "replace")
    return json.loads(body) if as_json else body


def make_event(uid, summary, start, *, hours=3.0, all_day=False, location="",
               description="", url="", cancelled=False):
    """start: aware datetime, or a date when all_day."""
    return {
        "uid": uid, "summary": summary.strip(), "start": start, "hours": hours,
        "all_day": all_day, "location": location.strip(" ,"),
        "description": description.strip(), "url": url, "cancelled": cancelled,
    }


def eastern_date(dt):
    return dt.astimezone(EASTERN).date()


# ---------------------------------------------------------------- ESPN

def _score(c):
    s = c.get("score")
    if isinstance(s, dict):
        return s.get("displayValue")
    return s


def espn_events(feed):
    """Team schedule from ESPN's public site API."""
    path = f"{ESPN}{feed['espn_path']}/teams/{feed['team_id']}/schedule"
    team_id = str(feed["team_id"])
    queries = feed.get("espn_queries", ["", "seasontype=3"])
    raw, season_year = {}, None
    for q in queries:
        q = q.replace("{next}", str((season_year or datetime.now().year) + 1))
        try:
            data = fetch(path + ("?" + q if q else ""))
        except Exception as e:  # one query failing is fine
            print(f"  ! {feed['slug']}: {q or 'default'} failed: {e}")
            continue
        season_year = season_year or (data.get("season") or {}).get("year")
        team_id = str((data.get("team") or {}).get("id") or team_id)  # "mia" -> "15"
        for ev in data.get("events", []):
            raw[ev["id"]] = ev
    # ESPN's team schedule is slow to add tournament games (conference and NCAA
    # brackets), so also scan the league scoreboard day by day around today.
    scan = feed.get("scoreboard_scan")
    if scan:
        board = f"{ESPN}{feed['espn_path']}/scoreboard"
        today = datetime.now(EASTERN).date()
        for off in range(-scan.get("days_back", 7), scan.get("days_ahead", 14) + 1):
            day = today + timedelta(days=off)
            extra = scan.get("params", "")
            try:
                data = fetch(f"{board}?dates={day:%Y%m%d}" + (f"&{extra}" if extra else ""))
            except Exception as e:
                print(f"  ! {feed['slug']}: scoreboard {day} failed: {e}")
                continue
            for ev in data.get("events", []):
                comps = (ev.get("competitions") or [{}])[0].get("competitors", [])
                if any(str(c.get("id") or c.get("team", {}).get("id")) == team_id for c in comps):
                    raw.setdefault(ev["id"], ev)
    if not raw:
        raise RuntimeError("no events from ESPN")

    return [espn_event(ev, feed, team_id) for ev in raw.values()]


def _nets(comp):
    nets = []
    for b in comp.get("broadcasts", []) or []:
        for n in ([(b.get("media") or {}).get("shortName")] if b.get("media")
                  else b.get("names", [])):
            if n and n not in nets:
                nets.append(n)
    return nets


def espn_event(ev, feed, team_id=None, summary=None, comp=None):
    """One ESPN event -> our event. team_id: write titles from that team's side.
    Without team_id the title is 'Away @ Home' (or the given summary)."""
    comp = comp or (ev.get("competitions") or [{}])[0]
    start = datetime.fromisoformat((comp.get("date") or ev["date"]).replace("Z", "+00:00"))
    time_valid = comp.get("timeValid", ev.get("timeValid", True))
    comps = comp.get("competitors", [])
    home = next((c for c in comps if c.get("homeAway") == "home"), None)
    away = next((c for c in comps if c.get("homeAway") == "away"), None)
    us = opp = None
    if team_id:
        for c in comps:
            if str(c.get("id") or c.get("team", {}).get("id")) == team_id:
                us = c
            else:
                opp = c
    name = lambda c: ((c or {}).get("team", {}).get("shortDisplayName")
                      or (c or {}).get("team", {}).get("displayName") or "TBD")
    neutral = comp.get("neutralSite")
    if summary is None:
        if team_id:
            sep = "vs" if neutral or (us or {}).get("homeAway") == "home" else "@"
            summary = f"{feed['prefix']} {sep} {name(opp)}"
        else:
            sep = "vs" if neutral else "@"
            matchup = f"{name(away)} {sep} {name(home)}"
            summary = f"{feed['prefix']}: {matchup}" if feed.get("prefix") else matchup

    status = (comp.get("status") or ev.get("status") or {}).get("type", {})
    state = status.get("name", "")
    cancelled = state in ("STATUS_CANCELED", "STATUS_POSTPONED")
    nets = _nets(comp)
    if state == "STATUS_POSTPONED":
        summary = "POSTPONED: " + summary
    elif state == "STATUS_CANCELED":
        summary = "CANCELED: " + summary
    elif status.get("completed"):
        if us and opp and _score(us) is not None and _score(opp) is not None:
            res = "W" if us.get("winner") else ("L" if opp.get("winner") else "T")
            summary += f" ({res} {_score(us)}-{_score(opp)})"
        elif not team_id and home and away and _score(home) is not None:
            summary += f" ({_score(away)}-{_score(home)})"
    elif nets:
        summary += f" ({' / '.join(nets[:2])})"  # first two networks keep titles short

    venue = comp.get("venue") or ev.get("circuit") or {}
    addr = venue.get("address") or {}
    location = ", ".join(x for x in [venue.get("fullName"), addr.get("city"),
                                     addr.get("state") or addr.get("country")] if x)
    desc = [n.get("headline") for n in comp.get("notes") or [] if n.get("headline")]
    desc.append(ev.get("name", ""))
    if nets:
        desc.append("TV: " + ", ".join(nets))
    if not time_valid:
        desc.append("Start time TBD")
    link = next((l.get("href") for l in ev.get("links", [])
                 if "gamecast" in l.get("rel", []) or "summary" in l.get("rel", [])), "")
    uid = comp.get("id") if comp.get("id") and comp.get("id") != ev.get("id") else ev["id"]
    return make_event(
        f"espn-{uid}@{feed['slug']}", summary,
        start if time_valid else eastern_date(start),
        hours=feed.get("hours", 3), all_day=not time_valid, location=location,
        description="\n".join(desc), url=link, cancelled=cancelled)


def _fill(q):
    now = datetime.now()
    nfl_season = now.year if now.month >= 3 else now.year - 1
    return (q.replace("{year}", str(now.year)).replace("{next}", str(now.year + 1))
             .replace("{season}", str(nfl_season)))


def espn_league_events(feed):
    """League-wide scoreboard (e.g. NFL prime time, NFL playoffs, a competition)."""
    path = f"{ESPN}{feed['espn_path']}/scoreboard"
    queries = []
    for q in feed["queries"]:
        if "{week}" in q:  # expand week ranges, e.g. "seasontype=2&week={week}" with weeks [1,18]
            lo, hi = feed["weeks"]
            queries += [q.replace("{week}", str(w)) for w in range(lo, hi + 1)]
        else:
            queries.append(q)
    raw = {}
    for q in queries:
        try:
            data = fetch(f"{path}?{_fill(q)}")
        except Exception as e:
            print(f"  ! {feed['slug']}: {q} failed: {e}")
            continue
        for ev in data.get("events", []):
            raw[ev["id"]] = ev
    out = []
    for ev in raw.values():
        if any(x.lower() in ev.get("name", "").lower() for x in feed.get("exclude", [])):
            continue
        comp = (ev.get("competitions") or [{}])[0]
        if feed.get("include_note"):  # keep only games whose note matches, e.g. CFP games
            notes = " ".join(n.get("headline") or "" for n in comp.get("notes") or [])
            if feed["include_note"].lower() not in notes.lower():
                continue
        start = datetime.fromisoformat(ev["date"].replace("Z", "+00:00"))
        prefix = feed.get("prefix", "")
        if feed.get("primetime"):
            local = start.astimezone(EASTERN)
            # Every game not on a Sunday (TNF, MNF, Saturdays, Christmas, etc.),
            # plus Sunday night games.
            sunday_day = local.weekday() == 6 and (not ev.get("timeValid", True)
                                                   or local.hour < 19)
            if sunday_day != (feed["primetime"] == "sunday_day"):
                continue
            prefix = ("NFL" if sunday_day else
                      {3: "TNF", 6: "SNF", 0: "MNF"}.get(local.weekday(), "NFL"))
        if feed.get("note_in_title"):
            note = next((n.get("headline") for n in comp.get("notes") or []
                         if n.get("headline")), "")
            prefix = note or prefix
            for a, b in feed.get("note_replace", []):
                prefix = prefix.replace(a, b)
        out.append(espn_event(ev, dict(feed, prefix=prefix), comp=comp))
    if not out and not feed.get("allow_empty"):
        raise RuntimeError("no events from ESPN scoreboard")
    return out


SESSION_NAMES = {"FP1": "Practice 1", "FP2": "Practice 2", "FP3": "Practice 3",
                 "Qual": "Qualifying", "SS": "Sprint Qualifying", "SQ": "Sprint Qualifying",
                 "SR": "Sprint", "Sprint": "Sprint", "Race": "Race"}


def espn_racing_sessions(feed):
    """Every session of every race weekend (F1): practice, qualifying, sprint, race."""
    path = f"{ESPN}{feed['espn_path']}/scoreboard"
    cal = ((fetch(path).get("leagues") or [{}])[0].get("calendar") or [])
    out = []
    for item in cal:
        day = item["startDate"][:10].replace("-", "")
        try:
            data = fetch(f"{path}?dates={day}")
        except Exception as e:
            print(f"  ! {feed['slug']}: {item.get('label')} failed: {e}")
            continue
        for ev in data.get("events", []):
            gp = (ev.get("shortName") or ev.get("name") or item.get("label", "")).strip()
            for comp in ev.get("competitions", []):
                abbr = (comp.get("type") or {}).get("abbreviation", "")
                sess = SESSION_NAMES.get(abbr, abbr or "Session")
                hours = 2 if sess in ("Race",) else 1
                out.append(espn_event(ev, dict(feed, hours=hours),
                                      summary=f"{feed['prefix']} {gp}: {sess}", comp=comp))
    if not out:
        raise RuntimeError("no sessions from ESPN")
    return out


# ---------------------------------------------------------------- Purdue (Sidearm)

def purdue_events(feed):
    base = "https://purduesports.com/website-api/schedule-events"
    sid = feed["sport_id"]
    common = f"filter%5Bschedule.sport_id%5D={sid}&include=opponent&per_page=100"
    raw = {}
    for q in (f"{common}&filter%5Bupcoming%5D=true&sort=datetime",
              f"{common}&filter%5Bpast%5D=true&sort=-datetime"):
        for ev in fetch(f"{base}?{q}").get("data", []):
            raw[ev["id"]] = ev
    if not raw:
        raise RuntimeError("no events from purduesports.com")
    # keep this season + last season only (past query goes back years)
    cutoff = datetime.now(timezone.utc) - timedelta(days=400)
    out = []
    for ev in raw.values():
        start = datetime.fromisoformat(ev["datetime"].replace("Z", "+00:00"))
        if start < cutoff:
            continue
        opp = ev.get("opponent_name") or (ev.get("opponent") or {}).get("name") or "TBD"
        vt = ev.get("venue_type")
        if ev.get("neutral_event") or vt == "neutral":
            sep = ev.get("neutral_event_preposition") or "vs"
        else:
            sep = "@" if vt == "away" else "vs"
        summary = f"{feed['prefix']} {sep} {opp}"
        st = (ev.get("status") or "").lower()
        cancelled = st in ("cancelled", "canceled", "postponed")
        if cancelled:
            summary = f"{st.upper()}: {summary}"
        if ev.get("is_exhibition"):
            summary += " (exh.)"
        tba = bool(ev.get("tba") or ev.get("is_all_day"))
        desc = [x for x in [ev.get("promo_title"), ev.get("tba_text"),
                            "Start time TBA" if tba else ""] if x]
        loc = ", ".join(x for x in [ev.get("venue"), ev.get("location")] if x)
        out.append(make_event(
            f"purdue-{ev['id']}@{feed['slug']}", summary,
            eastern_date(start) if tba else start, hours=feed.get("hours", 2),
            all_day=tba, location=loc, description="\n".join(desc),
            url=ev.get("box_score_url") or "", cancelled=cancelled))
    return out


# ---------------------------------------------------------------- NASCAR

def nascar_events(feed):
    year = datetime.now().year
    out = []
    for y in (year, year + 1):
        try:
            races = fetch(f"https://cf.nascar.com/cacher/{y}/{feed['series_id']}/race_list_basic.json")
        except Exception as e:
            print(f"  ! {feed['slug']}: {y} failed: {e}")
            continue
        for r in races:
            naive = datetime.fromisoformat(r.get("race_date") or r["date_scheduled"])
            all_day = naive.hour == 0 and naive.minute == 0
            start = naive.date() if all_day else naive.replace(tzinfo=EASTERN)
            name = (r.get("race_name") or "").strip()
            track = (r.get("track_name") or "").strip()
            summary = f"{feed['prefix']}: {name}" if name else f"{feed['prefix']}: {track}"
            if r.get("race_type_id") == 2 and "exhibition" not in name.lower():
                summary += " (non-points)"
            if r.get("television_broadcaster") and not r.get("winner_driver_id"):
                summary += f" ({r['television_broadcaster']})"
            desc = [track]
            if r.get("television_broadcaster"):
                desc.append("TV: " + r["television_broadcaster"])
            if r.get("radio_broadcaster"):
                desc.append("Radio: " + r["radio_broadcaster"])
            if r.get("scheduled_laps"):
                desc.append(f"{r['scheduled_laps']} laps / {r.get('scheduled_distance')} mi")
            if all_day:
                desc.append("Start time TBD")
            out.append(make_event(
                f"nascar-{r['race_id']}@{feed['slug']}", summary, start,
                hours=feed.get("hours", 3.5), all_day=all_day, location=track,
                description="\n".join(desc)))
    if not out:
        raise RuntimeError("no races from nascar.com")
    return out


# ---------------------------------------------------------------- IndyCar

CARD_RE = re.compile(r'<div class="event-card event-card-small(.*?)event-card-bottom-container',
                     re.S)


def _text(pattern, s):
    m = re.search(pattern, s, re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""


def parse_indycar(page, year):
    out, seen = [], set()
    for card in CARD_RE.findall(page):
        href = _text(r'href="(/Schedule/\d{4}/[^"]+)"', card)
        if not href or not href.startswith(f"/Schedule/{year}/") or href in seen:
            continue
        seen.add(href)
        day = _text(r'event-card-header-date">(.*?)</div>', card)        # "Mar 13"
        tm = _text(r'event-card-header-time">(.*?)</div>', card)         # "12:00 PM ET" / TBD
        title = _text(r'<h3 class="event-card-title">(.*?)</h3>', card)
        track = _text(r'event-card-track-name">(.*?)</div>', card)
        place = _text(r'event-card-track-location">(.*?)</div>', card)
        nets = re.findall(r'event-card-header-network">(.*?)</div>', card, re.S)
        tv = []
        for alt in re.findall(r'alt="([^"]*)"', nets[0] if nets else ""):
            alt = re.sub(r"\s*Logo$", "", alt).strip()
            if alt and alt not in tv:
                tv.append(alt)
        try:
            d = datetime.strptime(f"{day} {year}", "%b %d %Y").date()
        except ValueError:
            continue
        m = re.match(r"(\d{1,2}:\d{2}\s*[AP]M)\s*(ET|CT|MT|PT)?", tm, re.I)
        tzmap = {"ET": "America/New_York", "CT": "America/Chicago",
                 "MT": "America/Denver", "PT": "America/Los_Angeles"}
        if m:
            t = datetime.strptime(m.group(1).replace(" ", "").upper(), "%I:%M%p").time()
            start = datetime.combine(d, t, ZoneInfo(tzmap.get((m.group(2) or "ET").upper())))
            all_day = False
        else:
            start, all_day = d, True
        name = title.title() if title.isupper() else title
        desc = [x for x in [track, place, ("TV: " + ", ".join(tv)) if tv else "",
                            "Start time TBD" if all_day else ""] if x]
        upcoming = "event-card-completed" not in card[:200]
        title_tv = f" ({' / '.join(tv)})" if tv and upcoming else ""
        out.append({"slug": href, "summary": (name or track) + title_tv, "start": start,
                    "all_day": all_day, "location": ", ".join(x for x in [track, place] if x),
                    "description": "\n".join(desc), "url": "https://www.indycar.com" + href})
    return out


def indycar_events(feed):
    year = datetime.now().year
    out = []
    for y in (year, year + 1):
        try:
            page = fetch(f"https://www.indycar.com/schedule?year={y}", as_json=False)
        except Exception as e:
            print(f"  ! {feed['slug']}: {y} failed: {e}")
            continue
        for r in parse_indycar(page, y):
            out.append(make_event(
                "indycar-" + hashlib.md5(r["slug"].encode()).hexdigest()[:12] + f"@{feed['slug']}",
                f"{feed['prefix']}: {r['summary']}", r["start"], hours=feed.get("hours", 2.5),
                all_day=r["all_day"], location=r["location"],
                description=r["description"], url=r["url"]))
    if not out:
        raise RuntimeError("no races from indycar.com")
    return out


# ---------------------------------------------------------------- Pokémon GO (LeekDuck)

def pogo_events(feed):
    """LeekDuck's event list, via the ScrapedDuck JSON mirror of leekduck.com/events.
    Most Pokémon GO events run on local time, so those are written as floating
    times (e.g. Community Day 2-5 PM wherever you are)."""
    data = fetch("https://raw.githubusercontent.com/bigfoott/ScrapedDuck/data/events.min.json")
    skip = set(feed.get("exclude_types", []))
    out = []
    for e in data:
        if not e.get("start") or e.get("eventType") in skip:
            continue

        def parse(v):
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
            return d if v.endswith("Z") else d.replace(tzinfo=None)

        start = parse(e["start"])
        end = parse(e["end"]) if e.get("end") else start + timedelta(hours=1)
        if (start.tzinfo is None) != (end.tzinfo is None):
            end = end.replace(tzinfo=start.tzinfo)
        heading = e.get("heading") or ""
        name = e.get("name", "").strip()
        words = [w.lower().rstrip("s") for w in re.findall(r"\w+", heading) if len(w) > 3]
        redundant = heading == "Event" or any(w in name.lower() for w in words)
        title = name if redundant else f"{heading}: {name}"
        desc = [heading]
        long_event = (end - start) > timedelta(hours=3)
        if long_event:
            # Long events (raid rotations, multi-day events) would fill the whole
            # calendar grid, so show a 1-hour block at the start and put the real
            # span in the notes.
            fmt = lambda d: d.strftime("%a %b %-d, %-I:%M %p") + (" UTC" if d.tzinfo else "")
            desc.append(f"Runs {fmt(start)} – {fmt(end)}" + ("" if start.tzinfo else " (local time)"))
        desc.append(e.get("link", ""))
        ev = make_event(f"leekduck-{e['eventID']}@{feed['slug']}", f"{feed['prefix']} {title}",
                        start, description="\n".join(desc), url=e.get("link", ""))
        ev["end"] = start + timedelta(hours=1) if long_event else end
        ev["no_alarm"] = long_event  # no 5 AM alarms for all-day raid rotations
        out.append(ev)
    if not out:
        raise RuntimeError("no events from ScrapedDuck")
    return out


SOURCES = {"pogo": pogo_events, "espn": espn_events, "espn_league": espn_league_events,
           "espn_sessions": espn_racing_sessions, "purdue": purdue_events,
           "nascar": nascar_events, "indycar": indycar_events}


# ---------------------------------------------------------------- iCalendar output

def esc(s):
    return (s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n"))


def fold(line):
    b = line.encode("utf-8")
    if len(b) <= 75:
        return line
    parts, cur = [], b""
    for ch in line:
        e = ch.encode("utf-8")
        if len(cur) + len(e) > (75 if not parts else 74):
            parts.append(cur.decode("utf-8"))
            cur = b""
        cur += e
    parts.append(cur.decode("utf-8"))
    return "\r\n ".join(parts)


def utc(dt):
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def to_ics(feed, events, stamp, reminder=60):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0",
             "PRODID:-//KPMonkey//sports-calendars//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", f"X-WR-CALNAME:{esc(feed['name'])}",
             f"X-WR-CALDESC:{esc(feed.get('desc', feed['name']))}",
             "REFRESH-INTERVAL;VALUE=DURATION:PT6H", "X-PUBLISHED-TTL:PT6H"]
    for ev in sorted(events, key=lambda e: (str(e["start"]), e["uid"])):
        lines += ["BEGIN:VEVENT", f"UID:{ev['uid']}", f"DTSTAMP:{stamp}"]
        if ev["all_day"]:
            d = ev["start"]
            lines += [f"DTSTART;VALUE=DATE:{d:%Y%m%d}",
                      f"DTEND;VALUE=DATE:{d + timedelta(days=1):%Y%m%d}",
                      "TRANSP:TRANSPARENT"]
        else:
            end = ev.get("end") or ev["start"] + timedelta(hours=ev["hours"])
            if ev["start"].tzinfo is None:  # "floating" time: local wherever you are
                lines += [f"DTSTART:{ev['start']:%Y%m%dT%H%M%S}", f"DTEND:{end:%Y%m%dT%H%M%S}"]
            else:
                lines += [f"DTSTART:{utc(ev['start'])}", f"DTEND:{utc(end)}"]
        lines.append(f"SUMMARY:{esc(ev['summary'])}")
        if ev["location"]:
            lines.append(f"LOCATION:{esc(ev['location'])}")
        if ev["description"]:
            lines.append(f"DESCRIPTION:{esc(ev['description'])}")
        if ev["url"]:
            lines.append(f"URL:{ev['url']}")
        if ev["cancelled"]:
            lines.append("STATUS:CANCELLED")
        elif reminder and not ev["all_day"] and not ev.get("no_alarm"):
            lines += ["BEGIN:VALARM", "ACTION:DISPLAY",
                      f"DESCRIPTION:{esc(ev['summary'])}",
                      f"TRIGGER:-PT{int(reminder)}M", "END:VALARM"]
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold(l) for l in lines) + "\r\n"


def strip_stamp(text):
    return re.sub(r"DTSTAMP:\d{8}T\d{6}Z\r\n", "", text)


PAGES = "kpmonkey.github.io/sports-calendars"


def index_page(config, status):
    rows = []
    for f in config["feeds"]:
        https = f"https://{PAGES}/{f['slug']}.ics"
        webcal = f"webcal://{PAGES}/{f['slug']}.ics"
        gcal = "https://calendar.google.com/calendar/r?cid=" + urllib.parse.quote(webcal, safe="")
        st = status["feeds"].get(f["slug"], {})
        badge = (f"{st.get('events', 0)} events" if st.get("ok")
                 else "last update failed, showing previous data")
        rows.append(
            f'<tr><td><strong>{html.escape(f["name"])}</strong><br><small>{badge}</small></td>'
            f'<td><a href="{gcal}">Google</a> · <a href="{webcal}">Apple / Outlook</a></td>'
            f'<td><input readonly value="{https}" onclick="this.select()"></td></tr>')
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sports Calendars</title>
<style>
body{{font:15px/1.5 system-ui,sans-serif;max-width:900px;margin:2rem auto;padding:0 1rem;color:#222}}
table{{border-collapse:collapse;width:100%}}td{{padding:.6rem .4rem;border-bottom:1px solid #ddd;vertical-align:top}}
input{{width:100%;font:12px monospace;padding:.3rem}}small{{color:#666}}
</style></head><body>
<h1>Sports Calendars</h1>
<p>Subscribe once; games, times and TV update automatically. Rebuilt twice a day
(last run {status['updated'][:16].replace('T', ' ')} UTC).</p>
<table>{''.join(rows)}</table>
<h3>Reminders (60 min before)</h3>
<p><small>Each timed game carries a 60-minute alert.<br>
<b>Apple Calendar:</b> when subscribing, untick <i>Remove Alerts</i> so the alerts are kept.<br>
<b>Google Calendar ignores alerts inside subscribed feeds</b>: open Settings → (calendar name) →
<i>Event notifications</i> → add a 60-minute notification. Do it once per calendar.<br>
Google re-checks subscribed calendars about every 8–24 hours.</small></p>
</body></html>
"""


def main():
    config = json.loads((ROOT / "feeds.json").read_text())
    OUT.mkdir(exist_ok=True)
    stamp = utc(datetime.now(timezone.utc))
    status = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "feeds": {}}
    failures = 0
    for feed in config["feeds"]:
        path = OUT / f"{feed['slug']}.ics"
        print(f"- {feed['slug']}")
        try:
            events = SOURCES[feed["source"]](feed)
            text = to_ics(feed, events, stamp,
                          feed.get("reminder_minutes", config.get("reminder_minutes", 60)))
            old = path.read_bytes().decode("utf-8") if path.exists() else ""
            if strip_stamp(old) != strip_stamp(text):
                path.write_bytes(text.encode("utf-8"))
                print(f"  updated ({len(events)} events)")
            else:
                print(f"  unchanged ({len(events)} events)")
            status["feeds"][feed["slug"]] = {"ok": True, "events": len(events)}
        except Exception as e:
            failures += 1
            print(f"  ! FAILED, kept previous file: {e}")
            status["feeds"][feed["slug"]] = {"ok": False, "error": str(e)[:200]}
    (OUT / "status.json").write_text(json.dumps(status, indent=2) + "\n")
    (OUT / "index.html").write_text(index_page(config, status))
    if failures == len(config["feeds"]):
        sys.exit("every feed failed")


if __name__ == "__main__":
    main()
