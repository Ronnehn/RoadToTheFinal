# ==============================================================================
# Reading pages copied from Hattrick (Ctrl+A, Ctrl+C): a player's page, his match history, and a team's
# "Players" statistics table. Every reader is tolerant: tabs or spaces, a cut-off first/last row, rows on one
# line or two. Whatever can't be read is skipped, never guessed.
# ==============================================================================
import re

# Hattrick slot -> the app's normal order for that slot
SLOT_ORDER = {'CD': 'NCD', 'IM': 'NIM', 'FW': 'NFW', 'WB': 'NWB', 'LB': 'NWB', 'RB': 'NWB', 'W': 'NW', 'LW': 'NW',
              'RW': 'NW', 'WI': 'NW', 'GK': 'K', 'KP': 'K'}
SECTION_ORDER = {'Keeper': 'K', 'Central Defender': 'NCD', 'Wing Back': 'NWB', 'Inner Midfielder': 'NIM',
                 'Winger': 'NW', 'Forward': 'NFW'}
SPECIALTIES = ('Technical', 'Quick', 'Powerful', 'Unpredictable', 'Head', 'Regainer', 'Support')
ORDER_LABEL = {'NCD': 'Central defender', 'NWB': 'Wing back', 'NIM': 'Inner midfielder', 'NW': 'Winger',
               'NFW': 'Forward', 'K': 'Keeper'}

_NUM = r'(?:\d{1,3}(?:[  .,]\d{3})+|\d+|-)'
_ROW = re.compile(r"(\d{2})\s*\((\d{1,3})\)\s+(" + _NUM + r")\s+(\d|-)\s+(\d|-)\s+(\d{1,2}|-)\s+(\d{1,2}|-)\b(.*)")
_SLOT = re.compile(r"\b(CD|IM|FW|WB|LB|RB|LW|RW|W|GK|KP)\s*\((\d{1,3})'?\)")
_STARS = re.compile(r'^\s*(\d{1,2}(?:[.,]5|[.,]0)?)\s*$')


def _clean(t):
    return (t or '').replace('‭', '').replace('‬', '').replace('‎', '').replace('‏', '')


def _int(s):
    return int(re.sub(r'[  .,]', '', s))


def parse_match_history(text):
    """A player's match history -> [dict(age, days, tsi, form, stam, loy, xp, pos, slot, minutes, stars, mixed)],
    newest first (as on the page). The position he played longest counts when he switched during a match;
    rows without TSI (e.g. 'Best performance'), without stars or with 0 minutes are skipped."""
    lines = [_clean(x) for x in (text or '').splitlines()]
    out, i = [], 0
    while i < len(lines):
        m = _ROW.search(lines[i])
        if not m:
            i += 1
            continue
        slots = _SLOT.findall(m.group(8))
        stars, j = None, i + 1
        tail = _SLOT.sub('', m.group(8)).strip()
        st = re.findall(r'(?<![\d(])(\d{1,2}(?:[.,]5|[.,]0)?)\s*$', tail)
        if st and slots:
            stars = float(st[0].replace(',', '.'))
        while stars is None and j < len(lines) and j <= i + 4:
            t = lines[j]
            if _ROW.search(t):
                break
            more = _SLOT.findall(t)
            if more:
                slots += more
            elif _STARS.match(t):
                stars = float(_STARS.match(t).group(1).replace(',', '.'))
            elif t.strip() not in ('', '-'):
                break
            j += 1
        i = max(i + 1, j)
        if m.group(3) == '-' or m.group(4) == '-' or not slots or stars is None:
            continue
        slot, mins = max(((s, int(n)) for s, n in slots), key=lambda t: t[1])
        if mins == 0 or not (0 < stars <= 20):
            continue
        num = lambda g: int(g) if g != '-' else None
        out.append(dict(age=int(m.group(1)), days=int(m.group(2)), tsi=float(_int(m.group(3))), form=num(m.group(4)),
                        stam=num(m.group(5)), loy=num(m.group(6)), xp=num(m.group(7)), pos=SLOT_ORDER[slot], slot=slot,
                        minutes=mins, stars=stars, mixed=len(slots) > 1))
    return out


def parse_team_table(text):
    """A team's 'Players' statistics table -> {name: dict(spec, form, stam, loy, xp,
    pos={order: dict(avg, max, matches, minutes)})}. Players under 'No Matches' get no positions."""
    out, sect = {}, None
    for raw in (text or '').splitlines():
        line = _clean(raw).strip()
        if not line or line.startswith('Player name'):
            continue
        if line in SECTION_ORDER:
            sect = SECTION_ORDER[line]
            continue
        if line.startswith('No Matches'):
            sect = None
            continue
        m = re.match(r"(.+?)\s{2,}(?:(\w+)\s+)?(\d)\s+(\d)\s+(\d{1,2})\s+(\d{1,2})(?:\s+(\d+)\s*\((\d+)'\)\s+"
                     r"(\d{1,2}(?:[.,]\d)?)\s+(\d{1,2}(?:[.,]\d)?))?\s*$", line)
        if not m:
            continue
        name = m.group(1).strip()
        spec = m.group(2) if m.group(2) in SPECIALTIES else None
        p = out.setdefault(name, dict(spec=spec, form=int(m.group(3)), stam=int(m.group(4)), loy=int(m.group(5)),
                                      xp=int(m.group(6)), pos={}))
        if sect and m.group(7):
            p['pos'][sect] = dict(avg=float(m.group(9).replace(',', '.')), max=float(m.group(10).replace(',', '.')),
                                  matches=int(m.group(7)), minutes=int(m.group(8)))
    return out


