import pandas as pd
from nicegui import ui, app
from shell import apply_theme, require_login, render_sidebar, tt_card, page_title, markup_block, tt3_tabs
try:
    from i18n import tr
except Exception:      # translations are optional here
    def tr(s):
        return s
from data_layer import (
    get_users_with_status, delete_user, update_user_password, register_user,
    get_all_usernames, get_db_connection, load_user_db, players_in_several_rosters, player_across_users, get_watchlists,
    plan_copy_players, copy_players_from_user,
)


# fields compared between users, in this order (as stored in the roster)
COMPARE_FIELDS = ['PlayerID', 'Positie', 'Leeftijd', 'dag(en)', 'Specialiteit', 'Nationality', 'Foreign', 'Injuries',
                  'Vorm', 'Conditie', 'TSI', 'Loon', 'HTMS', 'HTMS28', 'GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH']
_THOUSANDS = {'TSI', 'Loon', 'HTMS', 'HTMS28'}
_WHOLE = {'PlayerID', 'Leeftijd', 'dag(en)', 'Foreign'}


def _cmp_val(field, v):
    """How a value is shown: thousands for TSI / wage / HTMS, 2 decimals for skills, form, stamina."""
    if v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() in ('', 'nan'):
        return '–'
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if field in _THOUSANDS:
        return f'{f:,.0f}'
    if field in _WHOLE:
        return f'{f:.0f}'
    return f'{f:.2f}'


def compare_rows(by_user, users):
    """Rows for the comparison table: one per field, a column per user, ⚠️ where the users differ."""
    rows = []
    for fld in COMPARE_FIELDS:
        vals = {u: _cmp_val(fld, (by_user.get(u) or {}).get(fld)) for u in users}
        differs = len(set(vals.values())) > 1
        rows.append({'field': ('⚠️ ' if differs else '') + fld, **{f'u_{i}': vals[u] for i, u in enumerate(users)},
                     '_diff': differs})
    return rows


# a user's watchlist players with the values from his own roster (admin, read-only)
WATCH_FIELDS = ['Positie', 'Leeftijd', 'dag(en)', 'Specialiteit', 'Vorm', 'Conditie', 'Ervaring', 'Leiderschap', 'TSI', 'Loon',
                'HTMS', 'GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH']


def roster_groups(roster, lists):
    """What the admin can look at for one user: his whole roster, each country in it and each watchlist.
    -> {key: label}; keys 'all', 'c:<country>', 'w:<watchlist>'."""
    from ht_engine import normalize_nationality
    out = {}
    if roster is not None and not roster.empty and 'Speler' in roster.columns:
        out['all'] = f"👥 {tr('Whole roster')} ({roster['Speler'].dropna().nunique()})"
        if 'Nationality' in roster.columns:
            nat = roster['Nationality'].dropna().map(normalize_nationality)
            for c in sorted(set(n for n in nat if str(n).strip() and str(n).lower() != 'nan'), key=str.casefold):
                out[f'c:{c}'] = f"🌍 {c} ({int((nat == c).sum())})"
    for n in lists:
        if n != '__EMPTY__':
            out[f'w:{n}'] = f'📋 {n}'
    return out


def group_names(roster, lists, key):
    """The player names behind a roster_groups key."""
    from ht_engine import normalize_nationality
    if not key:
        return []
    if key.startswith('w:'):
        return list(lists.get(key[2:], []))
    if roster is None or roster.empty or 'Speler' not in roster.columns:
        return []
    if key == 'all':
        return roster['Speler'].dropna().astype(str).tolist()
    if key.startswith('c:') and 'Nationality' in roster.columns:
        m = roster['Nationality'].map(lambda v: normalize_nationality(v) if isinstance(v, str) else '') == key[2:]
        return roster.loc[m, 'Speler'].dropna().astype(str).tolist()
    return []


