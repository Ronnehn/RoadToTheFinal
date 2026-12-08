# ==============================================================================
# HOW IT WORKS (/how-it-works): every formula and table the app uses, step by step, with one of the user's own
# players as the worked example, so users can check the numbers against Hattrick. A page of its own (no menu):
# the tables need the width. All values are read live from the app's code, so the page never shows old numbers.
# ==============================================================================
import html as _html
import math
from nicegui import ui, app, run
from shell import apply_theme, require_login
from i18n import tr
import ht_engine as H
from role_weights import ROLE_SECTOR_WEIGHTS

SOURCE = 'Hattrick – The Unwritten Manual'
# Sources on top of the Unwritten Manual, per section (the NLD sheets the ratings and predictions were checked against)
EXTRA_SOURCES = {'lineup': ['NLD HT Predictor'], 'tstc': ['NLD TC / TS Predictor'],
                 'tactics': ['NLD Score Predictor', 'NLD HT Predictor'], 'predictor': ['NLD Score Predictor', 'NLD HT Predictor']}
K6 = ['GK', 'DE', 'PM', 'WI', 'Pas', 'SC']
K5 = ['DE', 'PM', 'WI', 'Pas', 'SC']
NAME = {'GK': 'Keeper', 'DE': 'Defending', 'PM': 'Playmaking', 'WI': 'Winger', 'Pas': 'Passing', 'SC': 'Scoring',
        'SH': 'Set pieces'}
TSI_W = {'DE': 1.034, 'PM': 1.031, 'WI': 0.826, 'Pas': 1.035, 'SC': 1.038}
SECTIONS = [('tsi', '1 · TSI'), ('wage', '2 · Wage'), ('age', '3 · Age'), ('form', '4 · Form & stamina'),
            ('training', '5 · Training'), ('htms', '6 · HTMS'), ('lineup', '7 · Lineup ratings'),
            ('tstc', '8 · Team spirit & confidence'), ('tactics', '9 · Tactics'), ('predictor', '10 · Score Predictor'),
            ('solver', '11 · Auto-Solver'), ('positions', '12 · Positions')]

CSS = '''<style>
.hw{--card:var(--tt-oinner2,#1B2230);--line:#2E3A4E;--mut:var(--tt-mute,#93A3B8);--acc:#7FB0D8;--gold:#D8B25F;--ok:#5FBF8F;--warn:#E3A55F;color:var(--tt-tx,#DFE6EE);
  font-size:14px;line-height:1.55;width:100%}
.hw h2{font-size:20px;margin:0 0 8px}.hw h3{font-size:15px;margin:18px 0 6px;color:var(--acc)}
.hw .mut{color:var(--mut)}.hw .card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px;margin:0 0 18px;
  scroll-margin-top:70px}
.hw .plain{background:#202B3B;border-left:3px solid var(--acc);padding:10px 14px;border-radius:8px;margin:6px 0}
.hw table{border-collapse:collapse;width:100%;margin:6px 0;font-size:13px}
.hw th,.hw td{border-bottom:1px solid var(--line);padding:5px 8px;text-align:left;vertical-align:top}
.hw th{color:var(--mut);font-weight:600}.hw td.n,.hw th.n{text-align:right;font-variant-numeric:tabular-nums}
.hw tr.me td{background:rgba(127,176,216,.13)}
.hw .f{font-family:ui-monospace,Menlo,monospace;background:#111823;border:1px solid var(--line);padding:10px 14px;border-radius:8px;
  overflow-x:auto;white-space:nowrap;font-size:13px}
.hw ol.st{counter-reset:s;list-style:none;padding:0;margin:6px 0}
.hw ol.st>li{counter-increment:s;padding:8px 0 8px 38px;position:relative;border-bottom:1px dashed var(--line)}
.hw ol.st>li:before{content:counter(s);position:absolute;left:0;top:7px;width:26px;height:26px;border-radius:50%;background:var(--acc);
  color:#111;text-align:center;font-weight:700;line-height:26px}
.hw .res{display:flex;gap:10px;flex-wrap:wrap;margin-top:10px}.hw .pill{background:#111823;border:1px solid var(--line);border-radius:10px;
  padding:7px 14px}.hw .pill b{font-size:17px}.hw .ok{color:var(--ok)}.hw .warn{color:var(--warn)}
.hw .src{font-size:12px;color:var(--mut);margin-top:12px}.hw .tw{overflow-x:auto}
.hw .hm{font-size:11px;text-align:center;white-space:nowrap}.hw .g2{display:grid;grid-template-columns:1fr 1fr;gap:18px}
.hw details summary{cursor:pointer;color:var(--acc);margin:6px 0}
@media(max-width:760px){.hw .g2{grid-template-columns:1fr}.hw .card{padding:14px}.hw .f{font-size:12px}}
body.tt-light .hw{--line:#DDE3EA;--acc:#2F6EA8;--gold:#9A7414;--ok:#1F8A5B;--warn:#B8701E}
body.tt-light .hw .plain{background:#EAF1F8;color:#1B2433}
body.tt-light .hw-src-top{color:#9A7414 !important}
body.tt-light .hw .f, body.tt-light .hw .pill{background:#F3F5F8;color:#1B2433}
body.tt-light .hw ol.st>li:before{color:#FFFFFF}
body.tt-light .hw .hw-tab{background:#FFFFFF !important;border-color:#C9D2DE !important;color:#1B2433 !important}
</style>'''


def e(x):
    return _html.escape(str(x))


def n0(x):
    return f'{x:,.0f}'


def n2(x):
    return f'{x:,.2f}'


def _f(v, d=0.0):
    try:
        v = float(v)
        return d if v != v else v
    except (TypeError, ValueError):
        return d


def table(head, rows, num=(), me=None, cls=''):
    """head: [labels]; rows: [[cells]]; num: column indexes aligned right; me: index of the highlighted row."""
    th = ''.join(f'<th class="{"n" if i in num else ""}">{e(tr(h))}</th>' for i, h in enumerate(head))
    trs = ''
    for r_i, r in enumerate(rows):
        tds = ''.join(f'<td class="{"n" if i in num else ""}">{c}</td>' for i, c in enumerate(r))
        trs += f'<tr class="{"me" if r_i == me else ""}">{tds}</tr>'
    return f'<div class="tw {cls}"><table><tr>{th}</tr>{trs}</table></div>'


def card(sid, title, plain, body):
    return (f'<div class="card" id="{sid}"><h2>{e(tr(title))}</h2><div class="plain">{tr(plain)}</div>{body}'
            f'<div class="src">{e(tr("Source"))}: {e(" · ".join([SOURCE] + EXTRA_SOURCES.get(sid, [])))}</div></div>')


def level_range(p):
    """(low, high) skill dicts, form and stamina: a whole level runs from x.00 to x.99 (hidden decimals)."""
    age = int(_f(p.get('Leeftijd'), 25))
    lo, hi = {}, {}
    for k in K6 + ['SH']:
        v = max(_f(p.get(k), 1.0), 1.0)
        lo[k], hi[k] = (v, v + 0.99) if v == int(v) else (v, v)
    fo = _f(p.get('Vorm'), 6.0)
    c = _f(p.get('Conditie'), 7.0)
    top = H.stamina_max(age)
    return age, lo, hi, (fo, fo + 0.99) if fo == int(fo) else (fo, fo), (c, min(c + 0.99, top)) if c == int(c) else (c, c)


