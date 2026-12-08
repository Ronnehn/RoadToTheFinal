import json
import re
from contextlib import contextmanager
from pathlib import Path
from nicegui import ui, app
from data_layer import (
    verify_user, record_login, get_db_connection,
    DB_STATUS,
)
import i18n
from i18n import tr
i18n.install()   # English / Dutch: translates every text on its way to the browser

# Notifications: small toasts in the top-right corner that you can click through, gone after a few seconds. They were
# big bars at the bottom of the screen, right over the Save / Auto-calculate buttons (import dialog) and the tables.
_tt_notify = ui.notify


def _tt_toast(message, *args, **kw):
    if kw.get('position', 'bottom') == 'bottom':
        kw['position'] = 'top-right'
    cap = {'negative': 7000, 'warning': 6000}.get(kw.get('type'), 3500)
    kw['timeout'] = min(int(kw.get('timeout') or cap), cap)
    kw['multi_line'] = False
    kw['classes'] = (str(kw.get('classes', '')) + ' tt-toast').strip()
    return _tt_notify(message, *args, **kw)


ui.notify = _tt_toast

# Accent color: muted steel-blue — used only for buttons/highlights/borders,
# never for body text, so it can't clash or read as an odd hue against the
# dark background regardless of monitor/rendering.
APP_VERSION = '3.1.0'   # shown under the logo and on the login page (3.0.0 Nov 30, 3.1.0 Dec 3 2026)
ACCENT = '#2F6EA8'        # v2.9 blue: buttons, borders, highlights
ACCENT_DARK = '#1F4A75'   # deep blue: menu, page headers, card headers
NAVY = '#0C2036'          # darkest blue (bottom of the gradients)
GOLD = '#F6C510'          # gold accent: logo, the page you are on, switches
FORM_GREEN = '#4E8A5B'    # form / stamina bars
ACCENT_SOFT = 'rgba(47, 110, 168, 0.18)'


def _ic(d):
    return ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            'stroke-linejoin="round" width="17" height="17">' + d + '</svg>')


# Line icons for the menu and the page headers (one per page)
ICONS = {
    '/import': _ic('<path d="M12 3v12"/><path d="M7 10l5 5 5-5"/><path d="M4 19h16"/>'),
    '/': _ic('<path d="M4 6h10"/><path d="M18 6h2"/><circle cx="16" cy="6" r="2"/><path d="M4 12h4"/><path d="M12 12h8"/>'
             '<circle cx="10" cy="12" r="2"/><path d="M4 18h12"/><circle cx="18" cy="18" r="2"/>'),
    '/autosolver': _ic('<path d="M4 20L15 9"/><path d="M15 4v3"/><path d="M15 11v3"/><path d="M19 9h-3"/><path d="M14 9h-3"/>'
                       '<path d="M18 5l-1.5 1.5"/><path d="M18 13l-1.5-1.5"/>'),
    '/training': _ic('<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>'),
    '/roster': _ic('<circle cx="9" cy="8" r="3.2"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6"/><circle cx="17" cy="9" r="2.5"/>'
                   '<path d="M16 14c2.8 0 5 2.2 5 5"/>'),
    '/reference': _ic('<ellipse cx="12" cy="5.5" rx="7.5" ry="2.8"/><path d="M4.5 5.5v13c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8v-13"/>'
                      '<path d="M4.5 12c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8"/>'),
    '/lineup': _ic('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 12h18"/><circle cx="12" cy="12" r="2.6"/>'
                   '<path d="M8 4v3h8V4"/><path d="M8 20v-3h8v3"/>'),
    '/predictor': _ic('<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/><circle cx="12" cy="12" r="1" fill="currentColor"/>'),
    '/tstc': _ic('<path d="M3 12h4l2.5-6 4 12 2.5-6H21"/>'),
    '/boxplot': _ic('<path d="M4 20h16"/><path d="M7 16V9"/><rect x="5" y="10" width="4" height="4" rx=".5"/><path d="M12 17V5"/>'
                    '<rect x="10" y="7" width="4" height="6" rx=".5"/><path d="M17 15V8"/><rect x="15" y="10" width="4" height="3" rx=".5"/>'),
    '/config': _ic('<path d="M5 21V4"/><path d="M5 4h11l-2 4 2 4H5"/>'),
    '/users': _ic('<circle cx="12" cy="8" r="3.5"/><path d="M5 20c0-3.9 3.1-7 7-7s7 3.1 7 7"/>'),
    'manuals': _ic('<path d="M4 5.5C4 4.7 4.7 4 5.5 4H11v16H5.5c-.8 0-1.5-.7-1.5-1.5z"/><path d="M20 5.5c0-.8-.7-1.5-1.5-1.5H13v16h5.5'
                   'c.8 0 1.5-.7 1.5-1.5z"/>'),
}


def logo_svg(size=46, uid='m'):
    """The Tooltrick logo: the gold T on a blue tactics board (an X, an O and a dotted gold run between them)."""
    return f'''<svg width="{size}" height="{size}" viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg" style="display:block">
<defs><linearGradient id="bd{uid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2a5d8f"/><stop offset="1" stop-color="#0c2036"/></linearGradient>
<linearGradient id="gd{uid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffe066"/><stop offset="1" stop-color="#e0a300"/></linearGradient></defs>
<rect x="2" y="2" width="60" height="60" rx="15" fill="url(#bd{uid})" stroke="url(#gd{uid})" stroke-width="3"/>
<g stroke="rgba(255,255,255,.22)" stroke-width="1.4" fill="none"><line x1="3.5" y1="40" x2="60.5" y2="40"/><path d="M24 62v-7a8 8 0 0 1 16 0v7"/></g>
<g stroke="rgba(255,255,255,.55)" stroke-width="2.6" stroke-linecap="round"><path d="M9 47l5 5M14 47l-5 5"/></g>
<circle cx="53" cy="49.5" r="3.6" fill="none" stroke="rgba(255,255,255,.55)" stroke-width="2.4"/>
<path d="M15 45C20 31 43 30 49.5 45" fill="none" stroke="#f6c510" stroke-width="2.4" stroke-linecap="round" stroke-dasharray="1 4.2"/>
<path d="M46.5 42.5l3 3 1.5-4" fill="none" stroke="#f6c510" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
<path d="M15 12h34v9H37.5v19h-11V21H15z" fill="#0c2036" opacity=".45" transform="translate(1.2 1.6)"/>
<path d="M15 12h34v9H37.5v19h-11V21H15z" fill="url(#gd{uid})"/>
<path d="M15 12h34v3H15z" fill="#fff" opacity=".28"/></svg>'''


WORDMARK = ('<span style="font-family:Oswald,sans-serif;font-weight:700;letter-spacing:.06em;color:var(--tt-white,#FFFFFF)">TOOL</span>'
            '<span style="font-family:Oswald,sans-serif;font-weight:700;letter-spacing:.06em;color:#F6C510">TRICK</span>')

# The faint pitch and formulas drawn on the page headers
CHALK_SVG = ('<svg class="tt-chalk" viewBox="0 0 1200 200" preserveAspectRatio="xMaxYMid slice" xmlns="http://www.w3.org/2000/svg">'
             '<g fill="none" stroke="rgba(255,255,255,.09)" stroke-width="2"><rect x="30" y="14" width="1140" height="172" rx="4"/>'
             '<line x1="760" y1="14" x2="760" y2="186"/><circle cx="760" cy="100" r="40"/><rect x="1060" y="55" width="110" height="90"/>'
             '<path d="M840 60 q120 -50 230 15" stroke-dasharray="8 7" stroke="rgba(246,197,16,.30)"/></g>'
             '<g font-family="Oswald,sans-serif" fill="rgba(255,255,255,.09)" font-size="24">'
             '<text x="860" y="44">TSI = S² · √form</text><text x="980" y="176">a³/(a³+b³)</text><text x="560" y="176">wage = main + ½·rest</text>'
             '<text x="1080" y="44">5-5-5</text><text x="620" y="56">×1.199</text></g></svg>')

FONT_CSS = ('<style>'
    + ''.join(f"@font-face{{font-family:'{fam}';font-style:normal;font-weight:{w};font-display:swap;"
              f"src:url(/tt-fonts/{fam.lower()}-latin-{w}-normal.woff2) format('woff2');"
              "unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}"
              f"@font-face{{font-family:'{fam}';font-style:normal;font-weight:{w};font-display:swap;"
              f"src:url(/tt-fonts/{fam.lower()}-latin-ext-{w}-normal.woff2) format('woff2');"
              "unicode-range:U+0100-02AF,U+0304,U+0308,U+0329,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF}"
              for fam, ws in (('Oswald', (500, 600, 700)), ('Barlow', (400, 500, 600, 700))) for w in ws)
    + '</style>')
# fonts are served from the "fonts" folder next to the app files (no outside requests)
FONT_DIR = Path(__file__).parent / 'fonts'
if FONT_DIR.is_dir():
    app.add_static_files('/tt-fonts', str(FONT_DIR))

