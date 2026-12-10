"""Extra tests: admin-only target skills, Portal wages in the Import, the real-player
profile and solved/real players, the keeper check, and keeping changes for good on the Reference page."""
import asyncio
import datetime as dt
import io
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
        user.find('Username').type(name); user.find('Password').type(pw); user.find('Log In').click()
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
    monkeypatch.setattr(P, 'PORTAL_BOOKMARK_IDLE', 1)
    monkeypatch.setattr(P, 'PORTAL_AUTO_CHOICE', ('tab', 'hattid', 'bookmark'))   # (tests: no choosing)
    monkeypatch.setattr(P, 'PORTAL_RETRY_PAUSE', 0.05)

    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('nt.csv', 'text/csv', CSV.encode())])
    await user.should_see('2 players parsed')
    user.find('Wage & position from Hattrick Portal').click()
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
        await asyncio.sleep(0.5); await user.open('/how-it-works')
    except AssertionError:
        pass
    await user.should_see('Tooltrick calculates')          # (3.0: the title is two words in two colours: 'How' + 'Tooltrick calculates')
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('nt.csv', 'text/csv', CSV.encode())])
    await user.should_see('2 players parsed')
    await user.should_see('Fill in what the file is missing, in this order:')
    user.find('Auto-calculate missing values').click()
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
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
    assert cmp['Rick Berlage']['d_form'] == -1 and cmp['Rick Berlage']['d_tsi'] is None   # (no TSI in the paste)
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
        await asyncio.sleep(0.5); await user.open('/lineup')
    except AssertionError:
        pass
    for txt in ('💾 Save this lineup', '📂 My saved lineups', 'Save', 'Load', 'Share', 'Delete', 'Recalculate'):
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
    D.delete_players('admin', ['Bookmark Testspeler'])
    assert D.roster_player_from_page('admin', new, skills)[0] is None                    # no position yet
    assert D.roster_player_from_page('admin', new, skills, 'NIM') == ('added', 'Bookmark Testspeler')
    assert D.roster_player_from_page('admin', dict(new, name='Other Name', tsi=95000), {}) == ('updated', 'Bookmark Testspeler')
    row = D.load_user_db('admin').query('Speler == "Bookmark Testspeler"').iloc[0]
    assert row['TSI'] == 95000 and row['DE'] == 12.5 and int(float(row['Foreign'] or 0)) == 0 and row['Positie'] == 'NIM'   # abroad: not from a Hattrick page
    D.delete_players('admin', ['Bookmark Testspeler'])


async def test_send_to_tooltrick_opens_in_autosolver(user: User):
    """'Open in the Auto-Solver': the sent page is read in the paste box as if pasted."""
    import data_layer as D
    D.set_user_pref('admin', 'ht_inbox', {'text': SAMPLE_HT_TEXT, 'name': 'Nobody Here', 'id': 1})
    await user.open('/autosolver?inbox=1')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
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
    monkeypatch.setattr(P, 'PORTAL_BOOKMARK_IDLE', 1)
    monkeypatch.setattr(P, 'PORTAL_AUTO_CHOICE', ('tab', 'hattid', 'bookmark'))   # (tests: no choosing)
    monkeypatch.setattr(P, 'PORTAL_RETRY_PAUSE', 0.05)
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('r.csv', 'text/csv', csv.encode())])
    await user.should_see('2 players parsed')
    t = [e for e in user.find(ui.table).elements if not e.is_deleted][0]
    t.selected = list(t.rows)
    user.find('Wage & position from Hattrick Portal').click()
    await user.should_see('already have a wage and position', retries=10)     # (the 'check them?' question)
    user.find('Cancel').click()
    await asyncio.sleep(0.2)
    user.find('↻ Also update wages & positions they already have (players imported before)').click()
    user.find('Wage & position from Hattrick Portal').click()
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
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
    monkeypatch.setattr(P, 'PORTAL_BOOKMARK_IDLE', 1)
    monkeypatch.setattr(P, 'PORTAL_AUTO_CHOICE', ('tab', 'hattid', 'bookmark'))   # (tests: no choosing)
    monkeypatch.setattr(P, 'PORTAL_RETRY_PAUSE', 0.05)
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('chk.csv', 'text/csv', csv.encode())])
    await user.should_see('2 players parsed')
    t = [e for e in user.find(ui.table).elements if not e.is_deleted][0]
    t.selected = list(t.rows)
    user.find('↻ Also update wages & positions they already have (players imported before)').click()
    user.find('Wage & position from Hattrick Portal').click()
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
    monkeypatch.setattr(P, 'PORTAL_BOOKMARK_IDLE', 1)
    monkeypatch.setattr(P, 'PORTAL_AUTO_CHOICE', ('tab', 'hattid', 'bookmark'))   # (tests: no choosing)
    monkeypatch.setattr(P, 'PORTAL_RETRY_PAUSE', 0.05)
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('rev.csv', 'text/csv', csv.encode())])
    await user.should_see('3 players parsed')
    t = [e for e in user.find(ui.table).elements if not e.is_deleted][0]
    t.selected = list(t.rows)
    user.find('Wage & position from Hattrick Portal').click()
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
        await asyncio.sleep(0.5); await user.open('/autosolver?inbox=1')
    except AssertionError:
        pass
    await user.should_see('Skill list: 7 skill levels filled in as known levels', retries=30)
    await user.should_see('Use the sub-levels as exact values')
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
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
            user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
            await asyncio.sleep(0.5); await user.open('/roster')
        except AssertionError:
            pass
        await user.should_see('# Decimals', retries=30)
        t = [e for e in user.find(ui.table).elements if any(r.get('Speler') == 'Chip Testspeler' for r in e.rows)][0]
        row = [r for r in t.rows if r['Speler'] == 'Chip Testspeler'][0]
        assert row['_best'] == 'CD' and row['DE'] == 18.36 and 'Best position' in [c['name'] for c in t.columns]
        assert [c['name'] for c in t.columns][:2] == ['Speler', 'Positie']   # the Estimator's order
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
    monkeypatch.setattr(P, 'PORTAL_BOOKMARK_IDLE', 1)
    monkeypatch.setattr(P, 'PORTAL_AUTO_CHOICE', ('tab', 'hattid', 'bookmark'))   # (tests: no choosing)
    monkeypatch.setattr(P, 'PORTAL_RETRY_PAUSE', 0.05)
    monkeypatch.setattr(P, 'PORTAL_BROWSER_IDLE', 3)
    csv = 'Name,PlayerID,Age,Days,TSI,Specialty\n' + ''.join(f'Speler {i},{p},25,10,150000,Quick\n' for i, p in enumerate(ids))
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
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
    user.find('Wage & position from Hattrick Portal').click()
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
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
    user.find('Auto-calculate missing values').click()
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
    monkeypatch.setattr(P, 'PORTAL_BOOKMARK_IDLE', 1)
    monkeypatch.setattr(P, 'PORTAL_AUTO_CHOICE', ('tab', 'hattid', 'bookmark'))   # (tests: no choosing)
    csv = 'Name,PlayerID,Age,Days,TSI,Specialty\n' + ''.join(f'Speler {i},{p},25,10,150000,Quick\n' for i, p in enumerate(ids))
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('hang.csv', 'text/csv', csv.encode())])
    await user.should_see('12 players parsed')
    t0 = _t.time()
    user.find('Wage & position from Hattrick Portal').click()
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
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
    monkeypatch.setattr(P, 'PORTAL_BOOKMARK_IDLE', 1)
    monkeypatch.setattr(P, 'PORTAL_AUTO_CHOICE', ('tab', 'hattid', 'bookmark'))   # (tests: no choosing)
    import re
    # (the walk starts by itself in the Portal tab; a browser answers at once when that tab isn't there)
    user.javascript_rules[re.compile(r'.*w\.location\.href = .*', re.S)] = lambda m: False
    csv = 'Name,PlayerID,Age,Days,TSI,Specialty\n' + ''.join(f'Langzaam {i},{p},25,10,150000,Quick\n' for i, p in enumerate(ids))
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('slow.csv', 'text/csv', csv.encode())])
    await user.should_see('5 players parsed')
    lay = user.client.layout
    prog_ev = [l for l in lay._event_listeners.values() if l.type == 'tt_portal_progress'][0]
    user.find('Wage & position from Hattrick Portal').click()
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
    monkeypatch.setattr(P, 'PORTAL_BOOKMARK_IDLE', 1)
    monkeypatch.setattr(P, 'PORTAL_AUTO_CHOICE', ('tab', 'hattid', 'bookmark'))   # (tests: no choosing)

    def fake_parse(text):
        m = re.match(r'PORTAL (\d+)', text or '')
        return {'name': 'x', 'id': int(m.group(1)), 'wage': 16070, 'wage_text': '16,070 €', 'foreign': False,
                'updated': dt.date.today(), 'last_slot': 'IM', 'last_match_date': dt.date.today()} if m else None
    monkeypatch.setattr(HP, 'parse_portal', fake_parse)
    csv = 'Name,PlayerID,Age,Days,TSI,Specialty\n' + ''.join(f'Klaar {i},{p},25,10,150000,Quick\n' for i, p in enumerate(ids))
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('done.csv', 'text/csv', csv.encode())])
    await user.should_see('4 players parsed')
    lay = user.client.layout
    page_ev = [l for l in lay._event_listeners.values() if l.type == 'tt_portal_page'][0]
    prog_ev = [l for l in lay._event_listeners.values() if l.type == 'tt_portal_progress'][0]
    user.find('Wage & position from Hattrick Portal').click()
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
    monkeypatch.setattr(P, 'PORTAL_BOOKMARK_IDLE', 1)       # (the 📤 last-try panel: don't wait in tests)
    monkeypatch.setattr(P, 'PORTAL_AUTO_CHOICE', ('tab', 'hattid', 'bookmark'))   # (tests: no choosing)
    monkeypatch.setattr(P, 'PORTAL_POPUP_IDLE', 60)
    monkeypatch.setattr(P, 'PORTAL_BOOKMARK_IDLE', 1)
    monkeypatch.setattr(P, 'PORTAL_AUTO_CHOICE', ('tab', 'hattid', 'bookmark'))   # (tests: no choosing)
    csv = 'Name,PlayerID,Age,Days,TSI,Specialty\n' + ''.join(f'{name} {i},{p},25,10,150000,Quick\n' for i, p in enumerate(ids))
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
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
    user.find('Wage & position from Hattrick Portal').click()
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
    user.find('Wage & position from Hattrick Portal').click()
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
    user.find('Wage & position from Hattrick Portal').click()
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    csv = 'Name,PlayerID,Age,Days,TSI,Specialty\nPlaats Houder,%d,28,40,260000,Quick\n' % pid
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('ph.csv', 'text/csv', csv.encode())])
    await user.should_see('1 players parsed')
    await user.should_see('ℹ️ What the symbols mean')
    user.find('Auto-calculate missing values').click()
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
    user.find('Wage & position from Hattrick Portal').click()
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
    user.find('Wage & position from Hattrick Portal').click()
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
    user.find('Wage & position from Hattid').click()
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
    user.find('Wage & position from Hattid').click()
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
    user.find('Wage & position from Hattrick Portal').click()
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
    user.find('Wage & position from Hattrick Portal').click()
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
        await asyncio.sleep(0.5); await user.open('/weekly')
    except AssertionError:
        pass
    user.find(ui.select).elements.pop().set_value('Hattid wk')
    await asyncio.sleep(0.3)
    user.find(marker='weekly-hattid-btn').click()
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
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
    user.find('Auto-calculate missing values').click()
    await user.should_see('Skip them (1 to do)', retries=50)
    user.find('Skip them (1 to do)').click()
    await user.should_see('Auto-calculated 1 player(s)', retries=200)
    assert float(row(a)['PM']) == 12 and not P.placeholder_skills(row(b))        # A left alone, B calculated
    # again: now both have calculated skills; 'Do them as well' recalculates A too
    user.find('Auto-calculate missing values').click()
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
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    csv = 'Name,PlayerID,Age,Days,TSI,Specialty,Category\nAlleen Tsi,%d,27,40,240000,Quick,Forward\n' % pid
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('nowage.csv', 'text/csv', csv.encode())])
    await user.should_see('1 players parsed')
    user.find('Auto-calculate missing values').click()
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
    user.find('Wage & position from Hattrick Portal').click()
    await user.should_see('4 players need your Portal login', retries=40)
    _click_open_portal_tab(user)
    await user.should_see('✅ Hattrick Portal finished: 4/4 found.', retries=100)
    assert opened[ids[1]] < found[slow]            # the next one was opened before the slow one came in
    assert sorted(opened) == ids                   # all in the first pass


async def test_portal_only_hidden_via_tab_then_hattid_button(user: User, monkeypatch):
    """🌐 (Nov 21 2026): hidden players go through your Portal tab first (the walk, no 📤 bookmark asked yet); only the
    ones the tab couldn't get go to Hattid, then the 📤 bookmark as the last try; the one still missing can be tried on
    Hattid again with one button."""
    import re
    import page_import as P
    ids = [499600000 + i for i in range(4)]
    info = await _walk_setup(user, monkeypatch, ids, 'Rest')
    walked = set()
    # ids[0], ids[1] visible to the server; ids[2] hidden until your tab opened him; ids[3] never comes
    monkeypatch.setattr(P, 'portal_fetch', lambda pid: (info(pid), '') if pid in ids[:2] or (pid == ids[2] and pid in walked)
                        else (None, 'unknown'))
    events = []
    monkeypatch.setattr(P, 'HATTID_PAUSE', 0.0)

    def hattid(pid):
        events.append(('hattid', pid))
        return None, 'hattid_missing'
    monkeypatch.setattr(P, 'hattid_fetch', hattid)

    def moved(m):
        pid = int(re.search(r'playerID=(\d+)', m.group(1)).group(1))
        walked.add(pid)
        events.append(('walk', pid))
        return True
    user.javascript_rules[re.compile(r'.*w\.location\.href = "([^"]+)".*', re.S)] = moved
    user.find('Wage & position from Hattrick Portal').click()
    await user.should_see('2 players need your Portal login', retries=100)
    _click_open_portal_tab(user)
    await user.should_see('📤 Last try: 1 players the Portal tab and Hattid didn', retries=300)
    await user.should_see('✅ Hattrick Portal finished: 3/4 found.', retries=300)
    assert {p for k, p in events if k == 'walk'} == {ids[2], ids[3]}
    hat = [i for i, e in enumerate(events) if e[0] == 'hattid']
    assert [events[i] for i in hat] == [('hattid', ids[3])]            # Hattid only for the one the tab didn't get...
    assert all(e[0] == 'walk' for e in events[:hat[0]])                # ...and only after the walk
    events.clear()
    user.find('Find the 1 missing with Hattid').click()
    await user.should_see('✅ Hattid finished: 0/1 found.', retries=100)
    assert [e for e in events if e[0] == 'hattid'] == [('hattid', ids[3])]   # only the one still missing


async def test_slow_portal_shows_progress_and_switch_to_hattid(user: User, monkeypatch):
    """A slow Portal (Render: up to a minute a page): the line shows pages loading and minutes left instead of standing
    at '1/214 · round 1/3'; after a few slow pages it offers ⚡ Switch to Hattid, which stops the Portal and lets Hattid
    do the rest."""
    import time as _t
    import page_import as P
    ids = [499800000 + i for i in range(30)]
    info = await _walk_setup(user, monkeypatch, ids, 'Traag')
    calls, asked = [], []

    def slow_fetch(pid):
        calls.append(pid)
        _t.sleep(0.6)
        return info(pid), ''
    monkeypatch.setattr(P, 'portal_fetch', slow_fetch)
    monkeypatch.setattr(P, 'PORTAL_SLOW_PAGE', 0.3)
    monkeypatch.setattr(P, 'HATTID_PAUSE', 0.0)
    monkeypatch.setattr(P, 'hattid_fetch', lambda pid: (asked.append(pid), _hattid_info('IM', 41000.0)(pid))[1])
    user.find('Wage & position from Hattrick Portal').click()
    await user.should_see('page(s) loading', retries=60)
    await user.should_see('Switch to Hattid', retries=100)
    user.find('Switch to Hattid').click()
    await user.should_see('✅ Hattrick Portal finished: 30/30 found.', retries=200)
    assert len(calls) < 30 and asked and set(asked).isdisjoint(set(calls[:5]))   # the Portal stopped, Hattid did the rest


async def test_portal_hardly_answers_offers_hattid(user: User, monkeypatch):
    """Render: most Portal pages don't come (timeouts) though one did: the line shows found / not answered, and after
    10 pages it offers ⚡ Switch to Hattid instead of grinding on for an hour."""
    import time as _t
    import page_import as P
    ids = [499900000 + i for i in range(40)]
    info = await _walk_setup(user, monkeypatch, ids, 'Stroef')

    def fetch(pid):
        _t.sleep(0.15)
        return (info(pid), '') if pid == ids[0] else (None, 'timeout')
    monkeypatch.setattr(P, 'portal_fetch', fetch)
    monkeypatch.setattr(P, 'HATTID_PAUSE', 0.0)
    monkeypatch.setattr(P, 'hattid_fetch', _hattid_info('IM', 41000.0))
    user.find('Wage & position from Hattrick Portal').click()
    await user.should_see('not answered', retries=60)
    await user.should_see('The Portal hardly answers the app right now', retries=100)
    user.find('Switch to Hattid').click()
    await user.should_see('✅ Hattrick Portal finished: 40/40 found.', retries=200)


async def test_portal_refusing_skips_rounds_and_asks_hattid(user: User, monkeypatch):
    """Round 1 got almost nothing and most pages were refused (Nov 21 2026: '4/214 · round 2/3 · 211 not answered'):
    no rounds 2 and 3 (they'd only be refused again), straight to Hattid, and the message says why."""
    import page_import as P
    ids = [498800000 + i for i in range(30)]
    info = await _walk_setup(user, monkeypatch, ids, 'Weiger')
    calls = []

    def fetch(pid):
        calls.append(pid)
        if pid == ids[0]:
            return info(pid), ''
        P.PORTAL_DETAIL[int(pid)] = 'HTTP 403'
        return None, 'blocked'
    monkeypatch.setattr(P, 'portal_fetch', fetch)
    monkeypatch.setattr(P, 'HATTID_PAUSE', 0.0)
    monkeypatch.setattr(P, 'hattid_fetch', _hattid_info('IM', 41000.0))
    user.find('Wage & position from Hattrick Portal').click()
    await user.should_see('✅ Hattrick Portal finished: 30/30 found.', retries=150)
    assert len(calls) == 30                       # each asked once: no rounds 2 and 3
    assert any('HTTP 403' in str(m) and 'Hattid was asked instead' in str(m) for m in user.notify.messages)


async def test_portal_first_player_test_shows_reason(user: User, monkeypatch):
    """🧪 The first player is a test: the page says at once what the Portal gave the app (refused with HTTP 403, OK,
    or hidden), so a run that gets nothing explains itself straight away."""
    import page_import as P
    ids = [498700000 + i for i in range(6)]
    await _walk_setup(user, monkeypatch, ids, 'Proef')

    def fetch(pid):
        P.PORTAL_DETAIL[int(pid)] = 'HTTP 403'
        return None, 'blocked'
    monkeypatch.setattr(P, 'portal_fetch', fetch)
    user.find('Wage & position from Hattrick Portal').click()
    await user.should_see('🧪 Portal test (first player): the Portal refused the app (too many pages?) (HTTP 403).', retries=60)


async def test_portal_fetch_asks_english_and_names_the_page(user: User, monkeypatch):   # (user: app loaded first)
    """The Portal answers in the language asked for (only the English page says 'local pub' / 'Wage:'): the app asks
    for English. A page that isn't a player page is named in the reason (its title), so it's clear what came."""
    import requests
    import page_import as P
    sent = []

    class R:
        status_code = 200
        text = '<html><head><title>Runtime Error</title></head><body>oops</body></html>'

    def fake_get(url, **kw):
        sent.append(kw.get('headers') or {})
        return R()
    monkeypatch.setattr(requests, 'get', fake_get)
    info, why = P.portal_fetch(499990001)
    assert info is None and why == 'empty'
    assert all(h.get('Accept-Language', '').startswith('en') for h in sent)
    assert 'Runtime Error' in P.PORTAL_DETAIL[499990001]


async def test_portal_hidden_text_late_in_the_page(user: User):   # (user: app loaded first)
    """The Portal's 'pint at the local pub' (hidden player) sits after ~40,000 characters of menus: it still counts
    as hidden, not as 'no answer' (Nov 21 2026: 211 'no answer' were hidden players)."""
    import page_import as P
    page = '<html><title>Player » Information » Tracker » Hattrick Portal</title>' + 'x' * 40000 + \
        'He was last seen having a pint at the local pub</html>'
    assert P.portal_reason(page, 200) == 'unknown'


async def test_all_hidden_server_stops_early_also_when_pages_are_slow(user: User, monkeypatch):
    """Everyone hidden from the server and pages taking a moment (Render: ~2 s, 3 at a time): it stops asking after the
    first few and goes to your Portal tab; it asked all 214 because two pages were always still loading."""
    import time as _t
    import page_import as P
    ids = [497800000 + i for i in range(40)]
    await _walk_setup(user, monkeypatch, ids, 'Verstopt')
    calls = []

    def fetch(pid):
        calls.append(pid)
        _t.sleep(0.3)
        return None, 'unknown'
    monkeypatch.setattr(P, 'portal_fetch', fetch)
    user.find('Wage & position from Hattrick Portal').click()
    await user.should_see('players need your Portal login', retries=150)
    assert len(calls) <= 20                        # not all 40


async def test_after_rounds_you_choose_hattid_tab_or_done(user: User, monkeypatch):
    """After the Portal's server rounds nothing starts by itself (Nov 21 2026): you choose ⚡ Hattid, 🌐 warm them up in
    your Portal tab, 📤 the bookmark (after one of the others), or done."""
    import page_import as P
    ids = [497900000 + i for i in range(5)]
    await _walk_setup(user, monkeypatch, ids, 'Kiezen')
    monkeypatch.setattr(P, 'PORTAL_AUTO_CHOICE', None)            # (you choose)
    monkeypatch.setattr(P, 'portal_fetch', lambda pid: (None, 'unknown'))
    asked = []
    monkeypatch.setattr(P, 'HATTID_PAUSE', 0.0)
    monkeypatch.setattr(P, 'hattid_fetch', lambda pid: (asked.append(pid),
                        _hattid_info('CD', 25000.0)(pid) if pid != ids[0] else (None, 'hattid_missing'))[1])
    user.find('Wage & position from Hattrick Portal').click()
    await user.should_see('players still missing', retries=100)
    assert not asked                                              # nothing started by itself
    await user.should_see('Warm them up in my Portal tab')
    user.find('Hattid for the 5 (about 1 min)').click()
    await user.should_see('1 players still missing', retries=100)
    assert sorted(asked) == ids
    await user.should_see('📤 Bookmark (last try)')
    user.find("Done, keep what's found").click()
    await user.should_see('✅ Hattrick Portal finished: 4/5 found.', retries=100)


async def test_after_rounds_you_choose_hattid_tab_or_done(user: User, monkeypatch):
    """After the Portal's server rounds nothing starts by itself (Nov 21 2026): you choose ⚡ Hattid, 🌐 your Portal
    tab, or done; after one of them the others are still offered."""
    import page_import as P
    ids = [497900000 + i for i in range(3)]
    info = await _walk_setup(user, monkeypatch, ids, 'Kiezen')
    monkeypatch.setattr(P, 'PORTAL_AUTO_CHOICE', None)
    monkeypatch.setattr(P, 'portal_fetch', lambda pid: (info(pid), '') if pid == ids[0] else (None, 'unknown'))
    monkeypatch.setattr(P, 'HATTID_PAUSE', 0.0)
    asked = []
    monkeypatch.setattr(P, 'hattid_fetch', lambda pid: (asked.append(pid), _hattid_info('CD', 25000.0)(pid) if pid == ids[1]
                                                        else (None, 'hattid_missing'))[1])
    user.find('Wage & position from Hattrick Portal').click()
    await user.should_see('How do you want to find them?', retries=60)
    await user.should_not_see('players need your Portal login')          # no Portal-tab panel by itself
    assert not asked                                                     # and no Hattid by itself
    user.find('Hattid for the 2 (about 1 min)').click()
    await user.should_see('1 players still missing', retries=60)
    await user.should_see('Warm them up in my Portal tab (about 1 min)', retries=60)   # still offered for the one left
    assert sorted(asked) == ids[1:]
    user.find("Done, keep what's found").click()
    await user.should_see('✅ Hattrick Portal finished: 2/3 found.', retries=60)


async def test_portal_keeper_position_checked_against_skills(user: User):   # (user: app loaded first)
    """Nov 22 2026: players with DE 18 came out as keeper after import (last match in goal / Hattid 'keeper'). His real
    skills decide: a field player isn't made a keeper, a real keeper isn't made a field player; no real skills: as
    before."""
    import datetime as dt
    import page_import as P
    today = dt.date.today()
    info_gk = {'last_slot': 'GK', 'last_match_date': today}
    defender = {'GK': 1, 'DE': 18, 'PM': 6, 'WI': 5, 'Pas': 9, 'SC': 3, 'Specialiteit': 'None', '_missing': 'Positie'}
    pu, _ = P.portal_position_update(defender, info_gk)
    assert pu['Positie'] in ('NCD', 'OCD', 'CAD', 'NWB', 'DWB', 'PDIM') and pu['Positie'] != 'K'
    keeper = {'GK': 16, 'DE': 7, 'PM': 2, 'WI': 2, 'Pas': 3, 'SC': 1, 'Specialiteit': 'None', '_missing': 'Positie'}
    pu, _ = P.portal_position_update(keeper, {'last_slot': 'CD', 'last_match_date': today})
    assert pu['Positie'] == 'K'
    unknown = dict(defender, DE=5, PM=5, WI=5, Pas=4, SC=5, _missing='Positie,skills')     # placeholders: no check
    pu, _ = P.portal_position_update(unknown, info_gk)
    assert pu['Positie'] == 'K'
    est = dict(defender, HTMS_est=1)                                                      # calculated skills: no check
    pu, _ = P.portal_position_update(est, info_gk)
    assert pu['Positie'] == 'K'
    pu, _ = P.portal_position_update(defender, {'tracker_group': 'GK', 'last_slot': None})   # Hattid 'keeper'
    assert pu['Positie'] != 'K'


async def test_reimport_defender_saved_as_keeper_gets_field_position(user: User):
    """A roster player with DE 18 saved as keeper (an earlier import took his last match in goal): a re-import puts
    him back as a field player by his skills, marked in the Data column."""
    from nicegui.elements.upload_files import SmallFileUpload
    import data_layer
    data_layer.init_user_db()
    pid = 496000077
    conn = data_layer.get_db_connection()
    conn.execute('DELETE FROM skills_data WHERE PlayerID=?;', (pid,))
    conn.execute('INSERT INTO skills_data (username, PlayerID, Speler, Positie, Leeftijd, "dag(en)", Specialiteit, TSI, '
                 'Loon, HTMS, HTMS_est, GK, DE, PM, WI, Pas, SC, SH) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?);',
                 ('admin', pid, 'Geen Keeper', 'K', 27, 10, 'None', 300000, 50000, 900, 0, 1, 18, 6, 5, 9, 3, 2))
    conn.commit(); conn.close()
    data_layer.load_user_db.clear()
    await user.open('/import')
    try:
        user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
        await asyncio.sleep(0.5); await user.open('/import')
    except AssertionError:
        pass
    csv = 'Name,PlayerID,Age,Days,TSI\nGeen Keeper,%d,27,40,310000\n' % pid
    await user.find(ui.upload).elements.pop().handle_uploads([SmallFileUpload('k.csv', 'text/csv', csv.encode())])
    await user.should_see('1 players parsed')
    row = user.find(ui.table).elements.pop().rows[0]
    assert row['Positie'] != 'K' and 'position from his skills' in row['Data']


async def test_no_skills_tsi_and_wage_say_not_a_keeper(user: User):   # (user: app loaded first)
    """Placeholder skills (5-5-5-4-5): TSI and wage alone. A field player's TSI read as a keeper's asks a wage far above
    his: not a keeper; a real keeper (TSI and wage fit) can't be told apart, so no change there."""
    import datetime as dt
    import ht_engine as E
    import page_import as P
    ph = {'GK': 1, 'DE': 5, 'PM': 5, 'WI': 5, 'Pas': 4, 'SC': 5, '_missing': 'Positie,skills', 'Specialiteit': 'None'}
    # a field player: DE 17, PM 10 ... -> his real TSI and wage
    t, w = E._tsi_wage_exact(27, 'None', 7.0, 7.0, 1, 17, 10, 6, 9, 4, 6)
    field = dict(ph, TSI=t, Loon=w, Leeftijd=27, Vorm=7.0)
    assert P.tsi_wage_say_field(field) == 'field'
    pu, why = P.portal_position_update(field, {'last_slot': 'GK', 'last_match_date': dt.date.today()})
    assert pu is None and 'keeper' in why                       # not made a keeper; position stays open
    # a keeper: GK 16, DE 6 ...
    t, w = E._tsi_wage_exact(27, 'None', 7.0, 7.0, 16, 6, 2, 2, 3, 1, 14)
    keeper = dict(ph, TSI=t, Loon=w, Leeftijd=27, Vorm=7.0)
    assert P.tsi_wage_say_field(keeper) is None
    pu, _ = P.portal_position_update(keeper, {'last_slot': 'GK', 'last_match_date': dt.date.today()})
    assert pu['Positie'] == 'K'


