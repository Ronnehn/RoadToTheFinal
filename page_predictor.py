import pandas as pd
from nicegui import ui, app
from i18n import tr, trf
from shell import apply_theme, require_login, render_sidebar, ACCENT, ACCENT_DARK, ht_row, markup_block, tt_card, tt_section, page_title
from data_layer import get_saved_lineups, save_prediction, get_saved_predictions, delete_saved_prediction, get_user_pref, set_user_pref
from ht_engine import (
    hatstats,
    get_tactic_mults, calculate_expected_score, poisson_win_draw_loss, COUNTER_SOURCES, SP_SOURCES,
    counter_pct_from_level, counter_share_for_formation, attitude_factor, long_shot_conversion, long_shot_goal_prob, aim_redirect, aow_redirect, htpl_aim_shift, htpl_aow_shift, pressing_cut, ATTITUDE_MULTIPLIERS, COUNTRY_LIST, get_flag,
)

SECTORS = ['MID', 'RD', 'CD', 'LD', 'RA', 'CA', 'LA']
SECTOR_NAMES = {'MID': 'Midfield', 'RD': 'Right Defense', 'CD': 'Central Defense', 'LD': 'Left Defense',
                'RA': 'Right Attack', 'CA': 'Central Attack', 'LA': 'Left Attack'}
_RATING_WORDS = ['non-existent', 'disastrous', 'wretched', 'poor', 'weak', 'inadequate', 'passable', 'solid',
                 'excellent', 'formidable', 'outstanding', 'brilliant', 'magnificent', 'world class', 'supernatural',
                 'titanic', 'extra-terrestrial', 'mythical', 'magical', 'utopian', 'divine']
_SUBLEVELS = ['very low', 'low', 'high', 'very high']


def rating_text(v):
    """Hattrick rating as words: 9.36 -> 'formidable low' (.00-.24 very low, .25 low, .50 high, .75 very high)."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return ''
    lvl = max(0, min(int(v), len(_RATING_WORDS) - 1))
    sub = max(0, min(int((v - int(v)) * 4 + 1e-9), 3))
    return f'{_RATING_WORDS[lvl]} {_SUBLEVELS[sub]}'
SECTOR_LABELS = {'MID': 'Midfield', 'RD': 'Right def', 'CD': 'Central def', 'LD': 'Left def',
                 'RA': 'Right att', 'CA': 'Central att', 'LA': 'Left att'}
TACTICS = ['Normal', 'AIM', 'AOW', 'Counter', 'Creative', 'Long Shots', 'Pressing']
AS_ENTERED = 'As entered'
# This match's attitude: 'As entered' (no conversion), then from the lowest (PIC) up.
ATTITUDES = [AS_ENTERED, 'PIC (Play It Cool)', 'Normal', 'MOTS (Match of the Season)']
ATT_SHORT = {AS_ENTERED: AS_ENTERED, 'PIC (Play It Cool)': 'PIC', 'Normal': 'Normal', 'MOTS (Match of the Season)': 'MOTS'}
# Compact buttons for attitude and venue on the team cards (value -> label)
ATT_TOGGLE = {AS_ENTERED: 'As entered', 'PIC (Play It Cool)': 'PIC', 'Normal': 'Normal', 'MOTS (Match of the Season)': 'MOTS'}
VENUE_TOGGLE = {'Away / neutral': 'Away', 'Home': 'Home', 'Derby': 'Derby'}
# Team card colours: our own steel blue, and a muted copper for the opponent (both readable on dark)
TEAM_COLORS = {'us': ('#6AA3D6', '#1E3348'), 'opp': ('#F0A35E', '#4A3320')}   # 3.0: blue vs orange, as in the Match view
ATT_LONG = {v: k for k, v in ATT_SHORT.items()}
# Midfield venue bonus (same values as the lineup page). Away and neutral ground: no bonus.
VENUES = {'Home': 1.19892, 'Away / neutral': 1.0, 'Derby': 1.11493}   # Unwritten Manual; derby = away team only
CODE_OVERRIDES = {'England': 'ENG', 'Scotland': 'SCO', 'Wales': 'WAL', 'Northern Ireland': 'NIR'}


def country_code(name):
    """Short code for a country: from its flag's letters (🇳🇱 -> NL), else first 3 letters."""
    if not name:
        return '?'
    if name in CODE_OVERRIDES:
        return CODE_OVERRIDES[name]
    flag = get_flag(name) or ''
    letters = ''.join(chr(ord(ch) - 0x1F1E6 + 65) for ch in flag if 0x1F1E6 <= ord(ch) <= 0x1F1FF)
    if len(letters) == 2:
        return letters
    if len(flag) == 2 and flag.isalpha():
        return flag.upper()
    return name[:3].upper()


FORMATIONS = ['5-5-0', '5-4-1', '5-3-2', '5-2-3', '4-5-1', '4-4-2', '4-3-3', '3-5-2', '3-4-3', '2-5-3']

# Example: NL 4-4-2, PIC, Counter, 100% DEF coach (HT ratings for that exact setup).
MY_DEFAULT = {'MID': 7.82, 'RD': 15.85, 'CD': 17.53, 'LD': 16.11, 'RA': 9.56, 'CA': 9.61, 'LA': 10.74}
OPP_DEFAULT = {'MID': 13.0, 'RD': 9.25, 'CD': 13.5, 'LD': 9.75, 'RA': 12.25, 'CA': 17.0, 'LA': 12.5}
# Set-piece defaults from the BLANCO Score Predictor sheet.
SP_DEFAULT = {'ISPOFF': 9.0, 'ISPDEF': 12.0, 'DIRSP': None}   # DIRSP empty = from live data



# ── Paste match ratings (Dec 2026): Hattrick's forum tables from the match page ([table]...[/table]) ─────────────
# Language independent: Hattrick always lists midfield, RD, CD, LD, RA, CA, LA, ISP defence, ISP attack in that order.
import re

PASTE_ORDER = ['MID', 'RD', 'CD', 'LD', 'RA', 'CA', 'LA', 'ISPDEF', 'ISPOFF']
PASTE_TACTICS = {'normal': 'Normal', 'normaal': 'Normal', 'counter': 'Counter', 'counter-attacks': 'Counter', 'counterattacks': 'Counter',
           'counteraanvallen': 'Counter', 'pressing': 'Pressing', 'attack in the middle': 'AIM', 'aanvallen door het midden': 'AIM',
           'attack on wings': 'AOW', 'aanvallen over de vleugels': 'AOW', 'play creatively': 'Creative', 'creatief spel': 'Creative',
           'long shots': 'Long Shots', 'afstandsschoten': 'Long Shots'}
PASTE_ATTITUDE = {'play it cool': 'PIC (Play It Cool)', 'pic': 'PIC (Play It Cool)', 'normal': 'Normal', 'normaal': 'Normal',
            'match of the season': 'MOTS (Match of the Season)', 'mots': 'MOTS (Match of the Season)',
            'wedstrijd van het seizoen': 'MOTS (Match of the Season)', 'rustig aan': 'PIC (Play It Cool)'}


_EN = ['non-existent', 'disastrous', 'wretched', 'poor', 'weak', 'inadequate', 'passable', 'solid', 'excellent', 'formidable',
       'outstanding', 'brilliant', 'magnificent', 'world class', 'supernatural', 'titanic', 'extra-terrestrial', 'mythical',
       'magical', 'utopian', 'divine']
_NL = ['niet-bestaand', 'rampzalig', 'waardeloos', 'slecht', 'zwak', 'matig', 'redelijk', 'goed', 'uitstekend', 'formidabel',
       'uitmuntend', 'briljant', 'wonderbaarlijk', 'wereldklasse', 'bovennatuurlijk', 'titanisch', 'buitenaards', 'mythisch',
       'magisch', 'utopisch', 'goddelijk']
LEVEL_WORDS = sorted([(w, i) for i, w in enumerate(_EN)] + [(w, i) for i, w in enumerate(_NL)], key=lambda x: -len(x[0]))


def _paste_cells(row):
    return [re.sub(r'\[[^\]]*\]', '', c).strip() for c in re.findall(r'\[t[dh][^\]]*\](.*?)\[/t[dh]\]', row, re.S)]


def parse_match_ratings(text):
    """-> list of teams: {name, team_id, match_id, MID..LA, ISPDEF, ISPOFF, tactic, tactic_level, attitude, style}."""
    teams = []
    for tbl in re.findall(r'\[table\](.*?)\[/table\]', text, re.S | re.I):
        rows = re.findall(r'\[tr\](.*?)\[/tr\]', tbl, re.S | re.I)
        if not rows:
            continue
        head = rows[0]
        t = {'name': (_paste_cells(head)[1:] or [''])[0], 'team_id': None, 'match_id': None}
        m = re.search(r'teamid=(\d+)', head); t['team_id'] = int(m.group(1)) if m else None
        m = re.search(r'(?:tournament)?matchid=(\d+)', head); t['match_id'] = int(m.group(1)) if m else None
        nums, plan = [], []
        for r in rows[1:]:
            c = _paste_cells(r)
            val = next((x for x in reversed(c) if re.fullmatch(r'\d+[.,]\d+', x)), None)
            if val is not None and len(nums) < 9:
                nums.append(float(val.replace(',', '.')))
            elif len(nums) == 9 and len(c) == 2 and not _paste_plan_done(plan):
                plan.append((c[0], c[1]))
        if len(nums) < 9:
            continue
        t.update(dict(zip(PASTE_ORDER, nums)))
        # match plan rows, in order: attitude, tactic, tactic skill, style of play (labels differ per language)
        vals = [v for _, v in plan]
        att = vals[0] if len(vals) > 0 else ''
        t['attitude'] = PASTE_ATTITUDE.get(att.lower().strip('()'), None)          # '(Hidden)' -> None
        t['tactic'] = PASTE_TACTICS.get((vals[1] if len(vals) > 1 else '').lower(), 'Normal')
        lvtxt = (vals[2] if len(vals) > 2 else '').lower()
        lv = re.search(r'(\d+)', lvtxt)
        t['tactic_level'] = int(lv.group(1)) if lv else next((n for w, n in LEVEL_WORDS if lvtxt.startswith(w)), None)
        t['style'] = vals[3] if len(vals) > 3 else ''
        teams.append(t)
    return teams


def _paste_plan_done(plan):
    return len(plan) >= 4


def _drop_as_entered(row, venue=None):
    """'As entered' is only the team switch now (Dec 2026). An old saved lineup-mix row with it gets the attitude and
    venue its ratings were seen with, which gives the same midfield (no attitude or venue change)."""
    if row.get('play') == AS_ENTERED:
        seen = row.get('seen') if row.get('seen') in ATT_LONG and row.get('seen') != AS_ENTERED else 'PIC'
        row['seen'] = row['play'] = seen
        if venue:
            row['seen_v'] = venue
    if row.get('seen') == AS_ENTERED:
        row['seen'] = row['play'] if row.get('play') in ATT_LONG and row.get('play') != AS_ENTERED else 'PIC'
    return row


