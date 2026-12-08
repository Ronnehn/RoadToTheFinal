"""📤 Send to Tooltrick: a bookmark in the user's browser sends the Hattrick page he is looking at (logged in himself)
to this page. Tooltrick never sees his Hattrick login: the bookmark sends the page's text from his own browser, and
this page only takes it from a hattrick.org page. Nothing is saved until he picks what to do with it."""
import html as _html
import json

from nicegui import ui

from shell import apply_theme, require_login, render_sidebar, tt_card
from data_layer import load_user_db, set_user_pref, roster_player_from_page
import ht_paste as HP
from ht_engine import MATCH_SLOT_POSITIONS

INBOX_PREF = 'ht_inbox'          # the last page sent, for the Auto-Solver to pick up
POSITIONS = [p for ps in MATCH_SLOT_POSITIONS.values() for p in ps]

# Runs on the Hattrick page when the user clicks the bookmark. {ORIGIN} = this Tooltrick's address. It opens (or
# reuses) the Tooltrick tab and hands it the page text once that tab says it's ready; only to this exact address.
BOOKMARKLET = ("javascript:(()=>{const O='{ORIGIN}';"
               # on a Hattrick Portal tab the import opened: hand this page back, then load every player the import
               # still needs with YOUR Portal login (same site, so your own login; Tooltrick never sees it) and send
               # each page back. Three passes: every player once, then the ones that didn't come, then (after his
               # page was opened out of sight once, that makes the Portal fetch him) the last ones: 3 tries at most,
               # and nobody gets his second try before everyone had his first.
               "if(/hattrickportal\\.online$/.test(location.hostname)&&window.opener){const op=window.opener;"
               "op.postMessage({tt:'portal-page',url:location.href,text:document.body.innerText.slice(0,200000)},O);"
               "if(window.__ttBulk)return;window.__ttBulk=1;document.title='\u2026 Tooltrick';"
               "window.addEventListener('message',async e=>{if(e.origin!==O||!e.data||e.data.tt!=='portal-ids')return;"
               "const ids=(e.data.ids||[]).map(Number).filter(x=>x>0).slice(0,500);let n=0;"
               "if(!ids.length){document.title='\u2713 sent to Tooltrick';return;}"
               "const box=document.createElement('div');box.style.cssText='position:absolute;left:-99999px;top:0;width:1000px';"
               "document.body.appendChild(box);"
               "const read=async(u)=>{const r=await fetch(u,{credentials:'include'});const h=await r.text();"
               "const d=document.createElement('div');d.innerHTML=h.replace(/<script[\\s\\S]*?<\\/script>/gi,'');"
               "box.appendChild(d);const t=d.innerText;box.removeChild(d);return t;};"
               "const wake=(id)=>new Promise(res=>{const f=document.createElement('iframe');"
               "f.style.cssText='position:absolute;left:-99999px;width:900px;height:700px';"
               "let k=0;const end=()=>{if(k++)return;f.remove();res();};"
               "f.onload=()=>setTimeout(end,6000);setTimeout(end,25000);"
               "f.src='/Tracker/Player.aspx?playerID='+id;document.body.appendChild(f);});"
               "const one=async(id,k)=>{let t='';"
               "try{t=await read('/Tracker/Player.aspx?playerID='+id);}catch(x){t='';}"
               "if(/Total Skill Index/i.test(t)){op.postMessage({tt:'portal-page',text:t.slice(0,200000)},O);return true;}return false;};"
               "const prog=(d)=>{document.title=d+'/'+ids.length+' \u2192 Tooltrick';"
               "op.postMessage({tt:'portal-progress',done:d,total:ids.length},O);};"
               "let left=ids.slice();for(let k=0;k<3&&left.length;k++){"
               "if(k===2){const w=left.slice();await Promise.all([0,1,2,3].map(async()=>{while(w.length)await wake(w.shift());}));}"
               "const miss=[],q=left.slice();"
               "await Promise.all([0,1,2,3].map(async()=>{while(q.length){const id=q.shift();"
               "if(await one(id,k)){n++;prog(n);}else miss.push(id);}}));left=miss;}"
               "prog(ids.length);""box.remove();document.title='\u2713 '+ids.length+' sent to Tooltrick';});"
               "op.postMessage({tt:'portal-hello'},O);return;}"
               "const d={tt:'hattrick-page',url:location.href,"
               "text:document.body.innerText.slice(0,200000),matches:[]};const seen=new Set();"
               "document.querySelectorAll('a[href*=\"Match.aspx\"]').forEach(a=>{const tr=a.closest('tr');"
               "if(!tr||seen.has(tr)||d.matches.length>=40)return;seen.add(tr);"
               "const ic=[...tr.querySelectorAll('img,[title],i,span')].map(e=>[e.getAttribute('title'),e.getAttribute('alt'),"
               "typeof e.className==='string'?e.className:''].filter(Boolean).join(' ')).filter(Boolean).join(' | ');"
               "d.matches.push({text:tr.innerText.slice(0,500),icons:ic.slice(0,500)});});"
               "const w=window.open(O+'/receive','tooltrick_receive');"
               "if(!w){alert('Allow pop-ups for hattrick.org to send pages to Tooltrick');return;}"
               "window.addEventListener('message',e=>{if(e.origin===O&&e.data==='tt-ready'){w.postMessage(d,O);}});})()")

