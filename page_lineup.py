import re
import pandas as pd
from nicegui import ui, app
from shell import apply_theme, require_login, render_sidebar, markup_block, ACCENT, ACCENT_DARK, page_title, _split_icon
from i18n import tr, trf
import numpy as np
from scipy.optimize import linear_sum_assignment
from data_layer import (get_user_pref, load_user_db, safe_float, build_pitch_overview_svg, get_db_connection, get_watchlists,
                        save_named_lineup, get_saved_lineups, delete_saved_lineup, set_user_pref,
                        get_all_usernames, share_lineup_with_user, create_share_link, get_share_link, delete_share_link,
                        get_shared_lineup, add_shared_players, SHARE_PLAYER_FIELDS)
from ht_engine import (
    experience_rating_bonus, MID_EXPERIENCE_BLANCO_SHARE, captain_ranking, SHEET_MID_LOCATION, SHEET_MID_ATTITUDE,
    sheet_team_spirit_multiplier, htpl_team_spirit_multiplier, sheet_ratings, FORMATIONS_HT, FORMATION_XP_NAMES, disorganized_range, parse_formation_xp,
    normalize_position,
    normalize_nationality, get_flag, hatstats, indirect_set_piece_ratings, special_event_counts,
    PITCH_LAYOUT, COACH_MULTIPLIERS, WEATHER_SPECIALTY_MULT, LOCATION_MULTIPLIERS, ATTITUDE_MULTIPLIERS,
    STACK_PENALTY_MULT, get_predictor_key, get_player_status, get_weather_multiplier, get_stack_combo_type,
    get_tactic_mults, get_team_spirit_multiplier, get_team_confidence_multiplier, clean_spec,
    infer_position_from_skills,
)
from role_weights import get_role_weights
from richtskills_data import RICHTSKILLS_DEFAULT

POSITION_SHORT_DISPLAY = {
    'K': 'K', 'NCD': 'CD', 'OCD': 'CD', 'CAD': 'CD', 'NWB': 'WB', 'SHWB': 'WB',
    'PDIM': 'DM', 'NIM': 'IM', 'OIM-Q': 'IM', 'OIM-H': 'IM',
    'NW': 'W', 'WTM': 'W', 'DFW': 'FW', 'NFW': 'FW', 'PNF': 'FW',
}
SKILL_KEYS = ['GK', 'DE', 'PM', 'WI', 'Pas', 'SC']

# Formation (defenders-midfielders-forwards) -> pitch slots. Midfield includes the wingers.
_DEF = {2: ['LCD', 'RCD'], 3: ['LCD', 'CD', 'RCD'], 4: ['LWB', 'LCD', 'RCD', 'RWB'], 5: ['LWB', 'LCD', 'CD', 'RCD', 'RWB']}
_MID = {2: ['LIM', 'RIM'], 3: ['LIM', 'CM', 'RIM'], 4: ['LW', 'LIM', 'RIM', 'RW'], 5: ['LW', 'LIM', 'CM', 'RIM', 'RW']}
_FWD = {0: [], 1: ['CFW'], 2: ['LFW', 'RFW'], 3: ['LFW', 'CFW', 'RFW']}
FORMATIONS = {f'{d}-{m}-{f}': ['K'] + _DEF[d] + _MID[m] + _FWD[f]
              for d, m, f in [(5, 5, 0), (5, 4, 1), (5, 3, 2), (5, 2, 3), (4, 5, 1), (4, 4, 2),
                              (4, 3, 3), (3, 5, 2), (3, 4, 3), (2, 5, 3)]}
BEST_FORMATION = 'Best (auto)'
# The most used Hattrick lineup, the default: wing-back - CD - wing-back, NW + 3 NIM + WTM,
# a powerful forward (PNF) when there is one, and a normal forward.
DEFAULT_FORMATION = '3-5-2 (WB-CD-WB)'
FORMATIONS[DEFAULT_FORMATION] = ['K', 'LWB', 'CD', 'RWB', 'LW', 'LIM', 'CM', 'RIM', 'RW', 'LFW', 'RFW']
FORMATION_ROLES = {DEFAULT_FORMATION: {'K': 'K', 'LWB': 'NWB', 'CD': 'CD', 'RWB': 'NWB',
                                       'LW': 'WTM', 'LIM': 'NIM', 'CM': 'NIM', 'RIM': 'NIM', 'RW': 'NW',
                                       'LFW': 'PNF', 'RFW': 'NFW'}}


def _player_skills(prow):
    return {sk: max(safe_float(prow.get(sk, 0.0)) - 1.0, 0.0) for sk in SKILL_KEYS}




def weights_role(role, specialty):
    """The role whose contributions apply. In Hattrick a 'technical defensive forward' is simply a DFW
    played by a Technical player: the specialty gives the extra passing to the side attack (41% vs 31%).
    So DFW/TDFW + Technical -> TDFW contributions, and DFW/TDFW without Technical -> DFW."""
    if role in ('DFW', 'TDFW'):
        return 'TDFW' if str(specialty or '').strip() == 'Technical' else 'DFW'
    return role

NORMAL_ROLES = ('NIM', 'NW', 'CD', 'NWB', 'NFW', 'K')   # the normal order per slot

HT_POST_LIMIT = 3000   # characters a Hattrick forum post may hold (the copy button warns above it)
# The pitch the way Hattrick draws it: keeper at the top, forwards at the bottom, the team playing downwards. So
# the team's right side is on the left of the screen and its left side on the right, as the players see it
# (Nov 2026: a lineup copied by screen position from Hattrick or the BLANCO sheet came out mirrored).
_PITCH_ROWS = [('K', [None, None, 'K', None, None]),
               ('DEF', ['RWB', 'RCD', 'CD', 'LCD', 'LWB']),
               ('MID', ['RW', 'RIM', 'CM', 'LIM', 'LW']),
               ('FW', [None, 'RFW', 'CFW', 'LFW', None])]
# A slot's role is the Hattrick order only (normal, offensive, defensive, towards middle / wing). SHWB, NCD, CAD,
# PDIM, OIM-Q and OIM-H are player types: they say what his skills look like, not how he plays, so they're not
# orders on the pitch. Lineups saved with one of them open with the order it stands for.
# PNF and TDFW are a normal / defensive forward with the Powerful / Technical specialty: the specialty does that by itself.
LABEL_ROLES = {'SHWB': 'NWB', 'NCD': 'CD', 'CAD': 'CD', 'PDIM': 'DIM', 'OIM-Q': 'OIM', 'OIM-H': 'OIM', 'PNF': 'NFW', 'TDFW': 'DFW', 'GK': 'K'}
# The orders as Hattrick shows them in the lineup (the code stays the value; the forum copy shows the code)
ORDER_NAMES = {'K': 'Goalkeeper', 'NWB': 'Normal', 'OWB': 'Offensive', 'DWB': 'Defensive', 'WBTM': 'Towards middle',
               'CD': 'Normal', 'OCD': 'Offensive', 'CDTW': 'Towards wing',
               'NIM': 'Normal', 'OIM': 'Offensive', 'DIM': 'Defensive', 'IMTW': 'Towards wing',
               'NW': 'Normal', 'OW': 'Offensive', 'DW': 'Defensive', 'WTM': 'Towards middle',
               'NFW': 'Normal', 'DFW': 'Defensive', 'FTW': 'Towards wing'}


def order_code(role, specialty):
    """The code for the forum copy: a powerful normal forward shows as PNF, a technical defensive forward as TDFW."""
    sp = str(specialty or '').strip()
    if role in ('NFW', 'PNF') and sp == 'Powerful':
        return 'PNF'
    if role in ('DFW', 'TDFW') and sp == 'Technical':
        return 'TDFW'
    return LABEL_ROLES.get(role, role)
PITCH_LAYOUT = [[(sid, lbl, [r for r in roles if r not in LABEL_ROLES]) for sid, lbl, roles in row] for row in PITCH_LAYOUT]
PITCH_ROWS_SCREEN = PITCH_LAYOUT[::-1]   # keeper row first (PITCH_LAYOUT itself starts with the forwards)
PITCH_COL = {'RFW': 2, 'CFW': 3, 'LFW': 4, 'RW': 1, 'RIM': 2, 'CM': 3, 'LIM': 4, 'LW': 5,
             'RWB': 1, 'RCD': 2, 'CD': 3, 'LCD': 4, 'LWB': 5, 'K': 3}
# the ratings box in the same direction as the pitch: defence on top, attack at the bottom; right, centre, left
RATING_BOX_ORDER = (('RD', 'R def'), ('CD', 'C def'), ('LD', 'L def'), ('MID', 'Midfield'),
                    ('RA', 'R att'), ('CA', 'C att'), ('LA', 'L att'))


def rating_box_html(cell):
    """The ratings box on the pitch; cell(sector, label, css_class) gives one cell."""
    return '<div class="tt-rbg">' + ''.join(cell(k, lab, 'tt-rbm' if k == 'MID' else '') for k, lab in RATING_BOX_ORDER) + '</div>'


_BB_WORDS = ['non-existent', 'disastrous', 'wretched', 'poor', 'weak', 'inadequate', 'passable', 'solid', 'excellent',
             'formidable', 'outstanding', 'brilliant', 'magnificent', 'world class', 'supernatural', 'titanic',
             'extra-terrestrial', 'mythical', 'magical', 'utopian', 'divine']
_BB_SUB = ['very low', 'low', 'high', 'very high']
# Hattrick's position labels and order arrows (the team plays downwards: ▼ offensive, ▲ defensive; towards middle /
# wing points left or right, depending on the side: the right side is on the left of the screen)
_BB_LABEL = {'K': 'GK', 'RWB': 'RB', 'RCD': 'RCD', 'CD': 'CD', 'LCD': 'LCD', 'LWB': 'LB', 'RW': 'RW', 'RIM': 'RIM',
             'CM': 'CIM', 'LIM': 'LIM', 'LW': 'LW', 'RFW': 'RFW', 'CFW': 'CFW', 'LFW': 'LFW'}
_BB_OFF, _BB_DEF = {'OWB', 'OCD', 'OIM', 'OW'}, {'DWB', 'DIM', 'DW', 'DFW', 'TDFW'}
_BB_MIDDLE, _BB_WING = {'WBTM', 'WTM'}, {'CDTW', 'IMTW', 'FTW'}
_BB_SECTORS = (('MID', 'Midfield'), ('RD', 'Right defense'), ('CD', 'Central defense'), ('LD', 'Left defense'),
               ('RA', 'Right attack'), ('CA', 'Central attack'), ('LA', 'Left attack'))


