"""📋 Lists & weekly updates (3.1, Dec 2026).

Tabs: 📋 Personal watchlists (only you, on your own roster) · 👥 Shared lists (up to 5 people, the list's own copy of
each player: skills, form, stamina, TSI, wage) · 📅 Weekly updates (page_weekly).

Shared lists: members change players and their skills, run Auto-Calculate per player or for the ticked ones, copy
players from / to their own roster, and make forum code. An update in the Import section reaches the shared lists of
the person who imports (data_layer.shared_follow_update). Before every update or calculation the whole list is kept
once: ↶ goes back to it; both the list and that copy download as CSV."""
import pandas as pd
from nicegui import ui, run

from shell import (apply_theme, require_login, render_sidebar, page_title, tt_card, markup_block, hub_tabs, LISTS_TABS,
                   list_row, add_days_slot)
from i18n import tr
from data_layer import (get_watchlists, create_watchlist, add_to_watchlist, remove_from_watchlist, delete_watchlist,
                        rename_watchlist, load_user_db, create_shared_list, shared_lists_for, shared_role,
                        add_shared_member, remove_shared_member, delete_shared_list, shared_players, put_shared_players,
                        remove_shared_players, save_shared_undo, shared_undo_info, restore_shared_undo, shared_csv,
                        SHARED_MAX)

SKILLS = ['GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH']
EDIT_FIELDS = [('Positie', 'Position', 'text'), ('Leeftijd', 'Age', 'int'), ('dag(en)', 'Days', 'int'),
               ('Vorm', 'Form', 'num'), ('Conditie', 'Stamina', 'num'), ('TSI', 'TSI', 'int'), ('Loon', 'Wage', 'int')] + \
              [(s, s, 'num') for s in SKILLS]


def _f(v, dec=0):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return ''
    if x != x:
        return ''
    return f'{x:,.{dec}f}'


def _arrow(new, old):
    try:
        d = float(new) - float(old)
    except (TypeError, ValueError):
        return ''
    return ' ▲' if d > 0.5 else (' ▼' if d < -0.5 else '')


def table_rows(players):
    """The rows the shared table shows (one per player)."""
    out = []
    for p in players:
        w = _f(p.get('Loon'))
        if w and p.get('prev_date') and not p.get('wage_updated'):
            w += ' *'
        out.append({
            'Speler': p.get('Speler'), 'Positie': p.get('Positie') or '', 'Leeftijd': _f(p.get('Leeftijd')),
            'dag(en)': _f(p.get('dag(en)')),
            'TSI': _f(p.get('TSI')) + _arrow(p.get('TSI'), p.get('prev_TSI')),
            'Loon': w, 'Vorm': _f(p.get('Vorm')) + _arrow(p.get('Vorm'), p.get('prev_Vorm')),
            'Conditie': _f(p.get('Conditie')) + _arrow(p.get('Conditie'), p.get('prev_Conditie')),
            **{s: _f(p.get(s), 2) for s in SKILLS},
            'changed': f"{p.get('_changed_by') or ''} · {(p.get('_changed_at') or '')[:16].replace('T', ' ')}",
        })
    return out


def forum_code(list_name, players, skills=True):
    """Forum code of a shared list (the roster's table, with the list's name above it)."""
    from page_roster import players_to_hattrick_markup
    df = pd.DataFrame(players) if players else pd.DataFrame(columns=['Speler'])
    return f"[b]{list_name}[/b] · {len(players)} {tr('players')}\n" + players_to_hattrick_markup(df, include_skills=skills)


def solve_row(row, ref_df=None):
    """Auto-Calculate one player of a shared list (as Import's Auto-Calculate): -> (new row, note)."""
    from page_import import auto_estimate
    vals = dict(row)
    vals.setdefault('Foreign', 0)
    upd, note = auto_estimate(vals, {'skills', 'HTMS', 'HTMS28'}, ref_df)
    if upd:
        vals.update(upd)
    return {k: v for k, v in vals.items() if not str(k).startswith('_')}, note