# v2.9 look: deep-blue menu and headers, gold accents, Oswald titles and Barlow text
BLUE_CSS = ('<style>'
    'body, .q-field__native, .q-field__input, .q-btn, .q-item, .q-table { font-family: Barlow, Roboto, "Segoe UI", sans-serif !important; }'
    '.q-card { background-color: #19202A !important; border: 1px solid #283242 !important; border-radius: 12px !important;'
    '  box-shadow: 0 1px 2px rgba(0,0,0,.25), 0 6px 18px rgba(0,0,0,.18) !important; }'
    '.q-table { background-color: #19202A !important; } .q-table th { font-family: Oswald, sans-serif !important; letter-spacing: .06em;'
    '  text-transform: uppercase; font-size: 12px !important; color: var(--tt-mute,#8FA3BA) !important; }'
    '.q-field--outlined .q-field__control:before { border-color: var(--tt-oline3,#33465C) !important; }'
    '.q-field--outlined:hover .q-field__control:before { border-color: #2F6EA8 !important; }'
    '.q-btn { font-weight: 600; } .q-btn.bg-primary { background: linear-gradient(180deg,#3577B4,#2F6EA8) !important; }'
    # card header strip (tt_card / player_card)
    '.tt-chead { background: linear-gradient(120deg, #1C2838 0%, #25374D 100%) !important; position: relative; overflow: hidden;'
    '  border-bottom: 2px solid rgba(246,197,16,.45); }'
    '.tt-chead:after { content: ""; position: absolute; right: -34px; top: -44px; width: 130px; height: 130px; border-radius: 50%;'
    '  border: 2px solid rgba(255,255,255,.07); pointer-events: none; }'
    '.tt-ctitle { font-family: Oswald, sans-serif !important; font-weight: 600 !important; font-size: 17px !important;'
    '  letter-spacing: .02em !important; text-transform: none !important; color: var(--tt-white,#FFFFFF); }'
    '.tt-card { border: 1px solid #283242 !important; }'
    # v2.9.1 soft denim: calmer, greyer blue; the page background a touch bluer than black
    'body, .q-layout, .q-page-container { background-color: #12161D !important; }'
    # page header (hero)
    '.tt-hero { position: relative; overflow: hidden; border-radius: 16px; padding: 16px 24px 16px; margin-bottom: 14px; color: #fff;'
    '  background: radial-gradient(ellipse at 75% 15%, rgba(255,255,255,.07), transparent 60%), linear-gradient(135deg, #2B4766, #18263A);'
    '  box-shadow: 0 6px 20px rgba(0,0,0,.28); border: 1px solid rgba(255,255,255,.06); }'
    '.tt-hero .tt-chalk { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }'
    '.tt-hero > * { position: relative; }'
    '.tt-kicker { font-size: 12.5px; font-weight: 600; color: var(--tt-sub,#B7CCE3); letter-spacing: .04em; }'
    '.tt-badge { width: 42px; height: 42px; border-radius: 50%; background: #F6C510; color: #0C2036; display: grid; place-items: center;'
    '  box-shadow: 0 0 0 5px rgba(246,197,16,.22); flex-shrink: 0; } .tt-badge svg { width: 22px; height: 22px; }'
    '.tt-h1 { font-family: Oswald, sans-serif !important; font-weight: 700 !important; font-size: 30px !important; line-height: 1.15;'
    '  letter-spacing: -.005em; color: var(--tt-white,#FFFFFF); }'
    '.tt-goldrule { width: 96px; height: 4px; border-radius: 4px; background: #F6C510; margin: 10px 0 8px; }'
    '.tt-htag { color: #F3E7A6; font-size: 15px; font-weight: 500; max-width: 900px; }'
    '@media (max-height: 820px) { .tt-hero { padding: 12px 20px; } .tt-h1 { font-size: 26px !important; } .tt-goldrule { margin: 7px 0 6px; } }'
    '@media (max-width: 768px) { .tt-h1 { font-size: 24px !important; } .tt-htag { font-size: 13.5px; } .tt-hero { padding: 12px 16px; }'
    '  .tt-chalk text { display: none; } }'
    '@media (max-width: 768px) { .q-card.tt-card { padding: 0 !important; } }'
    # button toggles: deep blue with a gold line under the chosen one
    '.tt-us.q-btn-group { border: 1px solid var(--tt-oline3,#33465C) !important; }'
    '.tt-us .q-btn.bg-ttus { background: #1F4A75 !important; box-shadow: inset 0 -3px 0 #F6C510; }'
    # switches: gold when on
    '.q-toggle__inner--truthy .q-toggle__track { background: #F6C510 !important; opacity: .9 !important; }'
    '.q-toggle__inner--truthy .q-toggle__thumb:after { background: #FFFFFF !important; }'
    '.q-toggle__inner--truthy { color: #F6C510 !important; }'
    '.q-expansion-item { border-radius: 12px !important; }'
    'body .q-btn.tt-goldbtn.tt-goldbtn { background: linear-gradient(180deg, #FFD84A, #F6C510) !important; color: #0C2036 !important;'
    '  min-height: 40px; font-weight: 700; box-shadow: 0 4px 14px rgba(246,197,16,.22); }'
    'body .q-btn.tt-goldbtn.tt-goldbtn .q-icon, body .q-btn.tt-goldbtn.tt-goldbtn .q-btn__content { color: #0C2036 !important; }'
    # stat tiles: a coloured line on top, the number big
    '.tt-tiles.nicegui-grid { grid-template-columns: repeat(2, minmax(0, 1fr)) !important; }'
    '@media (min-width: 900px) { .tt-tiles.nicegui-grid { grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)) !important; } }'
    '.tt-tile { background: var(--tt-oinner2,#1B2230); border: 1px solid var(--tt-oline2,#2A3647); border-top: 4px solid #24782E; border-radius: 12px;'
    '  padding: 10px 14px 12px; box-shadow: 0 1px 2px rgba(0,0,0,.2), 0 4px 14px rgba(0,0,0,.12); min-width: 0; }'
    '.tt-tile:nth-child(even) { border-top-color: #F6C510; }'
    '.tt-tile .text-sm.font-semibold, .tt-tilev { font-family: Oswald, sans-serif !important; font-size: 22px !important;'
    '  font-weight: 600 !important; line-height: 1.25; }'
    # Auto-Solver: one option on the left, the list of options on the right
    '.tt-as-res.nicegui-grid { grid-template-columns: minmax(0, 1fr) !important; }'
    '@media (min-width: 1100px) { .tt-as-res.nicegui-grid { grid-template-columns: minmax(0, 1.55fr) minmax(0, 1fr) !important; } }'
    '@media (min-width: 1100px) { .tt-optcol { position: sticky; top: 12px; } }'
    '.tt-optlist-h { font-family: Oswald, sans-serif; font-weight: 600; font-size: 15px; letter-spacing: .08em; text-transform: uppercase; color: var(--tt-sub,#9FB0C3); }'
    '.tt-optitem { border: 1px solid var(--tt-oline2,#2A3647); border-radius: 10px; padding: 9px 12px; transition: border-color .15s, background .15s; }'
    '.tt-optitem:hover { border-color: #3A5068; background: rgba(255,255,255,.03); }'
    '.tt-optitem-on { border-color: #F6C510 !important; box-shadow: 0 0 0 2px rgba(246,197,16,.18); }'
    '.tt-optnum { width: 26px; height: 26px; border-radius: 50%; background: #24312A; color: #CFE3CC; display: grid; place-items: center;'
    '  font-family: Oswald, sans-serif; font-weight: 700; font-size: 13px; flex-shrink: 0; }'
    '.tt-optitem-on .tt-optnum { background: #F6C510; color: #0C2036; }'
    '.tt-optstar { margin-left: auto; color: #F6C510; font-size: 15px; letter-spacing: 1px; flex-shrink: 0; cursor: help; }'
    '.tt-optt { line-height: 1.25; } .tt-opts { line-height: 1.25; }'
    '.q-card.tt-hidecard { display: none !important; }'
    # solver diagnostics tiles: label on top (one line), the number big, details small
    '.tt-tiles.nicegui-grid { align-items: stretch !important; }'
    '.tt-dlab { font-size: 12px; font-weight: 600; color: var(--tt-sub,#9FB0C3); text-transform: uppercase; letter-spacing: .06em;'
    '  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%; }'
    '.tt-dval { font-family: Oswald, sans-serif !important; font-size: 28px !important; font-weight: 600 !important; color: var(--tt-white,#FFFFFF);'
    '  line-height: 1.2; margin: 2px 0 2px; }'
    '.tt-dsub { font-size: 12.5px; color: var(--tt-sub,#9FB0C3); line-height: 1.35; }'
    '.tt-dgold { color: #F6C510 !important; font-weight: 600; }'
    '.tt-pbar { background: var(--tt-oinner,#19202B); border: 1px solid var(--tt-oline2,#2A3647); border-radius: 12px; padding: 10px 14px; }'
    # pills in the page header (quick switches)
    '.q-btn.tt-pill { border: 1px solid rgba(255,255,255,.35) !important; border-radius: 999px !important; color: #FFFFFF !important;'
    '  background: transparent !important; padding: 0 14px; min-height: 32px; font-weight: 500; font-size: 14px; }'
    '.q-btn.tt-pill:hover { border-color: #F6C510 !important; }'
    '.q-btn.tt-pill.tt-pill-on { background: #F6C510 !important; border-color: #F6C510 !important; color: #0C2036 !important; font-weight: 600; }'
    # forms with the label above the box (title case, not inside the box)
    '.tt-ftop .q-field { padding-top: 21px; }'
    '.tt-ftop .q-field:not(.q-textarea):not(.q-select--multiple) .q-field__label,'
    '.tt-ftop .q-field:not(.q-textarea):not(.q-select--multiple).q-field--float .q-field__label { top: -21px !important; left: -14px !important; transform: none !important;'
    '  font-size: 12.5px !important; text-transform: none !important; letter-spacing: 0 !important; color: var(--tt-sub,#9FB0C3) !important;'
    '  font-weight: 500 !important; overflow: visible; }'
    '.tt-ftop .q-field:not(.q-textarea):not(.q-select--multiple).q-field--labeled .q-field__native,'
    '.tt-ftop .q-field:not(.q-textarea):not(.q-select--multiple).q-field--labeled .q-field__input { padding-top: 0 !important; min-height: 40px !important; }'
    '.tt-ftop .q-field:not(.q-textarea):not(.q-select--multiple) .q-field__control,'
    '.tt-ftop .q-field:not(.q-textarea):not(.q-select--multiple) .q-field__marginal { height: 40px !important; min-height: 40px !important; }'
    '.tt-ftop .q-field__control { border-radius: 8px !important; background: var(--tt-line,#1F2733) !important; }'
    '.tt-ftop .q-field--outlined .q-field__control:before { border-color: var(--tt-oline3,#33465C) !important; border-radius: 8px !important; }'
    '.tt-ftop .q-field__control-container, .tt-ftop .q-field__control { overflow: visible !important; }'
    '.q-btn.tt-ghost { border: 1px solid #3A4B60 !important; color: #E7EEF6 !important; background: transparent !important; }'
    '.q-btn.tt-ghost:hover { border-color: #F6C510 !important; }'
    '.tt-cbadge { width: 28px; height: 28px; border-radius: 50%; background: #F6C510; display: inline-grid; place-items: center;'
    '  font-size: 14px; flex-shrink: 0; color: #0C2036; }'
    # labels above the boxes everywhere (not in the lineup slots, tables or the compact skill boxes)
    'body .q-field--labeled:not(.q-textarea):not(.q-select--multiple):not(.tt-slot .q-field):not(.q-table .q-field):not(.tt-flabel-in .q-field) { padding-top: 21px; }'
    'body .q-field--labeled:not(.q-textarea):not(.q-select--multiple):not(.tt-slot .q-field):not(.q-table .q-field):not(.tt-flabel-in .q-field) .q-field__label {'
    '  top: -21px !important; left: -14px !important; transform: none !important; font-size: 12.5px !important;'
    '  text-transform: none !important; letter-spacing: 0 !important; color: var(--tt-sub,#9FB0C3) !important; font-weight: 500 !important;'
    '  max-width: none !important; overflow: visible; }'
    'body .q-field--labeled:not(.q-textarea):not(.q-select--multiple):not(.tt-slot .q-field):not(.q-table .q-field):not(.tt-flabel-in .q-field) .q-field__native,'
    'body .q-field--labeled:not(.q-textarea):not(.q-select--multiple):not(.tt-slot .q-field):not(.q-table .q-field):not(.tt-flabel-in .q-field) .q-field__input,'
    'body .q-field--labeled:not(.q-textarea):not(.q-select--multiple):not(.tt-slot .q-field):not(.q-table .q-field):not(.tt-flabel-in .q-field) .q-field__prefix,'
    'body .q-field--labeled:not(.q-textarea):not(.q-select--multiple):not(.tt-slot .q-field):not(.q-table .q-field):not(.tt-flabel-in .q-field) .q-field__suffix'
    '  { padding-top: 0 !important; }'
    'body .q-field--labeled:not(.q-textarea):not(.q-select--multiple):not(.tt-slot .q-field):not(.q-table .q-field):not(.tt-flabel-in .q-field) .q-field__control-container,'
    'body .q-field--labeled:not(.q-textarea):not(.q-select--multiple):not(.tt-slot .q-field):not(.q-table .q-field):not(.tt-flabel-in .q-field) .q-field__control'
    '  { overflow: visible !important; }'
    'body .q-field--outlined .q-field__control { border-radius: 8px !important; }'
    'body .q-field--outlined .q-field__control:before { border-color: var(--tt-oline3,#33465C) !important; border-radius: 8px !important; }'
    'body .q-field--outlined .q-field__control { background: var(--tt-line,#1F2733) !important; }'
    # outline buttons: light text with a quiet border, gold on hover
    '.q-btn--outline { color: #E7EEF6 !important; }'
    '.q-btn--outline:before { border-color: #3A4B60 !important; }'
    '.q-btn--outline:hover:before { border-color: #F6C510 !important; }'
    '.tt-otitle { font-family: Oswald, sans-serif; font-weight: 600 !important; font-size: 17px; letter-spacing: .02em;'
    '  border-bottom: 2px solid rgba(246,197,16,.55); }'
    '</style>')


# 3.0 (Nov 2026): one look on every page, loaded last so it wins over the older layers above: dark ground, flat cards
# with a plain title line, compact 38px boxes with the label above, quiet outline buttons (gold only for the main
# action), blue switches and selected toggles, the same table header everywhere.
TT3_GLOBAL_CSS = """<style>
body, .q-layout, .q-page-container, .nicegui-content { background-color: var(--tt-bg,#0E1117) !important; }
body .q-card { background: var(--tt-card,#151A23) !important; border: 1px solid var(--tt-line,#1F2733) !important; border-radius: 12px !important; box-shadow: none !important; }
body .tt-card { border: 1px solid var(--tt-line,#1F2733) !important; }
body .tt-chead { background: transparent !important; border-bottom: 1px solid var(--tt-line,#1F2733) !important; padding-top: 14px !important; padding-bottom: 10px !important; }
body .tt-chead:after { display: none !important; }
body .tt-ctitle { font-family: Barlow, sans-serif !important; font-weight: 700 !important; font-size: 15px !important; letter-spacing: 0 !important; color: var(--tt-tx2,#FAFAFA) !important; }
body .tt-cbadge { display: none !important; }
body .tt-otitle { border-bottom: 0 !important; font-family: Barlow, sans-serif; font-size: 15px; font-weight: 700 !important; }
/* boxes: 38px, dark, a thin border, label above */
body .q-field__control { background: var(--tt-bg,#0E1117) !important; box-shadow: none !important; border-radius: 8px !important; }
body .q-field--outlined .q-field__control:before { border: 1px solid var(--tt-line2,#2C3444) !important; border-radius: 8px !important; }
body .q-field--outlined:hover .q-field__control:before { border-color: #6AA3D6 !important; }
body .q-field.q-field--focused .q-field__control { box-shadow: 0 0 0 2px rgba(106,163,214,.35) !important; }
body .q-field--outlined.q-field--focused .q-field__control:after { border: 1px solid #6AA3D6 !important; border-radius: 8px !important; }
body .q-field:not(.q-textarea):not(.q-select--multiple) .q-field__control,
body .q-field:not(.q-textarea):not(.q-select--multiple) .q-field__marginal { height: 38px !important; min-height: 38px !important; }
body .q-field:not(.q-textarea):not(.q-select--multiple).q-field--labeled .q-field__native,
body .q-field:not(.q-textarea):not(.q-select--multiple).q-field--labeled .q-field__input { min-height: 38px !important; }
body .q-field__native, body .q-field__input { font-size: 14px !important; font-weight: 500 !important; color: var(--tt-tx,#E6EDF5) !important; }
body .q-field__label { color: var(--tt-sub,#9FB0C3) !important; font-weight: 600 !important; font-size: 12px !important; letter-spacing: .02em !important; text-transform: none !important; }
body .q-textarea .q-field__control { background: var(--tt-bg,#0E1117) !important; }
/* buttons: no capitals; default = quiet outline; gold only where a page marks its main action */
body .q-btn { text-transform: none !important; border-radius: 8px !important; font-weight: 600 !important; letter-spacing: 0 !important; }
body .q-btn.bg-primary:not(.tt-goldbtn) { --q-primary: transparent; background: transparent !important; color: var(--tt-tx,#E6EDF5) !important; box-shadow: inset 0 0 0 1px var(--tt-line3,#3A3F52) !important; }
body .q-btn.bg-primary:not(.tt-goldbtn):hover { box-shadow: inset 0 0 0 1px #6AA3D6 !important; }
body .q-btn--outline:before { border-color: var(--tt-line3,#3A3F52) !important; }
body .q-btn--outline:hover:before { border-color: #6AA3D6 !important; }
body .q-btn.tt-ghost:hover { border-color: #6AA3D6 !important; }
body .q-btn.tt-goldbtn.tt-goldbtn { background: #F6C510 !important; color: var(--tt-bg,#0E1117) !important; box-shadow: none !important; }
/* buttons that still paint themselves the old blue (inline style): the quiet outline too */
body .q-btn[style*="2F6EA8"], body .q-btn[style*="2f6ea8"], body .q-btn[style*="47, 110, 168"] { --q-primary: transparent;
  background: transparent !important; background-color: transparent !important; color: var(--tt-tx,#E6EDF5) !important; box-shadow: inset 0 0 0 1px var(--tt-line3,#3A3F52) !important; }
/* toggles (button groups) and switches: blue */
body .tt-us.q-btn-group { border: 1px solid var(--tt-line2,#2C3444) !important; border-radius: 8px !important; }
body .tt-us .q-btn { background: var(--tt-bg,#0E1117) !important; color: var(--tt-tx3,#C9D4E0) !important; }
body .tt-us .q-btn.bg-ttus { background: rgba(106,163,214,.22) !important; color: #FFFFFF !important; box-shadow: inset 0 0 0 1px #6AA3D6 !important; }
body .q-toggle__inner--truthy .q-toggle__track { background: #6AA3D6 !important; opacity: .9 !important; }
body .q-toggle__inner--truthy { color: #6AA3D6 !important; }
body .q-checkbox__inner--truthy .q-checkbox__bg { background: #6AA3D6 !important; border-color: #6AA3D6 !important; }
/* tables */
body .q-table, body .q-table__card { background: var(--tt-card,#151A23) !important; color: var(--tt-tx,#E6EDF5) !important; box-shadow: none !important; }
body .q-table th { font-family: Barlow, sans-serif !important; font-size: 11px !important; font-weight: 700 !important; letter-spacing: .05em !important;
  text-transform: uppercase !important; color: var(--tt-sub,#9FB0C3) !important; background: var(--tt-inner,#121721) !important; }
body .q-table td, body .q-table th { border-color: var(--tt-line,#1F2733) !important; }
/* upload boxes and fold-outs */
body .q-uploader { background: var(--tt-bg,#0E1117) !important; border: 1px dashed var(--tt-line2,#2C3444) !important; border-radius: 12px !important; box-shadow: none !important; }
body .q-uploader__header { background: var(--tt-card,#151A23) !important; }
body .q-uploader__list { background: var(--tt-bg,#0E1117) !important; }
body .q-expansion-item { border: 1px solid var(--tt-line,#1F2733); border-radius: 12px !important; background: var(--tt-inner,#121721); }
/* section labels inside cards and stat tiles */
body .tt-tile { background: var(--tt-card,#151A23) !important; border: 1px solid var(--tt-line,#1F2733) !important; border-top: 3px solid #6AA3D6 !important; box-shadow: none !important; }
body .tt-tile:nth-child(even) { border-top-color: var(--tt-wage,#B9A7F5) !important; }
body .q-menu, body .q-dialog .q-card { background: var(--tt-card,#151A23) !important; border: 1px solid var(--tt-line,#1F2733) !important; }
/* tab bar under the page title (3.0): one gold tab for where you are */
.tt3-tabs { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 6px; border-radius: 12px; background: var(--tt-card,#151A23); border: 1px solid var(--tt-line,#1F2733); margin-bottom: 16px; }
body .tt3-tabs .q-btn, body .tt3-tabs .q-btn.text-primary { min-height: 40px; padding: 0 16px; border-radius: 9px !important; color: var(--tt-tx,#E6EDF5) !important;
  background: transparent !important; box-shadow: none !important; font-size: 14px; font-weight: 600; }
body .tt3-tabs .q-btn:hover { background: var(--tt-track,#1C2230) !important; }
body .tt3-tabs .q-btn.tt3-tab-on, body .tt3-tabs .q-btn.tt3-tab-on.text-white { background: #F6C510 !important; color: var(--tt-bg,#0E1117) !important; font-weight: 700 !important; }
body .tt3-tabs .q-btn .q-btn__content { justify-content: center !important; }
.tt3-tabs .tt3-tabnote { margin-left: auto; padding-right: 8px; font-size: 12px; color: var(--tt-mute,#7F8EA3); }
</style>"""


def form_stamina_color(v):
    """Form / stamina colour by level (same in every page): 1 red, 2 brown, 3-4 orange, 5-6 yellow, 7+ green."""
    lv = int(float(v or 0))
    return ('#B23B3B' if lv <= 1 else '#8B5A2B' if lv == 2 else '#D9822B' if lv <= 4
            else '#C9A227' if lv <= 6 else FORM_GREEN)