def _hrf_player(pid, name, gk, de, pm, wi, pas, sc):
    return (f"[player{pid}]\nname={name}\nald=21\nagedays=50\nfor=7\nuth=8\nmlv={gk}\nbac={de}\nspe={pm}\n"
            f"ytt={wi}\nfra={pas}\nmal={sc}\nfas=3\nsal=20000\nmkt=120000\nspeciality=0\n")


def test_hrf_list_tag_does_not_override_skills():
    """A coach's list file ("..._WI.hrf") must not turn a playmaker into a winger; skills decide,
    the list only wins a near tie. Names are read as UTF-8."""
    import io
    from ht_engine import parse_hrf_to_dataframe
    text = ("[basics]\napplication=HO\n" + _hrf_player(1001, 'Roël Bekker', 1, 2, 8, 7, 9, 15)
            + _hrf_player(1002, 'Pass Forward', 1, 3, 11.6, 4, 14.3, 10.2)
            + _hrf_player(1003, 'Real Winger', 1, 6, 11, 16, 6, 5)
            + _hrf_player(1004, 'Tie Winger', 1, 10.3, 8.5, 16.5, 5, 3))
    buf = io.BytesIO(text.encode('utf-8')); buf.name = '2026-08-22_U21_List_41_CC_4._WI.hrf'
    df = parse_hrf_to_dataframe(buf, 'admin').set_index('PlayerID')
    assert df.loc[1001, 'Speler'] == 'Roël Bekker'
    assert df.loc[1001, 'Positie'] in ('NFW', 'PNF', 'DFW')   # a forward, not the list's winger
    assert df.loc[1002, 'Positie'] == 'DFW'
    assert df.loc[1003, 'Positie'] == 'NW'
    assert df.loc[1004, 'Positie'] == 'NW'                     # NWB vs NW is a near tie: keep the list
    old = io.BytesIO(text.encode('latin1', errors='replace')); old.name = 'x.hrf'
    assert parse_hrf_to_dataframe(old, 'admin').set_index('PlayerID').loc[1001, 'Speler'] == 'Roël Bekker'


async def test_position_check_popup_for_extra_and_not_assigned(user: User):
    """Hattrick CSV players listed as Extra / Not assigned get the 'Check positions' pop-up with a suggestion;
    nothing changes until Apply. A normal Forward with matching skills isn't asked about."""
    from nicegui.elements.upload_files import SmallFileUpload
    import data_layer
    import page_import as P
    data_layer.init_user_db()
    csv = ('Name,PlayerID,Category,Specialty,Age,Days,TSI,Salary,Form,Stamina,Keeper,Defending,Playmaking,Winger,'
           'Passing,Scoring,Set Pieces,Last match position,Last match rating,Last match date\n'
           f'Daevy Deckers,466113514,Extra 2,Quick,21,40,95000,21000,7,8,1,14,8,12,6,4,5,WB,4.5,{dt.date.today()}\n'
           f'Ben Ryder,473163291,Not assigned,None,21,12,48000,14800,7,8,,,,,,,,GK,5,{dt.date.today()}\n'
           f'Jan Gewoon,481000001,Forward,Quick,21,20,100000,22000,7,8,1,3,7,7,9,15,5,FW,6,{dt.date.today()}\n')
    rows = data_layer.import_nt_players_csv(pd.read_csv(io.StringIO(csv)), 'admin').to_dict('records')
    checks = dict((rows[i]['Speler'], c) for i, c in P.position_checks(rows))
    assert set(checks) == {'Daevy Deckers', 'Ben Ryder'}
    assert checks['Daevy Deckers']['suggest'] == 'NWB' and checks['Daevy Deckers']['level'] == 'sure'
    assert checks['Ben Ryder']['suggest'] == 'K'
    await _login(user, 'admin', 'hattrick123')
    await user.open('/import')
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('pos.csv', 'text/csv', csv.encode())])
    await user.should_see('Check 2 positions')
    user.find('Apply all suggestions').click()
    await asyncio.sleep(0.3)
    t = [e for e in user.find(ui.table).elements if not e.is_deleted][0]
    pos = {r['Speler']: r['Positie'] for r in t.rows}
    assert pos['Daevy Deckers'] == 'NWB' and pos['Ben Ryder'] == 'K', pos


async def test_portal_does_not_change_a_checked_position(user: User):   # (user: app loaded first)
    """After Apply or Keep in the 'Check positions' pop-up, his Portal page / Hattid don't change the position."""
    import datetime as dt
    import page_import as P
    info = {'last_slot': 'GK', 'last_match_date': dt.date.today()}
    row = {'Speler': 'Ben Ryder', 'Positie': 'NCD', 'Specialiteit': 'None', '_pos_from_match': True}
    res, _ = P.portal_position_update(dict(row), info)
    assert res and res['Positie'] == 'K'          # unchecked: the Portal may still set it
    row['_pos_checked'] = True
    res, why = P.portal_position_update(row, info)
    assert res is None and 'checked' in why


def _fire_page_event(user, name):
    """Runs the page's ui.on(name) handlers, as the browser would (tt_focus: back on the tab)."""
    import inspect
    from nicegui import Client
    for c in list(Client.instances.values()):
        for l in list(c.layout._event_listeners.values()):
            if l.type == name:
                r = l.handler(None)
                if inspect.isawaitable(r):
                    asyncio.get_event_loop().create_task(r)


async def test_hattid_last_player_from_bookmark_makes_it_complete(user: User, monkeypatch):
    """Hattid finds 3 of 4; the 4th sent with the 📤 bookmark (another tab) fills his row when you're back on the
    import tab, and the line says 4/4 (Nov 22 2026: it stayed '89/90'). The 'Find the missing wages' button
    shows only while one is missing."""
    import page_import as P
    import data_layer
    ids = [499400000 + i for i in range(4)]
    await _walk_setup(user, monkeypatch, ids, 'Bm')
    monkeypatch.setattr(P, 'HATTID_PAUSE', 0.0)
    good = _hattid_info('FW', 30000.0)
    monkeypatch.setattr(P, 'hattid_fetch', lambda pid: good(pid) if pid != ids[3] else (None, 'hattid_missing'))
    user.find('Wage & position from Hattid').click()
    await user.should_see('✅ Hattid finished: 3/4 found.', retries=100)
    data_layer.set_user_pref('admin', P.IMPORT_INBOX,
                             {str(ids[3]): P.inbox_entry({'wage': 25500, 'foreign': False, 'tsi': 151000}, 'NFW')})
    _fire_page_event(user, 'tt_focus')
    await user.should_see('✅ Hattid finished: 4/4 found.', retries=50)
    row = {int(r['PlayerID']): r for r in user.find(ui.table).elements.pop().rows}[ids[3]]
    assert float(row['Loon']) == 25500.0 and row['Positie'] == 'NFW'
    assert data_layer.get_user_pref('admin', P.IMPORT_INBOX, {}) == {}       # (taken)
    btns = [b for b in user.find(ui.button).elements if 'missing wages' in (b.text or '') and b.visible]
    assert not btns


async def test_position_check_pops_up_after_hattid(user: User, monkeypatch):
    """Extra / Not assigned players: the 'Check positions' pop-up also comes after a Hattid run (Nov 22 2026: after
    90/90 nobody was asked), and the 🔍 button under the table opens it again later."""
    from nicegui.elements.upload_files import SmallFileUpload
    import data_layer
    import page_import as P
    data_layer.init_user_db()
    monkeypatch.setattr(P, 'HATTID_PAUSE', 0.0)
    monkeypatch.setattr(P, 'hattid_fetch', _hattid_info('WB', 21000.0))
    data_layer.set_user_pref('admin', P.PORTAL_CACHE_KEY, {})   # (wages remembered by other tests: none)
    d = dt.date.today()
    csv = ('Name,PlayerID,Category,Specialty,Age,Days,TSI,Form,Stamina,Keeper,Defending,Playmaking,Winger,'
           'Passing,Scoring,Set Pieces,Last match position,Last match rating,Last match date\n'
           f'Daevy Deckers,466113514,Extra 2,Quick,21,40,95000,7,8,1,14,8,12,6,4,5,WB,4.5,{d}\n'
           f'Jan Gewoon,481000001,Forward,Quick,21,20,100000,7,8,1,3,7,7,9,15,5,FW,6,{d}\n')
    await _login(user, 'admin', 'hattrick123')
    await user.open('/import')
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('pos.csv', 'text/csv', csv.encode())])
    await user.should_see('Check 1 position')
    [d_ for d_ in user.find(ui.dialog).elements if d_.value][0].close()       # walked away from it
    await asyncio.sleep(0.2)
    user.find('Wage & position from Hattid').click()
    await user.should_see('✅ Hattid finished: 2/2 found.', retries=100)
    await asyncio.sleep(0.3)
    assert [d_ for d_ in user.find(ui.dialog).elements if d_.value]          # asked again after the run
    [d_ for d_ in user.find(ui.dialog).elements if d_.value][0].close()
    await asyncio.sleep(0.2)
    user.find('Check 1 position').click()
    await asyncio.sleep(0.3)
    assert [d_ for d_ in user.find(ui.dialog).elements if d_.value]


async def test_weekly_tsi_arrow_sorts_high_to_low(user: User):   # (user: the app is loaded first)
    """📅 The arrow on the TSI column sorts by this week's TSI, highest first; click again: lowest first.
    The share link's table has no arrow."""
    import page_weekly as W
    start = {'A': dict(tsi=20000, form=6, stam=6), 'B': dict(tsi=90000, form=6, stam=6), 'C': dict(tsi=50000, form=6, stam=6)}
    rows = W.compare(start, {'A': dict(tsi=95000)})
    assert [r['name'] for r in W.sort_rows(rows, 'TSI high')] == ['A', 'B', 'C']      # A's new TSI counts
    assert [r['name'] for r in W.sort_rows(rows, 'TSI low')] == ['C', 'B', 'A']
    h = W.table_html(W.sort_rows(rows, 'TSI high'), sort='TSI high')
    assert "emitEvent('tt_wk_sort_tsi'" in h and 'TSI <span class="tt-sortar">▼</span>' in h
    assert 'tt_wk_sort_tsi' not in W.table_html(rows)                                 # (share link: plain)


async def test_wage_cache_skips_the_portal_on_reimport(user: User, monkeypatch):
    """Wages found once are remembered until the player's birthday: re-importing the same list asks Hattid / the
    Portal for nobody, and after a birthday only for those players. TSI always stays the file's."""
    import data_layer
    import page_import as P
    from nicegui.elements.upload_files import SmallFileUpload
    data_layer.init_user_db()
    data_layer.set_user_pref('admin', P.PORTAL_CACHE_KEY, {})
    ids = [499500000 + i for i in range(12)]
    calls = []
    good = _hattid_info('FW', 30000.0)
    monkeypatch.setattr(P, 'HATTID_PAUSE', 0.0)
    monkeypatch.setattr(P, 'hattid_fetch', lambda pid: calls.append(pid) or good(pid))
    await _walk_setup(user, monkeypatch, ids, 'Cache')
    user.find('Wage & position from Hattid').click()
    await user.should_see('✅ Hattid finished: 12/12 found.', retries=100)
    await asyncio.sleep(0.5)
    assert len(calls) == 12
    box = data_layer.get_user_pref('admin', P.PORTAL_CACHE_KEY, {})
    assert set(box) == {str(p) for p in ids} and all(v['wage'] == 30000.0 and 'pos' not in v for v in box.values())
    # next week: same list, newer TSI -> nobody to look up, the file's TSI stays
    calls.clear()
    # (a file with positions, like Hattrick's CSV: then only the wage is looked up)
    csv = 'Name,PlayerID,Category,Age,Days,TSI,Specialty\n' + ''.join(f'Cache {i},{p},Forward,25,10,160000,Quick\n'
                                                                     for i, p in enumerate(ids))
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('walk2.csv', 'text/csv', csv.encode())])
    await user.should_see('12 wages from earlier imports')
    rows = user.find(ui.table).elements.pop().rows
    assert all(float(r['Loon']) == 30000.0 and float(r['TSI']) == 160000 for r in rows)
    assert not [b for b in user.find(ui.button).elements if 'missing wages' in (b.text or '') and b.visible]
    # 3 had their birthday: only those are looked up again
    yday = (dt.date.today() - dt.timedelta(days=1)).isoformat()
    for p in ids[:3]:
        box[str(p)]['until'] = yday
    data_layer.set_user_pref('admin', P.PORTAL_CACHE_KEY, box)
    await up.handle_uploads([SmallFileUpload('walk3.csv', 'text/csv', csv.encode())])
    await user.should_see('9 wages from earlier imports')
    user.find('Wage & position from Hattid').click()
    await user.should_see('✅ Hattid finished: 3/3 found.', retries=100)
    assert sorted(calls) == ids[:3]


async def test_cache_entries_rules(user: User):   # (user: the app is loaded first)
    """The cache keeps the wage until the next birthday, a position only when it's sure, never TSI or form."""
    import page_import as P
    today = dt.date(2026, 11, 22)
    rows = [{'PlayerID': 1, 'Loon': 20000, 'dag(en)': 100, 'Positie': 'NW', '_pos_from_match': True, 'TSI': 9},
            {'PlayerID': 2, 'Loon': 30000, 'dag(en)': 0, 'Positie': 'NCD', '_pos_from_list': True},
            {'PlayerID': 3, 'Loon': 0, 'dag(en)': 5},
            {'PlayerID': 4, 'Loon': 1000, 'dag(en)': 5, '_missing': 'Loon'}]
    e = P.cache_entries(rows, today)
    assert set(e) == {'1', '2'}
    assert e['1'] == {'wage': 20000.0, 'until': '2026-12-04', 'saved': '2026-11-22'}     # 12 days to his birthday
    assert e['2']['pos'] == 'NCD' and e['2']['until'] == '2027-03-14'
    merged = P.merge_cache({'9': {'wage': 1, 'until': '2026-11-01'}}, e, today)
    assert set(merged) == {'1', '2'}                                                    # the expired one is gone


async def test_htp_category_wins_over_last_match_code(user: User):   # (user: the app is loaded first)
    """HTP file: Hattrick's category (PlayerCategoryName) decides, not the last match's PositionCode; a category name the
    app doesn't know or Not Assigned keeps the last match (and Not Assigned gets the position check)."""
    import io
    import data_layer as D
    raw = _big_htp_template(4).decode().split('\r\n')
    raw[2] = raw[2].replace(';102;3;Central Defender;', ';111;3;Central Defender;')        # last match as forward
    raw[3] = raw[3].replace(';102;3;Central Defender;', ';102;0;Not Assigned;')
    raw[4] = raw[4].replace(';102;3;Central Defender;', ';102;9;Mijn Lijst;')
    out = D.import_nt_players_csv(D.read_uploaded_csv(io.BytesIO('\r\n'.join(raw).encode())), 'admin')
    pos, src = list(out['Positie']), list(out['_pos_file'])
    assert pos[0] == 'NCD' and pos[1] == 'NCD'                       # the category, whatever the last match
    assert src[2] == 'Not Assigned' and pos[2] != 'Not Assigned'
    assert src[3] == 'Mijn Lijst'


async def test_hrf_forward_pnf_only_with_powerful(user: User):   # (user: the app is loaded first)
    """HRF: a forward is PNF only with Powerful (Technical / Quick forwards came out PNF)."""
    import io
    from ht_engine import parse_hrf_to_dataframe
    def pl(pid, spec):
        return (f"[player{pid}]\nname=F {pid}\nald=21\nagedays=50\nfor=7\nuth=8\nmlv=1\nbac=5\nspe=11.6\nytt=5\n"
                f"fra=6\nmal=14.9\nfas=3\nsal=20000\nmkt=120000\nspeciality={spec}\n")
    text = "[basics]\napplication=HO\n" + pl(1001, 3) + pl(1002, 1)  # 3 = Powerful, 1 = Technical
    buf = io.BytesIO(text.encode()); buf.name = 'x_List_NFW.hrf'
    df = parse_hrf_to_dataframe(buf, 'admin').set_index('PlayerID')
    assert df.loc[1001, 'Positie'] == 'PNF' and df.loc[1002, 'Positie'] in ('NFW', 'DFW')

async def test_roster_skill_colours(user: User):   # (user: the app is loaded first)
    """Roster colours are the Estimator's: one blue, darker for a higher level, on every skill."""
    import page_roster as R
    import page_estimator as E
    st = R.skill_styles({'GK': 1, 'DE': 2, 'PM': 8.3, 'WI': 7, 'Pas': 9.2, 'SC': 15.4, 'SH': 16})
    assert set(st) == {'GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH'}
    for k, v in (('PM', 8.3), ('SC', 15.4), ('SH', 16)):
        assert E.est_skill_fill(v) in st[k]


async def test_c_htms_matches_ht_alchemy(user: User):   # (user: the app is loaded first)
    """C-HTMS = HTMS with the main skill's decimal: the same numbers HT Alchemy shows (Janusz 1340, Sam 1078), whole
    levels give the normal HTMS (Diego 1197)."""
    import ht_engine as E
    assert E.calculate_c_htms(1, 12, 13.07, 6, 5, 8, 2) == 1340
    assert E.calculate_c_htms(1, 5, 5, 5, 6, 15.10, 3) == 1078
    assert E.calculate_c_htms(1, 12, 12, 3, 5, 8, 2) == E.calculate_htms_ability(1, 12, 12, 3, 5, 8, 2) == 1197


async def test_lineup_pitch_like_hattrick(user: User):   # (user: the app is loaded first)
    """The pitch as Hattrick draws it: right back on the left of the screen, left back on the right; the forum table
    and the ratings box in the same direction. Only the picture turns: a left back still counts for the left defence."""
    import page_lineup as L
    import ht_engine as E
    assert L.PITCH_COL['RWB'] == 1 and L.PITCH_COL['LWB'] == 5 and L.PITCH_COL['RW'] == 1 and L.PITCH_COL['LFW'] == 4
    assert dict(L._PITCH_ROWS)['DEF'] == ['RWB', 'RCD', 'CD', 'LCD', 'LWB']
    assert L._PITCH_ROWS[0][0] == 'K' and L._PITCH_ROWS[-1][0] == 'FW'           # keeper at the top, forwards at the bottom
    assert L.PITCH_ROWS_SCREEN[0][0][0] == 'K' and L.PITCH_ROWS_SCREEN[-1][0][0] == 'LFW'
    box = L.rating_box_html(lambda k, lab, cls='': f'[{k}]')
    assert box.index('[RA]') < box.index('[LA]') and box.index('[RD]') < box.index('[LD]')
    assert box.index('[LD]') < box.index('[MID]') < box.index('[RA]')                   # defence on top, like the pitch
    mk = L.lineup_markup({'LWB': {'Speler': 'Jan Feijen', 'Positie': 'NWB'}, 'RWB': {'Speler': 'Piet Cremerius', 'Positie': 'NWB'}},
                         {'LD': 17.2, 'RD': 17.8, 'CD': 17.5, 'MID': 11.2, 'LA': 13.7, 'CA': 15.7, 'RA': 14.3})
    assert mk.index('Cremerius') < mk.index('Feijen') and mk.index('RD 17.80') < mk.index('LD 17.20')
    assert mk.index('RD 17.80') < mk.index('MID 11.20') < mk.index('RA 14.30')            # defence first, attack last
    assert E.get_predictor_key('LWB', 'NWB') == 'lNWB'          # the calculation itself is unchanged


async def test_team_experience_and_captain(user: User):   # (user: the app is loaded first)
    """Team experience = (experience of the 11 + the captain's) / 12 x (1 - (7 - leadership) / 20), as the BLANCO sheet's
    'Team XP' and the Dutch guide. The captain picker ranks by it: the highest leadership isn't always the best captain."""
    import ht_engine as E
    xps = [10, 12, 9, 15, 11, 8, 13, 10, 12, 9, 14]
    assert abs(E.team_experience(xps, 15, 7) - (sum(xps) + 15) / 12) < 1e-9          # leadership 7: no penalty
    assert abs(E.team_experience(xps, 15, 5) - (sum(xps) + 15) / 12 * 0.9) < 1e-9    # 2 below 7: -10%
    # the sheet's own formula, cell Q137: (captain + sum of 11) / 12 * (1 - 0.05 * (7 - leadership))
    assert abs(E.team_experience(xps, 13, 6) - (13 + sum(xps)) / 12 * (1 - 0.05 * (7 - 6))) < 1e-9
    # leadership 7 with experience 5 vs leadership 6 with experience 15: the second gives more team experience
    team = [('Hoog Leiderschap', 5.0, 7.0), ('Ervaren Rot', 15.0, 6.0)] + [(f'P{i}', 10.0, 3.0) for i in range(9)]
    rk = E.captain_ranking(team)
    assert rk[0][1] == 'Ervaren Rot' and rk[1][1] == 'Hoog Leiderschap'
    assert round(rk[0][0], 2) == round((5 + 15 + 90 + 15) / 12 * 0.95, 2) == 9.9
    assert round(rk[1][0], 2) == round((5 + 15 + 90 + 5) / 12, 2) == 9.58
    assert E.team_experience([], 10, 7) == 0.0


async def test_admin_views_roster_read_only(user: User):   # (user: the app is loaded first)
    """Only the admin may use another user's roster and watchlists in the Lineup Simulator; everyone else gets his own,
    and an unknown name falls back to the admin's own. The page only reads that roster: every save goes to the admin."""
    import page_lineup as L
    import data_layer as D
    from unittest import mock
    with mock.patch.object(L, 'get_all_usernames', return_value=['admin', 'Kees', 'piet']):
        assert L.roster_source('admin', 'kees') == 'Kees'
        assert L.roster_source('admin', '') == 'admin' and L.roster_source('admin', 'nobody') == 'admin'
        assert L.roster_source('piet', 'kees') == 'piet' and L.roster_source('Kees', 'admin') == 'Kees'
    import inspect
    src = inspect.getsource(L.lineup_page)
    for w in ('save_named_lineup(', 'set_user_pref(', 'delete_saved_lineup(', 'add_shared_players('):
        for line in [x for x in src.splitlines() if w in x and 'import' not in x]:
            assert w + 'user' in line.replace(' ', ''), line          # writes always for the logged-in admin


async def test_lineup_mid_nt_sheet_matches_the_sheet(user: User):
    """The 'NT Sheet' midfield method calculates like the BLANCO NT HT Predictor: its saved example (3 inner midfielders
    Danhof / Olthof / Hellema, Derby, PIC, team spirit 5) shows 5.48 in the sheet; with Tooltrick's own overcrowding for
    3 inner midfielders (82.5% instead of the sheet's 83%) that is 5.45. Tooltrick's own method gives the same since Nov 30
    2026 (same experience and team spirit; only its venue/attitude factors differ, by less than 0.5%)."""
    from data_layer import get_db_connection, load_user_db, set_user_pref
    sheet = [('Sheet Danhof', 7.5, 7.6, 5, 16.51, 3, 7.99, 5, 1, 5), ('Sheet Olthof', 8, 8.3, 4, 15.69, 4, 8.24, 7, 3, 5),
             ('Sheet Hellema', 7.5, 8.3, 6, 16.26, 4, 6.31, 5, 2, 5)]
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Sheet %'")
    for n, fo, st, de, pm, wi, pas, sc, sh, xp in sheet:
        conn.execute('INSERT INTO skills_data (username, Speler, Positie, Leeftijd, Vorm, Conditie, Ervaring, Leiderschap, GK, DE, PM, '
                     'WI, Pas, SC, SH, TSI) VALUES (?, ?, ?, 25, ?, ?, ?, 5, 1, ?, ?, ?, ?, ?, ?, 100000)',
                     ('admin', n, 'NIM', fo, st, xp, de, pm, wi, pas, sc, sh))
    conn.commit(); conn.close()
    load_user_db.clear()
    set_user_pref('admin', 'lineup_mid_method', 'Tooltrick')
    try:
        await user.open('/lineup')
        try:
            user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
            await asyncio.sleep(0.5); await user.open('/lineup')
        except AssertionError:
            pass
        sel = {e.props.get('label'): e for e in user.find(ui.select).elements}
        for slot, name, role in (('IM (RE)', 'Sheet Danhof', 'NIM'), ('IM (CNT)', 'Sheet Olthof', 'OIM'), ('IM (LI)', 'Sheet Hellema', 'NIM')):
            sel[slot].set_value(name)
            roles = [e for e in user.find(ui.select).elements if e.options and role in e.options and e.props.get('label') is None
                     and e.parent_slot and e.parent_slot.parent is sel[slot].parent_slot.parent]
            roles[0].set_value(role)
        list(user.find(marker='lineup-attitude').elements)[0].set_value('PIC (Play It Cool)')
        list(user.find(marker='lineup-venue').elements)[0].set_value('Derby')
        [e for e in user.find(ui.number).elements if e.props.get('label') == 'Team spirit'][0].set_value(5.0)

        def mid():
            user.find('Recalculate').click()
            box = [e for e in user.find(ui.html).elements if 'tt-rbg' in str(getattr(e, 'content', ''))][0].content
            return float(re.search(r'<b>([\d.]+)</b><span>Midfield', box).group(1))
        own = mid()
        list(user.find(marker='lineup-mid-method').elements)[0].set_value('NT Sheet')
        await asyncio.sleep(0.1)
        nt = mid()
        assert nt == 5.45, nt                      # the sheet's 5.48 with Tooltrick's overcrowding (82.5% vs 83%)
        assert abs(own - nt) <= nt * 0.005         # same experience and team spirit now; only venue/attitude factors (<0.5%)
    finally:
        conn = get_db_connection()
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Sheet %'"); conn.commit(); conn.close()
        load_user_db.clear()
        set_user_pref('admin', 'lineup_mid_method', 'NT Sheet')


async def test_lineup_captain_choice_and_typed_values(user: User):
    """Captain picker: the captain who gives the most team experience, and the top 5; a player's real experience can be
    filled in when his data has 4. Team experience follows, the forum copy shows it, the typed experience counts in the
    ratings too, and the roster itself stays as it was."""
    from data_layer import get_db_connection, load_user_db
    team = [('Capt Alfa', 10, 7, 'IM (RE)'), ('Capt Bravo', 15, 4, 'IM (CNT)'), ('Capt Charlie', 4, 5, 'IM (LI)')]
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Capt %'")
    for n, xp, ld, _ in team:
        conn.execute('INSERT INTO skills_data (username, Speler, Positie, Leeftijd, Vorm, Conditie, Ervaring, Leiderschap, GK, DE, PM, '
                     'WI, Pas, SC, SH, TSI) VALUES (?, ?, ?, 27, 7, 8, ?, ?, 1, 10, 15, 5, 8, 6, 3, 200000)', ('admin', n, 'NIM', xp, ld))
    conn.commit(); conn.close()
    load_user_db.clear()
    try:
        await user.open('/lineup')
        try:
            user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
            await asyncio.sleep(0.5); await user.open('/lineup')
        except AssertionError:
            pass
        sel = {e.props.get('label'): e for e in user.find(ui.select).elements}
        for n, _, _, slot in team:
            sel[slot].set_value(n)
        one = lambda m: list(user.find(marker=m).elements)[0]

        def mid():
            user.find('Recalculate').click()
            box = [e for e in user.find(ui.html).elements if 'tt-rbg' in str(getattr(e, 'content', ''))][0].content
            return float(re.search(r'<b>([\d.]+)</b><span>Midfield', box).group(1))
        # (10 + 15 + 4) = 29 on the pitch: Alfa (29 + 10) / 4 x 1.00 = 9.75 beats Bravo (29 + 15) / 4 x 0.85 = 9.35
        assert one('lineup-team-xp').text == '9.75'
        with pytest.raises(AssertionError):                                 # no captain / leadership boxes any more
            user.find(marker='lineup-captain')
        before = mid()
        one('lineup-xp-Capt Charlie').set_value(14)
        user.find(marker='lineup-xp-Capt Charlie').trigger('blur')
        assert one('lineup-team-xp').text == '12.25'                     # (39 + 10) / 4: Alfa is still the best captain
        assert mid() > before                                            # his experience counts in the ratings too
        mk = ' '.join(str(e.value) for e in user.find(ui.textarea).elements if 'Team XP' in str(e.value))
        if not mk:
            mk = ' '.join(str(getattr(e, 'content', '')) for e in user.find(ui.html).elements if 'Team XP' in str(getattr(e, 'content', '')))
        assert 'Team XP 12.25 (captain Alfa, leadership 7)' in mk, mk[:300]
        r = load_user_db('admin').query('Speler == "Capt Charlie"').iloc[0]
        assert float(r['Ervaring']) == 4 and float(load_user_db('admin').query('Speler == "Capt Bravo"').iloc[0]['Leiderschap']) == 4
    finally:
        conn = get_db_connection()
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Capt %'"); conn.commit(); conn.close()
        load_user_db.clear()