# ── The example player ─────────────────────────────────────────────────────────────────────────────────────────
def example_values(p):
    """Skill / form / stamina values as the app uses them: a whole level = its middle (17 -> 17.5); a value with
    decimals (HTP, the Auto-Solver) as it is."""
    age = int(_f(p.get('Leeftijd'), 25))
    sk = {}
    for k in K6 + ['SH']:
        v = _f(p.get(k), 1.0)
        sk[k] = v + 0.5 if (v == int(v) and v > 1) else max(v, 1.0)
    fo = _f(p.get('Vorm'), 6.0)
    form = fo + 0.5 if fo == int(fo) else fo
    stam = H.stamina_middle(_f(p.get('Conditie'), 7.0), age)
    return age, sk, form, stam


def describe_player(p):
    age, sk, form, stam = example_values(p)
    vals = ' · '.join(f"{tr(NAME[k])} {_f(p.get(k), 1):g}" for k in K6 + ['SH'])
    return (f"<b>{e(p.get('Speler', '?'))}</b> ({e(p.get('Positie', ''))}, {age} {tr('y')} {int(_f(p.get('dag(en)')))} {tr('d')}, "
            f"{e(tr(p.get('Specialiteit') or 'None'))}, {tr('form')} {_f(p.get('Vorm'), 6):g}, "
            f"{tr('stamina')} {_f(p.get('Conditie'), 7):g}) "
            f"<span class='mut'>· {vals}</span>")


def _tsi_range(p):
    age, lo, hi, (f0, f1), (c0, c1) = level_range(p)
    return (H.calculate_tsi_for_form(age, f0, c0, *[lo[k] for k in K6]),
            H.calculate_tsi_for_form(age, f1, c1, *[hi[k] for k in K6]))


# ── 1. TSI ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _has_decimals(p):
    return any(_f(p.get(k), 1.0) != int(_f(p.get(k), 1.0)) for k in K5)


def _tsi_steps(age, sk, form, stam):
    """(parts, skill sum, TSI before age, age factor, TSI, keeper?) with the formula of section 1."""
    parts = {k: TSI_W[k] * max(sk[k] - 1, 0) ** 3 for k in K5}
    s = sum(parts.values())
    t27 = s ** 2 * max(stam - 1, 0) ** 0.5 * max(form - 1, 0) ** 0.5 / 1000
    gk = 1.246 * max(sk['GK'] - 1, 0) ** 3.65 * max(form - 1, 0) ** 0.5 if sk['GK'] > 1 else 0.0
    keeper = gk > t27
    if keeper:
        af = max(0.1, 1 - 0.1 * (age - 30)) if age > 30 else 1.0
        t27 = gk
    else:
        af = max(0.125, 1 - 0.125 * (age - 27)) if age > 27 else 1.0
    return parts, s, t27, af, H.calculate_tsi_for_form(age, form, stam, *[sk[k] for k in K6]), keeper


def check_pill(real, lo, hi, unit='', below_txt=None):
    if not real:
        return ''
    inside = lo * 0.999 <= real <= hi * 1.001
    txt = (tr('inside: the formula and his levels fit') if inside else
           (below_txt if (below_txt and real < lo) else tr('outside: check form, stamina, injury or a skill level')))
    return (f'<div class="res"><div class="pill">Hattrick <b>{unit}{n0(real)}</b></div><div class="pill">'
            f'{tr("Lowest – highest with his levels")} <b>{unit}{n0(lo)} – {unit}{n0(hi)}</b></div>'
            f'<div class="pill"><span class="{"ok" if inside else "warn"}">{"✓" if inside else "✗"} {txt}</span></div></div>')


def sec_tsi(p):
    real = _f(p.get('TSI'))
    if _has_decimals(p):   # decimals known (HTP / Auto-Solver): one exact calculation
        age, sk, form, stam = example_values(p)
        parts, s, t27, af, tsi, keeper = _tsi_steps(age, sk, form, stam)
        rows = [[NAME[k], f'{sk[k]:g}', TSI_W[k], f'{TSI_W[k]} × ({sk[k]:g} − 1)³', n0(parts[k])] for k in K5]
        rows.append(['<b>' + tr('Skill sum') + '</b>', '', '', '', f'<b>{n0(s)}</b>'])
        steps = (f"<li>{tr('Each skill’s part')}:{table(['Skill', 'Value', 'Weight', 'Calculation', 'Part'], rows, num=(4,))}</li>"
                 f"<li>{n0(s)}² × √({stam:g} − 1) × √({form:g} − 1) ÷ 1000 = <b>{n0(t27)}</b></li>"
                 f"<li>{tr('Age')} {age}: × {af:.3f} = <b>{n0(tsi)}</b></li>")
        res = (f'<div class="res"><div class="pill">{tr("Formula")} <b>{n0(tsi)}</b></div>'
               + (f'<div class="pill">Hattrick <b>{n0(real)}</b></div>' if real else '') + '</div>'
               + f"<div class='mut' style='margin-top:6px'>{tr('His skills have decimals saved, so the formula can be filled in completely.')}</div>")
    else:   # whole levels: every hidden decimal at the bottom (x.00) and at the top (x.99) of its level
        age, lo, hi, (f0, f1), (c0, c1) = level_range(p)
        pl, sl, tl, afl, t_lo, kp = _tsi_steps(age, lo, f0, c0)
        ph, sh_, th, afh, t_hi, _ = _tsi_steps(age, hi, f1, c1)
        rows = [[NAME[k], f'{lo[k]:g}', n0(pl[k]), f'{hi[k]:g}', n0(ph[k])] for k in K5]
        rows.append(['<b>' + tr('Skill sum') + '</b>', '', f'<b>{n0(sl)}</b>', '', f'<b>{n0(sh_)}</b>'])
        steps = (f"<li>{tr('Each skill’s part, with every hidden decimal at the bottom and at the top of its level')}:"
                 + table(['Skill', 'Bottom', 'Part', 'Top', 'Part'], rows, num=(1, 2, 3, 4)) + "</li>"
                 f"<li>{tr('Bottom')}: {n0(sl)}² × √({c0:g} − 1) × √({f0:g} − 1) ÷ 1000 × {afl:.3f} = <b>{n0(t_lo)}</b><br>"
                 f"{tr('Top')}: {n0(sh_)}² × √({c1:g} − 1) × √({f1:g} − 1) ÷ 1000 × {afh:.3f} = <b>{n0(t_hi)}</b></li>")
        res = (check_pill(real, t_lo, t_hi)
               + f"<div class='mut' style='margin-top:6px'>{tr('Hattrick calculates his TSI from his real values, hidden decimals included, so it always lies between these two. Which decimals he has is worked out backwards from this real TSI and his wage by the Auto-Solver: see section 11.')}</div>")
    body = (f"<h3>{tr('Formula')}</h3><div class='f'>skill sum = 1.034·(DE−1)³ + 1.031·(PM−1)³ + 0.826·(WI−1)³ + 1.035·(Pas−1)³ + 1.038·(SC−1)³<br>"
            "TSI = skill sum² × √(stamina − 1) × √(form − 1) ÷ 1000 × age factor<br>"
            "age factor = 1 − 0.125 × (age − 27) from 28 on (at least 0.125)<br>"
            "keeper: TSI = 1,246 × (GK − 1)^3,65 × √(form − 1), age factor 1 − 0.125 × (age − 30) from 31 on</div>"
            f"<div class='mut'>{tr('Every skill, form and stamina has hidden decimals: Hattrick shows 17, the game uses 17.00–17.99.')}</div>"
            f"<h3>{tr('Worked example')}</h3><div class='mut'>{describe_player(p)}</div><ol class='st'>{steps}</ol>" + res)
    return card('tsi', '1 · TSI', 'TSI is mainly the skills cubed: scoring, passing, defending and playmaking count about the '
                'same, winger less. Form and stamina scale it, and from age 28 it drops by 12.5% a year.', body)