DARK_CSS = f'''
<style>
body {{ background-color: var(--tt-bg,#0E1117) !important; color: var(--tt-tx2,#FAFAFA) !important; }}
.nicegui-content {{ background-color: var(--tt-bg,#0E1117); }}
.q-card {{ background-color: var(--tt-ocard,#1C1C24) !important; border: 1px solid var(--tt-oline,#3B3B4D) !important; }}
.q-field__control {{ background-color: var(--tt-ofield,#262730) !important; border-radius: 8px !important; }}
.q-field__native, .q-field__input {{ font-size: 15px !important; font-weight: 500 !important; }}
.q-field__label {{ font-size: 13px !important; color: #D3D5DC !important; }}
.q-field--outlined .q-field__control:before {{ border-color: var(--tt-oline,#3B3B4D) !important; }}
.q-table {{ background-color: var(--tt-ocard,#1C1C24) !important; color: var(--tt-tx2,#FAFAFA) !important; }}
.q-table th {{ color: #A6A6B0 !important; }}
.q-btn {{ border-radius: 8px !important; }}
.q-btn--flat {{ justify-content: flex-start !important; }}
.q-btn--flat .q-btn__content {{ justify-content: flex-start !important; }}
.nav-btn .q-btn__content {{ justify-content: flex-start !important; flex-wrap: nowrap !important; }}
.nav-btn {{ height: 40px !important; min-height: 40px !important; }}
.nav-btn .q-btn__content {{ white-space: nowrap !important; overflow: hidden !important; }}
.nav-btn .block {{ overflow: hidden !important; text-overflow: ellipsis !important; white-space: nowrap !important; display: block !important; }}
.q-uploader__header {{ background-color: var(--tt-ofield,#262730) !important; color: var(--tt-tx2,#FAFAFA) !important; }}
.q-uploader {{ background-color: var(--tt-ocard,#1C1C24) !important; border: 1px solid var(--tt-oline,#3B3B4D) !important; border-radius: 8px !important; }}
.q-uploader__list {{ background-color: var(--tt-ocard,#1C1C24) !important; }}
.q-checkbox__label {{ font-size: 14px !important; }}

/* Mobile: hide sidebar by default, show hamburger */
@media (max-width: 768px) {{
  .q-drawer {{ width: 280px !important; }}
  .q-page-container {{ padding-left: 0 !important; }}
  .mobile-hamburger {{ display: flex !important; }}
  .mobile-hide {{ display: none !important; }}
  /* Make tables scrollable horizontally */
  .q-table__container {{ overflow-x: auto !important; }}
  /* Larger touch targets */
  .q-btn {{ min-height: 40px !important; }}
  .q-field {{ margin-bottom: 8px !important; }}
  /* Reduce page padding on mobile */
  .nicegui-content {{ padding: 8px !important; }}
  /* Larger text in cards on mobile */
  .q-card {{ padding: 12px !important; }}
  /* Make number inputs easier to tap */
  .q-field__control {{ min-height: 48px !important; }}
  /* Stack page header */
  .text-3xl {{ font-size: 1.5rem !important; }}
}}
@media (min-width: 769px) {{
  .mobile-hamburger {{ display: none !important; }}
}}
</style>
'''

NAV_PAGES = [
    ('/import', '📥 Import Players'),
    ('/', '⚽ Subskill Estimator'),
    ('/autosolver', '⚡ Subskill Auto-Solver'),
    ('/training', '🏋️ Training Planner'),
    ('/lineup', '📋 Match Ratings & Lineup Calculator'),
    ('/predictor', '🎯 Score Predictor'),
    ('/tstc', '📈 Team Spirit & Confidence'),
    ('/boxplot', '📦 Boxplot (BETA)'),
    ('/config', '🌐 Country Target Skills Config'),
    ('/reference', '🗄️ Reference Player Database'),
    ('/roster', '📊 Roster Overview'),
    ('/lists', '📋 Lists & weekly updates'),
    ('/users', '👥 Account & User Management'),
]


LOGO_SVG = None   # built below, after logo_svg() (the login page logo)
SIDEBAR_LOGO_SVG = f'''
<div style="text-align:center; padding: 4px 0 10px 0;">
  <svg width="44" height="44" viewBox="0 0 250 250" xmlns="http://www.w3.org/2000/svg" style="display:block;margin:0 auto;">
    <circle cx="125" cy="120" r="110" fill="#0E1117" stroke="{ACCENT}" stroke-width="8"/>
    <circle cx="125" cy="120" r="95" fill="none" stroke="#FAFAFA" stroke-width="3" stroke-dasharray="8,8"/>
    <circle cx="125" cy="120" r="80" fill="#1C1C24" stroke="{ACCENT}" stroke-width="3"/>
    <circle cx="125" cy="50" r="24" fill="#FAFAFA"/>
    <path d="M125 35 L133 46 L130 58 L120 58 L117 46 Z" fill="#0E1117"/>
    <path d="M125 35 L125 26 M133 46 L145 42 M130 58 L138 70 M120 58 L112 70 M117 46 L105 42" stroke="#0E1117" stroke-width="2.5"/>
    <g transform="rotate(45, 125, 125)">
       <rect x="117" y="65" width="16" height="110" fill="{ACCENT}" rx="4"/>
       <circle cx="125" cy="65" r="18" fill="{ACCENT}"/>
       <circle cx="125" cy="57" r="10" fill="#1C1C24"/>
       <circle cx="125" cy="175" r="14" fill="{ACCENT}"/>
    </g>
    <g transform="rotate(-45, 125, 125)">
       <rect x="119" y="80" width="12" height="80" fill="#FAFAFA" rx="2"/>
       <path d="M119 80 L125 55 L131 80 Z" fill="{ACCENT}"/>
       <rect x="116" y="160" width="18" height="25" fill="{ACCENT}" rx="3"/>
    </g>
    <rect x="45" y="110" width="35" height="45" fill="#0E1117" stroke="{ACCENT}" stroke-width="2.5" rx="3"/>
    <rect x="50" y="115" width="25" height="10" fill="{ACCENT}"/>
    <rect x="50" y="130" width="6" height="6" fill="#FAFAFA"/>
    <rect x="59" y="130" width="6" height="6" fill="#FAFAFA"/>
    <rect x="68" y="130" width="6" height="6" fill="#FAFAFA"/>
    <rect x="50" y="140" width="6" height="6" fill="#FAFAFA"/>
    <rect x="59" y="140" width="6" height="6" fill="#FAFAFA"/>
    <rect x="68" y="140" width="6" height="6" fill="#FAFAFA"/>
    <rect x="170" y="110" width="35" height="45" fill="#0E1117" stroke="#FAFAFA" stroke-width="2.5" rx="3"/>
    <path d="M175 120 L180 125 L188 115" fill="none" stroke="{ACCENT}" stroke-width="2"/>
    <path d="M175 132 L180 137 L188 127" fill="none" stroke="{ACCENT}" stroke-width="2"/>
    <path d="M175 144 L180 149 L188 139" fill="none" stroke="{ACCENT}" stroke-width="2"/>
    <line x1="192" y1="120" x2="200" y2="120" stroke="#FAFAFA" stroke-width="2"/>
    <line x1="192" y1="132" x2="200" y2="132" stroke="#FAFAFA" stroke-width="2"/>
    <line x1="192" y1="144" x2="200" y2="144" stroke="#FAFAFA" stroke-width="2"/>
    <path d="M 15 170 Q 125 200 235 170 L 230 215 Q 125 240 20 215 Z" fill="{ACCENT}" stroke="#0E1117" stroke-width="4"/>
    <path d="M 22 177 Q 125 203 228 177 L 224 210 Q 125 233 26 210 Z" fill="{ACCENT}"/>
    <text x="125" y="210" text-anchor="middle" font-family="Arial, Helvetica, sans-serif" font-weight="900" font-size="38" fill="#FAFAFA" stroke="#0E1117" stroke-width="6" paint-order="stroke" letter-spacing="1">Tooltrick</text>
    <text x="125" y="210" text-anchor="middle" font-family="Arial, Helvetica, sans-serif" font-weight="900" font-size="38" fill="#FAFAFA" letter-spacing="1">Tooltrick</text>
  </svg>
  <div style="font-size:14px; font-weight:800; color:var(--tt-tx2,#FAFAFA); letter-spacing:0.5px; margin-top:2px;">TOOLTRICK</div>
</div>
'''


def metric_color(delta, tolerance):
    """Green when within tolerance of target (matching/close), red otherwise —
    color-coded feedback showing how close a calculated value is to target."""
    return ACCENT if abs(delta) < tolerance else '#F87171'


# Shared card style (Score Predictor / Lineup Simulator look): a header strip in the accent colour,
# small uppercase section titles, and button toggles whose selected button shows the accent colour.
TOAST_CSS = """<style>
/* Browser autofill (saved username / password) painted the login fields yellow (Safari, Firefox) or light blue
   (Chrome): keep the field's own dark colour and light text. Every browser gets its own rule, because one unknown
   selector in a list makes the browser skip the whole rule. background-clip:text stops Safari painting its yellow
   box behind the text; the inset shadow covers it in Chrome; filter:none removes Firefox's yellow tint. */
input:-webkit-autofill, input:-webkit-autofill:hover, input:-webkit-autofill:focus, input:-webkit-autofill:active {
  -webkit-text-fill-color: var(--tt-tx,#E6EDF5) !important; caret-color: var(--tt-tx,#E6EDF5); color: var(--tt-tx,#E6EDF5) !important;
  -webkit-box-shadow: 0 0 0 1000px var(--tt-line,#1F2733) inset !important; box-shadow: 0 0 0 1000px var(--tt-line,#1F2733) inset !important;
  -webkit-background-clip: text !important; background-clip: text !important;
  transition: background-color 99999s ease-in-out 0s; border-radius: 6px; filter: none !important; }
input:autofill {
  -webkit-text-fill-color: var(--tt-tx,#E6EDF5) !important; caret-color: var(--tt-tx,#E6EDF5); color: var(--tt-tx,#E6EDF5) !important;
  box-shadow: 0 0 0 1000px var(--tt-line,#1F2733) inset !important; background-clip: text !important;
  filter: none !important; border-radius: 6px; }
input:-moz-autofill { box-shadow: 0 0 0 1000px var(--tt-line,#1F2733) inset !important; filter: none !important; color: var(--tt-tx,#E6EDF5) !important; }
input::-webkit-credentials-auto-fill-button { background-color: var(--tt-mute,#8FA3BA) !important; }
.q-notification.tt-toast { pointer-events: none !important; max-width: 340px; min-height: 0 !important;
  padding: 6px 12px !important; border-radius: 10px !important; font-size: 12.5px; line-height: 1.35;
  opacity: .94; box-shadow: 0 4px 14px rgba(0,0,0,.35) !important; margin: 4px 10px 0 !important; }
.q-notification.tt-toast .q-notification__message { padding: 2px 0 !important; }
.q-notification.tt-toast .q-notification__icon { font-size: 18px !important; margin-right: 8px !important; }
/* Quasar's bg-* colours are !important inside a CSS layer, so the softer colours go in through its colour variables */
.q-notification.tt-toast { --q-positive: #2f6b4f; --q-info: #35597a; --q-warning: #8a6a2a; --q-negative: #8a3a3a; }
.q-notification.tt-toast.bg-warning { color: #fff !important; }
@media (max-width: 600px) { .q-notification.tt-toast { max-width: 78vw; font-size: 12px; } }
</style>"""


TT_CSS = (
    f'<style>'
    f'.tt-us.q-btn-group {{ border: 1px solid {ACCENT}; border-radius: 8px; overflow: hidden; }}'
    f'.tt-us .q-btn {{ color: #B8BCC8; background: #1F2029; padding: 2px 10px; }}'
    f'.tt-us .q-btn.bg-ttus {{ background: {ACCENT} !important; color: #FFFFFF !important; font-weight: 600; }}'
    # Switches: clearly green when on, grey when off.
    f'.q-toggle__inner--truthy .q-toggle__track {{ background: #22C55E !important; opacity: 0.85 !important; }}'
    f'.q-toggle__inner--truthy .q-toggle__thumb:after {{ background: #FFFFFF !important; }}'
    f'.q-toggle__inner--falsy .q-toggle__track {{ background: #4B5563 !important; opacity: 0.8 !important; }}'
    f'.q-toggle__inner--falsy .q-toggle__thumb:after {{ background: #9CA3AF !important; }}'
    f'</style>')


# Input boxes (v2.8.0 look): 44px high, 6px corners, a soft border and shadow, small grey capital labels
# inside the box and a blue glow on the box you type in. On wider screens the boxes in forms are narrower,
# with more room between them. Text areas and multi-selects keep growing with their content.
_F = '.q-field:not(.q-textarea):not(.q-select--multiple)'
FIELD_CSS = (
    '<style>'
    '.q-field__control { border-radius:6px !important; background:linear-gradient(180deg,#1E2029,#1A1C24) !important;'
    '  box-shadow: inset 0 1px 0 rgba(255,255,255,.04), 0 1px 3px rgba(0,0,0,.35) !important;'
    '  padding-left:14px !important; padding-right:12px !important; transition: box-shadow .15s; }'
    '.q-field--outlined .q-field__control:before { border:1px solid var(--tt-line3,#3A3F52) !important; border-radius:6px !important; }'
    '.q-field--outlined .q-field__control:after { border-radius:6px !important; }'
    '.q-field--outlined:hover .q-field__control:before { border-color:#2F6EA8 !important; }'
    'body .q-field.q-field--focused .q-field__control { box-shadow: 0 0 0 3px rgba(47,110,168,.30), 0 1px 3px rgba(0,0,0,.35) !important; }'
    '.q-field--outlined.q-field--focused .q-field__control:after { border:1px solid #6AA3D6 !important; }'
    '.q-field__label { font-size:11px !important; text-transform:uppercase; letter-spacing:.06em;'
    '  color:#8A94A6 !important; font-weight:600 !important; }'
    '.tt-swbox { height:44px; display:flex; align-items:center; padding:0 12px; border:1px solid var(--tt-line3,#3A3F52); border-radius:6px;'
    '  background:linear-gradient(180deg,#1E2029,#1A1C24); box-sizing:border-box; }'
    '.tt-gridbtn.q-btn { height:44px; max-width:220px; }'
    '.tt-swbox { max-width:220px; white-space:nowrap; }'
    '.q-field__native, .q-field__input { font-size:14px !important; box-sizing:border-box !important; line-height:1.3 !important; }'
    '.q-field--labeled .q-field__control-container { padding-top:0 !important; }'
    '.q-select .q-field__input { padding-top:0 !important; min-height:0 !important; height:auto !important; }'
    '.q-select:not(.q-select--multiple) .q-field__native { flex-wrap:nowrap !important; align-items:center !important; }'
    '.q-field--with-bottom { padding-bottom:4px !important; }'
    + _F + ' .q-field__control, ' + _F + ' .q-field__marginal { height:44px !important; min-height:44px !important; }'
    + _F + '.q-field--labeled .q-field__native, ' + _F + '.q-field--labeled .q-field__input, '
    + _F + '.q-field--labeled .q-field__suffix, ' + _F + '.q-field--labeled .q-field__prefix'
    '  { padding-top:15px !important; padding-bottom:0 !important; min-height:44px !important; }'
    + _F + '.q-select.q-field--labeled .q-field__input { padding-top:0 !important; min-height:0 !important; }'
    + _F + ' .q-field__label { top:12px !important; }'
    + _F + '.q-field--float .q-field__label { transform: translateY(-8px) scale(.85) !important; }'
    '.q-btn, .q-btn-group, .q-btn-toggle, .q-uploader, .q-menu, .q-card, .q-expansion-item { border-radius:6px !important; }'
    '.tt-spec { background:#F59E0B !important; opacity:1 !important; }'
    '@media (min-width: 769px) {'
    '  .nicegui-grid:has(> .q-field) { column-gap:44px !important; row-gap:24px !important; align-content:start !important; }'
    '  .nicegui-grid > .q-field:not(.q-textarea), .nicegui-grid > .nicegui-row > .q-field:not(.q-textarea) { max-width:220px !important; }'
    '  .nicegui-row:has(> .q-field) { column-gap:24px !important; }'
    '  .nicegui-row > .q-field.flex-1 { max-width:400px !important; }'
    '}'
    '</style>')


