# ==============================================================================
# 📥 Import > ♻️ Update players (Nov 2026)
# A Hattrick or HTP file with players you already have (roster or one watchlist): their new TSI, form and stamina
# (and the wage, from an HTP file or read from Hattid / the Portal), next to the skills you typed in yourself. Skills
# never change by themselves: change them in the boxes, or let 🪄 work out what was trained from the old vs new TSI
# (or wage). Nothing is saved until 💾 Update.
# ==============================================================================
import html as _h
import io
import json
import pandas as pd
from nicegui import ui, run
try:
    from i18n import tr
except ImportError:
    tr = lambda s: s
from shell import apply_theme, require_login, render_sidebar, tt_card, page_title, hub_tabs, IMPORT_TABS, form_stamina_color, \
    tile_button
from data_layer import (get_watchlists, get_user_pref, set_user_pref, load_user_db, read_uploaded_csv,
                        import_nt_players_csv, apply_player_updates, safe_float, safe_int)
from ht_engine import calculate_exact, calculate_htms_ability, calculate_htms_potential, skill_level_label, clean_spec
import ht_extras as HX
from page_weekly import norm_name, rows_from_file_df
try:
    import spec_icons as SI
except ImportError:
    SI = None

SKILLS = ['GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH']
SHORT = {'GK': 'GK', 'DE': 'DE', 'PM': 'PM', 'WI': 'WI', 'Pas': 'PA', 'SC': 'SC', 'SH': 'SP'}
ROSTER = '👥 Roster'

UPDATE_CSS = '''
<style>
.tt-up-wrap { overflow-x: auto; border: 1px solid var(--tt-line,#1F2733); border-radius: 12px; background: var(--tt-inner,#121721); }
table.tt-up { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 13px; min-width: 1040px; }
table.tt-up th { position: sticky; top: 0; z-index: 1; background: var(--tt-card,#151A23); color: var(--tt-sub,#9FB0C3); font-size: 11px; font-weight: 600;
  text-transform: uppercase; letter-spacing: .05em; padding: 10px 6px; text-align: center; white-space: nowrap; }
table.tt-up th.l { text-align: left; } table.tt-up th.tsi { color: var(--tt-tsi,#67C7E8); background: var(--tt-thtsi,#14222B); }
table.tt-up th.wg { color: var(--tt-wage,#B9A7F5); background: var(--tt-thwage,#1B1A2B); }
table.tt-up td { border-top: 1px solid var(--tt-line,#1F2733); padding: 7px 4px; text-align: center; font-variant-numeric: tabular-nums; }
table.tt-up tr.off td { opacity: .45; }
table.tt-up td.l { text-align: left; white-space: nowrap; }
.tt-up .nm { font-weight: 650; font-size: 14px; color: var(--tt-white,#FFFFFF); }
.tt-up .meta { display: flex; align-items: center; gap: 6px; margin-top: 3px; font-size: 11px; }
.tt-up .pos { padding: 1px 6px; border-radius: 4px; background: rgba(47,110,168,.28); color: var(--tt-chip,#9FC6EA); font-weight: 700; }
.tt-up .age { color: var(--tt-tx3,#C9D4E0); } .tt-up .dys { color: var(--tt-mute,#7F8EA3); }
.tt-up input.cb { -moz-appearance: textfield; appearance: textfield; }
.tt-up input.cb::-webkit-inner-spin-button { -webkit-appearance: none; margin: 0; }
.tt-up .ck { display: flex; align-items: center; gap: 6px; } .tt-up .sgl { margin-top: 4px; color: var(--tt-sub,#9FB0C3); display: flex; align-items: center; gap: 6px; }
.tt-up input.cb { width: 50px; box-sizing: border-box; padding: 5px 2px; border-radius: 6px; border: 1px solid transparent;
  color: var(--tt-tx2,#FAFAFA); font: 600 13px Inter, system-ui, sans-serif; text-align: center; }
.tt-up input.cb.ed { border-color: var(--tt-white,#FFFFFF); }
.tt-up input.inc { width: 18px; height: 18px; accent-color: #F6C510; cursor: pointer; }
.tt-up .was { color: var(--tt-mute,#7F8EA3); font-size: 11px; } .tt-up .arrow { color: var(--tt-mute,#7F8EA3); margin: 0 3px; }
.tt-up .tv { color: var(--tt-tsi,#67C7E8); font-weight: 700; } .tt-up .wv { color: var(--tt-wage,#B9A7F5); font-weight: 700; }
.tt-up .fs { display: inline-block; min-width: 26px; padding: 2px 0; border-radius: 6px; font-weight: 700; color: #FFFFFF; }
.tt-up .up { color: #34D399; font-weight: 700; } .tt-up .dn { color: #F87171; font-weight: 700; } .tt-up .eq { color: var(--tt-sub,#9FB0C3); }
.tt-up .ok { color: #34D399; font-weight: 600; } .tt-up .bad { color: #F0A35E; font-weight: 600; }
.tt-up .sg { font-size: 12px; color: var(--tt-tx3,#C9D4E0); white-space: nowrap; }
.tt-up input.fsb { width: 58px; box-sizing: border-box; padding: 4px 2px; border-radius: 6px; border: 1px solid transparent; color: #FFFFFF;
  font: 700 12px Inter, system-ui, sans-serif; text-align: center; -moz-appearance: textfield; appearance: textfield; }
.tt-up input.fsb::-webkit-inner-spin-button { -webkit-appearance: none; margin: 0; }
.tt-up input.fsb.man { border-color: var(--tt-white,#FFFFFF); }
.tt-up input.fsb:focus { outline: 2px solid #6AA3D6; outline-offset: 1px; }
.tt-up button.use { min-height: 30px; padding: 0 10px; border-radius: 8px; border: 1px solid var(--tt-line3,#3A3F52); background: var(--tt-bg,#0E1117);
  color: var(--tt-tx,#E6EDF5); cursor: pointer; font: 600 12px Inter, sans-serif; }
</style>
'''