_WORD_NUM = r'[A-Za-z\- ]*?\(?(\d{1,2})\)?'


# Hattrick's level words (English), for a page where the number isn't in the text next to the word
PAGE_LEVEL_WORDS = {'disastrous': 1, 'wretched': 2, 'poor': 3, 'weak': 4, 'inadequate': 5, 'passable': 6, 'solid': 7,
               'excellent': 8, 'formidable': 9, 'outstanding': 10, 'brilliant': 11, 'magnificent': 12, 'world class': 13,
               'supernatural': 14, 'titanic': 15, 'extra-terrestrial': 16, 'mythical': 17, 'magical': 18, 'utopian': 19,
               'divine': 20, 'non-existent': 0,
               # Dutch (Hattrick in Nederlands)
               'rampzalig': 1, 'waardeloos': 2, 'slecht': 3, 'zwak': 4, 'matig': 5, 'redelijk': 6, 'goed': 7,
               'uitstekend': 8, 'formidabel': 9, 'uitmuntend': 10, 'briljant': 11, 'wonderbaarlijk': 12,
               'wereldklasse': 13, 'bovennatuurlijk': 14, 'titanisch': 15, 'buitenaards': 16, 'mythisch': 17,
               'magisch': 18, 'utopisch': 19, 'goddelijk': 20, 'nihil': 0}
SPEC_NL = {'technisch': 'Technical', 'snel': 'Quick', 'krachtig': 'Powerful', 'onvoorspelbaar': 'Unpredictable',
           'koppen': 'Head', 'koppensterk': 'Head', 'balafpakker': 'Regainer', 'balveroveraar': 'Regainer',
           'ondersteunend': 'Support', 'teamspeler': 'Support'}
_NEXT_FIELD = (r'(?:Form|Stamina|Keeper|Defending|Playmaking|Winger|Passing|Scoring|Set Pieces|Specialty|TSI|Wage|'
               r'Vorm|Conditie|Keepen|Verdedigen|Positiespel|Vleugelspel|Passen|Scoren|Spelhervatten|Specialiteit|Salaris)\b')


def _page_level(t, word):
    """'Form solidsolid 7' / 'Form\tsolid\t7' / 'Form\nsolid\n7' (the page as copied, or as the browser gives it)
    -> 7; with only the word ('Form solid') the word's level. Stops at the next field, so a missing number is
    never taken from the line below."""
    m = re.search(r'\b' + word + r'\b[ \t:]*\n?((?:(?!' + _NEXT_FIELD + r')[^\d\n]){0,60}(?:\n(?:(?!' + _NEXT_FIELD
                  + r')[^\d\n]){0,60}){0,2}?)[ \t]*(\d{1,2})?\b', t)
    if not m:
        return None
    if m.group(2):
        return int(m.group(2))
    words = m.group(1).lower()
    hits = [(words.find(w), v) for w, v in PAGE_LEVEL_WORDS.items() if w in words]
    return min(hits)[1] if hits else None


def parse_player_page(text):
    """A player's own page -> dict with what could be read: name, id, age, days, tsi, wage (as paid),
    base_wage (without the foreign bonus), foreign, form, stamina, xp, leadership, loyalty, spec."""
    t = _clean(text)
    out = {}
    m = (re.search(r'^\s*(?:\d+\.\s*)?([^\n(]{3,60}?)\s*\n?\s*\((\d{6,10})\)', t, re.M)
         or re.search(r'^\s*(?:\d+\.\s*)?([^\n(]{3,60}?)\s*\n\s*[A-Z]{2,4}\s*\n\s*\((\d{6,10})\)', t, re.M))
    if m:
        out['name'], out['id'] = m.group(1).strip(), int(m.group(2))
    m = re.search(r'(\d{2}) (?:years|jaar) (?:and|en) (\d{1,3}) (?:days|dagen)', t)
    if m:
        out['age'], out['days'] = int(m.group(1)), int(m.group(2))
    m = re.search(r'\bTSI\s+(' + _NUM + r')', t)
    if m and m.group(1) != '-':
        out['tsi'] = float(_int(m.group(1)))
    m = re.search(r'\b(?:Wage|Salaris|Loon)\s+(' + _NUM + r')\s*€?(?:\s*\((' + _NUM + r')\s*€?\))?', t)
    if m:
        out['wage'] = float(_int(m.group(1)))
        if m.group(2):
            out['base_wage'] = float(_int(m.group(2)))
        # A player who is also the team's coach: Hattrick adds the coach pay to the wage ('58 768 €/week As part of
        # their total salary, this player is also paid 10 000 € for being the coach'). That part has nothing to do
        # with his skills, so it comes off (Dec 2026: Raino Raud, 58,768 read instead of 48,768 -> scoring 19.3).
        c = re.search(r'(' + _NUM + r')\s*€?[^.\n€\d]{0,60}?(?:coach|trainer|trainen|entrenador|allenatore|treener)', t, re.I)
        if c:
            pay = float(_int(c.group(1)))
            if 0 < pay < out['wage']:
                out['coach_pay'] = pay
                out['wage'] -= pay
                if 'base_wage' in out and out['base_wage'] > pay:
                    out['base_wage'] -= pay
    out['foreign'] = bool(re.search(r'foreign player|buitenlandse speler|buitenlander', t, re.I))
    m = re.search(r'\((\d{1,2})\)\s+(?:experience|ervaring)', t, re.I)
    if m:
        out['xp'] = int(m.group(1))
    m = re.search(r'\((\d{1,2})\)\s+(?:leadership|leiderschap|leiderschapskwaliteiten)', t, re.I)
    if m:
        out['leadership'] = int(m.group(1))
    m = re.search(r'\((\d{1,2})\)\s+(?:loyalty|loyaliteit|trouw)', t, re.I)
    if m:
        out['loyalty'] = int(m.group(1))
    for word, key in (('(?:Form|Vorm)', 'form'), ('(?:Stamina|Conditie)', 'stamina')):
        lvl = _page_level(t, word)
        if lvl is not None:
            out[key] = lvl
    m = re.search(r'\b(?:Specialty|Specialiteit|Specialisme)\s+(\S+)', t)
    if m:
        sp = SPEC_NL.get(m.group(1).lower(), m.group(1))
        out['spec'] = sp if sp in SPECIALTIES else 'None'
    return out if any(k in out for k in ('tsi', 'wage', 'age')) else {}