def _split_icon(title):
    """'📊 Skills' -> ('📊', 'Skills'): a leading emoji goes into the gold circle of the card header."""
    t = str(title or '')
    head, _, rest = t.partition(' ')
    if rest and head and not any(ch.isalnum() for ch in head):
        return head, rest
    return '', t


@contextmanager
def tt_card(title, subtitle=None, classes='w-full mb-4'):
    """A card with the accent header strip; yields the padded body column."""
    # translate the whole title first: the Dutch texts are stored with their icon ('🔗 Known Subskills …')
    icon, text = _split_icon(tr(title))
    with ui.card().classes(f'{classes} p-0 gap-0 overflow-hidden tt-card'):
        with ui.element('div').classes('w-full px-4 pt-3 pb-2 tt-chead'):
            with ui.row().classes('items-center gap-3 no-wrap'):
                if icon:
                    ui.html(f'<span class="tt-cbadge">{icon}</span>')
                with ui.column().classes('gap-0 min-w-0'):
                    ui.label(text).classes('tt-ctitle')
                    if subtitle:
                        ui.label(subtitle).classes('text-xs').style('color: var(--tt-sub,#C6D8EC);')
        with ui.column().classes('w-full px-4 pt-3 pb-4 gap-2') as body:
            yield body


@contextmanager
def player_card(title, name=None, info=None, links=None, classes='w-full mb-4'):
    """Like tt_card, but with the player in the blue header (as in the Estimator): his name, a line such as
    'NCD · 🇵🇱 Poland' and links on the right. Without a player it shows the plain title."""
    with ui.card().classes(f'{classes} p-0 gap-0 overflow-hidden tt-card'):
        with ui.row().classes('w-full items-center justify-between gap-2 px-4 py-2 tt-chead'):
            with ui.row().classes('items-center gap-3'):
                if name:
                    ui.label(name).classes('text-lg font-semibold text-white').style('font-family: Oswald, sans-serif; font-size: 20px;')
                    if info:
                        ui.label(info).classes('text-sm text-white')
                else:
                    ui.label(title).classes('tt-ctitle')
            if links:
                with ui.row().classes('gap-4 items-center'):
                    for text, url in links:
                        ui.link(text, url, new_tab=True).classes('text-sm').style('color:var(--tt-tx2,#FAFAFA) !important;')
        with ui.column().classes('w-full px-4 pt-3 pb-4 gap-2') as body:
            yield body



def tt3_tabs(items, on_change, note=None, aria='Sections', start=None):
    """The 3.0 tab bar: items = [(key, text, marker)]; on_change(key) shows that part. Returns select(key)."""
    btns = {}
    state = {'on': start or items[0][0]}

    def select(key):
        state['on'] = key
        for k, b in btns.items():
            if k == key:
                b.classes(add='tt3-tab-on')
            else:
                b.classes(remove='tt3-tab-on')
        on_change(key)
    with ui.element('nav').classes('w-full tt3-tabs').props(f'aria-label="{aria}"'):
        for key, text, marker in items:
            b = ui.button(text, on_click=lambda k=key: select(k)).props('flat no-caps text-color=white')
            if marker:
                b.mark(marker)
            if key == state['on']:
                b.classes('tt3-tab-on')
            btns[key] = b
        if note:
            ui.label(note).classes('tt3-tabnote')
    select.buttons = btns
    return select


def opt_panel(icon, title):
    """A small option panel (soft background, accent title); use as a context manager."""
    col = ui.column().classes('gap-1 p-3 rounded-lg w-full').style('background:var(--tt-inner,#121721); border:1px solid var(--tt-line,#1F2733); border-radius:12px;')
    with col:
        ui.label(f'{icon} {title}').classes('text-xs font-bold uppercase').style('color:var(--tt-sub,#9FB0C3); letter-spacing:0.08em;')
    return col


def opt_hint(text):
    """A grey one-line hint under a switch in an option panel."""
    return ui.label(text).classes('text-xs text-gray-400 leading-tight -mt-1 ml-10')


def tt_section(name):
    ui.label(name).classes('text-xs font-bold uppercase mt-1').style('color: var(--tt-sub,#9FB0C3); letter-spacing: 0.08em;')


THEME_CSS = """<style>
:root { --tt-bg: #0E1117; --tt-card: #151A23; --tt-inner: #121721; --tt-line: #1F2733; --tt-line2: #2C3444; --tt-line3: #3A3F52; --tt-sub: #9FB0C3; --tt-tx: #E6EDF5; --tt-tx2: #FAFAFA; --tt-tx3: #C9D4E0; --tt-mute: #7F8EA3; --tt-track: #1C2230; --tt-side: #0B0E14; --tt-ocard: #1C1C24; --tt-ofield: #262730; --tt-oline: #3B3B4D; --tt-oline2: #2A3647; --tt-oinner: #19202B; --tt-slot: #1E2838; --tt-slotline: #34425A; --tt-slotin: #2A3546; --tt-slotinl: #46566E; --tt-oinner2: #1B2230; --tt-oacc: #1E2230; --tt-otx: #C9CDD6; --tt-oline3: #33465C; --tt-white: #FFFFFF; --tt-tsi: #67C7E8; --tt-wage: #B9A7F5; --tt-tsir: #A9DCEE; --tt-wager: #D3C9F8; --tt-thtsi: #14222B; --tt-thwage: #1B1A2B; --tt-chip: #9FC6EA; }
body.tt-mid { --tt-bg: #1E2430; --tt-card: #283040; --tt-inner: #222A38; --tt-line: #38445A; --tt-line2: #46546C; --tt-line3: #4A566C; --tt-sub: #AFC0D3; --tt-tx: #E6EDF5; --tt-tx2: #FAFAFA; --tt-tx3: #D5DEE8; --tt-mute: var(--tt-mute,#93A3B8); --tt-track: #323B4D; --tt-side: #1A202B; --tt-ocard: #283040; --tt-ofield: #2E3747; --tt-oline: #46546C; --tt-oline2: #46546C; --tt-oinner: #222A38; --tt-slot: #2C3546; --tt-slotline: #4A586E; --tt-slotin: #364154; --tt-slotinl: #56667E; --tt-oinner2: #222A38; --tt-oacc: #2C3546; --tt-otx: #D5DEE8; --tt-oline3: #46546C; --tt-white: #FFFFFF; --tt-tsi: #67C7E8; --tt-wage: #B9A7F5; --tt-tsir: #A9DCEE; --tt-wager: #D3C9F8; --tt-thtsi: #14222B; --tt-thwage: #1B1A2B; --tt-chip: #9FC6EA; }
body.tt-light { --tt-bg: #F3F5F8; --tt-card: #FFFFFF; --tt-inner: #F7F9FB; --tt-line: #DDE3EA; --tt-line2: #C9D2DE; --tt-line3: #C3CCD8; --tt-sub: #5B6B80; --tt-tx: #1B2433; --tt-tx2: #1B2433; --tt-tx3: #33404F; --tt-mute: #6B7A8C; --tt-track: #E6EBF1; --tt-side: #FFFFFF; --tt-ocard: #FFFFFF; --tt-ofield: #F3F5F8; --tt-oline: #D5DCE5; --tt-oline2: #D5DCE5; --tt-oinner: #F7F9FB; --tt-slot: #FFFFFF; --tt-slotline: #C9D2DE; --tt-slotin: #F3F5F8; --tt-slotinl: #C3CCD8; --tt-oinner2: #F7F9FB; --tt-oacc: #FFFFFF; --tt-otx: #33404F; --tt-oline3: #D5DCE5; --tt-white: #1B2433; --tt-tsi: #0F7FA6; --tt-wage: #6A4FC9; --tt-tsir: #2B6F8A; --tt-wager: #5B4AA0; --tt-thtsi: #E3F3F9; --tt-thwage: #EEEAFB; --tt-chip: #1F5E99; }
@layer theme {
body.tt-mid, body.tt-mid .nicegui-content, body.tt-mid .q-page-container { background-color: var(--tt-bg) !important; }
body.tt-light, body.tt-light .nicegui-content, body.tt-light .q-page-container { background-color: var(--tt-bg) !important; color: #1B2433 !important; }
body.tt-light .q-card { background-color: #FFFFFF !important; border-color: #DDE3EA !important; }
body.tt-light .q-field__control { background-color: #FFFFFF !important; }
body.tt-light .q-field__native, body.tt-light .q-field__input, body.tt-light .q-select__dropdown-icon, body.tt-light .q-field__label { color: #1B2433 !important; }
body.tt-light .q-field__label { color: #5B6B80 !important; }
body.tt-light .q-field--outlined .q-field__control:before { border-color: #C9D2DE !important; }
body.tt-light .text-white, body.tt-light .text-gray-100, body.tt-light .text-gray-200 { color: #1B2433 !important; }
body.tt-light .text-gray-300, body.tt-light .text-gray-400 { color: #5B6B80 !important; }
body.tt-light .text-gray-500 { color: #6B7A8C !important; }
body.tt-light [style*="color:#fff"]:not([style*="background"]), body.tt-light [style*="color: #fff"]:not([style*="background"]),
body.tt-light [style*="color:#FFFFFF"]:not([style*="background"]), body.tt-light [style*="color: #FFFFFF"]:not([style*="background"]),
body.tt-light [style*="color:#FAFAFA"]:not([style*="background"]), body.tt-light [style*="color: #FAFAFA"]:not([style*="background"]),
body.tt-light [style*="color:#E6EDF5"]:not([style*="background"]), body.tt-light [style*="color: #E6EDF5"]:not([style*="background"]) { color: #1B2433 !important; }
body.tt-light .tt3-h1 .w1 { color: #1B2433 !important; } body.tt-light .tt3-h1 .w2 { color: #B98A00 !important; }
body.tt-light .q-table, body.tt-light .q-table__container, body.tt-light .q-table__card { background: #FFFFFF !important; color: #1B2433 !important; }
body.tt-light .q-table thead th { color: #5B6B80 !important; }
body.tt-light .q-table tbody td { color: #1B2433; border-color: #E6EBF1 !important; }
body.tt-light .q-menu, body.tt-light .q-item { background: #FFFFFF; color: #1B2433; }
body.tt-light .q-btn.tt-ghost, body.tt-light .q-btn.bg-primary:not(.tt-goldbtn) { color: #1B2433 !important; }
body.tt-light .tt3-tabs .q-btn, body.tt-light .tt3-tabs .q-btn.text-primary { color: #1B2433 !important; }
body.tt-light .tt3-tabs .q-btn.tt3-tab-on { color: #0E1117 !important; }
body.tt-light .tt-navtxt, body.tt-light .tt-nav.q-btn { color: #33404F !important; }
body.tt-light .tt-nav-on .tt-navtxt { color: #1B2433 !important; }
body.tt-light .tt-nav-on.q-btn, body.tt-light .tt-nav.q-btn:hover { background: #EEF3F9 !important; }
body.tt-light .tt-sk, body.tt-light .tt-el input.cb, body.tt-light .tt-det .bar .w { color: #0F2B4A !important; }
body.tt-light .tt-titlebar:before { background: #FFFFFF !important; border-bottom-color: #DDE3EA !important; }
body.tt-light .tt-seg .q-btn:not(.bg-primary) { background: #FFFFFF !important; color: #1B2433 !important; border-color: #C9D2DE !important; }
body.tt-light .tt-swbox { background: #F7F9FB !important; border-color: #DDE3EA !important; }
body.tt-light .q-toggle__inner--falsy .q-toggle__track { opacity: .25 !important; }
/* selection boxes are round, as the Estimator's pick buttons; ticked = gold with a dark tick */
.q-checkbox__bg { border-radius: 50% !important; }
.q-checkbox__inner--truthy, .q-checkbox__inner--indet { color: #F6C510 !important; }
.q-checkbox__inner--truthy .q-checkbox__bg, .q-checkbox__inner--indet .q-checkbox__bg { background: #F6C510 !important; border-color: #F6C510 !important; }
.q-checkbox__svg { color: #0E1117 !important; }
input[type="checkbox"] { accent-color: #F6C510; }
}
/* the switch, top right */
.tt-themesw { position: absolute; top: 10px; right: 16px; z-index: 3000; display: flex; gap: 2px; padding: 3px; border-radius: 10px;
  background: var(--tt-card); border: 1px solid var(--tt-line); }
.tt-themesw .q-btn { width: 32px; height: 28px; min-height: 28px; padding: 0; border-radius: 7px !important; color: var(--tt-sub) !important; background: transparent !important; box-shadow: none !important; }
.tt-themesw .q-btn:hover { color: var(--tt-tx) !important; }
.tt-themesw .q-btn.tt-on { background: #F6C510 !important; color: #0E1117 !important; }
@media (max-width: 1023px) { .tt-themesw { top: 12px; right: 12px; } }
</style>"""


THEMES = ('dark', 'mid', 'light')


def current_theme():
    try:
        t = app.storage.user.get('tt_theme', 'dark')
    except Exception:
        t = 'dark'
    return t if t in THEMES else 'dark'


def theme_switch(user):
    """Dark / in between / light, top right on every page. Saved per user (and in this browser, so the page opens in it)."""
    try:
        from data_layer import get_user_pref, set_user_pref
        saved = get_user_pref(user, 'theme', None)
    except Exception:
        saved, set_user_pref = None, None
    if saved in THEMES and saved != current_theme():
        try:
            app.storage.user['tt_theme'] = saved
        except Exception:
            pass
        _apply_body_theme(saved)
    btns = {}

    def pick(t):
        try:
            app.storage.user['tt_theme'] = t
        except Exception:
            pass
        if set_user_pref:
            try:
                set_user_pref(user, 'theme', t)
            except Exception:
                pass
        _apply_body_theme(t)
        for k, b in btns.items():
            b.classes(add='tt-on') if k == t else b.classes(remove='tt-on')
    with ui.element('div').classes('tt-themesw').props('role="group" aria-label="Background"').mark('theme-switch'):
        for t, icon, lab in (('dark', 'dark_mode', 'Dark'), ('mid', 'contrast', 'In between'), ('light', 'light_mode', 'Light')):
            b = ui.button(icon=icon, on_click=lambda t=t: pick(t), color=None).props(f'flat dense aria-label="{lab}"').mark(f'theme-{t}')
            if t == current_theme():
                b.classes('tt-on')
            btns[t] = b
    return pick


def _apply_body_theme(t):
    ui.query('body').classes(remove='tt-mid tt-light')
    if t in ('mid', 'light'):
        ui.query('body').classes(add=f'tt-{t}')
    try:
        dm = getattr(ui.context.client, '_tt_dm', None)
        if dm is not None:
            dm.set_value(t != 'light')
    except Exception:
        pass



