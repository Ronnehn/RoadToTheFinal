import io
import csv
import pandas as pd
from nicegui import ui, app
try:   # Hattrick specialty icons
    import spec_icons as SI
except ImportError:
    SI = None
from shell import apply_theme, require_login, render_sidebar, ht_row, markup_block, copy_text, tt_card, page_title, opt_panel, ACCENT, tt3_tabs, form_stamina_color, \
    add_days_slot
from ht_engine import get_flag, forum_stamina
try:   # newer ht_engine.py only: position fit and position score from the contribution table
    from ht_engine import best_positions, position_score, order_fit, ORDER_LABELS, CONTRIBUTIONS
except ImportError:
    best_positions = None
try:
    from i18n import tr
except Exception:      # translations are optional here
    def tr(s):
        return s
from data_layer import (
    load_user_db, delete_player, delete_players, delete_my_roster, export_roster_to_excel, get_db_connection,
    get_watchlists, create_watchlist, add_to_watchlist, add_players_to_reference_db, get_reference_players_count,
    remove_from_watchlist, delete_watchlist, rename_watchlist, get_user_pref, set_user_pref, set_form_stamina,
)


def players_to_hattrick_markup(players_df, include_skills=True):
    """Selected players as a Hattrick markup table (optionally without the 7 skills,
    i.e. only the player data with form and stamina)."""
    def num(v, dec=0):
        try:
            f = float(v)
        except (TypeError, ValueError):
            return ''
        if pd.isna(f):
            return ''
        return f'{f:.{dec}f}'
    def level(v):
        # Form / stamina as Hattrick shows them (whole number); keep a sub-level if one is stored.
        s = num(v, 2)
        if not s:
            return ''
        f = float(s)
        return str(int(f)) if f == int(f) else f'{f:.1f}'

    def known(v):
        # 0 / empty HTMS: leave the cell empty rather than printing 0.
        s = num(v)
        return s if s and float(s) > 0 else ''

    skills = ['GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH'] if include_skills else []
    head = ['Player', 'Pos', 'Age', 'Spec', 'Form', 'Stamina', 'TSI', 'Wage', 'HTMS', 'HTMS28'] + skills
    lines = ['[table]', ht_row(head, header=True)]
    for _, p in players_df.iterrows():
        age = num(p.get('Leeftijd'))
        days = num(p.get('dag(en)'))
        if days and days != '0':
            age = f'{age} ({days}d)'
        spec = str(p.get('Specialiteit', '') or '')
        lines.append(ht_row([f"[b]{p.get('Speler', '')}[/b]", str(p.get('Positie', '') or ''), age,
                             '' if spec == 'None' else spec, level(p.get('Vorm')), level(forum_stamina(p.get('Conditie'))),
                             num(p.get('TSI')), num(p.get('Loon')),
                             known(p.get('HTMS')), known(p.get('HTMS28'))] + [num(p.get(sk), 2) for sk in skills]))
    lines.append('[/table]')
    return '\n'.join(lines)


def players_to_csv(players_df):
    """Convert selected players to CSV string."""
    output = io.StringIO()
    export_cols = [c for c in ['Speler','Nationality','Positie','Leeftijd','dag(en)',
                                'Specialiteit','Vorm','Conditie','TSI','Loon',
                                'HTMS','HTMS28','GK','DE','PM','WI','Pas','SC','SH']
                   if c in players_df.columns]
    players_df[export_cols].to_csv(output, index=False)
    return output.getvalue()


# English headers that the Import page reads back (so an exported file can be imported again)
XLSX_HEADERS = {'Speler': 'Name', 'Positie': 'Position', 'Leeftijd': 'Age', 'dag(en)': 'Days',
                'Specialiteit': 'Specialty', 'Vorm': 'Form', 'Conditie': 'Stamina', 'Loon': 'Wage'}


def players_to_xlsx(players_df):
    """Selected players as an Excel file (.xlsx, opens in Excel, LibreOffice, Google Sheets and Numbers):
    the same columns as the CSV, English headers, bold header row that stays on top, sensible widths."""
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    cols = [c for c in ['PlayerID', 'Speler', 'Nationality', 'Positie', 'Leeftijd', 'dag(en)', 'Specialiteit', 'Vorm', 'Conditie',
                        'TSI', 'Loon', 'HTMS', 'HTMS28', 'GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH']
            if c in players_df.columns]
    out = players_df[cols].rename(columns=XLSX_HEADERS).reset_index(drop=True)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as writer:
        out.to_excel(writer, index=False, sheet_name='Players')
        ws = writer.sheets['Players']
        for cell in ws[1]:
            cell.font = Font(bold=True, color='FFFFFF')
            cell.fill = PatternFill('solid', fgColor='2E5A88')
        ws.freeze_panes = 'B2'
        for i, col in enumerate(out.columns, 1):
            vals = [str(col)] + ['' if v is None else str(v) for v in out[col].tolist()]
            ws.column_dimensions[get_column_letter(i)].width = min(max(len(v) for v in vals) + 2, 32)
            if col in ('TSI', 'Wage'):
                for c in ws[get_column_letter(i)][1:]:
                    c.number_format = '#,##0'
            elif col in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH', 'Form', 'Stamina'):
                for c in ws[get_column_letter(i)][1:]:
                    c.number_format = '0.00'
    return buf.getvalue()


# ── Position chips ("Best" column) ───────────────────────────────────────────────────────────────────────────────────
# Short names and a colour per line, like SquadTrick's chips: one look and you see where he fits best.
SHORT_ORDER = {'K': 'GK', 'NCD': 'CD', 'OCD': 'CD-O', 'CDTW': 'CD-TW', 'NWB': 'WB', 'DWB': 'WB-D', 'OWB': 'WB-O',
               'WBTM': 'WB-TM', 'NW': 'W', 'DW': 'W-D', 'OW': 'W-O', 'WTM': 'W-TM', 'NIM': 'IM', 'DIM': 'IM-D',
               'OIM': 'IM-O', 'IMTW': 'IM-TW', 'NFW': 'FW', 'TDFW': 'FW-D', 'FTW': 'FW-TW', 'PNF': 'FW-P'}
LINE_COLOR = {'K': '#5B3E8F', 'CD': '#2A5A96', 'WB': '#1F6B78', 'IM': '#2A7049', 'W': '#80520F', 'FW': '#8A3030'}


def chip_color(order):
    short = SHORT_ORDER.get(order, order)
    return LINE_COLOR.get('K' if order == 'K' else short.split('-')[0], '#475569')


def position_ranking(row):
    """[(order, score)] best first: every position's score (contribution-weighted skills + experience, the same as
    the Lineup Simulator and the position ranking). Powerful forward only for Powerful players."""
    if best_positions is None:
        return []
    sk = {}
    for k in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC'):
        try:
            v = float(row.get(k) or 1.0)
        except (TypeError, ValueError):
            v = 1.0
        sk[k] = 1.0 if v != v else v
    xp = row.get('Ervaring')
    try:
        xp = float(xp) if xp is not None and float(xp) == float(xp) else None
    except (TypeError, ValueError):
        xp = None
    powerful = str(row.get('Specialiteit') or '').strip().lower() in ('powerful', 'krachtig')
    out = [(o, position_score(sk, o, xp)) for o in CONTRIBUTIONS if o != 'PNF' or powerful]
    return sorted(out, key=lambda t: -t[1])


