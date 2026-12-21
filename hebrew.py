"""Narration Studio - Hebrew for a narrator.
Prepares Hebrew text for text-to-speech: numbers -> words (gender aware), prices, phones, symbols.
prepare(text) -> (spoken_text, how) ; how = 'gemini' | 'local'. Gemini first (strict prompt), local rules as fallback."""
import re

FEM = ['אפס', 'אחת', 'שתיים', 'שלוש', 'ארבע', 'חמש', 'שש', 'שבע', 'שמונה', 'תשע', 'עשר']
MASC = ['אפס', 'אחד', 'שניים', 'שלושה', 'ארבעה', 'חמישה', 'שישה', 'שבעה', 'שמונה', 'תשעה', 'עשרה']
TEEN_FEM = ['עשר', 'אחת עשרה', 'שתים עשרה', 'שלוש עשרה', 'ארבע עשרה', 'חמש עשרה', 'שש עשרה', 'שבע עשרה', 'שמונה עשרה', 'תשע עשרה']
TEEN_MASC = ['עשרה', 'אחד עשר', 'שנים עשר', 'שלושה עשר', 'ארבעה עשר', 'חמישה עשר', 'שישה עשר', 'שבעה עשר', 'שמונה עשר', 'תשעה עשר']
TENS = ['', '', 'עשרים', 'שלושים', 'ארבעים', 'חמישים', 'שישים', 'שבעים', 'שמונים', 'תשעים']
HUND = ['', 'מאה', 'מאתיים', 'שלוש מאות', 'ארבע מאות', 'חמש מאות', 'שש מאות', 'שבע מאות', 'שמונה מאות', 'תשע מאות']
THOUSANDS = ['', 'אלף', 'אלפיים', 'שלושת אלפים', 'ארבעת אלפים', 'חמשת אלפים', 'ששת אלפים', 'שבעת אלפים', 'שמונת אלפים', 'תשעת אלפים', 'עשרת אלפים']
MONTHS = ['', 'ינואר', 'פברואר', 'מרץ', 'אפריל', 'מאי', 'יוני', 'יולי', 'אוגוסט', 'ספטמבר', 'אוקטובר', 'נובמבר', 'דצמבר']


def _below100(n, fem):
    if n <= 10:
        return (FEM if fem else MASC)[n]
    if n < 20:
        return (TEEN_FEM if fem else TEEN_MASC)[n - 10]
    t, u = divmod(n, 10)
    return TENS[t] if u == 0 else f'{TENS[t]} ו{(FEM if fem else MASC)[u]}'


def _below1000(n, fem):
    h, r = divmod(n, 100)
    parts = []
    if h:
        parts.append(HUND[h])
    if r:
        parts.append(_below100(r, fem))
    if len(parts) == 2:
        parts[1] = 'ו' + parts[1] if not parts[1].startswith('ו') else parts[1]
    return ' '.join(parts)


def num_he(n, fem=True):
    """0..999,999 -> Hebrew words. fem: feminine counting form (default, also used standalone)."""
    n = int(n)
    if n < 0 or n > 999999:
        return ' '.join((FEM)[int(c)] for c in str(abs(n)))
    if n < 1000:
        return _below1000(n, fem) if n else 'אפס'
    th, rest = divmod(n, 1000)
    if th <= 10:
        t = THOUSANDS[th]
    else:
        t = _below1000(th, False) + ' אלף'      # thousands are counted masculine: "עשרים אלף"
    if not rest:
        return t
    tail = _below1000(rest, fem)
    if rest < 100:                              # "אלף ושלוש"; "אלף מאתיים" is the spoken form
        tail = 'ו' + tail if not tail.startswith('ו') else tail
    return f'{t} {tail}'


def digits_he(s):
    return ' '.join(FEM[int(c)] for c in s if c.isdigit())


def phone_he(s):
    d = re.sub(r'\D', '', s)
    if d.startswith('972') and len(d) >= 11:
        d = '0' + d[3:]
    if len(d) == 10 and d.startswith('05'):
        g = [d[:3], d[3:6], d[6:]]
    elif len(d) == 9:
        g = [d[:2], d[2:5], d[5:]]
    else:
        g = [d[i:i + 3] for i in range(0, len(d), 3)]
    return ', '.join(digits_he(x) for x in g)


