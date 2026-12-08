"""Extra tests: admin-only target skills, Portal wages in the Import, the real-player
profile and solved/real players, the keeper check, and keeping changes for good on the Reference page."""
import asyncio
import datetime as dt
import re
import pandas as pd
from nicegui import ui
from nicegui.testing import User
import pytest


@pytest.fixture(autouse=True)
def _no_leftover_import():
    """Every test starts without an unfinished import from an earlier test (the Import page would bring it back,
    and a test could then click the old preview while its new file is still being read)."""
    try:   # (straight in the database: loading the Import page here, before the app, broke the page routes)
        from data_layer import set_user_pref
        set_user_pref('admin', 'import_draft', None)
    except Exception:
        pass
    yield



# ── from config_admin ────────────────────────────────────────────────────────────
async def _login(user, name, pw):
    await user.open('/config')
    try:
        user.find('Username').type(name); user.find('Password').type(pw); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/config')
    except AssertionError:
        pass


async def test_admin_can_change_target_skills(user: User):
    import data_layer
    data_layer.init_user_db()
    await _login(user, 'admin', 'hattrick123')
    await user.should_see('Save as Target for this Age / Position')
    await user.should_not_see('only the admin can change')


async def test_other_user_only_views_target_skills(user: User):
    import data_layer
    data_layer.init_user_db()
    data_layer.register_user('viewer_test', 'pw12345')
    await _login(user, 'viewer_test', 'pw12345')
    await user.should_see('only the admin can change the target skills')
    await user.should_see('Full Age Curve Preview')
    await user.should_not_see('Save as Target for this Age / Position')


# ── from import_portal ────────────────────────────────────────────────────────────
CSV = ('Nationality,Name,PlayerID,Specialty,Injuries ,Transfer-listed,Age,Days,TSI,Experience,Leadership,Form,Stamina,'
       'Matches for the national team,Matches for the national U21 team\n'
       'Netherlands,Eberhart van den Herik,496377030,Head,,,20,103,91600,5,4,7,8,0,5\n'
       'Netherlands,Fouad Abaragh,495795465,Unpredictable,,,21,1,92590,6,4,8,8,0,5\n')


async def test_portal_wage_update_rules(user: User):   # (user: the app is loaded first)
    import page_import as P
    row = {'dag(en)': 10}
    info = {'wage': 16070, 'wage_text': '16,070 €', 'foreign': False, 'updated': dt.date(2026, 11, 5)}
    assert P.portal_wage_update(row, info, today=dt.date(2026, 11, 11)) == ({'Loon': 16070.0, 'Foreign': 0}, '')
    # a Portal page from before his last birthday: the wage may have changed since
    upd, why = P.portal_wage_update(row, dict(info, updated=dt.date(2026, 10, 20)), today=dt.date(2026, 11, 11))
    assert upd is None and 'before his last birthday' in why
    assert P.portal_wage_update(row, {'wage_text': ''})[0] is None


async def test_import_wages_from_portal(user: User, monkeypatch):
    import requests
    from nicegui.elements.upload_files import SmallFileUpload
    import data_layer
    import ht_paste as HP
    data_layer.init_user_db()
    calls = []

    class R:
        def __init__(self, text): self.text = text
        def raise_for_status(self): pass

    def fake_get(url, **kw):
        calls.append(url)
        pid = re.search(r'playerID=(\d+)', url).group(1)
        if pid == '495795465':
            return R('<html>He was last seen having a pint at the local pub</html>')
        return R(f'PORTAL {pid}')

    def fake_parse(text):   # (self-contained: a parsed Portal page instead of a saved HTML file)
        m = re.match(r'PORTAL (\d+)', text or '')
        if not m:
            return None
        return {'name': 'x', 'id': int(m.group(1)), 'wage': 16070, 'wage_text': '160,700 kr', 'foreign': False,
                'updated': dt.date.today(), 'last_slot': 'IM', 'last_match_date': dt.date.today()}
    import page_import as P
    monkeypatch.setattr(HP, 'parse_portal', fake_parse)
    monkeypatch.setattr(requests, 'get', fake_get)
    monkeypatch.setattr(P, 'PORTAL_ROUNDS', 2)        # (the unknown player is tried twice, without the long wait)
    monkeypatch.setattr(P, 'PORTAL_ROUND_WAIT', 0.1)
    monkeypatch.setattr(P, 'PORTAL_OPEN_WAIT', 0.05)
    monkeypatch.setattr(P, 'PORTAL_POPUP_IDLE', 1)
    monkeypatch.setattr(P, 'PORTAL_RETRY_PAUSE', 0.05)

    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('nt.csv', 'text/csv', CSV.encode())])
    await user.should_see('2 players parsed')
    user.find('🌐 Wage & position from Hattrick Portal').click()
    for _ in range(40):
        await asyncio.sleep(0.5)
        try:
            await user.should_see('1 wage(s), 1 position(s) filled. 1 not filled', retries=1); break
        except AssertionError:
            pass
    await user.should_see('1 wage(s), 1 position(s) filled. 1 not filled')
    await user.should_see('🔗 Fouad Abaragh')            # a link to open his Portal page
    t = [e for e in user.find(ui.table).elements if not e.is_deleted][0]
    herik = [r for r in t.rows if r.get('Speler') == 'Eberhart van den Herik'][0]
    assert herik['Loon'] == 16070.0 and herik['Foreign'] == 0 and 'Loon' not in herik['_missing']
    assert herik['Positie'] == 'NIM' and 'Positie' not in herik['_missing'] and herik['_pos_from_match']
    aba = [r for r in t.rows if r.get('Speler') == 'Fouad Abaragh'][0]
    assert 'Loon' in aba['_missing']
    assert any('496377030' in c for c in calls)
    assert sum('495795465' in c and 'hattid' not in c for c in calls) == 1   # hidden: one Portal request, then left to
    # your browser (and then Hattid, the fallback, once)


async def test_portal_position_and_stale_rule(user: User):   # (user: the app is loaded first)
    import page_import as P
    import ht_paste as HP
    page = ('Jan Test (496377030)\n19 years and 50 days\nTotal Skill Index (TSI):\t62,500\nWage:\t15,940 €/week\n'
            'Last match:\t11/1/2026\nRating:\t********\nPosition:\tMiddle Central Defender (91′)\n')
    info = HP.parse_portal(page)
    assert info['last_slot'] == 'CD' and info['last_match_date'] == dt.date(2026, 11, 1)
    # the same on the HTML page the app loads (rows like the Portal's: label cell, value cell)
    html = ('<html><body><h1>Jan Test (472505663)</h1><p>30 years and 92 days</p><table>'
            '<tr><td>Total Skill Index (TSI):</td><td>160,020</td></tr>'
            '<tr><td>Last match:</td><td><a href="x">10/25/2026</a></td></tr>'
            '<tr><td>Position:</td><td>Middle Forward (92&prime;)</td></tr>'
            '<tr><td>Wage:</td><td>50,748 €/week</td></tr></table></body></html>')
    hi = HP.parse_portal(html)
    assert hi['last_slot'] == 'FW' and hi['last_match_date'] == dt.date(2026, 10, 25) and hi['wage']
    assert [HP.portal_slot(t) for t in ('Keeper', 'Left back', 'Right winger', 'Middle inner midfield', 'Left forward')] \
        == ['GK', 'WB', 'W', 'IM', 'FW']
    upd, _ = P.portal_position_update({}, info, today=dt.date(2026, 11, 13))
    assert upd['Positie'] == 'NCD' and upd['_lm_slot'] == 'CD'
    assert P.portal_position_update({}, info, today=dt.date(2027, 3, 1))[0] is None      # too long ago
    fw = {'last_slot': 'FW', 'last_pos_text': 'Middle forward', 'last_match_date': dt.date(2026, 11, 10)}
    assert P.portal_position_update({'Specialiteit': 'Powerful'}, fw, today=dt.date(2026, 11, 13))[0]['Positie'] == 'PNF'
    assert P.portal_position_update({'Specialiteit': 'Technical'}, fw, today=dt.date(2026, 11, 13))[0]['Positie'] == 'DFW'
    wb = {'last_slot': 'WB', 'last_pos_text': 'Left back', 'last_match_date': dt.date(2026, 11, 10)}
    assert P.portal_position_update({}, wb, today=dt.date(2026, 11, 13))[0]['Positie'] == 'NWB'
    assert P.portal_position_update({}, dict(wb, tracker_skills={'SH': (14, 0.0)}), today=dt.date(2026, 11, 13))[0]['Positie'] == 'SHWB'
    # no days in the file: the Portal page's own age decides whether the page is from before his birthday
    w = {'wage': 16070, 'wage_text': '16,070 €', 'days': 50, 'updated': dt.date(2026, 11, 1)}
    assert P.portal_wage_update({'dag(en)': 0}, w, today=dt.date(2026, 11, 13))[0] == {'Loon': 16070.0, 'Foreign': 0}
    assert P.portal_wage_update({'dag(en)': 0}, dict(w, days=5), today=dt.date(2026, 11, 13))[0] is None


async def test_roster_excel_export_reimports(user: User):   # (user: the app is loaded first)
    import io
    import pandas as pd
    import page_roster as R
    from data_layer import import_nt_players_csv
    df = pd.DataFrame([dict(PlayerID=496377030, Speler='Jan Test', Nationality='Netherlands', Positie='NIM', Leeftijd=19,
                            **{'dag(en)': 50}, Specialiteit='Head', Vorm=7, Conditie=6.5, TSI=91432, Loon=16070, HTMS=1000,
                            HTMS28=2000, GK=1, DE=8.3, PM=14.6, WI=4, Pas=7, SC=5, SH=3)])
    data = R.players_to_xlsx(df)
    assert data[:2] == b'PK'                                  # a real .xlsx (zip) file
    back = import_nt_players_csv(pd.read_excel(io.BytesIO(data)), 'admin')
    r = back.iloc[0]
    assert (r['Speler'], r['Positie'], int(r['PlayerID']), int(r['TSI']), int(r['Loon']), float(r['PM'])) == \
        ('Jan Test', 'NIM', 496377030, 91432, 16070, 14.6)
    assert r['_missing'] == ''


# ── from real_profile ────────────────────────────────────────────────────────────
def _ref(rows):
    cols = ['Speler', 'Positie', 'Leeftijd', 'TSI', 'Loon', 'GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'source']
    return pd.DataFrame(rows, columns=cols)


async def test_real_profile_average_and_filters(user: User):   # (user: the app is loaded first)
    import ht_extras as X
    rows = [[f'cd{i}', 'NCD', 30, 90000, 30000, 1, 16, 12, 4, 8, 3, 'bulk_csv'] for i in range(8)]
    rows += [[f'kp{i}', 'NCD', 30, 90000, 30000, 17, 9, 2, 1, 3, 2, 'bulk_csv'] for i in range(5)]      # keepers filed as CD
    rows += [['solved', 'NCD', 30, 90000, 30000, 1, 19.4, 3.2, 4, 8, 3, 'all_outcomes']]               # a solver's estimate
    rows += [['autocalc', 'NCD', 30, 90000, 30000, 1, 19, 3, 4, 8, 3, 'import_autocalc']]              # Import auto-calculated
    rows += [['old_imp', 'NCD', 30, 90000, 30000, 1, 19.4, 3.2, 4, 8, 3, 'import_preview']]            # old import, decimals
    rows += [[f'young{i}', 'NCD', 20, 50000, 9000, 1, 11, 7, 3, 5, 3, 'bulk_csv'] for i in range(8)]   # other age group
    rp = X.real_profile(_ref(rows), 'NCD', 31)
    assert rp['n'] == 8 and rp['DE'] == 16.5 and rp['PM'] == 12.5 and rp['SC'] == 3.5
    assert X.real_profile(_ref(rows), 'NCD', 21)['DE'] == 11.5
    assert X.real_profile(_ref(rows[:7]), 'NCD', 30) is None                                            # fewer than 8
    assert X.real_profile(None, 'NCD', 30) is None


async def test_htp_decimals_count_as_real(user: User):
    import ht_extras as X
    rows = [[f'htp{i}', 'NFW', 30, 400000, 50000, 1, 6.0, 13.2, 10.61, 14.09, 17.89, 'bulk_csv'] for i in range(8)]
    rp = X.real_profile(_ref(rows), 'NFW', 30)
    assert rp['n'] == 8 and abs(rp['SC'] - 17.89) < 1e-9 and rp['DE'] == 6.5      # HTP decimal as is, whole level + 0.5
    assert X.skills_known('bulk_csv', [6, 13.2, 10.61, 14.09, 17.89])
    assert not X.skills_known('autosolver', [6, 13, 10, 14, 17])
    assert not X.skills_known('import_preview', [6, 13.2, 10, 14, 17]) and X.skills_known('import_preview', [6, 13, 10, 14, 17])
    assert X.skills_known('manual', [6.2, 13, 10, 14, 17]) and not X.skills_known('manual_estimate', [6, 13, 10, 14, 17])


async def test_reference_check_flags_keepers(user: User):
    import ref_check as RC
    df = pd.DataFrame([dict(id=1, Speler='Kp', Positie='NCD', Leeftijd=30, **{'dag(en)': 10}, TSI=90000, Loon=30000,
                            GK=17, DE=9, PM=2, WI=1, Pas=3, SC=2, SH=5, source='bulk_csv', Foreign=0)])
    rows, _, n, _ = RC.check_reference(df)
    assert n == 1 and any('keeper' in r['kinds'] for r in rows)


# ── from keep_undo ────────────────────────────────────────────────────────────
async def test_reestimate_undo_ignores_check_removals_and_keep_forgets(user: User):
    import data_layer as D
    D.init_user_db()
    conn = D.get_db_connection(); cur = conn.cursor()
    cur.execute('CREATE TABLE IF NOT EXISTS reference_backup (id INTEGER PRIMARY KEY AUTOINCREMENT, batch TEXT NOT NULL, '
                'ref_id INTEGER NOT NULL, data_json TEXT, saved_at TEXT);')
    cur.execute("DELETE FROM reference_backup WHERE batch IN ('2026-11-11T10:00:00', 'dedupe-20261111120000');")
    cur.execute("INSERT INTO reference_backup (batch, ref_id, data_json) VALUES ('2026-11-11T10:00:00', 1, '{}');")
    cur.execute("INSERT INTO reference_backup (batch, ref_id, data_json) VALUES ('dedupe-20261111120000', 2, '{}');")
    conn.commit(); conn.close()
    assert D.last_reference_reestimate()[0] == '2026-11-11T10:00:00'      # not the later 'dedupe-…' removal batch
    D.forget_reference_backup('2026-11-11T10:00:00')
    D.forget_reference_backup('dedupe-20261111120000')
    last = D.last_reference_reestimate()
    assert last is None or last[0] != '2026-11-11T10:00:00'


# ── How it works page ─────────────────────────────────────────────────────────────────────────────────────────
async def test_how_it_works_page(user: User):
    import data_layer
    data_layer.init_user_db()
    await user.open('/how-it-works')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/how-it-works')
    except AssertionError:
        pass
    await user.should_see('How Tooltrick calculates')
    await user.should_see('Back to Tooltrick')


async def test_how_it_works_numbers_match_the_engine(user: User):
    import page_howto as P
    import ht_engine as H
    p = {'Speler': 'X', 'Positie': 'NFW', 'Leeftijd': 30, 'dag(en)': 90, 'Specialiteit': 'Quick', 'Vorm': 5, 'Conditie': 8,
         'GK': 1, 'DE': 4, 'PM': 6, 'WI': 7, 'Pas': 12, 'SC': 17, 'SH': 3, 'TSI': 160590, 'Loon': 50748, 'Foreign': 1}
    age, sk, form, stam = P.example_values(p)
    assert sk['SC'] == 17.5 and form == 5.5
    lo, hi = P._tsi_range(p)
    assert lo < H.calculate_tsi_for_form(age, form, stam, *[sk[k] for k in P.K6]) < hi and lo < 160590 < hi
    w = P.wage_parts(p)
    assert abs(w['cur'] - H._tsi_wage_exact(age, 'Quick', 6, 7, *[sk[k] for k in P.K6], sk['SH'])[1]) < 1e-6
    html = P.all_sections(p)
    assert 'Lowest – highest with his levels' in html and 'The Unwritten Manual' in html
    assert 'NLD Score Predictor' in html and 'NLD TC / TS Predictor' in html and 'NLD HT Predictor' in html


async def test_import_steps_portal_before_autocalc(user: User):
    """Auto-calculate reminds you of step 1 (wage and position from the Portal) while that can still help."""
    from nicegui.elements.upload_files import SmallFileUpload
    import data_layer
    data_layer.init_user_db()
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('nt.csv', 'text/csv', CSV.encode())])
    await user.should_see('2 players parsed')
    await user.should_see('Fill in what the file is missing, in this order:')
    user.find('🧮 Auto-calculate missing values').click()
    await user.should_see('🌐 Step 1 first?')
    user.find('Calculate anyway').click()
    for _ in range(60):
        await asyncio.sleep(0.5)
        try:
            await user.should_see('Auto-calculated', retries=1); break
        except AssertionError:
            pass
    await user.should_see('Auto-calculated')


def test_position_specialty_roles():
    from ht_engine import refine_position_by_specialty as R, position_from_match as M
    assert R('NFW', 'Powerful') == 'PNF' and R('PNF', 'Quick') == 'NFW' and R('PNF', None) == 'NFW'
    assert R('PDIM', 'Head') == 'NIM' and R('PDIM', 'Powerful') == 'PDIM'
    assert R('NWB', 'Quick', sh=12) == 'SHWB' and R('SHWB', None, sh=4) == 'NWB' and R('NWB', None) == 'NWB'
    assert R('TDFW', 'Technical') == 'DFW' and R('NCD', 'Powerful') == 'NCD'
    assert [M('FW', s) for s in ('Powerful', 'Technical', 'Quick', None)] == ['PNF', 'DFW', 'NFW', 'NFW']
    assert M('FW', 'Powerful', 'Defensive forward') == 'DFW'
    assert M('IM', 'Powerful') == 'NIM' and M('IM', 'Powerful', 'Defensive inner midfield') == 'PDIM'
    assert M('IM', 'Quick', 'Offensive inner midfield') == 'OIM-Q' and M('WB', 'Powerful') == 'NWB'
    assert M('CD', 'Powerful') == 'NCD' and M('GK', None) == 'K'