# ── Skill colours (Nov 2026, the user's pick "A dark"): six steps from low to exceptional; each player's 3 highest
# skills in full colour, his other skills in a paler box of their own colour. One style string per cell, worked out
# here, so the browser only draws it (no extra elements per cell: 300 players x 7 skills stays fast).
SKILL_STEPS = (6.0, 9.0, 13.0, 16.0, 18.0)          # below 6 low · 6-8 weak · 9-12 OK · 13-15 better · 16-17 good · 18+
SKILL_COLORS = (('#444441', '#D3D1C7', '#5F5E5A'),   # (background, text, border) per step, for the dark theme
                ('#4A3B20', '#E8D9B5', '#6B5426'),
                ('#712B13', '#F5C4B3', '#993C1D'),
                ('#633806', '#FAC775', '#854F0B'),
                ('#27500A', '#C0DD97', '#3B6D11'),
                ('#72243E', '#F4C0D1', '#993556'))
SKILL_STEP_LABELS = ('below 6', '6–8', '9–12', '13–15', '16–17', '18+')
COLOR_SKILLS = ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH')
SKILL_CSS = ('.tt-sk{display:inline-block;min-width:46px;padding:4px 2px;border-radius:6px;border:1px solid transparent;'
             'font-weight:600;font-size:13px;text-align:center;color:var(--tt-tx2,#FAFAFA);font-variant-numeric:tabular-nums}'
             '.tt-fs{display:inline-block;min-width:30px;padding:3px 0;border-radius:6px;font-weight:700;color:#FFFFFF;text-align:center}'
             '.tt-roster-t th.tt-th-tsi{color:var(--tt-tsi,#67C7E8) !important;background:var(--tt-thtsi,#14222B) !important}'
             '.tt-roster-t th.tt-th-wage{color:var(--tt-wage,#B9A7F5) !important;background:var(--tt-thwage,#1B1A2B) !important}'
             '.tt-roster-t td.tt-td-tsi{color:var(--tt-tsi,#67C7E8);font-weight:700}.tt-roster-t td.tt-td-wage{color:var(--tt-wage,#B9A7F5);font-weight:700}'
             '.tt-roster-t thead th{background:var(--tt-card,#151A23);color:var(--tt-sub,#9FB0C3);font-size:11px;text-transform:uppercase;letter-spacing:.05em}'
             '.tt-roster-t tbody td{border-top:1px solid var(--tt-line,#1F2733)}'
             '.tt-roster-t .q-table__container,.tt-roster-t{background:var(--tt-inner,#121721)}'
             'body .q-btn.tt-pgarrow{width:40px;height:38px;min-height:38px;border-radius:8px;background:var(--tt-card,#151A23) !important;'
             'box-shadow:inset 0 0 0 1px var(--tt-line3,#3A3F52) !important;color:var(--tt-tx,#E6EDF5) !important}'
             'body .q-btn.tt-pgarrow:hover{box-shadow:inset 0 0 0 1px #6AA3D6 !important}body .q-btn.tt-pgarrow .q-icon{font-size:24px}'
             '.tt-rpager .q-btn{min-width:52px;min-height:36px;border-radius:0;color:var(--tt-tx,#E6EDF5)}'
             '.tt-rpager .q-btn.tt-on{background:#F6C510 !important;color:var(--tt-bg,#0E1117) !important;font-weight:700}')


def skill_fill(v):
    """The Estimator's skill colour: blue, darker for a higher level."""
    try:
        v = float(v or 0)
    except (TypeError, ValueError):
        v = 0.0
    a = max(0.06, min(0.85, v / 20 * 0.85))
    return f'rgba(106,163,214,{a:.2f})'


def skill_step(v):
    """0 (low) .. 5 (exceptional) for a skill value; None when unknown."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if v != v:
        return None
    return sum(1 for t in SKILL_STEPS if v >= t)


def skill_styles(row):
    """{skill: css} for one player, in the Estimator's colours: one blue, darker for a higher level."""
    out = {}
    for k in COLOR_SKILLS:
        try:
            v = float(row.get(k))
        except (TypeError, ValueError):
            continue
        if v == v:
            out[k] = f'background:{skill_fill(v)}'
    return out


def skill_legend_html():
    return ('<div style="display:flex;gap:8px 20px;flex-wrap:wrap;align-items:center;font-size:12px;color:var(--tt-sub,#9FB0C3)">'
            '<span><span style="display:inline-block;width:22px;height:14px;border-radius:3px;vertical-align:-2px;margin-right:4px;background:rgba(106,163,214,.12)"></span>'
            '<span style="display:inline-block;width:22px;height:14px;border-radius:3px;vertical-align:-2px;margin-right:4px;background:rgba(106,163,214,.45)"></span>'
            '<span style="display:inline-block;width:22px;height:14px;border-radius:3px;vertical-align:-2px;margin-right:6px;background:rgba(106,163,214,.8)"></span>'
            + tr('skill level, low to high') + '</span>'
            '<span><span style="color:var(--tt-tsi,#67C7E8);font-weight:700">TSI</span> · <span style="color:var(--tt-wage,#B9A7F5);font-weight:700">'
            + tr('Wage') + '</span></span></div>')


def filed_order(pos):
    """The order his listed position plays by default (NWB -> NWB, SHWB -> NWB, PDIM -> DIM)."""
    try:
        from ht_engine import POSITION_ORDERS, normalize_position
        return (POSITION_ORDERS.get(normalize_position(str(pos or ''))) or [None])[0]
    except Exception:
        return None