# On this page: accept a page only from hattrick.org, then tell the Hattrick tab we're ready (a few times, the
# Hattrick tab may still be adding its listener)
RECEIVE_JS = r"""
(() => {
  if (window.__ttRecv) return; window.__ttRecv = true;
  window.addEventListener('message', (e) => {
    if (!/^https:\/\/([a-z0-9-]+\.)*(hattrick\.org|hattrickportal\.online)$/i.test(e.origin)) return;
    const d = e.data || {};
    if (d.tt !== 'hattrick-page' || typeof d.text !== 'string') return;
    window.__ttGot = true;
    const ms = Array.isArray(d.matches) ? d.matches.slice(0, 40).map(m => ({text: String((m || {}).text || '').slice(0, 500),
                                                                          icons: String((m || {}).icons || '').slice(0, 500)})) : [];
    emitEvent('tt_page', {url: String(d.url || ''), text: d.text.slice(0, 200000), matches: ms});
  });
  let n = 0;
  const ping = () => { if (window.__ttGot || !window.opener || n++ > 15) return;
                       try { window.opener.postMessage('tt-ready', '*'); } catch (err) {} setTimeout(ping, 800); };
  ping();
})();
"""


def bookmarklet_for(origin):
    return BOOKMARKLET.replace('{ORIGIN}', origin.rstrip('/'))


def read_page(text):
    """The Hattrick (or Hattrick Portal) page text -> (info, skills, kind). kind: 'player', 'portal' or None."""
    try:
        pinfo = HP.parse_portal(text)       # a Hattrick Portal page ('Total Skill Index (TSI):'; Hattrick's own has 'TSI')
    except Exception:
        pinfo = None
    if pinfo:
        return pinfo, {}, 'portal'
    info = HP.parse_player_page(text)
    if info:
        ab = HP.salary_abroad(info, HP.parse_salaries(text) or {})   # his Salaries tab shows the +20% abroad bonus
        if ab is not None:
            info['foreign'] = ab
        return info, HP.parse_page_skills(text), 'player'
    return {}, {}, None


def read_matches(text, rows=None):
    """His last matches (the rows the bookmark sent, with their type; else from the page text) and where he really
    plays: (matches, analysis, position code or None)."""
    ms = HP.parse_page_matches(rows=rows) if rows else []
    if not ms:
        ms = HP.parse_page_matches(text)
    an = HP.match_position_analysis(ms)
    return ms, an, None


def bookmark_button(container=None, now=False):
    """The '📤 Send to Tooltrick' link to drag to the bookmarks bar (its address is set in the browser, with this
    Tooltrick's own web address). now=True: the page is already connected (e.g. inside a popup), so set it straight
    away instead of with a timer."""
    ui.html('<a class="tt-bm-link" href="#" onclick="return false;" draggable="true" '
            'style="display:inline-block;background:#2F6FB0;color:#fff;font-weight:600;padding:8px 14px;'
            'border-radius:8px;text-decoration:none;cursor:grab;">📤 Send to Tooltrick</a>')
    js = json.dumps(BOOKMARKLET)
    code = (f"document.querySelectorAll('a.tt-bm-link').forEach(a => a.setAttribute('href', {js}.replace('{{ORIGIN}}', "
            f"window.location.origin)));")
    if now:
        ui.run_javascript(code)
    else:
        ui.timer(0.3, lambda: ui.run_javascript(code), once=True)


