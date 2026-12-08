"""📅 Weekly changes: form, stamina, TSI and wage of a watchlist, last week against this week.

Pick a watchlist: the start is what your roster has for those players (or what you kept last week). After the weekly
update (Thursday) paste the team's Players table / a player page, upload a file, or read the Hattrick Portal: the
table shows start → update with ▲ / ▼, and 💾 Keep as new start saves this week as the start for next week (and puts
the new TSI, wage, form and stamina in your roster).
"""
import datetime as dt
import html as _html
import io
import json
import unicodedata

import pandas as pd
from nicegui import ui, run

try:
    from i18n import tr
except Exception:      # translations are optional here
    def tr(s):
        return s
from shell import apply_theme, require_login, render_sidebar, tt_card, page_title, form_stamina_color, markup_block, \
    tile_button
try:
    from shell import hub_tabs, LISTS_TABS
except ImportError:   # (older shell.py)
    hub_tabs, LISTS_TABS = None, None
from data_layer import (get_watchlists, get_user_pref, set_user_pref, load_user_db, get_db_connection,
                        archive_player_rows, read_uploaded_csv, import_nt_players_csv,
                        create_form_share, get_form_share_link, delete_form_share, get_shared_form, FORM_SHARE_HOURS)

NEUTRAL = '#3A4656'       # a form / stamina level that didn't change
UP, DOWN, SAME = '#5FB874', '#F87171', '#6B7A8C'
FIELDS = ('tsi', 'wage', 'form', 'stam')

CSS = '''
<style>
.tt-wk { width: 100%; border-collapse: collapse; font-size: 13px; }
.tt-wk th { text-align: left; color: #A6A6B0; font-weight: 600; font-size: 11px; padding: 5px 6px; border-bottom: 1px solid var(--tt-oline2,#2A3647); }
.tt-wk td { padding: 4px 6px; border-bottom: 1px solid #232B38; white-space: nowrap; }
.tt-wk td.n, .tt-wk th.n { text-align: right; }
.tt-wk th.tt-sortth { cursor: pointer; user-select: none; }
.tt-wk th.tt-sortth:hover, .tt-wk th.tt-sortth.on { color: var(--tt-tx,#E6EDF5); }
.tt-wk .tt-sortar { font-size: 12px; margin-left: 2px; }
.tt-wk .nm b { font-weight: 600; } .tt-wk .sub { color: #8191A5; font-size: 11px; margin-left: 4px; }
.tt-wk .chip { display: inline-block; min-width: 16px; text-align: center; border-radius: 4px; padding: 0 4px; color: #fff;
  font-weight: 700; font-size: 12px; line-height: 18px; }
.tt-wk .ar { color: #6B7A8C; margin: 0 3px; } .tt-wk .up { color: #5FB874; font-weight: 700; }
.tt-wk .dn { color: #F87171; font-weight: 700; } .tt-wk .inj { color: #F87171; font-size: 11px; font-weight: 700; } .tt-wk .eq { color: #6B7A8C; }
.tt-wk .old, .tt-wk small { color: #8191A5; } .tt-wk td.eqc { color: #B8C4D2; } .tt-wk .miss { color: #6B7A8C; font-style: italic; }
.tt-wk td.rup { background: rgba(78,138,91,.16); } .tt-wk td.rdn { background: rgba(178,59,59,.16); }
.tt-wkwrap { width: 100%; overflow-x: auto; }
.tt-wk-offscreen { position: absolute !important; left: -10000px; top: 0; width: 1px; height: 1px; opacity: 0; overflow: hidden; }
.tt-wk td.pk, .tt-wk th.pk { width: 28px; padding-right: 0; text-align: center; }
.tt-wk-cb { width: 16px; height: 16px; accent-color: #3B82F6; cursor: pointer; vertical-align: middle; }
.tt-wkpill { background: var(--tt-oinner,#19202B); border: 1px solid var(--tt-oline2,#2A3647); border-radius: 999px; padding: 3px 10px; font-size: 12px; }
.tt-wkbar .q-btn { min-height: 32px; }
.tt-htprev { background: #F7F5EF; color: #222; border-radius: 6px; padding: 10px; font: 12px Verdana, Arial, sans-serif; overflow-x: auto; }
.tt-htprev table { border-collapse: collapse; margin: 6px 0; } .tt-htprev .pid { color: #3B6EA5; }
.tt-htprev th, .tt-htprev td { border: 1px solid #CFC8B4; padding: 2px 6px; white-space: nowrap; }
.tt-htprev th { background: #E6DFCB; text-align: left; }
.tt-ov { display: flex; gap: 14px; flex-wrap: wrap; width: 100%; margin: 6px 0 8px; }
.tt-ov .blk { flex: 1 1 260px; background: #151B24; border: 1px solid #232B38; border-radius: 8px; padding: 8px 10px; }
.tt-ov .ttl { font-weight: 700; font-size: 13px; margin-bottom: 4px; } .tt-ov .ttl small { color: #8191A5; font-weight: 400; }
.tt-ov .ln { display: grid; grid-template-columns: 26px minmax(80px, 1fr) 40px 42px 1.2fr; align-items: center; gap: 6px;
  font-size: 12px; line-height: 20px; }
.tt-ov .ln .n { text-align: right; font-weight: 700; } .tt-ov .ln .p { text-align: right; color: #A6B4C4; }
.tt-ov .bar { height: 8px; border-radius: 4px; background: var(--tt-oline2,#2A3647); overflow: hidden; }
.tt-ov .bar span { display: block; height: 100%; border-radius: 4px; }
.tt-ov .chip { display: inline-block; min-width: 18px; text-align: center; border-radius: 4px; color: #fff; font-weight: 700;
  font-size: 12px; line-height: 18px; }
.tt-ov .tsi { font-size: 12px; color: #B8C4D2; margin-top: 4px; }
@media (max-width: 700px) { .tt-wk .sub { display: block; margin-left: 0; } .tt-wk { font-size: 12px; } }
</style>
'''


# ── pure helpers (tested) ──────────────────────────────────────────────────────────────────────────────
def norm_name(s):
    """'Théo  Bastien ' -> 'theo bastien' (names are matched without accents, case or extra spaces)."""
    t = unicodedata.normalize('NFKD', str(s or ''))
    return ' '.join(''.join(c for c in t if not unicodedata.combining(c)).casefold().split())


def _num(v):
    try:
        if v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() == '':
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def start_from_roster(df, names):
    """{name: {'pid', 'pos', 'age', 'days', 'tsi', 'wage', 'form', 'stam'}} for the watchlist players in the roster."""
    out = {}
    if df is None or df.empty:
        return {n: {} for n in names}
    by = {str(r.get('Speler')): r for r in df.to_dict('records')}
    for n in names:
        r = by.get(n)
        if r is None:
            out[n] = {}
            continue
        pid = _num(r.get('PlayerID'))
        out[n] = dict(pid=int(pid) if pid else None, pos=str(r.get('Positie') or ''), age=_num(r.get('Leeftijd')),
                      days=_num(r.get('dag(en)')), tsi=_num(r.get('TSI')), wage=_num(r.get('Loon')),
                      form=_num(r.get('Vorm')), stam=_num(r.get('Conditie')), spec=spec_name(r.get('Specialiteit')),
                      inj=_num(r.get('Injuries')) or 0)
    return out


SPEC_CODES = {1: 'Technical', 2: 'Quick', 3: 'Powerful', 4: 'Unpredictable', 5: 'Head', 6: 'Resilient', 8: 'Support'}
SPEC_ORDER = ['Technical', 'Quick', 'Powerful', 'Unpredictable', 'Head', 'Resilient', 'Support']


def spec_name(v):
    """'Quick' / 2 / 'Regainer' -> 'Quick' / 'Quick' / 'Resilient'; none -> ''."""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ''
    t = str(v).strip()
    if t.lstrip('-').isdigit():
        return SPEC_CODES.get(int(t), '')
    t = 'Resilient' if t.lower() == 'regainer' else t.capitalize()
    return t if t in SPEC_ORDER else ''


def match_update(start, rows):
    """Puts update rows ({'pid', 'name', 'tsi', 'wage', 'form', 'stam', 'age', 'days'}) on the watchlist players:
    by player ID, else by name. -> ({watchlist name: values}, [names in the update that aren't on the list])."""
    by_pid = {v.get('pid'): n for n, v in start.items() if v.get('pid')}
    by_name = {norm_name(n): n for n in start}
    got, extra = {}, []
    for r in rows:
        n = by_pid.get(r.get('pid')) if r.get('pid') else None
        n = n or by_name.get(norm_name(r.get('name')))
        if not n:
            extra.append(r.get('name') or str(r.get('pid') or '?'))
            continue
        vals = {k: r[k] for k in ('tsi', 'wage', 'form', 'stam', 'age', 'days', 'pid', 'spec', 'inj') if r.get(k) is not None}
        got.setdefault(n, {}).update(vals)
    return got, extra