class _Hidden:
    """A remembered value without a field on the page (where the ratings come from: normal
    attitude, away/neutral, unless a loaded lineup says otherwise)."""
    def __init__(self, value):
        self.value = value
        self._cbs = []

    def set_value(self, v):
        self.value = v
        for cb in self._cbs:
            cb(None)

    def on_value_change(self, cb):
        self._cbs.append(cb)
        return self

def mid_factor(seen_as, play_as, seen_venue, play_venue):
    """Midfield conversion from the match the ratings came from to this match:
    attitude (MOTS/Normal/PIC) and venue (home/derby/away) both only affect midfield."""
    if play_as == AS_ENTERED:      # 'As entered': the ratings are used exactly as typed, venue included (Dec 2026)
        return 1.0
    return attitude_factor(seen_as, play_as) * VENUES.get(play_venue, 1.0) / VENUES.get(seen_venue, 1.0)


def eff_mid_settings(box):
    """(seen attitude, play attitude, seen venue, play venue) actually used. With 'use ratings
    as entered' on, 'seen' = 'play', so midfield is not converted at all."""
    if box.get('as_entered') is not None and box['as_entered'].value:
        return box['play'].value, box['play'].value, box['venue'].value, box['venue'].value
    return box['seen'].value, box['play'].value, box['seen_v'].value, box['venue'].value


def mid_range(shown, factor=1.0):
    """HT shows ratings in steps of 0.25, so a shown midfield of 10.75 is really 10.75-10.99. Returns
    (low, middle, high) of that range, times factor (this match's attitude/venue conversion). Informative only."""
    v = float(shown or 0)
    lo, hi = v, v + 0.24
    return lo * factor, (lo + hi) / 2 * factor, hi * factor


def build_team(ratings, tactic, seen_as, play_as, apply_tactic, sp,
               seen_venue='Away / neutral', play_venue='Away / neutral', tac_src=None):
    """Ratings -> engine team dict. Midfield is converted from the attitude/venue the
    ratings were seen with to this match's; tactic rating effects are only applied
    when the entered ratings don't already include them."""
    m = get_tactic_mults(tactic, tac_src) if apply_tactic else (1.0,) * 7
    team = {sec: float(ratings[sec] or 0) * m[i] for i, sec in enumerate(SECTORS)}
    team['MID'] *= mid_factor(seen_as, play_as, seen_venue, play_venue)
    _d = sp.get('DIRSP')
    team.update({'DIRSP': None if _d in (None, '') else float(_d), 'ISPOFF': float(sp['ISPOFF'] or 0),
                 'ISPDEF': float(sp['ISPDEF'] or 0),
                 # special events (Pernaug): powerful forwards, central defenders, powerful DIMs
                 'N_PNF': int(sp.get('N_PNF') or 0), 'N_CD': int(sp.get('N_CD') or 0),
                 'N_PDIM': int(sp.get('N_PDIM') or 0)})
    return team


LEVEL_TACTICS = ('Counter', 'Long Shots', 'AIM', 'AOW', 'Pressing')   # tactics whose level changes the prediction
LS_DEFAULT = {'ls_sc': 12.0, 'ls_sp': 10.0}      # average long-shot shooter
GK_DEFAULT = {'gk': 17.0, 'gk_sp': 12.0}         # keeper facing long shots


def tactic_flags(tactic, level, shooter=None, keeper=None, source='nick', match_rating=None, sp_source='nick',
                 formation=None):
    """shooter = (scoring, set pieces) of this team's long-shot takers,
    keeper = (keeping, set pieces) of the opposing goalkeeper — only used for Long Shots."""
    flags = {'AIM': 1 if tactic == 'AIM' else 0, 'AOW': 1 if tactic == 'AOW' else 0, 'PRESS': 0,
             'CAPCT': counter_pct_from_level(level, source, match_rating) if tactic == 'Counter' else 0.0,
             # AIM/AOW: share of the attacks moved, by level; Pressing: share of all normal chances broken up (Pernaug)
             # (SP-Nick: HT Prediction Lab's own AIM/AOW table; SP-Sheet: fitted on Pernaug's simulator)
             'REDIR': ((htpl_aim_shift(level) if sp_source == 'nick' else aim_redirect(level)) if tactic == 'AIM' else
                       (htpl_aow_shift(level) if sp_source == 'nick' else aow_redirect(level)) if tactic == 'AOW' else None),
             'PRESS_CUT': pressing_cut(level) if tactic == 'Pressing' else 0.0,
             # set pieces: nickarana's live data (12.5% of the chances, as HTPL) or the NT sheet / Unwritten Manual (15%)
             'SP_SRC': sp_source,
             # counters without the Counter tactic: by the number of defenders in the formation (nickarana v5.1, Dec 2026)
             'CA_SHARE': counter_share_for_formation(formation)}
    if tactic == 'Long Shots' and shooter and keeper:
        # Unwritten Manual: share of the centre / wing chances that becomes a long shot, by tactic level.
        flags['LS_CONV'] = long_shot_conversion(level)
        flags['LS_GOAL'] = long_shot_goal_prob(shooter[0] or 0, shooter[1] or 0, keeper[0] or 0, keeper[1] or 0)
    return flags


def match_avg(a, b):
    """Average rating of a match: both teams' 7 ratings together (for the counter share)."""
    vals = [float(v or 0) for v in list(a) + list(b)]
    return sum(vals) / len(vals) if vals else None


def predict(us, us_flags, opp, opp_flags):
    res = calculate_expected_score(us, opp, us_flags, opp_flags)
    w, d, l = poisson_win_draw_loss(res['goals_nl'], res['goals_o'])
    return res, w, d, l


def delta_color(delta):
    if abs(delta) < 0.005:
        return '#C084FC'
    return '#34D399' if delta > 0 else '#F87171'


# ── 3.0 Match view (Nov 2026): both teams on one pitch, every rating a box with − / + ─────────────────────────────────
# Same direction as the Lineup Simulator: your team on top (defence at the top, right side on the left of the screen),
# the opponent below facing up, so each attack stands right above or below the defence it plays against.
MV_CSS = """<style>
.tt3-tabs { display: flex; gap: 6px; padding: 6px; border-radius: 12px; background: var(--tt-card,#151A23); border: 1px solid var(--tt-line,#1F2733); margin-bottom: 16px; }
body .tt3-tabs .q-btn, body .tt3-tabs .q-btn.text-primary { min-height: 40px; padding: 0 16px; border-radius: 9px !important; color: var(--tt-tx,#E6EDF5) !important; background: transparent !important;
  box-shadow: none !important; font-size: 14px; }
body .tt3-tabs .q-btn.tt3-tab-on, body .tt3-tabs .q-btn.tt3-tab-on.text-white { background: #F6C510 !important; color: var(--tt-bg,#0E1117) !important; font-weight: 700 !important; }
.tt-mv-wrap { display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr); gap: 16px; align-items: start; }
@media (max-width: 1000px) { .tt-mv-wrap { grid-template-columns: minmax(0, 1fr); } }
.tt-mv-pitch { position: relative; padding: 18px 16px; border-radius: 16px; background: #2B6542; border: 1px solid #3F8A5A;
  background-image: linear-gradient(rgba(220,245,226,.45), rgba(220,245,226,.45)); background-size: 100% 2px; background-position: center; background-repeat: no-repeat; }
.tt-mv-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
.tt-mv-half { display: flex; flex-direction: column; gap: 10px; }
.tt-mv-name { font: 600 13px Barlow, sans-serif; color: var(--tt-tx,#E6EDF5); display: flex; align-items: center; gap: 8px; }
.tt-mv-dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; }
.tt-mv-gap { height: 18px; }
.tt-mv-box { box-sizing: border-box; padding: 8px 10px 10px; border-radius: 12px; background: var(--tt-slot,#1E2838); border: 1px solid var(--tt-slotline,#34425A); display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.tt-mv-lab { display: flex; justify-content: space-between; gap: 6px; font-size: 11px; font-weight: 700; letter-spacing: .05em; color: var(--tt-sub,#9FB0C3); text-transform: uppercase; }
.tt-mv-row { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
body .tt-mv-row .q-btn { width: 30px; height: 30px; min-height: 30px; padding: 0; border-radius: 8px !important; background: var(--tt-slotin,#2A3546) !important;
  box-shadow: inset 0 0 0 1px var(--tt-slotinl,#46566E) !important; color: var(--tt-tx3,#C9D4E0) !important; font-size: 16px; }
body .tt-mv-row .q-btn:hover { box-shadow: inset 0 0 0 1px #6AA3D6 !important; color: var(--tt-white,#FFFFFF) !important; }
body .tt-mv-row .q-btn .q-btn__content { justify-content: center !important; font: 600 18px Barlow, sans-serif; line-height: 1; }
body .tt3-tabs .q-btn .q-btn__content { justify-content: center !important; }
.tt-mv-card { width: 100%; }
.tt-mv-val { font: 600 24px Oswald, sans-serif; color: var(--tt-white,#FFFFFF); font-variant-numeric: tabular-nums; }
.tt-mv-bar { height: 5px; border-radius: 3px; background: var(--tt-line,#1F2733); overflow: hidden; }
.tt-mv-bar > div { height: 5px; }
.tt-mv-word { font-size: 12px; color: var(--tt-tx3,#C9D4E0); text-align: center; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.tt-mv-card { box-sizing: border-box; padding: 14px 16px; border-radius: 12px; background: var(--tt-card,#151A23); border: 1px solid var(--tt-line,#1F2733); display: flex; flex-direction: column; gap: 10px; }
.tt-mv-h { font-size: 12px; font-weight: 700; letter-spacing: .06em; color: var(--tt-sub,#9FB0C3); text-transform: uppercase; }
.tt-mv-split { display: flex; height: 12px; border-radius: 6px; overflow: hidden; background: var(--tt-line,#1F2733); }
.tt-mv-big { font: 600 28px Oswald, sans-serif; color: var(--tt-white,#FFFFFF); line-height: 1.1; }
.tt-mv-sm { font-size: 12px; color: var(--tt-sub,#9FB0C3); }
</style>"""


def _pois(k, lam):
    import math
    lam = max(float(lam), 1e-6)
    return math.exp(-lam) * lam ** k / math.factorial(k)


