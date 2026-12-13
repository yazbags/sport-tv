#!/usr/bin/env python3
"""Rebuild data.json for the Sport on TV page.

Runs daily on GitHub Actions. Standard library only.

Sources (see CLAUDE.md for the reasoning behind each):
  fixtures   ESPN public scoreboard JSON (NBA, NFL, NHL, UFC); F1 from the list below
  channels   ausportguide.com ESPN / ESPN2 pages, IceTV NFL page (Seven),
             NHL.com Nine schedule, fixed rules for F1 and UFC
  weather    Open-Meteo (NFL only)

Defensive rules:
  * If a fixture source fails, games it would have covered are kept from the previous data.json.
  * Channel confirmations / pass-only flags are only re-decided where today's sources cover the
    game; otherwise the previous values are carried over.
  * The new file is validated before it is written. If it looks badly wrong (e.g. empty when the
    old one was full) the script exits with an error and nothing is written.
  * Problems are written to warnings.txt; the workflow fails the run (so GitHub emails the owner)
    after publishing whatever could be refreshed.
"""
import gzip
import html
import json
import os
import re
import socket
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data.json")
WARN = os.path.join(ROOT, "warnings.txt")

SYD = ZoneInfo("Australia/Sydney")   # Canberra uses Sydney time
CET = ZoneInfo("Europe/Berlin")      # ausportguide's "AEDT" times are really Central European Time
ET = ZoneInfo("America/New_York")    # ESPN scoreboard ?dates= are US Eastern dates
UTC = timezone.utc
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"

ESPN_CH = {"ESPN": "ESPN (Kayo, Foxtel, Disney+)", "ESPN2": "ESPN2 (Kayo, Foxtel, Disney+)"}
F1_CH = ["Fox Sports 506 (Foxtel, Kayo)"]

# F1 sessions shown on the page (times confirmed by hand; formula1.com shows viewer-local times,
# so never scrape it). Add the 2027 calendar here when it's known.
F1_SESSIONS = [
    ("f1-2026-qat-q", "2026-11-28T18:00:00Z", "Qatar Grand Prix – Qualifying"),
    ("f1-2026-qat-r", "2026-11-29T16:00:00Z", "Qatar Grand Prix – Race"),
    ("f1-2026-abu-q", "2026-12-05T14:00:00Z", "Abu Dhabi Grand Prix – Qualifying"),
    ("f1-2026-abu-r", "2026-12-06T13:00:00Z", "Abu Dhabi Grand Prix – Race"),
]

# team: (lat, lon, roof)
STADIUMS = {
    "ARI": (33.5276, -112.2626, "retractable"), "ATL": (33.7554, -84.4008, "retractable"),
    "BAL": (39.2780, -76.6227, "open"), "BUF": (42.7738, -78.7870, "open"),
    "CAR": (35.2258, -80.8528, "open"), "CHI": (41.8623, -87.6167, "open"),
    "CIN": (39.0955, -84.5161, "open"), "CLE": (41.5061, -81.6995, "open"),
    "DAL": (32.7473, -97.0945, "retractable"), "DEN": (39.7439, -105.0201, "open"),
    "DET": (42.3400, -83.0456, "dome"), "GB": (44.5013, -88.0622, "open"),
    "HOU": (29.6847, -95.4107, "retractable"), "IND": (39.7601, -86.1639, "retractable"),
    "JAX": (30.3239, -81.6373, "open"), "KC": (39.0489, -94.4839, "open"),
    "LV": (36.0909, -115.1833, "dome"), "LAC": (33.9535, -118.3392, "dome"),
    "LAR": (33.9535, -118.3392, "dome"), "MIA": (25.9580, -80.2389, "open"),
    "MIN": (44.9737, -93.2581, "dome"), "NE": (42.0909, -71.2643, "open"),
    "NO": (29.9511, -90.0812, "dome"), "NYG": (40.8135, -74.0745, "open"),
    "NYJ": (40.8135, -74.0745, "open"), "PHI": (39.9008, -75.1675, "open"),
    "PIT": (40.4468, -80.0158, "open"), "SF": (37.4030, -121.9700, "open"),
    "SEA": (47.5952, -122.3316, "open"), "TB": (27.9759, -82.5033, "open"),
    "TEN": (36.1665, -86.7713, "open"), "WAS": (38.9078, -76.8645, "open"),
}
TEAM_ALIAS = {"WSH": "WAS", "LA": "LAR", "JAC": "JAX"}  # ESPN abbreviation -> table key

