# ==============================================================================
# DATA LAYER
# ------------------------------------------------------------------------------
# Database/auth helpers, CSV import/export utilities, and SVG/BBCode generators.
# ==============================================================================
import io
import sqlite3
import warnings
import hashlib
import os
import base64
import json
import secrets
import pandas as pd
import numpy as np
import functools
from functools import lru_cache

from ht_engine import *
from richtskills_data import RICHTSKILLS_AGE_MIN, RICHTSKILLS_AGE_MAX, RICHTSKILLS_DEFAULT, RICHTSKILLS_U21_DEFAULT

# ------------------------------------------------------------------------------
# Custom Cache Decorator
# ------------------------------------------------------------------------------
def cache_data(ttl=None):
    """Keep a function's results in memory. With ttl (seconds) a result is read again from the database after that
    long, so changes made by another copy of the app (local app and Render on the same Turso database) show up within
    ttl seconds. Without ttl: kept until .clear() (or a restart). (Nov 2026: ttl used to be ignored, so Render could
    show old data for hours.)"""
    import threading as _th
    import time as _time

    def decorator(func, ttl=None):
        if not ttl:
            cached_func = lru_cache(maxsize=None)(func)
            cached_func.clear = cached_func.cache_clear
            return cached_func
        store, lock = {}, _th.Lock()

        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            key = (args, tuple(sorted(kwargs.items())))
            now = _time.monotonic()
            with lock:
                hit = store.get(key)
            if hit is not None and now - hit[0] < ttl:
                return hit[1]
            value = func(*args, **kwargs)
            with lock:
                store[key] = (_time.monotonic(), value)
            return value

        def clear():
            with lock:
                store.clear()
        wrapper.clear = wrapper.cache_clear = clear
        return wrapper
    if callable(ttl):
        return decorator(ttl)
    return lambda func: decorator(func, ttl)

# ==============================================================================
# 1. DATABASE CONNECTION & AUTH
# ==============================================================================
DB_STATUS = {'backend': 'unknown', 'detail': ''}
TURSO_FAILED = False

def get_db_connection():
    global TURSO_FAILED
    turso_url = os.environ.get('TURSO_DATABASE_URL')
    turso_token = os.environ.get('TURSO_AUTH_TOKEN')

    if turso_url and turso_token and not TURSO_FAILED:
        try:
            import libsql
            conn = libsql.connect(database=turso_url, auth_token=turso_token)
            DB_STATUS['backend'] = 'turso'
            DB_STATUS['detail'] = turso_url
            return conn
        except Exception as e:
            TURSO_FAILED = True
            DB_STATUS['backend'] = 'sqlite (turso failed)'
            DB_STATUS['detail'] = f'{type(e).__name__}: {e}'
            return sqlite3.connect('skills_app_2.db')

    if TURSO_FAILED:
        DB_STATUS['backend'] = 'sqlite (turso failed)'
    else:
        DB_STATUS['backend'] = 'sqlite (no turso credentials found)'
        
    return sqlite3.connect('skills_app_2.db')

def hash_password(password: str) -> str:
    salt = os.urandom(16)
    pwd_hash = hashlib.pbkdf2_hmac('sha256', str(password or "").strip().encode('utf-8'), salt, 100000)
    return base64.b64encode(salt + pwd_hash).decode('utf-8')

def verify_user(username, password):
    if not username or not password: return False
    try:
        conn = get_db_connection()
        row = conn.cursor().execute('SELECT password FROM users WHERE LOWER(username) = LOWER(?);', (str(username).strip(),)).fetchone()
        conn.close()
        if row and row[0]:
            stored_pass, entered_pass = row[0], str(password).strip()
            if stored_pass == entered_pass: return True
            stored_bytes = base64.b64decode(stored_pass.encode('utf-8'))
            return hashlib.pbkdf2_hmac('sha256', entered_pass.encode('utf-8'), stored_bytes[:16], 100000) == stored_bytes[16:]
    except: pass
    return False

@cache_data
def init_user_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('CREATE TABLE IF NOT EXISTS users (username TEXT PRIMARY KEY, password TEXT NOT NULL);')
    user_cols = [col[1] for col in cursor.execute("PRAGMA table_info(users);").fetchall()]
    if 'last_login' not in user_cols: cursor.execute("ALTER TABLE users ADD COLUMN last_login TEXT;")
    if 'last_seen' not in user_cols: cursor.execute("ALTER TABLE users ADD COLUMN last_seen TEXT;")
    cursor.execute('CREATE TABLE IF NOT EXISTS login_log (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, login_time TEXT NOT NULL);')
    cursor.execute('CREATE TABLE IF NOT EXISTS skills_data (username TEXT, PlayerID INTEGER, Speler TEXT, Positie TEXT, Leeftijd INTEGER, "dag(en)" INTEGER, Specialiteit TEXT, Vorm REAL, Conditie REAL, Ervaring REAL, TSI REAL, Loon REAL, HTMS REAL, HTMS28 REAL, GK REAL, DE REAL, PM REAL, WI REAL, Pas REAL, SC REAL, SH REAL);')
    cursor.execute('CREATE TABLE IF NOT EXISTS country_richtskills (country TEXT PRIMARY KEY, skills_json TEXT, u21_skills_json TEXT);')
    cursor.execute('CREATE TABLE IF NOT EXISTS country_age_richtskills (country TEXT NOT NULL, age INTEGER NOT NULL, skills_json TEXT, PRIMARY KEY (country, age));')
    cursor.execute('CREATE TABLE IF NOT EXISTS reference_players (id INTEGER PRIMARY KEY AUTOINCREMENT, PlayerID INTEGER, Speler TEXT, Nationality TEXT, Positie TEXT, Specialiteit TEXT, Leeftijd INTEGER, "dag(en)" INTEGER, TSI REAL, Loon REAL, HTMS REAL, HTMS28 REAL, GK REAL, DE REAL, PM REAL, WI REAL, Pas REAL, SC REAL, SH REAL, source TEXT, added_by TEXT, added_date TEXT);')
    _ref_cols = [col[1] for col in cursor.execute("PRAGMA table_info(reference_players);").fetchall()]
    if 'Foreign' not in _ref_cols:   # plays abroad: the wage includes Hattrick's +20% bonus
        cursor.execute('ALTER TABLE reference_players ADD COLUMN "Foreign" INTEGER DEFAULT 0;')
    # Old skill values of Reference DB rows before a bulk re-estimate, so it can be undone.
    cursor.execute('CREATE TABLE IF NOT EXISTS reference_backup (id INTEGER PRIMARY KEY AUTOINCREMENT, batch TEXT NOT NULL, ref_id INTEGER NOT NULL, data_json TEXT, saved_at TEXT);')
    cursor.execute('CREATE TABLE IF NOT EXISTS session_tokens (token TEXT PRIMARY KEY, username TEXT NOT NULL, created_at TEXT, expires_at TEXT);')
    cursor.execute('CREATE TABLE IF NOT EXISTS watchlists (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, list_name TEXT NOT NULL, player_name TEXT NOT NULL, UNIQUE(username, list_name, player_name));')
    # Named lineups (players, roles, match settings and the calculated ratings) for the Score Predictor.
    cursor.execute('CREATE TABLE IF NOT EXISTS saved_lineups (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, name TEXT NOT NULL, saved_at TEXT, data_json TEXT, UNIQUE(username, name));')
    cursor.execute('CREATE TABLE IF NOT EXISTS saved_predictions (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, name TEXT NOT NULL, saved_at TEXT, data_json TEXT, UNIQUE(username, name));')

    cols = [col[1] for col in cursor.execute("PRAGMA table_info(skills_data);").fetchall()]
    if 'username' not in cols: cursor.execute("ALTER TABLE skills_data ADD COLUMN username TEXT;"); cursor.execute("UPDATE skills_data SET username = 'admin' WHERE username IS NULL OR username = '';")
    if 'PlayerID' not in cols: cursor.execute("ALTER TABLE skills_data ADD COLUMN PlayerID INTEGER;")
    if 'HTMS' not in cols: cursor.execute("ALTER TABLE skills_data ADD COLUMN HTMS REAL;")
    if 'HTMS28' not in cols: cursor.execute("ALTER TABLE skills_data ADD COLUMN HTMS28 REAL;")
    if 'Vorm' not in cols: cursor.execute("ALTER TABLE skills_data ADD COLUMN Vorm REAL;")
    if 'Conditie' not in cols: cursor.execute("ALTER TABLE skills_data ADD COLUMN Conditie REAL;")
    if 'Nationality' not in cols: cursor.execute("ALTER TABLE skills_data ADD COLUMN Nationality TEXT;")
    if 'Injuries' not in cols: cursor.execute("ALTER TABLE skills_data ADD COLUMN Injuries REAL;")
    if 'Transfer-listed' not in cols: cursor.execute('ALTER TABLE skills_data ADD COLUMN "Transfer-listed" TEXT;')
    if 'Leiderschap' not in cols: cursor.execute("ALTER TABLE skills_data ADD COLUMN Leiderschap REAL;")
    if 'Matches for the national team' not in cols: cursor.execute('ALTER TABLE skills_data ADD COLUMN "Matches for the national team" INTEGER;')
    if 'Matches for the national U21 team' not in cols: cursor.execute('ALTER TABLE skills_data ADD COLUMN "Matches for the national U21 team" INTEGER;')
    if 'National team player' not in cols: cursor.execute('ALTER TABLE skills_data ADD COLUMN "National team player" INTEGER;')
    # Plays abroad: wage is 20% higher — needed to read skills from the wage correctly.
    if 'Foreign' not in cols: cursor.execute('ALTER TABLE skills_data ADD COLUMN "Foreign" INTEGER DEFAULT 0;')
    # 1 = the stored HTMS/HTMS28 is an estimate (solver or import), not the player's real HTMS.
    if 'HTMS_est' not in cols: cursor.execute('ALTER TABLE skills_data ADD COLUMN HTMS_est INTEGER DEFAULT 0;')
    # Performance history: TSI at 22 (NT baseline) and at 17 (U22 baseline), kept on every reimport.
    if 'TSI_22' not in cols: cursor.execute('ALTER TABLE skills_data ADD COLUMN TSI_22 REAL;')
    if 'TSI_17' not in cols: cursor.execute('ALTER TABLE skills_data ADD COLUMN TSI_17 REAL;')
    # Earlier imports of a player: moved here when a newer import replaces his row.
    cursor.execute('CREATE TABLE IF NOT EXISTS player_history (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, '
                   'PlayerID INTEGER, Speler TEXT, Positie TEXT, Leeftijd INTEGER, "dag(en)" INTEGER, TSI REAL, Loon REAL, '
                   'Vorm REAL, Conditie REAL, GK REAL, DE REAL, PM REAL, WI REAL, Pas REAL, SC REAL, SH REAL, saved_at TEXT);')

    for username, plain_password in {'admin': 'hattrick123'}.items():
        if not cursor.execute('SELECT password FROM users WHERE LOWER(username) = LOWER(?);', (username,)).fetchone():
            cursor.execute('INSERT INTO users (username, password) VALUES (?, ?);', (username, hash_password(plain_password)))
            if cursor.execute('SELECT COUNT(*) FROM skills_data WHERE LOWER(username) = LOWER(?);', (username,)).fetchone()[0] == 0:
                ex = DEFAULT_EXAMPLE_PLAYER.copy(); ex['username'] = username
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore', category=UserWarning)
                    pd.DataFrame([ex]).to_sql('skills_data', conn, if_exists='append', index=False)
    # Repair: form above 8 / stamina above 9.4 (Hattrick's maxima; stamina per Schum) from an old 'Find Form & Stamina'
    # fallback that used level + 0.5 (e.g. stamina 9.5).
    try:
        cursor.execute('UPDATE skills_data SET Vorm=8.0 WHERE Vorm > 8.0;')
        cursor.execute('UPDATE skills_data SET Conditie=9.4 WHERE Conditie > 9.4;')
    except Exception as _e:
        print(f'form/stamina repair skipped: {_e}')
    # Repair: lineup roles stored as roster positions by the old "Save lineup" button
    # (CD, W, IM, FW, ...). The solver needs position codes; 'CD' made centre-backs solve as forwards.
    try:
        for _alias, _code in POSITION_ALIASES.items():
            if _alias != _code:
                cursor.execute('UPDATE skills_data SET Positie=? WHERE Positie=?;', (_code, _alias))
    except Exception as _e:
        print(f'position repair skipped: {_e}')
    conn.commit(); conn.close()

def register_user(username, password):
    u = username.strip()
    try:
        conn = get_db_connection()
        if conn.cursor().execute('SELECT username FROM users WHERE LOWER(username) = LOWER(?);', (u,)).fetchone(): return False
        conn.cursor().execute('INSERT INTO users (username, password) VALUES (?, ?);', (u, hash_password(password)))
        if conn.cursor().execute('SELECT COUNT(*) FROM skills_data WHERE LOWER(username) = LOWER(?);', (u,)).fetchone()[0] == 0:
            ex = DEFAULT_EXAMPLE_PLAYER.copy(); ex['username'] = u
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', category=UserWarning)
                pd.DataFrame([ex]).to_sql('skills_data', conn, if_exists='append', index=False)
        conn.commit(); conn.close()
        get_all_usernames.clear()
        return True
    except: return False

def update_user_password(username, old_password, new_password):
    if not verify_user(username, old_password): return False, "Incorrect current password!"
    try:
        conn = get_db_connection()
        conn.cursor().execute('UPDATE users SET password = ? WHERE LOWER(username) = LOWER(?);', (hash_password(new_password), username.strip()))
        conn.commit(); conn.close()
        return True, "Password updated successfully!"
    except Exception as e: return False, f"Database error: {e}"

def delete_user(username):
    try:
        conn = get_db_connection()
        conn.cursor().execute('DELETE FROM users WHERE LOWER(username) = LOWER(?);', (username.strip(),))
        conn.cursor().execute('DELETE FROM skills_data WHERE LOWER(username) = LOWER(?);', (username.strip(),))
        conn.commit(); conn.close()
        get_all_usernames.clear()
        return True, f"User '{username}' and their roster data have been deleted successfully!"
    except Exception as e: return False, f"Database error: {e}"

@cache_data(ttl=60)   # another app copy (local / Render) may change it: read again after a minute
def get_all_usernames():
    conn = get_db_connection()
    users = [row[0] for row in conn.cursor().execute('SELECT username FROM users;').fetchall()]
    conn.close()
    return users

def players_in_several_rosters(min_users=2):
    """Admin: player names that are in the rosters of at least `min_users` users -> {name: [users]}."""
    conn = get_db_connection()
    rows = conn.cursor().execute('SELECT Speler, LOWER(username) FROM skills_data WHERE Speler IS NOT NULL;').fetchall()
    conn.close()
    out = {}
    for name, u in rows:
        out.setdefault(str(name), set()).add(u)
    return {n: sorted(us) for n, us in out.items() if len(us) >= min_users}


def player_across_users(player_name):
    """Admin: the same player in every user's roster -> {user: row dict} (troubleshooting differences)."""
    conn = get_db_connection()
    df = pd.read_sql_query('SELECT * FROM skills_data WHERE Speler = ?;', conn, params=(player_name,))
    conn.close()
    return {str(r['username']).lower(): r for r in df.to_dict('records')}