def match_view_numbers(us, us_flags, opp, opp_flags):
    """Everything the Match view shows, from the same model as the prediction: expected goals, chances, the scoring
    chance of each attack against the defence it faces, the goals from attacks / set pieces / the rest, win / draw /
    loss and the five most likely scores (Poisson, like the prediction)."""
    from ht_engine import set_piece_rate, RATING_GAP
    res = calculate_expected_score(us, opp, us_flags, opp_flags)
    w, d, l = poisson_win_draw_loss(res['goals_nl'], res['goals_o'])

    def conv(a, b):
        x, y = max(a + RATING_GAP, 1e-4) ** 3.5, max(b + RATING_GAP, 1e-4) ** 3.5
        return 0.92 * x / (x + y)
    duels = {'us': {'RA': conv(us['RA'], opp['LD']), 'CA': conv(us['CA'], opp['CD']), 'LA': conv(us['LA'], opp['RD'])},
             'opp': {'RA': conv(opp['RA'], us['LD']), 'CA': conv(opp['CA'], us['CD']), 'LA': conv(opp['LA'], us['RD'])}}
    sp_us = res['chances_nl'] * set_piece_rate(us.get('DIRSP'), us['ISPOFF'], opp['ISPDEF'], us_flags.get('SP_SRC'))
    sp_o = res['chances_o'] * set_piece_rate(opp.get('DIRSP'), opp['ISPOFF'], us['ISPDEF'], opp_flags.get('SP_SRC'))
    scores = sorted(((a, b, _pois(a, res['goals_nl']) * _pois(b, res['goals_o'])) for a in range(8) for b in range(8)),
                    key=lambda t: -t[2])[:5]
    return {'goals': (res['goals_nl'], res['goals_o']), 'chances': (res['chances_nl'], res['chances_o']),
            'possession': (res['possession_nl'], res['possession_o']), 'duels': duels,
            'set_pieces': (min(sp_us, res['goals_nl']), min(sp_o, res['goals_o'])),
            'special_events': (res.get('se_nl', 0.0), res.get('se_o', 0.0)), 'wdl': (w, d, l), 'scores': scores}