# NHL.com abbreviations -> ESPN abbreviations
NHL_ALIAS = {"TBL": "TB", "NJD": "NJ", "SJS": "SJ", "LAK": "LA", "UTA": "UTAH", "UTH": "UTAH"}

ESPN_SPORT = {"NBA": "basketball/nba", "NFL": "football/nfl", "NHL": "hockey/nhl"}
DURATION_H = {"NBA": 3, "NFL": 3.5, "NHL": 3, "UFC": 6, "F1": 2.5}

warnings = []


def warn(msg, soft=False):
    """soft = logged only; otherwise it also fails the workflow run (GitHub emails the owner)."""
    print("NOTE:" if soft else "WARNING:", msg)
    if not soft:
        warnings.append(msg)


# ---------------------------------------------------------------- helpers

# GitHub's runners have no working IPv6 route. When a site also has an IPv6 address, Python tries
# it first and reports "Network is unreachable", hiding the real IPv4 problem. Use IPv4 only.
_getaddrinfo = socket.getaddrinfo


def _ipv4_only(host, port, family=0, *args, **kwargs):
    return _getaddrinfo(host, port, socket.AF_INET, *args, **kwargs)


socket.getaddrinfo = _ipv4_only

BACKOFF = (5, 20, 60)  # seconds between attempts; kept short so a blocked site can't time out the job
GUIDE_EDGE = timedelta(hours=18)  # the guides' last ~18h are incomplete; no pass-only verdicts there


def fetch(url, tries=3, timeout=30):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip" or raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
                return raw.decode("utf-8", errors="replace")
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"  retry {i + 1}/{tries} for {url}: {e}")
            if i + 1 < tries:
                time.sleep(BACKOFF[min(i, len(BACKOFF) - 1)])
    raise RuntimeError(f"{url}: {last}")


def fetch_json(url, **kw):
    return json.loads(fetch(url, **kw))


def iso(dt):
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_t(s):
    s = s.replace("Z", "+00:00")
    if re.match(r".*T\d\d:\d\d\+", s):  # ESPN gives 2026-11-29T18:00Z (no seconds)
        s = s.replace("+", ":00+", 1)
    return datetime.fromisoformat(s).astimezone(UTC)


def html_lines(s):
    s = re.sub(r"<script.*?</script>|<style.*?</style>", "", s, flags=re.S | re.I)
    s = html.unescape(re.sub(r"<[^>]+>", "\n", s))
    return [re.sub(r"\s+", " ", l).strip() for l in s.split("\n") if l.strip()]


def nearest_year(month, day, now):
    best = None
    for y in (now.year - 1, now.year, now.year + 1):
        try:
            d = date(y, month, day)
        except ValueError:
            continue
        if best is None or abs((d - now.date()).days) < abs((best - now.date()).days):
            best = d
    return best


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def has_team(text, nick):
    return f" {norm(nick)} " in f" {norm(text)} "


def clock(dt):
    l = dt.astimezone(SYD)
    return f"{l.hour % 12 or 12}:{l.minute:02d}{'am' if l.hour < 12 else 'pm'}"


# ---------------------------------------------------------------- fixtures

def espn_team_games(lg, us_dates):
    """Returns (games, ok_dates). Each game: dict with page fields plus private _keys."""
    games, ok = [], set()
    for d in us_dates:
        url = f"https://site.api.espn.com/apis/site/v2/sports/{ESPN_SPORT[lg]}/scoreboard?dates={d:%Y%m%d}"
        try:
            data = fetch_json(url)
        except Exception as e:  # noqa: BLE001
            warn(f"{lg} fixtures for {d} failed: {e}")
            continue
        ok.add(d)
        for ev in data.get("events", []):
            c = ev["competitions"][0]
            side = {x["homeAway"]: x["team"] for x in c["competitors"]}
            if "home" not in side or "away" not in side:
                continue
            h, a = side["home"], side["away"]
            if "TBD" in (h.get("abbreviation"), a.get("abbreviation")):
                continue
            venue = c.get("venue") or {}
            games.append({
                "id": f"{lg.lower()}-{ev['id']}", "lg": lg, "t": iso(parse_t(ev["date"])),
                "a": a["displayName"], "h": h["displayName"],
                "_an": a.get("name") or a["displayName"].split()[-1],
                "_hn": h.get("name") or h["displayName"].split()[-1],
                "_aa": a.get("abbreviation", ""), "_ha": h.get("abbreviation", ""),
                "_neutral": bool(c.get("neutralSite")),
                "_venue": venue.get("address") or {}, "_indoor": venue.get("indoor"),
                "_status": c.get("status", {}).get("type", {}).get("state", "pre"),
            })
    return games, ok