# ---------------------------------------------------------------- nouns: gender decides the number word
# m = masculine, f = feminine. Singular and plural forms; an unknown word falls back on -ות (f) / -ים (m).
_NOUN_SRC = {
    'm': 'שקל שקלים קילו קילוגרם קילוגרמים גרם גרמים ליטר ליטרים מיליליטר מטר מטרים סנטימטר סנטימטרים מארז מארזים בקבוק בקבוקים פריט פריטים מוצר מוצרים '
         'זוג זוגות חדר חדרים יום ימים שבוע שבועות חודש חודשים אחוז אחוזים כרטיס כרטיסים ילד ילדים אדם אנשים עוף עופות סטייק סטייקים שניצל שניצלים '
         'קרטון קרטונים גביע גביעים ארגז ארגזים מקום מקומות חלון חלונות שולחן שולחנות ארון ארונות דולר דולרים אירו יורו מגש מגשים',
    'f': 'אגורה אגורות יחידה יחידות חבילה חבילות קופסה קופסאות שקית שקיות דירה דירות קומה קומות שנה שנים שעה שעות דקה דקות שנייה שניות מנה מנות '
         'פרוסה פרוסות ארוחה ארוחות חתיכה חתיכות ביצה ביצים כוס כוסות נקניקיה נקניקיות בקבוקית בקבוקיות עגבנייה עגבניות לירה לירות מילה מילים אישה נשים עיר ערים',
}
NOUN = {}
for _g, _ws in _NOUN_SRC.items():
    for _w in _ws.split():
        NOUN[_w] = _g
PLURAL_ONLY = {w for w in NOUN if w.endswith(('ים', 'ות'))}


def noun_gender(word):
    """'m' / 'f' / None for the word right after a number."""
    return NOUN.get(word.strip('.,;:!?"\'()'))


def _noun_fem(word):
    g = noun_gender(word)
    if g:
        return g == 'f'
    w = word.strip('.,;:!?"\'()')
    if not w:
        return True
    return not w.endswith('ים')     # -ות, singular or unknown: feminine ("שבע עשרה")


def _count(n, word):
    """n + the word it counts -> the spoken pair. 1 follows the noun, 2 takes the construct form (שני / שתי)."""
    g = noun_gender(word)
    plural = word.strip('.,;:!?"\'()').endswith(('ים', 'ות'))
    if g is None and not plural:
        return num_he(n, True) + (' ' + word if word else '')           # unknown singular: counting form (feminine)
    fem = (g == 'f') if g else _noun_fem(word)
    if n == 1:
        return f'{word} ' + ('אחת' if fem else 'אחד')
    if n == 2:
        return ('שתי ' if fem else 'שני ') + word
    return f'{num_he(n, fem)} {word}'


# ---------------------------------------------------------------- repair of number words next to a noun (also on the writer's / reviewer's text)
_M2F = {'אחד': 'אחת', 'שני': 'שתי', 'שניים': 'שתיים', 'שלושה': 'שלוש', 'ארבעה': 'ארבע', 'חמישה': 'חמש', 'שישה': 'שש', 'שבעה': 'שבע', 'תשעה': 'תשע', 'עשרה': 'עשר'}
_F2M = {v: k for k, v in _M2F.items()}
_TEEN_M2F = {'שנים': 'שתים', 'אחד': 'אחת', 'שלושה': 'שלוש', 'ארבעה': 'ארבע', 'חמישה': 'חמש', 'שישה': 'שש', 'שבעה': 'שבע', 'תשעה': 'תשע'}
_TEEN_F2M = {v: k for k, v in _TEEN_M2F.items()}
_HE = '[א-ת]'
_NOUN_RE = '|'.join(sorted(map(re.escape, PLURAL_ONLY | {'קילו', 'גרם', 'ליטר', 'שקל', 'אגורה', 'יחידה', 'מטר'}), key=len, reverse=True))
_TEEN_RE = re.compile(rf'(?<!{_HE})(ו?)(שנים|שתים|אחד|אחת|שלושה|שלוש|ארבעה|ארבע|חמישה|חמש|שישה|שש|שבעה|שבע|תשעה|תשע)\s+(עשרה|עשר)\s+({_NOUN_RE})(?!{_HE})')
_NUM_RE = re.compile(rf'(?<!{_HE})(ו?)(אחד|אחת|שני|שתי|שניים|שתיים|שלושה|שלוש|ארבעה|ארבע|חמישה|חמש|שישה|שש|שבעה|שבע|תשעה|תשע|עשרה|עשר)\s+({_NOUN_RE})(?!{_HE})')


