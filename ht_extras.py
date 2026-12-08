# ==============================================================================
# Extra knowledge for All Combos (enumerate_outcomes' logw_fn / extra_filter):
#   1. trained skills in the order you pick them (up to 4), as a strong preference
#   2. "spare levels" options: one build per skill you did not pick
#   3. team shape: how your known players are built, for a player whose training is unknown
#   4. match ratings (pasted from Hattrick): which builds explain his star ratings
# Tested on AFRN (12), a Dutch club (8) and a senior team (14) with real skills (other-skill error, levels):
#   order picked (3-4 skills)     0.66/0.34/0.55 -> 0.46/0.28/0.39  (vs the 'halfway' training template)
#   right spare option (3 picked) 0.58/0.28/0.48 -> 0.33/0.14/0.40
#   team shape, training unknown  2.43/2.12/2.08 -> 1.45/0.35/0.85  (vs the NT / age template)
#   match history, main skill only (10 players, held out)       1.99 -> 1.29
# ==============================================================================
import numpy as np

SKILLS = ['DE', 'PM', 'WI', 'Pas', 'SC']           # = ht_engine.OUTCOME_SKILLS
_TSI_W = np.array([1.034, 1.031, 0.826, 1.035, 1.038])

# ---------------------------------------------------------------- 1. picked training order
ORDER_SLACK = 0.5     # how hard 'second <= main' etc. is kept (levels); 0.5 = strong preference, not a hard rule


def training_prior4(trained, profile, pos_code, age, own=None):
    """training_outcome_prior for the first 3 of up to 4 trained skills."""
    from ht_engine import training_outcome_prior
    tr = [t for t in dict.fromkeys(trained or []) if t in SKILLS][:4]
    prior, sd = training_outcome_prior(tr[:3], profile, pos_code, age, own)
    # a 4th skill gets no level of its own (tested: a 'halfway' level for it made AFRN 0.46 -> 0.57); it only
    # takes part in the order (ordered_logw): above every skill you did not pick, below the 3rd
    return prior, sd


def ordered_logw(trained):
    """'The picked skills are his highest, in this order' (soft; added on top of the template)."""
    tr = [t for t in dict.fromkeys(trained or []) if t in SKILLS][:4]
    idx = [SKILLS.index(k) for k in tr]
    rest = [SKILLS.index(k) for k in SKILLS if k not in tr]

    def f(x):
        out = np.zeros(len(x))
        for a, b in zip(idx, idx[1:]):
            out -= 0.5 * (np.maximum(0, x[:, b] - x[:, a]) / ORDER_SLACK) ** 2
        if idx and rest:
            out -= 0.5 * (np.maximum(0, x[:, rest].max(1) - x[:, idx[-1]]) / ORDER_SLACK) ** 2
        return out
    return f


FLAT_SD = {k: 50.0 for k in SKILLS}    # 'no template': used when the team shape decides alone


# ---------------------------------------------------------------- 2. spare-level options
def spare_filter(trained, skill):
    """Combinations where `skill` is clearly (1+ level) the highest of the skills you did not pick."""
    rest = [k for k in SKILLS if k not in (trained or [])]
    ix = SKILLS.index(skill)
    oth = [SKILLS.index(k) for k in rest if k != skill]

    def f(lv):
        if not oth:
            return np.ones(len(lv), bool)
        return np.all(lv[:, [ix]] >= lv[:, oth] + 1, axis=1)
    return f


def spare_skills(trained):
    return [k for k in SKILLS if k not in (trained or [])]


# ---------------------------------------------------------------- 3. team shape
def team_shape(players, min_players=4):
    """players: [{skill: whole level}] (your players with real levels). Per main skill (and 'all'): each other
    skill as a share of the main skill -> {main: {skill: (mean, spread)}}, or {} with too few players."""
    pl = [p for p in players if all(k in p for k in SKILLS)]
    if len(pl) < min_players:
        return {}
    out = {}
    for key in SKILLS + ['all']:
        use = [p for p in pl if key == 'all' or max(SKILLS, key=lambda k: p[k]) == key]
        if len(use) < 2:
            continue
        sh = {}
        for k in SKILLS:
            v = [(p[k] + .5) / (p[max(SKILLS, key=lambda q: p[q])] + .5) for p in use
                 if max(SKILLS, key=lambda q: p[q]) != k]
            if v:
                sh[k] = (float(np.mean(v)), max(0.05, float(np.std(v))))
        out[key] = sh
    return out


def shape_logw(main, shape):
    """Builds that look like the team shape for this main skill."""
    sh = shape.get(main) or shape.get('all') or {}
    mi = SKILLS.index(main)

    def f(x):
        m = x[:, mi]
        out = np.zeros(len(x))
        for i, k in enumerate(SKILLS):
            if i == mi:
                continue
            a, s = sh.get(k, (0.3, 0.15))
            out -= 0.5 * ((x[:, i] - a * m) / np.maximum(s * m, 0.8)) ** 2
        return out
    return f


# ---------------------------------------------------------------- 4. match ratings
# stars = A * sector-weighted skills * ((form - 0.5) / 7) ** 0.45 + XP * log10(experience) + OFFSET[position]
# fitted on 243 ratings of 10 players with real skills (sd 0.46 per match; held out per player 0.52)
RATING_A, RATING_XP, RATING_FORM_EXP = 0.3197, 1.873, 0.45
RATING_OFFSET = {'NCD': -1.728, 'NFW': -2.857, 'NIM': -2.265, 'NW': -1.566, 'NWB': -2.062}
RATING_SD_MATCH = 0.52
RATING_SYS = {'history': 0.30, 'table': 0.60}     # extra margin: other teams' tactics / orders
_RW_KEY = {'NCD': 'mCD', 'NIM': 'mNIM', 'NFW': 'mNFW', 'NW': 'lNW', 'NWB': 'lNWB'}


def _sector_sum(x, pos, loy, gk=1.0, sh=3.0):
    from role_weights import ROLE_SECTOR_WEIGHTS as RW
    s = 0.0
    for sec, ws in RW[_RW_KEY[pos]].items():
        for k, w in ws.items():
            v = x[:, SKILLS.index(k)] if k in SKILLS else ({'GK': gk, 'SH': sh}[k] + 0.5)
            s = s + w * (v + loy)
    return s


def predict_stars(x, pos, form, xp, loy, gk=1.0, sh=3.0):
    return (RATING_A * _sector_sum(x, pos, loy / 20.0, gk, sh) * ((form - 0.5) / 7) ** RATING_FORM_EXP
            + RATING_XP * np.log10(max(xp or 1, 1)) + RATING_OFFSET[pos])


def _then(x, trained, tsi_now, form_now, tsi_then, form_then):
    """Skills (N,5) as they were in an earlier match: the trained skills scaled back so his TSI then fits."""
    gi = [SKILLS.index(k) for k in (trained or [])[:2] if k in SKILLS] or [int(np.argmax(x[0]))]
    s_all = ((np.maximum(x, 1) - 1) ** 3) * _TSI_W
    s_now = s_all.sum(1)
    s_tr = s_all[:, gi].sum(1)
    ratio = np.sqrt(tsi_then / tsi_now) * ((form_now - 1) / max(form_then - 1, 0.5)) ** 0.25
    g = np.clip((ratio * s_now - (s_now - s_tr)) / np.maximum(s_tr, 1e-6), 0.05, 1.3) ** (1 / 3)
    xt = x.copy()
    xt[:, gi] = 1 + (x[:, gi] - 1) * g[:, None]
    return xt