def nfl_note(g):
    k = parse_t(g["t"]).astimezone(ET)
    wd = k.weekday()  # Mon=0
    if k.month == 11 and wd == 3 and 22 <= k.day <= 28:
        return "Thanksgiving"
    if k.month == 12 and k.day == 25:
        return "Christmas Day"
    if wd == 3 and k.hour >= 19:
        return "Thursday Night Football"
    if wd == 6 and k.hour >= 19:
        return "Sunday Night Football"
    if wd == 0 and k.hour >= 19:
        return "Monday Night Football"
    if wd == 4 and k.month == 11 and 23 <= k.day <= 29:
        return "Black Friday game"
    return None


def ufc_events(start, end):
    url = ("https://site.api.espn.com/apis/site/v2/sports/mma/ufc/scoreboard"
           f"?dates={start:%Y%m%d}-{end:%Y%m%d}&limit=50")
    data = fetch_json(url)
    out = []
    for ev in data.get("events", []):
        times = sorted({parse_t(c["date"]) for c in ev.get("competitions", []) if c.get("date")})
        if not times:
            times = [parse_t(ev["date"])]
        main = times[-1]
        name = ev.get("name") or "UFC"
        e = {"id": f"ufc-{ev['id']}", "lg": "UFC", "t": iso(main), "name": name}
        if len(times) > 1:
            e["note"] = f"Main card. Prelims from {clock(times[0])}"
        if re.match(r"UFC \d+", name):
            e["ch"] = ["Main Event PPV (Foxtel / Kayo) – main card", "Paramount+ – prelims"]
        else:
            e["ch"] = ["Paramount+"]
        e["src"] = "UFC rights in Australia"
        out.append(e)
    return out


# ---------------------------------------------------------------- channel sources