def watchlist_rows(roster, names):
    """One row per player on the watchlist, with his values from the user's roster (shown as in the comparison);
    a name that isn't in that roster gets an empty row with '_missing'."""
    by_name = {}
    if roster is not None and not roster.empty and 'Speler' in roster.columns:
        for r in roster.to_dict('records'):
            by_name.setdefault(str(r.get('Speler') or '').strip().lower(), r)
    out = []
    for n in names:
        if not n or n == '__EMPTY__':
            continue
        r = by_name.get(str(n).strip().lower())
        row = {'Speler': n, '_missing': r is None}
        for f in WATCH_FIELDS:
            v = '–' if r is None else (str(r.get(f) or '–') if f in ('Positie', 'Specialiteit') else _cmp_val(f, r.get(f)))
            if f in ('Ervaring', 'Leiderschap') and v.endswith('.00'):
                v = v[:-3]                                  # whole levels
            row[f] = v
        out.append(row)
    return out


def compare_markup(name, pid, users, rows, n_diff, n_fields):
    """The comparison as Hattrick forum code: a [table] with a column per user; fields that differ in bold with ⚠️."""
    who = f'[b]{name}[/b]' + (f' [playerid={pid}]' if pid else '')
    out = [f"{who} · {' vs '.join(users)} · {n_diff}/{n_fields} {tr('fields differ')}",
           '[table][tr][th]' + tr('Field') + '[/th]' + ''.join(f'[th]{u}[/th]' for u in users) + '[/tr]']
    for r in rows:
        fld = r['field'].replace('⚠️ ', '')
        vals = [r[f'u_{i}'] for i in range(len(users))]
        if r['_diff']:
            out.append(f'[tr][td][b]⚠️ {fld}[/b][/td]' + ''.join(f'[td][b]{v}[/b][/td]' for v in vals) + '[/tr]')
        else:
            out.append(f'[tr][td]{fld}[/td]' + ''.join(f'[td]{v}[/td]' for v in vals) + '[/tr]')
    out.append('[/table]')
    return '\n'.join(out)


USERS_CSS = """<style>
.tt3-ugrid { display: grid; grid-template-columns: minmax(0, 1fr) 360px; gap: 20px; width: 100%; align-items: start; }
@media (max-width: 1100px) { .tt3-ugrid { grid-template-columns: minmax(0, 1fr); } }
.tt3-ucard { padding: 16px; background: var(--tt-card,#151A23); border: 1px solid var(--tt-line,#1F2733); border-radius: 12px; display: flex; flex-direction: column; gap: 12px; width: 100%; box-sizing: border-box; }
.tt3-udanger { border-color: #3A2A2A; }
.tt3-uh { font-size: 15px; font-weight: 700; color: var(--tt-tx2,#FAFAFA); }
.tt3-utable { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 13px; }
.tt3-utable th { text-align: left; color: var(--tt-sub,#9FB0C3); font-size: 11px; text-transform: uppercase; letter-spacing: .05em; padding: 9px 10px; background: var(--tt-inner,#121721); font-weight: 600; }
.tt3-utable th:first-child { border-radius: 8px 0 0 8px; } .tt3-utable th:last-child { border-radius: 0 8px 8px 0; }
.tt3-utable td { padding: 10px; border-top: 1px solid var(--tt-line,#1F2733); vertical-align: middle; }
.tt3-utable tr:first-child td { border-top: 0; }
.tt3-uav { width: 28px; height: 28px; border-radius: 50%; color: var(--tt-bg,#0E1117); display: inline-flex; align-items: center; justify-content: center; font-weight: 700; font-size: 12px; flex-shrink: 0; }
.tt3-upill { display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; }
.tt3-uon { background: rgba(52,211,153,.15); color: #34D399; } .tt3-uoff { background: rgba(159,176,195,.12); color: var(--tt-sub,#9FB0C3); }
body .q-btn.tt3-uopen { height: 30px; min-height: 30px; padding: 0 10px; border-radius: 8px; box-shadow: inset 0 0 0 1px var(--tt-line3,#3A3F52) !important; color: var(--tt-tx,#E6EDF5) !important; font-size: 12px; font-weight: 600; }
body .q-btn.tt3-udel { min-height: 38px; border-radius: 8px; box-shadow: inset 0 0 0 1px #7A3B3B !important; color: #F87171 !important; font-weight: 600; }
body .q-btn.tt3-udel:hover { background: rgba(248,113,113,.10) !important; }
</style>"""

