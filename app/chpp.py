"""Hattrick CHPP: fetch this week's cup results straight from Hattrick.

How it works
- The app's CHPP keys come from the Render environment (CHPP_CONSUMER_KEY / CHPP_CONSUMER_SECRET),
  never from the code.
- One organiser connects their Hattrick account once (OAuth 1.0a). Hattrick's access token never expires
  until it is revoked, so it is kept in the rtf_chpp table (not in rtf_settings, so it never reaches a page).
- Every team in the game gets its Hattrick team ID (Organisatie → Hattrick).
- "Ophalen uit Hattrick" reads, for every team still in the cup, its latest finished cup match (matches.xml)
  and the match details (matchdetails.xml) to see whether it went to extra time or penalties.
  The result fills the normal "Uitslagen" form; the organiser checks it and publishes as usual.

Only read access is used (no scope), which is all this app needs.
"""
import os
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import db

CONSUMER_KEY = os.getenv("CHPP_CONSUMER_KEY", "").strip()
CONSUMER_SECRET = os.getenv("CHPP_CONSUMER_SECRET", "").strip()
CALLBACK_URL = os.getenv("CHPP_CALLBACK_URL", "").strip()   # optional; otherwise <site>/admin/chpp/callback

REQUEST_TOKEN_URL = "https://chpp.hattrick.org/oauth/request_token.ashx"
AUTHORIZE_URL = "https://chpp.hattrick.org/oauth/authorize.aspx"
ACCESS_TOKEN_URL = "https://chpp.hattrick.org/oauth/access_token.ashx"
CHECK_TOKEN_URL = "https://chpp.hattrick.org/oauth/check_token.ashx"
INVALIDATE_TOKEN_URL = "https://chpp.hattrick.org/oauth/invalidate_token.ashx"
API_URL = "https://chpp.hattrick.org/chppxml.ashx"

VERSIONS = {"matches": "2.8", "matchdetails": "3.1", "teamdetails": "3.7"}
CUP_MATCH = 3                      # MatchType 3 = cup match
SHOOTOUT_GOAL = {55, 56, 57}       # penalty contest: goal
SHOOTOUT_MISS = {58, 59}           # penalty contest: no goal
TIMEOUT = 20


class CHPPError(Exception):
    pass


def _short(e):
    """A readable one-line version of an error from Hattrick (it sometimes sends a whole HTML page)."""
    import re
    text = str(e)
    code = re.search(r"code (\d{3})", text)
    if code and code.group(1) == "401":
        return "Hattrick weigert de sleutels (401). Kloppen CHPP_CONSUMER_KEY en CHPP_CONSUMER_SECRET op Render?"
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:200] + ("…" if len(text) > 200 else "")


# ---------- configuration & token storage ----------
def configured():
    return bool(CONSUMER_KEY and CONSUMER_SECRET)


def _get(key):
    row = db.one("SELECT value FROM rtf_chpp WHERE key = ?", (key,))
    return row["value"] if row else None


def _set(key, value):
    db.execute("INSERT INTO rtf_chpp (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
               (key, value))


def status():
    """What the organiser page shows: configured? connected? as whom, since when?"""
    return {"configured": configured(), "connected": bool(_get("token") and _get("secret")),
            "user": _get("user") or "", "since": _get("since") or ""}


def _session(token=None, secret=None, **kw):
    try:
        from requests_oauthlib import OAuth1Session
    except ImportError:
        raise CHPPError("De bibliotheek requests-oauthlib ontbreekt op de server. Staat die in requirements.txt?")

    if not configured():
        raise CHPPError("De CHPP-sleutels ontbreken (CHPP_CONSUMER_KEY en CHPP_CONSUMER_SECRET op Render).")
    return OAuth1Session(CONSUMER_KEY, client_secret=CONSUMER_SECRET, resource_owner_key=token,
                         resource_owner_secret=secret, **kw)