# ── 3.1 buttons (Dec 2026): small chips everywhere, tiles for update sources, plain list rows ────────────────────────
# Every ui.button gets the tt-chip class; a label that starts with an emoji from BUTTON_ICONS gets a line icon instead.
BUTTON_ICONS = {
    '📋': 'assignment', '💾': 'save', '🗑': 'delete', '📥': 'file_download', '↩': 'undo', '↶': 'undo', '🎯': 'gps_fixed',
    '➕': 'add', '＋': 'add', '🧮': 'calculate', '🌐': 'public', '🔗': 'link', '📂': 'folder_open', '⚡': 'bolt',
    '🔍': 'search', '📊': 'bar_chart', '✈': 'flight', '⬇': 'download', '⬆': 'upload', '🚀': 'rocket_launch',
    '🧪': 'science', '✏': 'edit', '↺': 'refresh', '🪄': 'auto_fix_high', '🗄': 'inventory_2', '📦': 'inventory_2',
    '🔄': 'sync', '⚽': 'sports_soccer', '←': 'arrow_back', '📐': 'straighten', '☑': 'check_box', '✅': 'check_circle',
    '📄': 'description', '❓': 'help_outline', '🎲': 'casino', '✓': 'check', '🩺': 'medical_services',
    '🧤': 'sports_handball', '📈': 'trending_up', '👥': 'group', '🔑': 'key', '👁': 'visibility', '📅': 'event',
}


def split_button_emoji(text):
    """'💾 Save' -> ('o_save', 'Save'); a label without a known emoji in front -> (None, text)."""
    if not isinstance(text, str):
        return None, text
    t = text.lstrip()
    head = t.split(' ', 1)
    if len(head) == 2:
        key = head[0].replace('️', '')
        if key in BUTTON_ICONS:
            return 'o_' + BUTTON_ICONS[key], head[1].lstrip()
    return None, text


def _install_button_style():
    from nicegui.elements.button import Button
    if getattr(Button, '_tt_chips', False):
        return
    _orig = Button.__init__

    def __init__(self, text='', *args, **kwargs):
        if 'icon' not in kwargs:
            ic, rest = split_button_emoji(text)
            if ic:
                text, kwargs['icon'] = rest, ic
        _orig(self, text, *args, **kwargs)
        self.classes('tt-chip')
        if self._props.get('color') == 'primary':      # NiceGUI's default colour: a plain chip instead
            del self._props['color']
    from nicegui.props import Props
    _orig_call = Props.__call__

    def _call(self, *args, **kwargs):
        el = _orig_call(self, *args, **kwargs)
        if isinstance(el, Button) and self.get('color') == 'primary':
            if 'unelevated' in self:                   # the main action: gold with dark text
                self.setdefault('text-color', 'dark')
            elif 'outline' in self or 'flat' in self:  # a quiet chip, no blue text
                del self['color']
        return el
    Button.__init__ = __init__
    Props.__call__ = _call
    Button._tt_chips = True


_install_button_style()

_CHIP = ('body .q-btn.tt-chip:not(.q-btn--round):not(.nav-btn):not(.tt-goldbtn):not(.tt-pill):not(.tt-src)'
         ':not(.tt-listrow):not(.tt-pgarrow):not(.tt3-tabs *):not(.tt-us *):not(.q-drawer *):not(.q-table__bottom *)'
         ':not(.q-field *):not(.q-uploader *):not(.q-btn-group *):not(.tt-pager *):not(.tt-rpager *)')
CHIP_CSS = ('<style>'
    ':root { --tt-chipbg: #1B222E; --tt-chipline: #323C4D; --tt-chiphover: #232B39; --tt-chipicon: #F6C510;'
    ' --tt-srcbg: #19202B; --tt-srchover: #1F2633; }'
    'body.tt-mid { --tt-chipbg: #2B3445; --tt-chipline: #46546C; --tt-chiphover: #354055; --tt-srcbg: #283040;'
    ' --tt-srchover: #2E3747; }'
    'body.tt-light { --tt-chipbg: #FFFFFF; --tt-chipline: #C9D2DE; --tt-chiphover: #FFF6D6; --tt-chipicon: #A77700;'
    ' --tt-srcbg: #FFFFFF; --tt-srchover: #FFFBEA; }'
    f'{_CHIP} {{ border-radius: 8px !important; background: var(--tt-chipbg) !important; color: var(--tt-tx,#E6EDF5) !important;'
    ' box-shadow: none !important; border: 1px solid var(--tt-chipline) !important; font-weight: 500 !important; padding: 0 12px !important;'
    ' min-height: 30px !important; height: auto; font-size: 13px !important; line-height: 1.2 !important;'
    ' justify-content: center !important; }'
    f'{_CHIP} .q-btn__content {{ min-height: 32px; align-items: center !important; }}'
    # Quasar's layered "transparent !important" on outline/flat buttons wins over any background here, so the fill
    # sits on the button's own backing layer (:before) under the content
    f'{_CHIP}:before {{ border: 0 !important; background: var(--tt-chipbg) !important; border-radius: inherit !important; }}'
    f'{_CHIP} .q-btn__content {{ position: relative; z-index: 1; }}'
    f'{_CHIP}:hover {{ border-color: var(--tt-chipicon) !important; }}'
    f'{_CHIP}:hover:before {{ background: var(--tt-chiphover) !important; }}'
    f'{_CHIP}.q-btn--unelevated.bg-primary:before {{ background: transparent !important; }}'
    f'{_CHIP} .q-icon {{ color: var(--tt-chipicon) !important; font-size: 16px !important; margin-right: 6px; }}'
    f'{_CHIP}.text-negative {{ --q-negative: #FF7A7A !important; }} body.tt-light {_CHIP}.text-negative {{ --q-negative: #C62828 !important; }}'
    f'{_CHIP} {{ --q-primary: var(--tt-tx,#E6EDF5) !important; }}'
    f'{_CHIP}.q-btn--unelevated.bg-primary {{ --q-primary: #F6C510 !important; --q-dark: #2A2105 !important; background: #F6C510 !important; border-color: #F6C510 !important; color: #2A2105 !important; box-shadow: none !important;'
    ' border-radius: 8px !important; font-weight: 600 !important; padding: 0 14px !important; min-height: 32px !important; }'
    f'{_CHIP}.q-btn--unelevated.bg-primary .q-icon {{ color: #2A2105 !important; }}'
    f'{_CHIP}.q-btn--unelevated.bg-primary:hover {{ background: #FFD84A !important; }}'
    # rows per page: one segmented box, the chosen size in gold
    'body :is(.tt-pager, .tt-rpager) { border: 1px solid var(--tt-line3,#3A3F52) !important; border-radius: 8px !important; overflow: hidden; }'
    'body :is(.tt-pager, .tt-rpager) .q-btn { border-radius: 0 !important; min-height: 32px !important; padding: 0 14px !important;'
    ' font-size: 13px !important; font-weight: 500 !important; background: transparent !important; box-shadow: none !important;'
    ' border-right: 1px solid var(--tt-line3,#3A3F52); justify-content: center !important; }'
    'body :is(.tt-pager, .tt-rpager) .q-btn:last-child { border-right: 0; }'
    'body :is(.tt-pager, .tt-rpager) .q-btn:before { border: 0 !important; background: transparent !important; }'
    'body :is(.tt-pager, .tt-rpager) .q-btn:hover:before { background: var(--tt-chiphover) !important; }'
    'body :is(.tt-pager, .tt-rpager) .q-btn .q-btn__content { align-items: center !important; }'
    'body :is(.tt-pager, .tt-rpager) .q-btn.tt-on { background: #F6C510 !important; color: #2A2105 !important; font-weight: 600 !important; }'
    'body :is(.tt-pager, .tt-rpager) .q-btn.tt-on:before, body :is(.tt-pager, .tt-rpager) .q-btn.tt-on:hover:before { background: transparent !important; }'
    # tiles: the update sources (icon, name, one line on what it does)
    '.tt-srcs { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 8px; width: 100%; }'
    'body .q-btn.tt-src { background: var(--tt-srcbg) !important; color: var(--tt-tx,#E6EDF5) !important; border-radius: 10px !important;'
    ' box-shadow: inset 0 0 0 1px var(--tt-chipline) !important; padding: 10px 12px !important; text-align: left; }'
    'body .q-btn.tt-src:before { border: 0 !important; background: var(--tt-tilebg) !important; border-radius: inherit !important; }'
    'body .q-btn.tt-src:hover:before { background: var(--tt-tilehover) !important; }'
    'body .q-btn.tt-src .q-btn__content { position: relative; z-index: 1; }'
    'body .q-btn.tt-src:hover { background: var(--tt-srchover) !important; box-shadow: inset 0 0 0 1px var(--tt-chipicon) !important; }'
    'body .q-btn.tt-src .q-btn__content { flex-direction: column; align-items: flex-start !important; gap: 2px; width: 100%; }'
    '.tt-src .tt-src-i { color: var(--tt-chipicon) !important; font-size: 22px; }'
    '.tt-src .tt-src-t { font-weight: 600; font-size: 14px; line-height: 1.3; }'
    '.tt-src .tt-src-s { font-weight: 400; font-size: 12px; color: var(--tt-sub,#9FB0C3); line-height: 1.3; }'
    # list rows: the lists on the Lists page (gold bar on the open one, count in a small badge)
    'body .q-btn.tt-listrow { width: 100%; background: transparent !important; color: var(--tt-tx,#E6EDF5) !important;'
    ' box-shadow: none !important; border-radius: 0 !important; border-left: 3px solid transparent; padding: 8px 10px !important; }'
    'body .q-btn.tt-listrow:before { border: 0 !important; border-radius: 0 !important; }'
    'body .q-btn.tt-listrow:hover:before, body .q-btn.tt-listrow.tt-listrow-on:before { background: var(--tt-chipbg) !important; }'
    'body .q-btn.tt-listrow.tt-listrow-on { border-left-color: #F6C510; }'
    'body .q-btn.tt-listrow .q-btn__content { position: relative; z-index: 1; }'
    'body .q-btn.tt-listrow .q-btn__content { justify-content: space-between !important; width: 100%; flex-wrap: nowrap;'
    ' text-align: left; gap: 8px; }'
    '.tt-listrow .tt-n { font-size: 12px; padding: 1px 8px; border-radius: 999px; background: var(--tt-chipbg);'
    ' color: var(--tt-sub,#9FB0C3); box-shadow: inset 0 0 0 1px var(--tt-chipline); white-space: nowrap; }'
    '.tt-listrow-on .tt-n { background: #F6C510; color: #2A2105; box-shadow: none; }'
    '.tt-days { display: inline-block; min-width: 34px; padding: 1px 8px; border-radius: 6px; font-variant-numeric: tabular-nums; }'
    '.tt-listrow .tt-sub2 { font-size: 12px; color: var(--tt-sub,#9FB0C3); font-weight: 400; }'
    # the open tab: like the open row of the watchlists (raised background, gold bar on the left, normal text)
    'body .tt-hub a.on { background: var(--tt-chipbg) !important; color: var(--tt-tx,#E6EDF5) !important;'
    ' box-shadow: inset 3px 0 0 #F6C510; border-radius: 4px 9px 9px 4px; }'
    'body .tt-hub a.on .sub { color: var(--tt-sub,#9FB0C3); opacity: 1; }'
    'body .tt3-tabs .q-btn.tt3-tab-on, body .tt3-tabs .q-btn.tt3-tab-on.text-white, body.tt-light .tt3-tabs .q-btn.tt3-tab-on {'
    ' background: var(--tt-chipbg) !important; color: var(--tt-tx,#E6EDF5) !important; font-weight: 600 !important;'
    ' box-shadow: inset 3px 0 0 #F6C510 !important; border-radius: 4px 9px 9px 4px !important; }'
    'body .tt3-tabs .q-btn.tt3-tab-on .q-btn__content, body .tt3-tabs .q-btn.tt3-tab-on .q-btn__content * {'
    ' color: var(--tt-tx,#E6EDF5) !important; }'
    'body .tt3-tabs .q-btn.tt3-tab-on .q-icon { color: var(--tt-chipicon) !important; }'
    'body.tt-light .tt-hub a.on, body.tt-light .tt3-tabs .q-btn.tt3-tab-on { background: #EEF2F7 !important; }'
    'body.tt-light .q-btn.tt-listrow.tt-listrow-on:before, body.tt-light .q-btn.tt-listrow:hover:before { background: #EEF2F7 !important; }'
    '</style>')


def tile_button(icon, title, sub='', on_click=None):
    """A source tile (Update / Import): line icon, name and one line on what it does."""
    b = ui.button(on_click=on_click, color=None).classes('tt-src').props('no-caps unelevated')
    with b:
        ui.icon(icon).classes('tt-src-i')
        t = ui.label(title).classes('tt-src-t')
        if sub:
            ui.label(sub).classes('tt-src-s')
    b.set_text = lambda text: t.set_text(split_button_emoji(text)[1])     # 'Stop' / back while it runs
    return b


def list_row(title, count=None, on=False, on_click=None, sub=None):
    """A row of the side list on the Lists page: name, a count badge, a gold bar on the open one."""
    b = ui.button(on_click=on_click, color=None).classes('tt-listrow' + (' tt-listrow-on' if on else '')) \
        .props('flat no-caps')
    with b:
        with ui.column().classes('gap-0 items-start'):
            ui.label(title).classes('font-medium')
            if sub:
                ui.label(sub).classes('tt-sub2')
        if count is not None:
            ui.label(str(count)).classes('tt-n')
    return b


# ── days since the birthday (Dec 2026): the wage is set on the birthday, so a high day count means an older wage ─────
# Typical change of the main skill per 100 days after the birthday, from 1654 real players (Dec 2026 test):
# 21-24 about +1 level, 25-28 about +0.25, 29-30 about 0, 31+ about -0.4 (ageing).
def days_hint(age, days):
    """The hover text of the days pill."""
    try:
        a, d = int(float(age)), int(float(days))
    except (TypeError, ValueError):
        return ''
    if a <= 24:
        t = tr('at this age often still about 1 level of training per 100 days')
    elif a <= 28:
        t = tr('at this age often about a quarter level of training per 100 days')
    elif a <= 30:
        t = tr('at this age the main skill hardly changes any more')
    else:
        t = tr('at this age skills drop about 0.4 level per 100 days')
    return tr('Wage is from his birthday, {} days ago; {}.').format(d, t)


def add_days_slot(table, field='dag(en)', age_field='Leeftijd'):
    """Show the days since the birthday as a coloured pill: green just after the birthday, yellow, then orange near
    the next one (Ager's idea: the wage is a snapshot from the birthday). Hover: how old the wage is and what's
    typical at that age."""
    import json as _json
    txt = {'y': tr('at this age often still about 1 level of training per 100 days'),
           'm': tr('at this age often about a quarter level of training per 100 days'),
           'o': tr('at this age the main skill hardly changes any more'),
           'a': tr('at this age skills drop about 0.4 level per 100 days'),
           'w': tr('Wage is from his birthday, {} days ago; {}.')}
    T = _json.dumps(txt).replace('"', "'")
    f, af = _json.dumps(field).replace('"', "'"), _json.dumps(age_field).replace('"', "'")
    table.add_slot(f'body-cell-{field}', f"""
        <q-td :props="props" class="text-center">
          <span v-if="props.row[{f}] !== null && props.row[{f}] !== undefined && props.row[{f}] !== ''"
                class="tt-days" :style="(() => {{ const d = Math.min(111, Math.max(0, +props.row[{f}] || 0));
                  const h = Math.round(140 - d * 1.05);
                  return 'background: hsla(' + h + ',70%,45%,.20); box-shadow: inset 0 0 0 1px hsla(' + h + ',70%,50%,.55);' }})()">
            {{{{ props.value }}}}
            <q-tooltip>{{{{ (() => {{ const T = {T}; const a = +props.row[{af}] || 0;
              const t = a <= 24 ? T.y : a <= 28 ? T.m : a <= 30 ? T.o : T.a;
              return T.w.replace('{{}}', props.row[{f}]).replace('{{}}', t) }})() }}}}</q-tooltip>
          </span>
        </q-td>""")