# A skill list as trackers and coaches write it: 'Verdedigen: 18/20 magisch +0.38' / 'Defending: 18/20 magical +0.38'
# (level / 20, the word, the sub-level; a second number after it, e.g. '+0,175', is the change and is ignored)
_LIST_SKILLS = {'keeper': 'GK', 'keepen': 'GK', 'goalkeeping': 'GK', 'defending': 'DE', 'verdedigen': 'DE',
                'playmaking': 'PM', 'positiespel': 'PM', 'winger': 'WI', 'wing': 'WI', 'vleugelspel': 'WI',
                'passing': 'Pas', 'passen': 'Pas', 'scoring': 'SC', 'scoren': 'SC', 'set pieces': 'SH',
                'set-pieces': 'SH', 'setpieces': 'SH', 'spelhervatten': 'SH'}
_LIST_ROW = re.compile(r'^\s*(' + '|'.join(sorted(map(re.escape, _LIST_SKILLS), key=len, reverse=True))
                       + r')\s*:?\s*(\d{1,2})\s*/\s*20\b[^\n+\-\d]*(?:([+\-]?\s*\d+[.,]\d+))?', re.I | re.M)


def parse_skill_list(text):
    """-> {skill: (level, sub-level 0-0.99)} for the lines found ('Verdedigen: 18/20 magisch +0.38' -> DE (18, 0.38))."""
    out = {}
    for m in _LIST_ROW.finditer(_clean(text or '')):
        sk = _LIST_SKILLS[m.group(1).lower()]
        lvl = int(m.group(2))
        sub = 0.0
        if m.group(3):
            try:
                sub = float(m.group(3).replace(' ', '').replace(',', '.'))
            except ValueError:
                sub = 0.0
        out[sk] = (lvl, max(0.0, min(sub, 0.99)))
    return out


def detect(text):
    """What was pasted: 'portal', 'skills', 'salaries', 'history', 'table', 'player' or None (in that order; a Portal
    tracker page has a skill list too, and is read as the Portal page)."""
    if parse_portal(text):
        return 'portal'
    if len(parse_skill_list(text)) >= 4:
        return 'skills'
    if parse_salaries(text):
        return 'salaries'
    if len(parse_match_history(text)) >= 1:
        return 'history'
    tab = parse_team_table(text)
    if tab and any(p['pos'] for p in tab.values()):
        return 'table'
    if parse_player_page(text):
        return 'player'
    return None


def split_players(text):
    """Several pasted match histories -> {player id: text}."""
    parts = re.split(r'\((\d{6,10})\)', text or '')
    return {int(parts[k]): parts[k + 1] for k in range(1, len(parts) - 1, 2)}


# ---------------------------------------------------------------- Hattrick Portal player page (tracker history)
# Works on the page's HTML (loaded by the app) and on the page copied with Ctrl+A, Ctrl+C. In the copied text only
# the oldest history row has full values and the newer rows show changes; the HTML has the full value of every row.
PORTAL_RATE = {'€': 1.0, 'eur': 1.0, 'kr': 10.0, 'sek': 10.0}    # Hattrick: 1 € = 10 Swedish kronor (Portal default)
_DASH = '–−'


def _sint(s):
    s = (s or '').strip().replace('&ndash;', '-')
    for d in _DASH:
        s = s.replace(d, '-')
    s = re.sub(r'[  ,.]', '', s)
    return int(s) if re.fullmatch(r'[+-]?\d+', s or 'x') else None


def _date(s, day_first=False):
    import datetime as dt
    m = re.search(r'(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})', s or '')
    if not m:
        return None
    a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    mo, d = (b, a) if (day_first or a > 12) else (a, b)
    try:
        return dt.date(y, mo, d)
    except ValueError:
        return None


def _wage_eur(t):
    m = re.search(r'Wage:?\s*(' + _NUM + r')\s*(€|kr|SEK|EUR)?(\s*/\s*week)?([^\n<]*)', t, re.I)
    if not m or m.group(1) == '-':
        return None, None, None, None
    unit = (m.group(2) or '€').lower()
    rate = PORTAL_RATE.get(unit)
    foreign = bool(re.search(r'including\s+20\s*%\s*bonus', m.group(4) or '', re.I))
    return (float(_int(m.group(1))) / rate if rate else None), f"{m.group(1)} {m.group(2) or '€'}", foreign, rate