async def test_import_refines_general_positions(user: User):
    from nicegui.elements.upload_files import SmallFileUpload
    import data_layer
    data_layer.init_user_db()
    csv = ('Name,PlayerID,Category,Specialty,Age,Days,TSI,Salary,Form,Stamina,Keeper,Defending,Playmaking,Winger,Passing,Scoring,Set Pieces\n'
           'Piet Kracht,9001,Forward,Powerful,22,10,90000,20000,7,8,,,,,,,\n'
           'Jan Techniek,9002,Forward,Technical,22,10,90000,20000,7,8,,,,,,,\n'
           'Kees Midden,9003,Inner Midfielder,Powerful,22,10,90000,20000,7,8,,,,,,,\n'
           'Wim Vrijetrap,9004,Wing back,Quick,22,10,90000,20000,7,8,1,15,8,13,6,2,13\n'
           'Bas Gewoon,9005,Forward,Quick,22,10,90000,20000,7,8,,,,,,,\n')
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('cat.csv', 'text/csv', csv.encode())])
    await user.should_see('5 players parsed')
    t = [e for e in user.find(ui.table).elements if not e.is_deleted][0]
    pos = {r['Speler']: r['Positie'] for r in t.rows}
    assert pos == {'Piet Kracht': 'PNF', 'Jan Techniek': 'DFW', 'Kees Midden': 'NIM', 'Wim Vrijetrap': 'SHWB',
                   'Bas Gewoon': 'NFW'}, pos


async def test_portal_position_from_nt_lists(user: User):   # (user: the app is loaded first)
    """The NT lists on his Portal tracker page name his position ('… 5. NFW, E. PNF …'): Hermanus Snelders is a PNF."""
    import page_import as P
    import ht_paste as HP
    page = ('Hermanus Snelders (496135085)\n21 years and 10 days\nTotal Skill Index (TSI):\t95,000\nWage:\t20,000 €/week\n'
            'Suitable for the requirements: NT Onder 24 Algemeen, NT Alle veldspelers. '
            'Included in the lists: 41 WC 5. NFW, E. PNF, 0 EK selectie.\n'
            'Last match:\t11/8/2026\nPosition:\tMiddle inner midfield (90′)\n')
    info = HP.parse_portal(page)
    assert info['list_positions'] == ['NFW', 'PNF']
    upd, _ = P.portal_position_update({'Specialiteit': 'Powerful', 'Positie': 'NIM', '_pos_from_match': True}, info,
                                      today=dt.date(2026, 11, 14))
    assert upd['Positie'] == 'PNF' and upd['_pos_from_list']          # the lists beat his last match (IM)
    assert P.portal_position_update({'Specialiteit': ''}, info, today=dt.date(2026, 11, 14))[0]['Positie'] == 'NFW'
    assert HP.list_positions('U21 WC: 3. NIM, 2. PDIM') == ['NIM', 'PDIM'] and HP.list_positions('NT EK selectie') == []


TEAM_TABLE = """Players
Player name		Specialty	Form	Sta	Loy	Exp	Matches 		Avg. Stars	Max
Central Defender
Michiel Venemans   		 Technical	7	6	20	2	6 (88')		3.5	3.5
Rick Berlage   		 Powerful	5	7	20	4	6 (97')		3	3
No Matches
Jac Baan   			5	5	20	2
"""


async def test_weekly_changes_page(user: User):
    """📅 Weekly changes: a pasted team table updates form and stamina, the table and markup show the changes,
    Keep as new start puts them in the roster, and the page opens."""
    import page_weekly as W
    from data_layer import get_db_connection, load_user_db
    rows = W.parse_paste(TEAM_TABLE)
    assert {r['name']: (r['form'], r['stam']) for r in rows} == {'Michiel Venemans': (7, 6), 'Rick Berlage': (5, 7), 'Jac Baan': (5, 5)}
    start = {'Michiel Venemans': dict(pid=1, pos='NCD', tsi=20000, wage=9000, form=6, stam=6),
             'Rick Berlage': dict(pid=2, pos='NCD', tsi=30000, wage=12000, form=6, stam=7),
             'Someone Else': dict(pid=3, pos='NIM', tsi=10000, wage=5000, form=5, stam=5)}
    upd, extra = W.match_update(start, rows + [dict(pid=1, tsi=23000)])
    _mv = {k: v for k, v in upd['Michiel Venemans'].items() if k != 'spec'}     # (the table's specialty comes along too)
    assert extra == ['Jac Baan'] and _mv == {'form': 7, 'stam': 6, 'pid': 1, 'tsi': 23000}
    cmp = {r['name']: r for r in W.compare(start, upd)}
    assert cmp['Michiel Venemans']['d_form'] == 1 and cmp['Michiel Venemans']['d_tsi'] == 3000
    assert cmp['Rick Berlage']['d_form'] == -1 and cmp['Rick Berlage']['d_tsi'] == 0
    assert cmp['Someone Else']['updated'] is False and cmp['Someone Else']['d_tsi'] is None
    for r in cmp.values():
        r['pid'] = start[r['name']]['pid']
    ml = W.markup('France NT 2026', '05-11-2026', '12-11-2026', list(cmp.values()))
    # only what changed stands out: the new level in bold with ▲ / ▼; unchanged: just the number, no symbol
    # the arrow in its own column; the wage without its change (that stays on the page)
    assert '[playerid=1]' in ml and '6 → [b]7[/b][/td][td]▲[/td]' in ml and '[b]+3,000[/b][/td][td]▲[/td]' in ml
    assert '6 → [b]5[/b][/td][td]▼[/td]' in ml and '± Wage' not in ml and '€9,000[/td][/tr]' in ml
    assert ml.count('[tr]') == 4 and '[td]6[/td]' in ml and '[td][/td]' in ml and '●' not in ml and ' =' not in ml
    assert '€9,000' in ml and '🎂' not in ml and ml.count('[table]') == 1 and ml.count('[/table]') == 1
    prev = W.markup_preview(ml)
    assert '<table>' in prev and '<th>' in prev and '€9,000' in prev and '[' not in prev and '<br><tr>' not in prev
    # the roster holds stamina 7.4 = level 7: the update's 7 is no change (no ▼)
    c2 = W.compare({'A': dict(stam=7.4, form=6.9, tsi=100, wage=1000.4)}, {'A': dict(stam=7, form=6, tsi=120, wage=1000)})[0]
    assert (c2['d_stam'], c2['d_form'], c2['d_tsi'], c2['d_wage']) == (0, 0, 20, 0)
    assert '[money]' not in ml and '🎂' not in ml                  # only tags Hattrick knows, no cake
    # a roster stamina of 6.4 is level 6: an update of 6 is no change
    assert W.compare({'X': dict(stam=6.4, form=7.2, tsi=1000)}, {'X': dict(stam=6, form=7, tsi=1100)})[0]['d_stam'] == 0
    html = W.table_html(list(cmp.values()))
    assert '20,000 →' in html and '+3,000' in html and 'rup' in html and 'rdn' in html
    # Keep as new start: the new values go into the roster (and the old row into his history)
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='wk_test'")
    conn.execute("INSERT INTO skills_data (username, Speler, PlayerID, TSI, Loon, Vorm, Conditie) VALUES ('wk_test', 'Michiel Venemans', 1, 20000, 9000, 6, 6)")
    conn.commit(); conn.close()
    load_user_db.clear()
    start['Michiel Venemans']['stam'] = 6.6
    assert W.keep_in_roster('wk_test', start, {'Michiel Venemans': upd['Michiel Venemans']}) == 1
    r = load_user_db('wk_test').iloc[0]
    assert (int(r['TSI']), int(r['Vorm']), int(r['Loon'])) == (23000, 7, 9000)
    assert float(r['Conditie']) == 6.0          # level 6 both times: the row's own value is kept (not set to 6 again)
    conn = get_db_connection(); conn.execute("DELETE FROM skills_data WHERE username='wk_test'"); conn.commit(); conn.close()
    # the page
    await user.open('/weekly')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/weekly')
    except AssertionError:
        pass
    await user.should_see('Watchlist and update')
    await user.should_see('Paste update')


async def test_weekly_compare_from_an_older_week(user: User):   # (user: the app is loaded first)
    """The differences can be counted from an older saved week; by default from last week."""
    import page_weekly as W
    start = {'A': dict(pid=1, pos='NCD', tsi=1100, wage=100, form=6, stam=7)}
    snaps = {}
    W.add_snapshot(snaps, '31-10-2026', {'A': dict(tsi=1000, wage=100, form=5, stam=7)})
    W.add_snapshot(snaps, '07-11-2026', start)
    assert W.snapshot_keys(snaps) == ['07-11-2026', '31-10-2026']
    upd = {'A': dict(tsi=1200, form=7, stam=7)}
    last = W.compare(W.base_for(snaps, '07-11-2026', start), upd)[0]
    older = W.compare(W.base_for(snaps, '31-10-2026', start), upd)[0]
    assert (last['d_tsi'], last['d_form']) == (100, 1) and (older['d_tsi'], older['d_form']) == (200, 2)
    assert W.base_for(snaps, '31-10-2026', start)['A']['pos'] == 'NCD'      # position from the current list
    start['A']['tsi'] = 5                                                  # a snapshot is a copy
    assert snaps['07-11-2026']['A']['tsi'] == 1100
    for i in range(40):
        W.add_snapshot(snaps, (dt.date(2026, 1, 1) + dt.timedelta(days=7 * i)).strftime('%d-%m-%Y'), start)
    assert len(snaps) == W.MAX_SNAPSHOTS          # only the newest weeks are kept



async def test_weekly_markup_fits_hattrick_posts(user: User):   # (user: the app is loaded first)
    """A long watchlist is split into posts that each stay within Hattrick's 3,000 characters."""
    import page_weekly as W
    start = {f'Speler Nummer {i:02d}': dict(pid=490000000 + i, pos='NIM', tsi=100000 + i, wage=20000, form=6, stam=8)
             for i in range(40)}
    upd = {n: dict(tsi=v['tsi'] + 5000, form=7, stam=8, wage=20000) for n, v in start.items()}
    rows = W.compare(start, upd)
    for r in rows:
        r['pid'] = start[r['name']]['pid']
    parts = W.markup_parts('Romania U21', '07-11-2026', '14-11-2026', rows)
    assert len(parts) >= 2 and all(len(p) <= W.HT_POST_LIMIT for p in parts)
    assert sum(p.count('[tr]') - 1 for p in parts) == 40                 # every player once (minus the header rows)
    assert all(p.count('[table]') == 1 and '(1/' in parts[0] for p in parts)
    assert W.markup_parts('X', 'a', 'b', rows[:3]) == [W.markup('X', 'a', 'b', rows[:3])]   # short: one post


async def test_import_progress_is_kept(user: User):
    """An unconfirmed import is saved: after a reload (or a sleeping laptop) the rows, with what was filled in,
    come back; 'Start over' and a confirmed import clear it."""
    import numpy as np
    import page_import as P
    from nicegui.elements.upload_files import SmallFileUpload
    import data_layer
    data_layer.init_user_db()
    P.save_draft('draft_test', [{'Speler': 'A', 'TSI': np.int64(5), 'Loon': float('nan'), '_row_id': 'pid_1'}], ['pid_1'], 'x.csv')
    d = P.load_draft('draft_test')
    assert d['rows'][0]['TSI'] == 5 and d['selected'] == ['pid_1'] and d['file'] == 'x.csv'
    P.clear_draft('draft_test')
    assert P.load_draft('draft_test') is None
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('nt.csv', 'text/csv', CSV.encode())])
    await user.should_see('2 players parsed')
    await user.open('/import')                                  # the page reloads
    await user.should_see('Your unfinished import is back')
    await user.should_see('2 players parsed')
    user.find('Start over').click()
    await user.should_see('No file uploaded yet')
    assert P.load_draft('admin') is None


async def test_roster_remove_own_players(user: User):   # (user: the app is loaded first)
    """Players can be removed from your own roster (one, several or all); other users and the Reference DB stay."""
    from data_layer import get_db_connection, load_user_db, delete_players, delete_my_roster
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username IN ('rm_test', 'rm_other')")
    for u, n in (('rm_test', 'P1'), ('rm_test', 'P2'), ('rm_test', 'P3'), ('rm_other', 'P1')):
        conn.execute("INSERT INTO skills_data (username, Speler, TSI) VALUES (?, ?, 1000)", (u, n))
    conn.commit(); conn.close()
    load_user_db.clear()
    assert delete_players('rm_test', ['P1', 'P2']) == 2
    assert load_user_db('rm_test')['Speler'].tolist() == ['P3'] and len(load_user_db('rm_other')) == 1
    assert delete_my_roster('rm_test') == 1 and load_user_db('rm_test').empty and len(load_user_db('rm_other')) == 1
    conn = get_db_connection(); conn.execute("DELETE FROM skills_data WHERE username='rm_other'"); conn.commit(); conn.close()


async def test_admin_compare_player_between_users(user: User):   # (user: the app is loaded first)
    """Account & users (admin): the same player in two users' rosters side by side, ⚠️ where they differ."""
    import page_users as U
    from data_layer import get_db_connection, players_in_several_rosters, player_across_users
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username IN ('cmp_a', 'cmp_b')")
    conn.execute("INSERT INTO skills_data (username, Speler, PlayerID, TSI, Vorm, Specialiteit, DE) VALUES ('cmp_a', 'Cmp Speler', 7, 430080, 7, 'None', 3.15)")
    conn.execute("INSERT INTO skills_data (username, Speler, PlayerID, TSI, Vorm, Specialiteit, DE) VALUES ('cmp_b', 'Cmp Speler', 7, 430080, 7.5, 'Unpredictable', 4.69)")
    conn.commit(); conn.close()
    assert players_in_several_rosters(2)['Cmp Speler'] == ['cmp_a', 'cmp_b']
    rows = {r['field'].replace('⚠️ ', ''): r for r in U.compare_rows(player_across_users('Cmp Speler'), ['cmp_a', 'cmp_b'])}
    assert rows['Vorm']['_diff'] and rows['Vorm']['field'] == '⚠️ Vorm' and (rows['Vorm']['u_0'], rows['Vorm']['u_1']) == ('7.00', '7.50')
    assert rows['Specialiteit']['u_0'] == 'None' and rows['Specialiteit']['_diff']
    assert not rows['TSI']['_diff'] and rows['TSI']['u_0'] == '430,080' and rows['DE']['u_1'] == '4.69'
    ml = U.compare_markup('Cmp Speler', 7, ['cmp_a', 'cmp_b'], list(rows.values()), 3, len(U.COMPARE_FIELDS))
    assert ml.startswith('[b]Cmp Speler[/b] [playerid=7] · cmp_a vs cmp_b') and ml.count('[table]') == 1
    assert '[tr][td][b]⚠️ Vorm[/b][/td][td][b]7.00[/b][/td][td][b]7.50[/b][/td][/tr]' in ml
    assert '[tr][td]TSI[/td][td]430,080[/td][td]430,080[/td][/tr]' in ml
    conn = get_db_connection(); conn.execute("DELETE FROM skills_data WHERE username IN ('cmp_a', 'cmp_b')"); conn.commit(); conn.close()


async def test_import_reference_off_by_default(user: User):
    """Imported players are not added to the Reference database unless the switch is turned on (it can be done
    later from the Roster page)."""
    from nicegui.elements.upload_files import SmallFileUpload
    import data_layer
    data_layer.init_user_db()
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('nt.csv', 'text/csv', CSV.encode())])
    await user.should_see('2 players parsed')
    sw = [e for e in user.find('🗄️ Also add to Reference Database').elements if hasattr(e, 'value')]
    assert sw and sw[0].value is False
    await user.should_see('or later on the Roster page')


async def test_unknown_set_pieces_stay_usual(user: User):   # (user: the app is loaded first)
    """Unknown set pieces are no longer searched over 2-16 for older wing backs: that made up set pieces to fill
    the wage (Calvin Klein got 12.8 without taking set pieces). The build keeps the usual value and fits TSI."""
    import page_autosolver as PA
    import ht_engine as H
    assert not hasattr(PA, 'SH_RANGE')
    pr = {'DE': 16.3, 'PM': 7.9, 'WI': 13.2, 'Pas': 8.0, 'SC': 4.0}
    o = H.enumerate_outcomes(429060, 70580, 29, 2, 'Unpredictable', 7, 6, 'NWB', False, pr, None, 2.0)
    b = H.outcome_build(o, 429060, 29, 2, 'Unpredictable', 7, 6, 'NWB', gk=1.0, sh=2.0)
    assert b['SH'] == 2.0 and abs(b['Calc_TSI'] - 429060) < 50 and abs(b['Calc_Wage'] / 70580 - 1) < 0.01
    known = H.outcome_build(H.enumerate_outcomes(429060, 70580, 29, 2, 'Unpredictable', 7, 6, 'NWB', False, pr, None, 15.8),
                            429060, 29, 2, 'Unpredictable', 7, 6, 'NWB', gk=1.0, sh=15.8)
    assert known['DE'] < b['DE']          # known high set pieces: less wage left for defending