def ratings_logw(ratings, trained, tsi_now, form_now, gk=1.0, sh=3.0, last=14):
    """ratings: {'kind': 'history', 'matches': [...]} or {'kind': 'table', 'player': {...}}.
    Returns logw(x) or None when there is nothing usable (keepers, unknown positions)."""
    if not ratings:
        return None
    kind = ratings.get('kind')
    sys_ = RATING_SYS.get(kind, 0.6)
    groups = []
    if kind == 'history':
        ms = [m for m in ratings.get('matches', []) if not m.get('mixed') and m['pos'] in RATING_OFFSET][:last]
        if not ms:
            return None

        def f(x):
            per = {}
            for m in ms:
                xt = _then(x, trained, tsi_now, form_now, m['tsi'], m['form'] or form_now)
                pred = predict_stars(xt, m['pos'], m['form'] or form_now, m['xp'], m['loy'] or 20, gk, sh)
                per.setdefault(m['pos'], []).append(m['stars'] - pred)
            out = np.zeros(len(x))
            for res in per.values():
                r = np.mean(res, axis=0)
                out -= 0.5 * r ** 2 / (RATING_SD_MATCH ** 2 / len(res) + sys_ ** 2)
            return out
        return f
    if kind == 'table':
        pl = ratings.get('player') or {}
        rows = [(q, v) for q, v in (pl.get('pos') or {}).items() if q in RATING_OFFSET and v['minutes'] >= 45]
        if not rows:
            return None
        form, xp, loy = pl.get('form') or form_now, pl.get('xp') or 1, pl.get('loy') or 20

        def f(x):
            out = np.zeros(len(x))
            for q, v in rows:
                pred = predict_stars(x, q, form, xp, loy, gk, sh)
                out -= 0.5 * (v['avg'] - pred) ** 2 / (RATING_SD_MATCH ** 2 / v['matches'] + sys_ ** 2)
            return out
        return f
    return None


def ratings_summary(ratings, last=14):
    """[(order, matches used, avg stars, max stars)] for the 'found' panel."""
    if not ratings:
        return []
    if ratings.get('kind') == 'history':
        ms = [m for m in ratings.get('matches', []) if not m.get('mixed')][:last]
        per = {}
        for m in ms:
            per.setdefault(m['pos'], []).append(m['stars'])
        return [(q, len(v), float(np.mean(v)), max(v)) for q, v in per.items()]
    pl = ratings.get('player') or {}
    return [(q, v['matches'], v['avg'], v['max']) for q, v in (pl.get('pos') or {}).items()]


def combine(*fns):
    fns = [f for f in fns if f is not None]
    if not fns:
        return None

    def f(x):
        return sum(fn(x) for fn in fns)
    return f


# Defenders: the average real player alone pulls an unusual one (Calvin Klein, WB: winger 17, scoring 1) towards
# winger 13. A mix lets his TSI + wage choose: half the real player, a quarter the target skills, a quarter "the
# target's key skills (12+) with the real player's other skills". The combination that explains TSI + wage best
# wins. Tested per position (up to 150 real players each, levels off now -> mixed): NWB 1.55 -> 1.52, SHWB 2.05 ->
# 2.02, OCD 1.15 -> 1.14, CAD 2.56 -> 2.51, PDIM 0.93 -> 0.93, OIM-Q 1.12 -> 1.12, OIM-H 1.24 -> 1.22, NW 1.41 -> 1.37,
# NFW 1.39 -> 1.35, PNF 1.16 -> 1.16, DFW 1.59 -> 1.59 (DE/PM/WI/PS 1.44 -> 1.41); Calvin's DE/PM/WI/PS 0.74 -> 0.24.
# Left out: NCD 2.42 -> 2.43, NIM 1.43 -> 1.43, WTM 1.50 -> 1.61 (worse), TDFW (too few real players to test).
MIX_PRIOR_POS = ('NWB', 'SHWB', 'OCD', 'CAD', 'PDIM', 'OIM-Q', 'OIM-H', 'NW', 'NFW', 'PNF', 'DFW')
MIX_KEY_LEVEL = 12.0


def mix_prior_parts(real, target):
    """[(prior, weight)] next to the real-player prior (which keeps the other half)."""
    key = {k: (target[k] if float(target[k]) >= MIX_KEY_LEVEL else real[k]) for k in real}
    return [(key, 0.25), (dict(target), 0.25)]


def prior_mix_logw(base, parts, sd=None):
    """Extra log weight that turns the Gaussian prior around `base` into a mix with `parts` ([(prior, weight)])."""
    import numpy as np
    from ht_engine import OUTCOME_SKILLS, OUTCOME_PRIOR_SD
    sd = float(sd or OUTCOME_PRIOR_SD)
    b = np.array([float(base[s]) for s in OUTCOME_SKILLS])
    ps = [(np.array([float(p[s]) for s in OUTCOME_SKILLS]), float(w)) for p, w in parts]
    w0 = max(1e-6, 1.0 - sum(w for _, w in ps))

    def f(x):
        x = np.asarray(x, dtype=float)
        lb = -0.5 * (((x - b) / sd) ** 2).sum(1)
        terms = [np.log(w0) + lb] + [np.log(w) - 0.5 * (((x - p) / sd) ** 2).sum(1) for p, w in ps]
        return np.logaddexp.reduce(np.vstack(terms), axis=0) - lb
    return f


# ---------------------------------------------------------------- 5. TSI history: his hidden form
# Hattrick shows form as a whole level, but TSI uses the hidden value (5 = 5.00-5.99): one TSI can be ~5% off what
# the skills give at "5.5". Several TSIs since the birthday (skills about the same, other forms) average that out.
def hidden_form(points, age, form_now, stam_now, trained=False):
    """points: [dict(tsi, form, stam)] since his last birthday, newest first (today's included).
    Returns dict(form, lo, hi, n, index=[...]) or None with fewer than 3 points."""
    from ht_engine import stamina_middle
    pts = [p for p in points if p.get('tsi') and p.get('form') and p.get('stam')]
    if len(pts) < 3:
        return None
    fm = lambda f: min(float(f) + 0.5, 8.0)
    idx = [(p['tsi'] / (np.sqrt(fm(p['form']) - 1) * np.sqrt(stamina_middle(p['stam'], age) - 1))) ** 0.5
           for p in pts]
    s_now = (pts[0]['tsi'] / (np.sqrt(fm(form_now) - 1) * np.sqrt(stamina_middle(stam_now, age) - 1))) ** 0.5
    s_avg = float(np.mean(idx))
    f_eff = 1 + (fm(form_now) - 1) * (s_now / s_avg) ** 4
    f0 = float(int(form_now))
    half = HIDDEN_FORM_HALF * (1.6 if trained else 1.0)
    lo, hi = max(f0, f_eff - half), min(f0 + 0.99, f_eff + half)
    if lo >= hi:            # outside his displayed level: skills changed; keep the edge it points to
        lo, hi = (f0, f0 + 2 * half) if f_eff < f0 else (f0 + 0.99 - 2 * half, f0 + 0.99)
    return dict(form=float(min(max(f_eff, f0), f0 + 0.99)), lo=float(lo), hi=float(hi), n=len(pts),
                index=[float(v) for v in idx], s_now=float(s_now), s_avg=s_avg)


HIDDEN_FORM_HALF = 0.25