def _f(v, d=None):
    try:
        v = float(v)
        return d if v != v else v
    except (TypeError, ValueError):
        return d


def skill_fill(v):
    a = max(0.06, min(0.85, (_f(v, 0.0) or 0.0) / 20 * 0.85))
    return f'rgba(106,163,214,{a:.2f})'


def match_rows(roster, names, file_rows):
    """Puts the file's rows on the players of the list (`names`, roster rows): by player ID, else by name.
    -> (rows for the table, names in the file that aren't in the list, names in the list that aren't in the file)."""
    by = {str(r['Speler']): r for r in roster.to_dict('records')} if roster is not None and not roster.empty else {}
    keep = [n for n in names if n in by]
    by_pid = {}
    for n in keep:
        pid = safe_int(by[n].get('PlayerID', 0))
        if pid:
            by_pid[pid] = n
    by_name = {norm_name(n): n for n in keep}
    got, extra = {}, []
    for fr in file_rows:
        n = by_pid.get(fr.get('pid')) if fr.get('pid') else None
        n = n or by_name.get(norm_name(fr.get('name')))
        if not n:
            extra.append(fr.get('name') or str(fr.get('pid') or '?'))
            continue
        got.setdefault(n, {}).update({k: v for k, v in fr.items() if v is not None})
    rows = []
    for n in keep:
        if n not in got:
            continue
        r = by[n]
        old = {k: round(safe_float(r.get(k, 1.0)), 2) for k in SKILLS}
        rows.append(dict(name=n, pid=safe_int(r.get('PlayerID', 0)), pos=str(r.get('Positie') or ''),
                         age=safe_int(r.get('Leeftijd', 0)), days=safe_int(r.get('dag(en)', 0)),
                         spec=clean_spec(r.get('Specialiteit', 'None')), foreign=safe_int(r.get('Foreign', 0)),
                         old=dict(old, tsi=safe_float(r.get('TSI', 0)), form=safe_float(r.get('Vorm', 0)),
                                  stam=safe_float(r.get('Conditie', 0)), wage=safe_float(r.get('Loon', 0))),
                         new=got[n], sk=dict(old), inc=True, use_fs=True, row=r))
    missing = [n for n in keep if n not in got]
    return rows, extra, missing


