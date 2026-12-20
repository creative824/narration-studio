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
# plural nouns that look feminine/masculine against the usual -ות / -ים rule
FEM_EXC_IM = {'שנים', 'מילים', 'נשים', 'ערים', 'דקות'}
MASC_EXC_OT = {'שבועות', 'חלונות', 'מקומות', 'שולחנות', 'ארונות'}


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


def _noun_fem(word):
    w = word.strip('.,;:!?"\'()')
    if not w:
        return True
    if w in FEM_EXC_IM:
        return True
    if w.endswith('ים'):
        return False
    if w in MASC_EXC_OT:
        return False
    return True      # -ות, singular or unknown: feminine ("שבע עשרה")


def _int_words(m_txt, nxt):
    n = int(m_txt.replace(',', ''))
    nxt = nxt or ''
    counted = bool(nxt) and (nxt.strip('.,;:!?"\'()').endswith(('ים', 'ות')))
    fem = _noun_fem(nxt) if counted else True
    if n == 2 and counted:
        return 'שתי' if fem else 'שני'
    if n == 1 and counted:
        return 'אחת' if fem else 'אחד'
    return num_he(n, fem)


def local_prepare(text):
    tags = []

    def keep(m):
        tags.append(m.group(0))
        return chr(0xE000 + len(tags) - 1)
    t = re.sub(r'\[[^\]]{1,40}\]', keep, text)

    t = re.sub(r'(?<=[א-ת])-(?=\d)', '', t)
    # phones
    t = re.sub(r'(?<!\d)(?:\+972[-\s]?|0)\d{1,2}[-\s]?\d{3}[-\s]?\d{4}(?!\d)', lambda m: phone_he(m.group(0)), t)
    # prices
    def price(v):
        n = int(v.replace(',', '').split('.')[0])
        if n == 1:
            return 'שקל אחד'
        if n == 2:
            return 'שני שקלים'
        return num_he(n, False) + ' שקלים'
    t = re.sub(r'(?:₪\s*(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*(?:₪|ש"ח|שח|ש״ח))',
               lambda m: price(m.group(1) or m.group(2)), t)
    # percent
    t = re.sub(r'(\d[\d,]*(?:\.\d+)?)\s*%', lambda m: _dec(m.group(1), False) + ' אחוז', t)
    # dates dd/mm/yyyy or dd.mm.yy
    def date(m):
        d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
        if not 1 <= mo <= 12 or not 1 <= d <= 31:
            return m.group(0)
        s = f'{num_he(d, False)} ב{MONTHS[mo]}'
        if y:
            y = int(y)
            y = y + 2000 if y < 100 else y
            s += ' ' + num_he(y, False)
        return s
    t = re.sub(r'(?<!\d)(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?(?![\d])', date, t)
    # times
    def time_(m):
        h, mi = int(m.group(1)), int(m.group(2))
        if h > 24 or mi > 59:
            return m.group(0)
        return num_he(h) if mi == 0 else (f'{num_he(h)} ו{num_he(mi)}' if mi < 10 else f'{num_he(h)} {num_he(mi)}')
    t = re.sub(r'(?<!\d)(\d{1,2}):(\d{2})(?!\d)', time_, t)
    # decimals
    t = re.sub(r'(?<!\d)(\d+)\.(\d+)(?!\d)', lambda m: _dec(m.group(0), True), t)
    # remaining integers, gender from the following word
    def integer(m):
        rest = t[m.end():]
        nm = re.match(r'\s+([^\s\d]+)', rest)
        return _int_words(m.group(0), nm.group(1) if nm else '')
    t = re.sub(r'\d[\d,]*\d|\d', integer, t)
    # symbols
    t = re.sub(r'\s*&\s*', ' ו', t).replace('+', ' ועוד ')
    t = re.sub(r'\s*[|·•]\s*', ', ', t)
    t = re.sub(r'\s+[–—-]\s+', ', ', t)
    t = re.sub(r'[ \t]{2,}', ' ', t)
    t = re.sub('[\ue000-\ue0ff]', lambda m: tags[ord(m.group(0)) - 0xE000], t)
    return t.strip()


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


def prepare(text, use_ai=True):
    """-> (spoken, how)"""
    if use_ai:
        try:
            import gemini
            out = gemini.text([{'text': PROMPT + text}], temperature=0.1)
            out = out.strip().strip('`').strip()
            tags_ok = sorted(re.findall(r'\[[^\]]{1,40}\]', text)) == sorted(re.findall(r'\[[^\]]{1,40}\]', out))
            if out and tags_ok and not re.search(r'\d', out) and 0.5 < len(out) / max(1, len(text)) < 4:
                return out, 'gemini'
        except Exception:  # noqa: BLE001
            pass
    return local_prepare(text), 'local'


# ---------------------------------------------------------------- prices the way a radio spot says them
UNIT_SAY = {'kg': 'לקילו', 'unit': 'ליחידה', '100g': 'למאה גרם', 'pack': 'למארז', 'liter': 'לליטר', '': ''}


def price_he(price):
    """77.9 -> 'שבעים ושבעה תשעים' ; 10 -> 'עשרה שקלים' ; 0.9 -> 'תשעים אגורות'. Shekels are counted masculine."""
    try:
        agorot = int(round(float(price) * 100))
    except (TypeError, ValueError):
        return ''
    if agorot <= 0:
        return ''
    a, b = divmod(agorot, 100)
    if a == 0:
        return num_he(b, True) + ' אגורות'
    if b == 0:
        return 'שקל אחד' if a == 1 else 'שני שקלים' if a == 2 else num_he(a, False) + ' שקלים'
    if a >= 100:
        return num_he(a, False) + ' שקלים ו' + num_he(b, True) + ' אגורות'
    if b == 50 and a < 20:
        return num_he(a, False) + ' וחצי'
    return num_he(a, False) + ' ' + num_he(b, True)


def say_price(price, unit=''):
    p = price_he(price)
    u = UNIT_SAY.get(unit or '', '')
    return (p + ' ' + u).strip() if p else ''


def words(text):
    """words a narrator actually says ([tags] are not spoken)."""
    return len(re.sub(r'\[[^\]]{1,40}\]', ' ', text or '').split())