def tracker_summary(info, tsi_now=None):
    """Hattrick Portal history (ht_paste.parse_portal) -> what the solver uses:
    dict(points=[...since the birthday...], hf=hidden_form(...) or None, stable=bool, w_lo_frac=float or None,
         rows=[dict(date, form, stam, tsi, salary, index, since)]) or None.
    Seniors (28+) only use it: their skills don't grow, so TSIs since the birthday differ only by form/stamina
    (and some ageing). Tested (14 seniors, simulated history): hidden form off 0.23 -> 0.14 of a level,
    other skills 1.34 -> 1.32 levels off (small: TSI can't tell the other skills apart)."""
    import datetime as dt
    from ht_engine import stamina_middle
    h = [r for r in (info or {}).get('history') or [] if r.get('tsi') and r.get('form') and r.get('stam')]
    age, days = info.get('age'), info.get('days')
    if not h or age is None or days is None:
        return None
    upd = info.get('updated') or h[0]['date']
    bday = upd - dt.timedelta(days=int(days)) if upd else None
    fm = lambda f: min(float(f) + 0.5, 8.0)
    rows = []
    for r in h:
        since = bool(bday and r['date'] and r['date'] > bday)
        a_r = int(age) if since or not bday else int(age) - 1          # TSI's age factor changed on the birthday
        agef = max(0.125, 1 - 0.125 * (a_r - 27)) if a_r > 27 else 1.0
        idx = (r['tsi'] / (np.sqrt(fm(r['form']) - 1) * np.sqrt(stamina_middle(r['stam'], a_r) - 1) * agef)) ** 0.5
        rows.append(dict(r, index=float(idx), since=since))
    base = next((r['index'] for r in reversed(rows) if r['since']), rows[-1]['index'])
    for r in rows:
        r['rel'] = r['index'] / base * 100     # 100 = his skills at the first update after the birthday
    pts = [dict(tsi=r['tsi'], form=r['form'], stam=r['stam']) for r in rows if r['since']]
    if tsi_now and pts and round(pts[0]['tsi']) != round(float(tsi_now)):
        pts = []        # the page is older than the TSI you entered: don't mix them
    out = dict(rows=rows, points=pts, hf=None, stable=None, w_lo_frac=None, birthday=bday)
    if int(age) < 28 or int(age) > 35 or len(pts) < 3:
        return out
    out['hf'] = hidden_form(pts, int(age), pts[0]['form'], pts[0]['stam'])
    ix = [r['index'] for r in rows if r['since']][::-1]          # oldest first
    half = len(ix) // 2
    drop = 1 - np.mean(ix[half:]) / np.mean(ix[:half]) if half else 0.0
    out['drop'] = float(drop)
    out['stable'] = bool(drop < 0.03)
    if out['stable']:
        out['w_lo_frac'] = 0.985     # skills about the same since the birthday: today's wage ~ his actual wage
    return out


# ---------------------------------------------------------------- 6. salary history (Salaries tab of his page)
# Hattrick sets the wage on each birthday from his skills that day. Per season: how much of a full season of main-skill
# training shows up in his wage (training speed as in the Training planner). What didn't go into the main skill went
# into other skills -> a rough level for his second skill. A wage that stays exactly the same means nothing changed
# (not trained), so that season adds nothing. Only seasons up to 27 count for training; up to 35 for the trend.
SALARY_MAX_AGE = 35


def salary_hint(wages, spec='None', sh=None, main='PM'):
    """wages {age: wage on that birthday (without the abroad bonus)} -> dict(shares={age: share of the season on the
    main skill}, missing=levels of main training that went elsewhere, second=2nd skill if one skill got it all,
    second2=each if two skills shared it, main_level={age: main skill (if his wage were only that skill)},
    trend={age: wage without the age factor}) or None with fewer than 3 usable birthdays."""
    from ht_engine import lookup_wage, skill_at_age
    W = {int(a): float(w) for a, w in (wages or {}).items() if 17 <= int(a) <= SALARY_MAX_AGE and w}
    if len(W) < 3:
        return None
    k = (1.10 if spec and str(spec) not in ('None', 'nan', '') else 1.0) * (1 + 0.0025 * float(sh or 0))
    tr = {'DE': 'Defending', 'PM': 'Playmaking', 'SC': 'Scoring', 'WI': 'Winger (crossing)', 'Pas': 'Passing'}.get(main, 'Playmaking')

    def inv(w):
        lo, hi = 0.0, 25.0
        for _ in range(50):
            m = (lo + hi) / 2
            lo, hi = (m, hi) if 250 + lookup_wage(m, main if main in ('DE', 'PM', 'SC', 'WI', 'Pas') else 'PM') < w else (lo, m)
        return lo
    agef = lambda a: max(0.1, 1 - 0.1 * (a - 28)) if a > 28 else 1.0
    ages = sorted(W)
    L = {a: inv(W[a] / agef(a) / k) for a in ages}
    shares, sec1, sec2, missing = {}, 4.5, 4.5, 0.0
    for a in ages:
        if a >= 28 or a + 1 not in W:
            continue
        act, full = L[a + 1] - L[a], skill_at_age(a + 1, 0, a, 0, L[a], tr) - L[a]
        if full <= 0:
            continue
        share = max(0.0, min(1.0, act / full))
        rest = 0.0 if W[a + 1] == W[a] else 1.0 - share
        shares[a] = share if W[a + 1] != W[a] else 0.0
        missing += full * rest
        if rest > 0.02:
            sec1 = skill_at_age(a + 1, 0, a, 0, sec1, 'Passing', share=rest)
            sec2 = skill_at_age(a + 1, 0, a, 0, sec2, 'Passing', share=rest / 2)
    return dict(shares=shares, missing=float(missing), second=float(sec1), second2=float(sec2), main_level=L,
                trend={a: W[a] / agef(a) for a in ages if a >= 27}, untrained=[a for a in ages if a + 1 in W and W[a + 1] == W[a] and a < 28])


def salary_budget_logw(wages, main, spec='None', age=None, base=4.5, sd=0.5):
    """Soft hint for the "Spare levels mostly in ..." options: the training that the salary history says did not go into
    his main skill went into his other skills. The time needed to train his top secondary (one skill under 28; the top two
    from 28 on, since seniors spread it) from about 4.5 should match it. Tested on 14 players with real skills, the right
    option: other skills 1.36 -> 1.08 levels off (under 28: 0.98 -> 0.80, 28+: 1.74 -> 1.35)."""
    from ht_engine import lookup_wage, skill_at_age
    W = {int(a): float(w) for a, w in (wages or {}).items() if 17 <= int(a) <= SALARY_MAX_AGE and w}
    if len(W) < 3 or main not in SKILLS:
        return None, 0.0
    k = 1.10 if spec and str(spec) not in ('None', 'nan', '') else 1.0
    tr = {'DE': 'Defending', 'PM': 'Playmaking', 'SC': 'Scoring', 'WI': 'Winger (crossing)', 'Pas': 'Passing'}[main]

    def inv(w):
        lo, hi = 0.0, 25.0
        for _ in range(50):
            m = (lo + hi) / 2
            lo, hi = (m, hi) if 250 + lookup_wage(m, main) < w else (lo, m)
        return lo
    agef = lambda a: max(0.1, 1 - 0.1 * (a - 28)) if a > 28 else 1.0
    ages = sorted(W)
    L = {a: inv(W[a] / agef(a) / k) for a in ages}
    off = []
    for a in ages:
        if a > 27 or a + 1 not in W:
            continue
        act, full = L[a + 1] - L[a], skill_at_age(a + 1, 0, a, 0, L[a], tr) - L[a]
        f = 0.0 if W[a + 1] == W[a] else float(min(max(1 - act / max(full, 1e-6), 0), 1))
        off.append((a, f))
    A = sum(f for _, f in off)
    if not off:
        return None, 0.0
    a0 = int(round(sum(a * f for a, f in off) / A)) if A > 0.05 else 21
    lev, tot, xs, ts = base, 0.0, [base], [0.0]
    for _ in range(80):
        lev = skill_at_age(a0 + 1, 0, a0, 0, lev, 'Passing', share=0.25)
        tot += 0.25
        xs.append(lev)
        ts.append(tot)
        if lev > 21:
            break
    xs, ts = np.array(xs), np.array(ts)
    mi = SKILLS.index(main)
    oth = [i for i in range(5) if i != mi]
    top = 1 if (age is None or int(age) < 28) else 2

    def f(x):
        o = np.sort(x[:, oth], axis=1)[:, ::-1]
        T = sum(np.interp(np.maximum(o[:, j], base), xs, ts) for j in range(top))
        return -0.5 * ((T - A) / sd) ** 2
    return f, float(A)


