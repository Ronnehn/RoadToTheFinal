import io
import json
import warnings
import pandas as pd
from nicegui import ui, app, run
try:
    from i18n import tr
except Exception:      # translations are optional here
    def tr(s):
        return s
from shell import apply_theme, require_login, render_sidebar, ACCENT, tt_card, page_title, hub_tabs, IMPORT_TABS, add_days_slot
from data_layer import archive_player_rows
from data_layer import get_user_pref, set_user_pref
IMPORT_PAGER_FROM = 25   # import list: page buttons once there are more players than this
from data_layer import (
    read_uploaded_csv, import_nt_players_csv, get_db_connection, load_user_db,
    add_players_to_reference_db, get_reference_players_count, get_richtskills_for_age,
    generate_hattrick_csv_template, generate_app_csv_template, generate_htp_csv_template,
    get_watchlists, create_watchlist, add_to_watchlist,
)
from ht_engine import (
    parse_hrf_to_dataframe, SPECIALITY_OPTIONS, infer_position_from_skills,
    calculate_exact, calculate_tsi_for_form, estimate_htms_from_profile, profile_shape_solution,
    auto_solve_subskills, healthy_tsi, normalize_nationality,
    match_slot, slot_fits_position, MATCH_SLOT_DEFAULT, LAST_MATCH_MAX_AGE_DAYS,
    refine_position_by_specialty, position_from_match,
)
from richtskills_data import RICHTSKILLS_DEFAULT
try:   # Hattrick specialty icons
    import spec_icons as SI
except ImportError:
    SI = None

POSITION_OPTIONS = list(RICHTSKILLS_DEFAULT.keys())

# Columns actually written to the skills_data table for this user.
DB_COLS = ['username', 'PlayerID', 'Speler', 'Positie', 'Leeftijd', 'dag(en)', 'Specialiteit',
           'Vorm', 'Conditie', 'Ervaring', 'TSI', 'Loon', 'Leiderschap', 'Nationality',
           'Injuries', 'Transfer-listed', 'HTMS', 'HTMS28', 'HTMS_est', 'GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH']

# What we show in the review table (kept compact — full data still travels with each row).
DISPLAY_COLS = ['Status', 'Data', 'Speler', 'PlayerID', 'Positie', 'Played', 'Leeftijd', 'dag(en)', 'Specialiteit', 'Nationality',
                'Vorm', 'Conditie', 'TSI', 'TSI Δ', 'Loon', 'HTMS', 'HTMS28', 'GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH']
COL_LABELS = {'PlayerID': 'Player ID', 'Played': 'Last match', 'dag(en)': 'Days', 'Vorm': 'Form', 'Conditie': 'Stamina', 'Loon': 'Wage', 'TSI Δ': 'TSI Δ (vs roster)'}

# Updating players already in the roster: a field the file doesn't contain keeps the roster's value.
KEEP_GROUPS = [('Positie', ['Positie'], 'Pos'), ('Loon', ['Loon'], 'Wage'),
               ('skills', ['GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH'], 'Skills'),
               ('HTMS', ['HTMS', 'HTMS28', 'HTMS_est'], 'HTMS'), ('Ervaring', ['Ervaring'], 'XP'),
               ('Leiderschap', ['Leiderschap'], 'LS'), ('Specialiteit', ['Specialiteit'], 'Spec'),
               ('Nationality', ['Nationality'], 'Nat'), ('Injuries', ['Injuries'], 'Inj'),
               ('Transfer-listed', ['Transfer-listed'], 'TL'), ('Vorm', ['Vorm'], 'Form'),
               ('Conditie', ['Conditie'], 'Stamina'), ('Leeftijd', ['Leeftijd'], 'Age'), ('dag(en)', ['dag(en)'], 'Days')]

EDIT_NUM_FIELDS = ['TSI', 'Loon', 'HTMS', 'HTMS28']
PLACEHOLDER_SKILLS = {'DE': 5.0, 'PM': 5.0, 'WI': 5.0, 'Pas': 4.0, 'SC': 5.0}   # what older versions stored as 'no skills'


def placeholder_skills(vals):
    """True for the 5-5-5-4-5 skills older versions saved for a player without skills: not real skills."""
    try:
        return all(abs(float(vals.get(k)) - v) < 1e-9 for k, v in PLACEHOLDER_SKILLS.items())
    except (TypeError, ValueError):
        return False
EDIT_SKILL_FIELDS = ['GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH']
MISSING_LABELS = {'Positie': 'Pos', 'TSI': 'TSI', 'Loon': 'Wage', 'skills': 'Skills'}


# ── Auto-calculate helpers ───────────────────────────────────────────────────
def _f(v, default):
    try:
        v = float(v)
        return default if pd.isna(v) else v
    except (TypeError, ValueError):
        return default


# ── Saving an import (few database calls) ────────────────────────────────────
# On Render the database (Turso) sits on another server: every statement is a network round trip. Saving 214
# players one by one took ~860 of them (old flag, archive, delete, insert per player), plus the watchlist and the
# Reference DB one by one: the import button seemed to hang (Nov 2026). Now: one read, a few multi-row writes.

def _plain(v):
    """numpy / pandas values -> plain Python for the database (NaN -> None)."""
    try:
        if v is None or (isinstance(v, float) and v != v) or pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v.item() if hasattr(v, 'item') else v


