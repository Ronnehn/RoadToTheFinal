import math
import time
from nicegui import ui, app
from shell import apply_theme, require_login, render_sidebar, ACCENT, ACCENT_DARK, FORM_GREEN, copy_text, page_title, opt_panel, opt_hint, form_stamina_color, tt_card, tt3_tabs
from i18n import tr, tr_list
from data_layer import get_user_pref, set_user_pref
from data_layer import (
    load_user_db, get_db_connection, get_country_richtskills, safe_float, safe_int,
    get_watchlists, sync_player_to_reference_db, get_player_history,
)
from ht_engine import (
    normalize_position,
    get_flag, normalize_nationality, player_links, player_forum_markup,
    calculate_exact, calculate_htms_ability, calculate_htms_potential, clean_spec,
    is_player_u21, sh_fallback_for, skill_level_label, SPECIALITY_OPTIONS, lookup_wage, HATTRICK_SKILL_WORDS,
)
from richtskills_data import RICHTSKILLS_DEFAULT
import json as _json


class _Slider(ui.slider):
    """Slider whose value isn't echoed back while dragging (keeps the thumb smooth on slow connections)."""
    LOOPBACK = False


# Skill bars you can drag (like the Auto-Solver, without locks): the level word follows while dragging,
# the number box and the calculated TSI / wage update when you let go.
EST_SLIDER_CSS = '''
<style>
.tt-eskbar { position: relative; }
.tt-est-form.nicegui-grid { column-gap: 14px !important; row-gap: 16px !important; }
@media (min-width: 900px) { .tt-estbar { flex-wrap: nowrap !important; } }
.tt-est-form.nicegui-grid { grid-template-columns: repeat(2, minmax(0, 1fr)) !important; }
@media (min-width: 768px) { .tt-est-form.nicegui-grid { grid-template-columns: repeat(4, minmax(0, 1fr)) !important; } }
@media (min-width: 1280px) { .tt-est-form.nicegui-grid { grid-template-columns: repeat(6, minmax(0, 1fr)) !important; } }
.tt-est-main.nicegui-grid { grid-template-columns: minmax(0, 1fr) !important; }
@media (min-width: 1100px) { .tt-est-main.nicegui-grid { grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr) !important; } }
@media (max-width: 767px) { .tt-est-form .col-span-2 { grid-column: span 2 / span 2; } }
@media (max-width: 600px) { .tt-est-save.nicegui-grid { grid-template-columns: minmax(0, 1fr) !important; } }
.tt-est-form.nicegui-grid > .q-field { max-width: none !important; }
.tt-chk.nicegui-grid { grid-template-columns: 70px 1fr 1fr 1fr !important; column-gap: 8px; row-gap: 6px; }
.tt-chk-h { font-family: Oswald, sans-serif; font-size: 11.5px; letter-spacing: .1em; text-transform: uppercase; color: var(--tt-mute,#8FA3BA); }
.tt-chk-n { font-size: 14px; color: var(--tt-tx3,#C9D4E0); }
.tt-chk-v { font-family: Oswald, sans-serif; font-size: 17px; font-weight: 600; color: var(--tt-white,#FFFFFF); }
.tt-chk-d { font-size: 14px; font-weight: 600; }
@media (min-width: 1280px) { .tt-est-form.nicegui-grid { grid-template-columns: repeat(8, minmax(0, 1fr)) !important; } }
.tt-skrow { padding: 3px 0; }
.tt-est-form .q-select .q-field__native { flex-wrap: nowrap !important; overflow: hidden; }
.tt-est-form .q-select .q-field__native span { display: inline-flex; align-items: center; gap: 4px; white-space: nowrap; }
.tt-skname { width: 90px; flex-shrink: 0; font-size: 13.5px; color: var(--tt-sub,#9FB0C3); }
.tt-sknum { width: 76px; flex-shrink: 0; }
.q-field.tt-sknum:not(.q-textarea):not(.q-select--multiple) .q-field__control { height: 34px !important; min-height: 34px !important; padding: 0 6px !important; border-radius: 8px !important; }
.tt-sknum .q-field__native { text-align: center; font-family: Oswald, sans-serif !important; font-weight: 600 !important; font-size: 16px !important;
  padding: 0 !important; min-height: 34px !important; color: var(--tt-white,#FFFFFF); }
.q-field.tt-sknum:not(.q-textarea):not(.q-select--multiple) .q-field__marginal { height: 34px !important; min-height: 34px !important; }
.tt-elvl { width: 30px; flex-shrink: 0; text-align: right; font-family: Oswald, sans-serif; font-weight: 600; font-size: 16px; color: var(--tt-white,#FFFFFF); }
.tt-eskbar .q-slider__thumb { opacity: 0; transition: opacity .15s; }
.tt-eskbar:hover .q-slider__thumb { opacity: 1; }
.tt-src { display: inline-block; margin-top: 8px; font-size: 11.5px; color: var(--tt-mute,#8FA3BA); border: 1px dashed var(--tt-oline3,#33465C); border-radius: 6px; padding: 2px 8px; }
.tt-eskbar .q-slider__track { background: #262D38; border-radius: 6px; }
.tt-eskbar .q-slider__inner { background: transparent; }
.tt-eskbar .q-slider__selection { background: var(--fs, #24782E); border-radius: 6px; }
.tt-eskbar .q-slider__thumb { color: var(--tt-tx2,#FAFAFA); }
.tt-eword { position: absolute; left: 8px; top: 50%; transform: translateY(-50%); font-size: 12px; color: var(--tt-tx2,#FAFAFA);
            pointer-events: none; z-index: 2; white-space: nowrap; }
.tt-chip { display: inline-block; padding: 2px 8px; border-radius: 6px; font-size: 12px; font-weight: 600; margin-right: 6px; }
</style>
'''
try:   # Hattrick specialty icons
    import spec_icons as SI
except ImportError:
    SI = None


# Rough upper bound for main-skill growth per training week for young players with
# full training (levels/week). Only used to flag clearly impossible growth since the
# last birthday (when Hattrick last updated the wage).
MAX_TRAIN_RATE = 0.20
MAX_TRAIN_RATE_GK = 0.30


# ══ The player list (Nov 2026): every player in one table, like the NT sheet ══════════════════════════════════════
# Skill boxes you can type in (blue, darker = higher); the row's calculated TSI / wage follow. The round button picks
# the player for the calculator below; a change in a row is a change in the calculator (it saves itself, as always).
# For the picked player the TSI boxes light up cyan and the wage boxes violet when a change moves them.
EST_LIST_KEYS = ['GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH']
EST_LIST_SHORT = {'GK': 'GK', 'DE': 'DE', 'PM': 'PM', 'WI': 'WI', 'Pas': 'PA', 'SC': 'SC', 'SH': 'SP'}
EST_PAGE_SIZES = [25, 50, 100, 0]          # 0 = all
EST_CALC_CSS = '''
<style>
.tt-est-head { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 16px; margin: 4px 0 18px; }
.tt-est-titles { display: flex; flex-direction: column; gap: 6px; max-width: 780px; }
.tt-est-titles .wm { font-family: Oswald, sans-serif; font-weight: 700; letter-spacing: .06em; font-size: 14px; }
.tt-est-titles .wm span { color: var(--tt-white,#FFFFFF); } .tt-est-titles .wm b { color: #F6C510; font-weight: 700; }
.tt-est-titles h1 { margin: 0; font-size: 28px; font-weight: 700; color: var(--tt-tx2,#FAFAFA); line-height: 1.2; }
.tt-est-titles p { margin: 0; font-size: 14px; color: var(--tt-sub,#9FB0C3); }
.tt-est-new.q-btn { min-height: 40px; padding: 0 16px; border-radius: 8px; background: #F6C510 !important; color: var(--tt-bg,#0E1117) !important; font-weight: 700; }
.tt-est-chip.q-btn { min-height: 36px; padding: 0 12px; border-radius: 999px; background: var(--tt-ocard,#1C1C24) !important; border: 1px solid var(--tt-line3,#3A3F52); color: var(--tt-tx3,#C9D4E0) !important; font-size: 13px; }
.tt-est-chip.tt-pill-on.q-btn { background: rgba(106,163,214,.22) !important; border-color: #6AA3D6; color: #FFFFFF !important; }
.tt-est-bar { padding: 14px 16px; background: var(--tt-card,#151A23); border: 1px solid var(--tt-line,#1F2733); border-radius: 12px; }
.tt-est-bar .q-field__control, .tt-calc-det .q-field__control { background: var(--tt-bg,#0E1117) !important; border-radius: 8px !important; }
.tt-est-save.q-btn { min-height: 40px; padding: 0 14px; border-radius: 8px; background: #2F6EA8 !important; color: #FFFFFF !important; font-weight: 600; }
.tt-cs-wrap { flex: 2 1 560px; min-width: 0; }
.tt-cs { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 28px; }
@media (max-width: 760px) { .tt-cs { grid-template-columns: minmax(0, 1fr); } }
.tt-cs .r { display: grid; grid-template-columns: 78px minmax(70px, 1fr) 62px 84px; align-items: center; gap: 10px; font-size: 12px; }
.tt-cs .nm { color: var(--tt-tx3,#C9D4E0); font-weight: 600; }
.tt-cs input[type=range] { width: 100%; height: 18px; margin: 0; cursor: pointer; }
.tt-cs .nb { width: 62px; box-sizing: border-box; padding: 5px 4px; border-radius: 6px; border: 1px solid transparent; color: var(--tt-tx2,#FAFAFA);
  font: 600 13px Inter, system-ui, sans-serif; text-align: center; font-variant-numeric: tabular-nums; -moz-appearance: textfield; appearance: textfield; }
.tt-cs .nb::-webkit-inner-spin-button { -webkit-appearance: none; margin: 0; }
.tt-cs .nb:focus { outline: 2px solid #6AA3D6; outline-offset: 1px; }
.tt-cs .r.ed .nb { border-color: var(--tt-white,#FFFFFF); }
.tt-cs .wd { color: var(--tt-sub,#9FB0C3); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.tt-ck .g { display: grid; grid-template-columns: 70px repeat(3, minmax(0, 1fr)); gap: 8px; align-items: center; font-size: 13px; }
.tt-ck .h { text-align: right; font-size: 12px; color: var(--tt-sub,#9FB0C3); }
.tt-ck .n { font-weight: 700; } .tt-ck .v { text-align: right; font-variant-numeric: tabular-nums; border-radius: 6px; padding: 2px 6px; transition: background .3s; }
.tt-ck .d { text-align: right; font-size: 12px; font-weight: 700; font-variant-numeric: tabular-nums; }
.tt-ck .tsi.n, .tt-ck .c.tsi { color: var(--tt-tsi,#67C7E8); } .tt-ck .r.tsi { color: var(--tt-tsir,#A9DCEE); }
.tt-ck .wage.n, .tt-ck .c.wage { color: var(--tt-wage,#B9A7F5); } .tt-ck .r.wage { color: var(--tt-wager,#D3C9F8); }
.tt-ck .c { font-weight: 700; } .tt-ck .grey { color: var(--tt-tx3,#C9D4E0); }
.tt-ck .lit-tsi { background: rgba(103,199,232,.34); color: #FFFFFF !important; }
.tt-ck .lit-wage { background: rgba(185,167,245,.34); color: #FFFFFF !important; }
.tt-ck .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
.tt-ck .nt { margin: 8px 0 0; font-size: 12px; color: var(--tt-sub,#9FB0C3); } .tt-ck .kp { margin: 0 0 8px; font-size: 12px; color: #FBBF24; }
.tt-calc { box-sizing: border-box; background: var(--tt-card,#151A23); border: 1px solid var(--tt-line,#1F2733); border-radius: 12px; padding: 18px 20px; }
.tt-calc-head { margin-bottom: 2px; }
.tt-calc-title { font-size: 18px; font-weight: 700; color: var(--tt-tx2,#FAFAFA); }
.tt-calc-dot { color: #5B6B80; font-weight: 700; }
.tt-calc-name { font-size: 18px; font-weight: 700; color: var(--tt-white,#FFFFFF); }
.tt-calc-meta { font-size: 12px; color: var(--tt-sub,#9FB0C3); margin-left: 6px; }
.tt-calc-sub { font-size: 12px; color: var(--tt-mute,#7F8EA3); margin-bottom: 8px; }
.tt-calc-det { border: 1px solid var(--tt-line,#1F2733); border-radius: 10px; background: var(--tt-inner,#121721); margin-bottom: 14px; }
.tt-calc-det .q-item { min-height: 40px; color: var(--tt-tx3,#C9D4E0); font-weight: 600; }
.tt-calc-det .q-expansion-item__content { padding: 0 14px 14px; }
.tt-calc-main { display: flex; flex-wrap: wrap; gap: 24px; align-items: flex-start; }
.tt-calc-skills { flex: 2 1 560px; min-width: 0; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px 28px; }
@media (max-width: 760px) { .tt-calc-skills { grid-template-columns: minmax(0, 1fr); } }
.tt-calc-skills .tt-fsrow { order: -1; }
.tt-calc-skills .tt-skrow { gap: 10px !important; }
.tt-calc-skills .tt-skname { order: 1; width: 78px; color: var(--tt-tx3,#C9D4E0); font-weight: 600; font-size: 13px; }
.tt-calc-skills .tt-eskbar { order: 2; flex: 1 1 140px; min-width: 110px; max-width: 240px; }
.tt-calc-skills .tt-sknum { order: 3; width: 68px; }
.tt-calc-skills .tt-elvl { order: 4; width: 22px; }
.tt-calc-side { flex: 1 1 320px; min-width: 0; background: var(--tt-inner,#121721); border: 1px solid var(--tt-line,#1F2733); border-radius: 10px; padding: 14px; }
.tt-c-tsi { color: var(--tt-tsi,#67C7E8) !important; } .tt-c-tsi-r { color: var(--tt-tsir,#A9DCEE) !important; }
.tt-c-wage { color: var(--tt-wage,#B9A7F5) !important; } .tt-c-wage-r { color: var(--tt-wager,#D3C9F8) !important; }
.tt-chk-v, .tt-chk-d { border-radius: 6px; padding: 1px 6px; transition: background .3s; }
.tt-lit-t { background: rgba(103,199,232,.34); color: #FFFFFF !important; }
.tt-lit-w { background: rgba(185,167,245,.34); color: #FFFFFF !important; }
</style>
'''