# ---------------------------------------------------------------- 6. which second skill (Other players)
# TSI + wage can't tell which skill is his second one (tested on 36 real players: picking the best fit was right
# 11% of the time, the usual training for the position 61%). How players are really built can: the Reference DB.
# Per position + highest skill: how often each skill is the second highest. Fallback when the Reference DB has
# too few players (counted from 2,357 Reference DB players with real levels, Oct 2026).
SEC_FREQ_DEFAULT = {'CAD|DE': (72, {'PM': 0.181, 'Pas': 0.75, 'SC': 0.056, 'WI': 0.014}),
 'DFW|PM': (110, {'Pas': 0.782, 'SC': 0.173, 'WI': 0.045}),
 'DFW|Pas': (27, {'PM': 0.667, 'SC': 0.259, 'WI': 0.074}),
 'DFW|SC': (38, {'PM': 0.447, 'Pas': 0.553}),
 'K|DE': (77, {'PM': 0.558, 'Pas': 0.169, 'SC': 0.078, 'WI': 0.195}),
 'NCD|DE': (247, {'PM': 0.927, 'Pas': 0.061, 'SC': 0.012}),
 'NFW|PM': (10, {'SC': 0.7, 'WI': 0.3}),
 'NFW|SC': (159, {'DE': 0.038, 'PM': 0.239, 'Pas': 0.579, 'WI': 0.145}),
 'NFW|WI': (12, {'PM': 0.25, 'Pas': 0.25, 'SC': 0.5}),
 'NIM|DE': (36, {'PM': 0.917, 'Pas': 0.083}),
 'NIM|PM': (326, {'DE': 0.604, 'Pas': 0.393, 'WI': 0.003}),
 'NIM|Pas': (9, {'DE': 0.111, 'PM': 0.889}),
 'NWB|DE': (251, {'PM': 0.187, 'Pas': 0.036, 'SC': 0.012, 'WI': 0.765}),
 'NWB|WI': (20, {'DE': 1.0}),
 'NW|PM': (58, {'WI': 1.0}),
 'NW|WI': (152, {'DE': 0.026, 'PM': 0.882, 'Pas': 0.079, 'SC': 0.013}),
 'OCD|DE': (30, {'PM': 1.0}),
 'OCD|PM': (19, {'DE': 1.0}),
 'OIM-H|PM': (54, {'Pas': 0.87, 'SC': 0.13}),
 'OIM-Q|PM': (75, {'Pas': 0.747, 'SC': 0.24, 'WI': 0.013}),
 'PDIM|PM': (89, {'DE': 1.0}),
 'PNF|PM': (25, {'SC': 1.0}),
 'PNF|SC': (144, {'DE': 0.035, 'PM': 0.806, 'Pas': 0.16}),
 'SHWB|DE': (136, {'PM': 0.096, 'Pas': 0.059, 'SC': 0.022, 'WI': 0.824}),
 'WTM|DE': (12, {'PM': 1.0}),
 'WTM|PM': (157, {'DE': 0.197, 'Pas': 0.025, 'SC': 0.006, 'WI': 0.771})}


def secondary_freq(ref_df, pos, main, min_n=8):
    """{skill: share} of the second-highest skill for players at `pos` whose highest skill is `main`, and how many
    players that is. From the Reference DB (whole levels only), else the built-in table."""
    try:
        if ref_df is not None and not getattr(ref_df, 'empty', True):
            import pandas as _pd
            from ht_engine import normalize_position as _np_pos
            d = ref_df.copy()
            for k in SKILLS:
                d[k] = _pd.to_numeric(d[k], errors='coerce')
            d = d.dropna(subset=SKILLS)
            d = d[(d[SKILLS] % 1 == 0).all(axis=1) & (d[SKILLS] >= 1).all(axis=1)]
            d = d[~(d[SKILLS].astype(int) == [5, 5, 5, 4, 5]).all(axis=1)]   # the 'not filled in' placeholder
            d = d[d['Positie'].astype(str).map(_np_pos) == pos]
            if len(d):
                top = d[SKILLS].values.argsort(axis=1)
                mains = [SKILLS[i] for i in top[:, -1]]
                secs = [SKILLS[i] for i in top[:, -2]]
                pairs = [s for m, s in zip(mains, secs) if m == main]
                if len(pairs) >= min_n:
                    return {k: pairs.count(k) / len(pairs) for k in set(pairs)}, len(pairs)
    except Exception:
        pass
    n, f = SEC_FREQ_DEFAULT.get(f"{pos}|{main}", (0, {}))
    return dict(f), n


def other_secondary(ref_df, pos, trained, min_share=0.10):
    """The likeliest other second skill when you picked main + second: (skill, share, players) or None. Tested on 36
    real players: the usual training + this option holds the right second skill for 75% (was 61%)."""
    tr = [t for t in dict.fromkeys(trained or []) if t in SKILLS]
    if len(tr) != 2:
        return None
    freq, n = secondary_freq(ref_df, pos, tr[0])
    cand = sorted(((s, k) for k, s in freq.items() if k not in tr and s >= min_share), reverse=True)
    if not cand:
        return None
    return cand[0][1], cand[0][0], n


THIRD_SLOT_MIN_AGE = 28


def third_slot_logw(trained, prior, sd3=3.0, flat=(4.5, 1.5)):
    """Main + second picked: the highest of the other skills sits at a real third-skill level (halfway between the
    second and the leftovers) instead of a leftover around 4.5. Used in the "Spare levels mostly in ..." options of
    seniors only. Tested (spare option = his real 3rd skill): seniors 0.60 -> 0.36 levels off; for younger club
    players it was worse (0.40 -> 0.52), so not used there."""
    tr = [t for t in dict.fromkeys(trained or []) if t in SKILLS]
    rest = [SKILLS.index(k) for k in SKILLS if k not in tr]
    if len(tr) != 2 or len(rest) < 2:
        return None
    t3 = (float(prior.get(tr[1], 10.0)) + flat[0]) / 2

    def f(x):
        top = x[:, rest].max(1)
        return 0.5 * ((top - flat[0]) / flat[1]) ** 2 - 0.5 * ((top - t3) / sd3) ** 2
    return f


# ---------------------------------------------------------------- 7. mixed training
def mixed_prior(trained, profile, pos_code, age, own=None):
    """Main skill first, then two skills trained mixed (in turns, or one after the other): both expected at the same
    level, halfway between a second and a third trained skill, and a little looser."""
    tr = [t for t in dict.fromkeys(trained or []) if t in SKILLS][:3]
    prior, sd = training_prior4(tr, profile, pos_code, age, own)
    if len(tr) == 3:
        lvl = (prior[tr[1]] + prior[tr[2]]) / 2
        prior[tr[1]] = prior[tr[2]] = lvl
        sd[tr[1]] = sd[tr[2]] = 3.5
    return prior, sd


def mixed_logw(trained):
    """Main skill highest, the two mixed skills above every other skill, no order between those two."""
    tr = [t for t in dict.fromkeys(trained or []) if t in SKILLS][:3]
    if len(tr) < 3:
        return ordered_logw(tr)
    im, i1, i2 = (SKILLS.index(k) for k in tr)
    rest = [SKILLS.index(k) for k in SKILLS if k not in tr]

    def f(x):
        out = -0.5 * (np.maximum(0, np.maximum(x[:, i1], x[:, i2]) - x[:, im]) / ORDER_SLACK) ** 2
        if rest:
            out -= 0.5 * (np.maximum(0, x[:, rest].max(1) - np.minimum(x[:, i1], x[:, i2])) / ORDER_SLACK) ** 2
        return out
    return f


def mixed_setups(pos, min_share=0.10):
    """Mixed setups for a position: main + its two most common second skills (Reference DB table), when the
    second one is common enough. Returns [(main, a, b)]."""
    from ht_engine import POS_TRAINING
    usual = POS_TRAINING.get(pos)
    if not usual:
        return []
    n, f = SEC_FREQ_DEFAULT.get(f"{pos}|{usual[0]}", (0, {}))
    top = [k for k, s in sorted(f.items(), key=lambda t: -t[1]) if s >= min_share][:2]
    return [(usual[0], top[0], top[1])] if len(top) == 2 else []