def fix_agreement(text):
    """'שתי שקלים' -> 'שני שקלים', 'שלוש שקלים' -> 'שלושה שקלים', 'שני יחידות' -> 'שתי יחידות', also inside 'עשרים ושלוש שקלים'.
    Only known nouns are touched (see NOUN); every other word is left alone."""
    def teen(m):
        pre, num, ten, noun = m.groups()
        if noun_gender(noun) == 'f':
            return f'{pre}{_TEEN_M2F.get(num, num)} עשרה {noun}'
        return f'{pre}{_TEEN_F2M.get(num, num)} עשר {noun}'

    def plain(m):
        pre, num, noun = m.groups()
        g = noun_gender(noun)
        num = _M2F.get(num, num) if g == 'f' else _F2M.get(num, num)
        if pre and num in ('שני', 'שתי'):
            num = 'שניים' if num == 'שני' else 'שתיים'
        if num in ('שניים', 'שתיים'):          # a bare "two" in front of a noun is the construct form
            num = ('שתיים' if g == 'f' else 'שניים') if pre else ('שתי' if g == 'f' else 'שני')   # "22 שקלים": שניים; alone: שני
        if num in ('אחד', 'אחת'):               # "one" in front of a noun is not repaired by gender alone
            return m.group(0)
        return f'{pre}{num} {noun}'
    both = re.compile(_TEEN_RE.pattern + '|' + _NUM_RE.pattern)       # one pass: a teen is never re-read as a ten

    out, pos = [], 0
    for m in both.finditer(text):
        out.append(text[pos:m.start()])
        if m.group(2):
            out.append(teen(_Sub(m, 1)))
        else:
            out.append(plain(_Sub(m, 5)))
        pos = m.end()
    out.append(text[pos:])
    return ''.join(out)


class _Sub:
    """a view on a match of the combined pattern, so the helpers see their own groups."""
    def __init__(self, m, first):
        self.m, self.first = m, first

    def groups(self):
        n = 4 if self.first == 1 else 3
        return self.m.groups()[self.first - 1:self.first - 1 + n]

    def group(self, i=0):
        return self.m.group(0) if i == 0 else self.groups()[i - 1]


# ---------------------------------------------------------------- abbreviations, fine print
MEAS = r'(?:קילו|קילוגרם|גרם|ליטר|מיליליטר|מטר|סנטימטר|אחוז)'
ABBR = [   # empty replacement = not read on air
    (r'(?<![א-ת])ק["״]ג(?![א-ת])', 'קילו'),
    (r'(?<![א-ת])מ["״]ל(?![א-ת])', 'מיליליטר'),
    (r'(?<![א-ת])ס["״]מ(?![א-ת])', 'סנטימטר'),
    (r'(?<![א-ת])יח[\'׳](?![א-ת])', 'יחידה'),
    (r'(?<![א-ת])מס[\'׳](?![א-ת])', 'מספר'),
    (r'(?<![א-ת])ע["״]?ע(?![א-ת])', 'עם עור'),          # frozen fish: skin-on (assumption, confirm with the advertiser)
    (r'(?<![א-ת])בע["״]מ(?![א-ת])', 'בערבון מוגבל'),
    (r'(?<![א-ת])ט\.\s?ל\.\s?ח\.?|(?<![א-ת])ט["״]לח(?![א-ת])', ''),             # fine print is not read in a spot
    (r'[*★✱]+', ''),
]


def expand_abbreviations(t):
    for pat, rep in ABBR:
        t = re.sub(pat, rep, t)
    return t


# ---------------------------------------------------------------- pronunciation: written -> how to say it
_HE_MARKS = 'א-ת\u0591-\u05C7'


def say_rows(rows):
    out = []
    for r in rows or []:
        if isinstance(r, str) and '=' in r:
            a, c = r.split('=', 1)
            if a.strip():
                out.append((a.strip(), c.strip()))
    return out


