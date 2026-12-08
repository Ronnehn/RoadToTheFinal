"""Check (and optionally fix) the Reference Player Database.

Run it from the app folder (next to data_layer.py / ht_engine.py):

    python clean_reference_db.py                         # report only: reference_issues.csv
    python clean_reference_db.py --csv export.csv        # check an exported CSV instead of the database
    python clean_reference_db.py --fix keeper,x10,abroad # apply chosen fixes (backup is written first)
    python clean_reference_db.py --fix delete --ids 12,57,301   # delete exactly these row ids

Checks (category -> what it means -> what --fix does):
  keeper      keeping >= 8 but position isn't K               -> position set to K
  not_keeper  position K but keeping < 5                        -> report only
  abroad      wage fits the skills only with +20% abroad bonus  -> Foreign = 1
  krona       wage is ~10x too high (Swedish krona, not euro)   -> wage / 10
  x10         wage is ~10x too low (old import divided big wages by 10) -> wage x 10
  wage_high   wage too high for the skills, not abroad/krona    -> report only
  wage_low    wage too low for the skills                       -> report only
  tsi         TSI can't come from these skills at any normal form/stamina -> report only
  position    skills don't fit the position (e.g. WTM/NW with winger far below playmaking) -> report only
  placeholder TSI 1000 and wage 1000 (import defaults, not real data) -> report only
  no_skills   skills never filled in: all 2 or lower with TSI 5,000+, or exactly the import
              defaults GK1 DE5 PM5 WI5 Pas4 SC5 SH1                -> row deleted
  duplicate   same PlayerID, age and days more than once        -> older copies deleted
  delete      only the row ids you list with --ids              -> deleted
"""
import argparse
import sys
import pandas as pd

from ht_engine import (calculate_exact, calculate_tsi_for_form, full_training_gain, wage_main_skill,
                       normalize_position, stamina_max)

SK = ['GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH']
OUTFIELD = ['DE', 'PM', 'WI', 'Pas', 'SC']
KEEPER_MIN_GK = 8.0          # outfield player with this much keeping is really a keeper
KEEPER_MAX_GK_WRONG = 5.0    # a 'K' with less keeping than this is not a keeper
WAGE_TOL = 1.03              # 3% for rounding and the coarse whole-level skills
NO_SKILLS_MAX = 2.0         # every skill at most this ...
NO_SKILLS_MIN_TSI = 5000    # ... with at least this TSI: the skills were never filled in
IMPORT_DEFAULT_SKILLS = (1, 5, 5, 5, 4, 5, 1)   # GK DE PM WI Pas SC SH the import form fills in when skills are missing
WAGE_LOW_TOL_YOUNG = 1.30    # under 24 several skills grow since the birthday: only flag clearly low wages
TSI_FORM = (3.0, 8.0)        # form range considered normal for the TSI check
TSI_STAMINA = (3.0, 9.4)


def _f(v, d=0.0):
    try:
        v = float(v)
        return d if pd.isna(v) else v
    except (TypeError, ValueError):
        return d


def _spec(v):
    s = str(v or '').strip()
    return 'None' if s in ('', 'nan', 'None', 'Geen') else s


def wage_range(r):
    """(lowest, highest) birthday wage these skills allow, in euro, without the abroad bonus.
    Skills are whole levels, so today's real skill is level .. level+0.99. The wage was set on the
    birthday: at most the wage of today's top skills, at least the wage of today's floor skills with
    the main skill lowered by full training since the birthday."""
    age, days, spec = int(_f(r['Leeftijd'], 20)), int(_f(r['dag(en)'], 0)), _spec(r.get('Specialiteit'))
    floor = {k: max(_f(r[k], 1.0), 1.0) for k in SK}
    top = {k: min(floor[k] + 0.99, 25.0) for k in SK}
    hi = calculate_exact(age, 0, spec, 6, 6, *[top[k] for k in SK])[3]
    low_sk = dict(floor)
    if age < 28 and days > 0:
        main = wage_main_skill(normalize_position(r['Positie']), age, spec,
                               skills={k: floor[k] for k in OUTFIELD})[0]
        low_sk[main] = max(1.0, floor[main] - full_training_gain(main, floor[main], age, days / 7.0))
    lo = calculate_exact(age, 0, spec, 6, 6, *[low_sk[k] for k in SK])[3]
    if age >= 28:                      # skills can drop after 28: allow a little more room above
        hi *= 1.05
    return lo, hi