async def test_share_lineup(user: User):
    """A saved lineup can be shared: a copy to another user (with its players' values), and a read-only link
    that only works for logged-in users and stops when the owner stops sharing."""
    from data_layer import (save_named_lineup, get_saved_lineups, share_lineup_with_user, create_share_link,
                            get_share_link, delete_share_link, get_shared_lineup, add_shared_players, get_db_connection,
                            load_user_db)
    data = {'slots': {'K': {'player': 'Keeper Een', 'role': 'K'}}, 'subs': [], 'formation': '4-4-2',
            'ratings': {'Midfield': 12.5}, 'hatstats': 250.0,
            'players': [{'Speler': 'Keeper Een', 'GK': 18.5, 'TSI': 90000, 'Positie': 'K'}]}
    save_named_lineup('share_a', 'Test XI', data)
    nn = share_lineup_with_user('share_a', 'Test XI', 'share_b', data)
    got = get_saved_lineups('share_b')
    assert nn == 'Test XI (from share_a)' and got[nn]['slots']['K']['player'] == 'Keeper Een' and got[nn]['shared_by'] == 'share_a'
    conn = get_db_connection(); conn.execute("DELETE FROM skills_data WHERE username='share_b'"); conn.commit(); conn.close()
    load_user_db.clear()
    assert add_shared_players('share_b', data['players']) == 1 and add_shared_players('share_b', data['players']) == 0
    assert float(load_user_db('share_b').iloc[0]['GK']) == 18.5
    tok = create_share_link('share_a', 'Test XI', data)
    assert len(tok) >= 10 and create_share_link('share_a', 'Test XI', data) == tok == get_share_link('share_a', 'Test XI')
    assert get_shared_lineup(tok)['data']['formation'] == '4-4-2'
    # the page: logged in -> the lineup; after Stop sharing -> nothing
    await user.open(f'/lineup/shared/{tok}')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open(f'/lineup/shared/{tok}')
    except AssertionError:
        pass
    await user.should_see('Test XI')
    rows = [r for t in user.find(ui.table).elements for r in t.rows]
    assert any(r.get('player') == 'Keeper Een' and r.get('GK') == 18.5 for r in rows)
    # the same green pitch as the Lineup page, with the player in his slot, and the match settings
    htmls = ' '.join(str(getattr(e, 'content', '')) for e in user.find(ui.html).elements)
    assert 'tt-ro-name' in htmls and 'Keeper Een' in htmls and '<svg' in htmls
    await user.should_see('Match settings')
    delete_share_link('share_a', 'Test XI')
    assert get_shared_lineup(tok) is None
    await user.open(f'/lineup/shared/{tok}')
    await user.should_see('This link does not work (anymore).')
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='share_b'")
    conn.execute("DELETE FROM saved_lineups WHERE username IN ('share_a', 'share_b')"); conn.commit(); conn.close()


async def test_portal_reasons(user: User):   # (user: the app is loaded first)
    """Why the Portal gave no player: blocked / timeout / not fetched yet / empty, so the import can say it."""
    import requests
    from page_import import portal_reason, PORTAL_WHY
    assert portal_reason('<title>Just a moment...</title>', 200) == 'blocked'
    assert portal_reason('', 403) == 'blocked' and portal_reason('', 429) == 'blocked'
    assert portal_reason(exc=requests.exceptions.ReadTimeout('Read timed out. (read timeout=30)')) == 'timeout'
    assert portal_reason(exc=requests.exceptions.ConnectionError('refused')) == 'error'
    assert portal_reason('<div>Local pub</div>', 200) == 'unknown'
    assert portal_reason('<html></html>', 200) == 'empty'
    assert all(k in PORTAL_WHY for k in ('unknown', 'timeout', 'blocked', 'error', 'empty'))


async def test_portal_fetch_stops_when_blocked(user: User, monkeypatch):
    """Both Portal addresses are always tried (the Tracker page can want a login while the plain player page is
    public: stopping at the first broke it on Render); the most telling reason is given; a timeout gives 'timeout'."""
    import requests
    import page_import as P
    calls = []

    class R:
        status_code, text = 403, 'Access denied'
    monkeypatch.setattr(requests, 'get', lambda u, **k: calls.append(u) or R())
    assert P.portal_fetch(123456789) == (None, 'blocked') and len(calls) == 2
    assert P.best_reason(['blocked', 'unknown']) == 'unknown' and P.best_reason(['timeout', 'empty']) == 'timeout'
    assert P.PORTAL_TIMEOUT[1] >= 60                       # the Portal can be slow to answer the Render server

    def slow(u, **k):
        raise requests.exceptions.ReadTimeout('Read timed out.')
    monkeypatch.setattr(requests, 'get', slow)
    assert P.portal_fetch(123456789) == (None, 'timeout')


def test_calvin_klein_mixed_prior():
    """Calvin Klein (WB, 29, TSI 429,060, wage 70,580, form 7, stamina 6): DE ~18.4, PM 8-9, WI ~17, PS 7-8.
    The real-player prior alone gave winger 16.3 and passing 9.2; mixed with the target skills he solves right."""
    import ht_engine as H, ht_extras as HX
    real = {'DE': 16.3, 'PM': 7.9, 'WI': 13.2, 'Pas': 8.0, 'SC': 4.0}      # the average real WB of 28+
    prof = dict(H.estimate_age_richtskills(29, 'Unpredictable')['NWB'])
    tpl = H.nt_outcome_prior(prof, 'NWB', 29)
    fn = HX.prior_mix_logw(real, HX.mix_prior_parts(real, tpl))
    o = H.enumerate_outcomes(429060, 70580, 29, 2, 'Unpredictable', 7, 6, 'NWB', False, real, None, 2.0, logw_fn=fn)
    b = H.outcome_build(o, 429060, 29, 2, 'Unpredictable', 7, 6, 'NWB', gk=1.0, sh=2.0)
    assert b['SH'] == 2.0 and 18.0 <= b['DE'] <= 18.7 and 16.9 <= b['WI'] <= 17.6 and 8.0 <= b['PM'] <= 9.5 and 6.5 <= b['Pas'] <= 8.5
    assert 'NWB' in HX.MIX_PRIOR_POS and 'NW' in HX.MIX_PRIOR_POS and not {'WTM', 'NIM', 'NCD'} & set(HX.MIX_PRIOR_POS)


async def test_lineup_save_and_share_labelled(user: User):
    """The save / share area says what each button does: a Save half and a My saved lineups half with
    Load, Share and Delete written out (no bare 🔗 or bin icon)."""
    await user.open('/lineup')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/lineup')
    except AssertionError:
        pass
    for txt in ('💾 Save this lineup', '📂 My saved lineups', '💾 Save', '📂 Load', '🔗 Share', '🗑 Delete', '📊 Recalculate'):
        await user.should_see(txt)


async def test_portal_position_from_tracker_words(user: User):   # (user: the app is loaded first)
    """The tracker's filters and list names in words, any language ('Defensas centrales', 'Inners', 'Medios'), say
    what kind of player he is; a last match somewhere else (training) doesn't win from that."""
    import page_import as P
    import ht_paste as HP
    cd = ('Suitable for the requirements:[u20] Defensa,1,Candidatos Entrenables,[u20] Specialty HTMS >1.900. '
          'Included in the lists:41.1 CC WC Defensas centrales,42.0 CC Generation.\n'
          'Last match:\t11/8/2026\nPosition:\tRight winger (90′)\n')
    im = ('Suitable for the requirements:4. Mediocampista,Transición U21 a NT,Candidatos Entrenables. '
          'Included in the lists:41.3 CC WC Inners,D3 Medios. T - 92, 93 ,94.\n'
          'Last match:\t11/8/2026\nPosition:\tLeft wing back (90′)\n')
    head = '{} ({})\n19 years and 20 days\nTotal Skill Index (TSI):\t95,000\nWage:\t20,000 €/week\n'
    i_cd, i_im = HP.parse_portal(head.format('Pablo', 497341366) + cd), HP.parse_portal(head.format('Juan', 491994968) + im)
    assert i_cd['tracker_group'] == 'CD' and i_im['tracker_group'] == 'IM'
    day = dt.date(2026, 11, 14)
    assert P.portal_position_update({}, i_cd, today=day)[0]['Positie'] == 'NCD'      # played W for training
    assert P.portal_position_update({}, i_im, today=day)[0]['Positie'] == 'NIM'      # played WB for training
    for name, g in (('Keepers', 'GK'), ('Porteros U21', 'GK'), ('Laterales', 'WB'), ('Extremos', 'W'),
                    ('Delanteros', 'FW'), ('Aanvallers', 'FW'), ('Centrocampistas', 'IM'), ('Torhüter', 'GK'),
                    ('Candidatos Entrenables', None), ('Specialty HTMS >1.900', None), ('NT Alle veldspelers', None)):
        assert HP.name_group(name) == g, name
    assert HP.tracker_group('Defensa', 'Laterales') == 'WB' and HP.tracker_group('Extremos', 'Delanteros') == 'FW'
    assert HP.tracker_group('Extremos, Delanteros', None) is None                    # a tie: his last match decides


# a Hattrick player page as copied (Ctrl+A, Ctrl+C), with his skills and salary history
SAMPLE_HT_TEXT = 'Janusz Ciężkowski \nIM\n(491115277)\n Poland 22 years and 15 days, next birthday: 01-02-2027\n\nEdit avatar\nA pleasant guy who is temperamental and upright.\nHas inadequate(5) experience and weak(4) leadership. Has divine(20) loyalty.\n\nOwner\tAFRN (since 13-04-2025)\t\nWarnings\t\nTSI\t91 290\nWage\t11 832 €/week\nSpecialty\t Quick\nForm\tsolidsolid 7\t\nStamina\tsolidsolid 7\t\nKeeper\tdisastrousdisastrous\t 1\nDefending\tmagnificentmagnificent\t12\nPlaymaking\tmagnificentmagnificent\t12\nWinger\tpassablepassable\t 6\nPassing\tinadequateinadequate\t 5\nScoring\texcellentexcellent\t 8\nSet Pieces\twretchedwretched\t 2\nMatches\nTransfers\nSalaries\nInjuries\nMilestones\nDevelopment\nDate\tSeason\tAge\tWage\t+20%\n12-10-2026\t84\t22\t9 860 €\t(11 832 €)\n22-06-2026\t83\t21\t8 170 €\t(9 804 €)\n02-03-2026\t82\t20\t7 620 €\t(9 144 €)\n10-11-2025\t81\t19\t3 070 €\t(3 684 €)\n21-07-2025\t80\t18\t620 €\t(744 €)\n10-04-2025\t79\t17\t320 €\t(384 €)\n'


async def test_send_to_tooltrick_reading_and_roster(user: User):   # (user: the app is loaded first)
    """📤 bookmark: a Hattrick player page is read (abroad from his salaries, skills of your own player), and
    'Add / update on my roster' matches on ID, else name; a new player needs a position."""
    import page_receive as R
    import data_layer as D
    t = SAMPLE_HT_TEXT
    info, skills, kind = R.read_page(t)
    assert kind == 'player' and info['name'] == 'Janusz Ciężkowski' and info['tsi'] == 91290 and info['foreign'] is True
    assert skills['DE'] == 12 and skills['SC'] == 8
    assert R.read_page('just some forum post')[2] is None
    bm = R.bookmarklet_for('https://tooltrick.example.com/')
    assert bm.startswith("javascript:(()=>{const O='https://tooltrick.example.com'") and "e.origin===O" in bm
    new = dict(info, name='Bookmark Testspeler', id=999000111)
    assert D.roster_player_from_page('admin', new, skills)[0] is None                    # no position yet
    assert D.roster_player_from_page('admin', new, skills, 'NIM') == ('added', 'Bookmark Testspeler')
    assert D.roster_player_from_page('admin', dict(new, name='Other Name', tsi=95000), {}) == ('updated', 'Bookmark Testspeler')
    row = D.load_user_db('admin').query('Speler == "Bookmark Testspeler"').iloc[0]
    assert row['TSI'] == 95000 and row['DE'] == 12.5 and int(row['Foreign']) == 1 and row['Positie'] == 'NIM'
    D.delete_players('admin', ['Bookmark Testspeler'])


async def test_send_to_tooltrick_opens_in_autosolver(user: User):
    """'Open in the Auto-Solver': the sent page is read in the paste box as if pasted."""
    import data_layer as D
    D.set_user_pref('admin', 'ht_inbox', {'text': SAMPLE_HT_TEXT, 'name': 'Nobody Here', 'id': 1})
    await user.open('/autosolver?inbox=1')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/autosolver?inbox=1')
    except AssertionError:
        pass
    await user.should_see('Player page — Janusz', retries=30)
    assert D.get_user_pref('admin', 'ht_inbox') == {}


def test_page_form_and_stamina_any_layout():
    """Form and stamina from a Hattrick player page however the browser hands over the text: copied
    ('solidsolid 7'), with tabs or line breaks between word and number, or only the word."""
    import ht_paste as HP
    base = ('1. Alex Campos\n(497588354)\n Ecuador 21 years and 24 days, next birthday: 11-02-2027\n\n'
            'Has weak(4) experience and disastrous(1) leadership. Has divine(20) loyalty.\n\n'
            'Owner\t CESENA SC (since 29-09-2025)\t\nTSI\t62 860\nWage\t21 280 €/week\nSpecialty\t-\n'
            'Form\tsolidsolid 7\t\nStamina\texcellentexcellent 8\n')
    for f, st in (('solidsolid 7\t', 'excellentexcellent 8'), ('solid\t7', 'excellent\t8'), ('\nsolid\n7', '\nexcellent\n8'),
                  ('solid', 'excellent')):
        t = base.replace('Form\tsolidsolid 7\t', 'Form\t' + f).replace('Stamina\texcellentexcellent 8', 'Stamina\t' + st)
        info = HP.parse_player_page(t)
        assert (info['form'], info['stamina']) == (7, 8), (f, info)
    info = HP.parse_player_page(base.replace('Form\tsolidsolid 7\t\n', ''))
    assert 'form' not in info and info['stamina'] == 8          # never the number from the line below


def test_last_matches_position_analysis():
    """The last matches on a Hattrick player page: national team > league / cup > friendlies (training); the
    position he played most where it counts wins, even when he played forward in friendlies."""
    import ht_paste as HP
    pasted = ("DateMatchPositionStars14-11-2026[Lechuzas fc - Kwazulu](https://x/Match.aspx?matchID=1)5 - 0Inner Midfielder (92')7"
              "10-11-2026[Mariachis Bravos - Lechuzas fc](https://x)0 - 8Inner Midfielder (94')7"
              "27-10-2026[Auténticos l0k0s - Lechuzas fc](https://x)1 - 0Forward (75')5.5"
              "26-09-2026[Ciudad de Méxic - Lechuzas fc](https://x)1 - 6Forward (67')3.5")
    ms = HP.parse_page_matches(pasted)
    assert [(m['slot'], m['minutes'], m['stars']) for m in ms] == [('IM', 92, 7.0), ('IM', 94, 7.0), ('FW', 75, 5.5), ('FW', 67, 3.5)]
    assert ms[0]['type'] == 'weekend' and ms[1]['type'] == 'unknown'          # no icons: the day says something
    row = lambda t, d, p: {'text': f"{d}\tA - B\t1 - 0\t{p}\t6", 'icons': t}
    rows = [row('League match', '14-11-2026', "Inner Midfielder (90')"), row('Friendly match', '11-11-2026', "Forward (90')"),
            row('Friendly match', '04-11-2026', "Forward (90')"), row('Friendly match', '28-10-2026', "Forward (90')"),
            row('National team: World Cup', '24-10-2026', "Inner Midfielder (90')")]
    ms = HP.parse_page_matches(rows=rows)
    assert [m['type'] for m in ms] == ['league', 'friendly', 'friendly', 'friendly', 'nt']
    an = HP.match_position_analysis(ms)
    assert an['main'] == 'IM' and an['share']['IM'] > 0.8                   # 3 friendlies as forward don't win
    assert HP.match_type('National team friendly') == 'friendly' and HP.match_type('Cup match') == 'cup'
    assert HP.match_position_analysis([]) is None


def test_player_page_in_dutch():
    """The 📤 bookmark with Hattrick in Dutch: age, wage, form / stamina (number or word), specialty, skills and the
    match table (positions and match types) are read like the English page."""
    import ht_paste as HP
    nl = ('1. Alex Campos\n(497588354)\n Ecuador 21 jaar en 24 dagen, volgende verjaardag: 11-02-2027\n\n'
          'Heeft zwak(4) ervaring en rampzalig(1) leiderschap. Heeft goddelijk(20) loyaliteit.\n\n'
          'TSI\t62 860\nSalaris\t21 280 €/week\nSpecialiteit\tKrachtig\nVorm\tgoedgoed 7\nConditie\tuitstekenduitstekend 8\n'
          'Keepen\trampzalig\t 1\nVerdedigen\twonderbaarlijk\t12\nPositiespel\twonderbaarlijk\t12\nVleugelspel\tredelijk\t 6\n'
          'Passen\tmatig\t 5\nScoren\tuitstekend\t 8\nSpelhervatten\twaardeloos\t 2\n')
    info = HP.parse_player_page(nl)
    assert (info['age'], info['days'], info['tsi'], info['wage']) == (21, 24, 62860.0, 21280.0)
    assert (info['form'], info['stamina'], info['spec'], info['xp'], info['leadership']) == (7, 8, 'Powerful', 4, 1)
    assert HP.parse_page_skills(nl) == {'GK': 1, 'DE': 12, 'PM': 12, 'WI': 6, 'Pas': 5, 'SC': 8, 'SH': 2}
    words = HP.parse_player_page(nl.replace('Vorm\tgoedgoed 7', 'Vorm\tgoed').replace('Conditie\tuitstekenduitstekend 8', 'Conditie\tuitstekend'))
    assert (words['form'], words['stamina']) == (7, 8)
    rows = [{'text': "14-11-2026\tA - B\t5 - 0\tCentrale middenvelder (92')\t7", 'icons': 'Competitiewedstrijd'},
            {'text': "11-11-2026\tA - C\t0 - 8\tAanvaller (94')\t7", 'icons': 'Oefenwedstrijd'},
            {'text': "05-11-2026\tEcuador - Peru\t2 - 1\tCentrale middenvelder (90')\t6", 'icons': 'Interland: WK'}]
    ms = HP.parse_page_matches(rows=rows)
    assert [(m['slot'], m['type']) for m in ms] == [('IM', 'league'), ('FW', 'friendly'), ('IM', 'nt')]
    assert HP.match_position_analysis(ms)['main'] == 'IM'