# ── 📋 Personal watchlists ─────────────────────────────────────────────────────────────────────────────────────────
@ui.page('/lists')
def lists_page():
    apply_theme()
    user = require_login()
    if not user:
        return
    render_sidebar(user, '/lists')
    page_title('/lists')
    hub_tabs(LISTS_TABS, '/lists')
    st = {'list': None}

    @ui.refreshable
    def body():
        lists = {k: [n for n in v if n and not str(n).startswith('__')] for k, v in (get_watchlists(user) or {}).items()}
        names = sorted(lists)
        if st['list'] not in lists:
            st['list'] = names[0] if names else None
        roster = load_user_db(user)
        rdict = {str(r['Speler']): r for r in roster.to_dict('records')} if roster is not None and len(roster) else {}
        with ui.row().classes('w-full gap-4 items-start').style('flex-wrap: wrap;'):
            with ui.element('div').style('flex: 1 1 260px; max-width: 340px;'), \
                    tt_card('📋 ' + tr('My watchlists'), tr('only you'), classes='w-full'):
                for n in names:
                    list_row(n, len(lists[n]), on=n == st['list'],
                             on_click=lambda n=n: (st.update(list=n), body.refresh())).mark(f'pl-list-{n}')
                new = ui.input(tr('New watchlist')).props('dense outlined').classes('w-full mt-2').mark('pl-new-name')

                def _new():
                    nm = str(new.value or '').strip()
                    if nm and create_watchlist(user, nm):
                        st['list'] = nm
                        body.refresh()
                ui.button('+ ' + tr('New watchlist'), on_click=_new).props('outline no-caps').classes('w-full').mark('pl-new')
            with ui.card().classes('').style('flex: 999 1 560px; min-width: 0;'):
                if not st['list']:
                    ui.label(tr('No watchlists yet: make one on the left.')).classes('text-gray-400')
                    return
                L = st['list']
                with ui.row().classes('w-full items-center gap-2').style('flex-wrap: wrap;'):
                    ui.label(f"{L} · {len(lists[L])} {tr('players')}").classes('text-xl font-bold')
                    ui.element('div').classes('grow')
                    ren = ui.input(tr('Rename to')).props('dense outlined').style('max-width: 180px;')

                    def _ren():
                        nn = str(ren.value or '').strip()
                        if nn and rename_watchlist(user, L, nn):
                            st['list'] = nn
                            body.refresh()
                    ui.button(tr('Rename'), on_click=_ren).props('flat no-caps')

                    def _del():
                        delete_watchlist(user, L)
                        st['list'] = None
                        body.refresh()
                    ui.button(tr('Delete'), on_click=_del).props('flat no-caps color=negative')

                    def _share():
                        lid = create_shared_list(user, L)
                        if not lid:
                            ui.notify(tr('You already have a shared list with this name.'), type='warning')
                            return
                        rows = [rdict[n] for n in lists[L] if n in rdict]
                        put_shared_players(lid, user, rows)
                        ui.notify(tr('Shared list "{}" made with {} players.').format(L, len(rows)), type='positive')
                        ui.navigate.to(f'/lists/shared?sl={lid}')
                    ui.button('👥 ' + tr('Share this list…'), on_click=_share).props('outline no-caps').mark('pl-share')
                cols = [{'name': c, 'label': tr(lab), 'field': c, 'align': 'left', 'sortable': True}
                        for c, lab in [('Speler', 'Player'), ('Positie', 'Pos'), ('Leeftijd', 'Age'), ('TSI', 'TSI'),
                                       ('Loon', 'Wage'), ('Vorm', 'Form'), ('Conditie', 'Stamina')]]
                rows = []
                for n in lists[L]:
                    r = rdict.get(n, {})
                    rows.append({'Speler': n, 'Positie': r.get('Positie', ''), 'Leeftijd': _f(r.get('Leeftijd')),
                                 'TSI': _f(r.get('TSI')), 'Loon': _f(r.get('Loon')), 'Vorm': _f(r.get('Vorm')),
                                 'Conditie': _f(r.get('Conditie'))})
                t = ui.table(columns=cols, rows=rows, row_key='Speler', selection='multiple').classes('w-full') \
                    .props('flat dense').mark('pl-table')
                with ui.row().classes('w-full gap-2 items-center').style('flex-wrap: wrap;'):
                    pick = ui.select(sorted(n for n in rdict if n not in lists[L]), multiple=True, with_input=True,
                                     label=tr('Add players from your roster')).props('dense outlined use-chips') \
                        .classes('grow').mark('pl-add-pick')

                    def _add():
                        for n in pick.value or []:
                            add_to_watchlist(user, L, n)
                        body.refresh()
                    ui.button(tr('Add'), on_click=_add).props('unelevated no-caps color=primary').mark('pl-add')

                    def _rm():
                        for r in t.selected:
                            remove_from_watchlist(user, L, r['Speler'])
                        body.refresh()
                    ui.button(tr('Remove ticked'), on_click=_rm).props('flat no-caps').mark('pl-remove')
                ui.label(tr('Players come from your own roster. Changing a player there changes him here.')) \
                    .classes('text-xs text-gray-400')
    body()