def compare(start, update):
    """One row per watchlist player: start and update values and the changes (None when a value is missing)."""
    out = []
    for n, s in start.items():
        u = (update or {}).get(n, {})
        row = dict(name=n, pos=s.get('pos', ''), age=s.get('age'), days=s.get('days'), updated=bool(u),
                   spec=spec_name(s.get('spec')) or spec_name(u.get('spec')),
                   inj=(u['inj'] if u.get('inj') is not None else s.get('inj')) or 0)
        for k in FIELDS:
            a, b = s.get(k), u.get(k, s.get(k) if u else None)
            if k in ('form', 'stam'):      # Hattrick shows whole levels; the roster may hold 7.4 (= level 7)
                a = int(a) if a is not None else None
                b = int(b) if b is not None else None
            elif k == 'wage':              # whole euros
                a = round(a) if a is not None else None
                b = round(b) if b is not None else None
            if k in ('tsi', 'wage') and u.get(k) is None:
                b = None        # the file had no TSI / wage for him: don't show the old value as if it came back
            row[k + '0'], row[k + '1'] = a, (b if u else None)
            row['d_' + k] = (b - a) if (u and a is not None and b is not None) else None
        # birthday between start and update: the age went up (or the days went down)
        ua, ud = u.get('age'), u.get('days')
        row['birthday'] = bool(u) and ((ua is not None and s.get('age') is not None and ua > s['age'])
                                       or (ud is not None and s.get('days') is not None and ud < s['days']))
        row['score'] = (abs(row['d_form'] or 0) * 3 + abs(row['d_stam'] or 0) * 2
                        + (abs(row['d_tsi']) / row['tsi0'] * 20 if row['d_tsi'] and row['tsi0'] else 0))
        out.append(row)
    return out


def summary(rows):
    def cnt(k):
        return (sum(1 for r in rows if (r.get('d_' + k) or 0) > 0), sum(1 for r in rows if (r.get('d_' + k) or 0) < 0))
    return {k: cnt(k) for k in FIELDS}


SORTS = {'Biggest change': 'Biggest change', 'Form level': 'Form (high → low)', 'TSI change': 'Highest TSI gain',
         'TSI loss': 'Biggest TSI loss', 'Form': 'Form change', 'Name': 'Name', 'Position': 'Position',
         'TSI high': 'TSI (high → low)', 'TSI low': 'TSI (low → high)'}


CHANGES = {'all': 'All players', 'up': 'Improved (form or TSI up)', 'down': 'Dropped (form or TSI down)',
           'form_up': 'Form up', 'form_down': 'Form down', 'tsi_up': 'TSI up', 'tsi_down': 'TSI down'}


def filter_rows(rows, specs=None, change='all'):
    """Only the players with one of these specialties ('' = no specialty; none picked = everyone) and this change."""
    want = set(specs or [])
    out = []
    for r in rows:
        if want and spec_name(r.get('spec')) not in want:
            continue
        f, t = r.get('d_form') or 0, r.get('d_tsi') or 0
        ok = {'all': True, 'up': f > 0 or t > 0, 'down': f < 0 or t < 0, 'form_up': f > 0, 'form_down': f < 0,
              'tsi_up': t > 0, 'tsi_down': t < 0}.get(change or 'all', True)
        if ok:
            out.append(r)
    return out


def filter_text(specs=None, change='all'):
    """'Quick, no specialty · Form up' (empty when nothing is filtered)."""
    bits = []
    if specs:
        bits.append(', '.join(tr(k) if k else tr('no specialty') for k in specs))
    if change and change != 'all':
        bits.append(tr(CHANGES.get(change, '')))
    return ' · '.join(bits)


def current(r, k):
    """This week's value (the update), else the start."""
    return r.get(k + '1') if r.get(k + '1') is not None else r.get(k + '0')


# Position sort: keeper, wing backs, central defenders, wingers, inner midfielders, forwards (as a squad list reads);
# within a line the plain role first, then by TSI (highest first)
POSITION_ORDER = ['K', 'GK', 'NWB', 'SHWB', 'NCD', 'OCD', 'CAD', 'NW', 'WTM', 'NIM', 'OIM-Q', 'OIM-H', 'PDIM',
                  'NFW', 'PNF', 'DFW', 'TDFW']


def position_rank(pos):
    p = str(pos or '').strip().upper()
    return POSITION_ORDER.index(p) if p in POSITION_ORDER else len(POSITION_ORDER)


def sort_rows(rows, how):
    if how == 'Position':
        return sorted(rows, key=lambda r: (position_rank(r.get('pos')), -(current(r, 'tsi') or 0), norm_name(r['name'])))
    if how == 'Name':
        return sorted(rows, key=lambda r: norm_name(r['name']))
    if how == 'TSI change':
        return sorted(rows, key=lambda r: -(r['d_tsi'] or 0))
    if how == 'TSI loss':
        return sorted(rows, key=lambda r: (r['d_tsi'] or 0))
    if how in ('TSI high', 'TSI low'):      # (the arrow on the table's TSI column)
        sign = -1 if how == 'TSI high' else 1
        return sorted(rows, key=lambda r: (current(r, 'tsi') is None, sign * (current(r, 'tsi') or 0), norm_name(r['name'])))
    if how == 'Form level':
        return sorted(rows, key=lambda r: (-(current(r, 'form') or 0), -(current(r, 'stam') or 0), norm_name(r['name'])))
    if how == 'Form':
        return sorted(rows, key=lambda r: (-(r['d_form'] or 0), -(r['form1'] or r['form0'] or 0)))
    return sorted(rows, key=lambda r: (-r['score'], norm_name(r['name'])))     # biggest change first


LEVEL_WORDS = {1: 'disastrous', 2: 'wretched', 3: 'poor', 4: 'weak', 5: 'inadequate', 6: 'passable', 7: 'solid',
               8: 'excellent', 9: 'formidable'}


def level_counts(rows, k):
    """How many players are on each form (k='form') or stamina ('stam') level now, best first.
    -> (players with a value, [(level, count, % of them)])."""
    vals = [int(v) for v in (current(r, k) for r in rows) if v is not None]
    n = len(vals)
    cnt = {}
    for v in vals:
        cnt[v] = cnt.get(v, 0) + 1
    return n, [(lv, cnt[lv], round(cnt[lv] / n * 100)) for lv in sorted(cnt, reverse=True)]


def overview_html(rows):
    """Form and stamina: how many players on each level, with % and a bar; TSI up / down under it."""
    blocks = ''
    for k, title in (('form', 'Form'), ('stam', 'Stamina')):
        n, lines = level_counts(rows, k)
        ls = ''
        for lv, c, p in lines:
            col = form_stamina_color(lv)
            ls += (f'<div class="ln"><span class="chip" style="background:{col}">{lv}</span>'
                   f'<span>{_html.escape(tr(LEVEL_WORDS.get(lv, str(lv))))}</span><span class="n">{c}</span>'
                   f'<span class="p">{p}%</span><span class="bar"><span style="width:{p}%;background:{col}"></span></span></div>')
        if not ls:
            ls = f'<div class="ln"><span></span><span class="p">–</span></div>'
        blocks += (f'<div class="blk"><div class="ttl">{tr(title)} <small>· {n} {tr("players")}</small></div>{ls}</div>')
    s = summary(rows)
    same = sum(1 for r in rows if r.get('d_tsi') is not None and not round(r['d_tsi']))
    tsi = (f'<div class="tsi">TSI <span style="color:{UP};font-weight:700">▲ {s["tsi"][0]}</span> '
           f'<span style="color:{DOWN};font-weight:700">▼ {s["tsi"][1]}</span> <span style="color:{SAME}">= {same}</span></div>')
    return f'<div class="tt-ov">{blocks}</div>{tsi}{specs_html(rows)}'


def spec_counts(rows):
    """[(specialty, players, %)] in Hattrick's order, then players without one ('' ), and how many are injured."""
    n = len(rows)
    cnt = {}
    for r in rows:
        k = spec_name(r.get('spec'))
        cnt[k] = cnt.get(k, 0) + 1
    out = [(k, cnt[k], round(cnt[k] / n * 100)) for k in SPEC_ORDER + [''] if cnt.get(k)]
    return out, sum(1 for r in rows if (r.get('inj') or 0) > 0)