# ── 2. Wage ────────────────────────────────────────────────────────────────────────────────────────────────────
def wage_parts(p, sk=None):
    age = int(_f(p.get('Leeftijd'), 25))
    if sk is None:
        sk = example_values(p)[1]
    ws = {k: H.lookup_wage(sk[k], k) for k in K6}
    mx = max(ws.values())
    share = 0.40 if mx > 20300 else 0.50
    counted = {k: (v if v == mx else share * v) for k, v in ws.items()}
    spec = str(p.get('Specialiteit') or 'None').strip()
    spec_f = 1.10 if spec not in ('Geen', 'None', '', 'nan') else 1.00
    w28 = max((250 + sum(counted.values()) * (1 + 0.25 * sk['SH'] / 100.0)) * spec_f, 250.0)
    af = max(0.1, 1 - 0.1 * (age - 28)) if age > 28 else 1.0
    abroad = int(_f(p.get('Foreign'))) == 1
    cur = max(af * w28, 250.0)
    return dict(age=age, sk=sk, ws=ws, mx=mx, share=share, counted=counted, spec_f=spec_f, w28=w28, af=af,
                cur=cur, abroad=abroad, total=sum(counted.values()), final=cur * (1.2 if abroad else 1.0))


def sec_wage(p, full=False):
    lv = list(range(0, 26)) if full else [8, 10, 12, 13, 14, 15, 16, 17, 18, 19, 20]
    wt = [[NAME[k]] + [n0(H.WAGE_TABLE[l][k]) for l in lv] for k in K6]
    real = _f(p.get('Loon'))
    if _has_decimals(p):
        ws = [wage_parts(p)]
        labels = [tr('His values')]
    else:
        age, lo, hi, _f_, _c_ = level_range(p)
        ws = [wage_parts(p, lo), wage_parts(p, hi)]
        labels = [tr('Bottom'), tr('Top')]
    head = ['Skill'] + sum([[f'{l}', tr('counted')] for l in labels], [])
    rows = [[NAME[k]] + sum([[f"{w['sk'][k]:g}", n0(w['counted'][k]) + ('' if w['ws'][k] == w['mx'] else f" ({w['share']:.0%})")]
                             for w in ws], []) for k in K6]
    rows.append(['<b>' + tr('Total') + '</b>'] + sum([['', f"<b>{n0(w['total'])}</b>"] for w in ws], []))
    line = lambda w, l: (f"{l}: (€250 + {n0(w['total'])}) × (1 + 0.25 × {w['sk']['SH']:g} ÷ 100) × {w['spec_f']:.2f} = €{n0(w['w28'])}"
                         f" · × {w['af']:.2f} ({tr('age')} {w['age']})" + (' · × 1.20 (' + tr('abroad') + ')' if w['abroad'] else '')
                         + f" = <b>€{n0(w['final'])}</b>")
    steps = (f"<li>{table(head, rows, num=tuple(range(1, len(head))))}</li><li>" + '<br>'.join(line(w, l) for w, l in zip(ws, labels)) + "</li>")
    if len(ws) == 2:
        res = check_pill(real, ws[0]['final'], ws[1]['final'], unit='€',
                         below_txt=tr('below: he trained since his birthday, when his wage was set'))
    else:
        res = (f'<div class="res"><div class="pill">{tr("Formula")} <b>€{n0(ws[0]["final"])}</b></div>'
               + (f'<div class="pill">Hattrick <b>€{n0(real)}</b></div>' if real else '') + '</div>')
    res += f"<div class='mut' style='margin-top:6px'>{tr('The wage is set on his birthday: a young player who trained since then has a wage below what his skills earn today.')}</div>"
    body = (f"<h3>{tr('Wage per skill level (€/week, before the €250 base)')}</h3>"
            + table(['Skill'] + [str(l) for l in lv], wt, num=tuple(range(1, len(lv) + 1)))
            + ('' if full else f"<div class='mut'>{tr('Levels 8–20 shown; the app has 0–25.')}</div>")
            + "<div class='f'>wage(level + x) = wage(level) × (wage(level+1) ÷ wage(level))^(x^1.5)</div>"
            f"<h3>{tr('Worked example')}</h3><div class='mut'>{describe_player(p)}</div><ol class='st'>{steps}</ol>" + res)
    return card('wage', '2 · Wage', 'Each skill has a wage per level. The best one counts fully, the others 40% (50% when the '
                'best earns less than €20,300). +10% for a specialty, a little for set pieces, −10% of the age-28 wage per year '
                'from 29, +20% when he plays abroad. The wage is set on his birthday.', body)


# ── 3. Age ─────────────────────────────────────────────────────────────────────────────────────────────────────
def sec_age(p):
    age = int(_f(p.get('Leeftijd'), 25))
    ages = list(range(17, 38))
    rows = []
    for a in ages:
        drops = ' · '.join(f"{k} {H.weekly_skill_drop(k, a):.4f}" for k in ['SC', 'PM', 'DE', 'GK'] if H.weekly_skill_drop(k, a) > 0)
        rows.append([a, f"×{(max(0.125, 1 - 0.125 * (a - 27)) if a > 27 else 1):.3f}",
                     f"×{(max(0.1, 1 - 0.1 * (a - 28)) if a > 28 else 1):.2f}", f"{H.stamina_max(a):.2f}", drops or '–'])
    body = (table(['Age', 'TSI ×', 'Wage ×', 'Highest stamina', 'Skill drop per week (levels)'], rows, num=(0, 1, 2, 3),
                  me=ages.index(age) if age in ages else None)
            + f"<div class='mut'>{tr('Skills start dropping at')}: " + ' · '.join(f"{tr(NAME[k])} {v}"
                                                                                 for k, v in H.SKILL_NO_DROP_AGE.items()) + '</div>')
    return card('age', '3 · Age', 'Older players lose TSI from 28 and wage from 29, their highest possible stamina goes down '
                'from 28, and from about 26–30 (depending on the skill) they lose a little of each skill every week. '
                'The highlighted row is your example player.', body)


# ── 4. Form & stamina ──────────────────────────────────────────────────────────────────────────────────────────
def sec_form(p):
    age, sk, form, stam = example_values(p)
    fr = [[f, n2(H.get_player_status(f + 0.5, 8.5, 5, with_experience=False) /
                 H.get_player_status(7.5, 8.5, 5, with_experience=False)), n2(math.sqrt(max(f + 0.5 - 1, 0)) / math.sqrt(6.5))]
          for f in range(1, 9)]
    sr = [[s, n2(H.get_player_status(7.5, s + 0.5, 5, with_experience=False) /
                 H.get_player_status(7.5, 8.5, 5, with_experience=False)), n2(math.sqrt(max(s + 0.5 - 1, 0)) / math.sqrt(7.5))]
          for s in range(1, 10)]
    me_f = int(_f(p.get('Vorm'), 6)) - 1
    me_s = int(_f(p.get('Conditie'), 7)) - 1
    body = ("<div class='f'>form part = ((form − 0.5) ÷ 7.5)^0.45 &nbsp;·&nbsp; stamina part = ((stamina + 6.5) ÷ 15.25)^0.6<br>"
            "player strength in a match = skill × form part × stamina part (× experience, see Lineup)</div>"
            "<div class='g2'><div><h3>" + tr('Form (vs excellent, 7)') + "</h3>"
            + table(['Form', 'Match strength', 'TSI'], fr, num=(1, 2), me=me_f if 0 <= me_f < 8 else None)
            + "</div><div><h3>" + tr('Stamina (vs excellent, 8)') + "</h3>"
            + table(['Stamina', 'Match strength', 'TSI'], sr, num=(1, 2), me=me_s if 0 <= me_s < 9 else None) + "</div></div>"
            + f"<div class='mut'>{tr('Stamina in a match: ratings at 0′ and 45′ are the same; by 90′ they are about 21–24% lower.')}</div>")
    return card('form', '4 · Form & stamina', 'Form and stamina scale both the TSI and a player’s strength in a match. '
                'The tables show how much, compared with form excellent (7) and stamina excellent (8). '
                'Your example player’s form and stamina are highlighted.', body)