@ui.page('/roster')
def roster_page():
    apply_theme()
    user = require_login()
    if not user:
        return
    df_all = load_user_db(user)
    render_sidebar(user, '/roster')

    with ui.column().classes('w-full max-w-6xl mx-auto p-4'):

        page_title('/roster')

        if df_all.empty:
            ui.label('No players in your roster yet. Add a player or import a CSV/HRF from the sidebar.').classes('text-gray-400')
            return

        # ── Country filter (remembered per user) ─────────────────────────────
        nat_col = df_all['Nationality'].fillna('Unknown').astype(str).str.strip().replace('', 'Unknown') \
            if 'Nationality' in df_all.columns else pd.Series(['Unknown'] * len(df_all), index=df_all.index)
        counts = nat_col.value_counts()
        ALL = 'All countries'
        options = {ALL: f'🌍 All countries ({len(df_all)})'}
        options.update({c: f'{get_flag(c)} {c} ({n})' for c, n in counts.sort_index().items()})
        # Watchlists in the same filter (key 'wl::<name>')
        _wl_hooks = {}      # (the watchlist card, built further down, puts its refresh here for the roster table)
        try:
            _wls = {n: set(m) for n, m in (get_watchlists(user) or {}).items() if n != '__EMPTY__'}
        except Exception:
            _wls = {}
        for _n, _m in sorted(_wls.items()):
            options[f'wl::{_n}'] = f"📋 {_n} ({int(df_all['Speler'].isin(_m).sum())})"
        saved = get_user_pref(user, 'roster_country', ALL)   # saved in the database (follows you to every device)
        def _abroad_series(df):
            if 'Foreign' not in df.columns:
                return pd.Series([False] * len(df), index=df.index)
            return pd.to_numeric(df['Foreign'], errors='coerce').fillna(0).astype(int) == 1

        rparts, rtab = {}, {'on': 'players'}

        def show_rtab(key):
            rtab['on'] = key
            for k, col in rparts.items():
                col.set_visibility(k == key)
        _n_wl = len([n for n in _wls])
        tt3_tabs([('players', '👥 ' + tr('Players') + f' · {len(df_all)}', 'tab-roster-players'),
                  ('watch', '📋 ' + tr('Watchlists') + f' · {_n_wl}', 'tab-roster-watch'),
                  ('comp', '✅ ' + tr('Completeness'), 'tab-roster-comp'),
                  ('rank', '🏅 ' + tr('Position ranking'), 'tab-roster-rank')], show_rtab, aria='Roster sections')
        with ui.row().classes('w-full items-center gap-4 mb-4 tt-pbar'):
            country_sel = ui.select(options, value=saved if saved in options else ALL,
                                    label='Country / Watchlist').classes('w-72')
            abroad_cb = ui.switch(f'✈️ Abroad only ({int(_abroad_series(df_all).sum())})',
                                    value=bool(get_user_pref(user, 'roster_abroad', False)))

        body_area = ui.column().classes('w-full')

        def render_body():
            body_area.clear()
            country = country_sel.value or ALL
            if country == ALL:
                mask = pd.Series([True] * len(df_all), index=df_all.index)
            elif str(country).startswith('wl::'):
                mask = df_all['Speler'].isin(_wls.get(country[4:], set()))
            else:
                mask = nat_col == country
            if abroad_cb.value:   # players trained outside their own country
                mask &= _abroad_series(df_all)
            df_raw = df_all[mask].reset_index(drop=True)
            with body_area:
                _body(df_raw)

        def on_country(e):
            set_user_pref(user, 'roster_country', e.value)
            render_body()
        country_sel.on_value_change(on_country)

        def on_abroad(e):
            set_user_pref(user, 'roster_abroad', bool(e.value))
            render_body()
        abroad_cb.on_value_change(on_abroad)

        def _body(df_raw):
            if df_raw.empty:
                ui.label('No players for this filter.').classes('text-gray-400')
                return
            OVERVIEW_FIELDS = [('Positie', 'Position'), ('TSI', 'TSI'), ('Loon', 'Wage'), ('HTMS', 'HTMS'), ('HTMS28', 'HTMS28')]

            def is_missing(v):
                if pd.isna(v) or str(v).strip() in ('', 'nan', 'NaN', 'None'):
                    return True
                try:
                    return float(v) <= 0
                except (TypeError, ValueError):
                    return False

            # Watchlists first (filled further down, once the roster table exists).
            wl_slot = ui.column().classes('w-full gap-0')

            with ui.column().classes('w-full gap-0') as _p_comp:
                # ── Completeness card ──────────────────────────────────────────────────
                with tt_card('🟧 Player Data Completeness'):
                    tot = len(df_raw)
                    with ui.grid(columns=len(OVERVIEW_FIELDS)).classes('w-full gap-3 tt-tiles'):
                        for field, label in OVERVIEW_FIELDS:
                            n_missing = df_raw[field].apply(is_missing).sum() if field in df_raw.columns else tot
                            color = 'text-green-400' if n_missing == 0 else 'text-red-400'
                            with ui.column().classes('gap-0 tt-tile'):
                                ui.label(f'{tot - n_missing}/{tot} set').classes(f'tt-tilev {color}')
                                ui.label(label).classes('text-sm text-gray-400')

            with ui.column().classes('w-full gap-0') as _p_players:
                # ── Remove player + Export actions ────────────────────────────────────
                with ui.card().classes('w-full p-4 mb-4'):
                  with ui.grid(columns=3).classes('w-full gap-3 grid-cols-1 lg:grid-cols-3'):
                    with opt_panel('🗑️', 'Remove player'):
                        player_names = df_raw['Speler'].dropna().tolist()
                        def plabel(n):
                            rows = df_raw[df_raw['Speler']==n]
                            if rows.empty: return n
                            pos = str(rows.iloc[0].get('Positie','') or '')
                            age = str(int(rows.iloc[0].get('Leeftijd',0)) if rows.iloc[0].get('Leeftijd') else '')
                            return f"{n} ({pos}, {age})" if pos else n
                        player_labels = {plabel(n): n for n in player_names}
                        del_select = ui.select(list(player_labels.keys()),
                                               value=(list(player_labels.keys())[0] if player_labels else None)
                                               ).classes('w-full').props('dense outlined')
                        _del_row = ui.row().classes('w-full items-center justify-between no-wrap')
                        with _del_row:
                            confirm_del_cb = ui.checkbox('Confirm').props('dense')

                        def do_delete_player():
                            if not del_select.value:
                                ui.notify('⚠️ Select a player first.', type='warning'); return
                            if not confirm_del_cb.value:
                                ui.notify('⚠️ Check Confirm first.', type='warning'); return
                            real_name = player_labels.get(del_select.value, del_select.value)
                            ok, msg = delete_player(user, real_name)
                            ui.notify(msg, type='positive' if ok else 'negative')
                            if ok:
                                ui.navigate.to('/roster')

                        with _del_row:
                            ui.button('🗑️ Remove', on_click=do_delete_player).props('outline dense no-caps color=negative')

                    with opt_panel('📤', 'Export selected'):
                        sel_count_label = ui.label('0 selected').classes('text-xs text-gray-400')

                        def export_hattrick(include_skills=True):
                            sel_df = get_selected_df()
                            if sel_df is None: return
                            markup = players_to_hattrick_markup(sel_df, include_skills=include_skills)
                            what = 'Hattrick markup' + ('' if include_skills else ' (form & stamina, no skills)')
                            copy_text(markup, f'{what} for {len(sel_df)} player(s)')
                            export_area.clear()
                            with export_area:
                                markup_block(markup, f'{what} for {len(sel_df)} player(s)',
                                             f'📋 {what} — {len(sel_df)} player(s), already copied')

                        def export_csv():
                            sel_df = get_selected_df()
                            if sel_df is None: return
                            csv_str = players_to_csv(sel_df)
                            ui.download(csv_str.encode('utf-8-sig'), filename='roster_export.csv', media_type='text/csv')
                            export_area.clear()
                            with export_area:
                                markup_block(csv_str, f'CSV for {len(sel_df)} player(s)',
                                             f'📄 CSV — {len(sel_df)} player(s), downloaded as roster_export.csv')

                        def export_xlsx():
                            sel_df = get_selected_df()
                            if sel_df is None: return
                            ui.download(players_to_xlsx(sel_df), filename='roster_export.xlsx',
                                        media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
                            ui.notify(f'📊 Excel file with {len(sel_df)} player(s) downloaded (roster_export.xlsx)', type='positive')

                        _exp_row = ui.row().classes('w-full gap-2 flex-wrap')
                        with _exp_row:
                            ui.button('📋 HT Markup', on_click=lambda: export_hattrick(True)).props('outline dense no-caps').classes('text-xs')
                            ui.button('📋 Markup (no skills)', on_click=lambda: export_hattrick(False)).props('outline dense no-caps').classes('text-xs')
                            ui.button('📄 CSV', on_click=export_csv).props('outline dense no-caps').classes('text-xs')
                            ui.button('📊 Excel (.xlsx)', on_click=export_xlsx).props('outline dense no-caps').classes('text-xs')

                        def reset_htms():
                            # For HTMS values the app estimated (e.g. older imports without HTMS):
                            # 0 = unknown, so the Auto-Solver ticks "HTMS Unknown" by itself.
                            sel_df = get_selected_df()
                            if sel_df is None: return
                            conn = get_db_connection()
                            cur = conn.cursor()
                            for name in sel_df['Speler']:
                                cur.execute('UPDATE skills_data SET HTMS=0, HTMS28=0 WHERE LOWER(username)=LOWER(?) AND Speler=?;',
                                            (user, name))
                            conn.commit()
                            conn.close()
                            load_user_db.clear()
                            ui.notify(f'❓ HTMS set to unknown for {len(sel_df)} player(s).', type='positive')
                            ui.navigate.to('/roster')

                        with _exp_row:
                            ui.button('❓ Reset HTMS', on_click=reset_htms).props('outline dense no-caps').classes('text-xs')

                    with opt_panel('📊', 'Shown players'):

                        # Full roster export (independent of the selection above)
                        def export_full_roster():
                            if df_raw.empty:
                                ui.notify('No players to export.', type='warning')
                                return
                            buf = export_roster_to_excel(df_raw)
                            ui.download(buf.getvalue(), f'{user}_roster.xlsx')

                        ui.label('All players in the list below').classes('text-xs text-gray-400')
                        ui.button('📊 Excel (.xlsx)', on_click=export_full_roster).props('outline dense no-caps').classes('text-xs')
                  export_area = ui.column().classes('w-full')

                # ── Full roster with selection ─────────────────────────────────────────
                with ui.card().classes('w-full p-4'):
                    with ui.row().classes('w-full justify-between items-center mb-3'):
                        n_abroad = int(_abroad_series(df_raw).sum())
                        ui.label(f"📋 Roster (All Skills) — {len(df_raw)} player{'s' if len(df_raw) != 1 else ''}"
                                 + (f' · ✈️ {n_abroad} abroad' if n_abroad else '')).classes('text-md font-semibold')
                        show_dec = bool(get_user_pref(user, 'roster_decimals', True))

                        def _toggle_dec(e):
                            set_user_pref(user, 'roster_decimals', bool(e.value))
                            render_body()
                        show_col = bool(get_user_pref(user, 'roster_colors', True))

                        def _toggle_col(e):
                            set_user_pref(user, 'roster_colors', bool(e.value))
                            render_body()
                        with ui.row().classes('items-center gap-4'):
                            ui.switch('🎨 ' + tr('Colours'), value=show_col, on_change=_toggle_col).props('dense')
                            ui.switch('# Decimals', value=show_dec, on_change=_toggle_dec).props('dense')
                    ui.add_css(SKILL_CSS)
                    if show_col:
                        ui.html(skill_legend_html()).classes('mb-2')
                    _rsize = get_user_pref(user, 'roster_rows', 25)
                    _rsize = _rsize if _rsize in (25, 50, 100, 0) else 25
                    with ui.row().classes('w-full items-end gap-4 mb-2'):
                        with ui.column().classes('gap-1'):
                            ui.label(tr('Rows per page')).classes('text-xs').style('color:var(--tt-sub,#9FB0C3);')
                            with ui.row().classes('gap-0 tt-rpager').style('border:1px solid var(--tt-line3,#3A3F52);border-radius:8px;overflow:hidden;'):
                                r_size_btns = {z: ui.button(tr('All') if z == 0 else str(z), color=None,
                                                            on_click=lambda z=z: set_rsize(z)).props('flat dense no-caps')
                                               .mark(f'roster-size-{z or "all"}') for z in (25, 50, 100, 0)}
                        with ui.row().classes('items-center gap-2 ml-auto'):
                            ui.button(icon='chevron_left', color=None, on_click=lambda: go_rpage(-1)) \
                                .props('flat dense aria-label="Previous page"').classes('tt-pgarrow').mark('roster-prev')
                            r_pager = ui.label('').classes('text-sm').style('color:var(--tt-tx,#E6EDF5);font-variant-numeric:tabular-nums;') \
                                .mark('roster-pager')
                            ui.button(icon='chevron_right', color=None, on_click=lambda: go_rpage(1)) \
                                .props('flat dense aria-label="Next page"').classes('tt-pgarrow').mark('roster-next')

                    selected_names = set()

                    df_raw = df_raw.copy()
                    df_raw['Abroad'] = _abroad_series(df_raw).map({True: '✈️', False: ''})
                    rankings = {}
                    if best_positions is not None:
                        _b = []
                        for _, r in df_raw.iterrows():
                            rk = position_ranking(r)
                            rankings[r['Speler']] = rk
                            o, sc = rk[0] if rk else ('', None)
                            _b.append((round(sc, 2) if sc is not None else None, SHORT_ORDER.get(o, o), chip_color(o),
                                       ORDER_LABELS.get(o, o)))
                        df_raw['Best position'] = [b[0] for b in _b]
                        df_raw['_best'], df_raw['_bestc'], df_raw['_bestl'] = ([b[i] for b in _b] for i in (1, 2, 3))
                    # C-HTMS: HTMS with his main skill's decimal (sharper than whole levels for comparing players)
                    try:
                        from ht_engine import calculate_c_htms
                        df_raw['C-HTMS'] = [calculate_c_htms(*[r.get(k) for k in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH')])
                                            if any(pd.notna(r.get(k)) for k in ('DE', 'PM', 'SC')) else None
                                            for _, r in df_raw.iterrows()]
                    except Exception:
                        pass
                    # the Estimator's order: name, form / stamina, the skills, TSI and wage first; the rest after
                    disp_cols = [c for c in ['Speler', 'Positie', 'Leeftijd', 'Vorm', 'Conditie', 'GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH',
                                              'TSI', 'Loon', 'HTMS', 'C-HTMS', 'HTMS28', 'Best position', 'dag(en)', 'Specialiteit',
                                              'PlayerID', 'Nationality', 'Abroad']
                                 if c in df_raw.columns]
                    table_df = df_raw[disp_cols + [c for c in ('_best', '_bestc', '_bestl') if c in df_raw.columns]].copy()
                    # Decimals on (default): skills as 17.89; off: the whole levels Hattrick shows (17)
                    for c in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH'):
                        if c in table_df.columns:
                            v = pd.to_numeric(table_df[c], errors='coerce')
                            table_df[c] = v.round(2) if show_dec else v.apply(lambda x: x if x != x else int(x))
                    if show_col:
                        for k in COLOR_SKILLS:
                            if k in table_df.columns:
                                table_df['_sty_' + k] = ''
                        for i, (_, r) in enumerate(df_raw.iterrows()):
                            for k, css in skill_styles(r).items():
                                if '_sty_' + k in table_df.columns:
                                    table_df.at[table_df.index[i], '_sty_' + k] = css
                    rows = table_df.to_dict('records')

                    with ui.element('div').classes('w-full overflow-x-auto'):
                            roster_table = ui.table(
                        columns=[{'name': c, 'label': {'PlayerID': 'Player ID', 'Best position': 'Best', 'Loon': 'Wage',
                                                       'Vorm': 'Form', 'Conditie': 'Sta', 'Speler': 'Player', 'Positie': 'Pos',
                                                       'Leeftijd': 'Age', 'dag(en)': 'Days', 'Pas': 'PA', 'SH': 'SP'}.get(c, c),
                                  'field': c, 'sortable': True,
                                  'align': 'left' if c in ('Speler', 'Nationality', 'Specialiteit') else 'right' if c in ('TSI', 'Loon') else 'center',
                                  **({'headerClasses': 'tt-th-tsi', 'classes': 'tt-td-tsi'} if c == 'TSI' else
                                     {'headerClasses': 'tt-th-wage', 'classes': 'tt-td-wage'} if c == 'Loon' else {})}
                                 for c in disp_cols],
                        rows=rows,
                        row_key='Speler',
                        selection='multiple',
                        pagination={'rowsPerPage': _rsize, 'page': 1},
                    ).classes('w-full tt-roster-t').props('dense flat hide-bottom').mark('roster-table')

                    def _r_pages():
                        z = roster_table.pagination.get('rowsPerPage') or 0
                        return max(1, -(-len(rows) // z)) if z else 1

                    def paint_rpager(*_):
                        pg = roster_table.pagination
                        z, page = pg.get('rowsPerPage') or 0, pg.get('page') or 1
                        first = (page - 1) * z + 1 if z else 1
                        last = min(page * z, len(rows)) if z else len(rows)
                        r_pager.set_text(tr('Page {} of {} · {}–{} of {} players').format(page, _r_pages(), first if rows else 0, last, len(rows)))
                        for zz, b in r_size_btns.items():
                            b.classes(add='tt-on') if zz == z else b.classes(remove='tt-on')

                    def set_rsize(z):
                        set_user_pref(user, 'roster_rows', z)
                        roster_table.pagination = {**roster_table.pagination, 'rowsPerPage': z, 'page': 1}
                        paint_rpager()

                    def go_rpage(d):
                        pg = roster_table.pagination
                        roster_table.pagination = {**pg, 'page': max(1, min(_r_pages(), (pg.get('page') or 1) + d))}
                        paint_rpager()
                    roster_table.on_pagination_change(paint_rpager)
                    paint_rpager()
                    for _fk, _pre in (('TSI', ''), ('Loon', '€')):
                        if _fk in disp_cols:
                            roster_table.add_slot(f'body-cell-{_fk}', '<q-td :props="props" class="text-right">'
                                '<span v-if="props.value !== null && props.value !== undefined && props.value !== \'\' && !isNaN(Number(props.value))">'
                                + _pre + '{{ Math.round(Number(props.value)).toLocaleString(\'en-US\') }}</span></q-td>')
                    for _fk in ('Vorm', 'Conditie'):
                        if _fk in disp_cols:
                            roster_table.add_slot(f'body-cell-{_fk}', '<q-td :props="props" class="text-center">'
                                '<span v-if="props.value !== null && props.value !== undefined && props.value !== \'\'" class="tt-fs" '
                                ':style="{background: (v => v <= 1 ? \'#B23B3B\' : v == 2 ? \'#8B5A2B\' : v <= 4 ? \'#D9822B\' : '
                                'v <= 6 ? \'#C9A227\' : \'#4E8A5B\')(Math.floor(Number(props.value)))}">'
                                '{{ Number(props.value).toFixed(1) }}</span></q-td>')
                    if SI is not None:
                        SI.table_specs(roster_table)
                    if show_col:
                        for k in COLOR_SKILLS:
                            if k in disp_cols:
                                roster_table.add_slot(f'body-cell-{k}', '<q-td :props="props" class="text-center">'
                                                      f'<span v-if="props.value !== null && props.value !== undefined" '
                                                      f'class="tt-sk" :style="props.row._sty_{k}">{{{{ props.value }}}}</span></q-td>')
                    # Player ID: opens him on Hattrick and on the Portal (HTP), as on the Import page
                    if 'dag(en)' in disp_cols:
                        add_days_slot(roster_table)
                    roster_table.add_slot('body-cell-PlayerID', '''
                        <q-td :props="props">
                            <span v-if="Number(props.row.PlayerID) > 0" style="white-space:nowrap">
                                <a :href="'https://www.hattrick.org/Club/Players/Player.aspx?playerId=' + Number(props.row.PlayerID)"
                                   target="_blank" rel="noopener" style="color:#60A5FA" @click.stop>{{ Number(props.row.PlayerID) }}</a>
                                <a :href="'https://hattrickportal.online/Tracker/Player.aspx?playerID=' + Number(props.row.PlayerID)"
                                   target="_blank" rel="noopener" style="color:var(--tt-sub,#9FB0C3);font-size:11px;margin-left:6px" @click.stop>HTP</a>
                            </span>
                            <span v-else style="color:#FBBF24">⚠️ ''' + tr('no ID') + '''</span>
                        </q-td>''')
                    if rankings:
                        roster_table.add_slot('body-cell-Best position', '''<q-td :props="props" class="text-center">
                            <q-btn v-if="props.row._best" dense unelevated no-caps size="sm" :label="props.row._best"
                              :style="'background:' + props.row._bestc + ';color:#fff;min-width:58px;font-weight:700;letter-spacing:.03em'"
                              :aria-label="'Best position: ' + props.row._bestl + '. Show every position'"
                              @click.stop="$parent.$emit('pos_rank', props.row.Speler)" />
                          </q-td>''')

                        def open_rank(e):
                            name = e.args if isinstance(e.args, str) else (e.args or [None])[0]
                            rk = rankings.get(name) or []
                            if not rk:
                                return
                            row = df_raw[df_raw['Speler'] == name].iloc[0]
                            mine = filed_order(row.get('Positie'))
                            with ui.dialog() as dlg, ui.card().classes('p-0 gap-0').style(
                                    'width: 360px; max-width: 94vw; background: #141C26; border: 1px solid #34465C;'):
                                with ui.row().classes('w-full items-start justify-between no-wrap px-4 pt-3 pb-2'):
                                    with ui.column().classes('gap-0'):
                                        ui.label(tr('Contributions to positions')).classes('text-xs font-semibold uppercase') \
                                            .style('letter-spacing: .08em; color: #9AABBE;')
                                        ui.label(name).classes('text-base font-bold')
                                    ui.button(icon='close', on_click=dlg.close).props('flat round dense').props('aria-label=Close')
                                with ui.column().classes('w-full gap-0 px-2 pb-2').style('max-height: 470px; overflow-y: auto;'):
                                    for j, (o, sc) in enumerate(rk):
                                        st = ('background: #1F4A33; box-shadow: inset 0 0 0 1px #3A8A5E;' if j == 0 else '')
                                        with ui.row().classes('w-full items-center no-wrap gap-3 px-2 py-1 rounded') \
                                                .style(st + 'border-radius: 8px;'):
                                            ui.label(SHORT_ORDER.get(o, o)).classes('text-xs font-bold text-center') \
                                                .style(f'background: {chip_color(o)}; color: #fff; border-radius: 6px; '
                                                       'min-width: 52px; padding: 2px 4px;')
                                            ui.label(ORDER_LABELS.get(o, o)).classes('grow text-sm')
                                            if o == mine:
                                                ui.label(tr('filed here')).classes('text-xs font-semibold') \
                                                    .style('color: #F0B44C; border: 1px solid #6B5220; border-radius: 6px; padding: 0 6px;')
                                            ui.label(f'{sc:.2f}' if show_dec else f'{sc:.1f}').classes('text-sm font-semibold') \
                                                .style('min-width: 44px; text-align: right;')
                                ui.label(tr('Skills weighted by what each position uses, plus experience. The same weights '
                                            'the Lineup Simulator uses.')).classes('text-xs px-4 py-3') \
                                    .style('color: #9AABBE; border-top: 1px solid #273445;')
                            dlg.open()
                        roster_table.on('pos_rank', open_rank)

                    def on_selection(e):
                        selected_names.clear()
                        for row in roster_table.selected:
                            selected_names.add(row['Speler'])
                        sel_count_label.set_text(f'{len(selected_names)} selected')

                    roster_table.on('selection', on_selection)

                    with ui.row().classes('gap-2 mt-2 w-full items-center flex-wrap'):
                        def select_all():
                            roster_table.selected = rows[:]
                            selected_names.clear()
                            selected_names.update(r['Speler'] for r in rows)
                            sel_count_label.set_text(f'{len(selected_names)} selected')

                        def select_none():
                            roster_table.selected = []
                            selected_names.clear()
                            sel_count_label.set_text('0 selected')

                        ui.button('Select All', on_click=select_all).props('outline sm')
                        ui.button('Select None', on_click=select_none).props('outline sm')

                        # Remove players from your OWN roster (the Reference database is not touched)
                        def open_remove_selected():
                            names = sorted(selected_names)
                            if not names:
                                ui.notify(tr('Select the players to remove first (tick them in the table).'), type='warning')
                                return
                            with ui.dialog() as dlg, ui.card().classes('p-4').style('max-width: 480px;'):
                                ui.label(tr('Remove {} player(s) from your roster?').format(len(names))).classes('text-base font-bold')
                                ui.label(', '.join(names[:12]) + (' …' if len(names) > 12 else '')).classes('text-sm text-gray-300')
                                ui.label(tr('Only from your own roster: the Reference database keeps them. This can\'t be undone.')) \
                                    .classes('text-xs text-gray-400')
                                with ui.row().classes('w-full justify-end gap-2 mt-2'):
                                    ui.button(tr('Cancel'), on_click=dlg.close).props('flat no-caps')

                                    def _ok():
                                        n = delete_players(user, names)
                                        dlg.close()
                                        ui.notify(tr('🗑️ {} player(s) removed from your roster.').format(n), type='positive')
                                        ui.navigate.to('/roster')
                                    ui.button(tr('Remove'), on_click=_ok).props('unelevated no-caps color=negative')
                            dlg.open()

                        def open_delete_roster():
                            with ui.dialog() as dlg, ui.card().classes('p-4').style('max-width: 480px;'):
                                ui.label(tr('Delete your whole roster?')).classes('text-base font-bold')
                                ui.label(tr('All {} players in your roster are removed. The Reference database, your watchlists '
                                            'and saved lineups stay. This can\'t be undone.').format(len(rows))).classes('text-sm')
                                word = ui.input(tr('Type DELETE to confirm')).props('dense outlined').classes('w-full')
                                with ui.row().classes('w-full justify-end gap-2 mt-2'):
                                    ui.button(tr('Cancel'), on_click=dlg.close).props('flat no-caps')

                                    def _ok():
                                        if (word.value or '').strip().upper() not in ('DELETE', 'VERWIJDER'):
                                            ui.notify(tr('Type DELETE to confirm'), type='warning')
                                            return
                                        n = delete_my_roster(user)
                                        dlg.close()
                                        ui.notify(tr('🗑️ Your roster is empty ({} players removed).').format(n), type='positive')
                                        ui.navigate.to('/roster')
                                    ui.button(tr('Delete roster'), on_click=_ok).props('unelevated no-caps color=negative')
                            dlg.open()

                        # Add players to the shared Reference database later (no longer done by default on import)
                        def open_add_reference():
                            names = sorted(selected_names)
                            if not names:
                                ui.notify(tr('Select the players to add first (tick them in the table).'), type='warning')
                                return
                            sel_df = df_raw[df_raw['Speler'].isin(names)].copy()
                            with ui.dialog() as dlg, ui.card().classes('p-4').style('max-width: 500px;'):
                                ui.label(tr('Add {} player(s) to the Reference database?').format(len(names))).classes('text-base font-bold')
                                ui.label(', '.join(names[:12]) + (' …' if len(names) > 12 else '')).classes('text-sm text-gray-300')
                                ui.label(tr('Where do their skills come from? Real skills help every user; skills calculated by the '
                                            'app are kept apart, so they don\'t count as real players.')).classes('text-xs text-gray-400')

                                def _add(source):
                                    n = add_players_to_reference_db(sel_df, source=source, added_by=user)
                                    dlg.close()
                                    ui.notify(tr('🗄️ {} added to the Reference database ({} total). Players without skills, TSI '
                                                 'or wage, and players already in it, are skipped.').format(n, get_reference_players_count()),
                                              type='positive' if n else 'info', timeout=7000)
                                with ui.row().classes('w-full justify-end gap-2 mt-2 flex-wrap'):
                                    ui.button(tr('Cancel'), on_click=dlg.close).props('flat no-caps')
                                    ui.button(tr('Calculated by the app'), on_click=lambda: _add('import_autocalc')).props('outline no-caps')
                                    ui.button(tr('Real skills (Hattrick / HTP)'), on_click=lambda: _add('roster')) \
                                        .props('unelevated no-caps color=primary')
                            dlg.open()

                        # Ticked players straight into a watchlist (an existing one, or type a new name)
                        def open_add_watchlist():
                            names = sorted(selected_names)
                            if not names:
                                ui.notify(tr('Select the players to add first (tick them in the table).'), type='warning')
                                return
                            lists = sorted(n for n in (get_watchlists(user) or {}) if n != '__EMPTY__')
                            with ui.dialog() as dlg, ui.card().classes('p-4').style('max-width: 480px; width: 100%;'):
                                ui.label(tr('Add {} player(s) to a watchlist').format(len(names))).classes('text-base font-bold')
                                ui.label(', '.join(names[:12]) + (' …' if len(names) > 12 else '')).classes('text-sm text-gray-300')
                                wl_pick = ui.select(lists, with_input=True, new_value_mode='add-unique',
                                                    label=tr('Watchlist (pick one, or type a new name)')) \
                                    .props('dense outlined').classes('w-full').mark('roster-wl-pick')

                                def _add_wl():
                                    ln = str(wl_pick.value or '').strip()
                                    if not ln:
                                        ui.notify(tr('Pick a watchlist or type a new name.'), type='warning')
                                        return
                                    if ln not in lists:
                                        create_watchlist(user, ln)
                                    n = sum(1 for pn in names if add_to_watchlist(user, ln, pn))
                                    dlg.close()
                                    msg = tr('✅ Added {} player(s) to "{}"').format(n, ln)
                                    (_wl_hooks.get('changed') or (lambda m: ui.notify(m, type='positive')))(msg)
                                with ui.row().classes('w-full justify-end gap-2 mt-2'):
                                    ui.button(tr('Cancel'), on_click=dlg.close).props('flat no-caps')
                                    ui.button(tr('Add'), on_click=_add_wl).props('unelevated no-caps color=primary') \
                                        .mark('roster-wl-add')
                            dlg.open()

                        ui.element('div').classes('grow')
                        ui.button('📋 ' + tr('Add to watchlist'), on_click=open_add_watchlist).props('outline sm no-caps') \
                            .mark('roster-add-wl')
                        ui.button('🗄️ ' + tr('Add to Reference database'), on_click=open_add_reference).props('outline sm no-caps')
                        ui.button('🗑️ ' + tr('Remove selected'), on_click=open_remove_selected) \
                            .props('outline sm no-caps color=negative')
                        ui.button(tr('Delete whole roster'), on_click=open_delete_roster).props('flat sm no-caps color=grey-6')


                    def get_selected_df():
                        if not selected_names:
                            ui.notify('⚠️ Select at least one player first.', type='warning')
                            return None
                        return df_raw[df_raw['Speler'].isin(selected_names)].copy()
            # ── Watchlist management ───────────────────────────────────────────────
            with ui.column().classes('w-full gap-0') as _p_rank:
                if best_positions is not None and not df_raw.empty:
                    with tt_card('🏅 Position ranking', 'Who is best for one position: contribution-weighted skills + experience'):
                        _ord = {o: f'{o} · {ORDER_LABELS.get(o, o)}' for o in CONTRIBUTIONS}
                        rk_sel = ui.select(_ord, value='NCD', label='Position').classes('w-72')
                        rk_box = ui.column().classes('w-full')

                        def render_ranking(_=None):
                            rk_box.clear()
                            o = rk_sel.value
                            rows = []
                            for _, r in df_raw.iterrows():
                                if o == 'PNF' and str(r.get('Specialiteit') or '').strip().lower() != 'powerful':
                                    continue
                                sk = {k: float(r.get(k) or 1.0) for k in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC')}
                                xp = r.get('Ervaring')
                                rows.append({'Player': r.get('Speler'), 'Pos': r.get('Positie'), 'Age': r.get('Leeftijd'),
                                             'XP': '' if xp is None or pd.isna(xp) else int(float(xp)),
                                             'Score': round(position_score(sk, o, xp), 2),
                                             'Fit %': round(order_fit(sk, o), 1)})
                            rows.sort(key=lambda d: -d['Score'])
                            for i, d in enumerate(rows, 1):
                                d['#'] = i
                            with rk_box:
                                ui.table(columns=[{'name': c, 'label': c, 'field': c, 'sortable': True, 'align': 'left'}
                                                  for c in ['#', 'Player', 'Pos', 'Age', 'XP', 'Score', 'Fit %']],
                                         rows=rows, row_key='Player', pagination=15).props('dense flat').classes('w-full')
                                ui.label('Score: how strong he is there (skill-level scale). Fit %: how well his skills '
                                         'suit that position, whatever his strength.').classes('text-xs text-gray-400')
                        rk_sel.on_value_change(render_ranking)
                        render_ranking()

            rparts.clear()
            rparts.update(players=_p_players, watch=wl_slot, comp=_p_comp, rank=_p_rank)
            show_rtab(rtab['on'])
            with wl_slot, tt_card('📋 Watchlists', 'Groups of players: filter the Roster, Auto-Solver and Estimator on them. Saved in the database.'):
                roster_names = sorted(str(n) for n in df_all['Speler'].dropna().unique())

                def refresh_filter_options():
                    """Keep the Country / Watchlist filter at the top in step with the lists."""
                    lists = {n: set(m) for n, m in (get_watchlists(user) or {}).items()}
                    _wls.clear(); _wls.update(lists)
                    opts = {k: v for k, v in options.items() if not str(k).startswith('wl::')}
                    for _n, _m in sorted(lists.items()):
                        opts[f'wl::{_n}'] = f"📋 {_n} ({int(df_all['Speler'].isin(_m).sum())})"
                    options.clear(); options.update(opts)
                    country_sel.set_options(opts, value=country_sel.value if country_sel.value in opts else ALL)

                # Which list is open: one at a time from a dropdown (all lists open at once got messy with many lists).
                # Remembered for this browser between visits when the app's user storage is available.
                def _wl_get():
                    try:
                        return app.storage.user.get('wl_open')
                    except Exception:
                        return _wl_state.get('sel')

                def _wl_set(v):
                    _wl_state['sel'] = v
                    try:
                        app.storage.user['wl_open'] = v
                    except Exception:
                        pass
                _wl_state = {'sel': None}

                def changed(msg):
                    ui.notify(msg, type='positive')
                    refresh_filter_options()
                    render_watchlists.refresh()
                _wl_hooks['changed'] = changed

                # New list: name + Enter (or the button)
                with ui.row().classes('w-full items-center gap-2 no-wrap'):
                    new_list_input = ui.input(placeholder='New watchlist name (e.g. U21 candidates)') \
                        .props('dense outlined clearable').classes('flex-1')

                    def do_create():
                        name = (new_list_input.value or '').strip()
                        if not name:
                            ui.notify('Enter a name first.', type='warning')
                            return
                        if create_watchlist(user, name):
                            new_list_input.set_value('')
                            _wl_set(name)
                            changed(f'✅ Watchlist "{name}" created')
                        else:
                            ui.notify(f'A list called "{name}" already exists.', type='warning')
                    new_list_input.on('keydown.enter', lambda: do_create())
                    ui.button('➕ New list', on_click=do_create).props('unelevated no-caps').style(f'background:{ACCENT}; color:white;')

                rename_dialog = ui.dialog()
                confirm_dialog = ui.dialog()

                def open_rename(ln):
                    rename_dialog.clear()
                    with rename_dialog, ui.card().classes('p-4 min-w-[320px]'):
                        ui.label(f'Rename "{ln}"').classes('text-md font-semibold')
                        inp = ui.input('New name', value=ln).props('dense outlined autofocus').classes('w-full')

                        def ok():
                            nn = (inp.value or '').strip()
                            if rename_watchlist(user, ln, nn):
                                rename_dialog.close()
                                _wl_set(nn)
                                changed(f'✏️ Renamed to "{nn}"')
                            else:
                                ui.notify('Choose a new name that is not used yet.', type='warning')
                        inp.on('keydown.enter', lambda: ok())
                        with ui.row().classes('w-full justify-end gap-2 mt-2'):
                            ui.button('Cancel', on_click=rename_dialog.close).props('flat no-caps')
                            ui.button('Save', on_click=ok).props('unelevated no-caps').style(f'background:{ACCENT}; color:white;')
                    rename_dialog.open()

                fs_dialog = ui.dialog()

                def open_form_stamina(ln, members):
                    """Find Form & Stamina for every player on a watchlist: from his TSI and skills, the hidden form and
                    stamina inside the levels he shows (like the Estimator / Auto-Solver), shown first, saved on 'Use'."""
                    import ht_extras as _HX
                    ros = load_user_db(user)
                    rows = {str(r['Speler']): r for _, r in ros.iterrows()} if not ros.empty else {}
                    found, table = {}, []
                    why = {'no TSI': 'no TSI', 'TSI too high': 'TSI too high for these skills: some skill is higher',
                           'TSI too low': 'TSI too low for these skills: some skill is lower'}
                    for pn in members:
                        r = rows.get(str(pn))
                        if r is None:
                            continue
                        fit = _HX.fit_form_stamina_row(r)
                        now_f, now_c = float(r.get('Vorm') or 0), float(r.get('Conditie') or 0)
                        if fit['ok']:
                            found[str(pn)] = (fit['form'], fit['stam'])
                        table.append({'Speler': str(pn), 'now': f'{now_f:.2f} / {now_c:.2f}',
                                      'new': f"{fit['form']:.2f} / {fit['stam']:.2f}" if fit['ok'] else '–',
                                      'note': '' if fit['ok'] else tr(why.get(fit['reason'], fit['reason']))})
                    fs_dialog.clear()
                    with fs_dialog, ui.card().classes('p-4 w-[640px] max-w-full'):
                        ui.label(tr('Form & stamina for "{}"').format(ln)).classes('text-md font-semibold')
                        ui.label(tr('From each player\'s TSI and skills: the hidden form and stamina inside the levels he '
                                    'shows (form 7 = 7.00–7.99). Form and stamina get the same decimal; form stays at most 8.')) \
                            .classes('text-xs text-gray-400')
                        ui.table(columns=[{'name': 'Speler', 'label': tr('Player'), 'field': 'Speler', 'align': 'left'},
                                          {'name': 'now', 'label': tr('Now (form / stamina)'), 'field': 'now'},
                                          {'name': 'new', 'label': tr('Found'), 'field': 'new'},
                                          {'name': 'note', 'label': '', 'field': 'note', 'align': 'left'}],
                                 rows=table, row_key='Speler').props('dense flat').classes('w-full').mark('wl-fs-table')

                        def use():
                            n = set_form_stamina(user, found)
                            fs_dialog.close()
                            changed(tr('✅ Form and stamina saved for {} player(s)').format(n))
                        with ui.row().classes('w-full justify-end gap-2 mt-2'):
                            ui.button(tr('Cancel'), on_click=fs_dialog.close).props('flat no-caps')
                            ui.button(tr('Use for {} player(s)').format(len(found)), on_click=use) \
                                .props('unelevated no-caps').style(f'background:{ACCENT}; color:white;').mark('wl-fs-use') \
                                .set_enabled(bool(found))
                    fs_dialog.open()

                def open_delete(ln, n):
                    confirm_dialog.clear()
                    with confirm_dialog, ui.card().classes('p-4 min-w-[320px]'):
                        ui.label(f'Delete watchlist "{ln}"?').classes('text-md font-semibold')
                        ui.label(f'{n} player(s) in it. The players themselves stay in your roster.').classes('text-sm text-gray-400')

                        def ok():
                            delete_watchlist(user, ln)
                            confirm_dialog.close()
                            _wl_set(None)
                            changed(f'🗑️ Watchlist "{ln}" deleted')
                        with ui.row().classes('w-full justify-end gap-2 mt-2'):
                            ui.button('Cancel', on_click=confirm_dialog.close).props('flat no-caps')
                            ui.button('Delete', on_click=ok).props('unelevated no-caps color=red')
                    confirm_dialog.open()

                # player names in the lists (and the ones picked to add): white text on a soft blue chip
                ui.add_css('.tt-wchip.q-chip, .tt-wlpick .q-chip { background: rgba(47,110,168,.28) !important; color: #FFFFFF !important;'
                           ' border: 1px solid rgba(106,163,214,.55); font-weight: 500; }'
                           '.tt-wchip .q-chip__icon--remove, .tt-wlpick .q-chip__icon--remove { color: #FFFFFF !important; opacity: .7; }'
                           '.tt-wlpick.q-field--float .q-field__native { padding-top: 20px !important; padding-bottom: 4px !important; }')

                @ui.refreshable
                def render_watchlists():
                    lists = {k: [p for p in v if p != '__EMPTY__'] for k, v in (get_watchlists(user) or {}).items()}
                    if not lists:
                        ui.label('No watchlists yet. Type a name above and press Enter.').classes('text-sm text-gray-500 mt-3')
                        return
                    sel = _wl_get()
                    if sel not in lists:
                        sel = None
                    ui.select({n: f'📋 {n} ({len(m)})' for n, m in sorted(lists.items())}, value=sel,
                              label=f'Open a watchlist ({len(lists)})', with_input=True,
                              on_change=lambda e: (_wl_set(e.value), render_watchlists.refresh())) \
                        .props('dense outlined clearable').classes('w-full md:w-96 mt-3')
                    if sel is None:
                        ui.label('Pick a watchlist above to see and edit its players.').classes('text-sm text-gray-500 mt-2')
                        return
                    with ui.column().classes('w-full gap-3 mt-3'):
                        for ln, members in [(sel, lists[sel])]:
                            with ui.card().classes('p-3 gap-2 w-full').style('background:var(--tt-ocard,#1C1C24); border:1px solid var(--tt-oline,#3B3B4D);'):
                                with ui.row().classes('w-full items-center no-wrap gap-2'):
                                    ui.label(f'📋 {ln}').classes('text-md font-semibold flex-1 min-w-0 truncate')
                                    ui.badge(str(len(members))).props('color=primary')
                                    ui.button('🎯 ' + tr('Form & stamina'), color=None,
                                              on_click=lambda ln=ln, m=list(members): open_form_stamina(ln, m)) \
                                        .props('flat dense no-caps size=sm').mark('wl-form-stamina')
                                    ui.button(icon='edit', on_click=lambda ln=ln: open_rename(ln)) \
                                        .props('flat round dense size=sm')
                                    ui.button(icon='delete', on_click=lambda ln=ln, n=len(members): open_delete(ln, n)) \
                                        .props('flat round dense size=sm color=red')
                                # Players as chips: click × to take one out
                                with ui.row().classes('w-full gap-1'):
                                    if not members:
                                        ui.label('Empty: add players below.').classes('text-xs text-gray-500')
                                    for pn in members:
                                        ui.chip(pn, removable=True,
                                                on_value_change=lambda e, ln=ln, pn=pn: (
                                                    remove_from_watchlist(user, ln, pn),
                                                    changed(f'Removed {pn} from "{ln}"')) if not e.value else None) \
                                            .props('dense').classes('text-xs tt-wchip')
                                # Add players: pick from the roster (type to search), or the rows ticked in the table
                                with ui.row().classes('w-full items-center gap-2 no-wrap'):
                                    pick = ui.select([n for n in roster_names if n not in members], multiple=True,
                                                     with_input=True, label='Add players') \
                                        .props('dense outlined use-chips').classes('flex-1 min-w-0 tt-wlpick')

                                    def do_add(ln=ln, pick=pick):
                                        names = list(pick.value or []) or sorted(selected_names)
                                        if not names:
                                            ui.notify('Pick players in the box, or tick them in the roster table.', type='warning')
                                            return
                                        n = sum(1 for pn in names if add_to_watchlist(user, ln, pn))
                                        changed(f'✅ Added {n} player(s) to "{ln}"')
                                    ui.button(icon='person_add', on_click=do_add).props('flat round dense')

                render_watchlists()

                # (The team "Players" table paste was removed here, Nov 2026: a watchlist mixes players from many teams,
                #  so one team's table rarely matches it. Pasting it per player in the Auto-Solver still works.)

        render_body()