async def test_portal_fetch_tracker_wants_login(user: User, monkeypatch):
    """Render case: the Tracker address answers with a login / captcha page, the plain player page has him."""
    import requests
    import page_import as P
    import ht_paste as HP
    page = ("Zack 'Lumberjack' Sawyer (497341366)\nMéxico 20 years and 84 days, Next birthday: 12/14/2026\n"
            "In solid form, excellent stamina.\nHas weak +1 experience and poor leadership.\n"
            "Total Skill Index (TSI):\t44,980\nWage:\t8,870 €/week\nSpeciality:\t\nLast match:\t11/14/2026\n"
            "Position:\tLeft Back (92′)\nLast update: 11/16/2026 6:54:02 AM\n")
    pid = HP.parse_portal(page)['id']

    class R:
        def __init__(self, status, text):
            self.status_code, self.text = status, text
    monkeypatch.setattr(requests, 'get', lambda u, **k: R(403, '<form>Log in <div class="g-recaptcha"></div></form>')
                        if '/Tracker/' in u else R(200, page))
    got, why = P.portal_fetch(pid)
    assert got and got['id'] == pid and why == ''


async def test_portal_fallback_from_browser(user: User, monkeypatch):
    """When the server can't reach the Portal: the progress line says what it got (e.g. ConnectionError), the 📤
    bookmark in the Portal tab hands the page back to the import (only from hattrickportal.online), and a Portal
    page sent to the receive page is read as one."""
    import requests
    import page_import as P
    import page_receive as R

    def down(u, **k):
        raise requests.exceptions.ConnectionError('Connection reset by peer')
    monkeypatch.setattr(requests, 'get', down)
    # (no connection: the second address can't do better, one try = one page)
    assert P.portal_fetch(497341366) == (None, 'error') and P.PORTAL_DETAIL[497341366] == 'ConnectionError'
    bm = R.bookmarklet_for('https://tooltrick.example.com')
    assert "hattrickportal\\.online$/.test(location.hostname)&&window.opener" in bm and "tt:'portal-page'" in bm
    assert 'hattrickportal' in P.PORTAL_LISTEN_JS and "emitEvent('tt_portal_page'" in P.PORTAL_LISTEN_JS
    portal_page = ("Zack 'Lumberjack' Sawyer (497341366)\nMéxico 20 years and 84 days, Next birthday: 12/14/2026\n"
                   "In solid form, excellent stamina.\nHas weak +1 experience and poor leadership.\n"
                   "Total Skill Index (TSI):\t44,980\nWage:\t8,870 €/week\nSpeciality:\t\nLast match:\t11/14/2026\n"
                   "Position:\tLeft Back (92′)\n")
    info, skills, kind = R.read_page(portal_page)
    assert kind == 'portal' and (info['tsi'], info['wage'], info['form'], info['stamina']) == (44980.0, 8870, 7, 8)


async def test_portal_step_explains_and_refreshes(user: User, monkeypatch):
    """Players whose wage and position came from the file / roster: the Portal button says why there's nothing to
    do (not a bare 'no players'), and with '↻ Also update…' ticked it fetches them anyway; a wing back stays SHWB
    when the Portal says wing back."""
    import requests
    from nicegui.elements.upload_files import SmallFileUpload
    import ht_paste as HP
    import page_import as P
    csv = ('PlayerID,Name,Age,Days,TSI,Wage,Position,Specialty\n'
           '496377030,Refresh Een,21,50,90000,20000,SHWB,\n'
           '495795465,Refresh Twee,21,50,90000,20000,NCD,\n')
    monkeypatch.setattr(HP, 'parse_portal', lambda t: {'name': 'x', 'id': int(t.split()[1]), 'wage': 25000,
                                                        'wage_text': '25,000 €', 'foreign': False, 'updated': dt.date.today(),
                                                        'tracker_group': 'WB'} if (t or '').startswith('PORTAL') else None)

    class R:
        status_code = 200

        def __init__(self, t):
            self.text = t
    monkeypatch.setattr(requests, 'get', lambda u, **k: R('PORTAL ' + re.search(r'playerID=(\d+)', u).group(1)))
    monkeypatch.setattr(P, 'PORTAL_OPEN_WAIT', 0.05)
    monkeypatch.setattr(P, 'PORTAL_POPUP_IDLE', 1)
    monkeypatch.setattr(P, 'PORTAL_RETRY_PAUSE', 0.05)
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('r.csv', 'text/csv', csv.encode())])
    await user.should_see('2 players parsed')
    t = [e for e in user.find(ui.table).elements if not e.is_deleted][0]
    t.selected = list(t.rows)
    user.find('🌐 Wage & position from Hattrick Portal').click()
    await user.should_see('already have a wage and position', retries=10)     # (the 'check them?' question)
    user.find('Cancel').click()
    await asyncio.sleep(0.2)
    user.find('↻ Also update wages & positions they already have (players imported before)').click()
    user.find('🌐 Wage & position from Hattrick Portal').click()
    await user.should_see('2 wage(s)', retries=40)
    rows = {r['Speler']: r for r in t.rows}
    assert rows['Refresh Een']['Loon'] == 25000.0 and rows['Refresh Een']['Positie'] == 'SHWB'   # same kind: kept
    assert rows['Refresh Twee']['Positie'] == 'NWB'                                              # other kind: Portal


async def test_import_player_id_column(user: User):
    """The import table has a Player ID column: a link to him on Hattrick (and HTP), or '⚠️ no ID' when the file
    has none (the Portal can't look those up)."""
    from nicegui.elements.upload_files import SmallFileUpload
    csv = ('PlayerID,Name,Age,Days,TSI,Wage,Position,Specialty\n'
           '496377030,Idcol Een,21,50,90000,20000,NCD,\n'
           ',Idcol Twee,21,50,90000,20000,NCD,\n')
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('ids.csv', 'text/csv', csv.encode())])
    await user.should_see('2 players parsed')
    t = [e for e in user.find(ui.table).elements if not e.is_deleted][0]
    assert any(c['name'] == 'PlayerID' and c['label'] == 'Player ID' for c in t.columns)
    slot = t.slots['body-cell-PlayerID'].template
    assert 'Player.aspx?playerId=' in slot and 'hattrickportal.online' in slot and 'no ID' in slot
    # the yellow specialty icons, as on the Roster (after the name and in the Specialty column)
    assert 'tt-spec' in t.slots['body-cell-Speler'].template and 'tt-spec' in t.slots['body-cell-Specialiteit'].template
    ids = {r['Speler']: int(float(r.get('PlayerID') or 0)) for r in t.rows}
    assert ids == {'Idcol Een': 496377030, 'Idcol Twee': 0}


async def test_portal_refresh_checks_wages(user: User, monkeypatch):
    """↻ ticked: wages the file already had are checked against the Portal; the same one is marked ✓, a different
    one is updated and listed (old → new)."""
    import requests
    from nicegui.elements.upload_files import SmallFileUpload
    import ht_paste as HP
    import page_import as P
    csv = ('PlayerID,Name,Age,Days,TSI,Wage,Position,Specialty\n'
           '496377031,Check Same,21,50,90000,25000,NCD,\n'
           '495795466,Check Old,21,50,90000,20000,NCD,\n')
    monkeypatch.setattr(HP, 'parse_portal', lambda t: {'name': 'x', 'id': int(t.split()[1]), 'wage': 25000,
                                                        'wage_text': '25,000 €', 'foreign': False, 'updated': dt.date.today(),
                                                        'tracker_group': 'CD'} if (t or '').startswith('PORTAL') else None)

    class R:
        status_code = 200

        def __init__(self, t):
            self.text = t
    monkeypatch.setattr(requests, 'get', lambda u, **k: R('PORTAL ' + re.search(r'playerID=(\d+)', u).group(1)))
    monkeypatch.setattr(P, 'PORTAL_OPEN_WAIT', 0.05)
    monkeypatch.setattr(P, 'PORTAL_POPUP_IDLE', 1)
    monkeypatch.setattr(P, 'PORTAL_RETRY_PAUSE', 0.05)
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('chk.csv', 'text/csv', csv.encode())])
    await user.should_see('2 players parsed')
    t = [e for e in user.find(ui.table).elements if not e.is_deleted][0]
    t.selected = list(t.rows)
    user.find('↻ Also update wages & positions they already have (players imported before)').click()
    user.find('🌐 Wage & position from Hattrick Portal').click()
    await user.should_see('Wages checked: 1 the same, 1 updated.', retries=40)
    await user.should_see('Check Old: €20,000 → €25,000')
    rows = {r['Speler']: r for r in t.rows}
    assert rows['Check Same']['Loon'] == 25000.0 and 'wage ✓ HTP' in rows['Check Same']['Data']
    assert rows['Check Old']['Loon'] == 25000.0 and '€20,000 → €25,000' in rows['Check Old']['Data']


async def test_portal_check_and_review(user: User, monkeypatch):
    """Without ↻: players that already have a wage and position -> 'check against the Portal?'; the check changes
    nothing, a review lists the differences (wage ticked, other kind of position not), only ticked ones are applied."""
    import requests
    from nicegui.elements.upload_files import SmallFileUpload
    import ht_paste as HP
    import page_import as P
    csv = ('PlayerID,Name,Age,Days,TSI,Wage,Position,Specialty\n'
           '496377032,Review Same,21,50,90000,25000,NCD,\n'
           '495795467,Review Wage,21,50,90000,20000,NCD,\n'
           '495795468,Review Pos,21,50,90000,25000,NIM,\n')
    monkeypatch.setattr(HP, 'parse_portal', lambda t: {'name': 'x', 'id': int(t.split()[1]), 'wage': 25000,
                                                        'wage_text': '25,000 €', 'foreign': False, 'updated': dt.date.today(),
                                                        'tracker_group': 'CD'} if (t or '').startswith('PORTAL') else None)

    class R:
        status_code = 200

        def __init__(self, t):
            self.text = t
    monkeypatch.setattr(requests, 'get', lambda u, **k: R('PORTAL ' + re.search(r'playerID=(\d+)', u).group(1)))
    monkeypatch.setattr(P, 'PORTAL_OPEN_WAIT', 0.05)
    monkeypatch.setattr(P, 'PORTAL_POPUP_IDLE', 1)
    monkeypatch.setattr(P, 'PORTAL_RETRY_PAUSE', 0.05)
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('rev.csv', 'text/csv', csv.encode())])
    await user.should_see('3 players parsed')
    t = [e for e in user.find(ui.table).elements if not e.is_deleted][0]
    t.selected = list(t.rows)
    user.find('🌐 Wage & position from Hattrick Portal').click()
    await user.should_see('Check against Hattrick Portal?', retries=10)
    user.find('Check (3)').click()
    await user.should_see('Differences with Hattrick Portal', retries=40)
    rows = {r['Speler']: r for r in t.rows}
    assert rows['Review Wage']['Loon'] == 20000.0 and rows['Review Pos']['Positie'] == 'NIM'     # nothing changed yet
    boxes = {b.text: b for b in user.find(ui.checkbox).elements if '→' in str(b.text)}
    assert boxes['€20,000 → €25,000'].value is True and boxes['NIM → NCD'].value is False
    user.find('Apply ticked').click()
    await user.should_see('Applied: 1 wage(s), 0 position(s).', retries=10)
    assert rows['Review Wage']['Loon'] == 25000.0 and rows['Review Pos']['Positie'] == 'NIM'
    assert 'wage ✓ HTP' in rows['Review Same']['Data']


async def test_specialty_from_files_and_portal(user: User):   # (user: the app is loaded first)
    """Specialty: letters (U, Q …), Hattrick numbers and names, under 'Specialty' or the British 'Speciality';
    the Portal page (also its HTML, where it sits after the icon) gives it too, and fills an empty one."""
    import io
    import pandas as pd
    import data_layer as D
    import ht_paste as HP
    import page_import as P

    def specs(csv, sep=','):
        out = D.import_nt_players_csv(pd.read_csv(io.StringIO(csv), sep=sep), 'admin')
        return list((out[0] if isinstance(out, tuple) else out)['Specialiteit'])
    assert specs('PlayerID;FirstName;LastName;Age;TSI;Specialty;SpecialtyName\n1;A;B;21;9;4;Unpredictable\n2;C;D;21;9;2;Quick\n', ';') \
        == ['Unpredictable', 'Quick']
    assert specs('PlayerID;Name;Age;TSI;Specialty\n1;A B;21;9;U\n2;C D;21;9;Q\n', ';') == ['Unpredictable', 'Quick']
    assert specs('PlayerID,Name,Age,TSI,Speciality\n1,A B,21,9,U\n2,C D,21,9,P\n') == ['Unpredictable', 'Powerful']
    html = ('<tr><td>Speciality:</td>\n<td><span title="Quick" class="icon-speciality-2" role="img"></span>'
            '<span class="Speciality">Quick</span></td></tr>')
    page = ("Aćim Cvijetić (491115277)\n21 years and 5 days\nTotal Skill Index (TSI):\t90,000\nWage:\t20,000 €/week\n")
    assert HP.parse_portal(page + 'Speciality:\tQuick\n')['spec'] == 'Quick'
    assert HP.parse_portal('<html><body>' + page.replace('\n', '<br>') + html + '</body></html>')['spec'] == 'Quick'
    assert HP.parse_portal(page + 'Speciality:\t\nLast match:\t11/14/2026\n')['spec'] == 'None'
    assert P.portal_spec_update({'Specialiteit': 'None'}, {'spec': 'Quick'}) == {'Specialiteit': 'Quick'}
    assert P.portal_spec_update({'Specialiteit': 'Head'}, {'spec': 'Quick'}) is None                    # not without ↻
    assert P.portal_spec_update({'Specialiteit': 'Head'}, {'spec': 'Quick'}, refresh=True) == {'Specialiteit': 'Quick'}
    assert P.portal_spec_update({'Specialiteit': 'Head'}, {'spec': 'None'}, refresh=True) is None         # never wiped


def test_htp_template_specialty_and_values():
    """The HTP template coaches use (Specialty 4, SpecialtyName U, comma decimals, empty rows): read right."""
    import io
    import data_layer as D
    csv = ('PlayerID;FirstName;NickName;LastName;Age;AgeDays;TSI;Salary;SalaryAbroad;InjuryLevel;Cards;TransferListed;OwningUserID;OwningTeamID;IsAbroad;NativeLeagueID;OwningLeagueID;OwningLeagueName;IsNationalTeam;WasNationalTeam;Agreeability;Aggressiveness;Honesty;Loyalty;Experience;Leadership;Specialty;SpecialtyName;PlayerForm;StaminaSkill;KeeperSkill;PlaymakerSkill;ScorerSkill;PassingSkill;WingerSkill;DefenderSkill;SetPiecesSkill;EtalonID;EtalonName;Potential;DiffTraining;TrainingType;StaminaTrainingPart;TrainingName;TrainingType_Last;StaminaTrainingPart_Last;TrainingLevel;NewTrainingLevel;TrainingLevel_Last;TrainerSkill;TeamTrainerSkill;TeamTrainerLeadership;AssistantTrainerLevels;FormCoachLevels;MedicLevels;MatchID;PositionCode;PlayerCategoryID;PlayerCategoryName;MatchTime;Rating;RatingEndOfGame;Updated;UpdatedSkills;OwnerNotes;LastScoutNote' + '\r\n' + '468528177;Daymon;Diamond;Velde;31;37;137170;422000;422000;0;2;0;7410311;767483;0;14;14;Nederland;0;1;0;3;1;13;13;3;4;U;4;6;1;8,4295;1,7192;8,9726;15,3621;17,7669;22,2296;0;;0;0;3;10;Defending;3;10;100;-1;100;-1;8;7;10;0;5;770053594;102;3;Central Defender;91;6,5;5;23-8-2026 04:33;3-4-2026 09:25;;Tussenseizoensbericht 83/84 aan ronka1/Ronald gestuurd.' + '\r\n' + ';' * 65 + '\r\n').encode('utf-8')
    f = io.BytesIO(csv)
    f.name = 'Template_HTP.csv'
    out = D.import_nt_players_csv(D.read_uploaded_csv(f), 'admin')
    out = out[0] if isinstance(out, tuple) else out
    assert len(out) == 1
    r = out.iloc[0]
    assert (r['Speler'], r['Specialiteit'], int(r['Loon']), int(r['TSI']), r['Vorm'], r['Conditie']) == \
        ('Daymon Velde', 'Unpredictable', 422000, 137170, 4, 6)
    assert round(float(r['DE']), 2) == 17.77 and round(float(r['SH']), 2) == 22.23


CALVIN_LIST = ('Keepen: 1/20 rampzalig +0.00 \nVerdedigen: 18/20 magisch +0.38 \nPositiespel: 9/20 formidabel +0.56 +0,175\n'
               'Vleugelspel: 17/20 mythisch +0.01 -0,001\nPassen: 2/20 waardeloos +0.00 -0,001\nScoren: 4/20 zwak +0.00 -0,004\n'
               'Spelhervatten: 1/20 rampzalig +0.00')


def test_skill_list_and_form_fit():
    """'Verdedigen: 18/20 magisch +0.38' lists (Dutch / English) are read; with exact skills his TSI gives the hidden
    form and stamina (Calvin Klein: TSI 429,060 -> about 7.87 / 6.87, inside solid / passable)."""
    import ht_paste as HP
    import ht_extras as HX
    sl = HP.parse_skill_list(CALVIN_LIST)
    assert HP.detect(CALVIN_LIST) == 'skills'
    assert sl == {'GK': (1, 0.0), 'DE': (18, 0.38), 'PM': (9, 0.56), 'WI': (17, 0.01), 'Pas': (2, 0.0), 'SC': (4, 0.0), 'SH': (1, 0.0)}
    en = 'Keeper: 1/20 disastrous\nDefending: 18/20 magical +0.38\nPlaymaking: 9/20 formidable +0.56\nWinger: 17/20 mythical\nPassing: 2/20 wretched'
    assert HP.parse_skill_list(en)['DE'] == (18, 0.38) and HP.detect(en) == 'skills'
    fit = HX.fit_form_stamina(429060, 29, 2, 'Unpredictable', 7, 6, {k: l + d for k, (l, d) in sl.items()})
    assert fit['ok'] and 7.8 <= fit['form'] <= 7.95 and 6.8 <= fit['stam'] <= 6.95 and 68000 < fit['wage'] < 69000
    assert HX.fit_form_stamina(500000, 29, 2, 'Unpredictable', 7, 6, {k: l + d for k, (l, d) in sl.items()})['ok'] is False