def apply_theme():
    ui.add_head_html(DARK_CSS)
    ui.add_head_html(TT_CSS)
    ui.add_head_html(FIELD_CSS)
    ui.add_head_html(FONT_CSS)
    ui.add_head_html(BLUE_CSS)
    ui.add_head_html(TOAST_CSS)
    ui.add_head_html(TT3_GLOBAL_CSS)
    try:   # Hattrick specialty icons (spec_icons.py)
        import spec_icons
        ui.add_head_html(spec_icons.CSS)
    except ImportError:
        pass
    if i18n.lang() == 'nl':
        # Quasar's own texts (tables: 'Records per page', '1-7 of 7', '3 records selected') in Dutch too
        import nicegui as _ng
        # The language file needs Quasar to exist, so load it after the page has loaded, then switch to it.
        _src = f'/_nicegui/{_ng.__version__}/static/lang/nl.umd.prod.js'
        ui.add_body_html('<script>window.addEventListener("load", () => { const s = document.createElement("script");'
                         f' s.src = "{_src}"; s.onload = () => {{ try {{ Quasar.Lang.set(Quasar.Lang.nl); }} catch (e) {{}} }};'
                         ' document.head.appendChild(s); });</script>')
    ui.colors(primary=ACCENT, dark='#0E1117')
    ui.add_head_html(THEME_CSS)
    ui.add_head_html(CHIP_CSS)
    _t = current_theme()
    try:
        ui.context.client._tt_dm = ui.dark_mode(_t != 'light')
    except Exception:
        ui.dark_mode(_t != 'light')
    if _t in ('mid', 'light'):
        ui.query('body').classes(add=f'tt-{_t}')
    # Outlined style: a clear bordered box with the label cut into the top
    # border when floated, instead of Quasar's default underline style —
    # avoids the label/value overlap issue entirely, no custom height math needed.
    ui.input.default_props('outlined')
    ui.number.default_props('outlined')
    ui.select.default_props('outlined')
    ui.textarea.default_props('outlined')


# Logins survive a server restart (Dec 2026: Render restarted the app on its memory limit during Auto-Calculate and
# everyone was logged out, because the login only lived in the server's own files). The signed browser cookie keeps
# its random id, and this table remembers which Tooltrick account logged in on it (only a hash of the id; no
# Hattrick data, no passwords). Logging out removes it; it expires after 30 days.
SESSION_DAYS = 30


def _browser_key():
    import hashlib
    try:
        bid = app.storage.browser.get('id')
    except Exception:
        return None
    return hashlib.sha256(str(bid).encode()).hexdigest() if bid else None


def _session_table(conn):
    conn.execute('CREATE TABLE IF NOT EXISTS app_sessions (browser_key TEXT PRIMARY KEY, username TEXT NOT NULL, '
                 'created TEXT NOT NULL);')


def remember_session(username):
    key = _browser_key()
    if not key or not username:
        return
    try:
        import datetime as _dt
        conn = get_db_connection()
        _session_table(conn)
        conn.execute('INSERT OR REPLACE INTO app_sessions (browser_key, username, created) VALUES (?, ?, ?);',
                     (key, str(username), _dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None).isoformat(timespec='seconds')))
        conn.commit()
        conn.close()
    except Exception:
        pass


def forget_session():
    key = _browser_key()
    if not key:
        return
    try:
        conn = get_db_connection()
        _session_table(conn)
        conn.execute('DELETE FROM app_sessions WHERE browser_key = ?;', (key,))
        conn.commit()
        conn.close()
    except Exception:
        pass


def restore_session():
    """The account that logged in on this browser before a restart, when it still exists; else None."""
    key = _browser_key()
    if not key:
        return None
    try:
        import datetime as _dt
        conn = get_db_connection()
        _session_table(conn)
        row = conn.execute('SELECT s.username, s.created FROM app_sessions s JOIN users u '
                           'ON LOWER(u.username) = LOWER(s.username) WHERE s.browser_key = ?;', (key,)).fetchone()
        conn.close()
        if not row:
            return None
        if _dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) - _dt.datetime.fromisoformat(str(row[1])) > _dt.timedelta(days=SESSION_DAYS):
            forget_session()
            return None
        return str(row[0])
    except Exception:
        return None


def _logout():
    """Log out, but keep the language for the login page."""
    keep = i18n.lang()
    forget_session()
    app.storage.user.clear()
    app.storage.user['lang'] = keep


def lang_flags(username=None):
    """🇬🇧 / 🇳🇱: switch the app language (stored with the account, so it follows you to every device)."""
    cur = i18n.lang()

    def pick(code):
        if code != cur:
            i18n.set_lang(code, username)
            ui.navigate.reload()
    with ui.row().classes('gap-1 items-center no-wrap'):
        for code, flag in i18n.LANGS.items():
            ui.button(flag, on_click=lambda c=code: pick(c)).props('flat dense round size=sm') \
                .style('font-size: 18px; min-width: 30px; ' + ('opacity: 1; background: rgba(255,255,255,.18);' if code == cur
                                                               else 'opacity: .55;'))


def require_login():
    """Returns the logged-in username, or None (and renders the login form)."""
    user = app.storage.user.get('username')
    if user:
        return user
    user = restore_session()          # logged in on this browser before the server restarted
    if user:
        app.storage.user['username'] = user
        return user

    with ui.column().classes('absolute-center items-center w-full px-4'):
        with ui.card().classes('w-full max-w-sm p-6'):
            ui.html('<div style="display:flex;flex-direction:column;align-items:center;padding:6px 0 12px">'
                    + logo_svg(84, 'login') + '<div style="font-size:26px;margin-top:10px;line-height:1">' + WORDMARK + '</div>'
                    '<div style="font-size:10px;color:var(--tt-mute,#8FA3BA);letter-spacing:2px;text-transform:uppercase;margin-top:4px">'
                    'Hattrick Toolkit</div></div>').classes('w-full')
            with ui.row().classes('w-full justify-center'):
                lang_flags()
            ui.label('Sign in to continue').classes('text-sm text-center w-full text-gray-400 mb-4')
            username = ui.input('Username').classes('w-full')
            password = ui.input('Password', password=True).classes('w-full')
            error_label = ui.label('').classes('text-red-400 text-sm')

            def do_login():
                if verify_user(username.value, password.value):
                    app.storage.user['username'] = username.value.strip()
                    remember_session(username.value.strip())
                    record_login(username.value.strip())
                    try:   # the language this user chose before (English when none)
                        from data_layer import get_user_pref
                        i18n.set_lang(get_user_pref(username.value.strip(), 'lang', i18n.lang()) or 'en')
                    except Exception:
                        pass
                    ui.navigate.to('/')
                else:
                    error_label.set_text('Invalid username or password.')

            password.on('keydown.enter', lambda: do_login())
            ui.button('🔑 Log In', on_click=do_login).classes('w-full mt-2')
            ui.label(f'App made by Onkruud · v{APP_VERSION}').classes('text-xs text-center w-full text-gray-500 mt-4')
            if available_manuals():
                with ui.row().classes('w-full justify-center gap-4 mt-1'):
                    for label, url in available_manuals():
                        ui.link(label, url, new_tab=True).classes('text-xs').style(f'color: {ACCENT};')
    return None


# User manuals (PDF), served from the "manuals" folder next to the app files.
MANUAL_DIR = Path(__file__).parent / 'manuals'
MANUALS = [('📘 Manual (English)', 'Tooltrick_manual_EN.pdf'),
           ('📗 Handleiding (Nederlands)', 'Tooltrick_manual_NL.pdf')]
# Always serve the folder (created if missing), so PDFs put there later show up after a page refresh.
try:
    MANUAL_DIR.mkdir(exist_ok=True)
except OSError:
    pass
if MANUAL_DIR.is_dir():
    app.add_static_files('/manuals', str(MANUAL_DIR))