AV_COLORS = ['#F6C510', '#6AA3D6', '#B9A7F5', '#67C7E8', '#F0A35E', '#34D399', 'var(--tt-tx3,#C9D4E0)']


def players_per_user():
    """{username (lower case): number of players in his roster}"""
    try:
        conn = get_db_connection()
        rows = conn.cursor().execute('SELECT LOWER(username), COUNT(*) FROM skills_data GROUP BY LOWER(username);').fetchall()
        conn.close()
        return {str(u): int(n) for u, n in rows}
    except Exception:
        return {}


def last_login_text(ts):
    if not ts:
        return tr('never')
    try:
        return pd.Timestamp(ts).strftime('%d %b %H:%M')
    except Exception:
        return str(ts)


@ui.page('/users')
def users_page():
    apply_theme()
    user = require_login()
    if not user:
        return
    render_sidebar(user, '/users')
    ui.add_head_html(USERS_CSS)
    is_admin = user.strip().lower() == 'admin'

    with ui.column().classes('w-full max-w-6xl mx-auto p-4'):
        page_title('/users')
        us = get_users_with_status() if is_admin else []
        parts = {}

        def show(key):
            for k, col in parts.items():
                col.set_visibility(k == key)
        tabs = [('me', '🔑 ' + tr('My account'), 'tab-users-me')]
        if is_admin:
            tabs += [('users', '👥 ' + tr('Users') + f' · {len(us)}', 'tab-users-list'),
                     ('look', '🔍 ' + tr('Look at a user'), 'tab-users-look'),
                     ('compare', '⚖️ ' + tr('Compare a player'), 'tab-users-compare')]
        select_tab = tt3_tabs(tabs, show, note=tr('the last three: admin only') if is_admin else None,
                              aria='Account sections', start='users' if is_admin else 'me')

        # ── My account: password and clearing your roster ──
        with ui.column().classes('w-full gap-0') as parts['me']:
            ui.label(tr('The admin can view your roster and watchlists in the Lineup Simulator (read-only) to help test '
                        'lineups. He can\'t change anything in your account.')).classes('text-xs text-gray-400 mb-3')
            # --- Change Password: available to every logged-in user ---
            with tt_card('🔑 ' + tr('Change Password')):
                with ui.grid(columns=3).classes('w-full gap-4'):
                    cp_old = ui.input('Current Password', password=True).props('outlined dense')
                    cp_new = ui.input('New Password', password=True).props('outlined dense')
                    cp_confirm = ui.input('Confirm New Password', password=True).props('outlined dense')

                def do_change_password():
                    if not cp_old.value or not cp_new.value or not cp_confirm.value:
                        ui.notify('⚠️ Fill in all three fields.', type='warning')
                    elif cp_new.value != cp_confirm.value:
                        ui.notify('❌ New passwords do not match!', type='negative')
                    else:
                        success, msg = update_user_password(user, cp_old.value, cp_new.value)
                        if success:
                            ui.notify(msg, type='positive')
                            cp_old.set_value(''); cp_new.set_value(''); cp_confirm.set_value('')
                        else:
                            ui.notify(msg, type='negative')

                ui.button('🔄 Update Password', on_click=do_change_password, color=None).classes('mt-2 tt-goldbtn')

            # --- Clear My Roster: available to every logged-in user, with confirmation ---
            with tt_card('🗑️ Clear My Roster'):
                ui.label('Permanently deletes every player in your own roster. This cannot be undone.').classes('text-sm text-gray-400')
                confirm_clear_cb = ui.checkbox('I understand this permanently deletes all my players')

                def do_clear_roster():
                    if not confirm_clear_cb.value:
                        ui.notify('⚠️ Check the confirmation box first.', type='warning')
                        return
                    conn = get_db_connection()
                    conn.cursor().execute('DELETE FROM skills_data WHERE LOWER(username) = LOWER(?);', (user,))
                    conn.commit()
                    conn.close()
                    load_user_db.clear()
                    ui.notify('✅ Your roster has been cleared.', type='positive')
                    confirm_clear_cb.set_value(False)

                ui.button('🗑️ Clear My Roster', on_click=do_clear_roster).classes('mt-2')


        if not is_admin:
            show('me')
            return

        # ── Users: everyone with an account, a new user, removing one ──
        with ui.column().classes('w-full gap-0') as parts['users']:
            counts = players_per_user()
            with ui.element('div').classes('tt3-ugrid'):
                with ui.element('section').classes('tt3-ucard'):
                    with ui.row().classes('items-center gap-3 no-wrap'):
                        u_search = ui.input(placeholder=tr('Search a user')).props('outlined dense clearable') \
                            .classes('w-72').mark('users-search')
                        with u_search.add_slot('prepend'):
                            ui.icon('search', size='18px').style('color:var(--tt-sub,#9FB0C3);')
                        n_on = sum(1 for u in us if u['online'])
                        ui.html(f'<span style="font-size:13px;color:var(--tt-sub,#9FB0C3);">{len(us)} {tr("users")} · '
                                f'<span style="color:#34D399;">{n_on} {tr("online")}</span></span>')
                    table_box = ui.element('div').classes('w-full')

                    def open_user(name):
                        select_tab('look')
                        wu_sel.set_value(name)

                    def draw_users():
                        table_box.clear()
                        q = (u_search.value or '').strip().lower()
                        shown = [u for u in sorted(us, key=lambda u: (not u['online'], str(u['username']).lower() != 'admin',
                                                                      str(u['username']).lower()))
                                 if q in str(u['username']).lower()]
                        with table_box:
                            with ui.element('table').classes('tt3-utable').mark('users-table'):
                                with ui.element('thead'), ui.element('tr'):
                                    for h, right in (('User', False), ('Status', False), ('Players', True), ('Last login', False), ('', False)):
                                        with ui.element('th').style('text-align:right;' if right else ''):
                                            ui.label(tr(h) if h else '')
                                with ui.element('tbody'):
                                    for i, u in enumerate(shown):
                                        name = str(u['username'])
                                        with ui.element('tr'):
                                            with ui.element('td'):
                                                ui.html(f'<span style="display:inline-flex;align-items:center;gap:10px;">'
                                                        f'<span class="tt3-uav" style="background:{AV_COLORS[i % len(AV_COLORS)]};">'
                                                        f'{name[:1].upper()}</span><span style="color:var(--tt-white,#FFFFFF);font-weight:600;">{name}</span></span>')
                                            with ui.element('td'):
                                                on = u['online']
                                                ui.html(f'<span class="tt3-upill {"tt3-uon" if on else "tt3-uoff"}">● '
                                                        f'{tr("online") if on else tr("offline")}</span>')
                                            with ui.element('td').style('text-align:right;font-variant-numeric:tabular-nums;color:var(--tt-tx,#E6EDF5);'):
                                                ui.label(str(counts.get(name.lower(), 0)))
                                            with ui.element('td').style('color:var(--tt-sub,#9FB0C3);'):
                                                ui.label(last_login_text(u['last_login']))
                                            with ui.element('td').style('text-align:right;'):
                                                ui.button(tr('Open') + ' ›', on_click=lambda n=name: open_user(n), color=None) \
                                                    .props('flat no-caps dense').classes('tt3-uopen')
                            if not shown:
                                ui.label(tr('No user matches.')).classes('text-sm text-gray-500 mt-2')
                    u_search.on_value_change(lambda e: draw_users())
                    draw_users()

                with ui.column().classes('gap-4 w-full'):
                    with ui.element('section').classes('tt3-ucard'):
                        ui.label('＋ ' + tr('New user')).classes('tt3-uh')
                        with ui.column().classes('w-full gap-3'):
                            new_user_input = ui.input(tr('Username')).props('outlined dense').classes('w-full')
                            new_pass_input = ui.input(tr('Password'), password=True).props('outlined dense').classes('w-full')

                        def do_create_user():
                            if not new_user_input.value or not new_pass_input.value:
                                ui.notify('⚠️ Please fill in both fields.', type='warning')
                                return
                            if register_user(new_user_input.value, new_pass_input.value):
                                ui.notify(f'✅ Account "{new_user_input.value}" created!', type='positive')
                                new_user_input.set_value(''); new_pass_input.set_value('')
                                get_users_with_status.clear()
                                ui.navigate.to('/users')
                            else:
                                ui.notify('❌ Username already exists!', type='negative')

                        ui.button(tr('Create account'), on_click=do_create_user, color=None).props('unelevated no-caps').classes('w-full tt-goldbtn')

                    with ui.element('section').classes('tt3-ucard tt3-udanger'):
                        ui.label(tr('Remove a user')).classes('tt3-uh').style('color:#F87171;')
                        usernames = get_all_usernames()
                        _others = [u for u in usernames if u.lower() not in ('admin', user.lower())]
                        del_select = ui.select(_others, label=tr('User'), value=(_others[0] if _others else None)).props('outlined dense').classes('w-full')
                        confirm_cb = ui.checkbox(tr('I understand his account and roster are deleted'))

                        def do_delete():
                            sel = del_select.value
                            if not sel:
                                return
                            if sel.lower() == user.lower():
                                ui.notify('❌ You cannot delete your currently active logged-in account!', type='negative')
                            elif sel.lower() == 'admin':
                                ui.notify('❌ The primary "admin" system account cannot be deleted!', type='negative')
                            elif not confirm_cb.value:
                                ui.notify('⚠️ Please check the confirmation box first.', type='warning')
                            else:
                                success, msg = delete_user(sel)
                                if success:
                                    get_users_with_status.clear()
                                    ui.notify(msg, type='positive')
                                    ui.navigate.to('/users')
                                else:
                                    ui.notify(msg, type='negative')

                        ui.button(tr('Delete account'), on_click=do_delete, color=None).props('flat no-caps').classes('w-full tt3-udel')
        # ── Look at a user: his players and watchlists (read-only) ──
        with ui.column().classes('w-full gap-0') as parts['look']:
            # --- Admin-only: a user's watchlists with his players' values (read-only: nothing in his account changes) ---
            with tt_card("👁️ " + tr("A user's players and watchlists")):
                ui.label(tr("Pick a user, then his whole roster, a country or one of his watchlists: his players with the values "
                            'from his own roster. Read-only; open it in the Lineup Simulator to test lineups with them.')) \
                    .classes('text-xs text-gray-400')
                try:
                    _all_users = sorted(get_all_usernames(), key=str.casefold)
                except Exception:
                    _all_users = []
                with ui.row().classes('w-full items-end gap-3 flex-wrap'):
                    wu_sel = ui.select(_all_users, label=tr('User'), with_input=True).props('dense outlined') \
                        .classes('min-w-[200px]').mark('admin-watch-user')
                    wl_sel = ui.select([], label=tr('Players')).props('dense outlined').classes('min-w-[220px]') \
                        .mark('admin-watch-list')
                    open_btn = ui.button('⚽ ' + tr('Open in the Lineup Simulator'), color=None) \
                        .props('unelevated no-caps dense').classes('tt-ghost')
                    open_btn.set_visibility(False)
                    copy_btn = ui.button('📥 ' + tr('Copy to my roster'), color=None) \
                        .props('unelevated no-caps dense').classes('tt-ghost').mark('admin-copy-players')
                    copy_btn.set_visibility(False)
                watch_box = ui.column().classes('w-full gap-0')

                def copy_players():
                    """Copy the shown players into the admin's own roster: new ones added, the ones he has get the other user's
                    (newer) values; his own newer imports stay. The other user's roster doesn't change."""
                    u, wl = wu_sel.value, wl_sel.value
                    if not u or not wl or str(u).lower() == str(user).lower():
                        return
                    ros = load_user_db(u)
                    names = [n for n in group_names(ros, get_watchlists(u), wl) if n in set(ros['Speler'].astype(str))] \
                        if ros is not None and not ros.empty else []
                    plan = plan_copy_players(u, user, names)
                    with ui.dialog() as dlg, ui.card().classes('w-[560px] max-w-full'):
                        ui.label(tr('Copy {}\'s players to your roster').format(u)).classes('text-lg font-bold')
                        for key, txt in (('add', 'New in your roster ({})'), ('update', 'Get his values, yours are older ({})'),
                                         ('skip', 'Kept: your values are newer ({})')):
                            if plan[key]:
                                ui.label(tr(txt).format(len(plan[key]))).classes('text-sm font-bold mt-2')
                                ui.label(', '.join(plan[key])).classes('text-xs text-gray-400')
                        if not (plan['add'] or plan['update']):
                            ui.label(tr('Nothing to copy: you already have newer values for all of them (you can still put '
                                        'them on a watchlist).')).classes('text-sm mt-2')
                        ui.label(tr('Your old values are kept in the player history. His roster doesn\'t change.')) \
                            .classes('text-xs text-gray-400 mt-2')
                        wl_in = ui.input(tr('Also put them on a watchlist (optional)'),
                                         autocomplete=sorted(get_watchlists(user) or {}, key=str.casefold)) \
                            .props('dense outlined clearable').classes('w-full mt-2').mark('admin-copy-watchlist')
                        ui.label(tr('A new name makes a new watchlist; an existing name adds them to it.')) \
                            .classes('text-xs text-gray-400')

                        def go():
                            wl_name = (wl_in.value or '').strip()
                            res = copy_players_from_user(u, user, names, watchlist=wl_name or None)
                            dlg.close()
                            msg = tr('✅ {a} added, {b} updated, {c} kept').format(
                                a=len(res['add']), b=len(res['update']), c=len(res['skip']))
                            if wl_name:
                                msg += ' · ' + tr('{n} on watchlist "{w}"').format(n=res.get('watchlist', 0), w=wl_name)
                            ui.notify(msg, type='positive')
                        with ui.row().classes('w-full justify-end gap-2 mt-3'):
                            ui.button(tr('Cancel'), on_click=dlg.close, color=None).props('flat no-caps')
                            ui.button('📥 ' + tr('Copy'), on_click=go).props('unelevated no-caps').mark('admin-copy-go')
                    dlg.open()

                def show_watch():
                    watch_box.clear()
                    u, wl = wu_sel.value, wl_sel.value
                    open_btn.set_visibility(bool(u))
                    copy_btn.set_visibility(bool(u and wl and str(u).lower() != str(user).lower()))
                    if not u or not wl:
                        return
                    ros = load_user_db(u)
                    rows = watchlist_rows(ros, group_names(ros, get_watchlists(u), wl))
                    cols = [{'name': 'Speler', 'label': tr('Player'), 'field': 'Speler', 'align': 'left', 'sortable': True}] + \
                           [{'name': f, 'label': tr(f), 'field': f, 'align': 'left' if f in ('Positie', 'Specialiteit') else 'right',
                             'sortable': True} for f in WATCH_FIELDS]
                    with watch_box:
                        miss = [r['Speler'] for r in rows if r['_missing']]
                        ui.label(tr('{} players').format(len(rows))).classes('text-sm mt-2')
                        ui.table(columns=cols, rows=rows, row_key='Speler').props('dense flat').classes('w-full') \
                            .mark('admin-watch-table')
                        if miss:
                            ui.label('⚠️ ' + tr('Not in his roster (no values): {}').format(', '.join(miss))) \
                                .classes('text-xs text-yellow-400')

                def on_user(e):
                    groups = roster_groups(load_user_db(e.value), get_watchlists(e.value)) if e.value else {}
                    wl_sel.options = groups
                    # his first watchlist; without one his whole roster
                    first = next((k for k in groups if k.startswith('w:')), next(iter(groups), None))
                    wl_sel.value = first
                    wl_sel.update()
                    show_watch()
                    if e.value and not groups:
                        with watch_box:
                            ui.label(tr('{} has no players and no watchlists.').format(e.value)).classes('text-sm text-gray-500 mt-2')
                wu_sel.on_value_change(on_user)
                wl_sel.on_value_change(lambda e: show_watch())
                copy_btn.on_click(copy_players)
                open_btn.on_click(lambda: ui.navigate.to('/lineup' if str(wu_sel.value).lower() == 'admin'
                                                         else f'/lineup?roster={wu_sel.value}'))


        # ── Compare a player between users ──
        with ui.column().classes('w-full gap-0') as parts['compare']:
            # --- Admin-only: the same player in different users' rosters, side by side (troubleshooting) ---
            with tt_card('⚖️ ' + tr('Compare a player between users')):
                ui.label(tr("Pick a player who is in more than one user's roster: every field side by side, "
                            '⚠️ where they differ.')).classes('text-xs text-gray-400')
                shared = players_in_several_rosters(2)
                with ui.row().classes('w-full items-end gap-3 flex-wrap'):
                    pl_sel = ui.select(sorted(shared, key=str.casefold), label=tr('Player'), with_input=True) \
                        .props('dense outlined').classes('min-w-[260px]')
                    u1_sel = ui.select([], label=tr('User 1')).props('dense outlined').classes('min-w-[180px]')
                    u2_sel = ui.select([], label=tr('User 2')).props('dense outlined').classes('min-w-[180px]')
                    only_diff = ui.switch(tr('Only differences')).props('dense')
                cmp_box = ui.column().classes('w-full gap-0')

                def show_cmp():
                    cmp_box.clear()
                    name = pl_sel.value
                    users = [u for u in (u1_sel.value, u2_sel.value) if u]
                    if not name or len(users) < 2 or users[0] == users[1]:
                        with cmp_box:
                            ui.label(tr('Pick a player and two different users.')).classes('text-sm text-gray-500 mt-2')
                        return
                    rows = compare_rows(player_across_users(name), users)
                    n_diff = sum(r['_diff'] for r in rows)
                    if only_diff.value:
                        rows = [r for r in rows if r['_diff']]
                    cols = [{'name': 'field', 'label': tr('Field'), 'field': 'field', 'align': 'left'}] + \
                           [{'name': f'u_{i}', 'label': u, 'field': f'u_{i}', 'align': 'right'} for i, u in enumerate(users)]
                    with cmp_box:
                        ui.label(tr('{} of {} fields differ').format(n_diff, len(COMPARE_FIELDS))) \
                            .classes('text-sm mt-2').style(f"color:{'#F6C510' if n_diff else '#5FB874'};")
                        ui.table(columns=cols, rows=rows, row_key='field').props('dense flat').classes('w-full')
                        _byu = player_across_users(name)
                        _pid = next((int(float(v.get('PlayerID'))) for v in _byu.values()
                                     if str(v.get('PlayerID') or '').replace('.0', '').isdigit()), None)
                        markup_block(compare_markup(name, _pid, users, rows, n_diff, len(COMPARE_FIELDS)),
                                     'Hattrick markup', '📋 ' + tr('Hattrick forum code'))

                def on_player(e):
                    users = shared.get(e.value or '', [])
                    me = user.strip().lower()
                    others = [u for u in users if u != me]
                    first, second = (others[0], me) if me in users and others else (users + [None, None])[:2]
                    for sel_, val in ((u1_sel, first), (u2_sel, second)):   # another user next to you, as before
                        sel_.options = users
                        sel_.value = val
                        sel_.update()
                    show_cmp()
                pl_sel.on_value_change(on_player)
                u1_sel.on_value_change(lambda e: show_cmp())
                u2_sel.on_value_change(lambda e: show_cmp())
                only_diff.on_value_change(lambda e: show_cmp())
                if not shared:
                    ui.label(tr("No player is in more than one user's roster yet.")).classes('text-sm text-gray-500')


        show('users')