def fs_default(r):
    """Form / stamina with decimals to start from: the old value when the level stays (7.30 stays 7.30), else the new
    level (7 -> 8 gives 8.00)."""
    out = {}
    for k in ('form', 'stam'):
        o, n = _f(r['old'].get(k)), r['new'].get(k)
        if n is None or (o and int(o) == int(_f(n))):
            out[k] = round(o or 0.0, 2)
        else:
            out[k] = float(int(_f(n)))
    return out


def fs_fit(r):
    """🎯 The hidden decimals that give his new TSI inside the levels he shows now, with the skills in the boxes.
    -> {'form', 'stam'} or None."""
    tsi = _f(r['new'].get('tsi'))
    if not tsi:
        return None
    F = int(min(max(_f(r['new'].get('form'), r['old']['form'] or 6.0), 1.0), 8.0))
    C = int(min(max(_f(r['new'].get('stam'), r['old']['stam'] or 6.0), 1.0), 9.0))
    age = int(_f(r['new'].get('age'), r['age']) or r['age'])
    days = int(_f(r['new'].get('days'), r['days']) or 0)
    fit = HX.fit_form_stamina(tsi, age, days, r['spec'], F, C, {k: r['sk'][k] for k in SKILLS if k != 'GK'}, gk=r['sk']['GK'])
    if not fit.get('ok'):
        return None
    # the fit gives 2 decimals; TSI has to match exactly, so fine-tune form (then stamina) inside his levels
    sk = r['sk']

    def t(f_, s_):
        return calculate_exact(age, days, r['spec'], f_, s_, sk['GK'], sk['DE'], sk['PM'], sk['WI'], sk['Pas'], sk['SC'], sk['SH'])[1]

    def solve(lo, hi, fn):
        if not (fn(lo) <= tsi <= fn(hi)):
            return None
        for _ in range(50):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if fn(mid) < tsi else (lo, mid)
        return (lo + hi) / 2
    f_, s_ = fit['form'], fit['stam']
    fx = solve(float(F), min(F + 0.9999, 8.0), lambda v: t(v, s_))
    if fx is not None:
        f_ = fx
    else:
        sx = solve(float(C), min(C + 0.9999, 9.4), lambda v: t(f_, v))
        if sx is not None:
            s_ = sx
    return {'form': round(f_, 4), 'stam': round(s_, 4)}


def fs_tsi(r):
    """His TSI with the skills and the form / stamina in the boxes."""
    fs = r.get('fs') or fs_default(r)
    age = int(_f(r['new'].get('age'), r['age']) or r['age'])
    days = int(_f(r['new'].get('days'), r['days']) or 0)
    sk = r['sk']
    return calculate_exact(age, days, r['spec'], fs['form'], fs['stam'], sk['GK'], sk['DE'], sk['PM'], sk['WI'],
                           sk['Pas'], sk['SC'], sk['SH'])[1]