def tsi_range(r):
    age = int(_f(r['Leeftijd'], 20))
    floor = [max(_f(r[k], 1.0), 1.0) for k in SK[:6]]
    top = [min(v + 0.99, 25.0) for v in floor]
    lo = calculate_tsi_for_form(age, TSI_FORM[0], TSI_STAMINA[0], *floor)
    hi = calculate_tsi_for_form(age, TSI_FORM[1], min(TSI_STAMINA[1], stamina_max(age)), *top)
    return lo, hi


def check(df):
    issues = []

    def add(r, cat, msg, fix=None):
        issues.append({'id': r['id'], 'PlayerID': r.get('PlayerID'), 'Speler': r.get('Speler'),
                       'Positie': r.get('Positie'), 'Leeftijd': r.get('Leeftijd'), 'dag(en)': r.get('dag(en)'),
                       'TSI': r.get('TSI'), 'Loon': r.get('Loon'), 'source': r.get('source'),
                       'added_by': r.get('added_by'), 'added_date': r.get('added_date'),
                       'category': cat, 'problem': msg, 'fix': fix or ''})

    for _, r in df.iterrows():
        pos = normalize_position(str(r.get('Positie') or ''))
        gk = _f(r['GK'], 1.0)
        if pos != 'K' and gk >= KEEPER_MIN_GK:
            add(r, 'keeper', f'keeping {gk:g} but stored as {pos}', 'Positie = K')
        if pos == 'K' and gk < KEEPER_MAX_GK_WRONG:
            add(r, 'not_keeper', f'stored as K but keeping only {gk:g}')

        tsi, wage = _f(r.get('TSI')), _f(r.get('Loon'))
        if max(_f(r[k], 0.0) for k in SK[:6]) <= NO_SKILLS_MAX and tsi >= NO_SKILLS_MIN_TSI:
            add(r, 'no_skills', f'all skills <= {NO_SKILLS_MAX:g} but TSI {tsi:,.0f}: skills never filled in',
                'delete')
            continue
        if tuple(round(_f(r[k], 0.0), 3) for k in SK) == IMPORT_DEFAULT_SKILLS:
            add(r, 'no_skills', 'skills are the import defaults (1/5/5/5/4/5/1): never filled in', 'delete')
            continue
        if tsi == 1000 and wage == 1000:
            add(r, 'placeholder', 'TSI 1000 and wage 1000: import defaults, not real data')
            continue

        if wage > 0:
            lo, hi = wage_range(r)
            abroad = int(_f(r.get('Foreign'), 0)) == 1
            mult = 1.2 if abroad else 1.0
            lo, hi = lo * mult, hi * mult
            if wage > hi * WAGE_TOL:
                if not abroad and wage <= hi * 1.2 * WAGE_TOL and wage >= lo * 1.2 / WAGE_TOL:
                    add(r, 'abroad', f'wage €{wage:,.0f} > max €{hi:,.0f}, fits with +20% abroad', 'Foreign = 1')
                elif lo * 10 / WAGE_TOL <= wage <= hi * 10 * WAGE_TOL or \
                        lo * 12 / WAGE_TOL <= wage <= hi * 12 * WAGE_TOL:
                    add(r, 'krona', f'wage €{wage:,.0f} is ~10x the range €{lo:,.0f}-{hi:,.0f}: krona?',
                        f'Loon = {wage / 10:,.0f}')
                else:
                    add(r, 'wage_high', f'wage €{wage:,.0f} > max €{hi:,.0f} for these skills'
                        + (' (already abroad)' if abroad else ''))
            elif (wage < lo / 3 and lo / WAGE_TOL <= wage * 10 <= hi * 1.2 * WAGE_TOL) or \
                    (wage < lo / 5 and lo / 1.3 <= wage * 10 <= hi * 1.2 * WAGE_TOL):
                # only clearly-off wages: for young players the range is wide, so a modestly low wage
                # times 10 can also land inside it
                add(r, 'x10', f'wage €{wage:,.0f} is ~10x below the range €{lo:,.0f}-{hi:,.0f}: old import bug?',
                    f'Loon = {wage * 10:,.0f}')
            elif wage < lo / (WAGE_LOW_TOL_YOUNG if int(_f(r['Leeftijd'], 20)) < 24 else WAGE_TOL):
                add(r, 'wage_low', f'wage €{wage:,.0f} < min €{lo:,.0f} for these skills')

        if tsi > 0 and pos != 'K' and gk < KEEPER_MIN_GK:
            tlo, thi = tsi_range(r)
            if not (tlo / 1.05 <= tsi <= thi * 1.05):
                add(r, 'tsi', f'TSI {tsi:,.0f} outside {tlo:,.0f}-{thi:,.0f} (form {TSI_FORM[0]:g}-{TSI_FORM[1]:g})')

        s = {k: _f(r[k], 1.0) for k in OUTFIELD}
        if pos in ('WTM', 'NW') and s['WI'] < 8 and s['PM'] >= s['WI'] + 5:
            add(r, 'position', f"{pos} with winger {s['WI']:g} and playmaking {s['PM']:g}: looks like an inner midfielder")
        if pos in ('NFW', 'PNF') and s['SC'] < max(s['PM'], s['Pas']) - 2:
            add(r, 'position', f"{pos} with scoring {s['SC']:g} below playmaking/passing: DFW or IM?")
        if pos in ('NCD', 'OCD', 'NWB', 'SHWB') and s['DE'] < max(s['PM'], s['WI'], s['SC']) - 2:
            add(r, 'position', f"{pos} with defending {s['DE']:g} below another skill: not a defender?")

    # duplicates: same player (PlayerID, or name when there is no PlayerID) + age + days, keep the newest row
    pid = pd.to_numeric(df['PlayerID'], errors='coerce').fillna(0) if 'PlayerID' in df.columns else pd.Series(0, index=df.index)
    key = pd.Series([f'id{int(p)}' if p > 0 else f'name:{str(n).strip().lower()}'
                     for p, n in zip(pid, df['Speler'])], index=df.index)
    for _, g in df.assign(_key=key).groupby(['_key', 'Leeftijd', 'dag(en)']):
        if len(g) > 1:
            for _, r in g.sort_values('id').iloc[:-1].iterrows():
                add(r, 'duplicate', f'same player/age/days as row {g["id"].max()}', 'delete (keep newest)')
    return pd.DataFrame(issues)