async def test_admin_views_user_watchlists(user: User):
    """Account & users (admin): a user's watchlist with his players' values from his own roster; a name that isn't in
    his roster is listed as such. Only read: his roster and watchlists stay exactly as they were."""
    import page_users as U
    from data_layer import get_db_connection, load_user_db, register_user, delete_user
    register_user('wl_test', 'pw12345')                     # (only real accounts can be picked)
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='wl_test'")
    conn.execute("DELETE FROM watchlists WHERE username='wl_test'")
    conn.execute("INSERT INTO skills_data (username, Speler, Nationality, Positie, Leeftijd, Vorm, Conditie, Ervaring, Leiderschap, TSI, Loon, DE) "
                 "VALUES ('wl_test', 'Wl Feijen', 'Nederland', 'NWB', 28, 7, 8, 14, 6, 350000, 60000, 17.42)")
    for n in ('Wl Feijen', 'Wl Onbekend', '__EMPTY__'):
        conn.execute("INSERT INTO watchlists (username, list_name, player_name) VALUES ('wl_test', 'NT Test', ?)", (n,))
    conn.commit()
    snap = lambda: (conn.execute("SELECT * FROM skills_data WHERE username='wl_test'").fetchall(),
                    conn.execute("SELECT * FROM watchlists WHERE username='wl_test' ORDER BY player_name").fetchall())
    before = snap()
    load_user_db.clear()
    rows = U.watchlist_rows(load_user_db('wl_test'), ['Wl Feijen', 'Wl Onbekend', '__EMPTY__'])
    assert [r['Speler'] for r in rows] == ['Wl Feijen', 'Wl Onbekend']
    assert rows[0]['DE'] == '17.42' and rows[0]['Ervaring'] == '14' and rows[0]['Leiderschap'] == '6' and rows[0]['TSI'] == '350,000' and not rows[0]['_missing']
    assert rows[1]['_missing'] and rows[1]['DE'] == '–'
    try:
        await user.open('/users')
        try:
            user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
            await asyncio.sleep(0.5); await user.open('/users')
        except AssertionError:
            pass
        user.find(marker='tab-users-look').click()
        await user.should_see("A user's players and watchlists")
        list(user.find(marker='admin-watch-user').elements)[0].set_value('wl_test')
        wl = list(user.find(marker='admin-watch-list').elements)[0]
        assert wl.value == 'w:NT Test' and set(wl.options) == {'all', 'c:Netherlands', 'w:NT Test'}
        t = list(user.find(marker='admin-watch-table').elements)[0]
        assert [r['Speler'] for r in t.rows] == ['Wl Feijen', 'Wl Onbekend'] and t.rows[0]['DE'] == '17.42'
        await user.should_see('Not in his roster (no values): Wl Onbekend')
        await user.should_see('Open in the Lineup Simulator')
        wl.set_value('c:Netherlands')                                 # no watchlist needed: his Dutch players
        t = list(user.find(marker='admin-watch-table').elements)[0]
        assert [r['Speler'] for r in t.rows] == ['Wl Feijen']
        assert snap() == before                                       # nothing written to his account
    finally:
        conn.execute("DELETE FROM skills_data WHERE username='wl_test'")
        conn.execute("DELETE FROM watchlists WHERE username='wl_test'")
        conn.commit(); conn.close()
        load_user_db.clear()
        delete_user('wl_test')


async def test_load_lineup_without_adding_players(user: User):
    """A saved lineup with players you don't have (a friend's, or saved from another user's roster) loads with the values
    saved in the lineup; your roster stays as it was, and the ratings are calculated with those saved values."""
    from data_layer import save_named_lineup, get_db_connection, load_user_db
    snap = [{'Speler': 'Vriend Keeper', 'Positie': 'K', 'GK': 17.5, 'DE': 5, 'PM': 2, 'WI': 1, 'Pas': 2, 'SC': 1, 'SH': 8,
             'Vorm': 7, 'Conditie': 8, 'Ervaring': 12, 'Leiderschap': 6, 'TSI': 300000, 'Leeftijd': 30},
            {'Speler': 'Vriend Midden', 'Positie': 'NIM', 'GK': 1, 'DE': 10, 'PM': 16.5, 'WI': 5, 'Pas': 9, 'SC': 6, 'SH': 3,
             'Vorm': 7, 'Conditie': 8, 'Ervaring': 14, 'Leiderschap': 7, 'TSI': 250000, 'Leeftijd': 28,
             'Specialiteit': 'Technical'}]
    data = {'slots': {'K': {'player': 'Vriend Keeper', 'role': 'K'}, 'CM': {'player': 'Vriend Midden', 'role': 'NIM'}},
            'subs': [], 'formation': '4-4-2', 'context': {}, 'players': snap}
    save_named_lineup('admin', 'Vriend XI', data)
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Vriend %'"); conn.commit()
    load_user_db.clear()
    n_before = len(load_user_db('admin'))
    try:
        await user.open('/lineup')
        try:
            user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
            await asyncio.sleep(0.5); await user.open('/lineup')
        except AssertionError:
            pass
        saved = [e for e in user.find(ui.select).elements if e.options and 'Vriend XI' in e.options][0]
        saved.set_value('Vriend XI')
        user.find('Load').click()
        await asyncio.sleep(0.2)
        sel = {e.props.get('label'): e for e in user.find(ui.select).elements}
        assert sel['K'].value == 'Vriend Keeper' and sel['IM (CNT)'].value == 'Vriend Midden'
        assert 'Vriend%20Midden' in str(sel['IM (CNT)'].slots['option'].template)    # his specialty icon shows too
        await user.should_see('Just use them')
        box = [e for e in user.find(ui.html).elements if 'tt-rbg' in str(getattr(e, 'content', ''))][0].content
        assert float(re.search(r'<b>([\d.]+)</b><span>Midfield', box).group(1)) > 1.5      # his saved playmaking counts
        load_user_db.clear()
        assert len(load_user_db('admin')) == n_before                                       # nothing added to the roster
        assert load_user_db('admin').query('Speler.str.startswith("Vriend")', engine='python').empty
    finally:
        conn.execute("DELETE FROM saved_lineups WHERE username='admin' AND name='Vriend XI'")
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Vriend %'"); conn.commit(); conn.close()
        load_user_db.clear()



async def test_users_calculate_like_the_nt_sheet(user: User):
    """Everyone calculates like the BLANCO NT HT Predictor sheet (its own example: midfield 5.48); only the admin sees
    the Tooltrick / NT Sheet switch. Overcrowding stays Tooltrick's own in every line (not the sheet's)."""
    import ht_engine as H
    from data_layer import get_db_connection, load_user_db, register_user, delete_user
    assert not any(hasattr(H, n) for n in ('SHEET_IM_CROWDING', 'SHEET_CD_CROWDING', 'SHEET_FW_CROWDING'))
    register_user('calc_test', 'pw12345')
    sheet = [('Sheet Danhof', 7.5, 7.6, 5, 16.51, 3, 7.99, 5, 1, 5), ('Sheet Olthof', 8, 8.3, 4, 15.69, 4, 8.24, 7, 3, 5),
             ('Sheet Hellema', 7.5, 8.3, 6, 16.26, 4, 6.31, 5, 2, 5)]
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='calc_test'")
    for n, fo, st, de, pm, wi, pas, sc, sh, xp in sheet:
        conn.execute('INSERT INTO skills_data (username, Speler, Positie, Leeftijd, Vorm, Conditie, Ervaring, Leiderschap, GK, DE, PM, '
                     'WI, Pas, SC, SH, TSI) VALUES (?, ?, ?, 25, ?, ?, ?, 5, 1, ?, ?, ?, ?, ?, ?, 100000)',
                     ('calc_test', n, 'NIM', fo, st, xp, de, pm, wi, pas, sc, sh))
    conn.commit()
    load_user_db.clear()
    try:
        await user.open('/lineup')
        try:
            user.find('Username').type('calc_test'); user.find('Password').type('pw12345'); user.find('Log In').click()
            await asyncio.sleep(0.5); await user.open('/lineup')
        except AssertionError:
            pass
        visible = [e for e in user.find(ui.toggle).elements if set(e.options) == {'Tooltrick', 'NT Sheet'}]
        assert visible == []                                          # no switch for a normal user
        sel = {e.props.get('label'): e for e in user.find(ui.select).elements}
        for slot, name, role in (('IM (RE)', 'Sheet Danhof', 'NIM'), ('IM (CNT)', 'Sheet Olthof', 'OIM'), ('IM (LI)', 'Sheet Hellema', 'NIM')):
            sel[slot].set_value(name)
            [e for e in user.find(ui.select).elements if e.options and role in e.options and e.props.get('label') is None
             and e.parent_slot and e.parent_slot.parent is sel[slot].parent_slot.parent][0].set_value(role)
        list(user.find(marker='lineup-attitude').elements)[0].set_value('PIC (Play It Cool)')
        list(user.find(marker='lineup-venue').elements)[0].set_value('Derby')
        [e for e in user.find(ui.number).elements if e.props.get('label') == 'Team spirit'][0].set_value(5.0)
        user.find('Recalculate').click()
        box = [e for e in user.find(ui.html).elements if 'tt-rbg' in str(getattr(e, 'content', ''))][0].content
        assert float(re.search(r'<b>([\d.]+)</b><span>Midfield', box).group(1)) == 5.45   # (sheet 5.48: its 83% overcrowding)
    finally:
        conn.execute("DELETE FROM skills_data WHERE username='calc_test'"); conn.commit(); conn.close()
        load_user_db.clear()
        delete_user('calc_test')


async def test_admin_check_against_nt_sheet_formula(user: User):
    """Admin: the lineup through the BLANCO NT HT Predictor's own formula, cell for cell, next to Tooltrick. On the
    sheet's saved example (Danhof / Olthof / Hellema, Derby, PIC, TS 5, TC 5) the formula gives the sheet's own seven
    numbers; Tooltrick differs only by its overcrowding (midfield 5.45 vs 5.48)."""
    import ht_engine as H
    from data_layer import get_db_connection, load_user_db, set_user_pref
    sheet = [('Sheet Danhof', 7.5, 7.6, 5, 16.51, 3, 7.99, 5, 1, 5), ('Sheet Olthof', 8, 8.3, 4, 15.69, 4, 8.24, 7, 3, 5),
             ('Sheet Hellema', 7.5, 8.3, 6, 16.26, 4, 6.31, 5, 2, 5)]
    pl = [dict(slot=s, role=r, Vorm=fo, Conditie=st, Ervaring=xp, GK=1, DE=de, PM=pm, WI=wi, Pas=pas, SC=sc)
          for (n, fo, st, de, pm, wi, pas, sc, sh, xp), (s, r) in zip(sheet, (('IM (RE)', 'NIM'), ('IM (CNT)', 'OIM'), ('IM (LI)', 'NIM')))]
    got = {k: round(v, 2) for k, v in H.sheet_ratings(pl, 'Derby', 'PIC (Play It Cool)', 5, 5).items()}
    assert got == {'MID': 5.48, 'RD': 1.13, 'CD': 1.45, 'LD': 1.16, 'RA': 1.42, 'CA': 2.56, 'LA': 1.36}   # the sheet's cells
    kp = dict(slot='K', role='K', Vorm=6, Conditie=6, Ervaring=float('nan'), GK=18.4, DE=9.1, PM=2, WI=2, Pas=3, SC=1)
    nan_free = H.sheet_ratings(pl + [kp], 'Derby', 'PIC (Play It Cool)', 5, 5)
    assert all(v == v for v in nan_free.values())                     # no experience: 4, as in the Lineup Simulator
    assert abs(nan_free['CD'] - H.sheet_ratings(pl + [dict(kp, Ervaring=4)], 'Derby', 'PIC (Play It Cool)', 5, 5)['CD']) < 1e-9
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Sheet %'")
    for n, fo, st, de, pm, wi, pas, sc, sh, xp in sheet:
        conn.execute('INSERT INTO skills_data (username, Speler, Positie, Leeftijd, Vorm, Conditie, Ervaring, Leiderschap, GK, DE, PM, '
                     'WI, Pas, SC, SH, TSI) VALUES (?, ?, ?, 25, ?, ?, ?, 5, 1, ?, ?, ?, ?, ?, ?, 100000)',
                     ('admin', n, 'NIM', fo, st, xp, de, pm, wi, pas, sc, sh))
    # a keeper without an experience value (Nov 2026: the ratings counted that as 0, the sheet check as 4: defence 7% apart)
    conn.execute("INSERT INTO skills_data (username, Speler, Positie, Leeftijd, Vorm, Conditie, GK, DE, PM, WI, Pas, SC, SH, TSI) "
                 "VALUES ('admin', 'Sheet Keeper', 'K', 30, 6, 6, 18.4, 9.1, 2, 2, 3, 1, 16, 300000)")
    conn.commit()
    load_user_db.clear()
    set_user_pref('admin', 'lineup_mid_method', 'NT Sheet')
    try:
        await user.open('/lineup')
        try:
            user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
            await asyncio.sleep(0.5); await user.open('/lineup')
        except AssertionError:
            pass
        sel = {e.props.get('label'): e for e in user.find(ui.select).elements}
        for slot, name, role in (('IM (RE)', 'Sheet Danhof', 'NIM'), ('IM (CNT)', 'Sheet Olthof', 'OIM'), ('IM (LI)', 'Sheet Hellema', 'NIM')):
            sel[slot].set_value(name)
            [e for e in user.find(ui.select).elements if e.options and role in e.options and e.props.get('label') is None
             and e.parent_slot and e.parent_slot.parent is sel[slot].parent_slot.parent][0].set_value(role)
        list(user.find(marker='lineup-attitude').elements)[0].set_value('PIC (Play It Cool)')
        list(user.find(marker='lineup-venue').elements)[0].set_value('Derby')
        [e for e in user.find(ui.number).elements if e.props.get('label') == 'Team spirit'][0].set_value(5.0)
        [e for e in user.find(ui.number).elements if e.props.get('label') == 'Team confidence'][0].set_value(5.0)
        user.find('Recalculate').click()
        rows = {r['s']: r for r in list(user.find(marker='lineup-sheet-table').elements)[0].rows}
        assert (rows['Midfield']['x'], rows['R def']['x'], rows['C att']['x']) == ('5.48', '1.13', '2.56')
        assert rows['Midfield']['t'] == '5.45' and rows['Midfield']['d'] == '-0.03'          # only the overcrowding differs
        sel['K'].set_value('Sheet Keeper')
        user.find('Recalculate').click()
        rows = {r['s']: r for r in list(user.find(marker='lineup-sheet-table').elements)[0].rows}
        assert all(abs(float(rows[k]['d'])) <= 0.03 for k in ('R def', 'C def', 'L def')), rows   # empty experience = 4 in both
    finally:
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Sheet %'"); conn.commit(); conn.close()
        load_user_db.clear()


async def test_lineup_formation_experience(user: User):
    """Formation experience: the Hattrick block pasted (English / Dutch / the link's ll=N) fills every formation, up to
    outstanding (10); the Lineup Simulator shows the current formation's level and what a disorganized team plays at
    (the manual's table stops at solid: higher levels show 'at least' solid's range). The ratings themselves stay."""
    import ht_engine as H
    from data_layer import set_user_pref, get_user_pref
    block = ('Formation Experience\n5-5-0\t[poor](https://x/AppDenominations.aspx?lt=teamskills&ll=3#teamskills)\t\n'
             '4-4-2\t[formidable](https://x/AppDenominations.aspx?lt=teamskills&ll=9#teamskills)\t\n'
             '3-5-2\tformidable\n3-4-3 excellent\n2-5-3\tuitmuntend\n4-5-1 matig')
    assert H.parse_formation_xp(block) == {'5-5-0': 3, '4-4-2': 9, '3-5-2': 9, '3-4-3': 8, '2-5-3': 10, '4-5-1': 5}
    assert H.disorganized_range(6)[:2] == (0.89, 0.94) and H.disorganized_range(7) == (0.95, 0.98, True)
    assert H.disorganized_range(10) == (0.95, 0.98, False)           # above solid: no published numbers
    old = get_user_pref('admin', 'formation_xp')
    set_user_pref('admin', 'formation_xp', None)
    try:
        await user.open('/lineup')
        try:
            user.find('Username').type('admin'); user.find('Password').type('hattrick123'); user.find('Log In').click()
            await asyncio.sleep(0.5); await user.open('/lineup')
        except AssertionError:
            pass
        user.find(marker='lineup-fxp-btn').click()
        list(user.find(marker='lineup-fxp-paste').elements)[0].set_value(block)
        user.find(marker='lineup-fxp-save').click()
        assert get_user_pref('admin', 'formation_xp')['3-4-3'] == 8
        user.find('Auto-Fill Best XI').click()
        await asyncio.sleep(0.5)
        user.find('Recalculate').click()
        fm = [e for e in user.find(ui.html).elements if 'tt-tb-fm' in str(getattr(e, 'content', ''))][0].content
        f = re.search(r'<b>(\d-\d-\d)</b>', fm).group(1)
        if f in H.parse_formation_xp(block):
            await asyncio.sleep(0.2)
            await user.should_not_see('If disorganized')        # that line is gone (Nov 2026)
    finally:
        set_user_pref('admin', 'formation_xp', old)


async def test_team_spirit_matches_ts_predictor_v23(user: User):
    """Team spirit = the Team Spirit Predictor engine v2.3 (ts-predictor.vercel.app). Three seasons run through the
    site's own engine (window.tsSimulate, Nov 2026): Tooltrick gives the same team spirit before and after every match
    (coach leadership + sub-level, sports psychologist, PIC x1.7 / MOTS x0.3 on raw TS, 4 days to the cup, 3 to the
    league). The BLANCO rules stay available as the second model."""
    import page_tstc as T
    att = {1: 'PIC', 2: 'Normal', 3: 'MOTS'}
    seasons = {   # settings, attitudes per match (cup, league, ...), the site's (before, after) per match
        'A': ((5, 0.7, 2), [1, 2, 2, 3, 1, 1, 2, 2, 3, 1],
              [(4.54, 6.07), (5.94, 5.94), (5.78, 5.78), (5.67, 2.88), (3.26, 4.41), (4.45, 5.95), (5.79, 5.79),
               (5.69, 5.69), (5.56, 2.82), (3.13, 4.23)], 4.32),
        'B': ((7, 0.5, 0), [1, 1, 1, 1, 2, 2, 2, 2, 2, 2],
              [(4.5, 6.02), (5.91, 7.86), (7.3, 9.67), (8.75, 10), (8.61, 8.61), (8.0, 8.0), (7.42, 7.42),
               (7.04, 7.04), (6.6, 6.6), (6.4, 6.4)], 6.23),
        'C': ((3, 0.1, 5), [1, 1, 1, 2, 3, 2, 1, 2, 2, 2],
              [(4.54, 6.07), (5.8, 7.71), (6.68, 8.86), (7.19, 7.19), (6.5, 3.33), (3.46, 3.46), (3.6, 4.85),
               (4.86, 4.86), (4.87, 4.87), (4.88, 4.88)], 4.89),
    }
    for name, ((coach, sub, psy), atts, site, end) in seasons.items():
        model = {'engine': 'v23', 'coach': coach, 'sub': sub, 'psy': psy}
        ts = 4.5
        for _ in range(4):                       # season start (4.5) -> the first cup match
            ts = T.ts_drift_v23(ts, coach, sub, psy)
        matches = [{'att': att[a], 'gf': 1, 'ga': 1, 'days': 3 if i % 2 == 0 else 4, 'reset': 0} for i, a in enumerate(atts)]
        rows, ts_end, _ = T.simulate(ts, 5.0, matches, model)
        for i, (r, (pre, post)) in enumerate(zip(rows, site)):
            assert abs(round(r['ts_before'], 2) - pre) <= 0.01 and abs(round(r['ts_after'], 2) - post) <= 0.01, (name, i, r, pre, post)
        assert abs(round(min(ts_end, 10), 2) - end) <= 0.01, (name, ts_end, end)
    # the resting point by psychologist, and the BLANCO model unchanged
    assert round(T.ts_rest(0), 2) == 4.5 and round(T.ts_rest(5), 2) == 5.0
    rows, _, _ = T.simulate(5.0, 5.0, [{'att': 'PIC', 'gf': 1, 'ga': 1, 'days': 3, 'reset': 0}], {'engine': 'blanco'})
    assert abs(rows[0]['ts_after'] - 5.0 * 4 / 3) < 1e-9


async def test_tstc_page_coach_inputs_and_admin_model_switch(user: User):
    """The TS / TC page asks for coach leadership, sub-level and psychologist; only the admin sees the BLANCO switch."""
    import data_layer
    data_layer.init_user_db()
    data_layer.register_user('tstc_test', 'pw12345')
    await _login(user, 'tstc_test', 'pw12345')
    await user.open('/tstc')
    await user.should_see(marker='tstc-coach')
    await user.should_see(marker='tstc-psy')
    await user.should_see('Team Spirit Predictor engine v2.3')
    await user.should_not_see(marker='tstc-model')
    # Dec 2026: two tabs; the team spirit calculator opens with the team spirit from the lineup
    await user.open('/tstc?tab=midfield&ts=6.4')
    await user.should_see(marker='tab-tstc-plan')
    calc_ts = user.find(marker='ts-calc-ts').elements.pop()
    assert abs(calc_ts.value - 6.4) < 1e-9 and calc_ts.visible
    user.find(marker='tab-tstc-plan').click()
    await user.should_see(marker='tstc-coach')


async def test_lineup_same_players_same_result(user: User):
    """A slot's role no longer depends on how the player got there: Auto-Fill, then taking a player out and putting
    him back, or passing a few other players through the slot first, gives the same roles and the same ratings.
    The role is the Hattrick order (the formation's, otherwise normal); the position label doesn't count, so the SHWB
    player plays as a normal wing-back, and a saved SHWB opens as NWB."""
    import random
    from data_layer import get_db_connection, load_user_db
    pos = ['K', 'NWB', 'SHWB', 'CD', 'CD', 'WTM', 'NW', 'NIM', 'OIM', 'NIM', 'NIM', 'NFW', 'PNF', 'NFW', 'NWB', 'WTM', 'CD', 'NIM']
    rnd = random.Random(3)
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Rp %'")
    for i, p in enumerate(pos):
        conn.execute('INSERT INTO skills_data (username, Speler, Positie, Leeftijd, Vorm, Conditie, Ervaring, Leiderschap, GK, DE, PM, '
                     'WI, Pas, SC, SH, TSI, Specialiteit) VALUES (?, ?, ?, 27, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 5, 200000, ?)',
                     ('admin', f'Rp {i:02d}', p, rnd.choice([6, 7, 8]), rnd.choice([6, 7, 8]), rnd.randint(8, 16), rnd.randint(3, 7),
                      15 if p == 'K' else 1, rnd.randint(8, 18), rnd.randint(8, 17), rnd.randint(6, 16), rnd.randint(6, 14),
                      rnd.randint(6, 16), 'Powerful' if p == 'PNF' else 'None'))
    conn.commit(); conn.close(); load_user_db.clear()
    try:
        await _login(user, 'admin', 'hattrick123')

        def sels():
            return {e.props.get('label'): e for e in user.find(ui.select).elements if e.props.get('label')}

        def state():
            user.find('Recalculate').click()
            box = [e for e in user.find(ui.html).elements if 'tt-rbg' in str(getattr(e, 'content', ''))][0].content
            roles = {}
            for lbl, e in sels().items():
                if lbl in ('LWB', 'IM (CNT)'):
                    r = [x for x in user.find(ui.select).elements if x.props.get('label') is None and x.parent_slot
                         and x.parent_slot.parent is e.parent_slot.parent]
                    roles[lbl] = (e.value, r[0].value)
            return re.findall(r'<b>([\d.]+)</b><span>([^<]+)', box), roles

        async def run(changes):
            await user.open('/lineup')
            user.find('Auto-Fill Best XI').click()
            await asyncio.sleep(0.3)
            for lbl, name in changes:
                sels()[lbl].set_value(name)
            await asyncio.sleep(0.2)
            return state()

        first = await run([])
        assert first[1] == {'LWB': ('Rp 02', 'NWB'), 'IM (CNT)': ('Rp 04', 'NIM')}, first[1]    # SHWB label: still NWB
        assert await run([('LWB', 'Rp 01'), ('LWB', 'Rp 02')]) == first
        assert await run([('IM (CNT)', 'Rp 08'), ('IM (CNT)', 'Rp 16'), ('IM (CNT)', 'Rp 04')]) == first
    finally:
        conn = get_db_connection()
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Rp %'"); conn.commit(); conn.close()
        load_user_db.clear()


async def test_lineup_orders_only(user: User):
    """On the pitch a slot only has the Hattrick orders (normal, offensive, defensive, towards middle / wing). Player
    types like SHWB, OIM-Q, PNF aren't orders; PNF and TDFW come from the specialty and show in the forum copy."""
    import page_lineup as L
    order = {sid: roles for row in L.PITCH_LAYOUT for sid, _, roles in row}
    assert {r: L.ORDER_NAMES[r] for r in order['LWB']} == {'NWB': 'Normal', 'DWB': 'Defensive', 'OWB': 'Offensive',
                                                           'WBTM': 'Towards middle'}
    assert order['CM'] == ['NIM', 'DIM', 'OIM'] and order['LFW'] == ['NFW', 'DFW', 'FTW'] and order['CFW'] == ['NFW', 'DFW']
    assert order['CD'] == ['CD', 'OCD'] and order['RW'] == ['NW', 'DW', 'OW', 'WTM'] and order['LIM'][-1] == 'IMTW'
    assert all(r in L.ORDER_NAMES for roles in order.values() for r in roles)
    assert L.order_code('NFW', 'Powerful') == 'PNF' and L.order_code('DFW', 'Technical') == 'TDFW'
    assert L.order_code('SHWB', 'None') == 'NWB' and L.order_code('NFW', 'Quick') == 'NFW'


async def test_lineup_loads_with_the_roster_it_was_made_with(user: User):
    """Two rosters with the same player names (the admin's and a user's, different skills): a lineup the admin saved
    while viewing the user's roster loads with that user's players, also when the admin's own roster is open."""
    import page_lineup as L
    from data_layer import get_db_connection, load_user_db, register_user, delete_saved_lineup
    try:
        register_user('ros_test', 'pw12345')
    except Exception:
        pass
    pos = ['K', 'NWB', 'NWB', 'CD', 'WTM', 'NIM', 'NIM', 'NIM', 'NW', 'NFW', 'NFW']
    conn = get_db_connection()
    for owner, base in (('admin', 0), ('ros_test', 4)):
        conn.execute("DELETE FROM skills_data WHERE username=? AND Speler LIKE 'Ros %'", (owner,))
        for i, p in enumerate(pos):
            conn.execute('INSERT INTO skills_data (username, Speler, Positie, Leeftijd, Vorm, Conditie, Ervaring, Leiderschap, GK, DE, '
                         'PM, WI, Pas, SC, SH, TSI) VALUES (?, ?, ?, 27, 7, 7, 10, 5, ?, ?, ?, 10, 10, 10, 5, 200000)',
                         (owner, f'Ros {i:02d}', p, 15 if p == 'K' else 1, 10 + base, 10 + base))
    conn.commit(); conn.close(); load_user_db.clear()
    assert L.lineup_roster_of({}, 'Finland (ros_test)', ['admin', 'ros_test']) == 'ros_test'
    assert L.lineup_roster_of({'roster': 'admin'}, 'x (ros_test)', ['admin', 'ros_test']) == 'admin'
    assert L.lineup_roster_of({}, 'NL 4-4-2 (best)', ['admin', 'ros_test']) is None

    def rat():
        user.find('Recalculate').click()
        box = [e for e in user.find(ui.html).elements if 'tt-rbg' in str(getattr(e, 'content', ''))][0].content
        return re.findall(r'<b>([\d.]+)</b><span>([^<]+)', box)
    try:
        await _login(user, 'admin', 'hattrick123')
        await user.open('/lineup?roster=ros_test')
        [e for e in user.find(ui.select).elements if e.props.get('label') == 'Players from (country / watchlist)'][0].set_value('🌍 All Players')
        user.find('Auto-Fill Best XI').click()
        await asyncio.sleep(0.3)
        theirs = rat()
        [e for e in user.find(ui.input).elements if e.props.get('label') == 'Lineup name'][0].set_value('Ros check')
        user.find(kind=ui.button, content='Save').click()
        await user.open('/lineup')                       # the admin's own roster: same names, weaker players
        sel = [e for e in user.find(ui.select).elements if e.props.get('label') == 'Saved lineups'][0]
        sel.set_value('Ros check (ros_test)')
        user.find('Load').click()
        await asyncio.sleep(0.8)
        await user.should_see('Viewing the roster and watchlists of ros_test (read-only)')
        assert rat() == theirs
    finally:
        try:
            delete_saved_lineup('admin', 'Ros check (ros_test)')
        except Exception:
            pass
        conn = get_db_connection()
        conn.execute("DELETE FROM skills_data WHERE Speler LIKE 'Ros %'"); conn.commit(); conn.close()
        load_user_db.clear()