def row_check(r):
    """With the skills in the boxes: do the new TSI and the new form / stamina levels fit? -> (ok, form, stam, text)."""
    tsi = _f(r['new'].get('tsi'))
    if not tsi:
        return None, None, None, ''
    F = int(min(max(_f(r['new'].get('form'), r['old']['form'] or 6.0), 1.0), 8.0))
    C = int(min(max(_f(r['new'].get('stam'), r['old']['stam'] or 6.0), 1.0), 9.0))
    age = int(_f(r['new'].get('age'), r['age']) or r['age'])
    days = int(_f(r['new'].get('days'), r['days']) or 0)
    if r.get('fs') is not None:
        # the boxes: do these skills + this form / stamina give his new TSI?
        d = fs_tsi(r) - tsi
        if abs(d) < 1:
            return True, r['fs']['form'], r['fs']['stam'], tr('fits: {:.2f} / {:.2f}').format(r['fs']['form'], r['fs']['stam'])
        return False, None, None, tr('TSI off by {:+,.0f}').format(d)
    fit = HX.fit_form_stamina(tsi, age, days, r['spec'], F, C, {k: r['sk'][k] for k in SKILLS if k != 'GK'}, gk=r['sk']['GK'])
    if fit['ok']:
        return True, fit['form'], fit['stam'], tr('fits: {:.2f} / {:.2f}').format(fit['form'], fit['stam'])
    return False, None, None, (tr('TSI higher than his skills give') if tsi > fit['tsi_max'] else tr('TSI lower than his skills give'))


def suggest(r):
    """🪄 for one row: from his skills as they are in the roster."""
    row = dict(r['row'])
    row.update({k: r['old'][k] for k in SKILLS})
    return HX.update_suggestion(row, r['new'])


def table_html(rows):
    def js(s):
        return _h.escape(json.dumps(s), quote=True)

    def arrow(a, b, euro=False, levels=False):
        if b is None:
            return f'<span class="eq">{_fmt(a, euro, levels)}</span>'
        if levels:
            a2, b2 = (int(a) if a else None), int(b)
        else:
            a2, b2 = a, b
        cls = 'eq' if a2 == b2 or a2 is None else ('up' if b2 > a2 else 'dn')
        if cls == 'eq':
            return f'<span class="eq">{_fmt(b, euro, levels)}</span>'
        return (f'<span class="was">{_fmt(a, euro, levels)}</span><span class="arrow">→</span>'
                f'<span class="{cls}">{_fmt(b, euro, levels)}</span>')

    head = ('<tr><th></th><th class="l">' + _h.escape(tr('Player')) + '</th>'
            + ''.join(f'<th>{SHORT[k]}</th>' for k in SKILLS)
            + f'<th class="tsi">TSI</th><th>{_h.escape(tr("Form"))}</th><th>{_h.escape(tr("Sta"))}</th>'
              f'<th class="wg">{_h.escape(tr("Wage"))}</th><th class="l">{_h.escape(tr("Check (form / sta)"))}</th>'
              '</tr>')
    body = []
    for r in rows:
        n, new, old = r['name'], r['new'], r['old']
        spec = (f' <span class="tt-spec tt-spec-{r["spec"]}" title="{_h.escape(tr(r["spec"]))}"></span>'
                if SI is not None and SI.has_icon(r['spec']) else '')
        cells = ''
        for k in SKILLS:
            v = r['sk'][k]
            ed = ' ed' if abs(v - old[k]) > 1e-9 else ''
            cells += (f'<td><input class="cb{ed}" type="number" step="0.01" min="0" max="25" value="{v:g}" '
                      f'style="background:{skill_fill(v)}" title="{_h.escape(skill_level_label(v))}'
                      + (f' · {_h.escape(tr("was"))} {old[k]:g}' if ed else '') + '" '
                      f'aria-label="{_h.escape(k + " " + n)}" '
                      f'onchange="emitEvent(\'tt_up_edit\', {{name: {js(n)}, key: \'{k}\', value: this.value}})"></td>')
        ok, _, _, chk = row_check(r)
        chk_html = '' if ok is None else f'<span class="{"ok" if ok else "bad"}">{"✓" if ok else "✗"} {_h.escape(chk)}</span>'
        sg = r.get('sugg') or {}
        sg_txt = {'form': tr('form / stamina only'), 'skill': sg.get('note', ''), 'lost': tr('no single skill explains it'),
                  'none': '–'}.get(sg.get('kind'), '–')
        use = (f'<button class="use" onclick="emitEvent(\'tt_up_use\', {{name: {js(n)}}})">🪄 {_h.escape(tr("Use"))}</button>'
               if sg.get('kind') == 'skill' else '')
        fitb = (f'<button class="use" title="{_h.escape(tr("Find the form and stamina decimals for his new TSI"))}" '
                f'onclick="emitEvent(\'tt_up_fit\', {{name: {js(n)}}})">🎯</button>' if new.get('tsi') else '')
        fs = r.get('fs') or fs_default(r)

        def fsbox(k, vmax):
            o, v = _f(old.get(k)), fs[k]
            man = ' man' if r.get('fs_src', {}).get(k) == 'manual' else ''
            was = f'<span class="was">{o:.2f}</span><span class="arrow">→</span>' if abs((o or 0) - v) > 1e-9 else ''
            return (f'{was}<input class="fsb{man}" type="number" step="0.01" min="1" max="{vmax}" value="{v:.2f}" '
                    f'style="background:{form_stamina_color(v)}" aria-label="{_h.escape(tr("Form" if k == "form" else "Stamina") + " " + n)}" '
                    f'onchange="emitEvent(\'tt_up_fs\', {{name: {js(n)}, key: \'{k}\', value: this.value}})">')
        fcell = fsbox('form', 8)
        scell = fsbox('stam', 9.4)
        body.append(
            f'<tr class="{"" if r["inc"] else "off"}">'
            f'<td><input class="inc" type="checkbox"{" checked" if r["inc"] else ""} aria-label="{_h.escape(tr("Update") + " " + n)}" '
            f'onchange="emitEvent(\'tt_up_inc\', {{name: {js(n)}, on: this.checked}})"></td>'
            f'<td class="l"><div><span class="nm">{_h.escape(n)}</span>{spec}</div><div class="meta">'
            f'<span class="pos">{_h.escape(r["pos"] or "–")}</span><span class="age">{r["age"]} {_h.escape(tr("y"))}</span>'
            f'<span class="dys">{r["days"]} {_h.escape(tr("d"))}</span></div></td>' + cells +
            f'<td>{arrow(old["tsi"], new.get("tsi"))}</td><td>{fcell}</td><td>{scell}</td>'
            f'<td>{arrow(old["wage"], new.get("wage"), euro=True)}</td>'
            f'<td class="l sg"><div class="ck">{chk_html} {fitb}</div>'
            f'<div class="sgl">🪄 {_h.escape(sg_txt)} {use}</div></td></tr>')
    if not body:
        body.append(f'<tr><td colspan="16" style="padding:18px;color:var(--tt-sub,#9FB0C3)">{_h.escape(tr("Upload a file to see the players here."))}</td></tr>')
    return f'<div class="tt-up-wrap"><table class="tt-up"><thead>{head}</thead><tbody>{"".join(body)}</tbody></table></div>'


