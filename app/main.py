import hmac
import os
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from . import chpp, db, game
from .version import CHANGES, DATE as VERSION_DATE, VERSION
from .game import GROUPS, State

BASE_DIR = Path(__file__).resolve().parent.parent
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")


def admin_accounts():
    """Organiser accounts from the environment (never stored in the code):
    ADMIN_USERS="name1:password1;name2:password2" and/or ADMIN_USERNAME + ADMIN_PASSWORD."""
    accounts = {}
    for part in os.getenv("ADMIN_USERS", "").split(";"):
        if ":" in part:
            u, p = part.split(":", 1)
            if u.strip() and p:
                accounts[u.strip().lower()] = p
    if ADMIN_PASSWORD:
        accounts.setdefault(ADMIN_USERNAME.strip().lower(), ADMIN_PASSWORD)
    return accounts
SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me")
ON_RENDER = bool(os.getenv("RENDER"))
MAX_LOGO = 2 * 1024 * 1024

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY, same_site="lax", https_only=ON_RENDER, max_age=60 * 60 * 12)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")
# CHPP logo: Hattrick's official logo at static/chpp.svg (a .png/.gif works too); until then the footer shows text only
CHPP_LOGO = next((f"/static/{n}" for n in ("chpp.svg", "chpp.png", "chpp.gif", "chpp.jpg")
                  if os.path.exists(os.path.join(os.path.dirname(__file__), "..", "static", n))), "")
templates.env.globals["CHPP_LOGO"] = CHPP_LOGO
templates.env.globals.update(split_forum=game.split_forum, forum_len=game.forum_len, forum_limit_now=game.forum_limit,
                             forum_entry_text=game.forum_entry_text, forum_entry_markup=game.forum_entry_markup, crest=game.crest, nl=game.nl, out_text=game.out_text, match_text=game.match_text, match_result=game.match_result, GROUPS=GROUPS,
                             RESULT_LABEL=game.RESULT_LABEL, BASE=game.BASE,
                             VERSION=VERSION, VERSION_DATE=VERSION_DATE, CHANGES=CHANGES)