def parse_portal(text):
    """Hattrick Portal player page -> dict(name, id, age, days, tsi, wage (€, as paid), wage_text, foreign, form,
    stamina, xp, spec, updated (date), history=[dict(date, form, stam, xp, tsi, salary)] newest first) or {}."""
    raw = text or ''
    if 'Total Skill Index' not in raw:
        return {}
    out = {}
    is_html = '<td' in raw          # the page's HTML (loaded by the app), not copied text
    t = re.sub(r'<[^>]+>', ' ', raw).replace('&nbsp;', ' ').replace('&prime;', "'").replace('&ndash;', '–') if is_html else raw
    t = _clean(t)
    m = re.search(r'([^\n()<>]{3,60}?)\s*\((\d{6,10})\)', t)
    if m:
        out['name'], out['id'] = re.sub(r'\s+', ' ', m.group(1)).strip(), int(m.group(2))
    m = re.search(r'(\d{2}) years and (\d{1,3}) days', t)
    if m:
        out['age'], out['days'] = int(m.group(1)), int(m.group(2))
    m = re.search(r'Total Skill Index \(TSI\):?\s*(' + _NUM + ')', t)
    if m and m.group(1) != '-':
        out['tsi'] = float(_int(m.group(1)))
    w, wt, fo, rate = _wage_eur(t)
    if wt:
        out['wage_text'], out['foreign'], out['rate'] = wt, fo, rate
        if w:
            out['wage'] = round(w)
    m = re.search(r'Specialit?y:?\s*(\w+)', t)     # (the next word only counts when it is a specialty)
    _sp = SPEC_NL.get(m.group(1).lower(), m.group(1)) if m else None
    out['spec'] = _sp if _sp in SPECIALTIES else 'None'
    m = re.search(r'Last update:?\s*(\d{1,2}[/.-]\d{1,2}[/.-]\d{4})', t)
    upd = m.group(1) if m else None
    # His last match: where he played ('Position: Middle Central Defender (91′)') and when ('Last match: 11/1/2026')
    m = re.search(r'Position:?\s*([A-Za-z][A-Za-z -]*?[A-Za-z])\s*\(\s*(\d{1,3})', t)
    if m:
        out['last_pos_text'], out['last_minutes'] = m.group(1).strip(), int(m.group(2))
        out['last_slot'] = portal_slot(m.group(1))
    m = re.search(r'Last match:?\s*(\d{1,2}[/.-]\d{1,2}[/.-]\d{4})', t)
    lm = m.group(1) if m else None
    hist = []
    if is_html:
        for rm in re.finditer(r'<tr>\s*<td>\s*(\d{1,2}[/.-]\d{1,2}[/.-]\d{4})\s*</td>(.*?)</tr>', raw, re.S):
            cells = dict((k, v) for k, v in re.findall(
                r'grvHistory_lbl(Form|StaminaSkill|Experience|TSI|Salary)_\d+"\s+title="([^"]*)"', rm.group(2)))
            row = dict(date=rm.group(1), form=_sint(cells.get('Form')), stam=_sint(cells.get('StaminaSkill')),
                       xp=_sint(cells.get('Experience')), tsi=_sint(cells.get('TSI')), salary=_sint(cells.get('Salary')))
            if row['tsi']:
                hist.append(row)
        m = re.search(r'PlayerForm_hplSkillLevel"\s+title="(\d+)"', raw)
        if m:
            out['form'] = int(m.group(1))
        m = re.search(r'StaminaSkill_hplSkillLevel"\s+title="(\d+)"', raw)
        if m:
            out['stamina'] = int(m.group(1))
        m = re.search(r'Expirience_hplSkillLevel"\s+title="(\d+)"', raw) or re.search(r'Experience_hplSkillLevel"\s+title="(\d+)"', raw)
        if m:
            out['xp'] = int(m.group(1))
    else:
        # copied text: tab-separated rows, newest first; the oldest row has full values, the rest show changes.
        # Only the "History" table (Date / Form / Stamina / ...): a tracker page also has the "Tracker skill
        # history" table with date rows, which must not be read as TSI history.
        hm = re.search(r'\n\s*Date\tForm[^\n]*\n', t)
        hist_text = t[hm.end():] if hm else ''
        rows = []
        for line in hist_text.splitlines():
            m = re.match(r'\s*(\d{1,2}[/.-]\d{1,2}[/.-]\d{4})\t(.*)$', line)
            if not m:
                continue
            c = (m.group(2).split('\t') + [''] * 5)[:5]
            rows.append((m.group(1), c))
        if rows and all(_sint(v) is not None and not v.strip()[:1] in '+-' + _DASH for v in rows[-1][1][:4]):
            cur = [_sint(v) for v in rows[-1][1]]
            full = [(rows[-1][0], list(cur))]
            for d, c in reversed(rows[:-1]):
                for i, v in enumerate(c):
                    dv = _sint(v)
                    if dv is not None and cur[i] is not None:
                        cur[i] = cur[i] + dv
                full.append((d, list(cur)))
            for d, c in reversed(full):
                hist.append(dict(date=d, form=c[0], stam=c[1], xp=c[2], tsi=c[3], salary=c[4]))
    # The page's own text: current form, stamina and experience (more exact than adding up the history's changes)
    m = re.search(r'In ([a-z-]+)(?:\s*[+\-' + _DASH + r']\d)?\s+form,\s*([a-z-]+)(?:\s*[+\-' + _DASH + r']\d)?\s+stamina', t)
    if m and m.group(1) in LEVEL_WORDS and m.group(2) in LEVEL_WORDS:
        out['form'], out['stamina'] = LEVEL_WORDS[m.group(1)], LEVEL_WORDS[m.group(2)]
    m = re.search(r'Has ([a-z -]+?)(?:\s*[+\-' + _DASH + r']\d)?\s+experience', t)
    if m and m.group(1).strip() in LEVEL_WORDS:
        out['xp'] = LEVEL_WORDS[m.group(1).strip()]
    _tracker(t, out)
    if hist:
        day_first = any(int(re.match(r'(\d+)', h['date']).group(1)) > 12 for h in hist)
        for h in hist:
            h['date'] = _date(h['date'], day_first)
        out['history'] = hist
        out.setdefault('form', hist[0]['form'])
        out.setdefault('stamina', hist[0]['stam'])
        out.setdefault('xp', hist[0]['xp'])
        out['updated'] = _date(upd, day_first) if upd else hist[0]['date']
    else:
        day_first = False
    for k in ('tracker_date', 'training_date'):
        if out.get(k + '_text'):
            out[k] = _date(out[k + '_text'], day_first)
    if lm:
        out['last_match_date'] = _date(lm, day_first)
    return out if 'tsi' in out else {}