def _load_turso_from_keychain():
    """Same as main.py: read the Turso credentials from the macOS Keychain when they aren't in the
    environment, so the script checks the same database as the app (not the empty local SQLite)."""
    import os
    import subprocess
    if os.environ.get('TURSO_AUTH_TOKEN') and os.environ.get('TURSO_DATABASE_URL'):
        return
    try:
        get = lambda s: subprocess.check_output(['security', 'find-generic-password', '-a', 'tooltrick', '-s', s, '-w'],
                                                stderr=subprocess.DEVNULL).decode().strip()
        token, url = get('TURSO_AUTH_TOKEN'), get('TURSO_DATABASE_URL')
        if token:
            os.environ['TURSO_AUTH_TOKEN'] = token
        if url:
            os.environ['TURSO_DATABASE_URL'] = url
    except Exception:
        pass   # not on macOS or not in the Keychain: falls back to local SQLite


def load(csv_path):
    if csv_path:
        df = pd.read_csv(csv_path).rename(columns={
            'Name': 'Speler', 'Position': 'Positie', 'Specialty': 'Specialiteit', 'Age': 'Leeftijd',
            'Days': 'dag(en)', 'Wage': 'Loon', 'Source': 'source'})
        if 'id' not in df.columns:
            df.insert(0, 'id', range(1, len(df) + 1))
        return df, None
    _load_turso_from_keychain()
    from data_layer import get_db_connection, DB_STATUS
    conn = get_db_connection()
    print(f"Database: {DB_STATUS.get('backend')} {DB_STATUS.get('detail') or ''}".strip())
    cur = conn.cursor()
    cur.execute('SELECT * FROM reference_players;')
    cols = [c[0] for c in cur.description]
    return pd.DataFrame(cur.fetchall(), columns=cols), conn