def apply_pronunciation(text, rows):
    """whole-word replace (a Hebrew prefix like ב / ל / ה / ו stays in front: במזוז -> במָזוּז). Never touches [tags]."""
    pairs = sorted(say_rows(rows), key=lambda p: -len(p[0]))
    if not pairs:
        return text
    parts = re.split(r'(\[[^\]]{1,40}\])', text)
    for i in range(0, len(parts), 2):
        for a, c in pairs:
            rx = re.compile(rf'(?<![{_HE_MARKS}])([וכלבמשה]{{0,3}})({re.escape(a)})(?![{_HE_MARKS}])')
            parts[i] = rx.sub(lambda m: m.group(1) + c, parts[i])
    return ''.join(parts)


def finalize(text, rows=None):
    """everything between the approved copy and the narrator: digits and symbols to words, number/noun agreement repaired,
    abbreviations, then the pronunciation rows (advertiser first, then global)."""
    t = fix_agreement(local_prepare(text or ''))
    t = apply_pronunciation(t, rows)
    t = re.sub(r'[ \t]{2,}', ' ', t)
    t = re.sub(r'\s+([,.!?])', r'\1', t)
    return t.strip()


# ---------------------------------------------------------------- the converter
_MONTH_RE = '(?:' + '|'.join(MONTHS[1:]) + ')'


def _day(d, the=False):
    return 'ראשון' if (d == 1 and the) else num_he(d, False)


def _date_text(d, mo, y, the=False):
    s = f'{_day(d, the)} ב{MONTHS[mo]}'
    if y:
        y = int(y)
        y = y + 2000 if y < 100 else y
        s += ' ' + (('אלפיים ' + num_he(y - 2000, True)) if 2001 <= y <= 2099 else num_he(y, True))
    return s


def _price_words(v):
    return price_he(float(str(v).replace(',', '')))