def portal_slot(text):
    """'Middle Central Defender', 'Left winger', 'Right inner midfield', 'Keeper' ... -> 'GK'/'CD'/'WB'/'IM'/'W'/'FW' or None."""
    t = (text or '').lower()
    for word, slot in (('keeper', 'GK'), ('goalkeeper', 'GK'), ('back', 'WB'), ('defender', 'CD'), ('winger', 'W'),
                       ('wing', 'W'), ('midfield', 'IM'), ('forward', 'FW'), ('striker', 'FW')):
        if word in t:
            return slot
    return None


LEVEL_WORDS = {'non-existent': 0, 'disastrous': 1, 'wretched': 2, 'poor': 3, 'weak': 4, 'inadequate': 5, 'passable': 6,
               'solid': 7, 'excellent': 8, 'formidable': 9, 'outstanding': 10, 'brilliant': 11, 'magnificent': 12,
               'world class': 13, 'supernatural': 14, 'titanic': 15, 'extra-terrestrial': 16, 'mythical': 17,
               'magical': 18, 'utopian': 19, 'divine': 20}
_TRACK_SKILL = {'Keeper': 'GK', 'Defending': 'DE', 'Playmaking': 'PM', 'Winger': 'WI', 'Passing': 'Pas', 'Scoring': 'SC',
                'Set Pieces': 'SH'}
_POP_COLS = ['GK', 'DE', 'PM', 'WI', 'Pas', 'SC', 'SH']


def _tracker(t, out):
    """The tracker part of a Hattrick Portal page (players in a tracker): HTMS, skills with the Portal's sub-level
    estimate, the date the tracker saw them, the last training and the level-up history. Adds to out."""
    m = re.search(r'HTMS Points:\s*Ability:\s*(' + _NUM + r')\s*/\s*Potential:\s*(' + _NUM + ')', t)
    if m:
        out['htms'], out['htms28'] = float(_int(m.group(1))), float(_int(m.group(2)))
    sk = {}
    for m in re.finditer(r'\b(Keeper|Defending|Playmaking|Winger|Passing|Scoring|Set Pieces):\s*(\d{1,2})/20\s*(?:[A-Za-z][A-Za-z -]*[A-Za-z])?\s*([+-]\d+[.,]\d+)?', t):
        sub = float(m.group(3).replace(',', '.')) if m.group(3) else 0.0
        sk[_TRACK_SKILL[m.group(1)]] = (int(m.group(2)), sub)
    if len(sk) == 7:
        out['tracker_skills'] = sk
    # The national-team lists he's on name his position: 'Included in the lists: 41 WC 5. NFW, E. PNF, 0 EK selectie.'
    m = re.search(r'Included in the lists:?\s*([^\n]+)', t)
    if m:
        lt = _unlink(m.group(1))
        out['lists_text'] = lt.strip()
        out['list_positions'] = list_positions(lt)
    # The coaches' search filters he fits ('Suitable for the requirements: [u20] Defensa, 4. Mediocampista, ...')
    # and the list names in words, in any language ('Defensas centrales', 'Inners', 'Medios'): his kind of player
    m = re.search(r'Suitable for the requirements:?\s*(.+?)(?=Included in the lists|\n|$)', t)
    if m:
        out['req_text'] = _unlink(m.group(1)).strip()
    grp = tracker_group(out.get('req_text'), out.get('lists_text'))
    if grp:
        out['tracker_group'] = grp
    m = re.search(r'Skills in the tracker \(on (\d{1,2}[/.-]\d{1,2}[/.-]\d{4})\)', t)
    if m:
        out['tracker_date_text'] = m.group(1)
    m = re.search(r'Training was (\d{1,2}[/.-]\d{1,2}[/.-]\d{4})', t)
    if m:
        out['training_date_text'] = m.group(1)
    # level-up history: newest first; the oldest row has the full levels, the others +1 / +2 ...
    sm = re.search(r'Tracker skill history\s*\n(.*?)(?:\n\s*History\s*\n|$)', t, re.S)
    if sm:
        pops = []
        for line in sm.group(1).splitlines():
            m = re.match(r'\s*(\d{1,2}[/.-]\d{1,2}[/.-]\d{4})\t(.*)$', line)
            if not m:
                continue
            cells = (m.group(2).split('\t') + [''] * 7)[:7]
            pops.append((m.group(1), {k: c.strip() for k, c in zip(_POP_COLS, cells) if c.strip()}))
        if pops:
            out['tracker_pops'] = pops