ONLINE_THRESHOLD_SECONDS = 90
def record_login(username):
    try:
        now_iso = pd.Timestamp.now('UTC').isoformat()
        conn = get_db_connection()
        conn.cursor().execute('UPDATE users SET last_login = ?, last_seen = ? WHERE LOWER(username) = LOWER(?);', (now_iso, now_iso, username.strip()))
        conn.cursor().execute('INSERT INTO login_log (username, login_time) VALUES (?, ?);', (username.strip(), now_iso))
        conn.commit(); conn.close()
    except: pass

def get_logins_since(since_iso, exclude_username=None):
    try:
        conn = get_db_connection()
        if exclude_username: rows = conn.cursor().execute('SELECT username, login_time FROM login_log WHERE login_time > ? AND LOWER(username) != LOWER(?) ORDER BY login_time ASC;', (since_iso, exclude_username.strip())).fetchall()
        else: rows = conn.cursor().execute('SELECT username, login_time FROM login_log WHERE login_time > ? ORDER BY login_time ASC;', (since_iso,)).fetchall()
        conn.close()
        return rows
    except: return []

def record_heartbeat(username):
    try:
        now_iso = pd.Timestamp.now('UTC').isoformat()
        conn = get_db_connection()
        conn.cursor().execute('UPDATE users SET last_seen = ? WHERE LOWER(username) = LOWER(?);', (now_iso, username.strip()))
        conn.commit(); conn.close()
    except: pass

def get_users_with_status():
    conn = get_db_connection()
    rows = conn.cursor().execute('SELECT username, last_login, last_seen FROM users;').fetchall()
    conn.close()
    now, result = pd.Timestamp.now('UTC'), []
    for username, last_login, last_seen in rows:
        online = False
        if last_seen:
            try:
                seen_ts = pd.Timestamp(last_seen)
                if seen_ts.tzinfo is None: seen_ts = seen_ts.tz_localize('UTC')
                online = (now - seen_ts).total_seconds() <= ONLINE_THRESHOLD_SECONDS
            except: pass
        result.append({'username': username, 'last_login': last_login, 'last_seen': last_seen, 'online': online})
    return result

SESSION_TOKEN_TTL_DAYS = 30

def create_session_token(username):
    token = secrets.token_urlsafe(32)
    now = pd.Timestamp.now('UTC')
    expires = now + pd.Timedelta(days=SESSION_TOKEN_TTL_DAYS)
    try:
        conn = get_db_connection()
        conn.cursor().execute('INSERT INTO session_tokens (token, username, created_at, expires_at) VALUES (?, ?, ?, ?);',
                               (token, username.strip(), now.isoformat(), expires.isoformat()))
        conn.commit(); conn.close()
        return token
    except: return None

def validate_session_token(token):
    if not token: return None
    try:
        conn = get_db_connection()
        row = conn.cursor().execute('SELECT username, expires_at FROM session_tokens WHERE token = ?;', (token,)).fetchone()
        conn.close()
        if not row: return None
        username, expires_at = row
        if pd.Timestamp(expires_at) < pd.Timestamp.now('UTC'): 
            delete_session_token(token)
            return None
        return username
    except: return None

def delete_session_token(token):
    if not token: return
    try:
        conn = get_db_connection()
        conn.cursor().execute('DELETE FROM session_tokens WHERE token = ?;', (token,))
        conn.commit(); conn.close()
    except: pass

@cache_data(ttl=60)   # another app copy (local / Render) may change it: read again after a minute
def get_country_richtskills(country):
    if not country or not str(country).strip():
        return RICHTSKILLS_DEFAULT, RICHTSKILLS_U21_DEFAULT
    c = str(country).strip()
    conn = get_db_connection()
    row = conn.cursor().execute('SELECT skills_json, u21_skills_json FROM country_richtskills WHERE country = ?;', (c,)).fetchone()
    conn.close()

    sen_skills, u21_skills = RICHTSKILLS_DEFAULT.copy(), RICHTSKILLS_U21_DEFAULT.copy()
    if row:
        if row[0]:
            try: sen_skills.update(json.loads(row[0]))
            except: pass
        if row[1]:
            try: u21_skills.update(json.loads(row[1]))
            except: pass
    for pos, bench in RICHTSKILLS_DEFAULT.items():
        if pos not in sen_skills: sen_skills[pos] = bench
    for pos, bench in RICHTSKILLS_U21_DEFAULT.items():
        if pos not in u21_skills: u21_skills[pos] = bench
    return sen_skills, u21_skills

def save_country_richtskills(country, skills_dict, is_u21=False):
    c = str(country).strip()
    if not c: return False
    skills_json = json.dumps(skills_dict)
    conn = get_db_connection()
    cursor = conn.cursor()
    exists = cursor.execute('SELECT country FROM country_richtskills WHERE country = ?;', (c,)).fetchone()
    if not exists:
        if is_u21: cursor.execute('INSERT INTO country_richtskills (country, skills_json, u21_skills_json) VALUES (?, ?, ?);', (c, json.dumps(RICHTSKILLS_DEFAULT), skills_json))
        else: cursor.execute('INSERT INTO country_richtskills (country, skills_json, u21_skills_json) VALUES (?, ?, ?);', (c, skills_json, json.dumps(RICHTSKILLS_U21_DEFAULT)))
    else:
        if is_u21: cursor.execute('UPDATE country_richtskills SET u21_skills_json = ? WHERE country = ?;', (skills_json, c))
        else: cursor.execute('UPDATE country_richtskills SET skills_json = ? WHERE country = ?;', (skills_json, c))
    conn.commit()
    conn.close()
    get_country_richtskills.clear()
    return True

@cache_data(ttl=60)   # another app copy (local / Render) may change it: read again after a minute
def get_country_age_richtskills(country, age):
    c = str(country).strip()
    if not c: return None
    conn = get_db_connection()
    row = conn.cursor().execute('SELECT skills_json FROM country_age_richtskills WHERE country = ? AND age = ?;', (c, int(age))).fetchone()
    conn.close()
    if row and row[0]:
        try: return json.loads(row[0])
        except: return None
    return None

def save_country_age_richtskills(country, age, skills_dict):
    c = str(country).strip()
    if not c: return False
    skills_json = json.dumps(skills_dict)
    conn = get_db_connection()
    cursor = conn.cursor()
    exists = cursor.execute('SELECT 1 FROM country_age_richtskills WHERE country = ? AND age = ?;', (c, int(age))).fetchone()
    if exists: cursor.execute('UPDATE country_age_richtskills SET skills_json = ? WHERE country = ? AND age = ?;', (skills_json, c, int(age)))
    else: cursor.execute('INSERT INTO country_age_richtskills (country, age, skills_json) VALUES (?, ?, ?);', (c, int(age), skills_json))
    conn.commit()
    conn.close()
    get_country_age_richtskills.clear()
    return True

def delete_country_age_richtskills(country, age):
    c = str(country).strip()
    if not c: return False
    conn = get_db_connection()
    conn.cursor().execute('DELETE FROM country_age_richtskills WHERE country = ? AND age = ?;', (c, int(age)))
    conn.commit()
    conn.close()
    get_country_age_richtskills.clear()
    return True

def get_richtskills_for_age(country, age, spec=None):
    estimate = estimate_age_richtskills(age, spec, country)
    saved = get_country_age_richtskills(country, age)
    if saved:
        merged = estimate.copy()
        merged.update(saved)
        return merged
    return estimate

# ------------------------------------------------------------------------------
# Richtskills CSV/Excel export & import
# ------------------------------------------------------------------------------
RICHTSKILLS_SKILL_COLS = ['GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH']
RICHTSKILLS_EXPORT_COLUMNS = ['Age', 'Position', 'Custom'] + RICHTSKILLS_SKILL_COLS

def build_richtskills_dataframe(country):
    rows = []
    for age in range(RICHTSKILLS_AGE_MIN, RICHTSKILLS_AGE_MAX + 1):
        bench_all = get_richtskills_for_age(country, age)
        stored = get_country_age_richtskills(country, age) or {}
        for pos in RICHTSKILLS_DEFAULT.keys():
            b = bench_all.get(pos, {})
            row = {'Age': age, 'Position': pos, 'Custom': '✅' if pos in stored else ''}
            row.update({sk: round(float(b.get(sk, 1.0)), 2) for sk in RICHTSKILLS_SKILL_COLS})
            rows.append(row)
    return pd.DataFrame(rows, columns=RICHTSKILLS_EXPORT_COLUMNS)

def export_richtskills_to_csv(country):
    return build_richtskills_dataframe(country).to_csv(index=False).encode('utf-8')

def export_richtskills_to_excel(country):
    buffer = io.BytesIO()
    df = build_richtskills_dataframe(country)
    sheet_name = (str(country).strip()[:31] or 'Richtskills')
    with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name=sheet_name)
    buffer.seek(0)
    return buffer

def read_richtskills_upload(uploaded_file):
    fname = str(getattr(uploaded_file, 'name', '')).lower()
    uploaded_file.seek(0)
    if fname.endswith('.xlsx') or fname.endswith('.xls'):
        return pd.read_excel(uploaded_file)
    return read_uploaded_csv(uploaded_file)

def import_richtskills_dataframe(df, country):
    if df is None or df.empty:
        return 0, 0

    work = df.copy()
    work['__Age__'] = clean_num_series(find_col_alias(work, ['Age', 'Leeftijd'])).fillna(-1)
    work['__Pos__'] = find_col_alias(work, ['Position', 'Positie', 'Pos']).astype(str).str.strip()
    work = work[work['__Pos__'].isin(RICHTSKILLS_DEFAULT.keys())]
    work['__Age__'] = work['__Age__'].astype(int)
    work = work[(work['__Age__'] >= RICHTSKILLS_AGE_MIN) & (work['__Age__'] <= RICHTSKILLS_AGE_MAX)]
    if work.empty:
        return 0, 0

    skill_aliases = {'GK': ['GK'], 'DE': ['DE', 'DEF'], 'PM': ['PM'], 'WI': ['WI', 'Wing'],
                      'Pas': ['Pas', 'PASS'], 'SC': ['SC', 'SCO'], 'SH': ['SH']}
    skill_series = {sk: clean_num_series(find_col_alias(work, aliases)) for sk, aliases in skill_aliases.items()}

    rows_applied, ages_touched = 0, set()
    for age in sorted(work['__Age__'].unique()):
        age_idx = work.index[work['__Age__'] == age]
        fallback_bench = get_richtskills_for_age(country, int(age))
        stored = get_country_age_richtskills(country, int(age)) or {}
        for idx in age_idx:
            pos = work.at[idx, '__Pos__']
            fallback = fallback_bench.get(pos, {})
            skills = {}
            for sk in RICHTSKILLS_SKILL_COLS:
                val = skill_series[sk].get(idx)
                skills[sk] = round(float(val), 2) if pd.notna(val) else round(float(fallback.get(sk, 1.0)), 2)
            stored[pos] = skills
            rows_applied += 1
        save_country_age_richtskills(country, int(age), stored)
        ages_touched.add(int(age))
    return rows_applied, len(ages_touched)

@cache_data(ttl=60)   # another app copy (local / Render) may change it: read again after a minute
def load_user_db(username):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM skills_data WHERE LOWER(username) = LOWER(?)', (username,))
    rows = cursor.fetchall()
    col_names = [d[0] for d in cursor.description]
    df = pd.DataFrame(rows, columns=col_names)
    conn.close()

    if 'username' in df.columns:
        df = df.drop(columns=['username'])
    return df


HISTORY_COLS = ['PlayerID', 'Speler', 'Positie', 'Leeftijd', 'dag(en)', 'TSI', 'Loon', 'Vorm', 'Conditie',
                'GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH']


def archive_player_rows(cursor, username, player_id, name, new_age=None, new_days=None):
    """Before a reimport replaces a player: copy his current row(s) to player_history (unless it is the same
    moment, i.e. same age and days). Returns his kept baselines {'TSI_22': .., 'TSI_17': ..}."""
    if player_id:
        where, args = 'LOWER(username)=LOWER(?) AND (PlayerID=? OR ((PlayerID IS NULL OR PlayerID=0) AND Speler=?))', \
                      (username, int(player_id), str(name))
    else:
        where, args = 'LOWER(username)=LOWER(?) AND Speler=?', (username, str(name))
    cols = ', '.join(f'"{c}"' for c in HISTORY_COLS)
    try:
        rows = cursor.execute(f'SELECT {cols}, TSI_22, TSI_17 FROM skills_data WHERE {where};', args).fetchall()
    except Exception:
        return {}
    keep = {}
    now = pd.Timestamp.now('UTC').isoformat()
    for r in rows:
        vals = dict(zip(HISTORY_COLS + ['TSI_22', 'TSI_17'], r))
        for k in ('TSI_22', 'TSI_17'):
            if vals.get(k) and not keep.get(k):
                keep[k] = vals[k]
        same = (new_age is not None and vals.get('Leeftijd') is not None and int(vals['Leeftijd'] or 0) == int(new_age)
                and int(vals.get('dag(en)') or 0) == int(new_days or 0))
        if same or not vals.get('TSI'):
            continue
        cursor.execute(f'INSERT INTO player_history (username, {cols}, saved_at) VALUES (?, {", ".join("?" * len(HISTORY_COLS))}, ?);',
                       (username, *[vals[c] for c in HISTORY_COLS], now))
    return keep


def get_player_history(username, player_id=None, name=None):
    """Earlier imports of one player, oldest first."""
    conn = get_db_connection()
    try:
        if player_id:
            rows = conn.cursor().execute('SELECT * FROM player_history WHERE LOWER(username)=LOWER(?) AND (PlayerID=? OR Speler=?) '
                                         'ORDER BY Leeftijd, "dag(en)";', (username, int(player_id), str(name or ''))).fetchall()
        else:
            rows = conn.cursor().execute('SELECT * FROM player_history WHERE LOWER(username)=LOWER(?) AND Speler=? '
                                         'ORDER BY Leeftijd, "dag(en)";', (username, str(name or ''))).fetchall()
        cols = [d[0] for d in conn.cursor().execute('SELECT * FROM player_history LIMIT 0;').description]
    except Exception:
        rows, cols = [], []
    conn.close()
    return pd.DataFrame(rows, columns=cols) if cols else pd.DataFrame()


def set_player_baseline(username, name, column, value):
    """Save a performance-history baseline (TSI_22 or TSI_17) for one player."""
    if column not in ('TSI_22', 'TSI_17'):
        return
    conn = get_db_connection()
    conn.cursor().execute(f'UPDATE skills_data SET {column}=? WHERE LOWER(username)=LOWER(?) AND Speler=?;',
                          (None if value in (None, '') else float(value), username, str(name)))
    conn.commit(); conn.close()
    load_user_db.clear()


def _player_moment(row):
    """How far a row is in the player's life: age x 112 + days (a higher number = a newer import)."""
    try:
        return int(float(row.get('Leeftijd') or 0)) * 112 + int(float(row.get('dag(en)') or 0))
    except (TypeError, ValueError):
        return 0


def plan_copy_players(src_user, dst_user, names):
    """What copying these players from src_user's roster into dst_user's would do, without writing anything.
    A player is matched by PlayerID, else by name. -> dict(add=[names], update=[names], skip=[names: dst has a newer
    import (older age / more days)], missing=[names not in src's roster])."""
    src, dst = load_user_db(src_user), load_user_db(dst_user)
    out = dict(add=[], update=[], skip=[], missing=[])
    if src is None or src.empty:
        out['missing'] = [str(n) for n in names]
        return out
    for nm in [str(n) for n in names]:
        rows = src[src['Speler'].astype(str) == nm]
        if rows.empty:
            out['missing'].append(nm)
            continue
        r = rows.iloc[0]
        mine = _match_row(dst, r)
        if mine is None:
            out['add'].append(nm)
        elif _player_moment(mine) > _player_moment(r):
            out['skip'].append(nm)
        else:
            out['update'].append(nm)
    return out