def _manual_file(name):
    """The manual file: the exact name, or the newest download of it ('Tooltrick_manual_EN (1).pdf')."""
    exact = MANUAL_DIR / name
    if exact.is_file():
        return exact.name
    stem = name[:-4]
    try:
        found = sorted(MANUAL_DIR.glob(stem + '*.pdf'), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        found = []
    return found[0].name if found else None


def available_manuals():
    """(label, url) of the manuals that are really there."""
    from urllib.parse import quote
    out = []
    for label, f in MANUALS:
        real = _manual_file(f)
        if real:
            out.append((label, '/manuals/' + quote(real)))
    return out


def render_db_status_badge():
    # get_db_connection() only sets DB_STATUS once it's actually been called —
    # trigger one cheap call so the badge reflects reality on first render too.
    if DB_STATUS.get('backend', 'unknown') == 'unknown':   # only the first time: every page did a round trip for it
        try:
            get_db_connection().close()
        except Exception:
            pass
    backend = DB_STATUS.get('backend', 'unknown')
    if backend == 'turso':
        with ui.row().classes('items-center gap-1 mb-3'):
            ui.icon('cloud_done', color=ACCENT).classes('text-sm')
            ui.label('Connected: Database').classes('text-xs text-gray-300')
    elif 'turso failed' in backend:
        with ui.row().classes('items-center gap-1 mb-1'):
            ui.icon('cloud_off', color='#F87171').classes('text-sm')
            ui.label('Database connection failed — using local backup').classes('text-xs text-red-400')
        ui.label(DB_STATUS.get('detail', '')).classes('text-xs text-gray-500 mb-3').style('word-break: break-word;')
    else:
        with ui.row().classes('items-center gap-1 mb-3'):
            ui.icon('storage', color='#A6A6B0').classes('text-sm')
            ui.label('Connected: Local Database').classes('text-xs text-gray-400')


# Menu groups: (section, [(href, icon, short label)]) — every page from NAV_PAGES, grouped.
NAV_GROUPS = [
    ('Players', [('/import', '📥', 'Import players'), ('/', '⚽', 'Subskill Estimator'), ('/autosolver', '⚡', 'Auto-Solver'),
                 ('/training', '🏋️', 'Training planner'), ('/roster', '📊', 'Roster'), ('/lists', '📋', 'Lists & weekly updates'),
                 ('/reference', '🗄️', 'Reference database')]),
    ('Match', [('/lineup', '📋', 'Lineup Simulator'), ('/predictor', '🎯', 'Score Predictor'),
               ('/tstc', '📈', 'Team spirit & confidence'), ('/boxplot', '📦', 'Boxplot (BETA)')]),
    ('Settings', [('/config', '🌐', 'Country target skills'), ('/users', '👥', 'Account & users'),
                  ('/how-it-works', '📐', 'How it works')]),
]
NAV_CSS = (
    '<style>'
    # no rubber-band bounce when scrolling past the top/bottom with a trackpad (Mac)
    'html, body, .q-layout, .q-page-container, .q-drawer, .q-drawer__content, .tt-navcol { overscroll-behavior: none !important; }'
    # the logo bar and the page title band share one height, so their bottom lines run on
    ':root { --tt-headh: 70px; }'
    '.tt-head { height: var(--tt-headh) !important; padding-top: 0 !important; padding-bottom: 0 !important; box-sizing: border-box; }'
    '.tt-titlebar { display: flex; align-items: center; gap: 14px; height: var(--tt-headh); position: relative; margin-bottom: 8px; }'
    '.tt-titlebar:before { content: ""; position: absolute; top: 0; bottom: 0; left: -100vw; right: -100vw; z-index: 0;'
    '  background: linear-gradient(180deg, #161925, #12141C); border-bottom: 1px solid var(--tt-line3,#3A3F52); }'
    '.tt-titlebar > * { position: relative; z-index: 1; }'
    '.tt-titlebar .tt-tbar { width: 5px; height: 56%; border-radius: 3px; flex-shrink: 0; }'
    '.q-page-container { overflow-x: clip; }'
    '.tt-tsub { min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; padding-left: 14px; margin-left: 4px;'
    '  border-left: 1px solid var(--tt-line3,#3A3F52); line-height: 1.3; }'
    '@media (max-width: 900px) { .tt-tsub { display: none; } }'
    '@media (min-width: 1024px) { .tt-titlebar { margin-top: -32px !important; } }'
    '@media (max-height: 895px) { :root { --tt-headh: 64px; } }'
    '@media (max-height: 820px) { :root { --tt-headh: 60px; } }'
    '@media (max-height: 740px) { :root { --tt-headh: 55px; } .tt-titlebar .text-3xl { font-size: 1.6rem !important; } }'
    # menu background: a touch lighter at the top than the page
    '.q-drawer { background: linear-gradient(180deg, #151822 0%, #0F1118 60%) !important; border-right: 1px solid #2F6EA8 !important; }'
    # the three groups as small cards
    '.tt-navgroup { background: linear-gradient(180deg,#191C27,#14161F); border: 1px solid var(--tt-line3,#3A3F52); border-radius: 12px;'
    '  padding: 4px 8px 6px; margin-top: 8px; box-shadow: 0 2px 10px rgba(0,0,0,.30); width: 100%; box-sizing: border-box; }'
    '.tt-navsec { display: flex; align-items: center; gap: 8px; width: 100%; margin: 4px 2px 6px; color: #7D8798;'
    '  font-size: 10.5px; font-weight: 700; letter-spacing: .16em; text-transform: uppercase; }'
    '.tt-navsec:after { content: ""; flex: 1; height: 1px; background: linear-gradient(90deg, #2F6EA8, rgba(47,110,168,0)); }'
    # menu items: icon in a small tile, then the name
    '.tt-nav.q-btn { justify-content: flex-start !important; text-align: left; border-radius: 8px; padding: 2px 8px;'
    '  min-height: 36px; margin: 1px 0; border: 1px solid transparent; color: var(--tt-otx,#C9CDD6) !important; font-size: 14px;'
    '  position: relative; transition: background .15s, border-color .15s; }'
    '.tt-nav.q-btn .q-btn__content { justify-content: flex-start; gap: 10px; flex-wrap: nowrap; }'
    '.tt-nav.q-btn.nav-btn { height: auto !important; }'   # the old fixed 40px nav-btn height would block the smaller sizes
    # row height follows the screen height: 15 rows share what is left after header, account card, titles and log out
    '.tt-nav.q-btn { min-height: clamp(24px, calc((100vh - 300px) / 15), 38px) !important; margin: 0 !important; }'
    '.tt-ico { width: clamp(20px, calc((100vh - 300px) / 15 - 9px), 28px) !important; height: clamp(20px, calc((100vh - 300px) / 15 - 9px), 28px) !important; }'
    '.tt-ico { display: inline-flex; align-items: center; justify-content: center; width: 28px; height: 28px; border-radius: 8px;'
    '  background: #1C2030; border: 1px solid rgba(47,110,168,.55); font-size: 15px; flex-shrink: 0; transition: all .15s; }'
    '.tt-navtxt { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: var(--tt-otx,#C9CDD6); }'
    '.tt-nav-on .tt-navtxt { color: var(--tt-white,#FFFFFF); }'
    '.tt-logout.q-btn:hover .tt-navtxt { color: #FCA5A5; }'
    '.tt-nav.q-btn:hover { background: rgba(47,110,168,.08); border-color: rgba(47,110,168,.55); }'
    '.tt-nav.q-btn:hover .tt-ico { border-color: #6AA3D6; }'
    # the page you are on: blue tile with a soft glow, a light frame and a small dot
    '.tt-nav-on.q-btn { background: linear-gradient(90deg, rgba(47,110,168,.30), rgba(47,110,168,.08)) !important;'
    '  border-color: rgba(106,163,214,.45) !important; color: var(--tt-white,#FFFFFF) !important; font-weight: 600;'
    '  box-shadow: 0 0 18px rgba(47,110,168,.18); }'
    '.tt-nav-on .tt-ico { background: linear-gradient(135deg, #1F4A75, #6AA3D6); border-color: #9CC3E6;'
    '  box-shadow: 0 0 10px rgba(106,163,214,.45); }'
    '.tt-nav-on.q-btn:after { content: ""; position: absolute; right: 8px; top: 50%; width: 6px; height: 6px; margin-top: -3px;'
    '  border-radius: 50%; background: #9CC3E6; box-shadow: 0 0 8px #9CC3E6; }'
    # account box: like the cards, with a ring around the letter and a green online dot
    '.tt-acc { background: linear-gradient(180deg,var(--tt-oacc,#1E2230),#181B26); border: 1px solid var(--tt-line3,#3A3F52); border-radius: 10px;'
    '  box-shadow: 0 2px 8px rgba(0,0,0,.35); }'
    '.tt-av { position: relative; box-shadow: 0 0 0 2px var(--tt-oacc,#1E2230), 0 0 0 4px #6AA3D6; }'
    '.tt-av:after { content: ""; position: absolute; right: -2px; bottom: -2px; width: 10px; height: 10px; border-radius: 50%;'
    '  background: #34D399; border: 2px solid var(--tt-oacc,#1E2230); }'
    # log out: a card-style button with a red-tinted icon tile; red glow on hover
    '.tt-logout.q-btn { justify-content: flex-start !important; border-radius: 10px; min-height: 42px; padding: 4px 8px;'
    '  background: linear-gradient(180deg,#1C1F2B,#161922); border: 1px solid var(--tt-line3,#3A3F52); color: var(--tt-otx,#C9CDD6) !important;'
    '  box-shadow: 0 2px 8px rgba(0,0,0,.30); transition: all .15s; }'
    '.tt-logout.q-btn .q-btn__content { justify-content: flex-start; gap: 10px; flex-wrap: nowrap; width: 100%; }'
    '.tt-ico-out { background: rgba(248,113,113,.10) !important; border-color: rgba(248,113,113,.35) !important; color: #F87171; }'
    '.tt-logout-arrow { margin-left: auto; color: #4A5268; transition: all .15s; }'
    '.tt-logout.q-btn:hover { border-color: rgba(248,113,113,.55); background: linear-gradient(180deg,#2A1E24,#1E1820);'
    '  color: #FCA5A5 !important; box-shadow: 0 0 16px rgba(248,113,113,.15); }'
    '.tt-logout.q-btn:hover .tt-ico-out { background: rgba(248,113,113,.22) !important; }'
    '.tt-logout.q-btn:hover .tt-logout-arrow { color: #F87171; transform: translateX(2px); }'
    # shorter screens: the menu steps down in size so it never needs scrolling
    '@media (max-height: 895px) {'
    '  .tt-ico { font-size: 14px !important; }'
    '  .tt-navgroup { margin-top: 7px !important; padding: 3px 8px 5px !important; }'
    '  .tt-head { padding-top: 9px !important; padding-bottom: 9px !important; }'
    '  .tt-logout.q-btn { min-height: 40px !important; }'
    '}'
    '@media (max-height: 820px) {'
    '  .tt-navgroup { margin-top: 6px !important; padding: 2px 8px 4px !important; }'
    '  .tt-navsec { margin: 2px 2px 3px !important; }'
    '  .tt-head { padding-top: 7px !important; padding-bottom: 7px !important; }'
    '  .tt-acc { margin-top: 8px !important; padding-top: 5px !important; padding-bottom: 5px !important; }'
    '  .tt-logout.q-btn { min-height: 36px !important; }'
    '}'
    '@media (max-height: 740px) {'
    '  .tt-nav.q-btn { font-size: 13.5px !important; padding: 1px 8px !important; }'
    '  .tt-ico { font-size: 13px !important; border-radius: 6px !important; }'
    '  .tt-navgroup { margin-top: 5px !important; padding: 2px 6px 3px !important; border-radius: 10px !important; }'
    '  .tt-navsec { font-size: 9.5px !important; margin: 1px 2px 2px !important; }'
    '  .tt-logo svg { width: 36px !important; height: 36px !important; }'
    '  .tt-head { padding-top: 6px !important; padding-bottom: 6px !important; }'
    '  .tt-dbline { display: none !important; }'
    '  .tt-acc { padding-top: 4px !important; padding-bottom: 4px !important; }'
    '  .tt-av { width: 24px !important; height: 24px !important; font-size: 12px !important; }'
    '  .tt-logout.q-btn { min-height: 34px !important; }'
    '}'
    '@media (max-height: 650px) {'
    '  .tt-nav.q-btn { font-size: 13px !important; }'
    '  .tt-ico { font-size: 12px !important; }'
    '  .tt-navgroup { margin-top: 4px !important; padding: 1px 6px 2px !important; }'
    '  .tt-acc { margin-top: 5px !important; }'
    '  .tt-logout.q-btn { min-height: 30px !important; }'
    '}'
    '</style>')

# v2.9 menu: a deep-blue gradient, white text, line icons, and gold for the page you are on
NAV_BLUE_CSS = ('<style>'
    '.q-drawer { background: linear-gradient(180deg, #22344A 0%, #1A2331 35%, #14181F 100%) !important;'
    '  border-right: 1px solid rgba(255,255,255,.07) !important; }'
    '.tt-head { background: transparent !important; border-bottom: 1px solid rgba(255,255,255,.12); }'
    '.tt-navgroup { background: transparent !important; border: 0 !important; box-shadow: none !important; padding: 2px 2px 4px !important; }'
    '.tt-navsec { color: var(--tt-sub,#9FB0C3) !important; font-family: Oswald, sans-serif; letter-spacing: .18em !important; }'
    '.tt-navsec:after { background: linear-gradient(90deg, rgba(255,255,255,.18), rgba(255,255,255,0)) !important; }'
    '.tt-nav.q-btn { color: #E7EEF6 !important; border-color: transparent !important; }'
    '.tt-navtxt { color: #E7EEF6 !important; font-weight: 500; }'
    '.tt-ico { background: rgba(255,255,255,.08) !important; border: 1px solid rgba(255,255,255,.10) !important; color: #D5E3F2; }'
    '.tt-ico svg { width: 16px; height: 16px; }'
    '.tt-nav.q-btn:hover { background: rgba(255,255,255,.07) !important; }'
    '.tt-nav.q-btn:hover .tt-ico { border-color: rgba(246,197,16,.55) !important; }'
    '.tt-nav-on.q-btn { background: rgba(246,197,16,.15) !important; border-color: transparent !important; box-shadow: inset 3px 0 0 #F6C510 !important; }'
    '.tt-nav-on .tt-ico { background: #F6C510 !important; border-color: #F6C510 !important; color: #0C2036 !important; box-shadow: none !important; }'
    '.tt-nav-on .tt-navtxt { color: var(--tt-white,#FFFFFF) !important; font-weight: 600; }'
    '.tt-nav-on.q-btn:after { display: none !important; }'
    '.tt-acc { background: rgba(255,255,255,.07) !important; border: 1px solid rgba(255,255,255,.12) !important; box-shadow: none !important; }'
    '.tt-av { box-shadow: 0 0 0 2px #163A5E, 0 0 0 4px rgba(246,197,16,.6) !important; }'
    '.tt-av:after { border-color: #163A5E !important; }'
    '.tt-acc .text-gray-300, .tt-acc .text-gray-400 { color: var(--tt-sub,#B7CCE3) !important; }'
    '.tt-logout.q-btn { background: rgba(255,255,255,.06) !important; border: 1px solid rgba(255,255,255,.12) !important; box-shadow: none !important; }'
    '.tt-logout.q-btn:hover { background: rgba(248,113,113,.14) !important; border-color: rgba(248,113,113,.55) !important; }'
    '.tt-logout-arrow { color: rgba(255,255,255,.4) !important; }'
    '</style>')


# v2.9.7 menu in Safari style: calm grey rows, thin blue icons, a light grey highlight for the page you are on, and a
# sidebar button that folds the menu to its icons (Quasar 'mini' drawer) and back. Comes after NAV_BLUE_CSS.
NAV_SAFARI_CSS = ('<style>'
    '.q-drawer { background: linear-gradient(180deg, rgba(40,44,54,.97), rgba(28,31,39,.98)) !important;'
    '  border-right: 1px solid rgba(255,255,255,.08) !important; }'
    '.tt-head { border-bottom: 0 !important; }'
    '.tt-navgroup { padding: 0 !important; margin-top: 10px !important; }'
    '.tt-navsec { font-family: inherit !important; text-transform: none !important; letter-spacing: 0 !important;'
    '  font-size: 11px !important; font-weight: 600 !important; color: rgba(235,235,245,.45) !important; margin: 4px 10px 3px !important; }'
    '.tt-navsec:after { display: none !important; }'
    '.tt-nav.q-btn { border-radius: 7px !important; padding: 0 10px !important; box-shadow: none !important; }'
    '.tt-nav.q-btn .q-btn__content { gap: 9px !important; }'
    '.tt-navtxt { font-size: 13.5px !important; font-weight: 400 !important; color: rgba(255,255,255,.88) !important; }'
    '.tt-ico, .tt-nav-on .tt-ico { background: transparent !important; border: 0 !important; box-shadow: none !important;'
    '  color: #5AA9FF !important; width: 22px !important; height: 22px !important; }'
    '.tt-ico svg { width: 18px !important; height: 18px !important; }'
    '.tt-nav.q-btn:hover { background: rgba(255,255,255,.06) !important; }'
    '.tt-nav-on.q-btn { background: rgba(255,255,255,.13) !important; box-shadow: none !important; }'
    '.tt-nav-on .tt-navtxt { color: var(--tt-white,#FFFFFF) !important; font-weight: 500 !important; }'
    '.tt-acc { background: transparent !important; border: 0 !important; }'
    '.tt-logout.q-btn { background: transparent !important; border: 0 !important; }'
    '.tt-logout.q-btn:hover { background: rgba(255,255,255,.06) !important; }'
    '.tt-sidebtn.q-btn { color: #C9CDD3 !important; border-radius: 6px; }'
    '.tt-flags .q-btn { font-size: 14px !important; min-width: 24px !important; min-height: 22px !important; padding: 0 2px !important; }'
    '.tt-sidebtn.q-btn:hover { background: rgba(255,255,255,.08); }'
    # folded: only the icons
    '.q-drawer--mini .tt-navtxt, .q-drawer--mini .tt-navsec, .q-drawer--mini .tt-acc, .q-drawer--mini .tt-logo,'
    ' .q-drawer--mini .tt-headtxt, .q-drawer--mini .tt-flags, .q-drawer--mini .tt-logout-arrow { display: none !important; }'
    '.q-drawer--mini .tt-head { justify-content: center !important; padding: 0 !important; }'
    '.q-drawer--mini .tt-navcol, .q-drawer--mini .tt-logwrap { padding-left: 6px !important; padding-right: 6px !important; }'
    '.q-drawer--mini .tt-nav.q-btn, .q-drawer--mini .tt-logout.q-btn { padding: 0 !important; }'
    '.q-drawer--mini .tt-nav.q-btn .q-btn__content, .q-drawer--mini .tt-logout.q-btn .q-btn__content { justify-content: center !important; }'
    '.q-drawer--mini .tt-navgroup { margin-top: 12px !important; }'
    '</style>')


# 3.0 menu: the same dark cards, borders and blue as the pages. Gold stays for the logo and main buttons only.
NAV_TT3_CSS = ('<style>'
    '.q-drawer { background: var(--tt-side,#0B0E14) !important; border-right: 1px solid var(--tt-line,#1F2733) !important; }'
    '.tt-head { border-bottom: 1px solid var(--tt-line,#1F2733) !important; }'
    '.tt-headtxt .text-xs { color: var(--tt-mute,#7F8EA3) !important; }'
    '.tt-navgroup { background: transparent !important; border: 0 !important; box-shadow: none !important;'
    '  padding: 0 !important; margin-top: 12px !important; }'
    '.tt-navsec { font-family: Oswald, sans-serif !important; text-transform: uppercase !important; letter-spacing: .14em !important;'
    '  font-size: 11px !important; font-weight: 600 !important; color: var(--tt-sub,#9FB0C3) !important; margin: 2px 10px 4px !important; }'
    '.tt-navsec:after { display: block !important; content: ""; flex: 1; height: 1px; background: var(--tt-line,#1F2733) !important; }'
    '.tt-nav.q-btn { border-radius: 8px !important; border: 1px solid transparent !important; padding: 0 10px !important;'
    '  box-shadow: none !important; }'
    '.tt-navtxt { color: var(--tt-tx3,#C9D4E0) !important; font-size: 13.5px !important; font-weight: 400 !important; }'
    '.tt-ico, .tt-nav-on .tt-ico { color: #6AA3D6 !important; background: transparent !important; border: 0 !important; box-shadow: none !important; }'
    '.tt-nav.q-btn:hover { background: var(--tt-card,#151A23) !important; border-color: var(--tt-line,#1F2733) !important; }'
    '.tt-nav-on.q-btn { background: var(--tt-card,#151A23) !important; border-color: var(--tt-line2,#2C3444) !important;'
    '  box-shadow: inset 3px 0 0 #6AA3D6 !important; }'
    '.tt-nav-on .tt-navtxt { color: var(--tt-white,#FFFFFF) !important; font-weight: 600 !important; }'
    '.tt-nav-on .tt-ico { color: #9CC3E6 !important; }'
    '.tt-nav-on.q-btn:after { display: none !important; }'
    '.tt-acc { background: var(--tt-card,#151A23) !important; border: 1px solid var(--tt-line,#1F2733) !important; border-radius: 10px !important; box-shadow: none !important; }'
    '.tt-av { background: #1E3348 !important; color: #FFFFFF !important; box-shadow: 0 0 0 2px var(--tt-card,#151A23), 0 0 0 3px #6AA3D6 !important; }'
    '.tt-av:after { border-color: var(--tt-card,#151A23) !important; }'
    '.tt-acc .text-gray-300, .tt-acc .text-gray-400 { color: var(--tt-sub,#9FB0C3) !important; }'
    '.tt-logwrap { border-top: 1px solid var(--tt-line,#1F2733) !important; }'
    '.tt-logout.q-btn { background: var(--tt-card,#151A23) !important; border: 1px solid var(--tt-line,#1F2733) !important; border-radius: 8px !important; }'
    '.tt-logout.q-btn:hover { background: rgba(248,113,113,.10) !important; border-color: rgba(248,113,113,.45) !important; }'
    '.tt-logout-arrow { color: #4A5568 !important; }'
    '.tt-sidebtn.q-btn { color: var(--tt-sub,#9FB0C3) !important; }'
    '.tt-sidebtn.q-btn:hover { background: var(--tt-card,#151A23) !important; }'
    '.q-drawer--mini .tt-navsec:after { display: none !important; }'
    '.q-drawer--mini .tt-nav-on.q-btn { box-shadow: none !important; }'
    '</style>')


# Page headers: (icon, title, what the page is for). Titles match the menu.
PAGE_INFO = {
    '/import': ('📥', 'Import Players', 'Upload a Hattrick CSV, an App CSV/XLSX export or a .hrf file. Nothing is saved '
                'until you review the parsed players below and confirm.'),
    '/': ('⚽', 'Subskill Estimator', 'Every player in one list, like the NT sheet. Change a skill in a row and that row\'s TSI and wage update at once.'),
    '/autosolver': ('⚡', 'Subskill Auto-Solver', 'Estimate a player\'s subskills from his TSI, wage, age and position.'),
    '/training': ('🏋️', 'Training Planner', 'See when a player reaches his next skill levels.'),
    '/roster': ('📊', 'Roster', 'All your players with every skill, ready to copy to the Hattrick forum.'),
    '/weekly': ('📅', 'Weekly changes', 'Form, stamina, TSI and wage of a watchlist: last week against this week.'),
    '/lists': ('📋', 'Lists & weekly updates', 'Your own watchlists, lists you share with up to 4 others, and what changed '
               'this week.'),
    '/lists/shared': ('👥', 'Lists & weekly updates', 'Lists you work on together with up to 4 others: the same players, '
                      'skills and weekly updates for everyone.'),
    '/reference': ('🗄️', 'Reference Database', 'Real players with known skills, used as peers by the Auto-Solver.'),
    '/lineup': ('📋', 'Lineup Simulator', 'Build a lineup and see the match ratings it will get.'),
    '/predictor': ('🎯', 'Score Predictor', 'Compare two teams\' ratings and see the expected score and chances.'),
    '/tstc': ('📈', 'Team Spirit & Confidence Estimator', 'Plan attitudes and expected results, and see the team spirit and '
              'confidence you will have going into each match.'),
    '/boxplot': ('📦', 'Boxplot (BETA)', 'An average hides a lot. See how many goals a team really scores, match by match.'),
    '/config': ('🌐', 'Country Target Skills', 'The skill profile per position and age the solver aims at, per country.'),
    '/users': ('👥', 'Account & Users', 'Your password and roster, and (admin) the user accounts.'),
    '/import/update': ('♻️', 'Update players', 'New TSI, form and stamina for players you already have, from a Hattrick or '
                       'HTP file. Your skills stay as they are unless you change them here.'),
    '/import/reference': ('🗄️', 'Reference players', 'Add real players with known skills to the reference database '
                          '(CSV / XLSX).'),
}


# ── A tab bar under the page header (Nov 2026): the parts of one area, each its own light page ──────────────────────
HUB_TABS_CSS = '''
<style>
.tt-hub { display: flex; flex-wrap: wrap; gap: 6px; padding: 6px; margin: 12px 0 16px; background: var(--tt-card,#151A23);
  border: 1px solid var(--tt-line,#1F2733); border-radius: 12px; }
.tt-hub a { display: inline-flex; align-items: center; gap: 8px; min-height: 40px; padding: 0 16px; border-radius: 9px;
  color: var(--tt-tx3,#C9D4E0); font: 600 14px Inter, system-ui, sans-serif; text-decoration: none !important; }
.tt-hub a:hover { background: var(--tt-line,#1F2733); color: #FFFFFF; }
.tt-hub a.on { background: #F6C510; color: var(--tt-bg,#0E1117) !important; }
.tt-hub a .sub { font-weight: 400; font-size: 12px; opacity: .75; }
</style>
'''
IMPORT_TABS = [('/import', '📥', 'Import players', 'new and existing'),
               ('/import/update', '♻️', 'Update players', 'TSI · form · stamina, skills stay'),
               ('/import/reference', '🗄️', 'Reference players', 'to the reference database')]


LISTS_TABS = [('/lists', '📋', 'Personal watchlists', 'only you'),
              ('/lists/shared', '👥', 'Shared lists', 'up to 5 people'),
              ('/weekly', '📅', 'Weekly updates', 'form · stamina · TSI · wage')]


def hub_tabs(tabs, active):
    """The tab bar of an area (e.g. IMPORT_TABS): links, the active one gold."""
    import html as _h
    ui.add_head_html(HUB_TABS_CSS)
    links = ''.join(f'<a href="{href}" class="{"on" if href == active else ""}" data-tab="{href}">{icon} {_h.escape(tr(label))}'
                    + (f' <span class="sub">· {_h.escape(tr(sub))}</span>' if sub else '') + '</a>'
                    for href, icon, label, sub in tabs)
    return ui.html(f'<nav class="tt-hub" aria-label="{_h.escape(tr("Sections"))}">{links}</nav>').classes('w-full')


def page_title(href, subtitle=None):
    """3.0 (Nov 2026): every page gets the new header (TOOLTRICK word, title, one line, buttons on the right).
    -> the row for the page's buttons."""
    return page_header(href, subtitle)


def page_title_band(href, subtitle=None):
    """(before 3.0) The page header: a deep-blue band with a faint pitch, the menu group, a gold badge with the page icon,
    the title, a gold line and one line on what the page is for."""
    icon, title, sub = PAGE_INFO.get(href, ('', href, None))
    text = subtitle if subtitle is not None else sub
    group = next((sec for sec, items in NAV_GROUPS if any(h == href for h, _, _ in items)), '')
    with ui.element('div').classes('w-full tt-hero mt-12 md:mt-0') as hero:   # room for the phone menu button
        ui.html(CHALK_SVG).classes('tt-chalk-wrap').style('position:absolute; inset:0;')
        if group:
            ui.label(tr(group)).classes('tt-kicker')
        with ui.row().classes('items-center gap-3 no-wrap').style('margin-top: 4px;'):
            badge = ICONS.get(href)
            ui.html(f'<div class="tt-badge">{badge}</div>' if badge else f'<div class="tt-badge" style="font-size:20px">{icon}</div>')
            ui.label(title).classes('tt-h1')
        ui.element('div').classes('tt-goldrule')
        if text:
            ui.label(text).classes('tt-htag')
    return hero


TT3_HEAD_CSS = '''
<style>
.tt3-head { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 16px; margin: 4px 0 20px; }
.tt3-h1 { margin: 0; font-family: Oswald, sans-serif; font-weight: 700; font-size: 30px; line-height: 1.1; letter-spacing: .05em;
  text-transform: uppercase; display: flex; flex-wrap: wrap; gap: 0 .3em; }
.tt3-h1 .w1 { color: var(--tt-white,#FFFFFF); } .tt3-h1 .w2 { color: #F6C510; }
@media (max-width: 768px) { .tt3-h1 { font-size: 24px; } }
.tt3-sub { margin-top: 6px; font-size: 14px; color: var(--tt-sub,#9FB0C3); max-width: 760px; }
.tt3-actions { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
.tt3-btn.q-btn { min-height: 40px; padding: 0 16px; border-radius: 8px; border: 1px solid var(--tt-line3,#3A3F52); background: transparent !important;
  color: var(--tt-tx,#E6EDF5) !important; font: 600 13px Inter, sans-serif; text-transform: none; }
.tt3-btn.tt3-on.q-btn { border-color: #6AA3D6; background: rgba(106,163,214,.16) !important; }
.tt3-gold.q-btn { min-height: 40px; padding: 0 16px; border-radius: 8px; background: #F6C510 !important; color: var(--tt-bg,#0E1117) !important;
  font: 700 13px Inter, sans-serif; text-transform: none; }
.tt3-panel { box-sizing: border-box; background: var(--tt-card,#151A23); border: 1px solid var(--tt-line,#1F2733); border-radius: 12px; padding: 14px 16px; }
</style>
'''


def page_header(href, subtitle=None):
    """The 3.0 page header (Nov 2026): the page name as the title in the Tooltrick colours, one line on what the page is
    for, and the page's buttons on the right. -> the row for those buttons."""
    ui.add_head_html(TT3_HEAD_CSS)
    icon, title, sub = PAGE_INFO.get(href, ('', href, None))
    text = subtitle if subtitle is not None else sub
    with ui.element('header').classes('w-full tt3-head mt-12 md:mt-0'):
        with ui.column().classes('gap-0'):
            # The page name is the title, in the Tooltrick colours: first word white, the rest gold (one word: gold)
            words = str(tr(title)).split(' ', 1)
            with ui.element('h1').classes('tt3-h1'):
                if len(words) == 2:
                    ui.label(words[0]).classes('w1')
                    ui.label(words[1]).classes('w2')
                else:
                    ui.label(words[0]).classes('w2')
            if text:
                ui.label(tr(text)).classes('tt3-sub')
        actions = ui.element('div').classes('tt3-actions')
    return actions


def _html_esc(s):
    import html as _h
    return _h.escape(str(s))


def _logo_svg(size=46):
    """The Tooltrick logo at the given size."""
    return logo_svg(size, 'side')


def render_sidebar(current_user, active_href):
    theme_switch(current_user)
    ui.add_head_html(NAV_CSS)
    ui.add_head_html(NAV_BLUE_CSS)
    ui.add_head_html(NAV_SAFARI_CSS)
    ui.add_head_html(NAV_TT3_CSS)
    try:
        _mini = bool(app.storage.user.get('nav_mini', False))
    except Exception:
        _mini = False
    drawer = ui.left_drawer(fixed=True, bordered=True).classes('p-0').props('width=280 mini-width=60' + (' mini' if _mini else '')) \
        .style('border-right: 1px solid rgba(255,255,255,.08);')

    def _toggle_mini():
        """The sidebar button (as in Safari): fold the menu to its icons, or open it again; remembered per browser."""
        now = 'mini' not in drawer.props
        if now:
            drawer.props('mini')
        else:
            drawer.props(remove='mini')
        side_btn.props(f"icon={'sym_o_left_panel_open' if now else 'sym_o_left_panel_close'}")
        try:
            app.storage.user['nav_mini'] = now
        except Exception:
            pass
    with drawer:
        with ui.column().classes('w-full h-full gap-0 no-wrap'):
            # Header strip: the logo, name and version
            with ui.row().classes('w-full items-center gap-3 no-wrap px-4 py-3 tt-head'):
                ui.html(_logo_svg(44)).classes('tt-logo')
                with ui.column().classes('gap-0 flex-grow tt-headtxt'):
                    ui.html(WORDMARK).style('font-size: 20px; line-height: 1.1;')
                    ui.label(f'v{APP_VERSION} · Hattrick Toolkit').classes('text-xs').style('color: var(--tt-sub,#B7CCE3);').mark('app-version')
                side_btn = ui.button(icon='sym_o_left_panel_open' if _mini else 'sym_o_left_panel_close', on_click=_toggle_mini) \
                    .props('flat dense size=md').classes('tt-sidebtn').mark('nav-sidebar-toggle')
                # Close button — only visible on mobile
                ui.button(icon='close', on_click=drawer.hide).props('flat round dense color=white') \
                    .classes('mobile-hamburger').style('opacity: 0.8')

            # Account card: who is logged in, and which database is connected
            with ui.row().classes('items-center gap-3 no-wrap mx-3 mt-3 mb-1 px-3 py-2 tt-acc').style(
                    'width: calc(100% - 24px);'):
                ui.label((str(current_user or '?')[:1] or '?').upper()).classes('font-bold text-sm tt-av').style(
                    f'background: {GOLD}; color: {NAVY}; width: 30px; height: 30px; border-radius: 50%; '
                    'display: flex; align-items: center; justify-content: center; flex-shrink: 0;')
                with ui.column().classes('gap-0 min-w-0 flex-grow'):
                    with ui.row().classes('items-center gap-2 no-wrap'):
                        ui.label(str(current_user)).classes('text-sm font-semibold truncate')
                        with ui.element('div').classes('tt-flags'):      # language: here since v2.9.7 (room for the sidebar button)
                            lang_flags(current_user)
                    with ui.element('div').classes('text-xs tt-dbline').style('margin-bottom: -12px;'):
                        render_db_status_badge()

                def _sync():
                    # read everything from the database again (changes from the app on another computer)
                    try:
                        from data_layer import sync_now
                        sync_now()
                    except Exception:
                        pass
                    try:
                        app.storage.user['tt_synced'] = True
                    except Exception:
                        pass
                    ui.navigate.reload()
                ui.button(icon='sync', on_click=_sync).props('flat round dense size=sm color=grey-5')

            # The pages, in three groups (each a small card)
            def nav_item(icon, label, on=False, on_click=None):
                btn = ui.button(on_click=on_click).props('flat no-caps align=left color=grey-4') \
                    .classes('w-full nav-btn tt-nav' + (' tt-nav-on' if on else ''))
                with btn:
                    ui.html(f'<span class="tt-ico">{icon}</span>')
                    ui.label(tr(label)).classes('tt-navtxt')
                return btn

            with ui.column().classes('w-full gap-0 px-3 pb-3 flex-grow tt-navcol').style('overflow-y: auto;'):
                for section, items in NAV_GROUPS:
                    with ui.element('div').classes('tt-navgroup'):
                        ui.label(section).classes('tt-navsec')
                        for href, icon, label in items:
                            nav_item(ICONS.get(href, icon), label, href == active_href, lambda h=href: ui.navigate.to(h))
                        if section == 'Settings' and available_manuals():
                            # Manuals: a small menu (English / Nederlands)
                            with nav_item(ICONS['manuals'], 'Manuals'):
                                with ui.menu().props('anchor="top right" self="top left"'):
                                    for m_label, url in available_manuals():
                                        ui.menu_item(m_label, on_click=lambda u=url: ui.navigate.to(u, new_tab=True))

            # Log out, always at the bottom
            with ui.element('div').classes('w-full px-3 py-2 tt-logwrap').style('border-top: 1px solid rgba(255,255,255,.10);'):
                with ui.button(on_click=lambda: (_logout(), ui.navigate.to('/'))).props('flat no-caps color=grey-4') \
                        .classes('w-full tt-logout'):
                    with ui.element('span').classes('tt-ico tt-ico-out'):
                        ui.icon('logout', size='17px')
                    ui.label(tr('Log out')).classes('tt-navtxt font-semibold')
                    ui.icon('chevron_right', size='18px').classes('tt-logout-arrow')

    # Hamburger button — only visible on mobile
    with ui.page_sticky(position='top-left', x_offset=8, y_offset=8):
        ui.button(icon='menu', on_click=drawer.toggle).props('flat round color=white').classes('mobile-hamburger').style('background: var(--tt-ocard,#1C1C24); border: 1px solid var(--tt-oline,#3B3B4D);')


# ── Hattrick markup helpers (shared by predictor / TS-TC pages) ─────────────
def ht_row(cells, header=False):
    tag = 'th' if header else 'td'
    return '[tr]' + ''.join(f'[{tag}]{c}[/{tag}]' for c in cells) + '[/tr]'


def compact_tables(text):
    """Hattrick turns every line break into an empty line, and breaks inside a [table]
    end up as blank space above the table — so each table is written on one line."""
    return re.sub(r'\[table\].*?\[/table\]', lambda m: re.sub(r'\s*\n\s*', '', m.group(0)),
                  text, flags=re.S | re.I)


def copy_text(text, what):
    """Copy text to the user's clipboard (with a fallback for browsers without the Clipboard API)."""
    text = compact_tables(text)
    ui.run_javascript(f'''
        var text = {json.dumps(text)};
        navigator.clipboard.writeText(text).catch(() => {{
            const ta = document.createElement("textarea");
            ta.value = text; document.body.appendChild(ta); ta.select();
            document.execCommand("copy"); document.body.removeChild(ta);
        }});
    ''')
    ui.notify(f'📋 {what} copied ({len(text)} characters)', type='positive')


def markup_block(text, what, title='📋 Hattrick markup'):
    """Text preview with a copy button (same pattern as the Auto-Solver)."""
    if '[table]' in text.lower():
        text = compact_tables(text)
    with ui.row().classes('w-full items-center gap-2 mt-3'):
        ui.label(title).classes('text-xs text-gray-400')
        ui.button('📋 Copy', on_click=lambda: copy_text(text, what)).props('outline dense')
    ui.textarea(value=text).classes('w-full font-mono text-xs').props('rows=6 readonly outlined')