# ---------------------------------------------------------------- Hattrick player page: "Salaries" tab
_SAL = re.compile(r'(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\s+(\d{1,3})\s+(\d{2})\s+(' + _NUM + r')\s*€?')


def parse_salaries(text):
    """The Salaries tab of a player's page (Date, Season, Age, Wage, +20%) -> {age: wage on that birthday, €, without
    the +20% abroad bonus}. One row per birthday; if an age shows twice (season change), the newest row counts."""
    out = {}
    for m in _SAL.finditer(_clean(text or '')):
        if m.group(6) == '-':
            continue
        age = int(m.group(5))
        if 16 <= age <= 45 and age not in out:
            out[age] = float(_int(m.group(6)))
    return out if len(out) >= 2 else {}


_SKILL_WORDS = {'Keeper': 'GK', 'Defending': 'DE', 'Playmaking': 'PM', 'Winger': 'WI', 'Passing': 'Pas',
                'Scoring': 'SC', 'Set Pieces': 'SH',
                'Keepen': 'GK', 'Verdedigen': 'DE', 'Positiespel': 'PM', 'Vleugelspel': 'WI', 'Passen': 'Pas',
                'Scoren': 'SC', 'Spelhervatten': 'SH'}


def parse_page_skills(text):
    """Skill levels on a player page you can see the skills of (your own players): {'DE': 12, ...} or {}."""
    out = {}
    for line in _clean(text or '').splitlines():
        for word, key in _SKILL_WORDS.items():
            m = re.match(r'\s*' + word + r'\b[^\d\n]*?(\d{1,2})\s*$', line)
            if m:
                out[key] = int(m.group(1))
    return out if len(out) >= 5 else {}


def salary_abroad(info, salaries):
    """True / False when the paid wage on his page vs his last birthday wage shows the +20% abroad bonus; else None."""
    try:
        w, last = float(info.get('wage') or 0), float(salaries[max(salaries)])
    except (TypeError, ValueError, KeyError):
        return None
    if not w or not last:
        return None
    if abs(w / last - 1.2) < 0.01:
        return True
    if abs(w / last - 1.0) < 0.01:
        return False
    return None


# position codes the NT lists use (the app's own codes plus the usual other spellings)
_LIST_CODES = {'NCD': 'NCD', 'OCD': 'OCD', 'CAD': 'CAD', 'NWB': 'NWB', 'SHWB': 'SHWB', 'OWB': 'NWB', 'DWB': 'NWB',
               'NIM': 'NIM', 'PDIM': 'PDIM', 'DIM': 'NIM', 'OIM': 'OIM-Q', 'NW': 'NW', 'WTM': 'WTM', 'OW': 'NW', 'DW': 'NW',
               'NFW': 'NFW', 'PNF': 'PNF', 'DFW': 'DFW', 'TDFW': 'DFW', 'TDF': 'DFW', 'GK': 'K', 'KEEPER': 'K',
               # just the kind of player ('03. WB+SPer (Selectie)', '06. WNG (Selectie)'): its normal position
               'WB': 'NWB', 'WBS': 'NWB', 'VV': 'NWB', 'CD': 'NCD', 'CDS': 'NCD', 'CV': 'NCD', 'IM': 'NIM', 'IMS': 'NIM',
               'CM': 'NIM', 'WNG': 'NW', 'WING': 'NW', 'VL': 'NW', 'FW': 'NFW', 'FWS': 'NFW', 'ST': 'NFW',
               # one-letter codes (Hungary, Dec 2026: '73_F_28+', '53_W_IMTW28+', '63_FTW+TDF_28+')
               'F': 'NFW', 'W': 'NW', 'FTW': 'NFW'}
# (SPer / SP = set-piece taker: not a position)


def _unlink(text):
    """'[03. WB+SPer (Selectie)](https://...),[(A ) BC Ager](https://...).' -> '03. WB+SPer (Selectie),(A ) BC Ager.'
    (a copy that kept the links: their addresses would otherwise be read as list names)."""
    t = re.sub(r'\]\(\s*https?://[^)\s]*\s*\)', '', str(text or ''))
    t = re.sub(r'https?://\S+', '', t)
    return t.replace('[', '')


def list_positions(text):
    """'41 WC 5. NFW, E. PNF, 0 EK selectie.' -> ['NFW', 'PNF'] (the app's codes, in the order they appear)."""
    out = []
    for tok in re.findall(r'(?<![A-Za-z])([A-Za-z]{1,6}(?:-[QH])?)(?![A-Za-z])', text or ''):
        # one letter only between '_' / digits ('73_F_28+'), so an initial like 'E. PNF' or '-A-2000' doesn't count
        if len(tok) == 1 and not re.search(r'(?:^|[_\d])' + tok + r'(?:[_\d]|$)', text):
            continue
        code = _LIST_CODES.get(tok.upper()) if tok.isupper() else None
        if code and code not in out:
            out.append(code)
    return out


