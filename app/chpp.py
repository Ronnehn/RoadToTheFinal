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
    from requests_oauthlib import OAuth1Session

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
        raise CHPPError(f"Hattrick gaf geen request token ({e}). Klopt de callback-URL in je CHPP-instellingen?")
    return oauth.authorization_url(AUTHORIZE_URL), tok["oauth_token"], tok["oauth_token_secret"]


def finish_auth(request_token, request_secret, verifier, user=""):
    """Step 2: after the organiser approved on Hattrick, swap the request token for a permanent access token."""
    oauth = _session(request_token, request_secret, verifier=verifier)
    try:
        tok = oauth.fetch_access_token(ACCESS_TOKEN_URL, timeout=TIMEOUT)
    except Exception as e:
        raise CHPPError(f"Hattrick gaf geen access token ({e}). Probeer opnieuw te koppelen.")
    _set("token", tok["oauth_token"])
    _set("secret", tok["oauth_token_secret"])
    _set("user", user)
    _set("since", datetime.now().strftime("%d-%m-%Y %H:%M"))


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
        raise CHPPError(f"Hattrick is niet bereikbaar ({e}).")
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
    """The cup matches of one team, oldest first, as dicts."""
    out = []
    for m in matches_root.iter("Match"):
        if _int(m, "MatchType") != CUP_MATCH:
            continue
        if cup_level and _int(m, "CupLevel") not in (None, 0, cup_level):
            continue
        home, away = _int(m, "HomeTeam/HomeTeamID"), _int(m, "AwayTeam/AwayTeamID")
        if ht_id not in (home, away):
            continue
        is_home = home == ht_id
        out.append({"id": _int(m, "MatchID"), "date": m.findtext("MatchDate") or "", "status": m.findtext("Status") or "",
                    "home": is_home,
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


def fetch_round(teams, used_ids=(), cup_level=1):
    """Fetch the latest finished cup match for each team.

    teams: list of team dicts (id, name, ht_id) still in the cup.
    used_ids: Hattrick match IDs already stored for earlier rounds (skipped, so a week is never counted twice).
    Returns (rows, match_ids, notes, missing): rows/match_ids keyed by our team id.
    """
    used = {int(x) for x in used_ids if x}
    rows, match_ids, notes, missing = {}, {}, [], []

    def one_team(t):
        if not t.get("ht_id"):
            return t, None, None, ["geen Hattrick-ID ingevuld"]
        ht_id = int(t["ht_id"])
        cups = cup_matches(fetch("matches", teamID=ht_id, isYouth="false"), ht_id, cup_level)
        done = [m for m in cups if m["status"].upper() == "FINISHED" and m["id"] not in used]
        if not done:
            return t, None, None, ["geen nieuwe gespeelde bekerwedstrijd gevonden"]
        m = done[-1]
        row, n = row_from_details(fetch("matchdetails", matchID=m["id"], sourceSystem="hattrick", matchEvents="true"),
                                  ht_id, m["opp"])
        if row["dec"] == "penalties" and row["pf"] is None:
            # who went through? a later (upcoming) cup match means they won
            later = [c for c in cups if c["date"] > m["date"]]
            n.append("door naar de volgende ronde" if later else "lijkt uitgeschakeld (geen volgende bekerwedstrijd)")
        row["date"] = m["date"][:16]
        return t, row, m["id"], n

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_safe(one_team), teams))
    dates = {}
    for t, row, mid, n in results:
        if row is None:
            missing.append(t["name"])
            notes += [f"{t['name']}: {x}" for x in n]
            continue
        rows[t["id"]], match_ids[t["id"]] = row, mid
        dates.setdefault(row["date"][:10], []).append(t["name"])
        notes += [f"{t['name']}: {x}" for x in n]
    if len(dates) > 1:
        notes.append("Let op: niet alle wedstrijden zijn op dezelfde dag gespeeld ("
                     + "; ".join(f"{d}: {len(v)} teams" for d, v in sorted(dates.items())) + "). Controleer de ronde.")
    return rows, match_ids, notes, missing


def _safe(fn):
    def run(t):
        try:
            return fn(t)
        except CHPPError as e:
            return t, None, None, [str(e)]
        except Exception as e:   # never let one team break the whole fetch
            return t, None, None, [f"onverwachte fout ({type(e).__name__})"]
    return run