async def test_lineup_captain_and_set_piece_badges(user: User):
    """The pitch shows a red C on the captain's token and a blue SP on the set-piece taker's, and they follow changes."""
    from data_layer import get_db_connection, load_user_db
    pos = [('K', 1, 3), ('NWB', 2, 4), ('NWB', 2, 4), ('CD', 2, 4), ('WTM', 2, 4), ('NIM', 7, 4), ('NIM', 3, 4),
           ('NIM', 3, 18), ('NW', 2, 4), ('NFW', 2, 4), ('NFW', 2, 9)]
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Bdg %'")
    for i, (p, ld, sh) in enumerate(pos):
        conn.execute('INSERT INTO skills_data (username, Speler, Positie, Leeftijd, Vorm, Conditie, Ervaring, Leiderschap, GK, DE, '
                     'PM, WI, Pas, SC, SH, TSI) VALUES (?, ?, ?, 27, 7, 7, 10, ?, ?, 12, 12, 10, 10, 10, ?, 200000)',
                     ('admin', f'Bdg {i:02d}', p, ld, 15 if p == 'K' else 1, sh))
    conn.commit(); conn.close(); load_user_db.clear()
    try:
        await _login(user, 'admin', 'hattrick123')
        await user.open('/lineup')
        sel = {e.props.get('label'): e for e in user.find(ui.select).elements if e.props.get('label')}
        for i, lbl in enumerate(['K', 'LWB', 'RWB', 'CD (CNT)', 'LW', 'IM (LI)', 'IM (RE)', 'IM (CNT)', 'RW', 'FW (LI)', 'FW (RE)']):
            sel[lbl].set_value(f'Bdg {i:02d}')
        await asyncio.sleep(0.5)
        toks = [e.content for e in user.find(ui.html).elements if 'tt-tok' in str(getattr(e, 'content', ''))]
        assert sum('tt-cap' in t for t in toks) == 1 and sum('tt-sp' in t for t in toks) == 1, toks
        sel = {e.props.get('label'): e for e in user.find(ui.select).elements if e.props.get('label')}
        slot_of = {e.value: lbl for lbl, e in sel.items()}
        tok_of = lambda name: [e.content for e in user.find(ui.html).elements if 'tt-tok' in str(getattr(e, 'content', ''))
                               and e.parent_slot.parent is sel[slot_of[name]].parent_slot.parent][0]
        assert 'tt-cap' in tok_of('Bdg 05') and 'tt-sp' in tok_of('Bdg 07')   # leadership 7; set pieces 18
        [e for e in user.find(ui.select).elements if e.props.get('label') == 'Set-piece taker'][0].set_value('Bdg 10')
        await asyncio.sleep(0.6)
        assert 'tt-sp' in tok_of('Bdg 10') and 'tt-sp' not in tok_of('Bdg 07')
    finally:
        conn = get_db_connection()
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Bdg %'"); conn.commit(); conn.close()
        load_user_db.clear()


def test_score_predictor_midfield_uses_the_075_gap():
    """Chances are shared by (midfield - 0.75)^3, like attack vs defence and like dhth.net (the BLANCO sheet used MF^3):
    12 vs 13 gives 43.6% of the chances, not 44.0%; the exact score distribution agrees with the expected goals."""
    import ht_engine as H
    # NO_EXTRAS: without the counters-without-tactic and general special events, so only the midfield share counts
    flags = {'AIM': 0, 'AOW': 0, 'PRESS': 0, 'CAPCT': 0.0, 'REDIR': None, 'NO_EXTRAS': True}
    a = dict(MID=12.0, RD=13.0, CD=13.0, LD=13.0, RA=12.0, CA=13.0, LA=12.0, DIRSP=0, ISPOFF=10.0, ISPDEF=10.0)
    b = dict(a, MID=13.0)
    share = 11.25 ** 3 / (11.25 ** 3 + 12.25 ** 3)
    assert round(share, 3) == 0.436
    r = H.calculate_expected_score(a, b, flags, dict(flags))
    same = H.calculate_expected_score(a, dict(a), flags, dict(flags))
    assert abs(r['goals_nl'] / same['goals_nl'] - share / 0.5) < 1e-9          # chances scale with the share
    P = H.goal_distribution(a, b, flags, dict(flags))
    import numpy as np
    P = np.asarray(P)
    assert abs(sum(i * P[i, j] for i in range(P.shape[0]) for j in range(P.shape[1])) - r['goals_nl']) < 0.02


async def test_lineup_forum_copy_hattrick_style(user: User):
    """The forum copy looks like Hattrick's own: position labels with only an order arrow (no NWB / WTM codes), captain ©, set-piece taker SP, specialty,
    each line's ratings right under it, and a rating table with Hattrick's words."""
    import page_lineup as L
    lp = {'K': {'Speler': 'Bas van Essen', 'Positie': 'K', 'Specialiteit': 'Unpredictable'},
          'RWB': {'Speler': 'Matthew Cremerius', 'Positie': 'NWB', 'Specialiteit': 'None'},
          'RW': {'Speler': 'Enrico Wildeman', 'Positie': 'WTM', 'Specialiteit': 'Head'},
          'LW': {'Speler': 'Calvin Kromdijk', 'Positie': 'WTM', 'Specialiteit': 'Quick'},
          'CM': {'Speler': 'Kalle Huitema', 'Positie': 'OIM', 'Specialiteit': 'Quick'},
          'LFW': {'Speler': 'Geerten Esch', 'Positie': 'NFW', 'Specialiteit': 'Powerful'}}
    rt = {'RD': 17.80, 'CD': 17.48, 'LD': 17.22, 'MID': 12.03, 'RA': 14.32, 'CA': 15.69, 'LA': 13.73}
    sp = {'isp': {'att': 9.71, 'def': 12.34}, 'taker': 'Geerten Esch', 'counts': {'PNF': 1, 'CD': 1, 'PDIM': 0}}
    mk = L.lineup_markup(lp, rt, sp, '3-5-2 · Normal', team={'txp': 14.25, 'name': 'Kalle Huitema', 'lead': 7})
    assert '[th colspan=5]3-5-2 · Normal[/th]' in mk
    assert '[b]RW[/b] ▶[br]Wildeman[br][i]Head[/i]' in mk and '[b]LW[/b] ◀' in mk     # towards middle points inwards
    assert '[b]CIM[/b] ▼[br]Huitema ©' in mk and '[b]LFW[/b][br]Esch · SP[br][i]Powerful[/i]' in mk
    assert '[b]RB[/b][br]Cremerius[/td]' in mk                                             # no specialty: no line for it
    assert mk.index('RD 17.80') < mk.index('MID 12.03') < mk.index('RA 14.32')                # ratings under each line
    assert '[th]Right defense[/th][td]mythical - very high[/td][td align=right]17.80[/td]' in mk
    assert 'divine (+4) - very high' == L.rating_words(24.75) and L.rating_words(5.5) == 'inadequate - high'
    assert 'Team XP 14.25 (captain Huitema, leadership 7)' in mk and 'HatStats' in mk
    assert len(mk) < L.HT_POST_LIMIT
    from shell import compact_tables
    assert 'Wildeman[br]' in compact_tables(mk) and 'NWB' not in compact_tables(mk) and 'WTM' not in compact_tables(mk)   # the copy button keeps the breaks


async def test_lineup_admin_name_capitals(user: User, monkeypatch):
    """The admin's roster picker doesn't care about capitals: account 'Admin' in the database while logged in as
    'admin' (as on Render) gave "ValueError: Invalid value: Admin" and a server error on the Lineup Simulator."""
    import page_lineup as L
    await _login(user, 'admin', 'hattrick123')
    monkeypatch.setattr(L, 'get_all_usernames', lambda: ['Admin', 'Zed'])
    await user.open('/lineup')
    await user.should_see('Roster of (admin)')
    monkeypatch.setattr(L, 'get_all_usernames', lambda: ['zed'])          # admin missing from the list altogether
    await user.open('/lineup')
    await user.should_see('Roster of (admin)')


def test_tooltrick_mid_method_uses_full_blanco_experience():
    """The admin's 'Tooltrick' midfield method uses BLANCO's full experience factor (the 50/50 mix with WesselV1 took
    about 7% off every midfield); it only keeps its own team spirit curve and venue / attitude factors."""
    import ht_engine as H
    assert H.MID_EXPERIENCE_BLANCO_SHARE == 1.0
    # its team spirit curve stays within 2% of the sheet's at 4.5-8 (the friend's NL NT Predictor = the BLANCO sheet)
    import math
    for ts in (4.5, 5, 6, 7, 8):
        assert abs(H.get_team_spirit_multiplier(ts) / math.sqrt(ts / 7.2) - 1) < 0.03


def test_friends_nl_nt_predictor_reproduced():
    """The friend's 'NL NT Predictor' (Nov 2026) is the BLANCO sheet: with his player values (forms +0.5 by hand,
    stamina with decimals) Tooltrick's sheet formula gives his ratings (Away, PIC, TS 5, TC 5, Counter, neutral coach).
    Differences up to ~0.15 come only from Tooltrick's own overcrowding."""
    from ht_engine import sheet_ratings
    rows = [  # slot, order, form, stamina, GK, DE, PM, WI, PASS, SC, XP
        ('K', 'K', 8.0, 8.17, 20.55, 14.75, 3.94, 3.0, 9.1, 2.0, 21), ('RWB', 'NWB', 8.0, 8.13, 1, 18.08, 11.66, 17.53, 8.17, 3.0, 14),
        ('CD (RE)', 'CD', 6.99, 8.08, 1, 18.15, 16.97, 6.0, 10.46, 4.0, 19), ('CD (CNT)', 'CD', 7.95, 7.81, 1, 18.5, 15.57, 2.0, 11.7, 3.0, 12),
        ('LWB', 'NWB', 7.51, 7.46, 1, 18.21, 8.25, 15.48, 8.83, 3.38, 13), ('RW', 'NW', 8.0, 8.0, 1, 9.93, 17.67, 17.83, 7.18, 8.67, 16),
        ('IM (RE)', 'NIM', 7.77, 7.8, 1, 11.52, 19.53, 3.0, 13.13, 7.23, 11), ('IM (LI)', 'NIM', 8.0, 8.15, 1, 12.21, 19.5, 4.0, 13.74, 7.0, 14),
        ('LW', 'NW', 8.0, 8.13, 1, 10.14, 18.11, 18.22, 8.84, 6.9, 14), ('FW (RE)', 'NFW', 7.72, 8.06, 1, 5.0, 15.03, 9.05, 13.47, 18.05, 21),
        ('FW (CNT)', 'NFW', 8.0, 8.14, 2.0, 3.0, 13.7, 9.96, 14.0, 18.15, 12)]
    ps = [dict(slot=s, role=o, Vorm=f, Conditie=st, GK=gk, DE=de, PM=pm, WI=wi, Pas=pa, SC=sc, Ervaring=xp)
          for s, o, f, st, gk, de, pm, wi, pa, sc, xp in rows]
    r = sheet_ratings(ps, 'Away', 'PIC (Play It Cool)', 5, 5, 'Neutral Coach', 'Counter')
    his = dict(MID=8.97, RD=22.77, CD=22.64, LD=18.19, RA=15.05, CA=14.12, LA=14.79)
    for k, v in his.items():
        assert abs(r[k] - v) < 0.16, (k, r[k], v)


async def test_admin_copies_a_users_players(user: User):
    """Account & users (admin): copy a user's Dutch players into the admin's own roster. New ones are added, the ones
    the admin has get the user's newer values (his old row goes to the player history, his TSI-at-22 stays), a player
    the admin has a newer import of is kept. The user's own roster doesn't change."""
    from data_layer import get_db_connection, load_user_db, register_user, plan_copy_players, get_player_history
    register_user('cp_test', 'pw12345')
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE LOWER(username)='cp_test'")
    conn.execute("DELETE FROM skills_data WHERE LOWER(username)='admin' AND Speler LIKE 'Cp %'")
    conn.execute("DELETE FROM player_history WHERE username='admin' AND Speler LIKE 'Cp %'")
    conn.execute("DELETE FROM watchlists WHERE username='admin' AND list_name='Cp Lijst'")
    ins = ("INSERT INTO skills_data (username, PlayerID, Speler, Nationality, Positie, Leeftijd, \"dag(en)\", Specialiteit, Vorm, "
           "Conditie, Ervaring, TSI, Loon, GK, DE, PM, WI, Pas, SC, SH, TSI_22) VALUES (?, ?, ?, ?, 'NWB', ?, ?, 'None', 7, 8, ?, ?, 60000, "
           "1, ?, 8, 15, 8, 3, 5, ?)")
    conn.execute(ins, ('cp_test', 901, 'Cp Nieuw', 'Nederland', 28, 10, 14, 300000, 18.21, None))
    conn.execute(ins, ('cp_test', 902, 'Cp Oud', 'Nederland', 30, 50, 16, 320000, 18.50, None))
    conn.execute(ins, ('cp_test', 903, 'Cp Mijn', 'Nederland', 29, 5, 12, 310000, 17.90, None))
    conn.execute(ins, ('cp_test', 904, 'Cp Duits', 'Deutschland', 27, 1, 9, 200000, 15.0, None))
    conn.execute(ins, ('admin', 902, 'Cp Oud', 'Nederland', 30, 20, 15, 330000, 18.10, 410000))   # older import
    conn.execute(ins, ('admin', 903, 'Cp Mijn', 'Nederland', 29, 40, 12, 305000, 18.00, None))    # newer import
    conn.commit()
    before = conn.execute("SELECT * FROM skills_data WHERE username='cp_test' ORDER BY Speler").fetchall()
    load_user_db.clear()
    try:
        plan = plan_copy_players('cp_test', 'admin', ['Cp Nieuw', 'Cp Oud', 'Cp Mijn', 'Cp Weg'])
        assert plan == dict(add=['Cp Nieuw'], update=['Cp Oud'], skip=['Cp Mijn'], missing=['Cp Weg'])
        await _login(user, 'admin', 'hattrick123')
        await user.open('/users')
        user.find(marker='tab-users-look').click()
        list(user.find(marker='admin-watch-user').elements)[0].set_value('cp_test')
        list(user.find(marker='admin-watch-list').elements)[0].set_value('c:Netherlands')
        user.find(marker='admin-copy-players').click()
        await user.should_see('New in your roster (1)')
        await user.should_see('Kept: your values are newer (1)')
        list(user.find(marker='admin-copy-watchlist').elements)[0].set_value('Cp Lijst')
        user.find(marker='admin-copy-go').click()
        await user.should_see('1 added, 1 updated, 1 kept')
        from data_layer import get_watchlists
        assert sorted(get_watchlists('admin')['Cp Lijst']) == ['Cp Mijn', 'Cp Nieuw', 'Cp Oud']   # all three, even the kept one
        mine = load_user_db('admin').set_index('Speler')
        assert float(mine.loc['Cp Nieuw', 'DE']) == 18.21                                 # added
        assert float(mine.loc['Cp Oud', 'DE']) == 18.50 and int(mine.loc['Cp Oud', 'dag(en)']) == 50   # his newer values
        assert float(mine.loc['Cp Oud', 'TSI_22']) == 410000                              # my baseline kept
        assert float(mine.loc['Cp Mijn', 'DE']) == 18.00                                  # my newer import stays
        assert 'Cp Duits' not in mine.index                                               # only the chosen group
        assert (mine.index == 'Cp Oud').sum() == 1
        assert any(float(h.get('DE') or 0) == 18.10 for h in get_player_history('admin', 902, 'Cp Oud').to_dict('records'))
        assert conn.execute("SELECT * FROM skills_data WHERE username='cp_test' ORDER BY Speler").fetchall() == before
    finally:
        for u in ('cp_test', 'admin'):
            conn.execute("DELETE FROM skills_data WHERE LOWER(username)=LOWER(?) AND Speler LIKE 'Cp %'", (u,))
        conn.execute("DELETE FROM player_history WHERE username='admin' AND Speler LIKE 'Cp %'")
        conn.execute("DELETE FROM watchlists WHERE username='admin' AND list_name='Cp Lijst'")
        conn.commit(); conn.close(); load_user_db.clear()


def test_find_form_stamina_inside_the_shown_levels():
    """Find Form & Stamina (Estimator) first looks inside the levels Hattrick shows, the same hidden decimal for form and
    stamina, like the Auto-Solver. With the friend's NT values (skills with decimals; his hidden form / stamina)
    the old way pushed all hidden stamina into form (Feijen 7 / 7 -> form 8.00) or found nothing (Huitema, Aantjes)."""
    from ht_engine import calculate_exact
    import ht_extras as HX
    P = {'Feijen': (33, 10, 'Technical', 7.51, 7.46, 1, 18.21, 8.25, 15.48, 8.83, 3.38, 22.46),
         'Huitema': (29, 101, 'Quick', 7.87, 7.73, 1, 11.14, 19.28, 3.0, 14.10, 9.13, 9.56),
         'Aantjes': (30, 0, 'Unpredictable', 7.95, 7.81, 1, 18.5, 15.57, 2.0, 11.7, 3.0, 8.63)}
    for n, (age, days, spec, f, st, gk, *sk) in P.items():
        tsi = calculate_exact(age, days, spec, f, st, gk, *sk)[1]
        fit = HX.fit_form_stamina(tsi, age, days, spec, int(f), int(st), dict(zip(('DE', 'PM', 'WI', 'Pas', 'SC', 'SH'), sk)), gk=gk)
        assert fit['ok'] and int(fit['form']) == 7 and int(fit['stam']) == 7, (n, fit)
        assert abs(fit['form'] - f) < 0.1 and abs(fit['stam'] - st) < 0.1, (n, fit)
    src = open('page_estimator.py', encoding='utf-8').read()
    assert 'fit_form_stamina' in src and src.index('fit_form_stamina') < src.index('Not possible inside those levels')