def espn_guide(page, now):
    """ausportguide listing -> (list of (utc, title, league), (first, last))."""
    lines = html_lines(fetch(f"https://ausportguide.com/tv-station-guide/{page}", tries=3, timeout=20))
    try:
        i = next(i for i, l in enumerate(lines) if l.startswith("Live on TV"))
    except StopIteration:
        raise RuntimeError(f"{page}: listing section not found")
    items, day = [], None
    months = {m: n for n, m in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
    for j in range(i + 1, len(lines)):
        l = lines[j]
        if l.startswith("We are making every effort"):
            break
        m = re.match(r"^[A-Z][a-z]+day, (\d{1,2})\. ([A-Z][a-z]{2})$", l)
        if m:
            day = nearest_year(months[m.group(2)], int(m.group(1)), now)
            continue
        m = re.match(r"^(\d{1,2}):(\d\d)(AM|PM)\b", l)  # may be followed by e.g. "Rem."
        if m and day and j + 1 < len(lines):
            hh = int(m.group(1)) % 12 + (12 if m.group(3) == "PM" else 0)
            local = datetime(day.year, day.month, day.day, hh, int(m.group(2)), tzinfo=CET)
            # Several games can share one time line ("10:25PM", game, league, game, league), so
            # take every "Home - Away" title up to the next time or day heading.
            block = []
            for k in range(j + 1, len(lines)):
                if (re.match(r"^(\d{1,2}):(\d\d)(AM|PM)", lines[k])
                        or re.match(r"^[A-Z][a-z]+day, \d{1,2}\. [A-Z][a-z]{2}$", lines[k])
                        or lines[k].startswith("We are making every effort")):
                    break
                block.append(lines[k])
            for b, title in enumerate(block):
                if " - " in title:
                    league = block[b + 1] if b + 1 < len(block) else ""
                    items.append((local.astimezone(UTC), title, league.split(" (")[0].strip()))
    if not items:
        raise RuntimeError(f"{page}: no listings parsed")
    return items, (min(x[0] for x in items), max(x[0] for x in items))


def icetv_nfl():
    """Seven's NFL airings: list of (utc air time, away nick, home nick, channel label)."""
    lines = html_lines(fetch("https://tv-guide.icetv.com.au/show/NFL-Season-14274"))
    out = []
    pat = re.compile(r"^(.+?) · (\d{1,2}):(\d\d)([ap]m), \w{3}, (\d{1,2}) (\w{3}) (\d{4}) · \d+ minutes$")
    for j, l in enumerate(lines):
        m = pat.match(l)
        if not m:
            continue
        title = next((lines[k] for k in range(j - 1, max(j - 6, 0), -1) if lines[k].startswith("‘")), "")
        if j + 1 < len(lines) and lines[j + 1] == "REPEAT":
            continue
        if "Cont." in title:
            continue
        last = title.strip("‘’ ").split(" - ")[-1]  # "2026/27 - Week 12 - Falcons at Vikings"
        tm = re.match(r"^(.+?) at (.+)$", last)
        if not tm:
            continue
        hh = int(m.group(2)) % 12 + (12 if m.group(4) == "pm" else 0)
        dt = datetime.strptime(f"{m.group(5)} {m.group(6)} {m.group(7)}", "%d %b %Y")
        local = datetime(dt.year, dt.month, dt.day, hh, int(m.group(3)), tzinfo=SYD)
        chan = re.sub(r"\s+HD$", "", m.group(1).split(" / ")[0]).strip()
        out.append((local.astimezone(UTC), tm.group(1).strip(), tm.group(2).strip(), f"{chan} / 7plus (free)"))
    return out


def nhl_nine():
    """Nine's NHL game of the week: list of (utc, visitor abbr, home abbr, channel label)."""
    lines = html_lines(fetch("https://www.nhl.com/info/nhl-australia-gotw"))
    i = lines.index("WHERE TO WATCH")
    out = []
    j = i + 1
    while j + 4 < len(lines):
        m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{2})$", lines[j])
        if not m:
            break
        tm = re.match(r"^(\d{1,2}):(\d\d) ?([AP]M)$", lines[j + 1])
        if tm:
            hh = int(tm.group(1)) % 12 + (12 if tm.group(3) == "PM" else 0)
            local = datetime(2000 + int(m.group(3)), int(m.group(1)), int(m.group(2)), hh, int(tm.group(2)), tzinfo=SYD)
            where = lines[j + 4]
            chans = [c.strip() for c in re.split(r"\band\b|,", where) if c.strip()]
            out.append((local.astimezone(UTC), lines[j + 2], lines[j + 3], " / ".join(chans) + " (free)"))
        j += 5
    if not out:
        raise RuntimeError("NHL Nine table not parsed")
    return out


# ---------------------------------------------------------------- weather

WMO = {0: "clear", 1: "partly_cloudy", 2: "partly_cloudy", 3: "cloudy", 45: "fog", 48: "fog",
       51: "drizzle", 53: "drizzle", 55: "drizzle", 56: "sleet", 57: "sleet",
       61: "rain", 63: "rain", 65: "heavy_rain", 66: "sleet", 67: "sleet",
       71: "snow", 73: "snow", 75: "heavy_snow", 77: "snow",
       80: "showers", 81: "showers", 82: "heavy_rain", 85: "snow", 86: "heavy_snow",
       95: "thunderstorm", 96: "thunderstorm", 99: "thunderstorm"}
SNOWY = {71, 73, 75, 77, 85, 86}

_wx_cache = {}


def forecast(lat, lon):
    key = (round(lat, 3), round(lon, 3))
    if key not in _wx_cache:
        q = urllib.parse.urlencode({
            "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 14,
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "hourly": "temperature_2m,precipitation_probability,weather_code,wind_speed_10m",
        })
        _wx_cache[key] = fetch_json("https://api.open-meteo.com/v1/forecast?" + q, tries=5, timeout=20)
    return _wx_cache[key]