# Words in NT list and filter names, in the languages coaches use: which kind of player (match slot) they mean.
# Checked in this order per name, so 'Defensas centrales' is CD, 'Lateral' WB, a bare 'Defensa' a defender (CD or WB).
_GROUP_WORDS = [
    ('GK', r'gk\b|keeper|goalkeeper|goalie|doelm[ae]n|porter[oa]|arquer[oa]|guardamet|goleir|guarda.?redes|portier|gardien|torw[aä]rt|torh[uü]ter|m[aå]lvakt|maalivaht|bramkar|kaleci|vratar|golman|portar|v[aä]ravavaht'),
    ('WB', r'wbs?\b|vv\b|wing.?backs?|wingbacks?|full.?backs?|laterai?s?|laterales|laterali|terzin|lat[eé]ral|au(?:ss|ß)enverteid|ytterback|boczn|vleugelverdedig|backs?\b|[aä][aä]rekaitsj'),
    ('CD', r'central.?defend|centre.?backs?|center.?backs?|defensas? centrales?|defensores? centrales?|zagueir|centrales?\b|difensor[ei] central|centrali\b|d[eé]fenseurs? centra|innenverteid|mittback|stoper|centrale verdedig|cd\b|cds\b|keskkaitsj'),
    ('W',  r'wng\b|wingers?|extrem[oa]s?|esterni?\b|ailiers?|fl[uü]gel|kantspel|vleugelspel|vleugels?\b|skrzyd|kanat|pontas?\b|wings?\b|[aä][aä]repoolkaitsj|[aä][aä]rem[aä]ngij'),
    ('FW', r'forwards?|strikers?|attackers?|delanter|atacante|avan[cç]ad|attaccant|punta\b|punte\b|attaquant|st[uü]rmer|anfallar|aanvaller|spits|napastn|forvet|golcu|fw\b|fws\b|r[uü]ndaj'),
    ('IM', r'inner|midfield|mediocamp|centrocamp|mediocentr|medios?\b|volantes?\b|meio.?camp|meias?\b|centrocampist|milieu|middenveld|mittelfeld|mittf[aä]lt|pomocnik|orta saha|playmaker|im\b|ims\b|poolkaitsj|keskv[aä]lj'),
    ('DEF', r'defen[sd]|defensor|verdedig|difensor|d[eé]fenseur|verteidiger|f[oö]rsvar|obro[nń]c|defans|savunma|kaitsj'),
]
_GROUP_RX = [(g, re.compile(r'(?<![a-z])(?:' + rx + r')', re.I)) for g, rx in _GROUP_WORDS]


def _fold(text):
    import unicodedata
    return ''.join(c for c in unicodedata.normalize('NFKD', str(text or '')) if not unicodedata.combining(c)).lower()


def name_group(name):
    """'41.1 CC WC Defensas centrales' -> 'CD', '[u20] Defensa' -> 'DEF', 'Candidatos Entrenables' -> None."""
    t = _fold(name)
    for g, rx in _GROUP_RX:
        if rx.search(t):
            return g
    return None


def tracker_group(req_text=None, lists_text=None):
    """The kind of player his Portal tracker filters and NT lists say he is: 'GK' / 'CD' / 'WB' / 'IM' / 'W' / 'FW',
    or None when they don't say (or don't agree). A list counts double, a filter once; a bare 'defender' half to
    CD and half to WB. He may have played somewhere else for training, so this says more than his last match."""
    score = {}
    for txt, wt in ((lists_text, 2.0), (req_text, 1.0)):
        for name in re.split(r',(?!\s*\d)', str(txt or '')):      # '92, 93 ,94' stays one name
            g = name_group(name)
            if g == 'DEF':
                score['CD'] = score.get('CD', 0) + wt / 2
                score['WB'] = score.get('WB', 0) + wt / 2
            elif g:
                score[g] = score.get(g, 0) + wt
    if not score:
        return None
    best = sorted(score.items(), key=lambda kv: -kv[1])
    if len(best) > 1 and best[1][1] >= best[0][1]:
        return None                    # a tie: let his last match decide
    return best[0][0]


# ---------------------------------------------------------------- the last matches on a Hattrick player page
# '14-11-2026  Lechuzas fc - Kwazulu  5 - 0  Inner Midfielder (92')  7' (with tabs from the browser, or run together
# when copied). The match type isn't in the text: the 📤 bookmark sends each row's icon titles / classes with it.
_POS_WORDS = {'Keeper': 'GK', 'Goalkeeper': 'GK', 'Central Defender': 'CD', 'Wing Back': 'WB', 'Inner Midfielder': 'IM',
              'Winger': 'W', 'Forward': 'FW',
              # Dutch
              'Doelman': 'GK', 'Centrale verdediger': 'CD', 'Vleugelverdediger': 'WB', 'Centrale middenvelder': 'IM',
              'Middenvelder': 'IM', 'Vleugelspeler': 'W', 'Aanvaller': 'FW'}