def _match_row(df, r):
    """The row in df for the same player as r (PlayerID first, then name) or None."""
    if df is None or df.empty:
        return None
    try:
        pid = int(float(r.get('PlayerID') or 0))
    except (TypeError, ValueError):
        pid = 0
    if pid and 'PlayerID' in df.columns:
        m = df[pd.to_numeric(df['PlayerID'], errors='coerce').fillna(0).astype(int) == pid]
        if not m.empty:
            return m.iloc[0]
    m = df[df['Speler'].astype(str).str.casefold() == str(r.get('Speler', '')).casefold()]
    return None if m.empty else m.iloc[0]


def copy_players_from_user(src_user, dst_user, names, watchlist=None):
    """Admin: copy players from another user's roster into dst_user's own roster. New players are added; players
    dst_user already has get src's values (his row is kept in the player history first, and his TSI-at-22 / 17
    baselines stay), unless dst_user's import is newer. src's roster isn't changed. watchlist: also put all of them
    (added, updated and kept) on that watchlist of dst_user's (made if it doesn't exist yet).
    -> the plan_copy_players dict (+ 'watchlist': how many are on the list)."""
    plan = plan_copy_players(src_user, dst_user, names)
    todo = plan['add'] + plan['update']
    if todo:
        _copy_rows(src_user, dst_user, todo)
    wl = str(watchlist or '').strip()
    if wl:
        src, dst = load_user_db(src_user), load_user_db(dst_user)
        names_on = []
        for nm in todo + plan['skip']:
            r = src[src['Speler'].astype(str) == nm]
            mine = _match_row(dst, r.iloc[0]) if not r.empty else None
            if mine is not None:
                names_on.append(str(mine['Speler']))
        conn = get_db_connection()            # one connection for the whole list (was one per player)
        cur = conn.cursor()
        cur.execute('DELETE FROM watchlists WHERE LOWER(username)=LOWER(?) AND list_name=? AND player_name=?;',
                    (dst_user, wl, '__EMPTY__'))
        for pn in names_on:
            cur.execute('INSERT OR IGNORE INTO watchlists (username, list_name, player_name) VALUES (?,?,?);', (dst_user, wl, pn))
        if not names_on:
            cur.execute('INSERT OR IGNORE INTO watchlists (username, list_name, player_name) VALUES (?,?,?);', (dst_user, wl, '__EMPTY__'))
        conn.commit(); conn.close()
        _watchlists_cached.clear()
        plan['watchlist'] = len(names_on)
    return plan


def _copy_rows(src_user, dst_user, todo):
    """Write src_user's rows for these names into dst_user's roster (see copy_players_from_user)."""
    src, dst = load_user_db(src_user), load_user_db(dst_user)
    conn = get_db_connection()
    cur = conn.cursor()
    cols = [c[1] for c in cur.execute('PRAGMA table_info(skills_data);').fetchall() if c[1] != 'username']
    for nm in todo:
        r = src[src['Speler'].astype(str) == nm].iloc[0]
        vals = {c: (None if c not in r.index or pd.isna(r[c]) else (r[c].item() if hasattr(r[c], 'item') else r[c]))
                for c in cols}
        mine = _match_row(dst, r)
        if mine is not None:
            pid = int(float(mine.get('PlayerID') or 0)) if str(mine.get('PlayerID') or '').strip() not in ('', 'nan') else 0
            keep = archive_player_rows(cur, dst_user, pid, mine['Speler'], vals.get('Leeftijd'), vals.get('dag(en)'))
            for k in ('TSI_22', 'TSI_17'):
                if keep.get(k) and not vals.get(k):
                    vals[k] = keep[k]
            if pid:
                cur.execute('DELETE FROM skills_data WHERE LOWER(username)=LOWER(?) AND (PlayerID=? OR Speler=?);',
                            (dst_user, pid, str(mine['Speler'])))
            else:
                cur.execute('DELETE FROM skills_data WHERE LOWER(username)=LOWER(?) AND Speler=?;', (dst_user, str(mine['Speler'])))
        names_sql = ', '.join(f'"{c}"' for c in ['username'] + cols)
        cur.execute(f'INSERT INTO skills_data ({names_sql}) VALUES ({", ".join("?" * (len(cols) + 1))});',
                    (dst_user, *[vals[c] for c in cols]))
    conn.commit()
    conn.close()
    load_user_db.clear()


def set_form_stamina(username, values):
    """values {player name: (form, stamina)} -> saved in the user's own roster. -> how many players."""
    if not values:
        return 0
    conn = get_db_connection()
    cur = conn.cursor()
    n = 0
    for nm, (f, c) in values.items():
        cur.execute('UPDATE skills_data SET Vorm=?, Conditie=? WHERE LOWER(username)=LOWER(?) AND Speler=?;',
                    (round(float(f), 2), round(float(c), 2), username, str(nm)))
        n += 1 if (cur.rowcount or 0) > 0 else 0
    conn.commit()
    conn.close()
    load_user_db.clear()
    return n


def delete_players(username, player_names):
    """Removes several players from the user's OWN roster (never from the Reference database). -> how many."""
    names = [str(n) for n in (player_names or []) if str(n).strip()]
    if not names:
        return 0
    conn = get_db_connection()
    cur = conn.cursor()
    n = 0
    for nm in names:
        cur.execute('DELETE FROM skills_data WHERE LOWER(username) = LOWER(?) AND Speler = ?;', (username, nm))
        n += max(cur.rowcount or 0, 0)
    conn.commit()
    conn.close()
    load_user_db.clear()
    return n


def delete_my_roster(username):
    """Empties the user's OWN roster (the Reference database, watchlists and saved lineups stay). -> how many."""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute('DELETE FROM skills_data WHERE LOWER(username) = LOWER(?);', (username,))
    n = max(cur.rowcount or 0, 0)
    conn.commit()
    conn.close()
    load_user_db.clear()
    return n


def delete_player(username, player_name):
    """Permanently removes a single player from the user's roster."""
    try:
        conn = get_db_connection()
        conn.cursor().execute(
            'DELETE FROM skills_data WHERE LOWER(username) = LOWER(?) AND Speler = ?;',
            (username, player_name)
        )
        conn.commit()
        conn.close()
        load_user_db.clear()
        return True, f'✅ {player_name} removed from your roster.'
    except Exception as e:
        return False, f'Error deleting player: {e}'

# ==============================================================================
# 2. CSV HELPERS & SVG ENGINE
# ==============================================================================
def export_roster_to_excel(df_db):
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
        df_db.to_excel(writer, index=False, sheet_name='Roster')
    buffer.seek(0)
    return buffer