def geocode(city, country):
    q = urllib.parse.urlencode({"name": city, "count": 5})
    res = fetch_json("https://geocoding-api.open-meteo.com/v1/search?" + q).get("results") or []
    for r in res:
        if not country or country.lower() in (r.get("country", "").lower(), r.get("country_code", "").lower()):
            return r["latitude"], r["longitude"]
    if res:
        return res[0]["latitude"], res[0]["longitude"]
    raise RuntimeError(f"geocode failed for {city}")


def nfl_weather(g):
    if g["_neutral"]:
        addr = g["_venue"]
        if g["_indoor"]:
            return {"roof": "dome"}
        lat, lon = geocode(addr.get("city", ""), addr.get("country", ""))
        roof = "open"
    else:
        st = STADIUMS.get(TEAM_ALIAS.get(g["_ha"], g["_ha"]))
        if not st:
            raise RuntimeError(f"no stadium for {g['_ha']}")
        lat, lon, roof = st
        if roof == "dome":
            return {"roof": "dome"}
    f = forecast(lat, lon)
    tz = ZoneInfo(f.get("timezone") or "UTC")
    local = parse_t(g["t"]).astimezone(tz)
    d = f["daily"]
    if local.strftime("%Y-%m-%d") not in d["time"]:
        return None
    i = d["time"].index(local.strftime("%Y-%m-%d"))
    if d["temperature_2m_max"][i] is None:
        return None
    code = d["weather_code"][i]
    w = {"roof": roof, "cond": WMO.get(code, "cloudy"),
         "hi": round(d["temperature_2m_max"][i], 1), "lo": round(d["temperature_2m_min"][i], 1),
         "pp": d["precipitation_probability_max"][i] or 0, "pt": "snow" if code in SNOWY else "rain"}
    hkey = local.strftime("%Y-%m-%dT%H:00")
    h = f.get("hourly", {})
    if hkey in h.get("time", []):  # kickoff-hour extras (the page doesn't show these yet)
        k = h["time"].index(hkey)
        if h["temperature_2m"][k] is not None:
            w["kt"] = round(h["temperature_2m"][k], 1)
        if h["wind_speed_10m"][k] is not None:
            w["wind"] = round(h["wind_speed_10m"][k])
    return w


# ---------------------------------------------------------------- main