async def test_autosolver_reads_skill_list(user: User):
    """Pasted in the Auto-Solver: the levels go in as known levels, and the form / stamina that explain his TSI are offered."""
    import data_layer as D
    D.set_user_pref('admin', 'ht_inbox', {'text': CALVIN_LIST, 'name': 'Nobody Here', 'id': 1})
    await user.open('/autosolver?inbox=1')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/autosolver?inbox=1')
    except AssertionError:
        pass
    await user.should_see('Skill list: 7 skill levels filled in as known levels', retries=30)
    await user.should_see('🎯 Use the sub-levels as exact values')
    sel = {e.value for e in user.find(ui.select).elements}
    assert '18 - Magical' in sel and '17 - Mythical' in sel and '2 - Wretched' in sel


def test_keeper_check_includes_rows_with_zero_skills():
    """Bulk CSV keepers with a 0 skill (PM 0) skip the normal check but must still be flagged as keepers."""
    import pandas as pd
    import ref_check as RC
    df = pd.DataFrame([
        dict(id=1, Speler='Zero Keeper', Positie='NCD', Leeftijd=25, **{'dag(en)': 10}, TSI=30000, Loon=7000,
             GK=16.0, DE=11.0, PM=0.0, WI=2.0, Pas=3.0, SC=1.0, SH=5.0, source='bulk_csv', Foreign=0),
        dict(id=2, Speler='Real CD', Positie='NCD', Leeftijd=25, **{'dag(en)': 10}, TSI=30000, Loon=7000,
             GK=9.0, DE=15.0, PM=0.0, WI=2.0, Pas=3.0, SC=1.0, SH=5.0, source='bulk_csv', Foreign=0),
        dict(id=3, Speler='Filed Keeper', Positie='K', Leeftijd=25, **{'dag(en)': 10}, TSI=30000, Loon=7000,
             GK=16.0, DE=11.0, PM=0.0, WI=2.0, Pas=3.0, SC=1.0, SH=5.0, source='bulk_csv', Foreign=0),
    ])
    rows, _, _, _ = RC.check_reference(df)
    keepers = [r['id'] for r in rows if 'keeper' in r['kinds']]
    assert keepers == [1]
    assert RC.looks_like_keeper('SHWB', 8, [7, 5, 5, 5, 5])
    assert not RC.looks_like_keeper('SHWB', 8, [8, 5, 5, 5, 5])
    assert not RC.looks_like_keeper('K', 18, [1, 1, 1, 1, 1])


def test_birthday_tsi_waits_for_training_update():
    """TSI gets the new age at the first training update (Friday) after the birthday, the wage on the birthday.
    Portal 18 Nov 2026: Heming 32y1d, Reinerink 33y0d, Finkers 31y0d, Bulsink 31y4d still at last year's age;
    Tygo / Feijen 33y10d, Velde 32y11d, Tol 33y11d already updated."""
    import datetime as dt
    import ht_extras as HX
    day = dt.date(2026, 11, 18)   # a Wednesday
    for age, days in ((32, 1), (33, 0), (31, 0), (31, 4)):
        assert HX.birthday_tsi_pending(age, days, 'NCD', day)
    for age, days in ((33, 10), (32, 11), (33, 11), (32, 26), (30, 105)):
        assert not HX.birthday_tsi_pending(age, days, 'NCD', day)
    assert not HX.birthday_tsi_pending(25, 1, 'NCD', day)       # no TSI age factor before 28
    assert not HX.birthday_tsi_pending(30, 1, 'K', day)         # keepers from 31
    assert HX.birthday_tsi_pending(31, 1, 'K', day)
    # birthday on a Friday: the next Friday is the update
    fri = dt.date(2026, 11, 13)
    assert not HX.tsi_age_updated(0, fri) and not HX.tsi_age_updated(6, fri + dt.timedelta(days=6))
    assert HX.tsi_age_updated(7, fri + dt.timedelta(days=7))
    # birthday on Thursday 12 Nov: updated from Friday 13 Nov (1 day later)
    assert not HX.tsi_age_updated(0, dt.date(2026, 11, 12)) and HX.tsi_age_updated(1, dt.date(2026, 11, 13))


def test_birthday_tsi_makes_hemings_real_skills_fit():
    """Heming 32y1d (Portal 18 Nov 2026): his real skills only reach his real TSI 314,690 with last year's age."""
    import datetime as dt
    import ht_engine as H
    import ht_extras as HX
    sk = dict(DE=18.15, PM=17.05, WI=3.5, Pas=10.35, SC=3.5, SH=11.01)
    raw = HX.fit_form_stamina(314690, 32, 1, 'Unpredictable', 5, 8, sk)
    assert not raw['ok']
    assert HX.birthday_tsi_pending(32, 1, 'NCD', dt.date(2026, 11, 18))
    fixed = HX.fit_form_stamina(H.tsi_after_birthday(314690, 32, 'NCD'), 32, 1, 'Unpredictable', 5, 8, sk)
    assert fixed['ok'] and 5.0 <= fixed['form'] < 6.0


HEMING_PORTAL = """Tracker » Information » Player

Duco Heming (468731839)
 32 years and 1 days, Next birthday: 3/9/2027
In inadequate form, excellent stamina.
Has utopian experience and poor leadership.
Owner:	
 8-2-Z (in the tracker)
Total Skill Index (TSI):	314,690
Wage:	52,070 €/week
Warnings:	0
Injuries:	Healthy
Speciality:	Unpredictable
Last match:	11/15/2026
Position:	Left Inner Midfield (93′)
History
Date	Form	Stamina	Experience	TSI	Salary (€)
11/17/2026	–3			–68,660	–101,000
8/5/2026	6	8	16	344,070	62,170
Last update: 11/17/2026 10:16:51 PM
"""


async def test_autosolver_birthday_switch_from_portal(user: User):
    """A Portal page read the day after his birthday: the solver keeps last year's age for TSI by itself."""
    import data_layer as D
    D.set_user_pref('admin', 'ht_inbox', {'text': HEMING_PORTAL, 'name': 'Nobody Here', 'id': 1})
    await user.open('/autosolver?inbox=1')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/autosolver?inbox=1')
    except AssertionError:
        pass
    await user.should_see('🎂 TSI still at age 31 (no training update since his birthday)', retries=30)
    await user.should_see('🎂 TSI still at age 31: new age x')


async def test_roster_position_chips_and_ranking(user: User):   # (user: the app is loaded first)
    """The roster's Best chip: every position ranked by its score; Powerful forward only for Powerful players."""
    import page_roster as R
    heming = dict(GK=1, DE=18.15, PM=17.05, WI=3.5, Pas=10.35, SC=3.5, Ervaring=19, Specialiteit='Unpredictable')
    rk = R.position_ranking(heming)
    assert rk[0][0] == 'NCD' and 'PNF' not in [o for o, _ in rk] and len(rk) == 19
    assert [s for _, s in rk] == sorted([s for _, s in rk], reverse=True)
    assert 'PNF' in [o for o, _ in R.position_ranking(dict(heming, Specialiteit='Powerful'))]
    assert R.SHORT_ORDER['DIM'] == 'IM-D' and R.chip_color('DIM') == R.chip_color('NIM') != R.chip_color('NCD')
    assert R.filed_order('SHWB') == 'NWB' and R.filed_order('PDIM') == 'DIM'


async def test_roster_page_shows_decimals_switch(user: User):
    """The roster opens with decimals on and a Best chip per player."""
    from data_layer import get_db_connection, load_user_db
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler='Chip Testspeler'")
    conn.execute("INSERT INTO skills_data (username, Speler, Positie, Leeftijd, \"dag(en)\", Specialiteit, TSI, Loon, GK, DE, PM, "
                 "WI, Pas, SC, SH) VALUES ('admin', 'Chip Testspeler', 'NCD', 30, 10, 'Quick', 300000, 50000, 1, 18.36, "
                 "16.81, 3.5, 8.78, 3.5, 11)")
    conn.commit(); conn.close()
    load_user_db.clear()
    try:
        await user.open('/roster')
        try:
            user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
            await asyncio.sleep(0.5); await user.open('/roster')
        except AssertionError:
            pass
        await user.should_see('# Decimals', retries=30)
        t = [e for e in user.find(ui.table).elements if any(r.get('Speler') == 'Chip Testspeler' for r in e.rows)][0]
        row = [r for r in t.rows if r['Speler'] == 'Chip Testspeler'][0]
        assert row['_best'] == 'CD' and row['DE'] == 18.36 and 'Best position' in [c['name'] for c in t.columns]
        assert [c['name'] for c in t.columns][:2] == ['Speler', 'PlayerID']
        from nicegui.events import GenericEventArguments
        lst = [l for l in t._event_listeners.values() if l.type == 'pos_rank']
        assert lst
        with t:
            lst[0].handler(GenericEventArguments(sender=t, client=t.client, args='Chip Testspeler'))
        await user.should_see('Contributions to positions')
        await user.should_see('filed here')
    finally:
        conn = get_db_connection()
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler='Chip Testspeler'")
        conn.commit(); conn.close()
        load_user_db.clear()


async def test_portal_big_import_three_tries_and_browser_pages(user: User, monkeypatch):
    """291 players: the server reads each page once, a few at a time (one address, not two). A page that timed out is
    read again after the rest (at most 3 tries). Players the Portal hides from the server get one popup and come in
    through 📤 in the Portal tab, without asking the server again."""
    import requests
    import time as _t
    from nicegui.elements.upload_files import SmallFileUpload
    from nicegui.events import GenericEventArguments
    import data_layer
    import ht_paste as HP
    import page_import as P
    data_layer.init_user_db()
    ids = [490000000 + i for i in range(291)]
    never, login_only, late, slow = ids[5], ids[7], ids[9], ids[11]   # hidden / hidden / hidden / timed out once
    gets = {}

    class R:
        def __init__(self, text): self.text = text; self.status_code = 200

    def fake_get(url, **kw):
        pid = int(re.search(r'playerID=(\d+)', url).group(1))
        gets[pid] = gets.get(pid, 0) + 1
        if pid == slow and gets[pid] == 1:
            raise requests.exceptions.ReadTimeout('read timed out')
        if pid in (never, login_only, late):
            return R('<html>He was last seen having a pint at the local pub</html>')
        return R(f'PORTAL {pid}')

    def fake_parse(text):
        m = re.match(r'PORTAL (\d+)', text or '')
        if not m:
            return None
        return {'name': 'x', 'id': int(m.group(1)), 'wage': 16070, 'wage_text': '16,070 €', 'foreign': False,
                'updated': dt.date.today(), 'last_slot': 'IM', 'last_match_date': dt.date.today()}
    monkeypatch.setattr(HP, 'parse_portal', fake_parse)
    monkeypatch.setattr(requests, 'get', fake_get)
    monkeypatch.setattr(P, 'PORTAL_POPUP_IDLE', 20)
    monkeypatch.setattr(P, 'PORTAL_RETRY_PAUSE', 0.05)
    monkeypatch.setattr(P, 'PORTAL_BROWSER_IDLE', 3)
    csv = 'Name,PlayerID,Age,Days,TSI,Specialty\n' + ''.join(f'Speler {i},{p},25,10,150000,Quick\n' for i, p in enumerate(ids))
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    await asyncio.sleep(1.5)    # (let the page finish connecting: reading 291 rows keeps the test's fake browser busy)
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('big.csv', 'text/csv', csv.encode())])
    await user.should_see('291 players parsed')
    lay = user.client.layout
    page_ev = [l for l in lay._event_listeners.values() if l.type == 'tt_portal_page'][0]
    prog_ev = [l for l in lay._event_listeners.values() if l.type == 'tt_portal_progress'][0]
    t0 = _t.time()
    user.find('🌐 Wage & position from Hattrick Portal').click()
    sent = False
    for _ in range(240):
        await asyncio.sleep(0.25)
        if not sent:
            try:
                # 3 hidden (the slow one came in in round 2: since Nov 21 2026 the popup comes after round 3/3)
                await user.should_see('3 players need your Portal login', retries=1)
            except AssertionError:
                continue
            with lay:       # 📤 in the Portal tab: your browser sends the two it could load (all 3 tried)
                for pid in (login_only, late):
                    page_ev.handler(GenericEventArguments(sender=lay, client=user.client, args={'text': f'PORTAL {pid}'}))
                prog_ev.handler(GenericEventArguments(sender=lay, client=user.client, args={'done': 3, 'total': 3}))
            sent = True
        try:
            await user.should_see('290 wage(s)', retries=1); break
        except AssertionError:
            pass
    assert sent
    await user.should_see('290 wage(s)')
    await user.should_see('1 not filled')
    await user.should_see('✅ Hattrick Portal finished: 290/291 found.')
    assert _t.time() - t0 < 30
    assert gets[never] == gets[login_only] == gets[late] == 1       # hidden: asked once, no pointless rounds
    assert gets[slow] == 2                                           # timed out: back to him after the rest
    assert max(gets[p] for p in ids if p != slow) == 1               # one address per try
    t = [e for e in user.find(ui.table).elements if not e.is_deleted][0]
    lo = [r for r in t.rows if int(r.get('PlayerID') or 0) == login_only][0]
    assert lo['Loon'] == 16070.0 and 'Loon' not in lo['_missing']


async def test_portal_fetch_hidden_player_asks_once(user: User, monkeypatch):   # (user: the app is loaded first)
    """A player the Portal hides from visitors without a login: one request, not both addresses."""
    import requests
    import page_import as P
    calls = []

    class R:
        status_code = 200
        text = '<html>He was last seen having a pint at the local pub</html>'
    monkeypatch.setattr(requests, 'get', lambda u, **kw: calls.append(u) or R())
    assert P.portal_fetch(468731839) == (None, 'unknown') and len(calls) == 1 and '/Tracker/' in calls[0]


async def test_auto_estimate_keeps_htms_from_real_skills(user: User):   # (user: the app is loaded first)
    """Only HTMS missing (an HTP template): it's calculated from his real skills, not 'nothing to calculate'."""
    import page_import as P
    row = {'Positie': 'NCD', 'TSI': 137170.0, 'Loon': 42200.0, 'GK': 1.0, 'DE': 17.77, 'PM': 8.43, 'WI': 15.36,
           'Pas': 8.97, 'SC': 1.72, 'SH': 22.23, 'Leeftijd': 31, 'dag(en)': 37, 'Specialiteit': 'Unpredictable',
           'Vorm': 4, 'Conditie': 6}
    upd, note = P.auto_estimate(dict(row), {'HTMS'})
    assert upd['HTMS'] > 1000 and upd['HTMS28'] > 0 and upd['HTMS_est'] == 0 and 'HTMS calculated' in note
    assert set(upd) == {'HTMS', 'HTMS28', 'HTMS_est'}         # nothing else touched


def _big_htp_template(n):
    head = ('PlayerID;FirstName;NickName;LastName;Age;AgeDays;TSI;Salary;SalaryAbroad;InjuryLevel;Cards;TransferListed;'
            'OwningUserID;OwningTeamID;IsAbroad;NativeLeagueID;OwningLeagueID;OwningLeagueName;IsNationalTeam;WasNationalTeam;'
            'Agreeability;Aggressiveness;Honesty;Loyalty;Experience;Leadership;Specialty;SpecialtyName;PlayerForm;StaminaSkill;'
            'KeeperSkill;PlaymakerSkill;ScorerSkill;PassingSkill;WingerSkill;DefenderSkill;SetPiecesSkill;EtalonID;EtalonName;'
            'Potential;DiffTraining;TrainingType;StaminaTrainingPart;TrainingName;TrainingType_Last;StaminaTrainingPart_Last;'
            'TrainingLevel;NewTrainingLevel;TrainingLevel_Last;TrainerSkill;TeamTrainerSkill;TeamTrainerLeadership;'
            'AssistantTrainerLevels;FormCoachLevels;MedicLevels;MatchID;PositionCode;PlayerCategoryID;PlayerCategoryName;'
            'MatchTime;Rating;RatingEndOfGame;Updated;UpdatedSkills;OwnerNotes;LastScoutNote')
    row = ('{pid};Test;;Speler{i};31;37;137170;422000;422000;0;2;0;7410311;767483;0;14;14;Nederland;0;1;0;3;1;13;13;3;4;U;4;6;'
           '1;8,4295;1,7192;8,9726;15,3621;17,7669;22,2296;0;;0;0;3;10;Defending;3;10;100;-1;100;-1;8;7;10;0;5;770053594;102;3;'
           'Central Defender;91;6,5;5;23-8-2026 04:33;3-4-2026 09:25;;')
    return ('\r\n'.join([head] + [row.format(pid=480000000 + i, i=i) for i in range(n)]) + '\r\n').encode('utf-8')


async def test_bulk_auto_calc_htp_template_291(user: User):
    """291 players from an HTP template (wage, skills and last-match position in the file): Auto-calculate runs straight
    away (no 'Step 1 first?' for positions from the last match) and fills in HTMS for every player."""
    from nicegui.elements.upload_files import SmallFileUpload
    import data_layer
    import page_import as P
    data_layer.init_user_db()
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('Template_HTP.csv', 'text/csv', _big_htp_template(291))])
    await user.should_see('291 players parsed')
    t = [e for e in user.find(ui.table).elements if not e.is_deleted][0]
    assert all(P.missing_set(r) == {'HTMS'} for r in t.rows)
    for r in t.rows:
        r['HTMS'] = None                                  # (so we can see the calculation filled it in)
    user.find('🧮 Auto-calculate missing values').click()
    for _ in range(120):
        await asyncio.sleep(0.25)
        if all(r.get('_auto') for r in t.rows):
            break
    assert not [d for d in user.find(ui.dialog).elements if d.value]      # no 'Step 1 first?'
    assert all(r.get('_auto') and (r.get('HTMS') or 0) > 1000 for r in t.rows)
    await user.should_see('Auto-calculated 291 player(s)')