def specs_html(rows):
    """One line: the specialties with how many players have each (and %), then the injured."""
    if not rows:
        return ''
    lines, injured = spec_counts(rows)
    bits = []
    for k, c, p in lines:
        ic = f'<span class="tt-spec tt-lead tt-spec-{k}"></span>' if k else ''
        bits.append(f'<span class="tt-wkpill">{ic}{_html.escape(tr(k) if k else tr("no specialty"))} <b>{c}</b> '
                    f'<small style="color:#8191A5">{p}%</small></span>')
    inj = (f'<span class="tt-wkpill" style="border-color:#7F1D1D">🩹 {tr("Injured")} <b style="color:#F87171">{injured}</b></span>'
           if injured else f'<span class="tt-wkpill">🩹 {tr("Injured")} <b>0</b></span>')
    return ('<div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:8px 0 4px">'
            + ''.join(bits) + inj + '</div>')


SHARE_ROW_FIELDS = ('name', 'pos', 'age', 'days', 'updated', 'birthday', 'spec', 'inj', 'form0', 'form1', 'd_form', 'stam0', 'stam1',
                    'd_stam', 'tsi0', 'tsi1', 'd_tsi')


def share_data(list_name, d0, d1, sort, rows, filt=''):
    """The frozen copy a share link shows: form, stamina and TSI only (no wages, player IDs or anything else)."""
    return dict(list=list_name, d0=d0, d1=d1, sort=sort, filter=filt,
                rows=[{k: r.get(k) for k in SHARE_ROW_FIELDS} for r in rows])


def _arrow(d):
    return '▲' if d > 0 else ('▼' if d < 0 else '=')


def _fmt(v, euro=False):
    return '–' if v is None else (('€' if euro else '') + f'{int(round(v)):,}')


HT_POST_LIMIT = 3000      # characters a Hattrick forum post may hold (as on the Lineup page)


def _ml_row(r, wage=True, tsi=True):
    """One table row of the forum code. The arrow has its own column, so ▲ / ▼ line up under each other; only
    what changed stands out (the new level and the TSI change in bold). Unchanged: just the number, no symbol.
    The wage is shown without its change (that stays on the page)."""
    def lv(a, b):
        if b is None or a is None or a == b:
            v = b if b is not None else a
            return ('' if v is None else f'{int(v)}'), ''
        return f'{int(a)} → [b]{int(b)}[/b]', _arrow(b - a)

    def dd(d):
        if d is None or not round(d):
            return '', ''
        return f"[b]{'+' if d > 0 else '−'}{int(abs(round(d))):,}[/b]", _arrow(d)
    pid = r.get('pid')
    who = r['name'] + (f' [playerid={pid}]' if pid else '')
    show_wage, show_tsi = wage, tsi
    tsi = _fmt(r['tsi1'] if r['tsi1'] is not None else r['tsi0'])
    wage = _fmt(r['wage1'] if r['wage1'] is not None else r['wage0'], True)
    (f, fa), (st, sa), (dt_, ta) = lv(r['form0'], r['form1']), lv(r['stam0'], r['stam1']), dd(r['d_tsi'])
    cells = [who, r['pos'] or '', f, fa, st, sa] + ([tsi, dt_, ta] if show_tsi else []) + ([wage] if show_wage else [])
    return '[tr]' + ''.join(f'[td]{c}[/td]' for c in cells) + '[/tr]'


def specs_line(rows):
    """The specialties line of the forum code: 'Quick 3 (18%) · Head 2 (12%) · no specialty 9 (53%) · Injured 1'."""
    lines, injured = spec_counts(rows)
    bits = [f"{tr(k) if k else tr('no specialty')} {c} ({p}%)" for k, c, p in lines]
    return f"{tr('Specialties')}: " + ' · '.join(bits) + f" · {tr('Injured')} {injured}"