def local_prepare(text):
    tags = []

    def keep(m):
        tags.append(m.group(0))
        return chr(0xE000 + len(tags) - 1)
    t = re.sub(r'\[[^\]]{1,40}\]', keep, text)
    t = expand_abbreviations(t)
    t = re.sub(r'(?<=[א-ת])[-־](?=\d)', '', t)                      # ב-12.90 -> ב12.90
    t = re.sub(r'(?<![\d.,])(\d{1,2})(\s+)ב(?=\d)', lambda m: num_he(int(m.group(1)), True) + ' ב', t)   # "3 ב-12.90": the quantity is a bare number
    t = re.sub(r'(?<!\d)(?:\+972[-\s]?|0)\d{1,2}[-\s]?\d{3}[-\s]?\d{4}(?!\d)', lambda m: phone_he(m.group(0)), t)

    def rng(m):
        d1, m1, d2, m2, y = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), m.group(5)
        if not (1 <= m1 <= 12 and 1 <= m2 <= 12 and 1 <= d1 <= 31 and 1 <= d2 <= 31):
            return m.group(0)
        a = _day(d1) + ('' if m1 == m2 else f' ב{MONTHS[m1]}')
        return f'מ{a} עד ' + _date_text(d2, m2, y)
    t = re.sub(r'(?<![\d/.])(\d{1,2})/(\d{1,2})\s*[-–]\s*(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?(?![\d/])', rng, t)

    def date(m):
        d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
        if not 1 <= mo <= 12 or not 1 <= d <= 31:
            return m.group(0)
        return _date_text(d, mo, y)
    t = re.sub(r'(?<![\d/.])(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?(?![\d/])', date, t)
    t = re.sub(r'(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{2,4})(?![\d])', date, t)
    t = re.sub(r'(?:(?<=עד )|(?<=מתאריך )|(?<=בתאריך )|(?<=ב)|(?<=ה)|(?<=מ)|(?<=ל))(\d{1,2})\.(\d{1,2})(?!\d|\.\d)',
               lambda m: _date_text(int(m.group(1)), int(m.group(2)), None) if 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(1)) <= 31 else m.group(0), t)
    t = re.sub(rf'(ה?)(?<![\d.])(\d{{1,2}})(?=\s+[בלמ]?{_MONTH_RE})', lambda m: m.group(1) + _day(int(m.group(2)), bool(m.group(1))), t)

    def time_(m):
        h, mi = int(m.group(1)), int(m.group(2))
        if h > 24 or mi > 59:
            return m.group(0)
        return num_he(h) if mi == 0 else (f'{num_he(h)} ו{num_he(mi)}' if mi < 10 else f'{num_he(h)} {num_he(mi)}')
    t = re.sub(r'(?<![\d:])(\d{1,2}):(\d{2})(?![\d:])', time_, t)
    money = r'(\d[\d,]*(?:\.\d+)?)'
    t = re.sub(rf'₪\s*{money}|{money}\s*(?:₪|ש["״]ח|שח(?![א-ת])|שקלים|שקל(?![א-ת]))',
               lambda m: _price_words(m.group(1) or m.group(2)), t)

    def pct(m):
        v = m.group(1).replace(',', '')
        return 'אחוז אחד' if v == '1' else _dec(v, True) + ' אחוז'
    t = re.sub(r'(\d[\d,]*(?:\.\d+)?)\s*%', pct, t)
    t = re.sub(r'(?<![\d.])(\d+(?:\.\d+)?)\s+אחוז(?![א-ת])', lambda m: ('אחוז אחד' if m.group(1) == '1' else _dec(m.group(1), True) + ' אחוז'), t)
    t = re.sub(r'(?<![\d.])(\d{1,2})\s*\+\s*(\d{1,2})(?![\d.])', lambda m: f'{num_he(int(m.group(1)), False)} פלוס {num_he(int(m.group(2)), False)}', t)

    def half(m):
        a, unit = int(m.group(1)), m.group(2)
        if a == 0:
            return f'חצי {unit}'
        if a == 1:
            return f'{unit} וחצי'
        return f'{num_he(a, _noun_fem(unit))} וחצי {unit}'
    t = re.sub(rf'(?<![\d.])(\d+)\.5(?!\d)\s+({MEAS}|{_NOUN_RE})(?![א-ת])', half, t)
    t = re.sub(rf'(?<![\d.])(\d+\.\d+)(?=\s+{MEAS}(?![א-ת]))', lambda m: _dec(m.group(1), True), t)
    # (?!\d|\.\d): a full stop that ends the sentence right after the number is not part of it ("ב-4.90.")
    t = re.sub(r'(?<![\d.,])(\d{1,5}\.\d{1,2})(?!\d|\.\d)', lambda m: price_he(float(m.group(1))) or m.group(0), t)   # a bare decimal in an ad is a price
    t = re.sub(r'(?<![\d.])(\d+\.\d+)(?!\d|\.\d)', lambda m: _dec(m.group(1), True), t)
    t = re.sub(r'(?<![\d.,])(\d[\d,]*)(?=\s+ל(?:קילו|יחידה|ליטר|מארז|מאה|-?100))', lambda m: _price_words(m.group(1)), t)
    t = re.sub(r'(?<![\d.,])(\d[\d,]*\d|\d)(?:(\s+)([א-ת][א-ת\'"״׳]*))?',
               lambda m: _int_phrase(m.group(1), m.group(3) or ''), t)
    t = re.sub(r'\s*&\s*', ' ו', t).replace('+', ' ועוד ')
    t = re.sub(r'\s*[|·•]\s*', ', ', t)
    t = re.sub(r'\s+[–—-]\s+', ', ', t)
    t = re.sub(r'[ \t]{2,}', ' ', t)
    t = re.sub('[\ue000-\ue0ff]', lambda m: tags[ord(m.group(0)) - 0xE000], t)
    return t.strip()


def _int_phrase(num, noun):
    n = int(num.replace(',', ''))
    if not noun:
        return num_he(n, True)
    if n in (1, 2) or noun_gender(noun) or noun.endswith(('ים', 'ות')):
        return _count(n, noun)
    return num_he(n, True) + ' ' + noun


def _dec(s, fem):
    s = s.replace(',', '')
    if '.' in s:
        a, b = s.split('.', 1)
        return f'{num_he(int(a), fem)} נקודה {digits_he(b)}'
    return num_he(int(s), fem)


