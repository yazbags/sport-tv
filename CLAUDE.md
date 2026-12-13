# Sport on TV — project notes

A small listings site showing what sport is on TV today and which Australian channel it's on, in Canberra time. Built for the owner (GitHub: yazbags) and a friend in Canberra, viewed mostly on phones.

- Live site: https://sport-tv-48p.pages.dev/ (Cloudflare Pages, connected to this repo's `main` branch; every push republishes in about a minute).
- GitHub Pages is switched off. The original Claude artifact (https://claude.ai/artifact/SRhZvt2jQB7HRopELEJkrj) is an old copy that's no longer updated; it was made private on 2026-11-28.

## Files

- `index.html`: the whole page (HTML, CSS and JS in one file). It fetches `data.json` with a cache-busting query and renders it. It has no other dependencies apart from Google Fonts (Barlow, Barlow Condensed).
- `data.json`: the listings, rebuilt daily. **Only this file should change day to day.**
- `.nojekyll`, `README.md`.

### data.json shape

```json
{
  "updated": "2026-11-27T02:30:00Z",
  "leagues": {"NBA": true, "NFL": true, "NHL": true, "UFC": true, "F1": true, "AFL": false, "NRL": false},
  "days": {
    "2026-11-30": [
      {"id": "nfl-71516072", "lg": "NFL", "t": "2026-11-29T18:00:00Z",
       "a": "Atlanta Falcons", "h": "Minnesota Vikings",
       "ch": ["7mate / 7plus (free)"], "src": "IceTV guide",
       "wx": {"roof": "dome"}},
      {"id": "f1-2026-qat-r", "lg": "F1", "t": "2026-11-29T16:00:00Z",
       "name": "Qatar Grand Prix – Race", "ch": ["Fox Sports 506 (Foxtel, Kayo)"], "src": "Fox Sports F1 rights"}
    ]
  }
}
```

- `days` keys are **Canberra (Australia/Sydney) dates**, today through +6; each list is sorted by `t`.
- `t` is always UTC ISO with `Z`. The page converts to Canberra time.
- `a`/`h` = full away/home team names. F1 and UFC use `name` instead.
- `ch` = confirmed channel(s) only. `src` = where it was confirmed (shown as "per …").
- `pass: true` = only on a league pass (NBA League Pass, NFL Game Pass, NHL.TV). The page hides these and shows a count. Passes are never listed as channels.
- No `ch` and no `pass` = shows "Channel not confirmed yet".
- `note` = optional extra line (e.g. "Sunday Night Football", "Not on ESPN. Prime Video shows some Saturday games").
- `wx` (NFL only): `{"roof":"dome"}` shows "Weather: indoors"; otherwise `{"roof":"open"|"retractable","cond":"rain","hi":10.4,"lo":2.6,"pp":75,"pt":"rain"}` (°C, % chance, rain/snow). The page shows e.g. "Weather: Rain, 10°/3° · 75% rain"; it can easily be changed to show kickoff-hour temp and wind if the data has them.
- `leagues`: on/off per sport. Only the owner changes it (by asking). The daily job must preserve it.

### Page behaviour (already built, keep it)

- Sticky bar with day tabs (Today, Tomorrow, …) and filter chips. Horizontal scrolling works on phones.
- "Televised only" toggle (off by default; remembered per browser). Off = every game, with pass-only ones labelled "Not on TV here · NFL Game Pass (DAZN) only" etc. On = only games with a confirmed channel, plus a line "N games hidden (… only on a league pass, … without a confirmed channel). Show all". (Until 14 Dec 2026 pass-only games were hidden even with the toggle off, which confused the users.)
- Per-sport colours, chosen by us and deliberately NOT league brand colours or logos: NBA orange, NFL green, NHL blue, UFC purple, F1 yellow, AFL maroon, NRL teal. Red is reserved for "On now".
- Live/finished states are computed from the start time and a rough duration per league.
- Light/dark mode follows the device. Tested at 390px wide.

## Where channel data comes from (the hard part)

The owner wants SPECIFIC confirmed channels (ESPN vs ESPN2, 7mate, 9Go!), never generic "might be on" lists.

- **ESPN / ESPN2 (pay TV: Kayo, Foxtel, Disney+):** https://ausportguide.com/tv-station-guide/espn and `/espn2`. **Quirk:** times are labelled "AEDT" but are really Central European Time. Add 10 h during AEDT (Oct to early Apr), 8 or 9 h at other times depending on the two daylight-saving schedules. Listings are written "Home - Away". Match to fixtures by teams and time within ~45 min. Output e.g. `"ESPN (Kayo, Foxtel, Disney+)"` / `"ESPN2 (Kayo, Foxtel, Disney+)"`, src "ESPN TV listings". The pages cover only about 3-4 days ahead.
- **NFL on free-to-air (Seven):** IceTV show page https://tv-guide.icetv.com.au/show/NFL-Season-14274 lists upcoming airings with team names in the episode titles (e.g. "2026/27 - Week 12 - Falcons at Vikings" on 7mate HD). Skip "Repeat" airings; "Cont." is the same game. Seven usually shows Thursday-night plus two Sunday games (Friday and Monday mornings here).
- **NHL on free-to-air (Nine):** https://www.nhl.com/info/nhl-australia-gotw (one Saturday game a week on 9Go! / 9Now).
- **NBA on Prime Video:** some Saturday-morning games; no reliable source found yet, so Saturday NBA games not on ESPN stay unconfirmed with a note.
- **F1:** every session is on Fox Sports 506 (Foxtel, Kayo); the Australian GP is also free on 10. Don't trust formula1.com session times when scraping, because it shows times in the viewer's own timezone. 2026 remaining: Qatar quali 2026-11-28T18:00Z, race 2026-11-29T16:00Z; Abu Dhabi quali 2026-12-05T14:00Z, race 2026-12-06T13:00Z (season finale). The 2027 calendar is needed for next season (Jolpica/Ergast-style API or a hand-made list).
- **UFC:** Fight Nights on Paramount+; numbered events: main card on Main Event PPV (Foxtel/Kayo), prelims on Paramount+.
- **Pass-only rule:** if a game's kickoff falls inside the time window covered by BOTH ESPN guide pages and it's not on ESPN, ESPN2, free-to-air or Prime Video, mark `pass: true`. Saturday-morning NBA games are an exception (Prime might have them).
- **Keep earlier confirmations:** if yesterday's data had a confirmed channel for the same game id and today's sources don't contradict it, keep it (the guides only look a few days ahead).
- The freeview.com.au guide loads by JavaScript and can't be scraped simply. comparetv.com.au Canberra day pages have only generic titles ("NFL Season").

## Fixtures

- NBA, NFL, NHL: previously from a Claude-only sports tool. For a script, use ESPN's public JSON scoreboard endpoints (unofficial, e.g. `site.api.espn.com/apis/site/v2/sports/{basketball/nba|football/nfl|hockey/nhl}/scoreboard?dates=YYYYMMDD`). ESPN Australia's schedule pages (espn.com.au/nba/schedule, etc.) show Australian times as a cross-check.
- Keep game ids stable across days (they were `<league>-<sportradar number>`; a script can switch to ESPN event ids, e.g. `nfl-401772xxx`. That's fine as long as they stay stable from then on).

## NFL weather

Home team's stadium, unless it's a neutral-site/international game. Roofs: domes show "indoors"; retractable shows the forecast with "roof may close".
Open-Meteo (free, no key) is the intended source for a script: hourly temperature, precipitation probability, weather code and wind at kickoff. (Claude's WebFetch was blocked from it by robots.txt; plain HTTP from a script is fine.)

Stadiums (team: lat,lon,roof):
ARI 33.5276,-112.2626,retractable | ATL 33.7554,-84.4008,retractable | BAL 39.2780,-76.6227,open | BUF 42.7738,-78.7870,open | CAR 35.2258,-80.8528,open | CHI 41.8623,-87.6167,open | CIN 39.0955,-84.5161,open | CLE 41.5061,-81.6995,open | DAL 32.7473,-97.0945,retractable | DEN 39.7439,-105.0201,open | DET 42.3400,-83.0456,dome | GB 44.5013,-88.0622,open | HOU 29.6847,-95.4107,retractable | IND 39.7601,-86.1639,retractable | JAX 30.3239,-81.6373,open | KC 39.0489,-94.4839,open | LV 36.0909,-115.1833,dome | LAC 33.9535,-118.3392,dome | LAR 33.9535,-118.3392,dome | MIA 25.9580,-80.2389,open | MIN 44.9737,-93.2581,dome | NE 42.0909,-71.2643,open | NO 29.9511,-90.0812,dome | NYG 40.8135,-74.0745,open | NYJ 40.8135,-74.0745,open | PHI 39.9008,-75.1675,open | PIT 40.4468,-80.0158,open | SF 37.4030,-121.9700,open | SEA 47.5952,-122.3316,open | TB 27.9759,-82.5033,open | TEN 36.1665,-86.7713,open | WAS 38.9078,-76.8645,open

## Daily refresh (GitHub Actions)

- `.github/workflows/refresh.yml` runs `scripts/refresh.py` (Python 3.12, standard library only) daily. GitHub often starts scheduled runs many hours late (12-14 h in Dec 2026); a Cloudflare Worker cron calling the workflow_dispatch API would make it punctual. Cron is UTC, so it has two entries (17:15 UTC = 4:15am AEDT, 18:15 UTC = 4:15am AEST); a first step skips the one that doesn't match today's Canberra UTC offset. Manual runs: Actions tab → Refresh listings → Run workflow (`gh api -X POST repos/yazbags/sport-tv/actions/workflows/refresh.yml/dispatches -f ref=main`).
- It commits ONLY `data.json` (as yazbags) and pushes to `main`; Cloudflare republishes.
- Fixtures: ESPN scoreboard JSON per US-Eastern date (`?dates=YYYYMMDD`; date *ranges* with a big `limit` return HTTP 400). UFC from `sports/mma/ufc/scoreboard?dates=START-END&limit=50`: main card time = latest bout start, note gives prelim start. F1 sessions are a hand-kept list (`F1_SESSIONS`) in the script; add 2027 there.
- Ids: `nba-/nfl-/nhl-<ESPN event id>`, `ufc-<ESPN event id>`, F1 ids as listed. On the switch from sportradar ids, previous confirmations are matched by league + teams + time within 6 h.
- ausportguide times are parsed as Europe/Berlin and converted to UTC, which handles both daylight-saving schedules automatically. Time lines can carry extra text ("2:15AM Rem."), which used to make the parser skip the listing and wrongly mark whole days pass-only. Several games can share one time line, so every "Home - Away" title up to the next time/day heading gets that time.
- Matching a guide listing to a game: both team names must appear; the closest listing within 8 hours wins (teams never meet twice in 8 h). If it's more than 75 min from kickoff (a delayed broadcast, or the guide's time is off), the channel still counts and a note like "ESPN shows it from 8:25am" is added. Example: Chiefs at Bengals on 14 Dec 2026 kicked off 5:00am but ESPN listed it at 8:25am.
- Channels are only re-decided for games inside the window both ESPN pages cover, minus the last 18 hours (`GUIDE_EDGE`: the guides add games late, and judging pass-only there wrongly hid ESPN NFL games on 14 Dec 2026). Outside it (or for games already started) yesterday's `ch`/`src` are carried over; an old `pass` is only carried when both guides loaded this run, otherwise the game shows as unconfirmed rather than hidden. A game inside the window but missing from the guides loses its old ESPN confirmation.
- Fetches use IPv4 only (GitHub runners have no IPv6 route, which produced misleading "Network is unreachable" errors) and back off 5/20/60 s between attempts (guides: 3 tries, 20 s timeout; the job's limit is 25 min). A 14 Dec 2026 run with longer retries hit the old 15-min limit and published nothing. ausportguide intermittently can't be reached from GitHub's runners (11 and 13 Dec 2026); a possible fix is fetching it through a Cloudflare Worker.
- Weather: Open-Meteo daily values for the stadium's local date (`hi`,`lo`,`pp`,`cond`,`pt`) plus kickoff-hour `kt` (°C) and `wind` (km/h), which the page doesn't show yet. Neutral-site games are geocoded with Open-Meteo's geocoding API (indoor venues → dome).
- Failures: a failed source keeps yesterday's data for what it covered, writes `warnings.txt`, and the last workflow step fails the run so GitHub emails the owner. If the new file would be empty when the old one wasn't, nothing is written.
- Debugging from a Claude chat: attach this repo with push access; `gh api repos/yazbags/sport-tv/actions/runs` and `gh api repos/yazbags/sport-tv/actions/jobs/<id>/logs` work. The Claude workspace can't reach the sources directly; to see raw responses, push a temporary workflow on a branch that saves them to another branch, and fetch that with git.
- The old Claude scheduled task ("Refresh Sport on TV listings", `trig_017jGywZ4J5Lq3bzRUcAKWYh`) was deleted on 2026-11-28; this workflow replaces it.

## Owner preferences

- Keep Claude usage low (that's why the job is moving to Actions).
- Mobile first. Plain wording. No league logos or brand colours.
- Specific channels or nothing.
- Possible next steps: an Australian timezone picker (Canberra/Sydney/Melbourne/Hobart, Brisbane, Adelaide, Darwin, Perth; regroup days client-side), per-region free-to-air checks, turning on AFL (Seven/7plus + Fox Footy) and NRL (Nine/9Now + Fox League) in their seasons.