async def test_bookmark_loads_in_passes(user: User):   # (user: the app is loaded first)
    """📤 in the Portal tab: one address per try, everyone's first try before anyone's second, 3 tries at most."""
    import page_receive as R
    js = R.BOOKMARKLET
    assert 'for(let k=0;k<3&&left.length;k++)' in js and "read('/Tracker/Player.aspx?playerID='+id)" in js
    # the old /Player.aspx no longer answers (Nov 20 2026: it hung): only the Tracker address, also for the out-of-sight one
    assert "'/Player.aspx" not in js and "f.src='/Tracker/Player.aspx?playerID='" in js
    assert "for(const u of['/Tracker/Player.aspx" not in js           # (the old one asked both addresses every try)



async def test_portal_page_that_hangs_doesnt_stall_the_import(user: User, monkeypatch):
    """A Portal page that never finishes: after PORTAL_TRY_LIMIT it counts as too slow, the others go on, 'Stop, keep
    what's found' ends it, and a line says it's finished (a 225-player import seemed stuck at 'round 2/3')."""
    import time as _t
    from nicegui.elements.upload_files import SmallFileUpload
    import data_layer
    import page_import as P
    data_layer.init_user_db()
    ids = [491000000 + i for i in range(12)]
    hang = ids[3]

    def fake_fetch(pid):
        if pid == hang:
            _t.sleep(5)                     # (a page that keeps loading)
            return None, 'timeout'
        return ({'name': 'x', 'id': pid, 'wage': 16070, 'wage_text': '16,070 €', 'foreign': False,
                 'updated': dt.date.today(), 'last_slot': 'IM', 'last_match_date': dt.date.today()}, '')
    monkeypatch.setattr(P, 'portal_fetch', fake_fetch)
    monkeypatch.setattr(P, 'PORTAL_TRY_LIMIT', 0.5)
    monkeypatch.setattr(P, 'PORTAL_HEALTH_LIMIT', 0.5)        # (the 5-player check gets more time normally)
    monkeypatch.setattr(P, 'PORTAL_RETRY_PAUSE', 0.05)
    monkeypatch.setattr(P, 'PORTAL_POPUP_IDLE', 30)
    csv = 'Name,PlayerID,Age,Days,TSI,Specialty\n' + ''.join(f'Speler {i},{p},25,10,150000,Quick\n' for i, p in enumerate(ids))
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('hang.csv', 'text/csv', csv.encode())])
    await user.should_see('12 players parsed')
    t0 = _t.time()
    user.find('🌐 Wage & position from Hattrick Portal').click()
    await user.should_see('1 players need your Portal login', retries=40)
    # a panel in the corner that doesn't block the page, with the 📤 bookmark to drag right inside it
    dlg = [d for d in user.find(ui.dialog).elements if d.value][0]
    assert 'seamless' in dlg.props and dlg.props.get('position') == 'bottom' and 'tt-corner-dlg' in dlg.classes
    assert any('tt-bm-link' in (h.content or '') for h in user.find(ui.html).elements)
    user.find("Stop, keep what's found").click()
    await user.should_see('✅ Hattrick Portal finished: 11/12 found.', retries=60)
    assert _t.time() - t0 < 20


async def test_import_start_over_after_a_new_file(user: User):
    """'Start over' is there right after loading a file too (not only for an import that came back from a draft)."""
    from nicegui.elements.upload_files import SmallFileUpload
    import data_layer
    data_layer.init_user_db()
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    csv = 'Name,PlayerID,Age,Days,TSI,Specialty\nJan Opnieuw,492000001,25,10,150000,Quick\n'
    await up.handle_uploads([SmallFileUpload('one.csv', 'text/csv', csv.encode())])
    await user.should_see('1 players parsed')
    user.find('Start over').click()
    await user.should_see('No file uploaded yet')


def test_match_rows_american_dates_and_types():
    """A Hattrick player page in American English (11-15-2026, 11-6-2026): every row is read, with its type from the
    icon (league, cup, national friendly, friendly with cup rules, Nations Cup / World Cup = national team)."""
    import ht_paste as HP
    rows = [("11-15-2026\tRetro All Stars - Croft Town\t2 - 1\tInner Midfielder  (93')", 'League'),
            ("11-10-2026\tTyne and Wear T - Croft Town\t0 - 6\tInner Midfielder  (91')", 'English Cup'),
            ("11-6-2026\tMalta - England\t0 - 2\tCentral Defender  (91')", 'National friendly'),
            ("11-1-2026\tPszowski Górnik - Croft Town\t0 - 4\tInner Midfielder  (92')", 'Friendly (Cup Rules)'),
            ("10-23-2026\tBrasil - England\t7 - 6\tInner Midfielder  (120')", 'Nations Cup'),
            ("10-12-2026\tEngland - Spain\t1 - 0\tInner Midfielder  (91')", 'World Cup')]
    ms = HP.parse_page_matches('', [{'text': t, 'icons': i} for t, i in rows])
    assert [(m['date'].isoformat(), m['type'], m['slot']) for m in ms] == [
        ('2026-11-15', 'league', 'IM'), ('2026-11-10', 'cup', 'IM'), ('2026-11-06', 'friendly', 'CD'),
        ('2026-11-01', 'friendly', 'IM'), ('2026-10-23', 'nt', 'IM'), ('2026-10-12', 'nt', 'IM')]
    assert HP.match_position_analysis(ms)['main'] == 'IM'
    # a Dutch page stays day first (15-11-2026), also with single digits (6-11-2026)
    nl = HP.parse_page_matches('', [{'text': "6-11-2026\tMalta - Nederland\t0 - 2\tCentrale verdediger (91')", 'icons': 'Oefenwedstrijd'},
                                    {'text': "15-11-2026\tA - B\t2 - 1\tCentrale middenvelder (93')", 'icons': 'Competitie'}])
    assert [m['date'].isoformat() for m in nl] == ['2026-11-06', '2026-11-15']


async def test_enumerate_grid_same_as_matrix_way(user: User):   # (user: the app is loaded first)
    """The faster TSI filter (sums of cubes) keeps the same combinations as the old matrix product: a combination is
    kept when its TSI at the low form / stamina is at most the TSI and at the high end at least the TSI."""
    import numpy as np
    import ht_engine as H
    for tsi, age, f, c in ((300000, 30, 7, 7), (150000, 33, 6, 8), (420000, 27, 8, 6)):
        H._ENUM_GRID_CACHE.clear()
        out = H.enumerate_outcomes(tsi, 50000, age, 20, 'Quick', f, c, 'NIM', False,
                                   {'DE': 10, 'PM': 16, 'WI': 6, 'Pas': 10, 'SC': 6})
        assert out is not None
        got = H._ENUM_GRID_CACHE[next(iter(H._ENUM_GRID_CACHE))]
        agef = max(0.125, 1 - 0.125 * (age - 27)) if age > 27 else 1.0

        def tsi_of(x, ff, cc):
            return (((x - 1) ** 3) @ H.OUTCOME_TSI_W) ** 2 * np.sqrt((cc - 1) * (ff - 1)) / 1000 * agef
        assert np.all(tsi_of(got.astype(np.float64), f, c) <= tsi * (1 + 1e-6))
        assert np.all(tsi_of(got.astype(np.float64) + 0.999, f + 0.99, c + 0.99) >= tsi * (1 - 1e-6))
        assert len(got) > 1000


async def test_portal_panel_explains_slow_first_fetch(user: User, monkeypatch):
    """Pages from your browser come in slowly: the panel says the Portal is fetching them from Hattrick for the first
    time, with the minutes left."""
    from nicegui.elements.upload_files import SmallFileUpload
    from nicegui.events import GenericEventArguments
    import data_layer
    import page_import as P
    data_layer.init_user_db()
    ids = [492500000 + i for i in range(5)]
    monkeypatch.setattr(P, 'portal_fetch', lambda pid: (None, 'unknown'))      # all hidden from the server
    monkeypatch.setattr(P, 'PORTAL_SLOW_PER_PLAYER', 0.5)
    monkeypatch.setattr(P, 'PORTAL_POPUP_IDLE', 30)
    import re
    # (the walk starts by itself in the Portal tab; a browser answers at once when that tab isn't there)
    user.javascript_rules[re.compile(r'.*w\.location\.href = .*', re.S)] = lambda m: False
    csv = 'Name,PlayerID,Age,Days,TSI,Specialty\n' + ''.join(f'Langzaam {i},{p},25,10,150000,Quick\n' for i, p in enumerate(ids))
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('slow.csv', 'text/csv', csv.encode())])
    await user.should_see('5 players parsed')
    lay = user.client.layout
    prog_ev = [l for l in lay._event_listeners.values() if l.type == 'tt_portal_progress'][0]
    user.find('🌐 Wage & position from Hattrick Portal').click()
    await user.should_see('5 players need your Portal login', retries=40)
    with lay:
        prog_ev.handler(GenericEventArguments(sender=lay, client=user.client, args={'done': 1, 'total': 5}))
    await asyncio.sleep(2.5)
    with lay:
        prog_ev.handler(GenericEventArguments(sender=lay, client=user.client, args={'done': 2, 'total': 5}))
    await user.should_see('fetching these players from Hattrick for the first time', retries=30)
    user.find("Stop, keep what's found").click()
    await user.should_see('✅ Hattrick Portal finished', retries=40)


async def test_portal_panel_closes_itself_when_browser_done(user: User, monkeypatch):
    """Your browser sent every page: the panel closes by itself (no Stop needed). (The popup comes after the server's
    3 rounds and Hattid since Nov 21 2026, so no retry is waiting any more then.)"""
    import re
    import datetime as dt
    from nicegui.elements.upload_files import SmallFileUpload
    from nicegui.events import GenericEventArguments
    import data_layer
    import ht_paste as HP
    import page_import as P
    data_layer.init_user_db()
    ids = [492600000 + i for i in range(4)]
    monkeypatch.setattr(P, 'portal_fetch', lambda pid: (None, 'timeout' if pid == ids[0] else 'unknown'))
    monkeypatch.setattr(P, 'PORTAL_RETRY_PAUSE', 0.3)
    monkeypatch.setattr(P, 'PORTAL_POPUP_IDLE', 60)

    def fake_parse(text):
        m = re.match(r'PORTAL (\d+)', text or '')
        return {'name': 'x', 'id': int(m.group(1)), 'wage': 16070, 'wage_text': '16,070 €', 'foreign': False,
                'updated': dt.date.today(), 'last_slot': 'IM', 'last_match_date': dt.date.today()} if m else None
    monkeypatch.setattr(HP, 'parse_portal', fake_parse)
    csv = 'Name,PlayerID,Age,Days,TSI,Specialty\n' + ''.join(f'Klaar {i},{p},25,10,150000,Quick\n' for i, p in enumerate(ids))
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('done.csv', 'text/csv', csv.encode())])
    await user.should_see('4 players parsed')
    lay = user.client.layout
    page_ev = [l for l in lay._event_listeners.values() if l.type == 'tt_portal_page'][0]
    prog_ev = [l for l in lay._event_listeners.values() if l.type == 'tt_portal_progress'][0]
    user.find('🌐 Wage & position from Hattrick Portal').click()
    await user.should_see('4 players need your Portal login', retries=40)
    with lay:
        for pid in ids:
            page_ev.handler(GenericEventArguments(sender=lay, client=user.client, args={'text': f'PORTAL {pid}'}))
        prog_ev.handler(GenericEventArguments(sender=lay, client=user.client, args={'done': 4, 'total': 4}))
    await asyncio.sleep(4.0)
    assert not [d for d in user.find(ui.dialog).elements if d.value]         # closed without pressing Stop
    await user.should_see('✅ Hattrick Portal finished: 4/4 found.', retries=60)


async def _walk_setup(user, monkeypatch, ids, name):
    import datetime as dt
    from nicegui.elements.upload_files import SmallFileUpload
    import data_layer
    import page_import as P
    data_layer.init_user_db()
    monkeypatch.setattr(P, 'PORTAL_WALK_POLL', 0.2)
    monkeypatch.setattr(P, 'PORTAL_WALK_WAIT', 1.0)
    monkeypatch.setattr(P, 'PORTAL_WALK_DWELL', 0.3)
    monkeypatch.setattr(P, 'PORTAL_POPUP_IDLE', 60)
    csv = 'Name,PlayerID,Age,Days,TSI,Specialty\n' + ''.join(f'{name} {i},{p},25,10,150000,Quick\n' for i, p in enumerate(ids))
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('walk.csv', 'text/csv', csv.encode())])
    await user.should_see(f'{len(ids)} players parsed')

    def info(pid):
        return {'name': 'x', 'id': int(pid), 'wage': 16070, 'wage_text': '16,070 €', 'foreign': False,
                'updated': dt.date.today(), 'last_slot': 'IM', 'last_match_date': dt.date.today()}
    return info


def _click_open_portal_tab(user):
    """The button opens the Portal tab in your browser and tells the server to start walking it."""
    from nicegui.events import GenericEventArguments
    lay = user.client.layout
    ev = [l for l in lay._event_listeners.values() if l.type == 'tt_portal_walk'][-1]
    with lay:
        ev.handler(GenericEventArguments(sender=lay, client=user.client, args={}))


async def test_portal_tab_walk_loads_hidden_players(user: User, monkeypatch):
    """Players the Portal hides from the server: the app walks your Portal tab through them; once your logged-in tab
    opened one, the server reads him. All found, the panel closes by itself (no 📤, no Stop)."""
    import re
    import page_import as P
    ids = [492700000 + i for i in range(4)]
    walked = []
    info = await _walk_setup(user, monkeypatch, ids, 'Wandel')
    monkeypatch.setattr(P, 'portal_fetch', lambda pid: (info(pid), '') if pid in walked else (None, 'unknown'))

    def moved(m):
        walked.append(int(re.search(r'playerID=(\d+)', m.group(1)).group(1)))
        return True
    user.javascript_rules[re.compile(r'.*w\.location\.href = "([^"]+)".*', re.S)] = moved
    user.find('🌐 Wage & position from Hattrick Portal').click()
    await user.should_see('4 players need your Portal login', retries=40)
    assert 'walks it through these players' in ' '.join(l.text for l in user.find(ui.label).elements)
    _click_open_portal_tab(user)
    await user.should_see('✅ Hattrick Portal finished: 4/4 found.', retries=80)
    assert walked == ids                                                        # one by one, in order, each once
    assert not [d for d in user.find(ui.dialog).elements if d.value]


async def test_portal_tab_walk_closed_tab_and_login_hint(user: User, monkeypatch):
    """Portal tab closed: the panel says so and waits for the button. Nothing comes through: 'logged in there?'."""
    import re
    import page_import as P
    ids = [492800000 + i for i in range(4)]
    await _walk_setup(user, monkeypatch, ids, 'Dicht')
    monkeypatch.setattr(P, 'portal_fetch', lambda pid: (None, 'unknown'))      # not logged in: never visible
    tab = {'open': False}
    user.javascript_rules[re.compile(r'.*w\.location\.href = .*', re.S)] = lambda m: tab['open']
    user.find('🌐 Wage & position from Hattrick Portal').click()
    await user.should_see('4 players need your Portal login', retries=40)
    _click_open_portal_tab(user)
    await user.should_see('The Portal tab was closed', retries=40)
    tab['open'] = True
    _click_open_portal_tab(user)
    await user.should_see('are you logged in in the Portal tab?', retries=60)
    await user.should_see('✅ Hattrick Portal finished: 0/4 found.', retries=400)   # walked them all (3 passes): ends by itself


async def test_portal_tab_walk_second_pass_and_small_window(user: User, monkeypatch):
    """A player the Portal is slow with: missed on the first pass, walked again at the end and found. The Portal opens
    as a small window of its own (minimize it), not a tab in front of Tooltrick."""
    import re
    import page_import as P
    ids = [492900000 + i for i in range(3)]
    walked = []
    info = await _walk_setup(user, monkeypatch, ids, 'Traag')
    slow = ids[1]
    monkeypatch.setattr(P, 'portal_fetch', lambda pid: (info(pid), '') if walked.count(pid) >= (2 if pid == slow else 1)
                        else (None, 'unknown'))

    def moved(m):
        walked.append(int(re.search(r'playerID=(\d+)', m.group(1)).group(1)))
        return True
    user.javascript_rules[re.compile(r'.*w\.location\.href = "([^"]+)".*', re.S)] = moved
    user.find('🌐 Wage & position from Hattrick Portal').click()
    await user.should_see('3 players need your Portal login', retries=40)
    btn = [b for b in user.find(ui.button).elements if 'Open the Portal tab' in (b.text or '')][0]
    js = ' '.join(str(l.js_handler) for l in btn._event_listeners.values())
    assert '"ttHtp"' in js and 'popup' not in js           # a normal tab again (the panel itself can be made small)
    _click_open_portal_tab(user)
    await user.should_see('✅ Hattrick Portal finished: 3/3 found.', retries=100)
    assert walked == ids + [slow]                  # first pass everyone, second pass only the one still missing