def to_import_inbox(user, info, kind, text, match_rows):
    """A player sent with the 📤 bookmark also goes to the import in progress (the import page fills in his row when
    you go back to it): wage, TSI, form, stamina, specialty and his position from his matches."""
    if not kind or not (info or {}).get('id'):
        return
    try:
        from page_import import IMPORT_INBOX, inbox_entry
        from data_layer import get_user_pref, set_user_pref
        match_pos = None
        try:
            _ms, an, _ = read_matches(text, match_rows)
            if an:
                from ht_engine import position_from_match
                match_pos = position_from_match(an['main'], info.get('spec'), an['main_text'])
        except Exception:
            pass
        box = dict(get_user_pref(user, IMPORT_INBOX, {}) or {})
        box[str(int(info['id']))] = inbox_entry(info, match_pos)
        if len(box) > 60:                       # (only the latest ones)
            box = dict(list(box.items())[-60:])
        set_user_pref(user, IMPORT_INBOX, box)
    except Exception:
        pass


@ui.page('/receive')
async def receive_page():
    apply_theme()
    user = require_login()
    if not user:
        ui.label('Log in, then click 📤 Send to Tooltrick on the Hattrick page again.').classes('text-sm text-amber-400 w-full text-center') \
            .style('position:absolute; bottom:24px;')
        return
    render_sidebar(user, '/import')
    state = {'info': {}, 'skills': {}, 'kind': None, 'text': '', 'rows': []}

    with ui.column().classes('w-full max-w-3xl mx-auto p-4 gap-3'):
        ui.label('📥 Received from Hattrick').classes('text-2xl font-bold')
        status = ui.label('Waiting for a page… On Hattrick, open a player and click 📤 Send to Tooltrick in your bookmarks bar.') \
            .classes('text-sm text-gray-400')
        body = ui.column().classes('w-full gap-3')

    def show():
        body.clear()
        info, skills, kind = state['info'], state['skills'], state['kind']
        if not kind:
            status.set_text("✗ That page has no player Tooltrick can read. Send a player's own page, with Hattrick in English or Dutch.")
            status.style('color:#F87171;')
            return
        name = info.get('name') or 'this player'
        status.set_text(f"✅ Read just now from {name}'s page. Nothing saved yet.")
        status.style('color:#34D399;')
        df = load_user_db(user)
        on_roster = None
        if not df.empty:
            if info.get('id') and 'PlayerID' in df.columns:
                import pandas as pd
                hit = df[pd.to_numeric(df['PlayerID'], errors='coerce') == int(info['id'])]
                on_roster = hit.iloc[0] if not hit.empty else None
            if on_roster is None and info.get('name'):
                hit = df[df['Speler'].astype(str).str.lower() == str(info['name']).lower()]
                on_roster = hit.iloc[0] if not hit.empty else None
        rows = [('Player', f"{name}" + (f" ({info['id']})" if info.get('id') else '')),
                ('Age', f"{info['age']} years and {info.get('days', 0)} days" if info.get('age') else '–'),
                ('TSI', f"{int(info['tsi']):,}".replace(',', ' ') if info.get('tsi') else '–'),
                ('Wage', (f"€{int(info['wage']):,}/week".replace(',', ' ') + (' (plays abroad)' if info.get('foreign') else ''))
                 if info.get('wage') else '–'),
                ('Form · stamina', f"{info.get('form', '–')} · {info.get('stamina', '–')}"),
                ('Specialty', str(info.get('spec') or '–')),
                ('Experience · leadership', f"{info.get('xp', '–')} · {info.get('leadership', '–')}")]
        if skills:
            rows.append(('Skills (levels)', ' · '.join(f'{k} {v}' for k, v in skills.items())))
        rows.append(('On your roster', f"yes, as {on_roster['Speler']} ({on_roster.get('Positie') or '?'})"
                     if on_roster is not None else 'not yet'))
        with body:
            with tt_card(name):
                ui.html('<table style="width:100%;border-collapse:collapse;font-size:14px">' + ''.join(
                    f'<tr><td style="padding:5px 8px;color:var(--tt-sub,#9FB0C3);width:42%;border-bottom:1px solid var(--tt-oline2,#2A3647)">{a}</td>'
                    f'<td style="padding:5px 8px;border-bottom:1px solid var(--tt-oline2,#2A3647)">{_html.escape(str(b))}</td></tr>' for a, b in rows) + '</table>')
                ms, an, _ = read_matches(state['text'], state['rows'])
                match_pos = None
                if an:
                    from ht_engine import position_from_match
                    match_pos = position_from_match(an['main'], info.get('spec'), an['main_text'])
                    ui.label('📊 Where he plays (last matches)').classes('font-bold mt-2')
                    ui.label('National-team matches count most, league and cup matches next; friendlies are mostly '
                             'training and count little. Longer in the match counts more.').classes('text-xs text-gray-400')
                    summ = ' · '.join(f"{s} {round(sh * 100)}% ("
                                      + ', '.join(f"{n}× {HP.MATCH_TYPE_LABEL.get(k, k)}" for k, n in kd.items()) + ')'
                                      for s, sh, kd in an['rows'])
                    ui.label(f"{summ}  →  {match_pos}").classes('text-sm')
                    ui.html('<style>.tt-mt td{padding:4px 10px 4px 0;vertical-align:top}</style>'
                            '<table class="tt-mt" style="width:100%;border-collapse:collapse;font-size:12px;margin-top:4px">'
                            '<tr style="color:var(--tt-sub,#9FB0C3)"><td>Date</td><td>Match</td><td>Type</td><td>Position</td><td>⭐</td></tr>'
                            + ''.join(f"<tr style='border-top:1px solid var(--tt-oline2,#2A3647)'><td>{m['date'].strftime('%d-%m-%Y')}</td>"
                                      f"<td>{_html.escape(m['teams'])} {m['score']}</td>"
                                      f"<td>{HP.MATCH_TYPE_LABEL.get(m['type'], m['type'])}</td>"
                                      f"<td>{_html.escape(m['pos_text'])} ({m['minutes']}')</td>"
                                      f"<td>{m['stars'] if m['stars'] is not None else ''}</td></tr>" for m in ms)
                            + '</table>')
                    if not state['rows']:
                        ui.label('Match types unknown (pasted text or an older bookmark): weekend matches count as '
                                 'league. Drag the button from the Import page again to get the types.').classes('text-xs text-amber-400')
                roster_pos = (on_roster.get('Positie') or None) if on_roster is not None else None
                default_pos = match_pos or roster_pos
                pos_label = ('His position' + (f' (his matches say {match_pos})' if match_pos else '')
                             + ('' if on_roster is not None else ', needed to add him'))
                pos_sel = ui.select(POSITIONS, value=default_pos if default_pos in POSITIONS else None,
                                    label=pos_label).classes('w-80')
                note = ui.label('').classes('text-sm')
                with ui.row().classes('gap-2 flex-wrap'):
                    def to_solver():
                        set_user_pref(user, INBOX_PREF, {'text': state['text'], 'name': info.get('name'), 'id': info.get('id')})
                        ui.navigate.to('/autosolver?inbox=1')

                    def to_roster():
                        newpos = pos_sel.value if pos_sel.value and pos_sel.value != roster_pos else None
                        res = roster_player_from_page(user, info, skills, newpos)
                        if res[0] is None:
                            note.set_text('✗ ' + res[1]); note.style('color:#F87171;')
                            return
                        what, who = res
                        moved = f" (position {roster_pos} → {newpos})" if what == 'updated' and newpos else ''
                        note.set_text(f"✓ {who} {'added to' if what == 'added' else 'updated on'} your roster{moved}")
                        note.style('color:#34D399;')
                    ui.button('🧮 Open in the Auto-Solver', on_click=to_solver).props('unelevated no-caps color=primary')
                    ui.button('➕ Update on my roster' if on_roster is not None else '➕ Add to my roster',
                              on_click=to_roster).props('outline no-caps')
                ui.label('Send another page any time: this tab picks it up.').classes('text-xs text-gray-400')
                missing = [lab for key, lab in (('form', 'form'), ('stamina', 'stamina'), ('tsi', 'TSI'), ('wage', 'wage'),
                                                ('age', 'age')) if info.get(key) is None]
                if missing:
                    ui.label(f"Not found on the page: {', '.join(missing)}. Open “What Tooltrick received” below and "
                             f"send that text to the app's maker.").classes('text-xs text-amber-400')
                with ui.expansion('What Tooltrick received').props('dense header-class="text-xs"').classes('w-full'):
                    ui.textarea(value=state['text'][:6000]).props('readonly outlined dense input-style="max-height:200px"') \
                        .classes('w-full').style('font-family:monospace; font-size:11px;')

    def got(e):
        text = str((e.args or {}).get('text') or '')
        state['text'] = text
        state['rows'] = [r for r in ((e.args or {}).get('matches') or []) if isinstance(r, dict)][:40]
        state['info'], state['skills'], state['kind'] = read_page(text)
        show()
        to_import_inbox(user, state['info'], state['kind'], text, state['rows'])

    ui.on('tt_page', got)
    await ui.context.client.connected()
    ui.run_javascript(RECEIVE_JS)