PROMPT = ('אתה מכין טקסט עברי להקראה על ידי קריין. המר את הטקסט לצורה מדוברת, ושמור על המשמעות והמילים בדיוק.\n'
          'כללים:\n'
          '1. כל מספר הופך למילים בעברית בהתאמת מין למילה שאחריו: "3 חדרים" -> "שלושה חדרים", "2 דירות" -> "שתי דירות", '
          '"2 חדרים" -> "שני חדרים", "8 קומות" -> "שמונה קומות". מספר בשם או בכתובת (מספר בית) בלשון נקבה: "תל חי 17" -> "תל חי שבע עשרה".\n'
          '2. מחירים: "₪1,200" -> "אלף מאתיים שקלים"; אחוזים: "20%" -> "עשרים אחוז"; תאריכים ושעות במילים.\n'
          '3. מספרי טלפון נאמרים ספרה ספרה בקבוצות עם פסיק בין הקבוצות: "052-325-5191" -> "אפס חמש שתיים, שלוש שתיים חמש, חמש אחת תשע אחת".\n'
          '4. סימנים ("·", "|", "&", "+", "%", קווים מפרידים) הופכים למילים או לפסיק קצר. קיצורים נכתבים במלואם.\n'
          '5. תגיות בסוגריים מרובעים כמו [excited] נשארות בדיוק כפי שהן, באותו מקום.\n'
          '6. אסור להוסיף, להשמיט או לשנות מילים או משמעות. בלי ניקוד. בלי הסברים.\n'
          'החזר רק את הטקסט המוכן, בלי מירכאות ובלי הקדמה.\n\nהטקסט:\n')


def prepare(text, use_ai=False):
    """-> (spoken, how). Deterministic local rules (docs/hebrew-reading-rules.md); the model is no longer asked to say numbers,
    it only wrote 'שתי שקלים'-class mistakes. use_ai is kept for old callers and ignored."""
    return fix_agreement(local_prepare(text)), 'local'


# ---------------------------------------------------------------- prices the way a radio spot says them
UNIT_SAY = {'kg': 'לקילו', 'unit': 'ליחידה', '100g': 'למאה גרם', 'pack': 'למארז', 'liter': 'לליטר', '': ''}


def price_he(price):
    """The radio convention (docs/hebrew-reading-rules.md section 3):
    whole shekels -> with the noun, masculine: 'עשרה שקלים', 'שקל אחד', 'שני שקלים';
    shekels and agorot under 100 -> two bare numbers in the plain counting form (feminine), no nouns: 27.80 -> 'עשרים ושבע שמונים';
    x.50 -> 'עשרים ושבע וחצי' (1.50 -> 'שקל וחצי'); under a shekel -> 'תשעים אגורות';
    100 and over with agorot -> full form with both nouns."""
    try:
        agorot = int(round(float(price) * 100))
    except (TypeError, ValueError):
        return ''
    if agorot <= 0:
        return ''
    a, b = divmod(agorot, 100)
    if a == 0:
        return 'אגורה אחת' if b == 1 else 'שתי אגורות' if b == 2 else num_he(b, True) + ' אגורות'
    if b == 0:
        return 'שקל אחד' if a == 1 else 'שני שקלים' if a == 2 else num_he(a, False) + ' שקלים'
    if a >= 100:
        return num_he(a, False) + ' שקלים ו' + num_he(b, True) + ' אגורות'
    if b == 50:
        return 'שקל וחצי' if a == 1 else num_he(a, True) + ' וחצי'
    return num_he(a, True) + ' ' + num_he(b, True)


def say_price(price, unit=''):
    p = price_he(price)
    u = UNIT_SAY.get(unit or '', '')
    return (p + ' ' + u).strip() if p else ''


def split_segments(text, limit=40):
    """one long text -> its segments ("מקבצים"): one or more blank lines between paragraphs start a new segment.
    Lines inside a paragraph stay together; empty paragraphs are dropped."""
    t = str(text or '').replace('\r\n', '\n').replace('\r', '\n')
    parts = []
    for p in re.split(r'\n(?:[ \t\u00a0\u200e\u200f]*\n)+', t):
        p = '\n'.join(x for x in (re.sub(r'[ \t\u00a0]+', ' ', ln).strip() for ln in p.split('\n')) if x)
        if p:
            parts.append(p)
    return parts[:limit]


def words(text):
    """words a narrator actually says ([tags] are not spoken)."""
    return len(re.sub(r'\[[^\]]{1,40}\]', ' ', text or '').split())