# ---------- OAuth: connect once ----------
def start_auth(callback_url):
    """Step 1: get a request token. Returns (authorize_url, request_token, request_secret)."""
    oauth = _session(callback_uri=CALLBACK_URL or callback_url)
    try:
        tok = oauth.fetch_request_token(REQUEST_TOKEN_URL, timeout=TIMEOUT)
    except Exception as e:
        raise CHPPError(f"Hattrick gaf geen request token: {_short(e)}")
    return oauth.authorization_url(AUTHORIZE_URL), tok["oauth_token"], tok["oauth_token_secret"]


def finish_auth(request_token, request_secret, verifier, user=""):
    """Step 2: after the organiser approved on Hattrick, swap the request token for a permanent access token."""
    oauth = _session(request_token, request_secret, verifier=verifier)
    try:
        tok = oauth.fetch_access_token(ACCESS_TOKEN_URL, timeout=TIMEOUT)
    except Exception as e:
        raise CHPPError(f"Hattrick gaf geen access token: {_short(e)} Probeer opnieuw te koppelen.")
    _set("token", tok["oauth_token"])
    _set("secret", tok["oauth_token_secret"])
    _set("user", user)
    from zoneinfo import ZoneInfo
    _set("since", datetime.now(ZoneInfo("Europe/Amsterdam")).strftime("%d-%m-%Y %H:%M"))


def disconnect():
    token, secret = _get("token"), _get("secret")
    if token and secret and configured():
        try:
            _session(token, secret).get(INVALIDATE_TOKEN_URL, timeout=TIMEOUT)
        except Exception:
            pass   # forget it locally anyway
    db.execute("DELETE FROM rtf_chpp")


# ---------- reading CHPP files ----------
def fetch(file, **params):
    """Download one CHPP xml file and return its root element (HattrickData)."""
    token, secret = _get("token"), _get("secret")
    if not (token and secret):
        raise CHPPError("Nog niet gekoppeld met Hattrick.")
    params = {"file": file, "version": VERSIONS.get(file, ""), **{k: v for k, v in params.items() if v is not None}}
    try:
        r = _session(token, secret).get(API_URL, params=params, timeout=TIMEOUT)
    except Exception as e:
        raise CHPPError(f"Hattrick is niet bereikbaar ({_short(e)}).")
    if r.status_code == 401:
        raise CHPPError("Hattrick weigert de koppeling (ingetrokken?). Koppel opnieuw via het menu → Hattrick.")
    if r.status_code != 200:
        raise CHPPError(f"Hattrick gaf fout {r.status_code} voor {file}.")
    return parse_xml(r.content, file)


def parse_xml(content, file=""):
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        raise CHPPError(f"Hattrick stuurde onleesbare data voor {file}.")
    if root.findtext("FileName", "").lower().startswith("chpperror") or root.find("ErrorCode") is not None:
        raise CHPPError(f"Hattrick-fout bij {file}: {root.findtext('Error') or root.findtext('ErrorCode')}")
    return root


def _int(el, path, default=None):
    v = el.findtext(path) if el is not None else None
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def team_name(ht_id):
    """Name of a Hattrick team, to check a typed team ID."""
    root = fetch("teamdetails", teamID=ht_id)
    for team in root.iter("Team"):
        if _int(team, "TeamID") == int(ht_id):
            return team.findtext("TeamName") or ""
    return root.findtext(".//TeamName") or ""


# ---------- turning matches into result rows ----------
def cup_matches(matches_root, ht_id, cup_level=1):
    """The cup matches of one team, oldest first, as dicts. cup_level=None keeps every cup."""
    out = []
    for m in matches_root.iter("Match"):
        if _int(m, "MatchType") != CUP_MATCH:
            continue
        level = _int(m, "CupLevel")
        if cup_level and level not in (None, 0, cup_level):
            continue
        home, away = _int(m, "HomeTeam/HomeTeamID"), _int(m, "AwayTeam/AwayTeamID")
        if ht_id not in (home, away):
            continue
        is_home = home == ht_id
        out.append({"id": _int(m, "MatchID"), "date": m.findtext("MatchDate") or "", "status": m.findtext("Status") or "",
                    "home": is_home, "level": level, "level_index": _int(m, "CupLevelIndex"),
                    "opp": m.findtext("AwayTeam/AwayTeamName" if is_home else "HomeTeam/HomeTeamName") or "",
                    "gf": _int(m, "HomeGoals" if is_home else "AwayGoals"),
                    "ga": _int(m, "AwayGoals" if is_home else "HomeGoals")})
    out.sort(key=lambda x: x["date"])
    return out