# ---------------------------------------------------------------- 8. the leftover skills as a ladder
# Real players' skills that are not trained are not all "leftovers around 4.5": one is clearly higher (the 3rd skill),
# one middle, one low. Levels by age (real club players + the Reference DB, middle of the level):
#   up to 22: 6.5 / 4.8 / 3.7 (club), 5.4 / 4.2 / 3.4 (ref)    28+: 8.0 / 4.7 / 3.4 (club), 9.2 / 6.0 / 3.6 (ref)
# The ladder says which levels the leftovers have, not which skill is which; the "Spare levels mostly in ..." options
# pick that. Tested (spare option = his real 3rd skill): 36 real players 0.399 -> 0.362 levels off, 363 Reference DB
# players 1.256 -> 0.951; All Combos the same (club players) or better (ref 1.655 -> 1.554).
LEFTOVER_LADDER = {'young': (6.0, 4.5, 3.5), 'mid': (7.5, 5.0, 3.7), 'senior': (8.5, 5.0, 3.5)}
LADDER_SD = 1.5


def _ladder_band(age):
    age = int(age)
    return 'young' if age <= 22 else 'mid' if age <= 27 else 'senior'


def ladder_logw(trained, age, sd=None):
    """The skills you did not pick, highest first, sit at the ladder levels for his age (rank 3, 4, 5).
    For 2-4 picked skills; None otherwise."""
    tr = [t for t in dict.fromkeys(trained or []) if t in SKILLS]
    rest = [SKILLS.index(k) for k in SKILLS if k not in tr]
    if not 2 <= len(tr) <= 4 or not rest:
        return None
    t = np.array(LEFTOVER_LADDER[_ladder_band(age)][len(tr) - 2:][:len(rest)], dtype=float)
    s_ = float(sd or LADDER_SD)

    def f(x):
        srt = -np.sort(-x[:, rest], axis=1)
        return -0.5 * (((srt - t[None, :]) / s_) ** 2).sum(1)
    return f


def ladder_sd(sd, trained):
    """The template's per-skill certainty with the leftovers freed (the ladder takes over their levels)."""
    tr = [t for t in dict.fromkeys(trained or []) if t in SKILLS]
    if not 2 <= len(tr) <= 4:
        return sd
    out = dict(sd)
    for k in SKILLS:
        if k not in tr:
            out[k] = 50.0
    return out


# ---------------------------------------------------------------- 9. a real HTMS: the most likely exact combinations
# HTMS ability = the sum of each skill's points at its whole level (Foxtrick table; matches the Hattrick Portal exactly
# on 26 tracked players). With his real HTMS the combinations that fit TSI + wage drop from ~35,000 to ~120, and his
# real combination was the most likely one for 23%, in the top 3 for 65%, top 5 for 81% (26 tracked players, his top 2
# picked as training). An average of those would land between them, so they are shown one by one.
def _htms_tables():
    from ht_engine import HTMS_ABILITY_TABLE as A
    return {k: np.array([A[min(i, 23)][k] for i in range(26)], dtype=float) for k in ['GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH']}


def htms_filter(htms, sh_levels, gk_levels=(1,)):
    """extra_filter for enumerate_outcomes: combinations (whole levels of DE PM WI Pas SC) whose HTMS ability, with set
    pieces / keeper at one of the given levels, is exactly `htms`."""
    T = _htms_tables()
    extra = sorted({float(T['SH'][int(s)] + T['GK'][int(g)]) for s in sh_levels for g in gk_levels})
    target = float(htms)

    def f(lv):
        lv = np.clip(np.asarray(lv, dtype=int), 0, 25)
        pts = sum(T[k][lv[:, i]] for i, k in enumerate(SKILLS))
        return np.isin(np.round(target - pts), np.round(extra))
    return f


def top_combinations(oc, n=3):
    """The n most likely whole-level combinations of an enumerate_outcomes result: [(levels dict, share)]."""
    if not oc or oc.get('_lv') is None:
        return []
    L, W = oc['_lv'].astype(int), oc['_w'].astype(float)
    W = W / W.sum()
    idx = np.argsort(-W)[:n]
    return [({k: int(L[i, j]) for j, k in enumerate(SKILLS)}, float(W[i])) for i in idx]


# ---------------------------------------------------------------- 10. forward profiles (scoring first, passing second)
# 83 real forwards (NFW / PNF / DFW, 27+) in the Reference DB with scoring highest and passing second come in two shapes,
# measured as levels below scoring. "Pure" (playmaking 8 or lower, 24 players) and "playmaking" (59 players).
# Leave-one-out test (Defending / Playmaking / Winger / Passing, levels off): pure forwards 1.39 with their own shape
# (1.9-2.9 the old way), playmaking forwards 1.20 (3.1-3.6); Aćim Cvijetić 0.34 (4 of 5 levels right).
# TSI + wage alone cannot tell the two apart (39% of the pure ones found); a DFW, a known playmaking level or the real
# HTMS (with set pieces known) can: with HTMS the mix of both shapes was 1.11 / 1.01 levels off.
FWD_POSITIONS = ('NFW', 'PNF', 'DFW', 'TFW')
FWD_MIN_AGE = 27
FWD_SHAPES = {
    'pure': {'DE': 12.7, 'PM': 10.1, 'WI': 9.5, 'Pas': 4.4},
    'playmaking': {'DE': 12.7, 'PM': 5.6, 'WI': 8.7, 'Pas': 3.2},
}
FWD_SHARE = {'pure': 24 / 83, 'playmaking': 59 / 83}
FWD_SD = 1.5
FWD_PM_SPLIT = 7.85          # scoring minus playmaking: above = pure, below = playmaking


def fwd_shape_logw(kind, sd=FWD_SD):
    """'His skills sit this many levels below his scoring' (logw_fn for enumerate_outcomes, levels + 0.5)."""
    off = FWD_SHAPES[kind]
    sc = SKILLS.index('SC')

    def f(x):
        out = np.zeros(len(x))
        for k, o in off.items():
            out -= 0.5 * (((x[:, sc] - x[:, SKILLS.index(k)]) - o) / sd) ** 2
        return out
    return f


def fwd_mix_logw(store=None):
    """Both shapes, weighted by how common they are; `store` gets each combination's weight under each shape."""
    fp, fm = fwd_shape_logw('pure'), fwd_shape_logw('playmaking')
    lp, lm = np.log(FWD_SHARE['pure']), np.log(FWD_SHARE['playmaking'])

    def f(x):
        a, b = fp(x) + lp, fm(x) + lm
        if store is not None:
            store['a'], store['b'] = a, b
        m = np.maximum(a, b)
        return m + np.log(np.exp(a - m) + np.exp(b - m))
    return f


def fwd_pure_share(store):
    """After a solve with fwd_mix_logw(store): how much of the weight is on the pure shape (0-1)."""
    a, b = store.get('a'), store.get('b')
    if a is None or not len(a):
        return None
    m = max(a.max(), b.max())
    pa, pb = np.exp(a - m).sum(), np.exp(b - m).sum()
    return float(pa / (pa + pb))


def fwd_pick(pos, sc, pm=None):
    """The shape to use when we know enough: DFW -> playmaking; a known playmaking level -> by scoring minus
    playmaking. None = can't tell (show both)."""
    if pos == 'DFW':
        return 'playmaking', 'DFW'
    if pm is not None and sc is not None:
        return ('pure' if float(sc) - float(pm) >= FWD_PM_SPLIT else 'playmaking'), 'pm'
    return None, None