def rating_words(v):
    """Hattrick's words for a rating: 17.80 -> 'mythical - very high' (divine and up: 'divine (+4) - ...')."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return ''
    lvl, sub = max(int(v), 0), max(0, min(int((v - int(v)) * 4 + 1e-9), 3))
    word = _BB_WORDS[lvl] if lvl < len(_BB_WORDS) else f'divine (+{lvl - 20})'
    return f'{tr(word)} - {tr(_BB_SUB[sub])}'


def order_arrow(slot, role):
    """▼ offensive, ▲ defensive, ◀ / ▶ towards middle or wing (as Hattrick's lineup copy)."""
    right = slot in ('RWB', 'RCD', 'RW', 'RIM', 'RFW')
    if role in _BB_OFF:
        return '▼'
    if role in _BB_DEF:
        return '▲'
    if role in _BB_MIDDLE:
        return '▶' if right else '◀'
    if role in _BB_WING:
        return '◀' if right else '▶'
    return ''


def lineup_markup(lineup_players, ratings, sp_info=None, head='', team=None):
    """Lineup as a Hattrick forum post in Hattrick's own style: the pitch (position + order arrow, surname, captain ©,
    set-piece taker SP, specialty) with each line's ratings right under it, then a rating table like Hattrick's match
    report (words + number), indirect set pieces, team experience and HatStats."""
    cap = str((team or {}).get('name') or '')
    taker = str((sp_info or {}).get('taker') or '')

    def cell(slot):
        if not slot:
            return '[td][/td]'
        p = lineup_players.get(slot)
        lab = _BB_LABEL.get(slot, slot)
        if not p:
            return f'[td align=center][b]{lab}[/b][br]-[/td]' if any(lineup_players.get(s) for s in _line_of(slot)) else '[td][/td]'
        full = str(p.get('Speler', '') or '').strip()
        name = full.split(' ')[-1]
        role = p.get('Positie', '')
        code = ''   # the arrow says the order (no arrow = normal), so no NWB / WTM / OIM codes
        arrow = order_arrow(slot, role)
        tags = (' ©' if full and full == cap else '') + (' · SP' if full and full == taker else '')
        spec = str(p.get('Specialiteit', '') or '').strip()
        spec = '' if spec.lower() in ('', 'none', 'nan', '-') else f'[br][i]{tr(spec)}[/i]'
        return f"[td align=center][b]{lab}[/b]{(' ' + code) if code else ''}{(' ' + arrow) if arrow else ''}[br]{name}{tags}{spec}[/td]"

    def r(sec):
        v = (ratings or {}).get(sec)
        return f'[td align=center][b]{sec} {float(v):.2f}[/b][/td]' if v is not None else '[td][/td]'
    rating_rows = {'FW': ['', 'RA', 'CA', 'LA', ''], 'MID': ['', '', 'MID', '', ''], 'DEF': ['RD', '', 'CD', '', 'LD']}
    rows = [f'[tr][th colspan=5]{head}[/th][/tr]'] if head else []
    for line, slots in _PITCH_ROWS:
        if any(lineup_players.get(s) for s in slots if s):
            rows.append('[tr]' + ''.join(cell(s) for s in slots) + '[/tr]')
        if ratings and line in rating_rows:
            rows.append('[tr]' + ''.join(r(c) if c else '[td][/td]' for c in rating_rows[line]) + '[/tr]')
    out = '[table]' + ''.join(rows) + '[/table]'
    if not ratings:
        return out
    t = [f'[tr][th colspan=3]{tr("Ratings")}[/th][/tr]']
    for k, lab in _BB_SECTORS:
        if ratings.get(k) is not None:
            t.append(f'[tr][th]{tr(lab)}[/th][td]{rating_words(ratings[k])}[/td][td align=right]{float(ratings[k]):.2f}[/td][/tr]')
    if sp_info and sp_info.get('isp'):
        isp = sp_info['isp']
        t.append(f'[tr][th colspan=3]{tr("Indirect set pieces")}[/th][/tr]')
        for k, lab in (('def', 'Defense'), ('att', 'Attack')):
            v = float(isp.get(k, 0) or 0)
            t.append(f'[tr][th]{tr(lab)}[/th][td]{rating_words(v)}[/td][td align=right]{v:.2f}[/td][/tr]')
    t.append(f'[tr][th colspan=3]{tr("Team")}[/th][/tr]')
    if team:
        t.append(f"[tr][th]{tr('Total player experience')}[/th][td colspan=2]Team XP {team['txp']:.2f} "
                 f"(captain {str(team['name']).split(' ')[-1]}, leadership {team['lead']:g})[/td][/tr]")
    if taker:
        t.append(f"[tr][th]{tr('Set pieces')}[/th][td colspan=2]{taker.split(' ')[-1]}[/td][/tr]")
    extra = f'{hatstats(ratings):.0f}'
    if sp_info:
        c = sp_info.get('counts', {})
        extra += f" · PNF {c.get('PNF', 0)} · CD {c.get('CD', 0)} · PDIM {c.get('PDIM', 0)}"
    t.append(f'[tr][th]HatStats[/th][td colspan=2]{extra}[/td][/tr]')
    return out + '\n[table]' + ''.join(t) + '[/table]'


def _line_of(slot):
    """The five slots of a slot's line (for '-' in an empty slot of a line that has players)."""
    for _, slots in _PITCH_ROWS:
        if slot in slots:
            return [s for s in slots if s]
    return []

def players_snapshot(df, names):
    """The values of these players (from a roster), JSON-safe: a shared lineup carries them along, so it shows the
    same for someone who doesn't have the players."""
    import json
    if df is None or df.empty:
        return []
    rows = df[df['Speler'].isin([n for n in names if n])].to_dict('records')
    def _ok(v):
        return not (v is None or (isinstance(v, float) and v != v))
    keep = [{k: r.get(k) for k in SHARE_PLAYER_FIELDS if k in r and _ok(r.get(k))} for r in rows]
    return json.loads(json.dumps(keep, default=lambda v: v.item() if hasattr(v, 'item') else str(v)))


def roster_source(user, roster=''):
    """Whose roster and watchlists the Lineup Simulator uses: the admin may pick another user's (only to read: lineups he
    saves stay in his own account); everyone else always gets his own."""
    me = str(user or '').strip()
    want = str(roster or '').strip()
    if me.lower() != 'admin' or not want or want.lower() == me.lower():
        return me
    try:
        names = {str(n).lower(): str(n) for n in get_all_usernames()}
    except Exception:
        return me
    return names.get(want.lower(), me)


def lineup_page_css():
    return ('<style>'
            '.tt-lu-main.nicegui-grid { grid-template-columns: minmax(0, 1fr) !important; }'
            '@media (min-width: 1100px) { .tt-lu-main.nicegui-grid { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) !important; } }'
            # Match settings and the captain picker: same width, same height (the captain card stretches)
            '.tt-lu-main > .nicegui-column { height: 100%; }'
            '.tt-lu-main > .nicegui-column > .q-card { flex: 1 1 auto; }'
            # inside the cards the two boxes of a row fill their half (the app caps fields in a grid at 220 px)
            '.tt-lu-main .nicegui-grid > .q-field { max-width: none !important; width: 100% !important; }'
            # the bottom bar: three groups that share the width, every box and button 44 px high
            '.tt-lu-save { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }'
            '.tt-lu-box { background:var(--tt-oinner,#19202B); border:1px solid var(--tt-oline2,#2A3647); border-radius:12px; padding:12px 16px 14px;'
            '  display:flex; flex-direction:column; gap:6px; min-width:0; }'
            '.tt-lu-ttl { font-weight:700; font-size:15px; color:#E8EEF5; }'
            '.tt-lu-sub { font-size:12px; color:var(--tt-sub,#9FB0C3); margin-top:-4px; }'
            '.tt-lu-box .tt-lu-grp { display:flex; gap:10px; align-items:flex-end; min-width:0; }'
            '.tt-lu-box .tt-lu-grp > .q-field { flex:1 1 auto; min-width:0; }'
            '.tt-lu-box .q-btn, .tt-lu-run .q-btn { height:40px; min-height:40px; border-radius:8px; flex-shrink:0; }'
            '.tt-lu-box .tt-lu-btn { min-width:110px; } .tt-lu-run .tt-lu-btn { min-width:150px; }'
            '.tt-lu-acts { display:flex; gap:8px; flex-wrap:wrap; margin-top:4px; } .tt-lu-acts .q-btn { flex:1 1 0; min-width:96px; }'
            '@media (max-width: 899px) { .tt-lu-save { grid-template-columns: 1fr; } .tt-lu-run .tt-lu-btn { width:100%; } }'
            '.tt-lu-bar { display: grid !important; grid-template-columns: auto minmax(0, 1fr) minmax(0, 1fr) auto; gap: 12px 14px; align-items: end; }'
            '.tt-lu-bar .tt-lu-grp { display: flex; gap: 10px; align-items: flex-end; min-width: 0; }'
            '.tt-lu-bar .tt-lu-grp > .q-field { flex: 1 1 auto; min-width: 0; }'
            '.tt-lu-bar .q-btn { height: 44px; min-height: 44px; border-radius: 8px; flex-shrink: 0; }'
            '.tt-lu-bar .tt-lu-btn { min-width: 132px; }'
            '@media (max-width: 899px) { .tt-lu-bar { grid-template-columns: minmax(0, 1fr) auto; gap: 10px; }'
            ' .tt-lu-bar .tt-lu-grp:nth-child(-n+2) { grid-column: 1 / -1; } .tt-lu-bar .tt-lu-grp:first-child .q-btn { width: 100%; }'
            ' .tt-lu-bar .tt-lu-btn { min-width: 0; width: 124px; } .tt-lu-bar .tt-lu-grp:nth-child(2) { padding-right: 54px; } }'
            '.tt-pitch { min-height: 560px; padding: 22px 14px 18px !important; }'
            '.tt-pitch-row { margin: 22px 0 !important; }'
            '.tt-tok { width: 46px !important; height: 46px !important; font-size: 13px !important; }'
            # on the pitch: the midfield method toggle and under it the ratings box (top right, next to the keeper;
            # defence on top like the pitch), the
            # formation/tactic box (bottom left)
            # and the captain tag (top left); the players never move for them
            '.tt-pitch-row:last-child { min-height: 150px; } .tt-pitch-row.tt-row-top { min-height: 175px; }'
            '.tt-onpitch { position: absolute; z-index: 4; background: rgba(9,22,38,.9); border: 1px solid rgba(246,197,16,.55);'
            '  border-radius: 9px; box-shadow: 0 4px 12px rgba(0,0,0,.35); color: var(--tt-tx3,#C9D4E0); }'
            '.tt-onpitch:empty { display: none; }'
            '.tt-ratbox { right: 12px; top: 54px; padding: 5px 6px; }'
            '.tt-mmbox { right: 12px; top: 12px; padding: 3px 4px 3px 9px; }'
            '.tt-ratbox.tt-ratbox-top { top: 12px; }'
            '.tt-mmbox .tt-mm-note { font-size: 10px; line-height: 1.25; color: var(--tt-sub,#9FB0C3); padding: 1px 4px 0 0; text-align: right; }'
            '.tt-mmbox .tt-mm-lbl { font: 600 9.5px Oswald, sans-serif; letter-spacing: .12em; text-transform: uppercase; color: var(--tt-sub,#9FB0C3); }'
            '.tt-mmbox .q-btn { min-height: 26px !important; padding: 0 9px !important; font-size: 12px !important; }'
            # phones: the boxes above the players instead of on top of them (toggle, ratings, captain, formation)
            '@media (max-width: 700px) { .tt-pitch { display: flex; flex-direction: column; }'
            ' .tt-pitch > .tt-onpitch { position: static; align-self: flex-end; margin: 0 0 6px 0; }'
            ' .tt-pitch > .tt-captag, .tt-pitch > .tt-matchtag, .tt-pitch > .tt-tacbox { align-self: flex-start; }'
            ' .tt-pitch > .tt-mmbox { order: 1; } .tt-pitch > .tt-ratbox { order: 2; } .tt-pitch > .tt-captag, .tt-pitch > .tt-matchtag { order: 3; }'
            ' .tt-pitch > .tt-tacbox { order: 4; } .tt-pitch > .tt-pitch-row { order: 5; width: 100%; }'
            ' .tt-pitch-row.tt-row-top, .tt-pitch-row:last-child { min-height: 0 !important; } }'
            '.tt-rbg { display: grid; grid-template-columns: repeat(3, 54px); gap: 3px; text-align: center; }'
            '.tt-rbg div { background: rgba(255,255,255,.07); border-radius: 5px; padding: 1px 0 2px; }'
            '.tt-rbg b { display: block; font: 600 13px Oswald, sans-serif; line-height: 1.2; color: var(--tt-white,#FFFFFF); }'
            '.tt-rbg span { display: block; font-size: 8px; color: var(--tt-sub,#9FB0C3); text-transform: uppercase; letter-spacing: .03em; }'
            '.tt-rbg .tt-rbm { grid-column: 1 / -1; background: rgba(246,197,16,.16); }'
            '.tt-rbg .tt-rbm b { color: #F6C510; font-size: 15px; }'
            '.tt-tacbox { left: 12px; bottom: 12px; padding: 5px 9px 6px; min-width: 156px; }'
            '.tt-tb-fm { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding-bottom: 3px; margin-bottom: 3px;'
            '  border-bottom: 1px solid rgba(255,255,255,.12); }'
            '.tt-tb-fm b { font: 700 19px Oswald, sans-serif; color: var(--tt-white,#FFFFFF); letter-spacing: .04em; }'
            '.tt-tb-h, .tt-tb-fm span { font: 600 9.5px Oswald, sans-serif; letter-spacing: .12em; text-transform: uppercase; color: var(--tt-sub,#9FB0C3); }'
            '.tt-tb-h { color: #F6C510; margin-bottom: 1px; }'
            '.tt-tb-r { display: flex; justify-content: space-between; gap: 14px; font-size: 11px; line-height: 1.55; }'
            '.tt-tb-r b { font: 600 12.5px Oswald, sans-serif; color: var(--tt-white,#FFFFFF); }'
            '.tt-tb-on, .tt-tb-on b { color: #F6C510 !important; }'
            '.tt-tb-hs { border-top: 1px solid rgba(255,255,255,.12); margin-top: 2px; padding-top: 2px; }'
            '.tt-captag { left: 12px; top: 12px; padding: 4px 10px; font-size: 12px; border-color: rgba(255,255,255,.25); }'
            '.tt-captag b { color: #F6C510; }'
            # attitude | venue: its own block under the captain
            '.tt-matchtag { left: 12px; top: 46px; padding: 3px 10px; font: 600 12.5px Oswald, sans-serif; letter-spacing: .08em;'
            '  text-transform: uppercase; color: #F6C510; border-color: rgba(255,255,255,.25); }'
            '.tt-matchtag i { font-style: normal; color: var(--tt-white,#FFFFFF); opacity: .55; margin: 0 6px; }'
            '.tt-pitch { position: relative; border-radius: 12px; padding: 14px 12px 10px; overflow: hidden;'
            '  background: repeating-linear-gradient(180deg, #24782E 0 12.5%, #1F6D29 12.5% 25%); border: 1px solid #2E8A39; }'
            '.tt-pitch-lines { position: absolute; inset: 0; pointer-events: none; }'
            '.tt-pitch-lines svg { width: 100%; height: 100%; display: block; }'
            '.tt-pitch-row { position: relative; margin: 10px 0; }'
            '.tt-pitch .tt-slot { background: transparent !important; border: 0 !important; padding: 0 !important; }'
            '.tt-tok { width: 40px; height: 40px; border-radius: 50%; background: #14304D; border: 2px solid #FFFFFF; color: #FFFFFF;'
            '  display: grid; place-items: center; font: 600 12px Oswald, sans-serif; line-height: 1; margin: 0 auto 3px;'
            '  box-shadow: 0 3px 8px rgba(0,0,0,.4); position: relative; }'
            '.tt-tok small { position: absolute; right: -6px; top: -4px; background: #F6C510; color: #0C2036; border-radius: 999px;'
            '  font: 700 9px Barlow, sans-serif; padding: 1px 4px; }'
            '.tt-tok small:empty { display: none; }'
            # captain (red C) and set-piece taker (blue SP): top-left and bottom-left of the token, like the L / C / R badge
            '.tt-tok .tt-cap, .tt-tok .tt-sp { position: absolute; left: -7px; border-radius: 999px; color: #FFFFFF;'
            '  font: 700 9px Barlow, sans-serif; font-style: normal; padding: 1px 4px; border: 1px solid #FFFFFF; }'
            '.tt-tok .tt-cap { top: -4px; background: #D32F2F; }'
            '.tt-tok .tt-sp { bottom: -4px; background: #1E6FD9; }'
            '.tt-pitch .tt-slot .q-field__label { display: none !important; }'
            '.tt-pitch .tt-slot .q-field { padding-top: 0 !important; width: 100%; }'
            '.tt-pitch .tt-slot .q-field:not(.q-textarea):not(.q-select--multiple) .q-field__control { background: rgba(10,26,44,.85) !important; border-radius: 999px !important;'
            '  min-height: 26px !important; height: 26px !important; padding: 0 6px !important; }'
            '.tt-pitch .tt-slot .q-field:not(.q-textarea):not(.q-select--multiple) .q-field__marginal { height: 26px !important; min-height: 26px !important; }'
            '.tt-pitch .tt-slot .q-field:not(.q-textarea):not(.q-select--multiple) .q-field__native, .tt-pitch .tt-slot .q-field:not(.q-textarea):not(.q-select--multiple) .q-field__input { min-height: 26px !important; padding: 0 !important; }'
            '.tt-pitch .tt-slot .q-field__control:before { border-color: rgba(255,255,255,.35) !important; border-radius: 999px !important; }'
            '.tt-pitch .tt-slot .q-field__append { display: none !important; }'
            '.tt-pitch .tt-slot .q-field__native { justify-content: center; min-height: 26px !important; padding: 0 !important;'
            '  font-size: 12.5px !important; font-weight: 600 !important; color: var(--tt-white,#FFFFFF); text-shadow: 0 1px 2px rgba(0,0,0,.6); }'
            '.tt-pitch .tt-slot .q-field + .q-field.q-field:not(.q-textarea):not(.q-select--multiple) .q-field__control { background: rgba(246,197,16,.18) !important; height: 22px !important;'
            '  min-height: 22px !important; margin-top: 3px; }'
            '.tt-pitch .tt-slot .q-field + .q-field .q-field__native { font-size: 11px !important; color: #F6E7A6; min-height: 22px !important; }'
            '.tt-pitch .tt-slot .q-field + .q-field.q-field:not(.q-textarea):not(.q-select--multiple) .q-field__marginal { height: 22px !important; min-height: 22px !important; }'
            '.tt-pitch .tt-pitch-row.nicegui-grid { column-gap: 6px !important; }'
            # names: the pill may reach into the gap next to it; on hover it grows to show the whole name
            '.tt-pitch .tt-slot { position: relative; }'
            '.tt-pitch .tt-slot > .q-field:first-of-type { width: calc(100% + 10px) !important; margin: 0 -5px; }'
            '.tt-pitch .tt-slot .q-field__native { font-size: 12px !important; letter-spacing: -.01em; }'
            '.tt-pitch .tt-slot > .q-field:first-of-type { max-width: 180px; }'
            '.tt-pitch .tt-slot > .q-field + .q-field { max-width: 130px; }'
            # (Nov 2026: the pills no longer grow or move under the mouse: they stay where they are)
            # click a player box: his name hides so you type in an empty box; pick nobody and his name comes back
            '.tt-pitch .tt-slot .q-field--focused .q-field__native > span { display: none !important; }'
            # 3.0 (Nov 2026): the same pitch as the Score Predictor's Match view: calm dark green, thin lines, every player a
            # small dark card with a blue line on top; the overlays as dark cards too. Direction unchanged (keeper on top).
            'body .tt-pitch { background: linear-gradient(180deg, #2E6B45, #285E3D) !important; border: 1px solid #3F8A5A !important; border-radius: 16px !important; }'
            'body .tt-pitch-lines svg g { stroke: rgba(220,245,226,.45) !important; }'
            'body .tt-pitch .tt-slot { background: var(--tt-slot,#1E2838) !important; border: 1px solid var(--tt-slotline,#34425A) !important; border-radius: 12px !important;'
            '  box-shadow: inset 0 3px 0 #6AA3D6 !important; padding: 8px 8px 8px !important; align-self: start !important; height: auto !important; }'
            'body .tt-tok { width: 34px; height: 34px; background: #1E3348; border: 2px solid #6AA3D6; box-shadow: none; font-size: 11px; }'
            'body .tt-pitch .tt-slot .q-field:not(.q-textarea):not(.q-select--multiple) .q-field__control { background: var(--tt-slotin,#2A3546) !important; border-radius: 8px !important; }'
            'body .tt-pitch .tt-slot .q-field__control:before { border-color: var(--tt-slotinl,#46566E) !important; border-radius: 8px !important; }'
            'body .tt-pitch .tt-slot .q-field__native { text-shadow: none !important; color: var(--tt-tx,#E6EDF5) !important; }'
            'body .tt-pitch .tt-slot .q-field + .q-field.q-field:not(.q-textarea):not(.q-select--multiple) .q-field__control { background: rgba(106,163,214,.26) !important; }'
            'body .tt-pitch .tt-slot .q-field + .q-field .q-field__native { color: var(--tt-chip,#9FC6EA) !important; }'
            'body .tt-onpitch { background: var(--tt-slot,#1E2838) !important; border: 1px solid var(--tt-slotline,#34425A) !important; border-radius: 12px !important; box-shadow: none !important; }'
            'body .tt-matchtag, body .tt-tb-h, body .tt-captag b, body .tt-tb-on, body .tt-tb-on b { color: var(--tt-chip,#9FC6EA) !important; }'
            'body .tt-rbg .tt-rbm { background: rgba(106,163,214,.16) !important; } body .tt-rbg .tt-rbm b { color: #FFFFFF !important; }'
            '.tt-biglvl { font-family: Oswald, sans-serif; font-size: 40px; font-weight: 700; color: #F6C510; line-height: 1; }'
            '.tt-kvrow { padding: 6px 0; border-bottom: 1px dashed var(--tt-oline3,#33465C); }'
            '.tt-kvv { font-family: Oswald, sans-serif; font-size: 16px; font-weight: 600; }'
            '.tt-capt { border: 1px solid var(--tt-oline2,#2A3647); border-radius: 10px; padding: 8px 10px; }'
            '.tt-capn { width: 26px; height: 26px; border-radius: 50%; background: rgba(255,255,255,.1); color: #D5E3F2;'
            '  display: grid; place-items: center; font-family: Oswald, sans-serif; font-weight: 700; flex-shrink: 0; }'
            '.tt-capn-on { background: #F6C510; color: #0C2036; }'
            '</style>')


PITCH_LINES_SVG = ('<svg viewBox="0 0 100 100" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg">'
                   '<g fill="none" stroke="rgba(255,255,255,.55)" stroke-width=".35" vector-effect="non-scaling-stroke">'
                   '<rect x="1.5" y="1.5" width="97" height="97"/><line x1="1.5" y1="50" x2="98.5" y2="50"/>'
                   '<ellipse cx="50" cy="50" rx="9" ry="7"/><rect x="27" y="1.5" width="46" height="14"/>'
                   '<rect x="27" y="84.5" width="46" height="14"/></g></svg>')


def tactic_levels_from_lineup(lp):
    """Tactic levels from the players on the pitch: long shots, AIM/AOW and counter-attacks."""
    out = {'LS': None, 'AIM': None, 'CA': None}
    outf = [p for sid, p in lp.items() if sid != 'K']
    if not outf:
        return out
    g = lambda p, k, d=0.0: safe_float(p.get(k), d)   # an empty value counts as the default too (not 0)
    sc = sum(g(p, 'SC') for p in outf) / len(outf)
    sp = sum(g(p, 'SH') for p in outf) / len(outf)
    out['LS'] = max(1.0, 1.66 * sc + 0.55 * sp - 7.6)
    out['AIM'] = max(1.0, sum(g(p, 'Pas') for p in outf) / 5.0 - 2.0)
    defs = [p for sid, p in lp.items() if sid in ('LWB', 'LCD', 'CD', 'RCD', 'RWB')]
    if defs:
        out['CA'] = max(1.0, 0.017272 * sum(g(p, 'Vorm', 6.0) * (2 * g(p, 'Pas') + g(p, 'DE')) for p in defs) + 1.042313)   # Unwritten Manual
    return out


def lineup_roster_of(data, name, usernames):
    """Whose roster a saved lineup was made with: stored since Nov 2026; older ones by the '(user)' at the end of the
    name that the admin's lineups from another roster get. None = unknown (then the open roster is used)."""
    r = str((data or {}).get('roster') or '').strip()
    if not r:
        m = re.search(r'\(([^()]+)\)\s*$', str(name or ''))
        r = m.group(1).strip() if m else ''
    names = {str(n).lower(): str(n) for n in usernames}
    return names.get(r.lower()) if r else None


_RW = ['non-existent', 'disastrous', 'wretched', 'poor', 'weak', 'inadequate', 'passable', 'solid', 'excellent', 'formidable',
       'outstanding', 'brilliant', 'magnificent', 'world class', 'supernatural', 'titanic', 'extra-terrestrial', 'mythical',
       'magical', 'utopian', 'divine']
_SUB = ['very low', 'low', 'high', 'very high']


def _rating_words(v):
    v = max(0.0, float(v or 0))
    lvl = min(int(v), len(_RW) - 1)
    return f'{tr(_RW[lvl])} {tr(_SUB[max(0, min(int((v - int(v)) * 4 + 1e-9), 3))])}'


def isp_card_html(sp):
    """The set-pieces card under the pitch: ISP attack and defence (form, stamina and experience counted in), the taker,
    the keeper and the special events of this lineup. The Score Predictor takes these two numbers."""
    import html as _h
    att, dfn = sp['isp']['att'], sp['isp']['def']
    kp = sp.get('keeper') or {}
    c = sp.get('counts') or {}
    tile = lambda lab, v: (f'<div style="background:var(--tt-inner,#121721);border:1px solid var(--tt-line,#1F2733);border-radius:10px;'
                           f'padding:10px 12px"><div style="color:var(--tt-sub,#9FB0C3);font-size:11px;font-weight:600;letter-spacing:.05em;'
                           f'text-transform:uppercase">{lab}</div><div style="font:600 26px Oswald,sans-serif;color:#6AA3D6;line-height:1.2">'
                           f'{v:.2f}</div><div style="color:var(--tt-sub,#9FB0C3);font-size:12px">{_h.escape(_rating_words(v))}</div></div>')
    keeper = (f" · {tr('Goalkeeper')} SP {kp['sh']:.1f} · GK {kp['gk']:.1f}") if kp else ''
    return (f'<div style="background:var(--tt-card,#151A23);border:1px solid var(--tt-line,#1F2733);border-radius:12px;padding:14px;'
            f'display:flex;flex-direction:column;gap:10px;max-width:560px">'
            f'<div style="display:flex;justify-content:space-between;align-items:baseline;gap:10px">'
            f'<span style="font-weight:700;font-size:15px;color:var(--tt-white,#FFFFFF)">{tr("Set pieces")}</span>'
            f'<span style="color:var(--tt-sub,#9FB0C3);font-size:12px">{tr("form × stamina × XP counted in")}</span></div>'
            f'<div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">{tile(tr("ISP attack"), att)}{tile(tr("ISP defence"), dfn)}</div>'
            f'<div style="color:var(--tt-tx3,#C9D4E0);font-size:13px">{tr("Taker")}: <b style="color:var(--tt-white,#FFFFFF)">'
            f'{_h.escape(str(sp.get("taker") or "–"))}</b>{keeper}</div>'
            f'<div style="color:var(--tt-sub,#9FB0C3);font-size:12px">{tr("Special events")}: {c.get("PNF", 0)} PNF · {c.get("CD", 0)} CD · '
            f'{c.get("PDIM", 0)} PDIM</div></div>')


@ui.page('/lineup')
def lineup_page(roster: str = '', load: str = ''):
    apply_theme()
    user = require_login()
    if not user:
        return
    # the admin can test lineups with another user's roster and watchlists: read-only, nothing is written to that
    # account (saved lineups, the Score Predictor link and added players all stay in the admin's own account)
    src = roster_source(user, roster)
    viewing = src.lower() != str(user).strip().lower()
    df_raw = load_user_db(src)
    render_sidebar(user, '/lineup')
    ui.add_head_html(lineup_page_css())

    with ui.column().classes('w-full max-w-6xl mx-auto p-4'):
        page_title('/lineup')

        if str(user).strip().lower() == 'admin':
            try:
                _users = sorted(get_all_usernames(), key=lambda n: (str(n).lower() != 'admin', str(n).lower()))
            except Exception:
                _users = [user]
            with ui.row().classes('w-full items-center gap-3 tt-viewas'):
                # match names without caring about capitals: logged in as 'Admin' while the account is 'admin'
                # (or the other way round) gave "Invalid value: Admin" and a server error on Render
                _by_low = {str(u).lower(): u for u in _users}
                if str(user).lower() not in _by_low:
                    _users = [user] + list(_users)
                    _by_low[str(user).lower()] = user
                _val = _by_low.get(str(src).lower(), _by_low[str(user).lower()])
                _pick = ui.select({u: (f'{u} ({tr("you")})' if str(u).lower() == 'admin' else u) for u in _users},
                                  value=_val, label=tr('Roster of (admin)')) \
                    .props('dense').classes('w-56')
                _pick.on_value_change(lambda e: ui.navigate.to('/lineup' if str(e.value).lower() == 'admin'
                                                               else f'/lineup?roster={e.value}'))
                if viewing:
                    ui.html(f'<span>👁️ {trf("Viewing the roster and watchlists of {} (read-only)", src)}</span>') \
                        .classes('text-sm text-yellow-400')
                    ui.button(tr('Back to mine'), on_click=lambda: ui.navigate.to('/lineup'), color=None) \
                        .props('flat dense no-caps').classes('tt-ghost')

        if df_raw.empty:
            ui.label(trf('⚠️ {} has no players in his roster.', src) if viewing
                     else '⚠️ Please import or add players to your roster first.').classes('text-yellow-400')
            return

        # 3.0 tabs: the lineup, and a team spirit calculator (midfield effect, after the match, training intensity)
        from shell import tt3_tabs
        _page_col = ui.context.slot.parent
        lu_parts, ts_calc = {}, {}

        def _show_lu(key):
            for k, col in lu_parts.items():
                col.set_visibility(k == key)
        lu_select = tt3_tabs([('lineup', '⚽ ' + tr('Lineup'), 'tab-lu-lineup'),
                              ('ts', '🧠 ' + tr('Team spirit'), 'tab-lu-ts')], _show_lu, aria='Lineup sections')
        _lu_first = len(_page_col.default_slot.children)

        def player_pos_display(pname):
            prow_match = df_raw[df_raw['Speler'] == pname]
            if prow_match.empty:
                return '?'
            prow = prow_match.iloc[0]
            pos = str(prow.get('Positie', '') or '').strip()
            if pos not in RICHTSKILLS_DEFAULT:
                pos = infer_position_from_skills(safe_float(prow.get('GK', 1.0)), safe_float(prow.get('DE', 1.0)), safe_float(prow.get('PM', 1.0)),
                                                  safe_float(prow.get('WI', 1.0)), safe_float(prow.get('Pas', 1.0)), safe_float(prow.get('SC', 1.0)))
            return POSITION_SHORT_DISPLAY.get(pos, pos)

        player_names = df_raw['Speler'].dropna().tolist()
        player_option_map = {'-- Empty --': '-- Empty --'}
        for name in player_names:
            player_option_map[name] = f'{name} ({player_pos_display(name)})'
        try:
            import spec_icons as SI
            _spn = dict(zip(df_raw['Speler'], df_raw['Specialiteit'])) if 'Specialiteit' in df_raw.columns else {}
            SPEC_BY_LABEL = {lab: _spn.get(n) for n, lab in player_option_map.items()}
        except Exception:
            SI, SPEC_BY_LABEL = None, {}

        # Filter by country / watchlist (same choices as the Auto-Solver).
        try:
            watchlists = get_watchlists(src)   # (another user's: read only)
        except Exception:
            watchlists = {}
        countries = (sorted(set(normalize_nationality(c) for c in df_raw['Nationality'].dropna().unique()))
                     if 'Nationality' in df_raw.columns else [])
        ALL_PLAYERS = '🌍 All Players'
        filter_opts = [ALL_PLAYERS] + [f'{get_flag(c)} {c}' for c in countries] + \
                      [f'📋 {n}' for n in watchlists if n != '__EMPTY__']

        def _base_filtered_names():
            val = filter_select.value or ALL_PLAYERS
            if val == ALL_PLAYERS:
                return player_names
            if val.startswith('📋 '):
                members = set(watchlists.get(val[len('📋 '):], []))
                return [p for p in player_names if p in members]
            country = val.split(' ', 1)[1] if ' ' in val else val
            return df_raw[df_raw['Nationality'].apply(normalize_nationality) == country]['Speler'].dropna().tolist()

        def _is_abroad(name):
            if df_raw.empty or 'Foreign' not in df_raw.columns:
                return False
            rows = df_raw[df_raw['Speler'] == name]
            try:
                return (not rows.empty) and int(float(rows['Foreign'].iloc[0] or 0)) == 1
            except (TypeError, ValueError):
                return False

        def get_filtered_names():
            names = _base_filtered_names()
            try:
                if abroad_cb.value:   # "✈️ Abroad only": players trained outside their own country
                    names = [n for n in names if _is_abroad(n)]
            except NameError:
                pass
            return names

        def filtered_option_map(keep=()):
            names = set(get_filtered_names()) | {k for k in keep if k and k != '-- Empty --'}
            return {k: v for k, v in player_option_map.items() if k == '-- Empty --' or k in names}

        # Speed (Nov 30 2026): a picker starts with only its chosen player and gets the full list (and the specialty
        # icons for it) when it is opened. Before, all 16 pickers carried every player twice over (list + icon map):
        # with 1,000 players the page was 3.1 MB and took 3.3 s even on a fast local machine.
        def _small_opts(cur):
            m = {'-- Empty --': '-- Empty --'}
            if cur and cur != '-- Empty --':
                m[cur] = player_option_map.get(cur, cur)
            return m

        def _attach_specs(sel, opts, short):
            if SI is not None:
                SI.player_select(sel, {lbl: SPEC_BY_LABEL[lbl] for lbl in opts.values() if lbl in SPEC_BY_LABEL},
                                 selected=False, short=short)

        class _LazyPicker(ui.select):
            """A picker that only holds the players it was given, but takes any known player put in from code."""
            def set_value(self, value):
                if value not in (None, '') and value not in self.options and value in player_option_map:
                    opts = dict(self.options)
                    opts[value] = player_option_map[value]
                    self.set_options(opts, value=value)
                    _attach_specs(self, opts, getattr(self, '_tt_short', False))
                    return
                super().set_value(value)

        def _picker(label, short):
            sel = _LazyPicker(_small_opts('-- Empty --'), value='-- Empty --', label=label, with_input=True) \
                .props('dense borderless').classes('w-full')
            _attach_specs(sel, sel.options, short)

            def _load_full(*_):
                cur = sel.value
                opts = filtered_option_map(keep=(cur,))
                if list(sel.options) != list(opts):
                    sel.set_options(opts, value=cur)
                    _attach_specs(sel, opts, short)
            sel.on('popup-show', _load_full)
            sel.on('focus', _load_full)
            sel._tt_short = short
            return sel

        def put_player(w, name):
            """Put a player in a slot from code (Auto-Fill, a saved lineup): his name is added to the picker first."""
            w['player'].set_value(name if name else '-- Empty --')    # _LazyPicker adds him to its list

        # Same look as the Score Predictor: team-colour cards with section titles and button toggles.
        _C, _CD = ACCENT, ACCENT_DARK
        ui.add_css(
            f'.tt-us.q-btn-group {{ border: 1px solid {_C}; border-radius: 8px; overflow: hidden; }}'
            f'.tt-us .q-btn {{ color: #B8BCC8; background: #1F2029; padding: 2px 10px; }}'
            f'.tt-us .q-btn.bg-ttus {{ background: {_C} !important; color: #FFFFFF !important; font-weight: 600; }}'
            '.tt-slot { background: var(--tt-ocard,#1C1C24); border: 1px solid var(--tt-oline,#3B3B4D); border-radius: 8px; padding: 6px 8px 4px; }'
            # chosen player in a slot: one line, specialty icon first, no '(position)' (the role is shown below)
            '.tt-slot .q-field__native > span { display:flex; align-items:center; min-width:0; overflow:hidden; white-space:nowrap; }'
            '.tt-slot .q-field__native > span > span { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }'
            '.tt-slot .q-field__native > span > .tt-spec { order:-1; flex-shrink:0; margin-left:0; margin-right:6px; }'
            '.tt-slot .q-field__native > span > span:not(.tt-spec):not(:first-child) { display:none; }'
            '.tt-slot .q-select:not(.q-field--focused) .q-field__input { width:0 !important; min-width:0 !important; flex:0 0 0 !important; padding:0 !important; }'
            '.tt-slot .q-field__control { padding-left:8px !important; padding-right:4px !important; }'
            '.tt-slot .q-field__append { padding-left:2px !important; }'
            '.tt-tile { background: var(--tt-ofield,#262730); border-radius: 8px; padding: 6px 10px; text-align: center; }')

        def tt_section(name, color='var(--tt-sub,#9FB0C3)'):
            ui.label(name).classes('text-xs font-bold uppercase mt-1').style(f'color: {color}; letter-spacing: 0.12em;')

        def tt_header(title, sub_label=None):
            _ic, _tx = _split_icon(title)
            with ui.element('div').classes('w-full px-4 pt-3 pb-2 tt-chead'):
                with ui.row().classes('items-center gap-3 no-wrap'):
                    if _ic:
                        ui.html(f'<span class="tt-cbadge">{_ic}</span>')
                    ui.label(_tx).classes('tt-ctitle')
                if sub_label is not None:
                    return ui.label(sub_label).classes('text-xs').style('color: var(--tt-sub, #DCE6F0);')
            return None

        with ui.column().classes('w-full gap-0') as _top_holder:
            with ui.card().classes('w-full p-0 gap-0 overflow-hidden tt-card') as settings_card:
                tt_header('⚙️ Match settings')
                with ui.column().classes('w-full px-4 pt-2 pb-3 gap-2'):
                    tt_section('Tactic')
                    with ui.row().classes('w-full gap-2 no-wrap items-end'):
                        tactic_select = ui.select(['Normal', 'AIM', 'AOW', 'Counter', 'Creative', 'Long Shots'], value='Normal',
                                                  label='Team Tactic').props('dense').classes('flex-grow min-w-0')
                        tskill_input = ui.number('Tactic Skill Level', value=10.0, min=1.0, max=30.0, step=1.0).props('dense').classes('w-36')
                        # Normal has no tactic level: the box only shows for a real tactic
                        tskill_input.bind_visibility_from(tactic_select, 'value', backward=lambda v: v != 'Normal')
                    tactic_area = ui.row().classes('w-full gap-2 items-center')   # "use the level from the pitch"
                    tt_section('Attitude & venue')
                    with ui.row().classes('w-full items-center gap-2 flex-wrap'):
                        attitude_select = ui.toggle({'PIC (Play It Cool)': 'PIC', 'Normal': 'Normal', 'MOTS (Match of the Season)': 'MOTS'},
                                                    value='Normal') \
                            .props('dense no-caps unelevated toggle-color=ttus toggle-text-color=white').classes('tt-toggle tt-us').mark('lineup-attitude')
                        location_select = ui.toggle({'Away / neutral': 'Away / neutral', 'Home': 'Home', 'Derby': 'Derby'},
                                                    value='Away / neutral') \
                            .props('dense no-caps unelevated toggle-color=ttus toggle-text-color=white').classes('tt-toggle tt-us').mark('lineup-venue')
                    tt_section('Formation experience')
                    try:
                        fxp = dict(get_user_pref(user, 'formation_xp') or {})      # {formation: level 1-10}, your own
                    except Exception:
                        fxp = {}
                    with ui.row().classes('w-full items-center gap-2'):
                        fxp_label = ui.label('').classes('text-sm text-gray-300')
                        ui.button('📋 ' + tr('Formation experience'), on_click=lambda: open_fxp(), color=None) \
                            .props('unelevated no-caps dense').classes('tt-ghost').mark('lineup-fxp-btn')

                    def open_fxp():
                        with ui.dialog() as dlg, ui.card().classes('p-4').style('max-width: 520px;'):
                            ui.label(tr('Formation experience')).classes('text-base font-bold')
                            ui.label(tr("Paste the 'Formation Experience' block from your Hattrick team page, or set "
                                        'each formation yourself.')).classes('text-xs text-gray-400')
                            paste = ui.textarea(placeholder='5-5-0  poor\n4-4-2  formidable\n…').props('dense outlined autogrow') \
                                .classes('w-full').mark('lineup-fxp-paste')
                            opts = {0: '–', **{k: f'{tr(v)} ({k})' for k, v in FORMATION_XP_NAMES.items()}}
                            sels = {}
                            with ui.grid(columns=2).classes('w-full gap-2'):
                                for f in FORMATIONS_HT:
                                    sels[f] = ui.select(opts, value=int(fxp.get(f, 0) or 0), label=f).props('dense')

                            def _read(_=None):
                                for f, lv in parse_formation_xp(paste.value).items():
                                    if f in sels:
                                        sels[f].set_value(int(lv))
                            paste.on('blur', _read)

                            def _save():
                                _read()
                                fxp.clear()
                                fxp.update({f: int(s.value) for f, s in sels.items() if s.value})
                                try:
                                    set_user_pref(user, 'formation_xp', dict(fxp))
                                except Exception:
                                    pass
                                dlg.close()
                                render_side(); live_recalc()
                            with ui.row().classes('w-full justify-end gap-2 mt-2'):
                                ui.button(tr('Cancel'), on_click=dlg.close).props('flat no-caps')
                                ui.button(tr('Save'), on_click=_save).props('unelevated no-caps color=primary').mark('lineup-fxp-save')
                        dlg.open()
                    tt_section('Team')
                    # One box each: the exact number, with Hattrick's name for it shown right in the box (6.5 -> content)
                    from ht_engine import TS_LEVELS, TC_LEVELS, level_name
                    with ui.grid(columns=2).classes('w-full gap-3'):
                        ts_input = ui.number(tr('Team spirit'), value=5.0, min=0.1, max=10.99, step=0.01).props('dense').classes('w-full')
                        tc_input = ui.number(tr('Team confidence'), value=5.0, min=0.0, max=9.99, step=0.01).props('dense').classes('w-full')

                    def _name_suffix(num, names):
                        num.props(f'suffix="{tr(level_name(num.value, names))}"')
                    def _open_ts_calc():
                        if ts_calc.get('ts') is not None:
                            ts_calc['ts'].set_value(ts_input.value)
                        lu_select('ts')
                    with ts_input.add_slot('append'):
                        ui.button(icon='psychology', on_click=_open_ts_calc).props('flat dense round size=sm') \
                            .tooltip(tr('Team spirit calculator')).mark('lineup-ts-calc')
                    _name_suffix(ts_input, TS_LEVELS)
                    _name_suffix(tc_input, TC_LEVELS)
                    ts_input.on_value_change(lambda e: _name_suffix(ts_input, TS_LEVELS))
                    tc_input.on_value_change(lambda e: _name_suffix(tc_input, TC_LEVELS))
                    _ts_txt = lambda: f"{ts_input.value} ({tr(level_name(ts_input.value, TS_LEVELS))})"
                    _tc_txt = lambda: f"{tc_input.value} ({tr(level_name(tc_input.value, TC_LEVELS))})"
                    tt_section('Coach & weather')
                    _coach_keys = list(COACH_MULTIPLIERS.keys())
                    _coach_mid = _coach_keys.index('Neutral Coach') if 'Neutral Coach' in _coach_keys else len(_coach_keys) // 2
                    with ui.row().classes('w-full items-center gap-3 no-wrap'):
                        ui.label('100% DEF').classes('text-xs text-gray-400')
                        coach_slider = ui.slider(min=0, max=len(_coach_keys) - 1, step=1, value=_coach_mid) \
                            .props('dense color=blue-grey-5 markers').classes('flex-grow')
                        ui.label('100% ATT').classes('text-xs text-gray-400')
                    with ui.grid(columns=2).classes('w-full gap-3'):
                        coach_select = ui.select(_coach_keys, value=_coach_keys[_coach_mid], label='Coach Setting').props('dense').classes('w-full')
                        weather_select = ui.select(list(WEATHER_SPECIALTY_MULT.keys()), value='Normal / Overcast', label='Weather').props('dense').classes('w-full')
                    # slider and drop-down are one setting: everything calculates from coach_select
                    coach_slider.on_value_change(lambda e: coach_select.set_value(_coach_keys[int(e.value)])
                                                 if coach_select.value != _coach_keys[int(e.value)] else None)
                    coach_select.on_value_change(lambda e: coach_slider.set_value(_coach_keys.index(e.value))
                                                 if e.value in _coach_keys and int(coach_slider.value) != _coach_keys.index(e.value) else None)

            with ui.card().classes('w-full p-0 gap-0 overflow-hidden tt-card') as ratings_card:
                ratings_sub = tt_header('🏁 Sector ratings', 'Put players on the pitch: the ratings follow every change you make')
                ratings_area = ui.column().classes('w-full px-4 pt-2 pb-3 gap-2')

        # Live ratings: every change (settings, players, roles) recalculates after a short pause,
        # so typing a number or dragging the slider doesn't recalculate on every step.
        def _live_tick():
            live_timer.deactivate()
            try:
                if build_lineup_players()[0]:
                    calculate()
            except Exception:
                pass
        live_timer = ui.timer(0.35, _live_tick, active=False)

        def live_recalc(_=None):
            live_timer.deactivate()
            live_timer.activate()

        slot_widgets = {}
        ALL_SLOTS = [s for row in PITCH_LAYOUT for s in row]

        def slot_role(prow, roles, forced=None):
            """The order a player gets in a slot, the same for Auto-Fill and for picking him by hand: the formation's
            order for the slot, otherwise the normal order. His position label (NWB, SHWB, OIM, ...) plays no part:
            on the pitch only his skills and the order count. A powerful forward gets PNF (= normal forward)."""
            if forced in roles:
                if forced == 'PNF' and clean_spec(prow.get('Specialiteit', 'None')) != 'Powerful':
                    return 'NFW' if 'NFW' in roles else roles[0]
                return forced
            return next((r for r in roles if r in NORMAL_ROLES), roles[0])

        def player_slot_score(prow, pos_label, roles, forced=None):
            """Best (score, role) for this player in this slot. forced: the formation's role for the slot."""
            skills = _player_skills(prow)
            status = get_player_status(safe_float(prow.get('Vorm'), 6.0), safe_float(prow.get('Conditie'), 6.0),
                                       safe_float(prow.get('Ervaring'), 4.0))
            if forced == 'PNF' and clean_spec(prow.get('Specialiteit', 'None')) != 'Powerful':
                return (0.0, 'PNF')             # the PNF slot is for a powerful forward only
            role = slot_role(prow, roles, forced)
            weights = get_role_weights(get_predictor_key(pos_label, weights_role(role, clean_spec(prow.get('Specialiteit', 'None')))))
            if not weights:
                return (0.0, role)
            sc = sum(w * skills.get(sk, 0.0) for sw in weights.values() for sk, w in sw.items()) * status
            return (sc, role)

        def best_assignment(slot_ids, pool, forced_roles=None):
            """Optimal player-to-slot assignment (Hungarian method) for the given slots."""
            slots = [s for s in ALL_SLOTS if s[0] in slot_ids]
            rows = list(pool.iterrows())
            if not rows or not slots:
                return 0.0, {}
            forced_roles = dict(forced_roles or {})
            # PNF slot: only when there's a powerful forward in the pool, otherwise a normal forward.
            if 'PNF' in forced_roles.values() and not any(
                    clean_spec(r.get('Specialiteit', 'None')) == 'Powerful'
                    for _, r in rows):
                forced_roles = {k: ('NFW' if v == 'PNF' else v) for k, v in forced_roles.items()}
            score = np.zeros((len(rows), len(slots)))
            role = {}
            for i, (_, prow) in enumerate(rows):
                for j, (sid, lbl, roles) in enumerate(slots):
                    score[i, j], role[(i, j)] = player_slot_score(prow, lbl, roles, forced_roles.get(sid))
            ri, ci = linear_sum_assignment(-score)
            assign = {slots[j][0]: (rows[i][1]['Speler'], role[(i, j)]) for i, j in zip(ri, ci) if score[i, j] > 0}
            return float(sum(score[i, j] for i, j in zip(ri, ci))), assign

        def active_slot_ids():
            f = formation_select.value
            return set(FORMATIONS[f]) if f in FORMATIONS else {s[0] for s in ALL_SLOTS}

        DEF_SLOTS = ['LWB', 'LCD', 'CD', 'RCD', 'RWB']
        MID_SLOTS = ['LW', 'LIM', 'CM', 'RIM', 'RW']
        FWD_SLOTS = ['LFW', 'CFW', 'RFW']

        def filled(sid):
            w = slot_widgets.get(sid)
            return bool(w) and w['player'].value not in (None, '-- Empty --')

        def lineup_formation():
            """The lineup actually on the pitch, e.g. '4-4-2' (for the ratings / score predictor)."""
            d, m, f = (sum(filled(s) for s in grp) for grp in (DEF_SLOTS, MID_SLOTS, FWD_SLOTS))
            return f'{d}-{m}-{f}', d + m + f + (1 if filled('K') else 0)

        def apply_filter(_=None):
            for sid, w in slot_widgets.items():
                cur = w['player'].value
                w['player'].set_options(_small_opts(cur), value=cur)      # full list again when opened
                _attach_specs(w['player'], w['player'].options, getattr(w['player'], '_tt_short', False))

        def auto_fill():
            pool = df_raw[df_raw['Speler'].isin(set(get_filtered_names()))].dropna(subset=['Speler'])
            if pool.empty:
                ui.notify('⚠️ No players in this filter.', type='warning')
                return
            if formation_select.value == BEST_FORMATION:
                # Only formations with two central defenders and two wing-backs (4-5-1, 4-4-2, 4-3-3):
                # three CDs instead of wing-backs isn't how national teams are normally set up.
                best = max(((best_assignment(set(ids), pool), name) for name, ids in FORMATIONS.items()
                            if name.startswith('4-')), key=lambda x: x[0][0])
                (_, assignment), chosen = best
                formation_select.set_value(chosen)
                ui.notify(f'🪄 Best formation for these players: {chosen}', type='positive')
            else:
                _, assignment = best_assignment(active_slot_ids(), pool, FORMATION_ROLES.get(formation_select.value))
            for sid, w in slot_widgets.items():
                if w.get('col') is not None:      # pitch slots: empty the ones outside the formation
                    w['player'].set_value('-- Empty --')
            # At most one winger towards middle: a second WTM plays as a normal winger.
            if assignment.get('LW', (None, ''))[1] == 'WTM' and assignment.get('RW', (None, ''))[1] == 'WTM':
                assignment['RW'] = (assignment['RW'][0], 'NW')
            for sid, (pname, prole) in assignment.items():
                put_player(slot_widgets[sid], pname)
                slot_widgets[sid]['role'].set_value(prole)
            used = {p for p, _ in assignment.values()}
            active = active_slot_ids()
            rest = []
            for _, prow in pool.iterrows():
                if prow['Speler'] in used:
                    continue
                rest.append((max(player_slot_score(prow, lbl, roles)[0] for sid, lbl, roles in ALL_SLOTS if sid in active),
                             prow['Speler']))
            bench = [p for _, p in sorted(rest, reverse=True)[:5]]
            for i in range(1, 6):
                put_player(slot_widgets[f'SUB{i}'], bench[i - 1] if i <= len(bench) else '-- Empty --')

        # Pitch: five fixed columns (left wing .. right wing), so every line lines up as a formation.
        SLOT_COL = PITCH_COL
        LINE_NAMES = ['Attack', 'Midfield', 'Defence', 'Keeper']
        with ui.card().classes('w-full p-0 gap-0 overflow-hidden tt-card') as pitch_card:
            pitch_sub = tt_header('⚽ Lineup', 'Choose a player and role per position, or let Auto-Fill pick the best XI')
            with ui.column().classes('w-full px-4 pt-3 pb-3 gap-1'):
                with ui.row().classes('w-full gap-2 items-end flex-wrap'):
                    filter_select = ui.select(filter_opts, value=ALL_PLAYERS, label='Players from (country / watchlist)').props('dense').classes('w-64')
                    abroad_cb = ui.switch('✈️ Abroad only').props('dense')
                    formation_select = ui.select([BEST_FORMATION, DEFAULT_FORMATION] + [f for f in FORMATIONS if f != DEFAULT_FORMATION],
                                                 value=DEFAULT_FORMATION, label='Formation').props('dense').classes('w-48')
                    TAKER_AUTO = '(best set pieces on the pitch)'
                    taker_select = ui.select([TAKER_AUTO], value=TAKER_AUTO, label='Set-piece taker').props('dense').classes('w-60')
                    ui.button('🪄 Auto-Fill Best XI', on_click=lambda: auto_fill(), color=None).props('no-caps').classes('tt-goldbtn')
                # Above the pitch (admin only, next to his Calculation switch): what the two methods differ in.
                if str(user).strip().lower() == 'admin':
                    ui.label(tr('Calculation: same midfield at TS 5; with other team spirit NT Sheet √(TS/7,2) and '
                                'Tooltrick √(TS+0,5) differ a little (up to ±2%)')) \
                        .classes('w-full text-right text-xs mt-2').style('color: var(--tt-sub,#9FB0C3);').mark('lineup-mid-note')
                with ui.element('div').classes('w-full mt-2 tt-pitch'):
                    ui.html(PITCH_LINES_SVG).classes('tt-pitch-lines')
                    rat_box = ui.html('').classes('tt-onpitch tt-ratbox')
                    tac_box = ui.html('').classes('tt-onpitch tt-tacbox')
                    cap_tag = ui.html('').classes('tt-onpitch tt-captag')
                    match_tag = ui.html('').classes('tt-onpitch tt-matchtag').mark('lineup-match-tag')
                    # Everyone calculates the way the BLANCO NT HT Predictor sheet does (what the users work with);
                    # only the admin can switch to Tooltrick's own method, to compare and analyse it.
                    IS_ADMIN = str(user).strip().lower() == 'admin'
                    with ui.column().classes('tt-onpitch tt-mmbox gap-0 items-end') as _mm_box:
                      with ui.row().classes('items-center gap-1 no-wrap'):
                        ui.label(tr('Calculation')).classes('tt-mm-lbl')
                        try:
                            _mm = (get_user_pref(user, 'lineup_mid_method') or 'NT Sheet') if IS_ADMIN else 'NT Sheet'
                        except Exception:
                            _mm = 'NT Sheet'
                        mid_method = ui.toggle({'Tooltrick': 'Tooltrick', 'NT Sheet': 'NT Sheet'},
                                               value=_mm if _mm in ('Tooltrick', 'NT Sheet') else 'NT Sheet') \
                            .props('dense no-caps unelevated toggle-color=ttus toggle-text-color=white').classes('tt-toggle tt-us') \
                            .mark('lineup-mid-method')

                        def _keep_mm(e):
                            try:
                                set_user_pref(user, 'lineup_mid_method', e.value)
                            except Exception:
                                pass
                        mid_method.on_value_change(_keep_mm)
                    if not IS_ADMIN:
                        _mm_box.set_visibility(False)
                        rat_box.classes('tt-ratbox-top')
                    for line_idx, row_slots in enumerate(PITCH_ROWS_SCREEN):
                        with ui.grid(columns=5).classes('w-full gap-2 tt-pitch-row' + (' tt-row-top' if line_idx == 0 else '')):
                            for slot_id, pos_label, allowed_roles in sorted(row_slots, key=lambda s: SLOT_COL.get(s[0], 3)):   # screen order
                                with ui.column().classes('gap-0 min-w-0 tt-slot items-center').style(f'grid-column: {SLOT_COL.get(slot_id, 3)};') as slot_col:
                                    _short = 'GK' if slot_id == 'K' else pos_label.split(' ')[0]
                                    _side = {'(LI)': 'L', '(RE)': 'R', '(CNT)': 'C'}.get(pos_label.split(' ')[-1], '')
                                    tok = ui.html(f'<div class="tt-tok">{_short}<small>{_side}</small></div>')
                                    p_select = _picker(pos_label, True)
                                    r_select = ui.select({r: tr(ORDER_NAMES.get(r, r)) for r in allowed_roles}, value=allowed_roles[0]).props('dense borderless') \
                                        .classes('w-full text-xs')
                                    r_select.bind_visibility_from(p_select, 'value', backward=lambda v: v != '-- Empty --')
                                    slot_widgets[slot_id] = {'player': p_select, 'role': r_select, 'col': slot_col,
                                                             'tok': tok, 'tok_text': (_short, _side)}

                                    def _own_role(e, r_select=r_select, allowed=allowed_roles, slot_id=slot_id):
                                        # a player picked by hand gets the same order as Auto-Fill would give him here
                                        name = e.value if e.value != '-- Empty --' else None
                                        if not name or df_raw.empty:
                                            return
                                        rows = df_raw[df_raw['Speler'] == name]
                                        if not rows.empty:
                                            forced = FORMATION_ROLES.get(formation_select.value, {}).get(slot_id)
                                            role = slot_role(rows.iloc[0], list(allowed), forced)
                                            if r_select.value != role:
                                                r_select.set_value(role)
                                    p_select.on_value_change(_own_role)
                rat_line = ui.column().classes('w-full gap-2 mt-3 items-start')
                tt_section('Bench')
                with ui.grid(columns=5).classes('w-full gap-2'):
                    for i in range(1, 6):
                        sub_id = f'SUB{i}'
                        with ui.column().classes('min-w-0 gap-0 tt-slot'):
                            sub_select = _picker(f'Substitute {i}', False)
                        slot_widgets[sub_id] = {'player': sub_select, 'role': None, 'col': None}

        filter_select.on_value_change(apply_filter)
        abroad_cb.on_value_change(apply_filter)

        # ── Layout: the pitch full width; match settings and the captain picker below it ──
        # (the ratings, the formation + tactic level and the captain show in boxes on the pitch)
        with ui.column().classes('w-full gap-4 mb-2') as _main:
            _pitch_holder = ui.column().classes('w-full gap-4 min-w-0')
            with ui.grid(columns=2).classes('w-full gap-4 items-stretch tt-lu-main'):
                _left = ui.column().classes('w-full gap-4 min-w-0')
                _right = ui.column().classes('w-full gap-4 min-w-0')
        _main.move(_top_holder, target_index=0)
        pitch_card.move(_pitch_holder)
        ratings_card.move(_left)
        ratings_card.set_visibility(False)   # the ratings now show in the box on the pitch
        settings_card.move(_left)
        with _right:
            with ui.card().classes('w-full p-0 gap-0 overflow-hidden tt-card'):
                tt_header('©️ Captain picker', 'Ranked by the team experience he gives: (11 players + captain) / 12 × his leadership')
                captain_area = ui.column().classes('w-full px-4 pt-3 pb-4 gap-2')

        # Captain and team experience: by default the captain who gives the most team experience; you can pick another one,
        # change his leadership (the sheet types it in too) and fill in a player's real experience when his data has 4
        # (also what an import fills in without experience). Only this lineup uses these values; the roster isn't touched.
        cap_state = {'name': None}          # None = the best one for team experience
        lead_over, xp_over = {}, {}         # name -> leadership / experience typed in here
        xp_whatif = {'shift': 0.0}          # extra experience for every player (the team experience slider; not saved)
        temp_players = set()                # players loaded from a saved lineup (not in this roster)

        def team_xp_now(lp):
            _xp = lambda p: safe_float(p.get('Ervaring', 4.0), 4.0)
            players = [(p.get('Speler', '?'), _xp(p), lead_over.get(p.get('Speler'), safe_float(p.get('Leiderschap', 0))))
                       for p in lp.values()]
            if not players:
                return None
            cands = captain_ranking(players)
            pick = next((c for c in cands if c[1] == cap_state['name']), None) or cands[0]
            return {'txp': pick[0], 'name': pick[1], 'lead': pick[2], 'xp': pick[3], 'cands': cands,
                    'chosen': pick[1] == cap_state['name']}

        def render_side():
            lp, _ = build_lineup_players()
            lv = tactic_levels_from_lineup(lp)
            cur = tactic_select.value
            key = {'Long Shots': 'LS', 'AIM': 'AIM', 'AOW': 'AIM', 'Counter': 'CA'}.get(cur)
            # the box on the pitch: formation, tactic levels and HatStats
            _f = lambda v: f"{v:.1f}" if v is not None else '–'
            _sr = last_sector_ratings.get('value') or {}
            _hs = f"{hatstats(_sr):.0f}" if (lp and _sr) else '–'
            rows = ''.join(f'<div class="tt-tb-r{" tt-tb-on" if key == k else ""}"><span>{tr(lab)}</span><b>{_f(lv.get(k))}</b></div>'
                           for k, lab in (('LS', 'Long shots'), ('AIM', 'AIM/AOW'), ('CA', 'Counter')))
            _fm = lineup_formation()[0] if lp else None
            _lv = int(fxp.get(_fm, 0) or 0) if _fm else 0
            _fx_txt = f'{tr(FORMATION_XP_NAMES[_lv])} ({_lv})' if _lv else tr('not set')
            fxp_label.set_text(f'{_fm}: {_fx_txt}' if _fm else tr('Put players on the pitch first.'))
            tac_box.set_content(
                f'<div class="tt-tb-fm"><span>{tr("Formation")}</span><b>{_fm or "–"}</b></div>'
                + (f'<div class="tt-tb-r"><span>{tr("Formation exp.")}</span><b>{_fx_txt}</b></div>' if _fm else '') +
                f'<div class="tt-tb-h">{tr("Tactic level")}</div>{rows}'
                f'<div class="tt-tb-r tt-tb-hs"><span>HatStats</span><b>{_hs}</b></div>')
            tactic_area.clear()
            if key and lv.get(key) is not None:
                with tactic_area:
                    ui.button(trf('Use {} as the tactic skill level', f"{min(30.0, max(1.0, lv[key])):.1f}"), color=None,
                              on_click=lambda v=lv[key]: tskill_input.set_value(round(min(30.0, max(1.0, v)), 1))) \
                        .props('unelevated no-caps dense').classes('tt-ghost')
            captain_area.clear()
            # Team experience (Hattrick: experience of the 11 + the captain's, / 12, x (1 - (7 - leadership) / 20)); it
            # decides the chance of disorganization in cup, ladder, tournament, qualification and NT matches.
            _xp = lambda p: safe_float(p.get('Ervaring', 4.0), 4.0)
            tx = team_xp_now(lp)
            cands = tx['cands'] if tx else []
            # 4 is also what an import fills in when its file had no experience: worth a look for older players
            _check = [p.get('Speler', '?') for p in lp.values() if _xp(p) == 4.0 or p.get('Speler') in xp_over]
            _att = {'PIC (Play It Cool)': 'PIC', 'MOTS (Match of the Season)': 'MOTS'}.get(attitude_select.value, tr('Normal'))
            _ven = tr('Away') if str(location_select.value).startswith('Away') else tr(str(location_select.value))
            cap_tag.set_content(f'©️ {tr("Captain")}: <b>{tx["name"]}</b>' if tx else '')
            match_tag.set_content(f'{_att}<i>|</i>{_ven}')
            with captain_area:
                if not tx:
                    ui.label('Put players on the pitch to pick a captain.').classes('text-sm text-gray-400')
                    return
                with ui.row().classes('w-full items-center justify-between gap-3 no-wrap'):
                    ui.label(trf('Captain: {} (leadership {:g})', tx['name'], tx['lead'])).classes('font-semibold truncate')
                    with ui.column().classes('gap-0 items-end'):
                        ui.label(f"{tx['txp']:.2f}").classes('tt-kvv text-yellow-400').mark('lineup-team-xp')
                        ui.label(tr('team experience')).classes('text-xs text-gray-400')
                ui.label(tr('Most team experience as captain:')).classes('text-xs text-gray-400 mt-1')
                for i, (txp, nm, ld, xp) in enumerate(cands[:5]):
                    with ui.row().classes('w-full items-center gap-3 no-wrap tt-capt'):
                        ui.label(str(i + 1)).classes('tt-capn' + (' tt-capn-on' if nm == tx['name'] else ''))
                        with ui.column().classes('gap-0 min-w-0 flex-grow'):
                            ui.label(nm).classes('font-semibold truncate')
                            ui.label(trf('leadership {} · experience {}', f"{ld:.0f}", f"{xp:.0f}")).classes('text-xs text-gray-400')
                        with ui.column().classes('gap-0 items-end'):
                            ui.label(f'{txp:.2f}').classes('tt-kvv' + (' text-yellow-400' if nm == tx['name'] else ''))
                            ui.label(tr('team experience')).classes('text-xs text-gray-400')
                # XP SLIDER: slide the team experience; every player gets the same extra experience (what-if, not saved)
                _lf = 1.0 - (7.0 - float(tx['lead'])) / 20.0
                _real = tx['txp'] - xp_whatif['shift'] * _lf
                ui.label('XP SLIDER').classes('tt-mm-lbl mt-2').style('font: 600 10px Oswald, sans-serif; letter-spacing: .12em; color: var(--tt-sub,#9FB0C3);')

                def _xp_set(v, real=_real, lf=_lf):
                    v = min(max(float(v), 0.0), 30.0)
                    xp_whatif['shift'] = round((v - real) / lf, 4) if abs(v - real) > 1e-6 else 0.0
                    refresh_pitch_preview(); live_recalc()
                with ui.row().classes('w-full items-center gap-3 no-wrap'):
                    xs = ui.slider(min=round(max(1.0, _real - 5), 2), max=25.0, step=0.01, value=round(tx['txp'], 2)) \
                        .props('dense').classes('w-48').mark('lineup-xp-slider')
                    xbox = ui.number(value=round(tx['txp'], 2), min=0, max=30, step=0.01, format='%.2f') \
                        .props('dense outlined').classes('w-24').mark('lineup-xp-box')
                    xs.on('change', lambda e: _xp_set(e.args if isinstance(e.args, (int, float, str)) else xs.value))
                    xs.on('update:model-value', lambda e: xbox.set_value(round(float(e.args), 2))
                          if isinstance(e.args, (int, float, str)) else None, throttle=0.1)
                    xbox.on('keydown.enter', lambda: _xp_set(xbox.value) if xbox.value is not None else None)
                    xbox.on('blur', lambda: _xp_set(xbox.value) if xbox.value is not None and
                            abs(float(xbox.value) - float(xs.value)) > 1e-6 else None)
                    if xp_whatif['shift']:
                        ui.button(icon='restart_alt', on_click=lambda: (xp_whatif.update(shift=0.0), refresh_pitch_preview(),
                                                                       live_recalc()), color=None) \
                            .props('flat round dense size=sm').classes('tt-ghost').mark('lineup-xp-real')
                _n = len(lp)
                ui.label(tr('Counts in cup, ladder, tournament, qualification and national team matches: the higher, the '
                            'smaller the chance of disorganization. Not in league matches or friendlies.')
                         + ('' if _n >= 11 else ' ' + trf('({} of 11 players on the pitch)', _n))).classes('text-xs text-gray-400')
                if _check:
                    ui.label('⚠️ ' + tr('Experience 4: is that right? Tooltrick also uses 4 when an import had no experience. '
                                       'Type the real experience here (only this lineup, also in its ratings):')) \
                        .classes('text-xs text-yellow-400')
                    with ui.row().classes('w-full gap-2 flex-wrap'):
                        for nm in _check:
                            p = next(q for q in lp.values() if q.get('Speler') == nm)
                            xin = ui.number(str(nm).split(' ')[-1], value=_xp(p), min=0, max=30, step=1) \
                                .props('dense').classes('w-28').mark('lineup-xp-' + str(nm))

                            def _set_xp(_=None, nm=nm, xin=xin):
                                if xin.value is None:
                                    return
                                xp_over[nm] = float(xin.value)
                                refresh_pitch_preview(); live_recalc()
                            xin.on('blur', _set_xp)
                            xin.on('keydown.enter', _set_xp)

        SLOT_POS_LABEL = {sid: lbl for row in PITCH_LAYOUT for sid, lbl, _ in row}

        def build_lineup_players():
            lineup_players, used_players = {}, []
            for row_slots in PITCH_LAYOUT:
                for slot_id, pos_label, allowed_roles in row_slots:
                    sel_p = slot_widgets[slot_id]['player'].value
                    if sel_p and sel_p != '-- Empty --':
                        p_row_db = df_raw[df_raw['Speler'] == sel_p].iloc[0]
                        p_dict = p_row_db.to_dict()
                        p_dict['Positie'] = slot_widgets[slot_id]['role'].value
                        if sel_p in xp_over:          # experience typed in on this page (this lineup only)
                            p_dict['Ervaring'] = xp_over[sel_p]
                        if xp_whatif['shift']:        # the team experience slider: everyone the same extra experience
                            p_dict['Ervaring'] = max(0.0, safe_float(p_dict.get('Ervaring'), 4.0) + xp_whatif['shift'])
                        lineup_players[slot_id] = p_dict
                        used_players.append(sel_p)
            return lineup_players, used_players

        last_sector_ratings = {'value': {}}

        def refresh_taker_options():
            names = [TAKER_AUTO] + sorted({w['player'].value for w in slot_widgets.values()
                                           if w.get('role') is not None and w['player'].value not in (None, '-- Empty --')})
            keep = taker_select.value if taker_select.value in names else TAKER_AUTO
            taker_select.set_options(names, value=keep)

        def set_piece_summary(lineup_players):
            """ISP attack/defence (HO formulas), keeper GK/SH and #PNF/#CD/#PDIM of this lineup."""
            # Indirect free kicks use the skills after form, stamina and experience (Unwritten Manual 13), like the ratings
            def sk(p):
                st = get_player_status(safe_float(p.get('Vorm'), 6.0), safe_float(p.get('Conditie'), 6.0),
                                       safe_float(p.get('Ervaring'), 4.0))
                return {k: float(safe_float(p.get(k, 0))) * st for k in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH')}
            keeper = sk(lineup_players['K']) if 'K' in lineup_players else None
            players = [sk(p) if sid != 'K' else keeper for sid, p in lineup_players.items()]
            taker = None
            if taker_select.value not in (None, TAKER_AUTO):
                for p in lineup_players.values():
                    if p.get('Speler') == taker_select.value:
                        taker = sk(p)
            if taker is None:
                outf = [(sid, p) for sid, p in lineup_players.items() if sid != 'K'] or list(lineup_players.items())
                tsid, tp = max(outf, key=lambda it: float(safe_float(it[1].get('SH', 0)))) if outf else (None, None)
                taker = sk(tp) if tp is not None else None
                taker_name = tp.get('Speler') if tp is not None else '-'
            else:
                taker_name = taker_select.value
            att, dfn = indirect_set_piece_ratings(players, keeper, taker)
            return {'isp': {'att': round(att, 2), 'def': round(dfn, 2)}, 'taker': taker_name,
                    'keeper': {'gk': round(keeper['GK'], 2), 'sh': round(keeper['SH'], 2)} if keeper else None,
                    'counts': special_event_counts(lineup_players)}

        def refresh_badges(lineup_players):
            """Red C on the captain's token, blue SP on the set-piece taker's (the one chosen, or the auto pick)."""
            cap = taker = None
            try:
                if lineup_players:
                    cap = (team_xp_now(lineup_players) or {}).get('name')
                    taker = set_piece_summary(lineup_players).get('taker')
            except Exception:
                pass
            for sid, w in slot_widgets.items():
                if w.get('tok') is None:
                    continue
                name = w['player'].value
                short, side = w['tok_text']
                extra = ''
                if name and name != '-- Empty --':
                    if name == cap:
                        extra += f'<i class="tt-cap">C</i>'
                    if name == taker:
                        extra += f'<i class="tt-sp">SP</i>'
                html = f'<div class="tt-tok">{short}<small>{side}</small>{extra}</div>'
                if w['tok'].content != html:
                    w['tok'].set_content(html)

        def refresh_pitch_preview():
            refresh_taker_options()
            lineup_players, _ = build_lineup_players()
            try:
                render_side()
            except NameError:
                pass
            try:
                refresh_badges(lineup_players)
            except NameError:
                pass

        def _one_place_only(e, slot_id):
            # a player can only stand in one place: picking him here empties the spot (or bench seat) he came from
            name = e.value
            if not name or name == '-- Empty --':
                return
            for sid, w in slot_widgets.items():
                if sid != slot_id and w['player'].value == name:
                    w['player'].set_value('-- Empty --')

        for slot_id, widgets in slot_widgets.items():
            widgets['player'].on_value_change(lambda e, slot_id=slot_id: _one_place_only(e, slot_id))
            widgets['player'].on_value_change(lambda e: (refresh_pitch_preview(), live_recalc()))
            if widgets['role'] is not None:
                widgets['role'].on_value_change(lambda e: (refresh_pitch_preview(), live_recalc()))

        # (the old 'Field picture' is gone: the formation shows in the box on the pitch)
        refresh_pitch_preview()

        warning_area = ui.column().classes('w-full')
        results_area = ui.column().classes('w-full')

        def calculate():
            warning_area.clear()
            results_area.clear()

            lineup_players, used_players = build_lineup_players()

            dupes = sorted({p for p in used_players if used_players.count(p) > 1})
            if dupes:
                with warning_area:
                    ui.label(f"⚠️ Same player in multiple slots: {', '.join(dupes)}. Fix before calculating.").classes('text-yellow-400')
            if len(used_players) > 11:
                with warning_area:
                    ui.label(f'⚠️ {len(used_players)} players selected — a valid lineup needs exactly 11.').classes('text-yellow-400')

            if not lineup_players:
                with warning_area:
                    ui.label('⚠️ Select at least one player on the pitch first.').classes('text-yellow-400')
                return

            SLOT_POS_LABEL = {sid: lbl for row in PITCH_LAYOUT for sid, lbl, _ in row}
            # Tooltrick method: HTPL's team spirit curve sqrt(TS + 0.5) (Nov 30 2026; was the guide table ^1.2, 1-2.5%
            # higher at every TS). The NT Sheet method below keeps the sheet's own sqrt(TS / 7.2).
            ts_mult = htpl_team_spirit_multiplier(ts_input.value)
            tc_mult = get_team_confidence_multiplier(tc_input.value)
            coach_def, coach_off = COACH_MULTIPLIERS.get(coach_select.value, (1.0, 1.0))
            mid_m, rd_m, cd_m, ld_m, ra_m, ca_m, la_m = get_tactic_mults(tactic_select.value)
            tactic_fx = min(max(float(tskill_input.value), 0.0) / 20.0, 1.0)
            eff = lambda raw: 1.0 + (raw - 1.0) * tactic_fx
            TACTIC_MULT_BY_SECTOR = {'MID': eff(mid_m), 'RD': eff(rd_m), 'CD': eff(cd_m), 'LD': eff(ld_m), 'RA': eff(ra_m), 'CA': eff(ca_m), 'LA': eff(la_m)}
            SECTOR_BUCKET = {'CD': 'def', 'RD': 'def', 'LD': 'def', 'MID': 'mid', 'CA': 'att', 'RA': 'att', 'LA': 'att'}
            COACH_MULT_BY_BUCKET = {'def': coach_def, 'mid': 1.0, 'att': coach_off}
            SECTOR_CONSTANTS = {'MID': 0.266, 'RD': 0.67, 'CD': 0.375, 'LD': 0.67, 'RA': 0.47, 'CA': 0.3675, 'LA': 0.47}
            POSITION_CLUSTER_PENALTY = {'CD': {1: 1.0, 2: 0.964, 3: 0.900}, 'IM': {1: 1.0, 2: 0.935, 3: 0.825}, 'FW': {1: 1.0, 2: 0.945, 3: 0.865}}
            loc_mult = LOCATION_MULTIPLIERS.get(location_select.value, 1.0)
            att_mult = ATTITUDE_MULTIPLIERS.get(attitude_select.value, 1.0)
            sheet_mid = (not IS_ADMIN) or mid_method.value == 'NT Sheet'
            if sheet_mid:   # the BLANCO NT HT Predictor sheet's midfield factors (overcrowding stays Tooltrick's own)
                ts_mult = sheet_team_spirit_multiplier(ts_input.value)
                loc_mult = SHEET_MID_LOCATION.get(location_select.value, 1.0)
                att_mult = SHEET_MID_ATTITUDE.get(attitude_select.value, 1.0)

            cd_count = sum(1 for slot in ['LCD', 'CD', 'RCD'] if slot in lineup_players)
            im_count = sum(1 for slot in ['LIM', 'CM', 'RIM'] if slot in lineup_players)
            fw_count = sum(1 for slot in ['LFW', 'CFW', 'RFW'] if slot in lineup_players)

            contributions = {}
            for slot_id, prow in lineup_players.items():
                pos_label = SLOT_POS_LABEL[slot_id]
                role_code = str(prow.get('Positie', '') or '')
                specialty = clean_spec(prow.get('Specialiteit', 'None'))
                weights = get_role_weights(get_predictor_key(pos_label, weights_role(role_code, specialty)))
                status_mult = get_player_status(safe_float(prow.get('Vorm'), 6.0), safe_float(prow.get('Conditie'), 6.0), safe_float(prow.get('Ervaring'), 4.0))
                # Midfield: form x stamina only; experience comes in as a small rating bonus (WesselV1)
                # further on. Defence and attack keep BLANCO's experience factor (their calibration).
                status_mid = get_player_status(safe_float(prow.get('Vorm'), 6.0), safe_float(prow.get('Conditie'), 6.0),
                                               safe_float(prow.get('Ervaring'), 4.0), with_experience=False)
                weather_mult = get_weather_multiplier(weather_select.value, specialty)
                stack_type = get_stack_combo_type(role_code, specialty)
                skills = _player_skills(prow)
                pos_penalty = 1.0
                if slot_id in ['LCD', 'CD', 'RCD']: pos_penalty = POSITION_CLUSTER_PENALTY['CD'].get(cd_count, 1.0)
                elif slot_id in ['LIM', 'CM', 'RIM']: pos_penalty = POSITION_CLUSTER_PENALTY['IM'].get(im_count, 1.0)
                elif slot_id in ['LFW', 'CFW', 'RFW']: pos_penalty = POSITION_CLUSTER_PENALTY['FW'].get(fw_count, 1.0)
                per_sector_raw = {sector: sum(w * skills.get(sk, 0.0) for sk, w in sw.items()) for sector, sw in weights.items()}
                contributions[slot_id] = {
                    'player': prow.get('Speler', '?'), 'role': role_code, 'specialty': specialty,
                    'status_mult': status_mult, 'weather_mult': weather_mult, 'stack_type': stack_type,
                    'pos_penalty': pos_penalty, 'per_sector_raw': per_sector_raw,
                    'status_mid': status_mid, 'xp': safe_float(prow.get('Ervaring'), 4.0),
                }

            by_stack = {}
            for slot_id, c in contributions.items():
                if c['stack_type']:
                    by_stack.setdefault(c['stack_type'], []).append(slot_id)
            for stack_type, slot_ids in by_stack.items():
                for i, slot_id in enumerate(sorted(slot_ids)):
                    contributions[slot_id]['stack_penalty'] = STACK_PENALTY_MULT.get(min(i + 1, 3), STACK_PENALTY_MULT[3])
            for slot_id, c in contributions.items():
                c.setdefault('stack_penalty', 1.0)
                mult = c['status_mult'] * c['weather_mult'] * c['stack_penalty'] * c['pos_penalty']
                # Midfield: half of BLANCO's experience factor + half of WesselV1's rating bonus (added
                # below); fits Finland's real-match ratings (Pernaug). Other sectors: BLANCO.
                _b = MID_EXPERIENCE_BLANCO_SHARE
                _st_mid = c['status_mid'] * (1.0 + _b * (c['status_mult'] / max(c['status_mid'], 1e-9) - 1.0))
                mult_mid = _st_mid * c['weather_mult'] * c['stack_penalty'] * c['pos_penalty']
                if sheet_mid:   # NT Sheet: the full experience factor in midfield too
                    mult_mid = c['status_mult'] * c['weather_mult'] * c['stack_penalty'] * c['pos_penalty']
                c['per_sector_final'] = {sector: val * (mult_mid if sector == 'MID' else mult)
                                         for sector, val in c['per_sector_raw'].items()}

            sector_totals = {}
            for c in contributions.values():
                for sector, val in c['per_sector_final'].items():
                    sector_totals[sector] = sector_totals.get(sector, 0.0) + val

            sector_ratings = {}
            for sector in ['LD', 'CD', 'RD', 'MID', 'LA', 'CA', 'RA']:
                raw_total = sector_totals.get(sector, 0.0)
                base_rating = (raw_total ** 1.2) * SECTOR_CONSTANTS.get(sector, 1.0)
                bucket = SECTOR_BUCKET[sector]
                morale_mult = (ts_mult * loc_mult * att_mult) if bucket == 'mid' else (tc_mult if bucket == 'att' else 1.0)
                final_raw = base_rating * morale_mult * COACH_MULT_BY_BUCKET[bucket] * TACTIC_MULT_BY_SECTOR[sector]
                sector_ratings[sector] = (final_raw / 4.0) + 1.0
                if sector == 'MID' and raw_total > 0 and not sheet_mid:
                    # the WesselV1 half of midfield experience: each player's bonus, weighted by his share
                    sector_ratings[sector] += (1.0 - MID_EXPERIENCE_BLANCO_SHARE) * sum(
                        c['per_sector_final'].get('MID', 0.0) / raw_total * experience_rating_bonus('MID', c['xp'])
                        for c in contributions.values() if c['per_sector_final'].get('MID', 0.0) > 0)

            last_sector_ratings['value'] = sector_ratings
            refresh_pitch_preview()
            team_hatstats = hatstats(sector_ratings)
            sp_info = set_piece_summary(build_lineup_players()[0])
            last_sector_ratings['sp'] = sp_info
            # Remembered for the Score Predictor ("📥 Load from Lineup Simulator").
            try:
                _lr = {
                    'ratings': {k: round(float(v), 2) for k, v in sector_ratings.items()},
                    'formation': lineup_formation()[0], 'tactic': tactic_select.value,
                    'attitude': attitude_select.value, 'location': location_select.value,
                    'hatstats': round(team_hatstats, 1), **sp_info,
                }
                set_user_pref(user, 'lineup_ratings', _lr)   # in the database: also on another device
            except Exception:
                pass

            # The ratings card at the top: large numbers per sector, in pitch order
            ratings_area.clear()
            _att_short = {'PIC (Play It Cool)': 'PIC', 'Normal': 'Normal', 'MOTS (Match of the Season)': 'MOTS'}
            ratings_sub.set_text(f"{lineup_formation()[0]} · {tactic_select.value} · {_att_short.get(attitude_select.value, attitude_select.value)}"
                                 f" · {location_select.value} · TS {_ts_txt()} · TC {_tc_txt()}")

            def tile(label, value, big=False):
                with ui.column().classes('tt-tile w-full gap-0 items-center'):
                    ui.label(label).classes('text-xs text-gray-300').style('letter-spacing: 0.06em;')
                    ui.label(f'{value:.2f}').classes('text-3xl font-bold' if big else 'text-2xl font-bold')
                    with ui.element('div').classes('w-full rounded mt-1').style('height: 4px; background: #33364A; overflow: hidden;'):
                        ui.element('div').style(f'height: 100%; width: {max(0.0, min(value / 20.0, 1.0)) * 100:.0f}%; background: {_C};')
            _r = lambda k: f"{sector_ratings.get(k, 0.0):.2f}"
            _c = lambda k, lab, cls='': f'<div class="{cls}"><b>{_r(k)}</b><span>{tr(lab)}</span></div>'
            _cm = (lambda k, lab, cls='': _c(k, 'Midfield (Tooltrick)' if k == 'MID' else lab, cls)) \
                if (IS_ADMIN and mid_method.value == 'Tooltrick') else _c
            rat_box.set_content(rating_box_html(_cm))
            rat_line.clear()
            with rat_line:
                ui.html(isp_card_html(sp_info), sanitize=False).classes('w-full').mark('lineup-isp')
                ui.button(tr('Open in Score Predictor') + ' ›', on_click=lambda: ui.navigate.to('/predictor'), color=None) \
                    .props('flat no-caps').classes('tt-ghost')
            with ratings_area:
                tt_section('Attack')
                with ui.grid(columns=3).classes('w-full gap-2'):
                    tile('RIGHT', sector_ratings.get('RA', 0.0)); tile('CENTRE', sector_ratings.get('CA', 0.0)); tile('LEFT', sector_ratings.get('LA', 0.0))
                tt_section('Midfield')
                tile('MIDFIELD', sector_ratings.get('MID', 0.0), big=True)
                tt_section('Defence')
                with ui.grid(columns=3).classes('w-full gap-2'):
                    tile('RIGHT', sector_ratings.get('RD', 0.0)); tile('CENTRE', sector_ratings.get('CD', 0.0)); tile('LEFT', sector_ratings.get('LD', 0.0))
                c_ = sp_info['counts']
                with ui.row().classes('w-full items-center justify-between gap-2 mt-1 pt-2 no-wrap').style('border-top: 1px solid var(--tt-oline,#3B3B4D);'):
                    ui.label(f'HatStats: {team_hatstats:.1f}  ·  Lineup: {lineup_formation()[0]}').classes('text-sm font-semibold')
                    ui.button('🎯 Open in Score Predictor', on_click=lambda: ui.navigate.to('/predictor')).props('dense no-caps') \
                        .style(f'background-color: {_C}; color: white;')

            with results_area:

                ui.label(f"Coach: {coach_select.value} | Tactic: {tactic_select.value}{'' if tactic_select.value == 'Normal' else f' (Skill {tskill_input.value})'} | "
                         f"Location: {location_select.value} | Attitude: {attitude_select.value} | "
                         f"TS: {_ts_txt()} | ZV: {_tc_txt()} | Weather: {weather_select.value}").classes('text-sm text-gray-400 mt-2')

                _head = (f"{lineup_formation()[0]} · {tactic_select.value} · {attitude_select.value} · "
                         f"{location_select.value} · TS {_ts_txt()} · TC {_tc_txt()}"
                         + ('' if sheet_mid else ' · Tooltrick method'))
                _mk = lineup_markup(lineup_players, sector_ratings, sp_info, _head, team=team_xp_now(lineup_players))
                markup_block(_mk, 'Lineup', title=f'📋 Lineup for the HT forum ({len(_mk)} / {HT_POST_LIMIT} characters)')

                ui.label('🔍 Player Contribution Breakdown').classes('text-lg font-semibold mt-4')
                breakdown_rows = []
                for slot_id, c in sorted(contributions.items(), key=lambda kv: kv[0]):
                    sectors_str = ', '.join(f"{sec} {val:.1f}" for sec, val in sorted(c['per_sector_final'].items(), key=lambda kv2: -kv2[1]))
                    breakdown_rows.append({
                        'Slot': slot_id, 'Player': c['player'], 'Role': c['role'], 'Specialty': c['specialty'],
                        'Status Mult': round(c['status_mult'], 3), 'Weather Mult': round(c['weather_mult'], 3),
                        'Crowding': round(c['pos_penalty'], 3), 'Sector Contributions': sectors_str,
                    })
                cols = ['Slot', 'Player', 'Role', 'Specialty', 'Status Mult', 'Weather Mult', 'Crowding', 'Sector Contributions']
                ui.table(columns=[{'name': c, 'label': c, 'field': c} for c in cols], rows=breakdown_rows).classes('w-full').props('dense flat')

                # Admin: the same players through the BLANCO NT HT Predictor sheet's own formula (cell for cell), next to
                # Tooltrick's numbers, and the values used per player in the sheet's column order: where a friend's sheet
                # gives other numbers, this shows whether it's the formula or the player data.
                if IS_ADMIN:
                    _sp = [dict(slot=SLOT_POS_LABEL[sid], role=p.get('Positie'), **{k: p.get(k) for k in
                           ('Vorm', 'Conditie', 'Ervaring', 'GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH')})
                           for sid, p in lineup_players.items()]
                    _loc = 'Away' if str(location_select.value).startswith('Away') else location_select.value
                    sh = sheet_ratings(_sp, _loc, attitude_select.value, ts_input.value, tc_input.value, coach_select.value,
                                       {'Normal': 'Normal'}.get(tactic_select.value, tactic_select.value))
                    with ui.expansion('🔬 ' + tr('Check against the NT Sheet formula (admin)')).classes('w-full mt-4') \
                            .mark('lineup-sheet-check'):
                        ui.label(tr('The same players and settings through the BLANCO NT HT Predictor sheet, cell for cell. '
                                    'Equal here but not in a friend\'s sheet? Then his player values differ: compare the table '
                                    'below with his player rows.')).classes('text-xs text-gray-400')
                        _nm = {'RD': 'R def', 'CD': 'C def', 'LD': 'L def', 'MID': 'Midfield', 'RA': 'R att', 'CA': 'C att', 'LA': 'L att'}
                        srows = [{'s': tr(_nm[k]), 't': f"{sector_ratings.get(k, 0):.2f}", 'x': f"{sh[k]:.2f}",
                                  'd': f"{sector_ratings.get(k, 0) - sh[k]:+.2f}"} for k in ('RD', 'CD', 'LD', 'MID', 'RA', 'CA', 'LA')]
                        ui.table(columns=[{'name': 's', 'label': tr('Sector'), 'field': 's', 'align': 'left'},
                                          {'name': 't', 'label': 'Tooltrick', 'field': 't'},
                                          {'name': 'x', 'label': tr('NT Sheet formula'), 'field': 'x'},
                                          {'name': 'd', 'label': tr('Difference'), 'field': 'd'}],
                                 rows=srows, row_key='s').props('dense flat').classes('w-full').mark('lineup-sheet-table')
                        ui.label(tr('Small differences come only from overcrowding: Tooltrick keeps the Dutch guide\'s values, '
                                    'the sheet has its own (3 central defenders 92%, 3 inner midfielders 83%, 2 forwards 94%).')) \
                            .classes('text-xs text-gray-400')
                        _f2 = lambda v: '' if v is None or (isinstance(v, float) and v != v) else f'{float(v):.2f}'
                        prow = [{'Speler': p.get('Speler'), 'Slot': SLOT_POS_LABEL[sid], 'Rol': p.get('Positie'),
                                 **{k: _f2(p.get(k)) for k in ('Vorm', 'Conditie', 'GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH', 'Ervaring')}}
                                for sid, p in lineup_players.items()]
                        pcols = ['Speler', 'Slot', 'Rol', 'Vorm', 'Conditie', 'GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH', 'Ervaring']
                        ui.label(tr('Values used (the sheet\'s column order):')).classes('text-sm font-semibold mt-2')
                        ui.table(columns=[{'name': c, 'label': c, 'field': c, 'align': 'left' if c in ('Speler', 'Slot', 'Rol') else 'right'}
                                          for c in pcols], rows=prow, row_key='Speler').props('dense flat').classes('w-full')

        # ── Named lineups: save the whole lineup (players, roles, match settings, ratings) under a
        # name, load it back here, or load its ratings in the Score Predictor. The roster is not touched.
        CONTEXT_FIELDS = {'coach': coach_select, 'ts': ts_input, 'weather': weather_select, 'tactic': tactic_select,
                          'tc': tc_input, 'tskill': tskill_input, 'location': location_select, 'attitude': attitude_select,
                          'mid_method': mid_method}
        for _c in CONTEXT_FIELDS.values():
            _c.on_value_change(live_recalc)
        tactic_select.on_value_change(lambda _: render_side())
        render_side()
        taker_select.on_value_change(live_recalc)

        def save_lineup():
            name = (lineup_name_input.value or '').strip()
            if not name:
                ui.notify('⚠️ Give the lineup a name first.', type='warning')
                return
            if viewing and f'({src})' not in name:
                name = f'{name} ({src})'   # saved in the admin's own lineups; the name says whose roster it came from
            lineup_players, _ = build_lineup_players()
            if not lineup_players:
                ui.notify('⚠️ No players on the pitch to save.', type='warning')
                return
            calculate()   # store ratings that belong to exactly this lineup and these settings
            ratings = last_sector_ratings['value'] or {}
            data = {
                'slots': {sid: {'player': w['player'].value, 'role': w['role'].value}
                          for sid, w in slot_widgets.items() if w.get('role') is not None and w['player'].value not in (None, '-- Empty --')},
                'subs': [slot_widgets[f'SUB{i}']['player'].value for i in range(1, 6)],
                'formation': lineup_formation()[0], 'context': {k: c.value for k, c in CONTEXT_FIELDS.items()},
                'ratings': {k: round(float(v), 2) for k, v in ratings.items()},
                'hatstats': round(hatstats(ratings), 1) if ratings else 0.0,
                'taker_choice': taker_select.value, **(last_sector_ratings.get('sp') or {}),
                'captain': cap_state['name'], 'lead_over': dict(lead_over), 'xp_over': dict(xp_over),
            }
            data['roster'] = src          # whose players: loading it opens that roster again
            data['players'] = players_snapshot(df_raw, [d['player'] for d in data['slots'].values()] + list(data['subs']))
            try:
                save_named_lineup(user, name, data)
                refresh_saved_list(select=name)
                ui.notify(f'💾 Lineup "{name}" saved ({data["formation"]}, HatStats {data["hatstats"]:.0f}).', type='positive')
            except Exception as e:
                ui.notify(f'Error saving lineup: {e}', type='negative')

        def load_lineup():
            nonlocal df_raw
            name = saved_select.value
            data = get_saved_lineups(user).get(name)
            if not data:
                ui.notify('⚠️ Choose a saved lineup first.', type='warning')
                return
            # A lineup made with another roster (the admin viewing a user's) loads with THAT roster's players: same
            # names in two rosters (two Feijens) have other form, stamina and skills, so the numbers would change.
            if str(user).strip().lower() == 'admin':
                try:
                    _r = lineup_roster_of(data, name, get_all_usernames())
                except Exception:
                    _r = None
                if _r and _r.lower() != src.lower():
                    from urllib.parse import quote
                    _q = f'load={quote(name)}' + ('' if _r.lower() == 'admin' else f'&roster={quote(_r)}')
                    ui.notify(trf('Opening the roster of {} for this lineup…', _r), type='info')
                    ui.navigate.to(f'/lineup?{_q}')
                    return
            # Players of this lineup that aren't in this roster (a friend's lineup, or one saved from another user's
            # roster): loaded with the values saved in the lineup, for this visit only. The roster isn't changed.
            _used = {d.get('player') for d in data.get('slots', {}).values()} | set(data.get('subs') or [])
            temp = [p for p in (data.get('players') or [])
                    if p.get('Speler') in _used and p.get('Speler') not in player_option_map]
            if temp:
                import pandas as _pd
                df_raw = _pd.concat([df_raw, _pd.DataFrame(temp)], ignore_index=True)
                for p in temp:
                    nm = p['Speler']
                    player_names.append(nm)
                    player_option_map[nm] = f'{nm} ({player_pos_display(nm)})'
                    SPEC_BY_LABEL[player_option_map[nm]] = p.get('Specialiteit')
                temp_players.update(p['Speler'] for p in temp)
                apply_filter()                    # the slots can pick them now (icons come with the list when opened)
            filter_select.set_value(ALL_PLAYERS)
            abroad_cb.set_value(False)
            cap_state['name'] = data.get('captain')
            lead_over.clear(); lead_over.update(data.get('lead_over') or {})
            xp_over.clear(); xp_over.update(data.get('xp_over') or {})
            for k, c in CONTEXT_FIELDS.items():
                if k in data.get('context', {}):
                    v = data['context'][k]
                    if k == 'location' and v == 'Away':      # saved before 'Away / neutral'
                        v = 'Away / neutral'
                    c.set_value(v)
            for sid, w in slot_widgets.items():
                if w.get('role') is not None:
                    w['player'].set_value('-- Empty --')
            missing = []
            for sid, d in data.get('slots', {}).items():
                if sid in slot_widgets and d.get('player') in player_option_map:
                    put_player(slot_widgets[sid], d['player'])
                    slot_widgets[sid]['role'].set_value(LABEL_ROLES.get(d['role'], d['role']))
                else:
                    missing.append(d.get('player'))
            for i, p in enumerate(data.get('subs', [])[:5], start=1):
                put_player(slot_widgets[f'SUB{i}'], p if p in player_option_map else '-- Empty --')
            lineup_name_input.set_value(name)
            refresh_taker_options()
            if data.get('taker_choice') in (taker_select.options or []):
                taker_select.set_value(data['taker_choice'])
            calculate()
            _t = [n for n in sorted(temp_players) if n in _used]
            ui.notify(f'📂 Lineup "{name}" loaded.'
                      + (' ' + trf('{} player(s) with the values saved in the lineup (not in your roster).', len(_t)) if _t else '')
                      + (f' Not in your roster anymore: {", ".join(map(str, missing))}.' if missing else ''),
                      type='positive' if not missing else 'warning')
            # players loaded from the lineup: you may still add them to your roster for good (not needed to use them)
            snap = [p for p in (data.get('players') or []) if p.get('Speler') in set(_t)] if not viewing else []
            if snap:
                with ui.dialog() as dlg, ui.card().classes('p-4').style('max-width: 480px;'):
                    ui.label(tr('{} player(s) of this lineup are not in your roster').format(len(snap))).classes('text-base font-bold')
                    ui.label(', '.join(str(p['Speler']) for p in snap)).classes('text-sm text-gray-300')
                    ui.label(tr("They're loaded with the values saved in the lineup, just for now: your roster stays as it is. "
                                'Add them to your roster only if you want to keep them.')).classes('text-xs text-gray-400')
                    with ui.row().classes('w-full justify-end gap-2 mt-2'):
                        ui.button(tr('Just use them'), on_click=dlg.close).props('flat no-caps')

                        def _add():
                            n = add_shared_players(user, snap)
                            dlg.close()
                            ui.notify(tr('{} player(s) added to your roster.').format(n), type='positive')
                            ui.navigate.to('/lineup')
                        ui.button(tr('Add to my roster'), on_click=_add).props('unelevated no-caps color=primary')
                dlg.open()

        def delete_lineup():
            name = saved_select.value
            if not name:
                return
            delete_saved_lineup(user, name)
            refresh_saved_list()
            ui.notify(f'🗑️ Lineup "{name}" deleted.', type='positive')

        def open_share():
            name = saved_select.value
            data = get_saved_lineups(user).get(name) if name else None
            if not data:
                ui.notify(tr('Save the lineup first, then choose it under Saved lineups.'), type='warning')
                return
            data = {k: v for k, v in data.items() if k != 'saved_at'}
            if not data.get('players'):        # saved before players were stored with it
                data['players'] = players_snapshot(df_raw, [d.get('player') for d in data.get('slots', {}).values()]
                                                   + list(data.get('subs') or []))
            others = [u for u in get_all_usernames() if u.lower() != user.lower()]
            with ui.dialog() as dlg, ui.card().classes('p-4 gap-3').style('width: 520px; max-width: 95vw;'):
                ui.label(f'🔗 {tr("Share")} "{name}"').classes('text-base font-bold')
                ui.label(tr('Share with a user')).classes('text-sm font-semibold')
                with ui.row().classes('w-full items-center gap-2 no-wrap'):
                    to_sel = ui.select(others, label=tr('User'), with_input=True).props('dense outlined').classes('grow')

                    def _share_user():
                        if not to_sel.value:
                            ui.notify(tr('Choose a user first.'), type='warning')
                            return
                        nn = share_lineup_with_user(user, name, to_sel.value, data)
                        ui.notify(tr('🔗 Shared with {}: it is in their Saved lineups as "{}".').format(to_sel.value, nn),
                                  type='positive')
                    ui.button(tr('Share'), on_click=_share_user).props('unelevated no-caps color=primary')
                ui.label(tr('They get a copy of the lineup as it is now; your own lineup stays yours.')) \
                    .classes('text-xs text-gray-400')
                ui.separator()
                ui.label(tr('Read-only link')).classes('text-sm font-semibold')
                ui.label(tr('Only for people who are logged in to the app and have the link. Others see nothing.')) \
                    .classes('text-xs text-gray-400')
                link_box = ui.column().classes('w-full gap-2')

                def _render_link():
                    link_box.clear()
                    tok = get_share_link(user, name)
                    with link_box:
                        if not tok:
                            ui.button('🔗 ' + tr('Make a link'), on_click=_make).props('outline no-caps')
                            return
                        path = f'/lineup/shared/{tok}'
                        with ui.row().classes('w-full items-center gap-2 no-wrap'):
                            ui.label('…' + path).classes('text-sm font-mono grow').style('overflow-wrap:anywhere;')
                            ui.button('📋 ' + tr('Copy'), on_click=lambda p=path: (
                                ui.run_javascript(f'navigator.clipboard.writeText(location.origin + "{p}")'),
                                ui.notify(tr('Link copied.'), type='positive'))).props('outline dense no-caps')
                        with ui.row().classes('gap-2'):
                            ui.button(tr('Update link'), on_click=_make).props('flat dense no-caps')
                            ui.button(tr('Stop sharing'), on_click=_stop).props('flat dense no-caps color=negative')

                def _make():
                    create_share_link(user, name, data)
                    _render_link()

                def _stop():
                    delete_share_link(user, name)
                    ui.notify(tr('The link no longer works.'), type='info')
                    _render_link()
                _render_link()
                with ui.row().classes('w-full justify-end'):
                    ui.button(tr('Close'), on_click=dlg.close).props('flat no-caps')
            dlg.open()

        def refresh_saved_list(select=None):
            names = list(get_saved_lineups(user).keys())
            saved_select.set_options(names, value=(select if select in names else (names[0] if names else None)))

        # Recalculate on its own; saving and the saved lineups in one card with two labelled halves, so each button
        # says what it does (Nov 2026: a bare 🔗 and a bin icon were not clear)
        with ui.element('div').classes('w-full mt-4 tt-lu-run'):
            ui.button('📊 Recalculate', on_click=calculate).props('unelevated no-caps').classes('tt-lu-btn') \
                .style(f'background-color: {_C}; color: white; font-weight: 600;')
        with ui.element('div').classes('tt-lu-save w-full mt-3'):
            with ui.element('div').classes('tt-lu-box'):
                ui.label('💾 Save this lineup').classes('tt-lu-ttl')
                ui.label('The players, roles and match settings, under a name you choose.').classes('tt-lu-sub')
                with ui.element('div').classes('tt-lu-grp'):
                    lineup_name_input = ui.input('Lineup name', placeholder='NL U21 vs Romania, 4-4-2')
                    ui.button('💾 Save', on_click=save_lineup).props('unelevated no-caps color=primary').classes('tt-lu-btn')
            with ui.element('div').classes('tt-lu-box'):
                ui.label('📂 My saved lineups').classes('tt-lu-ttl')
                ui.label('Pick one, then load it, share it with someone or delete it.').classes('tt-lu-sub')
                with ui.element('div').classes('tt-lu-grp'):
                    saved_select = ui.select([], label='Saved lineups')
                with ui.element('div').classes('tt-lu-acts'):
                    ui.button('📂 Load', on_click=load_lineup).props('outline no-caps')
                    ui.button('🔗 Share', on_click=open_share).props('outline no-caps')
                    ui.button('🗑 Delete', on_click=delete_lineup).props('outline no-caps color=grey')
        refresh_saved_list()
        if load and load in (saved_select.options or []):      # opened by a lineup of this roster: load it now
            saved_select.set_value(load)
            ui.timer(0.1, load_lineup, once=True)

        warning_area
        results_area

        lineup_part = ui.column().classes('w-full p-0')
        for _c in list(_page_col.default_slot.children)[_lu_first:]:
            if _c is not lineup_part:
                _c.move(lineup_part)
        with ui.column().classes('w-full p-0') as ts_part:
            ts_calc['apply'] = lambda v: ts_input.set_value(round(float(v), 2))   # 'use as team spirit' -> the lineup
            ts_calculator(ts_calc, ts_input.value, tt_header)
        ts_part.set_visibility(False)
        lu_parts.update(lineup=lineup_part, ts=ts_part)


def ts_calculator(state, ts_start, tt_header):
    """The team spirit tab: what team spirit and attitude do to the midfield (the guide's table next to TT 3.0's
    formula), team spirit after the match, and (club teams) training intensity."""
    from ht_engine import (TS_LEVELS, level_name, guide_ts_midfield, htpl_ts_midfield, ts_after_match,
                           ts_after_intensity, intensity_for_ts, NT_REMOVAL_TS_LOSS, ts_after_removal)
    pct = lambda v: f'{v * 100:.1f}%'.replace('.', ',')
    num = lambda v: f'{v:.2f}'.replace('.', ',')
    cell = 'padding:6px 10px;border-bottom:1px solid var(--tt-line,#1F2733);'
    head = cell + 'color:var(--tt-sub,#9FB0C3);font-size:12px;text-transform:uppercase;letter-spacing:.06em;'

    with ui.card().classes('w-full p-0 gap-0 overflow-hidden tt-card'):
        tt_header('🧠 ' + tr('Team spirit and midfield'), tr('Composed (4,5) with Normal = 100%'))
        with ui.column().classes('w-full px-4 pt-2 pb-4 gap-3'):
            ts = ui.number(tr('Team spirit'), value=float(ts_start or 4.5), min=0.1, max=10.99, step=0.01) \
                .props('dense').classes('w-60').mark('ts-calc-ts')
            state['ts'] = ts
            mid_box = ui.html('').classes('w-full').mark('ts-calc-mid')
            ui.label(tr('The guide adds 7% per level; TT 3.0 calculates the midfield like HT Prediction Lab, '
                        '√(TS + 0,5).')).classes('text-xs text-gray-400')

    with ui.card().classes('w-full p-0 gap-0 overflow-hidden tt-card'):
        tt_header('🔄 ' + tr('Team spirit after the match'),
                  tr('PIC raises team spirit (×1,33), MOTS halves it; national teams start a World Cup cycle at 5,0 (clubs: 4,50 each season)'))
        after_box = ui.html('').classes('w-full px-4 pt-2 pb-4').mark('ts-calc-after')

    with ui.card().classes('w-full p-0 gap-0 overflow-hidden tt-card'):
        tt_header('🏋️ ' + tr('Training intensity (club teams)'),
                  tr('Every 30% less intensity: team spirit ×1,2 (formula from HT-Tools.eu)'))
        with ui.column().classes('w-full px-4 pt-2 pb-4 gap-3'):
            with ui.grid(columns=3).classes('w-full gap-3'):
                ti_now = ui.number(tr('Intensity now (%)'), value=100, min=1, max=100, step=1).props('dense').mark('ts-calc-ti-now')
                ti_new = ui.number(tr('New intensity (%)'), value=80, min=1, max=100, step=1).props('dense').mark('ts-calc-ti-new')
                ts_goal = ui.number(tr('Team spirit you want'), value=6.0, min=0.1, max=10, step=0.1).props('dense').mark('ts-calc-goal')
            ti_box = ui.html('').classes('w-full').mark('ts-calc-ti')
            ui.label(tr('Change the intensity by Thursday morning at the latest. Going back to 100% later hurts '
                        'form for a long time and team spirit drops hard.')).classes('text-xs text-yellow-400')

    with ui.card().classes('w-full p-0 gap-0 overflow-hidden tt-card'):
        tt_header('✂️ ' + tr('Players removed from the NT'),
                  tr('Adding a player costs nothing; removing one costs team spirit, by his character (an estimate)'))
        with ui.column().classes('w-full px-4 pt-2 pb-4 gap-3'):
            kicks = {}
            with ui.grid(columns=5).classes('w-full gap-3'):
                for ch, (a, b) in NT_REMOVAL_TS_LOSS.items():
                    kicks[ch] = ui.number(f"{tr(ch)} ({a * 100:.1f}–{b * 100:.1f}%)".replace('.', ','), value=0, min=0, max=23, step=1) \
                        .props('dense').mark(f'ts-kick-{ch.lower()}')
            kick_box = ui.html('').classes('w-full').mark('ts-kick-result')
            with ui.row().classes('gap-2'):
                def _apply(which):
                    lo, hi = ts_after_removal(float(ts.value or 0), {c: w.value for c, w in kicks.items()})
                    v = {'best': lo, 'worst': hi}.get(which, (lo + hi) / 2)
                    ts.set_value(round(v, 2))
                    if state.get('apply'):
                        state['apply'](v)
                    for w in kicks.values():
                        w.set_value(0)
                    ui.notify(trf('Team spirit set to {}', num(v)), type='positive')
                ui.button(tr('Use the middle'), on_click=lambda: _apply('mid')).props('unelevated no-caps color=primary').mark('ts-kick-apply')
                ui.button(tr('Best case'), on_click=lambda: _apply('best')).props('flat no-caps').mark('ts-kick-best')
                ui.button(tr('Worst case'), on_click=lambda: _apply('worst')).props('flat no-caps').mark('ts-kick-worst')
            ui.label(tr('Sets the team spirit here and in the lineup. Source: Hattrick tips thread, "it is believed".')) \
                .classes('text-xs text-gray-400')

    def render(_=None):
        t = float(ts.value or 0)
        ts.props(f'suffix="{tr(level_name(t, TS_LEVELS))}"')
        rows = ''.join(f'<tr><td style="{cell}">{tr(a)}</td><td style="{cell}text-align:right">{pct(guide_ts_midfield(t, a))}</td>'
                       f'<td style="{cell}text-align:right;font-weight:600">{pct(htpl_ts_midfield(t, a))}</td></tr>'
                       for a in ('PIC', 'Normal', 'MOTS'))
        mid_box.content = (f'<table style="width:100%;max-width:520px;border-collapse:collapse">'
                           f'<tr><th style="{head}text-align:left">{tr("Attitude")}</th><th style="{head}text-align:right">{tr("Guide table")}</th>'
                           f'<th style="{head}text-align:right">TT 3.0 (HTPL)</th></tr>{rows}</table>')
        tiles = []
        for a, note in (('PIC', '×1,33'), ('Normal', tr('drifts back to 4,5')), ('MOTS', '×0,5')):
            v = ts_after_match(t, a)
            tiles.append(f'<div class="tt-tile" style="flex:1;min-width:140px"><div style="font-size:12px;color:var(--tt-sub,#9FB0C3)">{tr(a)} · {note}</div>'
                         f'<div style="font-size:20px;font-weight:700">{num(v)}</div><div style="font-size:12px">{tr(level_name(v, TS_LEVELS))}</div></div>')
        after_box.content = f'<div style="display:flex;gap:10px;flex-wrap:wrap">{"".join(tiles)}</div>'
        a0, a1 = float(ti_now.value or 0), float(ti_new.value or 0)
        after = ts_after_intensity(t, a0, a1)
        need = intensity_for_ts(a0, t, float(ts_goal.value or 0))
        ti_box.content = (f'<div style="display:flex;gap:10px;flex-wrap:wrap">'
                          f'<div class="tt-tile" style="flex:1;min-width:180px"><div style="font-size:12px;color:var(--tt-sub,#9FB0C3)">'
                          f'{tr("Team spirit at the new intensity")}</div><div style="font-size:20px;font-weight:700">{num(after)}</div>'
                          f'<div style="font-size:12px">{tr(level_name(after, TS_LEVELS))}</div></div>'
                          f'<div class="tt-tile" style="flex:1;min-width:180px"><div style="font-size:12px;color:var(--tt-sub,#9FB0C3)">'
                          f'{trf("Intensity for team spirit {}", num(float(ts_goal.value or 0)))}</div>'
                          f'<div style="font-size:20px;font-weight:700">{need}%</div></div></div>')
        lo, hi = ts_after_removal(t, {c: w.value for c, w in kicks.items()})
        n_out = sum(max(int(w.value or 0), 0) for w in kicks.values())
        if n_out:
            kick_box.content = (f'<div style="display:flex;gap:10px;flex-wrap:wrap">'
                                f'<div class="tt-tile" style="flex:1;min-width:180px"><div style="font-size:12px;color:var(--tt-sub,#9FB0C3)">'
                                f'{trf("Team spirit after removing {} player(s)", n_out)}</div>'
                                f'<div style="font-size:20px;font-weight:700">{num(hi)} – {num(lo)}</div>'
                                f'<div style="font-size:12px">{tr(level_name(hi, TS_LEVELS))} – {tr(level_name(lo, TS_LEVELS))}</div></div>'
                                f'<div class="tt-tile" style="flex:1;min-width:180px"><div style="font-size:12px;color:var(--tt-sub,#9FB0C3)">'
                                f'{tr("Middle")}</div><div style="font-size:20px;font-weight:700">{num((lo + hi) / 2)}</div>'
                                f'<div style="font-size:12px">{tr(level_name((lo + hi) / 2, TS_LEVELS))}</div></div></div>')
        else:
            kick_box.content = f'<div style="font-size:13px;color:var(--tt-sub,#9FB0C3)">{tr("Enter how many players of each character you remove.")}</div>'
    for w in (ts, ti_now, ti_new, ts_goal, *kicks.values()):
        w.on_value_change(render)
    render()


# ── A shared lineup, read-only: only for logged-in users who have the link ─────────────────────────────
@ui.page('/lineup/shared/{token}')
def shared_lineup_page(token: str):
    apply_theme()
    user = require_login()
    if not user:
        return
    render_sidebar(user, '/lineup')
    sh = get_shared_lineup(token)
    with ui.column().classes('w-full max-w-6xl mx-auto p-4 gap-3'):
        if not sh:
            ui.label(tr('This link does not work (anymore).')).classes('text-lg')
            ui.label(tr('The owner may have stopped sharing it.')).classes('text-sm text-gray-400')
            return
        d = sh['data']
        ui.label(f"🔗 {sh['name']}").classes('text-2xl font-bold')
        ui.label(tr('Shared by {} · {} · read-only').format(sh['owner'], sh['created'] or '')).classes('text-sm text-gray-400')
        with ui.row().classes('gap-2 flex-wrap'):
            for txt in (f"{tr('Formation')}: {d.get('formation', '–')}", f"HatStats: {d.get('hatstats', 0):.0f}"):
                ui.label(txt).classes('text-sm').style('background:var(--tt-oinner,#19202B);border:1px solid var(--tt-oline2,#2A3647);border-radius:999px;padding:3px 10px;')
        players = {p.get('Speler'): p for p in (d.get('players') or [])}
        slots = d.get('slots') or {}
        rat = d.get('ratings') or {}
        ui.add_head_html(lineup_page_css())
        ui.add_head_html('<style>.tt-ro-name{background:rgba(10,26,44,.85);border:1px solid rgba(255,255,255,.35);border-radius:999px;'
                         'color:#fff;font-size:12px;padding:3px 10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;'
                         'max-width:180px;text-align:center;margin-top:4px}.tt-ro-role{background:rgba(246,197,16,.18);color:#F6E7A6;'
                         'border-radius:999px;font-size:11px;padding:1px 8px;margin-top:3px}.tt-ro-empty{opacity:.45}</style>')
        _col = PITCH_COL
        # the same green pitch as on the Lineup page, read-only
        with ui.element('div').classes('w-full tt-pitch'):
            ui.html(PITCH_LINES_SVG).classes('tt-pitch-lines')
            if rat:
                _r = lambda k: f"{float(rat.get(k, 0.0)):.2f}"
                _c = lambda k, lab, cls='': f'<div class="{cls}"><b>{_r(k)}</b><span>{tr(lab)}</span></div>'
                ui.html(rating_box_html(_c)) \
                    .classes('tt-onpitch tt-ratbox')
            ui.html(f"<div><b>{d.get('formation', '–')}</b> · HatStats {float(d.get('hatstats') or 0):.0f}</div>") \
                .classes('tt-onpitch tt-tacbox')
            for _li, row_slots in enumerate(PITCH_ROWS_SCREEN):
                with ui.grid(columns=5).classes('w-full gap-2 tt-pitch-row' + (' tt-row-top' if _li == 0 else '')):
                    for slot_id, pos_label, _roles in sorted(row_slots, key=lambda s: _col.get(s[0], 3)):   # screen order
                        sl = slots.get(slot_id) or {}
                        with ui.column().classes('gap-0 min-w-0 tt-slot items-center').style(f'grid-column: {_col.get(slot_id, 3)};'):
                            _short = 'GK' if slot_id == 'K' else pos_label.split(' ')[0]
                            _side = {'(LI)': 'L', '(RE)': 'R', '(CNT)': 'C'}.get(pos_label.split(' ')[-1], '')
                            ui.html(f'<div class="tt-tok">{_short}<small>{_side}</small></div>')
                            if sl.get('player'):
                                ui.html(f'<div class="tt-ro-name">{sl["player"]}</div>')
                                ui.html(f'<div class="tt-ro-role">{sl.get("role") or ""}</div>')
                            else:
                                ui.html('<div class="tt-ro-name tt-ro-empty">–</div>')
        subs = [x for x in (d.get('subs') or []) if x and x != '-- Empty --']
        if subs:
            ui.label(f"{tr('Substitutes')}: {', '.join(subs)}").classes('text-sm text-gray-300')
        # the match settings
        ctx = d.get('context') or {}
        _lab = [('tactic', 'Tactic'), ('tskill', 'Tactic skill'), ('attitude', 'Attitude'), ('location', 'Venue'),
                ('ts', 'Team spirit'), ('tc', 'Team confidence'), ('coach', 'Coach'), ('weather', 'Weather')]
        with ui.card().classes('w-full p-0 gap-0 overflow-hidden tt-card'):
            with ui.element('div').classes('w-full px-4 pt-3 pb-2 tt-chead'):
                ui.label('⚙️ ' + tr('Match settings')).classes('text-base font-bold')
            with ui.grid(columns=2).classes('w-full px-4 pb-3 gap-x-6 gap-y-1'):
                for k, lab in _lab:
                    if k in ctx:
                        ui.label(tr(lab)).classes('text-sm text-gray-400')
                        ui.label(str(ctx[k])).classes('text-sm')
                if d.get('taker_choice'):
                    ui.label(tr('Set-piece taker')).classes('text-sm text-gray-400')
                    ui.label(str(d['taker_choice'])).classes('text-sm')
        # the players' values
        def _r1(v):
            try:
                return round(float(v), 1)
            except (TypeError, ValueError):
                return v
        rows = []
        for sid, s_ in slots.items():
            p = players.get(s_.get('player'), {})
            rows.append({'slot': sid, 'player': s_.get('player'), 'role': s_.get('role'),
                         'spec': p.get('Specialiteit') or '', 'form': _r1(p.get('Vorm')), 'stam': _r1(p.get('Conditie')),
                         **{k: (round(float(p[k]), 1) if p.get(k) is not None else None) for k in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH')}})
        cols = [{'name': k, 'label': lab, 'field': k, 'align': 'left' if k in ('slot', 'player', 'role', 'spec') else 'right'}
                for k, lab in (('slot', tr('Slot')), ('player', tr('Player')), ('role', tr('Role')), ('spec', tr('Specialty')),
                               ('form', tr('Form')), ('stam', tr('Stamina')), ('GK', 'GK'), ('DE', 'DE'), ('PM', 'PM'),
                               ('WI', 'WI'), ('Pas', 'PS'), ('SC', 'SC'), ('SH', 'SP'))]
        ui.table(columns=cols, rows=rows, row_key='slot').props('dense flat').classes('w-full')

        def _copy():
            nn = share_lineup_with_user(sh['owner'], sh['name'], user, d)
            ui.notify(tr('📥 Copied to your Saved lineups as "{}".').format(nn), type='positive')
        if user.lower() != str(sh['owner']).lower():
            ui.button('📥 ' + tr('Copy to my saved lineups'), on_click=_copy).props('unelevated no-caps color=primary')