# ── 5. Training ────────────────────────────────────────────────────────────────────────────────────────────────
def sec_training(p):
    age = int(_f(p.get('Leeftijd'), 25))
    days = int(_f(p.get('dag(en)')))
    main = max(K5, key=lambda k: _f(p.get(k), 1))
    tname = H.SKILL_TRAINING[main]
    tt = [[e(k), v[1]] for k, v in H.TRAINING_TYPES.items()]
    coach = [[f'{lv} ({["weak", "passable", "solid", "excellent", "formidable"][lv - 4]})', v] for lv, v in H.TRAINING_COACH_FACTOR.items()]
    sched = H.training_schedule(age, days, _f(p.get(main), 1), tname)
    srows = [[lv, f'{y} y {d} d', f'{w:.1f}'] for lv, y, d, w in sched[:6]]
    ex = (table(['Level', 'Reached at', 'Weeks'], srows, num=(0, 2)) if srows
          else f"<div class='mut'>{tr('No more level-ups before 33 with this training.')}</div>")
    body = ("<div class='f'>points per week = base speed × coach × assistants × intensity × (100 − stamina share)/100<br>"
            "points needed for a level = (level^1.72 − 1) ÷ (6.0896 × 1.72) (from level 9: 2.454 + (level − 5)^1.96 ÷ (4.7371 × 1.96))<br>"
            "weeks are counted with an age table: a 17-year-old trains fastest, each year a little slower; above level 15 it slows down more</div>"
            "<div class='g2'><div><h3>" + tr('Base speed per training') + "</h3>" + table(['Training', 'Base speed'], tt, num=(1,))
            + "</div><div><h3>" + tr('Coach') + "</h3>" + table(['Coach level', '×'], coach, num=(1,))
            + "<h3>" + tr('Assistants (0–15 levels)') + "</h3><div class='mut'>× "
            + ' · '.join(f'{v:g}' for v in H.TRAINING_ASSIST_FACTOR) + "</div></div></div>"
            f"<h3>{tr('Worked example')}: {e(p.get('Speler', '?'))} — {e(tr(tname))} {tr('from')} {_f(p.get(main), 1):g}</h3>"
            f"<div class='mut'>{tr('Full training, excellent coach, 10 assistant levels, 100% intensity, 10% stamina.')}</div>" + ex)
    return card('training', '5 · Training', 'How fast a skill goes up depends on the training type, coach, assistants, '
                'intensity, stamina share, the player’s age and how high the skill already is.', body)


# ── 6. HTMS ────────────────────────────────────────────────────────────────────────────────────────────────────
def sec_htms(p):
    age = int(_f(p.get('Leeftijd'), 25))
    days = int(_f(p.get('dag(en)')))
    lvls = [5, 8, 10, 12, 14, 15, 16, 17, 18, 20]
    tab = [[NAME[k]] + [H.HTMS_ABILITY_TABLE[l][k] for l in lvls] for k in K6 + ['SH']]
    pts = {k: H.lookup_htms_ability(k, _f(p.get(k), 0)) for k in K6 + ['SH']}
    ab = round(sum(pts.values()))
    pot = H.calculate_htms_potential(age, days, ab)
    rows = [[NAME[k], f"{_f(p.get(k), 0):g}", n0(v)] for k, v in pts.items()] + [['<b>HTMS</b>', '', f'<b>{n0(ab)}</b>']]
    gains = ' · '.join(f'{a}: {g:g}' for a, g in H.HTMS_POTENTIAL_GAINS.items() if a <= 36)
    body = (f"<h3>{tr('Points per skill level')}</h3>" + table(['Skill'] + [str(l) for l in lvls], tab, num=tuple(range(1, 11)))
            + f"<div class='f'>HTMS28 = HTMS + {tr('the points still to come from training until 28 (16 weeks per year)')}<br>"
            f"{tr('points per week by age')}: {gains}</div>"
            f"<h3>{tr('Worked example')}</h3><div class='mut'>{describe_player(p)}</div>"
            + table(['Skill', 'Level', 'Points'], rows, num=(1, 2))
            + f"<div class='res'><div class='pill'>HTMS <b>{n0(ab)}</b></div><div class='pill'>HTMS28 <b>{n0(pot)}</b></div>"
            + (f"<div class='pill'>Hattrick / file <b>{n0(_f(p.get('HTMS')))}</b></div>" if _f(p.get('HTMS')) else '') + '</div>')
    return card('htms', '6 · HTMS', 'HTMS adds up points for every skill level (whole levels). HTMS28 is what the player '
                'would have at 28 if he keeps training the same way.', body)


# ── 7. Lineup ratings ──────────────────────────────────────────────────────────────────────────────────────────
SECS = [('RD', 'Right def.'), ('CD', 'Central def.'), ('LD', 'Left def.'), ('MID', 'Midfield'), ('RA', 'Right att.'),
        ('CA', 'Central att.'), ('LA', 'Left att.')]
ROLE_LABEL = {'K': 'Keeper', 'mCD': 'Central defender', 'rCD': 'Central defender (side)', 'rNWB': 'Wing back',
              'rDWB': 'Wing back (defensive)', 'rOWB': 'Wing back (offensive)', 'mNIM': 'Inner midfielder',
              'mDIM': 'Inner midfielder (defensive)', 'mOIM': 'Inner midfielder (offensive)', 'rNW': 'Winger',
              'rOW': 'Winger (offensive)', 'rWTM': 'Winger (towards middle)', 'mNFW': 'Forward', 'mDFW': 'Defensive forward',
              'rFTW': 'Forward (towards wing)'}


def _heat(v):
    if not v:
        return '<td></td>'
    txt = '<br>'.join(f"{NAME[k][:3]} {x:.2f}" for k, x in v.items())
    a = 0.12 + 0.6 * min(max(v.values()), 1.0)
    return f'<td class="hm" style="background:rgba(110,160,205,{a:.2f})">{txt}</td>'