# ---------------------------------------------------------------- 11. player profiles for other positions (27+)
# Like the forwards (section 10): real players of 27+ in the Reference DB (set-piece specialists left out) fall into two
# shapes per position group, measured as levels below the main skill (k-means, 2 groups). Back-test on 117 players
# (leave-one-out shapes): his own shape 1.36 levels off vs All Combos 1.50; for the hard ones (All Combos 1.5+ off,
# 44 players) 1.55 vs 2.28. TSI + wage pick the right shape 84% of the time, a known split skill 95%, his HTMS 85%.
# Inner midfielders: the shapes help a few (Alamgir Kazi 2.84 -> 1.09) but not on average, so they are never starred.
SHAPE_MIN_AGE = 27
SHAPE_SD = 1.5
# CD / WB: when TSI + wage alone give one shape 95%+ (49 of 117 players), it was right 96% and 1.25 levels off
# vs All Combos 1.49, so it is picked; wingers' confident picks were not better, so they need a known skill or HTMS.
SHAPE_TW_CONF = 0.95
SHAPE_GROUPS = {
    'CD': {'positions': ('NCD', 'OCD', 'CAD'), 'main': 'DE', 'split': 'PM', 'star': True, 'star_tw': True,
           'shapes': {'Playmaking defender': ({'PM': 1.6, 'WI': 12.3, 'Pas': 7.2, 'SC': 12.6}, 0.86),
                      'Pure defender': ({'PM': 11.2, 'WI': 13.1, 'Pas': 10.1, 'SC': 13.7}, 0.14)}},
    'WB': {'positions': ('NWB', 'SHWB'), 'main': 'DE', 'split': 'PM', 'star': True, 'star_tw': True,
           'shapes': {'Playmaking wingback': ({'PM': 6.2, 'WI': 2.3, 'Pas': 7.0, 'SC': 11.8}, 0.56),
                      'Pure wingback': ({'PM': 11.1, 'WI': 4.6, 'Pas': 9.6, 'SC': 13.6}, 0.44)}},
    'W': {'positions': ('NW', 'WTM'), 'main': 'WI', 'split': 'DE', 'star': True,
          'shapes': {'All-round winger': ({'DE': 7.6, 'PM': 2.1, 'Pas': 6.3, 'SC': 11.2}, 0.51),
                     'Pure winger': ({'DE': 12.3, 'PM': 2.7, 'Pas': 6.6, 'SC': 13.8}, 0.49)}},
    'IM': {'positions': ('NIM', 'OIM-H', 'OIM-Q', 'PDIM'), 'main': 'PM', 'split': 'DE', 'star': False,
           'shapes': {'Defensive midfielder': ({'DE': 3.4, 'WI': 12.2, 'Pas': 6.0, 'SC': 11.4}, 0.57),
                      'Attacking midfielder': ({'DE': 10.7, 'WI': 12.3, 'Pas': 5.5, 'SC': 9.9}, 0.43)}},
}


def shape_group(pos, age, main_skill=None):
    """The profile group for this position and age (the position tells his main skill: All Combos can get it wrong
    for exactly these players, e.g. Béla Borbola), else None."""
    if int(age) < SHAPE_MIN_AGE:
        return None
    for g, d in SHAPE_GROUPS.items():
        if pos in d['positions'] and (main_skill is None or d['main'] == main_skill):
            return g
    return None


def profile_logw(group, name, sd=SHAPE_SD):
    """'His skills sit this many levels below his main skill' (logw_fn for enumerate_outcomes)."""
    d = SHAPE_GROUPS[group]
    off, mi = d['shapes'][name][0], SKILLS.index(d['main'])

    def f(x):
        out = np.zeros(len(x))
        for k, o in off.items():
            out -= 0.5 * (((x[:, mi] - x[:, SKILLS.index(k)]) - o) / sd) ** 2
        return out
    return f


def profile_mix_logw(group, store=None):
    """Both shapes, weighted by how common they are; `store` gets each combination's weight under each shape."""
    names = list(SHAPE_GROUPS[group]['shapes'])
    fs = [profile_logw(group, n) for n in names]
    ls = [np.log(SHAPE_GROUPS[group]['shapes'][n][1]) for n in names]

    def f(x):
        a, b = fs[0](x) + ls[0], fs[1](x) + ls[1]
        if store is not None:
            store['a'], store['b'] = a, b
        m = np.maximum(a, b)
        return m + np.log(np.exp(a - m) + np.exp(b - m))
    return f


def shape_first_share(store):
    """After a solve with profile_mix_logw(store): the weight on the first shape of the group (0-1)."""
    return fwd_pure_share(store)


def shape_pick(group, main_val, split_val):
    """With his split skill known: the shape whose gap (main minus split skill) is closest. None when not known."""
    if main_val is None or split_val is None:
        return None
    d = SHAPE_GROUPS[group]
    gap = float(main_val) - float(split_val)
    return min(d['shapes'], key=lambda n: abs(gap - d['shapes'][n][0][d['split']]))


# ---------------------------------------------------------------- 12. how sure each skill is (calibrated)
# The weighted share of the combinations (TSI + wage fit) that have a skill at the build's level promises too much at
# the top: tested on 191 players with known skills, 0.94 came true 0.67 of the time. These points map the share to
# how often it really came true (isotonic fit, rounded); the same for 'within 1 level'.
SURE_EXACT = ((0.0, 0.0), (0.025, 0.11), (0.16, 0.17), (0.31, 0.19), (0.37, 0.33), (0.55, 0.5), (0.6, 0.54),
              (0.69, 0.61), (0.72, 0.67), (1.0, 0.75))
SURE_IN1 = ((0.0, 0.0), (0.05, 0.33), (0.52, 0.41), (0.55, 0.5), (0.6, 0.52), (0.7, 0.57), (0.88, 0.63),
            (0.92, 0.83), (1.0, 0.86))


def sure_skills(L, W, build):
    """L: whole levels (n x 5, DE PM WI Pas SC), W: weights. -> ({skill: (level, chance right)}, expected skills
    exactly right, expected skills within 1 level), with the chances calibrated."""
    W = np.asarray(W, dtype=float)
    W = W / W.sum()
    xe, ye = zip(*SURE_EXACT)
    x1, y1 = zip(*SURE_IN1)
    per, ex, in1 = {}, 0.0, 0.0
    for i, k in enumerate(SKILLS):
        lv = int(float(build[k]))
        p = float(W[L[:, i] == lv].sum())
        q = float(W[np.abs(L[:, i] - lv) <= 1].sum())
        pc = float(np.interp(p, xe, ye))
        per[k] = (lv, pc)
        ex += pc
        in1 += float(np.interp(q, x1, y1))
    return per, ex, in1


# ── 13. Real-player profile (Nov 2026) ─────────────────────────────────────────────────────────────────────────────
# The country target skills are what a country AIMS at, well above what its players have (a CD's target playmaking
# is ~14, real CDs average ~10). Weighting the combinations toward the average real player of the position and age
# group instead (players in the Reference database with known skills) put All Combos 1.50 -> 1.29 levels off and
# options 1-3 + All Combos best-of 1.23 -> 1.04 (999 players, profile built from the other half of the players).
# Keepers filed under an outfield position (keeper skill 8+) are left out: 168 of them sat among the CDs/wingbacks.
# Real = not saved from a solver (skills_known): HTP's decimal skills count, the app's own estimates don't.
REAL_PROFILE_MIN = 8
_RP_CACHE = {}

# Reference players whose skills came from a solver (a guess), by where they were saved from. Everything else is a
# known player: skills from a file, HTP (whole levels or with HTP's decimals) or typed in.
SOLVED_SOURCES = {'autosolver', 'all_outcomes', 'all_combos', 'estimator', 'import_autocalc', 'manual_estimate'}


def skills_known(source, skills=None):
    """True = real skills, False = solved by the app. `skills`: the DE..SC values, only used for players saved by
    the Import before Nov 2026 (source 'import_preview'), which didn't mark auto-calculated skills: there decimals
    mean solved."""
    src = str(source or '').strip().lower()
    if src in SOLVED_SOURCES:
        return False
    if src == 'import_preview' and skills is not None:
        try:
            return all(float(v) == int(float(v)) for v in skills)
        except (TypeError, ValueError):
            return False
    return True


def _rp_age_group(age):
    a = int(age)
    return 0 if a <= 21 else (1 if a <= 27 else 2)