EST_LIST_CSS = '''
<style>
.tt-el-wrap { overflow-x: auto; border: 1px solid var(--tt-line,#1F2733); border-radius: 12px; background: var(--tt-inner,#121721); }
table.tt-el { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 13px; min-width: 1180px; }
table.tt-el th { position: sticky; top: 0; z-index: 1; background: var(--tt-card,#151A23); color: var(--tt-sub,#9FB0C3); font-size: 11px; font-weight: 600;
  text-transform: uppercase; letter-spacing: .05em; padding: 10px 6px; text-align: center; white-space: nowrap; }
table.tt-el th.l { text-align: left; } table.tt-el th.r { text-align: right; }
table.tt-el th.tsi { color: var(--tt-tsi,#67C7E8); background: var(--tt-thtsi,#14222B); } table.tt-el th.wg { color: var(--tt-wage,#B9A7F5); background: var(--tt-thwage,#1B1A2B); }
table.tt-el td { border-top: 1px solid var(--tt-line,#1F2733); padding: 7px 6px; text-align: center; font-variant-numeric: tabular-nums;
  transition: background .3s; }
table.tt-el tr.sel td { background: rgba(255,255,255,.045); }
table.tt-el tr:hover td { background-color: rgba(255,255,255,.025); }
table.tt-el td.r { text-align: right; } table.tt-el td.l { text-align: left; white-space: nowrap; }
table.tt-el td.lit-t { background: rgba(103,199,232,.34) !important; } table.tt-el td.lit-w { background: rgba(185,167,245,.34) !important; }
table.tt-el td.lit-t .v, table.tt-el td.lit-w .v { color: #FFFFFF !important; }
.tt-el .nm { font-weight: 650; font-size: 14px; color: var(--tt-white,#FFFFFF); }
.tt-el .meta { display: flex; align-items: center; gap: 6px; margin-top: 3px; font-size: 11px; }
.tt-el .pos { padding: 1px 6px; border-radius: 4px; background: rgba(47,110,168,.28); color: var(--tt-chip,#9FC6EA); font-weight: 700; letter-spacing: .03em; }
.tt-el .age { color: var(--tt-tx3,#C9D4E0); } .tt-el .dys { color: var(--tt-mute,#7F8EA3); }
.tt-el .fs { display: inline-block; min-width: 30px; padding: 3px 0; border-radius: 6px; font-weight: 700; color: #FFFFFF; }
.tt-el input.cb { -moz-appearance: textfield; appearance: textfield; }
.tt-el input.cb::-webkit-inner-spin-button, .tt-el input.cb::-webkit-outer-spin-button { -webkit-appearance: none; margin: 0; }
.tt-el input.cb { width: 56px; box-sizing: border-box; padding: 5px 2px; border-radius: 6px; border: 1px solid transparent; color: var(--tt-tx2,#FAFAFA);
  font: 600 13px Inter, system-ui, sans-serif; text-align: center; font-variant-numeric: tabular-nums; }
.tt-el input.cb:focus { outline: 2px solid #6AA3D6; outline-offset: 1px; }
.tt-el input.cb.ed { border-color: var(--tt-white,#FFFFFF); }
.tt-el input.rd { width: 18px; height: 18px; accent-color: #F6C510; cursor: pointer; }
.tt-el .tv { color: var(--tt-tsi,#67C7E8); font-weight: 700; } .tt-el .treal { color: var(--tt-white,#FFFFFF); }
.tt-el .wv { color: var(--tt-wage,#B9A7F5); font-weight: 700; } .tt-el .wreal { color: var(--tt-white,#FFFFFF); }
table.tt-el th.real { color: var(--tt-white,#FFFFFF); }
.tt-el .ed-t { font-size: 11px; color: var(--tt-tsir,#A9DCEE); font-weight: 600; white-space: nowrap; }
.tt-el .ed-w { font-size: 11px; color: var(--tt-wager,#D3C9F8); font-weight: 600; white-space: nowrap; }
.tt-el .ok { color: #34D399; font-weight: 700; } .tt-el .lo { color: #F87171; font-weight: 700; }
.tt-el .hi { color: #F0A35E; font-weight: 700; } .tt-el .old { color: var(--tt-sub,#9FB0C3); font-weight: 700; }
.tt-el button.un { min-height: 30px; padding: 0 10px; border-radius: 8px; border: 1px solid var(--tt-line3,#3A3F52); background: transparent;
  color: var(--tt-tx,#E6EDF5); cursor: pointer; font: 500 12px Inter, sans-serif; }
.tt-el-legend { display: flex; flex-wrap: wrap; gap: 8px 20px; align-items: center; font-size: 12px; color: var(--tt-sub,#9FB0C3); }
.tt-el-legend .sw { display: inline-block; width: 22px; height: 14px; border-radius: 3px; vertical-align: -2px; margin-right: 6px; }
.tt-search .q-field__control { border-radius: 10px !important; background: var(--tt-bg,#0E1117) !important; }
.tt-pager .q-btn { min-width: 52px; }
body .q-btn.tt-pgarrow { width: 40px; height: 38px; min-height: 38px; border-radius: 8px; background: var(--tt-card,#151A23) !important;
  box-shadow: inset 0 0 0 1px var(--tt-line3,#3A3F52) !important; color: var(--tt-tx,#E6EDF5) !important; }
body .q-btn.tt-pgarrow:hover { box-shadow: inset 0 0 0 1px #6AA3D6 !important; }
body .q-btn.tt-pgarrow .q-icon { font-size: 24px; }
.tt-pager .tt-on { background: #F6C510 !important; color: var(--tt-bg,#0E1117) !important; }
</style>
'''


def est_skill_fill(v):
    """Skill box colour: blue, darker for a higher level (the NT-sheet look)."""
    try:
        v = float(v or 0)
    except (TypeError, ValueError):
        v = 0.0
    a = max(0.06, min(0.85, v / 20 * 0.85))
    return f'rgba(106,163,214,{a:.2f})'


def est_calc_skills_html(rows):
    """The calculator's rows, as in the demo: name · short slider · box · level word. rows: dicts with key, label, v,
    vmax, edited, fs (form / stamina: coloured by level; skills: green slider, blue box). Dragging moves the box at once;
    letting go (or typing) sends tt_calc_set."""
    import html as _h
    out = []
    for r in rows:
        v = max(0.0, float(r['v'] or 0.0))
        accent = form_stamina_color(v) if r['fs'] else '#24782E'
        fill = form_stamina_color(v) if r['fs'] else est_skill_fill(v)
        lo = 1 if r['fs'] else 0
        ev = "emitEvent('tt_calc_set', {key: '%s', value: this.value})" % r['key']
        word = _h.escape(tr(skill_level_label(v)))
        out.append(
            f'<div class="r{" ed" if r["edited"] else ""}"><span class="nm">{_h.escape(r["label"])}</span>'
            f'<input type="range" min="{lo}" max="{r["vmax"]:g}" step="0.01" value="{v:.2f}" style="accent-color:{accent}" '
            f'aria-label="{_h.escape(r["label"])}" '
            f'oninput="var b=this.parentNode.querySelector(\'.nb\'); b.value=(+this.value).toFixed(2);" onchange="{ev}">'
            f'<input class="nb" type="number" step="0.01" min="{lo}" max="{r["vmax"]:g}" value="{v:.2f}" '
            f'style="background:{fill}" aria-label="{_h.escape(r["label"])} ({_h.escape(tr("value"))})" onchange="{ev}">'
            f'<span class="wd">{word}</span></div>')
    return '<div class="tt-cs">' + ''.join(out) + '</div>'


def est_calc_check_html(rows, chips='', notes=(), keeper=False):
    """The calculator's panel, as in the demo: real vs calculated (TSI cyan, wage violet; lit when a change moved it),
    the difference, the check chips and the notes."""
    import html as _h
    head = (f'<span></span><span class="h">{_h.escape(tr("Real"))}</span><span class="h">{_h.escape(tr("Calculated"))}</span>'
            f'<span class="h">{_h.escape(tr("Difference"))}</span>')
    body = ''
    for name, kind, real, calc, diff, color, lit in rows:
        k = f' {kind}' if kind else ' grey'
        body += (f'<span class="n{k}">{_h.escape(name)}</span><span class="v r{k}">{_h.escape(real)}</span>'
                 f'<span class="v c{k}{(" lit-" + kind) if lit else ""}">{_h.escape(calc)}</span>'
                 f'<span class="d" style="color:{_h.escape(color or "var(--tt-tx3,#C9D4E0)")}">{_h.escape(diff)}</span>')
    kp = (f'<p class="kp">{_h.escape(tr("Keeper TSI depends only on GK + form."))}</p>' if keeper else '')
    nts = ''.join(f'<p class="nt">{_h.escape(n)}</p>' for n in notes if n and n.strip(' ·'))
    return f'<div class="tt-ck">{kp}<div class="chips">{chips}</div><div class="g">{head}{body}</div>{nts}</div>'


def est_calc(p):
    """Calculated (TSI, wage) for a player dict with Leeftijd, dag(en), Specialiteit, Vorm, Conditie, the skills
    and Foreign (abroad: wage + 20 %), as the calculator does."""
    c = calculate_exact(safe_int(p.get('Leeftijd', 20)), safe_int(p.get('dag(en)', 0)), clean_spec(p.get('Specialiteit', 'None')),
                        safe_float(p.get('Vorm', 6.0)), safe_float(p.get('Conditie', 6.0)),
                        *[safe_float(p.get(k, 1.0)) for k in EST_LIST_KEYS])
    wage = c[3] * (1.20 if safe_int(p.get('Foreign', 0)) else 1.0)
    return c[1], wage


EST_DET_CSS = """<style>
.tt-det { display: grid; grid-template-columns: 360px minmax(0, 1fr); gap: 20px; }
@media (max-width: 1100px) { .tt-det { grid-template-columns: minmax(0, 1fr); } }
.tt-det .card { padding: 18px; background: var(--tt-card,#151A23); border: 1px solid var(--tt-line,#1F2733); border-radius: 12px; display: flex; flex-direction: column; gap: 10px; }
.tt-det h2 { margin: 0 0 4px; font-size: 15px; line-height: 1.3; letter-spacing: 0; font-weight: 700; color: var(--tt-tx2,#FAFAFA); }
.tt-det .chip { padding: 2px 8px; border-radius: 4px; background: var(--tt-track,#1C2230); color: var(--tt-tx3,#C9D4E0); font-size: 12px; }
.tt-det .chip.pos { background: rgba(47,110,168,.28); color: var(--tt-chip,#9FC6EA); font-weight: 700; }
.tt-det .kv { display: grid; grid-template-columns: 1fr 1fr; gap: 8px 14px; font-size: 13px; }
.tt-det .kv .k { color: var(--tt-sub,#9FB0C3); } .tt-det .kv .v { text-align: right; color: var(--tt-tx,#E6EDF5); }
.tt-det .lnk { height: 34px; display: inline-flex; align-items: center; padding: 0 12px; border-radius: 8px; border: 1px solid var(--tt-line3,#3A3F52);
  color: var(--tt-tx,#E6EDF5); font-size: 13px; font-weight: 600; text-decoration: none; }
.tt-det .lnk:hover { border-color: #6AA3D6; }
.tt-det .tiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
@media (max-width: 900px) { .tt-det .tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.tt-det .tile { padding: 12px 14px; background: var(--tt-card,#151A23); border: 1px solid var(--tt-line,#1F2733); border-radius: 12px; display: flex; flex-direction: column; gap: 4px; }
.tt-det .tl { font-size: 11px; font-weight: 600; color: var(--tt-sub,#9FB0C3); text-transform: uppercase; letter-spacing: .05em; }
.tt-det .tv { font-size: 22px; font-weight: 700; font-variant-numeric: tabular-nums; }
.tt-det .ts { font-size: 12px; color: var(--tt-sub,#9FB0C3); }
.tt-det .two { display: grid; grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr); gap: 14px; margin-top: 14px; }
@media (max-width: 900px) { .tt-det .two { grid-template-columns: minmax(0, 1fr); } }
.tt-det .bar { display: grid; grid-template-columns: 90px minmax(0, 1fr) 54px; align-items: center; gap: 10px; font-size: 13px; }
.tt-det .bar .n { color: var(--tt-tx3,#C9D4E0); font-weight: 600; }
.tt-det .bar .t { position: relative; height: 18px; border-radius: 5px; background: var(--tt-track,#1C2230); overflow: hidden; }
.tt-det .bar .f { position: absolute; left: 0; top: 0; bottom: 0; }
.tt-det .bar .w { position: absolute; left: 8px; line-height: 18px; font-size: 11px; color: #FFFFFF; }
.tt-det .bar .x { text-align: right; font-weight: 700; color: var(--tt-tx2,#FAFAFA); font-variant-numeric: tabular-nums; }
.tt-det .row { display: flex; justify-content: space-between; gap: 10px; font-size: 13px; }
</style>"""


def est_history_lines(hist, now):
    """Up to 4 short lines, newest first: what changed between his imports (TSI and skills)."""
    if hist is None or getattr(hist, 'empty', True):
        return []
    recs = hist.to_dict('records') + [dict(now)]
    keys = [('TSI', 'TSI'), ('Vorm', 'Form'), ('Conditie', 'Stamina'), ('GK', 'Keeper'), ('DE', 'Defending'), ('PM', 'Playmaking'),
            ('WI', 'Winger'), ('Pas', 'Passing'), ('SC', 'Scoring'), ('SH', 'Set pieces')]
    out = []
    for a, b in zip(recs[:-1], recs[1:]):
        when = f"{safe_int(b.get('Leeftijd', 0))} {tr('y')} {safe_int(b.get('dag(en)', 0))} {tr('d')}"
        for k, lab in keys:
            va, vb = safe_float(a.get(k, 0)), safe_float(b.get(k, 0))
            if va and vb and abs(va - vb) > 1e-6:
                fmt = (lambda v: f'{v:,.0f}') if k == 'TSI' else (lambda v: f'{v:g}')
                out.append((when, f'{tr(lab)} {fmt(va)} → {fmt(vb)}'))
    return out[::-1][:4]


