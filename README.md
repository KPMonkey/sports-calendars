# Sports Calendars

Self-updating iCal feeds for the teams I follow. A GitHub Action rebuilds them twice a day
and publishes them to GitHub Pages: **https://kpmonkey.github.io/sports-calendars/**

| Feed | Source |
|---|---|
| Miami Dolphins | ESPN |
| College Football Playoff | ESPN |
| Purdue Football, Men's Basketball, Volleyball | ESPN |
| Purdue Women's Soccer | purduesports.com |
| USMNT, USWNT | ESPN |
| NASCAR Cup, O'Reilly Auto Parts, Truck | nascar.com |
| IndyCar | indycar.com |

- **Add or remove a team:** edit `feeds.json` (ESPN teams need the sport path and ESPN team id), commit, and the Action rebuilds.
- **If a source fails**, the previous `.ics` is kept and the index page flags it; check the Actions tab.
- Games with no start time yet are all-day events until the time is announced.
- Upcoming games show the TV channel in the title, e.g. `Dolphins @ Broncos (Fox)`, and carry a 60-minute alert (`reminder_minutes` in `feeds.json`).
- Finished games show the result in the title, e.g. `Dolphins @ Raiders (L 13-27)`.
- Run locally: `python build_feeds.py` (Python 3.9+, no dependencies). Tests: `python tests/test_build.py`.