def _fmt(v, euro=False, levels=False):
    if v is None:
        return '–'
    if levels:
        return str(int(v))
    return ('€' if euro else '') + f'{round(v):,}'


def build_updates(rows):
    """The 💾 Update: per checked player the columns to write."""
    items = []
    for r in rows:
        if not r['inc']:
            continue
        new, old, sets = r['new'], r['old'], {}
        if new.get('tsi'):
            sets['TSI'] = int(round(new['tsi']))
        if new.get('wage'):
            sets['Loon'] = int(round(new['wage']))
        if new.get('age') is not None:
            sets['Leeftijd'] = int(new['age'])
        if new.get('days') is not None:
            sets['dag(en)'] = int(new['days'])
        if new.get('inj') is not None:
            sets['Injuries'] = float(new['inj'])
        ok, fv, sv, _ = row_check(r)
        if r.get('fs') is not None:
            for k, col in (('form', 'Vorm'), ('stam', 'Conditie')):
                if abs(r['fs'][k] - _f(old.get(k), 0.0)) > 1e-9:
                    sets[col] = round(float(r['fs'][k]), 3)         # the box (found 🎯 or typed)
        for k, col, fit in (('form', 'Vorm', fv), ('stam', 'Conditie', sv)):
            if r.get('fs') is not None:
                break
            if r['use_fs'] and ok and fit is not None:
                sets[col] = round(float(fit), 2)            # the hidden decimals that give his new TSI
            elif new.get(k) is not None and int(new[k]) != int(old[k] or 0):
                sets[col] = float(int(new[k]))              # a new level, no decimals known
        changed = {k: r['sk'][k] for k in SKILLS if abs(r['sk'][k] - old[k]) > 1e-9}
        if changed:
            sets.update({k: round(v, 3) for k, v in changed.items()})
            sk = r['sk']
            ab = calculate_htms_ability(sk['GK'], sk['DE'], sk['PM'], sk['WI'], sk['Pas'], sk['SC'], sk['SH'])
            sets['HTMS'] = float(ab)
            pot = calculate_htms_potential(int(sets.get('Leeftijd', r['age'])), int(sets.get('dag(en)', r['days'])), ab)
            if isinstance(pot, (int, float)):
                sets['HTMS28'] = float(pot)
        items.append(dict(name=r['name'], pid=r['pid'], set=sets))
    return items