def sec_lineup(p, full=False):
    keys = sorted(ROLE_SECTOR_WEIGHTS) if full else [k for k in ROLE_LABEL if k in ROLE_SECTOR_WEIGHTS]
    rows = ''.join(f"<tr><td>{e(ROLE_LABEL.get(k, k))}</td>" + ''.join(_heat(ROLE_SECTOR_WEIGHTS[k].get(s)) for s, _ in SECS) + '</tr>'
                   for k in keys)
    head = ''.join(f'<th>{e(tr(l))}</th>' for _, l in SECS)
    const = {'MID': 0.266, 'RD': 0.67, 'CD': 0.375, 'LD': 0.67, 'RA': 0.47, 'CA': 0.3675, 'LA': 0.47}
    crowd = [['2 central defenders', '×0.964'], ['3 central defenders', '×0.900'], ['2 inner midfielders', '×0.935'],
             ['3 inner midfielders', '×0.825'], ['2 forwards', '×0.945'], ['3 forwards', '×0.865']]
    # example: the player in the middle of his line, form/stamina/experience as stored
    age, sk, form, stam = example_values(p)
    role = str(p.get('Positie') or 'NIM')
    slot = 'K' if role == 'K' else ('CD (CNT)' if role in ('CD', 'NCD', 'OCD', 'CAD') else
                                    'FW (CNT)' if role in ('NFW', 'DFW', 'TDFW', 'PNF') else
                                    'RWB' if role in ('NWB', 'SHWB', 'DWB', 'OWB', 'WBTM') else
                                    'RW' if role in ('NW', 'DW', 'OW', 'WTM') else 'IM (CNT)')
    from role_weights import get_role_weights
    w = get_role_weights(H.get_predictor_key(slot, role)) or {}
    st = H.get_player_status(form, stam, _f(p.get('Ervaring'), 4.0))
    ex_rows = [[tr(dict(SECS)[s]), ' + '.join(f"{x:.2f} × {sk[k]:g}" for k, x in sw.items()),
                n2(sum(x * sk[k] for k, x in sw.items())), n2(sum(x * sk[k] for k, x in sw.items()) * st)]
               for s, sw in w.items()]
    body = (f"<h3>{tr('Share of each skill per sector')}</h3><div class='tw'><table><tr><th>{tr('Position')}</th>{head}</tr>{rows}</table></div>"
            "<div class='f'>sector strength = Σ (skill × share × form part × stamina part × experience part × crowding)<br>"
            "rating = (sector strength^1.2 × constant × team spirit/confidence × coach × tactic) ÷ 4 + 1<br>"
            "constants: " + ' · '.join(f'{k} {v}' for k, v in const.items()) + "</div>"
            "<div class='g2'><div><h3>" + tr('Crowding') + "</h3>" + table(['Line', 'Each player'], crowd)
            + "</div><div><h3>" + tr('Experience') + "</h3><div class='mut'>"
            + tr('Adds 0.36 × (1 − 0.85^experience) rating levels per player, by his share of the sector '
                 '(×1 midfield and side defence, ×7/8 central defence and side attack, ×4/5 central attack).')
            + "</div><h3>HatStats</h3><div class='mut'>3 × (4 × midfield − 3) + Σ (4 × each defence and attack rating − 3)</div></div></div>"
            f"<h3>{tr('Worked example')}</h3><div class='mut'>{describe_player(p)} → {e(slot)} {tr('as')} {e(role)}; "
            f"form × stamina × experience = <b>{st:.3f}</b></div>"
            + table(['Sector', 'Skills × share', 'Raw', '× form/stamina/xp'], ex_rows, num=(2, 3)))
    return card('lineup', '7 · Lineup ratings', 'Every player adds a share of his skills to the sectors he plays in. The '
                'shares per position are below. The sector sums go through Hattrick’s rating formula, with team spirit, '
                'confidence, coach and tactic on top.', body)


# ── 8. Team spirit & confidence ────────────────────────────────────────────────────────────────────────────────
def sec_tstc(p):
    _c = H.get_team_spirit_multiplier(4.5)   # shown against composed = 1.00
    ts = [[f'{lv + 0.5:g}', e(H.TS_LEVELS[lv]), f'×{H.get_team_spirit_multiplier(lv + 0.5) / _c:.3f}'] for lv in range(1, 11)]
    tc = [[f'{lv + 0.5:g}', e(H.TC_LEVELS[lv]), f'×{H.get_team_confidence_multiplier(lv + 0.5):.3f}'] for lv in range(0, 10)]
    other = [['Home ground', f"midfield ×{H.LOCATION_MULTIPLIERS['Home']}"], ['Derby (away team)', f"midfield ×{H.LOCATION_MULTIPLIERS['Derby']}"],
             ['Match of the Season', f"midfield ×{H.ATTITUDE_MULTIPLIERS['MOTS (Match of the Season)']}"],
             ['Play It Cool', f"midfield ×{H.ATTITUDE_MULTIPLIERS['PIC (Play It Cool)']}"]]
    coach = [[k, f'×{v[0]}', f'×{v[1]}'] for k, v in H.COACH_MULTIPLIERS.items() if k in
             ('100% DEF', '50% DEF', 'Neutral Coach', '50% ATT', '100% ATT')]
    body = ("<div class='g2'><div><h3>" + tr('Team spirit → midfield') + "</h3>" + table(['Value', 'Level', 'Midfield'], ts, num=(0, 2))
            + "</div><div><h3>" + tr('Team confidence → attack') + "</h3>" + table(['Value', 'Level', 'Attack'], tc, num=(0, 2))
            + "</div></div><div class='f'>team spirit: (1 + 0.07 × (TS − 4.5))^1.2 (composed = 1.00) &nbsp;·&nbsp; confidence: 1.05^(TC − 4.5) (decent = 1.00)</div>"
            "<div class='g2'><div><h3>" + tr('Venue and attitude') + "</h3>" + table(['What', 'Effect'], other)
            + "</div><div><h3>" + tr('Coach') + "</h3>" + table(['Coach', 'Defence', 'Attack'], coach, num=(1, 2)) + "</div></div>")
    return card('tstc', '8 · Team spirit & confidence', 'Team spirit changes the midfield (about 7% per level), team '
                'confidence the attack (5% per level). Home ground, attitude and the coach’s style come on top.', body)


# ── 9. Tactics ─────────────────────────────────────────────────────────────────────────────────────────────────
def sec_tactics(p):
    mults = []
    for t in ('Normal', 'Counter', 'AIM', 'AOW', 'Creative', 'Long Shots'):
        m = H.get_tactic_mults(t)
        mults.append([t] + [f'×{x:.3f}' if abs(x - 1) > 1e-9 else '–' for x in m])
    ca = [[lv, f'{H.counter_pct_from_level(lv):.0%}'] for lv in range(8, 21, 2)]
    body = ("<h3>" + tr('Tactic effect on the ratings') + "</h3>"
            + table(['Tactic', 'Midfield', 'R def', 'C def', 'L def', 'R att', 'C att', 'L att'], mults)
            + "<div class='g2'><div><h3>" + tr('Where attacks go') + "</h3>"
            + table(['Tactic', 'Each wing', 'Centre'], [['Normal', '25%', '35%'], ['AIM (by level)', '25% × (1 − p)', '35% + 50% × p'],
                                                        ['AOW (by level)', '25% + 17.5% × p', '35% × (1 − p)']])
            + "<div class='mut'>p = " + tr('the share moved by the tactic level') + "</div></div><div><h3>"
            + tr('Counter attacks') + "</h3>" + table(['Tactic level', 'Missed chances that become counters'], ca, num=(0, 1))
            + "</div></div>")
    return card('tactics', '9 · Tactics', 'A tactic lowers some ratings in exchange for an effect: counter attacks, more '
                'attacks through the middle (AIM) or the wings (AOW), long shots.', body)


# ── 10. Score Predictor ────────────────────────────────────────────────────────────────────────────────────────
def sec_predictor(p):
    us = dict(MID=12.0, RD=13.0, CD=13.0, LD=13.0, RA=12.0, CA=13.0, LA=12.0, DIRSP=0, ISPOFF=10.0, ISPDEF=10.0)
    them = dict(MID=11.0, RD=12.0, CD=12.0, LD=12.0, RA=11.0, CA=12.0, LA=11.0, DIRSP=0, ISPOFF=10.0, ISPDEF=10.0)
    flags = {'AIM': 0, 'AOW': 0, 'PRESS': 0, 'CAPCT': 0.0, 'REDIR': None}
    res = H.calculate_expected_score(us, them, flags, dict(flags))
    w, d, l = H.poisson_win_draw_loss(res['goals_nl'], res['goals_o'])
    chances_us = 10 * 11.25 ** 3 / (11.25 ** 3 + 10.25 ** 3)
    body = ("<div class='f'>chances (10 per match) are shared by midfield: yours = 10 × (MID − 0.75)³ ÷ ((MID − 0.75)³ + (their MID − 0.75)³)<br>"
            "a chance becomes a goal with 0.92 × (att − 0.75)^3.5 ÷ ((att − 0.75)^3.5 + (def − 0.75)^3.5), per side (25% each wing, 35% centre)<br>"
            "+ set pieces, counter attacks and special events · win/draw/loss: Poisson on the expected goals</div>"
            f"<h3>{tr('Example')}</h3><div class='mut'>{tr('Your team: midfield 12, defence 13, attack 12–13 · opponent one level lower everywhere, normal tactics.')}</div>"
            f"<ol class='st'><li>{tr('Chances')}: 10 × 11.25³ ÷ (11.25³ + 10.25³) = <b>{chances_us:.2f}</b> {tr('of 10')}</li>"
            f"<li>{tr('Expected goals')}: <b>{res['goals_nl']:.2f}</b> – <b>{res['goals_o']:.2f}</b></li>"
            f"<li>{tr('Win / draw / loss')}: <b>{w:.0%}</b> / <b>{d:.0%}</b> / <b>{l:.0%}</b></li></ol>"
            + _predictor_extras(us, them, flags, res))
    return card('predictor', '10 · Score Predictor', 'Midfield decides how many chances each team gets; each chance is '
                'played against the matching defence. The expected goals then give the chances of a win, draw or loss.', body)