def real_profile(ref_df, pos, age):
    """{'DE':…, 'PM':…, 'WI':…, 'Pas':…, 'SC':…, 'n': players} = the average real player of this position in his age
    group (≤21, 22-27, 28+), each skill at level + 0.5; None with fewer than REAL_PROFILE_MIN such players."""
    try:
        import pandas as pd
        from ht_engine import normalize_position
        if ref_df is None or len(ref_df) == 0:
            return None
        pos = normalize_position(pos)
        g = _rp_age_group(age)
        sig = (len(ref_df), float(pd.to_numeric(ref_df.get('TSI'), errors='coerce').fillna(0).sum()))
        key = (sig, pos, g)
        if key in _RP_CACHE:
            return _RP_CACHE[key]
        df = ref_df.copy()
        for c in ['GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'TSI', 'Loon', 'Leeftijd']:
            df[c] = pd.to_numeric(df.get(c), errors='coerce')
        df = df.dropna(subset=['DE', 'PM', 'WI', 'Pas', 'SC', 'Leeftijd'])
        df = df[(df['TSI'] > 0) & (df['Loon'] > 0)]
        k5 = ['DE', 'PM', 'WI', 'Pas', 'SC']
        src = df['source'] if 'source' in df.columns else pd.Series([''] * len(df), index=df.index)
        df = df[[skills_known(s_, r_) for s_, r_ in zip(src, df[k5].values.tolist())]]   # real players only
        df = df[df['Positie'].map(lambda p: normalize_position(p)) == pos]
        if pos != 'K':
            _gk = df['GK'].fillna(1)                                           # no keepers filed as outfield players
            df = df[~((_gk >= 8) & (_gk > df[k5].max(axis=1)))]
        df = df[df['Leeftijd'].map(_rp_age_group) == g]
        if 'Speler' in df.columns:
            df = df.drop_duplicates(subset=['Speler'])
        out = None
        if len(df) >= REAL_PROFILE_MIN:
            # a whole level (Hattrick) = the middle of that level; HTP's decimals are used as they are
            out = {k: float(df[k].map(lambda v: v + 0.5 if float(v) == int(v) else float(v)).mean()) for k in k5}
            out['n'] = int(len(df))
        if len(_RP_CACHE) > 200:
            _RP_CACHE.clear()
        _RP_CACHE[key] = out
        return out
    except Exception:
        return None


def fit_form_stamina(tsi, age, days, spec, form_level, stam_level, skills, gk=1.0):
    """Known skills (decimals included) and his TSI: the hidden form and stamina inside their levels that give that
    TSI (TSI grows with form and stamina, the wage doesn't). The same decimal for both (e.g. 7.82 / 6.82).
    -> dict(form, stam, ok, tsi_min, tsi_max, wage) - ok False: no form / stamina inside the levels gives his TSI
    (then some skill must be higher, or lower)."""
    from ht_engine import calculate_exact
    F, C = int(float(form_level)), int(float(stam_level))
    sk = [float(skills.get(k, 1.0) or 1.0) for k in ('DE', 'PM', 'WI', 'Pas', 'SC', 'SH')]
    t_of = lambda d: calculate_exact(int(age), int(days or 0), spec or 'None', F + d, C + d, float(gk), *sk)
    lo, hi = t_of(0.0), t_of(0.99)
    out = dict(tsi_min=float(lo[1]), tsi_max=float(hi[1]), wage=float(lo[3]))
    if not (lo[1] <= float(tsi) <= hi[1]):
        d = 0.0 if float(tsi) < lo[1] else 0.99
        return dict(out, form=F + d, stam=C + d, ok=False)
    a, b = 0.0, 0.99
    for _ in range(40):
        m = (a + b) / 2
        if t_of(m)[1] < float(tsi):
            a = m
        else:
            b = m
    d = round((a + b) / 2, 2)
    return dict(out, form=F + d, stam=C + d, ok=True)


def fit_form_stamina_row(row):
    """Find Form & Stamina for one roster row (a dict / Series with TSI, Leeftijd, dag(en), Specialiteit, Vorm,
    Conditie, GK..SH): the hidden form and stamina inside the levels it shows that give its TSI.
    -> dict(form, stam, ok, reason) - reason when not ok: 'no TSI', 'TSI too low' / 'TSI too high' (then some skill
    must be lower / higher). Form stays at most 8.00 (Tooltrick keeps form to Hattrick's maximum): at form 8 only
    stamina moves."""
    from ht_engine import calculate_exact

    def f(k, d=0.0):
        try:
            v = float(row.get(k))
            return d if v != v else v
        except (TypeError, ValueError):
            return d
    tsi = f('TSI')
    if tsi <= 0:
        return dict(ok=False, reason='no TSI', form=f('Vorm', 7.0), stam=f('Conditie', 6.0))
    age, days = int(f('Leeftijd', 17)), int(f('dag(en)'))
    spec = str(row.get('Specialiteit') or 'None')
    spec = 'None' if spec.lower() in ('', 'nan', 'none', '-') else spec
    F, C = int(min(max(f('Vorm', 7.0), 1.0), 8.0)), int(min(max(f('Conditie', 6.0), 1.0), 9.0))
    sk = {k: max(f(k, 1.0), 1.0) for k in ('DE', 'PM', 'WI', 'Pas', 'SC', 'SH')}
    gk = max(f('GK', 1.0), 1.0)
    if F < 8:
        fit = fit_form_stamina(tsi, age, days, spec, F, C, sk, gk=gk)
        if fit['ok']:
            return dict(ok=True, reason='', form=fit['form'], stam=fit['stam'])
        return dict(ok=False, reason='TSI too high' if tsi > fit['tsi_max'] else 'TSI too low', form=fit['form'], stam=fit['stam'])
    # form 8 (the maximum): only stamina inside its level
    t_of = lambda c: calculate_exact(age, days, spec, 8.0, c, gk, sk['DE'], sk['PM'], sk['WI'], sk['Pas'], sk['SC'], sk['SH'])[1]
    lo, hi = t_of(float(C)), t_of(C + 0.99)
    if not (lo <= tsi <= hi):
        return dict(ok=False, reason='TSI too high' if tsi > hi else 'TSI too low', form=8.0, stam=float(C))
    a, b = float(C), C + 0.99
    for _ in range(40):
        m = (a + b) / 2
        a, b = (m, b) if t_of(m) < tsi else (a, m)
    return dict(ok=True, reason='', form=8.0, stam=round((a + b) / 2, 2))


# ── TSI right after a birthday ──────────────────────────────────────────────────────────────────────────────────────
# The wage gets the new age on the birthday, TSI only at the first weekly training update after it (Nov 2026, Portal
# history of 10 Dutch NT players: e.g. Reinerink turned 32 on 28 July, wage down on 30 July, TSI still the same, then
# -26% on 6 August with form going up; Heming, Reinerink, Finkers and Bulsink only fit their real TSI at last year's
# age in the days after their birthday). Every Portal history fitted a Friday update (Dutch time); Thursday did not.
TRAINING_WEEKDAY = 4          # Monday = 0 ... Friday = 4
HT_TZ = 'Europe/Amsterdam'
# All leagues' training is in by Thursday about 23:00 Pacific = Friday 08:00 Dutch time (Dec 2026, Ronnie). Counted in
# Dutch time, so summer / winter time is taken care of. A file exported on Friday before 08:00: no training yet.
TRAINING_HOUR = 8


def ht_today():
    """Today's date in Hattrick's (Dutch) time."""
    import datetime as _dt
    try:
        from zoneinfo import ZoneInfo
        return _dt.datetime.now(ZoneInfo(HT_TZ)).date()
    except Exception:
        return _dt.datetime.now(_dt.timezone.utc).date()


def tsi_age_updated(days, today=None, training_weekday=TRAINING_WEEKDAY):
    """True when a weekly training update has run since his birthday (`days` = his days past the birthday on
    `today`). From 7 days on there always was one."""
    import datetime as _dt
    try:
        d = int(float(days))
    except (TypeError, ValueError):
        return True
    if d >= 7 or d < 0:
        return True
    today = today or ht_today()
    at = None
    if isinstance(today, _dt.datetime):         # an exact moment (e.g. the export's): also the hour counts
        at = today
        if today.tzinfo is not None:
            try:
                from zoneinfo import ZoneInfo
                at = today.astimezone(ZoneInfo(HT_TZ))
            except Exception:
                pass
        today = at.date()
    bday = today - _dt.timedelta(days=d)
    first = (training_weekday - bday.weekday()) % 7 or 7     # first training day after the birthday
    if d == first and at is not None and at.hour < TRAINING_HOUR:
        return False                                          # training day, but not in yet
    return d >= first


def portal_tsi_moved_after_birthday(info, asof=None):
    """His Portal page as proof: True when its history shows a TSI change between two Portal looks that both came
    after his last birthday (so a training update has run since, and TSI has his new age), and not after the file's
    moment. None when the history can't tell (the Portal didn't look at him between the birthday and the change:
    e.g. Raud, looked at on 27 Aug and 30 Sep, birthday 28 Aug)."""
    import datetime as _dt
    try:
        upd, d = info.get('updated'), int(info.get('days'))
        hist = sorted((h for h in (info.get('history') or []) if isinstance(h.get('date'), _dt.date)),
                      key=lambda h: h['date'])
    except (TypeError, ValueError, AttributeError):
        return None
    if not isinstance(upd, _dt.date) or not hist:
        return None
    bday = upd - _dt.timedelta(days=d)
    until = asof.date() if isinstance(asof, _dt.datetime) else (asof if isinstance(asof, _dt.date) else None)
    for prev, cur in zip(hist, hist[1:]):
        if until and cur['date'] > until:
            break
        if prev['date'] >= bday and prev.get('tsi') is not None and cur.get('tsi') is not None \
                and cur['tsi'] != prev['tsi']:
            return True
    return None


def birthday_tsi_pending(age, days, pos='NFW', today=None):
    """True when his TSI still carries last year's age (birthday, no training update since) and that age gave a
    different TSI factor: outfield players from 28, keepers from 31."""
    from ht_engine import tsi_age_factor, normalize_position
    try:
        a = int(float(age))
    except (TypeError, ValueError):
        return False
    p = 'K' if normalize_position(str(pos or '')) == 'K' else 'NFW'
    if tsi_age_factor(a, p) == tsi_age_factor(a - 1, p):
        return False
    return not tsi_age_updated(days, today)

# ── Update import (Nov 2026): new TSI / form / stamina for a player whose skills you typed in yourself ────────────────
# First: can the new form and stamina alone give the new TSI with his skills as they are? Then nothing was trained
# (or not enough to show). Else his main skill moved: the smallest change of that skill that gives the new TSI inside
# the form / stamina levels shown. A new wage (on his birthday) pins the main skill more exactly.
UPDATE_MAIN_BY_POS = (('K', 'GK'), ('WB', 'DE'), ('CD', 'DE'), ('IM', 'PM'), ('FW', 'SC'), ('TDF', 'SC'), ('W', 'WI'))


def main_skill_for(pos, skills=None):
    """The skill a player in this position mostly trains: K GK, wing back / central defender DE, inner midfielder PM,
    winger WI, forward SC. Unknown position: his highest skill."""
    p = str(pos or '').upper()
    if p in ('K', 'GK', 'KEEPER'):
        return 'GK'
    for code, sk in UPDATE_MAIN_BY_POS[1:]:
        if code in p:
            return sk
    s = {k: float((skills or {}).get(k) or 0) for k in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC')}
    return max(s, key=s.get) if any(s.values()) else 'PM'


def update_suggestion(row, new, main=None):
    """row: his roster row (Leeftijd, dag(en), Specialiteit, Vorm, Conditie, Foreign, Positie, GK..SH);
    new: dict(tsi, form, stam, wage, age, days) from the update (None = not in it).
    -> dict(kind, form, stam, skill, value, delta, wage_value, note):
       kind 'none'  - no new TSI: nothing to work out
            'form'  - the new form / stamina alone give the new TSI (form / stam = the hidden decimals)
            'skill' - `skill` must be `value` (delta from now); form / stam the fitting decimals
            'lost'  - TSI too low even at the bottom of the levels and no skill drop explains it."""
    from ht_engine import calculate_exact

    def f(v, d=None):
        try:
            v = float(v)
            return d if v != v else v
        except (TypeError, ValueError):
            return d
    tsi = f(new.get('tsi'))
    age = int(f(new.get('age'), f(row.get('Leeftijd'), 20)))
    days = int(f(new.get('days'), f(row.get('dag(en)'), 0)))
    spec = str(row.get('Specialiteit') or 'None')
    spec = 'None' if spec.lower() in ('', 'nan', 'none', '-') else spec
    F = int(min(max(f(new.get('form'), f(row.get('Vorm'), 6.0)), 1.0), 8.0))
    C = int(min(max(f(new.get('stam'), f(row.get('Conditie'), 6.0)), 1.0), 9.0))
    sk = {k: max(f(row.get(k), 1.0), 1.0) for k in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH')}
    main = main or main_skill_for(row.get('Positie'), sk)
    foreign = 1.20 if int(f(row.get('Foreign'), 0) or 0) else 1.0
    out = dict(kind='none', form=None, stam=None, skill=main, value=sk[main], delta=0.0, wage_value=None, note='')
    if not tsi or tsi <= 0:
        return out

    def fit(s):
        return fit_form_stamina(tsi, age, days, spec, F, C, {k: s[k] for k in ('DE', 'PM', 'WI', 'Pas', 'SC', 'SH')}, gk=s['GK'])

    first = fit(sk)
    if first['ok']:
        return dict(out, kind='form', form=first['form'], stam=first['stam'],
                    note='form / stamina only')
    up = tsi > first['tsi_max']
    # the smallest change of the main skill that brings the new TSI inside the levels shown
    lo, hi = (sk[main], min(sk[main] + 6.0, 25.0)) if up else (max(sk[main] - 6.0, 1.0), sk[main])

    def ok_at(v):
        r = fit(dict(sk, **{main: v}))
        return r['ok'], r

    def reached(v):                     # up: the top of the levels reaches the new TSI; down: the bottom gets under it
        r = fit(dict(sk, **{main: v}))
        return (r['tsi_max'] >= tsi) if up else (r['tsi_min'] <= tsi)
    if not reached(hi if up else lo):
        return dict(out, kind='lost', note='TSI too high for one skill' if up else 'TSI too low')
    a, b = lo, hi
    for _ in range(40):
        m = (a + b) / 2
        if up:
            a, b = (a, m) if reached(m) else (m, b)
        else:
            a, b = (m, b) if reached(m) else (a, m)
    v = round(b if up else a, 2)
    for _ in range(3):                  # (rounding at the edge)
        if reached(v):
            break
        v = round(v + (0.01 if up else -0.01), 2)
    good, r = ok_at(v)
    res = dict(out, kind='skill', value=v, delta=round(v - sk[main], 2), form=r['form'], stam=r['stam'],
               note=f'{main} {"+" if v >= sk[main] else "−"}{abs(v - sk[main]):.2f}')
    # a new wage (it changes on his birthday): the main skill from the wage, when it lies inside the TSI range
    wage = f(new.get('wage'))
    if wage and wage > 0:
        w_of = lambda x: calculate_exact(age, days, spec, F + 0.5, C + 0.5,
                                         *[(x if k == main else sk[k]) for k in ('GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH')])[3] * foreign
        if w_of(1.0) <= wage <= w_of(25.0):
            a, b = 1.0, 25.0
            for _ in range(40):
                m = (a + b) / 2
                a, b = (m, b) if w_of(m) < wage else (a, m)
            wv = round((a + b) / 2, 2)
            if ok_at(wv)[0]:
                g, r2 = ok_at(wv)
                res.update(value=wv, delta=round(wv - sk[main], 2), wage_value=wv, form=r2['form'], stam=r2['stam'],
                           note=f'{main} {"+" if wv >= sk[main] else "−"}{abs(wv - sk[main]):.2f} (wage)')
    return res