def build_pitch_overview_svg(pitch_layout, lineup_players, slot_pos_label, sector_ratings):
    W, H = 600, 900
    margin = 90
    row_y = [130, 340, 560, 780]
    row_sector_slots = [
        {'left': 'LA', 'center': 'CA', 'right': 'RA'},
        {'center': 'MID'},
        {'left': 'LD', 'center': 'CD', 'right': 'RD'},
        {},
    ]

    def _x_positions(n):
        if n <= 1: return [W / 2.0]
        step = (W - 2 * margin) / (n - 1)
        return [margin + i * step for i in range(n)]

    def _short_name(name):
        name = str(name or '?').strip()
        parts = name.replace("'", '').split()
        return parts[-1][:12] if parts else name[:12]

    svg_parts = [
        f'<div style="background:var(--tt-bg,#0E1117);padding:10px;border-radius:12px;">',
        f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" style="width:100%;max-width:820px;display:block;margin:0 auto;font-family:Arial,Helvetica,sans-serif;">',
        f'<rect x="20" y="20" width="{W-40}" height="{H-40}" rx="14" fill="#1C1C24" stroke="#3B3B4D" stroke-width="3"/>',
        f'<line x1="20" y1="{H/2}" x2="{W-20}" y2="{H/2}" stroke="#3B3B4D" stroke-width="2"/>',
        f'<circle cx="{W/2}" cy="{H/2}" r="70" fill="none" stroke="#3B3B4D" stroke-width="2"/>',
        f'<rect x="{W/2-90}" y="20" width="180" height="55" fill="none" stroke="#3B3B4D" stroke-width="2"/>',
        f'<rect x="{W/2-90}" y="{H-75}" width="180" height="55" fill="none" stroke="#3B3B4D" stroke-width="2"/>',
    ]

    def _badge(x, y, label, value):
        return (
            f'<g>'
            f'<rect x="{x-32}" y="{y-16}" width="64" height="32" rx="8" fill="#0E1117" stroke="#5B7A99" stroke-width="1.5" opacity="0.95"/>'
            f'<text x="{x}" y="{y-2}" text-anchor="middle" font-size="11" fill="#A9C1D9" font-weight="700">{label}</text>'
            f'<text x="{x}" y="{y+13}" text-anchor="middle" font-size="12" fill="#FAFAFA" font-weight="700">{value:.1f}</text>'
            f'</g>'
        )

    for row_idx, row_slots in enumerate(pitch_layout):
        n = len(row_slots)
        xs = _x_positions(n)
        y = row_y[row_idx] if row_idx < len(row_y) else row_y[-1]

        sector_map = row_sector_slots[row_idx] if row_idx < len(row_sector_slots) else {}
        if 'left' in sector_map: svg_parts.append(_badge(xs[0], y - 55, sector_map['left'], sector_ratings.get(sector_map['left'], 0.0)))
        if 'center' in sector_map:
            cx = xs[n // 2]
            svg_parts.append(_badge(cx, y - 55, sector_map['center'], sector_ratings.get(sector_map['center'], 0.0)))
        if 'right' in sector_map: svg_parts.append(_badge(xs[-1], y - 55, sector_map['right'], sector_ratings.get(sector_map['right'], 0.0)))

        for i, (slot_id, pos_label, allowed_roles) in enumerate(row_slots):
            x = xs[i]
            prow = lineup_players.get(slot_id)
            if prow:
                name = _short_name(prow.get('Speler'))
                svg_parts.append(f'<circle cx="{x}" cy="{y}" r="28" fill="#5B7A99" stroke="#0E1117" stroke-width="2.5"/>')
                svg_parts.append(f'<text x="{x}" y="{y+5}" text-anchor="middle" font-size="12" fill="#FAFAFA" font-weight="700">{prow.get("Positie", "UNK")}</text>')
                svg_parts.append(f'<text x="{x}" y="{y+48}" text-anchor="middle" font-size="13" fill="#FAFAFA" font-weight="700">{name}</text>')
            else:
                svg_parts.append(f'<circle cx="{x}" cy="{y}" r="28" fill="none" stroke="#3B3B4D" stroke-width="2" stroke-dasharray="4,4"/>')
                svg_parts.append(f'<text x="{x}" y="{y+5}" text-anchor="middle" font-size="10" fill="#7A7A87">empty</text>')

    svg_parts.append('</svg></div>')
    return ''.join(svg_parts)

def generate_score_predictor_htbbcode(scenario_results, nl, other, tactic_labels):
    rows_bbcode = ''
    for i, (res, (nl_tac_label, other_tac_label)) in enumerate(zip(scenario_results, tactic_labels)):
        delta = res['goals_nl'] - res['goals_o']
        delta_str = f"+{delta:.2f}" if delta >= 0 else f"{delta:.2f}"
        rows_bbcode += (
            f"[tr][td]{i+1}[/td][td]{nl_tac_label}[/td][td]{other_tac_label}[/td]"
            f"[td]{res['goals_nl']:.2f}[/td][td]{res['goals_o']:.2f}[/td][td][b]{delta_str}[/b][/td][/tr]"
        )
    header_block = (
        f"[b]Your Team:[/b] MID {nl['MID']:.1f} / RD {nl['RD']:.1f} / CD {nl['CD']:.1f} / LD {nl['LD']:.1f} / "
        f"RA {nl['RA']:.1f} / CA {nl['CA']:.1f} / LA {nl['LA']:.1f}[br]"
        f"[b]Opponent:[/b] MID {other['MID']:.1f} / RD {other['RD']:.1f} / CD {other['CD']:.1f} / LD {other['LD']:.1f} / "
        f"RA {other['RA']:.1f} / CA {other['CA']:.1f} / LA {other['LA']:.1f}[br][br]"
    )
    return f"{header_block}[table][tr][th]Scenario[/th][th]Your Tactic[/th][th]Opp. Tactic[/th][th]Your Goals[/th][th]Opp. Goals[/th][th]Δ[/th][/tr]{rows_bbcode}[/table]"

def generate_full_roster_html_bbcode(df_db):
    rows_bbcode = ''
    for _, r in df_db.dropna(subset=['Speler']).iterrows():
        rows_bbcode += (
            f"[tr][td]{r.get('PlayerID', '')}[/td][td][b]{r.get('Speler', '')}[/b][/td][td]{r.get('Positie', '')}[/td]"
            f"[td]{r.get('Leeftijd', '')}[/td][td]{r.get('Ervaring', 4.0)}[/td][td]{r.get('Specialiteit', '')}[/td]"
            f"[td]{r.get('HTMS', '')}[/td][td]{r.get('HTMS28', '')}[/td][td]{r.get('GK', 1.0)}[/td][td]{r.get('DE', 5.0)}[/td]"
            f"[td]{r.get('PM', 5.0)}[/td][td]{r.get('WI', 5.0)}[/td][td]{r.get('Pas', 4.0)}[/td][td]{r.get('SC', 5.0)}[/td]"
            f"[td]{r.get('SH', 1.0)}[/td][/tr]"
        )
    return f"[table][tr][th]PlayerID[/th][th]Speler[/th][th]Positie[/th][th]Leeftijd[/th][th]XP[/th][th]Specialiteit[/th][th]HTMS[/th][th]HTMS28[/th][th]GK[/th][th]DE[/th][th]PM[/th][th]WI[/th][th]PAS[/th][th]SC[/th][th]SH[/th][/tr]{rows_bbcode}[/table]"

def generate_app_csv_template():
    valid_positions = list(RICHTSKILLS_DEFAULT.keys())
    sample_data = [{
        'Nationality': 'Netherlands', 'Name': 'Jan Jansen', 'PlayerID': 485123456, 'Specialty': 'Quick', 'Injuries': 0, 'Transfer-listed': '', 'Age': 20, 'Days': 15, 'TSI': 15000, 'Experience': 4, 'Leadership': 5, 'Form': 6.0, 'Stamina': 6.0, 'Matches for the national team': 0, 'Matches for the national U21 team': 0, 'National team player!': 0, 'Positie': 'NFW', 'Wage': 2100, 'Positie_Valid_Options (reference only, leave blank on your rows)': ' / '.join(valid_positions)
    }]
    sample_data.extend([{key: '' for key in sample_data[0].keys()}] * 28)
    return pd.DataFrame(sample_data).to_csv(index=False).encode('utf-8')

def generate_hattrick_csv_template():
    sample_data = [{
        'Nationality': 'Netherlands', 'Name': 'Jan Jansen', 'PlayerID': 485123456, 'Specialty': 'Quick', 'Injuries': 0, 'Transfer-listed': '', 'Age': 20, 'Days': 15, 'TSI': 15000, 'Experience': 4, 'Leadership': 5, 'Form': 6.0, 'Stamina': 6.0, 'Matches for the national team': 0, 'Matches for the national U21 team': 0, 'National team player!': 0
    }]
    sample_data.extend([{key: '' for key in sample_data[0].keys()}] * 28)
    return pd.DataFrame(sample_data).to_csv(index=False).encode('utf-8')

def generate_htp_csv_template():
    htp_cols = [
        'PlayerID', 'FirstName', 'NickName', 'LastName', 'Age', 'AgeDays', 'TSI', 'Salary', 'SalaryAbroad', 
        'InjuryLevel', 'Cards', 'TransferListed', 'OwningUserID', 'OwningTeamID', 'IsAbroad', 'NativeLeagueID', 
        'OwningLeagueID', 'OwningLeagueName', 'IsNationalTeam', 'WasNationalTeam', 'Agreeability', 'Aggressiveness', 
        'Honesty', 'Loyalty', 'Experience', 'Leadership', 'Specialty', 'SpecialtyName', 'PlayerForm', 'StaminaSkill', 
        'KeeperSkill', 'PlaymakerSkill', 'ScorerSkill', 'PassingSkill', 'WingerSkill', 'DefenderSkill', 'SetPiecesSkill', 
        'EtalonID', 'EtalonName', 'Potential', 'DiffTraining', 'TrainingType', 'StaminaTrainingPart', 'TrainingName', 
        'TrainingType_Last', 'StaminaTrainingPart_Last', 'TrainingLevel', 'NewTrainingLevel', 'TrainingLevel_Last', 
        'TrainerSkill', 'TeamTrainerSkill', 'TeamTrainerLeadership', 'AssistantTrainerLevels', 'FormCoachLevels', 
        'MedicLevels', 'MatchID', 'PositionCode', 'PlayerCategoryID', 'PlayerCategoryName', 'MatchTime', 'Rating', 
        'RatingEndOfGame', 'Updated', 'UpdatedSkills', 'OwnerNotes', 'LastScoutNote'
    ]
    return pd.DataFrame(columns=htp_cols).to_csv(index=False, sep=';').encode('utf-8')

# Hattrick league IDs of the native country, for an HTP export (NativeLeagueID). Only those we are sure of; the rest
# come from the file itself (a player playing at home: his native league is the league of his club).
NATIVE_LEAGUES = {14: 'Netherlands'}


def htp_nationality(df):
    """HTP export: nationality per row from NativeLeagueID (None for a file without it). The league names come from
    the players in the file who play at home (NativeLeagueID = OwningLeagueID -> OwningLeagueName), else from
    NATIVE_LEAGUES; an unknown league gives None (the import's default, Netherlands, then applies)."""
    cols = {str(c).strip(): c for c in df.columns}
    if 'NativeLeagueID' not in cols:
        return None
    nat_id = pd.to_numeric(df[cols['NativeLeagueID']], errors='coerce')
    names = dict(NATIVE_LEAGUES)
    if 'OwningLeagueID' in cols and 'OwningLeagueName' in cols:
        own_id = pd.to_numeric(df[cols['OwningLeagueID']], errors='coerce')
        for i, o, n in zip(nat_id, own_id, df[cols['OwningLeagueName']]):
            if pd.notna(i) and i == o and isinstance(n, str) and n.strip() and int(i) not in names:
                names[int(i)] = normalize_nationality(n.strip())
    return pd.Series([names.get(int(i)) if pd.notna(i) else None for i in nat_id], index=df.index, dtype=object)


def find_col_alias(df, aliases, default=np.nan):
    df_cols_lower = {str(c).strip().lower(): c for c in df.columns}
    found_cols = [df[df_cols_lower[a.strip().lower()]] for a in aliases if a.strip().lower() in df_cols_lower]
    if not found_cols: return pd.Series([default] * len(df))
    res = found_cols[0]
    # (pandas 2.2+: opt in to the future fillna behaviour, so no 'Downcasting object dtype arrays' warning)
    try:
        ctx = pd.option_context('future.no_silent_downcasting', True)
    except (KeyError, pd.errors.OptionError):
        import contextlib
        ctx = contextlib.nullcontext()
    with ctx:
        for col in found_cols[1:]:
            res = res.fillna(col)
        res = res.fillna(default)
    return res.infer_objects()

def clean_num_series(series):
    def clean_val(v):
        if pd.isna(v): return np.nan
        s = str(v).replace('€', '').replace('$', '').replace('\xa0', '').replace(' ', '').strip()
        if not s: return np.nan
        has_comma, has_dot = ',' in s, '.' in s
        if has_comma and has_dot:
            if s.rfind(',') > s.rfind('.'): s = s.replace('.', '').replace(',', '.')
            else: s = s.replace(',', '')
        elif has_comma:
            parts = s.split(',')
            if len(parts) == 2 and len(parts[1]) == 3 and not parts[1].startswith('0'): s = s.replace(',', '')
            else: s = s.replace(',', '.')
        return pd.to_numeric(s, errors='coerce')
    return series.apply(clean_val)

_NAME_ALIASES_LOWER = {'name', 'speler', 'naam', 'player name', 'player_name', 'firstname', 'lastname'}
def read_uploaded_csv(uploaded_file):
    import io as _io

    # Read raw bytes and decode
    uploaded_file.seek(0)
    raw_bytes = uploaded_file.read()
    for enc in ('utf-8-sig', 'latin1', 'utf-8'):
        try:
            raw = raw_bytes.decode(enc, errors='ignore')
            break
        except Exception:
            continue

    lines = raw.replace('\r\n', '\n').replace('\r', '\n').strip().split('\n')
    if not lines:
        uploaded_file.seek(0)
        return pd.read_csv(uploaded_file)

    # Detect separator from header
    header = lines[0]
    sep = ','
    for s in [',', ';', '\t']:
        if header.count(s) > header.count(sep if s != sep else ';'):
            sep = s

    n_cols = len(header.split(sep))

    # Fix lines with extra separator caused by commas in country names
    # e.g. "Hong Kong, China,PlayerName,..." → merge first two fields
    fixed = [header]
    for line in lines[1:]:
        if not line.strip():
            continue
        parts = line.split(sep)
        if len(parts) == n_cols + 1 and not parts[-1].strip():
            # One extra, empty field at the end (trailing separator): drop it
            fixed.append(sep.join(parts[:-1]))
        elif len(parts) == n_cols + 1:
            # One extra field — merge first two (nationality has comma)
            merged = parts[0].strip() + ', ' + parts[1].strip()
            fixed.append(sep.join([merged] + parts[2:]))
        elif len(parts) >= n_cols - 1:
            # Accept rows with up to 1 fewer column (trailing empty column omitted)
            fixed.append(line)
        # else: skip truly malformed lines

    fixed_str = '\n'.join(fixed)

    try:
        # index_col=False: never use the first column as the row index (rows with one field more than the
        # header made pandas do that, and the duplicate countries then broke the import:
        # "cannot reindex on an axis with duplicate labels")
        df = pd.read_csv(_io.StringIO(fixed_str), sep=sep, engine='python',
                         on_bad_lines='skip', dtype=str, index_col=False)
        # Drop trailing $ column if present
        if len(df.columns) and str(df.columns[-1]).strip() in ('$', ''):
            df = df.iloc[:, :-1]
        if df.shape[1] > 1:
            return df
    except Exception:
        pass

    # Fallback: try original file with various separators
    for s in [',', ';', '\t']:
        uploaded_file.seek(0)
        try:
            df = pd.read_csv(uploaded_file, sep=s, on_bad_lines='skip',
                             engine='python', encoding='latin1')
            if df.shape[1] > 1:
                return df
        except Exception:
            pass

    uploaded_file.seek(0)
    return pd.read_csv(uploaded_file, on_bad_lines='skip', engine='python',
                       encoding='latin1')

def safe_int(val, default=0): return int(float(val)) if not pd.isna(val) and str(val).strip() not in ('', 'nan', 'NaN', 'None') else default
def safe_float(val, default=0.0): return float(val) if not pd.isna(val) and str(val).strip() not in ('', 'nan', 'NaN', 'None') else default

def _parse_match_dates(series):
    """Match dates as 'YYYY-MM-DD' (Hattrick CSV: 13-10-2026, HTP: 2026-10-17 20:00:00), None if unreadable."""
    out = []
    for v in series.to_numpy():
        s = '' if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()
        if not s or s.lower() == 'nan':
            out.append(None)
            continue
        iso = len(s) >= 4 and s[:4].isdigit()          # year first: don't read it day-first
        d = pd.to_datetime(s, errors='coerce', dayfirst=not iso)
        out.append(None if pd.isna(d) else d.strftime('%Y-%m-%d'))
    return out


def _htp_updated(v):
    """HTP's 'Updated' ('23-8-2026 04:33', day-month-year, Dutch time) -> ISO text with time zone, else None."""
    import datetime as _dt
    try:
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return None
        txt = str(v).strip()
        for fmt in ('%d-%m-%Y %H:%M', '%d-%m-%Y %H:%M:%S', '%d-%m-%Y'):
            try:
                m = _dt.datetime.strptime(txt, fmt)
                break
            except ValueError:
                m = None
        if m is None:
            return None
        try:
            from zoneinfo import ZoneInfo
            m = m.replace(tzinfo=ZoneInfo('Europe/Amsterdam'))
        except Exception:
            pass
        return m.isoformat()
    except Exception:
        return None


def import_nt_players_csv(csv_df, username):
    # one row per line, each column once (an .xlsx or an odd CSV can bring a non-unique index / repeated columns)
    df = csv_df.loc[:, ~pd.Index(csv_df.columns).duplicated()].reset_index(drop=True).copy()
    if 'FirstName' in df.columns and 'LastName' in df.columns:
        df['__Name__'] = df['FirstName'].astype(str).replace('nan', '').str.strip() + ' ' + df['LastName'].astype(str).replace('nan', '').str.strip()
    else:
        df['__Name__'] = find_col_alias(df, ['Name', 'Speler', 'Naam', 'Player Name', 'Player_Name'])
        
    df = df.dropna(subset=['__Name__'])
    df = df[df['__Name__'].astype(str).str.strip() != '']
    df = df[df['__Name__'].astype(str).str.strip().str.lower() != 'nan']
    if df.empty: return pd.DataFrame()
    
    out = pd.DataFrame()
    out['username'] = [username] * len(df)
    out['PlayerID'] = clean_num_series(find_col_alias(df, ['PlayerID', 'Player ID', 'SpelerID', 'Speler ID', 'ID'], 0)).fillna(0).astype('int64')
    out['Speler'] = df['__Name__'].astype(str).str.strip()
    _pos_raw = find_col_alias(df, ['Category', 'Categorie', 'Positie', 'Position', 'POS', 'PositionCode', 'PlayerCategoryName'], '').astype(str).str.strip()
    # Hattrick's own category ('Central Defender', 'Winger') wins over a last-match position code: an HTP file has both
    # (PositionCode = where he played his last match, PlayerCategoryName = his category) and the code came first, so a
    # friendly as a wing back made a central defender SHWB (Nov 22 2026). A category name the app doesn't know, or
    # Extra / Not assigned: the last-match code stays (and the 'Check positions' pop-up asks about Extra / Not assigned).
    _cat = find_col_alias(df, ['Category', 'Categorie', 'PlayerCategoryName'], '').astype(str).str.strip().replace('nan', '')
    _has_cat = _cat.map(lambda c: bool(c)).to_numpy()
    _real_cat = _cat.map(lambda c: CATEGORY_TO_POSITION.get(c) not in (None, '', 'Not Assigned')).to_numpy()
    def _to_pos(c):
        return CATEGORY_TO_POSITION.get(c, normalize_position(c) if normalize_position(c) in tuple(RICHTSKILLS_DEFAULT.keys()) else '')
    # (the import page then picks the exact role within the category from his skills and specialty: SHWB / NWB within
    # 'Wing back', PNF / DFW within 'Forward'; a last match in another line doesn't change the category)
    _pos_raw = pd.Series(np.where(_has_cat & _real_cat, _cat, _pos_raw), index=_pos_raw.index)
    out['Positie'] = _pos_raw.map(_to_pos)
    # Only a general group ('Forward', 'Inner Midfielder', 'WB'): the import page refines it (PNF / DFW / PDIM / SHWB)
    out['_pos_general'] = _pos_raw.map(lambda c: c in CATEGORY_TO_POSITION).to_numpy()
    out['_pos_file'] = np.where(_has_cat, _cat, _pos_raw.replace('nan', ''))    # Hattrick's category as written (the check)
    out['Leeftijd'] = clean_num_series(find_col_alias(df, ['Age', 'Leeftijd'], 20)).fillna(20).astype(int)
    out['dag(en)'] = clean_num_series(find_col_alias(df, ['Days', 'dag(en)', 'Dagen', 'Day', 'AgeDays'], 0)).fillna(0).astype(int)
    out['Specialiteit'] = find_col_alias(df, ['Specialty', 'Speciality', 'Specialiteit', 'Spec', 'Spec.', 'Specialism', 'Specialisme', 'SpecialtyName', 'SpecialityName'], 'None').apply(clean_spec)
    out['Vorm'] = clean_num_series(find_col_alias(df, ['Form', 'Vorm', 'Current Form', 'PlayerForm'], 6.0)).fillna(6.0)
    out['Conditie'] = clean_num_series(find_col_alias(df, ['Stamina', 'Conditie', 'Fysiek', 'StaminaSkill'], 6.0)).fillna(6.0)
    out['Ervaring'] = clean_num_series(find_col_alias(df, ['Experience', 'Ervaring', 'Exp', 'XP', 'Ervaring (XP)'], 4.0)).fillna(4.0)
    out['TSI'] = clean_num_series(find_col_alias(df, ['TSI', 'TSI Value'], 1000)).fillna(1000)
    
    # Wage as in the file. The currency is chosen on the import page (default euro); no guessing
    # from the size of the number (a real €90,000 wage used to be divided by 10).
    out['Loon'] = clean_num_series(find_col_alias(df, ['Salary', 'Loon', 'Wage', 'Weekly Wage', 'WAGE'], 1000)).fillna(1000)

    out['Leiderschap'] = clean_num_series(find_col_alias(df, ['Leadership', 'Leiderschap', 'LS'], 5.0)).fillna(5.0)
    # Nationality. An HTP export has no nationality column: its OwningLeagueName is the league of the player's CLUB
    # (Dawlat Qatar, Northern Ireland… for a Dutchman abroad), so it comes from NativeLeagueID instead.
    _nat = find_col_alias(df, ['Nationality', 'Nationaliteit', 'Country']).reset_index(drop=True)
    _htp_nat = htp_nationality(df)
    if _htp_nat is not None:
        _nat = _nat.fillna(_htp_nat.reset_index(drop=True))
    # one name per country ('Estland' / 'Eesti' -> 'Estonia'), whatever language the file was made in
    out['Nationality'] = _nat.fillna('Netherlands').astype(str).map(normalize_nationality).values
    out['Injuries'] = clean_num_series(find_col_alias(df, ['Injuries', 'Blessure', 'InjuryLevel'], 0.0)).fillna(0.0)

    # Playing abroad (HTP: IsAbroad). Empty when the file doesn't say; then the import keeps
    # the flag the player already has.
    def _yes_no(v):
        s = str(v).strip().lower()
        if s in ('1', '1.0', 'true', 'yes', 'ja', 'x', 'y', 'j'):
            return 1
        if s in ('0', '0.0', 'false', 'no', 'nee', 'n'):
            return 0
        return np.nan
    out['Foreign'] = find_col_alias(df, ['IsAbroad', 'Foreign', 'Abroad', 'Buitenland', 'Playing abroad'], np.nan).apply(_yes_no)
    out['Transfer-listed'] = find_col_alias(df, ['Transfer-listed', 'Transferlijst', 'TransferListed'], '').astype(str).replace('nan', '')

    # Last match: Hattrick CSV "Last match position / rating / date", HTP "PositionCode / Rating / MatchTime".
    # Only for the import preview (position check); not written to the database.
    lm_text = find_col_alias(df, ['Last match position'], '').astype(str).to_numpy()
    lm_code = find_col_alias(df, ['PositionCode'], '').astype(str).to_numpy()
    out['_lm_slot'] = [match_slot(t) or match_slot(c) for t, c in zip(lm_text, lm_code)]
    out['_lm_rating'] = [None if pd.isna(v) else float(v) for v in
                         clean_num_series(find_col_alias(df, ['Last match rating', 'Rating'], np.nan)).to_numpy()]
    out['_lm_date'] = _parse_match_dates(find_col_alias(df, ['Last match date', 'MatchTime'], np.nan))
    # HTP: 'Updated' = when HTP last read this player from Hattrick ('23-8-2026 04:33', Dutch time). His age, days and
    # TSI in the file are from that moment, whatever the file is called (the birthday check counts from it).
    out['_asof_row'] = [_htp_updated(v) for v in find_col_alias(df, ['Updated'], np.nan).to_numpy()]
    out['HTMS'] = clean_num_series(find_col_alias(df, ['HTMS', 'HTMS Ability'], np.nan))
    out['HTMS28'] = clean_num_series(find_col_alias(df, ['HTMS28', 'HTMS Potential'], np.nan))

    out['GK'] = clean_num_series(find_col_alias(df, ['GK', 'Keeper', 'KeeperSkill'], 1.0)).fillna(1.0)
    out['DE'] = clean_num_series(find_col_alias(df, ['DE', 'Defending', 'DEF', 'DefenderSkill'], 5.0)).fillna(5.0)
    out['PM'] = clean_num_series(find_col_alias(df, ['PM', 'Playmaking', 'PlaymakerSkill'], 5.0)).fillna(5.0)
    out['WI'] = clean_num_series(find_col_alias(df, ['WI', 'Winger', 'WNG', 'WingerSkill'], 5.0)).fillna(5.0)
    out['Pas'] = clean_num_series(find_col_alias(df, ['Pas', 'Passing', 'PAS', 'PassingSkill'], 4.0)).fillna(4.0)
    out['SC'] = clean_num_series(find_col_alias(df, ['SC', 'Scoring', 'ScorerSkill'], 5.0)).fillna(5.0)
    out['SH'] = clean_num_series(find_col_alias(df, ['SH', 'Set Pieces', 'SP', 'SetPiecesSkill'], 1.0)).fillna(1.0)

    # Track which fields the file actually supplied (vs. placeholder defaults
    # filled in above), so the import preview can flag them and the
    # auto-calculate button knows what it may overwrite.
    def _given(aliases):
        return clean_num_series(find_col_alias(df, aliases, np.nan)).notna().to_numpy()
    tsi_given = _given(['TSI', 'TSI Value'])
    wage_given = _given(['Salary', 'Loon', 'Wage', 'Weekly Wage', 'WAGE'])
    htms_given = _given(['HTMS', 'HTMS Ability'])
    skills_given = np.zeros(len(out), dtype=bool)
    for grp in (['GK', 'Keeper', 'KeeperSkill'], ['DE', 'Defending', 'DEF', 'DefenderSkill'],
                ['PM', 'Playmaking', 'PlaymakerSkill'], ['WI', 'Winger', 'WNG', 'WingerSkill'],
                ['Pas', 'Passing', 'PAS', 'PassingSkill'], ['SC', 'Scoring', 'ScorerSkill'],
                ['SH', 'Set Pieces', 'SP', 'SetPiecesSkill']):
        skills_given |= _given(grp)
    pos_given = np.array([str(p).strip() in RICHTSKILLS_DEFAULT for p in out['Positie'].tolist()])
    missing = []
    for i in range(len(out)):
        m = [name for name, ok in (('Positie', pos_given[i]), ('TSI', tsi_given[i]), ('Loon', wage_given[i]),
                                   ('skills', skills_given[i]), ('HTMS', htms_given[i])) if not ok]
        missing.append(','.join(m))
    out['_missing'] = missing

    blank_pos = out['Positie'].astype(str).str.strip() == ''
    if blank_pos.any():
        out.loc[blank_pos, 'Positie'] = out.loc[blank_pos].apply(
            lambda r: infer_position_from_skills(r['GK'], r['DE'], r['PM'], r['WI'], r['Pas'], r['SC'], r.get('Specialiteit'), sh=r.get('SH')), axis=1)

    def fill_htms_estimates(row):
        htms = row.get('HTMS', np.nan)
        htms28 = row.get('HTMS28', np.nan)
        needs_htms = pd.isna(htms) or htms <= 0
        needs_htms28 = pd.isna(htms28) or htms28 <= 0
        
        if needs_htms or needs_htms28:
            has_real_skills = (
                row.get('GK', 1.0) > 1.0 or row.get('DE', 5.0) > 5.0 or 
                row.get('PM', 5.0) > 5.0 or row.get('WI', 5.0) > 5.0 or 
                row.get('SC', 5.0) > 5.0
            )
            if has_real_skills:
                calc_htms = calculate_htms_ability(
                    row.get('GK',1.0), row.get('DE',5.0), row.get('PM',5.0), 
                    row.get('WI',5.0), row.get('Pas',4.0), row.get('SC',5.0), row.get('SH',1.0)
                )
                if needs_htms: row['HTMS'] = calc_htms
                if needs_htms28: row['HTMS28'] = calculate_htms_potential(row.get('Leeftijd', 20), row.get('dag(en)', 0), calc_htms)
            else:
                est_h, est_h28, _ = estimate_htms_from_profile(
                    age=row.get('Leeftijd', 20), days=row.get('dag(en)', 0), 
                    tsi=row.get('TSI', 1000), wage=row.get('Loon', 1000),
                    form=row.get('Vorm', 6.0), cond=row.get('Conditie', 6.0), 
                    spec=row.get('Specialiteit', 'None'), pos_code=row.get('Positie', 'NFW')
                )
                if needs_htms: row['HTMS'] = est_h
                if needs_htms28: row['HTMS28'] = est_h28
        return row

    # Clean numbers: skills and form/stamina to 3 decimals (files can carry long sublevels).
    for _c in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH'):
        if _c in out.columns:
            out[_c] = pd.to_numeric(out[_c], errors='coerce').round(3)
    for _c, _mx in (('Vorm', 8.0), ('Conditie', 9.4)):     # Hattrick's maxima (stamina: Schum)
        if _c in out.columns:
            out[_c] = pd.to_numeric(out[_c], errors='coerce').clip(upper=_mx).round(3)
    result = out.apply(fill_htms_estimates, axis=1)
    # Which fields the file really contains (so updates of existing players only overwrite those).
    _lower = {str(c).strip().lower() for c in df.columns}
    def _has(aliases):
        return any(a.strip().lower() in _lower for a in aliases)
    _present_map = {
        'Positie': ['Category', 'Categorie', 'Positie', 'Position', 'POS', 'PositionCode', 'PlayerCategoryName'],
        'Leeftijd': ['Age', 'Leeftijd'], 'dag(en)': ['Days', 'dag(en)', 'Dagen', 'Day', 'AgeDays'],
        'Specialiteit': ['Specialty', 'Speciality', 'Specialiteit', 'Spec', 'Spec.', 'Specialism', 'Specialisme', 'SpecialtyName', 'SpecialityName'],
        'Vorm': ['Form', 'Vorm', 'Current Form', 'PlayerForm'], 'Conditie': ['Stamina', 'Conditie', 'Fysiek', 'StaminaSkill'],
        'Ervaring': ['Experience', 'Ervaring', 'Exp', 'XP', 'Ervaring (XP)'], 'TSI': ['TSI', 'TSI Value'],
        'Loon': ['Salary', 'Loon', 'Wage', 'Weekly Wage', 'WAGE'], 'Leiderschap': ['Leadership', 'Leiderschap', 'LS'],
        'Nationality': ['Nationality', 'Nationaliteit', 'Country', 'NativeLeagueID'],
        'Injuries': ['Injuries', 'Blessure', 'InjuryLevel'], 'Transfer-listed': ['Transfer-listed', 'Transferlijst', 'TransferListed'],
        'HTMS': ['HTMS', 'HTMS Ability'], 'HTMS28': ['HTMS28', 'HTMS Potential'],
        'Foreign': ['IsAbroad', 'Foreign', 'Abroad', 'Buitenland', 'Playing abroad'],
        'skills': ['GK', 'Keeper', 'KeeperSkill', 'DE', 'Defending', 'DEF', 'DefenderSkill', 'PM', 'Playmaking',
                   'PlaymakerSkill', 'WI', 'Winger', 'WNG', 'WingerSkill', 'Pas', 'Passing', 'PAS', 'PassingSkill',
                   'SC', 'Scoring', 'ScorerSkill', 'SH', 'Set Pieces', 'SP', 'SetPiecesSkill'],
    }
    result.attrs['present'] = sorted(k for k, al in _present_map.items() if _has(al))
    return result

# ==============================================================================
# 3. REFERENCE PLAYER DATABASE
# ==============================================================================
REFERENCE_PLAYER_COLS = ['PlayerID', 'Speler', 'Nationality', 'Positie', 'Specialiteit', 'Leeftijd', 'dag(en)', 'TSI', 'Loon', 'HTMS', 'HTMS28', 'GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH']

REFERENCE_DEFAULT_SKILLS = {'GK': 1.0, 'DE': 5.0, 'PM': 5.0, 'WI': 5.0, 'Pas': 4.0, 'SC': 5.0, 'SH': 1.0}


def build_reference_rows_from_roster_df(df):
    """Reference rows from roster/import rows. Rows that are not real data are left out: missing skills,
    TSI or wage, or skills that are exactly the import defaults (GK1 DE5 PM5 WI5 Pas4 SC5 SH1)."""
    if df is None or df.empty: return pd.DataFrame(columns=REFERENCE_PLAYER_COLS)
    out = pd.DataFrame()
    for col in REFERENCE_PLAYER_COLS:
        out[col] = df[col] if col in df.columns else np.nan
    sk_raw = pd.DataFrame({sk: clean_num_series(out[sk]) for sk in REFERENCE_DEFAULT_SKILLS})
    missing = sk_raw[['DE', 'PM', 'WI', 'Pas', 'SC']].isna().any(axis=1)
    is_default = pd.Series(True, index=out.index)
    for sk, v in REFERENCE_DEFAULT_SKILLS.items():
        is_default &= sk_raw[sk].round(3).eq(v)
    tsi_raw, wage_raw = clean_num_series(out['TSI']), clean_num_series(out['Loon'])
    no_numbers = tsi_raw.isna() | wage_raw.isna() | ((tsi_raw == 1000) & (wage_raw == 1000)) | (wage_raw == 1000)
    out = out[~(missing | is_default | no_numbers)].copy()
    if out.empty: return pd.DataFrame(columns=REFERENCE_PLAYER_COLS)
    out['PlayerID'] = clean_num_series(out['PlayerID']).fillna(0).astype('int64')
    out['Speler'] = out['Speler'].fillna('Unknown').astype(str)
    out['Nationality'] = out['Nationality'].fillna('Netherlands').astype(str)
    out['Positie'] = out['Positie'].fillna('').astype(str)
    out['Specialiteit'] = out['Specialiteit'].fillna('None').astype(str)
    out['Leeftijd'] = clean_num_series(out['Leeftijd']).fillna(20).astype(int)
    out['dag(en)'] = clean_num_series(out['dag(en)']).fillna(0).astype(int)
    for sk, default in [('GK', 1.0), ('DE', 5.0), ('PM', 5.0), ('WI', 5.0), ('Pas', 4.0), ('SC', 5.0), ('SH', 1.0)]:
        out[sk] = clean_num_series(out[sk]).fillna(default)
    out['Positie'] = out.apply(lambda r: r['Positie'] if r['Positie'] in RICHTSKILLS_DEFAULT else infer_position_from_skills(r['GK'], r['DE'], r['PM'], r['WI'], r['Pas'], r['SC'], r['Specialiteit'], sh=r['SH']), axis=1)
    # A 'SHWB' without set pieces is a normal wing back (the bulk import stored 163 of them).
    out.loc[(out['Positie'] == 'SHWB') & (out['SH'] < 8.0), 'Positie'] = 'NWB'
    out['TSI'] = clean_num_series(out['TSI']).fillna(1000)
    out['Loon'] = clean_num_series(out['Loon']).fillna(1000)
    computed_htms = out.apply(lambda r: calculate_htms_ability(r['GK'], r['DE'], r['PM'], r['WI'], r['Pas'], r['SC'], r['SH']), axis=1)
    out['HTMS'] = clean_num_series(out['HTMS']).where(lambda s: s.notna() & (s > 0), computed_htms)
    computed_htms28 = out.apply(lambda r: calculate_htms_potential(r['Leeftijd'], r['dag(en)'], r['HTMS']), axis=1)
    out['HTMS28'] = clean_num_series(out['HTMS28']).where(lambda s: s.notna() & (s > 0), computed_htms28)
    return out[out['Positie'].isin(RICHTSKILLS_DEFAULT.keys())].reset_index(drop=True)

def add_players_to_reference_db(df, source='import', added_by='admin'):
    ref_rows = build_reference_rows_from_roster_df(df)
    if ref_rows.empty: return 0
    conn = get_db_connection()
    cursor = conn.cursor()
    existing = set(cursor.execute('SELECT PlayerID, Leeftijd, "dag(en)" FROM reference_players WHERE PlayerID != 0;').fetchall())
    added_date = pd.Timestamp.now('UTC').isoformat()
    vals = []
    for _, r in ref_rows.iterrows():
        key = (int(r['PlayerID']), int(r['Leeftijd']), int(r['dag(en)']))
        if r['PlayerID'] != 0 and key in existing: continue
        vals.append((int(r['PlayerID']), r['Speler'], r['Nationality'], r['Positie'], r['Specialiteit'], int(r['Leeftijd']),
                     int(r['dag(en)']), float(r['TSI']), float(r['Loon']), float(r['HTMS']), float(r['HTMS28']),
                     float(r['GK']), float(r['DE']), float(r['PM']), float(r['WI']), float(r['Pas']), float(r['SC']),
                     float(r['SH']), source, added_by, added_date))
        existing.add(key)
    # many rows per statement: on Turso every statement is a network round trip (one per player made a big
    # import slow, Nov 2026); at most ~900 values per statement (older SQLite allows 999)
    one = '(' + ', '.join('?' * 21) + ')'
    for k in range(0, len(vals), 42):
        part = vals[k:k + 42]
        cursor.execute(
            'INSERT INTO reference_players (PlayerID, Speler, Nationality, Positie, Specialiteit, Leeftijd, "dag(en)", TSI, Loon, HTMS, HTMS28, GK, DE, PM, WI, Pas, SC, SH, source, added_by, added_date) '
            f'VALUES {", ".join([one] * len(part))};', [v for row in part for v in row])
    inserted = len(vals)
    conn.commit(); conn.close()
    get_reference_players_df.clear()
    return inserted

def sync_player_to_reference_db(player_row, username, source='manual_update'):
    """Upserts ONE player's current skills into the Reference DB, matched on
    PlayerID (+ Age/Days), falling back to Speler name (+ Age/Days) when there
    is no PlayerID. Unlike add_players_to_reference_db (import-time, insert-only,
    skips anything that already exists), this UPDATES a matching row in place —
    it's meant to be called after skills are corrected/solved in the Estimator
    or Auto-Solver, so the Reference DB stops sitting on stale import-time
    guesses once you know a player's real numbers.
    Returns 'updated', 'inserted', or 'skipped' (row didn't parse to a valid position).
    """
    ref_rows = build_reference_rows_from_roster_df(pd.DataFrame([player_row]))
    if ref_rows.empty:
        return 'skipped'
    r = ref_rows.iloc[0]
    pid = int(r['PlayerID'])
    age, days = int(r['Leeftijd']), int(r['dag(en)'])
    added_date = pd.Timestamp.now('UTC').isoformat()

    conn = get_db_connection()
    cursor = conn.cursor()
    match = None
    if pid:
        match = cursor.execute(
            'SELECT id FROM reference_players WHERE PlayerID=? AND Leeftijd=? AND "dag(en)"=?;',
            (pid, age, days)).fetchone()
    if match is None:
        match = cursor.execute(
            'SELECT id FROM reference_players WHERE PlayerID=0 AND Speler=? AND Leeftijd=? AND "dag(en)"=?;',
            (str(r['Speler']), age, days)).fetchone()

    if match is not None:
        cursor.execute(
            'UPDATE reference_players SET Speler=?, Nationality=?, Positie=?, Specialiteit=?, TSI=?, Loon=?, '
            'HTMS=?, HTMS28=?, GK=?, DE=?, PM=?, WI=?, Pas=?, SC=?, SH=?, source=?, added_by=?, added_date=? '
            'WHERE id=?;',
            (r['Speler'], r['Nationality'], r['Positie'], r['Specialiteit'], float(r['TSI']), float(r['Loon']),
             float(r['HTMS']), float(r['HTMS28']), float(r['GK']), float(r['DE']), float(r['PM']), float(r['WI']),
             float(r['Pas']), float(r['SC']), float(r['SH']), source, username, added_date, match[0])
        )
        result = 'updated'
    else:
        cursor.execute(
            'INSERT INTO reference_players (PlayerID, Speler, Nationality, Positie, Specialiteit, Leeftijd, "dag(en)", TSI, Loon, HTMS, HTMS28, GK, DE, PM, WI, Pas, SC, SH, source, added_by, added_date) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);',
            (pid, r['Speler'], r['Nationality'], r['Positie'], r['Specialiteit'], age, days,
             float(r['TSI']), float(r['Loon']), float(r['HTMS']), float(r['HTMS28']), float(r['GK']), float(r['DE']),
             float(r['PM']), float(r['WI']), float(r['Pas']), float(r['SC']), float(r['SH']), source, username, added_date)
        )
        result = 'inserted'

    conn.commit(); conn.close()
    get_reference_players_df.clear()
    return result

@cache_data(ttl=60)   # another app copy (local / Render) may change it: read again after a minute
def get_reference_players_df():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM reference_players;')
    rows = cursor.fetchall()
    col_names = [d[0] for d in cursor.description]
    df = pd.DataFrame(rows, columns=col_names)
    conn.close()
    return df

REFERENCE_EDIT_COLS = ['PlayerID', 'Speler', 'Nationality', 'Positie', 'Specialiteit', 'Leeftijd', 'dag(en)', 'TSI',
                       'Loon', 'HTMS', 'HTMS28', 'GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH', 'Foreign', 'source']


def update_reference_player(row_id, values):
    """Update one reference player (by its row id) with the given column values."""
    vals = {k: v for k, v in values.items() if k in REFERENCE_EDIT_COLS}
    if not vals:
        return
    sets = ', '.join(f'"{k}"=?' for k in vals)
    conn = get_db_connection()
    conn.cursor().execute(f'UPDATE reference_players SET {sets} WHERE id=?;', (*vals.values(), int(row_id)))
    conn.commit(); conn.close()
    get_reference_players_df.clear()


def set_reference_abroad(row_ids, abroad):
    """Mark reference players as playing abroad (wage includes +20%) or not."""
    ids = [int(i) for i in row_ids]
    if not ids:
        return
    conn = get_db_connection()
    conn.cursor().execute(f'UPDATE reference_players SET "Foreign"=? WHERE id IN ({",".join("?" * len(ids))});', (1 if abroad else 0, *ids))
    conn.commit(); conn.close()
    get_reference_players_df.clear()


def reference_likely_abroad(df):
    """Row ids of reference players under 28, not marked abroad, whose wage is more than 8% above
    what their known skills give today: skills only rise after the birthday, so only Hattrick's
    +20% abroad bonus can explain that."""
    out = []
    if df is None or df.empty:
        return out
    for _, r in df.iterrows():
        try:
            if int(float(r.get('Foreign') or 0)) == 1 or int(float(r.get('Leeftijd') or 99)) >= 28:
                continue
            sk = [float(r.get(k) or 1.0) for k in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH')]
            exp = calculate_exact(int(r['Leeftijd']), 0, r.get('Specialiteit') or 'None', 6, 6, *sk)[3]
            if float(r.get('Loon') or 0) > exp * 1.08:
                out.append(r['id'])
        except Exception:
            continue
    return out


def set_reference_position(row_ids, position):
    """Give several reference players the same position."""
    ids = [int(i) for i in row_ids]
    if not ids:
        return
    conn = get_db_connection()
    conn.cursor().execute(f'UPDATE reference_players SET Positie=? WHERE id IN ({",".join("?" * len(ids))});', (position, *ids))
    conn.commit(); conn.close()
    get_reference_players_df.clear()


REESTIMATE_COLS = ['GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH', 'source']


def apply_reference_reestimate(updates, username='admin'):
    """updates: [(row id, {skill: value})]. Saves the old values first (one batch), then writes the new skills
    with source 'all_combos'. Returns the number of rows changed."""
    import json
    if not updates:
        return 0
    df = get_reference_players_df()
    old = {int(r['id']): r for _, r in df.iterrows()}
    batch = pd.Timestamp.now('UTC').isoformat()
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute('CREATE TABLE IF NOT EXISTS reference_backup (id INTEGER PRIMARY KEY AUTOINCREMENT, batch TEXT NOT NULL, ref_id INTEGER NOT NULL, data_json TEXT, saved_at TEXT);')
    n = 0
    for rid, vals in updates:
        rid = int(rid)
        if rid not in old:
            continue
        prev = {c: (None if pd.isna(old[rid].get(c)) else (float(old[rid].get(c)) if c != 'source' else str(old[rid].get(c))))
                for c in REESTIMATE_COLS if c in old[rid]}
        cur.execute('INSERT INTO reference_backup (batch, ref_id, data_json, saved_at) VALUES (?, ?, ?, ?);',
                    (batch, rid, json.dumps(prev), batch))
        new = {k: float(v) for k, v in vals.items() if k in REESTIMATE_COLS and k != 'source'}
        new['source'] = 'all_combos'
        sets = ', '.join(f'"{k}"=?' for k in new)
        cur.execute(f'UPDATE reference_players SET {sets}, added_by=? WHERE id=?;', (*new.values(), username, rid))
        n += 1
    conn.commit(); conn.close()
    get_reference_players_df.clear()
    return n


def last_reference_reestimate():
    """(batch, number of rows) of the most recent re-estimate that can still be undone, or None."""
    try:
        conn = get_db_connection()
        # (only re-estimate batches: the Reference check's removals share this table as 'dedupe-…' batches)
        row = conn.cursor().execute("SELECT batch, COUNT(*) FROM reference_backup WHERE batch NOT LIKE 'dedupe-%' "
                                    "GROUP BY batch ORDER BY batch DESC LIMIT 1;").fetchone()
        conn.close()
        return (row[0], int(row[1])) if row else None
    except Exception:
        return None


def undo_reference_reestimate():
    """Put back the values from before the most recent re-estimate. Returns the number of rows restored."""
    import json
    last = last_reference_reestimate()
    if not last:
        return 0
    conn = get_db_connection()
    cur = conn.cursor()
    rows = cur.execute('SELECT ref_id, data_json FROM reference_backup WHERE batch=?;', (last[0],)).fetchall()
    n = 0
    for rid, js in rows:
        prev = json.loads(js or '{}')
        if not prev:
            continue
        sets = ', '.join(f'"{k}"=?' for k in prev)
        cur.execute(f'UPDATE reference_players SET {sets} WHERE id=?;', (*prev.values(), int(rid)))
        n += 1
    cur.execute('DELETE FROM reference_backup WHERE batch=?;', (last[0],))
    conn.commit(); conn.close()
    get_reference_players_df.clear()
    return n


def forget_reference_backup(batch):
    """Keep a change for good: drop the saved copy behind its undo."""
    if not batch:
        return
    conn = get_db_connection()
    try:
        conn.cursor().execute('DELETE FROM reference_backup WHERE batch=?;', (batch,))
        conn.commit()
    except Exception:
        pass
    conn.close()


def delete_reference_players(row_ids):
    ids = [int(i) for i in row_ids]
    if not ids:
        return
    conn = get_db_connection()
    conn.cursor().execute(f'DELETE FROM reference_players WHERE id IN ({",".join("?" * len(ids))});', ids)
    conn.commit(); conn.close()
    get_reference_players_df.clear()


def get_reference_players_count():
    return len(get_reference_players_df())

def clear_reference_players_db():
    conn = get_db_connection()
    conn.cursor().execute('DELETE FROM reference_players;')
    conn.commit(); conn.close()
    get_reference_players_df.clear()

def import_reference_players_file(df):
    parsed = import_nt_players_csv(df, 'reference')
    if parsed.empty: return 0
    return add_players_to_reference_db(parsed, source='bulk_csv', added_by='admin')

def find_similar_players(position, age, spec=None, tsi=None, htms=None, htms28=None, wage=None, k=10, exclude_player_id=None):
    pool = get_reference_players_df()
    if pool.empty: return pool
    if exclude_player_id: pool = pool[pool['PlayerID'] != int(exclude_player_id)]
    if pool.empty: return pool

    same_pos = pool[pool['Positie'] == position].copy()
    pool = same_pos if not same_pos.empty else pool.copy()
    if pool.empty: return pool
    pool['position_match'] = pool['Positie'] == position

    def _scale(series, floor=1.0):
        s = series.astype(float)
        return max(float(s.max() - s.min()), floor)

    dist = pd.Series(0.0, index=pool.index)
    weighted_fields = [('Leeftijd', age, 1.2), ('TSI', tsi, 1.0), ('Loon', wage, 0.6), ('HTMS', htms, 1.5), ('HTMS28', htms28, 1.0)]
    total_weight = 0.0
    for col, target, weight in weighted_fields:
        if target is None: continue
        scale = _scale(pool[col])
        dist = dist + weight * ((pool[col].astype(float) - float(target)) / scale) ** 2
        total_weight += weight
    if total_weight > 0: dist = (dist / total_weight) ** 0.5

    if spec and spec != 'None': dist = dist + np.where(pool['Specialiteit'] == spec, 0.0, 0.35)
    dist = dist + np.where(pool['position_match'], 0.0, 5.0)

    pool['distance'] = dist
    pool = pool.sort_values('distance').head(k).reset_index(drop=True)
    max_d = float(pool['distance'].max()) or 1.0
    pool['match_score'] = (100 * (1 - pool['distance'] / (max_d * 1.15))).clip(lower=0).round(1)
    return pool.drop(columns=['distance', 'id'], errors='ignore')

# ── Watchlist functions ────────────────────────────────────────────────────────

def get_watchlists(username: str) -> dict:
    """Returns {list_name: [player_name, ...]} for a user (kept 60 s in memory, like the roster: a page asks for it
    several times, and every ask was a round trip to the online database). A fresh copy each time."""
    return {k: list(v) for k, v in _watchlists_cached(str(username).lower()).items()}


@cache_data(ttl=60)
def _watchlists_cached(username):
    conn = get_db_connection()
    rows = conn.execute(
        'SELECT list_name, player_name FROM watchlists WHERE LOWER(username)=LOWER(?) ORDER BY list_name, player_name',
        (username,)
    ).fetchall()
    conn.close()
    result = {}
    for list_name, player_name in rows:
        result.setdefault(list_name, []).append(player_name)
    return result


def create_watchlist(username: str, list_name: str) -> bool:
    """Create an empty watchlist. Returns False if already exists."""
    conn = get_db_connection()
    existing = conn.execute(
        'SELECT 1 FROM watchlists WHERE LOWER(username)=LOWER(?) AND list_name=? LIMIT 1',
        (username, list_name)
    ).fetchone()
    if existing:
        conn.close()
        return False
    # Insert a sentinel row so list exists even if empty
    conn.execute(
        'INSERT OR IGNORE INTO watchlists (username, list_name, player_name) VALUES (?,?,?)',
        (username, list_name, '__EMPTY__')
    )
    conn.commit(); _watchlists_cached.clear()
    conn.close()
    return True


def add_to_watchlist(username: str, list_name: str, player_name: str) -> bool:
    conn = get_db_connection()
    # Remove sentinel if present
    conn.execute(
        'DELETE FROM watchlists WHERE LOWER(username)=LOWER(?) AND list_name=? AND player_name=?',
        (username, list_name, '__EMPTY__')
    )
    try:
        conn.execute(
            'INSERT OR IGNORE INTO watchlists (username, list_name, player_name) VALUES (?,?,?)',
            (username, list_name, player_name)
        )
        conn.commit(); _watchlists_cached.clear()
        conn.close()
        return True
    except Exception:
        conn.close()
        return False


def remove_from_watchlist(username: str, list_name: str, player_name: str):
    conn = get_db_connection()
    conn.execute(
        'DELETE FROM watchlists WHERE LOWER(username)=LOWER(?) AND list_name=? AND player_name=?',
        (username, list_name, player_name)
    )
    # Keep the list when its last player is removed (an empty list is still a list).
    left = conn.execute('SELECT 1 FROM watchlists WHERE LOWER(username)=LOWER(?) AND list_name=? LIMIT 1',
                        (username, list_name)).fetchone()
    if not left:
        conn.execute('INSERT OR IGNORE INTO watchlists (username, list_name, player_name) VALUES (?,?,?)',
                     (username, list_name, '__EMPTY__'))
    conn.commit(); _watchlists_cached.clear()
    conn.close()


def delete_watchlist(username: str, list_name: str):
    conn = get_db_connection()
    conn.execute(
        'DELETE FROM watchlists WHERE LOWER(username)=LOWER(?) AND list_name=?',
        (username, list_name)
    )
    conn.commit(); _watchlists_cached.clear()
    conn.close()


def rename_watchlist(username: str, old_name: str, new_name: str) -> bool:
    new_name = str(new_name or '').strip()
    if not new_name or new_name == old_name:
        return False
    conn = get_db_connection()
    if conn.execute('SELECT 1 FROM watchlists WHERE LOWER(username)=LOWER(?) AND list_name=? LIMIT 1',
                    (username, new_name)).fetchone():
        conn.close()
        return False   # a list with that name exists already
    try:
        conn.execute(
            'UPDATE watchlists SET list_name=? WHERE LOWER(username)=LOWER(?) AND list_name=?',
            (new_name, username, old_name)
        )
        conn.commit(); _watchlists_cached.clear()
        conn.close()
        return True
    except Exception:
        conn.close()
        return False


# ==============================================================================
# Saved lineups (named) — Lineup Simulator -> Score Predictor
# ==============================================================================
def get_user_pref(username, key, default=None):
    """A per-user setting stored in the database (follows the user to every device). All of a user's settings come in
    one query and are kept 60 s (a page reads several; each used to be two round trips to the online database)."""
    import copy
    try:
        prefs = _user_prefs_cached(str(username).lower())
    except Exception:
        return default
    return copy.deepcopy(prefs[key]) if key in prefs else default


@cache_data(ttl=60)
def _user_prefs_cached(username):
    import json
    conn = get_db_connection()
    try:
        rows = conn.execute('SELECT pref_key, value_json FROM user_prefs WHERE LOWER(username)=LOWER(?);', (username,)).fetchall()
    except Exception:            # no table yet
        rows = []
    conn.close()
    out = {}
    for k, v in rows:
        try:
            if v is not None:
                out[k] = json.loads(v)
        except Exception:
            pass
    return out


def set_user_pref(username, key, value):
    import json
    conn = get_db_connection()
    conn.execute('CREATE TABLE IF NOT EXISTS user_prefs (username TEXT NOT NULL, pref_key TEXT NOT NULL, value_json TEXT, '
                 'PRIMARY KEY (username, pref_key));')
    conn.execute('INSERT OR REPLACE INTO user_prefs (username, pref_key, value_json) VALUES (?, ?, ?);',
                 (str(username).lower(), key, json.dumps(value)))
    conn.commit()
    conn.close()
    _user_prefs_cached.clear()


def save_named_lineup(username, name, data):
    """Store (or overwrite) a named lineup: dict with slots, subs, formation, context, ratings."""
    import json
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute('DELETE FROM saved_lineups WHERE LOWER(username)=LOWER(?) AND name=?;', (username, name))
    cur.execute('INSERT INTO saved_lineups (username, name, saved_at, data_json) VALUES (?,?,?,?);',
                (username, name, pd.Timestamp.utcnow().strftime('%Y-%m-%d %H:%M'), json.dumps(data)))
    conn.commit()
    conn.close()


def get_saved_lineups(username):
    """{name: {'saved_at': ..., **data}}, newest first."""
    import json
    conn = get_db_connection()
    rows = conn.cursor().execute('SELECT name, saved_at, data_json FROM saved_lineups WHERE LOWER(username)=LOWER(?) '
                                 'ORDER BY saved_at DESC, id DESC;', (username,)).fetchall()
    conn.close()
    out = {}
    for name, saved_at, js in rows:
        try:
            out[name] = dict(json.loads(js or '{}'), saved_at=saved_at)
        except Exception:
            continue
    return out


# --- Sharing lineups (Nov 2026): a copy to another user, or a read-only link for logged-in users ---
SHARE_PLAYER_FIELDS = ['PlayerID', 'Speler', 'Nationality', 'Positie', 'Specialiteit', 'Leeftijd', 'dag(en)', 'Vorm',
                       'Conditie', 'TSI', 'Loon', 'HTMS', 'HTMS28', 'Foreign', 'Injuries', 'Ervaring', 'Leiderschap',
                       'GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH']


def _share_table(conn):
    conn.execute('CREATE TABLE IF NOT EXISTS shared_lineups (token TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL, '
                 'created TEXT, data_json TEXT);')


def share_lineup_with_user(owner, name, to_user, data):
    """Puts a copy of the lineup (with its players' values) in another user's saved lineups as 'name (from owner)'.
    -> the name it got there."""
    new_name = f'{name} (from {owner})'
    save_named_lineup(str(to_user).strip().lower(), new_name, dict(data, shared_by=owner))
    return new_name


def create_share_link(owner, name, data):
    """A read-only link to this lineup (one per lineup; sharing again refreshes what it shows). -> token."""
    import json
    import secrets
    conn = get_db_connection()
    _share_table(conn)
    row = conn.cursor().execute('SELECT token FROM shared_lineups WHERE LOWER(owner)=LOWER(?) AND name=?;',
                                (owner, name)).fetchone()
    token = row[0] if row else secrets.token_urlsafe(9)
    conn.execute('INSERT OR REPLACE INTO shared_lineups (token, owner, name, created, data_json) VALUES (?,?,?,?,?);',
                 (token, str(owner).lower(), name, pd.Timestamp.utcnow().strftime('%Y-%m-%d %H:%M'), json.dumps(data)))
    conn.commit()
    conn.close()
    return token


def get_share_link(owner, name):
    conn = get_db_connection()
    _share_table(conn)
    row = conn.cursor().execute('SELECT token FROM shared_lineups WHERE LOWER(owner)=LOWER(?) AND name=?;',
                                (owner, name)).fetchone()
    conn.close()
    return row[0] if row else None


def delete_share_link(owner, name):
    conn = get_db_connection()
    _share_table(conn)
    conn.execute('DELETE FROM shared_lineups WHERE LOWER(owner)=LOWER(?) AND name=?;', (owner, name))
    conn.commit()
    conn.close()


def get_shared_lineup(token):
    """{'owner', 'name', 'created', 'data'} for a share link, or None (unknown or stopped)."""
    import json
    conn = get_db_connection()
    _share_table(conn)
    row = conn.cursor().execute('SELECT owner, name, created, data_json FROM shared_lineups WHERE token=?;',
                                (str(token),)).fetchone()
    conn.close()
    if not row:
        return None
    try:
        return {'owner': row[0], 'name': row[1], 'created': row[2], 'data': json.loads(row[3] or '{}')}
    except Exception:
        return None


# --- Sharing the weekly form / stamina / TSI overview (Nov 21 2026) ---
# The ONE place where a link works without logging in (the owner's choice): only this overview, a frozen copy of
# what he shared (nothing live from his account), read-only, and only for 24 hours. Shared lineups still need a login.
FORM_SHARE_HOURS = 24


def _form_share_table(conn):
    conn.execute('CREATE TABLE IF NOT EXISTS shared_form_views (token TEXT PRIMARY KEY, owner TEXT NOT NULL, '
                 'list_name TEXT NOT NULL, created REAL, expires REAL, data_json TEXT);')


def create_form_share(owner, list_name, data, hours=FORM_SHARE_HOURS):
    """A read-only link to this watchlist's overview, valid for `hours` (one per list: sharing again shows the new
    copy and gives a new link; the old one stops). -> (token, expires as a unix time)."""
    import json
    import secrets
    import time
    now = time.time()
    token = secrets.token_urlsafe(24)
    conn = get_db_connection()
    _form_share_table(conn)
    conn.execute('DELETE FROM shared_form_views WHERE expires < ? OR (LOWER(owner)=LOWER(?) AND list_name=?);',
                 (now, owner, list_name))
    conn.execute('INSERT INTO shared_form_views (token, owner, list_name, created, expires, data_json) VALUES (?,?,?,?,?,?);',
                 (token, str(owner).lower(), list_name, now, now + hours * 3600, json.dumps(data)))
    conn.commit()
    conn.close()
    return token, now + hours * 3600


def get_form_share_link(owner, list_name):
    """(token, expires) of this list's link while it still works, else None."""
    import time
    conn = get_db_connection()
    _form_share_table(conn)
    row = conn.cursor().execute('SELECT token, expires FROM shared_form_views WHERE LOWER(owner)=LOWER(?) AND list_name=? '
                                'AND expires > ?;', (owner, list_name, time.time())).fetchone()
    conn.close()
    return (row[0], row[1]) if row else None


def delete_form_share(owner, list_name):
    conn = get_db_connection()
    _form_share_table(conn)
    conn.execute('DELETE FROM shared_form_views WHERE LOWER(owner)=LOWER(?) AND list_name=?;', (owner, list_name))
    conn.commit()
    conn.close()


def get_shared_form(token):
    """{'owner', 'list_name', 'created', 'expires', 'data'} while the link works; None when unknown, stopped or
    older than 24 hours."""
    import json
    import time
    conn = get_db_connection()
    _form_share_table(conn)
    row = conn.cursor().execute('SELECT owner, list_name, created, expires, data_json FROM shared_form_views '
                                'WHERE token=? AND expires > ?;', (str(token), time.time())).fetchone()
    conn.close()
    if not row:
        return None
    try:
        return {'owner': row[0], 'list_name': row[1], 'created': row[2], 'expires': row[3],
                'data': json.loads(row[4] or '{}')}
    except Exception:
        return None


def add_shared_players(username, players):
    """Adds the players of a shared lineup that the user doesn't have yet to his roster. -> how many."""
    have = set(load_user_db(username)['Speler'].astype(str)) if not load_user_db(username).empty else set()
    conn = get_db_connection()
    cols = {r[1] for r in conn.cursor().execute('PRAGMA table_info(skills_data);').fetchall()}
    n = 0
    for p in players or []:
        if not p.get('Speler') or str(p['Speler']) in have:
            continue
        row = {k: p.get(k) for k in SHARE_PLAYER_FIELDS if k in cols and p.get(k) is not None}
        row['username'] = username
        keys = list(row)
        conn.execute(f'INSERT INTO skills_data ({", ".join(chr(34) + k + chr(34) for k in keys)}) '
                     f'VALUES ({", ".join("?" * len(keys))});', [row[k] for k in keys])
        n += 1
    conn.commit()
    conn.close()
    load_user_db.clear()
    return n


def delete_saved_lineup(username, name):
    conn = get_db_connection()
    conn.cursor().execute('DELETE FROM saved_lineups WHERE LOWER(username)=LOWER(?) AND name=?;', (username, name))
    conn.commit()
    conn.close()


# --- Saved Score Predictor setups (both teams + the opponent's formation mix) ---
def save_prediction(username, name, data):
    """Save (or overwrite) a named Score Predictor setup for this user."""
    import json
    from datetime import datetime
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute('DELETE FROM saved_predictions WHERE LOWER(username)=LOWER(?) AND name=?;', (username, name))
    cur.execute('INSERT INTO saved_predictions (username, name, saved_at, data_json) VALUES (?,?,?,?);',
                (username, name, datetime.now().strftime('%Y-%m-%d %H:%M'), json.dumps(data)))
    conn.commit()
    conn.close()


def get_saved_predictions(username):
    """{name: {'saved_at': ..., **data}}, newest first."""
    import json
    conn = get_db_connection()
    rows = conn.cursor().execute('SELECT name, saved_at, data_json FROM saved_predictions WHERE LOWER(username)=LOWER(?) '
                                 'ORDER BY saved_at DESC, id DESC;', (username,)).fetchall()
    conn.close()
    out = {}
    for name, saved_at, js in rows:
        try:
            out[name] = dict(json.loads(js or '{}'), saved_at=saved_at)
        except Exception:
            continue
    return out


def delete_saved_prediction(username, name):
    conn = get_db_connection()
    conn.cursor().execute('DELETE FROM saved_predictions WHERE LOWER(username)=LOWER(?) AND name=?;', (username, name))
    conn.commit()
    conn.close()


def sync_now():
    """🔄 in the sidebar: forget everything kept in memory, so the next read comes straight from the database
    (players, Reference database, country target skills, users), e.g. after adding players with the app on your Mac."""
    for f in (load_user_db, get_reference_players_df, get_country_richtskills, get_country_age_richtskills,
              get_all_usernames):
        try:
            f.clear()
        except Exception:
            pass



# --- "Send to Tooltrick" bookmark: one Hattrick player page into the roster ---
def roster_player_from_page(username, info, skills=None, position=None):
    """Adds or updates one player on the user's roster from a Hattrick player page he sent with the bookmark.
    Matched on player ID, else on name. Only what the page shows is written; skills only when the page shows them
    (your own players) and the roster's value isn't already inside that level (12.43 stays when the page says 12).
    -> ('updated' | 'added', name) or (None, why)."""
    import math
    name = str(info.get('name') or '').strip()
    pid = info.get('id')
    if not name and not pid:
        return None, 'no name or player ID on the page'
    df = load_user_db(username)
    row = None
    if not df.empty:
        if pid and 'PlayerID' in df.columns:
            hit = df[pd.to_numeric(df['PlayerID'], errors='coerce') == int(pid)]
            row = hit.iloc[0] if not hit.empty else None
        if row is None and name:
            hit = df[df['Speler'].astype(str).str.lower() == name.lower()]
            row = hit.iloc[0] if not hit.empty else None
    vals = {}
    for key, col in (('age', 'Leeftijd'), ('days', 'dag(en)'), ('tsi', 'TSI'), ('wage', 'Loon'), ('form', 'Vorm'),
                     ('stamina', 'Conditie'), ('xp', 'Ervaring'), ('leadership', 'Leiderschap')):
        if info.get(key) is not None:
            vals[col] = float(info[key])
    if info.get('spec'):
        vals['Specialiteit'] = str(info['spec'])
    # abroad: only from a Hattrick Portal page (its wage says 'including 20% bonus'); a Hattrick page sent with the
    # bookmark doesn't set it (Nov 2026: its salaries / 'foreign player' guess was wrong for some players)
    if 'wage' in info and info.get('wage_text') and 'rate' in info:
        vals['Foreign'] = 1 if info.get('foreign') else 0
    if pid:
        vals['PlayerID'] = int(pid)
    for k, lvl in (skills or {}).items():
        try:
            old = float(row.get(k)) if row is not None and row.get(k) is not None else None
        except (TypeError, ValueError):
            old = None
        if old is None or (isinstance(old, float) and math.isnan(old)) or int(math.floor(old)) != int(lvl):
            vals[k] = float(lvl) + 0.5
    if position:
        vals['Positie'] = position
    conn = get_db_connection()
    cols = {r[1] for r in conn.cursor().execute('PRAGMA table_info(skills_data);').fetchall()}
    vals = {k: v for k, v in vals.items() if k in cols}
    q = lambda k: '"' + k + '"'
    if row is not None:
        who = str(row['Speler'])
        if vals:
            conn.execute(f'UPDATE skills_data SET {", ".join(q(k) + "=?" for k in vals)} '
                         f'WHERE LOWER(username)=LOWER(?) AND Speler=?;', list(vals.values()) + [username, who])
        res = ('updated', who)
    else:
        if not position:
            conn.close()
            return None, 'pick his position first (he is not on your roster yet)'
        vals.update(Speler=name, username=username)
        conn.execute(f'INSERT INTO skills_data ({", ".join(q(k) for k in vals)}) VALUES ({", ".join("?" * len(vals))});',
                     list(vals.values()))
        res = ('added', name)
    conn.commit()
    conn.close()
    load_user_db.clear()
    return res

# One clear for the per-user caches: whoever clears the roster after writing to the database also gets fresh
# watchlists and settings.
_roster_clear = load_user_db.clear


def _clear_user_caches():
    _roster_clear()
    _watchlists_cached.clear()
    _user_prefs_cached.clear()


load_user_db.clear = load_user_db.cache_clear = _clear_user_caches


def apply_player_updates(username, items):
    """📥 Import > ♻️ Update players: writes the checked updates to the roster. items: [{'name', 'pid', 'set': {column:
    value}}] with columns like TSI, Vorm, Conditie, Loon, Leeftijd, dag(en), Injuries and the skills. Each player's old
    row goes to his history first. -> players changed."""
    allowed = {'TSI', 'Vorm', 'Conditie', 'Loon', 'Leeftijd', 'dag(en)', 'Injuries', 'GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH',
               'HTMS', 'HTMS28'}
    # the rows as they were, so the Weekly overview can show what changed (Dec 2026: only the Import tab did that)
    try:
        _before = load_user_db(username)
        _before = _before.to_dict('records') if _before is not None and len(_before) else []
    except Exception:
        _before = []
    _by_pid = {int(r.get('PlayerID') or 0): r for r in _before if r.get('PlayerID')}
    _by_name = {str(r.get('Speler')): r for r in _before}
    changes = {}
    conn = get_db_connection()
    cur = conn.cursor()
    n = 0
    for it in items or []:
        sets = {k: v for k, v in (it.get('set') or {}).items() if k in allowed and v is not None}
        if not sets:
            continue
        name, pid = it.get('name'), int(it.get('pid') or 0)
        old = (_by_pid.get(pid) if pid else None) or _by_name.get(str(name))
        if old:
            changes[str(old.get('Speler') or name)] = (dict(old), {**old, **sets})
        archive_player_rows(cur, username, pid, name)
        where, args = (('LOWER(username)=LOWER(?) AND (PlayerID=? OR Speler=?)', (username, pid, name)) if pid
                       else ('LOWER(username)=LOWER(?) AND Speler=?', (username, name)))
        cols = ', '.join(f'"{c}"=?' for c in sets)
        cur.execute(f'UPDATE skills_data SET {cols} WHERE {where};', (*sets.values(), *args))
        n += 1
    conn.commit()
    conn.close()
    try:
        load_user_db.clear()
    except Exception:
        pass
    if changes:
        try:
            import page_weekly as _PW
            _PW.record_import_update(username, changes)
        except Exception:
            pass
        try:
            shared_follow_update(username, changes)      # and the shared lists this user is in
        except Exception:
            pass
    return n


# ── Shared lists (3.1, Dec 2026): up to SHARED_MAX people work on the same players ─────────────────────────────────
# Each shared list holds its OWN copy of every player (a full roster row as JSON), so members never see each other's
# private rosters. An update in the Import section reaches the shared lists of the person who imports it (TSI always;
# form / stamina when the file has them; the wage only when it changed). Before every update or Auto-Calculate the
# whole list is saved once, so one step can be undone.
SHARED_MAX = 5


def _shared_tables(conn):
    conn.execute('CREATE TABLE IF NOT EXISTS shared_lists (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, '
                 'owner TEXT NOT NULL, created TEXT);')
    conn.execute('CREATE TABLE IF NOT EXISTS shared_members (list_id INTEGER NOT NULL, username TEXT NOT NULL, '
                 'role TEXT NOT NULL, UNIQUE(list_id, username));')
    conn.execute('CREATE TABLE IF NOT EXISTS shared_players (list_id INTEGER NOT NULL, Speler TEXT NOT NULL, '
                 'PlayerID INTEGER, data_json TEXT, changed_by TEXT, changed_at TEXT, UNIQUE(list_id, Speler));')
    conn.execute('CREATE TABLE IF NOT EXISTS shared_undo (list_id INTEGER PRIMARY KEY, saved_at TEXT, saved_by TEXT, '
                 'label TEXT, data_json TEXT);')


def _now_iso():
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def _jsonable_row(row):
    import math
    out = {}
    for k, v in (row or {}).items():
        if str(k).startswith('_') or k in ('id', 'username'):
            continue
        if hasattr(v, 'item'):
            v = v.item()
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            v = None
        if v is not None and not isinstance(v, (int, float, str, bool)):
            v = str(v)
        out[str(k)] = v
    return out


def create_shared_list(owner, name):
    """A new shared list owned by owner. -> its id, or None when the owner already has one with that name."""
    name = str(name or '').strip()
    if not name:
        return None
    conn = get_db_connection()
    try:
        _shared_tables(conn)
        if conn.execute('SELECT 1 FROM shared_lists WHERE LOWER(owner)=LOWER(?) AND name=?', (owner, name)).fetchone():
            return None
        conn.execute('INSERT INTO shared_lists (name, owner, created) VALUES (?, ?, ?)', (name, str(owner), _now_iso()))
        lid = conn.execute('SELECT id FROM shared_lists WHERE LOWER(owner)=LOWER(?) AND name=? ORDER BY id DESC',
                           (owner, name)).fetchone()[0]
        conn.execute('INSERT INTO shared_members (list_id, username, role) VALUES (?, ?, ?)', (lid, str(owner), 'owner'))
        conn.commit()
        return int(lid)
    finally:
        conn.close()


def shared_lists_for(username):
    """The shared lists username is a member of: [{'id','name','owner','role','members':[(user, role)],'n'}]."""
    conn = get_db_connection()
    try:
        _shared_tables(conn)
        rows = conn.execute('SELECT l.id, l.name, l.owner, m.role FROM shared_lists l JOIN shared_members m '
                            'ON m.list_id = l.id WHERE LOWER(m.username)=LOWER(?) ORDER BY l.name', (username,)).fetchall()
        out = []
        for lid, name, owner, role in rows:
            mem = conn.execute('SELECT username, role FROM shared_members WHERE list_id=? ORDER BY role DESC, username',
                               (lid,)).fetchall()
            n = conn.execute('SELECT COUNT(*) FROM shared_players WHERE list_id=?', (lid,)).fetchone()[0]
            out.append({'id': int(lid), 'name': name, 'owner': owner, 'role': role,
                        'members': [(u, r) for u, r in mem], 'n': int(n)})
        return out
    finally:
        conn.close()


def shared_role(list_id, username):
    """'owner' / 'member' / None (not in the list)."""
    conn = get_db_connection()
    try:
        _shared_tables(conn)
        r = conn.execute('SELECT role FROM shared_members WHERE list_id=? AND LOWER(username)=LOWER(?)',
                         (int(list_id), username)).fetchone()
        return r[0] if r else None
    finally:
        conn.close()


def add_shared_member(list_id, by_user, new_user):
    """The owner invites an existing Tooltrick user. -> (ok, message)."""
    if shared_role(list_id, by_user) != 'owner':
        return False, 'Only the owner can invite people.'
    new_user = str(new_user or '').strip()
    conn = get_db_connection()
    try:
        _shared_tables(conn)
        u = conn.execute('SELECT username FROM users WHERE LOWER(username)=LOWER(?)', (new_user,)).fetchone()
        if not u:
            return False, 'There is no Tooltrick user with that name.'
        if conn.execute('SELECT 1 FROM shared_members WHERE list_id=? AND LOWER(username)=LOWER(?)',
                        (int(list_id), new_user)).fetchone():
            return False, 'Already in this list.'
        n = conn.execute('SELECT COUNT(*) FROM shared_members WHERE list_id=?', (int(list_id),)).fetchone()[0]
        if n >= SHARED_MAX:
            return False, f'A shared list has at most {SHARED_MAX} people.'
        conn.execute('INSERT INTO shared_members (list_id, username, role) VALUES (?, ?, ?)', (int(list_id), u[0], 'member'))
        conn.commit()
        return True, u[0]
    finally:
        conn.close()


def remove_shared_member(list_id, by_user, who):
    """The owner removes someone, or a member leaves. The owner can't be removed (delete the list instead)."""
    role = shared_role(list_id, by_user)
    if not role or (role != 'owner' and str(who).lower() != str(by_user).lower()):
        return False
    if shared_role(list_id, who) == 'owner':
        return False
    conn = get_db_connection()
    try:
        conn.execute('DELETE FROM shared_members WHERE list_id=? AND LOWER(username)=LOWER(?)', (int(list_id), who))
        conn.commit()
        return True
    finally:
        conn.close()


def delete_shared_list(list_id, by_user):
    if shared_role(list_id, by_user) != 'owner':
        return False
    conn = get_db_connection()
    try:
        for t in ('shared_players', 'shared_members', 'shared_undo'):
            conn.execute(f'DELETE FROM {t} WHERE list_id=?', (int(list_id),))
        conn.execute('DELETE FROM shared_lists WHERE id=?', (int(list_id),))
        conn.commit()
        return True
    finally:
        conn.close()


def shared_players(list_id):
    """[row dict + '_changed_by', '_changed_at'] of a shared list, by name."""
    import json as _j
    conn = get_db_connection()
    try:
        _shared_tables(conn)
        rows = conn.execute('SELECT Speler, data_json, changed_by, changed_at FROM shared_players WHERE list_id=? '
                            'ORDER BY Speler', (int(list_id),)).fetchall()
    finally:
        conn.close()
    out = []
    for name, js, by, at in rows:
        try:
            d = _j.loads(js or '{}')
        except Exception:
            d = {}
        d['Speler'] = name
        d['_changed_by'], d['_changed_at'] = by, at
        out.append(d)
    return out


def put_shared_players(list_id, by_user, rows):
    """Add or replace players (full rows) in a shared list, as by_user. Members only. -> number written."""
    import json as _j
    if not shared_role(list_id, by_user):
        return 0
    conn = get_db_connection()
    try:
        _shared_tables(conn)
        n = 0
        now = _now_iso()
        for r in rows or []:
            d = _jsonable_row(r)
            name = str(d.get('Speler') or '').strip()
            if not name:
                continue
            try:
                pid = int(float(d.get('PlayerID') or 0)) or None
            except (TypeError, ValueError):
                pid = None
            conn.execute('DELETE FROM shared_players WHERE list_id=? AND Speler=?', (int(list_id), name))
            conn.execute('INSERT INTO shared_players (list_id, Speler, PlayerID, data_json, changed_by, changed_at) '
                         'VALUES (?, ?, ?, ?, ?, ?)', (int(list_id), name, pid, _j.dumps(d), str(by_user), now))
            n += 1
        conn.commit()
        return n
    finally:
        conn.close()


def remove_shared_players(list_id, by_user, names):
    if not shared_role(list_id, by_user):
        return 0
    conn = get_db_connection()
    try:
        for nm in names or []:
            conn.execute('DELETE FROM shared_players WHERE list_id=? AND Speler=?', (int(list_id), str(nm)))
        conn.commit()
        return len(names or [])
    finally:
        conn.close()


def save_shared_undo(list_id, by_user, label):
    """Keep the whole list as it is now (one copy), before an update or a calculation."""
    import json as _j
    rows = shared_players(list_id)
    conn = get_db_connection()
    try:
        _shared_tables(conn)
        conn.execute('DELETE FROM shared_undo WHERE list_id=?', (int(list_id),))
        conn.execute('INSERT INTO shared_undo (list_id, saved_at, saved_by, label, data_json) VALUES (?, ?, ?, ?, ?)',
                     (int(list_id), _now_iso(), str(by_user), str(label),
                      _j.dumps([{k: v for k, v in r.items() if not k.startswith('_')} for r in rows])))
        conn.commit()
    finally:
        conn.close()


def shared_undo_info(list_id):
    """{'saved_at','saved_by','label','rows'} of the kept copy, or None."""
    import json as _j
    conn = get_db_connection()
    try:
        _shared_tables(conn)
        r = conn.execute('SELECT saved_at, saved_by, label, data_json FROM shared_undo WHERE list_id=?',
                         (int(list_id),)).fetchone()
    finally:
        conn.close()
    if not r:
        return None
    try:
        rows = _j.loads(r[3] or '[]')
    except Exception:
        rows = []
    return {'saved_at': r[0], 'saved_by': r[1], 'label': r[2], 'rows': rows}


def restore_shared_undo(list_id, by_user):
    """Put the kept copy back (the current list is kept in its place, so it can be undone again)."""
    info = shared_undo_info(list_id)
    if not info or not shared_role(list_id, by_user):
        return False
    now_rows = shared_players(list_id)
    conn = get_db_connection()
    try:
        conn.execute('DELETE FROM shared_players WHERE list_id=?', (int(list_id),))
        conn.commit()
    finally:
        conn.close()
    put_shared_players(list_id, by_user, info['rows'])
    import json as _j
    conn = get_db_connection()
    try:
        conn.execute('DELETE FROM shared_undo WHERE list_id=?', (int(list_id),))
        conn.execute('INSERT INTO shared_undo (list_id, saved_at, saved_by, label, data_json) VALUES (?, ?, ?, ?, ?)',
                     (int(list_id), _now_iso(), str(by_user), 'going back',
                      _j.dumps([{k: v for k, v in r.items() if not k.startswith('_')} for r in now_rows])))
        conn.commit()
    finally:
        conn.close()
    return True


SHARED_FOLLOW = ('TSI', 'Vorm', 'Conditie', 'Loon', 'Leeftijd', 'dag(en)', 'Injuries')


def shared_follow_update(username, changes):
    """An update in the Import section (changes = {name: (old row, new row)}) reaches every shared list username is a
    member of, matched by PlayerID (else name): TSI, age, form, stamina (when given) and the wage only when it changed;
    the old values are kept as '_prev' for the weekly changes. Skills are never touched. -> lists updated."""
    lists = shared_lists_for(username)
    done = 0
    for L in lists:
        rows = shared_players(L['id'])
        if not rows:
            continue
        by_pid = {}
        for r in rows:
            try:
                p = int(float(r.get('PlayerID') or 0))
            except (TypeError, ValueError):
                p = 0
            if p:
                by_pid[p] = r
        by_name = {str(r.get('Speler')): r for r in rows}
        new_rows = []
        for name, (old, new) in (changes or {}).items():
            try:
                p = int(float((new or {}).get('PlayerID') or (old or {}).get('PlayerID') or 0))
            except (TypeError, ValueError):
                p = 0
            cur = (by_pid.get(p) if p else None) or by_name.get(str(name))
            if not cur:
                continue
            upd = dict(cur)
            prev = {k: cur.get(k) for k in ('TSI', 'Vorm', 'Conditie', 'Loon')}
            changed = False
            for k in SHARED_FOLLOW:
                v = (new or {}).get(k)
                if v is None or (isinstance(v, float) and v != v):
                    continue
                if k == 'Loon':
                    try:
                        if not float(v) or abs(float(v) - float(cur.get('Loon') or 0)) < 1:
                            continue           # no new wage: the old one stays (marked below)
                    except (TypeError, ValueError):
                        continue
                if cur.get(k) != v:
                    upd[k] = v
                    changed = True
            if not changed:
                continue
            upd['wage_updated'] = _now_iso()[:10] if upd.get('Loon') != cur.get('Loon') else cur.get('wage_updated')
            upd['prev_TSI'], upd['prev_Vorm'], upd['prev_Conditie'], upd['prev_Loon'] = (prev['TSI'], prev['Vorm'],
                                                                                         prev['Conditie'], prev['Loon'])
            upd['prev_date'] = (cur.get('_changed_at') or '')[:10]
            new_rows.append({k: v for k, v in upd.items() if not str(k).startswith('_')})
        if new_rows:
            save_shared_undo(L['id'], username, 'an update from the Import section')
            put_shared_players(L['id'], username, new_rows)
            done += 1
    return done


def shared_csv(rows):
    """The players of a shared list (or its kept copy) as CSV text."""
    import io, csv as _csv
    cols = []
    for r in rows:
        for k in r:
            if not str(k).startswith('_') and k not in cols:
                cols.append(k)
    buf = io.StringIO()
    w = _csv.DictWriter(buf, fieldnames=cols, extrasaction='ignore')
    w.writeheader()
    for r in rows:
        w.writerow({k: r.get(k) for k in cols})
    return buf.getvalue()