_POS_RX = r"(?:" + '|'.join(_POS_WORDS) + r")[^(\d\n]{0,30}\(\d{1,3}'?\)"
# (dates: 15-11-2026 on a Dutch page, 11-15-2026 or 11-6-2026 on an American one, 15.11.2026 elsewhere)
_MATCH_ROW = re.compile(r"(\d{1,2})[-./](\d{1,2})[-./](\d{4})\s*\[?(.+?)(?:\]\([^)]*\))?\s*(\d{1,2})\s*-\s*(\d{1,2})\s*((?:" + _POS_RX
                        + r"[\s,]*)+)\s*((?:1\d|20|\d)(?:[.,]5)?)?(?=\s|$|\d{1,2}[-./]\d{1,2}[-./]\d{4})")
# (stars 0-20: with one-digit dates '...(92')7' + '10-11-2026' was read as 71 stars and a date 0-11-2026)
# match type from the row's icons (title / alt / class), first hit wins: a national-team friendly is a friendly
MATCH_TYPES = [('friendly', r'friendl|exhibition|oefen|vriendschapp'),
               ('nt', r'national ?team|world ?cup|worldcup|continental|nations ?cup|\bu-?2[01]\b|\bnt\b|euro|copa america|asian cup|african cup'
                      r'|interland|nationale? (?:team|elftal|ploeg)|wereldkampioenschap|\bwk\b|\bek\b'),
               ('qualification', r'qualif|promotion|relegation|kwalificatie|promotie|degradatie'),
               ('masters', r'masters'),
               ('cup', r'\bcup\b|matchcup|emerald|ruby|sapphire|challenger|consolation|beker'),
               ('league', r'league|series|matchleague|competitie'),
               ('tournament', r'tournament|ladder|single match|toernooi')]
# how much a match says about his real position: national team most, competitive matches, friendlies are training
MATCH_TYPE_WEIGHT = {'nt': 3.0, 'league': 2.0, 'cup': 2.0, 'qualification': 2.0, 'masters': 2.0, 'tournament': 1.0,
                     'friendly': 0.25, 'weekend': 1.5, 'unknown': 1.0}
MATCH_TYPE_LABEL = {'nt': 'national team', 'league': 'league', 'cup': 'cup', 'qualification': 'qualifier',
                    'masters': 'masters', 'tournament': 'tournament', 'friendly': 'friendly (training)',
                    'weekend': 'type unknown, weekend (probably league)', 'unknown': 'type unknown'}


def match_type(icons):
    t = str(icons or '').lower()
    for name, rx in MATCH_TYPES:
        if re.search(rx, t):
            return name
    return None


def parse_page_matches(text=None, rows=None):
    """Last matches on his player page -> [dict(date, teams, score, slot, minutes, pos_text, stars, type)], newest
    first. rows: [{'text': row text, 'icons': its icon titles}] from the bookmark (gives the match type); else text."""
    import datetime as dt
    items = [(r.get('text') or '', r.get('icons') or '') for r in rows] if rows else [(text or '', '')]
    found = [(m, icons) for txt, icons in items for m in _MATCH_ROW.finditer(_clean(txt))]
    # month first (an American page: 11-15-2026) when some date can only be read that way and none the other way
    month_first = any(int(m.group(2)) > 12 for m, _ in found) and not any(int(m.group(1)) > 12 for m, _ in found)
    out = []
    for m, icons in found:
        a, b = int(m.group(1)), int(m.group(2))
        try:
            date = dt.date(int(m.group(3)), a, b) if month_first else dt.date(int(m.group(3)), b, a)
        except ValueError:
            continue
        parts = re.findall(r"(" + '|'.join(_POS_WORDS) + r")([^(\d\n]{0,30})\((\d{1,3})'?\)", m.group(7))
        if not parts:
            continue
        word, extra, mins = max(parts, key=lambda p: int(p[2]))     # the position he played longest
        typ = match_type(icons) if rows else None
        if typ is None:
            typ = 'weekend' if date.weekday() >= 5 else 'unknown'
        out.append(dict(date=date, teams=m.group(4).strip(), score=f'{m.group(5)} - {m.group(6)}',
                        slot=_POS_WORDS[word], minutes=int(mins), pos_text=(word + extra).strip(),
                        stars=float(m.group(8).replace(',', '.')) if m.group(8) else None, type=typ))
    return out


def match_position_analysis(matches):
    """Where he really plays: every match counts by its type (national team 3, league / cup 2, friendly 0.25: those
    are mostly training) and by his minutes. -> dict(main slot, share {slot: 0-1}, rows [(slot, share, {type: n})],
    main_text) or None."""
    score, kinds, texts = {}, {}, {}
    for m in matches or []:
        w = MATCH_TYPE_WEIGHT.get(m['type'], 1.0) * min(m['minutes'], 90) / 90.0
        score[m['slot']] = score.get(m['slot'], 0.0) + w
        kinds.setdefault(m['slot'], {})
        kinds[m['slot']][m['type']] = kinds[m['slot']].get(m['type'], 0) + 1
        texts.setdefault(m['slot'], []).append(m['pos_text'])
    tot = sum(score.values())
    if not tot:
        return None
    share = {s: v / tot for s, v in score.items()}
    order = sorted(share, key=lambda s: -share[s])
    main = order[0]
    return dict(main=main, share=share, rows=[(s, share[s], kinds[s]) for s in order],
                main_text=max(set(texts[main]), key=texts[main].count))