def seed_players_once():
    """Add the season 85 players the first time the site starts with an empty game."""
    if game.settings().get("seeded_season_85") == "1":
        return
    if db.one("SELECT id FROM rtf_entries LIMIT 1"):
        game.set_setting("seeded_season_85", "1")
        return
    from .seed_players import SEASON_85
    s = State()
    added = 0
    for r in game.parse_entries_text(SEASON_85, s):
        if not r["ok"] or r.get("clash"):
            continue
        try:
            db.execute(f"INSERT INTO rtf_entries (name, name_key, combo_key, {', '.join('g' + g for g in GROUPS)}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (r["name"][:40], game.norm(r["name"]), r["key"], *[r["picks"][g]["id"] for g in GROUPS]))
            added += 1
        except Exception:
            pass
    game.set_setting("seeded_season_85", "1")
    print(f"Season 85: {added} players added.")


def fix_names_once():
    """One-time typo fix asked for by the organiser: Robbie's -> Ribbie's."""
    if game.settings().get("fixed_ribbie_name") == "1":
        return
    old = db.one("SELECT id, name FROM rtf_entries WHERE name_key IN ('robbies', 'robbie') ORDER BY name_key DESC")
    if old and not db.one("SELECT id FROM rtf_entries WHERE name_key = ?", (game.norm(old["name"].replace("Robbie", "Ribbie")),)):
        new = old["name"].replace("Robbie", "Ribbie")
        db.execute("UPDATE rtf_entries SET name = ?, name_key = ? WHERE id = ?", (new, game.norm(new), old["id"]))
        print(f"Renamed {old['name']} -> {new}")
    game.set_setting("fixed_ribbie_name", "1")


def fix_self_opponents_once():
    """One-time fix: matches saved with the team itself as opponent (the old reader took "Glamour&Pain" for A.I.).
    Only Glamour&Pain - A.I. is known; any other such row is reported in the log, not changed."""
    if game.settings().get("fixed_self_opponents") == "1":
        return
    known = {"ai": "Glamour&Pain"}
    for m in db.query("SELECT m.round, m.team_id, m.opp, t.name FROM rtf_matches m JOIN rtf_teams t ON t.id = m.team_id"):
        if game.norm(m["opp"] or "") != game.norm(m["name"]):
            continue
        right = known.get(game.norm(m["name"]))
        if right:
            db.execute("UPDATE rtf_matches SET opp = ? WHERE round = ? AND team_id = ?", (right, m["round"], m["team_id"]))
            db.execute("UPDATE rtf_outs SET opp = ? WHERE team_id = ? AND round = ? AND opp = ?",
                       (right, m["team_id"], m["round"], m["opp"]))
            print(f"Round {m['round']}: opponent of {m['name']} set to {right}")
        else:
            print(f"Round {m['round']}: {m['name']} has itself as opponent; fix it by entering the round again")
    game.set_setting("fixed_self_opponents", "1")


@app.on_event("startup")
def startup():
    db.init_db()
    seed_players_once()
    fix_names_once()
    fix_self_opponents_once()
    if not admin_accounts():
        print("WARNING: no organiser accounts (set ADMIN_USERS or ADMIN_PASSWORD); the organiser login is disabled.")


def is_admin(request):
    return bool(request.session.get("admin"))


def page(request, template, status_code=200, **ctx):
    ctx.setdefault("state", None)
    ctx.setdefault("BASE", game.base_table())
    ctx.setdefault("self_signup", game.self_signup())
    ctx.setdefault("chpp_status", chpp.status() if is_admin(request) else {})
    ctx.update(is_admin=is_admin(request), admin_user=request.session.get("admin_user", ""), picks_open=game.picks_open(), deadline_label=game.deadline_label(),
               deadline_iso=game.deadline().isoformat(), active_tab=ctx.get("active_tab", ""))
    return templates.TemplateResponse(request, template, ctx, status_code=status_code)


def pick_round(state, request):
    try:
        r = int(request.query_params.get("round", ""))
    except ValueError:
        r = None
    return r if r in state.rounds else state.last_round


# ---------------- public ----------------
def board_context(s, rnd, hide):
    rows = s.standings(rnd) if rnd else []
    prev = s.standings(rnd - 1) if rnd and (rnd - 1) in s.rounds else []
    return dict(state=s, rnd=rnd, rows=rows, prev_rank={e["id"]: e["rank"] for e in prev},
                prev_score={e["id"]: e["score"] for e in prev},
                ko_now=[t for t in s.teams if s.outs.get(t["id"]) and s.outs[t["id"]]["round"] == rnd],
                ko_before=[t for t in s.teams if s.outs.get(t["id"]) and s.outs[t["id"]]["round"] < rnd],
                hide=hide, still_in=len(s.active_after(rnd)) if rnd else len(s.teams))


@app.get("/admin/simulate", response_class=HTMLResponse)
def simulate(request: Request):
    require_admin(request)
    s = State()
    q = request.query_params
    real_last = s.last_round

    def num(k, default, lo, hi):
        try:
            return max(lo, min(hi, int(q.get(k, default))))
        except ValueError:
            return default
    start = num("start", real_last + 1 if real_last else 1, 1, game.MAX_ROUNDS)
    n = num("rounds", 5, 1, game.MAX_ROUNDS)
    seed = num("seed", 2026, 0, 10**9)
    sim = game.simulate(s, start, n, seed, game.settings())
    rnd = pick_round(s, request)
    ctx = board_context(s, rnd, False)
    players_bb, teams_bb, kos_bb = game.forum_tables(s, rnd) if rnd and s.entries else ("", "", "")
    ctx.update(forum_players=players_bb, forum_teams=teams_bb, forum_kos=kos_bb, leaders=s.leaders())
    return page(request, "admin/simulate.html", active_tab="simulate", start=start, n=n, seed=seed, sim=sim,
                real_last=real_last, **ctx)


@app.get("/", response_class=HTMLResponse)
def leaderboard(request: Request):
    s = State()
    rnd = pick_round(s, request)
    hide = game.picks_open() and not is_admin(request)
    rows = s.standings(rnd) if rnd else []
    prev = s.standings(rnd - 1) if rnd and (rnd - 1) in s.rounds else []
    prev_rank = {e["id"]: e["rank"] for e in prev}
    prev_score = {e["id"]: e["score"] for e in prev}
    ko_now = [t for t in s.teams if s.outs.get(t["id"]) and s.outs[t["id"]]["round"] == rnd]
    ko_before = [t for t in s.teams if s.outs.get(t["id"]) and s.outs[t["id"]]["round"] < rnd]
    return page(request, "leaderboard.html", state=s, rnd=rnd, rows=rows, prev_rank=prev_rank, prev_score=prev_score, leaders=s.leaders(),
                ko_now=ko_now, ko_before=ko_before, hide=hide, active_tab="leaderboard",
                still_in=len(s.active_after(rnd)) if rnd else len(s.teams))


@app.get("/teams", response_class=HTMLResponse)
def teams_page(request: Request):
    s = State()
    rnd = pick_round(s, request)
    order = request.query_params.get("order") or request.session.get("team_order") or "cup"
    if order not in game.TEAM_ORDERS:
        order = "cup"
    request.session["team_order"] = order          # remembered for the next visit
    rows = s.team_table(rnd, order) if rnd else [{**t, "pts": None, "rank": i + 1} for i, t in enumerate(s.teams)]
    prev = {t["id"]: t for t in s.team_table(rnd - 1, order)} if rnd and (rnd - 1) in s.rounds else {}
    hide = game.picks_open() and not is_admin(request)
    return page(request, "teams.html", state=s, rnd=rnd, rows=rows, prev=prev, hide=hide, active_tab="teams",
                order=order, orders=game.TEAM_ORDERS)


@app.get("/uitslagen", response_class=HTMLResponse)
def results_public(request: Request):
    """Every team's match of a round (as the organiser entered it), its points and how its average changed."""
    s = State()
    rnd = pick_round(s, request)
    rows = []
    if rnd:
        prev = s.rounds.get(rnd - 1, {})
        played = s.matches.get(rnd, {})
        for t in s.teams:
            if (rnd - 1) in s.rounds and s.is_out(t["id"], rnd - 1):
                continue                                    # already out before this round: no match
            m = played.get(t["id"])
            avg, pv = s.rounds[rnd].get(t["id"]), prev.get(t["id"])
            rows.append({"team": t, "m": m, "avg": avg, "prev": pv, "out": s.is_out(t["id"], rnd),
                         "diff": (avg - pv) if (avg is not None and pv is not None) else None})
        rows.sort(key=lambda r: (r["out"], -(r["m"]["points"] if r["m"] and r["m"].get("points") is not None else -1e12),
                                 -(r["avg"] or 0), game.alpha(r["team"]["name"])))
    return page(request, "uitslagen.html", state=s, rnd=rnd, rows=rows, active_tab="uitslagen",
                has_matches=bool(s.matches.get(rnd)), win=game.base_table().get(rnd))


def editing_entry(request):
    eid = request.session.get("entry")
    return db.one("SELECT * FROM rtf_entries WHERE id = ?", (eid,)) if eid else None


@app.get("/pick", response_class=HTMLResponse)
def pick_form(request: Request):
    if not game.self_signup() and not is_admin(request):
        return page(request, "message.html", title="De organisatie voert alle inzendingen in",
                    text="Dit jaar voert de organisatie ieders zes teams in. Zet je keuze in het forumtopic; na de deadline zie je hem hier terug.")
    s = State()
    e = editing_entry(request)
    form = {"name": e["name"], **{f"g{g}": e[f"g{g}"] for g in GROUPS}} if e else {}
    return page(request, "pick.html", state=s, active_tab="pick", error=None, form=form, avail=None, editing=e)


@app.get("/pick/new")
def pick_new(request: Request):
    request.session.pop("entry", None)
    return RedirectResponse("/pick", 303)


@app.get("/pick/change", response_class=HTMLResponse)
def change_form(request: Request):
    if not game.self_signup():
        return RedirectResponse("/pick", 303)
    return page(request, "change.html", active_tab="pick", error=None, name="")


_pin_fails: dict[str, list[float]] = {}


@app.post("/pick/change", response_class=HTMLResponse)
async def change_login(request: Request):
    if not game.self_signup():
        return RedirectResponse("/pick", 303)
    form = await request.form()
    name = " ".join((form.get("name") or "").split())
    pin = (form.get("pin") or "").strip()
    ip = request.client.host if request.client else "?"
    now = time.time()
    recent = [t for t in _pin_fails.get(ip, []) if now - t < 600]
    if not game.picks_open():
        return page(request, "change.html", active_tab="pick", error=f"Inschrijven is gesloten sinds {game.deadline_label()}.", name=name)
    if len(recent) >= 8:
        return page(request, "change.html", active_tab="pick", error="Te vaak fout geprobeerd. Wacht 10 minuten.", name=name)
    e = db.one("SELECT * FROM rtf_entries WHERE name_key = ?", (game.norm(name),))
    if not e or not game.check_pin(pin, e.get("pin_hash")):
        _pin_fails[ip] = recent + [now]
        time.sleep(1)
        msg = "Naam of pincode klopt niet." if not e or e.get("pin_hash") else "Deze inzending heeft geen pincode. Vraag de organisatie om hem aan te passen."
        return page(request, "change.html", active_tab="pick", error=msg, name=name)
    request.session["entry"] = e["id"]
    return RedirectResponse("/pick", 303)


@app.post("/api/check")
async def api_check(request: Request):
    if not game.self_signup() and not is_admin(request):
        raise HTTPException(403)
    data = await request.json()
    s = State()
    picks = {}
    for g in GROUPS:
        try:
            tid = int((data.get("picks") or {}).get(g) or 0)
        except (TypeError, ValueError):
            tid = 0
        if tid and s.by_id.get(tid, {}).get("grp") == g:
            picks[g] = tid
    e = editing_entry(request)
    return JSONResponse(game.availability(s, picks, e["combo_key"] if e else None))


@app.post("/api/random")
async def api_random(request: Request):
    """A random free six: keeps the groups the player already picked and fills the rest."""
    import random
    if not game.self_signup() and not is_admin(request):
        raise HTTPException(403)
    data = await request.json()
    s = State()
    keep = {}
    for g in GROUPS:
        try:
            tid = int((data.get("picks") or {}).get(g) or 0)
        except (TypeError, ValueError):
            tid = 0
        if tid and s.by_id.get(tid, {}).get("grp") == g and not s.is_out(tid, s.last_round):
            keep[g] = tid
    if len(keep) == 6:
        keep = {}   # everything picked already: start over with a fully random six
    e = editing_entry(request)
    taken = game.taken_keys() - ({e["combo_key"]} if e else set())
    options = {g: [t["id"] for t in s.teams if t["grp"] == g and not s.is_out(t["id"], s.last_round)] for g in GROUPS}
    for _ in range(500):
        picks = {g: keep.get(g) or random.choice(options[g]) for g in GROUPS}
        if game.combo_key([picks[g] for g in GROUPS]) not in taken:
            return JSONResponse({"picks": picks})
    return JSONResponse({"error": "Met de teams die je al koos is geen vrije combinatie meer over. Maak een groep leeg en probeer opnieuw."}, status_code=409)


_recent_posts: dict[str, list[float]] = {}


@app.post("/pick", response_class=HTMLResponse)
async def pick_submit(request: Request):
    if not game.self_signup() and not is_admin(request):
        raise HTTPException(403)
    form = await request.form()
    s = State()
    ip = request.client.host if request.client else "?"
    now = time.time()
    recent = [t for t in _recent_posts.get(ip, []) if now - t < 60]
    name = " ".join((form.get("name") or "").split())[:40]
    picks = {}
    for g in GROUPS:
        try:
            tid = int(form.get(f"g{g}") or 0)
        except ValueError:
            tid = 0
        if tid and s.by_id.get(tid, {}).get("grp") == g:
            picks[g] = tid
    editing = editing_entry(request)
    if editing and not is_admin(request):
        name = editing["name"]
    pin = (form.get("pin") or "").strip()
    ctx = dict(state=s, active_tab="pick", form={"name": name, **{f"g{g}": picks.get(g) for g in GROUPS}}, avail=None, editing=editing)

    def fail(msg, avail=None):
        return page(request, "pick.html", error=msg, status_code=400, **{**ctx, "avail": avail})

    if len(recent) >= 10:
        return fail("Te veel pogingen vanaf deze verbinding. Wacht een minuut en probeer opnieuw.")
    _recent_posts[ip] = recent + [now]
    if not game.picks_open() and not is_admin(request):
        return fail(f"Inschrijven is gesloten sinds {game.deadline_label()}.")
    if len(name) < 2:
        return fail("Vul een naam in (minstens 2 tekens).")
    if len(picks) < 6:
        return fail("Kies in elke groep één team.")
    if any(s.is_out(t, s.last_round) for t in picks.values()):
        return fail("Een van de teams ligt al uit de beker. Kies een ander team.")
    clash = db.one("SELECT id FROM rtf_entries WHERE name_key = ?", (game.norm(name),))
    if clash and (not editing or clash["id"] != editing["id"]):
        return fail(f"De naam “{name}” doet al mee. Gebruik een andere naam of voeg je Hattrick-teamnaam toe.")
    if not editing and not is_admin(request) and not (pin.isdigit() and 4 <= len(pin) <= 8):
        return fail("Kies een pincode van 4 tot 8 cijfers. Die heb je nodig om je teams voor de deadline te wijzigen.")
    if pin and not (pin.isdigit() and 4 <= len(pin) <= 8):
        return fail("Een pincode bestaat uit 4 tot 8 cijfers.")
    key = game.combo_key([picks[g] for g in GROUPS])
    avail = game.availability(s, picks, editing["combo_key"] if editing else None)
    if not avail["free"]:
        return fail("Iemand heeft precies deze zes teams al. Wissel één team voor een van de opties hieronder.", avail)
    if editing:
        try:
            sets = ", ".join(f"g{g} = ?" for g in GROUPS)
            params = [name, game.norm(name), key, *[picks[g] for g in GROUPS]]
            extra = ""
            if pin:
                extra = ", pin_hash = ?"
                params.append(game.hash_pin(pin))
            db.execute(f"UPDATE rtf_entries SET name = ?, name_key = ?, combo_key = ?, {sets}{extra} WHERE id = ?", (*params, editing["id"]))
        except Exception:
            return fail("Iemand stuurde net precies deze zes teams in. Wissel één team.",
                        game.availability(State(), picks, editing["combo_key"]))
        request.session.pop("entry", None)
        entry = db.one("SELECT * FROM rtf_entries WHERE id = ?", (editing["id"],))
        return page(request, "done.html", state=State(), entry=entry, active_tab="pick", changed=True, pin_set=bool(entry.get("pin_hash")))
    try:
        db.execute(f"INSERT INTO rtf_entries (name, name_key, combo_key, {', '.join('g' + g for g in GROUPS)}, pin_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (name, game.norm(name), key, *[picks[g] for g in GROUPS], game.hash_pin(pin) if pin else None))
    except Exception as e:  # UNIQUE constraint: someone submitted the same name or six a moment ago
        msg = str(e).lower()
        if "name_key" in msg:
            return fail(f"De naam “{name}” is net bezet. Gebruik een andere naam.")
        return fail("Iemand stuurde net precies deze zes teams in. Wissel één team voor een van de opties hieronder.",
                    game.availability(State(), picks))
    entry = db.one("SELECT * FROM rtf_entries WHERE combo_key = ?", (key,))
    return page(request, "done.html", state=State(), entry=entry, active_tab="pick", changed=False, pin_set=bool(pin))


@app.get("/files/{file_id}")
def get_file(file_id: int):
    f = db.one("SELECT filename, content_type, data FROM rtf_files WHERE id = ?", (file_id,))
    if not f:
        raise HTTPException(404)
    return Response(content=bytes(f["data"]), media_type=f["content_type"],
                    headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"})


def _info_ctx():
    st = game.settings()
    return {k: (st.get(k) or "").strip() or db.DEFAULT_SETTINGS[k] for k in ("contact", "maker", "email")}


@app.get("/privacy", response_class=HTMLResponse)
def privacy(request: Request):
    return page(request, "privacy.html", active_tab="privacy", **_info_ctx())


@app.get("/about", response_class=HTMLResponse)
@app.get("/over", response_class=HTMLResponse)
def about(request: Request):
    return page(request, "about.html", active_tab="about", **_info_ctx())


@app.get("/healthz")
def health():
    return {"ok": True, "version": VERSION}


@app.exception_handler(404)
async def not_found(request: Request, exc):
    return page(request, "message.html", status_code=404, title="Niet gevonden", text="Deze pagina bestaat niet.")


# ---------------- organiser ----------------
_fails: dict[str, list[float]] = {}


def require_admin(request):
    if not is_admin(request):
        raise HTTPException(303, headers={"Location": "/admin/login"})


@app.get("/admin/login", response_class=HTMLResponse)
def login_form(request: Request):
    return page(request, "admin/login.html", error=None)


@app.post("/admin/login", response_class=HTMLResponse)
async def login(request: Request):
    form = await request.form()
    ip = request.client.host if request.client else "?"
    now = time.time()
    recent = [t for t in _fails.get(ip, []) if now - t < 600]
    if len(recent) >= 5:
        return page(request, "admin/login.html", error="Te veel pogingen. Probeer het over 10 minuten opnieuw.")
    accounts = admin_accounts()
    user = (form.get("username") or "").strip().lower()
    expected = accounts.get(user, "")
    ok = bool(expected) and hmac.compare_digest((form.get("password") or "").encode(), expected.encode())
    if not ok:
        _fails[ip] = recent + [now]
        time.sleep(1)
        return page(request, "admin/login.html", error="Er zijn geen organisatie-accounts ingesteld op de server." if not accounts else "Gebruikersnaam of wachtwoord klopt niet.")
    request.session["admin"] = True
    request.session["admin_user"] = user
    return RedirectResponse("/admin", 303)


@app.get("/admin/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", 303)


@app.get("/admin", response_class=HTMLResponse)
def admin_home(request: Request):
    require_admin(request)
    s = State()
    return page(request, "admin/home.html", state=s, settings=game.settings(), msg=request.query_params.get("msg"),
                chpp=chpp.status())


@app.post("/admin/settings")
async def admin_settings(request: Request):
    require_admin(request)
    form = await request.form()
    dl = (form.get("deadline") or "").strip()
    try:
        datetime.fromisoformat(dl)
        game.set_setting("deadline", dl[:16])
    except ValueError:
        return RedirectResponse("/admin?msg=Die+deadline+is+geen+geldige+datum.", 303)
    game.set_setting("et_goals", "1" if form.get("et_goals") else "0")
    game.set_setting("self_signup", "1" if form.get("self_signup") else "0")
    import json
    table = {}
    for r in range(1, game.MAX_ROUNDS + 1):
        v = (form.get(f"win_{r}") or "").replace(".", "").replace(",", "").strip()
        if v.isdigit() and int(v) > 0:
            table[r] = int(v)
    if table:
        game.set_setting("points_table", json.dumps(table))
    game.set_setting("pen_goals", "1" if form.get("pen_goals") else "0")
    for key, limit in (("contact", 300), ("maker", 80)):
        v = " ".join((form.get(key) or "").split())[:limit]
        if v:
            game.set_setting(key, v)
    email = (form.get("email") or "").strip()[:120]
    if email:
        if "@" not in email or " " in email or email.startswith("@") or email.endswith("@"):
            return RedirectResponse("/admin?msg=" + quote_plus("Dat e-mailadres klopt niet."), 303)
        game.set_setting("email", email)
    return RedirectResponse("/admin?msg=Instellingen+opgeslagen.", 303)


@app.post("/admin/entries/{eid}/delete")
def delete_entry(request: Request, eid: int):
    require_admin(request)
    db.execute("DELETE FROM rtf_entries WHERE id = ?", (eid,))
    return RedirectResponse("/admin?msg=Speler+verwijderd.#players", 303)


@app.post("/admin/entries/{eid}/rename")
async def rename_entry(request: Request, eid: int):
    """Fix a player's name (e.g. a typo) without touching their six teams."""
    from urllib.parse import quote_plus
    require_admin(request)
    entry = db.one("SELECT * FROM rtf_entries WHERE id = ?", (eid,))
    if not entry:
        raise HTTPException(404)
    form = await request.form()
    name = " ".join((form.get("name") or "").split())[:40]
    back = lambda m: RedirectResponse(f"/admin?msg={quote_plus(m)}#players", 303)
    if len(name) < 2:
        return back("Een naam heeft minstens 2 tekens.")
    if name == entry["name"]:
        return back("Naam is niet veranderd.")
    clash = db.one("SELECT id, name FROM rtf_entries WHERE name_key = ? AND id != ?", (game.norm(name), eid))
    if clash:
        return back(f"De naam “{name}” is al in gebruik door {clash['name']}.")
    try:
        db.execute("UPDATE rtf_entries SET name = ?, name_key = ? WHERE id = ?", (name, game.norm(name), eid))
    except Exception:
        return back(f"De naam “{name}” is net bezet. Kies een andere naam.")
    return back(f"Naam gewijzigd: {entry['name']} → {name}.")


@app.get("/admin/entries/{eid}/forum", response_class=HTMLResponse)
def entry_forum(request: Request, eid: int):
    require_admin(request)
    entry = db.one("SELECT * FROM rtf_entries WHERE id = ?", (eid,))
    if not entry:
        raise HTTPException(404)
    return page(request, "done.html", state=State(), entry=entry, active_tab="admin", changed=False, pin_set=False, view_only=True)


@app.get("/admin/entries/{eid}/edit")
def edit_entry(request: Request, eid: int):
    require_admin(request)
    request.session["entry"] = eid
    return RedirectResponse("/pick", 303)


@app.get("/admin/forum", response_class=HTMLResponse)
def forum(request: Request):
    require_admin(request)
    s = State()
    rnd = pick_round(s, request)
    players, teams, kos = game.forum_tables(s, rnd) if rnd else ("", "", "")
    picks = game.forum_picks_table(s) if s.entries else ""
    limit = game.forum_limit()
    sp = lambda t: game.split_forum(t, limit)
    return page(request, "admin/forum.html", state=s, rnd=rnd, players=sp(players), teams=sp(teams), kos=sp(kos),
                picks=sp(picks), forum_limit=limit, active_tab="forum")


@app.post("/admin/forum/limit")
async def forum_limit(request: Request):
    require_admin(request)
    form = await request.form()
    v = (form.get("forum_limit") or "").replace(".", "").strip()
    if v.isdigit() and 200 <= int(v) <= 100000:
        game.set_setting("forum_limit", int(v))
    rnd = (form.get("round") or "").strip()
    return RedirectResponse("/admin/forum" + (f"?round={rnd}" if rnd.isdigit() else ""), 303)


@app.get("/admin/export.xlsx")
def export_xlsx(request: Request):
    require_admin(request)
    s = State()
    data = game.build_workbook(s)
    name = f"road_to_the_final_ronde_{s.last_round or 0}.xlsx"
    return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@app.get("/admin/import", response_class=HTMLResponse)
def import_form(request: Request):
    require_admin(request)
    return page(request, "admin/import.html", state=State(), text="", results=None, done=None, active_tab="admin")


@app.post("/admin/import", response_class=HTMLResponse)
async def import_preview(request: Request):
    require_admin(request)
    form = await request.form()
    s = State()
    text = form.get("text") or ""
    results = game.parse_entries_text(text, s)
    if form.get("action") != "import":
        return page(request, "admin/import.html", state=s, text=text, results=results, done=None, active_tab="admin")
    added, skipped = [], []
    for i, r in enumerate(results):
        if not form.get(f"take_{i}"):
            continue
        if not r["ok"] or r.get("clash") or r["already_in"]:
            skipped.append(r["name"])
            continue
        try:
            db.execute(f"INSERT INTO rtf_entries (name, name_key, combo_key, {', '.join('g' + g for g in GROUPS)}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (r["name"][:40], game.norm(r["name"]), r["key"], *[r["picks"][g]["id"] for g in GROUPS]))
            added.append(r["name"])
        except Exception:
            skipped.append(r["name"])
    return page(request, "admin/import.html", state=State(), text="", results=None, done={"added": added, "skipped": skipped},
                active_tab="admin")


@app.post("/admin/teams/{tid}")
async def update_team(request: Request, tid: int):
    require_admin(request)
    form = await request.form()
    name = " ".join((form.get("name") or "").split())
    if name:
        db.execute("UPDATE rtf_teams SET name = ? WHERE id = ?", (name, tid))
    up = form.get("logo")
    if up is not None and getattr(up, "filename", ""):
        data = await up.read()
        ctype = up.content_type or ""
        if data and len(data) <= MAX_LOGO and ctype in ("image/png", "image/jpeg", "image/webp", "image/gif"):
            fid = db.execute("INSERT INTO rtf_files (filename, content_type, data) VALUES (?, ?, ?)", (up.filename, ctype, data))
            db.execute("UPDATE rtf_teams SET logo_id = ? WHERE id = ?", (fid, tid))
        else:
            return RedirectResponse("/admin?msg=Een+logo+moet+een+PNG,+JPG,+WebP+of+GIF+onder+2+MB+zijn.#teams", 303)
    if form.get("remove_logo"):
        db.execute("UPDATE rtf_teams SET logo_id = NULL WHERE id = ?", (tid,))
    db.execute("DELETE FROM rtf_files WHERE id NOT IN (SELECT logo_id FROM rtf_teams WHERE logo_id IS NOT NULL)")
    return RedirectResponse("/admin?msg=Team+opgeslagen.#teams", 303)


@app.post("/admin/rounds/{rnd}/delete")
def delete_round(request: Request, rnd: int):
    require_admin(request)
    s = State()
    if rnd != s.last_round:
        return RedirectResponse("/admin?msg=Alleen+de+laatste+ronde+kan+worden+verwijderd.", 303)
    db.execute_many([("DELETE FROM rtf_rounds WHERE round = ?", (rnd,)), ("DELETE FROM rtf_outs WHERE round = ?", (rnd,)),
                     ("DELETE FROM rtf_matches WHERE round = ?", (rnd,))])
    return RedirectResponse(f"/admin?msg=Ronde+{rnd}+verwijderd.", 303)


# ---- results ----
@app.get("/admin/results", response_class=HTMLResponse)
def results_form(request: Request):
    require_admin(request)
    s = State()
    st = game.settings()
    mode = request.query_params.get("mode", "matches")
    if mode not in ("matches", "paste"):
        mode = "matches"
    edit = _edit_round(s, request.query_params.get("round"))
    if edit:
        ok, note = game.editable_round(s, edit)
        if not ok:
            return RedirectResponse("/admin?msg=" + quote_plus(note) + "#rondes", 303)
        rows = {tid: {**{k: m.get(k) for k in game.MATCH_FIELDS}, "opp": m.get("opp") or "", "ht_match_id": m.get("ht_match_id")}
                for tid, m in s.matches.get(edit, {}).items()}
        return page(request, "admin/results.html", state=s, settings=st, mode="matches", parsed=None, text="",
                    errors={}, rows=rows, next_round=edit, edit_round=edit, edit_note=note)
    return page(request, "admin/results.html", state=s, settings=st, mode=mode, parsed=None, text="",
                errors={}, rows=None, next_round=s.last_round + 1 if s.last_round else 1)


def _edit_round(s, value):
    """The round being corrected (an existing round), or None for entering the next round."""
    try:
        r = int(value)
    except (TypeError, ValueError):
        return None
    return r if r in s.rounds else None


@app.post("/admin/results/read", response_class=HTMLResponse)
async def results_read(request: Request):
    require_admin(request)
    form = await request.form()
    s = State()
    text = form.get("text") or ""
    parsed = game.parse_standings(text, s)
    problems = []
    if not game.base_table().get(parsed["round"]):
        problems.append(f"De puntentabel gaat tot ronde {game.MAX_ROUNDS}.")
    if s.round_list and parsed["prev"] is None and parsed["round"] != s.round_list[0]:
        problems.append(f"Ronde {parsed['round'] - 1} is er nog niet. Voer de rondes op volgorde in.")
    if parsed["missing"]:
        problems.append("Deze teams liggen nog in de beker maar ontbreken: " + ", ".join(t["name"] for t in parsed["missing"]) + ".")
    parsed["problems"] = problems
    return page(request, "admin/results.html", state=s, settings=game.settings(), mode="paste", parsed=parsed, text=text,
                errors={}, rows=None, next_round=s.last_round + 1 if s.last_round else 1)


@app.post("/admin/results/publish")
async def results_publish(request: Request):
    require_admin(request)
    form = await request.form()
    s = State()
    parsed = game.parse_standings(form.get("text") or "", s)
    if parsed["missing"] or not game.base_table().get(parsed["round"]):
        return RedirectResponse("/admin/results?msg=Lees+de+uitslagen+opnieuw+in.", 303)
    outs = {}
    for t in parsed["active"]:
        if form.get(f"ko_{t['id']}"):
            outs[t["id"]] = {"how": form.get(f"kohow_{t['id']}") or "regular", "opp": (form.get(f"koopp_{t['id']}") or "").strip()[:60]}
    game.save_round(s, parsed["round"], parsed["found"], outs)
    return RedirectResponse(f"/?round={parsed['round']}", 303)


@app.post("/admin/results/paste-matches", response_class=HTMLResponse)
async def results_paste_matches(request: Request):
    require_admin(request)
    form = await request.form()
    s = State()
    st = game.settings()
    edit = _edit_round(s, form.get("edit_round"))
    rnd = edit or (s.last_round + 1 if s.last_round else 1)
    prev = rnd - 1 if (rnd - 1) in s.rounds else None
    active = s.active_after(prev) if prev else s.teams
    text = form.get("text") or ""
    rows, unread, notes = game.parse_match_lines(text, s, {t["id"] for t in active})
    missing = [t["name"] for t in active if t["id"] not in rows]
    return page(request, "admin/results.html", state=s, settings=st, mode="matches", parsed=None, text="",
                errors={}, rows=rows, next_round=rnd, paste_text=text, paste_report={"read": len(rows), "unread": unread,
                "notes": notes, "missing": missing}, edit_round=edit, edit_note=game.editable_round(s, edit)[1] if edit else "")


def _int(v):
    try:
        return max(0, int(v)) if v not in (None, "") else None
    except ValueError:
        return None


@app.post("/admin/results/matches", response_class=HTMLResponse)
async def results_matches(request: Request):
    require_admin(request)
    form = await request.form()
    s = State()
    st = game.settings()
    edit = _edit_round(s, form.get("edit_round"))
    rnd = edit or (s.last_round + 1 if s.last_round else 1)
    prev = rnd - 1 if (rnd - 1) in s.rounds else None
    active = s.active_after(prev) if prev else s.teams
    rows, errors, avgs, outs, matches = {}, {}, {}, {}, {}
    for t in active:
        tid = t["id"]
        r = {"opp": (form.get(f"opp_{tid}") or "").strip()[:60], "dec": form.get(f"dec_{tid}") or "regular",
             **{k: _int(form.get(f"{k}_{tid}")) for k in ("gf", "ga", "etf", "eta", "pf", "pa")},
             "ht_match_id": _int(form.get(f"htm_{tid}"))}
        rows[tid] = r
        try:
            res = game.compute_match(r, rnd, s.rounds.get(prev, {}).get(tid) if prev else 0,
                                     s.played.get(prev, {}).get(tid) if prev else 0, st)
        except ValueError as e:
            errors[tid] = str(e).capitalize() + "."
            continue
        avgs[tid] = res["avg"]
        matches[tid] = {**r, "points": res["points"]}
        if res["lost"]:
            outs[tid] = {"how": r["dec"], "opp": r["opp"], "score": f"{r['gf']}-{r['ga']}",
                         "pens": f"{r['pf']}-{r['pa']}" if r["dec"] == "penalties" else ""}
    note = game.editable_round(s, edit)[1] if edit else ""
    if edit and not errors and edit != s.last_round:
        # an older round: the later rounds build on it
        if game.only_names_changed(s, edit, rows):
            game.save_names(edit, rows)
            return RedirectResponse(f"/admin?msg=" + quote_plus(f"Ronde {edit}: namen van tegenstanders verbeterd.") + "#rondes", 303)
        if note:
            errors["_"] = "Alleen namen van tegenstanders kunnen hier worden verbeterd: " + note[len("Let op: "):]
        elif set(outs) != {tid for tid, o in s.outs.items() if o["round"] == edit}:
            errors["_"] = (f"Met deze correctie verandert wie er in ronde {edit} uitligt. Dan kloppen de rondes erna niet meer: "
                           f"verwijder eerst die rondes (vanaf de laatste) en voer ze daarna opnieuw in.")
    if errors:
        return page(request, "admin/results.html", state=s, settings=st, mode="matches", parsed=None, text="",
                    errors=errors, rows=rows, next_round=rnd, edit_round=edit, edit_note=note)
    game.save_round(s, rnd, avgs, outs, matches)
    if edit and edit != s.last_round:
        game.recalc_after(edit, st)
        return RedirectResponse(f"/admin?msg=" + quote_plus(f"Ronde {edit} verbeterd; de rondes erna zijn opnieuw berekend.") + "#rondes", 303)
    if edit:
        return RedirectResponse(f"/admin?msg=" + quote_plus(f"Ronde {edit} verbeterd.") + "#rondes", 303)
    return RedirectResponse(f"/?round={rnd}", 303)


# ---- Hattrick CHPP ----
@app.get("/admin/hattrick/test", response_class=HTMLResponse)
@app.post("/admin/hattrick/test", response_class=HTMLResponse)
async def chpp_test(request: Request):
    """Test page: fetch a round from Hattrick and compare it with what is published. Saves nothing."""
    require_admin(request)
    s, st = State(), game.settings()
    choices = list(s.round_list) + [s.last_round + 1 if s.last_round else 1]
    ctx = {"active_tab": "hattrick", "state": s, "chpp": chpp.status(), "choices": choices, "result": None,
           "rnd": s.last_round or 1}
    if request.method == "POST":
        form = await request.form()
        try:
            rnd = int(form.get("round") or 0)
        except ValueError:
            rnd = 0
        rnd = rnd if rnd in choices else (s.last_round or 1)
        ctx["rnd"] = rnd
        if not ctx["chpp"]["connected"]:
            ctx["error"] = "Nog niet gekoppeld met Hattrick."
            return page(request, "admin/hattrick_test.html", **ctx)
        prev = rnd - 1 if (rnd - 1) in s.rounds else None
        active = s.active_after(prev) if prev else s.teams
        used = [m.get("ht_match_id") for r, ms in s.matches.items() if r != rnd for m in ms.values()]
        try:
            level = int(st.get("chpp_cup_level") or 1)
        except ValueError:
            level = 1
        recs = chpp.inspect_round(active, used, level, _already_entered(s, rnd - 1), detail=True)
        published = s.matches.get(rnd) or {}
        lines, counts = [], {"same": 0, "diff": 0, "missing": 0}
        for rec in recs:
            t = rec["team"]
            pub = published.get(t["id"])
            if rec["row"] is None:
                verdict = "missing"
            elif pub is None:
                verdict = "new"
            else:
                verdict = "same" if _same_result(rec["row"], pub) else "diff"
            if verdict in counts:
                counts[verdict] += 1
            lines.append({"team": t, "pub": pub, "pub_text": _score_text(pub), "row": rec["row"],
                          "row_text": _score_text(rec["row"]), "verdict": verdict, "rec": rec})
        order = {"diff": 0, "missing": 1, "new": 2, "same": 3}
        lines.sort(key=lambda x: (order[x["verdict"]], x["team"]["grp"], x["team"]["name"]))
        export = {"round": rnd, "cup_level": level, "version": VERSION, "published": bool(published),
                  "teams": [{"team": l["team"]["name"], "ht_id": l["team"].get("ht_id"), "verdict": l["verdict"],
                             "published": {k: (l["pub"] or {}).get(k) for k in ("opp", "gf", "ga", "dec", "etf", "eta", "pf", "pa")} if l["pub"] else None,
                             "hattrick": l["row"], "match_id": l["rec"]["match_id"], "error": l["rec"]["error"],
                             "notes": l["rec"]["notes"], "cups": l["rec"]["cups"], "details": l["rec"]["summary"]}
                            for l in lines]}
        ctx.update(result=lines, counts=counts, published=bool(published), export=export)
    return page(request, "admin/hattrick_test.html", **ctx)


@app.get("/admin/hattrick", response_class=HTMLResponse)
def chpp_page(request: Request):
    require_admin(request)
    return page(request, "admin/hattrick.html", active_tab="hattrick", state=State(), settings=game.settings(),
                chpp=chpp.status(), msg=request.query_params.get("msg"))


def _already_entered(s, rnd):
    """The matches of round rnd that were typed or pasted (no Hattrick match ID), per team, so a fetch for the
    next round does not pick them up again."""
    out = {}
    for tid, m in (s.matches.get(rnd) or {}).items():
        if not m.get("ht_match_id"):
            out[tid] = {"round": rnd, "opp": m.get("opp") or "", "gf": m.get("gf"), "ga": m.get("ga")}
    return out


def _score_text(r):
    """2-1, 2-1 nv, 1-1 (ns 4-3): how a result line reads on the site."""
    if not r or r.get("gf") is None or r.get("ga") is None:
        return ""
    t = f"{r['gf']}-{r['ga']}"
    if r.get("dec") == "extra":
        t += " nv"
    elif r.get("dec") == "penalties":
        t += f" (ns {r['pf']}-{r['pa']})" if r.get("pf") is not None and r.get("pa") is not None else " (ns ?)"
    return t


def _same_result(a, b):
    keys = ["gf", "ga", "dec"] + (["pf", "pa"] if (a or {}).get("dec") == "penalties" else [])
    return all((a or {}).get(k) == (b or {}).get(k) for k in keys)


def _chpp_callback(request):
    return str(request.url_for("chpp_callback"))


@app.get("/admin/chpp/connect")
def chpp_connect(request: Request):
    require_admin(request)
    try:
        url, token, secret = chpp.start_auth(_chpp_callback(request))
    except chpp.CHPPError as e:
        return RedirectResponse("/admin/hattrick?msg=" + quote_plus(str(e)), 303)
    request.session["chpp_req"] = [token, secret]
    return RedirectResponse(url, 303)


@app.get("/admin/chpp/callback", name="chpp_callback")
def chpp_callback(request: Request):
    require_admin(request)
    token = request.query_params.get("oauth_token", "")
    verifier = request.query_params.get("oauth_verifier", "")
    saved = request.session.pop("chpp_req", None)
    if not (saved and verifier and token == saved[0]):
        return RedirectResponse("/admin/hattrick?msg=" + quote_plus("Koppelen met Hattrick is afgebroken. Probeer het opnieuw."), 303)
    try:
        chpp.finish_auth(saved[0], saved[1], verifier, request.session.get("admin_user", ""))
    except chpp.CHPPError as e:
        return RedirectResponse("/admin/hattrick?msg=" + quote_plus(str(e)), 303)
    return RedirectResponse("/admin/hattrick?msg=" + quote_plus("Gekoppeld met Hattrick."), 303)


@app.post("/admin/chpp/disconnect")
def chpp_disconnect(request: Request):
    require_admin(request)
    chpp.disconnect()
    return RedirectResponse("/admin/hattrick?msg=" + quote_plus("Koppeling met Hattrick verwijderd."), 303)


@app.post("/admin/chpp/teams")
async def chpp_teams(request: Request):
    """Save every team's Hattrick ID (and the cup to read); with 'check', also look up the names on Hattrick."""
    require_admin(request)
    form = await request.form()
    s = State()
    stmts = []
    for t in s.teams:
        raw = "".join(ch for ch in (form.get(f"ht_{t['id']}") or "") if ch.isdigit())
        stmts.append(("UPDATE rtf_teams SET ht_id = ? WHERE id = ?", (int(raw) if raw else None, t["id"])))
    db.execute_many(stmts)
    if form.get("cup_level") in ("1", "2", "3"):
        game.set_setting("chpp_cup_level", form.get("cup_level"))
    msg = "Hattrick-ID's opgeslagen."
    if form.get("check"):
        if not chpp.status()["connected"]:
            msg += " Controleren kan pas na het koppelen met Hattrick."
        else:
            wrong = []
            for t in State().teams:
                if not t.get("ht_id"):
                    continue
                try:
                    name = chpp.team_name(t["ht_id"])
                except chpp.CHPPError as e:
                    wrong.append(f"{t['name']} ({e})")
                    continue
                if game.norm(name) != game.norm(t["name"]):
                    wrong.append(f"{t['name']} → op Hattrick: {name or 'niet gevonden'}")
            msg += (" Afwijkend: " + "; ".join(wrong)) if wrong else " Alle namen kloppen met Hattrick."
    return RedirectResponse("/admin/hattrick?msg=" + quote_plus(msg), 303)


@app.post("/admin/results/chpp", response_class=HTMLResponse)
async def results_from_chpp(request: Request):
    """Fill the Uitslagen form with this round's cup results from Hattrick. Nothing is saved until Publish."""
    require_admin(request)
    form = await request.form()
    s = State()
    st = game.settings()
    edit = _edit_round(s, form.get("edit_round"))
    rnd = edit or (s.last_round + 1 if s.last_round else 1)
    prev = rnd - 1 if (rnd - 1) in s.rounds else None
    active = s.active_after(prev) if prev else s.teams
    if not chpp.status()["connected"]:
        return RedirectResponse("/admin/hattrick?msg=" + quote_plus("Koppel eerst met Hattrick (menu → Hattrick)."), 303)
    used = [m.get("ht_match_id") for r, ms in s.matches.items() if r != rnd for m in ms.values()]
    try:
        level = int(st.get("chpp_cup_level") or 1)
    except ValueError:
        level = 1
    rows, match_ids, notes, missing = chpp.fetch_round(active, used, level, _already_entered(s, rnd - 1))
    for tid, mid in match_ids.items():
        rows[tid]["ht_match_id"] = mid
    return page(request, "admin/results.html", state=s, settings=st, mode="matches", parsed=None, text="",
                errors={}, rows=rows, next_round=rnd, paste_text="",
                paste_report={"read": len(rows), "unread": [], "notes": notes, "missing": missing, "source": "hattrick"},
                edit_round=edit, edit_note=game.editable_round(s, edit)[1] if edit else "")