def apply_fixes(conn, df, issues, cats, ids):
    stamp = pd.Timestamp.now().strftime('%Y%m%d_%H%M%S')
    backup = f'reference_players_backup_{stamp}.csv'
    df.to_csv(backup, index=False)
    print(f'Backup of all {len(df)} rows: {backup}')
    cur = conn.cursor()
    n = 0
    for _, i in issues[issues['category'].isin(cats)].iterrows():
        rid = int(i['id'])
        if i['category'] == 'keeper':
            cur.execute('UPDATE reference_players SET Positie=? WHERE id=?;', ('K', rid))
        elif i['category'] == 'abroad':
            cur.execute('UPDATE reference_players SET "Foreign"=1 WHERE id=?;', (rid,))
        elif i['category'] == 'x10':
            cur.execute('UPDATE reference_players SET Loon=Loon*10.0 WHERE id=?;', (rid,))
        elif i['category'] == 'krona':
            cur.execute('UPDATE reference_players SET Loon=Loon/10.0 WHERE id=?;', (rid,))
        elif i['category'] in ('duplicate', 'no_skills'):
            cur.execute('DELETE FROM reference_players WHERE id=?;', (rid,))
        else:
            continue
        n += 1
    if 'delete' in cats:
        for rid in ids:
            cur.execute('DELETE FROM reference_players WHERE id=?;', (int(rid),))
            n += 1
    conn.commit()
    print(f'{n} change(s) written.')
    try:
        from data_layer import get_reference_players_df
        get_reference_players_df.clear()
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--csv', help='check an exported CSV instead of the database (report only)')
    ap.add_argument('--fix', default='', help='comma list: keeper, abroad, krona, x10, duplicate, no_skills, delete')
    ap.add_argument('--ids', default='', help='row ids for --fix delete, comma separated')
    ap.add_argument('--out', default='reference_issues.csv')
    a = ap.parse_args()

    df, conn = load(a.csv)
    if df.empty:
        sys.exit('The reference table is empty in this database. If the app uses Turso, set '
                 'TURSO_DATABASE_URL / TURSO_AUTH_TOKEN (or store them in the Keychain like main.py does).')
    issues = check(df)
    if issues.empty:
        print(f'{len(df)} rows checked: no issues found.')
        return
    issues.to_csv(a.out, index=False)
    print(f'{len(df)} rows checked, {issues["id"].nunique()} with issues -> {a.out}')
    print(issues['category'].value_counts().to_string())
    if 'source' in df.columns:
        src = df['source'].fillna('(none)')
        flagged = set(issues['id'])
        tab = pd.DataFrame({'rows': src.value_counts(),
                            'with issues': src[df['id'].isin(flagged)].value_counts()}).fillna(0).astype(int)
        print('\nBy source (where the row came from):')
        print(tab.to_string())

    cats = [c.strip() for c in a.fix.split(',') if c.strip()]
    if not cats:
        print('\nReport only. Nothing changed. Use --fix to apply fixes.')
        return
    if conn is None:
        sys.exit('--fix only works on the database, not on a CSV.')
    ids = [i for i in a.ids.split(',') if i.strip()]
    if 'delete' in cats and not ids:
        sys.exit('--fix delete needs --ids.')
    apply_fixes(conn, df, issues, cats, ids)
    conn.close()


if __name__ == '__main__':
    main()