@ui.page('/predictor')
def predictor_page():
    apply_theme()
    user = require_login()
    if not user:
        return
    render_sidebar(user, '/predictor')
    # 'As entered' has its own switch: the button stays in the attitude toggle (same values) but is not shown there
    ui.add_head_html('<style>.tt-att-noae .q-btn:first-child { display: none !important; }</style>')

    with ui.column().classes('w-full max-w-6xl mx-auto p-4') as page_col:
        page_title('/predictor')
        ui.add_head_html(MV_CSS)
        mv_state = {'tab': 'predict'}
        with ui.element('nav').classes('w-full tt3-tabs').props('aria-label="Score Predictor sections"') as tabs_nav:
            tab_pred = ui.button('Prediction', on_click=lambda: show_tab('predict')).props('flat no-caps text-color=white').classes('tt3-tab-on').mark('tab-predict')
            tab_match = ui.button('Match view', on_click=lambda: show_tab('match')).props('flat no-caps text-color=white').mark('tab-match')
            tab_an = ui.button('Analyze match', on_click=lambda: show_tab('analyze')).props('flat no-caps text-color=white').mark('tab-analyze')
        ui.add_css(''.join(
            f'.tt-{sd}.q-btn-group {{ border: 1px solid {c}; border-radius: 8px; overflow: hidden; }}'
            f'.tt-{sd} .q-btn {{ color: #B8BCC8; background: #1F2029; padding: 2px 10px; }}'
            f'.tt-{sd} .q-btn.bg-tt{sd} {{ background: {c} !important; color: #FFFFFF !important; font-weight: 600; }}'
            for sd, (c, _) in TEAM_COLORS.items()))
        # Save / load bar: filled in at the end, once both teams and the formation mix exist.
        with tt_card('📁 Lineups & saved predictions') as save_bar:
            pass

        # ── Shared settings ──────────────────────────────────────────────────
        with tt_card('⚙️ Calculation settings'):
            with ui.grid(columns=2).classes('w-full gap-6 grid-cols-1 md:grid-cols-2'):
                with ui.column().classes('w-full gap-1'):
                    tt_section('Ratings')
                    apply_tac = ui.switch('Apply the tactic penalty (only for ratings without the tactic)', value=False)
                    used_summary = ui.label('').classes('text-sm font-semibold').style(f'color: {ACCENT};')
                with ui.column().classes('w-full gap-1'):
                    tt_section('Counter data')
                    counter_src = ui.toggle(COUNTER_SOURCES, value='nick') \
                        .props('dense no-caps unelevated toggle-color=ttus toggle-text-color=white') \
                        .classes('tt-toggle tt-us').mark('counter-source')
                    tt_section('Set-piece data')
                    sp_src = ui.toggle(SP_SOURCES, value='nick') \
                        .props('dense no-caps unelevated toggle-color=ttus toggle-text-color=white') \
                        .classes('tt-toggle tt-us').mark('sp-source')
                    ui.label(tr('SP-Nick: exactly as HT Prediction Lab, 12.5% of the chances are set pieces (nickarana, 352k matches). '
                                'SP-Sheet: exactly as the NT sheet, 15%.')).classes('text-xs text-gray-400')
        teams = {}

        def refresh_summary():
            # One line next to the switch with what each team's ratings become in the calculation.
            if len(teams) < 2:
                return
            used_summary.set_text('Ratings used — ' + '  ·  '.join(
                f"{(b['code'].value or '').strip() or '?'}: {b['used_txt']}" for b in teams.values()))

        LAST_CALC = '(last calculated lineup)'

        def lineup_choices():
            try:
                return [LAST_CALC] + list(get_saved_lineups(user).keys())
            except Exception:
                return [LAST_CALC]

        # ── Team inputs ──────────────────────────────────────────────────────
        def team_inputs(title, defaults, tactic_default, formation_default, country_default, side='us'):
            box = {'r': {}, 'sp': {}}
            col, col_dark = TEAM_COLORS[side]

            def section(name):
                ui.label(name).classes('text-xs font-bold uppercase mt-1').style(f'color: {col}; letter-spacing: 0.12em;')

            def rating(sec, label):
                box['r'][sec] = ui.number(label, value=defaults[sec], min=0.0, max=30.0, step=0.01, format='%.2f') \
                    .props('dense').classes('w-full').mark(f'{side}-{sec}')

            with ui.card().classes('w-full p-0 gap-0 overflow-hidden').style(f'box-shadow: inset 0 3px 0 {col} !important;'):
                # Header: who plays, and in which lineup (a line in the team colour on top)
                with ui.element('div').classes('w-full px-4 pt-3 pb-2'):
                    ui.label(title).classes('tt-ctitle')
                    with ui.row().classes('w-full gap-2 no-wrap items-end'):
                        box['country'] = ui.select(COUNTRY_LIST, value=country_default, label='Country',
                                                   with_input=True).props('dense').classes('flex-grow min-w-0')
                        box['code'] = ui.input('Short name', value=country_code(country_default)).props('dense').classes('w-28')
                        box['form'] = ui.select(FORMATIONS, value=formation_default, label='Lineup',
                                                new_value_mode='add-unique').props('dense').classes('w-28')
                box['country'].on_value_change(lambda e: box['code'].set_value(country_code(e.value)))
                with ui.element('div').classes('w-full px-4 pt-2'):
                    box['label'] = ui.input('Name for the forum (optional)', placeholder='e.g. Nederland 3-5-2') \
                        .props('dense clearable').classes('w-full').mark(f'{side}-label')

                with ui.column().classes('w-full px-4 pt-2 pb-3 gap-2'):
                    section('Defence')
                    with ui.grid(columns=3).classes('w-full gap-2'):
                        rating('RD', 'Right'); rating('CD', 'Centre'); rating('LD', 'Left')

                    section('Midfield')
                    rating('MID', 'Midfield')
                    box['mid_rng'] = ui.label('').classes('text-xs text-gray-400 -mt-1').mark(f'{side}-mid-range')
                    # The ratings are the base (as entered = PIC, away/neutral); a loaded lineup remembers
                    # the attitude/venue it was calculated with, so nothing is counted twice.
                    box['seen'] = _Hidden('PIC (Play It Cool)')
                    box['seen_v'] = _Hidden('Away / neutral')
                    # 'As entered' is its own switch (Dec 2026): on = ratings from a match, used exactly as typed, and
                    # the attitude / venue choices are hidden (nothing to misread); off = pick attitude and venue.
                    box['ae'] = ui.switch('Ratings from a match (as entered)', value=False) \
                        .props('dense').classes('text-sm').mark(f'{side}-asentered') \
                        .tooltip('On: the ratings are used exactly as typed. Attitude, home and derby change nothing.')
                    box['ae_note'] = ui.label('🔒 Used exactly as typed').classes('text-xs text-gray-400 -mt-1')
                    with ui.row().classes('w-full items-center gap-2 flex-wrap') as att_row:
                        box['play'] = ui.toggle(ATT_TOGGLE, value='PIC (Play It Cool)') \
                            .props(f'dense no-caps unelevated toggle-color=tt{side} toggle-text-color=white') \
                            .classes(f'tt-toggle tt-{side} tt-att-noae').mark(f'{side}-attitude')
                        box['venue'] = ui.toggle(VENUE_TOGGLE, value='Away / neutral') \
                            .props(f'dense no-caps unelevated toggle-color=tt{side} toggle-text-color=white') \
                            .classes(f'tt-toggle tt-{side}').mark(f'{side}-venue')
                    box['att_row'] = att_row

                    def _as_entered_venue(_=None, box=box):
                        # 'As entered': the ratings are used exactly as typed, so the venue goes to the one without
                        # extra midfield and can't be changed until another attitude is picked (Dec 2026)
                        ae = box['play'].value == AS_ENTERED
                        if ae:
                            box['venue'].set_value('Away / neutral')
                            box['venue'].disable()
                        else:
                            box['venue'].enable()
                        if box['ae'].value != ae:
                            box['ae'].set_value(ae)
                        box['att_row'].set_visibility(not ae)
                        box['ae_note'].set_visibility(ae)

                    def _ae_switch(e, box=box):
                        if e.value and box['play'].value != AS_ENTERED:
                            box['play'].set_value(AS_ENTERED)
                        elif not e.value and box['play'].value == AS_ENTERED:
                            box['play'].set_value('PIC (Play It Cool)')
                    box['ae'].on_value_change(_ae_switch)
                    box['play'].on_value_change(_as_entered_venue)
                    _as_entered_venue()

                    def upd_mid_rng(_=None):
                        v = float(box['r']['MID'].value or 0)
                        if v <= 0:
                            box['mid_rng'].set_text('')
                            return
                        f = mid_factor(*eff_mid_settings(box))
                        lo, mid, hi = mid_range(v)
                        txt = trf('HT shows steps of 0.25: {} is really {}–{}, middle {}.', f'{v:.2f}', f'{lo:.2f}', f'{hi:.2f}', f'{mid:.2f}')
                        if abs(f - 1.0) > 1e-6:
                            a, b, c = mid_range(v, f)
                            txt += ' ' + trf('This match: {} · {} · {} (low · middle · high).', f'{a:.2f}', f'{b:.2f}', f'{c:.2f}')
                        box['mid_rng'].set_text(txt + ' ' + tr('(For information; the prediction uses the rating as entered.)'))
                    box['upd_mid_rng'] = upd_mid_rng
                    for _w in (box['r']['MID'], box['play'], box['venue']):
                        _w.on_value_change(upd_mid_rng)
                    upd_mid_rng()

                    section('Attack')
                    with ui.grid(columns=3).classes('w-full gap-2'):
                        rating('RA', 'Right'); rating('CA', 'Centre'); rating('LA', 'Left')

                    section('Tactic')
                    with ui.row().classes('w-full gap-2 no-wrap items-end'):
                        box['tac1'] = ui.select(TACTICS, value=tactic_default, label='Tactic').props('dense').classes('flex-grow min-w-0')
                        # Counter: share of counters. AIM/AOW: share of attacks moved. Pressing: chances broken up.
                        box['ca'] = ui.number('Tactic level', value=13, min=1, max=25, step=1).props('dense').classes('w-28')
                    box['ca'].bind_visibility_from(box['tac1'], 'value', backward=lambda v: v in LEVEL_TACTICS)
                    box['ca_info'] = ui.label('').classes('text-xs text-gray-400 -mt-1')
                    box['ca_info'].bind_visibility_from(box['tac1'], 'value', backward=lambda v: v == 'Counter')

                    def upd_ca_info(_=None):
                        mr = match_avg(*[[t['r'][x].value for x in SECTORS] for t in teams.values()]) if len(teams) == 2 else None
                        pct = counter_pct_from_level(box['ca'].value, counter_src.value, mr)
                        extra = f', match rating {mr:.1f}' if (mr and counter_src.value == 'nick') else ''
                        box['ca_info'].set_text(f"≈ {pct * 100:.1f}% of the opponent's missed chances become counters "
                                                f"({COUNTER_SOURCES[counter_src.value]}{extra})")
                    box['upd_ca_info'] = upd_ca_info
                    for _w in (box['ca'], box['tac1'], counter_src):
                        _w.on_value_change(upd_ca_info)
                    upd_ca_info()
                    with ui.grid(columns=2).classes('w-full gap-2') as ls_grid:
                        box['ls_sc'] = ui.number('Long-shot takers: avg scoring', value=LS_DEFAULT['ls_sc'], min=1, max=25, step=0.1).props('dense')
                        box['ls_sp'] = ui.number('Long-shot takers: avg set pieces', value=LS_DEFAULT['ls_sp'], min=1, max=25, step=0.1).props('dense')
                    ls_grid.bind_visibility_from(box['tac1'], 'value', backward=lambda v: v == 'Long Shots')

                    with ui.expansion('Set pieces · PNF · CD · PDIM · keeper', icon='sports_soccer', value=False) \
                            .classes('w-full').props('dense'):
                        with ui.grid(columns=3).classes('w-full gap-2'):
                            box['sp']['ISPOFF'] = ui.number('Indirect SP attack', value=SP_DEFAULT['ISPOFF'], step=0.25).props('dense')
                            box['sp']['ISPDEF'] = ui.number('Indirect SP defence', value=SP_DEFAULT['ISPDEF'], step=0.25).props('dense')
                            box['sp']['DIRSP'] = ui.number('Direct SP factor', value=SP_DEFAULT['DIRSP'], step=0.05, min=0, max=1,
                                                           placeholder='from data').props('dense clearable')
                        with ui.grid(columns=3).classes('w-full gap-2'):
                            box['sp']['N_PNF'] = ui.number('PNF', value=0, min=0, max=3, step=1, format='%d').props('dense')
                            box['sp']['N_CD'] = ui.number('CD', value=0, min=0, max=3, step=1, format='%d').props('dense')
                            box['sp']['N_PDIM'] = ui.number('PDIM', value=0, min=0, max=3, step=1, format='%d').props('dense')
                        with ui.grid(columns=2).classes('w-full gap-2'):
                            box['gk'] = ui.number('Keeper: keeping', value=GK_DEFAULT['gk'], min=1, max=25, step=0.1).props('dense')
                            box['gk_sp'] = ui.number('Keeper: set pieces', value=GK_DEFAULT['gk_sp'], min=1, max=25, step=0.1).props('dense')
                        ui.label('Filled in automatically when you load a lineup. The keeper only matters against Long Shots.') \
                            .classes('text-xs text-gray-400')

                    # Footer: what the calculation uses
                    with ui.row().classes('w-full items-center justify-between gap-2 mt-1 pt-2').style('border-top: 1px solid var(--tt-oline,#3B3B4D);'):
                        box['mid_used'] = ui.label('').classes('text-xs font-semibold').style(f'color: {col};')
                        box['hatstats'] = ui.label('').classes('text-xs text-gray-400')

            def load_from_lineup(choice=None):
                choice = choice or LAST_CALC
                if choice == LAST_CALC:
                    data = get_user_pref(user, 'lineup_ratings')
                else:
                    saved = get_saved_lineups(user).get(choice) or {}
                    ctx = saved.get('context', {})
                    data = {'ratings': saved.get('ratings', {}), 'formation': saved.get('formation'),
                            'tactic': ctx.get('tactic'), 'attitude': ctx.get('attitude'),
                            'location': ctx.get('location'), 'hatstats': saved.get('hatstats', 0)} if saved else None
                if data and choice != LAST_CALC:
                    data.update({k: saved.get(k) for k in ('isp', 'keeper', 'counts', 'taker') if saved.get(k) is not None})
                if not data or not data.get('ratings'):
                    ui.notify('No ratings for that lineup: calculate or save one in the Lineup Simulator first.', type='warning')
                    return
                for sec in SECTORS:
                    if sec in data['ratings']:
                        box['r'][sec].set_value(data['ratings'][sec])
                if data.get('formation'):
                    box['form'].set_value(data['formation'])
                if data.get('tactic') in TACTICS:
                    box['tac1'].set_value(data['tactic'])
                # The lineup ratings already include its attitude and venue: tell the predictor.
                if data.get('attitude') in ATTITUDES:
                    box['seen'].set_value(data['attitude'])
                    box['play'].set_value(data['attitude'])
                # Set pieces, keeper and special events of the lineup
                if data.get('isp'):
                    box['sp']['ISPOFF'].set_value(data['isp'].get('att'))
                    box['sp']['ISPDEF'].set_value(data['isp'].get('def'))
                if data.get('keeper'):
                    box['gk'].set_value(data['keeper'].get('gk'))
                    box['gk_sp'].set_value(data['keeper'].get('sh'))
                if data.get('counts'):
                    for k in ('PNF', 'CD', 'PDIM'):
                        box['sp'][f'N_{k}'].set_value(int(data['counts'].get(k, 0)))
                venue = {'Home': 'Home', 'Derby': 'Derby', 'Away': 'Away / neutral', 'Away / neutral': 'Away / neutral'}.get(data.get('location'))
                if venue:
                    box['seen_v'].set_value(venue)
                    box['venue'].set_value(venue)
                ui.notify(f"📥 Loaded {data.get('formation', '')} lineup ratings (HatStats {data.get('hatstats', 0):.0f}). "
                          'They already include the tactic penalty.',
                          type='positive')
            box['load_lineup'] = load_from_lineup        # used by the bar at the top

            def upd_mid(_=None):
                # Everything that changes the entered ratings: attitude/venue (midfield) and,
                # with the switch on, the tactic penalty (e.g. Counter MID ×0.93, AIM RD/LD ×0.86).
                tm = get_tactic_mults(box['tac1'].value, sp_src.value) if apply_tac.value else (1.0,) * 7
                mf = mid_factor(*eff_mid_settings(box))
                parts = []
                for i, sec in enumerate(SECTORS):
                    f = tm[i] * (mf if sec == 'MID' else 1.0)
                    if abs(f - 1) > 1e-9:
                        parts.append(f"{sec} {float(box['r'][sec].value or 0) * f:.2f} (×{f:.3f})")
                box['used_txt'] = ', '.join(parts) if parts else 'as entered'
                box['mid_used'].set_text('Used in calculation: ' + box['used_txt'])
                box['hatstats'].set_text(f"HatStats (as entered): {hatstats({s: float(box['r'][s].value or 0) for s in SECTORS}):.1f}")
                refresh_summary()
            for k in ('seen', 'play', 'seen_v', 'venue', 'tac1'):
                box[k].on_value_change(upd_mid)
            for sec in SECTORS:
                box['r'][sec].on_value_change(upd_mid)
            apply_tac.on_value_change(upd_mid)
            sp_src.on_value_change(upd_mid)      # SP-Nick / SP-Sheet: HTPL's or Hattrick's tactic penalty
            upd_mid()
            return box

        with ui.column().classes('w-full gap-3 mb-4'):
            with ui.grid(columns=2).classes('w-full gap-4 grid-cols-1 md:grid-cols-2'):
                with ui.column().classes('w-full min-w-0'):
                    my = team_inputs('Your team', MY_DEFAULT, 'Normal', '3-5-2',   # both teams start 3-5-2, PIC, Normal (Dec 2026)
                                     'Netherlands' if 'Netherlands' in COUNTRY_LIST else COUNTRY_LIST[0], side='us')
                with ui.column().classes('w-full min-w-0'):
                    opp = team_inputs('Opponent', OPP_DEFAULT, 'Normal', '3-5-2',
                                      'Czech Republic' if 'Czech Republic' in COUNTRY_LIST else COUNTRY_LIST[0], side='opp')
            teams.update(my=my, opp=opp)
            for _b in (my, opp):
                for _sec in SECTORS:
                    _b['r'][_sec].on_value_change(lambda e: [t['upd_ca_info']() for t in teams.values()])
                _b['upd_ca_info']()
            for b in (my, opp):
                b['code'].on_value_change(lambda e: refresh_summary())
            refresh_summary()

            # (Nov 2026: each team's venue is free; choosing one no longer changes the other's)

            sim_results = ui.column().classes('w-full mt-4')

            def both_avg():
                return match_avg([my['r'][x].value for x in SECTORS], [opp['r'][x].value for x in SECTORS])

            def opp_team():
                return (build_team({s: opp['r'][s].value for s in SECTORS}, opp['tac1'].value, eff_mid_settings(opp)[0],
                                   eff_mid_settings(opp)[1], apply_tac.value, {k: v.value for k, v in opp['sp'].items()},
                                   eff_mid_settings(opp)[2], eff_mid_settings(opp)[3], sp_src.value),
                        tactic_flags(opp['tac1'].value, opp['ca'].value, (opp['ls_sc'].value, opp['ls_sp'].value),
                                     (my['gk'].value, my['gk_sp'].value), counter_src.value, both_avg(), sp_src.value,
                                     opp['form'].value))

            def my_team(tactic):
                return (build_team({s: my['r'][s].value for s in SECTORS}, tactic, eff_mid_settings(my)[0],
                                   eff_mid_settings(my)[1], apply_tac.value, {k: v.value for k, v in my['sp'].items()},
                                   eff_mid_settings(my)[2], eff_mid_settings(my)[3], sp_src.value),
                        tactic_flags(tactic, my['ca'].value, (my['ls_sc'].value, my['ls_sp'].value),
                                     (opp['gk'].value, opp['gk_sp'].value), counter_src.value, both_avg(), sp_src.value,
                                     my['form'].value))

            def cc(box):
                return (box['code'].value or '').strip() or country_code(box['country'].value)

            def describe(box):
                """The team's name in the result and the forum copy: what you typed under 'Name for the forum', else
                country, lineup, tactic, attitude and venue ('As entered' left out)."""
                own = (box['label'].value or '').strip() if box.get('label') is not None else ''
                if own:
                    return own
                venue = {'Home': ', home', 'Derby': ', derby'}.get(box['venue'].value, '')
                parts = [box['tac1'].value] + ([] if box['play'].value == AS_ENTERED else [ATT_SHORT[box['play'].value]])
                return f"{cc(box)} {box['form'].value or '?'} ({', '.join(parts)}{venue})"

            def run_sim():
                sim_results.clear()
                o_team, o_flags = opp_team()
                with sim_results:
                    with ui.grid(columns=2).classes('w-full gap-4 grid-cols-1 md:grid-cols-2'):
                        for tac in [my['tac1'].value]:
                            m_team, m_flags = my_team(tac)
                            res, w, d, l = predict(m_team, m_flags, o_team, o_flags)
                            delta = res['goals_nl'] - res['goals_o']
                            with ui.card().classes('p-4'):
                                ui.label(f'{describe(my)}  vs  {describe(opp)}').classes('font-bold text-lg mb-1')
                                us_c, op_c = cc(my), cc(opp)
                                ui.label(f"{us_c} goals: {res['goals_nl']:.2f}").classes('text-cyan-400 font-semibold')
                                ui.label(f"{op_c} goals: {res['goals_o']:.2f}").classes('text-rose-400 font-semibold')
                                ui.label(f'Δ {delta:+.2f}').classes('font-bold').style(f'color: {delta_color(delta)};')
                                ui.label(f'{us_c} win {w*100:.1f}% · Draw {d*100:.1f}% · {op_c} win {l*100:.1f}%').classes('text-sm mt-1')
                                ui.label(f"Possession {us_c}: {res['possession_nl']*100:.1f}%").classes('text-gray-400 text-sm')
                                # the Boxplot (BETA) page shows the goal spread of this match
                                try:
                                    set_user_pref(user, 'boxplot_match', {
                                        'us': m_team, 'us_flags': m_flags, 'opp': o_team, 'opp_flags': o_flags,
                                        'us_name': my['country'].value or us_c, 'opp_name': opp['country'].value or op_c,
                                        'desc': f'{describe(my)}  vs  {describe(opp)}'})
                                except Exception:
                                    pass
                                ui.button('📦 Boxplot (BETA)', on_click=lambda: ui.navigate.to('/boxplot')) \
                                    .props('dense outline no-caps').classes('mt-2')

                    # Ratings actually used (after attitude / venue / tactic adjustments)
                    def used_cells(box, team):
                        cells, notes = [], []
                        for sec in SECTORS:
                            entered, used = float(box['r'][sec].value or 0), team[sec]
                            if abs(used - entered) > 0.005:
                                cells.append(f'{used:.2f}*')
                                notes.append(f'{sec} {entered:.2f} → {used:.2f} (×{used / entered:.3f})' if entered else sec)
                            else:
                                cells.append(f'{used:.2f}')
                        return cells, notes
                    my_cells, my_notes = used_cells(my, m_team)
                    op_cells, op_notes = used_cells(opp, o_team)
                    with ui.card().classes('w-full p-4 mt-2'):
                        ui.label('Ratings used in this prediction').classes('text-sm font-semibold mb-1')
                        rows = [dict(Team=f'{us_c} {my["form"].value or ""}', **dict(zip(SECTORS, my_cells))),
                                dict(Team=f'{op_c} {opp["form"].value or ""}', **dict(zip(SECTORS, op_cells)))]
                        ui.table(columns=[{'name': c, 'label': c, 'field': c, 'align': 'left'} for c in ['Team'] + SECTORS],
                                 rows=rows).classes('w-full').props('dense flat')
                        notes = [f'{us_c}: ' + ', '.join(my_notes)] if my_notes else []
                        notes += [f'{op_c}: ' + ', '.join(op_notes)] if op_notes else []
                        ui.label(('* adjusted from what you entered — ' + ' | '.join(notes)) if notes
                                 else 'No adjustments — the ratings are used exactly as entered.'
                                 ).classes('text-xs text-gray-400 mt-1')

                    lines = [
                        f'[b]Score prediction: {describe(my)} vs {describe(opp)}[/b]',
                        '[table]',
                        ht_row([''] + SECTORS, header=True),
                        ht_row([f'[b]{us_c}[/b] {my["form"].value or ""}'] + my_cells),
                        ht_row([f'[b]{op_c}[/b] {opp["form"].value or ""}'] + op_cells),
                        '[/table]',
                    ] + ([f'[i]* adjusted: ' + ' | '.join(notes) + '[/i]'] if notes else []) + [
                        '[table]',
                        ht_row([us_c, op_c, 'Δ', f'{us_c} win', 'Draw', f'{op_c} win', f'Possession {us_c}'], header=True),
                        ht_row([f"{res['goals_nl']:.2f}", f"{res['goals_o']:.2f}", f'[b]{delta:+.2f}[/b]',
                                f'{w*100:.1f}%', f'{d*100:.1f}%', f'{l*100:.1f}%', f"{res['possession_nl']*100:.1f}%"]),
                        '[/table]',
                    ]
                    markup_block('\n'.join(lines), 'Prediction')

                    # Midfield range (informative): HT shows ratings in steps of 0.25
                    def rng_row(box, team):
                        shown = float(box['r']['MID'].value or 0)
                        f = team['MID'] / shown if shown else 1.0
                        lo, mid, hi = mid_range(shown)
                        a, b, c = mid_range(shown, f)
                        return [f'{shown:.2f}', f'{lo:.2f}–{hi:.2f}', f'{mid:.2f}', f'{a:.2f} · {b:.2f} · {c:.2f}'], (b / team['MID'] if team['MID'] else 1.0)
                    my_rng, my_k = rng_row(my, m_team)
                    op_rng, op_k = rng_row(opp, o_team)
                    m_mid, o_mid = dict(m_team), dict(o_team)
                    m_mid['MID'] *= my_k; o_mid['MID'] *= op_k
                    r_mid, w_m, d_m, l_m = predict(m_mid, m_flags, o_mid, o_flags)
                    rng_hdr = ['', tr('HT shows'), tr('Really'), tr('Middle'), tr('This match: low · middle · high')]
                    mid_line = trf('Both midfields at the middle: {} – {}, {} win {} · draw {} · {} win {}',
                                   f"{r_mid['goals_nl']:.2f}", f"{r_mid['goals_o']:.2f}", us_c, f'{w_m * 100:.1f}%',
                                   f'{d_m * 100:.1f}%', op_c, f'{l_m * 100:.1f}%')
                    with ui.card().classes('w-full p-4 mt-2').mark('pred-mid-range'):
                        ui.label(tr('Midfield range (for information)')).classes('text-sm font-semibold mb-1')
                        ui.table(columns=[{'name': str(i), 'label': h, 'field': str(i), 'align': 'left'} for i, h in enumerate(rng_hdr)],
                                 rows=[dict(zip(map(str, range(5)), [describe(my)] + my_rng)),
                                       dict(zip(map(str, range(5)), [describe(opp)] + op_rng))]).classes('w-full').props('dense flat')
                        ui.label(mid_line).classes('text-sm mt-1').mark('pred-mid-range-result')
                        ui.label(tr('HT shows ratings in steps of 0.25, so the real midfield can be up to 0.24 higher. '
                                    'The prediction above uses the ratings as entered.')).classes('text-xs text-gray-400 mt-1')
                    markup_block('\n'.join([
                        f"[b]{tr('Midfield range (for information)')}: {describe(my)} vs {describe(opp)}[/b]", '[table]',
                        ht_row(rng_hdr, header=True), ht_row([describe(my)] + my_rng), ht_row([describe(opp)] + op_rng),
                        '[/table]', mid_line]), tr('Midfield range'))

                    # Ball possession and how the chances are shared: the base the goals are worked out from
                    def chance_cells(chances, split, poss):
                        side, centre = split
                        return [f'{poss * 100:.1f}%', f'{chances:.2f}', f'{chances * side:.2f}', f'{chances * centre:.2f}',
                                f'{chances * side:.2f}']
                    hdr = ['', 'Possession', 'Chances (of 10)', 'Left', 'Centre', 'Right']
                    my_ch = chance_cells(res['chances_nl'], res['split_nl'], res['possession_nl'])
                    op_ch = chance_cells(res['chances_o'], res['split_o'], res['possession_o'])
                    with ui.card().classes('w-full p-4 mt-2'):
                        ui.label('Ball possession and chances').classes('text-sm font-semibold mb-1')
                        ui.table(columns=[{'name': str(i), 'label': h, 'field': str(i), 'align': 'left'} for i, h in enumerate(hdr)],
                                 rows=[dict(zip(map(str, range(6)), [describe(my)] + my_ch)),
                                       dict(zip(map(str, range(6)), [describe(opp)] + op_ch))]) \
                            .classes('w-full').props('dense flat').mark('pred-chances-table')
                        ui.label('Chances follow the midfields ((MID − 0.75)³), then split over left / centre / right by '
                                 'tactic; set pieces and counters come on top.').classes('text-xs text-gray-400 mt-1')
                    markup_block('\n'.join([
                        f'[b]Ball possession and chances: {describe(my)} vs {describe(opp)}[/b]', '[table]',
                        ht_row(hdr, header=True), ht_row([describe(my)] + my_ch), ht_row([describe(opp)] + op_ch),
                        '[/table]']), 'Possession and chances')

            with ui.row().classes('items-center gap-3 mt-4'):
                ui.button('🚀 Run prediction', on_click=run_sim, color=None).classes('tt-goldbtn')

                def _test_box():
                    import page_boxplot
                    page_boxplot.store_test_match(user)
                    ui.navigate.to('/boxplot')
                ui.button('🧪 Boxplot test match', on_click=_test_box).props('outline no-caps')

        # ── Weighted lineup mix ──────────────────────────────────────────────
        with ui.card().classes('w-full p-4'):
            ui.label("📊 Opponent's possible lineups vs your team").classes('text-md font-semibold mb-1')
            ui.label('Weight = how likely the lineup is (e.g. 50 / 40 / 10); W.AVG = expected outcome over all of them.'
                     ).classes('text-xs text-gray-400 mb-2')

            mix_rows = [
                {'w': 50, 'name': '2-5-3', **OPP_DEFAULT, 'tac': 'Normal', 'seen': 'PIC', 'seen_v': 'Away / neutral', 'play': 'PIC', 'ca': 13},
                {'w': 40, 'name': '3-4-3', **OPP_DEFAULT, 'tac': 'Normal', 'seen': 'PIC', 'seen_v': 'Away / neutral', 'play': 'PIC', 'ca': 13},
                {'w': 10, 'name': '3-5-2', **OPP_DEFAULT, 'tac': 'Normal', 'seen': 'PIC', 'seen_v': 'Away / neutral', 'play': 'PIC', 'ca': 13},
            ]

            def bind(row, key, cast=None, after=None):
                def handler(e):
                    row[key] = cast(e.value) if (cast and e.value is not None) else e.value
                    if after:
                        after()
                return handler

            def row_mid_text(row):
                tm = get_tactic_mults(row['tac'], sp_src.value) if apply_tac.value else (1.0,) * 7
                mf = mid_factor(ATT_LONG[row['seen']], ATT_LONG[row['play']], row.get('seen_v', 'Away / neutral'),
                                opp['venue'].value)
                parts = []
                for i, sec in enumerate(SECTORS):
                    f = tm[i] * (mf if sec == 'MID' else 1.0)
                    if abs(f - 1) > 1e-9:
                        parts.append(f'{sec} {float(row[sec] or 0) * f:.2f} (×{f:.3f})')
                return 'Used in calculation: ' + (', '.join(parts) if parts else 'as entered')

            @ui.refreshable
            def render_rows():
                o_col, o_dark = TEAM_COLORS['opp']
                with ui.grid(columns=2).classes('w-full gap-3 grid-cols-1 md:grid-cols-2'):
                    for idx, row in enumerate(mix_rows):
                        with ui.card().classes('w-full p-0 gap-0 overflow-hidden').style(f'box-shadow: inset 0 3px 0 {o_col} !important;'):
                            mid_lbl = ui.label('')
                            upd = (lambda r=row, lbl=mid_lbl: lbl.set_text(row_mid_text(r)))
                            # Header: how likely, which lineup, which tactic
                            with ui.element('div').classes('w-full px-3 pt-2 pb-2'):
                                with ui.row().classes('w-full gap-2 no-wrap items-end'):
                                    ui.number('Weight %', value=row['w'], min=0, step=5, on_change=bind(row, 'w', float)) \
                                        .props('dense').classes('w-20')
                                    ui.input('Lineup', value=row['name'], on_change=bind(row, 'name')).props('dense').classes('flex-grow min-w-0')
                                    tac_sel = ui.select(TACTICS, value=row['tac'], label='Tactic',
                                                        on_change=bind(row, 'tac', None, lambda: render_rows.refresh())) \
                                        .props('dense').classes('w-32')
                                    ui.number('Level', value=row['ca'], min=1, max=25, step=1, on_change=bind(row, 'ca', float)) \
                                        .props('dense').classes('w-16') \
                                        .bind_visibility_from(tac_sel, 'value', backward=lambda v: v in LEVEL_TACTICS)

                                    def remove(i=idx):
                                        mix_rows.pop(i)
                                        render_rows.refresh()
                                    ui.button(icon='delete', on_click=remove).props('flat round dense') \
                                        .style('color: var(--tt-white,#FFFFFF);')
                            with ui.column().classes('w-full px-3 pt-2 pb-2 gap-1'):
                                def mix_rating(sec, label):
                                    ui.number(label, value=row[sec], min=0.0, max=30.0, step=0.01, format='%.2f',
                                              on_change=bind(row, sec, float, upd)).props('dense').classes('w-full')

                                def mix_section(name):
                                    ui.label(name).classes('text-xs font-bold uppercase').style(f'color: {o_col}; letter-spacing: 0.12em;')
                                mix_section('Defence')
                                with ui.grid(columns=3).classes('w-full gap-2'):
                                    mix_rating('RD', 'Right'); mix_rating('CD', 'Centre'); mix_rating('LD', 'Left')
                                mix_section('Midfield')
                                with ui.row().classes('w-full gap-2 no-wrap items-center'):
                                    with ui.element('div').classes('flex-grow min-w-0'):
                                        mix_rating('MID', 'Midfield')
                                    ui.toggle({k: k for k in ATT_LONG if k != AS_ENTERED}, value=row['play'], on_change=bind(row, 'play', None, upd)) \
                                        .props('dense no-caps unelevated toggle-color=ttopp toggle-text-color=white') \
                                        .classes('tt-toggle tt-opp')
                                mix_section('Attack')
                                with ui.grid(columns=3).classes('w-full gap-2'):
                                    mix_rating('RA', 'Right'); mix_rating('CA', 'Centre'); mix_rating('LA', 'Left')
                                with ui.grid(columns=2).classes('w-full gap-2') as ls_row:
                                    ui.number('LS scoring', value=row.get('ls_sc', LS_DEFAULT['ls_sc']), min=1, max=25, step=0.1,
                                              on_change=bind(row, 'ls_sc', float)).props('dense')
                                    ui.number('LS set pieces', value=row.get('ls_sp', LS_DEFAULT['ls_sp']), min=1, max=25, step=0.1,
                                              on_change=bind(row, 'ls_sp', float)).props('dense')
                                ls_row.bind_visibility_from(tac_sel, 'value', backward=lambda v: v == 'Long Shots')
                                # Footer: what's used, and a shortcut to copy the opponent card above
                                with ui.row().classes('w-full items-center justify-between gap-2 mt-1 pt-1 no-wrap') \
                                        .style('border-top: 1px solid var(--tt-oline,#3B3B4D);'):
                                    mid_lbl.move(target_container=ui.element('div').classes('min-w-0'))
                                    mid_lbl.classes('text-xs font-semibold').style(f'color: {o_col};')

                                    def fill_from_opp(r=row):
                                        for sec in SECTORS:
                                            r[sec] = float(opp['r'][sec].value or 0)
                                        render_rows.refresh()
                                    ui.button('Use opponent card', on_click=fill_from_opp).props('flat dense no-caps') \
                                        .style(f'color: {o_col};')
                            upd()
            render_rows()
            opp['venue'].on_value_change(lambda e: render_rows.refresh())
            apply_tac.on_value_change(lambda e: render_rows.refresh())

            mix_result_area = ui.column().classes('w-full mt-4')

            def calculate_mix():
                mix_result_area.clear()
                if not mix_rows:
                    ui.notify('Add at least one lineup row.', type='warning')
                    return
                seen, dupes = {}, []
                for row in mix_rows:
                    key = tuple(round(float(row[s] or 0), 2) for s in SECTORS)
                    if key in seen:
                        dupes.append(f"{row['name']} = {seen[key]}")
                    else:
                        seen[key] = row['name']
                if dupes:
                    ui.notify('⚠️ Same ratings entered for: ' + '; '.join(dupes)
                              + '. Enter each lineup\'s own ratings, otherwise the results are identical.',
                              type='warning', timeout=8000, multi_line=True)
                results, mix_store = [], []
                for row in mix_rows:
                    r_team = build_team({s: row[s] for s in SECTORS}, row['tac'], ATT_LONG[row['seen']],
                                        ATT_LONG[row['play']], apply_tac.value,
                                        {k: v.value for k, v in opp['sp'].items()},
                                        row.get('seen_v', 'Away / neutral'), opp['venue'].value, sp_src.value)
                    r_flags = tactic_flags(row['tac'], row['ca'], (row.get('ls_sc', LS_DEFAULT['ls_sc']), row.get('ls_sp', LS_DEFAULT['ls_sp'])),
                                           (my['gk'].value, my['gk_sp'].value), counter_src.value,
                                           match_avg([my['r'][x].value for x in SECTORS], [row[x] for x in SECTORS]), sp_src.value,
                                           re.search(r'\b\d-\d-\d\b', row.get('name') or '') and
                                           re.search(r'\b\d-\d-\d\b', row['name']).group(0))   # formation in the row's name
                    us, us_flags = my_team(my['tac1'].value)
                    res, w, d, l = predict(us, us_flags, r_team, r_flags)
                    mix_store.append({'name': row['name'], 'weight': float(row['w'] or 0),
                                      'us': us, 'us_flags': us_flags, 'opp': r_team, 'opp_flags': r_flags})
                    results.append({'Weight': float(row['w'] or 0), 'Lineup': row['name'],      # just the name you typed
                                    'MID': r_team['MID'],
                                    'Us': res['goals_nl'], 'Opp': res['goals_o'],
                                    'Δ': res['goals_nl'] - res['goals_o'],
                                    'Win%': w * 100, 'Draw%': d * 100, 'Loss%': l * 100})

                try:
                    set_user_pref(user, 'boxplot_mix', {'rows': mix_store, 'us_name': my['country'].value or cc(my),
                                                        'opp_name': opp['country'].value or cc(opp)})
                except Exception:
                    pass
                df = pd.DataFrame(results)
                total_w = df['Weight'].sum()
                if total_w > 0:
                    w_norm = df['Weight'] / total_w
                    avg_row = {'Weight': 100.0, 'Lineup': 'W.AVG'}
                    for c in ['Us', 'Opp', 'Δ', 'Win%', 'Draw%', 'Loss%']:
                        avg_row[c] = (df[c] * w_norm).sum()
                    df['Weight'] = df['Weight'] / total_w * 100
                    df = pd.concat([df, pd.DataFrame([avg_row])], ignore_index=True)

                disp = df.copy()
                disp['Weight'] = disp['Weight'].map(lambda v: f'{v:.0f}%')
                disp['MID'] = disp['MID'].map(lambda v: '' if pd.isna(v) else f'{v:.2f}')
                disp['Us'] = disp['Us'].map(lambda v: f'{v:.2f}')
                disp['Opp'] = disp['Opp'].map(lambda v: f'{v:.2f}')
                disp['Δ'] = [f'{v:+.3f}' if lu == 'W.AVG' else f'{v:+.2f}' for v, lu in zip(df['Δ'], df['Lineup'])]
                for c in ['Win%', 'Draw%', 'Loss%']:
                    disp[c] = disp[c].map(lambda v: f'{v:.1f}%')
                cols = ['Weight', 'Lineup', 'MID', 'Us', 'Opp', 'Δ', 'Win%', 'Draw%', 'Loss%']
                us_c, op_c = cc(my), cc(opp)
                labels = {'Weight': 'Weight', 'Lineup': f'{op_c} lineup', 'MID': f'{op_c} MID used', 'Us': us_c, 'Opp': op_c, 'Δ': 'Δ',
                          'Win%': f'{us_c} win', 'Draw%': 'Draw', 'Loss%': f'{op_c} win'}
                with mix_result_area:
                    ui.label(f'{describe(my)}  vs  {op_c} lineups').classes('text-sm text-gray-400 mb-1')
                    ui.table(columns=[{'name': c, 'label': labels[c], 'field': c, 'align': 'left'} for c in cols],
                             rows=disp[cols].to_dict('records')).classes('w-full').props('dense flat')

                    # Our team first: lineup and its ratings (as Hattrick shows them), then the weighted table
                    # (the name you typed for the forum, else lineup, attitude, tactic and venue: 'As entered' left out)
                    own = (my['label'].value or '').strip() if my.get('label') is not None else ''
                    head = own or (f'{us_c}: ' + ', '.join([my['form'].value or '?']
                                   + ([] if my['play'].value == AS_ENTERED else [ATT_SHORT.get(my['play'].value, my['play'].value)])
                                   + [my['tac1'].value]) + {'Home': ', Home', 'Derby': ', Derby'}.get(my['venue'].value, ''))
                    lines = [f'[b]{head}[/b]', '[table]']
                    for sec in SECTORS:
                        v = float(my['r'][sec].value or 0)
                        lines.append(ht_row([SECTOR_NAMES[sec], rating_text(v), f'{v:.2f}']))
                    lines += ['[/table]', '', f'[b]{describe(my)} vs {op_c} lineups[/b]', '[table]',
                              ht_row([labels[c] for c in cols], header=True)]
                    for rec in disp[cols].to_dict('records'):
                        lines.append(ht_row([rec[c] for c in cols]))    # (W.AVG not bold: it isn't the main value)
                    lines.append('[/table]')
                    markup_block('\n'.join(lines), 'Weighted table')

            # Results already on screen follow the switch straight away.
            def rerun_shown(_=None):
                if sim_results.default_slot.children:
                    run_sim()
                if mix_result_area.default_slot.children:
                    calculate_mix()
            apply_tac.on_value_change(rerun_shown)
            counter_src.on_value_change(rerun_shown)
            sp_src.on_value_change(rerun_shown)

            with ui.row().classes('gap-4 mt-2'):
                def add_row():
                    mix_rows.append({'w': 0, 'name': f'Lineup {len(mix_rows) + 1}', **OPP_DEFAULT,
                                     'tac': 'Normal', 'seen': 'PIC', 'seen_v': 'Away / neutral', 'play': 'PIC', 'ca': 13})
                    render_rows.refresh()
                ui.button('➕ Add lineup', on_click=add_row).props('outline')
                ui.button('🚀 Calculate weighted mix', on_click=calculate_mix, color=None).classes('tt-goldbtn')

            # ── Save / load predictions ──────────────────────────────────────
            TEAM_FIELDS = ('country', 'code', 'form', 'play', 'venue', 'tac1', 'ca', 'ls_sc', 'ls_sp', 'gk', 'gk_sp')

            def team_state(b):
                d = {k: b[k].value for k in TEAM_FIELDS if k in b}
                d['r'] = {sec: b['r'][sec].value for sec in SECTORS}
                d['sp'] = {k: w.value for k, w in b['sp'].items()}
                d['seen'], d['seen_v'] = b['seen'].value, b['seen_v'].value   # what the ratings are based on
                return d

            def apply_team(b, d):
                for k in TEAM_FIELDS:                     # country before its short name
                    if k in b and d.get(k) is not None:
                        b[k].set_value(d[k])
                for sec, v in (d.get('r') or {}).items():
                    if sec in b['r'] and v is not None:
                        b['r'][sec].set_value(v)
                for k, v in (d.get('sp') or {}).items():
                    if k in b['sp'] and v is not None:
                        b['sp'][k].set_value(v)
                if d.get('seen'):
                    b['seen'].set_value(d['seen'])
                if d.get('seen_v'):
                    b['seen_v'].set_value(d['seen_v'])

            def collect():
                return {'version': 1, 'apply_tac': apply_tac.value, 'counter_src': counter_src.value, 'sp_src': sp_src.value,
                        'us': team_state(my), 'opp': team_state(opp),
                        'mix': [dict(r) for r in mix_rows]}

            def saved_names():
                return list(get_saved_predictions(user).keys())

            def fill_from_paste(box, t):
                """One pasted team into one side: ratings and set pieces as played (As entered), tactic and level."""
                for sec in SECTORS:
                    box['r'][sec].set_value(t[sec])
                box['sp']['ISPDEF'].set_value(t['ISPDEF'])
                box['sp']['ISPOFF'].set_value(t['ISPOFF'])
                box['tac1'].set_value(t['tactic'] if t['tactic'] in TACTICS else 'Normal')
                if t.get('tactic_level'):
                    box['ca'].set_value(t['tactic_level'])
                box['ae'].set_value(True)              # the match ratings already hold attitude, venue and tactic
                try:
                    from ht_engine import normalize_nationality as _nn
                    c = _nn(t['name'])
                    if c in COUNTRY_LIST:
                        box['country'].set_value(c)
                except Exception:
                    pass

            with save_bar:
                BTN = 'width: 96px; height: 40px; background-color: %s; color: white;' % ACCENT
                with ui.grid(columns=2).classes('w-full gap-x-8 gap-y-2 grid-cols-1 md:grid-cols-2'):
                    # Left: load a lineup from the Lineup Simulator into one of the teams
                    with ui.column().classes('w-full gap-2'):
                        tt_section('Load a lineup')
                        with ui.row().classes('w-full items-center gap-2 no-wrap'):
                            lu_sel = ui.select(lineup_choices(), value=LAST_CALC, label='From the Lineup Simulator',
                                               with_input=True).props('dense').classes('flex-1 min-w-0')
                            lu_sel.on('focus', lambda: lu_sel.set_options(lineup_choices(), value=lu_sel.value))

                            def do_load_lineup():
                                (my if lu_target.value == 'us' else opp)['load_lineup'](lu_sel.value)
                            ui.button('📥 Load', on_click=do_load_lineup).props('dense no-caps unelevated') \
                                .style(BTN).mark('load-lineup')
                        with ui.row().classes('w-full items-center gap-2 no-wrap').style('min-height: 40px;'):
                            ui.label('Into').classes('text-sm text-gray-400')
                            lu_target = ui.toggle({'us': 'Your team', 'opp': 'Opponent'}, value='us') \
                                .props('dense no-caps unelevated toggle-color=ttus toggle-text-color=white') \
                                .classes('tt-toggle tt-us').mark('load-target')

                    # Right: saved predictions (both teams + the opponent's lineup mix)
                    with ui.column().classes('w-full gap-2'):
                        tt_section('Saved predictions')
                        with ui.row().classes('w-full items-center gap-2 no-wrap'):
                            pred_sel = ui.select(saved_names(), label='Saved prediction', with_input=True) \
                                .props('dense').classes('flex-1 min-w-0')

                            def do_load():
                                name = pred_sel.value
                                data = get_saved_predictions(user).get(name) if name else None
                                if not data:
                                    ui.notify('Choose a saved prediction first.', type='warning')
                                    return
                                apply_tac.set_value(bool(data.get('apply_tac', False)))
                                if data.get('counter_src') in COUNTER_SOURCES:
                                    counter_src.set_value(data['counter_src'])
                                if data.get('sp_src') in SP_SOURCES:
                                    sp_src.set_value(data['sp_src'])
                                apply_team(my, data.get('us') or {})
                                apply_team(opp, data.get('opp') or {})
                                if data.get('mix') is not None:
                                    mix_rows[:] = [_drop_as_entered(dict(r), data.get('opp', {}).get('venue')) for r in data['mix']]
                                    render_rows.refresh()
                                pred_name.set_value(name)
                                ui.notify(f'Loaded "{name}" (saved {data.get("saved_at", "")}).', type='positive')
                            ui.button('📂 Load', on_click=do_load).props('dense no-caps unelevated') \
                                .style(BTN).mark('load-prediction')

                            def do_delete():
                                name = pred_sel.value
                                if not name:
                                    return
                                delete_saved_prediction(user, name)
                                pred_sel.set_options(saved_names(), value=None)
                                ui.notify(f'Deleted "{name}".')
                            ui.button(icon='delete', on_click=do_delete).props('flat round dense color=grey') \
                                .classes('w-8').mark('delete-prediction')
                        with ui.row().classes('w-full items-center gap-2 no-wrap'):
                            pred_name = ui.input('Save as', placeholder='e.g. NL – SUI, Pernaug lineups') \
                                .props('dense').classes('flex-1 min-w-0')

                            def do_save():
                                name = (pred_name.value or '').strip()
                                if not name:
                                    ui.notify('Give the prediction a name first.', type='warning')
                                    return
                                save_prediction(user, name, collect())
                                pred_sel.set_options(saved_names(), value=name)
                                ui.notify(f'Saved "{name}": both teams and the opponent\'s lineup mix.', type='positive')
                            ui.button('💾 Save', on_click=do_save).props('dense no-caps unelevated') \
                                .style(BTN).mark('save-prediction')
                            ui.element('div').classes('w-8')   # room of the bin icon above, so the buttons line up

        # ── Match view tab ───────────────────────────────────────────────────
        with page_col:
            match_col = ui.column().classes('w-full gap-3').mark('match-view')
        match_col.set_visibility(False)

        # ── Analyze match tab (Dec 2026): paste Hattrick's rating tables of a played match, then calculate ─────────
        with page_col:
            an_col = ui.column().classes('w-full gap-3').mark('analyze-match')
        an_col.set_visibility(False)
        an_st = {'teams': [], 'swap': False, 'auto': False}
        with an_col:
            with tt_card('📋 Analyze match'):
                ui.label('Paste the rating tables of a match (Hattrick match page, forum format, English or Dutch).') \
                    .classes('text-sm text-gray-400')
                an_area = ui.textarea(placeholder='[table][tr][th][matchid=...][/th][th colspan=2]Team [teamid=...][/th][/tr] ...') \
                    .props('outlined').classes('w-full').style('font-family: monospace; font-size: 12px;').mark('paste-area')
                an_info = ui.label('').classes('text-sm').style('white-space: pre-line;').mark('paste-info')
                with ui.row().classes('w-full gap-2'):
                    ui.button('⇄ Swap teams', on_click=lambda: an_swap()).props('flat no-caps').mark('paste-swap')
                    an_ok = ui.button('🚀 Calculate', on_click=lambda: an_calc(), color=None).classes('tt-goldbtn').mark('paste-apply')
                an_res = ui.column().classes('w-full gap-2').mark('analyze-result')

        def an_pair():
            ts = an_st['teams']
            if len(ts) == 2 and an_st['swap']:
                return ts[1], ts[0]
            return (ts[0] if ts else None), (ts[1] if len(ts) > 1 else None)

        def an_show(_=None):
            an_st['teams'] = parse_match_ratings(an_area.value or '')
            ts = an_st['teams']
            if len(ts) == 2 and not an_st['auto']:
                an_st['auto'] = True        # your team: the Netherlands side when it is in the paste
                an_st['swap'] = ts[1]['name'].strip().lower() in ('nederland', 'netherlands', 'holland')
            if not ts:
                an_info.set_text('No rating table found yet.' if (an_area.value or '').strip() else '')
                return
            fmt = lambda t: (f"{t['name']}: MID {t['MID']:.2f} · DEF {t['RD']:.2f} / {t['CD']:.2f} / {t['LD']:.2f} · "
                             f"ATT {t['RA']:.2f} / {t['CA']:.2f} / {t['LA']:.2f} · ISP {t['ISPDEF']:.2f} / {t['ISPOFF']:.2f} · {t['tactic']}"
                             + (f" {t['tactic_level']}" if t.get('tactic_level') else ''))
            a, b = an_pair()
            an_info.set_text('Your team  ' + fmt(a) + (('\nOpponent  ' + fmt(b)) if b else ''))

        def an_swap():
            an_st['swap'] = not an_st['swap']
            an_show()

        def an_calc():
            a, b = an_pair()
            if not a:
                ui.notify('Paste the rating tables first.', type='warning')
                return
            fill_from_paste(my, a)
            if b:
                fill_from_paste(opp, b)
            apply_tac.set_value(False)        # match ratings already include the tactic penalty
            an_res.clear()
            o_team, o_flags = opp_team()
            m_team, m_flags = my_team(my['tac1'].value)
            res, w, d, l = predict(m_team, m_flags, o_team, o_flags)
            us_c, op_c = cc(my), cc(opp)
            with an_res:
                with ui.card().classes('p-4 w-full'):
                    ui.label(f'{describe(my)}  vs  {describe(opp)}').classes('font-bold text-lg mb-1')
                    ui.label(f"{us_c} win {w*100:.1f}% · Draw {d*100:.1f}% · {op_c} win {l*100:.1f}%").classes('text-base').mark('analyze-wdl')
                    ui.label(f"Expected goals {res['goals_nl']:.2f} – {res['goals_o']:.2f} · possession {us_c} {res['possession_nl']*100:.1f}%") \
                        .classes('text-sm text-gray-400')
                    with ui.row().classes('gap-2 mt-2'):
                        ui.button('Prediction', on_click=lambda: (show_tab('predict'), run_sim())).props('dense outline no-caps')
                        ui.button('Match view', on_click=lambda: show_tab('match')).props('dense outline no-caps')

        an_area.on_value_change(an_show)

        def show_tab(name):
            mv_state['tab'] = name
            for ch in list(page_col.default_slot.children):
                if ch.id in (tabs_nav.id, match_col.id, an_col.id) or 'tt3-head' in ch.classes:
                    continue
                ch.set_visibility(name == 'predict')
            match_col.set_visibility(name == 'match')
            an_col.set_visibility(name == 'analyze')
            tab_an.classes(add='tt3-tab-on' if name == 'analyze' else '', remove='' if name == 'analyze' else 'tt3-tab-on')
            tab_pred.classes(add='tt3-tab-on' if name == 'predict' else '', remove='' if name == 'predict' else 'tt3-tab-on')
            tab_match.classes(add='tt3-tab-on' if name == 'match' else '', remove='' if name == 'match' else 'tt3-tab-on')
            if name == 'match':
                render_match()

        def step(box, key, delta, sp=False):
            w = box['sp'][key] if sp else box['r'][key]
            w.set_value(round(max(0.0, min(30.0, float(w.value or 0) + delta)), 2))

        def mv_box(box, key, label, col, chip='', sp=False):
            w = box['sp'][key] if sp else box['r'][key]
            v = float(w.value or 0)
            with ui.element('div').classes('tt-mv-box').style(f'box-shadow: inset 0 3px 0 {col};'):
                with ui.element('div').classes('tt-mv-lab'):
                    ui.label(label)
                    ui.label(chip).style(f'color: {col};')
                with ui.element('div').classes('tt-mv-row'):
                    ui.button('−', on_click=lambda b=box, k=key: step(b, k, -0.25, sp)).props('flat text-color=grey-4') \
                        .mark(f"mv-{'us' if box is my else 'opp'}-{key}-minus")
                    ui.label(f'{v:.2f}').classes('tt-mv-val').mark(f"mv-{'us' if box is my else 'opp'}-{key}")
                    ui.button('+', on_click=lambda b=box, k=key: step(b, k, 0.25, sp)).props('flat text-color=grey-4') \
                        .mark(f"mv-{'us' if box is my else 'opp'}-{key}-plus")
                with ui.element('div').classes('tt-mv-bar'):
                    ui.element('div').style(f'width: {max(0.0, min(v / 25.0, 1.0)) * 100:.0f}%; background: {col};')
                ui.label(rating_text(v)).classes('tt-mv-word')

        def render_match():
            if mv_state['tab'] != 'match':
                return
            match_col.clear()
            cu, co = TEAM_COLORS['us'][0], TEAM_COLORS['opp'][0]
            try:
                o_team, o_flags = opp_team()
                m_team, m_flags = my_team(my['tac1'].value)
                n = match_view_numbers(m_team, m_flags, o_team, o_flags)
            except Exception as ex:   # an empty box while typing: show nothing until it is filled in again
                with match_col:
                    ui.label(f'Fill in every rating to see the match view ({ex}).').classes('text-sm text-gray-400')
                return
            pct = lambda x: f'{x * 100:.0f}% to score'
            stop = lambda x: f'{(1 - x) * 100:.0f}% stopped'   # a defence stops what the attack facing it does not score
            import html as _h
            name_us, name_op = _h.escape(describe(my)), _h.escape(describe(opp))
            with match_col:
                with ui.element('div').classes('w-full tt-mv-wrap'):
                    with ui.element('div').classes('tt-mv-pitch'):
                        with ui.element('div').classes('tt-mv-half'):
                            ui.html(f'<div class="tt-mv-name"><span class="tt-mv-dot" style="background:{cu}"></span>{name_us}</div>')
                            with ui.element('div').classes('tt-mv-grid'):
                                mv_box(my, 'RD', 'R. defence', cu, stop(n['duels']['opp']['LA'])); mv_box(my, 'CD', 'C. defence', cu, stop(n['duels']['opp']['CA']))
                                mv_box(my, 'LD', 'L. defence', cu, stop(n['duels']['opp']['RA']))
                                ui.element('div'); mv_box(my, 'MID', 'Midfield', cu, f"{n['chances'][0] * 10:.0f}% chances"); ui.element('div')
                                mv_box(my, 'RA', 'R. attack', cu, pct(n['duels']['us']['RA']))
                                mv_box(my, 'CA', 'C. attack', cu, pct(n['duels']['us']['CA']))
                                mv_box(my, 'LA', 'L. attack', cu, pct(n['duels']['us']['LA']))
                        ui.element('div').classes('tt-mv-gap')
                        with ui.element('div').classes('tt-mv-half'):
                            with ui.element('div').classes('tt-mv-grid'):
                                mv_box(opp, 'LA', 'L. attack', co, pct(n['duels']['opp']['LA']))
                                mv_box(opp, 'CA', 'C. attack', co, pct(n['duels']['opp']['CA']))
                                mv_box(opp, 'RA', 'R. attack', co, pct(n['duels']['opp']['RA']))
                                ui.element('div'); mv_box(opp, 'MID', 'Midfield', co, f"{n['chances'][1] * 10:.0f}% chances"); ui.element('div')
                                mv_box(opp, 'LD', 'L. defence', co, stop(n['duels']['us']['RA'])); mv_box(opp, 'CD', 'C. defence', co, stop(n['duels']['us']['CA']))
                                mv_box(opp, 'RD', 'R. defence', co, stop(n['duels']['us']['LA']))
                            ui.html(f'<div class="tt-mv-name"><span class="tt-mv-dot" style="background:{co}"></span>{name_op}</div>')
                    with ui.column().classes('w-full gap-3'):
                        w, d, l = n['wdl']
                        W, D = round(w * 100), round(d * 100)
                        L = 100 - W - D
                        with ui.element('div').classes('tt-mv-card'):
                            ui.label('Win / draw / loss').classes('tt-mv-h')
                            ui.html(f'<div class="tt-mv-split"><div style="width:{W}%;background:{cu}"></div>'
                                    f'<div style="width:{D}%;background:#4B5568"></div><div style="width:{L}%;background:{co}"></div></div>')
                            with ui.row().classes('w-full justify-between text-sm font-semibold'):
                                ui.label(f'{cc(my)} {W}%').style(f'color: {cu};').mark('mv-win')
                                ui.label(f'Draw {D}%').style('color: var(--tt-tx3,#C9D4E0);')
                                ui.label(f'{cc(opp)} {L}%').style(f'color: {co};')
                        with ui.element('div').classes('tt-mv-card'):
                            ui.label('Expected goals').classes('tt-mv-h')
                            with ui.row().classes('w-full gap-3 no-wrap'):
                                for i, (bx, col) in enumerate(((my, cu), (opp, co))):
                                    with ui.column().classes('flex-1 gap-0').style(f'border-top: 3px solid {col}; padding-top: 6px;'):
                                        ui.label(f"{n['goals'][i]:.2f}").classes('tt-mv-big').mark(f"mv-goals-{'us' if i == 0 else 'opp'}")
                                        ui.label(f"{cc(bx)} · {n['chances'][i]:.1f} chances · {n['possession'][i] * 100:.0f}% possession").classes('tt-mv-sm')
                        with ui.element('div').classes('tt-mv-card'):
                            ui.label('Most likely scores').classes('tt-mv-h')
                            top = n['scores'][0][2] or 1
                            for a, b, p in n['scores']:
                                col = cu if a > b else co if a < b else 'var(--tt-mute,#7F8EA3)'
                                ui.html(f'<div style="display:grid;grid-template-columns:44px 1fr 48px;gap:10px;align-items:center">'
                                        f'<span style="font:600 16px Oswald,sans-serif;color:var(--tt-white,#FFFFFF)">{a}–{b}</span>'
                                        f'<div class="tt-mv-bar" style="height:8px"><div style="height:8px;width:{p / top * 100:.0f}%;background:{col}"></div></div>'
                                        f'<span style="font-size:13px;color:var(--tt-tx3,#C9D4E0);text-align:right">{p * 100:.1f}%</span></div>')
                        with ui.element('div').classes('tt-mv-card'):
                            ui.label('Where the goals come from').classes('tt-mv-h')
                            for i, bx in enumerate((my, opp)):
                                g, spg, seg = n['goals'][i], n['set_pieces'][i], n['special_events'][i]
                                op = max(g - spg - seg, 0.0)
                                ui.html(f'<div style="display:flex;justify-content:space-between;font-size:13px"><span style="color:var(--tt-white,#FFFFFF);font-weight:600">{_h.escape(cc(bx))}</span>'
                                        f'<span style="color:var(--tt-tx3,#C9D4E0)">{op:.2f} + {spg:.2f} + {seg:.2f}</span></div>'
                                        f'<div class="tt-mv-split" style="height:10px"><div style="width:{op / max(g, 1e-9) * 100:.0f}%;background:#6AA3D6"></div>'
                                        f'<div style="width:{spg / max(g, 1e-9) * 100:.0f}%;background:var(--tt-wage,#B9A7F5)"></div>'
                                        f'<div style="width:{seg / max(g, 1e-9) * 100:.0f}%;background:#34D399"></div></div>')
                            _dot = '<span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:{}"></span> '
                            ui.html('<div class="tt-mv-sm">' + _dot.format('#6AA3D6') + tr('Attacks and counters') + ' &nbsp; '
                                    + _dot.format('var(--tt-wage,#B9A7F5)') + tr('Set pieces') + ' &nbsp; '
                                    + _dot.format('#34D399') + tr('Special events') + '</div>')
                with ui.element('div').classes('w-full').style('display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;'):
                    mv_box(my, 'ISPDEF', f'{cc(my)} set pieces def.', cu, sp=True)
                    mv_box(my, 'ISPOFF', f'{cc(my)} set pieces att.', cu, sp=True)
                    mv_box(opp, 'ISPOFF', f'{cc(opp)} set pieces att.', co, sp=True)
                    mv_box(opp, 'ISPDEF', f'{cc(opp)} set pieces def.', co, sp=True)
                ui.label('Every − / + moves a rating a quarter level; the Prediction tab changes with it. '
                         'The % on an attack is its chance to score against the defence it faces; on a defence, how often it stops that attack.').classes('tt-mv-sm')

        for _b in (my, opp):
            for _w in list(_b['r'].values()) + [_b['sp']['ISPOFF'], _b['sp']['ISPDEF'], _b['tac1'], _b['ca'], _b['play'],
                                               _b['venue'], _b['code'], _b['label'], _b['form']]:
                _w.on_value_change(lambda e: render_match())
        apply_tac.on_value_change(lambda e: render_match())
        counter_src.on_value_change(lambda e: render_match())
        sp_src.on_value_change(lambda e: render_match())