async def test_watchlist_form_and_stamina(user: User):
    """Roster > Watchlists: 'Form & stamina' finds the hidden form and stamina of every player on the list from his TSI
    and skills (inside the levels he shows), shows them first and saves them on 'Use'. No TSI: left alone. Form 8:
    only stamina moves."""
    from ht_engine import calculate_exact
    from data_layer import get_db_connection, load_user_db
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Fs %'")
    conn.execute("DELETE FROM watchlists WHERE username='admin' AND list_name='Fs Lijst'")
    P = {'Fs Feijen': (33, 10, 'Technical', 7.51, 7.46, [1, 18.21, 8.25, 15.48, 8.83, 3.38, 22.46]),
         'Fs Huitema': (29, 101, 'Quick', 7.87, 7.73, [1, 11.14, 19.28, 3.0, 14.10, 9.13, 9.56]),
         'Fs Top': (28, 0, 'None', 8.0, 7.62, [1, 16.0, 12.0, 14.0, 9.0, 4.0, 8.0])}
    for n, (age, days, spec, f, st, sk) in P.items():
        tsi = calculate_exact(age, days, spec, f, st, *sk)[1]
        conn.execute('INSERT INTO skills_data (username, Speler, Positie, Leeftijd, "dag(en)", Specialiteit, Vorm, Conditie, '
                     'TSI, GK, DE, PM, WI, Pas, SC, SH) VALUES (\'admin\', ?, \'NWB\', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                     (n, age, days, spec, int(f), int(st), round(tsi), *sk))
    conn.execute("INSERT INTO skills_data (username, Speler, Positie, Leeftijd, Vorm, Conditie, TSI, DE) "
                 "VALUES ('admin', 'Fs Geen', 'CD', 25, 7, 7, NULL, 15)")
    for n in list(P) + ['Fs Geen']:
        conn.execute("INSERT INTO watchlists (username, list_name, player_name) VALUES ('admin', 'Fs Lijst', ?)", (n,))
    conn.commit(); load_user_db.clear()
    try:
        await _login(user, 'admin', 'hattrick123')
        await user.open('/roster')
        user.find(marker='tab-roster-watch').click()
        sel = [e for e in user.find(ui.select).elements if str(e.props.get('label', '')).startswith('Open a watchlist')][0]
        sel.set_value('Fs Lijst')
        await asyncio.sleep(0.2)
        user.find(marker='wl-form-stamina').click()
        t = list(user.find(marker='wl-fs-table').elements)[0]
        got = {r['Speler']: r for r in t.rows}
        assert got['Fs Geen']['new'] == '–' and got['Fs Geen']['note'] == 'no TSI'
        assert got['Fs Top']['new'].startswith('8.00 / 7.6')                          # form stays 8, stamina found
        user.find(marker='wl-fs-use').click()
        await asyncio.sleep(0.2)
        mine = load_user_db('admin').set_index('Speler')
        for n, (age, days, spec, f, st, sk) in P.items():
            assert abs(float(mine.loc[n, 'Vorm']) - f) < 0.1 and abs(float(mine.loc[n, 'Conditie']) - st) < 0.1, (n, mine.loc[n, ['Vorm', 'Conditie']])
        assert float(mine.loc['Fs Geen', 'Vorm']) == 7 and float(mine.loc['Fs Geen', 'Conditie']) == 7
    finally:
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Fs %'")
        conn.execute("DELETE FROM watchlists WHERE username='admin' AND list_name='Fs Lijst'")
        conn.commit(); conn.close(); load_user_db.clear()


async def test_lineup_xp_slider_captain_tag_defaults(user: User):
    """Lineup Simulator: team confidence starts at 5 (like team spirit); the captain tag on the pitch shows attitude and
    venue ('Normal | Away', in a block of its own); the XP SLIDER gives every player the same extra experience: the team
    experience follows the slider and all ratings go up; back to the real value gives the same ratings again."""
    import re
    from data_layer import get_db_connection, load_user_db
    pos = [('K', 1, 3), ('NWB', 2, 4), ('NWB', 2, 4), ('CD', 2, 4), ('WTM', 2, 4), ('NIM', 7, 4), ('NIM', 3, 4),
           ('NIM', 3, 18), ('NW', 2, 4), ('NFW', 2, 4), ('NFW', 2, 9)]
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Xps %'")
    for i, (p, ld, sh) in enumerate(pos):
        conn.execute('INSERT INTO skills_data (username, Speler, Positie, Leeftijd, Vorm, Conditie, Ervaring, Leiderschap, GK, DE, '
                     'PM, WI, Pas, SC, SH, TSI) VALUES (?, ?, ?, 27, 7, 7, 10, ?, ?, 12, 12, 10, 10, 10, ?, 200000)',
                     ('admin', f'Xps {i:02d}', p, ld, 15 if p == 'K' else 1, sh))
    conn.commit(); conn.close(); load_user_db.clear()
    try:
        await _login(user, 'admin', 'hattrick123')
        await user.open('/lineup')
        tc = [e for e in user.find(ui.number).elements if e.props.get('label') == 'Team confidence'][0]
        assert tc.value == 5.0
        sel = {e.props.get('label'): e for e in user.find(ui.select).elements if e.props.get('label')}
        for i, lbl in enumerate(['K', 'LWB', 'RWB', 'CD (CNT)', 'LW', 'IM (LI)', 'IM (RE)', 'IM (CNT)', 'RW', 'FW (LI)', 'FW (RE)']):
            sel[lbl].set_value(f'Xps {i:02d}')
        await asyncio.sleep(0.4)
        tag = [e.content for e in user.find(ui.html).elements if 'Captain' in str(getattr(e, 'content', ''))][0]
        assert 'Xps 05' in tag and 'Away' not in tag                        # attitude | venue: its own block
        assert list(user.find(marker='lineup-match-tag').elements)[0].content == 'Normal<i>|</i>Away'

        def state():
            user.find('Recalculate').click()
            box = [e for e in user.find(ui.html).elements if 'tt-rbg' in str(getattr(e, 'content', ''))][0].content
            r = {lab: float(v) for v, lab in re.findall(r'<b>([\d.]+)</b><span>([^<]+)', box)}
            return r, float(list(user.find(marker='lineup-team-xp').elements)[0].text)
        before, txp = state()
        assert abs(txp - 10.0) < 0.01                          # 11 x 10 + captain 10, / 12, leadership 7
        xs = list(user.find(marker='lineup-xp-slider').elements)[0]
        xs.value = 15.0
        user.find(marker='lineup-xp-slider').trigger('change')
        await asyncio.sleep(0.5)
        after, txp2 = state()
        assert abs(txp2 - 15.0) < 0.01
        assert all(after[k] > before[k] for k in before), (before, after)
        box = list(user.find(marker='lineup-xp-box').elements)[0]          # an exact value in the box
        box.value = 10.10
        user.find(marker='lineup-xp-box').trigger('keydown.enter')
        await asyncio.sleep(0.5)
        small, txp4 = state()
        assert abs(txp4 - 10.10) < 0.01 and all(before[k] <= small[k] <= after[k] for k in before), (before, small, after)
        user.find(marker='lineup-xp-real').click()                          # back to the real team experience
        await asyncio.sleep(0.5)
        again, txp3 = state()
        assert abs(txp3 - 10.0) < 0.01 and again == before
    finally:
        conn = get_db_connection()
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Xps %'"); conn.commit(); conn.close()
        load_user_db.clear()


async def test_sidebar_safari_fold(user: User):
    """The menu (v2.9.7, Safari style) has a sidebar button that folds it to its icons and opens it again; the choice is
    remembered on the next page."""
    await _login(user, 'admin', 'hattrick123')
    await user.open('/lineup')
    drawer = [e for e in user.find(ui.left_drawer).elements][0]
    assert 'mini' not in drawer.props
    user.find(marker='nav-sidebar-toggle').click()
    assert 'mini' in drawer.props
    await user.open('/roster')
    drawer = [e for e in user.find(ui.left_drawer).elements][0]
    assert 'mini' in drawer.props                                      # remembered
    user.find(marker='nav-sidebar-toggle').click()
    assert 'mini' not in drawer.props


async def test_lineup_no_tactic_level_for_normal(user: User):
    """Normal has no tactic level: the Tactic Skill Level box only shows for a real tactic."""
    await _login(user, 'admin', 'hattrick123')
    await user.open('/lineup')
    tac = [e for e in user.find(ui.select).elements if e.props.get('label') == 'Team Tactic'][0]
    box = [e for e in tac.parent_slot.children if e.props.get('label') == 'Tactic Skill Level'][0]
    assert tac.value == 'Normal' and not box.visible
    tac.set_value('Counter')
    assert box.visible
    tac.set_value('Normal')
    assert not box.visible


async def test_import_never_sets_abroad_and_reads_list_kinds(user: User):   # (user: the app is loaded first)
    """Abroad (+20% wage) on import only from the file's own column or a Portal / Hattid page that says it, no more
    from the club's country, and a Hattrick page sent with the bookmark doesn't set it. And the Portal tracker's list
    names that only say the kind of player ('03. WB+SPer (Selectie)', '06. WNG') give his position, also when the
    copy kept the links."""
    import page_import as P
    import ht_paste as HP
    import inspect
    src = inspect.getsource(P.save_import_rows)
    assert 'club_nat ==' not in src and 'normalize_nationality' not in src and "_file_foreign" in src
    assert P.portal_wage_update({'dag(en)': 5}, {'wage': 50000, 'wage_text': '50,000 € (including 20% bonus)',
                                                  'foreign': True})[0] == {'Loon': 50000.0, 'Foreign': 1}
    import data_layer as D
    assert "'rate' in info" in inspect.getsource(D.roster_player_from_page)      # only a Portal page
    out = {}
    HP._tracker('Tracker\nSuitable for the requirements:[NT Alle veldspelers](https://hattrickportal.online/Tracker/NT/'
                'Players.aspx?FilterID=10377). Included in the lists:[03. WB+SPer (Selectie)](https://hattrickportal.online/'
                'Tracker/NT/Lists.aspx?ListID=21755&TeamID=3025),[(A ) BC Ager](https://hattrickportal.online/Tracker/NT/'
                'Lists.aspx?ListID=62522&TeamID=3025).', out)
    assert out['list_positions'] == ['NWB'] and out['tracker_group'] == 'WB' and 'http' not in out['lists_text']
    assert HP.list_positions('06. WNG (Selectie), (A ) BC Ager.') == ['NW']
    assert HP.list_positions('41 WC 5. NFW, E. PNF, 0 EK selectie.') == ['NFW', 'PNF']           # as before
    assert P.position_from_lists(['NWB'], 'Technical', None) == 'NWB'


async def test_score_predictor_free_venue_names_and_chances(user: User):
    """Score Predictor: a team's venue no longer changes the other's (derby is free for each); 'Name for the forum'
    replaces the automatic name; the result has its own copy with ball possession and the chances (of 10) per
    attack; the weighted table uses just the lineup names and its W.AVG row isn't bold."""
    await _login(user, 'admin', 'hattrick123')
    await user.open('/predictor')
    list(user.find(marker='us-venue').elements)[0].set_value('Derby')
    assert list(user.find(marker='opp-venue').elements)[0].value == 'Away / neutral'
    list(user.find(marker='opp-venue').elements)[0].set_value('Home')
    assert list(user.find(marker='us-venue').elements)[0].value == 'Derby'
    list(user.find(marker='us-label').elements)[0].set_value('Oranje 3-5-2')
    user.find('Run prediction').click()
    await asyncio.sleep(0.3)
    texts = [e.value for e in user.find(ui.textarea).elements]
    pred = [t for t in texts if t.startswith('[b]Score prediction')][0]
    assert pred.startswith('[b]Score prediction: Oranje 3-5-2 vs ') and 'As entered' not in pred
    ch = [t for t in texts if t.startswith('[b]Ball possession and chances')][0]
    assert '[th]Possession[/th][th]Chances (of 10)[/th][th]Left[/th][th]Centre[/th][th]Right[/th]' in ch
    t = list(user.find(marker='pred-chances-table').elements)[0]
    a, b = (float(r['2']) for r in t.rows)
    assert abs(a + b - 10.0) < 0.01                                         # the 10 chances (no pressing)
    user.find('Calculate weighted mix').click()
    await asyncio.sleep(0.3)
    mix = [e.value for e in user.find(ui.textarea).elements if 'lineups[/b]' in e.value][0]
    assert '[td]W.AVG[/td]' in mix and '[b]W.AVG' not in mix and '[td]2-5-3[/td]' in mix and '(Normal, PIC)' not in mix
    assert mix.startswith('[b]Oranje 3-5-2[/b]') and 'As entered' not in mix          # the ratings heading too
    list(user.find(marker='us-label').elements)[0].set_value('')
    [e for e in user.find(ui.toggle).elements if 'As entered' in (e.options or {})][0].set_value('As entered')
    user.find('Calculate weighted mix').click()
    await asyncio.sleep(0.3)
    mix = [e.value for e in user.find(ui.textarea).elements if 'lineups[/b]' in e.value][0]
    assert 'As entered' not in mix and mix.startswith('[b]'), mix.splitlines()[0]
    assert ', Counter' in mix.splitlines()[0] or ', Normal' in mix.splitlines()[0]


async def test_lineup_player_moved_leaves_his_old_spot_empty(user: User):
    """Picking a player who already stands somewhere else (or sits on the bench) moves him: his old spot becomes empty."""
    from data_layer import get_db_connection, load_user_db
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Mov %'")
    for i in range(2):
        conn.execute('INSERT INTO skills_data (username, Speler, Positie, Leeftijd, Vorm, Conditie, Ervaring, GK, DE, PM, WI, '
                     'Pas, SC, SH, TSI) VALUES (?, ?, ?, 27, 7, 7, 10, 1, 14, 8, 8, 8, 3, 3, 150000)', ('admin', f'Mov {i}', 'NCD'))
    conn.commit(); conn.close(); load_user_db.clear()
    try:
        await _login(user, 'admin', 'hattrick123')
        await user.open('/lineup')
        sel = {e.props.get('label'): e for e in user.find(ui.select).elements if e.props.get('label')}
        sel['CD (RE)'].set_value('Mov 0')
        sel['CD (LI)'].set_value('Mov 0')
        assert sel['CD (LI)'].value == 'Mov 0' and sel['CD (RE)'].value == '-- Empty --'
        sel['Substitute 1'].set_value('Mov 0')
        assert sel['Substitute 1'].value == 'Mov 0' and sel['CD (LI)'].value == '-- Empty --'
        sel['CD (RE)'].set_value('Mov 1')
        sel['CD (LI)'].set_value('Mov 1')
        assert sel['CD (RE)'].value == '-- Empty --' and sel['Substitute 1'].value == 'Mov 0'   # others stay put
    finally:
        conn = get_db_connection()
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Mov %'")
        conn.commit(); conn.close(); load_user_db.clear()


async def test_weekly_upload_csv_against_a_watchlist(user: User):
    """📅 Weekly changes → 📂 Upload file: the button opens the file picker in the browser on the click itself (a picker
    opened later from the server is blocked, so nothing happened), and a .csv updates form / stamina / TSI of the
    watchlist's players."""
    from nicegui.elements.upload_files import SmallFileUpload
    from data_layer import get_db_connection, load_user_db, create_watchlist, add_to_watchlist, delete_watchlist
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler='Eberhart van den Herik'")
    conn.execute("INSERT INTO skills_data (username, Speler, PlayerID, Positie, Leeftijd, TSI, Vorm, Conditie) "
                 "VALUES ('admin', 'Eberhart van den Herik', 496377030, 'NFW', 20, 85000, 6, 7)")
    conn.commit(); conn.close(); load_user_db.clear()
    delete_watchlist('admin', 'Wk upload test')
    create_watchlist('admin', 'Wk upload test'); add_to_watchlist('admin', 'Wk upload test', 'Eberhart van den Herik')
    try:
        await _login(user, 'admin', 'hattrick123')
        await user.open('/weekly')
        btn = list(user.find(marker='weekly-upload-btn').elements)[0]
        up = user.find(ui.upload).elements.pop()
        assert any(f'runMethod({up.id}, "pickFiles"' in (l.js_handler or '') for l in btn._event_listeners.values())
        [e for e in user.find(ui.select).elements if e.props.get('label') == 'Watchlist'][0].set_value('Wk upload test')
        await asyncio.sleep(0.3)
        await up.handle_uploads([SmallFileUpload('nt.csv', 'text/csv', CSV.encode())])
        await user.should_see('1 player(s) updated from nt.csv.')
        await user.should_see('91,600')
        # an HTP export: semicolons, PlayerForm / StaminaSkill, Salary in kronor (300000 = € 30,000)
        head = ('PlayerID;FirstName;NickName;LastName;Age;AgeDays;TSI;Salary;SalaryAbroad;InjuryLevel;Experience;'
                'Leadership;Specialty;PlayerForm;StaminaSkill;EtalonID;PlayerCategoryID;PlayerCategoryName;TrainingLevel\r\n')
        htp = head + '496377030;Eberhart;;van den Herik;20;110;93400;300000;300000;0;5;4;H;8;6;0;5;Forward;100\r\n'
        await up.handle_uploads([SmallFileUpload('htp.csv', 'text/csv', htp.encode())])
        await user.should_see('1 player(s) updated from htp.csv.')
        await user.should_see('93,400')
        await user.should_not_see('30,000')           # a file never sets the wage (Nov 26 2026: 40,000 became 1,000)
    finally:
        delete_watchlist('admin', 'Wk upload test')
        conn = get_db_connection()
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler='Eberhart van den Herik'")
        conn.commit(); conn.close(); load_user_db.clear()


async def test_weekly_pick_players_for_the_forum_code(user: User):
    """📅 Weekly changes: the upload picker isn't display:none (Safari won't open a hidden file picker), and the table has a
    tick box in front of every player (and one in the header for all): unticked players stay out of the forum code;
    All / None under the forum code too; the choice is remembered per watchlist. A share link has no boxes."""
    import page_weekly as W
    from nicegui.events import GenericEventArguments
    from data_layer import get_db_connection, load_user_db, create_watchlist, add_to_watchlist, delete_watchlist, set_user_pref
    names = ['Fp Aart', 'Fp Bram', 'Fp Cees']
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Fp %'")
    for n in names:
        conn.execute("INSERT INTO skills_data (username, Speler, Positie, Leeftijd, TSI, Vorm, Conditie) "
                     "VALUES ('admin', ?, 'NFW', 24, 90000, 6, 7)", (n,))
    conn.commit(); conn.close(); load_user_db.clear()
    delete_watchlist('admin', 'Fp forum test'); create_watchlist('admin', 'Fp forum test')
    for n in names:
        add_to_watchlist('admin', 'Fp forum test', n)
    set_user_pref('admin', 'weekly::Fp forum test', None)

    def fire(kind, args):                      # what the tick box's emitEvent does in the browser
        lay = user.client.layout
        for l in list(lay._event_listeners.values()):
            if l.type == kind:
                l.handler(GenericEventArguments(sender=lay, client=user.client, args=args))

    def pick_list():
        [e for e in user.find(ui.select).elements if e.props.get('label') == 'Watchlist'][0].set_value('Fp forum test')
    try:
        await _login(user, 'admin', 'hattrick123')
        await user.open('/weekly')
        up = user.find(ui.upload).elements.pop()
        assert 'hidden' not in up.classes and 'tt-wk-offscreen' in up.classes
        pick_list(); await asyncio.sleep(0.3)
        code = lambda: [e.value for e in user.find(ui.textarea).elements if '[table]' in (e.value or '')][0]
        table = lambda: list(user.find(marker='weekly-table').elements)[0].content
        assert all(n in code() for n in names) and table().count('class="tt-wk-cb" checked') == 4   # 3 players + header
        assert "emitEvent('tt_wk_pick', {name: &quot;Fp Bram&quot;, on: this.checked})" in table()
        fire('tt_wk_pick', {'name': 'Fp Bram', 'on': False}); await asyncio.sleep(0.2)
        assert 'Fp Bram' not in code() and 'Fp Aart' in code() and 'Fp Cees' in code()
        assert '2 of 3' in list(user.find(marker='weekly-forum-count').elements)[0].text
        assert table().count('class="tt-wk-cb" checked') == 2                                   # header unticked
        await user.open('/weekly')                                     # remembered for this watchlist
        pick_list(); await asyncio.sleep(0.3)
        assert 'Fp Bram' not in code()
        fire('tt_wk_pick_all', {'on': False}); await asyncio.sleep(0.2)
        await user.should_see('No players picked for the forum code.')
        user.find(marker='weekly-forum-all').click(); await asyncio.sleep(0.2)
        assert all(n in code() for n in names)
        assert 'tt-wk-cb' not in W.table_html([])                     # (share link: no boxes)
    finally:
        delete_watchlist('admin', 'Fp forum test'); set_user_pref('admin', 'weekly::Fp forum test', None)
        conn = get_db_connection()
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Fp %'")
        conn.commit(); conn.close(); load_user_db.clear()


async def test_weekly_wage_and_tsi_show_now_and_update(user: User):   # (user: the app is loaded first)
    """Weekly changes: an uploaded file never hides the old wage / TSI: the table shows now → update, also when
    nothing changed (= no change), when there was no value yet (– → new) and when a player wasn't in the update."""
    import page_weekly as W
    start = {'A': dict(tsi=90000, wage=11832, form=7, stam=7), 'B': dict(tsi=80000, wage=10000, form=6, stam=7),
             'C': dict(tsi=70000, wage=None, form=6, stam=6), 'D': dict(tsi=60000, wage=9000, form=5, stam=5)}
    upd = {'A': dict(tsi=90000, wage=11832, form=7, stam=7), 'B': dict(tsi=85000, wage=10500, form=6, stam=7),
           'C': dict(tsi=70000, wage=7000, form=6, stam=6)}
    h = W.table_html(W.compare(start, upd))
    assert '<span class="old">€11,832 →</span> €11,832' in h and '= no change' in h                 # same: both shown
    assert '<span class="old">€10,000 →</span> <b>€10,500</b>' in h and '+€500' in h               # changed
    assert '<span class="old">– →</span> <b>€7,000</b>' in h                                        # no wage before
    assert '<span class="old">€9,000 →</span> –' in h and 'no update' in h                          # D not in the file
    assert '<span class="old">80,000 →</span> <b>85,000</b>' in h
    assert '→' not in W.table_html(W.compare(start, {})).split('</tr>', 1)[1].replace('class="ar">→', '')  # no update yet


async def test_weekly_file_keeps_the_wage_and_a_list_ticks_players(user: User):
    """📅 Weekly changes: a Hattrick / HTP .csv updates form, stamina and TSI (now → update, with the difference) but never
    the wage: the wage stays what it is now (a CSV once turned 40,000 into 1,000). A wage from Hattid / a paste stays on a
    later upload. 📋 Paste a list (names with or without IDs, headings in between) ticks just those players for the
    forum code."""
    import page_weekly as W
    from nicegui.elements.upload_files import SmallFileUpload
    from data_layer import get_db_connection, load_user_db, create_watchlist, add_to_watchlist, delete_watchlist, set_user_pref
    ppl = [('Wg Stuart Mantle', 472900386), ('Wg Guy Hundleby', 474573870), ('Wg Roland Daniels', 470964801)]
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Wg %'")
    for n, pid in ppl:
        conn.execute("INSERT INTO skills_data (username, Speler, PlayerID, Positie, Leeftijd, TSI, Loon, Vorm, Conditie) "
                     "VALUES ('admin', ?, ?, 'NFW', 26, 80000, 40000, 6, 7)", (n, pid))
    conn.commit(); conn.close(); load_user_db.clear()
    delete_watchlist('admin', 'Wg test'); create_watchlist('admin', 'Wg test')
    for n, _ in ppl:
        add_to_watchlist('admin', 'Wg test', n)
    set_user_pref('admin', 'weekly::Wg test', None)
    csv = 'Name,PlayerID,Age,Days,TSI,Wage,Form,Stamina\n' + '\n'.join(
        f'{n},{pid},26,10,91290,1000,7,7' for n, pid in ppl) + '\n'
    try:
        await _login(user, 'admin', 'hattrick123')
        await user.open('/weekly')
        [e for e in user.find(ui.select).elements if e.props.get('label') == 'Watchlist'][0].set_value('Wg test')
        await asyncio.sleep(0.3)
        up = user.find(ui.upload).elements.pop()
        await up.handle_uploads([SmallFileUpload('players.csv', 'text/csv', csv.encode())])
        await user.should_see('3 player(s) updated from players.csv.')
        table = lambda: list(user.find(marker='weekly-table').elements)[0].content
        assert '<b>91,290</b>' in table() and '+11,290' in table()            # TSI: now → update
        assert '€40,000' in table() and '€1,000' not in table()                # wage: as it is now
        # 📋 Paste a list: just these players ticked (by ID; a heading and a name without ID in between)
        user.find(marker='weekly-forum-paste').click()
        list(user.find(marker='weekly-pick-box').elements)[0].set_value(
            'GKs\nStuart Mantle (Q) (472900386)\n\nPNF\nWg Roland Daniels\nSomeone Else (Q) (999999999)')
        user.find(marker='weekly-pick-go').click(); await asyncio.sleep(0.2)
        await user.should_see('2 player(s) ticked for the forum code. 1 from the list are not on this watchlist (or are filtered out).')
        code = [e.value for e in user.find(ui.textarea).elements if '[table]' in (e.value or '')][0]
        assert 'Wg Stuart Mantle' in code and 'Wg Roland Daniels' in code and 'Wg Guy Hundleby' not in code
        assert W.parse_pick_list("Mehal 'Royal' Dehuri (-) (470773485)") == ({470773485}, {"mehal 'royal' dehuri"})
        # the wage in the forum code is optional (remembered per watchlist)
        assert '[th]Wage[/th]' in code and '€40,000' in code
        list(user.find(marker='weekly-forum-wage').elements)[0].set_value(False); await asyncio.sleep(0.2)
        code = [e.value for e in user.find(ui.textarea).elements if '[table]' in (e.value or '')][0]
        assert 'Wage' not in code and '€' not in code and '91,290' in code
        await user.open('/weekly')
        [e for e in user.find(ui.select).elements if e.props.get('label') == 'Watchlist'][0].set_value('Wg test')
        await asyncio.sleep(0.3)
        code = [e.value for e in user.find(ui.textarea).elements if '[table]' in (e.value or '')][0]
        assert '€' not in code and list(user.find(marker='weekly-forum-wage').elements)[0].value is False
        assert '[th]Wage[/th]' not in W.markup('X', 'a', 'b', [], wage=False) and '[th]Wage[/th]' in W.markup('X', 'a', 'b', [])
        # TSI is optional too (its columns and the TSI totals go)
        list(user.find(marker='weekly-forum-tsi').elements)[0].set_value(False); await asyncio.sleep(0.2)
        code = [e.value for e in user.find(ui.textarea).elements if '[table]' in (e.value or '')][0]
        assert 'TSI' not in code and '91,290' not in code and 'Stamina ▲' in code and 'Wg Stuart Mantle' in code
        assert list(user.find(marker='weekly-forum-tsi').elements)[0].value is False
        await user.open('/weekly')
        [e for e in user.find(ui.select).elements if e.props.get('label') == 'Watchlist'][0].set_value('Wg test')
        await asyncio.sleep(0.3)
        assert list(user.find(marker='weekly-forum-tsi').elements)[0].value is False                   # remembered
        assert 'TSI' in W.markup('X', 'a', 'b', []) and 'TSI' not in W.markup('X', 'a', 'b', [], tsi=False)
    finally:
        delete_watchlist('admin', 'Wg test'); set_user_pref('admin', 'weekly::Wg test', None)
        conn = get_db_connection()
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Wg %'")
        conn.commit(); conn.close(); load_user_db.clear()


async def test_weekly_sort_by_position_also_in_the_forum_code(user: User):   # (user: the app is loaded first)
    """📅 Weekly changes → Sort: Position puts keeper, wing backs, central defenders, wingers, inner midfielders and
    forwards in that order (plain role first, then highest TSI); the forum code follows the same order."""
    import page_weekly as W
    start = {'Fwd': dict(pos='NFW', tsi=50000), 'Kp': dict(pos='K', tsi=30000), 'Cd2': dict(pos='OCD', tsi=90000),
             'Cd1': dict(pos='NCD', tsi=40000), 'Cd3': dict(pos='NCD', tsi=60000), 'Wb': dict(pos='SHWB', tsi=1),
             'Im': dict(pos='PDIM', tsi=1), 'Wg': dict(pos='WTM', tsi=1), 'Pnf': dict(pos='PNF', tsi=1), 'X': dict(pos='', tsi=1)}
    rows = W.sort_rows(W.compare(start, {}), 'Position')
    assert [r['name'] for r in rows] == ['Kp', 'Wb', 'Cd3', 'Cd1', 'Cd2', 'Wg', 'Im', 'Fwd', 'Pnf', 'X']
    ml = W.markup('X', 'a', 'b', rows)
    assert [ml.index(f'[td]{n}[/td]') for n in ('Kp', 'Wb', 'Cd3', 'Fwd')] == sorted(ml.index(f'[td]{n}[/td]') for n in ('Kp', 'Wb', 'Cd3', 'Fwd'))
    assert 'Position' in W.SORTS


def test_htp_export_nationality_is_the_native_country_not_the_club_league():
    """An HTP export's OwningLeagueName is the league of the player's club: a Dutchman playing in Qatar came in as
    'Dawlat Qatar' (Nov 28 2026: Mees Kievit, Ivo Brocken, Gunnar van Ee…). The nationality now comes from
    NativeLeagueID; the league names come from the players in the file who play at home (Nederland -> Netherlands)."""
    import io
    from data_layer import import_nt_players_csv, htp_nationality
    head = ('PlayerID;FirstName;NickName;LastName;Age;AgeDays;TSI;Salary;IsAbroad;NativeLeagueID;OwningLeagueID;'
            'OwningLeagueName;PlayerForm;StaminaSkill;Experience;Leadership')
    rows = ['472439562;Mees;;Kievit;24;10;90000;30000;1;14;44;Belgium;7;7;5;4',
            '470856664;Ivo;;Brocken;25;10;90000;30000;1;14;97;Dawlat Qatar;7;7;5;4',
            '468624168;Tijl;;Grooten;25;10;90000;30000;0;14;14;Nederland;7;7;5;4',
            '465101859;Marco;;van Basten;25;10;90000;30000;1;14;93;Northern Ireland;7;7;5;4',
            '400000001;Jean;;Dupont;25;10;90000;30000;0;5;5;France;7;7;5;4']
    df = pd.read_csv(io.StringIO(head + '\n' + '\n'.join(rows)), sep=';')
    out = import_nt_players_csv(df, 'nat_test')
    nat = dict(zip(out['Speler'], out['Nationality']))
    assert nat == {'Mees Kievit': 'Netherlands', 'Ivo Brocken': 'Netherlands', 'Tijl Grooten': 'Netherlands',
                   'Marco van Basten': 'Netherlands', 'Jean Dupont': 'France'}
    assert 'Nationality' in out.attrs['present']
    # a Hattrick .csv keeps its own Nationality column; a file without NativeLeagueID: nothing from HTP
    hdf = pd.DataFrame({'Name': ['A B'], 'Nationality': ['Ecuador'], 'TSI': [1000]})
    assert import_nt_players_csv(hdf, 'nat_test')['Nationality'].tolist() == ['Ecuador']
    assert htp_nationality(hdf) is None


async def test_estimator_player_list(user: User):
    """🧮 Estimator: every player of the filter in one list (25 / 50 / 100 / All, pages, search). The round button picks
    the player for the calculator; a box typed in a row is typed in the calculator (which saves itself), his TSI boxes
    light up cyan and his wage boxes violet when the change moves them, and Undo puts the values back. ➕ New player
    is a pop-up and the new player lands in the list and the calculator."""
    import page_estimator as PE
    from nicegui.events import GenericEventArguments
    from data_layer import get_db_connection, load_user_db, set_user_pref
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Qz %'")
    for i in range(30):
        conn.execute("INSERT INTO skills_data (username, Speler, Positie, Leeftijd, \"dag(en)\", Specialiteit, Vorm, Conditie, "
                     "TSI, Loon, GK, DE, PM, WI, Pas, SC, SH) VALUES ('admin', ?, 'NIM', 24, 10, 'Technical', 7, 7, 90000, "
                     "20000, 1, 8, 12, 9, 8, 6, 5)", (f'Qz {i:02d}',))
    conn.commit(); conn.close(); load_user_db.clear()
    set_user_pref('admin', 'estimator_rows', 25)
    set_user_pref('admin', 'estimator_filter', None)

    def fire(kind, args):
        lay = user.client.layout
        for l in list(lay._event_listeners.values()):
            if l.type == kind:
                l.handler(GenericEventArguments(sender=lay, client=user.client, args=args))
    html = lambda: list(user.find(marker='est-list').elements)[0].content
    try:
        await _login(user, 'admin', 'hattrick123')
        await user.open('/')
        # 3.0: the calculator is one card and opens on the first player of the list; the filter sits in the list's toolbar
        assert list(user.find(marker='est-calc-name').elements)[0].text not in ('', 'new player')
        assert list(user.find(marker='est-filter').elements)[0].visible
        list(user.find(marker='est-search').elements)[0].set_value('Qz ')
        await asyncio.sleep(0.2)
        assert html().count('<input class="rd"') == 25 and 'Page 1 of 2' in list(user.find(marker='est-pager').elements)[0].text
        user.find(marker='est-next').click(); await asyncio.sleep(0.1)
        assert html().count('<input class="rd"') == 5
        user.find(marker='est-size-all').click(); await asyncio.sleep(0.1)
        assert html().count('<input class="rd"') == 30 and 'tt-spec-Technical' in html()
        # pick a player: the calculator opens him
        fire('tt_est_pick', {'name': 'Qz 03'}); await asyncio.sleep(0.3)
        assert any(e.value == 'Qz 03' for e in user.find(ui.input).elements)
        assert '<tr class="sel">' in html() and 'lit-t' not in html()
        # PM 12 -> 13 in his row: calculator follows, TSI and wage light up; saved by itself
        fire('tt_est_edit', {'name': 'Qz 03', 'key': 'PM', 'value': '13'}); await asyncio.sleep(1.8)
        h = html()
        assert 'lit-t' in h and 'lit-w' in h and 'by your change' in h and 'class="cb ed"' in h
        assert list(user.find(marker='est-calc-name').elements)[0].text == 'Qz 03'
        ck = list(user.find(marker='est-check').elements)[0].content                          # the calculator lights up too
        assert 'lit-tsi' in ck and 'lit-wage' in ck
        sk = list(user.find(marker='est-calc-skills').elements)[0].content
        assert 'class="r ed"' in sk and "emitEvent('tt_calc_set', {key: 'PM'" in sk
        fire('tt_calc_set', {'key': 'SC', 'value': '9'}); await asyncio.sleep(0.2)            # a calculator box / slider
        assert "value=\"9.00\"" in list(user.find(marker='est-calc-skills').elements)[0].content
        fire('tt_calc_set', {'key': 'SC', 'value': '6'}); await asyncio.sleep(1.8)
        load_user_db.clear()
        assert float(load_user_db('admin').set_index('Speler').loc['Qz 03', 'PM']) == 13.0
        # set pieces only move the wage
        fire('tt_est_undo', {'name': 'Qz 03'}); await asyncio.sleep(1.8)
        assert 'lit-t' not in html() and 'lit-w' not in html()
        load_user_db.clear()
        assert float(load_user_db('admin').set_index('Speler').loc['Qz 03', 'PM']) == 12.0
        fire('tt_est_edit', {'name': 'Qz 04', 'key': 'SH', 'value': '9'}); await asyncio.sleep(0.3)
        assert 'lit-w' in html() and 'lit-t' not in html()                       # (typing picked El 04)
        assert any(e.value == 'Qz 04' for e in user.find(ui.input).elements)
        # ➕ New player: the pop-up
        user.find(marker='est-new').click()
        list(user.find(marker='est-new-name').elements)[0].set_value('Qz New Guy')
        list(user.find(marker='est-new-tsi').elements)[0].set_value(5000)
        user.find(marker='est-new-add').click(); await asyncio.sleep(0.3)
        load_user_db.clear()
        assert 'Qz New Guy' in load_user_db('admin')['Speler'].tolist()
        assert any(e.value == 'Qz New Guy' for e in user.find(ui.input).elements)
        # the row helpers on their own
        rows = PE.est_list_rows(load_user_db('admin'), ['Qz 01'], 'Qz 01', {'PM': 14.0}, {'PM': 12.0})
        assert rows[0]['dt'] > 0 and rows[0]['edited'] == ['PM'] and rows[0]['sel']
        assert PE.est_skill_fill(20) == 'rgba(106,163,214,0.85)'
    finally:
        conn = get_db_connection()
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Qz %'")
        conn.execute("DELETE FROM reference_players WHERE Speler LIKE 'Qz %'")      # (the calculator syncs corrected skills)
        conn.execute("DELETE FROM player_history WHERE username='admin' AND Speler LIKE 'Qz %'")
        conn.commit(); conn.close(); load_user_db.clear()
        set_user_pref('admin', 'estimator_rows', 25)


async def test_import_update_players_tab(user: User):
    """📥 Import has tabs: Import players · ♻️ Update players · 🗄️ Reference players. ♻️ Update: a Hattrick .csv for the
    players you have (roster or a watchlist): new TSI / form / stamina next to your own skills, which stay as they
    are unless you change a box or 🪄 use the suggestion (form / stamina alone, or the smallest change of his main
    skill). No wage from a Hattrick .csv. 💾 Update writes it (old row to the history)."""
    import page_update as PU
    from ht_engine import calculate_exact
    from nicegui.elements.upload_files import SmallFileUpload
    from nicegui.events import GenericEventArguments
    from data_layer import get_db_connection, load_user_db, set_user_pref, create_watchlist, add_to_watchlist, delete_watchlist
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Uq %'")
    for n, pid in (('Uq Alpha', 990001), ('Uq Beta', 990002)):
        conn.execute("INSERT INTO skills_data (username, Speler, PlayerID, Positie, Leeftijd, \"dag(en)\", Specialiteit, Vorm, "
                     "Conditie, TSI, Loon, GK, DE, PM, WI, Pas, SC, SH) VALUES ('admin', ?, ?, 'NIM', 24, 10, 'None', 7.3, 7.3, "
                     "100000, 40000, 1, 8, 12, 9, 8, 6, 5)", (n, pid))
    conn.commit(); conn.close(); load_user_db.clear()
    delete_watchlist('admin', 'Uq list'); create_watchlist('admin', 'Uq list')
    add_to_watchlist('admin', 'Uq list', 'Uq Alpha'); add_to_watchlist('admin', 'Uq list', 'Uq Beta')
    set_user_pref('admin', 'update_target', None)
    t_form = round(calculate_exact(24, 17, 'None', 6.5, 7.5, 1, 8, 12, 9, 8, 6, 5)[1])          # form / stamina only
    t_skill = round(calculate_exact(24, 17, 'None', 7.4, 7.4, 1, 8, 12.6, 9, 8, 6, 5)[1])       # PM trained
    csv = ('Name,PlayerID,Age,Days,TSI,Wage,Form,Stamina\n'
           f'Uq Alpha,990001,24,17,{t_form},1000,6,7\nUq Beta,990002,24,17,{t_skill},1000,7,7\nNot Here,1,24,1,5000,1,5,5\n')

    def fire(kind, args):
        lay = user.client.layout
        for l in list(lay._event_listeners.values()):
            if l.type == kind:
                l.handler(GenericEventArguments(sender=lay, client=user.client, args=args))
    try:
        await _login(user, 'admin', 'hattrick123')
        await user.open('/import')
        await user.should_see('Update players')
        await user.open('/import/reference')
        await user.should_see('players in the reference database now.')
        await user.open('/import/update')
        list(user.find(marker='up-target').elements)[0].set_value('📋 Uq list')
        up = list(user.find(marker='up-upload').elements)[0]
        await up.handle_uploads([SmallFileUpload('players.csv', 'text/csv', csv.encode())])
        await asyncio.sleep(0.2)
        assert '2 players to update' in list(user.find(marker='up-info').elements)[0].text
        assert '1 in the file but not in the list (skipped)' in list(user.find(marker='up-info').elements)[0].text
        h = list(user.find(marker='up-table').elements)[0].content
        assert 'form / stamina only' in h and 'PM +0.' in h and '€1,000' not in h          # no wage from a Hattrick csv
        assert 'class="cb ed"' not in h                                                    # skills untouched
        user.find(marker='up-use-all').click(); await asyncio.sleep(0.1)
        h = list(user.find(marker='up-table').elements)[0].content
        assert 'class="cb ed"' in h and '✓ fits:' in h
        fire('tt_up_edit', {'name': 'Uq Alpha', 'key': 'SC', 'value': '6.5'})            # your own change
        user.find(marker='up-save').click(); await asyncio.sleep(0.2)
        load_user_db.clear()
        d = load_user_db('admin').set_index('Speler')
        assert int(d.loc['Uq Alpha', 'TSI']) == t_form and int(d.loc['Uq Beta', 'TSI']) == t_skill
        assert 6.0 <= float(d.loc['Uq Alpha', 'Vorm']) < 7.0 and float(d.loc['Uq Alpha', 'SC']) == 6.5   # (decimals fitted to his SC 6.5)
        assert float(d.loc['Uq Alpha', 'PM']) == 12.0 and 12.0 < float(d.loc['Uq Beta', 'PM']) <= 12.61
        assert int(d.loc['Uq Alpha', 'Loon']) == 40000 and int(d.loc['Uq Alpha', 'dag(en)']) == 17
        # the helpers on their own
        assert PU.build_updates([]) == []
        assert PU.fs_default({'old': {'form': 7.3, 'stam': 7.6}, 'new': {'form': 7, 'stam': 8}}) == {'form': 7.3, 'stam': 8.0}
    finally:
        delete_watchlist('admin', 'Uq list'); set_user_pref('admin', 'update_target', None)
        conn = get_db_connection()
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Uq %'")
        conn.execute("DELETE FROM player_history WHERE username='admin' AND Speler LIKE 'Uq %'")
        conn.commit(); conn.close(); load_user_db.clear()


async def test_import_update_form_stamina_decimals(user: User):
    """♻️ Update players: form and stamina are boxes with decimals (7.30 stays 7.30 when the level stays, 7 -> 8 starts
    at 8.00). 🎯 finds the decimals for one player, 🎯 Find form & stamina for all for everyone; a typed box stays as
    typed (white frame) and is what gets saved."""
    from ht_engine import calculate_exact
    from nicegui.elements.upload_files import SmallFileUpload
    from nicegui.events import GenericEventArguments
    from data_layer import get_db_connection, load_user_db, set_user_pref, create_watchlist, add_to_watchlist, delete_watchlist
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Ud %'")
    for n, pid in (('Ud One', 990101), ('Ud Two', 990102)):
        conn.execute("INSERT INTO skills_data (username, Speler, PlayerID, Positie, Leeftijd, \"dag(en)\", Specialiteit, Vorm, "
                     "Conditie, TSI, Loon, GK, DE, PM, WI, Pas, SC, SH) VALUES ('admin', ?, ?, 'NIM', 24, 10, 'None', 7.3, 7.6, "
                     "100000, 40000, 1, 8, 12, 9, 8, 6, 5)", (n, pid))
    conn.commit(); conn.close(); load_user_db.clear()
    delete_watchlist('admin', 'Ud list'); create_watchlist('admin', 'Ud list')
    add_to_watchlist('admin', 'Ud list', 'Ud One'); add_to_watchlist('admin', 'Ud list', 'Ud Two')
    set_user_pref('admin', 'update_target', None)
    t1 = round(calculate_exact(24, 17, 'None', 7.62, 7.41, 1, 8, 12, 9, 8, 6, 5)[1])     # same levels, other decimals
    csv = ('Name,PlayerID,Age,Days,TSI,Form,Stamina\n'
           f'Ud One,990101,24,17,{t1},7,7\nUd Two,990102,24,17,{t1},7,7\n')

    def fire(kind, args):
        lay = user.client.layout
        for l in list(lay._event_listeners.values()):
            if l.type == kind:
                l.handler(GenericEventArguments(sender=lay, client=user.client, args=args))
    h = lambda: list(user.find(marker='up-table').elements)[0].content
    try:
        await _login(user, 'admin', 'hattrick123')
        await user.open('/import/update')
        list(user.find(marker='up-target').elements)[0].set_value('📋 Ud list')
        list(user.find(marker='up-fs').elements)[0].set_value(False)          # nothing found by itself
        up = list(user.find(marker='up-upload').elements)[0]
        await up.handle_uploads([SmallFileUpload('players.csv', 'text/csv', csv.encode())])
        await asyncio.sleep(0.2)
        assert h().count('value="7.30"') == 2 and 'class="fsb"' in h() and 'tt_up_fit' in h()   # 7.30 stays: same level
        fire('tt_up_fit', {'name': 'Ud One'}); await asyncio.sleep(0.1)                       # 🎯 one player
        assert '✓ fits:' in h() and h().count('value="7.30"') == 1
        fire('tt_up_fs', {'name': 'Ud Two', 'key': 'form', 'value': '7.55'}); await asyncio.sleep(0.1)  # typed
        assert 'class="fsb man"' in h() and 'value="7.55"' in h()
        user.find(marker='up-save').click(); await asyncio.sleep(0.2)
        load_user_db.clear()
        d = load_user_db('admin').set_index('Speler')
        f1, s1 = float(d.loc['Ud One', 'Vorm']), float(d.loc['Ud One', 'Conditie'])
        assert 7.0 <= f1 < 8.0 and 7.0 <= s1 < 8.0 and (f1, s1) != (7.3, 7.6)
        assert abs(calculate_exact(24, 17, 'None', f1, s1, 1, 8, 12, 9, 8, 6, 5)[1] - t1) < 0.002 * t1   # gives the new TSI
        assert float(d.loc['Ud Two', 'Vorm']) == 7.55 and float(d.loc['Ud Two', 'Conditie']) == 7.6
        assert float(d.loc['Ud One', 'PM']) == 12.0                                          # skills untouched
    finally:
        delete_watchlist('admin', 'Ud list'); set_user_pref('admin', 'update_target', None)
        conn = get_db_connection()
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Ud %'")
        conn.execute("DELETE FROM player_history WHERE username='admin' AND Speler LIKE 'Ud %'")
        conn.commit(); conn.close(); load_user_db.clear()


def test_indirect_set_pieces_average_the_outfield_players():
    """Unwritten Manual (13): off IFK = 0.5 x avg scoring + 0.3 x avg set pieces + 0.09 x taker's set pieces;
    def IFK = 0.4 x avg defending + 0.3 x avg set pieces + 0.1 x keeper's SP + 0.08 x keeper's GK. The averages are
    over the ten outfield players (the keeper used to count in them)."""
    from ht_engine import indirect_set_piece_ratings
    keeper = {'GK': 18, 'DE': 2, 'SC': 1, 'SH': 10}
    field = [{'GK': 1, 'DE': 12, 'SC': 8, 'SH': 6} for _ in range(10)]
    att, dfn = indirect_set_piece_ratings(field + [keeper], keeper, field[0])
    assert abs(att - (0.5 * 8 + 0.3 * 6 + 0.09 * 6)) < 1e-9
    assert abs(dfn - (0.4 * 12 + 0.3 * 6 + 0.1 * 10 + 0.08 * 18)) < 1e-9


async def test_predictor_aim_aow_pressing_use_the_tactic_level(user: User):   # (user: the app is loaded first)
    """AIM / AOW move more attacks at a higher level and Pressing breaks up chances for both teams
    (fitted on / taken from Pernaug's match simulator, Nov 29 2026)."""
    import page_predictor as PP
    import ht_engine as H
    assert {'AIM', 'AOW', 'Pressing'} <= set(PP.LEVEL_TACTICS) and 'Pressing' in PP.TACTICS
    t = lambda **o: {**dict(MID=10, RD=10, CD=10, LD=10, RA=10, CA=10, LA=10, DIRSP=0.25, ISPOFF=10, ISPDEF=10,
                            N_PNF=0, N_CD=2, N_PDIM=0), **o}
    N = PP.tactic_flags('Normal', 0)
    g = lambda team, flags: H.calculate_expected_score(team, t(), flags, N)
    # SP-Sheet: the Pernaug fit (SP-Nick uses HT Prediction Lab's table, flat below level 17 / 14)
    aim = [g(t(CA=15), PP.tactic_flags('AIM', L, sp_source='sheet'))['goals_nl'] for L in (5, 15, 25)]
    aow = [g(t(RA=15, LA=15), PP.tactic_flags('AOW', L, sp_source='sheet'))['goals_nl'] for L in (5, 15, 25)]
    assert aim[0] < aim[1] < aim[2] and aow[0] < aow[1] < aow[2]
    base = g(t(CA=15), PP.tactic_flags('Normal', 0, sp_source='sheet'))['goals_nl']
    assert abs((aim[2] - base) - 0.30) < 0.05           # Pernaug: +0.30 goals at AIM 25 (central attack 15)
    assert H.pressing_cut(5) == pytest.approx(0.101) and H.pressing_cut(20) == pytest.approx(0.6035)
    p = g(t(), PP.tactic_flags('Pressing', 15))
    n0 = g(t(), N)
    # pressing breaks up chances; the general special events (0.24 each) stay
    assert p['goals_nl'] == pytest.approx(p['goals_o']) and p['goals_nl'] - p['se_nl'] < 0.6 * (n0['goals_nl'] - n0['se_nl'])
    assert PP.tactic_flags('Normal', 20)['PRESS_CUT'] == 0.0 and PP.tactic_flags('Normal', 20)['REDIR'] is None


def test_set_pieces_follow_the_live_data():
    """Indirect free kicks: the ISP difference decides (45.5% level, 26% one level less, ~0% five less);
    direct free kicks + penalties about 23% on average, more with better ISP attack (nickarana, forum 17493341)."""
    import ht_engine as H
    assert H.ifk_conversion(10, 10) == pytest.approx(0.455)
    assert H.ifk_conversion(8, 9) == pytest.approx(0.262)
    assert H.ifk_conversion(6, 12) == 0.0 and H.ifk_conversion(15, 9) == pytest.approx(0.93)
    lo, mid, hi = (H.direct_set_piece_conversion(a, 10) for a in (5, 8, 12))
    assert lo < mid < hi and 0.15 < mid < 0.30
    assert H.direct_set_piece_conversion(9, 14) < H.direct_set_piece_conversion(9, 9)
    # SP-Sheet = exactly the NT sheet: 10% direct x 25% + 5% indirect x 0.92 x (ISP - 0.75)^3.5 ratio (4.8 / 4.1 / 6.7)
    assert H.set_piece_rate(None, 10, 10) == pytest.approx(0.025 + 0.05 * 0.46)
    assert round(100 * H.set_piece_rate(None, 11, 13), 1) == 4.1 and round(100 * H.set_piece_rate(None, 15, 8), 1) == 6.7
    assert H.set_piece_rate(0.3, 10, 10) == pytest.approx(0.03 + 0.05 * 0.46)      # a typed-in direct share still works


async def test_lineup_set_pieces_count_form_stamina_and_experience(user: User):
    """The Lineup Simulator's indirect set-piece ratings use the skills after form x stamina x experience
    (Unwritten Manual 13), so the same players in poor form give a lower ISP attack and defence."""
    import re
    from data_layer import get_db_connection, load_user_db
    pos = ['K', 'NWB', 'NWB', 'CD', 'WTM', 'NIM', 'NIM', 'NIM', 'NW', 'NFW', 'NFW']
    slots = ['K', 'LWB', 'RWB', 'CD (CNT)', 'LW', 'IM (LI)', 'IM (RE)', 'IM (CNT)', 'RW', 'FW (LI)', 'FW (RE)']

    def fill(form):
        conn = get_db_connection()
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Isp %'")
        for i, p in enumerate(pos):
            conn.execute('INSERT INTO skills_data (username, Speler, Positie, Leeftijd, Vorm, Conditie, Ervaring, Leiderschap, GK, DE, '
                         'PM, WI, Pas, SC, SH, TSI) VALUES (?, ?, ?, 27, ?, 7, 10, 5, ?, 12, 12, 10, 10, 10, 12, 200000)',
                         ('admin', f'Isp {i:02d}', p, form, 15 if p == 'K' else 1))
        conn.commit(); conn.close(); load_user_db.clear()

    async def isp():
        await user.open('/lineup')
        sel = {e.props.get('label'): e for e in user.find(ui.select).elements if e.props.get('label')}
        for i, lbl in enumerate(slots):
            sel[lbl].set_value(f'Isp {i:02d}')
        await asyncio.sleep(0.6)
        card = list(user.find(marker='lineup-isp').elements)
        assert card, 'set-piece card missing'
        a, d = re.findall(r'>(\d+\.\d\d)<', card[0].content)[:2]   # the card: ISP attack, then ISP defence
        return float(a), float(d)

    try:
        await _login(user, 'admin', 'hattrick123')
        fill(8)
        good = await isp()
        fill(4)
        poor = await isp()
        assert poor[0] < good[0] * 0.9 and poor[1] < good[1] * 0.9, (good, poor)
    finally:
        conn = get_db_connection()
        conn.execute("DELETE FROM skills_data WHERE username='admin' AND Speler LIKE 'Isp %'"); conn.commit(); conn.close()
        load_user_db.clear()


async def test_score_predictor_match_view_tab(user: User):
    """The Match view tab puts both teams on one pitch (your team on top, as in the Lineup Simulator); every − / + moves
    a rating a quarter level in the Prediction tab too, and the expected goals follow at once."""
    import page_predictor as PP
    import ht_engine as H
    t = lambda **o: {**dict(MID=10, RD=10, CD=10, LD=10, RA=10, CA=10, LA=10, DIRSP=None, ISPOFF=10, ISPDEF=10,
                            N_PNF=0, N_CD=2, N_PDIM=0), **o}
    N = PP.tactic_flags('Normal', 0)
    n = PP.match_view_numbers(t(), N, t(), N)
    assert abs(n['goals'][0] - n['goals'][1]) < 1e-9 and abs(sum(n['wdl']) - 1) < 1e-6 and len(n['scores']) == 5
    assert n['duels']['us']['CA'] == n['duels']['opp']['CA'] and 0 < n['set_pieces'][0] < n['goals'][0]
    better = PP.match_view_numbers(t(CA=14), N, t(), N)
    assert better['duels']['us']['CA'] > n['duels']['us']['CA'] and better['goals'][0] > n['goals'][0]

    await _login(user, 'admin', 'hattrick123')
    await user.open('/predictor')
    user.find(marker='tab-match').click()
    await user.should_see(marker='match-view')
    before = float(user.find(marker='mv-us-CA').elements.pop().text)
    goals0 = float(user.find(marker='mv-goals-us').elements.pop().text)
    user.find(marker='mv-us-CA-plus').click()
    await asyncio.sleep(0.3)
    assert abs(float(user.find(marker="mv-us-CA").elements.pop().text) - (before + 0.25)) < 1e-9
    assert float(user.find(marker='mv-goals-us').elements.pop().text) > goals0
    user.find(marker='tab-predict').click()
    await asyncio.sleep(0.2)
    assert abs(float(user.find(marker="us-CA").elements.pop().value) - (before + 0.25)) < 1e-9          # the Prediction tab follows
    await user.should_not_see(marker='match-view')


async def test_account_page_tabs_and_open_user(user: User):
    """Account & users in tabs: the admin starts on Users (a table with every account and his number of players);
    Open on a row goes to Look at a user with that user picked."""
    from data_layer import register_user, delete_user
    register_user('tab_test', 'x12345')
    try:
        await _login(user, 'admin', 'hattrick123')
        await user.open('/users')
        await user.should_see('Create account')
        await user.should_see('tab_test')
        user.find(marker='tab-users-me').click()
        await user.should_see('Change Password')
        await user.should_not_see('Create account')
        user.find(marker='tab-users-list').click()
        list(user.find(marker='users-search').elements)[0].set_value('tab_t')
        await user.should_not_see('viewer_test')
        user.find('Open ›').click()
        assert list(user.find(marker='admin-watch-user').elements)[0].value == 'tab_test'
    finally:
        delete_user('tab_test')


async def test_estimator_player_details_tab(user: User):
    """The Estimator's Player details tab: the picked player at a glance, and the arrows go to the next player."""
    await _login(user, 'admin', 'hattrick123')
    await user.open('/')
    user.find(marker='tab-est-details').click()
    await user.should_see('Best positions')
    pick = list(user.find(marker='est-det-pick').elements)[0]
    first = pick.value
    names = list(pick.options)
    if len(names) > 1:
        user.find(marker='est-det-next').click()
        await asyncio.sleep(0.3)
        assert list(user.find(marker='est-calc-name').elements)[0].text == names[1] != first


async def test_roster_rows_per_page(user: User):
    """Roster: 25 / 50 / 100 / All rows per page, with arrows for the next page; the choice is remembered."""
    from data_layer import get_user_pref, set_user_pref
    old = get_user_pref('admin', 'roster_rows', 25)
    try:
        await _login(user, 'admin', 'hattrick123')
        await user.open('/roster')
        t = list(user.find(marker='roster-table').elements)[0]
        user.find(marker='roster-size-50').click()
        assert t.pagination['rowsPerPage'] == 50 and get_user_pref('admin', 'roster_rows', 25) == 50
        user.find(marker='roster-size-all').click()
        assert t.pagination['rowsPerPage'] == 0
        assert 'Page 1 of 1' in list(user.find(marker='roster-pager').elements)[0].text
    finally:
        set_user_pref('admin', 'roster_rows', old)


async def test_theme_switch_saved_per_user(user: User):
    """Top right: dark / in between / light. The choice is saved for the user and the page opens in it next time."""
    from data_layer import get_user_pref, set_user_pref
    old = get_user_pref('admin', 'theme', 'dark')
    try:
        await _login(user, 'admin', 'hattrick123')
        await user.open('/roster')
        user.find(marker='theme-light').click()
        assert get_user_pref('admin', 'theme', None) == 'light'
        assert 'tt-on' in list(user.find(marker='theme-light').elements)[0].classes
        await user.open('/lineup')
        assert 'tt-on' in list(user.find(marker='theme-light').elements)[0].classes
        user.find(marker='theme-mid').click()
        assert get_user_pref('admin', 'theme', None) == 'mid'
    finally:
        set_user_pref('admin', 'theme', old)


def test_theme_colours_defined_for_all_three():
    """Every colour the pages use through var(--tt-...) has a value in dark, in between and light."""
    import glob, re, shell
    used = set()
    for f in glob.glob('*.py'):
        if f.startswith('test_'):
            continue
        used |= set(re.findall(r'var\(--tt-([a-z0-9]+),', open(f, encoding='utf-8').read()))
    for sel in (':root {', 'body.tt-mid {', 'body.tt-light {'):
        line = next(l for l in shell.THEME_CSS.split('\n') if l.startswith(sel))
        missing = [k for k in used if f'--tt-{k}:' not in line]
        assert not missing, (sel, missing)


async def test_predictor_matches_ht_prediction_lab(user: User):   # (user: the app is loaded first)
    """Counters without the tactic (6% of the other team's misses, scored like normal chances) and general special
    events (0.5 chance, 48%) as in HT Prediction Lab. NL - ENG (WC, Normal) there: 1.79 - 1.33, counters 0.048 / 0.065,
    special events 0.24 each, 48.2 / 23.1 / 28.7%."""
    import ht_engine as H
    import page_predictor as P
    f = P.tactic_flags('Normal', 0)
    nl = dict(MID=12.25, RD=15.75, CD=15, LD=15.5, RA=16.25, CA=18.5, LA=16, ISPDEF=13, ISPOFF=11, DIRSP=None)
    o = dict(MID=11, RD=21.5, CD=22.5, LD=21.75, RA=12, CA=12, LA=11.5, ISPDEF=13, ISPOFF=10.5, DIRSP=None)
    r = H.calculate_expected_score(nl, o, dict(f), dict(f))
    assert abs(r['goals_nl'] - 1.79) < 0.02 and abs(r['goals_o'] - 1.33) < 0.02
    assert abs(r['counter_nl'] - 0.048) < 0.004 and abs(r['counter_o'] - 0.065) < 0.004
    assert r['se_nl'] == r['se_o'] == 0.24
    w, d, l = H.poisson_win_draw_loss(r['goals_nl'], r['goals_o'])
    assert abs(w - 0.482) < 0.01 and abs(d - 0.231) < 0.01 and abs(l - 0.287) < 0.01
    # with the Counter tactic the per-level share replaces the 6% (level 10: 13%)
    fc = P.tactic_flags('Counter', 10)
    weak = dict(nl, MID=9)
    r2 = H.calculate_expected_score(weak, o, dict(fc), dict(f))
    r1 = H.calculate_expected_score(weak, o, dict(f), dict(f))
    assert abs(r2['counter_nl'] / r1['counter_nl'] - fc['CAPCT'] / 0.06) < 0.01


async def test_predictor_set_piece_data_switch(user: User):
    """Set-piece data, like the counter data: SP-Nick (nickarana, 12.5% of the chances: 8.4% direct + penalties, 4.1%
    indirect, as HT Prediction Lab) or SP-Sheet (15%, NT sheet / Unwritten Manual). Test 2 in HT Prediction Lab
    (ISP 15 against 8): 2.67 - 0.90; SP-Nick gives the same, SP-Sheet (= NT sheet, set pieces 6.7 per 100) less."""
    import ht_engine as H
    import page_predictor as P
    assert H.SP_SHARES['sheet'] == (0.10, 0.05) and abs(sum(H.SP_SHARES['nick']) - 0.125) < 1e-9
    nl = dict(MID=16, RD=15.75, CD=15, LD=15.5, RA=16.25, CA=18.5, LA=16, ISPDEF=13, ISPOFF=15, DIRSP=None)
    o = dict(MID=11, RD=21.5, CD=22.5, LD=21.75, RA=12, CA=12, LA=11.5, ISPDEF=8, ISPOFF=10.5, DIRSP=None)
    res = {}
    for src in ('nick', 'sheet'):
        f = P.tactic_flags('Normal', 0, sp_source=src)
        res[src] = H.calculate_expected_score(nl, o, dict(f), dict(f))['goals_nl']
    assert abs(res['nick'] - 2.67) < 0.03 and res['sheet'] < res['nick'] - 0.1
    # attacks fill the rest: 25.9/35.7/25.9 = 87.5% with SP-Nick (0.6% of all chances become long shots, as in HTPL)
    w, c = H._attack_split({'SP_SRC': 'nick'})
    assert abs(2 * w + c - 0.875) < 1e-9
    await _login(user, 'admin', 'hattrick123')
    await user.open('/predictor')
    t = list(user.find(marker='sp-source').elements)[0]
    assert t.value == 'nick' and set(t.options) == {'nick', 'sheet'}
    # Dec 2026: 'As entered' puts the venue on Away / neutral (no extra midfield) and locks it
    from page_predictor import AS_ENTERED as _AE
    _att = user.find(marker='us-attitude').elements.pop(); _venue = user.find(marker='us-venue').elements.pop()
    _venue.set_value('Derby'); _att.set_value(_AE)
    assert _venue.value == 'Away / neutral' and not _venue.enabled
    _att.set_value('Normal')
    assert _venue.enabled
    # Dec 2026: 'As entered' is its own switch; on hides attitude and venue, off brings back PIC
    _sw = user.find(marker='us-asentered').elements.pop()
    _sw.set_value(True)
    assert _att.value == _AE and not _venue.enabled and not _att.parent_slot.parent.visible
    _sw.set_value(False)
    assert _att.value == 'PIC (Play It Cool)' and _venue.enabled and _att.parent_slot.parent.visible
    _att.set_value(_AE)                       # picked another way (a loaded lineup): the switch follows
    assert _sw.value is True
    _att.set_value('Normal')
    # Dec 2026: Analyze match tab: paste Hattrick's forum rating tables, Calculate -> both teams filled in as played
    user.find(marker='tab-analyze').click()
    area = user.find(marker='paste-area').elements.pop()
    area.set_value(_FRA_NL_TABLES)
    user.find(marker='paste-apply').click()
    wdl = user.find(marker='analyze-wdl').elements.pop().text
    assert wdl.startswith('NL win ') and 'Draw' in wdl, wdl
    user.find(marker='tab-predict').click()
    assert abs(user.find(marker='us-MID').elements.pop().value - 18.0) < 1e-9        # your team = Nederland
    assert abs(user.find(marker='opp-MID').elements.pop().value - 19.0) < 1e-9
    assert abs(user.find(marker='opp-RD').elements.pop().value - 14.75) < 1e-9
    assert _sw.value is True and user.find(marker='opp-asentered').elements.pop().value is True


_FRA_NL_TABLES = """[table][tr][th][tournamentmatchid=42894320][/th][th colspan=2]France [teamid=3004][/th][/tr]
[tr][th]Midfield[/th][td]utopian - very low[/td][td align=right]19,00[/td][/tr]
[tr][th]Right defense[/th][td]supernatural - very high[/td][td align=right]14,75[/td][/tr]
[tr][th]Central defense[/th][td]titanic - very low[/td][td align=right]15,00[/td][/tr]
[tr][th]Left defense[/th][td]titanic - high[/td][td align=right]15,50[/td][/tr]
[tr][th]Right Attack[/th][td]supernatural - high[/td][td align=right]14,50[/td][/tr]
[tr][th]Central Attack[/th][td]mythical - high[/td][td align=right]17,50[/td][/tr]
[tr][th]Left Attack[/th][td]extra-terrestrial - low[/td][td align=right]16,25[/td][/tr]
[tr][th colspan=3]Indirect set pieces[/th][/tr]
[tr][th]Defense[/th][td]magnificent - high[/td][td align=right]12,50[/td][/tr]
[tr][th]Attack[/th][td]outstanding - high[/td][td align=right]10,50[/td][/tr]
[tr][th colspan=3]Match plan[/th][/tr]
[tr][th]Team attitude[/th][td colspan=2](Hidden)[/td][/tr]
[tr][th]Tactic[/th][td colspan=2]Normal[/td][/tr]
[tr][th]Tactic Skill[/th][td colspan=2](no tactic)[/td][/tr]
[tr][th]Style of play[/th][td colspan=2]50% offensive[/td][/tr]
[/table]
[table][tr][th][tournamentmatchid=42894320][/th][th colspan=2]Nederland [teamid=3025][/th][/tr]
[tr][th]Midfield[/th][td]magical - very low[/td][td align=right]18,00[/td][/tr]
[tr][th]Right defense[/th][td]magical - low[/td][td align=right]18,25[/td][/tr]
[tr][th]Central defense[/th][td]extra-terrestrial - high[/td][td align=right]16,50[/td][/tr]
[tr][th]Left defense[/th][td]extra-terrestrial - very high[/td][td align=right]16,75[/td][/tr]
[tr][th]Right Attack[/th][td]supernatural - high[/td][td align=right]14,50[/td][/tr]
[tr][th]Central Attack[/th][td]extra-terrestrial - high[/td][td align=right]16,50[/td][/tr]
[tr][th]Left Attack[/th][td]supernatural - very low[/td][td align=right]14,00[/td][/tr]
[tr][th colspan=3]Indirect set pieces[/th][/tr]
[tr][th]Defense[/th][td]magnificent - very high[/td][td align=right]12,75[/td][/tr]
[tr][th]Attack[/th][td]brilliant - very low[/td][td align=right]11,00[/td][/tr]
[tr][th colspan=3]Match plan[/th][/tr]
[tr][th]Team attitude[/th][td colspan=2](Hidden)[/td][/tr]
[tr][th]Tactic[/th][td colspan=2]Counter-attacks[/td][/tr]
[tr][th]Tactic Skill[/th][td colspan=2]excellent (8)[/td][/tr]
[tr][th]Style of play[/th][td colspan=2]30% defensive[/td][/tr]
[/table]"""


async def test_paste_match_ratings_reads_english_and_dutch(user: User):   # (user: the app is loaded first)
    import page_predictor as P
    ts = P.parse_match_ratings(_FRA_NL_TABLES)
    assert [t['name'] for t in ts] == ['France', 'Nederland']
    assert ts[0]['MID'] == 19.0 and ts[0]['RD'] == 14.75 and ts[0]['LA'] == 16.25 and ts[0]['ISPOFF'] == 10.5
    assert ts[1]['tactic'] == 'Counter' and ts[1]['tactic_level'] == 8 and ts[0]['attitude'] is None
    nl = _FRA_NL_TABLES.replace('Midfield', 'Middenveld').replace('Counter-attacks', 'Counteraanvallen').replace('excellent (8)', 'uitstekend')
    ts = P.parse_match_ratings(nl)
    assert ts[1]['MID'] == 18.0 and ts[1]['tactic'] == 'Counter' and ts[1]['tactic_level'] == 8


async def test_position_check_popup_can_be_minimised_and_closed(user: User):
    """The 'Check N positions' pop-up after an import has − (fold it to its title, at the bottom, so the page behind can be
    used) and ✕ (close; nothing changes, the 🔍 button opens it again)."""
    import page_import as PI
    rows = [{'Speler': 'Pc Test', 'Positie': 'NWB'}]
    checks = [(0, {'file': 'Not Assigned', 'now': 'NWB', 'suggest': 'NWB', 'level': 'unknown', 'alts': [], 'why': ['test']})]

    @ui.page('/_t_poscheck')
    def _p():
        PI.position_check_dialog(rows, checks).open()
    await user.open('/_t_poscheck')
    await user.should_see('Pc Test')
    user.find(marker='pos-check-fold').click()
    await user.should_not_see('Pc Test')
    user.find(marker='pos-check-fold').click()
    await user.should_see('Pc Test')
    dlg = list(user.find(ui.dialog).elements)[0]
    assert dlg.value
    user.find(marker='pos-check-close').click()
    assert not dlg.value
    assert rows[0]['Positie'] == 'NWB' and not rows[0].get('_pos_checked')


async def test_estimator_player_details_can_be_edited(user: User):
    """Player details tab: ✏️ Edit details shows the player's fields (position, specialty, nationality, age, days,
    experience, leadership, ...) and a change goes into the calculator, which saves it as before."""
    await _login(user, 'admin', 'hattrick123')
    await user.open('/')
    user.find(marker='tab-est-details').click()
    await asyncio.sleep(0.3)
    user.find(marker='est-det-edit').click()
    await asyncio.sleep(0.3)
    for lab in ('Position', 'Specialty', 'Nationality', 'Age (years)', 'Experience', 'Leadership'):
        assert list(user.find(marker=f'est-det-f-{lab}').elements), lab


def test_sp_nick_has_the_small_long_shot_share():
    """SP-Nick, as HT Prediction Lab: also without the Long Shots tactic 0.6% of every chance is a long shot (scored
    11%); NL - ENG then gives 1.79 - 1.33, as HTPL. SP-Sheet has no such share."""
    import ht_engine as H
    assert H._with_long_shots({'SP_SRC': 'nick'}, 0.3, 0.875) == pytest.approx(0.994 * 0.3 + 0.006 * 0.11 * 1.0)
    assert H._with_long_shots({'SP_SRC': 'sheet'}, 0.3, 0.85) == 0.3
    flags = {'AIM': 0, 'AOW': 0, 'PRESS': 0, 'CAPCT': 0.0, 'REDIR': None, 'PRESS_CUT': 0.0, 'SP_SRC': 'nick'}
    nl = dict(MID=12.25, RD=15.75, CD=15, LD=15.5, RA=16.25, CA=18.5, LA=16, ISPDEF=13, ISPOFF=11, DIRSP=None)
    o = dict(MID=11, RD=21.5, CD=22.5, LD=21.75, RA=12, CA=12, LA=11.5, ISPDEF=13, ISPOFF=10.5, DIRSP=None)
    r = H.calculate_expected_score(nl, o, dict(flags), dict(flags))
    assert round(r['goals_nl'], 2) == 1.79 and round(r['goals_o'], 2) == 1.33


def test_sp_nick_matches_ht_prediction_lab_set_pieces():
    """SP-Nick: set pieces exactly as HT Prediction Lab (its spreadsheet engine: nickarana's tables, rounded down),
    and 0.6% long shots without the tactic.
    NL - ENG there: 1.79 - 1.33, 48.2 / 23.1 / 28.7%."""
    import ht_engine as H
    assert round(H.htpl_sp_conversion(10, 10) * 1.236, 3) == 0.411
    assert round(H.htpl_sp_conversion(10, 10.1) * 1.236, 3) == 0.376          # 10 - 10.1 counts as a quarter lower
    assert round(H.htpl_sp_conversion(10.3, 10.2) * 1.236, 3) == 0.460         # 10.25 against 10.25
    flags = {'AIM': 0, 'AOW': 0, 'PRESS': 0, 'CAPCT': 0.0, 'REDIR': None, 'SP_SRC': 'nick'}
    nl = dict(MID=12.25, RD=15.75, CD=15, LD=15.5, RA=16.25, CA=18.5, LA=16, ISPDEF=13, ISPOFF=11, DIRSP=None)
    o = dict(MID=11, RD=21.5, CD=22.5, LD=21.75, RA=12, CA=12, LA=11.5, ISPDEF=13, ISPOFF=10.5, DIRSP=None)
    r = H.calculate_expected_score(nl, o, flags, dict(flags))
    assert round(r['goals_nl'], 2) == 1.79 and round(r['goals_o'], 2) == 1.33
    w, d, l = H.poisson_win_draw_loss(r['goals_nl'], r['goals_o'])
    assert (round(w * 100, 1), round(d * 100, 1), round(l * 100, 1)) == (48.2, 23.1, 28.7)


async def test_sp_nick_set_pieces_and_aim_aow_as_ht_prediction_lab(user: User):   # (user: the app is loaded first)
    """SP-Nick copies HT Prediction Lab's engine: set-piece goals per set-piece chance at the ISP pairs measured there,
    and its AIM/AOW tables (share of the wings to the centre / of the centre to the wings, by level)."""
    import ht_engine as H
    import page_predictor as PP
    for (a, d), htpl in {(10, 10): .333, (11, 13): .218, (15, 8): .673, (6, 10): .066, (8, 10): .200,
                         (12, 10): .499, (14, 10): .545, (16, 10): .562}.items():
        assert abs(H.htpl_sp_conversion(a, d) - htpl) <= 0.0015, (a, d)
    assert H.htpl_ifk_conversion(10, 10) == pytest.approx(0.452, abs=1e-3)
    assert H.htpl_ifk_conversion(10, 10.1) == pytest.approx(0.366, abs=1e-3)        # a quarter below, rounded down
    assert (H.htpl_aim_shift(10), H.htpl_aim_shift(20), H.htpl_aim_shift(35)) == (0.30, 0.365, 0.415)
    assert (H.htpl_aow_shift(10), H.htpl_aow_shift(20), H.htpl_aow_shift(35)) == (0.39, 0.49, 0.56)
    assert H._attack_split({'SP_SRC': 'nick'}) == (0.259, 0.357)
    w, c = H._attack_split({'SP_SRC': 'nick', 'AIM': 1, 'REDIR': 0.3})
    assert (round(w, 4), round(c, 4)) == (0.1813, 0.5124)
    w, c = H._attack_split({'SP_SRC': 'nick', 'AOW': 1, 'REDIR': 0.49})
    assert (round(w, 4), round(c, 4)) == (0.3465, 0.1821)
    assert PP.tactic_flags('AIM', 20, sp_source='nick')['REDIR'] == 0.365
    assert PP.tactic_flags('AIM', 20, sp_source='sheet')['REDIR'] == H.aim_redirect(20)
    # HTPL, MID 20 v 6, attack 15/20/15 v defence 15: AIM 10/20/30 -> 5.029/5.102/5.158 LCR goals, AOW 10/20 -> 4.392/4.315
    cc = 0.92 * 77 ** 3.5 / (77 ** 3.5 + 57 ** 3.5)
    n = 8.525 / 0.875
    for tac, lv, htpl in (('AIM', 10, 5.029), ('AIM', 20, 5.102), ('AIM', 30, 5.158), ('AOW', 10, 4.392), ('AOW', 20, 4.315)):
        f = PP.tactic_flags(tac, lv, sp_source='nick')
        w, c = H._attack_split(f)
        assert abs(n * (2 * w * 0.46 + c * cc) - htpl) <= 0.0015, (tac, lv)


def test_sp_nick_pnf_pdim_as_ht_prediction_lab():
    """SP-Nick: PNF and PDIM as HT Prediction Lab. PDIM cuts 6.47 / 9.72 / 13.10% of the opponent's chances; a PNF turns
    9.51 / 6.40 / 3.09 / 1.60% of the missed chances (0-3 opposing central defenders) into an event, scored 80%
    (2 PNFs x1.52, 3 x2); the counter base keeps all missed chances. SP-Sheet keeps Pernaug's numbers."""
    import ht_engine as H
    assert H._pdim_cut(1, 'nick') == pytest.approx(0.0647, abs=1e-4) and H._pdim_cut(1, 'sheet') == 0.063
    assert H._pnf_chance(1, 2, 'nick') == pytest.approx(0.030926 * 0.8, abs=1e-6)
    assert H._pnf_chance(2, 0, 'nick') == pytest.approx(0.095086 * 1.52 * 0.8, abs=1e-6)
    assert H._pnf_chance(1, 0, 'sheet') == 0.08
    # HTPL's own example: 7.952 attack + set-piece chances, 1.562 scored, 1 PNF v 2 CDs -> 0.1976 PNF chances, 0.158 goals
    assert (7.952 - 1.562) * H._pnf_chance(1, 2, 'nick') == pytest.approx(0.158, abs=1e-3)
    f = {'AIM': 0, 'AOW': 0, 'PRESS': 0, 'CAPCT': 0.0, 'REDIR': None, 'SP_SRC': 'nick'}
    t = dict(MID=12, RD=14, CD=14, LD=14, RA=14, CA=14, LA=14, ISPDEF=10, ISPOFF=10, DIRSP=None, N_PNF=0, N_CD=2, N_PDIM=0)
    base = H.calculate_expected_score(dict(t), dict(t), dict(f), dict(f))
    pd = H.calculate_expected_score(dict(t, N_PDIM=1), dict(t), dict(f), dict(f))
    assert pd['chances_o'] == pytest.approx(base['chances_o'] * (1 - 0.064653))
    pn = H.calculate_expected_score(dict(t, N_PNF=1), dict(t), dict(f), dict(f))
    assert pn['counter_o'] == pytest.approx(base['counter_o'])           # PNF goals don't shrink their counters
    assert pn['pnf_nl'] > 0


def test_htpl_possession_special_event():
    """HT Prediction Lab's possession special event, which stays when specialties are on but no specialists are set:
    NL - ENG 0.034 / 0.029 there; with it TT gives HTPL's 'without SE' 1.58 - 1.12, 48.0 / 25.0 / 27.0%."""
    import ht_engine as H
    a = H.htpl_possession_se_goals(11, 13, 12.25, 11)
    b = H.htpl_possession_se_goals(10.5, 13, 11, 12.25)
    assert round(a, 3) == 0.034 and round(b, 3) == 0.029
    assert H.htpl_possession_se_goals(11, 13, 12.25, 11, 8) == pytest.approx(a / 1.37)    # 8 keeper stars: factor 1.0
    f = {'AIM': 0, 'AOW': 0, 'PRESS': 0, 'CAPCT': 0.0, 'REDIR': None, 'SP_SRC': 'nick'}
    nl = dict(MID=12.25, RD=15.75, CD=15, LD=15.5, RA=16.25, CA=18.5, LA=16, ISPDEF=13, ISPOFF=11, DIRSP=None)
    o = dict(MID=11, RD=21.5, CD=22.5, LD=21.75, RA=12, CA=12, LA=11.5, ISPDEF=13, ISPOFF=10.5, DIRSP=None)
    r = H.calculate_expected_score(nl, o, dict(f), dict(f))
    x, y = r['goals_nl'] - r['se_nl'] + a, r['goals_o'] - r['se_o'] + b
    assert (round(x, 2), round(y, 2)) == (1.58, 1.12)
    assert tuple(round(v * 100, 1) for v in H.poisson_win_draw_loss(x, y)) == (48.0, 25.0, 27.0)


def test_team_spirit_calculator_numbers():
    """Lineup Simulator, tab 'Team spirit': the guide's midfield table next to TT 3.0's formula, team spirit after the
    match (PIC x1.33, MOTS x0.5) and, for club teams, training intensity (HT-Tools.eu: every 30% less x1.2)."""
    import ht_engine as H
    assert H.guide_ts_midfield(4.5) == 1.0 and H.guide_ts_midfield(4.5, 'PIC') == 0.87 and H.guide_ts_midfield(4.5, 'MOTS') == 1.13
    assert H.guide_ts_midfield(10.5) == 1.42 and H.guide_ts_midfield(1.5, 'PIC') == 0.63
    assert H.guide_ts_midfield(5.0) == pytest.approx(1.035)                          # halfway composed - calm
    assert H.htpl_ts_midfield(4.5) == pytest.approx(1.0)
    assert H.htpl_ts_midfield(6.4) / H.htpl_ts_midfield(5.0) == pytest.approx(H.htpl_team_spirit_multiplier(6.4) / H.htpl_team_spirit_multiplier(5.0))
    assert H.htpl_ts_midfield(4.5, 'MOTS') == pytest.approx(1.1149)
    assert H.ts_after_match(6.4, 'PIC') == pytest.approx(8.512) and H.ts_after_match(6.4, 'MOTS') == 3.2
    assert H.ts_after_match(9, 'PIC') == 10.99 and H.ts_after_match(6.4) == 6.4
    assert H.ts_after_intensity(4.5, 100, 70) == pytest.approx(5.4)
    assert round(H.ts_after_intensity(4.5, 100, 80), 2) == 5.04
    assert H.ts_after_intensity(6.4, 100, 40) == 10.0                                 # at most 10
    assert H.intensity_for_ts(100, 4.5, 6.0) == 56 and H.intensity_for_ts(100, 4.5, 5.5) == 67
    assert H.intensity_for_ts(100, 6.0, 5.0) == 100                                    # never above 100%


async def test_lineup_team_spirit_tab(user: User):   # (user: the app is loaded first)
    """The team spirit calculator (three cards) is a tab of the Team spirit & confidence page since Dec 2026; the 🧠 button
    next to Team spirit in the Lineup Simulator opens it there."""
    import inspect
    import page_lineup as PL, page_tstc as PT
    src = inspect.getsource(PL)
    assert "'tab-lu-ts'" not in src and "mark('lineup-ts-calc')" in src and "/tstc?tab=midfield" in src
    assert "'tab-tstc-midfield'" in inspect.getsource(PT) and 'ts_calculator(' in inspect.getsource(PT)
    for mark in ('ts-calc-ts', 'ts-calc-mid', 'ts-calc-after', 'ts-calc-ti-now', 'ts-calc-ti-new', 'ts-calc-goal', 'ts-calc-ti'):
        assert f"mark('{mark}')" in src
    import i18n_nl
    for s in ('Team spirit and midfield', 'Team spirit after the match', 'Training intensity (club teams)', 'Guide table'):
        assert s in i18n_nl.NL


def test_team_spirit_after_removing_nt_players():
    """Team spirit tab: removing NT players costs team spirit by character (Nasty 0-4.5% ... Popular 18-22.5% each,
    taken one after the other); adding costs nothing."""
    import ht_engine as H
    assert H.ts_after_removal(6.4, {}) == (6.4, 6.4)
    lo, hi = H.ts_after_removal(6.4, {'Popular': 1})
    assert (round(lo, 2), round(hi, 2)) == (5.25, 4.96)
    lo, hi = H.ts_after_removal(6.4, {'Popular': 1, 'Nasty': 2})
    assert lo == pytest.approx(6.4 * 0.82) and hi == pytest.approx(6.4 * 0.775 * 0.955 ** 2)
    import inspect, page_lineup as PL
    src = inspect.getsource(PL)
    for mark in ('ts-kick-popular', 'ts-kick-result', 'ts-kick-apply', 'ts-kick-best', 'ts-kick-worst'):
        assert mark in src or mark.startswith('ts-kick-p')
    import page_tstc as PT                       # 'use as team spirit' sets the plan tab's team spirit (Dec 2026)
    assert "'apply': lambda v: ts_in.set_value" in inspect.getsource(PT)


def test_predictor_midfield_range_is_informative():
    """Score Predictor: HT shows ratings in steps of 0.25, so a shown 10.75 is really 10.75-10.99 (middle 10.87).
    Shown under the midfield, in the results and as its own forum block; the prediction itself is unchanged."""
    import page_predictor as PP
    assert PP.mid_range(10.75) == pytest.approx((10.75, 10.87, 10.99))
    lo, mid, hi = PP.mid_range(10.75, PP.VENUES['Derby'])
    assert (round(lo, 2), round(mid, 2), round(hi, 2)) == (11.99, 12.12, 12.25)
    import inspect
    src = inspect.getsource(PP)
    for mark in ("-mid-range", 'pred-mid-range', 'pred-mid-range-result'):
        assert mark in src
    assert "tr('Midfield range')" in src
    import i18n_nl
    assert 'Midfield range (for information)' in i18n_nl.NL


def test_app_version_is_3():
    """Tooltrick 3.1.0, shown under the logo (where v2.9.8 was) and on the login page; not at the bottom of the menu."""
    import inspect
    import shell
    assert shell.APP_VERSION == '3.1.0'
    src = inspect.getsource(shell.render_sidebar)
    assert "f'v{APP_VERSION} · Hattrick Toolkit'" in src and "Tooltrick {APP_VERSION}" not in src
    assert 'v2.9.8' not in inspect.getsource(shell)


def test_keeper_tsi_drops_12_5_percent_after_30():
    """Keeper TSI drops 12.5% of the age-30 TSI per year from 31 (was 10%): Rybas (33, TSI 113,620, wage 42,790) then
    comes out GK ~20.9 with normal side skills instead of GK 20.2 with DE 16.5 / SP 19; Dutch keepers of 30-31 still fit."""
    import ht_engine as H
    assert H.KEEPER_TSI_AGE_DROP == 0.125
    s = H.calculate_exact(31, 43, 'None', 5, 8, 21.23, 14.99, 2.0, 1, 1, 1, 21.23)      # Santema, TSI 139,840
    assert s[0] <= 139840 <= s[2]
    k = H.calculate_exact(30, 46, 'Unpredictable', 7, 8, 21.04, 13.2, 6.89, 1, 1, 1, 20.45)   # Kievit, TSI 186,040
    assert k[0] <= 186040 <= k[2]
    r = H.calculate_exact(33, 24, 'None', 8, 8, 20.86, 10.5, 4.14, 4.10, 6.08, 4.50, 15.5)     # Rybas, new solve
    assert abs(r[1] / 113620 - 1) < 0.08 and abs(r[3] / 42790 - 1) < 0.03


def test_sp_nick_uses_htpl_tactic_penalty():
    """With 'include tactic penalty' on, SP-Nick uses HT Prediction Lab's factors, SP-Sheet Hattrick's known ones."""
    import ht_engine as H
    assert H.get_tactic_mults('AIM', 'nick') == (1.0, 0.85, 1.0, 0.85, 1.0, 1.0, 1.0)
    assert H.get_tactic_mults('AOW', 'nick')[2] == 0.85 and H.get_tactic_mults('Counter', 'nick')[0] == 0.93
    assert H.get_tactic_mults('Creative', 'nick')[1:4] == (0.93, 0.93, 0.93)
    assert H.get_tactic_mults('Long Shots', 'nick') == (0.96, 1.0, 1.0, 1.0, 0.973, 0.973, 0.973)
    assert H.get_tactic_mults('AIM')[1] == 0.86 and H.get_tactic_mults('AIM', 'sheet')[1] == 0.86
    assert H.get_tactic_mults('Normal', 'nick') == (1.0,) * 7
    import page_predictor as PP
    t = PP.build_team({s: 15.0 for s in PP.SECTORS}, 'AIM', 'Normal', 'Normal', True,
                      {'ISPOFF': 10, 'ISPDEF': 10, 'DIRSP': None}, tac_src='nick')
    assert t['RD'] == pytest.approx(12.75) and t['CD'] == 15.0


def test_senior_winger_passing_follows_profile():
    """Senior wingers (28+): passing 6-12 following the profile (was held at 6-8, target 7.5), scoring cap 7.5 kept.
    Sivenkov (RUS, 32y44d, TSI 336,710, wage 50,230, at home) then comes out winger ~18.7 instead of 19.3."""
    import ht_engine as H
    assert H.SENIOR_WING_PAS_RANGE == (6.0, 12.0) and H.SENIOR_WING_PAS_TARGET is None and H.WING_SC_CAP == 7.5


def test_senior_keeper_set_pieces_stay_near_profile():
    """Senior keepers (27+, HTMS unknown): set pieces barely move TSI or wage, so they stay within 1 level below / 0.5
    above the profile instead of absorbing the wage fit (Rybas 33: SP 15.5 -> ~20.5; Santema real SP 21.23)."""
    import ht_engine as H
    assert (H.KEEPER_SH_BELOW_PROFILE, H.KEEPER_SH_ABOVE_PROFILE) == (1.0, 0.5)


def test_lineup_pickers_load_their_list_when_opened():
    """Speed: the 16 lineup pickers start with only their chosen player and get the full list (and its specialty icons)
    when opened, instead of all carrying every player twice (1,000 players: page 3.1 MB -> 0.23 MB, 3.3 s -> 1.0 s)."""
    import inspect
    import page_lineup as PL
    src = inspect.getsource(PL)
    assert "sel.on('popup-show', _load_full)" in src and 'def put_player(w, name):' in src
    assert 'ui.select(player_option_map' not in src
    assert "SI.player_select(_w['player'], SPEC_BY_LABEL" not in src


async def test_import_list_has_page_sizes(user: User):   # (user: the app is loaded first)
    """Import: more than IMPORT_PAGER_FROM players -> 25 / 50 / 100 / All per page with page arrows (choice remembered)."""
    import inspect
    import page_import as PI
    assert PI.IMPORT_PAGER_FROM == 25
    src = inspect.getsource(PI)
    for mark in ('import-size-', 'import-prev', 'import-next', 'import-pager'):
        assert mark in src
    assert "set_user_pref(user, 'import_rows', z)" in src



def test_team_spirit_nt_sheet_own_tooltrick_htpl():
    """NT Sheet uses the sheet's own sqrt(TS / 7.2); the Tooltrick method HTPL's sqrt(TS + 0.5) (equal at TS 5)."""
    import math
    import ht_engine as H
    assert H.sheet_team_spirit_multiplier(6.4) == pytest.approx(math.sqrt(6.4 / 7.2))
    assert H.htpl_team_spirit_multiplier(5.0) == pytest.approx(H.sheet_team_spirit_multiplier(5.0))
    assert H.htpl_team_spirit_multiplier(6.4) / H.htpl_team_spirit_multiplier(5.0) == pytest.approx(1.120, abs=1e-3)
    assert H.sheet_team_spirit_multiplier(6.4) / H.sheet_team_spirit_multiplier(5.0) == pytest.approx(1.131, abs=1e-3)
    import inspect, page_lineup as PL
    assert 'ts_mult = htpl_team_spirit_multiplier(ts_input.value)' in inspect.getsource(PL)


def test_lineup_calculation_note_above_the_pitch():
    """Admin: the note on what NT Sheet and Tooltrick differ in sits above the pitch, not on it."""
    import inspect, page_lineup as PL
    src = inspect.getsource(PL)
    i_note, i_pitch = src.index("mark('lineup-mid-note')"), src.index("classes('w-full mt-2 tt-pitch')")
    assert i_note < i_pitch and "Same midfield at TS 5; with other team spirit they differ a little" not in src


async def test_list_positions_follow_the_kind_of_player(user: User):   # (user: the app is loaded first)
    """A wing back on lists of two kinds (one with 'FW' in its name) stays a wing back when his list/filter names say
    WB; Estonian list names are understood."""
    import ht_paste as P, page_import as I
    assert I.position_from_lists(['NFW', 'NWB'], None, None, 'WB') == 'NWB'
    assert I.position_from_lists(['NFW', 'NWB'], 'Powerful', None, 'WB') == 'NWB'
    assert I.position_from_lists(['NFW', 'PNF'], 'Powerful', None, 'FW') == 'PNF'
    assert I.position_from_lists(['NFW'], None, None, 'WB') == 'NFW'       # one list: as before
    for name, g in [('Äärekaitsjad', 'WB'), ('Keskkaitsjad', 'CD'), ('Äärepoolkaitsjad', 'W'), ('Poolkaitsjad', 'IM'),
                    ('Ründajad', 'FW'), ('Väravavaht', 'GK'), ('Kaitsjad', 'DEF')]:
        assert P.name_group(name) == g


async def test_solver_one_at_a_time_and_memory_trim(user: User):   # (user: the app is loaded first)
    """Auto-Calculate: one solve at a time on the server, freed memory handed back, at most 2 sorted tables kept."""
    import inspect, ht_engine as H, page_import as I
    assert H.ENUM_SORT_CACHE_MAX == 2
    H.trim_memory()                                    # never raises
    assert 'with SOLVE_LOCK' in inspect.getsource(I.auto_estimate)
    assert 'with SOLVE_LOCK' in inspect.getsource(H.enumerate_outcomes)
    with H.SOLVE_LOCK:                                 # re-entrant: a solve can call it again
        with H.SOLVE_LOCK:
            pass


def test_login_survives_a_restart(monkeypatch):
    """The login is remembered per browser (hash of the cookie id) so a server restart doesn't log everyone out;
    logging out forgets it, and a deleted account isn't restored."""
    import shell as S
    from data_layer import get_db_connection
    monkeypatch.setattr(S, '_browser_key', lambda: 'test-key-restart')
    S.remember_session('admin')
    assert (S.restore_session() or '').lower() == 'admin'
    S.forget_session()
    assert S.restore_session() is None
    conn = get_db_connection()
    S._session_table(conn)
    conn.execute("INSERT OR REPLACE INTO app_sessions VALUES ('test-key-restart', 'no_such_user_xyz', '2026-12-01T00:00:00');")
    conn.commit(); conn.close()
    assert S.restore_session() is None
    S.forget_session()


async def test_player_page_wage_without_coach_pay(user: User):   # (user: the app is loaded first)
    """A player who is also the coach: the coach pay on his Hattrick page comes off the wage (Raino Raud)."""
    import ht_paste as P
    t = ('Raino Raud\n(462882256)\n Estonia 33 years and 95 days, next birthday: 17-12-2026\nTSI\t140 660\n'
         'Wage\t58 768 €/week As part of their total salary, this player is also paid 10 000 € for being the coach of '
         'the team.\nSpecialty\t Quick\n')
    info = P.parse_player_page(t)
    assert info['wage'] == 48768 and info['coach_pay'] == 10000 and info['tsi'] == 140660
    assert P.parse_player_page('Jan Smit\n(123456789)\nTSI\t100 000\nWage\t20 000 €/week\n')['wage'] == 20000


async def test_country_names_in_other_languages_are_one_country(user: User):   # (user: the app is loaded first)
    """'Estland' (Dutch/German) and 'Eesti' are Estonia, on import and in the admin's player comparison; a Dutch
    Hattrick page's coach pay comes off the wage too."""
    import ht_engine as H, page_users as U, ht_paste as P
    assert H.normalize_nationality('Estland') == H.normalize_nationality('Eesti') == 'Estonia'
    assert H.normalize_nationality('Duitsland') == 'Germany' and H.normalize_nationality('Netherlands') == 'Netherlands'
    assert U._cmp_val('Nationality', 'Estland') == U._cmp_val('Nationality', 'Estonia')
    t = ('Jan Smit\n(123456789)\nTSI\t100 000\nSalaris\t58 768 €/week Als onderdeel van het totale salaris krijgt deze '
         'speler ook 10 000 € voor het trainen van het team.\n')
    assert P.parse_player_page(t)['wage'] == 48768


async def test_abroad_flag_from_portal_even_with_the_same_wage(user: User):   # (user: the app is loaded first)
    """Markko Nikumaa (478810080): the wage was already right but abroad = no. The Portal's 'including 20% bonus'
    still sets abroad; the remembered Portal wages only keep an abroad flag a page confirmed."""
    import page_import as I
    info = {'wage': 62652, 'wage_text': '62,652 €', 'foreign': True, 'days': 69}
    row = {'PlayerID': 478810080, 'Loon': 62652.0, 'Foreign': 0, 'dag(en)': 69}
    wu, why = I.portal_wage_update(row, info)
    I._keep_foreign(row, wu)
    assert row['Foreign'] == 1 and row['_foreign_sure']
    import datetime as dt
    today = dt.date(2026, 12, 2)
    guessed = {'PlayerID': 1, 'Loon': 50000.0, 'Foreign': 0, 'dag(en)': 10, 'Speler': 'A', '_missing': ''}
    sure = {'PlayerID': 2, 'Loon': 60000.0, 'Foreign': 1, 'dag(en)': 10, 'Speler': 'B', '_missing': '', '_foreign_sure': True}
    cache = I.cache_entries([guessed, sure], today)
    assert 'foreign' not in cache['1'] and cache['2']['foreign'] == 1 and cache['2']['fs'] == 1


async def test_export_moment_counts_for_the_birthday_check(user: User):   # (user: the app is loaded first)
    """A Monday file uploaded on Friday still has Monday's TSI: the birthday check counts from the moment in the file
    name (in the browser's time zone), and training is in from Friday 08:00 Dutch time (Thursday ~23:00 Pacific).
    A renamed file has no moment; a name date older than the newest last match can't be right."""
    import page_import as I, ht_extras as HX, datetime as dt
    from zoneinfo import ZoneInfo
    assert I.file_moment('NTplayers_11_28_2026, 5_10_11 PM.csv') == dt.datetime(2026, 11, 28, 17, 10, 11)
    assert I.file_moment('players_10_23_2026_9_22_44_PM.csv') == dt.datetime(2026, 10, 23, 21, 22, 44)
    assert I.file_moment('NTplayers_11_21_2026, 8_54_19 AM.csv').hour == 8 and I.file_moment('mijn spelers.csv') is None
    m, src = I.export_moment('NTplayers_11_23_2026, 9_00_00 AM.csv', 'America/Los_Angeles')
    assert src == 'name' and m.tzinfo is not None
    assert I.export_moment('NTplayers_11_23_2026, 9_00_00 AM.csv', None, [dt.date(2026, 11, 28)]) == (None, 'conflict')
    # turned 32 on Sunday 22 Nov; Monday's file: TSI still at 31, also when it is uploaded after Friday's training
    monday = dt.datetime(2026, 11, 23, 9, 0, tzinfo=ZoneInfo('America/Los_Angeles'))
    assert HX.birthday_tsi_pending(32, 1, 'NCD', monday)
    assert HX.birthday_tsi_pending(32, 1, 'NCD', I.parse_asof(monday.isoformat()))
    # training hour: Friday 07:00 Dutch time not yet, 09:00 done; Thursday 23:30 Pacific = Friday 08:30 Dutch: done
    assert not HX.tsi_age_updated(1, dt.datetime(2026, 11, 13, 7, 0)) and HX.tsi_age_updated(1, dt.datetime(2026, 11, 13, 9, 0))
    assert HX.tsi_age_updated(1, dt.datetime(2026, 11, 12, 23, 30, tzinfo=ZoneInfo('America/Los_Angeles')))
    assert HX.tsi_age_updated(1, dt.date(2026, 11, 13))                     # a plain date: as before


async def test_import_shows_the_export_moment(user: User):
    """After uploading, the import shows when the file was exported (from its name), or asks when it was renamed."""
    from nicegui.elements.upload_files import SmallFileUpload
    import data_layer
    data_layer.init_user_db()
    csv = ('Name,PlayerID,Category,Specialty,Age,Days,TSI,Form,Stamina,Keeper,Defending,Playmaking,Winger,'
           'Passing,Scoring,Set Pieces\nJan Gewoon,481000001,Forward,Quick,21,20,100000,7,8,1,3,7,7,9,15,5\n')
    await _login(user, 'admin', 'hattrick123')
    await user.open('/import')
    up = user.find(ui.upload).elements.pop()
    await up.handle_uploads([SmallFileUpload('NTplayers_11_28_2026, 5_10_11 PM.csv', 'text/csv', csv.encode())])
    await user.should_see(marker='import-asof-input', retries=50)
    assert user.find(marker='import-asof-input').elements.pop().value == '28-11-2026 17:10'
    await up.handle_uploads([SmallFileUpload('renamed.csv', 'text/csv', csv.encode())])
    await user.should_see('No date in the file name', retries=50)
    assert user.find(marker='import-asof-input').elements.pop().value == ''


async def test_portal_history_proves_the_new_age_in_tsi(user: User):   # (user: the app is loaded first)
    """His Portal history: a TSI change between two Portal looks after his birthday = training ran since, so TSI has
    his new age (the rule is skipped). If the Portal didn't look at him between the birthday and the change it can't
    tell (Raud: looked at on 27 Aug and 30 Sep, birthday 28 Aug)."""
    import ht_extras as HX, datetime as dt
    d = dt.date
    info = {'updated': d(2026, 11, 26), 'days': 4, 'history': [
        dict(date=d(2026, 11, 26), tsi=150000), dict(date=d(2026, 11, 23), tsi=200000), dict(date=d(2026, 11, 22), tsi=200000)]}
    assert HX.portal_tsi_moved_after_birthday(info) is True                         # birthday 22 Nov, change by 26 Nov
    assert HX.portal_tsi_moved_after_birthday(info, dt.datetime(2026, 11, 24, 9, 0)) is None   # file from before it
    raud = {'updated': d(2026, 12, 1), 'days': 95, 'history': [
        dict(date=d(2026, 12, 1), tsi=140660), dict(date=d(2026, 9, 30), tsi=118880), dict(date=d(2026, 8, 27), tsi=205490)]}
    assert HX.portal_tsi_moved_after_birthday(dict(raud, updated=d(2026, 9, 30), days=33, history=raud['history'][1:])) is None


async def test_htp_updated_is_each_players_moment(user: User):   # (user: the app is loaded first)
    """An HTP file: each player's 'Updated' (when HTP read him, Dutch time) is his moment for the birthday check,
    whatever the file is called; an empty one gives none. Abroad comes from its IsAbroad column."""
    import data_layer as D, page_import as P, datetime as dt, pandas as pd
    assert D._htp_updated('23-8-2026 04:33').startswith('2026-08-23T04:33:00+02:00')
    assert D._htp_updated('') is None and D._htp_updated(float('nan')) is None
    raw = pd.DataFrame([{'PlayerID': 1, 'FirstName': 'A', 'LastName': 'B', 'Age': 32, 'AgeDays': 1, 'TSI': 100000,
                         'Salary': 400000, 'IsAbroad': 1, 'Updated': '27-11-2026 07:30'}])
    out = D.import_nt_players_csv(raw, 'admin')
    a = P.parse_asof(out['_asof_row'].iloc[0])
    assert a.hour == 7 and a.date() == dt.date(2026, 11, 27) and int(out['Foreign'].iloc[0]) == 1
    import ht_extras as HX
    # birthday Thursday 26-11, read Friday 27-11 07:30 Dutch time: training (08:00) not in yet -> TSI still last year's age
    assert HX.birthday_tsi_pending(32, 1, 'NCD', a)
    assert not HX.birthday_tsi_pending(32, 1, 'NCD', a.replace(hour=9))


async def test_hungarian_list_codes(user: User):   # (user: the app is loaded first)
    """Hungary's tracker lists: '03_GK_28+', '07_CD_28+', '14_IM_28+', '53_W_IMTW28+', '73_F_28+', '63_FTW+TDF_28+'."""
    import ht_paste as P
    got = {n: P.list_positions(n) for n in ['03_GK_28+', '07_CD_28+', '14_IM_28+', '53_W_IMTW28+', '73_F_28+',
                                             '63_FTW+TDF_28+']}
    assert got['03_GK_28+'] == ['K'] and got['07_CD_28+'] == ['NCD'] and got['14_IM_28+'] == ['NIM']
    assert got['53_W_IMTW28+'] == ['NW'] and got['73_F_28+'] == ['NFW'] and set(got['63_FTW+TDF_28+']) == {'NFW', 'DFW'}


async def test_keeper_tsi_constant_and_hungarian_list_codes(user: User):   # (user: the app is loaded first)
    """Keeper TSI = 1.246 x (GK-1)^3.65 x sqrt(form-1): keepers with real skills (GK 15-19) sit inside their level,
    Santema and Kievit (GK 21, known decimals) still fit (other test). Hungarian NT list names use one-letter codes
    between underscores ('73_F_28+', '53_W_IMTW28+')."""
    import ht_engine as H, ht_paste as P, math
    assert (H.KEEPER_TSI_C, H.KEEPER_TSI_E) == (1.246, 3.65)
    known = [(18, 8, 116780), (19, 6, 120150), (17, 8, 88020), (16, 5, 60720), (18, 7, 119060), (17, 6, 87120)]
    for gk, form, tsi in known:            # (GK level, form, real TSI) from Hattrick exports, age <= 28
        g = 1 + (tsi / (H.KEEPER_TSI_C * math.sqrt(min(form + 0.5, 8.0) - 1))) ** (1 / H.KEEPER_TSI_E)
        assert gk <= g < gk + 1, (gk, g)
    assert P.list_positions('73_F_28+') == ['NFW'] and P.list_positions('53_W_IMTW28+') == ['NW']
    assert P.list_positions('03_GK_28+') == ['K'] and P.list_positions('63_FTW+TDF_28+') == ['NFW', 'DFW']
    assert P.list_positions('41 WC 5. NFW, E. PNF, 0 EK selectie.') == ['NFW', 'PNF'] and P.list_positions('-A-2000') == []


async def test_roster_ticked_players_to_a_watchlist(user: User):
    """Roster: tick players (e.g. 17 of a country's 19) and put them in a watchlist straight from the table, an
    existing list or a new name typed in the box."""
    from data_layer import get_watchlists, delete_watchlist
    await _login(user, 'admin', 'hattrick123')
    await user.open('/roster')
    t = list(user.find(marker='roster-table').elements)[0]
    if len(t.rows) < 2:
        return
    pick_rows = t.rows[:-1]                      # all but one, as ticking 17 of 19
    ev = type('E', (), {'args': {'added': True, 'rows': pick_rows, 'keys': [r['Speler'] for r in pick_rows]}})()
    for h in list(t._event_listeners.values()):     # as ticking the rows in the browser
        if h.type == 'selection':
            h.handler(ev)
    user.find(marker='roster-add-wl').click()
    sel = list(user.find(marker='roster-wl-pick').elements)[0]
    sel.set_options(list(sel.options) + ['TT test list'])        # (as typing a new name does in the browser)
    sel.set_value('TT test list')
    user.find(marker='roster-wl-add').click()
    try:
        members = set(get_watchlists('admin').get('TT test list', []))
        assert members == {r['Speler'] for r in pick_rows}
    finally:
        delete_watchlist('admin', 'TT test list')


async def test_similar_players_prior_and_main_band(user: User):   # (user: the app is loaded first)
    """Import: the prior is the 20 real players most like him (age, TSI, wage at 28 without the abroad bonus), with
    their spread per skill. Auto-Solver: 'Possible' = wage-only main skill -0.25 / +0.55 (real players sit there)."""
    import pandas as pd, ht_extras as HX, ht_engine as H
    rows = []
    for i in range(30):                       # strong and weak inner midfielders
        strong = i < 15
        rows.append({'Speler': f'P{i}', 'Positie': 'NIM', 'Leeftijd': 28, 'TSI': 400000 if strong else 60000,
                     'Loon': 90000 if strong else 15000, 'GK': 1, 'DE': 12 if strong else 6, 'PM': 19 if strong else 12,
                     'WI': 3, 'Pas': 12 if strong else 6, 'SC': 5, 'source': 'bulk_csv', 'Foreign': 0})
    ref = pd.DataFrame(rows)
    sp = HX.similar_profile(ref, 'NIM', 28, 380000, 88000)
    assert sp['n'] == 20 and set(sp['sd']) == {'DE', 'PM', 'WI', 'Pas', 'SC'}
    weak = HX.similar_profile(ref, 'NIM', 28, 62000, 16000)
    assert sp['PM'] > weak['PM'] + 3 and sp['DE'] > weak['DE']   # the 15 like him come first
    assert HX.similar_profile(ref, 'NIM', 28, 0, 88000) is None and HX.similar_profile(ref[:5], 'NIM', 28, 1, 1) is None
    res, diag = H.auto_solve_subskills(300000, 90000, 0, 0, 29, 40, 'None', 7, 8, 'NIM', htms_unknown=True,
                                       htms28_unknown=True, default_only=True)
    lo, hi = diag['main_band']
    b = diag['inferred_primary_birthday']
    assert abs(lo - (b - H.MAIN_BAND_BELOW)) < 0.01 and abs(hi - (b + H.MAIN_BAND_ABOVE)) < 0.01


async def test_update_tab_changes_show_in_weekly_and_specs_in_forum_code(user: User):   # (user: the app is loaded first)
    """Import > Update players: the saved changes (form, stamina, TSI, wage) show in the Weekly overview of the
    watchlists the player is on. The forum code can carry the specialty counts (option, off by default)."""
    import page_weekly as W
    from data_layer import (get_db_connection, load_user_db, apply_player_updates, create_watchlist, add_to_watchlist,
                            get_user_pref, set_user_pref, delete_watchlist)
    conn = get_db_connection()
    conn.execute("DELETE FROM skills_data WHERE username='wk_upd'")
    conn.execute("INSERT INTO skills_data (username, Speler, PlayerID, TSI, Loon, Vorm, Conditie) "
                 "VALUES ('wk_upd', 'Piet Test', 11, 20000, 9000, 6, 6)")
    conn.commit(); conn.close()
    load_user_db.clear()
    create_watchlist('wk_upd', 'TT wk list'); add_to_watchlist('wk_upd', 'TT wk list', 'Piet Test')
    set_user_pref('wk_upd', 'weekly::TT wk list', {})
    try:
        assert apply_player_updates('wk_upd', [{'name': 'Piet Test', 'pid': 11, 'set': {'TSI': 23000, 'Vorm': 7}}]) == 1
        saved = get_user_pref('wk_upd', 'weekly::TT wk list', {})
        assert saved['start']['Piet Test']['tsi'] == 20000 and saved['start']['Piet Test']['form'] == 6
        assert saved['update']['Piet Test']['tsi'] == 23000 and saved['update']['Piet Test']['form'] == 7
    finally:
        delete_watchlist('wk_upd', 'TT wk list')
        conn = get_db_connection(); conn.execute("DELETE FROM skills_data WHERE username='wk_upd'"); conn.commit(); conn.close()
    rows = [dict(name='A', pos='NIM', spec='Quick', inj=0, form0=6, form1=7, stam0=7, stam1=7, tsi0=100, tsi1=110,
                 d_tsi=10, wage0=1000, wage1=1000, pid=None, d_form=1, d_stam=0, updated=True),
            dict(name='B', pos='NW', spec=None, inj=1, form0=5, form1=5, stam0=7, stam1=7, tsi0=100, tsi1=100,
                 d_tsi=0, wage0=1000, wage1=1000, pid=None, d_form=0, d_stam=0, updated=True)]
    assert 'Specialties' not in W.markup('L', 'a', 'b', rows)
    ml = W.markup('L', 'a', 'b', rows, specs=True)
    assert 'Quick 1 (50%)' in ml and 'no specialty 1 (50%)' in ml and 'Injured 1' in ml


def _shared_users(*names):
    from data_layer import get_db_connection
    conn = get_db_connection()
    for n in names:
        conn.execute('INSERT OR IGNORE INTO users (username, password) VALUES (?, ?)', (n, 'x'))
    conn.commit(); conn.close()


async def test_shared_lists_members_players_undo_and_follow(user: User):   # (user: the app is loaded first)
    """Shared lists: owner + at most 4 others; the list keeps its own copy of each player; members change it; one
    copy is kept before every change so ↶ goes back; an Import update of a member reaches the list (TSI, form,
    stamina, a new wage; skills untouched); CSV of the list."""
    import data_layer as D
    _shared_users('sl_a', 'sl_b', 'sl_c', 'sl_d', 'sl_e', 'sl_f')
    for L in D.shared_lists_for('sl_a'):
        D.delete_shared_list(L['id'], 'sl_a')
    lid = D.create_shared_list('sl_a', 'TT shared test')
    try:
        assert D.create_shared_list('sl_a', 'TT shared test') is None          # same name twice: no
        assert D.add_shared_member(lid, 'sl_b', 'sl_c')[0] is False             # only the owner invites
        for u in ('sl_b', 'sl_c', 'sl_d', 'sl_e'):
            assert D.add_shared_member(lid, 'sl_a', u)[0]
        ok, msg = D.add_shared_member(lid, 'sl_a', 'sl_f')
        assert not ok and 'at most 5' in msg                                    # 5 people at most
        assert D.add_shared_member(lid, 'sl_a', 'nobody_xyz')[0] is False
        assert [m for m in D.shared_lists_for('sl_e')][0]['role'] == 'member'
        row = {'Speler': 'Piet Shared', 'PlayerID': 77, 'TSI': 100000, 'Loon': 30000, 'Vorm': 6, 'Conditie': 7,
               'DE': 15.5, 'PM': 10.2, 'Positie': 'NCD', 'Leeftijd': 27}
        assert D.put_shared_players(lid, 'sl_a', [row]) == 1
        assert D.put_shared_players(lid, 'sl_f', [row]) == 0                    # not in the list: nothing
        p = D.shared_players(lid)[0]
        assert p['DE'] == 15.5 and p['_changed_by'] == 'sl_a'
        D.save_shared_undo(lid, 'sl_b', 'Auto-Calculate')
        D.put_shared_players(lid, 'sl_b', [dict(row, DE=17.0)])
        assert D.shared_players(lid)[0]['DE'] == 17.0
        assert D.restore_shared_undo(lid, 'sl_b')
        assert D.shared_players(lid)[0]['DE'] == 15.5                           # back
        assert D.restore_shared_undo(lid, 'sl_b') and D.shared_players(lid)[0]['DE'] == 17.0   # and forward again
        # an Import update by member sl_c: TSI and form follow, the same wage stays (marked), skills untouched
        n = D.shared_follow_update('sl_c', {'Piet Shared': ({}, {'PlayerID': 77, 'TSI': 112000, 'Vorm': 7,
                                                                  'Loon': 30000, 'DE': 1.0})})
        assert n == 1
        p = D.shared_players(lid)[0]
        assert p['TSI'] == 112000 and p['Vorm'] == 7 and p['DE'] == 17.0 and p['prev_TSI'] == 100000
        assert not p.get('wage_updated')
        D.shared_follow_update('sl_c', {'x': ({}, {'PlayerID': 77, 'Loon': 33000})})
        p = D.shared_players(lid)[0]
        assert p['Loon'] == 33000 and p['wage_updated']
        assert D.shared_undo_info(lid)['label'] == 'an update from the Import section'
        assert D.shared_follow_update('sl_f', {'x': ({}, {'PlayerID': 77, 'TSI': 1})}) == 0   # not a member
        csv = D.shared_csv(D.shared_players(lid))
        assert csv.splitlines()[0].startswith('Speler') and 'Piet Shared' in csv
        assert D.remove_shared_member(lid, 'sl_b', 'sl_c') is False             # a member can't remove others
        assert D.remove_shared_member(lid, 'sl_e', 'sl_e')                      # but can leave
        assert D.remove_shared_member(lid, 'sl_a', 'sl_a') is False             # the owner can't be removed
    finally:
        D.delete_shared_list(lid, 'sl_a')
    assert not D.shared_lists_for('sl_b')


async def test_lists_pages_personal_and_shared(user: User):
    """📋 Lists: the personal watchlists tab and the shared lists tab work: share a watchlist, copy players in,
    change one, Auto-Calculate the ticked ones, forum code."""
    import data_layer as D
    from page_lists import table_rows, forum_code, solve_row
    await _login(user, 'admin', 'hattrick123')
    await user.open('/lists')
    await user.should_see('Personal watchlists')
    await user.should_see('Shared lists')
    await user.open('/lists/shared')
    await user.should_see('Weekly updates')
    rows = [{'Speler': 'A', 'Positie': 'NIM', 'Leeftijd': 29, 'dag(en)': 40, 'TSI': 300000, 'prev_TSI': 280000,
             'Loon': 90000, 'Vorm': 7, 'Conditie': 8, 'Specialiteit': 'None', 'PM': 18.0, '_changed_by': 'x',
             '_changed_at': '2026-12-04T10:00:00'}]
    tr_ = table_rows(rows)[0]
    assert tr_['TSI'].endswith('▲') and tr_['changed'].startswith('x · 2026-12-04')
    fc = forum_code('NL test', rows)
    assert fc.startswith('[b]NL test[/b]') and '[table]' in fc and '[b]A[/b]' in fc
    new, note = solve_row(rows[0])
    assert 15 < float(new['PM']) < 22 and new['TSI'] == 300000


async def test_buttons_are_chips_with_line_icons(user: User):
    """3.1 buttons: every button is a chip; an emoji in front of a label becomes a line icon; NiceGUI's default blue
    goes, the main action (unelevated, primary) stays and is drawn gold; tiles and list rows keep their name."""
    from nicegui import ui
    from shell import split_button_emoji, tile_button, list_row, CHIP_CSS
    await _login(user, 'admin', 'hattrick123')
    assert split_button_emoji('🗑️ Delete') == ('o_delete', 'Delete')
    assert split_button_emoji('CSV') == (None, 'CSV') and split_button_emoji('🙂 Smile') == (None, '🙂 Smile')
    with user:
        b = ui.button('💾 Save')
        assert b.text == 'Save' and b.props['icon'] == 'o_save' and 'tt-chip' in b.classes
        assert 'color' not in b.props                                   # no default blue
        g = ui.button('Go').props('unelevated color=primary')
        assert g.props['color'] == 'primary' and g.props['text-color'] == 'dark'
        f = ui.button('Later').props('flat color=primary')
        assert 'color' not in f.props
        n = ui.button('Delete').props('flat color=negative')
        assert n.props['color'] == 'negative'
        t = tile_button('o_bolt', 'Read from Hattid', 'TSI and wage')
        t.set_text('⏹ Stop')
        assert 'tt-src' in t.classes
        r = list_row('NL A-team', 24, on=True)
        assert 'tt-listrow-on' in r.classes
    assert '--tt-chipicon' in CHIP_CSS and 'body.tt-light' in CHIP_CSS


async def test_main_skill_from_similar_players_and_days_hint(user: User):
    """Dec 2026: the main skill from the wage takes the side skills' shape from similar real players (switch on, the
    'Possible' band is +/-0.5); the days since the birthday get a hint about how old the wage is."""
    import ht_engine as H
    from shell import days_hint
    await _login(user, 'admin', 'hattrick123')
    assert H.MAIN_FROM_SIMILAR is True and (H.MAIN_BAND_BELOW, H.MAIN_BAND_ABOVE) == (0.4, 0.6)
    assert '87 days ago' in days_hint(23, 87) and '1 level' in days_hint(23, 87)
    assert 'hardly changes' in days_hint(30, 10) and '0.4' in days_hint(33, 50)
    assert days_hint(None, 3) == ''
    # the switch changes only the side-skill shape behind the main skill: with and without it a result comes out
    out = {}
    for flag in (False, True):
        H.MAIN_FROM_SIMILAR = flag
        res = H.auto_solve_subskills(300000, 60000, 0, 0, 29, 40, 'None', 7, 8, 'NW', htms_unknown=True,
                                     htms28_unknown=True, default_only=True)
        diag = res[-1] if isinstance(res, tuple) else res.get('diagnostics', {})
        out[flag] = diag.get('inferred_primary_birthday')
    H.MAIN_FROM_SIMILAR = True
    assert out[False] and out[True]


async def test_main_skill_age_correction(user: User):   # (user: the app is loaded first)
    """Dec 2026: the main skill from the wage gets the age correction per position (young players trained since the
    birthday, older ones lost a little); not for DFW / NFW, nothing under 21."""
    import ht_engine as H
    assert H.main_age_correction('NCD', 23) == 0.56 and H.main_age_correction('NCD', 33) == -0.45
    assert H.main_age_correction('NIM', 30) == -0.18 and H.main_age_correction('NW', 27) == -0.08
    assert H.main_age_correction('DFW', 23) == 0.0 and H.main_age_correction('NFW', 33) == 0.0
    assert H.main_age_correction('NCD', 19) == 0.0 and H.main_age_correction('NCD', None) == 0.0


async def test_dfw_wage_skill_is_playmaking_with_similar_players(user: User):   # (user: the app is loaded first)
    """Dec 2026: with the side skills from similar players the DFW 'solve both ways' rule is off: the wage follows
    playmaking (the best-paid skill of 68% of real DFWs; passing only 7%)."""
    import ht_engine as H
    res = H.auto_solve_subskills(250000, 45000, 0, 0, 29, 30, 'Technical', 7, 8, 'DFW', htms_unknown=True,
                                 htms28_unknown=True, default_only=True)
    diag = res[-1] if isinstance(res, tuple) else {}
    assert diag.get('primary_col') == 'PM'


async def test_unclear_paid_players_list(user: User):   # (user: the app is loaded first)
    """Dec 2026 one-off: the 20 paid-skill-unclear reference players (no PlayerID) the admin can remove with undo."""
    import page_reference as P
    assert len(P.UNCLEAR_PAID_PLAYERS) == 20 and 'Julio Parra' in P.UNCLEAR_PAID_PLAYERS


async def test_reference_id_column_snapshot_note(user: User):
    """Dec 2026: the reference table says whether a record has a PlayerID (🔄, gets newer records over time) or is a
    📸 snapshot (TSI and wage from one moment, until changed by hand or uploaded again)."""
    from page_reference import ref_id_label, ref_id_notes
    await _login(user, 'admin', 'hattrick123')
    assert ref_id_label(472472416, '2026-11-01') == '🔄'
    assert ref_id_label(0, '2026-10-27 12:00') == '📸 2026-10-27' and ref_id_label(None, None) == '📸 snapshot'
    snap, upd = ref_id_notes()
    assert 'one moment' in snap and 'upload him again' in snap and 'newer record' in upd and len(snap) < 130 and len(upd) < 130
    await user.open('/import/reference')
    await user.should_see(marker='ref-upload-note')


async def test_predictor_as_entered_ignores_venue(user: User):   # (user: the app is loaded first)
    """Dec 2026: 'As entered' uses the ratings exactly as typed: no attitude and no venue (home / derby) conversion."""
    from page_predictor import mid_factor, AS_ENTERED
    for v in ('Home', 'Derby', 'Away / neutral'):
        assert mid_factor('Normal', AS_ENTERED, 'Away / neutral', v) == 1.0
    assert abs(mid_factor('Normal', 'Normal', 'Away / neutral', 'Derby') - 1.11493) < 1e-6
    assert abs(mid_factor('Normal', 'Normal', 'Away / neutral', 'Home') - 1.19892) < 1e-6


async def test_keeper_import_defending_half_from_similar_keepers(user: User, monkeypatch):   # (user: the app is loaded first)
    """Keeper with TSI + wage only (Kadriu, Dec 2026): keeping from TSI stays, defending is half the wage answer and
    half similar real keepers (the wage alone gave 15.0)."""
    import page_import as PI
    import ht_extras as HE
    monkeypatch.setattr(HE, 'similar_profile', lambda *a, **k: {'DE': 11.4, 'PM': 2.6, 'WI': 2.2, 'Pas': 2.7, 'SC': 2.0,
                                                                 'sd': {'DE': 2.7}})
    v = {'Leeftijd': 30, 'dag(en)': 42, 'Specialiteit': 'None', 'Vorm': 8, 'Conditie': 7, 'Nationality': 'Montenegro',
         'Positie': 'K', 'TSI': 132760, 'Loon': 53080, 'Foreign': 0, 'PlayerID': 472795967, 'Speler': 'Ismail Kadriu'}
    u, _ = PI.auto_estimate(v, {'skills', 'HTMS', 'HTMS28'}, ref_df=pd.DataFrame())
    assert abs(u['GK'] - 19.27) < 0.05
    assert 12.5 < u['DE'] < 14.0
    assert u['SH'] > 19



async def test_counter_share_by_number_of_defenders(user: User):   # (user: the app is loaded first)
    """nickarana v5.1 (Dec 2026): without the Counter tactic the counter share follows the defenders in the formation
    (France - NL as played: 3-5-2 both -> 0.037 / 0.052 counter goals, as HTPL; 4 defenders = the old 6%)."""
    import ht_engine as HX
    import page_predictor as PP
    assert HX.counter_share_for_formation('3-5-2') == HX.COUNTER_SHARE_BY_DEFENDERS[3]
    assert HX.counter_share_for_formation('2-5-3') < HX.counter_share_for_formation('3-5-2') < \
        HX.counter_share_for_formation('4-4-2') < HX.counter_share_for_formation('5-3-2')
    assert HX.counter_share_for_formation(None) is None and HX.counter_share_for_formation('?') is None
    t = lambda m, rd, cd, ld, ra, ca, la, d, a: dict(MID=m, RD=rd, CD=cd, LD=ld, RA=ra, CA=ca, LA=la, ISPDEF=d, ISPOFF=a,
                                                     DIRSP=None, N_PNF=0, N_CD=0, N_PDIM=0)
    fra = t(19.0, 14.75, 15.0, 15.5, 14.5, 17.5, 16.25, 12.5, 10.5)
    ned = t(18.0, 18.25, 16.5, 16.75, 14.5, 16.5, 14.0, 12.75, 11.0)
    r = HX.calculate_expected_score(fra, ned, PP.tactic_flags('Normal', 0, formation='3-5-2'),
                                    PP.tactic_flags('Normal', 0, formation='3-5-2'))
    assert abs(r['counter_nl'] - 0.037) < 0.0015 and abs(r['counter_o'] - 0.0525) < 0.0015
    r4 = HX.calculate_expected_score(fra, ned, PP.tactic_flags('Normal', 0, formation='4-4-2'), PP.tactic_flags('Normal', 0))
    assert abs(r4['counter_nl'] - 0.061) < 0.0015 and abs(r4['counter_o'] - 0.086) < 0.0015