# ── 👥 Shared lists ────────────────────────────────────────────────────────────────────────────────────────────────
@ui.page('/lists/shared')
def shared_page(sl: str = None):
    apply_theme()
    user = require_login()
    if not user:
        return
    render_sidebar(user, '/lists')
    page_title('/lists/shared')
    hub_tabs(LISTS_TABS, '/lists/shared')
    st = {'id': int(sl) if sl and str(sl).isdigit() else None, 'busy': False}

    @ui.refreshable
    def body():
        mine = shared_lists_for(user)
        ids = [L['id'] for L in mine]
        if st['id'] not in ids:
            st['id'] = ids[0] if ids else None
        with ui.row().classes('w-full gap-4 items-start').style('flex-wrap: wrap;'):
            with ui.element('div').style('flex: 1 1 260px; max-width: 340px;'), \
                    tt_card('👥 ' + tr('Shared lists'), tr('together, up to {} people').format(SHARED_MAX), classes='w-full'):
                for L in mine:
                    list_row(L['name'], L['n'], on=L['id'] == st['id'],
                             sub=tr('{} · {} of {} people').format(L['owner'], len(L['members']), SHARED_MAX),
                             on_click=lambda i=L['id']: (st.update(id=i), body.refresh())).mark(f"sl-list-{L['id']}")
                new = ui.input(tr('New shared list')).props('dense outlined').classes('w-full mt-2').mark('sl-new-name')

                def _new():
                    lid = create_shared_list(user, new.value)
                    if lid:
                        st['id'] = lid
                        body.refresh()
                    else:
                        ui.notify(tr('Give it a name you don\'t use yet.'), type='warning')
                ui.button('+ ' + tr('New shared list'), on_click=_new).props('outline no-caps').classes('w-full').mark('sl-new')
            with ui.column().classes('gap-4').style('flex: 999 1 560px; min-width: 0;'):
                if not st['id']:
                    with ui.card().classes('w-full'):
                        ui.label(tr('No shared lists yet. Make one on the left, or share one of your watchlists.')) \
                            .classes('text-gray-400')
                    return
                L = next(x for x in mine if x['id'] == st['id'])
                members_card(L)
                players_card(L)

    def members_card(L):
        owner = L['role'] == 'owner'
        with ui.card().classes('w-full'):
            with ui.row().classes('w-full items-center gap-2').style('flex-wrap: wrap;'):
                ui.label(L['name']).classes('text-xl font-bold')
                ui.label(tr('shared roster: its own copy of each player')).classes('text-sm text-gray-400')
                ui.element('div').classes('grow')
                ui.badge(f"{len(L['members'])} / {SHARED_MAX} {tr('people')}").props('color=amber text-color=black')
            with ui.row().classes('gap-2').style('flex-wrap: wrap;'):
                for u, role in L['members']:
                    with ui.row().classes('items-center gap-1 px-3 py-1 rounded-full') \
                            .style('border: 1px solid ' + ('#F6C510' if role == 'owner' else '#33465C') + ';'):
                        ui.label(f"{u} · {tr(role)}").classes('text-sm')
                        if (owner and role != 'owner') or (not owner and u.lower() == str(user).lower()):
                            ui.button('✕', on_click=lambda u=u: _remove(L, u)).props('flat dense round size=xs') \
                                .mark(f'sl-rm-{u}')
            if owner:
                left = SHARED_MAX - len(L['members'])
                with ui.row().classes('w-full items-end gap-2').style('flex-wrap: wrap;'):
                    inv = ui.input(tr('Invite a Tooltrick user ({} place(s) left)').format(left)) \
                        .props('dense outlined').classes('grow').mark('sl-invite-name')

                    def _inv():
                        ok, msg = add_shared_member(L['id'], user, inv.value)
                        ui.notify(tr('{} is in the list now.').format(msg) if ok else tr(msg),
                                  type='positive' if ok else 'warning')
                        if ok:
                            body.refresh()
                    ui.button(tr('Invite'), on_click=_inv).props('unelevated no-caps color=primary').mark('sl-invite')
                    if left <= 0:
                        inv.disable()

                    def _del():
                        delete_shared_list(L['id'], user)
                        st['id'] = None
                        body.refresh()
                    ui.button(tr('Delete list'), on_click=_del).props('flat no-caps color=negative')

    def _remove(L, who):
        if remove_shared_member(L['id'], user, who):
            if who.lower() == str(user).lower():
                st['id'] = None
            body.refresh()

    def players_card(L):
        players = shared_players(L['id'])
        pmap = {p['Speler']: p for p in players}
        cols = [{'name': c, 'label': tr(lab), 'field': c, 'align': 'left', 'sortable': True}
                for c, lab in [('Speler', 'Player'), ('Positie', 'Pos'), ('Leeftijd', 'Age'), ('dag(en)', 'Days'), ('TSI', 'TSI'),
                               ('Loon', 'Wage'), ('Vorm', 'Form'), ('Conditie', 'Stamina')] + [(s, s) for s in SKILLS]
                + [('changed', 'Last changed')]]
        with ui.card().classes('w-full'):
            with ui.row().classes('w-full gap-2 items-center').style('flex-wrap: wrap;'):
                t = None

                def ticked():
                    return [pmap[r['Speler']] for r in (t.selected if t else []) if r['Speler'] in pmap]
                ui.button(tr('Select all'), on_click=lambda: (t.selected.clear(), t.selected.extend(t.rows), t.update())) \
                    .props('flat dense no-caps').mark('sl-all')
                ui.button(tr('Select none'), on_click=lambda: (t.selected.clear(), t.update())).props('flat dense no-caps')
                ui.element('div').classes('grow')
                ui.button('🧮 ' + tr('Auto-Calculate ticked'), on_click=lambda: calc(L, ticked())) \
                    .props('unelevated no-caps color=primary').mark('sl-calc')
                ui.button('✏️ ' + tr('Change'), on_click=lambda: edit_dialog(L, ticked())).props('outline no-caps') \
                    .mark('sl-edit')
                ui.button('📋 ' + tr('Forum code'), on_click=lambda: forum_dialog(L, ticked() or players)) \
                    .props('outline no-caps').mark('sl-forum')
            t = ui.table(columns=cols, rows=table_rows(players), row_key='Speler', selection='multiple') \
                .classes('w-full').props('flat dense').mark('sl-table')
            add_days_slot(t)
            ui.label(tr('▲ ▼ = changed since the update before · * = wage not updated in the last update (no new wage '
                        'from the Portal / Hattid / HTP)')).classes('text-xs text-gray-400')
            with ui.row().classes('w-full gap-2 items-center').style('flex-wrap: wrap;'):
                ui.button('➕ ' + tr('Copy from my roster'), on_click=lambda: copy_in_dialog(L, pmap)) \
                    .props('outline no-caps').mark('sl-copy-in')
                ui.button('⬇️ ' + tr('Copy ticked to my roster'), on_click=lambda: copy_out(ticked())) \
                    .props('outline no-caps').mark('sl-copy-out')

                def _rm():
                    names = [p['Speler'] for p in ticked()]
                    if names:
                        save_shared_undo(L['id'], user, 'removing players')
                        remove_shared_players(L['id'], user, names)
                        body.refresh()
                ui.button(tr('Remove ticked'), on_click=_rm).props('flat no-caps').mark('sl-remove')
                ui.element('div').classes('grow')
                ui.button('CSV', on_click=lambda: ui.download(shared_csv(shared_players(L['id'])).encode('utf-8'),
                                                              f"{L['name']}.csv")).props('flat no-caps').mark('sl-csv')
                info = shared_undo_info(L['id'])
                if info:
                    lab = tr('↶ Back to before {} ({}, {})').format(tr(info['label']),
                                                                    info['saved_at'][:16].replace('T', ' '), info['saved_by'])

                    def _undo():
                        restore_shared_undo(L['id'], user)
                        ui.notify(tr('The list is back as it was. Pressing ↶ again undoes this.'), type='positive')
                        body.refresh()
                    ui.button(lab, on_click=_undo).props('flat no-caps').mark('sl-undo')
                    ui.button(tr('CSV of that copy'), on_click=lambda: ui.download(
                        shared_csv(info['rows']).encode('utf-8'), f"{L['name']} (kept copy).csv")).props('flat no-caps')

    async def calc(L, rows):
        if not rows:
            ui.notify(tr('Tick the players to calculate first.'), type='warning')
            return
        if st['busy']:
            return
        st['busy'] = True
        save_shared_undo(L['id'], user, 'Auto-Calculate')
        n = 0
        note = ui.notification(tr('🧮 Calculating {} player(s)…').format(len(rows)), spinner=True, timeout=None)
        try:
            from data_layer import get_reference_players_df
            ref = get_reference_players_df()
            out = []
            for i, r in enumerate(rows, 1):
                note.message = tr('🧮 Calculating {} / {}…').format(i, len(rows))
                new, _msg = await run.io_bound(solve_row, r, ref)
                out.append(new)
                n += 1
            put_shared_players(L['id'], user, out)
        finally:
            note.dismiss()
            st['busy'] = False
        ui.notify(tr('✅ {} player(s) calculated. ↶ goes back.').format(n), type='positive')
        body.refresh()

    def edit_dialog(L, rows):
        if len(rows) != 1:
            ui.notify(tr('Tick one player to change.'), type='warning')
            return
        p = dict(rows[0])
        with ui.dialog() as dlg, ui.card().classes('p-4').style('max-width: 640px; width: 100%;'):
            ui.label(f"✏️ {p['Speler']}").classes('text-lg font-bold')
            ins = {}
            with ui.grid(columns=4).classes('w-full gap-2'):
                for k, lab, kind in EDIT_FIELDS:
                    if kind == 'text':
                        ins[k] = ui.input(tr(lab), value=str(p.get(k) or '')).props('dense outlined')
                    else:
                        ins[k] = ui.number(tr(lab), value=p.get(k), step=1 if kind == 'int' else 0.01,
                                           format='%.0f' if kind == 'int' else '%.2f').props('dense outlined') \
                            .mark(f'sl-ed-{k}')

            def _vals():
                d = dict(p)
                for k, el in ins.items():
                    d[k] = el.value
                return {k: v for k, v in d.items() if not str(k).startswith('_')}

            def _save():
                put_shared_players(L['id'], user, [_vals()])
                dlg.close()
                body.refresh()

            async def _calc_one():
                new, msg = await run.io_bound(solve_row, _vals())
                for k, el in ins.items():
                    if new.get(k) is not None and k in SKILLS:
                        el.set_value(round(float(new[k]), 2))
                ui.notify(tr('🧮 Calculated (not saved yet).') + (f' {msg}' if msg else ''), type='info')
            with ui.row().classes('w-full justify-end gap-2 mt-2'):
                ui.button('🧮 ' + tr('Calculate this player'), on_click=_calc_one).props('flat no-caps').mark('sl-ed-calc')
                ui.button(tr('Cancel'), on_click=dlg.close).props('flat no-caps')
                ui.button(tr('Save'), on_click=_save).props('unelevated no-caps color=primary').mark('sl-ed-save')
        dlg.open()

    def copy_in_dialog(L, pmap):
        roster = load_user_db(user)
        rdict = {str(r['Speler']): r for r in roster.to_dict('records')} if roster is not None and len(roster) else {}
        with ui.dialog() as dlg, ui.card().classes('p-4').style('max-width: 520px; width: 100%;'):
            ui.label(tr('Copy players from your roster')).classes('text-lg font-bold')
            ui.label(tr('Your version goes into the list, skills included; everyone in the list sees it.')) \
                .classes('text-sm text-gray-400')
            pick = ui.select(sorted(rdict), multiple=True, with_input=True, label=tr('Players')) \
                .props('dense outlined use-chips').classes('w-full').mark('sl-copy-pick')
            wl = {k: v for k, v in (get_watchlists(user) or {}).items()}
            if wl:
                ui.select(sorted(wl), label=tr('…or a whole watchlist'),
                          on_change=lambda e: pick.set_value(sorted(set(pick.value or []) |
                                                                    {n for n in wl.get(e.value, []) if n in rdict}))) \
                    .props('dense outlined').classes('w-full')

            def _ok():
                names = list(pick.value or [])
                over = [n for n in names if n in pmap]
                if over:
                    save_shared_undo(L['id'], user, 'copying players in')
                n = put_shared_players(L['id'], user, [rdict[n] for n in names])
                dlg.close()
                ui.notify(tr('{} player(s) copied into the list').format(n)
                          + (tr(' ({} replaced their copy in the list)').format(len(over)) if over else '') + '.',
                          type='positive')
                body.refresh()
            with ui.row().classes('w-full justify-end gap-2 mt-2'):
                ui.button(tr('Cancel'), on_click=dlg.close).props('flat no-caps')
                ui.button(tr('Copy'), on_click=_ok).props('unelevated no-caps color=primary').mark('sl-copy-ok')
        dlg.open()

    def copy_out(rows):
        if not rows:
            ui.notify(tr('Tick the players to copy first.'), type='warning')
            return
        roster = load_user_db(user)
        have = set(roster['Speler'].astype(str)) if roster is not None and len(roster) else set()
        clash = [p['Speler'] for p in rows if p['Speler'] in have]

        def _do():
            from page_import import save_import_rows, DB_COLS
            df = pd.DataFrame([{c: p.get(c) for c in DB_COLS if c != 'username'} for p in rows])
            save_import_rows(user, df)
            ui.notify(tr('{} player(s) copied to your roster.').format(len(rows)), type='positive')
        if not clash:
            _do()
            return
        with ui.dialog() as dlg, ui.card().classes('p-4').style('max-width: 480px;'):
            ui.label(tr('Already in your roster: {}').format(', '.join(clash[:10]) + (' …' if len(clash) > 10 else ''))) \
                .classes('font-semibold')
            ui.label(tr('Replace your version with the list\'s? (Your old version goes to the player history.)')) \
                .classes('text-sm text-gray-400')
            with ui.row().classes('w-full justify-end gap-2 mt-2'):
                ui.button(tr('Cancel'), on_click=dlg.close).props('flat no-caps')
                ui.button(tr('Replace'), on_click=lambda: (_do(), dlg.close())).props('unelevated no-caps color=primary') \
                    .mark('sl-copy-out-ok')
        dlg.open()

    def forum_dialog(L, rows):
        with ui.dialog() as dlg, ui.card().classes('p-4').style('max-width: 900px; width: 100%;'):
            ui.label(tr('Forum code: {} player(s)').format(len(rows))).classes('text-lg font-bold')
            box = ui.column().classes('w-full')
            sw = ui.switch(tr('With skills'), value=True)

            def show():
                box.clear()
                with box:
                    markup_block(forum_code(L['name'], rows, skills=sw.value), 'forum code')
            sw.on_value_change(lambda _: show())
            show()
            ui.button(tr('Close'), on_click=dlg.close).props('flat no-caps')
        dlg.open()

    body()