def _predictor_extras(us, them, flags, base):
    """Set pieces, PNF / central defenders and PDIM: what each adds, with the same example teams."""
    def goals(u=None, t=None):
        r = H.calculate_expected_score(dict(us, **(u or {})), dict(them, **(t or {})), flags, dict(flags))
        return r['goals_nl'], r['goals_o'], r
    sp_hi = goals({'ISPOFF': 14.0})
    sp_dir = goals({'DIRSP': 0.25})
    pnf0 = goals({'N_PNF': 1}, {'N_CD': 0})
    pnf2 = goals({'N_PNF': 1}, {'N_CD': 2})
    pnf3 = goals({'N_PNF': 2}, {'N_CD': 3})
    pdim = goals({'N_PDIM': 1})
    g0 = base['goals_nl']
    pnf_rows = [[f'{cd}', f"{H.PNF_BASE_BY_CD[cd]:.1%}", f"{H.PNF_BASE_BY_CD[cd] * 1.6:.1%}", f"{H.PNF_BASE_BY_CD[cd] * 2.0:.1%}"]
                for cd in range(4)]
    pdim_rows = [[n, f'{H.PDIM_CUT[n]:.1%}'] for n in range(1, 4)]
    return (
        f"<h3>{tr('Set pieces')}</h3>"
        f"<div class='plain'>{tr('Every normal chance can also become a set-piece goal. Two ratings decide how often: your indirect set-piece attack against their indirect set-piece defence, plus a small fixed share for direct free kicks and penalties.')}</div>"
        "<div class='f'>indirect SP attack = 0.5 × average scoring + 0.3 × average set pieces + 0.09 × the taker’s set pieces<br>"
        "indirect SP defence = 0.4 × average defending + 0.3 × average set pieces + 0.1 × keeper’s set pieces + 0.08 × keeper’s keeping<br>"
        "extra goal chance per normal chance = 0.1 × direct SP factor + 0.05 × (att − 0.75)^3.5 ÷ ((att − 0.75)^3.5 + (def − 0.75)^3.5)</div>"
        f"<div class='mut'>{tr('Averages over all 11 players on the pitch. In the example: SP attack 10 vs defence 10 gives')} "
        f"<b>{g0:.2f}</b> {tr('goals; SP attack 14 gives')} <b>{sp_hi[0]:.2f}</b>; {tr('a direct SP factor of 0.25 gives')} <b>{sp_dir[0]:.2f}</b>.</div>"
        f"<h3>{tr('Powerful forwards (PNF) and central defenders')}</h3>"
        f"<div class='plain'>{tr('A powerful normal forward can still score from a normal chance that was missed. How often depends on how many central defenders the opponent plays: every central defender makes it harder. Two or three PNFs add up, but not fully.')}</div>"
        + table(['Opponent central defenders', '1 PNF', '2 PNFs', '3 PNFs'], pnf_rows, num=(0, 1, 2, 3))
        + f"<div class='mut'>{tr('Share of your missed normal chances that a PNF still turns into a goal.')} "
        f"{tr('Example: 1 PNF against 0 central defenders')} <b>{pnf0[0]:.2f}</b> {tr('goals')} · {tr('against 2')} <b>{pnf2[0]:.2f}</b> · "
        f"{tr('2 PNFs against 3')} <b>{pnf3[0]:.2f}</b> ({tr('without PNF')}: {g0:.2f}).</div>"
        f"<h3>{tr('Powerful defensive inner midfielders (PDIM)')}</h3>"
        f"<div class='plain'>{tr('A powerful defensive inner midfielder stops a share of the opponent’s normal chances before they are played.')}</div>"
        + table(['PDIMs', 'Opponent’s normal chances stopped'], pdim_rows, num=(0, 1))
        + f"<div class='mut'>{tr('Example: with 1 PDIM the opponent scores')} <b>{pdim[1]:.2f}</b> {tr('instead of')} {base['goals_o']:.2f}.</div>"
        f"<h3>{tr('Counter attacks')}</h3><div class='plain'>{tr('Only the team with fewer chances counters: a share of the chances the opponent misses (by its counter-attack tactic level, see Tactics) becomes a counter chance for you, played by your attack against their defence like a normal chance.')}</div>")


# ── 11. Auto-Solver ────────────────────────────────────────────────────────────────────────────────────────────
def sec_solver(p, oc=None):
    if oc is not None and not (oc.get('counts') or {}).get('grid'):
        ex = f"<div class='mut'>{tr('No example for this player (keepers use the slower search, or nothing fitted).')}</div>"
    elif oc:
        c = oc.get('counts') or {}
        fo, st = _f(p.get('Vorm'), 6), _f(p.get('Conditie'), 7)
        days = int(_f(p.get('dag(en)')))
        gains = oc.get('gains') or {}
        g_txt = ' · '.join(f"{NAME[K5[int(i)]]} {g:+.2f}" for i, g in gains.items() if abs(g) >= 0.005) or tr('none')
        n_fin = c.get('final', oc.get('n', 0))
        ex = _solver_steps(p, oc, c, fo, st, days, g_txt, n_fin)
    else:
        ex = f"<div class='mut'>{tr('Calculating…')}</div>"
    body = (f"<div class='f'>{tr('Section 1 and 2: skills → TSI and wage.')}<br>{tr('Auto-Solver, backwards: Hattrick’s real TSI and wage → the skills (with decimals) that give exactly those numbers.')}</div>"
            f"<h3>{tr('Worked example')}</h3><div class='mut'>{describe_player(p)} — "
            f"{tr('only his TSI, wage, age, form, stamina, specialty, abroad and position are used, as if his skills were unknown')}</div>" + ex)
    return card('solver', '11 · Auto-Solver', 'The Auto-Solver uses the TSI and wage formulas backwards. Hattrick’s TSI and '
                'wage are exact and fixed; it counts every skill combination that gives exactly those numbers, shows the most '
                'likely one and fills in the hidden decimals so the TSI comes out exactly at Hattrick’s value.', body)


def _combo_tsi(p, lv, top=False):
    """TSI of whole levels lv with every hidden decimal (and form / stamina) at the bottom or the top of its level."""
    age = int(_f(p.get('Leeftijd'), 25))
    d = 0.99 if top else 0.0
    fo, st = _f(p.get('Vorm'), 6), _f(p.get('Conditie'), 7)
    st_top = min(st + 0.99, H.stamina_max(age))
    sk = [1.0] + [lv[k] + d for k in K5]
    return H.calculate_tsi_for_form(age, fo + d, st_top if top else st, *sk)