def _insert_many(cur, table, cols, rows, prefix='INSERT INTO'):
    """Multi-row INSERT in chunks (at most ~900 values per statement: older SQLite allows 999)."""
    if not rows:
        return
    per = max(1, 900 // max(1, len(cols)))
    names = ', '.join(f'"{c}"' for c in cols)
    one = '(' + ', '.join('?' * len(cols)) + ')'
    for k in range(0, len(rows), per):
        part = rows[k:k + per]
        cur.execute(f'{prefix} {table} ({names}) VALUES {", ".join([one] * len(part))};',
                    [_plain(v) for r in part for v in r])


def _in_chunks(cur, sql_head, args, values, tail=''):
    for k in range(0, len(values), 400):
        part = values[k:k + 400]
        cur.execute(f'{sql_head} IN ({", ".join("?" * len(part))}){tail};', list(args) + list(part))


def save_import_rows(user, import_df, club_nat=None):
    """Store these players in the user's roster: abroad flag (file, else the one he had), his previous row to
    player_history (unless same age and days), TSI-at-22 / at-17 baselines kept, old rows replaced. Returns the
    DataFrame as stored (with Foreign, TSI_22, TSI_17)."""
    from data_layer import HISTORY_COLS
    df = import_df.copy()
    pids = [int(_plain(p) or 0) for p in df['PlayerID']]
    names = [str(n) for n in df['Speler']]
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        want = list(dict.fromkeys(HISTORY_COLS + ['TSI_22', 'TSI_17', 'Foreign']))
        try:
            old = cur.execute(f'SELECT {", ".join(chr(34) + c + chr(34) for c in want)} FROM skills_data '
                              f'WHERE LOWER(username)=LOWER(?);', (user,)).fetchall()
        except Exception:
            old = []
        old = [dict(zip(want, r)) for r in old]
        by_pid, by_name_nopid, by_name = {}, {}, {}
        for r in old:
            p = int(r.get('PlayerID') or 0)
            if p:
                by_pid.setdefault(p, []).append(r)
            else:
                by_name_nopid.setdefault(str(r.get('Speler')), []).append(r)
            by_name.setdefault(str(r.get('Speler')), []).append(r)

        # abroad flag (+20% wage): from the file's own column or his Portal / Hattid page when they say it, otherwise
        # the flag he already has (a new player: none). Nov 2026: no more guessing from the club's country.
        foreign = []
        for i, ff in enumerate(df['_file_foreign'] if '_file_foreign' in df.columns else [None] * len(df)):
            if ff is not None and not pd.isna(ff):
                foreign.append(int(ff))
                continue
            prev = (by_pid.get(pids[i]) if pids[i] else by_name.get(names[i])) or []
            foreign.append(int(float(prev[0].get('Foreign') or 0)) if prev else 0)
        df['Foreign'] = foreign
        df = df.drop(columns=['_file_foreign'], errors='ignore')

        # his previous row(s) -> player_history; keep the TSI-at-22 / at-17 baselines
        now = pd.Timestamp.now('UTC').isoformat()
        hist, base22, base17 = [], [], []
        for i in range(len(df)):
            rows = (by_pid.get(pids[i], []) + by_name_nopid.get(names[i], [])) if pids[i] else by_name.get(names[i], [])
            keep = {}
            age, days = _plain(df['Leeftijd'].iloc[i]), _plain(df['dag(en)'].iloc[i]) if 'dag(en)' in df.columns else 0
            for r in rows:
                for k in ('TSI_22', 'TSI_17'):
                    if r.get(k) and not keep.get(k):
                        keep[k] = r[k]
                same = (age is not None and r.get('Leeftijd') is not None and int(r['Leeftijd'] or 0) == int(age)
                        and int(r.get('dag(en)') or 0) == int(days or 0))
                if not same and r.get('TSI'):
                    hist.append([user] + [r.get(c) for c in HISTORY_COLS] + [now])
            a = int(float(age or 0))
            tsi = _plain(df['TSI'].iloc[i])
            base22.append(keep.get('TSI_22') or (float(tsi) if a == 22 and tsi else None))
            base17.append(keep.get('TSI_17') or (float(tsi) if a == 17 and tsi else None))
        df['TSI_22'], df['TSI_17'] = base22, base17
        _insert_many(cur, 'player_history', ['username'] + HISTORY_COLS + ['saved_at'], hist)

        # replace his old row(s): also the same player stored earlier without a PlayerID
        with_pid = sorted({p for p in pids if p})
        _in_chunks(cur, 'DELETE FROM skills_data WHERE LOWER(username)=LOWER(?) AND PlayerID', (user,), with_pid)
        n_pid = sorted({names[i] for i in range(len(df)) if pids[i]})
        _in_chunks(cur, 'DELETE FROM skills_data WHERE LOWER(username)=LOWER(?) AND (PlayerID IS NULL OR PlayerID=0) '
                        'AND Speler', (user,), n_pid)
        n_nopid = sorted({names[i] for i in range(len(df)) if not pids[i]})
        _in_chunks(cur, 'DELETE FROM skills_data WHERE LOWER(username)=LOWER(?) AND Speler', (user,), n_nopid)
        cols = list(df.columns)
        _insert_many(cur, 'skills_data', cols, df[cols].astype(object).values.tolist())
        conn.commit()
    finally:
        conn.close()
    # players that were already on the roster: their changes (form, stamina, TSI, wage) show in the Weekly overview
    try:
        changes = {}
        for i, rec in enumerate(df.to_dict('records')):
            prev = (by_pid.get(pids[i]) if pids[i] else None) or by_name.get(names[i]) or []
            if prev:
                changes[names[i]] = (prev[0], rec)
        if changes:
            import page_weekly as _PW
            _PW.record_import_update(user, changes)
    except Exception:
        pass
    try:   # the shared lists this user is in follow the update (TSI, form, stamina, a new wage)
        from data_layer import shared_follow_update
        _all = {}
        for i, rec in enumerate(df.to_dict('records')):
            prev = (by_pid.get(pids[i]) if pids[i] else None) or by_name.get(names[i]) or []
            _all[names[i]] = (prev[0] if prev else {}, rec)
        if _all:
            shared_follow_update(user, _all)
    except Exception:
        pass
    return df


def add_names_to_watchlist(user, list_name, player_names):
    """All names in one go (was a connection and 2-3 calls per player). Returns how many."""
    names = [str(n) for n in player_names]
    if not names:
        return 0
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute('DELETE FROM watchlists WHERE LOWER(username)=LOWER(?) AND list_name=? AND player_name=?;',
                    (user, list_name, '__EMPTY__'))
        _insert_many(cur, 'watchlists', ['username', 'list_name', 'player_name'],
                     [[user, list_name, n] for n in names], prefix='INSERT OR IGNORE INTO')
        conn.commit()
    finally:
        conn.close()
    try:
        import data_layer as _D
        _D._watchlists_cached.clear()
    except Exception:
        pass
    return len(names)


IMPORT_LEGEND = [
    ('🆕', 'new player to import'),
    ('⚠️', 'missing values: fill them in'),
    ('🧮', 'auto-calculated skills'),
    ('♻️', 'already in the roster / list (can be updated)'),
    ('✏️', 'player you can adjust, by hand or automatically'),
]


def import_legend():
    """A small legend under the import table: one line per symbol (opens on a click, closed by default)."""
    with ui.expansion(tr('ℹ️ What the symbols mean')).props('dense').classes('w-full text-xs text-gray-300 mt-1'):
        with ui.column().classes('gap-0'):
            for sym, meaning in IMPORT_LEGEND:
                with ui.row().classes('items-baseline gap-2 no-wrap'):
                    ui.label(sym).classes('text-sm').style('min-width:1.8em')
                    ui.label(tr(meaning)).classes('text-xs text-gray-400')
                if sym == '✏️':     # and the blue edit button as it looks in the table, same meaning
                    with ui.row().classes('items-center gap-2 no-wrap'):
                        with ui.element('div').classes('text-sm').style('width:1.8em;min-width:1.8em'):
                            ui.icon('edit', color='primary').classes('text-base')
                        ui.label(tr(meaning)).classes('text-xs text-gray-400')


def missing_set(row):
    """Fields the uploaded file did NOT supply (placeholder values in the row)."""
    return {m for m in str(row.get('_missing', '') or '').split(',') if m}


def calc_missing(row):
    """What auto-calculate should fill in: the missing fields, plus skills (and HTMS) when the row still holds the
    5-5-5-4-5 placeholders some other way (a file or an old roster row with those values; Nov 21 2026: one user on
    Render kept getting 'nothing to calculate' with 5-5-5 skills)."""
    m = missing_set(row)
    if 'skills' not in m and placeholder_skills(row):
        m |= {'skills', 'HTMS'}
    return m


def skills_estimated(row):
    """He already has skills that were calculated (here, or earlier and kept from the roster), not real ones from
    the file and not the 5-5-5-4-5 placeholders: auto-calculate asks whether to do these again."""
    if 'skills' in calc_missing(row):
        return False
    est = _f(row.get('HTMS_est'), None)
    if est is not None:
        return est >= 1                 # 1: the skills are an estimate, 0: real skills
    return bool(row.get('_auto')) or 'Skills' in str(row.get('_kept') or '')


def can_recalc(row):
    """Skills can be calculated from his TSI or wage."""
    return _f(row.get('TSI'), 0) > 0 or _f(row.get('Loon'), 0) > 0


def row_complete(r):
    """The player has a wage and skills (from the file or calculated)."""
    m = calc_missing(r)
    return not ('Loon' in m or ('skills' in m and not r.get('_auto')))


def import_complete(rows):
    """True when every player has a wage and skills."""
    return bool(rows) and all(row_complete(r) for r in rows)


def data_badge(row):
    # shown in the table as it is, so translated here (Dutch: '⚠️ mist Pos, Salaris, Skills')
    base = _data_badge_wage(row)
    if row.get('_hattid'):
        base += ' · ' + tr('Hattid')
    if row.get('_pos_from_skills'):
        base += ' · ' + tr('position from his skills')
    return base + ' · ' + tr('✏️ edited') if row.get('_edited') else base


def _data_badge_wage(row):
    chk = row.get('_wage_check')
    if chk:                     # ↻ the wage he already had, checked against the Portal
        base = _data_badge(row)
        return base + ' · ' + (tr('wage ✓ HTP') if chk == '✓' else tr("wage couldn't be checked") if chk == '?'
                               else tr('wage') + ' ' + chk)
    return _data_badge(row)


def _data_badge(row):
    labels = [tr(MISSING_LABELS[m]) for m in MISSING_LABELS if m in missing_set(row)]
    kept = row.get('_kept') or ''
    if kept and not labels:
        return f"{tr('✓ file + roster')} ({kept})"
    if not labels:
        return tr('✓ file')
    return (tr('🧮 est.') + ' ' if row.get('_auto') else tr('⚠️ missing') + ' ') + ', '.join(labels)


def _slot_of(row):
    """Last-match slot as text, or None (a player without a last match comes in as NaN)."""
    v = row.get('_lm_slot')
    return v if isinstance(v, str) and v.strip() else None


def last_match_recent(row):
    """True when the last match is recent enough to say something about the player's position now."""
    d = row.get('_lm_date')
    if d is None or (isinstance(d, float) and pd.isna(d)) or not d:
        return True          # no date in the file: assume it's current
    try:
        _ts = pd.to_datetime(d, errors='coerce')
        if pd.isna(_ts):
            return True
        return (pd.Timestamp.now().normalize() - _ts).days <= LAST_MATCH_MAX_AGE_DAYS
    except (TypeError, ValueError):
        return True


def position_mismatch(row):
    """True when the player last played in a slot his stored position doesn't normally play
    (e.g. stored as NFW, played IM). Old matches and positions taken from the match don't count."""
    slot = _slot_of(row)
    if not slot or row.get('_pos_from_match') or not last_match_recent(row):
        return False
    rating = row.get('_lm_rating')
    if rating is not None and not pd.isna(rating) and float(rating) <= 0:
        return False
    return not slot_fits_position(slot, row.get('Positie'))


def played_badge(row):
    """'IM · 10★ · 17-10' plus a hint: ⚠️ when it doesn't fit the stored position,
    → NIM when the position was taken from the match, 🕰 when the match is old."""
    slot = _slot_of(row)
    if not slot:
        return ''
    parts = [slot]
    rating = row.get('_lm_rating')
    if rating is not None and not pd.isna(rating):
        parts.append(f'{float(rating):g}★')
    d = row.get('_lm_date')
    # an empty "Last match date" (e.g. a youth player who never played) comes in as NaN / NaT
    _ts = pd.to_datetime(d, errors='coerce') if d is not None and not (isinstance(d, float) and pd.isna(d)) else pd.NaT
    if not pd.isna(_ts):
        parts.append(_ts.strftime('%d-%m-%y'))
    txt = ' · '.join(parts)
    if row.get('_pos_from_match'):
        return f'{txt} → {row.get("Positie")}'
    if not last_match_recent(row):
        return f'🕰 {txt}'
    return f'⚠️ {txt}' if position_mismatch(row) else txt


def _solve_scale(fn, target, lo=0.05, hi=3.0):
    """Bisection for k where fn(k) ≈ target (fn is non-decreasing in k)."""
    if fn(hi) <= target:
        return hi, True
    if fn(lo) >= target:
        return lo, True
    for _ in range(50):
        mid = (lo + hi) / 2
        if fn(mid) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2, False


KEEPER_DE_FROM_WAGE = 0.5    # keepers: share of defending from the wage, the rest from similar real keepers


def auto_estimate(vals, missing, ref_df=None):
    """One player at a time on the whole server, and the memory handed back afterwards (see ht_engine.SOLVE_LOCK)."""
    from ht_engine import SOLVE_LOCK, trim_memory
    with SOLVE_LOCK:
        try:
            return _auto_estimate(vals, missing, ref_df)
        finally:
            trim_memory()


def _auto_estimate(vals, missing, ref_df=None):
    """Fill placeholder values with estimates that are consistent with each other.

    - Skills known, position missing → position inferred from the skills.
    - Skills missing → the position's age/country target profile (Config page),
      scaled so the calculated TSI matches the real TSI (or the wage if no TSI).
    - TSI / wage / HTMS / HTMS28 missing → calculated from the (estimated) skills
      with the same formulas the Estimator uses.
    Only fields in `missing` are overwritten. Returns (updates, note) or (None, error).
    """
    age = int(_f(vals.get('Leeftijd'), 20))
    days = int(_f(vals.get('dag(en)'), 0))
    spec = vals.get('Specialiteit') or 'None'
    form = min(8.0, max(1.0, _f(vals.get('Vorm'), 6.0)))
    cond = min(9.0, max(1.0, _f(vals.get('Conditie'), 6.0)))
    nat = vals.get('Nationality') or 'Netherlands'
    pos = vals.get('Positie')
    skills = {sk: _f(vals.get(sk), 1.0) for sk in EDIT_SKILL_FIELDS}
    updates, notes = {}, []

    if 'skills' not in missing:
        if 'Positie' in missing or pos not in RICHTSKILLS_DEFAULT:
            pos = infer_position_from_skills(*[skills[s] for s in ['GK', 'DE', 'PM', 'WI', 'Pas', 'SC']], spec,
                                             sh=skills.get('SH'))
            pos = refine_position_by_specialty(pos, spec, skills.get('SH'))   # PNF / PDIM need Powerful, SHWB set pieces
            updates['Positie'] = pos
            notes.append(f'position inferred from skills → {pos}')
    else:
        if 'Positie' in missing or pos not in RICHTSKILLS_DEFAULT:
            return None, 'Pick the Position first — this file has no skills to infer it from.'
        bench = get_richtskills_for_age(nat, age, spec=spec).get(pos) or RICHTSKILLS_DEFAULT[pos]

        def profile(k):
            return {sk: round(min(25.0, max(1.0, 1.0 + (float(bench.get(sk, 1.0)) - 1.0) * k)), 2)
                    for sk in EDIT_SKILL_FIELDS}

        tsi = _f(vals.get('TSI'), 0.0) if 'TSI' not in missing else 0.0
        tsi = healthy_tsi(tsi, _f(vals.get('Injuries'), 0.0))   # injured: Hattrick shows a lowered TSI
        try:   # birthday this week, no training update since: TSI still carries last year's age
            import ht_extras as _HXb
            from ht_engine import tsi_after_birthday as _tab
            # the file's export moment, not today: a Monday file uploaded on Friday still has Monday's TSI
            # his Portal history showed a TSI change after the birthday: TSI already has his new age
            if tsi > 0 and not vals.get('_tsi_new_age') and _HXb.birthday_tsi_pending(age, days, pos, parse_asof(vals.get('_asof'))):
                tsi = _tab(tsi, age, pos)
                notes.append(f'TSI still at age {int(age) - 1} (birthday, no training update since)')
        except Exception:
            pass
        wage = _f(vals.get('Loon'), 0.0) if 'Loon' not in missing else 0.0
        if tsi > 0 and wage > 0:
            # Same as the Auto-Solver's All Combos (★★, the closest option most often): one quick count of every
            # whole-level combination that fits TSI + wage. It took the regular solver ~2.5 s per player here (much
            # longer on the server), so a team import plus an Auto-Solver run could stall the server (502).
            skills, how = None, ''
            try:
                from ht_engine import enumerate_outcomes, outcome_build, nt_outcome_prior, sh_fallback_for
                _foreign = bool(_f(vals.get('Foreign'), 0))
                _sh = float(bench.get('SH', sh_fallback_for(pos, age, days, spec)) or 3.0)
                _prior = nt_outcome_prior(dict(bench), pos, age)
                _psd = None
                try:   # the 20 real players most like him (age, TSI, wage), with their spread per skill; else the
                    # average real player of his position and age group, as the Auto-Solver's All Combos
                    import ht_extras as _HX
                    if ref_df is None:
                        from data_layer import get_reference_players_df
                        ref_df = get_reference_players_df()
                    _sp = _HX.similar_profile(ref_df, pos, age, tsi, wage, _foreign) if hasattr(_HX, 'similar_profile') else None
                    if _sp:
                        _prior = {k: _sp[k] for k in ['DE', 'PM', 'WI', 'Pas', 'SC']}
                        _psd = dict(_sp['sd'])
                    else:
                        _rp = _HX.real_profile(ref_df, pos, age)
                        if _rp:
                            _prior = {k: _rp[k] for k in ['DE', 'PM', 'WI', 'Pas', 'SC']}
                except Exception:
                    pass
                _oc = enumerate_outcomes(tsi, wage, age, days, spec, form, cond, pos, _foreign, _prior, _psd, _sh)
                if _oc:
                    _b = outcome_build(_oc, tsi, age, days, spec, form, cond, pos,
                                       gk=float(bench.get('GK', 1.0) or 1.0), sh=_sh, is_foreign=_foreign)
                    skills = {sk: round(float(_b[sk]), 3) for sk in EDIT_SKILL_FIELDS}
                    how = 'Auto-Solver All Combos'
            except Exception:
                skills = None
            if skills is None:     # no whole-level combination fits: the regular solver's first option
                res, _ = auto_solve_subskills(
                    tsi, wage, 0, 0, age, days, spec, form, cond, pos,
                    get_richtskills_for_age(nat, age, spec=spec), True, True, None,
                    bool(_f(vals.get('Foreign'), 0)), None, ref_df, default_only=True,
                    exclude_player=(vals.get('PlayerID'), vals.get('Speler')))
                skills = {sk: round(float(res[0][sk]), 3) for sk in EDIT_SKILL_FIELDS}
                how = 'Auto-Solver option 1'
                if pos == 'K':
                    # Keepers: TSI gives the keeper skill well (75 real keepers: 0.12 off), but defending only gets
                    # what is left of the wage and was 2.2 levels off. Half of it from the 20 most similar real keepers:
                    # 1.96 off, and the lean down -0.67 -> -0.27 (Dec 2026; 30y keeper at home: 15.0 -> 13.2).
                    try:
                        import ht_extras as _HXk
                        _kp = _HXk.similar_profile(ref_df, 'K', age, tsi, wage, bool(_f(vals.get('Foreign'), 0)))
                        if _kp and _kp.get('DE'):
                            skills['DE'] = round(KEEPER_DE_FROM_WAGE * skills['DE'] + (1 - KEEPER_DE_FROM_WAGE) * float(_kp['DE']), 3)
                    except Exception:
                        pass
        elif tsi > 0 or wage > 0:
            # Only TSI or only wage: profile shape fitted to whichever is known.
            ps = profile_shape_solution(pos, age, days, spec, form, cond, tsi, wage,
                                        bool(_f(vals.get('Foreign'), 0)), bench)
            skills = {sk: round(float(ps[sk]), 3) for sk in EDIT_SKILL_FIELDS}
            how = ' + '.join(x for x in (f'TSI {tsi:,.0f}' if tsi > 0 else '',
                                         f'wage {wage:,.0f}' if wage > 0 else '') if x)
        else:
            skills, how = profile(1.0), 'no TSI or wage to fit'
        updates.update(skills)
        notes.append(f'skills = {how}' if how.startswith('Auto-Solver') else f'skills = {pos} age-{age} profile shape fitted to {how}')

    res = calculate_exact(age, days, spec, form, cond, *[skills[s] for s in EDIT_SKILL_FIELDS])
    if 'TSI' in missing:
        updates['TSI'] = int(round(res[1]))
        notes.append(f"TSI calculated → {updates['TSI']:,}")
    if 'Loon' in missing:
        updates['Loon'] = int(round(res[3]))
        notes.append(f"wage calculated → {updates['Loon']:,}")
    if 'HTMS' in missing:
        if 'skills' in missing and (_f(vals.get('TSI'), 0) > 0 or _f(vals.get('Loon'), 0) > 0):
            # The skills are only the position profile scaled to TSI, and HTMS counts whole
            # levels, so their HTMS was the same for a whole position (e.g. 853 for every U21
            # keeper). Use the per-player estimate from TSI + wage instead, marked as estimate.
            est_h, est_h28, _ = estimate_htms_from_profile(
                age, days, _f(vals.get('TSI'), 0), _f(vals.get('Loon'), 0), form, cond,
                spec=spec, pos_code=pos, exclude_player=(vals.get('PlayerID'), vals.get('Speler')))
            updates['HTMS'] = int(est_h)
            updates['HTMS28'] = int(est_h28)
            updates['HTMS_est'] = 1
            notes.append(f'HTMS estimated → {int(est_h)} (estimate, not real)')
        else:
            updates['HTMS'] = int(res[5])
            updates['HTMS28'] = int(round(res[6]))
            updates['HTMS_est'] = 1 if 'skills' in missing else 0
            # (without a note the HTMS from his real skills was thrown away below: an HTP template, where only HTMS is
            # missing, came back as 'nothing to calculate', Nov 2026)
            notes.append(f"HTMS calculated → {updates['HTMS']:,}")
    if not notes:
        return {}, 'Nothing to calculate — every value came from the file.'
    return updates, '; '.join(notes)


# ── Wages from the Hattrick Portal (one page per player, one after another, on request) ──
HTP_EXPORT_COLS = {'SalaryAbroad', 'EtalonID', 'PlayerCategoryID', 'TrainingLevel', 'StaminaTrainingPart'}


def is_htp_export(raw):
    """True for a Hattrick Portal (HTP) player export: its Salary column is in kronor (10 per euro)."""
    try:
        cols = {str(c).strip() for c in raw.columns}
    except Exception:
        return False
    return len(cols & HTP_EXPORT_COLS) >= 3


PORTAL_TIMEOUT = (15, 75)   # connect / read seconds per page (requests' read timeout counts per piece of the page, so a
                            # slow page could take minutes: PORTAL_TRY_LIMIT caps a whole try)
PORTAL_TRY_LIMIT = 100      # seconds one try may take in all (the Portal can take a minute to answer Render, 30 s made
                            # every player fail there); then the player waits for the next round (a few pages
                            # that never finished held up a 225-player import at 'round 2/3', Nov 2026)


_PORTAL_POOL = []


def _portal_pool():
    """Threads of their own for Portal pages: a page that keeps loading holds its thread, and in the shared pool a few of
    those blocked everything else that runs in the background (the calculation too). Render has 1 CPU, so the shared
    pool only has ~5 threads."""
    if not _PORTAL_POOL:
        from concurrent.futures import ThreadPoolExecutor
        _PORTAL_POOL.append(ThreadPoolExecutor(max_workers=PORTAL_PARALLEL * 3, thread_name_prefix='portal'))
    return _PORTAL_POOL[0]


def portal_reason(r_text=None, status=None, exc=None):
    """Why a Portal page gave no player, as a short code: 'unknown' (not on the Portal yet: it fetches him after
    his page is opened in a browser), 'blocked' (the Portal / its protection refused the app's server), 'timeout',
    'error' or 'empty' (a page without a player)."""
    if exc is not None:
        e = f'{type(exc).__name__} {exc}'.lower()
        return 'timeout' if ('timeout' in e or 'timed out' in e) else 'error'
    t = (r_text or '')[:20000].lower()
    if status in (401, 403, 429, 503) or 'just a moment' in t or 'cf-chl' in t or 'captcha' in t or 'access denied' in t:
        return 'blocked'
    if 'local pub' in t or 'local pub' in (r_text or '').lower():
        # (the whole page: the hidden-player text sits near the end, after ~40,000 characters of menus; only the
        # first 20,000 were searched, so hidden players came back as 'no answer', Nov 21 2026)
        return 'unknown'
    return 'empty'


PORTAL_WHY = {'unknown': 'not on the Portal yet', 'timeout': 'the Portal took too long',
              'blocked': 'the Portal refused the app (too many pages?)', 'error': "couldn't load", 'empty': 'no player on the page'}


def portal_fetch(pid):
    """(info from his Hattrick Portal page, '') or (None, 'unknown' / 'blocked' / 'timeout' / 'error' / 'empty')."""
    import re
    try:
        import ht_paste as HP
        import requests
        from ht_engine import player_links
    except ImportError as e:
        PORTAL_DETAIL[int(pid)] = f'{type(e).__name__}: {e}'      # e.g. 'requests' missing on the server
        return None, 'error'
    _, htp = player_links(pid)
    if not htp:
        return None, 'error'
    reasons, detail = [], []
    # Always both addresses: the Tracker page can want a Portal login (it then says 'refused' / shows a captcha),
    # while the plain player page is public. Stopping at the first one broke it on the server (Nov 2026).
    # The plain page only when the Tracker page failed for another reason: a player the Portal hides from visitors
    # without a login is hidden on both, asking twice only doubled the time (Nov 2026).
    for u in (htp, htp.replace('/Tracker/Player.aspx', '/Player.aspx')):
        if reasons and reasons[-1] not in ('blocked', 'empty'):
            break                   # hidden / too slow / no connection: the plain page won't do better (one try = one page)
        try:
            # (the old plain address hung on Nov 20 2026: short limit there, the Tracker page keeps the full one)
            r = requests.get(u, timeout=PORTAL_TIMEOUT if u == htp else (6, 15),
                             # in English: the Portal answers in the language asked for, and only the English page
                             # says 'local pub' for a hidden player and 'Wage:' / 'Total Skill Index' as the app reads
                             # them (tested Nov 21 2026: with sv-SE or nl-NL the hidden text isn't there)
                             headers={'User-Agent': 'Tooltrick (Hattrick toolkit; one page on request)',
                                      'Accept-Language': 'en-GB,en;q=0.9'})
        except Exception as e:
            reasons.append(portal_reason(exc=e))
            detail.append(type(e).__name__)
            continue
        status = int(getattr(r, 'status_code', 200) or 200)
        got = HP.parse_portal(r.text or '')
        if got and (not got.get('id') or int(got['id']) == int(pid)):
            return got, ''
        reasons.append(portal_reason(r.text, status))
        _ti = re.search(r'<title[^>]*>\s*([^<]{1,60})', r.text or '', re.I)   # what page came instead (shown as the reason)
        detail.append(f'HTTP {status}' + (f' "{_ti.group(1).strip()[:40]}"' if _ti and status == 200 else ''))
    PORTAL_DETAIL[int(pid)] = ', '.join(detail)
    return None, best_reason(reasons)


PORTAL_DETAIL = {}      # player ID -> what the server got from the Portal the last time it failed ('ConnectionError, HTTP 403')
PORTAL_ORIGIN_RX = r'^https:\/\/([a-z0-9-]+\.)*hattrickportal\.online$'
# The import page takes a Portal page from the 📤 bookmark clicked in the Portal tab it opened (when the server
# can't reach the Portal itself)
PORTAL_LISTEN_JS = ("""(() => { if (window.__ttPortalRecv) return; window.__ttPortalRecv = true;
  window.addEventListener('message', (e) => {
    if (!/""" + PORTAL_ORIGIN_RX + """/i.test(e.origin)) return;
    const d = e.data || {};
    if (d.tt === 'portal-hello') {          // the 📤 bookmark asks which players to load with your Portal login
      const ids = window.__ttPortalIds || window.__ttPortalAll || [];
      try { e.source.postMessage({tt: 'portal-ids', ids: ids}, e.origin); } catch (x) {}
      return;
    }
    if (d.tt === 'portal-progress') { emitEvent('tt_portal_progress', {done: d.done | 0, total: d.total | 0}); return; }
    if (d.tt !== 'portal-page' || typeof d.text !== 'string') return;
    emitEvent('tt_portal_page', {text: d.text.slice(0, 200000)});
  });
  // back on this tab (after the 📤 bookmark in another tab, or after walking away): pick up what came in meanwhile
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState !== 'visible') return;
    if (window.__ttTitle) { document.title = window.__ttTitle; window.__ttTitle = null; }
    emitEvent('tt_focus', {});
  }); })();""")


def run_done_js(text):
    """When a long Portal / Hattid run ends while you're on another tab: the tab title says so (and a browser
    notification, when you allowed those for the app), so you know without checking back."""
    t = json.dumps(str(text)[:120])
    return ("(() => { if (!document.hidden) return; window.__ttTitle = window.__ttTitle || document.title; "
            "document.title = " + t + "; try { if (window.Notification && Notification.permission === 'granted') "
            "new Notification('Tooltrick', {body: " + t + "}); } catch (e) {} })();")


ASK_NOTIFY_JS = ("try { if (window.Notification && Notification.permission === 'default') "
                 "Notification.requestPermission(); } catch (e) {}")

PORTAL_CACHE_KEY = 'portal_cache'   # per user: wages (and sure positions) found before, so a re-import skips the Portal
PORTAL_CACHE_MAX = 3000
HT_YEAR_DAYS = 112                  # a Hattrick year: the wage changes on his birthday, every 112 days


def cache_entries(rows, today=None):
    """What to remember from these rows: the wage until his next birthday (it only changes then), and the position
    only when it's sure (from the national-team lists, or set by you in the 'Check positions' pop-up). Never TSI or
    form: those change every week. -> {player ID: entry}."""
    import datetime as dt
    today = today or dt.date.today()
    out = {}
    for r in rows:
        try:
            pid = int(float(r.get('PlayerID') or 0))
            wage = float(r.get('Loon') or 0)
            days = int(float(r.get('dag(en)')))
        except (TypeError, ValueError):
            continue
        if not pid or wage <= 0 or 'Loon' in missing_set(r) or not 0 <= days < HT_YEAR_DAYS:
            continue
        ent = {'wage': round(wage, 2), 'until': (today + dt.timedelta(days=HT_YEAR_DAYS - days)).isoformat(),
               'saved': today.isoformat()}
        # The abroad flag is only remembered when his Portal / Hattid page said it; a flag that was just the default
        # (no) made a later import count the 20% bonus as skill (Dec 2026, 478810080).
        if r.get('Foreign') is not None and r.get('_foreign_sure'):
            try:
                ent['foreign'] = 1 if int(float(r.get('Foreign'))) else 0
                ent['fs'] = 1
            except (TypeError, ValueError):
                pass
        if r.get('Positie') and ((r.get('_pos_from_list') and not r.get('_hattid')) or r.get('_pos_checked')):
            # (Hattid's position is only the general kind: not sure enough to remember)
            ent['pos'] = r['Positie']
        out[str(pid)] = ent
    return out


def merge_cache(old, new, today=None):
    """The saved cache with these entries added; expired ones (past his birthday) and the oldest beyond the limit
    are dropped."""
    import datetime as dt
    t = (today or dt.date.today()).isoformat()
    box = {k: v for k, v in (old or {}).items() if isinstance(v, dict) and str(v.get('until', '')) > t}
    box.update(new or {})
    if len(box) > PORTAL_CACHE_MAX:
        box = dict(sorted(box.items(), key=lambda kv: kv[1].get('saved', ''))[-PORTAL_CACHE_MAX:])
    return box


def apply_cache(rows, cache, today=None):
    """Fills a missing wage from the cache when his birthday hasn't come yet (and a missing position when the cache
    has a sure one). TSI, form and stamina always stay the file's. -> number of rows filled."""
    import datetime as dt
    t = (today or dt.date.today()).isoformat()
    n = 0
    for r in rows:
        try:
            ent = (cache or {}).get(str(int(float(r.get('PlayerID') or 0))))
        except (TypeError, ValueError):
            ent = None
        if not isinstance(ent, dict) or str(ent.get('until', '')) <= t:
            continue
        miss = missing_set(r)
        hit = False
        if 'Loon' in miss and ent.get('wage') and ent.get('fs'):   # (older entries: abroad unknown, ask the Portal again)
            r['Loon'] = float(ent['wage'])
            r['_wage_raw'] = None
            r['Foreign'] = ent['foreign']
            r['_foreign_sure'] = True
            miss.discard('Loon')
            hit = True
        if 'Positie' in miss and ent.get('pos') and not r.get('_pos_checked'):
            r['Positie'] = ent['pos']
            r['_pos_from_list'] = True          # (sure: the Portal doesn't need to look again)
            miss.discard('Positie')
            hit = True
        if hit:
            r['_missing'] = ','.join(sorted(miss))
            lab = tr('saved wage')
            r['_kept'] = ', '.join(x for x in (r.get('_kept') or '', lab) if x)
            r['_from_cache'] = True
            try:
                r['Data'] = data_badge(r)
            except Exception:
                pass
            n += 1
    return n


IMPORT_INBOX = 'ht_import_inbox'   # players sent with the 📤 bookmark (page_receive) for the import in progress


def inbox_entry(info, match_pos=None):
    """What the import page takes from a player page sent with the 📤 bookmark."""
    keep = ('wage', 'foreign', 'tsi', 'form', 'stamina', 'spec', 'age', 'days')
    out = {k: _jsonable(info.get(k)) for k in keep if info.get(k) is not None}
    if match_pos:
        out['pos'] = match_pos
    return out


def apply_inbox(rows, inbox):
    """Fills the import rows from bookmark pages (player ID -> inbox_entry): the wage, TSI, form, stamina and
    specialty, and the position when he has none yet (Nov 22 2026: the last player filled in with the bookmark left
    'Hattid finished: 89/90' and his row empty). -> (names filled in, the entries for players not in this import)."""
    by_id = {}
    for r in rows:
        try:
            by_id[int(r.get('PlayerID') or 0)] = r
        except (TypeError, ValueError):
            pass
    done, left = [], {}
    for pid, ent in (inbox or {}).items():
        try:
            row = by_id.get(int(pid))
        except (TypeError, ValueError):
            row = None
        if row is None or not isinstance(ent, dict):
            left[pid] = ent
            continue
        miss = missing_set(row)
        if ent.get('wage'):
            row['Loon'] = float(ent['wage'])
            row['_wage_raw'] = None             # (already in euro)
            if ent.get('foreign') is not None:
                row['Foreign'] = 1 if ent['foreign'] else 0
            miss.discard('Loon')
        for key, col in (('tsi', 'TSI'), ('form', 'Vorm'), ('stamina', 'Conditie')):
            if ent.get(key) is not None:
                row[col] = ent[key]
                miss.discard(col)
        if ent.get('spec') and ent['spec'] != 'None':
            row['Specialiteit'] = ent['spec']
        if ent.get('pos') and ('Positie' in miss or not row.get('Positie')) and not row.get('_pos_checked'):
            row['Positie'] = ent['pos']
            row['_pos_from_match'] = True
            miss.discard('Positie')
        row['_missing'] = ','.join(sorted(miss))
        row['_from_bookmark'] = True
        try:
            row['Data'] = data_badge(row)
        except Exception:
            pass
        done.append(str(row.get('Speler') or pid))
    return done, left


def best_reason(reasons):
    """The most telling of the reasons the addresses gave: 'not on the Portal yet' beats 'refused' beats the rest."""
    for w in ('unknown', 'blocked', 'timeout', 'empty', 'error'):
        if w in reasons:
            return w
    return 'error'


def same_kind(pos_a, pos_b):
    """Both positions in the same match slot (SHWB and NWB are both wing backs)."""
    from ht_engine import MATCH_SLOT_POSITIONS
    slot = lambda p: next((s for s, ps in MATCH_SLOT_POSITIONS.items() if p in ps), None)
    return bool(pos_a) and slot(pos_a) is not None and slot(pos_a) == slot(pos_b)


def portal_spec_update(row, info, refresh=False):
    """His specialty from the Portal page: fills an empty one (files without a specialty column, or a code the app
    didn't know); with refresh also replaces a different one. The Portal's 'none' never wipes the file's.
    -> {'Specialiteit': ...} or None."""
    sp = (info or {}).get('spec')
    if not sp or sp == 'None':
        return None
    cur = str(row.get('Specialiteit') or 'None')
    if cur in ('', 'None', 'nan') or (refresh and cur != sp):
        return {'Specialiteit': sp} if cur != sp else None
    return None


def portal_wage_update(row, info, today=None):
    """What to put in an import row from his Portal page: ({'Loon': euro, 'Foreign': 0/1}, '') or (None, why).
    The wage only changes on his birthday, so a Portal page from before his last birthday is not used."""
    import datetime as dt
    if not info or not info.get('wage'):
        return None, 'no wage on his Portal page'
    upd = info.get('updated')
    try:
        days = int(float(row.get('dag(en)') or 0))
    except (TypeError, ValueError):
        days = 0
    if not days and info.get('days') is not None:   # the file had no days: the Portal page's own age
        days = int(info['days'])
    if isinstance(upd, dt.date):
        since = ((today or dt.date.today()) - upd).days
        if since > days:
            return None, f'Portal page from {upd.strftime("%d-%m-%Y")}, before his last birthday'
    out = {'Loon': float(info['wage'])}
    if info.get('wage_text'):
        out['Foreign'] = 1 if info.get('foreign') else 0
    return out, ''


def file_moment(name):
    """The moment in a Hattrick export's file name (month_day_year, then the time if there):
    'NTplayers_11_28_2026, 5_10_11 PM.csv' -> datetime(2026, 11, 28, 17, 10, 11); a name with only a date -> that day
    at 12:00; no date (a renamed file) -> None."""
    import datetime as dt
    import re as _re
    m = _re.search(r'(?<!\d)(\d{1,2})_(\d{1,2})_(20\d{2})(?!\d)', str(name or ''))
    if not m:
        return None
    try:
        day = dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None
    t = _re.match(r'[,_\s]*(\d{1,2})_(\d{2})(?:_(\d{2}))?[\s_]*([AaPp][Mm])?', str(name)[m.end():])
    hh, mm, ss = 12, 0, 0
    if t:
        hh, mm, ss = int(t.group(1)), int(t.group(2)), int(t.group(3) or 0)
        ap = (t.group(4) or '').upper()
        if ap == 'PM' and hh < 12:
            hh += 12
        elif ap == 'AM' and hh == 12:
            hh = 0
        if not (0 <= hh < 24 and 0 <= mm < 60 and 0 <= ss < 60):
            hh, mm, ss = 12, 0, 0
    return dt.datetime(day.year, day.month, day.day, hh, mm, ss)


def export_moment(name, tz_name=None, last_match_dates=()):
    """(aware datetime or None, where from). The file name's moment in the browser's time zone (the export was made
    on that computer). A renamed file has none: None, and the caller asks. A name date before the newest
    'Last match date' in the file can't be right: None as well."""
    import datetime as dt
    m = file_moment(name)
    if m is None:
        return None, 'none'
    try:
        from zoneinfo import ZoneInfo
        m = m.replace(tzinfo=ZoneInfo(tz_name or 'Europe/Amsterdam'))
    except Exception:
        m = m.replace(tzinfo=dt.timezone.utc)
    newest = max((d for d in last_match_dates if isinstance(d, dt.date)), default=None)
    if newest and m.date() < newest:
        return None, 'conflict'
    return m, 'name'


def parse_asof(v):
    """A row's export moment back from its stored text (ISO), else None."""
    import datetime as dt
    if not v:
        return None
    try:
        return dt.datetime.fromisoformat(str(v))
    except ValueError:
        return None


def _keep_foreign(row, wu):
    """His Portal page says whether he plays abroad ('including 20% bonus'). Use that even when the wage itself was
    already right (Dec 2026: Markko Nikumaa, 478810080, had the right wage from an earlier import but abroad = no, so
    the 20% bonus was counted as skill)."""
    if wu and wu.get('Foreign') is not None:
        row['Foreign'] = int(wu['Foreign'])
        row['_foreign_sure'] = True        # (his page said it: safe to remember)


DRAFT_KEY = 'import_draft'   # the import in progress, saved per user (survives a reload, a sleeping laptop, another device)


def _jsonable(v):
    """numpy numbers and dates as plain values, so a row can be stored as JSON."""
    if hasattr(v, 'item'):
        try:
            return v.item()
        except Exception:
            pass
    if hasattr(v, 'isoformat'):
        return v.isoformat()
    return str(v)


def save_draft(user, rows, selected=None, filename='', portal_done=False):
    """Stores the parsed rows (with everything filled in so far: Portal, ✏️, auto-calculate) and the selection."""
    import json
    import datetime as dt
    from data_layer import set_user_pref
    data = json.loads(json.dumps([dict(r) for r in rows], default=_jsonable))
    set_user_pref(user, DRAFT_KEY, {'saved': dt.datetime.now().strftime('%d-%m %H:%M'), 'file': filename or '',
                                    'rows': data, 'selected': list(selected) if selected is not None else None,
                                    'portal_done': bool(portal_done)})


def load_draft(user):
    from data_layer import get_user_pref
    d = get_user_pref(user, DRAFT_KEY, None)
    return d if d and d.get('rows') else None


def clear_draft(user):
    from data_layer import set_user_pref
    set_user_pref(user, DRAFT_KEY, None)


PORTAL_OPEN_WAIT = 6.0     # (old: seconds his page got in the Portal tab; still used for the 'about x min' estimate)
PORTAL_ROUNDS = 3          # tries per player at most (one page request = one try): round 1 for everyone, then round 2
                           # for the ones that didn't come through, then back to those for round 3
PORTAL_ROUND_WAIT = 6.0    # (old: seconds between tries)
PORTAL_RETRY_PAUSE = 8.0   # seconds before the server goes back to the pages that didn't come through
PORTAL_RETRY_WHY = ('timeout', 'error', 'blocked', 'empty', 'birthday')   # worth asking the server again; not 'unknown':
                           # the Portal hides those players from anyone not logged in (tested Nov 2026: 8 of 14 NT
                           # players hidden without a login, all 14 there with it), so only your browser gets them
PORTAL_SLOW_PER_PLAYER = 2.5   # seconds per page from your browser above which the panel explains why it's slow
PORTAL_AUTO_CHOICE = None  # (tests only) the order to pick in, e.g. ('tab', 'hattid', 'bookmark'); None: you choose
PORTAL_BOOKMARK_IDLE = 300 # the 📤 last-try panel: seconds without a page from your browser before it goes on without it
PORTAL_POPUP_IDLE = 600    # seconds the 'need your Portal login' popup waits for 📤 before going on without it
PORTAL_PROBE = 9           # after this many pages without a single player, the server can't see them (no Portal login)
PORTAL_BROWSER_CLICK_WAIT = 120   # seconds to click 📤 in the Portal tab when the server can't see the players
PORTAL_PARALLEL = 3        # pages the server reads at the same time (more could make the Portal refuse the app)
PORTAL_BROWSER_WAIT = 300  # seconds the import waits for pages from your browser (📤 in the Portal tab) ...
PORTAL_BROWSER_IDLE = 60   # ... or until nothing new arrived for this long
PORTAL_WALK_WAIT = 45      # tab-walk: seconds the server keeps checking a player after your Portal tab opened him
PORTAL_WALK_POLL = 1.0     # ... checking every this many seconds (the Portal needs ~4-5 s for a cold player; checking
#                            every 3 s found him up to 3 s late, and the tab waited for that: ~6 s a player on Render)
PORTAL_SLOW_PAGE = 20.0    # seconds per page (average) above which the Portal counts as slow for the app: it offers ⚡ Hattid
PORTAL_WALK_DWELL = 5.0    # tab-walk: seconds your tab stays on a player before it opens the next (the Portal keeps
#                            fetching him; tested Nov 21 2026: 9 cold players opened 2 s each were all in within 45 s).
#                            5 s = about the time the Portal needs per hidden player (it fetches them one at a time):
#                            faster only builds a queue, and players at the back of a long list missed their 45 s
#                            check and needed a second pass
PORTAL_WALK_PASSES = 3     # tab-walk: players still missing at the end get walked again (patient: twice the wait)
PORTAL_HEALTH_N = 5        # 🌐 Portal: the first players, one at a time, with more time: nothing at all -> the Portal isn't
PORTAL_HEALTH_LIMIT = 25   # working right now, say so and stop (use ⚡ Hattid) instead of waiting on it for minutes
PORTAL_WALK_DEAD = 5       # the tab-walk: this many in a row and none came through -> the Portal isn't fetching players: stop
PORTAL_WALK_HINT = 3       # after this many walked players in a row that didn't come through: 'logged in there?'
PORTAL_BROWSER_GRACE = 15  # seconds to see whether 📤 was clicked at all before going on without it


HATTID_API = 'https://hattid.com/api/player/{pid}'
HATTID_TIMEOUT = (6, 20)
HATTID_PARALLEL = 2         # gently: Hattid is someone's free project
HATTID_PAUSE = 0.3
# Hattid's general position (from his league matches) -> a match slot; the import's own rules make it a position
HATTID_SLOT = {'keeper': 'GK', 'goalkeeper': 'GK', 'defender': 'CD', 'wingback': 'WB', 'midfielder': 'IM',
               'winger': 'W', 'forward': 'FW'}


def hattid_fetch(pid):
    """Wage and general position from Hattid (hattid.com, collects every league match through CHPP), for when the
    Hattrick Portal is down or doesn't have him: (info, '') in the Portal's format, or (None, why). Tested Nov 2026 on
    214 San Marino players: 213 found, wages equal to the Portal's 143 of 144; its position is only a general group
    (and from league matches, while the Portal shows his very last match), so it's marked for you to check."""
    import os
    import requests
    if os.environ.get('TT_NO_HATTID'):
        return None, 'hattid_off'           # (switched off: the tests never ask the real site)
    try:
        pid = int(pid)
        hdr = {'User-Agent': 'Tooltrick (Hattrick toolkit; one player on request, when the Hattrick Portal fails)'}
        d = requests.get(HATTID_API.format(pid=pid) + '/playerDetails', timeout=HATTID_TIMEOUT, headers=hdr)
        if int(getattr(d, 'status_code', 200) or 200) != 200:
            return None, 'hattid_missing'
        det = d.json()
        cur = det.get('currentPlayerCharacteristics') or {}
        if not cur.get('salary'):
            return None, 'hattid_missing'
        p = requests.get(HATTID_API.format(pid=pid), timeout=HATTID_TIMEOUT, headers=hdr).json()
    except Exception:
        return None, 'hattid_error'
    league, native = p.get('leagueId'), det.get('nativeLeagueId')
    slot = HATTID_SLOT.get(str(cur.get('position') or '').lower())
    info = {'name': f"{det.get('firstName', '')} {det.get('lastName', '')}".strip(), 'id': pid,
            'wage': float(cur['salary']) / 10.0,          # Hattrick's money unit is 1/10 euro; as paid (abroad +20%)
            'wage_text': 'Hattid', 'foreign': bool(league and native and league != native),
            'updated': None, 'last_slot': None, 'tracker_group': slot, 'source': 'hattid',
            'tsi': cur.get('tsi'), 'form': cur.get('form')}
    try:                    # specialty code (0 none, 1 Technical, 2 Quick ...); injury: -1 healthy, else weeks
        info['spec'] = {1: 'Technical', 2: 'Quick', 3: 'Powerful', 4: 'Unpredictable', 5: 'Head', 6: 'Resilient',
                        8: 'Support'}.get(int(cur.get('speciality') or 0), 'None')
        info['injury'] = max(0, int(cur.get('injuryLevel', -1)))
    except (TypeError, ValueError):
        pass
    try:                    # age in days (17 years 8 days = 17 * 112 + 8); Hattid has no stamina
        info['age'], info['days'] = int(cur['age']) // 112, int(cur['age']) % 112
    except (KeyError, TypeError, ValueError):
        pass
    return info, ''


def portal_walk_js(url):
    """JS that moves the Portal tab (opened by the panel's button) to this page: true, or false when that tab is gone."""
    return ('(() => { const w = window.__ttHtpWin; if (!w || w.closed) return false; '
            f'try {{ w.location.href = {json.dumps(url)}; return true; }} catch (e) {{ return false; }} }})()')


def portal_page_url(pid):
    """His Hattrick Portal page as you open it in the browser (opening it makes the Portal fetch / update him). The
    Tracker address: the old /Player.aspx no longer answers (Nov 20 2026: it hung, the tab your click opened stayed
    black on '127.0.0.1'), /Tracker/Player.aspx gives his page."""
    from ht_engine import player_links
    _, htp = player_links(pid)
    return htp or None


def position_from_lists(cands, spec=None, slot=None, group=None):
    """The position from the national-team lists he's on (Portal tracker), with his specialty:
    a Powerful player on a PNF or PDIM list is that, a Technical one on a DFW list a DFW (TDF); otherwise the
    first list position that fits his last match, else the first one.
    group: the kind of player his list and filter names say in words (tracker_group). When he's on lists of more
    than one kind, only the ones of that kind count (Dec 2026: Estonian wing backs on a list with 'FW' in its name
    all became NFW)."""
    from ht_engine import refine_position_by_specialty, slot_fits_position
    if not cands:
        return None
    if group and len(cands) > 1:
        fit = [c for c in cands if slot_fits_position(group, c)]
        if fit:
            cands = fit
    spec = str(spec or '').strip()
    pick = None
    for want, needs in (('PNF', 'Powerful'), ('PDIM', 'Powerful'), ('DFW', 'Technical')):
        if spec == needs and want in cands:
            pick = want; break
    if not pick and slot:
        pick = next((c for c in cands if slot_fits_position(slot, c)), None)
    return refine_position_by_specialty(pick or cands[0], spec)


def skills_say_keeper(row):
    """What his real skills say: 'K' (keeper skill 8+ and above every outfield skill), 'field' (an outfield skill 8+
    above his keeper skill), or None when there are no real skills (none, the 5-5-5-4-5 placeholders, or calculated
    ones: those come from his position, so they can't check it)."""
    try:
        v = {k: float(row.get(k)) for k in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC')}
    except (TypeError, ValueError):
        return tsi_wage_say_field(row)
    if placeholder_skills(v):
        return tsi_wage_say_field(row)
    try:
        est = float(row.get('HTMS_est') or 0)
    except (TypeError, ValueError):
        est = 0.0
    if est >= 1 or ('skills' in missing_set(row) and 'Skills' not in str(row.get('_kept') or '')):
        return tsi_wage_say_field(row)
    out = max(v['DE'], v['PM'], v['WI'], v['Pas'], v['SC'])
    if v['GK'] >= 8 and v['GK'] > out:
        return 'K'
    if out >= 8 and out > v['GK']:
        return 'field'
    return None


KEEPER_WAGE_TOO_LOW = 0.7   # his wage below 70% of the least a keeper with his TSI earns: not a keeper


def tsi_wage_say_field(row):
    """No real skills: TSI and wage alone. A keeper's TSI comes from his keeper skill only (3 x (GK-1)^3.36 x
    form), so his TSI gives his keeper skill, and that skill alone already sets a minimum wage. A field player's TSI
    grows much faster with his skills: read as a keeper, his TSI asks a wage far above what he earns. 'field' when his
    wage is under 70% of that minimum, else None (can't tell). Tested on 2,940 Reference DB players (form assumed 8,
    the safe side): 1,817 of 2,636 field players caught, 15 of 304 keepers wrongly (old TSI / injuries there); the
    real form from the file makes it sharper. A keeper can't be told this way: a field player can earn like one."""
    m = missing_set(row)
    if 'TSI' in m or 'Loon' in m:
        return None
    try:
        tsi, wage = float(row.get('TSI') or 0), float(row.get('Loon') or 0)
        age = float(row.get('Leeftijd') or 0)
        form = float(row.get('Vorm') or 0) or 8.0
    except (TypeError, ValueError):
        return None
    if tsi <= 0 or wage <= 0 or age <= 0:
        return None
    form = max(2.0, min(form, 8.99))
    if _f(row.get('Foreign'), 0):
        wage /= 1.2                         # (the wage as paid abroad has 20% on top)
    try:
        from ht_engine import _tsi_wage_exact
        agef = max(0.1, 1 - 0.1 * (age - 30)) if age > 30 else 1.0
        from ht_engine import KEEPER_TSI_C as _KTC, KEEPER_TSI_E as _KTE
        gk = 1 + (tsi / agef / (_KTC * (form - 1) ** 0.5)) ** (1 / _KTE)
        _t, w_min = _tsi_wage_exact(age, row.get('Specialiteit'), form, 6.0, min(gk, 22.0), 1, 1, 1, 1, 1, 0)
    except Exception:
        return None
    return 'field' if w_min > 0 and wage < KEEPER_WAGE_TOO_LOW * w_min else None


# Position check after an import (Nov 22 2026): Hattrick's own CSV categories are reliable, but 'Extra 1 / 2',
# 'Not assigned', 'Substitute' and 'Reserve' say nothing about where he plays (often multi-skill players whose
# ratings were close in several slots). Those, and players whose real skills point at another line, get a
# suggestion with the reasons; nothing changes until the user applies it.
POSITION_CHECK_ENABLED = True
DOUBTFUL_CATEGORIES = {'extra1', 'extra 1', 'extra2', 'extra 2', 'not assigned', 'notassigned', 'substitute',
                       'reserve', 'reserved', 'niet toegewezen', 'wissel', 'reservespeler'}
POSITION_CLOSE_CALL = 0.015      # two lines fit his skill shape within this (cosine): a close call
_SHAPE_POSITIONS = ('NCD', 'OCD', 'CAD', 'NWB', 'SHWB', 'PDIM', 'NIM', 'OIM-Q', 'OIM-H', 'NW', 'WTM', 'DFW', 'NFW', 'PNF')


def real_skills(row):
    """(gk, de, pm, wi, pas, sc) when the row has real skills (from the file, or kept real ones), else None."""
    try:
        v = {k: float(row.get(k)) for k in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC')}
    except (TypeError, ValueError):
        return None
    if placeholder_skills(v):
        return None
    try:
        est = float(row.get('HTMS_est') or 0)
    except (TypeError, ValueError):
        est = 0.0
    if est >= 1 or row.get('_auto') or ('skills' in missing_set(row) and 'Skills' not in str(row.get('_kept') or '')):
        return None
    return tuple(v[k] for k in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC'))


def _stars(rating):
    try:
        r = float(rating)
    except (TypeError, ValueError):
        return ''
    if pd.isna(r) or r <= 0:
        return ''
    return f'{r:g}★'


def position_check(row):
    """What the app thinks of his position: {'suggest', 'level' ('sure'|'likely'|'close'|'unknown'), 'why' [..],
    'alts' [..], 'file', 'now'}, or None when there is nothing to check."""
    from ht_engine import position_family, _shape_score
    now = str(row.get('Positie') or '').strip()
    file_cat = str(row.get('_pos_file') or '').strip()
    doubtful = file_cat.lower() in DOUBTFUL_CATEGORIES or (file_cat and now not in RICHTSKILLS_DEFAULT)
    if row.get('_pos_checked'):
        return None
    if file_cat and not doubtful:
        # Hattrick's own category (Central Defender, Winger, ...) is reliable: only Extra / Not assigned are asked
        # about. (A 291-player HTP file with 'Central Defender' and DE 18 / WI 15 asked about every player.)
        return None
    spec = row.get('Specialiteit')
    slot = _slot_of(row) if last_match_recent(row) else None
    stars = _stars(row.get('_lm_rating'))
    why, alts, level, suggest = [], [], 'unknown', ''
    sk = real_skills(row)
    if sk is not None:
        names = (('DE', 1), ('PM', 2), ('WI', 3), ('Pas', 4), ('SC', 5))
        top = sorted(names, key=lambda t: -sk[t[1]])[:3]
        shape = ' · '.join(f'{n} {sk[i]:g}' for n, i in top)
        if sk[0] >= 8 and sk[0] > max(sk[1:]):
            suggest, level = 'K', 'sure'
            why.append(tr('Keeper skill {} is his best skill.').format(f'{sk[0]:g}'))
        else:
            suggest = refine_position_by_specialty(
                infer_position_from_skills(*sk, spec=spec, sh=row.get('SH')), spec, row.get('SH'))
            scores = sorted(((_shape_score(p, sk), p) for p in _SHAPE_POSITIONS), reverse=True)
            mine = _shape_score(suggest, sk)
            other = [(sc, p) for sc, p in scores if position_family(p) != position_family(suggest)]
            same = [p for sc, p in scores if p != suggest and position_family(p) == position_family(suggest)]
            alts = [p for sc, p in other[:2]] + same[:1]
            if other and other[0][0] >= mine - POSITION_CLOSE_CALL:
                level = 'close'
                why.append(tr('Skills {}: {} fits best, {} is close.').format(shape, suggest, other[0][1]))
            else:
                level = 'sure'
                why.append(tr('Skills {} fit {}.').format(shape, suggest))
        if slot:
            fits = slot_fits_position(slot, suggest)
            why.append(tr('Last match {} {}.').format(slot, stars).replace(' .', '.')
                       + ('' if fits else ' ' + tr("That doesn't match his skills.")))
            if not fits and level == 'sure':
                level = 'likely'
    else:
        kind = tsi_wage_say_field(row)
        if slot:
            suggest = position_from_match(slot, spec)
            if suggest == 'K' and kind == 'field':
                suggest, level = '', 'unknown'
                why.append(tr('Last match in goal, but TSI and wage are too low for a keeper.'))
            else:
                level = 'likely'
                why.append(tr('No real skills yet. Last match {} {}.').format(slot, stars).replace(' .', '.'))
                if kind == 'field' and suggest != 'K':
                    why.append(tr('TSI and wage say he is not a keeper.'))
        elif kind == 'field':
            why.append(tr('No real skills yet. TSI and wage say he is not a keeper.'))
        else:
            why.append(tr('No real skills and no last match: not enough to go on.'))
    if file_cat.lower() in DOUBTFUL_CATEGORIES:
        why.insert(0, tr('Hattrick lists him as {}.').format(file_cat))
    disagrees = bool(suggest) and bool(now) and now in RICHTSKILLS_DEFAULT and \
        position_family(suggest) != position_family(now) and sk is not None
    if not (doubtful or disagrees):
        return None
    if not doubtful and suggest == now and level == 'sure':
        return None
    for p in (now,):
        if p and p in RICHTSKILLS_DEFAULT and p != suggest and p not in alts:
            alts.append(p)
    alts = [p for p in dict.fromkeys(alts) if p and p != suggest]
    return {'suggest': suggest, 'level': level, 'why': why, 'alts': alts, 'file': file_cat, 'now': now}


def position_checks(rows):
    """[(row index, check)] for the rows worth a look, unsure ones first."""
    order = {'close': 0, 'unknown': 1, 'likely': 2, 'sure': 3}
    out = []
    for i, row in enumerate(rows):
        try:
            c = position_check(row)
        except Exception:
            c = None
        if c:
            out.append((i, c))
    return sorted(out, key=lambda t: order.get(t[1]['level'], 9))


def apply_position(row, pos):
    """Set his position from the check (or by hand there): marks it checked so a re-run doesn't ask again."""
    row['Positie'] = pos
    miss = missing_set(row)
    miss.discard('Positie')
    row['_missing'] = ','.join(sorted(miss))
    row['_pos_checked'] = True
    row.pop('_pos_from_match', None)
    row['Data'] = data_badge(row)


POSITION_CHECK_CSS = """
.tt-pc-chip{font-size:12px;padding:1px 8px;border-radius:8px;background:rgba(128,128,128,.14);white-space:nowrap}
.tt-pc-sure{font-size:12px;padding:1px 8px;border-radius:8px;background:rgba(33,186,69,.16);color:#1f8a3a}
.tt-pc-close{font-size:12px;padding:1px 8px;border-radius:8px;background:rgba(242,192,55,.22);color:#9a6a00}
.tt-pc-unknown{font-size:12px;padding:1px 8px;border-radius:8px;background:rgba(128,128,128,.14)}
body.body--dark .tt-pc-sure{color:#7ee2a0} body.body--dark .tt-pc-close{color:#f5d27a}
.tt-pc-row{border-top:1px solid rgba(128,128,128,.22);padding:10px 0}
"""
POSITION_LEVEL = {'sure': ('sure', 'tt-pc-sure'), 'likely': ('likely', 'tt-pc-sure'),
                  'close': ('close call', 'tt-pc-close'), 'unknown': ('not sure', 'tt-pc-unknown')}


def position_check_dialog(rows, checks, on_change=None):
    """The 'Check N positions' pop-up after an import: suggestion, reasons, alternatives; Apply / Keep per player
    or for all. Nothing changes until Apply."""
    ui.add_css(POSITION_CHECK_CSS)
    pending = {}
    with ui.dialog() as dlg, ui.card().classes('p-4').style('max-width: 760px; width: 100%;'):
        body = {}

        def _fold():
            # minimise: only the title stays; click again to see the players
            on = not body['col'].visible
            for el in body.values():
                el.set_visibility(on)
            fold_btn.props(f"icon={'remove' if on else 'expand_more'}")
            # minimised it moves to the bottom and lets you use the page behind it
            dlg.props(remove='seamless position') if on else dlg.props('seamless position=bottom')
        with ui.row().classes('w-full items-center justify-between no-wrap'):
            with ui.row().classes('items-baseline gap-2 no-wrap'):
                ui.label(tr('Check {} positions').format(len(checks)) if len(checks) != 1 else tr('Check 1 position')) \
                    .classes('text-base font-medium')
                ui.label(tr('before saving')).classes('text-xs text-gray-500')
            with ui.row().classes('items-center gap-1 no-wrap'):
                fold_btn = ui.button(icon='remove', on_click=_fold, color=None).props('flat round dense aria-label="Minimise"') \
                    .mark('pos-check-fold')
                # close: nothing changes; the 🔍 Check positions button opens it again
                ui.button(icon='close', on_click=lambda: dlg.close(), color=None).props('flat round dense aria-label="Close"') \
                    .mark('pos-check-close')
        body['intro'] = ui.label(tr('Hattrick says Extra or Not assigned for these players, or the clues disagree. Check the '
                                    'suggestion, pick another position or keep it as it is.')).classes('text-sm text-gray-500')

        def _done(box, txt):
            box.clear()
            with box:
                ui.label('✓ ' + txt).classes('text-sm text-positive')

        def _apply(i, sel, box):
            if not sel.value:
                ui.notify(tr('Pick a position first.'), type='warning')
                return
            apply_position(rows[i], sel.value)
            pending.pop(i, None)
            _done(box, tr('Set to {}').format(sel.value))
            if on_change:
                on_change()
            if not pending:
                dlg.close()

        def _keep(i, box):
            rows[i]['_pos_checked'] = True
            pending.pop(i, None)
            _done(box, tr('Kept'))
            if on_change:
                on_change()      # (saves the draft, so 'Kept' survives a reload)
            if not pending:
                dlg.close()

        with ui.column().classes('w-full gap-0').style('max-height: 60vh; overflow-y: auto;') as _list_col:
            body['col'] = _list_col
            for i, c in checks:
                row = rows[i]
                with ui.row().classes('tt-pc-row w-full items-center justify-between no-wrap gap-3'):
                    with ui.column().classes('gap-1').style('min-width: 0; flex: 1;'):
                        with ui.row().classes('items-center gap-2'):
                            ui.label(str(row.get('Speler', ''))).classes('text-sm font-medium')
                            if c['file']:
                                ui.label(tr('file: {}').format(c['file'])).classes('tt-pc-chip')
                            if c['now']:
                                ui.label(tr('now: {}').format(c['now'])).classes('tt-pc-chip')
                            if c['suggest']:
                                ui.label('→').classes('text-gray-500 text-sm')
                                txt, cls = POSITION_LEVEL.get(c['level'], POSITION_LEVEL['unknown'])
                                ui.label(f"{c['suggest']} · {tr(txt)}").classes(cls)
                        ui.label(' '.join(c['why'])).classes('text-xs text-gray-500')
                    opts = [p for p in dict.fromkeys([c['suggest']] + c['alts'] + POSITION_OPTIONS) if p]
                    with ui.row().classes('items-center gap-1 no-wrap') as box:
                        sel = ui.select(opts, value=c['suggest'] or (c['now'] if c['now'] in opts else None)) \
                            .props('dense outlined options-dense').style('width: 96px')
                        ui.button(tr('Apply'), on_click=lambda i=i, sel=sel, box=box: _apply(i, sel, box)) \
                            .props('outline dense no-caps').classes('px-2')
                        ui.button(tr('Keep'), on_click=lambda i=i, box=box: _keep(i, box)) \
                            .props('flat dense no-caps').classes('px-2')
                    pending[i] = (sel, box)

        def _all(apply_them):
            for i, (sel, box) in list(pending.items()):
                if apply_them and sel.value:
                    apply_position(rows[i], sel.value)
                    _done(box, tr('Set to {}').format(sel.value))
                else:
                    rows[i]['_pos_checked'] = True
                    _done(box, tr('Kept'))
            pending.clear()
            if on_change:
                on_change()
            dlg.close()

        with ui.row().classes('w-full justify-end gap-2 mt-3') as _btns:
            body['btns'] = _btns
            ui.button(tr('Keep all'), on_click=lambda: _all(False)).props('outline no-caps')
            ui.button(tr('Apply all suggestions'), on_click=lambda: _all(True)).props('unelevated no-caps color=primary')
    return dlg


def portal_position_update(row, info, today=None):
    """Position from his Portal page / Hattid, checked against his real skills (Nov 22 2026: players with DE 18 came
    out as keeper, because his last match was in goal or Hattid said 'keeper'): a field player isn't made a keeper and
    a keeper isn't made a field player; then his skills pick the position."""
    if row.get('_pos_checked'):
        # you settled his position in the 'Check positions' pop-up (Apply or Keep): the Portal / Hattid don't change it
        return None, 'position checked by you'
    res, why = _portal_position_raw(row, info, today)
    if not res or not res.get('Positie'):
        return res, why
    kind = skills_say_keeper(row)
    if kind == 'field' and res['Positie'] == 'K':
        try:
            sk = [float(row.get(k)) for k in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC')]
            if placeholder_skills(dict(zip(('GK', 'DE', 'PM', 'WI', 'Pas', 'SC'), sk))) or max(sk[1:]) < 8:
                raise ValueError('no real skills')
            newp = infer_position_from_skills(*sk, spec=row.get('Specialiteit'))
        except Exception:
            # (TSI and wage said field, no skills to pick his field position: leave the position open)
            return None, "his last match was in goal, but his TSI and wage say he isn't a keeper"
        return {'Positie': newp, '_pos_from_match': True, '_pos_from_skills': True}, ''
    if kind == 'K' and res['Positie'] != 'K':
        return {'Positie': 'K', '_pos_from_match': True, '_pos_from_skills': True}, ''
    return res, why


def _portal_position_raw(row, info, today=None):
    """Position from his Portal page (where he played his last match), for a row without a position:
    ({'Positie': 'NCD', '_lm_slot': 'CD', '_lm_date': ..., '_pos_from_match': True}, '') or (None, why)."""
    import datetime as dt
    lp = position_from_lists((info or {}).get('list_positions'), row.get('Specialiteit'), (info or {}).get('last_slot'),
                             (info or {}).get('tracker_group'))
    if lp:            # the NT lists he's on say it best
        return {'Positie': lp, '_pos_from_match': True, '_pos_from_list': True}, ''
    slot = (info or {}).get('last_slot')
    grp = (info or {}).get('tracker_group')
    if grp and grp in MATCH_SLOT_DEFAULT:
        # the tracker's filters / list names say what kind of player he is ('Defensas centrales', 'Inners'); his last
        # match only when it was in that kind of slot (players often play elsewhere for training)
        if slot == grp:
            newp = position_from_match(slot, row.get('Specialiteit'), info.get('last_pos_text'))
        else:
            newp = position_from_match(grp, row.get('Specialiteit'))
        _tsk = info.get('tracker_skills') or {}
        if newp == 'NWB' and 'SH' in _tsk:
            newp = refine_position_by_specialty(newp, row.get('Specialiteit'), int(_tsk['SH'][0]) + 0.5)
        return {'Positie': newp, '_pos_from_match': True, '_pos_from_list': True}, ''
    if not slot:
        return None, 'no last match on his Portal page'
    lmd = info.get('last_match_date')
    out = {'_lm_slot': slot, '_lm_date': lmd.isoformat() if isinstance(lmd, dt.date) else None}
    if isinstance(lmd, dt.date) and ((today or dt.date.today()) - lmd).days > LAST_MATCH_MAX_AGE_DAYS:
        return None, f'last match {lmd.strftime("%d-%m-%Y")}, too long ago for his position'
    newp = position_from_match(slot, row.get('Specialiteit'), info.get('last_pos_text'))
    _tsk = info.get('tracker_skills') or {}
    if newp == 'NWB' and 'SH' in _tsk:          # a Portal tracker knows his set pieces: SHWB with 8+
        newp = refine_position_by_specialty(newp, row.get('Specialiteit'), int(_tsk['SH'][0]) + 0.5)
    out.update(Positie=newp, _pos_from_match=True)
    return out, ''


@ui.page('/import')
def import_page():
    apply_theme()
    user = require_login()
    if not user:
        return
    render_sidebar(user, '/import')

    with ui.column().classes('w-full max-w-6xl mx-auto p-2 md:p-4'):
        page_title('/import')
        hub_tabs(IMPORT_TABS, '/import')      # 📥 Import · ♻️ Update · 🗄️ Reference players

        state = {'rows': []}
        browser_pages = {}      # player ID -> his Portal page, sent from the Portal tab with the 📤 bookmark

        def _got_portal_page(e):
            try:
                import ht_paste as _HP
                info = _HP.parse_portal(str((e.args or {}).get('text') or ''))
            except Exception:
                info = None
            if info and info.get('id'):
                browser_pages[int(info['id'])] = info
        ui.on('tt_portal_page', _got_portal_page)

        def _got_portal_progress(e):
            a = e.args or {}
            try:
                state['browser_progress'] = (int(a.get('done') or 0), int(a.get('total') or 0))
            except (TypeError, ValueError):
                pass
        ui.on('tt_portal_progress', _got_portal_progress)

        def _got_portal_walk(_e):
            # registered here, once, while the page is built: adding it when the panel opened changed the page's
            # listeners afterwards ('Event listeners changed after initial definition'): the browser redrew the whole
            # page and showed a black screen instead of the Portal window (Nov 2026)
            cb = state.get('walk_start')
            if cb:
                cb()
        ui.on('tt_portal_walk', _got_portal_walk)
        ui.timer(0.5, lambda: ui.run_javascript(PORTAL_LISTEN_JS), once=True)
        preview_card = ui.column().classes('w-full')

        # An import that wasn't confirmed yet (the page reloaded, the laptop slept, another device): carry on with it.
        _draft = load_draft(user)
        if _draft:
            state.update(rows=_draft['rows'], file=_draft.get('file', ''), restored=_draft,
                         portal_done=_draft.get('portal_done', False))
            _a = next((r.get('_asof') for r in _draft['rows'] if r.get('_asof')), None)   # the export moment kept
            state.update(asof=_a, asof_src='name' if (_a and file_moment(_draft.get('file', ''))) else ('typed' if _a else 'none'))

        def persist():
            """Saves the import in progress (called after every change)."""
            try:
                state.get('update_complete', lambda: None)()
            except Exception:
                pass
            try:
                tbl = state.get('table')
                sel = [r.get('_row_id') for r in tbl.selected] if tbl is not None else None
                save_draft(user, state['rows'], sel, state.get('file', ''), state.get('portal_done', False))
            except Exception:
                pass
        state['persist'] = persist
        _client = ui.context.client

        def _close_position_check():
            """A check pop-up still open from an earlier file goes away (Dec 2026: it stayed over a new upload)."""
            d = state.pop('pos_dlg', None)
            if d is not None:
                try:
                    d.close()
                    d.delete()
                except Exception:
                    pass
        state['close_position_check'] = _close_position_check

        def open_position_check(quiet=True):
            """The 'Check positions' pop-up for the players still to check (after the upload, after a Portal / Hattid
            run, and with the 🔍 button under the table). -> how many."""
            rows = state.get('rows') or []
            checks = position_checks(rows) if POSITION_CHECK_ENABLED else []
            if checks:
                def _pos_changed():
                    render_preview.refresh()
                    persist()
                _close_position_check()
                with _client.content:      # (outside the preview: a refresh would delete it)
                    state['pos_dlg'] = position_check_dialog(rows, checks, _pos_changed)
                    state['pos_dlg'].open()
            elif not quiet:
                ui.notify(tr('All positions are checked.'), type='positive')
            return len(checks)
        state['open_position_check'] = open_position_check

        def finish_line():
            """'✅ Hattid finished: 90/90 found.' for the last run, counted again now (a player filled in later with
            ✏️ or the 📤 bookmark counts too); '' when there was no run."""
            lr = state.get('last_run')
            if not lr:
                return ''
            ids = set(lr['ids'])
            left = sum(1 for r in state.get('rows') or [] if int(_f(r.get('PlayerID'), 0)) in ids and 'Loon' in missing_set(r))
            txt = tr('✅ Hattid finished: {d}/{t} found.' if lr['hattid'] else
                     '✅ Hattrick Portal finished: {d}/{t} found.').format(d=len(ids) - left, t=len(ids))
            if left:
                txt += ' ' + tr('{n} not found: see the links below.').format(n=left)
            return txt

        async def take_inbox(_e=None):
            """Players you sent with the 📤 bookmark (in another tab) since: filled into this import."""
            if not state.get('rows') or state.get('portal_running'):
                return
            try:
                box = await run.io_bound(get_user_pref, user, IMPORT_INBOX, {})
            except Exception:
                return
            if not box:
                return
            done, left = apply_inbox(state['rows'], box)
            if not done:
                return
            try:
                await run.io_bound(set_user_pref, user, IMPORT_INBOX, left)
            except Exception:
                pass
            render_preview.refresh()
            persist()
            ui.notify(tr('From the 📤 bookmark: {names}.').format(names=', '.join(done[:5]) + (' …' if len(done) > 5 else '')),
                      type='positive', timeout=8000)
        ui.on('tt_focus', take_inbox)

        # ── Step 1: Upload ──────────────────────────────────────────────────
        def make_row_id(row, idx):
            try:
                pid = int(row.get('PlayerID', 0) or 0)
            except (TypeError, ValueError):
                pid = 0
            return f'pid_{pid}' if pid else f'row_{idx}_{str(row.get("Speler", ""))}'

        def parse_upload(content, filename):
            fname = filename.lower()
            if fname.endswith('.hrf'):
                buf = io.BytesIO(content)
                buf.name = filename
                return parse_hrf_to_dataframe(buf, user)
            elif fname.endswith('.xlsx'):
                raw = pd.read_excel(io.BytesIO(content))
            else:
                buf = io.BytesIO(content)
                buf.name = filename
                raw = read_uploaded_csv(buf)
            out = import_nt_players_csv(raw, user)
            out.attrs['htp'] = is_htp_export(raw)
            return out

        async def handle_upload(e):
            try:
                content = await e.file.read()
                df = parse_upload(content, e.file.name)
                if df.empty:
                    ui.notify('⚠️ No valid player rows found in that file.', type='warning')
                    return
                state.get('close_position_check', lambda: None)()
                # The kr setting was switched on by the app for an earlier HTP file: a next file (a Hattrick export
                # in euro) must not be read in kronor (its wages came out 10x too low).
                _auto = state.pop('cur_auto', False)
                if _auto and not df.attrs.get('htp') and cur_select.value == CUR_SEK:
                    cur_select.set_value(CUR_EUR)
                elif _auto and df.attrs.get('htp'):
                    state['cur_auto'] = True        # (another HTP file: kr stays, still the app's choice)

                rows = []
                # An HTP export has its wages in Hattrick's base unit (kronor, 10 per euro): Velde's 422000 is €42,200.
                # Read as euro, every wage was 10x too high: wrong skills, and the calculation fell back to the slow
                # solver for every player (291 players never finished on the server).
                to_sek = bool(df.attrs.get('htp')) and cur_select.value == CUR_EUR
                rate = WAGE_RATES[CUR_SEK] if to_sek else wage_rate()
                for idx, r in df.reset_index(drop=True).iterrows():
                    row = r.to_dict()
                    if 'Loon' in row and pd.notna(row['Loon']):
                        row['_wage_raw'] = float(row['Loon'])        # as in the file
                        row['Loon'] = float(row['Loon']) * rate      # in euro
                    for numcol in ['TSI', 'Loon', 'HTMS', 'HTMS28'] + EDIT_SKILL_FIELDS:
                        if numcol in row and pd.notna(row[numcol]):
                            row[numcol] = round(float(row[numcol]), 2)
                    if 'Leeftijd' in row and pd.notna(row['Leeftijd']):
                        row['Leeftijd'] = int(row['Leeftijd'])
                    row['_row_id'] = make_row_id(row, idx)
                    row['Data'], row['Played'] = data_badge(row), played_badge(row)
                    rows.append(row)

                # Recognise players already in the roster (by PlayerID, else by name). For those,
                # fields the file doesn't contain keep the roster's value (wage, position, skills…),
                # and the TSI change since the last import is shown.
                present = df.attrs.get('present')          # None (e.g. HRF): the file is complete
                try:
                    roster = load_user_db(user)
                except Exception:
                    roster = pd.DataFrame()
                by_id, by_name = {}, {}
                if roster is not None and not roster.empty:
                    for _, pr in roster.iterrows():
                        rec = pr.to_dict()
                        try:
                            rid = int(float(rec.get('PlayerID') or 0))
                        except (TypeError, ValueError):
                            rid = 0
                        if rid:
                            by_id[rid] = rec
                        by_name[str(rec.get('Speler', '')).strip().lower()] = rec
                n_upd = 0
                for row in rows:
                    try:
                        rid = int(float(row.get('PlayerID') or 0))
                    except (TypeError, ValueError):
                        rid = 0
                    prev = by_id.get(rid) if rid else None
                    if prev is None:
                        prev = by_name.get(str(row.get('Speler', '')).strip().lower())
                    if prev is None:
                        row['Status'], row['TSI Δ'] = tr('🆕 new'), ''
                        continue
                    n_upd += 1
                    row['Status'] = tr('♻️ update')
                    old_tsi = float(prev.get('TSI') or 0)
                    row['TSI Δ'] = f"{float(row.get('TSI') or 0) - old_tsi:+,.0f}" if old_tsi > 0 else ''
                    if not rid and prev.get('PlayerID'):
                        row['PlayerID'] = prev.get('PlayerID')
                    if present is not None:
                        kept = []
                        miss = missing_set(row)
                        for field, cols_, label in KEEP_GROUPS:
                            # In the file AND filled in for this player: use the file's value.
                            # (A column only some rows fill, e.g. wage for new players, doesn't
                            # wipe the roster value of the others.)
                            if field in present and field not in miss:
                                continue
                            vals = {c: prev.get(c) for c in cols_}
                            if all(v is None or (isinstance(v, float) and pd.isna(v)) for v in vals.values()):
                                continue
                            if field == 'Positie' and not str(vals['Positie'] or '').strip():
                                continue
                            if field == 'Loon' and not float(vals['Loon'] or 0) > 0:
                                continue
                            if field == 'HTMS' and not float(vals['HTMS'] or 0) > 0:
                                continue
                            if field in ('skills', 'HTMS') and placeholder_skills(prev):
                                # an older version saved him with the 5-5-5-4-5 placeholders: keeping those made
                                # auto-calculate say 'nothing to calculate' and the skills stayed 5-5-5 (Nov 2026)
                                continue
                            row.update({c: (round(float(v), 2) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
                                        for c, v in vals.items() if v is not None})
                            if field == 'Loon':
                                row['_wage_raw'] = None     # roster wage is already in euro
                            miss.discard(field)
                            kept.append(label)
                        row['_missing'] = ','.join(sorted(miss))
                        row['_kept'] = ', '.join(kept)
                        row['Data'], row['Played'] = data_badge(row), played_badge(row)

                # Keeper or not: his real skills decide (Nov 22 2026: players with DE 18 were keepers in the roster,
                # kept from an earlier import whose Portal 'last match' was in goal; a re-import kept that)
                for row in rows:
                    kind = skills_say_keeper(row)
                    pos_now = str(row.get('Positie') or '')
                    if kind == 'field' and pos_now == 'K':
                        try:      # (imported at the top: a local import here broke the code below it)
                            sk = [float(row.get(k)) for k in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC')]
                            if placeholder_skills(dict(zip(('GK', 'DE', 'PM', 'WI', 'Pas', 'SC'), sk))) \
                                    or max(sk[1:]) < 8 or 'skills' in missing_set(row) and 'Skills' not in str(row.get('_kept') or ''):
                                # only TSI and wage said 'not a keeper': no skills to pick his field position from,
                                # so the position is open again (⚠️), for the Portal / Hattid or you
                                row['Positie'] = ''
                                row['_missing'] = ','.join(sorted(missing_set(row) | {'Positie'}))
                            else:
                                row['Positie'] = infer_position_from_skills(*sk, spec=row.get('Specialiteit'))
                                row['_pos_from_skills'] = True
                        except Exception:
                            pass
                        row['Data'] = data_badge(row)
                    elif kind == 'K' and pos_now and pos_now != 'K':
                        row['Positie'] = 'K'
                        row['_pos_from_skills'] = True
                    if row.get('_pos_from_skills'):
                        row['Data'] = data_badge(row)

                # The file only had a general group ('Forward', 'Inner Midfielder', 'Wing back'): the exact position
                # from his skills when the file has them, otherwise from his specialty (Powerful forward -> PNF,
                # Technical forward -> DFW / TDF; a wing back is SHWB only with set pieces 8+).
                _slot_of_default = {v: k for k, v in MATCH_SLOT_DEFAULT.items()}
                for row in rows:
                    if not row.get('_pos_general') or 'Positie' in missing_set(row):
                        continue
                    gslot = _slot_of_default.get(row.get('Positie'))
                    if gslot in (None, 'GK', 'CD', 'W'):
                        continue
                    spec_r = row.get('Specialiteit')
                    newp = None
                    if 'skills' not in missing_set(row):
                        try:
                            sk = [float(row.get(k) or 0) for k in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC')]
                            cand = refine_position_by_specialty(
                                infer_position_from_skills(*sk, spec_r, sh=row.get('SH')), spec_r, row.get('SH'))
                            if slot_fits_position(gslot, cand):
                                newp = cand
                        except (TypeError, ValueError):
                            newp = None
                    newp = newp or position_from_match(gslot, spec_r)
                    if newp and newp != row.get('Positie'):
                        row['Positie'] = newp

                # Last match: no position in the file or roster -> start from the slot he last played
                # (IM -> NIM, W -> NW, ...; editable). Otherwise: flag a slot that doesn't fit.
                n_from_match, mismatched = 0, []
                for row in rows:
                    slot = _slot_of(row)
                    if slot and 'Positie' in missing_set(row) and last_match_recent(row):
                        row['Positie'] = position_from_match(slot, row.get('Specialiteit'))   # with his specialty
                        row['_pos_from_match'] = True
                        miss = missing_set(row)
                        miss.discard('Positie')
                        row['_missing'] = ','.join(sorted(miss))
                        n_from_match += 1
                    row['Data'], row['Played'] = data_badge(row), played_badge(row)
                    if position_mismatch(row):
                        mismatched.append(f"{row.get('Speler', '')} ({row.get('Positie')}, played {slot})")

                # The moment the file was exported (its name), in this browser's time zone: ages, days and TSI are
                # from then, so the birthday check (TSI still at last year's age?) counts from it, not from today. A
                # renamed file has no date: the field under the upload asks for it.
                _tz = state.get('tz_browser')       # (asked when the page opened: an upload doesn't wait for it)
                _lmd = []
                for row in rows:
                    _t = pd.to_datetime(row.get('_lm_date'), errors='coerce')
                    if not pd.isna(_t):
                        _lmd.append(_t.date())
                state['tz'] = _tz if isinstance(_tz, str) and _tz else 'Europe/Amsterdam'
                _m, _src = export_moment(e.file.name, state['tz'], _lmd)
                state['asof_src'] = _src
                _set_asof(rows, _m)
                # An HTP file says per player when HTP read him ('Updated'): that moment counts for each row, also
                # when the file was renamed.
                _per = [r.get('_asof_row') for r in rows]
                if any(_per):
                    for row, a in zip(rows, _per):
                        if a:
                            row['_asof'] = a
                    state['asof_src'] = 'htp'
                for row in rows:
                    row.pop('_asof_row', None)
                state['rows'] = rows
                state['portal_done'] = False      # a new file: the Portal step hasn't been done for these players
                state['file'] = e.file.name
                state.pop('restored', None)
                state['table'] = None
                save_draft(user, rows, None, e.file.name)
                asof_area.refresh()
                if mismatched:
                    ui.notify(f'⚠️ {len(mismatched)} player(s) last played outside their stored position: '
                              + ', '.join(mismatched[:4]) + (' …' if len(mismatched) > 4 else '')
                              + '. Check the Last match column.', type='warning', timeout=9000, multi_line=True)
                if n_from_match:
                    ui.notify(f'📍 {n_from_match} player(s) without a position: taken from their last match '
                              '(e.g. IM → NIM). Check with ✏️ before importing.', type='info', timeout=7000)
                if n_upd:
                    ui.notify(f'♻️ {n_upd} of {len(rows)} players are already in your roster: they will be updated.',
                              type='info', timeout=6000)
                ui.notify(f'✅ Parsed {len(rows)} players from {e.file.name}. Review below before importing.',
                          type='positive', timeout=5000)
                if to_sek:
                    cur_select.set_value(CUR_SEK)       # (re-applying gives the same numbers)
                    state['cur_auto'] = True
                    ui.notify(tr('HTP file: its wages are in Hattrick kronor, so the wage currency is set to kr (÷10).'),
                              type='info', timeout=8000)
                state.pop('last_run', None)          # (a new file: the earlier run's 'finished' line is gone)
                try:                                  # wages found before (until his birthday): no Portal needed
                    n_cached = apply_cache(rows, get_user_pref(user, PORTAL_CACHE_KEY, {}))
                except Exception:
                    n_cached = 0
                if n_cached:
                    ui.notify(tr('{n} wages from earlier imports (still valid until their birthday): no Portal needed '
                                 'for them.').format(n=n_cached), type='info', timeout=8000)
                render_preview.refresh()
                open_position_check()
            except Exception as ex:
                ui.notify(f'Import Error: {ex}', type='negative')
            finally:
                # Empty the upload box: the same file again (after Start over, or a corrected export with the same
                # name) was silently refused by the box as a duplicate (Dec 2026).
                try:
                    e.sender.reset()
                except Exception:
                    pass

        # Currency of the wages in the file. Default templates and manual entries are in euro;
        # HTP, HRF or other exports can use another currency.
        CUR_EUR, CUR_USD, CUR_SEK = '€ Euro', '$ US Dollar', 'kr Swedish krona (Hattrick base unit, ÷10)'
        # Hattrick's own unit is the Swedish krona: 1 € = 10 kr. The dollar is taken as 1:1 with
        # the euro (Hattrick's baseline); change WAGE_RATES['$'] if your files say otherwise.
        WAGE_RATES = {CUR_EUR: 1.0, CUR_USD: 1.0, CUR_SEK: 0.1}

        def wage_rate():
            return WAGE_RATES.get(cur_select.value, 1.0)

        def reapply_currency(_=None):
            # Changing the currency after uploading converts the parsed wages again.
            if not state.get('rows'):
                return
            rate = wage_rate()
            for row in state['rows']:
                if row.get('_wage_raw') is not None:
                    row['Loon'] = round(row['_wage_raw'] * rate, 2)
            render_preview.refresh()
            persist()

        # One player straight from Hattrick: a bookmark sends the page he has open (see page_receive)
        with ui.expansion('📤 One player straight from Hattrick (bookmark)').classes('w-full tt-bm-exp') \
                .props('dense header-class="text-sm"'):
            ui.label('Drag this button to your bookmarks bar once. Then on Hattrick, logged in yourself, open a player and '
                     'click it: a Tooltrick tab opens with what it read, and you choose to open him in the Auto-Solver or '
                     'add / update him on your roster. Tooltrick never sees your Hattrick login.').classes('text-xs text-gray-400')
            try:
                from page_receive import bookmark_button
                bookmark_button()
            except Exception:
                pass
            ui.label("Hattrick in English or Dutch. Bookmarks bar hidden? Ctrl+Shift+B (Mac: Cmd+Shift+B). Allow pop-ups "
                     "for hattrick.org.").classes('text-xs text-gray-400')
        def _set_asof(rows, moment):
            """Every row gets the export moment (or none: then the birthday check counts from now)."""
            state['asof'] = moment.isoformat() if moment else None
            for row in rows:
                if moment:
                    row['_asof'] = moment.isoformat()
                else:
                    row.pop('_asof', None)

        @ui.refreshable
        def asof_area():
            if not state.get('rows'):
                return
            m = parse_asof(state.get('asof'))
            src = state.get('asof_src')
            with ui.row().classes('w-full items-end gap-3 mt-2').mark('import-asof'):
                inp = ui.input(tr('File exported on (dd-mm-yyyy hh:mm)'),
                               value=m.strftime('%d-%m-%Y %H:%M') if m else '').classes('w-72').mark('import-asof-input')

                def _use(_=None):
                    import datetime as _dt
                    txt = str(inp.value or '').strip()
                    if not txt:
                        _set_asof(state['rows'], None)
                        state['asof_src'] = 'none'
                    else:
                        try:
                            v = _dt.datetime.strptime(txt, '%d-%m-%Y %H:%M') if ':' in txt else \
                                _dt.datetime.strptime(txt, '%d-%m-%Y').replace(hour=12)
                            from zoneinfo import ZoneInfo
                            v = v.replace(tzinfo=ZoneInfo(state.get('tz') or 'Europe/Amsterdam'))
                        except Exception:
                            ui.notify(tr('Use dd-mm-yyyy hh:mm, e.g. 28-11-2026 17:10'), type='warning')
                            return
                        _set_asof(state['rows'], v)
                        state['asof_src'] = 'typed'
                    save_draft(user, state['rows'], None, state.get('file', ''))
                    asof_area.refresh()
                ui.button(tr('Use'), on_click=_use).props('flat dense no-caps').mark('import-asof-use')
            if src == 'name':
                note = tr('From the file name. Ages and TSI are from that moment, so a player who just had his birthday '
                          'is counted right even if you upload the file later.')
            elif src == 'conflict':
                note = tr('The date in the file name is older than the newest last match in the file: fill in when '
                          'you exported it.')
            elif src == 'htp':
                note = tr("HTP file: each player's own 'Updated' time counts (when HTP read him from Hattrick). "
                          'Filling in a moment here uses that one for everybody.')
            elif src == 'typed':
                note = tr('As you filled in.')
            else:
                note = tr('No date in the file name (renamed?): fill in when you exported it. Empty = now. It only '
                          'matters for players whose birthday was less than a week ago.')
            ui.label(note).classes('text-xs').style('color:var(--tt-sub,#9FB0C3)').mark('import-asof-note')

        async def _ask_tz():
            """This browser's time zone (the export's time in its file name is that computer's clock)."""
            try:
                _z = await ui.run_javascript('Intl.DateTimeFormat().resolvedOptions().timeZone', timeout=5)
                if isinstance(_z, str) and _z:
                    state['tz_browser'] = _z
            except Exception:
                pass
        ui.timer(0.2, _ask_tz, once=True)

        with tt_card('1️⃣ Upload File'):
            with ui.row().classes('w-full items-end gap-3 mb-2'):
                cur_select = ui.select([CUR_EUR, CUR_USD, CUR_SEK], value=CUR_EUR,
                                       label='Wages in this file are in').classes('w-80')
            cur_select.on_value_change(reapply_currency)
            ui.upload(label='Upload Roster (.csv, .xlsx or .hrf)', on_upload=handle_upload, auto_upload=True) \
                .props('accept=".csv,.xlsx,.hrf"').classes('w-full')
            asof_area()

            with ui.expansion('📄 Need a template?', icon='description').classes('w-full mt-2'):
                with ui.row().classes('gap-2 flex-wrap mt-1'):
                    ui.button('Default Hattrick CSV',
                              on_click=lambda: ui.download(generate_hattrick_csv_template(), 'default_hattrick.csv')
                              ).props('outline size=sm')
                    ui.button('App Template CSV (POS/WAGE)',
                              on_click=lambda: ui.download(generate_app_csv_template(), 'app_template.csv')
                              ).props('outline size=sm')
                    ui.button('HTP CSV Template',
                              on_click=lambda: ui.download(generate_htp_csv_template(), 'Template_HTP.csv')
                              ).props('outline size=sm')

        # ── Step 2: Review / edit / select ──────────────────────────────────
        @ui.refreshable
        def render_preview():
            preview_card.clear()
            if not state['rows']:
                with preview_card:
                    ui.label('No file uploaded yet — upload a roster file above to see a preview here.') \
                        .classes('text-gray-500 text-sm')
                return

            with preview_card:
                _rest = state.get('restored')

                def _start_over():
                    clear_draft(user)
                    state.get('close_position_check', lambda: None)()
                    state.update(rows=[], restored=None, table=None, portal_done=False, asof=None, asof_src='none')
                    render_preview.refresh()
                if _rest:
                    with ui.row().classes('w-full items-center gap-3 mb-2 px-3 py-2').style(
                            'background:var(--tt-oinner,#19202B); border:1px solid var(--tt-oline2,#2A3647); border-radius:10px;'):
                        ui.label(f"💾 {tr('Your unfinished import is back')}: {len(state['rows'])} {tr('players')}"
                                 + (f" ({_rest.get('file')})" if _rest.get('file') else '')
                                 + f" · {tr('saved')} {_rest.get('saved', '')}").classes('text-sm')
                        ui.button(tr('Start over'), on_click=_start_over).props('flat dense no-caps color=grey-5')
                with tt_card(f"2️⃣ Review Import — {len(state['rows'])} players parsed"):
                    with ui.row().classes('w-full justify-end items-center mb-2 flex-wrap gap-2'):
                        if not _rest:   # (a new file too, not only a restored import: it had gone missing there)
                            ui.button(tr('Start over'), on_click=_start_over).props('flat dense no-caps color=grey-5')
                        # (Nov 2026: off by default; players can be added later from the Roster page)
                        add_ref_cb = ui.switch('🗄️ Also add to Reference Database', value=False).props('dense') \
                            .tooltip(tr('Players with a PlayerID get a newer record each time they come in again.'))
                        ui.label(tr('or later on the Roster page')).classes('text-xs text-gray-500')

                    # Optionally put the imported players on a watchlist (existing or new).
                    NO_LIST, NEW_LIST = '— no watchlist —', '➕ New watchlist…'
                    try:
                        existing_lists = sorted(n for n in get_watchlists(user) if n != '__EMPTY__')
                    except Exception:
                        existing_lists = []
                    with ui.row().classes('w-full items-center gap-2 mb-2 flex-wrap'):
                        wl_select = ui.select([NO_LIST] + existing_lists + [NEW_LIST], value=NO_LIST,
                                              label='📋 Also add to watchlist').classes('w-64')
                        wl_new = ui.input('New watchlist name').classes('w-56')
                        wl_new.bind_visibility_from(wl_select, 'value', backward=lambda v: v == NEW_LIST)
                        # (the "My club's country" choice that marked players abroad is gone: Nov 2026)

                    ui.label('Uncheck any players you don\'t want to import. Click ✏️ to correct a row before importing.') \
                        .classes('text-xs text-gray-400 mb-2')

                    # Edit button pinned as the FIRST column (right after the checkbox) and kept
                    # stuck to the left edge while scrolling, so it's always reachable without
                    # having to scroll all the way across the skill columns to find it.
                    ui.add_head_html('''
                        <style>
                        .import-edit-col { position: sticky !important; left: 0; z-index: 2;
                                            background-color: var(--tt-ocard,#1C1C24) !important; }
                        .import-edit-col.q-table--col-auto-width { z-index: 3; }
                        </style>
                    ''')

                    cols = [{'name': 'edit', 'label': '', 'field': 'edit',
                             'classes': 'import-edit-col', 'headerClasses': 'import-edit-col'}] \
                        + [{'name': c, 'label': COL_LABELS.get(c, c), 'field': c, 'align': 'left'} for c in DISPLAY_COLS]

                    # More than IMPORT_PAGER_FROM players: 25 / 50 / 100 / All per page, as on the roster (Nov 30 2026)
                    _n_imp = len(state['rows'])
                    _use_pager = _n_imp > IMPORT_PAGER_FROM
                    _isize = 0
                    if _use_pager:
                        try:
                            _isize = get_user_pref(user, 'import_rows', 25)
                        except Exception:
                            _isize = 25
                        _isize = _isize if _isize in (25, 50, 100, 0) else 25
                        with ui.row().classes('w-full items-end gap-4 mb-2'):
                            with ui.column().classes('gap-1'):
                                ui.label(tr('Rows per page')).classes('text-xs').style('color:var(--tt-sub,#9FB0C3);')
                                with ui.row().classes('gap-0 tt-rpager').style('border:1px solid var(--tt-line3,#3A3F52);border-radius:8px;overflow:hidden;'):
                                    i_size_btns = {z: ui.button(tr('All') if z == 0 else str(z), color=None,
                                                                on_click=lambda z=z: set_isize(z)).props('flat dense no-caps')
                                                   .mark(f'import-size-{z or "all"}') for z in (25, 50, 100, 0)}
                            with ui.row().classes('items-center gap-2 ml-auto'):
                                ui.button(icon='chevron_left', color=None, on_click=lambda: go_ipage(-1)) \
                                    .props('flat dense aria-label="Previous page"').classes('tt-pgarrow').mark('import-prev')
                                i_pager = ui.label('').classes('text-sm').style('color:var(--tt-tx,#E6EDF5);font-variant-numeric:tabular-nums;') \
                                    .mark('import-pager')
                                ui.button(icon='chevron_right', color=None, on_click=lambda: go_ipage(1)) \
                                    .props('flat dense aria-label="Next page"').classes('tt-pgarrow').mark('import-next')

                    with ui.element('div').classes('w-full overflow-x-auto'):
                        table = ui.table(
                            columns=cols, rows=state['rows'], row_key='_row_id', selection='multiple',
                            pagination=({'rowsPerPage': _isize, 'page': 1} if _use_pager else None),
                        ).classes('w-full').props('dense flat' + (' hide-bottom' if _use_pager else '')).mark('import-table')
                        add_days_slot(table)
                        if _use_pager:
                            def _i_pages():
                                z = table.pagination.get('rowsPerPage') or 0
                                return max(1, -(-len(table.rows) // z)) if z else 1

                            def paint_ipager(*_):
                                pg = table.pagination
                                z, page = pg.get('rowsPerPage') or 0, pg.get('page') or 1
                                n = len(table.rows)
                                first = (page - 1) * z + 1 if z else 1
                                last = min(page * z, n) if z else n
                                i_pager.set_text(tr('Page {} of {} · {}–{} of {} players').format(page, _i_pages(), first if n else 0, last, n))
                                for zz, b in i_size_btns.items():
                                    b.classes(add='tt-on') if zz == z else b.classes(remove='tt-on')

                            def set_isize(z):
                                try:
                                    set_user_pref(user, 'import_rows', z)
                                except Exception:
                                    pass
                                table.pagination = {**table.pagination, 'rowsPerPage': z, 'page': 1}
                                paint_ipager()

                            def go_ipage(d):
                                pg = table.pagination
                                table.pagination = {**pg, 'page': max(1, min(_i_pages(), (pg.get('page') or 1) + d))}
                                paint_ipager()
                            table.on_pagination_change(paint_ipager)
                            paint_ipager()
                        # NiceGUI stores table rows as its own *copies* (observable dicts),
                        # so edits to the original list never reached the table. Point
                        # state['rows'] at the table's own rows so every edit shows up.
                        state['rows'] = table.rows
                        _sel = (state.get('restored') or {}).get('selected')
                        if _sel is not None:           # the selection as it was
                            table.selected = [r for r in state['rows'] if r.get('_row_id') in set(_sel)]
                        else:
                            table.selected = state['rows'][:]  # everything included by default
                        state['table'] = table

                        table.add_slot('body-cell-edit', '''
                            <q-td :props="props" class="import-edit-col">
                                <q-btn icon="edit" flat dense round size="sm" color="primary"
                                       @click="() => $parent.$emit('edit_row', props.row)" />
                            </q-td>
                        ''')

                        # Player ID: opens him on Hattrick and on the Portal (HTP), to check it's the right player; a row
                        # without one says so (the Portal can't look him up)
                        if SI is not None:      # the yellow specialty icons, as on the Roster: after the name and in the column
                            SI.table_specs(table)
                        table.add_slot('body-cell-PlayerID', '''
                            <q-td :props="props">
                                <span v-if="Number(props.row.PlayerID) > 0" style="white-space:nowrap">
                                    <a :href="'https://www.hattrick.org/Club/Players/Player.aspx?playerId=' + Number(props.row.PlayerID)"
                                       target="_blank" rel="noopener" style="color:#60A5FA">{{ Number(props.row.PlayerID) }}</a>
                                    <a :href="'https://hattrickportal.online/Tracker/Player.aspx?playerID=' + Number(props.row.PlayerID)"
                                       target="_blank" rel="noopener" style="color:var(--tt-sub,#9FB0C3);font-size:11px;margin-left:6px">HTP</a>
                                </span>
                                <span v-else style="color:#FBBF24">⚠️ ''' + tr('no ID') + '''</span>
                            </q-td>
                        ''')

                    sel_label = ui.label(f"{len(table.selected)} of {len(state['rows'])} players selected for import") \
                        .classes('text-xs text-gray-400 mt-2')
                    complete_label = ui.label('').classes('text-sm mt-1')
                    # what's still left, also when you come back later (the import is kept as a draft): one click each
                    with ui.row().classes('gap-2 items-center flex-wrap'):
                        _wage_btn = ui.button('', on_click=lambda: state['portal_wages'](
                            None, mode='both', only={int(r.get('PlayerID') or 0) for r in state['rows'] if 'Loon' in missing_set(r)})) \
                            .props('outline dense no-caps sm')
                        # (the Portal pages open in the tab this click opens, as with step 1)
                        _wage_btn.on('click', js_handler='() => { const u = window.__ttHtp || []; '
                                                         'if (u.length) window.__ttHtpWin = window.open(u[0], "ttHtp"); }')
                        _hattid_btn = ui.button('', on_click=lambda: state['portal_wages'](
                            None, mode='hattid',
                            only={int(r.get('PlayerID') or 0) for r in state['rows'] if 'Loon' in missing_set(r)})) \
                            .props('outline dense no-caps sm')
                        _pos_btn = ui.button('', on_click=lambda: open_position_check(quiet=False)) \
                            .props('outline dense no-caps sm')

                    def update_complete():
                        rows = state['rows']
                        n = len(rows)
                        done = sum(1 for r in rows if row_complete(r))
                        if n and done == n:
                            complete_label.set_text(tr('✅ Complete: all {n} players have a wage and skills.').format(n=n))
                            complete_label.classes(replace='text-sm mt-1 font-bold text-green-400')
                        else:
                            complete_label.set_text(tr('⏳ {d} of {n} complete (wage and skills)').format(d=done, n=n))
                            complete_label.classes(replace='text-sm mt-1 text-amber-300')
                        complete_label.set_visibility(n > 0)
                        no_wage = sum(1 for r in rows if 'Loon' in missing_set(r) and int(_f(r.get('PlayerID'), 0)) > 0)
                        _wage_btn.set_text(tr('🌐 Find the {n} missing wages').format(n=no_wage))
                        _hattid_btn.set_text(tr('⚡ With Hattid'))
                        running = bool(state.get('portal_running'))
                        _wage_btn.set_visibility(no_wage > 0 and not running)
                        _hattid_btn.set_visibility(False)      # (one button since Dec 2026: Portal, then Hattid)
                        try:
                            n_pos = len(position_checks(rows)) if POSITION_CHECK_ENABLED else 0
                        except Exception:
                            n_pos = 0
                        _pos_btn.set_text(tr('🔍 Check {n} positions').format(n=n_pos) if n_pos != 1
                                          else tr('🔍 Check 1 position'))
                        _pos_btn.set_visibility(n_pos > 0 and not running)
                        # the 'finished: 89/90' line, recounted after a player was filled in later (✏️ / 📤 bookmark)
                        pl = state.get('progress_label')
                        if pl is not None and not pl.is_deleted and not running and finish_line() \
                                and (not pl.text or str(pl.text).startswith('✅')):
                            pl.set_text(finish_line())
                    update_complete()
                    state['update_complete'] = update_complete
                    import_legend()

                    def on_selection(e):
                        sel_label.set_text(f"{len(table.selected)} of {len(state['rows'])} players selected for import")
                        state.get('sync_portal', lambda: None)()
                        persist()
                    table.on('selection', on_selection)

                    with ui.row().classes('gap-2 mt-2'):
                        def sel_all():
                            table.selected = state['rows'][:]
                            sel_label.set_text(f"{len(table.selected)} of {len(state['rows'])} players selected for import")
                            state.get('sync_portal', lambda: None)()
                            persist()
                        def sel_none():
                            table.selected = []
                            sel_label.set_text(f"0 of {len(state['rows'])} players selected for import")
                            state.get('sync_portal', lambda: None)()
                            persist()
                        ui.button('Select All', on_click=sel_all).props('outline sm')
                        ui.button('Select None', on_click=sel_none).props('outline sm')

                        # The 'Step 1 first?' reminder: made once here and only opened when needed (a dialog made
                        # inside the click handler could vanish again when the page had been restored).
                        with ui.dialog() as step1_dlg, ui.card().classes('p-4').style('max-width: 460px;'):
                            ui.label('🌐 Step 1 first?').classes('text-base font-bold')
                            step1_txt = ui.label('').classes('text-sm')
                            with ui.row().classes('w-full justify-end gap-2 mt-2'):
                                ui.button('Back to step 1', on_click=step1_dlg.close).props('flat no-caps')

                                async def _anyway():
                                    step1_dlg.close()
                                    await bulk_auto_calc(None, confirmed=True)
                                ui.button('Calculate anyway', on_click=_anyway).props('unelevated no-caps')

                        # Players that already have calculated skills: skip them or do them again (asked each time)
                        with ui.dialog() as redo_dlg, ui.card().classes('p-4').style('max-width: 480px;'):
                            ui.label('🧮 ' + tr('Some players already have skills')).classes('text-base font-bold')
                            redo_txt = ui.label('').classes('text-sm')
                            with ui.row().classes('w-full justify-end gap-2 mt-2'):
                                ui.button(tr('Cancel'), on_click=redo_dlg.close).props('flat no-caps')

                                async def _skip_done():
                                    redo_dlg.close()
                                    await bulk_auto_calc(None, confirmed=True, redo=False)

                                async def _redo_all():
                                    redo_dlg.close()
                                    await bulk_auto_calc(None, confirmed=True, redo=True)
                                skip_btn = ui.button('', on_click=_skip_done).props('outline no-caps')
                                redo_btn = ui.button('', on_click=_redo_all).props('unelevated no-caps color=primary')

                        async def bulk_auto_calc(e=None, confirmed=False, redo=None):
                            btn = getattr(e, 'sender', None)
                            if not confirmed:
                                # only a wage / position that is really missing asks for step 1 first: a position from
                                # his last match (an HTP template gives that for everyone) doesn't block the button
                                # (it asked 'Step 1 first?' for all 291 players every time, Nov 2026)
                                can_portal = [r for _, r in _portal_todo() if {'Loon', 'Positie'} & missing_set(r)]
                                if can_portal and not state.get('portal_done'):
                                    step1_txt.set_text(tr('{} selected player(s) still miss a wage or position that the '
                                                          'Hattrick Portal can give. The calculation is much better with the '
                                                          'real ones, so get those first (step 1) or fill them in with ✏️.')
                                                       .format(len(can_portal)))
                                    step1_dlg.open()
                                    return
                            if redo is None:
                                selected_ids = {r.get('_row_id') for r in table.selected}
                                sel = [r for r in state['rows'] if r.get('_row_id') in selected_ids]
                                n_new = sum(1 for r in sel if calc_missing(r) & (set(MISSING_LABELS) | {'HTMS'}))
                                n_have = sum(1 for r in sel if skills_estimated(r) and can_recalc(r)
                                             and not (calc_missing(r) & set(MISSING_LABELS)))
                                if n_have:
                                    redo_txt.set_text(tr('{h} selected player(s) already have calculated skills (no 5-5-5 '
                                                         'placeholders). Calculate those again from TSI and wage too, or '
                                                         'leave them as they are?').format(h=n_have))
                                    skip_btn.set_text(tr('Skip them ({n} to do)').format(n=n_new) if n_new
                                                      else tr('Skip them'))
                                    skip_btn.set_visibility(bool(n_new))
                                    redo_btn.set_text(tr('Do them as well ({n})').format(n=n_new + n_have))
                                    redo_dlg.open()
                                    return
                            if btn is not None:
                                btn.props('loading')
                            progress_label.set_text(tr('🧮 Starting the calculation…'))
                            try:
                                await _bulk_auto_calc(bool(redo))
                            except Exception as ex:
                                # never silent: on the server a failure looked like 'the button does nothing'
                                import traceback
                                traceback.print_exc()
                                progress_label.set_text('')
                                ui.notify(tr("🧮 The calculation stopped: {e}. What's done so far is kept.").format(
                                    e=f'{type(ex).__name__}: {ex}'[:200]), type='negative', multi_line=True, timeout=0,
                                    close_button=True)
                            finally:
                                if btn is not None:
                                    btn.props(remove='loading')

                        async def _bulk_auto_calc(redo=False):
                            selected_ids = {r.get('_row_id') for r in table.selected}
                            done, skipped, failed = 0, 0, 0
                            ref_df = await run.io_bound(_ref_df)    # (from the database: not on the page's own thread)
                            # HTMS too: an HTP template brings TSI, wage and skills, so after step 1 only HTMS was left,
                            # and the button said 'Auto-calculated 0 players' (it looked like it did nothing)
                            todo = [r for r in state['rows'] if r.get('_row_id') in selected_ids
                                    and (calc_missing(r) & (set(MISSING_LABELS) | {'HTMS'}))]
                            again = set()
                            if redo:        # and the ones that already had calculated skills (asked first)
                                for r in state['rows']:
                                    if r.get('_row_id') in selected_ids and r not in todo and skills_estimated(r) \
                                            and can_recalc(r):
                                        todo.append(r)
                                        again.add(r.get('_row_id'))
                            if not todo:
                                progress_label.set_text('')
                                ui.notify(tr('Nothing to calculate: TSI, wage and skills of the selected players are all '
                                             'there.'), type='info', timeout=6000)
                                return
                            # skills are best from TSI and wage together: say who only had one of the two
                            def _has(r, k):
                                return k not in calc_missing(r) and _f(r.get(k), 0) > 0
                            no_wage = [r.get('Speler', '') for r in todo if not _has(r, 'Loon')]
                            no_tsi = [r.get('Speler', '') for r in todo if not _has(r, 'TSI')]
                            import time as _time
                            t_start = t_saved = _time.time()
                            for i, row in enumerate(todo, 1):
                                missing = calc_missing(row)
                                if row.get('_row_id') in again or (redo and skills_estimated(row) and can_recalc(row)):
                                    missing = missing | {'skills', 'HTMS'}
                                if i > 3:
                                    per = (_time.time() - t_start) / (i - 1)
                                    progress_label.set_text(tr('🧮 Calculating {i}/{n}: {name}… (about {m} min left)').format(
                                        i=i, n=len(todo), name=row.get('Speler', ''), m=max(1, round(per * (len(todo) - i + 1) / 60))))
                                else:
                                    progress_label.set_text(f'🧮 Calculating {i}/{len(todo)}: {row.get("Speler", "")}…')
                                try:
                                    updates, _note = await run.io_bound(auto_estimate, dict(row), missing, ref_df)
                                except Exception:
                                    import traceback
                                    traceback.print_exc()
                                    failed += 1         # one player that fails doesn't stop the others
                                    continue
                                if i % 25 == 0:
                                    table.update()      # the table fills in as it goes
                                    state.get('update_complete', lambda: None)()
                                if _time.time() - t_saved > 20:
                                    persist()           # (kept for after an interruption; on Render each save goes to
                                    t_saved = _time.time()   # the database server, so at most every 20 s)
                                if updates is None:
                                    skipped += 1
                                    continue
                                row.update(updates)
                                row['_auto'] = True
                                row['Data'], row['Played'] = data_badge(row), played_badge(row)
                                done += 1
                            progress_label.set_text('')
                            table.update()
                            persist()
                            msg = f'🧮 Auto-calculated {done} player(s).'
                            if done and all(not (missing_set(r) & set(MISSING_LABELS)) for r in todo):
                                msg += ' ' + tr('(only HTMS: everything else came from the file)')
                            if skipped:
                                msg += f' {skipped} skipped: no position (step 1 or ✏️).'
                            if failed:
                                msg += ' ' + tr('{n} failed (see the server log).').format(n=failed)
                            ui.notify(msg, type='positive' if done else 'warning', timeout=6000)
                            if done and (no_wage or no_tsi):
                                def _names(lst):
                                    return ', '.join(lst[:5]) + (' …' if len(lst) > 5 else '')
                                bits = []
                                if no_wage:
                                    bits.append(tr('{n} without a wage ({names})').format(n=len(no_wage), names=_names(no_wage)))
                                if no_tsi:
                                    bits.append(tr('{n} without a TSI ({names})').format(n=len(no_tsi), names=_names(no_tsi)))
                                ui.notify(tr('⚠️ Calculated from one value only, so less accurate: {what}. Fill in the missing '
                                             'wage / TSI (✏️, Hattid or HTP) and calculate again for the best result.')
                                          .format(what='; '.join(bits)), type='warning', multi_line=True, timeout=0,
                                          close_button=True)

                        def _portal_todo():
                            """Selected players with a player ID that miss a wage or a position."""
                            selected_ids = {r.get('_row_id') for r in table.selected}
                            todo = []
                            for r in state['rows']:
                                try:
                                    pid = int(float(r.get('PlayerID') or 0))
                                except (TypeError, ValueError):
                                    pid = 0
                                guessed = bool(r.get('_pos_from_match')) and not r.get('_pos_from_list')
                                if r.get('_row_id') in selected_ids and pid and (({'Loon', 'Positie'} & missing_set(r)) or guessed
                                                                                 or state.get('portal_refresh')):
                                    todo.append((pid, r))
                            return todo

                        def _portal_nothing_msg():
                            """Why there's nothing to do: the selected players' wage and position came from the file or the
                            roster (players imported before), or they have no player ID."""
                            selected_ids = {r.get('_row_id') for r in table.selected}
                            sel = [r for r in state['rows'] if r.get('_row_id') in selected_ids]
                            if not sel:
                                return tr('Select the players first (tick them in the table).')
                            no_id = sum(1 for r in sel if not _pid_of(r))
                            done = len(sel) - no_id
                            msg = tr('Nothing to fill in:') + ' ' + tr('{n} of the {t} selected players already have a wage and '
                                                                   'position (from the file or from your roster).').format(n=done, t=len(sel))
                            if no_id:
                                msg += ' ' + tr('{n} have no player ID.').format(n=no_id)
                            if done:
                                msg += ' ' + tr('Tick “↻ Also update wages & positions they already have” to get them from the Portal anyway.')
                            return msg

                        def _pid_of(r):
                            try:
                                return int(float(r.get('PlayerID') or 0))
                            except (TypeError, ValueError):
                                return 0

                        def open_review(review, same):
                            """The differences the check found: tick what to apply (nothing is changed until 'Apply')."""
                            with ui.dialog() as dlg, ui.card().classes('p-4').style('max-width: 760px; width: 100%;'):
                                ui.label(tr('Differences with Hattrick Portal')).classes('text-lg font-bold')
                                if not review:
                                    ui.label(tr('Everything matches: {s} wages the same, no other kind of position or specialty.').format(s=same)) \
                                        .classes('text-sm')
                                    ui.button(tr('Close'), on_click=dlg.close).props('unelevated no-caps color=primary')
                                    dlg.open()
                                    return
                                ui.label(tr('{s} the same. Tick what you want to take from the Portal; the rest stays as it is.')
                                         .format(s=same)).classes('text-sm text-gray-400')
                                boxes = []
                                with ui.element('div').classes('w-full').style('max-height: 55vh; overflow-y: auto;'):
                                    with ui.grid(columns='minmax(120px,1.4fr) 1fr 1fr 1fr').classes('w-full gap-x-4 gap-y-1 items-center text-sm'):
                                        ui.label(tr('Player')).classes('text-xs text-gray-400')
                                        ui.label(tr('Wage: file → Portal')).classes('text-xs text-gray-400')
                                        ui.label(tr('Position: now → Portal')).classes('text-xs text-gray-400')
                                        ui.label(tr('Specialty: now → Portal')).classes('text-xs text-gray-400')
                                        for row, diff in review:
                                            ui.label(str(row.get('Speler', '')))
                                            for key in ('Loon', 'Positie', 'Specialiteit'):
                                                if key in diff:
                                                    o, n, upd = diff[key]
                                                    txt = (f'€{o:,.0f} → €{n:,.0f}' if key == 'Loon' else f'{o or "–"} → {n}')
                                                    # ticked: a wage, and a specialty the file didn't have
                                                    cb = ui.checkbox(txt, value=(key == 'Loon' or (key == 'Specialiteit' and o in ('None', '', None)))) \
                                                        .props('dense')
                                                    boxes.append((cb, row, key, upd))
                                                else:
                                                    ui.label('–').classes('text-gray-500')
                                with ui.row().classes('gap-2 mt-3 w-full justify-end'):
                                    def _all(v):
                                        for cb, *_ in boxes:
                                            cb.value = v
                                    ui.button(tr('Tick all'), on_click=lambda: _all(True)).props('flat no-caps dense')
                                    ui.button(tr('Untick all'), on_click=lambda: _all(False)).props('flat no-caps dense')
                                    ui.button(tr('Cancel'), on_click=dlg.close).props('outline no-caps')

                                    def _apply():
                                        nw = np_ = ns = 0
                                        for cb, row, key, upd in boxes:
                                            if not cb.value:
                                                continue
                                            if key == 'Loon':
                                                old = float(row.get('Loon') or 0)
                                                row.update(upd)
                                                _keep_foreign(row, upd)
                                                row['_wage_raw'] = None
                                                row['_wage_check'] = f"€{old:,.0f} → €{float(upd['Loon']):,.0f}"
                                                nw += 1
                                            elif key == 'Specialiteit':
                                                row.update(upd)
                                                ns += 1
                                            else:
                                                row.update(upd)
                                                np_ += 1
                                            row['Data'], row['Played'] = data_badge(row), played_badge(row)
                                        table.update()
                                        persist()
                                        dlg.close()
                                        ui.notify(tr('Applied: {w} wage(s), {p} position(s).').format(w=nw, p=np_)
                                                  + (' ' + tr('{n} specialty(ies) from the Portal.').format(n=ns) if ns else ''), type='positive')
                                    ui.button(tr('Apply ticked'), on_click=_apply).props('unelevated no-caps color=primary')
                            dlg.open()

                        def _portal_filled():
                            """Selected players with a player ID that already have a wage and position (to check, not to fill)."""
                            selected_ids = {r.get('_row_id') for r in table.selected}
                            todo_ids = {id(r) for _, r in _portal_todo()}
                            return [(_pid_of(r), r) for r in state['rows']
                                    if r.get('_row_id') in selected_ids and _pid_of(r) and id(r) not in todo_ids]

                        def _sync_portal_urls():
                            # the browser needs the pages before the click (a new tab only opens straight from a click)
                            try:
                                pids = [int(pid) for pid, _ in (_portal_todo() or _portal_filled())]
                                urls = [u for u in (portal_page_url(pid) for pid in pids) if u]
                                # (__ttPortalAll: for 📤 in the Portal tab, clicked before the import asks for the rest)
                                ui.run_javascript(f'window.__ttHtp = {json.dumps(urls)}; window.__ttPortalAll = {json.dumps(pids)};')
                            except Exception:
                                pass
                        state['sync_portal'] = _sync_portal_urls
                        # (no timer here: a timer inside the preview fired after the preview had been rebuilt, e.g. a new
                        # file right after a restored import, and logged an error. Now: straight away once connected,
                        # else by the page-level timer below.)
                        if ui.context.client.has_socket_connection:
                            _sync_portal_urls()

                        async def portal_wages(e=None, mode='portal', only=None):
                            """Step 1. mode 'portal': 🌐 the Hattrick Portal (exact last-match position); first a check
                            on 5 players, nothing -> 'not working right now, use ⚡ Hattid'. mode 'hattid': ⚡ Hattid only
                            (wage and general position, about a minute). Two buttons since Nov 21 2026: side by side, a slow
                            Portal kept checking long after everyone had a wage from Hattid."""
                            hattid_mode = mode == 'hattid'
                            btn = getattr(e, 'sender', None)
                            if hattid_mode:
                                state['portal_refresh_was'] = state.get('portal_refresh')
                                state['portal_refresh'] = False     # Hattid only fills in (general positions)
                            todo = _portal_todo()
                            if only is not None:                    # (⚡ for the players the Portal didn't find)
                                todo = [t for t in todo if int(t[0]) in only]
                            portal_links.clear()
                            refresh_on = bool(state.get('portal_refresh'))
                            review_ids = set()      # players only checked: differences shown for you to choose, nothing changed yet
                            filled = [] if (refresh_on or hattid_mode) else _portal_filled()
                            if filled:
                                mins = max(1, round(len(filled) * 1.5 / 60))     # ~3 pages at a time, a second or two each
                                with ui.dialog() as ask, ui.card().classes('p-4').style('max-width: 520px;'):
                                    ui.label(tr('Check against Hattrick Portal?')).classes('text-lg font-bold')
                                    ui.label(tr('{m} of the selected players already have a wage and position (from the file or '
                                                'your roster). The app can compare them with their Portal page and show you the '
                                                'differences; you choose what to apply.').format(m=len(filled))
                                             + ' ' + tr('About {x} min.').format(x=mins)).classes('text-sm')
                                    if todo:
                                        ui.label(tr('{n} players miss a wage or position: those are filled in either way.').format(n=len(todo))) \
                                            .classes('text-sm text-gray-400')
                                    with ui.row().classes('gap-2 justify-end w-full mt-2'):
                                        if todo:
                                            ui.button(tr('Only fill in ({n})').format(n=len(todo)), on_click=lambda: ask.submit('fill')) \
                                                .props('outline no-caps')
                                        else:
                                            ui.button(tr('Cancel'), on_click=lambda: ask.submit(None)).props('flat no-caps')
                                        ui.button(tr('Check them too ({m})').format(m=len(filled)) if todo else tr('Check ({m})').format(m=len(filled)),
                                                  on_click=lambda: ask.submit('check')).props('unelevated no-caps color=primary')
                                choice = await ask
                                ask.delete()
                                if choice == 'check':
                                    review_ids = {int(p) for p, _ in filled}
                                    todo = list(todo) + filled
                                elif choice is None and not todo:
                                    return
                            if not todo:
                                ui.notify(_portal_nothing_msg(), type='info', multi_line=True, timeout=12000)
                                return
                            review = []             # (row, {'Loon': (old, new)}, {'Positie': (old, new)})
                            # Three steps, so a big import (291 players) isn't one slow page after another:
                            #  1. the server reads every page itself, a few at a time (no waiting for a tab)
                            #  2. players the server can't see (the Portal only shows them to logged-in users) come from
                            #     your own browser: 📤 in the Portal tab loads all of them in one go with your login
                            #  3. a player the Portal doesn't know yet: his page opened in the tab (that makes the Portal
                            #     fetch him), at most PORTAL_ROUNDS tries, then once more at the very end
                            if btn is not None:
                                btn.props('loading')
                            import asyncio as _aio
                            import time as _time
                            cnt = {'wages': 0, 'pos': 0, 'specs': 0, 'hattid': 0}
                            rest = {}
                            checked = {'same': 0, 'changed': []}    # ↻: wages the file already had, compared with the Portal
                            pending = {int(p): r for p, r in todo}
                            tries = {p: 0 for p in pending}
                            why_of = {}
                            last_ui = {'t': 0.0}

                            def _refresh(force=False):
                                # one table update every few seconds, not per player (291 full-table updates and draft
                                # saves made the server crawl); the draft at most every 20 s and off the page's own loop
                                # (on Render each save is a trip to Turso with all rows: it held up the Portal run there)
                                now = _time.time()
                                if force or now - last_ui['t'] > 3:
                                    last_ui['t'] = now
                                    table.update()
                                    state.get('update_complete', lambda: None)()
                                if force or now - last_ui.get('saved', 0) > 20:
                                    last_ui['saved'] = now
                                    try:
                                        tbl = state.get('table')
                                        sel = [r.get('_row_id') for r in tbl.selected] if tbl is not None else None
                                        rows_now = [dict(r) for r in state['rows']]
                                        _aio.create_task(run.io_bound(save_draft, user, rows_now, sel, state.get('file', ''),
                                                                      state.get('portal_done', False)))
                                    except Exception:
                                        pass

                            hstat = {'txt': ''}

                            def _status(extra=''):
                                done_n = len(todo) - len(pending)
                                bp = state.get('browser_progress')
                                txt = f'🌐 Hattrick Portal: {done_n}/{len(todo)} ' + tr('done')
                                if hstat['txt']:
                                    txt += ' · ' + hstat['txt']         # Hattid, side by side
                                if bp:
                                    txt += ' · ' + tr('your browser: {d}/{t} pages').format(d=bp[0], t=bp[1])
                                progress_label.set_text(txt + (f' · {extra}' if extra else ''))

                            def _apply(pid, row, info):
                                """Use his Portal page. (why_left, again): again = worth one more try later (a wage from before
                                his birthday: the Portal may still be updating him)."""
                                if pid in review_ids:
                                    diff = {}
                                    wu, _w = portal_wage_update(row, info)
                                    try:
                                        old_w = float(row.get('Loon') or 0)
                                    except (TypeError, ValueError):
                                        old_w = 0.0
                                    if wu and abs(old_w - float(wu['Loon'])) > max(1.0, 0.002 * float(wu['Loon'])):
                                        diff['Loon'] = (old_w, float(wu['Loon']), wu)
                                    elif wu:
                                        checked['same'] += 1
                                        row['_wage_check'] = '✓'
                                    _keep_foreign(row, wu)
                                    _sp = info.get('spec')
                                    if _sp and _sp != 'None' and str(row.get('Specialiteit') or 'None') != _sp:
                                        diff['Specialiteit'] = (str(row.get('Specialiteit') or 'None'), _sp, {'Specialiteit': _sp})
                                    pu, _p = portal_position_update(row, info)
                                    if pu and pu.get('Positie') and pu['Positie'] != row.get('Positie') \
                                            and not same_kind(row.get('Positie'), pu['Positie']):
                                        diff['Positie'] = (row.get('Positie'), pu['Positie'], pu)
                                    if diff:
                                        review.append((row, diff))
                                    row['Data'] = data_badge(row)
                                    return '', False
                                try:   # proof from his Portal history that TSI already has his new age
                                    import ht_extras as _HXp
                                    if _HXp.portal_tsi_moved_after_birthday(info, parse_asof(row.get('_asof'))):
                                        row['_tsi_new_age'] = True
                                except Exception:
                                    pass
                                su = portal_spec_update(row, info, refresh_on)
                                if su:
                                    row.update(su); cnt['specs'] += 1
                                miss = missing_set(row)
                                notes_row = []
                                if 'Positie' in miss or (row.get('_pos_from_match') and not row.get('_pos_from_list')) or refresh_on:
                                    was_missing = 'Positie' in miss
                                    pu, pwhy = portal_position_update(row, info)
                                    if pu and refresh_on and not was_missing and same_kind(row.get('Positie'), pu.get('Positie')):
                                        pu = None       # same kind of player: keep his exact role (SHWB, PNF, ...)
                                    if pu:
                                        row.update(pu); miss.discard('Positie'); cnt['pos'] += 1
                                    elif was_missing:
                                        notes_row.append(pwhy)
                                if 'Loon' in miss or refresh_on:
                                    wage_missing = 'Loon' in miss
                                    wu, wwhy = portal_wage_update(row, info)
                                    if wu and not wage_missing:
                                        # a wage he already had: checked against his Portal page
                                        try:
                                            old_w = float(row.get('Loon') or 0)
                                        except (TypeError, ValueError):
                                            old_w = 0.0
                                        if abs(old_w - float(wu['Loon'])) <= max(1.0, 0.002 * float(wu['Loon'])):
                                            checked['same'] += 1
                                            row['_wage_check'] = '✓'
                                            _keep_foreign(row, wu)       # same wage, but his abroad flag still counts
                                            wu = None                    # the same: nothing to change
                                        else:
                                            checked['changed'].append((row.get('Speler', ''), old_w, float(wu['Loon'])))
                                            row['_wage_check'] = f"€{old_w:,.0f} → €{float(wu['Loon']):,.0f}"
                                    elif not wu and not wage_missing and refresh_on:
                                        row['_wage_check'] = '?'         # couldn't check (old page, no wage)
                                    if wu:
                                        row.update(wu)
                                        _keep_foreign(row, wu)
                                        row['_wage_raw'] = None          # already in euro
                                        miss.discard('Loon'); cnt['wages'] += 1
                                    elif wage_missing:
                                        notes_row.append(wwhy)
                                row['_missing'] = ','.join(sorted(miss))
                                row['Data'], row['Played'] = data_badge(row), played_badge(row)
                                why_left = '; '.join(notes_row)
                                return why_left, ('Loon' in miss and 'before his last birthday' in why_left)

                            def _use(pid, info):
                                """His page arrived (server or browser): fill him in; done unless one more try is worth it."""
                                row = pending.get(pid)
                                if row is None:
                                    return
                                if row.get('_hattid') and isinstance(row.get('_pre_hattid'), dict):
                                    # Hattid filled him in meanwhile: the Portal's page wins (exact position)
                                    for k, v in row.pop('_pre_hattid').items():
                                        if v == '__absent__':
                                            row.pop(k, None)
                                        else:
                                            row[k] = v
                                    row.pop('_hattid', None)
                                    cnt['hattid'] = max(0, cnt['hattid'] - 1)
                                why_left, again = _apply(pid, row, info)
                                if again and tries[pid] < PORTAL_ROUNDS:
                                    why_of[pid] = 'birthday'
                                    rest[pid] = (row, why_left)
                                    return
                                pending.pop(pid, None)
                                if why_left:
                                    rest[pid] = (row, why_left)
                                else:
                                    rest.pop(pid, None)
                                _refresh()

                            def _take_browser():
                                """Pages your browser sent (📤 in the Portal tab): use every one that's waiting."""
                                for p in list(pending):
                                    info = browser_pages.pop(p, None)
                                    if info:
                                        _use(p, info)

                            async def _server(p, limit=None):
                                tries[p] += 1
                                # waits for his page, but gives up at once on ⏹ Stop (a slow Portal kept Stop waiting up
                                # to PORTAL_TRY_LIMIT per running request)
                                fut = _aio.get_running_loop().run_in_executor(_portal_pool(), portal_fetch, p)
                                t0 = inflight[p] = _time.monotonic()
                                t_end = t0 + (limit or PORTAL_TRY_LIMIT)
                                try:
                                    while not fut.done() and _time.monotonic() < t_end and not state.get('portal_stop') \
                                            and not flags['to_hattid']:
                                        await _aio.wait({fut}, timeout=0.5)
                                finally:
                                    inflight.pop(p, None)
                                if flags['to_hattid'] and not fut.done():
                                    return                      # switched to Hattid: he goes there
                                if not state.get('portal_stop'):
                                    durations.append(_time.monotonic() - t0)    # (a page that timed out took that long too)
                                if fut.done():
                                    try:
                                        got = fut.result()
                                    except Exception:
                                        got = (None, 'error')
                                elif state.get('portal_stop'):
                                    return                      # stopped: what's there stays (his thread finishes alone)
                                else:
                                    got = (None, 'timeout')         # (his page may still arrive later: next round)
                                # (io_bound can hand back None, e.g. while the server restarts: that stopped the whole run)
                                info, why = got if isinstance(got, tuple) and len(got) == 2 else (None, 'error')
                                if p not in pending:
                                    return                  # came in from your browser meanwhile
                                if info:
                                    _use(p, info)
                                else:
                                    why_of[p] = why
                                    rest[p] = (pending[p], PORTAL_WHY.get(why, "couldn't load"))

                            async def _browser_popup(missing, retry_task, live, bookmark=False):
                                """Every player that didn't come through in round 1 (hidden from the server, or the Portal
                                too slow for it): a popup that lists them and waits for 📤 in the Portal tab (your
                                browser loads them with your Portal login, over your own connection). Meanwhile the
                                server tries the slow ones again. True when your browser sent pages. 'Stop' = keep
                                what's found (the rest: links below, or ✏️)."""
                                ids = sorted(missing)
                                n_hidden = sum(1 for p in ids if why_of.get(p) in ('unknown', None))
                                ui.run_javascript(f'window.__ttPortalIds = {json.dumps(ids)};')
                                state.pop('browser_progress', None)
                                flag = {'skip': False}
                                first_url = portal_page_url(ids[0]) or ''
                                # 'seamless': a panel in the corner that doesn't block the page (the bookmark section
                                # and everything else stay usable; a blocking popup had to be closed first, Nov 2026)
                                # (Quasar only knows top/right/bottom/left: 'bottom-right' made the browser draw no
                                # panel at all; the class puts the 'bottom' one in the right corner)
                                ui.add_css('.tt-corner-dlg .q-dialog__inner--bottom { justify-content: flex-end !important; '
                                           'align-items: flex-end !important; padding: 0 16px 16px 0 !important; }')
                                with ui.dialog().props('seamless position=bottom').classes('tt-corner-dlg') as dlg, \
                                        ui.card().classes('p-4 gap-2').style('max-width: 480px; border: 1px solid #34465C; '
                                                                             'box-shadow: 0 12px 32px rgba(0,0,0,.45);'):
                                    with ui.row().classes('w-full items-center no-wrap gap-2'):
                                        ui.label(tr("📤 Last try: {n} players the Portal tab and Hattid didn't find").format(
                                            n=len(ids)) if bookmark else
                                            tr('🌐 {n} players need your Portal login').format(n=len(ids))) \
                                            .classes('text-lg font-bold')
                                        ui.space()
                                        # minimize: the panel shrinks to one line with the progress, the walk goes on
                                        mini_btn = ui.button('–').props('flat dense round size=md color=amber-4').classes('text-lg font-bold')
                                    mini_line = ui.label('').classes('text-sm text-amber-300')
                                    mini_line.set_visibility(False)
                                    with ui.column().classes('w-full gap-2') as panel_body:
                                        if bookmark:
                                            # the last resort, only after the Portal tab and Hattid (Nov 21 2026): the
                                            # bookmark loads them in your browser with your Portal login
                                            ui.label(tr('Click 📤 Send to Tooltrick in the Portal tab: your browser loads them '
                                                        'with your Portal login. Not in your bookmarks bar yet? Drag this '
                                                        'there:')).classes('text-sm')
                                            with ui.row().classes('items-center gap-2 flex-wrap'):
                                                ob = ui.button(tr('🌐 Open the Portal tab')).props('outline no-caps')
                                                ob.on('click', js_handler='() => { window.__ttHtpWin = window.open('
                                                                          + json.dumps(first_url) + ', "ttHtp"); }')
                                                try:
                                                    from page_receive import bookmark_button
                                                    bookmark_button(now=True)
                                                except Exception:
                                                    pass
                                        elif n_hidden == len(ids):
                                            ui.label(tr("They're on Hattrick Portal, but the Portal only shows them to logged-in "
                                                        "users, so the app's server can't read them. Your browser can:")).classes('text-sm')
                                        else:
                                            ui.label(tr("{h} of them the Portal only shows to logged-in users, for {s} it was too "
                                                        "slow for the app's server (the server tries those again meanwhile). Your "
                                                        "browser can load all of them:").format(h=n_hidden, s=len(ids) - n_hidden)) \
                                                .classes('text-sm')
                                        if not bookmark:
                                            ui.label(tr("Your click opened the Portal tab: the app walks it through these players "
                                                        "by itself, the server reads each one as soon as the Portal has him (log "
                                                        "in there if you aren't yet). Tab closed? Click 🌐 Open the Portal tab. – "
                                                        "makes this panel small.")).classes('text-sm')
                                            with ui.row().classes('items-center gap-2'):
                                                ob = ui.button(tr('🌐 Open the Portal tab')).props('unelevated no-caps color=primary')
                                                ob.on('click', js_handler='() => { window.__ttHtpWin = window.open('
                                                                          + json.dumps(first_url) + ', "ttHtp"); '
                                                                          'emitEvent("tt_portal_walk", {}); }')
                                            # (no 📤 bookmark here: that's the last try, after the walk and Hattid)
                                        walk_lbl = ui.label('').classes('text-sm text-amber-300')
                                        walk_lbl.set_visibility(False)
                                        prog = ui.label(tr('Waiting for 📤 Send to Tooltrick in the Portal tab…') if bookmark else
                                                        tr('Waiting for 🌐 Open the Portal tab…')).classes('text-sm text-amber-300')
                                        # shown once your browser's pages come in slowly: the Portal is fetching those players
                                        # from Hattrick for the first time (about 5 s each, one after another)
                                        slow = ui.label('').classes('text-xs text-gray-400')
                                        slow.set_visibility(False)
                                        names = [str(pending[p].get('Speler', '')) for p in ids if p in pending]
                                        ui.label(', '.join(names[:15]) + (f' +{len(names) - 15}' if len(names) > 15 else '')) \
                                            .classes('text-xs text-gray-400')
                                        with ui.row().classes('w-full justify-end'):
                                            def _skip():
                                                flag['skip'] = True
                                                state['portal_stop'] = True     # the server's rounds stop too
                                            ui.button(tr("Stop, keep what's found"), on_click=_skip).props('flat no-caps')
                                    
                                    def _toggle_min():
                                        small = panel_body.visible
                                        panel_body.set_visibility(not small)
                                        mini_line.set_visibility(small)
                                        mini_btn.set_text('▲' if small else '–')
                                    mini_btn.on_click(_toggle_min)
                                # Tab-walk: the app moves your Portal tab from player to player. Your logged-in view
                                # makes the Portal fetch him from Hattrick (~10 s for a cold one); after that the
                                # server can read him like anyone else. Tested Nov 2026: 6 of 6 hidden San Marino
                                # players came through this way; 4 at a time wasn't faster (the Portal does one by one).
                                walk_client = ui.context.client     # (the walk runs as a task of its own)
                                walk = {'task': None, 'i': 0, 'n': 0, 'miss_row': 0, 'done': False, 'closed': False,
                                        't0': None, 'found': 0}

                                async def _peek(p):
                                    try:
                                        got = await _aio.wait_for(_aio.get_running_loop().run_in_executor(
                                            _portal_pool(), portal_fetch, p), PORTAL_TRY_LIMIT)
                                    except Exception:
                                        return None
                                    return got[0] if isinstance(got, tuple) and len(got) == 2 else None

                                async def _walk():
                                    for rnd in range(1, PORTAL_WALK_PASSES + 1):
                                        todo = [p for p in ids if p in pending]
                                        if not todo:
                                            break
                                        walk['pass'] = rnd
                                        # pass 1 quick (the ones the Portal fetches fast); later passes patient
                                        if not await _walk_pass(todo, PORTAL_WALK_WAIT * (1 if rnd == 1 else 2),
                                                                PORTAL_WALK_DWELL * (1 if rnd == 1 else 3)):
                                            return          # tab closed / stopped: walk['done'] stays False
                                    walk['done'] = True

                                async def _walk_pass(todo, wait_s, dwell):
                                    """One pass over these players; False when the Portal tab is gone or you stopped.
                                    Quick first (Nov 21 2026, tested on the real Portal): your tab opens a player and
                                    moves on after `dwell` seconds (at once when he's in), the Portal keeps fetching him
                                    anyway; the server checks the opened players in the background until each is in or
                                    had `wait_s` seconds. Before, the tab waited on every player (up to 45 s for a slow
                                    one) and the rest waited with it. 3 tabs at once doesn't help: the Portal fetches
                                    one player at a time (~5 s each) and got slower."""
                                    walk.update(n=len(todo), i=0, closed=False, t0=_time.monotonic())
                                    opened = {}                 # player -> when your tab opened him
                                    done_flag = {'v': False}

                                    def _halt():
                                        return flag['skip'] or state.get('portal_stop') or walk.get('dead')

                                    async def _check_opened():
                                        while not _halt():
                                            for q in [q for q in opened if q not in pending]:
                                                opened.pop(q, None)         # came in some other way meanwhile
                                                walk['miss_row'] = 0
                                                walk['found'] += 1
                                            now = _time.monotonic()
                                            due = [q for q, t in opened.items() if now - t >= min(1.5, dwell)]
                                            for k in range(0, len(due), PORTAL_PARALLEL):
                                                part = due[k:k + PORTAL_PARALLEL]
                                                got = await _aio.gather(*[_peek(q) for q in part])
                                                _take_browser()
                                                for q, g in zip(part, got):
                                                    if q not in opened:
                                                        continue
                                                    if g and q in pending:
                                                        _use(q, g)
                                                    if q not in pending:
                                                        opened.pop(q, None)
                                                        walk['miss_row'] = 0
                                                        walk['found'] += 1
                                                    elif _time.monotonic() - opened[q] >= wait_s:
                                                        opened.pop(q, None)     # had his time: next pass
                                                        walk['miss_row'] += 1
                                                        if walk['miss_row'] >= PORTAL_WALK_DEAD and not walk['found']:
                                                            # nothing came through for the first players: the Portal
                                                            # isn't fetching players right now (Nov 20 2026): stop
                                                            walk['dead'] = True
                                                if _halt():
                                                    return
                                            if done_flag['v'] and not opened:
                                                return
                                            await _aio.sleep(PORTAL_WALK_POLL)

                                    checker = _aio.create_task(_check_opened())
                                    try:
                                        for p in todo:
                                            if _halt():
                                                return False
                                            _take_browser()
                                            if p not in pending:
                                                walk['i'] += 1
                                                continue            # came in meanwhile (📤, or the server's own retry)
                                            # none found yet after the first few: wait for those before opening more
                                            # (the Portal may not be fetching at all: then it stops after these)
                                            while not walk['found'] and walk['i'] >= PORTAL_WALK_DEAD and opened \
                                                    and not _halt():
                                                await _aio.sleep(0.2)
                                            if _halt():
                                                return False
                                            walk['i'] += 1
                                            url = (__import__('ht_engine').player_links(p)[1]) or portal_page_url(p)
                                            try:
                                                ok = await walk_client.run_javascript(portal_walk_js(url), timeout=5.0)
                                            except Exception:
                                                ok = False      # (no answer from your browser: treat as no tab)
                                            if not ok:
                                                walk['closed'] = True       # the Portal tab is gone: wait for the button
                                                walk['i'] -= 1
                                                return False
                                            opened[p] = _time.monotonic()
                                            t_end = opened[p] + dwell
                                            while _time.monotonic() < t_end and p in pending and not _halt():
                                                await _aio.sleep(0.2)       # a quick one: on as soon as he's in
                                        done_flag['v'] = True
                                        await checker
                                        return not _halt()
                                    finally:
                                        if not checker.done():
                                            checker.cancel()

                                def _start_walk(_e=None):
                                    if not walk.get('open'):
                                        return          # (a panel of an earlier import)
                                    if walk['task'] is None or walk['task'].done():
                                        walk['task'] = _aio.create_task(_walk())
                                walk['open'] = True
                                if not bookmark:
                                    state['walk_start'] = _start_walk     # (the page's own 'tt_portal_walk' listener calls it)
                                dlg.open()
                                # Your click on step 1 already opened the Portal tab: the walk starts in it by itself (no
                                # second click). Closed or blocked: the panel says so and its button opens it again.
                                if not bookmark:
                                    _start_walk()
                                idle, last = 0.0, None
                                waited = 0
                                rate = {'t0': None, 'd0': 0}
                                try:
                                    while not flag['skip'] and not state.get('portal_stop'):
                                        _take_browser()
                                        left = [p for p in ids if p in pending]
                                        bp = state.get('browser_progress')
                                        server = '' if retry_task.done() else ' · ' + tr('server: round {a}/{b}').format(
                                            a=live['rnd'], b=PORTAL_ROUNDS)
                                        found = len(ids) - len(left)
                                        prog.set_text((tr('Your browser: {d}/{t} · {k} of {n} found').format(
                                            d=bp[0], t=bp[1], k=found, n=len(ids)) if bp else
                                            (tr('{k} of {n} found').format(k=found, n=len(ids)) if walk['task'] is not None
                                             else (tr('Waiting for 📤 Send to Tooltrick in the Portal tab…') if bookmark else
                                                   tr('Waiting for 🌐 Open the Portal tab…')) + f' ({found}/{len(ids)})'))
                                            + server)
                                        _status(tr('{n} players left').format(n=len(left)) + server + f' · {waited} s')
                                        if walk['task'] is not None and walk['n']:
                                            _el = _time.monotonic() - (walk['t0'] or _time.monotonic())
                                            _m = max(1, round((_el / walk['i'] if walk['i'] else 10.0)
                                                              * max(0, walk['n'] - walk['i']) / 60))
                                            mini_line.set_text(tr('🌐 Portal {i}/{n} · {k} found · about {m} min').format(
                                                i=walk['i'], n=walk['n'], k=found, m=_m))
                                        else:
                                            mini_line.set_text(tr('🌐 Portal: {k} of {n} found').format(k=found, n=len(ids)))
                                        if bp and bp[0] > 0:
                                            # (real seconds: counting loop rounds fell behind when the page was busy)
                                            if rate['t0'] is None:
                                                rate['t0'], rate['d0'] = _time.monotonic(), bp[0]
                                            done_since = bp[0] - rate['d0']
                                            per = (_time.monotonic() - rate['t0']) / done_since if done_since > 0 else None
                                            if per and per >= PORTAL_SLOW_PER_PLAYER and bp[1] > bp[0]:
                                                mins = max(1, round(per * (bp[1] - bp[0]) / 60))
                                                slow.set_text(tr('Going slowly? The Portal is fetching these players from Hattrick '
                                                                 'for the first time (about {s} s each, one after another). About '
                                                                 '{m} min left. Next time they come straight away.').format(
                                                    s=round(per), m=mins))
                                                slow.set_visibility(True)
                                        walking = walk['task'] is not None and not walk['task'].done()
                                        if walk['task'] is not None:
                                            if walk['closed'] and not walking:
                                                walk_lbl.set_text(tr('The Portal tab was closed: click 🌐 Open the Portal tab '
                                                                     'to go on.'))
                                            else:
                                                el = _time.monotonic() - (walk['t0'] or _time.monotonic())
                                                per = el / walk['i'] if walk['i'] else 10.0
                                                mins = max(1, round(per * max(0, walk['n'] - walk['i']) / 60))
                                                txt = (tr('Walking the Portal tab: {i}/{n} · about {m} min left').format(   # (= warming up)
                                                    i=walk['i'], n=walk['n'], m=mins)
                                                    + (' · ' + tr('pass {a}/{b} (the ones still missing)').format(
                                                        a=walk.get('pass', 1), b=PORTAL_WALK_PASSES)
                                                       if walk.get('pass', 1) > 1 else '')) if walking else \
                                                    tr('Portal tab walked: {i}/{n}').format(i=walk['i'], n=walk['n'])
                                                if walk['miss_row'] >= PORTAL_WALK_HINT:
                                                    txt += ' · ' + tr("nothing comes through: are you logged in in the "
                                                                      "Portal tab?")
                                                walk_lbl.set_text(txt)
                                            walk_lbl.set_visibility(True)
                                        if not left:
                                            break
                                        if walk.get('dead') and not (bp and bp[0] < bp[1]):
                                            break           # the Portal isn't fetching players: done (use ⚡ Hattid)
                                        if walk['done'] and retry_task.done() and not (bp and bp[0] < bp[1]):
                                            break           # walked every player: done, no need to press Stop
                                        if walking:
                                            idle = 0.0      # (the walk is working: don't give up while it runs)
                                        if bp and bp[0] >= bp[1] and not walking:
                                            # your browser sent everything it could: the panel closes by itself, no
                                            # need to press Stop (a server retry still running finishes below)
                                            await _aio.sleep(2.0)       # the last pages still on their way
                                            _take_browser()
                                            flag['browser_done'] = True
                                            break
                                        now = (len(left), bp)
                                        idle = 0.0 if now != last else idle + 1.0
                                        last = now
                                        if retry_task.done() and idle >= (PORTAL_BROWSER_IDLE if bp else
                                                                          (PORTAL_BOOKMARK_IDLE if bookmark else PORTAL_POPUP_IDLE)):
                                            break
                                        await _nap(1.0)         # (ends at once on ⏹ Stop)
                                        waited += 1
                                finally:
                                    dlg.close()
                                    walk['open'] = False
                                    state.pop('walk_start', None)
                                    if walk['task'] is not None and not walk['task'].done():
                                        walk['task'].cancel()
                                if flag['skip'] and not retry_task.done():     # Stop: don't wait for slow server pages
                                    state['portal_stop'] = True
                                    retry_task.cancel()
                                if walk.get('dead'):
                                    health['walk_dead'] = True
                                return bool(state.get('browser_progress')) or walk['i'] > 0

                            hattid_tried = set()

                            async def _choose_next(tried):
                                """The players still missing after the Portal's server rounds: you pick how to go on:
                                ⚡ Hattid, 🌐 your Portal tab (your login view), 📤 the bookmark (last try), or done.
                                Each one once. (PORTAL_AUTO_CHOICE: the tests pick by themselves.)"""
                                opts = [k for k in ('tab', 'hattid', 'bookmark') if k not in tried
                                        and (k != 'bookmark' or tried)]
                                if not opts:
                                    return 'done'
                                for k in (PORTAL_AUTO_CHOICE or ()):
                                    if k in opts:
                                        return k
                                if PORTAL_AUTO_CHOICE:
                                    return 'done'
                                n = len(pending)
                                fut = _aio.get_running_loop().create_future()

                                def _pick(k):
                                    if not fut.done():
                                        fut.set_result(k)
                                with portal_links:
                                    box = ui.column().classes('w-full gap-1 p-2').style(
                                        'border: 1px solid #34465C; border-radius: 8px;')
                                with box:
                                    ui.label(tr('🔎 {n} players still missing (the Portal hides them from the app). How do '
                                                'you want to find them?').format(n=n)).classes('text-sm font-bold')
                                    ui.label(tr("The Portal only shows a player to the app after someone logged in has "
                                                "looked at him (warm-up). Your Portal tab does that one by one (~5 s each, "
                                                "the Portal's own speed); each warmed-up player is loaded right away, 3 at a "
                                                "time.")).classes('text-xs text-gray-400')
                                    with ui.row().classes('gap-2 flex-wrap items-center'):
                                        if 'hattid' in opts:
                                            ui.button(tr('⚡ Hattid for the {n} (about {m} min)').format(
                                                n=n, m=max(1, round(n * 0.5 / 60))), on_click=lambda: _pick('hattid')) \
                                                .props('unelevated no-caps color=primary')
                                        if 'tab' in opts:
                                            ui.button(tr('🌐 Warm them up in my Portal tab (about {m} min)').format(
                                                m=max(1, round(n * PORTAL_WALK_DWELL / 60))), on_click=lambda: _pick('tab')) \
                                                .props('unelevated no-caps color=primary')
                                        if 'bookmark' in opts:
                                            ui.button(tr('📤 Bookmark (last try)'), on_click=lambda: _pick('bookmark')) \
                                                .props('outline no-caps')
                                        ui.button(tr("Done, keep what's found"), on_click=lambda: _pick('done')) \
                                            .props('flat no-caps')
                                _status(tr('{n} players still missing: your choice').format(n=n))
                                try:
                                    while not fut.done() and not state.get('portal_stop'):
                                        await _aio.sleep(0.3)
                                finally:
                                    box.delete()
                                return fut.result() if fut.done() else 'done'

                            async def _nap(sec):
                                """A pause that ends at once on ⏹ Stop (the 8 s between the Portal's rounds kept Stop
                                waiting, Nov 21 2026)."""
                                t_end = _time.monotonic() + sec
                                while _time.monotonic() < t_end and not state.get('portal_stop'):
                                    await _aio.sleep(min(0.2, max(0.0, t_end - _time.monotonic())))
                            hattid_task = {'t': None}

                            async def _hattid_fill(pids):
                                """Hattid for players the Portal didn't give (hidden, too slow, down): no login, nobody
                                hidden. Its wage is the Portal's; its position only a general group from league matches,
                                marked '· Hattid' for you to check."""
                                pids = [p for p in pids if p not in hattid_tried]
                                if not pids:
                                    return
                                hattid_tried.update(pids)
                                hsem = _aio.Semaphore(HATTID_PARALLEL)
                                hdone = {'n': 0}

                                async def _one_h(p):
                                    async with hsem:
                                        if state.get('portal_stop'):
                                            return          # ⏹ Stop: at once (it went on through the list, Nov 21 2026)
                                        if p not in pending and p not in rest:
                                            hdone['n'] += 1     # the Portal already gave him: Hattid not needed
                                            return
                                        fut = _aio.get_running_loop().run_in_executor(_portal_pool(), hattid_fetch, p)
                                        while not fut.done() and not state.get('portal_stop'):
                                            await _aio.wait({fut}, timeout=0.2)
                                        if not fut.done():
                                            return      # ⏹ Stop: don't wait for his answer (the thread ends alone)
                                        try:
                                            got = fut.result()
                                        except Exception:
                                            got = None
                                        info = got[0] if isinstance(got, tuple) and len(got) == 2 else None
                                        hdone['n'] += 1
                                        hstat['txt'] = tr('Hattid {i}/{n}').format(i=hdone['n'], n=len(pids)) + \
                                            (' ✓' if hdone['n'] >= len(pids) else '')
                                        _status()
                                        if info:
                                            row = pending.get(p) or (rest.get(p) or (None,))[0]
                                            if row is not None and not row.get('_hattid'):
                                                if p in pending:
                                                    # side by side with the Portal: filled in now, but he stays on the
                                                    # Portal's list; when his Portal page comes, that replaces this
                                                    # (exact last-match position). What Hattid changed is kept to undo.
                                                    before = dict(row)
                                                    _apply(p, row, info)
                                                    row['_pre_hattid'] = {k: before.get(k, '__absent__') for k in
                                                                          set(row) | set(before)
                                                                          if row.get(k, '__absent__') != before.get(k, '__absent__')}
                                                    row['_hattid'] = True
                                                else:
                                                    row['_hattid'] = True
                                                    why_left, _again = _apply(p, row, info)
                                                    if why_left:
                                                        rest[p] = (row, why_left)
                                                    else:
                                                        rest.pop(p, None)
                                                row['Data'] = data_badge(row)
                                                cnt['hattid'] += 1
                                        if not (isinstance(got, tuple) and got[1:] == ('hattid_off',)):
                                            await _aio.sleep(HATTID_PAUSE)      # (gently: it's someone's free site)
                                await _aio.gather(*[_one_h(p) for p in pids])
                                _refresh(force=True)

                            state['portal_stop'] = False
                            state['portal_user_stop'] = False
                            _sb = state.get('portal_stop_btn')
                            if _sb is not None:
                                _sb.enable()
                                _sb.set_text(tr("⏹ Stop, keep what's found"))
                                _sb.set_visibility(True)
                            health = {'down': False, 'hidden_all': False}
                            # live progress: pages loading now and how long pages take (on Render the Portal can take a
                            # minute a page: the line stood at '1/214 · round 1/3' for minutes and looked stuck, Nov 2026)
                            inflight, durations = {}, []
                            flags = {'to_hattid': False, 'rnd': 1, 'slow_shown': False}

                            def _switch_to_hattid():
                                flags['to_hattid'] = True
                                portal_links.clear()
                                _status(tr('⚡ switching to Hattid…'))

                            async def _ticker():
                                while True:
                                    await _aio.sleep(1.0)
                                    if not inflight or flags['to_hattid']:
                                        continue
                                    longest = int(max(_time.monotonic() - t for t in inflight.values()))
                                    bits = [flags.get('label') or (tr('round 1/{b}: warm-up, which players the app can see '
                                                                      'straight away (the rest load after it)').format(
                                        b=PORTAL_ROUNDS) if flags['rnd'] == 1 else
                                        tr('round {a}/{b}').format(a=flags['rnd'], b=PORTAL_ROUNDS)),
                                            tr('{n} page(s) loading, longest {s} s').format(n=len(inflight), s=longest)]
                                    bad = sum(1 for w in why_of.values() if w in ('timeout', 'error', 'blocked', 'empty'))
                                    found_n = len(todo) - len(pending)
                                    hid = sum(1 for w in why_of.values() if w == 'unknown')
                                    _why_top = ''
                                    if bad:         # what the Portal sent most often instead (e.g. 'HTTP 403')
                                        _cnt = {}
                                        for q, w in why_of.items():
                                            if w in ('timeout', 'error', 'blocked', 'empty'):
                                                d_ = PORTAL_DETAIL.get(int(q)) or w
                                                _cnt[d_] = _cnt.get(d_, 0) + 1
                                        _why_top = max(_cnt, key=_cnt.get) if _cnt else ''
                                    bits.append(tr('{f} found, {b} not answered').format(f=found_n, b=bad)
                                                + (f' ({_why_top})' if _why_top else '')
                                                + (', ' + tr('{h} hidden').format(h=hid) if hid else ''))
                                    if len(durations) >= 10 and bad >= 0.7 * len(durations) and found_n <= 2 \
                                            and not flags['slow_shown'] and not hattid_mode:
                                        flags['slow_shown'] = True      # the Portal hardly answers the app (Render)
                                        with portal_links:
                                            ui.label(tr("🐢 The Portal hardly answers the app right now ({b} of {n} pages didn't "
                                                        "come). ⚡ Hattid does them in a few minutes (wage and general "
                                                        "position).").format(b=bad, n=len(durations))) \
                                                .classes('text-xs w-full').style('color:#F6C510;')
                                            ui.button(tr('⚡ Switch to Hattid'), on_click=_switch_to_hattid) \
                                                .props('unelevated dense no-caps color=primary')
                                    recent = durations[-30:]
                                    if len(recent) >= 3:
                                        per = sum(recent) / len(recent)
                                        mins = max(1, round(per * len(pending) / PORTAL_PARALLEL / 60))
                                        bits.append(tr('about {m} min left').format(m=mins))
                                        if per > PORTAL_SLOW_PAGE and len(durations) >= 6 and not flags['slow_shown'] \
                                                and not hattid_mode:
                                            flags['slow_shown'] = True
                                            with portal_links:
                                                ui.label(tr('🐢 The Portal answers the app slowly right now (about {s} s a page): '
                                                            'the rest takes about {m} min. ⚡ Hattid does them in a few minutes '
                                                            '(wage and general position).').format(s=round(per), m=mins)) \
                                                    .classes('text-xs w-full').style('color:#F6C510;')
                                                ui.button(tr('⚡ Switch to Hattid'), on_click=_switch_to_hattid) \
                                                    .props('unelevated dense no-caps color=primary')
                                    _status(' · '.join(bits))
                            ticker = None if hattid_mode else _aio.create_task(_ticker())
                            try:
                                # Round 1: the server reads every player's page once, a few at a time. Players the
                                # Portal hides from the server (it only shows them to logged-in users until someone
                                # opened them) are kept for your browser; if the first pages are all hidden, the server
                                # stops reading and leaves all of them to your browser.
                                _take_browser()
                                sem = _aio.Semaphore(PORTAL_PARALLEL)
                                probe = {'seen': 0, 'found': 0, 'blind': False, 'down': False}

                                async def _one(p, rnd):
                                    async with sem:
                                        if state.get('portal_stop') or flags['to_hattid']:
                                            return
                                        flags['rnd'] = rnd
                                        flags['label'] = tr('round 1/3: reading the players the Portal already shows') \
                                            if rnd == 1 else None
                                        if p in pending:
                                            _take_browser()
                                        if p in pending and tries[p] < rnd and not (probe['down'] or (rnd == 1 and probe['blind'])):
                                            await _server(p)
                                            if rnd == 1:
                                                probe['seen'] += 1
                                                probe['found'] += p not in pending
                                                # (only the players that have an answer: with 3 at a time two are always
                                                # still loading, and on Render (pages take ~2 s) that kept this from ever
                                                # being true: the server asked all 214 hidden players for minutes)
                                                answered = [why_of.get(q) for q in pending if tries[q] and q not in inflight
                                                            and why_of.get(q) is not None]
                                                if probe['seen'] >= PORTAL_PROBE and not probe['found'] and answered \
                                                        and all(w in ('unknown', 'blocked') for w in answered):
                                                    probe['blind'] = True
                                                # the Portal doesn't answer at all (Nov 2026: down for a morning): stop
                                                # waiting on it, Hattid fills them in at the end
                                                if probe['seen'] >= PORTAL_PROBE and not probe['found'] and answered \
                                                        and all(w in ('error', 'timeout') for w in answered):
                                                    probe['down'] = True
                                                    state['portal_stop'] = True
                                                    state['portal_down'] = True
                                        left_n = sum(1 for q in pending if tries[q] < rnd and why_of.get(q) != 'unknown')
                                        _status(tr('round {a}/{b}').format(a=rnd, b=PORTAL_ROUNDS)
                                                + (' · ' + tr('{n} to go').format(n=left_n) if rnd > 1 and left_n else ''))
                                if hattid_mode:
                                    # ⚡ Hattid only: wage and general position for everyone still missing them
                                    await _hattid_fill([p for p in list(pending) if p not in review_ids])
                                else:
                                    # the first PORTAL_HEALTH_N players one at a time, with more time: is the Portal
                                    # working at all today? (Nov 2026: down for a morning, too slow an evening)
                                    first = [p for p in list(pending)][:PORTAL_HEALTH_N]
                                    for k, p in enumerate(first):
                                        if state.get('portal_stop') or flags['to_hattid']:
                                            break
                                        flags['label'] = tr('checking the Portal: player {i}/{n}').format(i=k + 1, n=len(first))
                                        _status(flags['label'])
                                        await _server(p, limit=PORTAL_HEALTH_LIMIT)
                                        probe['seen'] += 1
                                        probe['found'] += p not in pending
                                        if k == 0:
                                            # the first player is the test: say at once what the Portal gave the app
                                            # (Nov 21 2026: 211 'no answer' with no reason; now e.g. 'HTTP 403')
                                            _w = why_of.get(p)
                                            if p not in pending:
                                                _t = tr('🧪 Portal test (first player): OK, the app can read the Portal.')
                                            elif _w == 'unknown':
                                                _t = tr("🧪 Portal test (first player): the Portal hides him from the app "
                                                        "(needs a login view first).")
                                            else:
                                                _t = tr('🧪 Portal test (first player): {why} ({detail}).').format(
                                                    why=tr(PORTAL_WHY.get(_w, "couldn't load")),
                                                    detail=PORTAL_DETAIL.get(int(p)) or _w or '?')
                                            flags['first_test'] = _t
                                            with portal_links:
                                                ui.label(_t).classes('text-xs w-full').style(
                                                    'color:#9FE3A8;' if p not in pending else 'color:#F6C510;')
                                    if len(first) >= min(PORTAL_HEALTH_N, len(todo)) and not probe['found'] \
                                            and not state.get('portal_stop'):
                                        whys = [why_of.get(p) for p in first]
                                        if all(w in ('error', 'timeout', 'blocked', 'empty') for w in whys):
                                            health['down'] = True           # no answer for any: not working right now
                                            probe['down'] = True
                                            state['portal_stop'] = True
                                            state['portal_down'] = True
                                        elif all(w == 'unknown' for w in whys):
                                            health['hidden_all'] = True     # it answers, but hides them: the walk can
                                    flags['label'] = None
                                    if not health['down']:
                                        await _aio.gather(*[_one(p, 1) for p in list(pending)])
                                _refresh(force=True)
                                blind = probe['blind']
                                # Straight after the Portal: Hattid for everyone it didn't give (Nov 2026: the Portal
                                # showed 'pint at the local pub' for all and the walk got nothing, so everyone waited on
                                # the Portal-tab panel before Hattid was asked). The panel is then only for players
                                # neither of them has.

                                def _hidden():
                                    return [p for p in pending if why_of.get(p) in ('unknown', None)]

                                # Rounds 2 and 3 on the server, for pages that didn't come through (too slow, refused,
                                # a wage from before his birthday): after everyone had his first try, then once more.
                                # At most PORTAL_ROUNDS tries per player; hidden players aren't asked again (the server
                                # can't see them, asking again only costs time).
                                live = {'rnd': 1}

                                async def _server_rounds():
                                    for rnd in range(2, PORTAL_ROUNDS + 1):
                                        live['rnd'] = rnd
                                        again = [p for p in list(pending)
                                                 if why_of.get(p) in PORTAL_RETRY_WHY and tries[p] < rnd]
                                        if not again or state.get('portal_stop') or flags['to_hattid'] or flags.get('no_rounds'):
                                            return
                                        _status(tr('round {a}/{b}').format(a=rnd, b=PORTAL_ROUNDS) + ' · '
                                                + tr('{n} to go').format(n=len(again)))
                                        await _nap(PORTAL_RETRY_PAUSE)
                                        if state.get('portal_stop'):
                                            return
                                        await _aio.gather(*[_one(p, rnd) for p in again])
                                        _refresh(force=True)
                                # Round 1 got almost nothing and the Portal refused / didn't answer most pages: rounds 2
                                # and 3 would only get the same (Nov 21 2026: '4/214 · round 2/3 · 211 not answered'),
                                # so straight on to Hattid
                                _tried = [q for q in tries if tries[q] >= 1]
                                _bad = [q for q in pending if why_of.get(q) in ('timeout', 'error', 'blocked', 'empty')]
                                if len(_tried) >= 20 and len(todo) - len(pending) <= 0.1 * len(_tried) \
                                        and len(_bad) >= 0.7 * len(_tried) and not hattid_mode:
                                    flags['no_rounds'] = True
                                    _det = {}
                                    for q in _bad:
                                        d_ = PORTAL_DETAIL.get(int(q)) or why_of.get(q)
                                        _det[d_] = _det.get(d_, 0) + 1
                                    flags['refused'] = (len(_bad), max(_det, key=_det.get) if _det else '')
                                retry_task = _aio.create_task(_server_rounds())

                                # Hidden players: one popup that lists them; 📤 in the Portal tab loads all of them with
                                # your Portal login (your browser asks the Portal, so it shows them). You can skip.
                                used_browser = False
                                # First the server's rounds 2 and 3 (3/3); then the hidden players through your Portal
                                # tab (the walk: your login view makes the Portal fetch them, then the server reads them).
                                # 🌐 is the Portal only, like ⚡ is Hattid only (Nov 21 2026): Hattid comes in by itself
                                # only when the Portal itself fails (refuses / doesn't answer); otherwise the players the
                                # Portal didn't give get the '⚡ Find the N missing with Hattid' button at the end.
                                if pending and not probe['down'] and not hattid_mode and not state.get('portal_stop'):
                                    try:
                                        await retry_task        # (ends at once on ⏹ Stop)
                                    except _aio.CancelledError:
                                        if not retry_task.cancelled():
                                            raise
                                if pending and not probe['down'] and not hattid_mode and not state.get('portal_stop') \
                                        and (flags['to_hattid'] or flags.get('no_rounds')):
                                    await _hattid_fill([p for p in list(pending) if p not in review_ids])
                                    for p in [q for q, r in pending.items() if r.get('_hattid')]:
                                        row = pending.pop(p)        # Hattid's wage and general position stay (marked)
                                        row.pop('_pre_hattid', None)
                                        rest.pop(p, None)
                                    _refresh(force=True)
                                # After the server's rounds: you choose how to find the rest (Nov 21 2026: nothing
                                # starts by itself; Hattid, your Portal tab, and the 📤 bookmark as the last try)
                                tried = {'hattid'} if (flags['to_hattid'] or flags.get('no_rounds')) else set()
                                while pending and not probe['down'] and not hattid_mode and not state.get('portal_stop'):
                                    choice = await _choose_next(tried)
                                    if choice == 'done':
                                        break
                                    tried.add(choice)
                                    if choice == 'hattid':
                                        await _hattid_fill([p for p in list(pending) if p not in review_ids])
                                        for p in [q for q, r in pending.items() if r.get('_hattid')]:
                                            row = pending.pop(p)        # Hattid's wage and general position (marked)
                                            row.pop('_pre_hattid', None)
                                            rest.pop(p, None)
                                        _refresh(force=True)
                                    elif choice == 'tab':
                                        used_browser = await _browser_popup(list(pending), retry_task, live) or used_browser
                                        _take_browser()
                                    else:
                                        used_browser = await _browser_popup(list(pending), retry_task, live,
                                                                            bookmark=True) or used_browser
                                        _take_browser()
                                try:
                                    await retry_task       # (ends quickly after 'Stop': portal_stop)
                                except _aio.CancelledError:
                                    if not retry_task.cancelled():
                                        raise              # the page itself was closed
                                    _take_browser()
                                _take_browser()
                                for p in [q for q, r in pending.items() if r.get('_hattid')]:
                                    row = pending.pop(p)        # Hattid's wage and general position stay (marked)
                                    row.pop('_pre_hattid', None)
                                    rest.pop(p, None)
                                _refresh(force=True)
                                for p, row in pending.items():
                                    why = why_of.get(p)
                                    if hattid_mode:
                                        rest[p] = (row, tr('not on Hattid'))
                                    elif health['down']:
                                        continue        # (down from the start: one message, not a list of everyone)
                                    elif health.get('walk_dead'):
                                        rest[p] = (row, tr("the Portal isn't working right now: try ⚡ Hattid"))
                                    elif used_browser and why in ('unknown', None):
                                        rest[p] = (row, tr('not found on the Portal, also not with your login (3 tries)'))
                                    elif why in ('unknown', None):
                                        rest[p] = (row, tr('needs your Portal login: 📤 in the Portal tab'))
                                    elif p not in rest:
                                        rest[p] = (row, PORTAL_WHY.get(why, "couldn't load"))
                            finally:
                                if ticker is not None:
                                    ticker.cancel()
                                progress_label.set_text('')
                                state.pop('browser_progress', None)
                                if hattid_mode:
                                    state['portal_refresh'] = state.pop('portal_refresh_was', None)
                                if _sb is not None:
                                    _sb.set_visibility(False)
                                state.pop('portal_stop', None)
                                ui.run_javascript('window.__ttPortalIds = null;')
                                if btn is not None:
                                    btn.props(remove='loading')
                            wages, pos, specs = cnt['wages'], cnt['pos'], cnt['specs']
                            table.update()
                            _sync_portal_urls()
                            if not health['down']:
                                state['portal_done'] = True     # (down: nothing was done, step 2 may still ask)
                            persist()
                            if review_ids:
                                open_review(review, checked['same'])
                            if health['down']:
                                # the Portal didn't answer for the first players: nothing was started, so no list of
                                # every player (it can be hundreds), just say it's down
                                down_txt = tr("🌐 The Hattrick Portal isn't working right now (no answer for the first {n} "
                                              "players). Nothing was changed: use ⚡ Hattid, or try the Portal later.").format(
                                    n=PORTAL_HEALTH_N)
                                ui.notify(down_txt, type='warning', timeout=15000, close_button=True, multi_line=True)
                                progress_label.set_text(down_txt)
                                try:        # the Portal tab your click opened won't load: close it
                                    ui.run_javascript('try { const w = window.__ttHtpWin; if (w && !w.closed) w.close(); } '
                                                      'catch (e) {}')
                                except Exception:
                                    pass
                                return
                            msg = f'🌐 {wages} wage(s), {pos} position(s) filled.'
                            if specs:
                                msg += ' ' + tr('{n} specialty(ies) from the Portal.').format(n=specs)
                            if cnt['hattid']:
                                msg += ' ' + tr('{n} from Hattid: check their position (Hattid only knows the general group).').format(
                                    n=cnt['hattid'])
                            if flags.get('refused'):
                                msg += ' ' + tr('The Portal refused or didn\'t answer most pages from the app ({n}, {why}): '
                                                'Hattid was asked instead.').format(n=flags['refused'][0], why=flags['refused'][1])
                            if health.get('walk_dead'):
                                msg += ' ' + tr("The Portal isn't fetching hidden players right now (nothing came through "
                                                "for the first {n}): use ⚡ Hattid for the rest.").format(n=PORTAL_WALK_DEAD)
                            if refresh_on and (checked['same'] or checked['changed']):
                                msg += ' ' + tr('Wages checked: {s} the same, {c} updated.').format(
                                    s=checked['same'], c=len(checked['changed']))
                                if checked['changed']:
                                    with portal_links:
                                        ui.label(tr('Wages updated from the Portal:')).classes('text-xs text-gray-400 w-full')
                                        for nm, ow, nw in checked['changed']:
                                            ui.label(f'{nm}: €{ow:,.0f} → €{nw:,.0f}').classes('text-xs')
                            if rest:
                                msg += f' {len(rest)} not filled: see the links.'     # names and reasons: on the links
                                with portal_links:
                                    ui.label('Not filled. Open their page, wait for the TSI, click 🌐 again:') \
                                        .classes('text-xs text-gray-400 w-full')
                                    for rpid, (r, w) in rest.items():
                                        with ui.row().classes('items-baseline gap-1'):   # the reason next to his name
                                            ui.link(f"🔗 {r.get('Speler', '')}", portal_page_url(rpid), new_tab=True).classes('text-xs')
                                            ui.label(f'({w})').classes('text-xs text-gray-500')
                            ui.notify(msg, type='positive' if (wages or pos) and not rest else ('warning' if (wages or pos) else 'negative'),
                                      timeout=15000, close_button=True)
                            # done: close the Portal tab your click opened (the app's own tab; your Portal login stays)
                            try:
                                ui.run_javascript('try { const w = window.__ttHtpWin; if (w && !w.closed) w.close(); } '
                                                  'catch (e) {}')
                            except Exception:
                                pass
                            # and a line that stays: it's finished (the round counter alone never said so)
                            progress_label.set_text(tr('✅ Hattid finished: {d}/{t} found.' if hattid_mode else
                                                       '✅ Hattrick Portal finished: {d}/{t} found.').format(
                                d=len(todo) - len(rest), t=len(todo)) + (' ' + tr('{n} not found: see the links below.').format(
                                n=len(rest)) if rest else ''))
                            # (recounted when you fill one in later, with ✏️ or the 📤 bookmark: see update_complete)
                            state['last_run'] = {'ids': [int(p) for p, _r in todo], 'hattid': hattid_mode}
                            if rest and not hattid_mode:
                                # the ones the Portal didn't find: Hattid in one click (wage and general position)
                                missing_ids = {int(x) for x in rest}

                                async def _hattid_rest():
                                    # (no sender: this button goes when the list is cleared for the new run)
                                    await portal_wages(None, mode='hattid', only=missing_ids)
                                with portal_links:
                                    ui.button(tr('⚡ Find the {n} missing with Hattid').format(n=len(missing_ids)),
                                              on_click=_hattid_rest) \
                                        .props('unelevated dense no-caps color=primary').classes('order-first')

                        _portal_wages_run = portal_wages

                        async def portal_wages(e=None, mode='portal', only=None):
                            """The run, and what comes after it: the tab title / a notification when you're on another
                            tab, the bookmark pages that came in meanwhile, and the 'Check positions' pop-up (Nov 22
                            2026: after Hattid 90/90 nobody was asked about Extra / Not assigned)."""
                            state['portal_running'] = state.get('portal_running', 0) + 1
                            if state['portal_running'] == 1:
                                try:        # (a draft from before the cache, or a cache filled meanwhile)
                                    _c = await run.io_bound(get_user_pref, user, PORTAL_CACHE_KEY, {})
                                    if apply_cache(state['rows'], _c):
                                        table.update()
                                except Exception:
                                    pass
                                _no_wage_before = {str(int(_f(r.get('PlayerID'), 0))) for r in state['rows']
                                                   if 'Loon' in missing_set(r)}
                            try:
                                if mode != 'both':
                                    return await _portal_wages_run(e, mode=mode, only=only)
                                # One button (Dec 2026): the Portal first (exact last-match position), then Hattid for
                                # everyone still without a wage (also when the Portal is down). ⏹ Stop stops both.
                                state['portal_down'] = False
                                await _portal_wages_run(e, mode='portal', only=only)
                                if state.get('portal_user_stop'):
                                    return None                     # you pressed Stop (portal_stop itself is cleared when a run ends)
                                state['portal_stop'] = False
                                left = {int(_f(r.get('PlayerID'), 0)) for r in state['rows'] if 'Loon' in missing_set(r)}
                                if only is not None:
                                    left &= set(only)
                                left.discard(0)
                                if left:
                                    _ptxt = progress_label.text       # the Portal's own result stays on screen too
                                    r = await _portal_wages_run(None, mode='hattid', only=left)
                                    if _ptxt and _ptxt not in (progress_label.text or ''):
                                        progress_label.set_text(_ptxt + '\n' + (progress_label.text or ''))
                                        progress_label.style('white-space: pre-line;')
                                    return r
                                return None
                            finally:
                                state['portal_running'] -= 1
                                if not state['portal_running']:
                                    try:    # remember the wages found now (and sure positions) for the next import
                                        found = [r for r in state['rows'] if str(int(_f(r.get('PlayerID'), 0))) in _no_wage_before
                                                 or str(r.get('_wage_check') or '')[:1] in ('✓', '€')]
                                        ents = cache_entries(found)
                                        if ents:
                                            _old = await run.io_bound(get_user_pref, user, PORTAL_CACHE_KEY, {})
                                            await run.io_bound(set_user_pref, user, PORTAL_CACHE_KEY, merge_cache(_old, ents))
                                    except Exception:
                                        pass
                                    try:
                                        ui.run_javascript(run_done_js('✅ ' + (progress_label.text or 'Tooltrick: done')))
                                    except Exception:
                                        pass
                                    try:
                                        await take_inbox()
                                        state.get('update_complete', lambda: None)()
                                        if not state.get('portal_stop'):
                                            open_position_check()
                                    except Exception:
                                        pass
                        state['portal_wages'] = portal_wages

                    # Fill in the missing values: step 1 the real wage and position (Portal or ✏️), step 2 calculate the rest.
                    # The calculation works from the wage and position, so the order matters.
                    def _step_chip(n):
                        ui.label(str(n)).classes('tt-step-chip')
                    ui.add_css('.tt-step-chip { width:22px; height:22px; border-radius:50%; background:#2E5A88; color:#fff; '
                               'font-weight:700; font-size:12px; display:flex; align-items:center; justify-content:center; flex-shrink:0; }'
                               '.tt-steps { background:var(--tt-oinner,#19202B); border:1px solid var(--tt-oline2,#2A3647); border-radius:12px; padding:10px 14px; }')
                    with ui.column().classes('tt-steps w-full gap-2 mt-3'):
                        ui.label('Fill in what the file is missing, in this order:').classes('text-xs text-gray-400')
                        with ui.row().classes('items-center gap-2 flex-wrap'):
                            _step_chip(1)
                            _pbtn = ui.button(tr('🌐 Wage & position (Portal, then Hattid)'),
                                              on_click=lambda e: portal_wages(e, mode='both')).props('outline sm').mark('portal-both')
                            # the click opens one tab for the Portal pages; the app sends that same tab to each next player
                            _pbtn.on('click', js_handler='() => { const u = window.__ttHtp || []; '
                                                         'if (u.length) window.__ttHtpWin = window.open(u[0], "ttHtp"); '
                                                         + ASK_NOTIFY_JS + ' }')
                            ui.label(tr('or fill them in yourself with ✏️')).classes('text-xs text-gray-400')
                            # (never shown: only Hattid, for the tests of that step; the page has the one button above)
                            ui.button('', on_click=lambda e: portal_wages(e, mode='hattid')).mark('hattid-only') \
                                .set_visibility(False)
                            ui.button('', on_click=lambda e: portal_wages(e, mode='portal')).mark('portal-only') \
                                .set_visibility(False)
                        ui.label(tr('First the Portal: exact position from his last match (log in on the Portal first). '
                                    'Who it misses gets wage and general position from Hattid (check those).')) \
                            .classes('text-xs text-gray-500 pl-8')
                        def _set_refresh(e):
                            state['portal_refresh'] = bool(e.value)
                            _sync_portal_urls()
                        ui.checkbox('↻ Also update wages & positions they already have (players imported before)',
                                    value=bool(state.get('portal_refresh')), on_change=_set_refresh) \
                            .props('dense size=xs').classes('text-xs text-gray-400 pl-8')
                        portal_links = ui.row().classes('gap-x-3 gap-y-1 flex-wrap w-full pl-8')
                        with ui.row().classes('items-center gap-2 flex-wrap'):
                            _step_chip(2)
                            ui.button('🧮 Auto-calculate missing values', on_click=bulk_auto_calc).props('outline sm')
                            ui.label('then calculate what is still missing (skills, HTMS)').classes('text-xs text-gray-400')

                    # ── Edit dialog for a single row ────────────────────────
                    edit_dialog = ui.dialog()
                    # wide enough for 7 skill boxes with two decimals (they were cut off: ~60 px each)
                    with edit_dialog, ui.card().classes('p-4 w-full').style('width: min(900px, 96vw); max-width: none;'):
                        ui.label('✏️ Edit Player Before Import').classes('text-lg font-bold mb-2')
                        edit_inputs = {}
                        with ui.grid(columns=2).classes('w-full gap-3'):
                            edit_inputs['Speler'] = ui.input('Name')
                            edit_inputs['Positie'] = ui.select(POSITION_OPTIONS, label='Position')
                            edit_inputs['Leeftijd'] = ui.number('Age', min=15, max=45)
                            edit_inputs['dag(en)'] = ui.number('Days', min=0, max=111)
                            edit_inputs['Vorm'] = ui.number('Form', min=1.0, max=8.0, step=0.1)
                            edit_inputs['Conditie'] = ui.number('Stamina', min=1.0, max=9.0, step=0.1)
                            edit_inputs['Specialiteit'] = ui.select(SPECIALITY_OPTIONS, label='Specialty')
                            if SI is not None:
                                SI.spec_select(edit_inputs['Specialiteit'])
                            edit_inputs['Nationality'] = ui.input('Nationality')
                            for f in EDIT_NUM_FIELDS:
                                edit_inputs[f] = ui.number(f, min=0)

                        ui.label('Skills').classes('text-sm font-semibold mt-2')
                        with ui.grid(columns=7).classes('w-full gap-2 tt-imp-skills'):
                            for sk in EDIT_SKILL_FIELDS:
                                edit_inputs[sk] = ui.number(sk, min=1.0, max=25.0, step=0.1)
                        ui.add_css('@media (max-width: 640px) { .tt-imp-skills { grid-template-columns: repeat(4, minmax(0, 1fr)) !important; } }')

                        auto_note = ui.label('').classes('text-xs text-gray-400 mt-2').style('white-space: normal;')

                        editing_row_id = {'id': None}
                        auto_filled = {}  # field -> value written by 🧮, so it isn't mistaken for a user edit

                        def current_row():
                            return next((r for r in state['rows'] if r['_row_id'] == editing_row_id['id']), None)

                        def _changed(a, b):
                            try:
                                return abs(float(a) - float(b)) > 1e-6
                            except (TypeError, ValueError):
                                return str(a) != str(b)

                        def effective_missing(row):
                            """Placeholder fields, minus any the user has typed a real value into."""
                            missing = missing_set(row)
                            def user_set(k):
                                v = edit_inputs[k].value
                                return _changed(v, row.get(k)) and (k not in auto_filled or _changed(v, auto_filled[k]))
                            # The position shown in the dialog counts as confirmed — you're looking at it.
                            if edit_inputs['Positie'].value in RICHTSKILLS_DEFAULT:
                                missing.discard('Positie')
                            for k in ('TSI', 'Loon', 'HTMS'):
                                if k in missing and user_set(k):
                                    missing.discard(k)
                            if 'skills' in missing and any(user_set(sk) for sk in EDIT_SKILL_FIELDS):
                                missing.discard('skills')
                            elif 'skills' not in missing and placeholder_skills(row) \
                                    and not any(user_set(sk) for sk in EDIT_SKILL_FIELDS):
                                missing |= {'skills', 'HTMS'}      # still the 5-5-5-4-5 placeholders
                            return missing

                        def open_edit(e):
                            editing_row_id['id'] = e.args['_row_id']
                            row = current_row() or e.args
                            auto_filled.clear()
                            for k, inp in edit_inputs.items():
                                inp.set_value(row.get(k))
                            labels = [MISSING_LABELS[m] for m in MISSING_LABELS if m in calc_missing(row)]
                            auto_note.set_text(('Not in file: ' + ', '.join(labels) + ' — 🧮 previews estimates; 💾 Save fills them in automatically.')
                                               if labels else tr('All values are there. 🧮 calculates his skills again from TSI and wage.'))
                            edit_dialog.open()
                        table.on('edit_row', open_edit)

                        async def dialog_auto_calc(e=None):
                            row = current_row()
                            if row is None:
                                return
                            vals = {k: inp.value for k, inp in edit_inputs.items()}
                            # In the background with a spinner: it used to run on the server's main loop, so the
                            # page froze with no sign of life (and the whole server with it, for everyone)
                            btn = getattr(e, 'sender', None)
                            if btn is not None:
                                btn.props('loading')
                            auto_note.set_text('🧮 ' + tr('Calculating…'))
                            miss = effective_missing(row)
                            again = False
                            if 'skills' not in miss and (_f(vals.get('TSI'), 0) > 0 or _f(vals.get('Loon'), 0) > 0):
                                # skills there, but 🧮 was pressed: calculate them again from TSI and wage (a preview:
                                # nothing changes until 💾 Save). It needed both before; with one of them missing it
                                # said 'Nothing to calculate' and the skills stayed (Nov 21 2026, a user on Render)
                                miss, again = miss | {'skills', 'HTMS'}, True
                            try:
                                updates, note = await run.io_bound(auto_estimate, vals, miss)
                            finally:
                                if btn is not None:
                                    btn.props(remove='loading')
                            if updates is None:
                                auto_note.set_text('')
                                ui.notify(f'⚠️ {note}', type='warning')
                                return
                            if not updates and not (_f(vals.get('TSI'), 0) > 0 or _f(vals.get('Loon'), 0) > 0):
                                auto_note.set_text('⚠️ ' + tr('Fill in his TSI or wage first: the skills are calculated '
                                                              'from those.'))
                                return
                            for k, v in updates.items():
                                if k in edit_inputs:
                                    auto_filled[k] = v
                                    edit_inputs[k].set_value(v)
                            _t, _w = _f(vals.get('TSI'), 0) > 0, _f(vals.get('Loon'), 0) > 0
                            one = '' if (_t and _w) else (' ⚠️ ' + (tr('No wage: calculated from TSI only (less accurate). '
                                                                     'Fill in his wage for the best result.') if _t else
                                                                  tr('No TSI: calculated from the wage only (less accurate). '
                                                                     'Fill in his TSI for the best result.')))
                            auto_note.set_text('🧮 ' + (tr('Skills calculated again from TSI and wage') + ': ' if again else '')
                                               + note + ' — review, then 💾 Save.' + one)

                        def save_edit():
                            row = current_row()
                            if row is not None:
                                missing = effective_missing(row)
                                if row.get('_pos_from_match') and edit_inputs['Positie'].value != row.get('Positie'):
                                    row['_pos_from_match'] = False     # chosen by hand now
                                # changed by hand (not only 🧮 in the dialog): marked '✏️ edited' in the Data column
                                if any(_changed(inp.value, row.get(k)) and (k not in auto_filled or _changed(inp.value, auto_filled[k]))
                                       for k, inp in edit_inputs.items()):
                                    row['_edited'] = True
                                for k, inp in edit_inputs.items():
                                    row[k] = inp.value
                                note = ''
                                # Saving always replaces any remaining placeholders with
                                # calculated values, so the table never keeps 5/5/5 skills
                                # or a 1000 wage after you've saved a row.
                                if missing & {'TSI', 'Loon', 'skills', 'HTMS'}:
                                    updates, note = auto_estimate(row, missing)
                                    if updates:
                                        row.update(updates)
                                        row['_auto'] = True
                                elif auto_filled:
                                    row['_auto'] = True
                                row['_missing'] = ','.join(sorted(missing))
                                row['Data'], row['Played'] = data_badge(row), played_badge(row)
                            table.update()
                            persist()
                            edit_dialog.close()
                            ui.notify('✅ Row updated' + (f' — 🧮 {note}' if note else '') + '.',
                                      type='positive', timeout=7000)

                        with ui.row().classes('w-full justify-end gap-2 mt-4'):
                            ui.button('🧮 Auto-calculate', on_click=dialog_auto_calc).props('outline')
                            ui.button('Cancel', on_click=edit_dialog.close).props('flat')
                            ui.button('💾 Save Changes', on_click=save_edit).style(f'background-color:{ACCENT}; color:white;')

                    ui.separator().classes('my-3')

                    # ── Step 3: Commit ──────────────────────────────────────
                    def _ref_df():
                        try:
                            from data_layer import get_reference_players_df
                            return get_reference_players_df()
                        except Exception:
                            return None

                    async def do_confirm_import():
                        # Resolve the selection back to the rows in state['rows'] by _row_id.
                        # table.selected can hold client-side copies (e.g. after a row was
                        # unticked and re-ticked), which would miss edits made via ✏️ —
                        # so a corrected TSI/Position could silently be lost on import.
                        selected_ids = {r.get('_row_id') for r in table.selected}
                        selected_rows = [r for r in state['rows'] if r.get('_row_id') in selected_ids]
                        if not selected_rows:
                            ui.notify('⚠️ Select at least one player to import.', type='warning')
                            return

                        # Never save placeholders (skills 5/5/5, wage 1,000): calculate what's
                        # still missing with Auto-Solver option 1 first.
                        todo = [r for r in selected_rows if not r.get('_auto')
                                and (missing_set(r) & {'skills', 'TSI', 'Loon', 'HTMS'})]
                        if todo:
                            ref_df = await run.io_bound(_ref_df)
                            for i, row in enumerate(todo, 1):
                                progress_label.set_text(f'🧮 Calculating {i}/{len(todo)}: {row.get("Speler", "")}…')
                                updates, _note = await run.io_bound(auto_estimate, dict(row), missing_set(row), ref_df)
                                if updates:
                                    row.update(updates)
                                    row['_auto'] = True
                                    row['Data'], row['Played'] = data_badge(row), played_badge(row)
                            progress_label.set_text('')

                        clean_rows = []
                        solved_flags = []   # skills calculated here (not in the file): a guess, marked as such
                        for row in selected_rows:
                            solved_flags.append('skills' in missing_set(row))
                            clean = {c: row.get(c) for c in DB_COLS}
                            clean['username'] = user
                            fv = row.get('Foreign')
                            clean['_file_foreign'] = None if (fv is None or pd.isna(fv)) else int(fv)
                            # HTMS not in the file = an estimate, never a real HTMS.
                            if clean.get('HTMS_est') is None:
                                clean['HTMS_est'] = 1 if 'HTMS' in missing_set(row) else 0
                            try:
                                clean['PlayerID'] = int(clean.get('PlayerID') or 0)
                            except (TypeError, ValueError):
                                clean['PlayerID'] = 0
                            clean_rows.append(clean)
                        import_df = pd.DataFrame(clean_rows)

                        _club = None
                        progress_label.set_text(tr('💾 Saving {n} players…').format(n=len(import_df)))
                        try:
                            # (not on the page's own thread: the page stays responsive while it saves)
                            import_df = await run.io_bound(save_import_rows, user, import_df, _club)
                        except Exception as ex:
                            import traceback
                            traceback.print_exc()
                            progress_label.set_text('')
                            ui.notify(tr('💾 Saving failed: {e}. Nothing was imported, try again.').format(
                                e=f'{type(ex).__name__}: {ex}'[:200]), type='negative', multi_line=True, timeout=0,
                                close_button=True)
                            return
                        progress_label.set_text('')
                        load_user_db.clear()

                        ref_msg = ''
                        if add_ref_cb.value:
                            _solved = pd.Series(solved_flags, index=import_df.index)
                            added = 0
                            if (~_solved).any():
                                added += await run.io_bound(add_players_to_reference_db, import_df[~_solved],
                                                            source='import_preview', added_by=user)
                            if _solved.any():   # solved skills: kept out of the real-player profile
                                added += await run.io_bound(add_players_to_reference_db, import_df[_solved],
                                                            source='import_autocalc', added_by=user)
                            ref_msg = f' 🗄️ {added} added to Reference DB ({get_reference_players_count()} total).'

                        wl_msg = ''
                        wl_name = wl_select.value
                        if wl_name == NEW_LIST:
                            wl_name = (wl_new.value or '').strip()
                            if wl_name:
                                create_watchlist(user, wl_name)
                            else:
                                ui.notify('⚠️ No watchlist name given, players imported without a watchlist.', type='warning')
                        if wl_name and wl_name not in (NO_LIST, NEW_LIST):
                            try:
                                n_added = await run.io_bound(add_names_to_watchlist, user, wl_name,
                                                             import_df['Speler'].astype(str).tolist())
                            except Exception:
                                n_added = sum(1 for nm in import_df['Speler'].astype(str) if add_to_watchlist(user, wl_name, nm))
                            wl_msg = f' 📋 {n_added} added to watchlist "{wl_name}".'

                        ui.notify(f'✅ Imported {len(import_df)} of {len(state["rows"])} parsed players!{ref_msg}{wl_msg}',
                                  type='positive', timeout=6000)
                        state['rows'] = []
                        state.update(restored=None, table=None)
                        clear_draft(user)               # imported: nothing left to carry on with
                        render_preview.refresh()

                    progress_label = ui.label('').classes('text-sm text-gray-300')
                    state['progress_label'] = progress_label
                    if not state.get('portal_running') and finish_line():
                        progress_label.set_text(finish_line())      # (the last run's line, after a refresh)
                    # always there while the Portal/Hattid run goes: keeps everything found so far
                    def _press_stop():
                        # at once: the run sees it within a fifth of a second; the button says so meanwhile
                        state.update(portal_stop=True, portal_user_stop=True)
                        _stop_btn.disable()
                        _stop_btn.set_text(tr('⏹ Stopping…'))
                        progress_label.set_text(tr('⏹ Stopping, keeping what was found…'))
                    _stop_btn = ui.button(tr("⏹ Stop, keep what's found"), on_click=_press_stop) \
                        .props('outline no-caps dense color=amber')
                    _stop_btn.set_visibility(False)
                    state['portal_stop_btn'] = _stop_btn
                    ui.label('⚠️ ' + tr('Check the positions before importing: NWB ↔ SHWB, NW ↔ WTM, NFW ↔ PNF ↔ TDFW, NIM ↔ PDIM (✏️ to change).')) \
                        .classes('text-sm mt-2').style('color:#F6C510;')
                    ui.button('✅ Confirm Import', on_click=do_confirm_import, color=None).classes('mt-1 tt-goldbtn')

        render_preview()
        # the Portal pages of the selected players, for the browser (outside the preview, so it is never deleted)
        ui.timer(0.8, lambda: state.get('sync_portal', lambda: None)(), once=True)