def row_from_details(details_root, ht_id, opp=""):
    """Score, extra time and shoot-out of one match from matchdetails.xml, from ht_id's side.

    Returns (row, notes). row has the same fields as the Uitslagen form: gf, ga, dec, etf, eta, pf, pa, opp.
    """
    notes = []
    match = details_root.find("Match")
    if match is None:
        raise CHPPError("matchdetails zonder wedstrijd")
    home_id = _int(match, "HomeTeam/HomeTeamID")
    is_home = home_id == ht_id
    gf = _int(match, "HomeTeam/HomeGoals" if is_home else "AwayTeam/AwayGoals")
    ga = _int(match, "AwayTeam/AwayGoals" if is_home else "HomeTeam/HomeGoals")
    if gf is None or ga is None:
        raise CHPPError("nog geen uitslag")
    opp = opp or match.findtext("AwayTeam/AwayTeamName" if is_home else "HomeTeam/HomeTeamName") or ""

    # goals in extra time: MatchPart 3 (fallback: minute > 90 when MatchPart is missing)
    etf = eta = 0
    for g in match.iter("Goal"):
        part, minute = _int(g, "MatchPart"), _int(g, "ScorerMinute", 0)
        in_et = part == 3 if part is not None else minute > 90
        if in_et:
            if _int(g, "ScorerTeamID") == ht_id:
                etf += 1
            else:
                eta += 1
    level_after_90 = (gf - etf) == (ga - eta)

    pf = pa = None
    if gf != ga:
        dec = "extra" if level_after_90 and (etf or eta) else "regular"
    else:
        dec = "penalties"
        scored = {True: 0, False: 0}
        taken = 0
        for ev in match.iter("Event"):
            t = _int(ev, "EventTypeID")
            if t in SHOOTOUT_GOAL or t in SHOOTOUT_MISS:
                taken += 1
                if t in SHOOTOUT_GOAL:
                    scored[_int(ev, "SubjectTeamID") == ht_id] += 1
        if taken and scored[True] != scored[False]:
            pf, pa = scored[True], scored[False]
        else:
            notes.append("shoot-out niet gevonden in Hattrick: vul de strafschoppen in")
    return {"opp": opp[:60], "gf": gf, "ga": ga, "dec": dec, "etf": etf, "eta": eta, "pf": pf, "pa": pa}, notes


def details_summary(details_root, ht_id):
    """What the test page shows about one match: every goal, and the events from minute 89 on
    (extra time and the shoot-out), so we can see how Hattrick reported them."""
    match = details_root.find("Match")
    if match is None:
        return {}
    goals = [{"min": _int(g, "ScorerMinute"), "part": _int(g, "MatchPart"), "ours": _int(g, "ScorerTeamID") == ht_id}
             for g in match.iter("Goal")]
    late = [{"type": _int(ev, "EventTypeID"), "min": _int(ev, "Minute"), "part": _int(ev, "MatchPart"),
             "ours": _int(ev, "SubjectTeamID") == ht_id}
            for ev in match.iter("Event") if (_int(ev, "Minute", 0) or 0) >= 89]
    return {"goals": goals, "late_events": late, "added_minutes": _int(match, "AddedMinutes")}


def _norm(name):
    return " ".join("".join(ch.lower() if ch.isalnum() else " " for ch in (name or "")).split())