async def test_save_import_rows_batched_same_as_before(user: User):   # (user: the app is loaded first)
    """Saving an import in a few statements (Turso: every statement is a round trip; 214 players took ~1,700):
    previous row to history, TSI-at-22 kept, a copy without PlayerID replaced, abroad flag kept, watchlist filled."""
    import pandas as pd
    import data_layer
    import page_import as P
    data_layer.init_user_db()
    u = 'batchtest'
    conn = data_layer.get_db_connection()
    conn.execute('DELETE FROM skills_data WHERE LOWER(username)=?;', (u,))
    conn.execute('DELETE FROM player_history WHERE LOWER(username)=?;', (u,))
    conn.execute('INSERT INTO skills_data (username, PlayerID, Speler, Positie, Leeftijd, "dag(en)", TSI, Loon, "Foreign", '
                 'TSI_22) VALUES (?,?,?,?,?,?,?,?,?,?);', (u, 494000001, 'Oud Een', 'NIM', 27, 10, 300000, 50000, 1, 123456))
    conn.execute('INSERT INTO skills_data (username, PlayerID, Speler, Positie, Leeftijd, "dag(en)", TSI, Loon) '
                 'VALUES (?,?,?,?,?,?,?,?);', (u, 0, 'Oud Twee', 'NCD', 30, 5, 200000, 40000))
    conn.commit(); conn.close()
    rows = [dict(username=u, PlayerID=494000001, Speler='Oud Een', Positie='NIM', Leeftijd=27, **{'dag(en)': 30},
                 TSI=310000, Loon=51000, _file_foreign=None),
            dict(username=u, PlayerID=494000002, Speler='Oud Twee', Positie='NCD', Leeftijd=30, **{'dag(en)': 20},
                 TSI=210000, Loon=41000, _file_foreign=None),
            dict(username=u, PlayerID=494000003, Speler='Nieuw Drie', Positie='NWB', Leeftijd=22, **{'dag(en)': 1},
                 TSI=150000, Loon=20000, _file_foreign=0)]
    out = P.save_import_rows(u, pd.DataFrame(rows))
    assert list(out['Foreign']) == [1, 0, 0]                       # kept / no earlier flag / from the file
    assert list(out['TSI_22'])[0] == 123456 and list(out['TSI_22'])[2] == 150000   # kept / 22 now: from this import
    db = data_layer.load_user_db.__wrapped__(u) if hasattr(data_layer.load_user_db, '__wrapped__') else None
    conn = data_layer.get_db_connection()
    got = conn.execute('SELECT Speler, PlayerID, TSI FROM skills_data WHERE LOWER(username)=? ORDER BY Speler;', (u,)).fetchall()
    hist = conn.execute('SELECT Speler, TSI FROM player_history WHERE LOWER(username)=? ORDER BY Speler;', (u,)).fetchall()
    conn.close()
    assert got == [('Nieuw Drie', 494000003, 150000), ('Oud Een', 494000001, 310000), ('Oud Twee', 494000002, 210000)]
    assert hist == [('Oud Een', 300000), ('Oud Twee', 200000)]     # the copy without PlayerID was replaced, archived
    data_layer.create_watchlist(u, 'Batch')
    assert P.add_names_to_watchlist(u, 'Batch', ['Oud Een', 'Nieuw Drie']) == 2
    assert sorted(data_layer.get_watchlists(u)['Batch']) == ['Nieuw Drie', 'Oud Een']


async def test_reimport_over_placeholder_skills_gets_calculated(user: User):
    """A player an older version saved with the 5-5-5-4-5 placeholder skills: re-imported, those don't count as his
    skills ('Nothing to calculate' and the skills stayed 5-5-5, Nov 2026); auto-calculate fills them in. And the
    import has a small legend of its symbols."""
    from nicegui.elements.upload_files import SmallFileUpload
    import data_layer
    import page_import as P
    data_layer.init_user_db()
    pid = 495000001
    conn = data_layer.get_db_connection()
    conn.execute('DELETE FROM skills_data WHERE PlayerID=?;', (pid,))
    conn.execute('INSERT INTO skills_data (username, PlayerID, Speler, Positie, Leeftijd, "dag(en)", Specialiteit, TSI, Loon, '
                 'HTMS, GK, DE, PM, WI, Pas, SC, SH) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?);',
                 ('admin', pid, 'Plaats Houder', 'NIM', 28, 10, 'Quick', 250000, 60000, 900, 1, 5, 5, 5, 4, 5, 1))
    conn.commit(); conn.close()
    data_layer.load_user_db.clear()
    assert P.placeholder_skills({'DE': 5, 'PM': 5, 'WI': 5, 'Pas': 4, 'SC': 5}) and \
        not P.placeholder_skills({'DE': 5, 'PM': 15.2, 'WI': 5, 'Pas': 4, 'SC': 5})
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    csv = 'Name,PlayerID,Age,Days,TSI,Specialty\nPlaats Houder,%d,28,40,260000,Quick\n' % pid
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('ph.csv', 'text/csv', csv.encode())])
    await user.should_see('1 players parsed')
    await user.should_see('ℹ️ What the symbols mean')
    user.find('🧮 Auto-calculate missing values').click()
    await user.should_see('Auto-calculated 1 player(s)', retries=200)
    tbl = user.find(ui.table).elements.pop()
    row = [r for r in tbl.rows if int(r.get('PlayerID') or 0) == pid][0]
    assert not P.placeholder_skills(row) and float(row['PM']) > 8          # real calculated skills, not 5-5-5


async def test_edited_mark_in_data_column(user: User):   # (user: the app is loaded first)
    """A player changed by hand with ✏️ gets '✏️ edited' in the Data column (and in the legend)."""
    import page_import as P
    assert P.data_badge({'_missing': 'skills', '_auto': True, '_edited': True}).endswith('· ✏️ edited')
    assert 'edited' not in P.data_badge({'_missing': ''})
    # the legend: one simple line per symbol (Nov 21 2026), the pencil once
    assert [sym for sym, _ in P.IMPORT_LEGEND] == ['🆕', '⚠️', '🧮', '♻️', '✏️']


async def test_complete_check_only_when_all_have_wage_and_skills(user: User):   # (user: app loaded first)
    """✅ Complete under the table: every player has a wage, and skills from the file or calculated."""
    import page_import as P
    assert P.import_complete([{'_missing': ''}, {'_missing': 'skills', '_auto': True}])
    assert P.import_complete([{'_missing': 'Positie'}])               # (position doesn't count)
    assert not P.import_complete([{'_missing': ''}, {'_missing': 'Loon'}])       # a wage missing
    assert not P.import_complete([{'_missing': 'skills'}])            # skills not calculated yet
    assert not P.import_complete([])
    rows = [{'_missing': ''}, {'_missing': 'skills', '_auto': True}, {'_missing': 'Loon'}]
    assert sum(P.row_complete(r) for r in rows) == 2      # the ⏳ counter: 2 of 3 complete


async def test_hattid_fetch_reads_wage_abroad_and_position(user: User, monkeypatch):   # (user: app loaded first)
    """Hattid's data: wage in 1/10 euro as paid (Sammarini abroad: 781,560 -> €78,156, the Portal's 65,130 + 20%),
    abroad when his league isn't his native one, the general position as a match slot."""
    import requests
    import page_import as P
    monkeypatch.delenv('TT_NO_HATTID', raising=False)

    class R:
        def __init__(self, j, code=200): self._j, self.status_code = j, code
        def json(self): return self._j
    det = {'firstName': 'Umberto', 'lastName': 'Sammarini', 'nativeLeagueId': 163,
           'currentPlayerCharacteristics': {'position': 'winger', 'salary': 781560, 'tsi': 337930}}
    monkeypatch.setattr(requests, 'get', lambda url, **k: R(det) if url.endswith('/playerDetails') else R({'leagueId': 37}))
    info, why = P.hattid_fetch(469038146)
    assert why == '' and info['wage'] == 78156.0 and info['foreign'] is True and info['tracker_group'] == 'W'
    assert info['source'] == 'hattid' and info['name'] == 'Umberto Sammarini'
    assert info['tsi'] == 337930 and 'form' in info
    det['currentPlayerCharacteristics'].update(form=6, age=1912)      # Hattid's age in days: 17 years 8 days
    info, _ = P.hattid_fetch(469038146)
    assert (info['form'], info['age'], info['days']) == (6, 17, 8) and 'stamina' not in info
    assert info['spec'] == 'None' and info['injury'] == 0               # no specialty / injuryLevel given: healthy
    det['currentPlayerCharacteristics'].update(speciality=2, injuryLevel=3)
    info, _ = P.hattid_fetch(469038146)
    assert (info['spec'], info['injury']) == ('Quick', 3)
    monkeypatch.setattr(requests, 'get', lambda url, **k: R({}, 404))
    assert P.hattid_fetch(1) == (None, 'hattid_missing')


@pytest.fixture(autouse=True)
def _no_real_hattid(monkeypatch):
    """Tests never ask the real hattid.com (a test that brings its own Hattid patches hattid_fetch or unsets this)."""
    monkeypatch.setenv('TT_NO_HATTID', '1')


async def test_portal_tab_still_open_walks_without_click(user: User, monkeypatch):
    """The Portal tab from an earlier run is still open: the walk starts by itself (only a new tab needs a click)."""
    import re
    import page_import as P
    ids = [497100000 + i for i in range(3)]
    walked = []
    info = await _walk_setup(user, monkeypatch, ids, 'Open')
    monkeypatch.setattr(P, 'portal_fetch', lambda pid: (info(pid), '') if pid in walked else (None, 'unknown'))
    user.javascript_rules[re.compile(r'.*__ttHtpWin && !window.__ttHtpWin.closed.*', re.S)] = lambda m: True

    def moved(m):
        walked.append(int(re.search(r'playerID=(\d+)', m.group(1)).group(1)))
        return True
    user.javascript_rules[re.compile(r'.*w\.location\.href = "([^"]+)".*', re.S)] = moved
    user.find('🌐 Wage & position from Hattrick Portal').click()
    await user.should_see('✅ Hattrick Portal finished: 3/3 found.', retries=150)      # no click on the button
    assert walked == ids


def _hattid_info(slot='IM', wage=41000.0):
    return lambda pid: ({'name': 'x', 'id': pid, 'wage': wage, 'wage_text': 'Hattid', 'foreign': False, 'updated': None,
                         'last_slot': None, 'tracker_group': slot, 'source': 'hattid'}, '')


async def test_portal_button_checks_5_then_says_not_working(user: User, monkeypatch):
    """🌐 Portal (Nov 21 2026, two buttons): the first 5 players one at a time; no answer for any -> it stops at once
    and says the Portal isn't working right now, use ⚡ Hattid (it doesn't ask Hattid by itself, nor wait minutes)."""
    import time as _t
    import page_import as P
    ids = [499000000 + i for i in range(8)]
    calls = []
    await _walk_setup(user, monkeypatch, ids, 'Dood')
    monkeypatch.setattr(P, 'portal_fetch', lambda pid: (calls.append(pid), (None, 'error'))[1])
    monkeypatch.setattr(P, 'hattid_fetch', lambda pid: (_ for _ in ()).throw(AssertionError('no Hattid on the Portal button')))
    t0 = _t.time()
    user.find('🌐 Wage & position from Hattrick Portal').click()
    await user.should_see("The Hattrick Portal isn't working right now", retries=100)
    assert calls == ids[:5] and _t.time() - t0 < 10          # only the 5 checks, one by one; no rounds, no panel
    # down from the start: one message, no list of every player
    try:
        links = user.find(ui.link).elements
    except AssertionError:
        links = []                                           # (no links at all on the page)
    assert not [l for l in links if 'Dood' in (l.text or '')]
    assert not [d for d in user.find(ui.dialog).elements if d.value]


async def test_hattid_button_fills_everyone_and_stop_works(user: User, monkeypatch):
    """⚡ Hattid: wage and general position for everyone (marked '· Hattid', no Portal asked); ⏹ Stop ends it at once
    and keeps what's there (Stop went on through the whole list before, Nov 21 2026)."""
    import time as _t
    import page_import as P
    ids = [499100000 + i for i in range(30)]
    await _walk_setup(user, monkeypatch, ids, 'Hattid')
    monkeypatch.setattr(P, 'portal_fetch', lambda pid: (_ for _ in ()).throw(AssertionError('no Portal on the Hattid button')))
    monkeypatch.setattr(P, 'HATTID_PAUSE', 0.3)
    monkeypatch.setattr(P, 'hattid_fetch', _hattid_info('IM', 41000.0))
    user.find('⚡ Wage & position from Hattid').click()
    await asyncio.sleep(1.2)                                   # a few are in
    t0 = _t.time()
    stop = [b for b in user.find(ui.button).elements if 'Stop, keep' in (b.text or '') and b.visible][0]
    for l in stop._event_listeners.values():
        if l.type == 'click':
            l.handler(None)
    await user.should_see('✅ Hattid finished:', retries=60)
    assert _t.time() - t0 < 3                                  # Stop: at once
    rows = user.find(ui.table).elements.pop().rows
    got = [r for r in rows if '· Hattid' in str(r.get('Data'))]
    assert 0 < len(got) < 30 and all(r['Positie'] == 'NIM' and float(r['Loon']) == 41000.0 for r in got)


async def test_hattid_button_all_found(user: User, monkeypatch):
    """⚡ Hattid without Stop: everyone found, finished by itself."""
    import page_import as P
    ids = [499200000 + i for i in range(4)]
    await _walk_setup(user, monkeypatch, ids, 'Alle')
    monkeypatch.setattr(P, 'HATTID_PAUSE', 0.0)
    monkeypatch.setattr(P, 'hattid_fetch', _hattid_info('FW', 30000.0))
    user.find('⚡ Wage & position from Hattid').click()
    await user.should_see('✅ Hattid finished: 4/4 found.', retries=100)
    rows = {int(r['PlayerID']): r for r in user.find(ui.table).elements.pop().rows}
    assert all(rows[p]['Positie'] == 'NFW' and '· Hattid' in rows[p]['Data'] for p in ids)


async def test_portal_walk_stops_when_nothing_comes_through(user: User, monkeypatch):
    """The Portal answers but hides everyone, and the tab-walk gets nothing for the first 5 (Nov 20 2026: the Portal
    wasn't fetching players at all): the walk stops and says use ⚡ Hattid, instead of waiting through every player."""
    import re
    import page_import as P
    ids = [499300000 + i for i in range(9)]
    await _walk_setup(user, monkeypatch, ids, 'Stil')
    monkeypatch.setattr(P, 'portal_fetch', lambda pid: (None, 'unknown'))
    walked = []
    user.javascript_rules[re.compile(r'.*w\.location\.href = "([^"]+)".*', re.S)] = lambda m: walked.append(1) or True
    user.find('🌐 Wage & position from Hattrick Portal').click()
    await user.should_see("isn't fetching hidden players right now", retries=300)
    assert len(walked) == 5                                    # stopped after 5, not all 9 (x3 passes)


async def test_stop_is_quick_during_portal_retry_pause(user: User, monkeypatch):
    """⏹ Stop while the Portal waits between its rounds (8 s): the run ends within a second, not after the pause
    (Stop lagged, Nov 21 2026); the button says 'Stopping…' at once."""
    import time as _t
    import page_import as P
    ids = [499400000 + i for i in range(6)]
    await _walk_setup(user, monkeypatch, ids, 'Pauze')
    monkeypatch.setattr(P, 'portal_fetch', lambda pid: (None, 'timeout') if pid == ids[0] else (None, 'unknown'))
    monkeypatch.setattr(P, 'PORTAL_HEALTH_LIMIT', 0.5)
    monkeypatch.setattr(P, 'PORTAL_RETRY_PAUSE', 8.0)
    user.find('🌐 Wage & position from Hattrick Portal').click()
    await user.should_see('round 2/3', retries=100)
    # the Portal-login popup only after round 3/3 and Hattid (Nov 21 2026), so not during the pause
    assert not [d for d in user.find(ui.dialog).elements if d.value]
    stop = [b for b in user.find(ui.button).elements if "Stop, keep what's found" in (b.text or '') and b.visible
            and 'amber' in str(b.props.get('color', ''))][0]
    t0 = _t.time()
    for l in stop._event_listeners.values():
        if l.type == 'click':
            l.handler(None)
    assert 'Stopping' in stop.text and not stop.enabled
    await user.should_see('✅ Hattrick Portal finished', retries=60)
    assert _t.time() - t0 < 2.5


async def test_faster_calculation_same_results(user: User):   # (user: the app is loaded first)
    """The wage check from a small table and the TSI band (Nov 21 2026, auto-calc slow on Render): exactly the same
    combinations as the plain way, for whole levels and with training / ageing shifts."""
    import numpy as np
    import ht_engine as H
    rng = np.random.default_rng(3)
    lv = rng.integers(1, 23, size=(4000, 5)).astype(np.float32)
    for add in (0.0, 0.999):
        assert np.array_equal(H._outcome_wage_base_lv(lv, add), H._outcome_wage_base(lv + add))
    shifted = {2: np.maximum(lv[:, 2] - 0.37, 1.0)}
    want = lv.copy(); want[:, 2] = shifted[2]
    assert np.array_equal(H._outcome_wage_base_lv(lv, 0.0, shifted), H._outcome_wage_base(want))
    # TSI band: the same rows as testing all of them
    H._ENUM_GRID_CACHE.clear()
    for tsi, f, c in ((150000, 6, 7), (488330, 7, 8), (31000, 5, 5)):
        r = H.enumerate_outcomes(tsi, tsi * 0.15, 27, 10, 'Quick', f, c, 'NIM', False, {k: 12 for k in H.OUTCOME_SKILLS})
        top = [int(min(22, 1 + ((tsi * 1000.0 / (np.sqrt(max((c - 1) * (f - 1), 1e-6)))) ** 0.5 / w) ** (1 / 3)))
               for w in H.OUTCOME_TSI_W]
        g = np.meshgrid(*[np.arange(1, t + 1) for t in top], indexing='ij')
        allc = np.stack([x.ravel() for x in g], 1).astype(np.float64)
        k_lo = np.sqrt((c - 1) * (f - 1)) / 1000
        k_hi = np.sqrt((c + 0.99 - 1) * (f + 0.99 - 1)) / 1000
        lo = (((allc - 1) ** 3) @ H.OUTCOME_TSI_W) ** 2 * k_lo
        hi = (((allc - 1 + 0.999) ** 3) @ H.OUTCOME_TSI_W) ** 2 * k_hi
        n_plain = int(((lo <= tsi) & (hi >= tsi)).sum())
        key = [k for k in H._ENUM_GRID_CACHE if k[0] == float(tsi)][0]
        assert len(H._ENUM_GRID_CACHE[key]) == n_plain and r is not None