def est_details_html(p, calc, best, hist):
    """The Player details tab as one block of HTML (static: the calculator below does the changing)."""
    import html as _h
    esc = lambda x: _h.escape(str(x))
    name = str(p.get('Speler') or '')
    pos = str(p.get('Positie') or '')
    try:
        from ht_engine import ORDER_LABELS as _OL, normalize_position as _np
        pos_l = _OL.get(_np(pos), '')
    except Exception:
        pos_l = ''
    nat = str(p.get('Nationality') or '')
    age, days = safe_int(p.get('Leeftijd', 0)), safe_int(p.get('dag(en)', 0))
    spec = clean_spec(p.get('Specialiteit', 'None'))
    spec_html = (f'<span class="tt-spec tt-spec-{spec}" title="{esc(tr(spec))}"></span>'
                 if SI is not None and SI.has_icon(spec) else '')
    pid = safe_int(p.get('PlayerID', 0))
    xp, lead, inj = safe_float(p.get('Ervaring', 0)), safe_float(p.get('Leiderschap', 0)), safe_float(p.get('Injuries', 0))
    chips = [f'<span class="chip pos">{esc(pos)}{(" · " + esc(tr(pos_l))) if pos_l else ""}</span>']
    if nat:
        chips.append(f'<span class="chip">{get_flag(nat)} {esc(nat)}</span>')
    chips.append(f'<span class="chip">{age} {tr("y")} {days} {tr("d")}</span>')
    if is_player_u21(age, days):
        chips.append('<span class="chip">U21</span>')
    kv = [(tr('Player ID'), (f'<a href="https://www.hattrick.org/Club/Players/Player.aspx?playerId={pid}" target="_blank" '
                             f'rel="noopener" style="color:#6AA3D6">{pid} ↗</a>') if pid else '–'),
          (tr('Experience'), esc(tr(skill_level_label(xp)))),
          (tr('Leadership'), esc(tr(skill_level_label(lead)))),
          (tr('Injury'), (f'<span style="color:#F87171">{inj:g} {tr("weeks")}</span>' if inj > 0
                          else f'<span style="color:#34D399">{tr("healthy")}</span>')),
          (tr('Abroad'), tr('yes') if safe_int(p.get('Foreign', 0)) else tr('no'))]
    links = ''
    if pid:
        links = (f'<div style="display:flex;gap:8px;margin-top:4px">'
                 f'<a class="lnk" href="https://www.hattrick.org/Club/Players/Player.aspx?playerId={pid}" target="_blank" rel="noopener">Hattrick ↗</a>'
                 f'<a class="lnk" href="https://hattrickportal.online/Tracker/Player.aspx?playerID={pid}" target="_blank" rel="noopener">HTP ↗</a></div>')
    left = (f'<div class="card"><div style="display:flex;align-items:center;gap:8px"><span style="font-size:22px;font-weight:700;color:var(--tt-white,#FFFFFF)">'
            f'{esc(name)}</span>{spec_html}</div><div style="display:flex;flex-wrap:wrap;gap:6px">{"".join(chips)}</div>'
            f'<div class="kv">' + ''.join(f'<span class="k">{esc(k)}</span><span class="v">{v}</span>' for k, v in kv) + '</div>'
            f'{links}</div>')
    tsi, wage = safe_int(p.get('TSI', 0)), safe_int(p.get('Loon', 0))
    ct, cw = (calc or {}).get('ctsi'), (calc or {}).get('cwage')

    def sub(real, c, euro=''):
        if not c:
            return '', 'var(--tt-sub,#9FB0C3)'
        d = round(c - real)
        if d == 0:
            return f'{tr("calculated")} {euro}{round(c):,} ✓', '#34D399'
        return f'{tr("calculated")} {euro}{round(c):,} ({"+" if d > 0 else "−"}{euro}{abs(d):,})', 'var(--tt-sub,#9FB0C3)'
    st, sc_ = sub(tsi, ct)
    sw, scw = sub(wage, cw, '€')
    htms, htms28 = safe_int(p.get('HTMS', 0)), safe_int(p.get('HTMS28', 0))
    fo, sta = safe_float(p.get('Vorm', 0)), safe_float(p.get('Conditie', 0))
    tiles = [('TSI', f'{tsi:,}', 'var(--tt-tsi,#67C7E8)', st, sc_), (tr('Wage'), f'€{wage:,}', 'var(--tt-wage,#B9A7F5)', sw, scw),
             ('HTMS', f'{htms:,}' if htms else '–', 'var(--tt-tx2,#FAFAFA)', (f'{tr("potential")} {htms28:,}' if htms28 else ''), 'var(--tt-sub,#9FB0C3)'),
             (tr('Form') + ' · ' + tr('Stamina'), f'{fo:.1f} · {sta:.1f}', 'var(--tt-tx2,#FAFAFA)',
              f'{tr(skill_level_label(fo))} · {tr(skill_level_label(sta))}', 'var(--tt-sub,#9FB0C3)')]
    tiles_html = '<div class="tiles">' + ''.join(
        f'<div class="tile"><span class="tl">{esc(l)}</span><span class="tv" style="color:{c}">{esc(v)}</span>'
        f'<span class="ts" style="color:{scl}">{esc(s_)}</span></div>' for l, v, c, s_, scl in tiles) + '</div>'
    bars = ''
    for k, lab in (('GK', 'Keeper'), ('DE', 'Defending'), ('PM', 'Playmaking'), ('WI', 'Winger'), ('Pas', 'Passing'),
                   ('SC', 'Scoring'), ('SH', 'Set pieces')):
        v = safe_float(p.get(k, 0))
        bars += (f'<div class="bar"><span class="n">{esc(tr(lab))}</span><span class="t"><span class="f" style="width:'
                 f'{min(v, 20) / 20 * 100:.0f}%;background:{est_skill_fill(v)}"></span><span class="w">{esc(tr(skill_level_label(v)))}'
                 f'</span></span><span class="x">{v:.2f}</span></div>')
    best_html = ''.join(f'<div class="row"><span style="color:var(--tt-tx,#E6EDF5)">{esc(tr(b))}</span>'
                        f'<span style="color:var(--tt-sub,#9FB0C3);font-variant-numeric:tabular-nums">{v:.2f}</span></div>' for b, v in best) \
        or f'<span class="ts">–</span>'
    hist_html = ''.join(f'<div class="row"><span style="color:var(--tt-sub,#9FB0C3)">{esc(d)}</span><span style="color:var(--tt-tx,#E6EDF5)">{esc(t)}</span></div>'
                        for d, t in hist) or f'<span class="ts">{esc(tr("No earlier imports yet."))}</span>'
    right = (f'<div>{tiles_html}<div class="two"><div class="card"><h2>{esc(tr("Skills"))}</h2>{bars}</div>'
             f'<div style="display:flex;flex-direction:column;gap:14px"><div class="card"><h2>{esc(tr("Best positions"))}</h2>{best_html}</div>'
             f'<div class="card"><h2>{esc(tr("History"))}</h2>{hist_html}</div></div></div></div>')
    return EST_DET_CSS + f'<div class="tt-det">{left}{right}</div>'


def est_list_rows(df, names, picked=None, live=None, base=None):
    """The rows of the player list, in the order of `names`. For the picked player `live` holds the calculator's
    current values and `base` the values he had when he was opened (for the light-up)."""
    if df is None or df.empty:
        return []
    by = {str(r['Speler']): r for r in df.to_dict('records')}
    out = []
    for n in names:
        r = by.get(str(n))
        if r is None:
            continue
        p = dict(r)
        sel = (picked is not None and str(n) == str(picked))
        if sel and live:
            p.update(live)
        t, w = est_calc(p)
        row = {'name': str(n), 'pos': str(p.get('Positie') or ''), 'age': safe_int(p.get('Leeftijd', 0)),
               'days': safe_int(p.get('dag(en)', 0)), 'spec': clean_spec(p.get('Specialiteit', 'None')),
               'form': safe_float(p.get('Vorm', 0)), 'stam': safe_float(p.get('Conditie', 0)),
               'sk': {k: round(safe_float(p.get(k, 0)), 2) for k in EST_LIST_KEYS},
               'tsi': safe_int(p.get('TSI', 0)), 'wage': safe_int(p.get('Loon', 0)), 'ctsi': t, 'cwage': w,
               'sel': sel, 'edited': [], 'dt': 0.0, 'dw': 0.0}
        if sel and base:
            b = dict(r)
            b.update(base)
            bt, bw = est_calc(b)
            row['dt'], row['dw'] = t - bt, w - bw
            row['edited'] = [k for k in EST_LIST_KEYS + ['Vorm', 'Conditie']
                             if abs(safe_float(p.get(k, 0)) - safe_float(b.get(k, 0))) > 1e-9]
        out.append(row)
    return out


def est_list_html(rows):
    """The player list as one HTML table. The boxes, round buttons and Undo send their change back with emitEvent
    (tt_est_edit / tt_est_pick / tt_est_undo)."""
    import html as _h

    def js(s):
        return _h.escape(_json.dumps(s), quote=True)

    def num(v):
        return f'{round(v):,}'

    def signed(v, euro=False):
        r = round(v)
        if r == 0:
            return ('€' if euro else '') + '0'
        return ('+' if r > 0 else '−') + ('€' if euro else '') + f'{abs(r):,}'

    head = ('<tr><th class="l">' + _h.escape(tr('Calc')) + '</th><th class="l">' + _h.escape(tr('Player')) + '</th>'
            f'<th>{_h.escape(tr("Form"))}</th><th>{_h.escape(tr("Sta"))}</th>'
            + ''.join(f'<th>{EST_LIST_SHORT[k]}</th>' for k in EST_LIST_KEYS)
            + f'<th class="r tsi real">{_h.escape(tr("TSI real"))}</th><th class="r tsi">{_h.escape(tr("TSI calc"))}</th>'
              f'<th class="r tsi">Δ TSI</th><th class="r wg real">{_h.escape(tr("Wage real"))}</th>'
              f'<th class="r wg">{_h.escape(tr("Wage calc"))}</th><th class="r wg">{_h.escape(tr("Δ wage"))}</th><th></th></tr>')
    body = []
    for r in rows:
        n = r['name']
        spec = (f'<span class="tt-spec tt-spec-{r["spec"]}" title="{_h.escape(tr(r["spec"]))}"></span>'
                if SI is not None and SI.has_icon(r['spec']) else '')
        cells = ''
        for k in EST_LIST_KEYS:
            v = r['sk'][k]
            ed = ' ed' if k in r['edited'] else ''
            cells += (f'<td><input class="cb{ed}" type="number" step="0.01" min="0" max="25" value="{v:g}" '
                      f'style="background:{est_skill_fill(v)}" title="{_h.escape(skill_level_label(v))}" '
                      f'aria-label="{_h.escape(k + " " + n)}" '
                      f'onchange="emitEvent(\'tt_est_edit\', {{name: {js(n)}, key: \'{k}\', value: this.value}})"></td>')
        dT = r['ctsi'] - r['tsi'] if r['tsi'] else None
        dW = r['cwage'] - r['wage'] if r['wage'] else None
        if dT is None:
            t_cls, t_txt = 'old', '–'
        elif abs(dT) < 1:
            t_cls, t_txt = 'ok', '✓ ' + tr('exact')
        else:
            t_cls, t_txt = ('lo' if dT < 0 else 'hi'), signed(dT)
        if dW is None:
            w_cls, w_txt = 'old', '–'
        else:
            w_txt = signed(dW, True)
            w_cls = ('old' if r['days'] > 0 and dW > 0 else 'ok' if abs(dW) <= max(r['wage'] * 0.01, 1) else
                     ('lo' if dW < 0 else 'hi'))
        lit_t = ' lit-t' if r['sel'] and abs(r['dt']) >= 1 else ''
        lit_w = ' lit-w' if r['sel'] and abs(r['dw']) >= 1 else ''
        ed_t = (f'<div class="ed-t">{signed(r["dt"])} {_h.escape(tr("by your change"))}</div>' if lit_t else '')
        ed_w = (f'<div class="ed-w">{signed(r["dw"], True)} {_h.escape(tr("by your change"))}</div>' if lit_w else '')
        undo = (f'<button class="un" onclick="emitEvent(\'tt_est_undo\', {{name: {js(n)}}})">↺ {_h.escape(tr("Undo"))}</button>'
                if r['edited'] else '')
        body.append(
            f'<tr class="{"sel" if r["sel"] else ""}">'
            f'<td><input class="rd" type="radio" name="tt-est-pick"{" checked" if r["sel"] else ""} '
            f'aria-label="{_h.escape(tr("Calculator") + ": " + n)}" '
            f'onchange="emitEvent(\'tt_est_pick\', {{name: {js(n)}}})"></td>'
            f'<td class="l"><div style="display:flex;align-items:center;gap:6px"><span class="nm">{_h.escape(n)}</span>{spec}</div>'
            f'<div class="meta"><span class="pos">{_h.escape(r["pos"] or "–")}</span>'
            f'<span class="age">{r["age"]} {_h.escape(tr("y"))}</span><span class="dys">{r["days"]} {_h.escape(tr("d"))}</span></div></td>'
            f'<td><span class="fs" style="background:{form_stamina_color(r["form"])}">{r["form"]:.1f}</span></td>'
            f'<td><span class="fs" style="background:{form_stamina_color(r["stam"])}">{r["stam"]:.1f}</span></td>'
            + cells +
            f'<td class="r treal">{num(r["tsi"]) if r["tsi"] else "–"}</td>'
            f'<td class="r{lit_t}"><div class="v tv">{num(r["ctsi"])}</div>{ed_t}</td>'
            f'<td class="r{lit_t}"><span class="v {t_cls}">{t_txt}</span></td>'
            f'<td class="r wreal">{("€" + num(r["wage"])) if r["wage"] else "–"}</td>'
            f'<td class="r{lit_w}"><div class="v wv">€{num(r["cwage"])}</div>{ed_w}</td>'
            f'<td class="r{lit_w}"><span class="v {w_cls}">{w_txt}</span></td>'
            f'<td class="r">{undo}</td></tr>')
    if not body:
        body.append(f'<tr><td colspan="18" style="padding:18px;color:var(--tt-sub,#9FB0C3)">{_h.escape(tr("No players match."))}</td></tr>')
    return f'<div class="tt-el-wrap"><table class="tt-el"><thead>{head}</thead><tbody>{"".join(body)}</tbody></table></div>'