def markup_parts(list_name, d0, d1, rows, limit=HT_POST_LIMIT, wage=True, tsi=True, specs=False):
    """Hattrick forum code, split into posts that each stay within Hattrick's character limit (every part has
    the title, the header row and the legend). [playerid] links to the player; Hattrick has no colours."""
    head = ([tr('Player'), 'Pos', tr('Form'), '', tr('Stamina'), ''] + (['TSI', '± TSI', ''] if tsi else [])
            + ([tr('Wage')] if wage else []))
    thead = '[table][tr]' + ''.join(f'[th]{h}[/th]' for h in head) + '[/tr]'
    s = summary(rows)
    foot = ('[/table]\n' + f"{tr('Form')} ▲ {s['form'][0]} ▼ {s['form'][1]} · {tr('Stamina')} ▲ {s['stam'][0]} ▼ {s['stam'][1]}"
            + (f" · TSI ▲ {s['tsi'][0]} ▼ {s['tsi'][1]}" if tsi else '') + "\n"
            + (specs_line(rows) + "\n" if specs and rows else '')
            + f"▲ {tr('up / gain')} · ▼ {tr('down / drop')}")
    body = [_ml_row(r, wage, tsi) for r in rows]

    def build(chunk, i, n):
        part = f' ({i}/{n})' if n > 1 else ''
        return f'[b]{list_name}[/b] · {d0} → {d1}{part}\n' + thead + ''.join(chunk) + foot
    n = 1
    while True:                      # fewest parts that fit
        size = -(-len(body) // n) if body else 0
        chunks = [body[k:k + size] for k in range(0, len(body), size)] if body else [[]]
        parts = [build(c, i + 1, len(chunks)) for i, c in enumerate(chunks)]
        if all(len(p) <= limit for p in parts) or size <= 1:
            return parts
        n += 1


def markup(list_name, d0, d1, rows, wage=True, tsi=True, specs=False):
    """The forum code in one piece (all parts after each other)."""
    return '\n\n'.join(markup_parts(list_name, d0, d1, rows, limit=10 ** 9, wage=wage, tsi=tsi, specs=specs))


def markup_preview(text):
    """How the markup looks in a Hattrick forum post (the tags turned into a table)."""
    import re
    # (Hattrick shows a table as one block: the line breaks inside it are dropped, as when copying)
    text = re.sub(r'\[table\].*?\[/table\]', lambda m: re.sub(r'\s*\n\s*', '', m.group(0)), text, flags=re.S | re.I)
    t = _html.escape(text)
    t = re.sub(r'\[money\](\d+)\[/money\]', lambda m: f'{int(m.group(1)):,} €', t)
    t = re.sub(r'\[playerid=(\d+)\]', r'<span class="pid">(\1)</span>', t)
    for a, b in (('[b]', '<b>'), ('[/b]', '</b>'), ('[table]', '<table>'), ('[/table]', '</table>'), ('[tr]', '<tr>'),
                 ('[/tr]', '</tr>'), ('[th]', '<th>'), ('[/th]', '</th>'), ('[td]', '<td>'), ('[/td]', '</td>')):
        t = t.replace(a, b)
    t = re.sub(r'\n(?=<table>)|(?<=</table>)\n', '', t).replace('\n', '<br>')
    return f'<div class="tt-htprev">{t}</div>'


def parse_paste(text):
    """Pasted Hattrick text -> update rows. A team's Players table (form and stamina of every player), a player
    page or a Hattrick Portal page (TSI, wage, form and stamina of one player)."""
    import ht_paste as HP
    rows = []
    info = HP.parse_portal(text)
    if info:
        return [dict(pid=info.get('id'), name=info.get('name'), tsi=info.get('tsi'), wage=info.get('wage'),
                     form=info.get('form'), stam=info.get('stamina'), age=info.get('age'), days=info.get('days'),
                     spec=spec_name(info.get('spec')) or None)]
    tab = HP.parse_team_table(text)
    if tab:
        for name, p in tab.items():
            rows.append(dict(name=name, form=p.get('form'), stam=p.get('stam'), spec=spec_name(p.get('spec')) or None))
        return rows
    p = HP.parse_player_page(text)
    if p:
        return [dict(pid=p.get('id'), name=p.get('name'), tsi=p.get('tsi'), wage=p.get('wage'), form=p.get('form'),
                     stam=p.get('stamina'), age=p.get('age'), days=p.get('days'), spec=spec_name(p.get('spec')) or None)]
    return []


def parse_pick_list(text):
    """A pasted list of players ('Stuart Mantle (Q) (472900386)', group headings like 'GKs' or 'WB' in between)
    -> (player IDs, names). A line with an ID gives the ID and the name before the first bracket; a line without
    one counts as a name only (a heading simply matches no one)."""
    import re
    ids, names = set(), set()
    for line in (text or '').splitlines():
        t = line.strip()
        if not t:
            continue
        m = re.findall(r'\((\d{6,})\)', t) or re.findall(r'(?<![\d.,])(\d{6,})(?![\d.,])', t)
        if m:
            ids.add(int(m[-1]))
        nm = re.split(r'\s*[\(\[]', t, maxsplit=1)[0].strip(' \t-–·:;,')
        nm = re.sub(r'\s*\d{6,}$', '', nm).strip()
        if nm:
            names.add(norm_name(nm))
    return ids, names


def rows_from_file_df(df):
    """Import-page rows (PlayerID, Speler, TSI, Loon, Vorm, Conditie, Leeftijd, dag(en)) -> update rows."""
    out = []
    for r in (df.to_dict('records') if df is not None else []):
        pid = _num(r.get('PlayerID'))
        out.append(dict(pid=int(pid) if pid else None, name=r.get('Speler'), tsi=_num(r.get('TSI')), wage=_num(r.get('Loon')),
                        form=_num(r.get('Vorm')), stam=_num(r.get('Conditie')), age=_num(r.get('Leeftijd')),
                        days=_num(r.get('dag(en)')), spec=spec_name(r.get('Specialiteit')) or None,
                        inj=_num(r.get('Injuries'))))
    return out


def keep_in_roster(user, start, update):
    """Saves the update values in the roster (the old row goes to the player's history first). -> players changed."""
    conn = get_db_connection()
    cur = conn.cursor()
    n = 0
    for name, u in (update or {}).items():
        if u.get('in_roster'):          # the Import page already saved these values in the roster
            continue
        s0 = start.get(name) or {}
        sets = {}
        for k, c in (('tsi', 'TSI'), ('wage', 'Loon'), ('form', 'Vorm'), ('stam', 'Conditie'), ('inj', 'Injuries')):
            v = u.get(k)
            if v is None:
                continue
            # same whole level as the roster's 7.4: keep the decimals (Hattrick only shows the level)
            if k in ('form', 'stam') and s0.get(k) is not None and int(s0[k]) == int(v):
                continue
            sets[c] = v
        if not sets:
            continue
        pid = (start.get(name) or {}).get('pid') or u.get('pid')
        archive_player_rows(cur, user, int(pid or 0), name)
        where, args = (('LOWER(username)=LOWER(?) AND (PlayerID=? OR Speler=?)', (user, int(pid), name)) if pid
                       else ('LOWER(username)=LOWER(?) AND Speler=?', (user, name)))
        cur.execute(f'UPDATE skills_data SET {", ".join(f"{c}=?" for c in sets)} WHERE {where};', (*sets.values(), *args))
        n += 1
    conn.commit()
    conn.close()
    try:
        load_user_db.clear()
    except Exception:
        pass
    return n


def _vals_from_row(r):
    """A roster / import row -> the weekly values ({'pid', 'pos', 'age', 'days', 'tsi', 'wage', 'form', 'stam', ...})."""
    pid = _num(r.get('PlayerID'))
    out = dict(pid=int(pid) if pid else None, pos=str(r.get('Positie') or ''), age=_num(r.get('Leeftijd')),
               days=_num(r.get('dag(en)')), tsi=_num(r.get('TSI')), wage=_num(r.get('Loon')),
               form=_num(r.get('Vorm')), stam=_num(r.get('Conditie')))
    if r.get('Specialiteit') is not None:
        out['spec'] = spec_name(r.get('Specialiteit'))
    if r.get('Injuries') is not None:
        out['inj'] = _num(r.get('Injuries')) or 0
    return out


def record_import_update(user, changes):
    """The Import page updated players already on the roster: show it in the Weekly overview of every watchlist they
    are on, as an update against the values they had (Dec 2026: the import's changes weren't visible here).
    changes: {name: (old roster row, new row)}. The roster already has the new values, so 'Keep as new start' then
    only moves the start (no second write, no extra history row). -> number of lists updated."""
    if not changes:
        return 0
    lists = get_watchlists(user) or {}
    n_lists = 0
    for ln, members in lists.items():
        names = [n for n in members if n and not str(n).startswith('__')]
        hit = [n for n in names if n in changes]
        if not hit:
            continue
        key = f'weekly::{ln}'
        saved = get_user_pref(user, key, None) or {}
        start = dict(saved.get('start') or {})
        if not start:       # never opened: the start = the roster as it was before this import
            start = start_from_roster(load_user_db(user), names)
            for n in hit:
                start[n] = _vals_from_row(changes[n][0])
        update = dict(saved.get('update') or {})
        for n in hit:
            if not start.get(n):
                start[n] = _vals_from_row(changes[n][0])
            new = _vals_from_row(changes[n][1])
            u = dict(update.get(n) or {})
            u.update({k: v for k, v in new.items() if v is not None and k in ('tsi', 'wage', 'form', 'stam', 'age', 'days',
                                                                              'pid', 'spec', 'inj')})
            u['wage_ok'] = True
            u['in_roster'] = True       # (already saved in the roster by the import)
            update[n] = u
        saved.update(start=start, update=update, update_date=_today(),
                     start_date=saved.get('start_date') or tr('your roster'))
        snaps = saved.setdefault('snapshots', {})
        if saved['start_date'] not in snaps:
            add_snapshot(snaps, saved['start_date'], start)
        set_user_pref(user, key, saved)
        n_lists += 1
    return n_lists


def table_html(rows, wage=True, sort=None, picked=None):
    """sort: the sort in use, for the clickable arrow on the TSI column (None: no arrow, as on a share link).
    picked: names ticked for the forum code -> a tick box in front of every player (None: no boxes, as on a share link)."""
    def chip(v, color):
        return f'<span class="chip" style="background:{color}">{int(v)}</span>'

    def lvl(a, b):
        if a is None and b is None:
            return '<td class="miss">–</td>'
        if b is None or a is None:
            v = b if b is not None else a
            return f'<td>{chip(v, NEUTRAL)}</td>'
        if a == b:
            return (f'<td>{chip(a, NEUTRAL)}<span class="ar">→</span>{chip(b, NEUTRAL)}</td>')
        cls, ar = ('rup', '<span class="up">▲</span>') if b > a else ('rdn', '<span class="dn">▼</span>')
        return (f'<td class="{cls}">{chip(a, form_stamina_color(a))}<span class="ar">→</span>'
                f'{chip(b, form_stamina_color(b))} {ar}</td>')

    has_update = any(r.get('updated') for r in rows)

    def num(a, b, euro=False, extra='', updated=True, keep_now=False):
        # now -> update side by side (the update never hides what it was): also when nothing changed, when the
        # player wasn't in the update, or when there was no 'now' value yet
        if b is None:
            # (the wage: an uploaded file never brings one, so it simply stays what it is now)
            if not has_update or a is None or (keep_now and updated):
                return f'<td class="n eqc">{_fmt(a, euro)}{extra}</td>'
            return (f'<td class="n eqc"><span class="old">{_fmt(a, euro)} →</span> –{extra} '
                    f'<small>{tr("not in the file") if updated else tr("no update")}</small></td>')
        if a is None:
            return (f'<td class="n"><span class="old">– →</span> <b>{_fmt(b, euro)}</b>{extra} '
                    f'<small>{tr("new")}</small></td>')
        d = b - a
        if not round(d):
            return (f'<td class="n eqc"><span class="old">{_fmt(a, euro)} →</span> {_fmt(b, euro)}{extra} '
                    f'<small>= {tr("no change")}</small></td>')
        p = d / a * 100 if a else 0
        s = (f'<span class="{"up" if d > 0 else "dn"}">{_arrow(d)} {"+" if d > 0 else "−"}{_fmt(abs(d), euro)}</span>'
             f' <small>{p:+.1f}%</small>')
        return f'<td class="n"><span class="old">{_fmt(a, euro)} →</span> <b>{_fmt(b, euro)}</b>{extra} {s}</td>'

    trs = ''
    for r in rows:
        age = f"{int(r['age'])} ({int(r['days'] or 0)})" if r.get('age') is not None else ''
        sub = ' · '.join(x for x in (r.get('pos') or '', age) if x)
        if not r['updated']:
            sub += (' · ' if sub else '') + tr('not in the update')
        cake = ''          # (no 🎂 in the table any more, Nov 21 2026)
        sp = spec_name(r.get('spec'))
        ic = f'<span class="tt-spec tt-spec-{sp}"></span>' if sp else ''
        inj = r.get('inj') or 0
        hurt = (f' <span class="inj">🩹 {int(inj)} {tr("wk")}</span>' if inj > 0 else '')
        box = ''
        if picked is not None:
            js = _html.escape(json.dumps(r['name']), quote=True)
            box = (f'<td class="pk"><input type="checkbox" class="tt-wk-cb"{" checked" if r["name"] in picked else ""} '
                   f'onchange="emitEvent(\'tt_wk_pick\', {{name: {js}, on: this.checked}})" '
                   f'aria-label="{_html.escape(tr("In the forum code"))}"></td>')
        trs += (f'<tr>{box}<td class="nm"><b>{_html.escape(r["name"])}</b>{ic}{hurt} <span class="sub">{_html.escape(sub)}</span></td>'
                f'{lvl(r["form0"], r["form1"])}{lvl(r["stam0"], r["stam1"])}'
                + (f'{num(r["tsi0"], r["tsi1"], updated=r["updated"])}'
                   f'{num(r["wage0"], r["wage1"], True, cake, updated=r["updated"], keep_now=True)}</tr>' if wage
                   else f'{num(r["tsi0"], r["tsi1"], False, cake, updated=r["updated"])}</tr>'))
    if sort is None:
        tsi_th = '<th class="n">TSI</th>'
    else:
        ar = {'TSI high': '▼', 'TSI low': '▲'}.get(sort, '⇅')
        tip = tr('TSI (low → high)') if sort == 'TSI high' else tr('TSI (high → low)')
        tsi_th = (f'<th class="n tt-sortth{" on" if sort in ("TSI high", "TSI low") else ""}" '
                  f'onclick="emitEvent(\'tt_wk_sort_tsi\', {{}})" aria-label="{_html.escape(tip)}">'
                  f'TSI <span class="tt-sortar">{ar}</span></th>')
    all_on = picked is not None and rows and all(r['name'] in picked for r in rows)
    pk_th = ('' if picked is None else
             f'<th class="pk"><input type="checkbox" class="tt-wk-cb"{" checked" if all_on else ""} '
             f'onchange="emitEvent(\'tt_wk_pick_all\', {{on: this.checked}})" '
             f'aria-label="{_html.escape(tr("All in the forum code"))}"></th>')
    head = (f'<tr>{pk_th}<th>{tr("Player")}</th><th>{tr("Form")}</th><th>{tr("Stamina")}</th>{tsi_th}'
            + (f'<th class="n">{tr("Wage")}</th>' if wage else '') + '</tr>')
    return f'<div class="tt-wkwrap"><table class="tt-wk">{head}{trs}</table></div>'


def _today():
    return dt.date.today().strftime('%d-%m-%Y')


MAX_SNAPSHOTS = 30      # about half a year of weeks per watchlist


def _snap_date(key):
    """'14-11-2026' -> date; anything else (the roster) counts as oldest."""
    try:
        return dt.datetime.strptime(str(key), '%d-%m-%Y').date()
    except ValueError:
        return dt.date.min


def snapshot_keys(snaps):
    """The saved weeks, newest first."""
    return sorted(snaps or {}, key=_snap_date, reverse=True)


def base_for(snaps, key, start):
    """The values to compare from: that week's snapshot; players that weren't on the list then: the start."""
    snap = (snaps or {}).get(key) or {}
    out = {}
    for n, v in start.items():
        b = dict(snap.get(n) or v)
        for k in ('pos', 'pid'):          # position and ID always from the current start
            if v.get(k):
                b[k] = v[k]
        out[n] = b
    return out


def add_snapshot(snaps, key, values):
    """Stores a week (a copy) and keeps only the newest MAX_SNAPSHOTS."""
    snaps[key] = json.loads(json.dumps(values))
    for old in snapshot_keys(snaps)[MAX_SNAPSHOTS:]:
        snaps.pop(old, None)
    return snaps


# ── the page ──────────────────────────────────────────────────────────────────────────────────────────
@ui.page('/weekly')
def weekly_page():
    apply_theme()
    user = require_login()
    if not user:
        return
    render_sidebar(user, '/lists')      # (3.1: a tab of Lists & weekly updates)
    ui.add_head_html(CSS)
    lists = get_watchlists(user)
    st = {'list': None, 'data': None, 'sort': 'Biggest change', 'specs': [], 'change': 'all'}

    def pref_key(name):
        return f'weekly::{name}'

    def load_list(name):
        st['list'] = name
        # (an empty watchlist holds a placeholder row '__EMPTY__': not a player)
        names = [n for n in lists.get(name, []) if n and not str(n).startswith('__')]
        saved = get_user_pref(user, pref_key(name), None) or {}
        roster = start_from_roster(load_user_db(user), names)
        start = saved.get('start') or {}
        # players added to the list since: their roster values; players removed: gone
        start = {n: (start.get(n) or roster.get(n) or {}) for n in names}
        for n in names:         # position / player ID from the roster when the start has none
            for k in ('pos', 'pid', 'spec'):
                if not start[n].get(k) and roster.get(n, {}).get(k):
                    start[n][k] = roster[n][k]
            if start[n].get('inj') is None and roster.get(n, {}).get('inj') is not None:
                start[n]['inj'] = roster[n]['inj']
        st['data'] = dict(start=start, start_date=saved.get('start_date') or tr('your roster'),
                          update=saved.get('update') or {}, update_date=saved.get('update_date'),
                          extra=saved.get('extra') or [], snapshots=saved.get('snapshots') or {},
                          forum_out=list(saved.get('forum_out') or []), forum_wage=saved.get('forum_wage', True),
                          forum_tsi=saved.get('forum_tsi', True), forum_specs=saved.get('forum_specs', False))
        if st['data']['start_date'] not in st['data']['snapshots']:
            add_snapshot(st['data']['snapshots'], st['data']['start_date'], start)
        st['from'] = st['data']['start_date']          # default: last week (the start) against this week
        _sync_htp_urls()
        render()

    def save():
        if not st['list']:
            return
        d = st['data']
        set_user_pref(user, pref_key(st['list']), dict(start=d['start'], start_date=d['start_date'], update=d['update'],
                                                     update_date=d['update_date'], extra=d['extra'],
                                                     snapshots=d.get('snapshots') or {}, forum_out=d.get('forum_out') or [],
                                                     forum_wage=d.get('forum_wage', True),
                                                     forum_tsi=d.get('forum_tsi', True),
                                                     forum_specs=d.get('forum_specs', False)))

    def apply_rows(rows, source, from_file=False):
        if not st['data']:
            ui.notify(tr('Pick a watchlist first.'), type='warning')
            return
        if from_file:
            # a Hattrick / HTP .csv (or .xlsx / .hrf) never sets the wage: its wage is in another currency or without the
            # abroad bonus (a 40,000 wage became 1,000). The wage stays as it is now, or comes from Hattid / HTP / a paste.
            rows = [{k: v for k, v in r.items() if k != 'wage'} for r in rows]
        got, extra = match_update(st['data']['start'], rows)
        if not got:
            ui.notify(tr('None of these players are on this watchlist.'), type='warning')
            return
        for n, v in got.items():
            u = st['data']['update'].setdefault(n, {})
            if from_file and u.get('wage') is not None and not u.get('wage_ok'):
                u.pop('wage')           # (a wage an earlier file upload put there: not trusted any more)
            u.update(v)
            if not from_file and v.get('wage') is not None:
                u['wage_ok'] = True     # this wage came from Hattid / HTP / a pasted page: keep it on a later file upload
        st['data']['update_date'] = _today()
        st['data']['extra'] = extra
        save()
        render()
        ui.notify(tr('{} player(s) updated from {}.').format(len(got), source), type='positive')

    # ── watchlist and update ──
    with ui.column().classes('w-full max-w-6xl mx-auto p-4 gap-0'):
        page_title('/lists')
        if hub_tabs:
            hub_tabs(LISTS_TABS, '/weekly')    # 📋 Personal watchlists · 👥 Shared lists · 📅 Weekly updates
        with tt_card('📋 Watchlist and update'):
            with ui.row().classes('items-center gap-2 flex-wrap tt-wkbar w-full'):
                opts = sorted(lists)
                sel = ui.select(opts, label=tr('Watchlist'), value=None, with_input=True) \
                    .props('dense outlined').classes('min-w-[220px]')
                sel.on_value_change(lambda e: e.value and load_list(e.value))
                ui.element('div').classes('grow')
                keep_btn = ui.button('💾 ' + tr('Keep as new start'), on_click=lambda: keep()) \
                    .props('unelevated dense no-caps color=primary')
            up = ui.upload(label=tr('📂 Upload file'), auto_upload=True, max_files=1) \
                .props('accept=".csv,.xlsx,.hrf" flat dense').classes('tt-wk-offscreen')
            with ui.element('div').classes('tt-srcs mt-2'):
                tile_button('o_content_paste', tr('Paste update'), tr('From a Hattrick page'),
                            on_click=lambda: paste_dlg.open()).mark('weekly-paste-btn')
                # the file picker must open in the browser on the click itself: a picker opened afterwards from the
                # server isn't a click any more, and browsers (Safari above all) then refuse to show it
                tile_button('o_upload_file', tr('Upload file'), tr('CSV, Excel or .hrf export')) \
                    .mark('weekly-upload-btn').on('click', js_handler=f'() => runMethod({up.id}, "pickFiles", [])')
                htp_btn = tile_button('o_public', tr('Read from HTP'), tr('Form, stamina, TSI and wage'),
                                      on_click=lambda e: read_htp(e)).mark('weekly-htp-btn')
                htp_btn.on('click', js_handler='() => { const u = window.__ttWkHtp || []; '
                                               'if (u.length) window.__ttWkWin = window.open(u[0], "ttHtp"); }')
                hattid_btn = tile_button('o_bolt', tr('Read from Hattid'), tr('TSI and wage'),
                                         on_click=lambda: read_hattid()).mark('weekly-hattid-btn')
            info_line = ui.label('').classes('text-xs text-gray-400')
            if not opts:
                ui.label(tr('You have no watchlists yet: make one on the Roster page.')) \
                    .classes('text-sm text-gray-400')
        changes = ui.column().classes('w-full gap-0')

    # ── paste dialog ──
    with ui.dialog() as paste_dlg, ui.card().classes('w-full').style('max-width: 640px;'):
        ui.label(tr('Paste the update')).classes('text-base font-bold')
        ui.label(tr("A team's Players table (form and stamina of everyone), a player page or his Hattrick Portal page: "
                    'select all (Ctrl+A), copy (Ctrl+C) and paste it here.')).classes('text-xs text-gray-400')
        paste_box = ui.textarea().props('outlined rows=8').classes('w-full font-mono text-xs')

        def do_paste():
            rows = parse_paste(paste_box.value or '')
            if not rows:
                ui.notify(tr("Couldn't read players from that text."), type='warning')
                return
            paste_dlg.close()
            paste_box.set_value('')
            apply_rows(rows, tr('the pasted text'))
        with ui.row().classes('w-full justify-end gap-2'):
            ui.button(tr('Cancel'), on_click=paste_dlg.close).props('flat no-caps')
            ui.button(tr('Read'), on_click=do_paste).props('unelevated no-caps color=primary')

    # ── paste a list of players: tick just those for the forum code ──
    with ui.dialog() as pick_dlg, ui.card().classes('w-full').style('max-width: 560px;'):
        ui.label(tr('Tick players from a list')).classes('text-base font-bold')
        ui.label(tr('Paste names, with or without player IDs (e.g. "Stuart Mantle (Q) (472900386)"); headings like GK or '
                    'WB may stay in. Only these players are ticked for the forum code.')).classes('text-xs text-gray-400')
        pick_box = ui.textarea().props('outlined rows=10').classes('w-full font-mono text-xs').mark('weekly-pick-box')

        def do_pick():
            d = st['data']
            if not d:
                ui.notify(tr('Pick a watchlist first.'), type='warning')
                return
            ids, names = parse_pick_list(pick_box.value or '')
            shown = list(st.get('shown') or [])
            hit = [n for n in shown if (d['start'].get(n, {}).get('pid') in ids) or norm_name(n) in names]
            if not hit:
                ui.notify(tr('None of these players are on this watchlist.'), type='warning')
                return
            # the shown players: ticked if on the list, else not; players hidden by a filter keep their tick
            d['forum_out'] = sorted((set(d.get('forum_out') or []) - set(shown)) | (set(shown) - set(hit)))
            st['forum_open'] = True
            pick_dlg.close()
            pick_box.set_value('')
            save()
            render()
            pids = {d['start'].get(n, {}).get('pid') for n in shown}
            miss = len([i for i in ids if i not in pids])
            msg = tr('{} player(s) ticked for the forum code.').format(len(hit))
            if miss:
                msg += ' ' + tr('{} from the list are not on this watchlist (or are filtered out).').format(miss)
            ui.notify(msg, type='positive')
        with ui.row().classes('w-full justify-end gap-2'):
            ui.button(tr('Cancel'), on_click=pick_dlg.close).props('flat no-caps')
            ui.button(tr('Tick these players'), on_click=do_pick).props('unelevated no-caps color=primary') \
                .mark('weekly-pick-go')

    async def on_upload(e):
        try:
            content = await e.file.read()
            name = e.file.name.lower()
            if name.endswith('.hrf'):
                from ht_engine import parse_hrf_to_dataframe
                buf = io.BytesIO(content); buf.name = e.file.name
                df = parse_hrf_to_dataframe(buf, user)
            elif name.endswith('.xlsx'):
                df = import_nt_players_csv(pd.read_excel(io.BytesIO(content)), user)
            else:
                from page_import import is_htp_export
                buf = io.BytesIO(content); buf.name = e.file.name
                raw = read_uploaded_csv(buf)
                df = import_nt_players_csv(raw, user)
                # a Hattrick Portal export has its wages in kronor (10 per euro): read as euro, every wage looked
                # ten times higher than in the watchlist
                if is_htp_export(raw) and df is not None and 'Loon' in df.columns:
                    df['Loon'] = pd.to_numeric(df['Loon'], errors='coerce') * 0.1
        except Exception as ex:
            ui.notify(f"{tr('Could not read that file')}: {ex}", type='negative')
            return
        finally:
            up.reset()
        apply_rows(rows_from_file_df(df), e.file.name, from_file=True)
    up.on_upload(on_upload)

    # ── Hattrick Portal: one tab visits each player's page, as on the Import page ──
    def _htp_players():
        if not st['data']:
            return []
        return [(n, v['pid']) for n, v in st['data']['start'].items() if v.get('pid')]

    def _sync_htp_urls():
        try:
            from page_import import portal_page_url
            urls = [portal_page_url(pid) for _, pid in _htp_players()]
            ui.run_javascript(f'window.__ttWkHtp = {json.dumps([u for u in urls if u])};')
        except Exception:
            pass

    async def read_htp(e=None):
        from page_import import portal_fetch, portal_page_url
        import asyncio
        todo = _htp_players()
        if not todo:
            ui.notify(tr('No players with a player ID on this watchlist.') if st['data']
                      else tr('Pick a watchlist first.'), type='warning')
            return
        btn = getattr(e, 'sender', None)
        if btn is not None:
            btn.props('loading')
        rows, missed = [], []
        try:
            for i, (name, pid) in enumerate(todo, 1):
                if i > 1:
                    ui.run_javascript('const w = window.__ttWkWin; const u = ' + json.dumps(portal_page_url(pid)) + ';'
                                      'if (w && !w.closed) { try { w.location.href = u; } catch (e) {} }')
                info_line.set_text(f'🌐 Hattrick Portal {i}/{len(todo)}: {name}…')
                await asyncio.sleep(4.0)
                info, why = await run.io_bound(portal_fetch, pid)
                if not info and why == 'unknown':             # the Portal is still fetching him
                    await asyncio.sleep(6.0)
                    info, why = await run.io_bound(portal_fetch, pid)
                if info:
                    rows.append(dict(pid=pid, name=name, tsi=info.get('tsi'), wage=info.get('wage'), form=info.get('form'),
                                     stam=info.get('stamina'), age=info.get('age'), days=info.get('days'),
                                     spec=spec_name(info.get('spec')) or None))
                else:
                    missed.append(name)
        finally:
            if btn is not None:
                btn.props(remove='loading')
            info_line.set_text('')
        if rows:
            apply_rows(rows, 'Hattrick Portal')
        if missed:
            ui.notify(tr('Not read from the Portal: {}').format(', '.join(missed[:5]) + (' …' if len(missed) > 5 else '')),
                      type='warning')

    # ── Hattid: form, TSI and wage (and age) of every player with an ID; Hattid has no stamina ──
    async def read_hattid():
        import asyncio
        from page_import import hattid_fetch, HATTID_PARALLEL, HATTID_PAUSE
        if st.get('hattid_busy'):                 # pressed again while running: stop, keep what came in
            st['hattid_stop'] = True
            hattid_btn.set_text('⏹ ' + tr('Stopping…'))
            return
        todo = _htp_players()
        if not todo:
            ui.notify(tr('No players with a player ID on this watchlist.') if st['data']
                      else tr('Pick a watchlist first.'), type='warning')
            return
        st['hattid_busy'], st['hattid_stop'] = True, False
        hattid_btn.set_text('⏹ ' + tr('Stop'))
        rows, missed, done = [], [], [0]
        sem = asyncio.Semaphore(HATTID_PARALLEL)

        async def one(name, pid):
            async with sem:
                if st['hattid_stop']:
                    return
                info, why = await run.io_bound(hattid_fetch, pid)
                done[0] += 1
                info_line.set_text(f'⚡ Hattid {done[0]}/{len(todo)}: {name}…')
                if info:
                    rows.append(dict(pid=pid, name=name, tsi=info.get('tsi'), wage=info.get('wage'), form=info.get('form'),
                                     age=info.get('age'), days=info.get('days'), spec=info.get('spec') or None,
                                     inj=info.get('injury')))
                else:
                    missed.append(name)
                await asyncio.sleep(HATTID_PAUSE)
        try:
            await asyncio.gather(*(one(n, p) for n, p in todo))
        finally:
            st['hattid_busy'] = False
            hattid_btn.set_text('⚡ ' + tr('Read from Hattid'))
            info_line.set_text('')
        if rows:
            apply_rows(rows, 'Hattid')
            ui.notify(tr("Hattid has no stamina: paste the team's Players table for that."), type='info')
        if missed:
            ui.notify(tr('Not found on Hattid: {}').format(', '.join(missed[:5]) + (' …' if len(missed) > 5 else '')),
                      type='warning')
        elif not rows:
            ui.notify(tr('Nothing read from Hattid.'), type='warning')

    def keep():
        d = st['data']
        if not d or not d['update']:
            ui.notify(tr('Load an update first.'), type='warning')
            return
        n = keep_in_roster(user, d['start'], d['update'])
        for name, u in d['update'].items():
            s0 = d['start'].setdefault(name, {})
            s0.update({k: v for k, v in u.items() if v is not None and k not in ('wage_ok', 'in_roster')
                       and not (k in ('form', 'stam') and s0.get(k) is not None and int(s0[k]) == int(v))})
        d['start_date'], d['update'], d['update_date'], d['extra'] = d['update_date'] or _today(), {}, None, []
        add_snapshot(d.setdefault('snapshots', {}), d['start_date'], d['start'])     # this week, to compare with later
        st['from'] = d['start_date']
        save()
        render()
        ui.notify(tr('💾 Kept as the new start. {} player(s) updated in your roster.').format(n), type='positive')

    # ── share: a read-only link for someone without an account, 24 hours ──
    with ui.dialog() as share_dlg, ui.card().classes('w-full').style('max-width: 560px;'):
        ui.label('🔗 ' + tr('Share this overview')).classes('text-base font-bold')
        ui.label(tr('Anyone with this link can look at it for 24 hours, without an account. They see form, stamina and '
                    'TSI in the order you picked, nothing else, and they can\'t change anything.')) \
            .classes('text-xs text-gray-400')
        share_box = ui.column().classes('w-full gap-2')

    def _show_link(token, expires):
        import time
        share_box.clear()
        path = f'/weekly/view/{token}'
        left = max(0, -int((time.time() - expires) // 3600))
        with share_box:
            ui.html(f'<input id="tt-wk-share" readonly value="{path}" onclick="this.select()" '
                    'style="width:100%;background:var(--tt-bg,#0E1117);color:#E6EDF3;border:1px solid var(--tt-oline2,#2A3647);border-radius:6px;'
                    'padding:6px 8px;font-size:12px">').classes('w-full')
            ui.run_javascript(f'const i = document.getElementById("tt-wk-share"); if (i) i.value = location.origin + "{path}";')
            ui.label(tr('Works for another {} hour(s). Sharing again gives a new link with today\'s data; the old one stops.')
                     .format(left)).classes('text-xs text-gray-400')
            with ui.row().classes('w-full justify-end gap-2'):
                def _stop():
                    delete_form_share(user, st['list'])
                    share_dlg.close()
                    ui.notify(tr('Sharing stopped: the link no longer works.'), type='positive')
                ui.button(tr('Stop sharing'), on_click=_stop).props('flat no-caps color=negative')
                ui.button('🔗 ' + tr('Open'), on_click=lambda: ui.navigate.to(path, new_tab=True)).props('outline no-caps')
                ui.button('📋 ' + tr('Copy link'), on_click=lambda: ui.notify(tr('Link copied.'), type='positive')) \
                    .props('unelevated no-caps color=primary') \
                    .on('click', js_handler=f'() => navigator.clipboard && navigator.clipboard.writeText(location.origin + "{path}")')

    def open_share(rows, frm, to_date):
        if not st['list'] or not rows:
            ui.notify(tr('Pick a watchlist first.'), type='warning')
            return
        token, expires = create_form_share(user, st['list'], share_data(st['list'], frm, to_date or '–', st['sort'], rows,
                                                                        filter_text(st['specs'], st['change'])))
        _show_link(token, expires)
        share_dlg.open()

    def _sort_tsi(_e=None):
        # the arrow on the TSI column: highest first, click again for lowest first
        st['sort'] = 'TSI low' if st['sort'] == 'TSI high' else 'TSI high'
        render()
    ui.on('tt_wk_sort_tsi', _sort_tsi)      # (here, while the page is built)

    def _admin_edit(rows):
        """Admin: type this week's form, stamina, TSI and wage for one player by hand (e.g. from his Hattrick page).
        Saved as his update, like a pasted page; 'Keep as new start' then puts it in the roster."""
        names = [r['name'] for r in rows]
        if not names:
            return
        cur = {}

        def _now(n):
            r = next((x for x in rows if x['name'] == n), {})
            return {k: (r.get(k + '1') if r.get(k + '1') is not None else r.get(k + '0')) for k in ('form', 'stam', 'tsi', 'wage')}
        with ui.dialog() as dlg, ui.card().classes('p-4').style('max-width: 440px; width: 100%;'):
            ui.label(tr('Change a player (admin)')).classes('text-base font-bold')
            pick = ui.select(names, value=names[0], with_input=True, label=tr('Player')).classes('w-full').mark('wk-ed-player')
            with ui.row().classes('w-full gap-2 no-wrap'):
                f_in = ui.number(tr('Form'), min=1, max=8, step=1, format='%.0f').classes('flex-1').mark('wk-ed-form')
                s_in = ui.number(tr('Stamina'), min=1, max=9, step=1, format='%.0f').classes('flex-1').mark('wk-ed-stam')
            with ui.row().classes('w-full gap-2 no-wrap'):
                t_in = ui.number('TSI', min=0, step=10, format='%.0f').classes('flex-1').mark('wk-ed-tsi')
                w_in = ui.number(tr('Wage'), min=0, step=10, format='%.0f').classes('flex-1').mark('wk-ed-wage')

            def _fill(_=None):
                v = _now(pick.value)
                f_in.set_value(v['form']); s_in.set_value(v['stam']); t_in.set_value(v['tsi']); w_in.set_value(v['wage'])
            pick.on_value_change(_fill)
            _fill()

            def _ok():
                n = pick.value
                u = st['data']['update'].setdefault(n, {})
                for k, el in (('form', f_in), ('stam', s_in), ('tsi', t_in), ('wage', w_in)):
                    if el.value is not None:
                        u[k] = float(el.value)
                if w_in.value is not None:
                    u['wage_ok'] = True
                st['data']['update_date'] = st['data'].get('update_date') or _today()
                save()
                dlg.close()
                render()
                ui.notify(tr('{} changed.').format(n), type='positive')
            with ui.row().classes('w-full justify-end gap-2 mt-2'):
                ui.button(tr('Cancel'), on_click=dlg.close).props('flat no-caps')
                ui.button(tr('Save'), on_click=_ok).props('unelevated no-caps color=primary').mark('wk-ed-save')
        dlg.open()

    def _forum_pick(names, on):
        # the tick boxes in the table: which players go into the forum code (remembered per watchlist)
        d = st['data']
        if not d:
            return
        out = set(d.get('forum_out') or [])
        d['forum_out'] = sorted(out - set(names) if on else out | set(names))
        save()
        render()
    ui.on('tt_wk_pick', lambda e: _forum_pick([e.args.get('name')], bool(e.args.get('on'))))
    ui.on('tt_wk_pick_all', lambda e: _forum_pick(list(st.get('shown') or []), bool(e.args.get('on'))))

    def render():
        changes.clear()
        d = st['data']
        keep_btn.set_enabled(bool(d and d['update']))
        if not d:
            info_line.set_text('')
            return
        snaps = d.get('snapshots') or {}
        keys = snapshot_keys(snaps) or [d['start_date']]
        frm = st.get('from') if st.get('from') in keys else d['start_date']
        base = base_for(snaps, frm, d['start'])
        # to: this week's update; without one, the start (when an older week is picked)
        if d['update']:
            target, to_date = d['update'], d['update_date']
        elif frm != d['start_date']:
            target, to_date = {n: dict(v) for n, v in d['start'].items()}, d['start_date']
        else:
            target, to_date = {}, None
        n_up = sum(1 for n in d['start'] if n in d['update'])
        txt = f"{tr('From')} {frm}" + (f" {tr('to')} {to_date}" if to_date else '')
        txt += f" · {len(d['start'])} {tr('players')} · {n_up} {tr('updated')}"
        if d['extra']:
            txt += f" · {len(d['extra'])} {tr('not on this list')}"
        info_line.set_text(txt)
        all_rows = sort_rows(compare(base, target), st['sort'])
        for r in all_rows:
            r['pid'] = d['start'].get(r['name'], {}).get('pid')
        present = [k for k, _, _ in spec_counts(all_rows)[0]]
        st['specs'] = [k for k in st['specs'] if k in present]          # (a specialty no one has any more)
        rows = filter_rows(all_rows, st['specs'], st['change'])
        with changes:
            with tt_card('📈 Changes this week'):
                if not d['update']:
                    ui.label(tr('No update yet. After the weekly update: paste, upload or read from HTP.')) \
                        .classes('text-sm text-gray-400')
                # from which week the differences are counted (default: last week)
                with ui.row().classes('items-center gap-2 flex-wrap w-full'):
                    def _lbl(k):
                        last = k == d['start_date'] and _snap_date(k) != dt.date.min
                        return f"{k} ({tr('last week')})" if last else k
                    frm_sel = ui.select({k: _lbl(k) for k in keys}, value=frm, label=tr('Compare from')) \
                        .props('dense outlined options-dense').classes('w-56')

                    def _from(e):
                        st['from'] = e.value
                        render()
                    frm_sel.on_value_change(_from)
                    ui.label(f"→ {to_date or '–'}").classes('text-sm text-gray-400')
                s = summary(rows)
                with ui.row().classes('items-center gap-2 flex-wrap w-full'):
                    for k, lbl in (('form', 'Form'), ('stam', 'Stamina'), ('tsi', 'TSI')):
                        ui.html(f'<span class="tt-wkpill">{tr(lbl)} <span style="color:{UP};font-weight:700">▲ {s[k][0]}</span>'
                                f' <span style="color:{DOWN};font-weight:700">▼ {s[k][1]}</span></span>')
                    ui.element('div').classes('grow')
                    srt = ui.select({k: tr(v) for k, v in SORTS.items()}, value=st['sort'], label=tr('Sort')) \
                        .props('dense outlined options-dense').classes('w-56')
                    ui.button('🔗 ' + tr('Share (24 h)'), on_click=lambda: open_share(rows, frm, to_date)) \
                        .props('outline dense no-caps')

                    def _resort(e):
                        st['sort'] = e.value
                        render()
                    srt.on_value_change(_resort)
                # filters (also what a share link shows): specialty and which way form / TSI went
                with ui.row().classes('items-center gap-2 flex-wrap w-full'):
                    with ui.column().classes('gap-0'):
                        # (its own caption above: a label inside the box ran into the chips)
                        ui.label(tr('Specialty')).classes('text-sm text-gray-400')
                        spf = ui.select({k: (tr(k) if k else tr('no specialty')) for k in present}, multiple=True,
                                        value=list(st['specs']), clearable=True) \
                            .props(f'outlined dense options-dense use-chips display-value="{tr("All")}"') \
                            .classes('min-w-[240px]')
                    chf = ui.select({k: tr(v) for k, v in CHANGES.items()}, value=st['change'], label=tr('Change')) \
                        .props('dense outlined options-dense').classes('w-64')

                    def _spec_f(e):
                        st['specs'] = list(e.value or [])
                        render()

                    def _chg_f(e):
                        st['change'] = e.value or 'all'
                        render()
                    spf.on_value_change(_spec_f)
                    chf.on_value_change(_chg_f)
                    if len(rows) != len(all_rows):
                        ui.label(tr('Showing {} of {} players').format(len(rows), len(all_rows))) \
                            .classes('text-xs').style('color:#F6C510;')
                _name = st['list'] or ''
                ui.html(overview_html(rows)).classes('w-full')
                # which players go into the forum code: all by default; untick a player to leave him out (remembered)
                _out = set(d.get('forum_out') or [])
                _forum_rows = [r for r in rows if r['name'] not in _out]
                st['shown'] = [r['name'] for r in rows]
                ui.label(tr('Tick the players you want in the forum code: {} of {}').format(len(_forum_rows), len(rows))) \
                    .classes('text-xs text-gray-400 mt-1').mark('weekly-forum-count')
                ui.html(table_html(rows, sort=st['sort'], picked={r['name'] for r in _forum_rows}), sanitize=False) \
                    .classes('w-full').mark('weekly-table')
                if str(user).strip().lower() == 'admin':
                    ui.button('✏️ ' + tr('Change a player (admin)'), on_click=lambda: _admin_edit(rows)) \
                        .props('flat dense no-caps size=sm').mark('weekly-admin-edit')
                # below the table: the Hattrick forum code, with how it looks there
                _parts = markup_parts(_name, frm, to_date or '–', _forum_rows, wage=d.get('forum_wage', True),
                                      tsi=d.get('forum_tsi', True), specs=d.get('forum_specs', False))
                with ui.expansion('📋 ' + tr('Hattrick forum code'), value=st.get('forum_open', False)) \
                        .classes('w-full mt-2').props('dense header-class="text-sm font-semibold"') as _exp:
                    _exp.on_value_change(lambda e: st.__setitem__('forum_open', e.value))

                    with ui.row().classes('items-center gap-2 w-full'):
                        ui.label(tr('Players in the forum code: {} of {}').format(len(_forum_rows), len(rows))) \
                            .classes('text-sm font-semibold')
                        ui.button(tr('All'), on_click=lambda: _forum_pick(st['shown'], True)) \
                            .props('flat dense no-caps size=sm').mark('weekly-forum-all')
                        ui.button(tr('None'), on_click=lambda: _forum_pick(st['shown'], False)) \
                            .props('flat dense no-caps size=sm').mark('weekly-forum-none')
                        ui.button('📋 ' + tr('Paste a list'), on_click=lambda: pick_dlg.open()) \
                            .props('flat dense no-caps size=sm').mark('weekly-forum-paste')

                        def _wage_sw(e):
                            d['forum_wage'] = bool(e.value)
                            st['forum_open'] = True
                            save()
                            render()
                        ui.switch(tr('Wage in the forum code'), value=d.get('forum_wage', True), on_change=_wage_sw) \
                            .props('dense').classes('text-sm').mark('weekly-forum-wage')

                        def _tsi_sw(e):
                            d['forum_tsi'] = bool(e.value)
                            st['forum_open'] = True
                            save()
                            render()
                        ui.switch(tr('TSI in the forum code'), value=d.get('forum_tsi', True), on_change=_tsi_sw) \
                            .props('dense').classes('text-sm').mark('weekly-forum-tsi')

                        def _specs_sw(e):
                            d['forum_specs'] = bool(e.value)
                            st['forum_open'] = True
                            save()
                            render()
                        ui.switch(tr('Specialties in the forum code'), value=d.get('forum_specs', False), on_change=_specs_sw) \
                            .props('dense').classes('text-sm').mark('weekly-forum-specs')
                    if not _forum_rows:
                        ui.label(tr('No players picked for the forum code.')).classes('text-xs').style('color:#F6C510;')
                    ui.label(tr('How it looks on Hattrick (forum post or message):')).classes('text-xs text-gray-400')
                    ui.html(markup_preview(_parts[0])).classes('w-full')
                    if len(_parts) > 1:
                        ui.label(tr('Too long for one Hattrick post ({} characters max): split into {} posts.')
                                 .format(f'{HT_POST_LIMIT:,}', len(_parts))).classes('text-xs').style('color:#F6C510;')
                    for _i, _p in enumerate(_parts, 1):
                        _t = (f"📋 {tr('Post')} {_i}/{len(_parts)} · " if len(_parts) > 1 else '📋 ') + \
                             f"{len(_p):,} / {HT_POST_LIMIT:,} {tr('characters')}"
                        markup_block(_p, 'Hattrick markup', _t)

    render()


# ── the shared overview: read-only, no login, 24 hours (only this page works without an account) ──────────
@ui.page('/weekly/view/{token}')
def weekly_shared_page(token: str):
    import time
    apply_theme()
    ui.add_head_html(CSS)
    sh = get_shared_form(token)
    with ui.column().classes('w-full max-w-5xl mx-auto p-4 gap-2'):
        if not sh:
            ui.label(tr('This link does not work (anymore).')).classes('text-lg')
            ui.label(tr('Links work for 24 hours, and the owner can stop sharing earlier.')).classes('text-sm text-gray-400')
            return
        d = sh['data']
        rows = d.get('rows') or []
        left = max(0, -int((time.time() - sh['expires']) // 3600))
        ui.label(f"📅 {d.get('list') or sh['list_name']}").classes('text-2xl font-bold')
        ui.label(tr('Shared by {} · {} → {} · {} players · read-only').format(sh['owner'], d.get('d0', ''), d.get('d1', ''),
                                                                            len(rows))).classes('text-sm text-gray-400')
        ui.label(tr('Sorted by: {} · this link works for another {} hour(s)').format(tr(SORTS.get(d.get('sort'), '')), left)) \
            .classes('text-xs text-gray-500')
        if d.get('filter'):
            ui.label(tr('Filter: {}').format(d['filter'])).classes('text-xs').style('color:#F6C510;')
        with tt_card('📈 Form and stamina'):
            ui.html(overview_html(rows)).classes('w-full')
            ui.html(table_html(rows, wage=False)).classes('w-full')