async def test_weekly_share_link_overview_no_login_24h(user: User, monkeypatch):
    """Form / stamina overview (counts + %), the sort picked before sharing, and the share link: read-only, works
    without logging in, form / stamina / TSI only (no wages), stops after 24 hours or when the owner stops it."""
    import time
    import page_weekly as W
    import data_layer as DL
    start = {f'P{i}': dict(pid=i, pos='NCD', tsi=10000, wage=9999, form=f, stam=s)
             for i, (f, s) in enumerate([(6, 7), (6, 8), (7, 7), (8, 9), (6, 5)], 1)}
    upd = {'P1': dict(tsi=12000), 'P2': dict(tsi=9000), 'P3': dict(tsi=10000)}
    rows = W.compare(start, upd)
    n, form = W.level_counts(rows, 'form')
    assert n == 5 and form == [(8, 1, 20), (7, 1, 20), (6, 3, 60)]          # best first, with %
    assert W.level_counts(rows, 'stam')[1][0] == (9, 1, 20)
    html = W.overview_html(rows)
    assert 'passable' in html and '60%' in html and '▲ 1' in html and '▼ 1' in html and '= 1' in html
    # the sort picked before sharing
    assert [r['name'] for r in W.sort_rows(rows, 'TSI change')][0] == 'P1'
    assert [r['name'] for r in W.sort_rows(rows, 'TSI loss')][0] == 'P2'
    assert [r['name'] for r in W.sort_rows(rows, 'Form level')][0] == 'P4'
    # the frozen copy holds no wages or player IDs
    data = W.share_data('NT test', '14-11-2026', '21-11-2026', 'TSI loss', W.sort_rows(rows, 'TSI loss'))
    assert 'wage0' not in data['rows'][0] and 'pid' not in data['rows'][0] and data['rows'][0]['name'] == 'P2'
    token, exp = DL.create_form_share('wk_share', 'NT test', data)
    assert len(token) >= 30 and 23.9 * 3600 < exp - time.time() <= 24 * 3600
    assert DL.get_form_share_link('wk_share', 'NT test')[0] == token
    # the page: no login needed, read-only, no wages
    await user.open(f'/weekly/view/{token}')
    await user.should_see('NT test')
    await user.should_see('Biggest TSI loss')
    await user.should_see('read-only')
    await user.should_not_see('Username')
    await user.should_not_see('9,999')
    # sharing again: a new link, the old one stops
    token2, _ = DL.create_form_share('wk_share', 'NT test', data)
    assert token2 != token and DL.get_shared_form(token) is None and DL.get_shared_form(token2)
    # after 24 hours: gone
    real = time.time
    monkeypatch.setattr(time, 'time', lambda: real() + 24 * 3600 + 5)
    assert DL.get_shared_form(token2) is None and DL.get_form_share_link('wk_share', 'NT test') is None
    monkeypatch.setattr(time, 'time', real)
    # stopped by the owner
    DL.delete_form_share('wk_share', 'NT test')
    assert DL.get_shared_form(token2) is None
    await user.open(f'/weekly/view/{token2}')
    await user.should_see('This link does not work (anymore).')
    # shared lineups still need a login (only this overview is open)
    await user.open('/lineup/shared/whatever')
    await user.should_see('Username')


async def test_weekly_read_from_hattid(user: User, monkeypatch):
    """⚡ Read from Hattid on Weekly changes: form, TSI and wage of every player with an ID (no stamina there)."""
    import page_import as P
    from data_layer import create_watchlist, add_to_watchlist, delete_watchlist, set_user_pref
    delete_watchlist('admin', 'Hattid wk')
    create_watchlist('admin', 'Hattid wk')
    for n in ('Aa One', 'Bb Two'):
        add_to_watchlist('admin', 'Hattid wk', n)
    set_user_pref('admin', 'weekly::Hattid wk', dict(
        start={'Aa One': dict(pid=11, pos='NCD', tsi=1000, wage=500, form=5, stam=7),
               'Bb Two': dict(pid=12, pos='NW', tsi=2000, wage=800, form=6, stam=8)},
        start_date='14-11-2026', update={}, update_date=None, extra=[], snapshots={}))
    asked = []

    def fake(pid):
        asked.append(pid)
        return ({'id': pid, 'tsi': 1500, 'wage': 550.0, 'form': 7, 'age': 25, 'days': 3, 'source': 'hattid'}, '') \
            if pid == 11 else (None, 'hattid_missing')
    monkeypatch.setattr(P, 'hattid_fetch', fake)
    monkeypatch.setattr(P, 'HATTID_PAUSE', 0)
    await user.open('/weekly')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/weekly')
    except AssertionError:
        pass
    user.find(ui.select).elements.pop().set_value('Hattid wk')
    await asyncio.sleep(0.3)
    user.find('⚡ Read from Hattid').click()
    for _ in range(40):
        await asyncio.sleep(0.1)
        if len(asked) == 2:
            break
    await asyncio.sleep(0.5)
    assert sorted(asked) == [11, 12]
    await user.should_see('1,000 →')          # Aa One's TSI 1,000 -> 1,500
    await user.should_see('Not found on Hattid: Bb Two')
    delete_watchlist('admin', 'Hattid wk')


async def test_weekly_specialties_and_injuries(user: User):   # (user: app loaded first)
    """Weekly changes: specialty icon and 🩹 injury after the name, and how many players have each specialty."""
    import page_weekly as W
    start = {'A': dict(pos='NFW', form=6, stam=7, tsi=1000, spec='Quick', inj=0),
             'B': dict(pos='NW', form=7, stam=8, tsi=2000, spec='Quick'),
             'C': dict(pos='NCD', form=5, stam=6, tsi=3000, spec='Head', inj=1),
             'D': dict(pos='GK', form=6, stam=6, tsi=900)}
    upd, _ = W.match_update(start, [dict(name='A', inj=2.0), dict(name='C', inj=0.0, form=6)])
    rows = W.compare(start, upd)
    by = {r['name']: r for r in rows}
    assert by['A']['inj'] == 2 and by['C']['inj'] == 0 and by['B']['spec'] == 'Quick' and by['D']['spec'] == ''
    lines, injured = W.spec_counts(rows)
    assert lines == [('Quick', 2, 50), ('Head', 1, 25), ('', 1, 25)] and injured == 1
    html = W.specs_html(rows)
    assert 'tt-spec-Quick' in html and 'no specialty' in html and 'Injured' in html
    t = W.table_html(rows)
    assert 'tt-spec tt-spec-Quick' in t and '🩹 2 wk' in t and t.count('🩹') == 1
    assert W.spec_name(2) == 'Quick' and W.spec_name('Regainer') == 'Resilient' and W.spec_name('None') == ''
    assert 'spec' in W.SHARE_ROW_FIELDS and 'inj' in W.SHARE_ROW_FIELDS


async def test_weekly_spec_from_roster_and_htp(user: User, monkeypatch):   # (user: app loaded first)
    """An existing watchlist start without specialties gets them from the roster; HTP / a pasted page bring it too."""
    import pandas as pd
    import page_weekly as W
    roster = pd.DataFrame([{'Speler': 'A', 'PlayerID': 1, 'Specialiteit': 'Head', 'Injuries': 2}])
    assert W.start_from_roster(roster, ['A'])['A']['spec'] == 'Head'
    import ht_paste as HP
    monkeypatch.setattr(HP, 'parse_portal', lambda t: {'id': 1, 'name': 'A', 'spec': 'Quick', 'form': 6})
    assert W.parse_paste('x')[0]['spec'] == 'Quick'


async def test_placeholder_skills_count_as_missing_everywhere(user: User):   # (user: app loaded first)
    """A row that still holds the 5-5-5-4-5 placeholders without being marked 'skills missing' (Nov 21 2026, one
    user on Render: 'Nothing to calculate' and 5-5-5 skills): auto-calculate still does his skills, and the
    ✅ Complete line doesn't count him as done."""
    import page_import as P
    ph = {'_missing': '', 'DE': 5, 'PM': 5, 'WI': 5, 'Pas': 4, 'SC': 5, 'TSI': 250000, 'Loon': 60000}
    real = dict(ph, PM=15.2)
    assert P.calc_missing(ph) == {'skills', 'HTMS'} and P.calc_missing(real) == set()
    assert not P.row_complete(ph) and P.row_complete(real) and P.row_complete(dict(ph, _auto=True))
    vals = {'Leeftijd': 28, 'dag(en)': 10, 'Specialiteit': 'Quick', 'Positie': 'NIM', 'Vorm': 6, 'Conditie': 7,
            'TSI': 250000, 'Loon': 60000, 'GK': 1, 'DE': 5, 'PM': 5, 'WI': 5, 'Pas': 4, 'SC': 5, 'SH': 1}
    upd, note = P.auto_estimate(vals, P.calc_missing(dict(vals, _missing='')))
    assert upd and float(upd['PM']) > 8 and 'Nothing to calculate' not in note


async def test_auto_calc_asks_skip_or_redo_calculated_players(user: User):
    """Auto-calculate with players that already have calculated skills (no 5-5-5): it asks to skip those or do them
    as well; the 5-5-5 ones are always done. (Nov 21 2026: a user on Render kept 'Nothing to calculate'.)"""
    from nicegui.elements.upload_files import SmallFileUpload
    import data_layer
    import page_import as P
    data_layer.init_user_db()
    a, b = 495000011, 495000012
    conn = data_layer.get_db_connection()
    conn.execute('DELETE FROM skills_data WHERE PlayerID IN (?,?);', (a, b))
    q = ('INSERT INTO skills_data (username, PlayerID, Speler, Positie, Leeftijd, "dag(en)", Specialiteit, TSI, Loon, '
         'HTMS, HTMS_est, GK, DE, PM, WI, Pas, SC, SH) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?);')
    conn.execute(q, ('admin', a, 'Al Berekend', 'NIM', 28, 10, 'Quick', 250000, 60000, 900, 1, 1, 6, 12, 6, 7, 5, 3))
    conn.execute(q, ('admin', b, 'Nog Vijf', 'NIM', 28, 10, 'Quick', 250000, 60000, 900, 0, 1, 5, 5, 5, 4, 5, 1))
    conn.commit(); conn.close()
    data_layer.load_user_db.clear()
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    csv = 'Name,PlayerID,Age,Days,TSI,Specialty\nAl Berekend,%d,28,40,260000,Quick\nNog Vijf,%d,28,40,260000,Quick\n' % (a, b)
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('two.csv', 'text/csv', csv.encode())])
    await user.should_see('2 players parsed')
    tbl = user.find(ui.table).elements.pop()

    def row(pid):
        return [r for r in tbl.rows if int(r.get('PlayerID') or 0) == pid][0]
    assert P.skills_estimated(row(a)) and not P.skills_estimated(row(b)) and 'skills' in P.calc_missing(row(b))
    user.find('🧮 Auto-calculate missing values').click()
    await user.should_see('Skip them (1 to do)', retries=50)
    user.find('Skip them (1 to do)').click()
    await user.should_see('Auto-calculated 1 player(s)', retries=200)
    assert float(row(a)['PM']) == 12 and not P.placeholder_skills(row(b))        # A left alone, B calculated
    # again: now both have calculated skills; 'Do them as well' recalculates A too
    user.find('🧮 Auto-calculate missing values').click()
    await user.should_see('Do them as well (2)', retries=50)
    user.find('Do them as well (2)').click()
    await user.should_see('Auto-calculated 2 player(s)', retries=200)
    assert float(row(a)['PM']) != 12


async def test_weekly_filters_specialty_and_change(user: User):   # (user: app loaded first)
    """Filters on Weekly changes (and so on a share link): specialty, and players that went up / down in form or TSI."""
    import page_weekly as W
    start = {'A': dict(form=6, stam=7, tsi=1000, spec='Quick'), 'B': dict(form=7, stam=8, tsi=2000, spec='Head'),
             'C': dict(form=5, stam=6, tsi=3000), 'D': dict(form=6, stam=6, tsi=900, spec='Quick')}
    upd = {'A': dict(form=7, tsi=1100), 'B': dict(form=6, tsi=2100), 'C': dict(tsi=2500), 'D': dict(form=6, tsi=900)}
    rows = W.compare(start, upd)

    def names(**k):
        return sorted(r['name'] for r in W.filter_rows(rows, **k))
    assert names() == ['A', 'B', 'C', 'D']
    assert names(specs=['Quick']) == ['A', 'D'] and names(specs=['']) == ['C'] and names(specs=['Quick', '']) == ['A', 'C', 'D']
    assert names(change='up') == ['A', 'B'] and names(change='down') == ['B', 'C']
    assert names(change='form_up') == ['A'] and names(change='form_down') == ['B']
    assert names(change='tsi_up') == ['A', 'B'] and names(change='tsi_down') == ['C']
    assert names(specs=['Quick'], change='up') == ['A']
    assert W.filter_text(['Quick', ''], 'tsi_down') == 'Quick, no specialty · TSI down' and W.filter_text() == ''
    assert W.share_data('L', 'a', 'b', 'Name', rows, 'Quick')['filter'] == 'Quick'
    import i18n_nl as N
    assert N.NL['inadequate'] == 'matig'


async def test_auto_calc_says_who_had_only_tsi(user: User):
    """Skills are best from TSI and wage together: players with only one of them are still calculated, and the
    message names them so the missing value can be filled in."""
    from nicegui.elements.upload_files import SmallFileUpload
    import data_layer
    data_layer.init_user_db()
    pid = 495000021
    conn = data_layer.get_db_connection()
    conn.execute('DELETE FROM skills_data WHERE PlayerID=?;', (pid,))
    conn.commit(); conn.close()
    data_layer.load_user_db.clear()
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('🔑 Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    csv = 'Name,PlayerID,Age,Days,TSI,Specialty,Category\nAlleen Tsi,%d,27,40,240000,Quick,Forward\n' % pid
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('nowage.csv', 'text/csv', csv.encode())])
    await user.should_see('1 players parsed')
    user.find('🧮 Auto-calculate missing values').click()
    try:
        await user.should_see('Calculate anyway', retries=5)
        user.find('Calculate anyway').click()
    except AssertionError:
        pass
    await user.should_see('Auto-calculated 1 player(s)', retries=200)
    await user.should_see('1 without a wage (Alleen Tsi)')


async def test_portal_walk_quick_first_slow_player_doesnt_block(user: User, monkeypatch):
    """Quick first (Nov 21 2026): your Portal tab doesn't wait on a player the Portal is slow with; it opens the next
    ones and the server picks the slow one up in the background when he's in (all in one pass)."""
    import re
    import time as _t
    import page_import as P
    ids = [499500000 + i for i in range(4)]
    info = await _walk_setup(user, monkeypatch, ids, 'Snel')
    slow = ids[0]
    opened, found = {}, {}

    def fetch(pid):
        if pid in opened and (pid != slow or _t.time() - opened[pid] > 0.8):
            found.setdefault(pid, _t.time())
            return info(pid), ''
        return None, 'unknown'
    monkeypatch.setattr(P, 'portal_fetch', fetch)

    def moved(m):
        opened.setdefault(int(re.search(r'playerID=(\d+)', m.group(1)).group(1)), _t.time())
        return True
    user.javascript_rules[re.compile(r'.*w\.location\.href = "([^"]+)".*', re.S)] = moved
    user.find('🌐 Wage & position from Hattrick Portal').click()
    await user.should_see('4 players need your Portal login', retries=40)
    _click_open_portal_tab(user)
    await user.should_see('✅ Hattrick Portal finished: 4/4 found.', retries=100)
    assert opened[ids[1]] < found[slow]            # the next one was opened before the slow one came in
    assert sorted(opened) == ids                   # all in the first pass


async def test_portal_then_hattid_then_login_popup(user: User, monkeypatch):
    """🌐 Portal: the players it doesn't give go to Hattid first; the Portal-login popup (tab walk) only for the ones
    Hattid doesn't have either (Nov 21 2026). Afterwards the not-found ones can be tried on Hattid again (one button)."""
    import re
    import page_import as P
    ids = [499600000 + i for i in range(4)]
    info = await _walk_setup(user, monkeypatch, ids, 'Rest')
    monkeypatch.setattr(P, 'portal_fetch', lambda pid: (info(pid), '') if pid in ids[:2] else (None, 'unknown'))
    events = []
    monkeypatch.setattr(P, 'HATTID_PAUSE', 0.0)

    def hattid(pid):
        events.append(('hattid', pid))
        return _hattid_info('CD', 25000.0)(pid) if pid == ids[2] else (None, 'hattid_missing')
    monkeypatch.setattr(P, 'hattid_fetch', hattid)

    def moved(m):
        events.append(('walk', int(re.search(r'playerID=(\d+)', m.group(1)).group(1))))
        return True
    user.javascript_rules[re.compile(r'.*w\.location\.href = "([^"]+)".*', re.S)] = moved
    user.find('🌐 Wage & position from Hattrick Portal').click()
    await user.should_see('1 players need your Portal login', retries=100)       # only the one Hattid didn't have
    assert sorted(p for k, p in events if k == 'hattid') == ids[2:]
    first_walk = min([i for i, e in enumerate(events) if e[0] == 'walk'] or [len(events)])
    assert all(e[0] == 'hattid' for e in events[:first_walk]) and first_walk >= 2     # Hattid first, then the tab
    _click_open_portal_tab(user)
    await user.should_see('✅ Hattrick Portal finished: 3/4 found.', retries=300)
    assert {p for k, p in events if k == 'walk'} == {ids[3]}
    rows = {int(r['PlayerID']): r for r in user.find(ui.table).elements.pop().rows}
    assert '· Hattid' in rows[ids[2]]['Data'] and '· Hattid' not in rows[ids[0]]['Data']
    events.clear()
    user.find('⚡ Find the 1 missing with Hattid').click()
    await user.should_see('✅ Hattid finished: 0/1 found.', retries=100)
    assert events == [('hattid', ids[3])]                 # only the one still missing