def main():
    now = datetime.now(UTC)
    old = json.load(open(DATA, encoding="utf-8"))
    leagues = old.get("leagues") or {}
    on = {k for k, v in leagues.items() if v}

    today = now.astimezone(SYD).date()
    keys = [(today + timedelta(days=i)).isoformat() for i in range(7)]
    win_start = datetime(today.year, today.month, today.day, tzinfo=SYD).astimezone(UTC)
    win_end = win_start + timedelta(days=7, hours=1)  # +1h covers a DST change inside the week

    def in_window(t):
        return win_start <= t < win_end

    old_events = [e for evs in (old.get("days") or {}).values() for e in evs]
    old_by_id = {e["id"]: e for e in old_events if "id" in e}

    def old_match(g):
        """Previous version of this game: same id, else same league + teams within 6 h
        (lets confirmations survive the switch from sportradar ids to ESPN ids)."""
        if g["id"] in old_by_id:
            return old_by_id[g["id"]]
        t = parse_t(g["t"])
        for e in old_events:
            if (e.get("lg") == g["lg"] and e.get("a") == g.get("a") and e.get("h") == g.get("h")
                    and e.get("t") and abs((parse_t(e["t"]) - t).total_seconds()) < 6 * 3600):
                return e
        return None

    # ---- fixtures
    us_dates = []
    d = win_start.astimezone(ET).date()
    while d <= win_end.astimezone(ET).date():
        us_dates.append(d)
        d += timedelta(days=1)

    events = []
    stats = {"kept_from_old": 0}
    for lg in ("NBA", "NFL", "NHL"):
        if lg not in on:
            continue
        games, ok = espn_team_games(lg, us_dates)
        games = [g for g in games if in_window(parse_t(g["t"]))]
        ids = {g["id"] for g in games}
        if lg == "NFL":
            for g in games:
                n = nfl_note(g)
                if n:
                    g["note"] = n
        events += games
        # keep previous events for US dates we couldn't fetch
        for e in old_events:
            if e.get("lg") != lg or e.get("id") in ids:
                continue
            t = parse_t(e["t"])
            if in_window(t) and t.astimezone(ET).date() not in ok:
                events.append(dict(e))
                stats["kept_from_old"] += 1

    if "UFC" in on:
        try:
            events += [e for e in ufc_events(win_start.astimezone(ET).date(), win_end.astimezone(ET).date())
                       if in_window(parse_t(e["t"]))]
        except Exception as e:  # noqa: BLE001
            warn(f"UFC fixtures failed: {e}")
            events += [dict(x) for x in old_events if x.get("lg") == "UFC" and in_window(parse_t(x["t"]))]

    if "F1" in on:
        for fid, t, name in F1_SESSIONS:
            if in_window(parse_t(t)):
                events.append({"id": fid, "lg": "F1", "t": t, "name": name, "ch": F1_CH, "src": "Fox Sports F1 rights"})

    for lg in sorted(on - {"NBA", "NFL", "NHL", "UFC", "F1"}):
        warn(f"{lg} is switched on but the script has no source for it yet")

    # ---- channel sources
    guides, cover = {}, {}
    for page, label in (("espn", "ESPN"), ("espn2", "ESPN2")):
        try:
            guides[label], cover[label] = espn_guide(page, now)
        except Exception as e:  # noqa: BLE001
            warn(f"{label} guide failed: {e}")
    guides_ok = len(cover) == 2
    both_end = min(c[1] for c in cover.values()) if len(cover) == 2 else None
    both_start = max(c[0] for c in cover.values()) if len(cover) == 2 else None

    fta = {}
    try:
        fta["NFL"] = icetv_nfl()
    except Exception as e:  # noqa: BLE001
        warn(f"IceTV NFL page failed: {e}")
    try:
        fta["NHL"] = nhl_nine()
    except Exception as e:  # noqa: BLE001
        warn(f"NHL Nine page failed: {e}")

    counts = {"espn": 0, "fta": 0, "pass": 0, "carried": 0}
    for g in events:
        if g["lg"] not in ESPN_SPORT or "_an" not in g:
            continue  # F1 / UFC (fixed channels) or events kept verbatim from old data
        t = parse_t(g["t"])
        prev = old_match(g)
        chans, src = [], None

        for label, items in guides.items():
            # Best match: both teams named and the listing within 75 min of kickoff. Failing that,
            # both teams within 8 h (a delayed broadcast, or the guide's time is off). Teams don't
            # meet twice within 8 hours, so that's still the same game.
            best = None
            for (gt, title, glg) in items:
                if glg == g["lg"] and has_team(title, g["_an"]) and has_team(title, g["_hn"]):
                    gap = abs((gt - t).total_seconds())
                    if gap <= 8 * 3600 and (best is None or gap < best[0]):
                        best = (gap, gt)
            if best:
                chans.append(ESPN_CH[label])
                src = "ESPN TV listings"
                if best[0] > 75 * 60:
                    shown = f"{label} shows it from {clock(best[1])}"
                    g["note"] = f"{g['note']}. {shown}" if g.get("note") else shown
        if chans:
            counts["espn"] += 1

        if g["lg"] == "NFL" and "NFL" in fta:
            for (at, an, hn, label) in fta["NFL"]:
                if (abs((at - t).total_seconds()) <= 3 * 3600
                        and norm(an) in (norm(g["_an"]), norm(g["a"]))
                        and norm(hn) in (norm(g["_hn"]), norm(g["h"]))):
                    chans.append(label)
                    src = "IceTV guide" if not src else src + " / IceTV guide"
                    counts["fta"] += 1
                    break
        if g["lg"] == "NHL" and "NHL" in fta:
            for (nt, va, ha, label) in fta["NHL"]:
                if (abs((nt - t).total_seconds()) <= 90 * 60
                        and (NHL_ALIAS.get(ha, ha) == g["_ha"] or NHL_ALIAS.get(va, va) == g["_aa"])):
                    chans.append(label)
                    src = "NHL.com Nine schedule" if not src else src + " / NHL.com Nine schedule"
                    counts["fta"] += 1
                    break

        # The guides add games late, so their last ~18 hours are incomplete: don't judge "pass-only"
        # there (that hid ESPN games on 14 Dec 2026).
        covered = (both_end is not None and both_start <= t <= both_end - GUIDE_EDGE
                   and (g["lg"] == "NBA" or g["lg"] in fta))
        started = t < now
        local = t.astimezone(SYD)
        sat_nba = g["lg"] == "NBA" and local.weekday() == 5 and local.hour < 15

        if chans:
            g["ch"], g["src"] = chans, src
        elif prev and (started or not covered) and prev.get("ch"):
            for k in ("ch", "src"):
                if k in prev:
                    g[k] = prev[k]
            counts["carried"] += 1
        elif prev and (started or not covered) and prev.get("pass") and guides_ok:
            # Only keep an old pass-only verdict when today's guides loaded fine. If they failed,
            # show the game as unconfirmed rather than risk hiding a game that's actually on TV.
            g["pass"] = True
            counts["carried"] += 1
        elif covered and sat_nba:
            g["note"] = "Not on ESPN. Prime Video shows some Saturday games"
        elif covered:
            g["pass"] = True
        if g.get("pass"):
            counts["pass"] += 1

    # ---- NFL weather
    wx_n, wx_fail, wx_ok = 0, 0, 0
    for g in events:
        if g["lg"] != "NFL" or "_ha" not in g or g.get("pass"):
            continue
        t = parse_t(g["t"])
        prev = old_match(g)
        if t + timedelta(hours=DURATION_H["NFL"]) < now or g.get("_status") == "post":
            if prev and prev.get("wx"):
                g["wx"] = prev["wx"]
            continue
        try:
            w = nfl_weather(g)
            if w and w.get("roof") != "dome":
                wx_ok += 1
        except Exception as e:  # noqa: BLE001
            warn(f"weather for {g['a']} at {g['h']} failed, kept yesterday's: {e}", soft=True)
            wx_fail += 1
            w = prev.get("wx") if prev else None
        if w:
            g["wx"] = w
            wx_n += 1

    if wx_fail and not wx_ok:
        warn(f"Open-Meteo failed for all {wx_fail} NFL weather lookups")

    # ---- build
    days = {k: [] for k in keys}
    seen = set()
    for e in events:
        if e["id"] in seen:
            continue
        seen.add(e["id"])
        k = parse_t(e["t"]).astimezone(SYD).date().isoformat()
        if k in days:
            days[k].append({x: v for x, v in e.items() if not x.startswith("_")})
    for k in days:
        days[k].sort(key=lambda e: (e["t"], e.get("lg", ""), e.get("id", "")))

    out = {"updated": iso(now), "leagues": leagues, "days": days}

    # ---- validate
    total = sum(len(v) for v in days.values())
    old_total = sum(len(v) for v in (old.get("days") or {}).values())
    for v in days.values():
        for e in v:
            assert e.get("id") and e.get("lg") and re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", e["t"]), e
            assert (e.get("a") and e.get("h")) or e.get("name"), e
    if total == 0 and old_total > 10:
        print(f"ERROR: new data has no events (old had {old_total}); not writing.")
        sys.exit(1)
    text = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    json.loads(text)

    with open(DATA, "w", encoding="utf-8") as f:
        f.write(text + "\n")

    per_day = ", ".join(f"{k[5:]}: {len(v)}" for k, v in days.items())
    unconf = sum(1 for v in days.values() for e in v if not e.get("ch") and not e.get("pass"))
    summary = [
        f"Events per day: {per_day} (total {total})",
        f"Confirmed: {counts['espn']} on ESPN/ESPN2, {counts['fta']} free-to-air, "
        f"{counts['carried']} carried over from yesterday; pass-only {counts['pass']}; unconfirmed {unconf}",
        "ESPN guide covers up to " + ", ".join(f"{k} {clock(v[1])} {v[1].astimezone(SYD):%a %d %b}" for k, v in cover.items()),
        f"NFL games with weather: {wx_n}; events kept from old data because a fetch failed: {stats['kept_from_old']}",
    ]
    if warnings:
        summary.append("Warnings: " + " | ".join(warnings))
    print("\n".join(summary))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("\n\n".join(summary) + "\n")
    if warnings:
        with open(WARN, "w", encoding="utf-8") as f:
            f.write("\n".join(warnings) + "\n")
    elif os.path.exists(WARN):
        os.remove(WARN)


if __name__ == "__main__":
    main()