def inspect_team(t, used=(), cup_level=1, already=None, detail=False):
    """Everything about one team's latest cup match. The button and the test page both use this.

    already: {"round": n, "opp": name, "gf": x, "ga": y} = the team's match in the last entered round when that
    round has no Hattrick match IDs (typed or pasted). If Hattrick's latest match is that same match, it is skipped.
    Returns a dict with: row, match_id, notes, error, and (detail=True) cups and summary.
    """
    rec = {"team": t, "row": None, "match_id": None, "notes": [], "error": None, "cups": [], "summary": {}}
    if not t.get("ht_id"):
        rec["error"] = "geen Hattrick-ID ingevuld"
        return rec
    try:
        ht_id = int(t["ht_id"])
        root = fetch("matches", teamID=ht_id, isYouth="false")
        if detail:
            rec["cups"] = cup_matches(root, ht_id, None)
        cups = cup_matches(root, ht_id, cup_level)
        if not cups:
            rec["error"] = ("geen bekerwedstrijden gevonden" if not rec["cups"] and detail
                            else "geen bekerwedstrijden van deze beker gevonden (klopt 'Welke beker'?)")
            return rec
        done = [m for m in cups if m["status"].upper() == "FINISHED" and m["id"] not in set(used)]
        if not done:
            rec["error"] = "geen nieuwe gespeelde bekerwedstrijd gevonden"
            return rec
        m = done[-1]
        if already and _norm(already.get("opp")) == _norm(m["opp"]) and (already.get("gf"), already.get("ga")) == (m["gf"], m["ga"]):
            rec["error"] = (f"de laatste gespeelde bekerwedstrijd ({m['date'][:10]} tegen {m['opp']}) "
                            f"staat al in ronde {already['round']}")
            return rec
        details = fetch("matchdetails", matchID=m["id"], sourceSystem="hattrick", matchEvents="true")
        row, notes = row_from_details(details, ht_id, m["opp"])
        if row["dec"] == "penalties" and row["pf"] is None:
            later = [c for c in cups if c["date"] > m["date"]]
            notes.append("door naar de volgende ronde" if later else "lijkt uitgeschakeld (geen volgende bekerwedstrijd)")
        row["date"] = m["date"][:16]
        rec.update(row=row, match_id=m["id"], notes=notes)
        if detail:
            rec["summary"] = details_summary(details, ht_id)
            rec["chosen"] = m
    except CHPPError as e:
        rec["error"] = str(e)
    except Exception as e:   # never let one team break the whole fetch
        rec["error"] = f"onverwachte fout ({type(e).__name__}: {str(e)[:120]})"
    return rec


def inspect_round(teams, used_ids=(), cup_level=1, already=None, detail=False):
    """inspect_team for every team, 6 at a time. already: {team_id: {...}} (see inspect_team)."""
    used = {int(x) for x in used_ids if x}
    already = already or {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(lambda t: inspect_team(t, used, cup_level, already.get(t["id"]), detail), teams))


def fetch_round(teams, used_ids=(), cup_level=1, already=None):
    """For the button: rows to fill the Uitslagen form.
    Returns (rows, match_ids, notes, missing): rows/match_ids keyed by our team id."""
    rows, match_ids, notes, missing = {}, {}, [], []
    dates = {}
    for rec in inspect_round(teams, used_ids, cup_level, already):
        t = rec["team"]
        if rec["row"] is None:
            missing.append(t["name"])
            notes.append(f"{t['name']}: {rec['error']}")
            continue
        rows[t["id"]], match_ids[t["id"]] = rec["row"], rec["match_id"]
        dates.setdefault(rec["row"]["date"][:10], []).append(t["name"])
        notes += [f"{t['name']}: {x}" for x in rec["notes"]]
    if len(dates) > 1:
        notes.append("Let op: niet alle wedstrijden zijn op dezelfde dag gespeeld ("
                     + "; ".join(f"{d}: {len(v)} teams" for d, v in sorted(dates.items())) + "). Controleer de ronde.")
    return rows, match_ids, notes, missing