@ui.page('/import/update')
def update_page():
    apply_theme()
    user = require_login()
    if not user:
        return
    render_sidebar(user, '/import')
    ui.add_head_html(UPDATE_CSS)
    st = {'rows': [], 'extra': [], 'missing': [], 'file': ''}

    with ui.column().classes('w-full mx-auto p-2 md:p-4').style('max-width: 1400px;'):
        page_title('/import/update')
        hub_tabs(IMPORT_TABS, '/import/update')

        try:
            wls = [n for n in get_watchlists(user) if n != '__EMPTY__']
        except Exception:
            wls = []
        opts = [ROSTER] + [f'📋 {n}' for n in wls]
        t0 = get_user_pref(user, 'update_target', ROSTER)

        with tt_card('1️⃣ ' + tr('Players and file')):
            with ui.row().classes('w-full items-end gap-4'):
                target = ui.select(opts, value=t0 if t0 in opts else ROSTER, label=tr('Update these players')) \
                    .classes('w-72').mark('up-target')
                up = ui.upload(label=tr('Hattrick or HTP file (.csv, .xlsx, .hrf)'), auto_upload=True) \
                    .props('accept=".csv,.xlsx,.hrf"').classes('flex-1 min-w-[260px]').mark('up-upload')
            ui.label(tr('Only players already in the list are updated; new players are skipped (add them with 📥 Import '
                        'players). A Hattrick .csv brings no wage: read it from Hattid or the Hattrick Portal below. '
                        'An HTP export brings its wage (kronor to euro).')).classes('text-xs').style('color:var(--tt-sub,#9FB0C3);')
            info = ui.label('').classes('text-sm mt-1').mark('up-info')
            with ui.element('div').classes('tt-srcs mt-1').style('max-width: 420px;'):
                hattid_btn = tile_button('o_bolt', tr('Wages from Hattid'), tr('Opens Hattid, reads the wages'),
                                         on_click=lambda: read_wages('hattid')).mark('up-hattid')
                htp_btn = tile_button('o_public', tr('Wages from HTP'), tr('Opens the Hattrick Portal'),
                                      on_click=lambda: read_wages('htp')).mark('up-htp')

        with tt_card('2️⃣ ' + tr('Check and update')):
            ui.label(tr('Your skills stay as they are. Change a box yourself, or 🪄 Use the suggestion: the smallest change of '
                        'his main skill that gives the new TSI inside the form and stamina shown (a new wage pins it '
                        'exactly). "Form / stamina only": the new TSI comes from form and stamina alone.')) \
                .classes('text-xs').style('color:var(--tt-sub,#9FB0C3);')
            with ui.row().classes('w-full items-center gap-3 mt-1'):
                ui.button('🪄 ' + tr('Use all suggestions'), on_click=lambda: use_all(), color=None) \
                    .props('outline dense no-caps').mark('up-use-all')
                ui.button('🎯 ' + tr('Find form & stamina for all'), on_click=lambda: fit_all(), color=None) \
                    .props('outline dense no-caps').mark('up-fit-all')
                fs_sw = ui.switch(tr('Find the decimals by itself'), value=True).props('dense') \
                    .mark('up-fs')
                ui.space()
                save_btn = ui.button('💾 ' + tr('Update'), on_click=lambda: do_save(), color=None) \
                    .props('unelevated no-caps').classes('tt-goldbtn').mark('up-save')
            table = ui.html('', sanitize=False).classes('w-full mt-2').mark('up-table')

        def by_name(n):
            return next((r for r in st['rows'] if r['name'] == n), None)

        def render():
            for r in st['rows']:
                r['use_fs'] = bool(fs_sw.value)
            table.set_content(table_html(st['rows']))
            n_inc = sum(1 for r in st['rows'] if r['inc'])
            save_btn.set_text('💾 ' + tr('Update {} players').format(n_inc))
            if st['file']:
                parts = [tr('{} players to update').format(len(st['rows']))]
                if st['extra']:
                    parts.append(tr('{} in the file but not in the list (skipped)').format(len(st['extra'])))
                if st['missing']:
                    parts.append(tr('{} in the list but not in the file').format(len(st['missing'])))
                info.set_text(f"📄 {st['file']}: " + ' · '.join(parts))
            else:
                info.set_text('')
        def _fs_switch(e):
            for r in st['rows']:
                if e.value:
                    refit(r)
                else:
                    r['fs'] = {k: (r['fs'][k] if r.get('fs_src', {}).get(k) == 'manual' else fs_default(r)[k]) for k in ('form', 'stam')}
            render()
        fs_sw.on_value_change(_fs_switch)

        def list_names():
            roster = load_user_db(user)
            names = roster['Speler'].dropna().astype(str).tolist() if not roster.empty else []
            if target.value and target.value != ROSTER:
                members = set(get_watchlists(user).get(target.value[2:].strip(), []))
                names = [n for n in names if n in members]
            return roster, names

        def refit(r, force=False):
            """Form / stamina boxes: the found decimals (🎯 / by itself), unless you typed them."""
            fs = dict(r.get('fs') or fs_default(r))
            src = r.setdefault('fs_src', {})
            if force or fs_sw.value:
                got = fs_fit(r)
                if got:
                    for k in ('form', 'stam'):
                        if force or src.get(k) != 'manual':
                            fs[k], src[k] = got[k], 'auto'
            r['fs'] = fs
            return bool(fs_fit(r)) if force else True

        def fit_one(n):
            r = by_name(n)
            if r is None:
                return
            r['fs_src'] = {}
            if not refit(r, force=True):
                ui.notify(tr('{}: no form and stamina inside his levels give that TSI; check the skills.').format(n), type='warning')
            render()

        def fit_all():
            k = 0
            for r in st['rows']:
                r['fs_src'] = {}
                k += 1 if refit(r, force=True) else 0
            render()
            ui.notify(tr('Form and stamina found for {} of {} players.').format(k, len(st['rows'])), type='info')

        def load(file_rows, fname):
            roster, names = list_names()
            rows, extra, missing = match_rows(roster, names, file_rows)
            for r in rows:
                r['sugg'] = suggest(r)
                r['fs'], r['fs_src'] = fs_default(r), {}
                refit(r)
            st.update(rows=rows, extra=extra, missing=missing, file=fname)
            render()
            if not rows:
                ui.notify(tr('None of these players are in the list.'), type='warning')

        async def on_upload(e):
            try:
                content = await e.file.read()
                name = e.file.name.lower()
                htp = False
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
                    htp = bool(is_htp_export(raw))
                    if htp and df is not None and 'Loon' in df.columns:
                        df['Loon'] = pd.to_numeric(df['Loon'], errors='coerce') * 0.1     # kronor -> euro
            except Exception as ex:
                ui.notify(f"{tr('Could not read that file')}: {ex}", type='negative')
                return
            finally:
                up.reset()
            rows = rows_from_file_df(df)
            if not htp:
                # a Hattrick .csv (or .xlsx / .hrf) never brings the wage: other currency / no abroad bonus
                rows = [{k: v for k, v in r.items() if k != 'wage'} for r in rows]
            load(rows, e.file.name)
        up.on_upload(on_upload)

        def _target_changed(e):
            set_user_pref(user, 'update_target', e.value)
            st.update(rows=[], extra=[], missing=[], file='')
            render()
        target.on_value_change(_target_changed)

        async def read_wages(src):
            from page_import import hattid_fetch, portal_fetch
            todo = [r for r in st['rows'] if r['pid']]
            if not todo:
                ui.notify(tr('Upload a file first (players with a player ID).'), type='warning')
                return
            btn = hattid_btn if src == 'hattid' else htp_btn
            btn.props('loading')
            got = missed = 0
            try:
                for r in todo:
                    data, _why = await run.io_bound(hattid_fetch if src == 'hattid' else portal_fetch, r['pid'])
                    w = (data or {}).get('wage')
                    if w:
                        r['new']['wage'] = float(w)
                        if not r['new'].get('tsi') and (data or {}).get('tsi'):
                            r['new']['tsi'] = float(data['tsi'])
                        r['sugg'] = suggest(r)
                        got += 1
                    else:
                        missed += 1
            finally:
                btn.props(remove='loading')
            render()
            ui.notify(tr('{} wages read, {} not found.').format(got, missed), type='positive' if got else 'warning')

        def use_one(n):
            r = by_name(n)
            sg = (r or {}).get('sugg') or {}
            if sg.get('kind') == 'skill':
                r['sk'][sg['skill']] = float(sg['value'])
                refit(r)
            render()

        def use_all():
            k = 0
            for r in st['rows']:
                sg = r.get('sugg') or {}
                if sg.get('kind') == 'skill':
                    r['sk'][sg['skill']] = float(sg['value'])
                    refit(r)
                    k += 1
            render()
            ui.notify(tr('{} suggestions used.').format(k), type='info')

        def _edit(e):
            a = e.args or {}
            r = by_name(a.get('name'))
            if r is None or a.get('key') not in SKILLS:
                return
            try:
                r['sk'][a['key']] = round(max(0.0, min(25.0, float(a.get('value')))), 2)
            except (TypeError, ValueError):
                pass
            refit(r)                    # (found decimals follow the skills; typed ones stay)
            render()

        def _fs_edit(e):
            a = e.args or {}
            r = by_name(a.get('name'))
            if r is None or a.get('key') not in ('form', 'stam'):
                return
            try:
                v = round(max(1.0, min(8.0 if a['key'] == 'form' else 9.4, float(a.get('value')))), 2)
            except (TypeError, ValueError):
                render()
                return
            r.setdefault('fs', fs_default(r))[a['key']] = v
            r.setdefault('fs_src', {})[a['key']] = 'manual'
            render()

        def _inc(e):
            a = e.args or {}
            r = by_name(a.get('name'))
            if r is not None:
                r['inc'] = bool(a.get('on'))
            render()

        ui.on('tt_up_edit', _edit)
        ui.on('tt_up_inc', _inc)
        ui.on('tt_up_use', lambda e: use_one((e.args or {}).get('name')))
        ui.on('tt_up_fs', _fs_edit)
        ui.on('tt_up_fit', lambda e: fit_one((e.args or {}).get('name')))

        def do_save():
            items = build_updates(st['rows'])
            if not items:
                ui.notify(tr('Nothing to update.'), type='warning')
                return
            n = apply_player_updates(user, items)
            ui.notify(tr('{} players updated. Their old values are in their history.').format(n), type='positive')
            st.update(rows=[], extra=[], missing=[], file='')
            render()

        render()