@ui.page('/')
def estimator_page():
    apply_theme()
    user = require_login()
    if not user:
        return

    df_raw = load_user_db(user)
    render_sidebar(user, '/')

    with ui.column().classes('w-full mx-auto p-4').style('max-width: 1400px;'):   # (wider: the player list)
        ui.add_head_html(EST_CALC_CSS)
        hero = page_title('/')          # 3.0 header: TOOLTRICK, Subskill Estimator, one line; the buttons go on the right

        all_player_names = df_raw['Speler'].dropna().tolist() if not df_raw.empty else []

        # Build display labels: "Rene Schigt (NFW, 21)"
        def player_label(name):
            if df_raw.empty: return name
            rows = df_raw[df_raw['Speler'] == name]
            if rows.empty: return name
            pos = str(rows.iloc[0].get('Positie','') or '')
            age = str(int(rows.iloc[0].get('Leeftijd',0)) if rows.iloc[0].get('Leeftijd') else '')
            return f"{name} ({pos}, {age})" if pos else name

        def names_to_labels(names):
            return {player_label(n): n for n in names}

        def label_to_name(label):
            if not label: return label
            return all_labels.get(label, label.split(' (')[0] if ' (' in label else label)

        all_labels = names_to_labels(all_player_names)
        all_label_list = list(all_labels.keys())

        try:
            watchlists = get_watchlists(user)
        except Exception:
            watchlists = {}
        countries = sorted(set(normalize_nationality(c) for c in df_raw['Nationality'].dropna().unique())) if not df_raw.empty and 'Nationality' in df_raw.columns else []

        filter_opts = ['🌍 All Players'] + [f'{get_flag(c)} {c}' for c in countries] + [f'📋 {n}' for n in watchlists if n != '__EMPTY__']

        def _base_filtered_names():
            try:
                val = (filter_select.value or '🌍 All Players')
            except Exception:
                return all_player_names
            if val == '🌍 All Players' or df_raw.empty:
                return all_player_names
            if not val.startswith('🌍') and not val.startswith('📋'):
                country = val.split(' ', 1)[1] if ' ' in val else val
                return df_raw[df_raw['Nationality'].apply(normalize_nationality) == country]['Speler'].dropna().tolist()
            if val.startswith('📋 '):
                list_name = val[len('📋 '):]
                members = [p for p in watchlists.get(list_name, []) if p != '__EMPTY__']
                return [p for p in all_player_names if p in members]
            return all_player_names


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

        picker_state = {'is_new': True, 'selected': None}

        # Order: player -> filter (New player is the ➕ pill in the header; the second button here was removed).
        with ui.row().classes('hidden') as _old_bar:      # (3.0: the player is picked in the list, the filter is in its toolbar)
            player_select = ui.select(all_label_list, label='Search Existing Player', with_input=True).classes('flex-1 min-w-[220px]')
            if SI is not None and not df_raw.empty and 'Specialiteit' in df_raw.columns:
                _sp = dict(zip(df_raw['Speler'], df_raw['Specialiteit']))
                SI.player_select(player_select, {lab: _sp.get(n) for lab, n in all_labels.items()}, selected=False)
            filter_select = ui.select(filter_opts, value='🌍 All Players', label=tr('Country / Watchlist')) \
                .props('outlined dense').classes('w-60').style('flex-shrink:0;').mark('est-filter')
        abroad_cb = ui.checkbox('Abroad only (filter)').classes('hidden')

        # Quick switches in the page header: edit the chosen player, start a new one, abroad only
        with hero:
            pill_abroad = ui.button('✈️ ' + tr('Abroad only'), color=None,
                                    on_click=lambda: abroad_cb.set_value(not abroad_cb.value)).props('flat no-caps').classes('tt-est-chip')
            pill_new = ui.button('＋ ' + tr('New player'), color=None).props('unelevated no-caps').classes('tt-est-new').mark('est-new')   # -> the pop-up

        def paint_pills():
            for btn, on in ((pill_abroad, bool(abroad_cb.value)),):
                (btn.classes(add='tt-pill-on') if on else btn.classes(remove='tt-pill-on'))

        def on_filter_change(e):
            filtered = get_filtered_names()
            filtered_labels = list(names_to_labels(filtered).keys())
            player_select.options = filtered_labels
            player_select.value = None
            # the calculator takes the first player of the new filter (none: the empty calculator)
            picker_state['is_new'] = not filtered
            picker_state['selected'] = filtered[0] if filtered else None
            player_select.update()
            list_state['page'] = 1
            render_content.refresh()

        filter_select.on_value_change(on_filter_change)
        abroad_cb.on_value_change(on_filter_change)
        abroad_cb.on_value_change(lambda _: paint_pills())

        # ── 📋 The player list (every player of the filter, like the NT sheet) ──
        ui.add_head_html(EST_LIST_CSS)
        _rows0 = get_user_pref(user, 'estimator_rows', 25)
        list_state = {'page': 1, 'size': _rows0 if _rows0 in EST_PAGE_SIZES else 25, 'q': ''}
        calc_api = {}          # filled by the calculator below: name, base, values(), set(key, value), undo()
        _list_hook = {'on': False}   # off while the calculator is being built
        est_parts = {}

        def show_est_tab(key):
            for k, col in est_parts.items():
                col.set_visibility(k == key)
            if key == 'details':
                draw_details()
        tt3_tabs([('list', '👥 ' + tr('Players') + f' · {len(all_player_names)}', 'tab-est-list'),
                  ('details', '🧑 ' + tr('Player details'), 'tab-est-details')], show_est_tab, aria='Estimator')
        with ui.column().classes('w-full gap-4 mb-6') as _det_col:
            details_box = ui.column().classes('w-full gap-4').mark('est-details-tab')
        est_parts['details'] = _det_col
        _det_col.set_visibility(False)
        with ui.column().classes('w-full gap-4 mb-6 tt-est-list') as _list_col:
            with ui.row().classes('w-full items-end gap-x-5 gap-y-3 tt-est-bar') as _toolbar:
                search = ui.input(placeholder=tr('Name, position or specialty'), label=tr('Search')) \
                    .props('outlined dense clearable').classes('tt-search').style('flex: 1 1 240px; max-width: 380px;') \
                    .mark('est-search')
                with search.add_slot('prepend'):
                    ui.icon('search').style('color:var(--tt-sub,#9FB0C3);')
                with ui.column().classes('gap-1'):
                    ui.label(tr('Rows per page')).classes('text-xs').style('color:var(--tt-sub,#9FB0C3);')
                    with ui.row().classes('gap-0 tt-pager').style('border:1px solid var(--tt-line3,#3A3F52); border-radius:8px; overflow:hidden;'):
                        size_btns = {}
                        for _z in EST_PAGE_SIZES:
                            size_btns[_z] = ui.button(tr('All') if _z == 0 else str(_z), color=None,
                                                      on_click=lambda z=_z: set_size(z)) \
                                .props('flat dense no-caps').style('border-radius:0; color:var(--tt-tx,#E6EDF5);').mark(f'est-size-{_z or "all"}')
                with ui.row().classes('items-center gap-2 ml-auto'):
                    ui.button(icon='chevron_left', color=None, on_click=lambda: go_page(-1)).props('flat dense').classes('tt-pgarrow') \
                        .mark('est-prev').props('aria-label="Previous page"')
                    pager_lbl = ui.label('').classes('text-sm').style('color:var(--tt-tx,#E6EDF5); font-variant-numeric: tabular-nums;') \
                        .mark('est-pager')
                    ui.button(icon='chevron_right', color=None, on_click=lambda: go_page(1)).props('flat dense').classes('tt-pgarrow') \
                        .mark('est-next').props('aria-label="Next page"')
            ui.html('<div class="tt-el-legend">'
                    f'<span><span class="sw" style="background:rgba(106,163,214,.12)"></span>'
                    f'<span class="sw" style="background:rgba(106,163,214,.45)"></span>'
                    f'<span class="sw" style="background:rgba(106,163,214,.8)"></span>{tr("skill level, low to high")}</span>'
                    f'<span><span class="sw" style="border:2px solid #FFFFFF;box-sizing:border-box"></span>{tr("changed by you")}</span>'
                    f'<span><span class="sw" style="background:rgba(103,199,232,.34)"></span>'
                    f'<span class="sw" style="background:rgba(185,167,245,.34)"></span>'
                    f'{tr("lights up when your change moves the TSI / wage")}</span>'
                    f'<span><b style="color:#34D399">✓</b> {tr("exact")} · <b style="color:#F87171">−</b> {tr("calculated below real")} · '
                    f'<b style="color:#F0A35E">+</b> {tr("above real")}</span></div>').classes('w-full mt-2')
            list_html = ui.html('', sanitize=False).classes('w-full mt-2').mark('est-list')
            filter_select.move(_toolbar, target_index=0)
            ui.label(tr('Pick a player with the round button: the calculator below works on him. A change in his row is '
                        'a change in the calculator, and saves itself.')).classes('text-xs mt-1').style('color:var(--tt-mute,#7F8EA3);')
        est_parts['list'] = _list_col

        def _list_names():
            names = get_filtered_names()
            q = (list_state['q'] or '').strip().lower()
            if not q:
                return names
            fresh = load_user_db(user)
            meta = {}
            if not fresh.empty:
                for r in fresh[['Speler', 'Positie', 'Specialiteit']].astype(str).itertuples(index=False):
                    meta[r[0]] = f'{r[0]} {r[1]} {r[2]}'.lower()
            return [n for n in names if q in meta.get(str(n), str(n).lower())]

        def render_list():
            names = _list_names()
            size = list_state['size'] or max(1, len(names))
            pages = max(1, -(-len(names) // size))
            list_state['page'] = max(1, min(list_state['page'], pages))
            pg = list_state['page']
            part = names[(pg - 1) * size: pg * size]
            picked = None if picker_state['is_new'] else picker_state['selected']
            live = base = None
            if picked and calc_api.get('name') == picked:
                try:
                    live, base = calc_api['values'](), calc_api['base']
                except Exception:
                    live = base = None
            list_html.set_content(est_list_html(est_list_rows(load_user_db(user), part, picked, live, base)))
            first = (pg - 1) * size + 1 if names else 0
            pager_lbl.set_text(tr('Page {} of {} · {}–{} of {} players').format(pg, pages, first, min(pg * size, len(names)), len(names)))
            for z, b in size_btns.items():
                b.classes(add='tt-on') if z == list_state['size'] else b.classes(remove='tt-on')

        def set_size(z):
            list_state['size'], list_state['page'] = z, 1
            set_user_pref(user, 'estimator_rows', z)
            render_list()

        def go_page(step):
            list_state['page'] += step
            render_list()

        det_state = {'edit': False}

        def draw_details():
            """The Player details tab: the picked player at a glance (profile, TSI / wage, skills, best positions, history)."""
            if not _det_col.visible:
                return
            details_box.clear()
            names = _list_names()
            picked = None if picker_state['is_new'] else picker_state['selected']
            with details_box:
                if not names or not picked:
                    ui.label(tr('Pick a player in the list first.')).classes('text-sm text-gray-400')
                    return
                df = load_user_db(user)
                if df.empty or picked not in set(df['Speler']):
                    return
                idx = names.index(picked) if picked in names else 0
                with ui.row().classes('items-center gap-2 no-wrap'):
                    ui.button(icon='chevron_left', color=None, on_click=lambda: step_player(-1)) \
                        .props('flat dense aria-label="Previous player"').classes('tt-pgarrow').mark('est-det-prev')
                    ui.select(names, value=picked if picked in names else None, with_input=True,
                              on_change=lambda e: pick_player(e.value) if e.value and e.value != picker_state['selected'] else None) \
                        .props('outlined dense').classes('w-80').mark('est-det-pick')
                    ui.button(icon='chevron_right', color=None, on_click=lambda: step_player(1)) \
                        .props('flat dense aria-label="Next player"').classes('tt-pgarrow').mark('est-det-next')
                    where = filter_select.value or '🌍 All Players'
                    ui.label(tr('{} of {} in {}').format(idx + 1, len(names), where)).classes('text-xs').style('color:var(--tt-mute,#7F8EA3);')
                    fields = calc_api.get('fields') if calc_api.get('name') == picked else None
                    if fields:
                        def _toggle_edit():
                            det_state['edit'] = not det_state['edit']
                            if det_state['edit']:
                                draw_details()
                            else:   # the autosave stores the changes about a second later; then show them
                                ui.timer(1.4, draw_details, once=True)
                        ui.button(('✓ ' + tr('Done')) if det_state['edit'] else ('✏️ ' + tr('Edit details')), on_click=_toggle_edit,
                                  color=None).props('flat no-caps').classes('tt-ghost ml-auto').mark('est-det-edit')
                if det_state['edit'] and fields:
                    with ui.element('section').classes('w-full').style(
                            'padding:16px;background:var(--tt-card,#151A23);border:1px solid var(--tt-line,#1F2733);border-radius:12px;'):
                        ui.label(tr('Changes save themselves, as in the calculator.')).classes('text-xs mb-2').style('color:var(--tt-mute,#7F8EA3);')
                        with ui.grid(columns=4).classes('w-full gap-3 grid-cols-2 md:grid-cols-4').mark('est-det-form'):
                            for lab, f in fields.items():
                                setter = (lambda e, f=f: f.set_value(e.value))
                                if isinstance(f, ui.switch):
                                    ui.switch(tr(lab), value=bool(f.value), on_change=setter).props('dense').mark(f'est-det-f-{lab}')
                                elif isinstance(f, ui.select):
                                    ui.select(f.options, value=f.value, label=tr(lab), on_change=setter) \
                                        .props('outlined dense').classes('w-full').mark(f'est-det-f-{lab}')
                                elif isinstance(f, ui.number):
                                    ui.number(tr(lab), value=f.value, step=f.props.get('step', 1), on_change=setter) \
                                        .props('outlined dense').classes('w-full').mark(f'est-det-f-{lab}')
                                else:
                                    ui.input(tr(lab), value=f.value, on_change=setter) \
                                        .props('outlined dense').classes('w-full').mark(f'est-det-f-{lab}')
                p = df[df['Speler'] == picked].iloc[0].to_dict()
                calc = (est_list_rows(df, [picked], picked, calc_api['values']() if calc_api.get('name') == picked else None,
                                      None) or [None])[0]
                best = []
                try:
                    from page_roster import position_ranking
                    from ht_engine import ORDER_LABELS as _OL
                    best = [(_OL.get(o, o), sc) for o, sc in position_ranking(p)[:3]]
                except Exception:
                    best = []
                try:
                    hist = get_player_history(user, safe_int(p.get('PlayerID', 0)) or None, picked)
                except Exception:
                    hist = None
                ui.html(est_details_html(p, calc, best, est_history_lines(hist, p)), sanitize=False).classes('w-full')

        def step_player(d):
            names = _list_names()
            cur = picker_state['selected']
            if not names:
                return
            i = names.index(cur) if cur in names else -1
            pick_player(names[(i + d) % len(names)])

        def _on_search(e):
            list_state['q'], list_state['page'] = e.value or '', 1
            render_list()
        search.on_value_change(_on_search)

        def pick_player(name):
            if not name:
                return
            lab = next((lab for lab, n in all_labels.items() if n == name), name)
            if lab in (player_select.options or []):
                if player_select.value == lab:
                    render_list()
                else:
                    player_select.set_value(lab)        # -> on_player_pick -> the calculator opens him
            else:
                picker_state['is_new'], picker_state['selected'] = False, name
                render_content.refresh()

        def _on_edit(e):
            a = e.args or {}
            name, key = a.get('name'), a.get('key')
            try:
                val = round(max(0.0, min(25.0, float(a.get('value')))), 2)
            except (TypeError, ValueError):
                render_list()
                return
            if key not in EST_LIST_KEYS or not name:
                return
            if calc_api.get('name') == name:
                calc_api['set'](key, val)
            else:
                list_state['pending'] = (name, key, val)    # typed in another player's row: open him, then type it
                pick_player(name)
            render_list()

        def _on_undo(e):
            name = (e.args or {}).get('name')
            if name and calc_api.get('name') == name:
                calc_api['undo']()
            render_list()

        ui.on('tt_est_pick', lambda e: pick_player((e.args or {}).get('name')))
        ui.on('tt_est_edit', _on_edit)
        ui.on('tt_est_undo', _on_undo)
        calc_ui = {}           # the calculator's rows (sliders / boxes) -> its values

        def _on_calc_set(e):
            a = e.args or {}
            try:
                val = round(max(0.0, min(25.0, float(a.get('value')))), 2)
            except (TypeError, ValueError):
                return
            if calc_ui.get('set'):
                calc_ui['set'](a.get('key'), val)
        ui.on('tt_calc_set', _on_calc_set)

        content = ui.column().classes('w-full')
        # Remember the filter in the database (follows you to every device).
        _f0, _a0 = get_user_pref(user, 'estimator_filter', None), get_user_pref(user, 'estimator_abroad', False)
        _filter_restore = {'f': _f0 if _f0 in filter_opts else None, 'a': bool(_a0)}
        filter_select.on_value_change(lambda e: set_user_pref(user, 'estimator_filter', e.value))
        abroad_cb.on_value_change(lambda e: set_user_pref(user, 'estimator_abroad', bool(e.value)))

        save_state = {'name': None, 'dirty': False, 't': 0.0}

        @ui.refreshable
        def render_content():
            content.clear()
            _list_hook['on'] = False
            calc_api.clear()
            paint_pills()
            # Reload fresh data — picks up any applied solver changes
            fresh_df = load_user_db(user)
            if picker_state['is_new'] and not picker_state.get('selected'):
                _first = _list_names() or get_filtered_names()
                if _first and not fresh_df.empty and _first[0] in set(fresh_df['Speler']):
                    picker_state['is_new'], picker_state['selected'] = False, _first[0]
            is_new = picker_state['is_new']
            selected = picker_state['selected']
            if not is_new and (fresh_df.empty or selected not in set(fresh_df['Speler'])):
                is_new, picker_state['is_new'], picker_state['selected'] = True, True, None

            if is_new:
                p_id, p_name, p_pos, p_age, p_days, p_spec = 0, '', 'NFW', 20, 0, 'None'
                p_vorm, p_cond, p_tsi, p_wage, p_htms, p_htms28 = 6.0, 6.0, 1000, 1000, 500, 1900
                p_nat, p_lead, p_inj, p_transfer, p_nt = 'Netherlands', 5.0, 0.0, 'Not transfer-listed', 0
                p_xp = 4.0
                p_foreign = False
                skills = {'GK': 1.0, 'DE': 5.0, 'PM': 5.0, 'WI': 5.0, 'Pas': 4.0, 'SC': 5.0, 'SH': sh_fallback_for('NFW', 20, 0)}
            else:
                p = fresh_df[fresh_df['Speler'] == selected].iloc[0]
                p_id, p_name = safe_int(p.get('PlayerID', 0)), str(p.get('Speler', 'Player'))
                p_pos = str(p.get('Positie', 'NFW') or 'NFW')
                p_pos = normalize_position(p_pos)   # e.g. a stored lineup role 'CD' -> 'NCD'
                p_age, p_days = safe_int(p.get('Leeftijd', 20)), safe_int(p.get('dag(en)', 0))
                p_spec = clean_spec(p.get('Specialiteit', 'None'))
                p_vorm, p_cond = safe_float(p.get('Vorm', 6.0)), safe_float(p.get('Conditie', 6.0))
                p_tsi, p_wage = safe_int(p.get('TSI', 1000)), safe_int(p.get('Loon', 1000))
                p_htms, p_htms28 = safe_int(p.get('HTMS', 180)), safe_int(p.get('HTMS28', 180))
                p_nat = str(p.get('Nationality', 'Netherlands') or 'Netherlands')
                p_lead, p_inj = safe_float(p.get('Leiderschap', 5.0)), safe_float(p.get('Injuries', 0.0))
                p_xp = safe_float(p.get('Ervaring', 4.0))
                p_transfer = str(p.get('Transfer-listed', '') or '')
                p_nt = safe_int(p.get('National team player', 0))
                p_foreign = bool(safe_int(p.get('Foreign', 0)))
                skills = {
                    'GK': safe_float(p.get('GK', 1.0)), 'DE': safe_float(p.get('DE', 5.0)), 'PM': safe_float(p.get('PM', 5.0)),
                    'WI': safe_float(p.get('WI', 5.0)), 'Pas': safe_float(p.get('Pas', 4.0)), 'SC': safe_float(p.get('SC', 5.0)),
                    'SH': safe_float(p.get('SH', sh_fallback_for(p_pos, p_age, p_days))),
                }

            sen_bench, u21_bench = get_country_richtskills(p_nat)
            is_u21 = is_player_u21(p_age, p_days)
            pos_options = list((u21_bench if is_u21 else sen_bench).keys())

            state = dict(vorm=p_vorm, cond=p_cond, **skills)
            try:
                ui.timer(0.05, draw_details, once=True)
            except Exception:
                pass

            with content:
                # ── Player profile box (Hattline-style): data on the left, skill bars on the right ──
                SKILL_ROWS = [('GK', 'Keeper'), ('DE', 'Defending'), ('PM', 'Playmaking'), ('WI', 'Winger'),
                              ('Pas', 'Passing'), ('SC', 'Scoring'), ('SH', 'Set pieces')]

                def skill_bar_html(v, vmax=20.0, color='#24782E'):
                    v = max(0.0, min(float(v or 0.0), vmax))
                    word = skill_level_label(v)
                    return (f'<div style="position:relative;height:24px;border-radius:6px;background:var(--tt-ofield,#262730);overflow:hidden">'
                            f'<div style="position:absolute;left:0;top:0;bottom:0;width:{v / vmax * 100:.1f}%;'
                            f'background:{color};transition:width .2s"></div>'
                            f'<span style="position:absolute;left:8px;top:0;line-height:24px;font-size:12px;color:var(--tt-tx2,#FAFAFA)">{word}</span></div>')

                # ── 🧮 The calculator (3.0): one card for the player picked in the list ──
                ui.add_head_html(EST_CALC_CSS)
                _meta = ' · '.join(x for x in (p_pos, f'{get_flag(p_nat)} {p_nat}', (f'{p_age} {tr("years")} {p_days} {tr("days")}' if not is_new else ''),
                                               tr('U21 benchmarks') if is_u21 else tr('senior benchmarks'),
                                               ('✈️ ' + tr('abroad')) if p_foreign else '',
                                               ('🏷️ ' + tr('transfer-listed')) if p_transfer.strip() else '') if x)
                with ui.element('section').classes('w-full tt-calc mb-4').mark('est-calc'):
                    with ui.row().classes('w-full items-center justify-between gap-2 tt-calc-head'):
                        with ui.row().classes('items-center gap-2 min-w-0'):
                            ui.label('🧮 ' + tr('Calculator')).classes('tt-calc-title')
                            ui.label('·').classes('tt-calc-dot')
                            ui.label(p_name or tr('new player')).classes('tt-calc-name').mark('est-calc-name')
                            if SI is not None and SI.has_icon(p_spec):
                                ui.html(f'<span class="tt-spec tt-spec-{p_spec}" title="{p_spec}"></span>')
                            ui.label(_meta).classes('tt-calc-meta')
                        links_box = ui.row().classes('gap-4 items-center')
                    ui.label(tr('Slide, or type the value in the box. Changes save themselves.') if not is_new else
                             tr('No player in this list yet: fill in a player here, or use ➕ New player.')) \
                        .classes('tt-calc-sub')
                    with ui.expansion(tr('Edit details'), icon='edit', value=is_new) \
                            .classes('w-full tt-calc-det').props('dense').mark('est-details'):
                        with ui.column().classes('w-full gap-3 pt-2'):
                            with ui.grid(columns=8).classes('w-full tt-est-form tt-ftop'):
                                name_input = ui.input('Name *', value=p_name).classes('w-full col-span-2')
                                id_input = ui.number('PlayerID', value=p_id, format='%d').classes('w-full')
                                pos_input = ui.select(pos_options, value=(p_pos if p_pos in pos_options else pos_options[0]), label='Position').classes('w-full')
                                spec_input = ui.select(SPECIALITY_OPTIONS, value=(p_spec if p_spec in SPECIALITY_OPTIONS else 'None'), label='Specialty').classes('w-full')
                                if SI is not None:
                                    SI.spec_select(spec_input)
                                nat_input = ui.input('Nationality', value=p_nat).classes('w-full')
                                age_input = ui.number('Age (years)', value=p_age, min=17, max=45, format='%d').classes('w-full')
                                days_input = ui.number('Days', value=p_days, min=0, max=111, format='%d').classes('w-full')
                                tsi_input = ui.number('TSI *', value=p_tsi, step=100, format='%d').classes('w-full')
                                wage_input = ui.number('Wage *', value=p_wage, step=50, format='%d').classes('w-full')
                                xp_input = ui.number('Experience', value=p_xp, min=0.0, max=20.0, step=0.5).classes('w-full')
                                lead_input = ui.number('Leadership', value=p_lead, min=0.0, max=20.0, step=0.5).classes('w-full')
                                inj_input = ui.number('Injuries (weeks)', value=p_inj, min=0.0, max=10.0, step=1.0).classes('w-full')
                                transfer_input = ui.select({'Not transfer-listed': 'Not listed', 'Transfer-listed': 'Listed'},
                                                           value=('Transfer-listed' if p_transfer.strip() else 'Not transfer-listed'),
                                                           label='Transfer list').classes('w-full')
                                htms_input = ui.number('HTMS', value=p_htms, step=1, format='%d').classes('w-full')
                                htms28_input = ui.number('HTMS28', value=p_htms28, step=1, format='%d').classes('w-full')
                            with ui.row().classes('w-full items-center gap-x-6 gap-y-2'):
                                foreign_cb = ui.switch('Foreign player', value=p_foreign).props('dense')
                                nt_input = ui.switch('National team player', value=bool(p_nt)).props('dense')
                                auto_sync_cb = ui.switch('Update HTMS', value=True).props('dense')
                                ref_sync_cb = ui.switch('Sync corrected skills', value=True).props('dense')


                    with ui.element('div').classes('tt-calc-main'):
                        calc_sk_html = ui.html('', sanitize=False).classes('tt-cs-wrap').mark('est-calc-skills')
                        with ui.element('div').classes('hidden'):     # (the values behind the rows: saved, list, forum copy)
                            subskill_inputs = {}
                            ui.add_head_html(EST_SLIDER_CSS)
                            skill_sliders = {}
                            skill_boxes = {}

                            def drag_js(word_id, vmax, prefix=''):
                                # while dragging: the whole level shows on the right
                                return ("(v) => { const w = document.getElementById('c%d'); if (!w) return; "
                                        "w.innerText = Math.max(0, Math.min(20, Math.floor(v))); }" % word_id)

                            def lvl(v):
                                return str(max(0, min(20, int(math.floor(float(v or 0))))))

                            def paint_top():
                                top = max(SKILL_KEYS, key=lambda k: float(state.get(k) or 0))
                                for k, box in skill_boxes.items():
                                    box.style('--fs: #24782E;')          # (3.0: every skill green)

                            SKILL_KEYS = [k for k, _ in SKILL_ROWS]
                            for key, label in SKILL_ROWS:
                                with ui.row().classes('w-full items-center gap-3 no-wrap tt-skrow'):
                                    ui.label(label).classes('tt-skname')
                                    v0 = max(0.0, min(float(state[key] or 0), 20.0))
                                    inp = ui.number(value=float(state[key] or 0), step=0.1, min=0.0, max=25.0, format='%.2f') \
                                        .props('dense').classes('tt-sknum')
                                    with ui.element('div').classes('flex-1 min-w-0 tt-eskbar') as box:
                                        sl = _Slider(min=0, max=20, step=0.01, value=round(v0, 2)) \
                                            .props('dense track-size=18px thumb-size=14px').classes('w-full')
                                    word = ui.label(lvl(v0)).classes('tt-elvl')
                                    subskill_inputs[key] = inp
                                    skill_sliders[key] = (sl, word)
                                    skill_boxes[key] = box
                                    sl.on('update:modelValue', js_handler=drag_js(word.id, 20))
                                    sl.on('change', lambda e, inp=inp: inp.set_value(round(float(e.args), 3))
                                          if not isinstance(e.args, dict) else None)

                                    def on_change(e, key=key, sl=sl, word=word):
                                        state[key] = float(e.value or 0.0)
                                        sl.value = round(max(0.0, min(state[key], 20.0)), 2)
                                        word.set_text(lvl(min(state[key], 20.0)))
                                        paint_top()
                                        update_calc()
                                    inp.on_value_change(on_change)
                            paint_top()

                            # Form (max 8) and stamina (max 9): sliders coloured by level, same row layout as the skills.
                            fs_color = form_stamina_color
                            fs_widgets = {}
                            for fs_label, fs_val, fs_max, fs_key in (('Form', p_vorm, 8.0, 'vorm'), ('Stamina', p_cond, 9.4, 'cond')):
                                with ui.row().classes('w-full items-center gap-3 no-wrap tt-skrow tt-fsrow'):
                                    ui.label(fs_label).classes('tt-skname')
                                    fv = max(1.0, min(float(fs_val or 1.0), fs_max))
                                    fs_inp = ui.number(value=float(fs_val or 0), min=1.0, max=fs_max, step=0.01, format='%.2f') \
                                        .props('dense').classes('tt-sknum')
                                    with ui.element('div').classes('flex-1 min-w-0 tt-eskbar').style(f'--fs: {fs_color(fv)};') as fs_box:
                                        fs_sl = _Slider(min=1.0, max=fs_max, step=0.01, value=round(fv, 2)) \
                                            .props('dense track-size=18px thumb-size=14px').classes('w-full')
                                    fs_word = ui.label(lvl(fv)).classes('tt-elvl')
                                    fs_sl.on('update:modelValue', js_handler=drag_js(fs_word.id, fs_max))
                                    fs_sl.on('change', lambda e, inp=fs_inp: inp.set_value(round(float(e.args), 3))
                                             if not isinstance(e.args, dict) else None)
                                fs_widgets[fs_key] = (fs_sl, fs_word, fs_box)
                                if fs_key == 'vorm':
                                    vorm_input = fs_inp
                                else:
                                    cond_input = fs_inp

                            def fs_paint(k, v, vmax):
                                sl_, word_, box_ = fs_widgets[k]
                                v = max(1.0, min(float(v or 1.0), vmax))
                                sl_.value = round(v, 2)
                                word_.set_text(lvl(v))
                                box_.style(f'--fs: {fs_color(v)};')


                        with ui.column().classes('tt-calc-side gap-3'):
                            # Calculated TSI / wage / HTMS next to the real values (the demo's panel)
                            check_html = ui.html('', sanitize=False).classes('w-full').mark('est-check')
                            calc_slot = ui.column().classes('hidden')
                            save_lbl = ui.label('' if is_new else '✓ ' + tr('Changes save automatically')).classes('text-xs').style('color:var(--tt-mute,#7F8EA3);')
                            with ui.row().classes('gap-2 flex-wrap'):
                                ui.button('🎯 ' + tr('Find form & stamina'), color=None, on_click=lambda: find_form_stamina()) \
                                    .props('unelevated no-caps').classes('tt-ghost').mark('est-find-fs')
                                ui.button('↺ ' + tr('Undo this player'), color=None, on_click=lambda: _calc_undo()) \
                                    .props('unelevated no-caps').classes('tt-ghost').mark('est-undo')
                                ui.button('💾 ' + tr('Save this player'), on_click=lambda: do_save_all(), color=None) \
                                    .props('unelevated no-caps').classes('tt-est-save').mark('est-save')
                                # Built from the current fields at the moment of clicking.
                                ui.button('📋 ' + tr('Copy for the HT forum'), color=None,
                                          on_click=lambda: copy_text(forum_markup(), 'Player')).props('unelevated no-caps').classes('tt-ghost')

                foreign_cb.on_value_change(lambda _: update_calc())

                def on_vorm_change(e):
                    state['vorm'] = float(e.value or 6.0)
                    fs_paint('vorm', state['vorm'], 8.0)
                    update_calc()

                def on_cond_change(e):
                    state['cond'] = float(e.value or 6.0)
                    fs_paint('cond', state['cond'], 9.4)
                    update_calc()

                vorm_input.on_value_change(on_vorm_change)
                cond_input.on_value_change(on_cond_change)

                def find_form_stamina():
                    """Binary search form and stamina to match actual TSI exactly."""
                    actual_tsi = float(tsi_input.value or 0)
                    if actual_tsi <= 0:
                        ui.notify('⚠️ Enter actual TSI first.', type='warning')
                        return
                    age  = int(age_input.value or 20)
                    days = int(days_input.value or 0)
                    spec = spec_input.value
                    gk   = float(subskill_inputs['GK'].value or 1.0)
                    de   = float(subskill_inputs['DE'].value or 5.0)
                    pm   = float(subskill_inputs['PM'].value or 5.0)
                    wi   = float(subskill_inputs['WI'].value or 5.0)
                    pas  = float(subskill_inputs['Pas'].value or 4.0)
                    sc   = float(subskill_inputs['SC'].value or 5.0)
                    sh   = float(subskill_inputs['SH'].value or 1.0)

                    # First inside the levels Hattrick shows (form 7 = 7.00-7.99, stamina 8 = 8.00-8.99), the same hidden
                    # decimal for both, like the Auto-Solver. Before (Nov 2026) stamina stayed at the whole number, so all of
                    # its hidden part went into form: e.g. Feijen 7 / 7 with real 7.51 / 7.46 came out as form 8.00, and
                    # Huitema and Aantjes found nothing at all.
                    try:
                        import ht_extras as _HX
                        _fit = _HX.fit_form_stamina(actual_tsi, age, days, spec, int(float(vorm_input.value or 7)),
                                                    int(float(cond_input.value or 6)),
                                                    {'DE': de, 'PM': pm, 'WI': wi, 'Pas': pas, 'SC': sc, 'SH': sh}, gk=gk)
                    except Exception:
                        _fit = None
                    if _fit and _fit.get('ok'):
                        vorm_input.set_value(round(_fit['form'], 2))
                        cond_input.set_value(round(_fit['stam'], 2))
                        update_calc()
                        ui.notify(f"✓ Form={_fit['form']:.2f} Stamina={_fit['stam']:.2f} (inside the levels Hattrick shows)",
                                  type='positive')
                        return

                    # Not possible inside those levels: try current cond, binary search form
                    cond = float(cond_input.value or 6.0)
                    best_form = None
                    best_diff = float('inf')

                    for form_int in range(1, 9):
                        lo, hi = float(form_int), min(float(form_int) + 0.99, 8.0)
                        _,tsi_lo,_,_,_,_,_ = calculate_exact(age,days,spec,lo,cond,gk,de,pm,wi,pas,sc,sh)
                        _,tsi_hi,_,_,_,_,_ = calculate_exact(age,days,spec,hi,cond,gk,de,pm,wi,pas,sc,sh)
                        if tsi_lo <= actual_tsi <= tsi_hi + 500:
                            lo2, hi2 = lo, hi
                            for _ in range(25):
                                mid = (lo2+hi2)/2
                                _,tsi_mid,_,_,_,_,_ = calculate_exact(age,days,spec,mid,cond,gk,de,pm,wi,pas,sc,sh)
                                if tsi_mid < actual_tsi: lo2 = mid
                                else: hi2 = mid
                            candidate = round((lo2+hi2)/2, 4)   # 4 decimals, so the TSI can match exactly
                            _,tsi_c,_,_,_,_,_ = calculate_exact(age,days,spec,candidate,cond,gk,de,pm,wi,pas,sc,sh)
                            diff = abs(tsi_c - actual_tsi)
                            if diff < best_diff:
                                best_diff = diff
                                best_form = candidate

                    if best_form is None:
                        # TSI out of range for current cond — try cond search too
                        for cond_int in range(1, 10):
                            for form_int in range(1, 9):
                                # middle of each level, but never above Hattrick's maxima (form 8, stamina 9)
                                _,tsi_t,_,_,_,_,_ = calculate_exact(age,days,spec,
                                    min(float(form_int)+0.5, 8.0), min(float(cond_int)+0.5, 9.4),
                                    gk,de,pm,wi,pas,sc,sh)
                                if abs(tsi_t - actual_tsi) < best_diff:
                                    best_diff = abs(tsi_t - actual_tsi)
                                    best_form = min(float(form_int)+0.5, 8.0)
                                    cond = min(float(cond_int)+0.5, 9.4)

                    if best_form is not None:
                        vorm_input.set_value(best_form)
                        cond_input.set_value(round(cond, 2))
                        update_calc()
                        ui.notify(f'✓ Form={best_form:.2f} Stamina={cond:.2f} — TSI delta: {best_diff:+.0f}',
                                  type='positive' if best_diff < 100 else 'warning')
                    else:
                        ui.notify('⚠️ Could not find matching form/stamina. Check skills.', type='warning')

                # Calc panel, built once into the slot under the skills (no refresh flicker).
                with calc_slot:
                    range_html = ui.html('').classes('w-full mb-1').mark('est-chips')
                    if p_pos == 'K':
                        ui.label('ℹ️ Keeper TSI depends only on GK + Form — DE/PM/WI/Pas/SC do not affect TSI.').classes('text-xs text-amber-400')
                    with ui.grid(columns=4).classes('w-full tt-chk items-center'):
                        for h in ('', 'Real', 'Calculated', 'Difference'):
                            ui.label(h).classes('tt-chk-h')
                        ui.label('TSI').classes('tt-chk-n tt-c-tsi')
                        tsi_val_label = ui.label('').classes('tt-chk-v tt-c-tsi-r')
                        tsi_calc_label = ui.label('').classes('tt-chk-v tt-c-tsi').mark('est-calc-tsi')
                        tsi_delta_label = ui.label('').classes('tt-chk-d')
                        ui.label('Wage').classes('tt-chk-n tt-c-wage')
                        wage_real_label = ui.label('').classes('tt-chk-v tt-c-wage-r')
                        wage_val_label = ui.label('').classes('tt-chk-v tt-c-wage').mark('est-calc-wage')
                        wage_delta_label = ui.label('').classes('tt-chk-d')
                        ui.label('HTMS').classes('tt-chk-n')
                        htms_real_label = ui.label('').classes('tt-chk-v')
                        htms_val_label = ui.label('').classes('tt-chk-v')
                        htms_delta_label = ui.label('').classes('tt-chk-d')
                        ui.label('HTMS28').classes('tt-chk-n')
                        htms28_real_label = ui.label('').classes('tt-chk-v')
                        htms28_val_label = ui.label('').classes('tt-chk-v')
                        htms28_delta_label = ui.label('').classes('tt-chk-d')
                    with ui.row().classes('w-full gap-3 mt-2'):
                        tsi_floor_label = ui.label('').classes('text-xs text-gray-400')
                        tsi_ceil_label = ui.label('').classes('text-xs text-gray-400')
                    wage_hint_label = ui.label('').classes('text-xs text-gray-400').style('white-space: normal;')
                    ui.html('<span class="tt-src">TSI from all skills + form · wage: main skill + 50% of the rest</span>')

                _calc_base = {}        # TSI / wage as he was opened: what changed since then lights up

                def update_calc():
                    age  = int(age_input.value or 20)
                    days = int(days_input.value or 0)
                    spec = spec_input.value
                    cond = float(cond_input.value or 6.0)
                    gk   = float(subskill_inputs['GK'].value or 1.0)
                    de   = float(subskill_inputs['DE'].value or 5.0)
                    pm   = float(subskill_inputs['PM'].value or 5.0)
                    wi   = float(subskill_inputs['WI'].value or 5.0)
                    pas  = float(subskill_inputs['Pas'].value or 4.0)
                    sc   = float(subskill_inputs['SC'].value or 5.0)
                    sh   = float(subskill_inputs['SH'].value or 1.0)

                    # Use form exactly as entered — let user tune form/stamina
                    # to match actual TSI when skills are known.
                    # Form decimal inference only happens in the Autosolver.
                    vorm_raw  = float(vorm_input.value or 6.0)
                    actual_tsi = float(tsi_input.value or 0)
                    best_vorm = vorm_raw

                    calc_tsi_low, calc_tsi_curr, calc_tsi_high, calc_wage_curr, calc_wage_28, htms_curr, htms28 = calculate_exact(
                        age, days, spec,
                        best_vorm, cond,
                        gk, de, pm, wi, pas, sc, sh
                    )
                    
                    if foreign_cb.value:
                        calc_wage_curr *= 1.20
                        calc_wage_28 *= 1.20

                    tsi_delta = calc_tsi_curr - float(tsi_input.value or 0)
                    wage_delta = calc_wage_curr - float(wage_input.value or 0)
                    wage_is_stale = int(days_input.value or 0) > 0
                    htms_delta = htms_curr - float(htms_input.value or 0)
                    htms28_delta = (htms28 - float(htms28_input.value or 0)) if isinstance(htms28, (int, float)) else 0.0

                    def get_color(delta, neutral=False):
                        if neutral: return '#A6A6B0'
                        if delta == 0: return '#34D399'
                        if delta > 0: return '#34D399'
                        return '#F87171'
                        
                    def get_sign(delta):
                        return '+' if delta > 0 else ''

                    tsi_val_label.set_text(f'{int(actual_tsi):,.0f}' if actual_tsi > 0 else f'{calc_tsi_curr:,.0f}')
                    wage_real_label.set_text(f'€{float(wage_input.value or 0):,.0f}')
                    htms_real_label.set_text(f'{float(htms_input.value or 0):,.0f}')
                    htms28_real_label.set_text(f'{float(htms28_input.value or 0):,.0f}')
                    tsi_calc_label.set_text(f'{calc_tsi_curr:,.0f}')
                    tsi_delta_label.set_text(f'{get_sign(tsi_delta)}{tsi_delta:,.0f}')
                    tsi_delta_label.style(f'color: {get_color(tsi_delta)}')
                    tsi_floor_label.set_text(f'Floor: {calc_tsi_low:,.0f}')
                    tsi_ceil_label.set_text(f'Ceiling: {calc_tsi_high:,.0f}')

                    # Update Wage UI
                    wage_val_label.set_text(f'€{calc_wage_curr:,.0f}')
                    wage_delta_txt = f"{'+' if wage_delta > 0 else '−' if wage_delta < 0 else ''}€{abs(wage_delta):,.0f}"
                    wage_delta_label.set_text(wage_delta_txt)
                    # Hattrick only updates the wage on the birthday (X years, 0 days), so with
                    # days > 0 the actual wage reflects the skills at the last birthday.
                    actual_wage = float(wage_input.value or 0)
                    skills_now = {'GK': gk, 'DE': de, 'PM': pm, 'WI': wi, 'Pas': pas, 'SC': sc}
                    main = max(skills_now, key=lambda k: lookup_wage(skills_now[k], k))
                    wage_mult = 1.20 if foreign_cb.value else 1.0

                    def wage_with(main_val):
                        sk = dict(skills_now, **{main: main_val})
                        return calculate_exact(age, days, spec, best_vorm, cond, sk['GK'], sk['DE'], sk['PM'],
                                               sk['WI'], sk['Pas'], sk['SC'], sh)[3] * wage_mult

                    implied = None
                    if actual_wage > 0:
                        lo, hi = 1.0, 25.0
                        if wage_with(lo) <= actual_wage <= wage_with(hi):
                            for _ in range(40):
                                mid = (lo + hi) / 2
                                lo, hi = (mid, hi) if wage_with(mid) < actual_wage else (lo, mid)
                            implied = (lo + hi) / 2
                    pct = (wage_delta / actual_wage * 100) if actual_wage > 0 else 0.0
                    if not wage_is_stale:
                        wage_delta_label.style(f'color: {get_color(wage_delta)}')
                        wage_hint_label.set_text(
                            f'{pct:+.1f}% — birthday today, so the wage should match the current skills.'
                            + (f' Wage fits {main} {implied:.2f}.' if implied else ''))
                    elif wage_delta >= -actual_wage * 0.01:
                        # Calculated >= actual: skills may have grown since the birthday.
                        weeks = max(days / 7.0, 0.0)
                        msg = f'{pct:+.1f}% — wage is from the last birthday ({days} days ≈ {weeks:.1f} training weeks ago).'
                        color = '#A6A6B0'
                        wage_delta_label.style(f'color: {color}')
                        wage_hint_label.set_text(msg)
                    else:
                        # Calculated < actual: current skills are lower than at the birthday — too low.
                        wage_delta_label.style('color: #F87171')
                        wage_hint_label.set_text(
                            f'{pct:+.1f}% — too low: the birthday wage needs more skill than you entered now.'
                            + (f' {main} should be at least ≈ {implied:.2f} (now {skills_now[main]:.2f}).' if implied else ''))

                    # Quick check: do these skills fit his TSI and wage?
                    def chip(ok, text):
                        bg, fg = ('rgba(52,211,153,.15)', '#34D399') if ok else ('rgba(248,113,113,.15)', '#F87171')
                        return f'<span class="tt-chip" style="background:{bg}; color:{fg};">{"✓" if ok else "✗"} {text}</span>'
                    parts = []
                    if actual_tsi > 0:
                        if abs(tsi_delta) < 1:   # the TSI has to match exactly, not just fall between floor and ceiling
                            parts.append(chip(True, 'TSI matches exactly'))
                        elif calc_tsi_low <= actual_tsi <= calc_tsi_high:
                            parts.append(chip(False, f'TSI off by {abs(tsi_delta):,.0f}'))
                        elif actual_tsi < calc_tsi_low:
                            parts.append(chip(False, f'TSI too high by {calc_tsi_low - actual_tsi:,.0f}'))
                        else:
                            parts.append(chip(False, f'TSI too low by {actual_tsi - calc_tsi_high:,.0f}'))
                    if actual_wage > 0:
                        tol = actual_wage * 0.01
                        # the wage was set on his birthday: since then training can add a little (about 2.5% a week)
                        grow = actual_wage * min(0.40, max(0.02, 0.025 * days / 7.0)) if wage_is_stale else 0.0
                        if abs(wage_delta) <= tol:
                            parts.append(chip(True, 'Wage fits'))
                        elif 0 < wage_delta <= grow:
                            parts.append(chip(True, 'Wage fits (he trained since his birthday)'))
                        elif wage_delta < 0:
                            parts.append(chip(False, f'Wage too low by €{-wage_delta:,.0f}'))
                        else:
                            parts.append(chip(False, f'Wage too high by €{wage_delta:,.0f}'))
                    range_html.set_content(''.join(parts))
                    _ok, _bad, _warn = '#34D399', '#F87171', '#F0A24A'
                    if actual_tsi > 0:
                        _tp = tsi_delta / actual_tsi * 100
                        _tok = abs(tsi_delta) < 1   # exact match only
                        tsi_delta_label.set_text('0 ✓' if _tok else f'{tsi_delta:+,.0f} ({_tp:+.2f}%) ✗')
                        tsi_delta_label.style(f'color: {_ok if _tok else _bad}')
                    if actual_wage > 0:
                        _wok = any('Wage fits' in p_ for p_ in parts)
                        wage_delta_label.set_text(('+' if wage_delta >= 0 else '−') + f'€{abs(wage_delta):,.0f} ({pct:+.1f}%) ' + ('✓' if _wok else '✗'))
                        wage_delta_label.style(f'color: {_ok if _wok else _bad}')
                    for _lab, _d in ((htms_delta_label, htms_delta), (htms28_delta_label, htms28_delta)):
                        _lab.style(f'color: {_ok if abs(_d) < 1 else _warn}')

                    # Update HTMS UI
                    htms_val_label.set_text(f'{htms_curr:,.0f}')
                    htms_delta_label.set_text(f'{get_sign(htms_delta)}{htms_delta:,.0f}')
                    htms_delta_label.style(f'color: {get_color(htms_delta)}')
                    
                    # Update HTMS28 UI
                    htms28_val_label.set_text(f'{htms28:,.0f}' if isinstance(htms28, (int, float)) else str(htms28))
                    if isinstance(htms28, (int, float)):
                        htms28_delta_label.set_text(f'{get_sign(htms28_delta)}{htms28_delta:,.0f}')
                        htms28_delta_label.style(f'color: {get_color(htms28_delta)}')
                    else:
                        htms28_delta_label.set_text(f'{get_sign(htms28_delta)}{htms28_delta:,.0f}')
                        htms28_delta_label.style(f'color: {get_color(htms28_delta, True)}')
                    for _lab, _d in ((htms_delta_label, htms_delta), (htms28_delta_label, htms28_delta)):
                        _lab.style(f'color: {"#34D399" if abs(_d) < 1 else "#F0A24A"}')
                    # light up (cyan TSI, violet wage) what a change moved since he was opened
                    if 'tsi' not in _calc_base:
                        _calc_base.update(tsi=calc_tsi_curr, wage=calc_wage_curr,
                                          vals={k: float(i.value or 0) for k, i in subskill_inputs.items()},
                                          vorm=float(vorm_input.value or 0), cond=float(cond_input.value or 0))
                    _bv = _calc_base['vals']
                    _rows = [dict(key='vorm', label=tr('Form'), v=float(vorm_input.value or 0), vmax=8.0,
                                  edited=abs(float(vorm_input.value or 0) - _calc_base['vorm']) > 1e-9, fs=True),
                             dict(key='cond', label=tr('Stamina'), v=float(cond_input.value or 0), vmax=9.4,
                                  edited=abs(float(cond_input.value or 0) - _calc_base['cond']) > 1e-9, fs=True)]
                    _rows += [dict(key=k, label=tr(lab), v=float(subskill_inputs[k].value or 0), vmax=22.0,
                                   edited=abs(float(subskill_inputs[k].value or 0) - _bv[k]) > 1e-9, fs=False)
                              for k, lab in SKILL_ROWS]
                    calc_sk_html.set_content(est_calc_skills_html(_rows))
                    _lt, _lw = abs(calc_tsi_curr - _calc_base['tsi']) >= 1, abs(calc_wage_curr - _calc_base['wage']) >= 1
                    check_html.set_content(est_calc_check_html(
                        rows=[('TSI', 'tsi', tsi_val_label.text, tsi_calc_label.text, tsi_delta_label.text, tsi_delta_label._style.get('color', ''), _lt),
                              (tr('Wage'), 'wage', wage_real_label.text, wage_val_label.text, wage_delta_label.text, wage_delta_label._style.get('color', ''), _lw),
                              ('HTMS', '', htms_real_label.text, htms_val_label.text, htms_delta_label.text, htms_delta_label._style.get('color', ''), False),
                              ('HTMS28', '', htms28_real_label.text, htms28_val_label.text, htms28_delta_label.text, htms28_delta_label._style.get('color', ''), False)],
                        chips=''.join(parts), notes=[tsi_floor_label.text + ' · ' + tsi_ceil_label.text, wage_hint_label.text],
                        keeper=(p_pos == 'K')))
                    for _labs, _key, _now, _cls in (((tsi_calc_label, tsi_delta_label), 'tsi', calc_tsi_curr, 'tt-lit-t'),
                                                     ((wage_val_label, wage_delta_label), 'wage', calc_wage_curr, 'tt-lit-w')):
                        _moved = abs(_now - _calc_base[_key]) >= 1
                        for _lab in _labs:
                            _lab.classes(add=_cls) if _moved else _lab.classes(remove=_cls)
                    if _list_hook.get('on'):
                        render_list()          # the player list shows the change in his row

                # Run once sequentially on startup
                update_calc()

                # The player list above follows this calculator: his row shows these values, lights up when a change
                # moves his TSI / wage, and a box typed in his row is typed here.
                def _calc_values():
                    v = {k: float(inp.value or 0.0) for k, inp in subskill_inputs.items()}
                    v.update({'Vorm': float(vorm_input.value or 0.0), 'Conditie': float(cond_input.value or 0.0),
                              'Leeftijd': int(age_input.value or 0), 'dag(en)': int(days_input.value or 0),
                              'Specialiteit': spec_input.value, 'TSI': float(tsi_input.value or 0),
                              'Loon': float(wage_input.value or 0), 'Foreign': 1 if foreign_cb.value else 0})
                    return v
                _base = dict(_calc_values())

                def _calc_set(key, val):
                    if key in subskill_inputs:
                        subskill_inputs[key].set_value(val)
                    elif key == 'vorm':
                        vorm_input.set_value(max(1.0, min(8.0, val)))
                    elif key == 'cond':
                        cond_input.set_value(max(1.0, min(9.4, val)))
                calc_ui['set'] = _calc_set

                def _calc_undo():
                    for k, inp in subskill_inputs.items():
                        if abs(float(inp.value or 0) - _base[k]) > 1e-9:
                            inp.set_value(_base[k])
                    for k, inp in (('Vorm', vorm_input), ('Conditie', cond_input)):
                        if abs(float(inp.value or 0) - _base[k]) > 1e-9:
                            inp.set_value(_base[k])
                calc_api.clear()
                if not is_new:
                    calc_api.update(name=selected, base=_base, values=_calc_values, set=_calc_set, undo=_calc_undo)
                _list_hook['on'] = True
                _pend = list_state.pop('pending', None)
                if _pend and not is_new and _pend[0] == selected:
                    _calc_set(_pend[1], _pend[2])
                render_list()
                # Recalculate when the profile numbers change too, not only the skills.
                for _inp in (age_input, days_input, spec_input, tsi_input, wage_input, htms_input, htms28_input):
                    _inp.on_value_change(lambda _: update_calc())

                def do_save_all(quiet=False):
                    if quiet and is_new:
                        return   # a new player is saved with the button (he needs a name first)
                    if quiet and not (name_input.value or '').strip():
                        return   # don't autosave while the name is being retyped
                    try:
                        conn = get_db_connection()
                        cursor = conn.cursor()
                        
                        # Clean numbers: skills and form/stamina to 3 decimals.
                        live_skills = {k: round(float(inp.value or 0.0), 3) for k, inp in subskill_inputs.items()}
                        live_vorm = round(float(vorm_input.value or 6.0), 3)
                        live_cond = round(float(cond_input.value or 6.0), 3)
                        
                        htms_ability = calculate_htms_ability(live_skills['GK'], live_skills['DE'], live_skills['PM'], live_skills['WI'], live_skills['Pas'], live_skills['SC'], live_skills['SH'])
                        htms_potential = calculate_htms_potential(int(age_input.value), int(days_input.value), htms_ability)
                        
                        if auto_sync_cb.value:
                            htms_persist = htms_ability
                            htms28_persist = htms_potential if isinstance(htms_potential, (int, float)) else htms_input.value
                        else:
                            htms_persist = htms_input.value
                            htms28_persist = htms28_input.value
                        
                        if is_new:
                            if not name_input.value.strip():
                                ui.notify('⚠️ Enter a player name first.', type='warning')
                                conn.close()
                                return
                            cursor.execute(
                                'INSERT INTO skills_data (username, PlayerID, Speler, Positie, Leeftijd, "dag(en)", Specialiteit, Vorm, Conditie, TSI, Loon, HTMS, HTMS28, Nationality, Leiderschap, Injuries, "Transfer-listed", "National team player", GK, DE, PM, WI, Pas, SC, SH, Ervaring, "Foreign") '
                                'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?);',
                                (user, int(id_input.value), name_input.value.strip(), pos_input.value, int(age_input.value), int(days_input.value),
                                 spec_input.value, live_vorm, live_cond, int(tsi_input.value), int(wage_input.value),
                                 float(htms_persist), float(htms28_persist), nat_input.value, float(lead_input.value), float(inj_input.value),
                                 ('Transfer-listed' if transfer_input.value == 'Transfer-listed' else ''), int(nt_input.value),
                                 live_skills['GK'], live_skills['DE'], live_skills['PM'], live_skills['WI'], live_skills['Pas'], live_skills['SC'], live_skills['SH'], float(xp_input.value or 0),
                                 1 if foreign_cb.value else 0)
                            )
                        else:
                            cursor.execute(
                                'UPDATE skills_data SET PlayerID=?, Speler=?, Positie=?, Leeftijd=?, "dag(en)"=?, Specialiteit=?, Vorm=?, Conditie=?, TSI=?, Loon=?, HTMS=?, HTMS28=?, Nationality=?, Leiderschap=?, Injuries=?, "Transfer-listed"=?, "National team player"=?, GK=?, DE=?, PM=?, WI=?, Pas=?, SC=?, SH=?, Ervaring=?, "Foreign"=? WHERE LOWER(username)=LOWER(?) AND Speler=?;',
                                (int(id_input.value), name_input.value.strip(), pos_input.value, int(age_input.value), int(days_input.value), spec_input.value,
                                 live_vorm, live_cond, int(tsi_input.value), int(wage_input.value),
                                 float(htms_persist), float(htms28_persist), nat_input.value, float(lead_input.value), float(inj_input.value),
                                 ('Transfer-listed' if transfer_input.value == 'Transfer-listed' else ''), int(nt_input.value),
                                 live_skills['GK'], live_skills['DE'], live_skills['PM'], live_skills['WI'], live_skills['Pas'], live_skills['SC'], live_skills['SH'],
                                 float(xp_input.value or 0), 1 if foreign_cb.value else 0, user, save_state['name'])
                            )
                            save_state['name'] = name_input.value.strip()
                        conn.commit(); conn.close()
                        load_user_db.clear()

                        ref_msg = ''
                        if ref_sync_cb.value:
                            ref_row = {
                                'PlayerID': int(id_input.value or 0), 'Speler': name_input.value.strip(),
                                'Nationality': nat_input.value, 'Positie': pos_input.value, 'Specialiteit': spec_input.value,
                                'Leeftijd': int(age_input.value), 'dag(en)': int(days_input.value),
                                'TSI': int(tsi_input.value), 'Loon': int(wage_input.value),
                                'HTMS': float(htms_persist),
                                'HTMS28': float(htms28_persist) if isinstance(htms28_persist, (int, float)) else 0.0,
                                'GK': live_skills['GK'], 'DE': live_skills['DE'], 'PM': live_skills['PM'],
                                'WI': live_skills['WI'], 'Pas': live_skills['Pas'], 'SC': live_skills['SC'], 'SH': live_skills['SH'],
                            }
                            ref_result = sync_player_to_reference_db(ref_row, user, source='estimator')
                            if ref_result == 'updated':
                                ref_msg = ' 🗄️ Reference DB entry updated with corrected skills.'
                            elif ref_result == 'inserted':
                                ref_msg = ' 🗄️ Added to Reference DB.'

                        save_state['dirty'] = False
                        save_lbl.set_text(f"✓ Saved {time.strftime('%H:%M:%S')}")
                        if not quiet:
                            ui.notify(f'✅ Player & Skills saved successfully!{ref_msg}', type='positive')
                        if is_new:
                            picker_state['is_new'] = False
                            picker_state['selected'] = name_input.value.strip()
                            player_select.set_value(name_input.value.strip())
                            render_content.refresh()
                        # Don't refresh for existing players — avoids reloading
                        # stale data from DB before Turso write propagates
                    except Exception as e:
                        ui.notify(f'Error saving profile: {e}', type='negative')


                # Autosave (existing players): about a second after the last change, without a confirmation.
                save_state.update(name=selected, dirty=False, t=0.0)

                def _mark_dirty(_=None):
                    if is_new:
                        return
                    save_state['dirty'] = True
                    save_state['t'] = time.monotonic()
                    save_lbl.set_text('… saving')

                def _autosave_tick():
                    if save_state['dirty'] and time.monotonic() - save_state['t'] >= 1.0:
                        do_save_all(quiet=True)
                ui.timer(0.5, _autosave_tick)
                for _inp in [id_input, name_input, pos_input, spec_input, age_input, days_input, tsi_input, wage_input,
                             xp_input, lead_input, nat_input, inj_input, transfer_input, nt_input, htms_input, htms28_input,
                             vorm_input, cond_input, foreign_cb, *subskill_inputs.values()]:
                    _inp.on_value_change(_mark_dirty)
                # the same fields for the Player details tab (it edits these, so the autosave above stores them)
                calc_api['fields'] = {'Name': name_input, 'PlayerID': id_input, 'Position': pos_input, 'Specialty': spec_input,
                                      'Nationality': nat_input, 'Age (years)': age_input, 'Days': days_input,
                                      'Experience': xp_input, 'Leadership': lead_input, 'Injuries (weeks)': inj_input,
                                      'Form': vorm_input, 'Stamina': cond_input, 'TSI': tsi_input, 'Wage': wage_input,
                                      'Foreign player': foreign_cb}

                # Profile links in the title line of Player Profiles (when a PlayerID is filled in).
                def render_player_links(_=None):
                    links_box.clear()
                    ht_url, htp_url = player_links(id_input.value)
                    if ht_url:
                        with links_box:
                            # White on the blue profile header (blue links were unreadable there).
                            ui.link('🔗 View in Hattrick', ht_url, new_tab=True).classes('text-sm').style('color:var(--tt-tx2,#FAFAFA) !important;')
                            ui.link('🔗 View in Hattrick Portal', htp_url, new_tab=True).classes('text-sm').style('color:var(--tt-tx2,#FAFAFA) !important;')
                render_player_links()
                id_input.on_value_change(render_player_links)

                # The player as HT forum markup.

                def forum_markup():
                    return player_forum_markup(
                        (name_input.value or 'Player').strip(), id_input.value, age_input.value, days_input.value,
                        xp_input.value, lead_input.value, tsi_input.value, pos_input.value, wage_input.value,
                        spec_input.value, inj_input.value, vorm_input.value, cond_input.value,
                        {k: float(inp.value or 0) for k, inp in subskill_inputs.items()})


        def on_add_new():
            picker_state['is_new'] = True
            picker_state['selected'] = None
            player_select.set_value(None)
            render_content.refresh()

        def on_player_pick(e):
            if e.value:
                picker_state['is_new'] = False
                # Convert label back to real player name
                picker_state['selected'] = label_to_name(e.value)
                render_content.refresh()

        # ── ➕ New player: a pop-up (like Import), the player goes straight into the list and the calculator ──
        with ui.dialog() as new_dlg, ui.card().classes('w-full').style('max-width: 760px;'):
            ui.label('➕ ' + tr('New player')).classes('text-lg font-bold')
            ui.label(tr('Fill in what you know, or paste his Hattrick player page. You can fine-tune the skills in the list '
                        'afterwards.')).classes('text-xs').style('color:var(--tt-sub,#9FB0C3);')
            nf = {}
            with ui.grid(columns=4).classes('w-full gap-3'):
                nf['name'] = ui.input(tr('Name') + ' *').props('outlined dense').classes('col-span-2').mark('est-new-name')
                nf['id'] = ui.number(tr('Player ID'), format='%d').props('outlined dense').classes('col-span-2').mark('est-new-id')
                nf['age'] = ui.number(tr('Age (years)'), value=21, min=17, max=45, format='%d').props('outlined dense')
                nf['days'] = ui.number(tr('Days'), value=0, min=0, max=111, format='%d').props('outlined dense')
                nf['pos'] = ui.select(['K', 'NWB', 'NCD', 'NW', 'WTM', 'NIM', 'NFW'], value='NFW', label=tr('Position')) \
                    .props('outlined dense').mark('est-new-pos')
                nf['spec'] = ui.select(SPECIALITY_OPTIONS, value='None', label=tr('Specialty')).props('outlined dense')
                if SI is not None:
                    SI.spec_select(nf['spec'])
                nf['form'] = ui.number(tr('Form'), value=6.0, min=1, max=8, step=0.1).props('outlined dense')
                nf['stam'] = ui.number(tr('Stamina'), value=7.0, min=1, max=9, step=0.1).props('outlined dense')
                nf['tsi'] = ui.number('TSI', format='%d').props('outlined dense').mark('est-new-tsi')
                nf['wage'] = ui.number(tr('Wage') + ' (€)', format='%d').props('outlined dense')
                nf['nat'] = ui.input(tr('Nationality'), value='Netherlands').props('outlined dense').classes('col-span-2')
            ui.label(tr('Skills')).classes('text-xs mt-1').style('color:var(--tt-sub,#9FB0C3);')
            with ui.row().classes('gap-2'):
                nsk = {}
                for k, v0 in (('GK', 1.0), ('DE', 5.0), ('PM', 5.0), ('WI', 5.0), ('Pas', 4.0), ('SC', 5.0), ('SH', 1.0)):
                    nsk[k] = ui.number(EST_LIST_SHORT[k], value=v0, min=0, max=25, step=0.01, format='%.2f') \
                        .props('outlined dense').style('width: 84px;').mark(f'est-new-{k}')
            new_paste = ui.textarea(tr('Or paste his Hattrick player page')).props('outlined rows=3').classes('w-full') \
                .mark('est-new-paste')
            new_err = ui.label('').classes('text-sm').style('color:#F87171;')

            def add_new_player():
                new_err.set_text('')
                txt = (new_paste.value or '').strip()
                if txt:
                    import ht_paste as HP
                    from data_layer import roster_player_from_page
                    info = HP.parse_player_page(txt)
                    if not info.get('name'):
                        new_err.set_text(tr('No Hattrick player page found in what you pasted.'))
                        return
                    res, nm = roster_player_from_page(user, info, HP.parse_page_skills(txt) or None, nf['pos'].value)
                    if not res:
                        new_err.set_text(str(nm))
                        return
                    name = nm
                else:
                    name = (nf['name'].value or '').strip()
                    if not name:
                        new_err.set_text(tr('Give the player a name first.'))
                        return
                    if name in all_player_names:
                        new_err.set_text(tr('There is already a player with that name.'))
                        return
                    sk = {k: round(float(i.value or 0), 3) for k, i in nsk.items()}
                    age, days = int(nf['age'].value or 21), int(nf['days'].value or 0)
                    ab = calculate_htms_ability(sk['GK'], sk['DE'], sk['PM'], sk['WI'], sk['Pas'], sk['SC'], sk['SH'])
                    pot = calculate_htms_potential(age, days, ab)
                    conn = get_db_connection()
                    conn.execute(
                        'INSERT INTO skills_data (username, PlayerID, Speler, Positie, Leeftijd, "dag(en)", Specialiteit, Vorm, '
                        'Conditie, TSI, Loon, HTMS, HTMS28, Nationality, GK, DE, PM, WI, Pas, SC, SH) '
                        'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?);',
                        (user, int(nf['id'].value or 0), name, nf['pos'].value, age, days, nf['spec'].value,
                         float(nf['form'].value or 6), float(nf['stam'].value or 7), int(nf['tsi'].value or 0),
                         int(nf['wage'].value or 0), float(ab), float(pot if isinstance(pot, (int, float)) else ab),
                         (nf['nat'].value or 'Netherlands').strip(), sk['GK'], sk['DE'], sk['PM'], sk['WI'], sk['Pas'], sk['SC'], sk['SH']))
                    conn.commit(); conn.close()
                load_user_db.clear()
                if name not in all_player_names:
                    all_player_names.append(name)
                fresh = load_user_db(user)
                r = fresh[fresh['Speler'] == name]
                pos = str(r.iloc[0].get('Positie') or '') if not r.empty else ''
                age = safe_int(r.iloc[0].get('Leeftijd', 0)) if not r.empty else 0
                lab = f'{name} ({pos}, {age})' if pos else name
                all_labels[lab] = name
                player_select.options = list(player_select.options or []) + [lab]
                player_select.update()
                new_dlg.close()
                for i in (nf['name'], nf['id'], nf['tsi'], nf['wage'], new_paste):
                    i.set_value(None if i is not nf['name'] and i is not new_paste else '')
                ui.notify(tr('{} added.').format(name), type='positive')
                pick_player(name)

            with ui.row().classes('w-full justify-end gap-2'):
                ui.button(tr('Cancel'), on_click=new_dlg.close, color=None).props('flat no-caps')
                ui.button(tr('Add player'), on_click=add_new_player, color=None).props('unelevated no-caps') \
                    .classes('tt-goldbtn').mark('est-new-add')
        pill_new.on_click(lambda: new_dlg.open())

        player_select.on_value_change(on_player_pick)
        render_content()
        if _filter_restore['a']:
            abroad_cb.set_value(True)
        if _filter_restore['f'] is not None and _filter_restore['f'] != filter_select.value:
            filter_select.set_value(_filter_restore['f'])