def _combo_wage(p, lv, sh, top=False):
    age = int(_f(p.get('Leeftijd'), 25))
    d = 0.99 if top else 0.0
    fx = 1.2 if int(_f(p.get('Foreign'))) == 1 else 1.0
    return H._tsi_wage_exact(age, p.get('Specialiteit') or 'None', 6, 7, 1.0, *[lv[k] + d for k in K5], sh)[1] * fx


def _solver_steps(p, oc, c, fo, st, days, g_txt, n_fin):
    real_t, real_w = _f(p.get('TSI')), _f(p.get('Loon'))
    lmin, lmax = oc.get('lv_min') or {}, oc.get('lv_max') or {}
    est = oc['est']
    main = max(K5, key=lambda k: est[k])
    lv = {k: int(est[k]) for k in K5}                    # the most likely whole levels
    up = dict(lv)                                       # more on the main skill until even its lowest TSI is too high
    for _ in range(6):
        up = dict(up, **{main: up[main] + 1})
        if _combo_tsi(p, up) > real_t:
            break
    dn = dict(lv, **{main: max(lv[main] - 1, 1)})       # one level less on the main skill
    sh = oc.get('sh', 3.5)
    lvtxt = lambda d: ' / '.join(f"{k} {d[k]}" for k in K5)
    t_lo, t_hi = _combo_tsi(p, lv), _combo_tsi(p, lv, True)
    u_lo = _combo_tsi(p, up)
    w_lo, w_hi = oc.get('w_lo', 0), oc.get('w_hi', 0)
    fx = 1.2 if int(_f(p.get('Foreign'))) == 1 else 1.0
    wd_hi = _combo_wage(p, dn, sh, True)
    prior = oc.get('_prior') or {}
    rp_n = oc.get('_prior_n')
    out = (f"<ol class='st'>"
           f"<li><b>{tr('The fixed answers')}</b>: TSI <b>{n0(real_t)}</b> · {tr('wage')} <b>€{n0(real_w)}</b>. "
           + tr('Hattrick calculated both from his real values, hidden decimals included, so they are exact and never change in the search. '
                'Also fixed: age, days since his birthday, form, stamina, specialty, abroad and his position. The position decides '
                'which real players he is compared with in step 5 and which skill he trained since his birthday in step 4.') + "</li>"
           f"<li><b>{tr('Every combination')}</b>: " + ' · '.join(f"{NAME[k]} {lmin.get(k, 1)}–{lmax.get(k, 20)}" for k in K5)
           + f" → <b>{n0(c.get('grid', 0))}</b> {tr('combinations of whole levels. Each one is tested against the two fixed answers.')}</li>"
           f"<li><b>{tr('TSI check')}</b> ({tr('formula of section 1')}): "
           + tr('for each combination the app calculates the lowest TSI (all decimals, form and stamina at the bottom of their level) '
                'and the highest (all at the top). Only combinations whose range contains his real TSI can be him.')
           + f"<div class='tw'><table><tr><th>{tr('Combination')}</th><th class='n'>{tr('Lowest TSI')}</th><th class='n'>{tr('Highest TSI')}</th><th></th></tr>"
           f"<tr><td>{lvtxt(lv)}</td><td class='n'>{n0(t_lo)}</td><td class='n'>{n0(t_hi)}</td><td>"
           + ("<span class='ok'>✓ " + tr('contains') + f" {n0(real_t)}</span>" if t_lo <= real_t <= t_hi else "–") + "</td></tr>"
           f"<tr><td>{lvtxt(up)}</td><td class='n'>{n0(u_lo)}</td><td class='n'>{n0(_combo_tsi(p, up, True))}</td><td>"
           + ("<span class='warn'>✗ " + tr('even the lowest is above his TSI') + "</span>" if u_lo > real_t else "✓") + "</td></tr></table></div>"
           f"→ <b>{n0(c.get('tsi', 0))}</b> {tr('of the combinations can give exactly his TSI')}.</li>"
           f"<li><b>{tr('Wage check')}</b> ({tr('formula of section 2')}): "
           + tr('his wage was set on his birthday') + f" ({days} {tr('days ago')}). "
           + tr('So his skills as they were on his birthday must earn his wage') + f": <b>€{n0(w_lo)} – €{n0(w_hi)}</b> "
           + f"({tr('his wage with a small margin')}{', ' + tr('incl. +20% abroad') if fx > 1 else ''}). "
           + tr('His birthday skills = today’s skills minus the training since then, or plus what ageing took')
           + f" ({g_txt})."
           + f"<br>{tr('Example')}: {lvtxt(dn)} {tr('earns at most')} €{n0(wd_hi)}"
           + (f" <span class='warn'>✗ {tr('too little for his wage')}</span>" if wd_hi < w_lo else '')
           + f" → <b>{n0(n_fin)}</b> {tr('combinations fit both TSI and wage')}.</li>"
           f"<li><b>{tr('Weighing')}</b>: "
           + tr('all of these give exactly his TSI and wage, so the app weighs them: combinations that look like the average real player '
                'of his position and age count more.')
           + (f" {tr('Average real')} {e(p.get('Positie') or '')} ({rp_n} {tr('players in the Reference database')}): "
              + ' · '.join(f"{NAME[k]} {prior[k]:.1f}" for k in K5) if prior and rp_n else
              (f" {tr('Profile used')}: " + ' · '.join(f"{NAME[k]} {prior[k]:.1f}" for k in K5) if prior else ''))
           + f"<br>{tr('Weighed average of all these combinations')}: " + ' · '.join(f"{NAME[k]} <b>{est[k]:.2f}</b>" for k in K5)
           + f"<br><span class='mut'>{tr('8 in 10 of the weighed combinations lie within')}: "
           + ' · '.join(f"{NAME[k]} {oc['lo'][k]}–{oc['hi'][k]}" for k in K5) + "</span></li>"
           + _solver_check(p, oc) + "</ol>"
           f"<div class='plain'><b>{tr('Mono or multi?')}</b> "
           + tr('All {n} combinations give exactly his TSI and wage, so TSI and wage alone can’t tell a mono-skiller from a multi-skiller with the same numbers. That is why the Auto-Solver also shows options 1–3 with other spreads of the skills.').replace('{n}', n0(n_fin)) + "</div>")
    return out


def _solver_check(p, oc):
    b = oc.get('_build')
    if not b or 'Calc_TSI' not in b:
        return ''
    real_t, real_w = _f(p.get('TSI')), _f(p.get('Loon'))
    return (f"<li><b>{tr('The answer (All Combos)')}</b>: {tr('from that average the app sets the hidden decimals so the TSI lands exactly on Hattrick’s')}: "
            + ' · '.join(f"{NAME[k]} <b>{b[k]:.2f}</b>" for k in K5)
            + f" · form <b>{b.get('Vorm', 0):.2f}</b> · stamina <b>{b.get('Cond', 0):.2f}</b><br>"
            f"{tr('TSI formula (section 1) with these values')}: <b>{n0(b['Calc_TSI'])}</b> = Hattrick <b>{n0(real_t)}</b> "
            + ("<span class='ok'>✓</span>" if real_t and abs(b['Calc_TSI'] - real_t) < 1 else '')
            + f"<br>{tr('Wage formula (section 2) with these values, today')}: <b>€{n0(b['Calc_Wage'])}</b> · Hattrick <b>€{n0(real_w)}</b> "
            f"<span class='mut'>({tr('his wage was set on his birthday; training or ageing since then explains the difference')})</span></li>")


def solver_example(p):
    age = int(_f(p.get('Leeftijd'), 25))
    pos = H.normalize_position(p.get('Positie') or 'NFW')
    if pos == 'K':
        return None
    try:
        from richtskills_data import estimate_age_richtskills
        import ht_extras as HX
        from data_layer import get_reference_players_df
        prof = estimate_age_richtskills(age, p.get('Specialiteit') or 'None').get(pos) or {}
        rp = HX.real_profile(get_reference_players_df(), pos, age)
        prior = {k: rp[k] for k in K5} if rp else H.nt_outcome_prior(prof, pos, age)
        prior_n = rp['n'] if rp else None
        sh = _f(p.get('SH'), 0) + 0.5 if _f(p.get('SH'), 0) else H.sh_fallback_for(pos, age, int(_f(p.get('dag(en)'))),
                                                                                    p.get('Specialiteit') or 'None')
        oc = H.enumerate_outcomes(_f(p.get('TSI')), _f(p.get('Loon')), age, int(_f(p.get('dag(en)'))),
                                  p.get('Specialiteit') or 'None', _f(p.get('Vorm'), 6), _f(p.get('Conditie'), 7), pos,
                                  int(_f(p.get('Foreign'))) == 1, prior, None, sh, None, list(H.POS_TRAINING.get(pos, ('SC',)))[:1])
        if oc:
            oc['_prior'], oc['_prior_n'] = dict(prior), prior_n
            try:   # the most likely build with decimals, and the TSI / wage the formulas of sections 1-2 give for it
                b = H.outcome_build(oc, _f(p.get('TSI')), age, int(_f(p.get('dag(en)'))), p.get('Specialiteit') or 'None',
                                    _f(p.get('Vorm'), 6), _f(p.get('Conditie'), 7), pos, sh=oc.get('sh', sh),
                                    is_foreign=int(_f(p.get('Foreign'))) == 1)
                oc['_build'] = {k: float(b[k]) for k in K5 + ['Vorm', 'Cond', 'Calc_TSI', 'Calc_Wage'] if k in b}
            except Exception:
                pass
        return oc
    except Exception:
        return None


# ── 12. Positions ──────────────────────────────────────────────────────────────────────────────────────────────
def sec_positions(p):
    sk = {k: _f(p.get(k), 1.0) for k in K6}
    v = [sk[k] for k in K5]
    nv = sum(a * a for a in v) ** 0.5
    scores = []
    for pos, b in H.RICHTSKILLS_29.items():
        if pos == 'K':
            continue
        bb = [b['DE'], b['PM'], b['WI'], b['Pas'], b['SC']]
        nb = sum(c * c for c in bb) ** 0.5
        if nv and nb:
            scores.append((sum(a * c for a, c in zip(v, bb)) / (nv * nb), pos))
    scores.sort(reverse=True)
    picked = H.infer_position_from_skills(*[sk[k] for k in K6], spec=p.get('Specialiteit'), sh=_f(p.get('SH'), 1))
    rows = [[e(pos), f'{s:.4f}'] for s, pos in scores[:5]]
    body = ("<ol class='st'><li>" + tr('Keeper: keeper skill 8+ and higher than every other skill.') + "</li><li>"
            + tr('Otherwise: the position whose target shape (at 29) looks most like his skills (the angle between the two '
                 'lists of skills: 1.0000 = the same shape).') + "</li><li>"
            + tr('Inner midfield on top: balanced with more defending than scoring = NIM, more scoring = OIM. A wing back '
                 'with low set pieces is a normal wing back (NWB), not SHWB.') + "</li></ol>"
            f"<h3>{tr('Worked example')}</h3><div class='mut'>{describe_player(p)}</div>"
            + table(['Position', 'Shape match'], rows, num=(1,))
            + f"<div class='res'><div class='pill'>{tr('Position from his skills')} <b>{e(picked)}</b></div>"
            f"<div class='pill'>{tr('Stored')} <b>{e(p.get('Positie') or '–')}</b></div></div>")
    return card('positions', '12 · Positions', 'When a file has no position, the app picks one from the skills.', body)


def all_sections(p, full=False, oc=None):
    return (sec_tsi(p) + sec_wage(p, full) + sec_age(p) + sec_form(p) + sec_training(p) + sec_htms(p) + sec_lineup(p, full)
            + sec_tstc(p) + sec_tactics(p) + sec_predictor(p) + sec_solver(p, oc) + sec_positions(p))


# ── The page ───────────────────────────────────────────────────────────────────────────────────────────────────
def _roster(user):
    try:
        from data_layer import load_user_db
        df = load_user_db(user)
        if df is None or df.empty:
            return []
        rows = df.to_dict('records')
        return [r for r in rows if _f(r.get('TSI')) > 0 and any(_f(r.get(k)) > 0 for k in K5)]
    except Exception:
        return []


@ui.page('/how-it-works')
def howto_page():
    apply_theme()
    user = require_login()
    if not user:
        return
    players = _roster(user)
    if not players:
        players = [dict(H.DEFAULT_EXAMPLE_PLAYER, Foreign=0)]
    names = [str(r.get('Speler')) for r in players]
    # starts with Ciężkowski when he is in the roster (the agreed example player), else the first player
    _def = next((n for n in names if 'ciężkowski' in n.lower() or 'ciezkowski' in n.lower()), names[0])
    state = {'name': _def, 'full': False, 'oc': {}}

    ui.add_head_html(CSS)
    with ui.column().classes('w-full max-w-6xl mx-auto p-4 gap-3'):
        # 3.0 header: the page name as the title in the Tooltrick colours (as on every page)
        from shell import page_header, PAGE_INFO
        PAGE_INFO.setdefault('/how-it-works', ('📐', 'How Tooltrick calculates',
                                               'Every formula and table the app uses, step by step, with your own player as the example.'))
        with page_header('/how-it-works'):
            ui.button('← ' + tr('Back to Tooltrick'), on_click=lambda: ui.navigate.to('/')).props('outline no-caps')
        ui.label(tr('Sources') + ': ' + ' · '.join([SOURCE, 'NLD Score Predictor', 'NLD HT Predictor', 'NLD TC / TS Predictor'])) \
            .classes('text-xs hw-src-top').style('color:#D8B25F;')
        with ui.row().classes('w-full items-center gap-3'):
            sel = ui.select(names, value=state['name'], label=tr('Example player (your roster)'), with_input=True) \
                .classes('min-w-[280px]')
            full_sw = ui.switch(tr('Full tables'), value=False).props('dense')
        ui.html('<div class="hw" style="display:flex;flex-wrap:wrap;gap:8px">' + ''.join(
            f'<a href="#{sid}" class="hw-tab" style="background:var(--tt-oinner2,#1B2230);border:1px solid #2E3A4E;color:var(--tt-tx,#DFE6EE);text-decoration:none;'
            f'padding:5px 12px;border-radius:999px;font-size:13px">{e(tr(t))}</a>' for sid, t in SECTIONS) + '</div>').classes('w-full')

        @ui.refreshable
        def body():
            p = next((r for r in players if str(r.get('Speler')) == state['name']), players[0])
            ui.html('<div class="hw">' + all_sections(p, state['full'], state['oc'].get(state['name'])) + '</div>').classes('w-full')

        body()

        async def load_solver():
            name = state['name']
            if name in state['oc']:
                return
            p = next((r for r in players if str(r.get('Speler')) == name), players[0])
            oc = await run.io_bound(solver_example, p)
            state['oc'][name] = oc or {'counts': {}, 'n': 0, 'est': {k: 0 for k in K5}, 'lo': {k: 0 for k in K5},
                                       'hi': {k: 0 for k in K5}}
            if state['name'] == name:
                body.refresh()

        def on_player(ev):
            state['name'] = ev.value or names[0]
            body.refresh()
            ui.timer(0.1, load_solver, once=True)

        def on_full(ev):
            state['full'] = bool(ev.value)
            body.refresh()

        sel.on_value_change(on_player)
        full_sw.on_value_change(on_full)
        ui.timer(0.2, load_solver, once=True)