"""Narration Studio - the server. A small stand-alone web app that only makes narrations:
  flyer (PDF / image) -> deals table -> radio copy that fits a length -> narrator audio
  text -> narrator audio
  a recorded take -> the same take in a narrator's voice (or the person's own voice, mastered)

Run:  python server.py        (settings: .env, see .env.example)
Who may enter: by default the studio is OPEN - whoever has the address works in one shared room ("studio").
With ACCESS_TOKENS set in .env (python config.py add <name>) entry is by a personal link <address>/#k=<token>: the
page trades the token for a cookie, every /api and /media request needs it, and each person has a room of their own.
There is nothing else on this server.

Per person (data/<name>/state.json): profiles (an advertiser - "מפרסם" on screen - and its saved settings), flyers, clips, the narrators' measured pace.
Every clip is a folder: output/<profile>/<date>/<job name>/ with the WAV, the MP3, the text, the settings and the source.
"""
import hmac
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from datetime import datetime
from itertools import zip_longest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

import config
import deals as dealsmod
import engine
import hebrew
import music as musiclib
import saying

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, 'static')
LOCK = threading.RLock()
PREVIEW_LOCK = threading.Lock()
PAID = threading.Semaphore(2)             # narrator requests running at once, for everybody together
TEXT_MAX = 1500
SEG_MAX = 20                              # segments in one job
SEG_GAP = 0.6                             # seconds of extra silence between segments in the joined file
SAY_REC_MAX = 4 * 1024 * 1024             # a recorded word
JOIN_LOCK = threading.Lock()
FLYER_MAX = 25 * 1024 * 1024
TAKE_MAX = 80 * 1024 * 1024
MUSIC_MAX = musiclib.MAX_BYTES
KEEP_CLIPS = 300
REMINDER = 'לפני מסירה: להאזין ולאשר שההגייה, המלל והפרטים נכונים, ולהשלים את העריכה ב-Audacity.'
SECONDS = (10, 15, 20, 30, 45, 60)
FLYER_EXT = {'.pdf': b'%PDF', '.png': b'\x89PNG', '.jpg': b'\xff\xd8', '.jpeg': b'\xff\xd8', '.webp': b'RIFF'}
TAKE_EXT = ('.mp3', '.m4a', '.aac', '.wav', '.ogg', '.oga', '.opus', '.flac', '.amr', '.3gp', '.webm', '.mp4', '.mov', '.weba')
STATIC_FILES = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
                '/app.css': ('app.css', 'text/css; charset=utf-8'), '/favicon.svg': ('favicon.svg', 'image/svg+xml')}
MIME = {'.mp3': 'audio/mpeg', '.wav': 'audio/wav', '.zip': 'application/zip'}
MIME.update(musiclib.MIME)


class Refuse(ValueError):
    """something the person should be told, in Hebrew."""


def now():
    return datetime.now().isoformat(timespec='seconds')


def new_id(prefix):
    return prefix + uuid.uuid4().hex[:10]


# ---------------------------------------------------------------- per-person state
def user_dir(user):
    d = os.path.join(config.data_dir(), user)
    os.makedirs(d, exist_ok=True)
    return d


def read_state(user):
    try:
        with open(os.path.join(user_dir(user), 'state.json'), encoding='utf-8') as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    for k, v in (('profiles', []), ('flyers', []), ('clips', []), ('rate', {}), ('say', []), ('sayNo', [])):
        s.setdefault(k, v)
    return s


def write_state(user, s):
    path = os.path.join(user_dir(user), 'state.json')
    with open(path + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(path + '.tmp', path)


def change(user, fn):
    with LOCK:
        s = read_state(user)
        out = fn(s)
        write_state(user, s)
        return out


def update_item(user, kind, iid, **fields):
    def fn(s):
        it = next((x for x in s[kind] if x['id'] == iid), None)
        if it is not None:
            it.update(fields)
        return it
    return change(user, fn)


def recover():
    """after a restart nothing is in the works any more: say so instead of spinning forever."""
    for name in os.listdir(config.data_dir()):
        if os.path.isfile(os.path.join(config.data_dir(), name, 'state.json')):
            def fn(s):
                for it in s['clips'] + s['flyers']:
                    if it.get('status') == 'working':
                        it.update(status='error', error='העבודה נקטעה כשהשרת הופעל מחדש. אפשר להכין שוב')
            change(name, fn)


# ---------------------------------------------------------------- daily allowance
def usage_today(user):
    try:
        with open(os.path.join(user_dir(user), 'usage.json'), encoding='utf-8') as f:
            return int(json.load(f).get(datetime.now().strftime('%Y-%m-%d'), 0))
    except (OSError, ValueError):
        return 0


def spend(user, credits):
    with LOCK:
        path = os.path.join(user_dir(user), 'usage.json')
        try:
            with open(path, encoding='utf-8') as f:
                u = json.load(f)
        except (OSError, ValueError):
            u = {}
        day = datetime.now().strftime('%Y-%m-%d')
        u[day] = int(u.get(day, 0)) + int(credits)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(dict(sorted(u.items())[-60:]), f)


def allow(me, need):
    """raise when this request would pass the person's daily allowance or the account's balance."""
    left = me['daily_credits'] - usage_today(me['name'])
    if me['daily_credits'] and need > left:
        raise Refuse(f'המכסה היומית כמעט נגמרה (נשארו {max(0, left):,} מתוך {me["daily_credits"]:,}). היא מתחדשת בחצות')
    c = engine.credits()
    if c and need > c['left']:
        raise Refuse('נגמרה יתרת הקריינות החודשית בחשבון. צריך לפנות לבעל המערכת')


# ---------------------------------------------------------------- profiles (a store and its settings)
def clean_profile(b, old=None):
    s = lambda k, n: ' '.join(str(b.get(k) or '').split())[:n]   # noqa: E731
    name = s('name', 40)
    if not name:
        raise Refuse('צריך שם למפרסם')
    lines = lambda k, n, m: [' '.join(str(x).split())[:m] for x in (b.get(k) if isinstance(b.get(k), list) else str(b.get(k) or '').split('\n')) if str(x).strip()][:n]   # noqa: E731
    say = clean_say_rows(b.get('say') if isinstance(b.get('say'), list) else str(b.get('say') or ''))
    try:
        count = max(0, min(12, int(b.get('count') or 0)))
    except (TypeError, ValueError):
        count = 0
    return {'id': (old or {}).get('id') or new_id('p'), 'name': name, 'store': s('store', 60) or name,
            'voice': b.get('voice') if engine.voice_ok(b.get('voice')) else '', 'style': b.get('style') if b.get('style') in engine.STYLES else 'radio',
            'energy': b.get('energy') if b.get('energy') in engine.ENERGY else 'normal',
            'openers': lines('openers', 12, 120), 'opener': s('opener', 120),
            'closer': b.get('closer') if b.get('closer') in ('none', 'short', 'full', 'custom') else 'short', 'closerText': s('closerText', 160),
            'seconds': int(b.get('seconds')) if str(b.get('seconds')).isdigit() and int(b.get('seconds')) in SECONDS else 20, 'count': count,
            'categories': lines('categories', 20, 30), 'say': say, 'folder': s('folder', 40), 'music': engine.clean_music_opts(b.get('music')), 'created': (old or {}).get('created') or now()}


def safe_name(t, limit=70):
    """a readable folder / file name: Hebrew stays, what Windows refuses goes."""
    t = re.sub(r'[\\/:*?"<>|\x00-\x1f]', ' ', str(t or ''))
    t = ' '.join(t.split()).strip(' .')[:limit].strip(' .')
    return t or 'קריינות'


def say_rows(me, profile):
    """pronunciation rows in priority order: this advertiser's, then the room's global list."""
    return list((profile or {}).get('say') or []) + list(read_state(me['name']).get('say') or [])


def apply_say(text, profile, me=None):
    """digits to words, number/noun agreement, abbreviations and the pronunciation rows: what the narrator is sent."""
    return hebrew.finalize(text, say_rows(me, profile) if me else (profile or {}).get('say'))


# ---------------------------------------------------------------- clips
def job_folder(profile, title):
    root = os.path.join(config.output_dir(), safe_name((profile or {}).get('folder') or (profile or {}).get('name') or 'כללי', 40),
                        datetime.now().strftime('%Y-%m-%d'))
    base = f'{safe_name(title, 60)} - {datetime.now().strftime("%H-%M")}'
    path, i = os.path.join(root, base), 2
    with LOCK:
        while os.path.exists(path):
            path, i = os.path.join(root, f'{base} ({i})'), i + 1
        os.makedirs(path)
    return path


def new_clip(me, kind, title, profile, **fields):
    clip = {'id': new_id('c'), 'kind': kind, 'name': safe_name(title, 60), 'created': now(), 'date': datetime.now().strftime('%Y-%m-%d'),
            'profile': (profile or {}).get('id') or '', 'profileName': (profile or {}).get('name') or '', 'status': 'working', 'step': 'מתחיל'}
    clip.update(fields)

    def fn(s):
        s['clips'].insert(0, clip)
        for old in s['clips'][KEEP_CLIPS:]:                 # the list on screen is trimmed; the folders on disk stay
            old['hidden'] = True
        s['clips'] = s['clips'][:KEEP_CLIPS]
    change(me['name'], fn)
    return clip


def clean_music(m):
    """the music choice from the page -> engine options (or None). A track that is not in the library is refused."""
    o = engine.clean_music_opts(m)
    if o and not musiclib.get(o['track']):
        raise Refuse('קטע המוזיקה שנבחר לא נמצא בספרייה')
    return o


def music_label(o):
    t = musiclib.get((o or {}).get('track'))
    return f"{t['name']}, {engine.MUSIC_LEVELS[o['level']]['label']}" if t else ''


def music_note(o, st):
    return {'track': (musiclib.get(o['track']) or {}).get('name'), 'level': engine.MUSIC_LEVELS[o['level']]['label'], 'intro_s': o['intro'], 'tail_s': o['tail'],
            'ducking': o['duck'], 'start': 'מההתחלה' if o['start'] == 'begin' else f"אקראי ({st.get('music_start')} שניות)", 'music_gain_db': st.get('music_gain_db')}


def finish(me, clip, folder, raw, text, spoken, settings, source=None, tempo=1.0, base=None, music=None):
    """master the narrator's raw audio into the job folder and write everything that belongs with it."""
    name = base or os.path.basename(folder)
    sfx = (' ' + name[len(os.path.basename(folder)):].strip()) if base and base != os.path.basename(folder) else ''     # " v2" for a re-read
    if music:                       # the voice-only master stays next to the mixed one; the mix is made from it (after the voice mastering)
        dry = name + ' - קול בלבד'
        dst = engine.master(raw, os.path.join(folder, dry), clip['style'], clip.get('voice') or '', tempo)
        st = engine.mix_music(os.path.join(folder, dry + '.wav'), musiclib.path_of(music['track']), os.path.join(folder, name), music, clip['style'])
        st.update(dry_name=dry, music_label=music_label(music), dry_lufs=dst['lufs'], dry_peak=dst['peak'])
        settings = dict(settings, music=music_note(music, st), voice_only_file=dry, voice_only_lufs=dst['lufs'], voice_only_true_peak_db=dst['peak'])
    else:
        st = engine.master(raw, os.path.join(folder, name), clip['style'], clip.get('voice') or '', tempo)
    with open(os.path.join(folder, f'מלל{sfx}.txt'), 'w', encoding='utf-8') as f:
        f.write(text.strip() + '\n')
        if spoken and spoken.strip() != text.strip():
            f.write('\n--- כפי שנשלח לקריין ---\n' + spoken.strip() + '\n')
    settings = dict(settings, name=clip['name'], created=clip['created'], kind=clip['kind'], profile=clip['profileName'], voice=clip.get('voiceLabel'),
                    style=engine.STYLES[clip['style']]['label'], energy=engine.ENERGY[clip.get('energy') or 'normal']['label'],
                    duration=st['dur'], loudness_lufs=st['lufs'], true_peak_db=st['peak'], lra=st['lra'], bass_db=st.get('bass'), tempo=round(tempo, 3),
                    delivery_checks=st.get('checks') or [], narrator_source='ElevenLabs MP3 192 kbps, decoded and processed from there', before_delivery=REMINDER)
    with open(os.path.join(folder, f'הגדרות{sfx}.json'), 'w', encoding='utf-8') as f:
        json.dump(settings, f, ensure_ascii=False, indent=1)
    if source and os.path.isfile(source[0]) and not any(x.startswith('מקור') for x in os.listdir(folder)):
        shutil.copyfile(source[0], os.path.join(folder, 'מקור - ' + safe_name(os.path.splitext(source[1])[0], 50) + os.path.splitext(source[0])[1].lower()))
    return st


def done(me, clip, folder, st, base=None, **fields):
    name = base or os.path.basename(folder)
    update_item(me['name'], 'clips', clip['id'], status='ready', step='', folder=folder, file=name, dur=st['dur'],
                stats={k: st.get(k) for k in ('lufs', 'peak', 'lra', 'bass')}, warn=st.get('warn') or [], checks=st.get('checks') or [],
                made=now(), dryFile=st.get('dry_name') or '', music=st.get('music_label') or '', **fields)


def guard(me, clip, work):
    """run one clip job; whatever goes wrong ends as a message on the clip, never as a spinner."""
    def run():
        try:
            with PAID:
                work()
        except (Refuse, engine.EngineError, ValueError) as e:
            update_item(me['name'], 'clips', clip['id'], status='error', error=str(e)[:240], step='')
        except Exception as e:  # noqa: BLE001
            log(f'job {clip["id"]} failed: {type(e).__name__}: {e}')
            update_item(me['name'], 'clips', clip['id'], status='error', error='ההפקה נכשלה. אפשר לנסות שוב', step='')
        engine.credits(fresh=True)
    threading.Thread(target=run, daemon=True).start()


def step(me, clip, text):
    update_item(me['name'], 'clips', clip['id'], step=text)


def say_paid(me, text, voice, out, energy):
    """one narrator call, counted against the allowance."""
    need = len(engine.with_energy(text, energy))
    allow(me, need)
    n = engine.speak(text, voice, out, energy)
    spend(me['name'], n)


def pick_voice(b, profile=None):
    v = b.get('voice') or (profile or {}).get('voice') or ''
    if not engine.voice_ok(v):
        vs = engine.voices()
        if not vs:
            raise Refuse('אין קולות זמינים. צריך לבדוק את מפתח ElevenLabs')
        v = vs[0]['id']
    return v


def find_profile(s, pid):
    return next((p for p in s['profiles'] if p['id'] == pid), None)


def clip_from_text(me, b):
    """POST /api/clip {kind: 'text', text, convert, voice, style, energy, profile, name}"""
    text = (b.get('text') or '').strip()
    if not text:
        raise Refuse('כתוב קודם את הטקסט שיוקרא')
    if len(text) > TEXT_MAX:
        raise Refuse(f'הטקסט ארוך מדי ({len(text)} תווים). המקסימום הוא {TEXT_MAX}')
    s = read_state(me['name'])
    profile = find_profile(s, b.get('profile'))
    voice = pick_voice(b, profile)
    allow(me, len(text))
    music = clean_music(b.get('music'))
    title = b.get('name') or ' '.join(text.split()[:5])
    clip = new_clip(me, 'text', title, profile, text=text, voice=voice, voiceLabel=engine.voice_label(voice),
                    style=b.get('style') if b.get('style') in engine.STYLES else 'radio', energy=b.get('energy') if b.get('energy') in engine.ENERGY else 'normal')

    def work():
        spoken = apply_say(text, profile, me)      # read exactly as written: reading rules + pronunciation rows, no model rewrite
        folder = job_folder(profile, clip['name'])
        with tempfile.TemporaryDirectory(prefix='ns-') as tmp:
            raw = os.path.join(tmp, 'raw.mp3')
            step(me, clip, 'הקריין מקריא')
            say_paid(me, spoken, voice, raw, clip['energy'])
            step(me, clip, 'מאסטרינג')
            st = finish(me, clip, folder, raw, text, spoken, {}, music=music)
        done(me, clip, folder, st, spoken=spoken, musicOpts=music)
    guard(me, clip, work)
    return {'ok': True, 'id': clip['id']}


def make_script(me, b):
    """POST /api/script {flyer, categories, opener, closer, closerText, seconds, count, energy, voice, profile}
    -> {script, n, text, est}: the copy, how many deals fit, and the expected length. Costs nothing."""
    s = read_state(me['name'])
    fl = next((f for f in s['flyers'] if f['id'] == b.get('flyer') and f.get('status') == 'ready'), None)
    if not fl:
        raise Refuse('העלון לא נמצא. אפשר להעלות אותו שוב')
    profile = find_profile(s, b.get('profile'))
    cats = [c for c in (b.get('categories') or []) if isinstance(c, str)]
    pool = [d for d in fl['deals'] if d.get('on') is not False and (not cats or d['category'] in cats)]
    if not pool:
        raise Refuse('אין מבצעים מסומנים בקטגוריות שנבחרו')
    seconds = int(b.get('seconds')) if str(b.get('seconds')).isdigit() and 5 <= int(b.get('seconds')) <= 120 else 20
    try:
        count = max(0, min(12, int(b.get('count') or 0)))
    except (TypeError, ValueError):
        count = 0
    # deals with a badge first, so the strongest ones are the candidates when the flyer has more than a spot can hold
    groups = {}
    for d in sorted(pool, key=lambda d: not d['badges']):
        groups.setdefault(d['category'], []).append(d)
    pool = [d for row in zip_longest(*groups.values()) for d in row if d][:max(14, count)]   # every category gets its turn
    closer = b.get('closer') if b.get('closer') in ('none', 'short', 'full', 'custom') else 'short'
    voice = pick_voice(b, profile)
    flyer = dict(fl, store=(profile or {}).get('store') or fl.get('store'))
    script = dealsmod.write_script(flyer, pool, ' '.join(str(b.get('opener') or '').split())[:160], 'none' if closer == 'custom' else closer,
                                   b.get('energy') if b.get('energy') in engine.ENERGY else 'normal', brief=seconds <= 15)
    own = {d['id']: d['line'] for d in pool if d.get('line')}
    for ln in script['lines']:                                   # a deal the person corrected is said the way they wrote it
        if ln['id'] in own:
            ln.update(text=own[ln['id']], words=hebrew.words(own[ln['id']]), say='', own=True)
    if closer == 'custom':
        script['closer'] = hebrew.prepare(' '.join(str(b.get('closerText') or '').split())[:160])[0] if b.get('closerText') else ''
    # the review before the narrator: Hebrew, numbers in words, every price against the flyer; line for line
    keep = dealsmod.protected_names(flyer, pool)
    rv = dealsmod.review('', pool, lines=[script['opener']] + [ln['text'] for ln in script['lines']] + [script['closer']], keep=keep)
    fx = rv['fixed']
    script['opener'], script['closer'] = ('' if fx[0] == '-' else fx[0]), ('' if fx[-1] == '-' else fx[-1])
    if b.get('opener'):                                          # the person's own opener is never rewritten
        script['opener'] = dealsmod._spoken(b['opener'])
    for ln, t in zip(script['lines'], fx[1:-1]):
        if ln.get('own') or (ln.get('say') and ln['say'] not in t):   # a reviewer may polish the wording, never the price or a corrected line
            continue
        t = hebrew.fix_agreement(t)
        ln.update(text=t, words=hebrew.words(t))
    rate = s['rate'].get(voice) or dealsmod.WORDS_PER_SEC
    n = dealsmod.fit(script, seconds, rate, count)
    text = dealsmod.join(script, n)
    names = {d['id']: d['name'] for d in fl['deals']}
    for ln in script['lines']:
        ln['name'] = names.get(ln['id'], '')
    return {'ok': True, 'script': script, 'n': n, 'text': text, 'est': round(hebrew.words(text) / rate + 0.48, 1), 'seconds': seconds, 'rate': round(rate, 2), 'notes': rv['notes'], 'reviewOk': rv['ok']}


def clip_from_flyer(me, b):
    """POST /api/clip {kind: 'flyer', flyer, script, n, text?, seconds, count, voice, style, energy, profile, label}
    With the script untouched the system fits the length itself (drops or adds deal lines, re-reads at most twice).
    With an edited text it is read as written and only nudged in speed (up to 10%)."""
    s = read_state(me['name'])
    fl = next((f for f in s['flyers'] if f['id'] == b.get('flyer')), None)
    script = b.get('script') if isinstance(b.get('script'), dict) else None
    if not fl or not script or not isinstance(script.get('lines'), list) or not script['lines']:
        raise Refuse('צריך קודם לכתוב את המלל')
    script = {'opener': str(script.get('opener') or '')[:300], 'closer': str(script.get('closer') or '')[:300],
              'lines': [{'id': str(x.get('id'))[:12], 'text': str(x.get('text') or '')[:300], 'words': hebrew.words(str(x.get('text') or '')), 'name': str(x.get('name') or '')[:90]}
                        for x in script['lines'][:14] if isinstance(x, dict) and str(x.get('text') or '').strip()]}
    profile = find_profile(s, b.get('profile'))
    voice = pick_voice(b, profile)
    seconds = int(b.get('seconds')) if str(b.get('seconds')).isdigit() and 5 <= int(b.get('seconds')) <= 120 else 20
    try:
        count = max(0, min(12, int(b.get('count') or 0)))
        n = max(1, min(len(script['lines']), int(b.get('n') or 1)))
    except (TypeError, ValueError):
        count, n = 0, 1
    auto_text = dealsmod.join(script, n)
    edited = (b.get('text') or '').strip()
    edited = edited if edited and ' '.join(edited.split()) != ' '.join(auto_text.split()) else ''
    if len(edited) > TEXT_MAX:
        raise Refuse(f'הטקסט ארוך מדי ({len(edited)} תווים). המקסימום הוא {TEXT_MAX}')
    allow(me, len(edited or auto_text))
    music = clean_music(b.get('music'))
    store = (profile or {}).get('store') or fl.get('store') or 'עלון'
    label = ' '.join(str(b.get('label') or '').split())[:30]
    clip = new_clip(me, 'flyer', f'{store} - {label + " " if label else ""}{seconds}s', profile, voice=voice, voiceLabel=engine.voice_label(voice),
                    style=b.get('style') if b.get('style') in engine.STYLES else 'radio', energy=b.get('energy') if b.get('energy') in engine.ENERGY else 'normal',
                    seconds=seconds, flyer=fl['id'], text=edited or auto_text)

    def work():
        folder = job_folder(profile, clip['name'])
        rate = read_state(me['name'])['rate'].get(voice) or dealsmod.WORDS_PER_SEC
        k, tries, note = n, 0, ''
        notes, fixed = [str(x)[:200] for x in (b.get('notes') or [])][:8] if not edited else [], ['']
        with tempfile.TemporaryDirectory(prefix='ns-') as tmp:
            raw = os.path.join(tmp, 'raw.mp3')
            while True:
                tries += 1
                text = edited or dealsmod.join(script, k)
                if edited and tries == 1:                     # copy changed by hand is read by the reviewer again
                    step(me, clip, 'בודק את המלל')
                    rv = dealsmod.review(edited, [d for d in fl['deals'] if d.get('on') is not False][:40], seconds, rate,
                                         keep=dealsmod.protected_names(fl, fl['deals']), notes_only=True)
                    notes[:] = rv['notes']
                    fixed[0] = rv['fixed']
                spoken = apply_say(fixed[0] if edited else text, profile, me)
                step(me, clip, 'הקריין מקריא' + (f' (ניסיון {tries})' if tries > 1 else ''))
                say_paid(me, spoken, voice, raw, clip['energy'])
                wav = os.path.join(tmp, 'raw.wav')
                engine.to_wav(raw, wav)
                body = engine.measure(wav, list(engine.TRIM))['dur'] or engine.duration(wav)      # the read itself, no silence
                rate = hebrew.words(text) / max(1.0, body)
                change(me['name'], lambda st_: st_['rate'].__setitem__(voice, round(0.5 * (st_['rate'].get(voice) or rate) + 0.5 * rate, 3)))
                room = seconds - 2 * engine.PAD - 0.1                                                # what the read may take
                tempo = 1.0
                if body > room:
                    if body / room <= 1.10:
                        tempo = body / room
                    elif not edited and not count and k > 1 and tries < 3:
                        k = min(k - 1, max(1, dealsmod.fit(script, seconds, rate)))
                        continue
                    else:
                        tempo = 1.10
                        note = f'המלל ארוך מ-{seconds} שניות גם אחרי האצה קלה. כדאי לקצר אותו או להוריד מבצע'
                elif not edited and not count and k < len(script['lines']) and tries < 3:
                    more = dealsmod.fit(script, seconds, rate)          # at the narrator's real pace another deal fits
                    if more > k:
                        k = more
                        continue
                break
            step(me, clip, 'מאסטרינג')
            used = [] if edited else script['lines'][:k]
            st = finish(me, clip, folder, raw, text, spoken,
                        {'target_seconds': seconds, 'opener': script['opener'], 'closer': script['closer'], 'deals_mode': count or 'auto',
                         'deals': [{'id': x['id'], 'name': x['name'], 'line': x['text']} for x in used], 'text_edited_by_hand': bool(edited),
                         'narrator_reads': tries, 'words_per_second': round(rate, 2), 'review_notes': notes, 'store': store, 'validity': fl.get('validity')},
                        source=(os.path.join(user_dir(me['name']), 'flyers', os.path.basename(fl.get('path') or '-')), fl.get('name') or 'עלון'), tempo=tempo, music=music)
        done(me, clip, folder, st, text=text, spoken=spoken, deals=len(used), tries=tries, note=note, notes=notes, musicOpts=music,
             lines=[{'id': x['id'], 'text': x['text']} for x in used])
    guard(me, clip, work)
    return {'ok': True, 'id': clip['id']}


def clip_redo(me, b, lines=None):
    """POST /api/clip/redo {id, text}: the person corrected the text after hearing the clip. Same folder, the files get a version suffix
    (" v2", " v3"); the earlier versions stay. The text is read as written (numbers and pronunciation rows applied); length is only nudged in speed."""
    s = read_state(me['name'])
    old = next((c for c in s['clips'] if c['id'] == b.get('id') and c.get('status') == 'ready' and c.get('kind') != 'take'), None)
    text = (b.get('text') or '').strip()
    if not old or not old.get('folder') or not os.path.isdir(old['folder']):
        raise Refuse('הקטע המקורי לא נמצא')
    if not text:
        raise Refuse('צריך טקסט להקראה')
    if len(text) > TEXT_MAX:
        raise Refuse(f'הטקסט ארוך מדי ({len(text)} תווים). המקסימום הוא {TEXT_MAX}')
    root = re.sub(r' v\d+$', '', old['file'])
    n = 2
    while os.path.exists(os.path.join(old['folder'], f'{root} v{n}.mp3')):
        n += 1
    base = f'{root} v{n}'
    profile = find_profile(s, old.get('profile'))
    voice = old.get('voice') or pick_voice({}, profile)
    allow(me, len(text))
    music = old.get('musicOpts') if old.get('musicOpts') and musiclib.get((old.get('musicOpts') or {}).get('track')) else None
    clip = new_clip(me, old['kind'], (re.sub(r' v\d+$', '', old['name']) + f' v{n}') if old.get('group') else base, profile, voice=voice, voiceLabel=old.get('voiceLabel'), style=old.get('style') or 'radio', energy=old.get('energy') or 'normal',
                    seconds=old.get('seconds'), flyer=old.get('flyer'), text=text,
                    **{k: old[k] for k in ('group', 'seg', 'groupName') if old.get(k)}, **({'folder': old['folder'], 'base': base} if old.get('group') else {}))
    keep = {'lines': lines if lines is not None else old.get('lines')} if (lines is not None or old.get('lines')) else {}

    def work():
        folder = old['folder']
        spoken = apply_say(text, profile, me)
        with tempfile.TemporaryDirectory(prefix='ns-') as tmp:
            raw = os.path.join(tmp, 'raw.mp3')
            step(me, clip, 'הקריין מקריא')
            say_paid(me, spoken, voice, raw, clip['energy'])
            tempo = 1.0
            if old.get('seconds'):
                wav = os.path.join(tmp, 'raw.wav')
                engine.to_wav(raw, wav)
                body = engine.measure(wav, list(engine.TRIM))['dur'] or engine.duration(wav)
                room = old['seconds'] - 2 * engine.PAD - 0.1
                if body > room:
                    tempo = min(1.10, body / room)
            step(me, clip, 'מאסטרינג')
            st = finish(me, clip, folder, raw, text, spoken, {'target_seconds': old.get('seconds'), 'text_edited_by_hand': True, 'version_of': old['file']},
                        tempo=tempo, base=base, music=music)
        done(me, clip, folder, st, base=base, spoken=spoken, musicOpts=music, **keep)
    guard(me, clip, work)
    return {'ok': True, 'id': clip['id']}


# ---------------------------------------------------------------- segments ("מקבצים"): one job, a clip per paragraph
def read_segment(me, clip, folder, base, text, to_say, profile, music, settings):
    """one segment: the same road as any text (reading rules, pronunciation rows, narrator, mastering, music)."""
    spoken = apply_say(to_say, profile, me)
    with tempfile.TemporaryDirectory(prefix='ns-') as tmp:
        raw = os.path.join(tmp, 'raw.mp3')
        step(me, clip, 'הקריין מקריא')
        say_paid(me, spoken, clip['voice'], raw, clip['energy'])
        step(me, clip, 'מאסטרינג')
        st = finish(me, clip, folder, raw, text, spoken, settings, base=base, music=music)
    done(me, clip, folder, st, base=base, spoken=spoken, musicOpts=music)


def clip_segments(me, b):
    """POST /api/segments {segments: [text, ...] | text, name, voice, style, energy, profile, music}
    Every segment becomes a clip of its own in ONE folder (files '<folder> - מקבץ 01', ...). `text` instead of `segments`:
    one long text, split on blank lines. A segment is read as it was written: hebrew.finalize and the pronunciation rows, no model in between."""
    segs = b.get('segments') if isinstance(b.get('segments'), list) else hebrew.split_segments(b.get('text'), SEG_MAX + 1)
    segs = [str(x).strip() for x in segs if str(x or '').strip()]
    if not segs:
        raise Refuse('כותבים קודם לפחות מקבץ אחד')
    if len(segs) > SEG_MAX:
        raise Refuse(f'אפשר עד {SEG_MAX} מקבצים בעבודה אחת')
    for i, t in enumerate(segs, 1):
        if len(t) > TEXT_MAX:
            raise Refuse(f'מקבץ {i} ארוך מדי ({len(t)} תווים). המקסימום הוא {TEXT_MAX}')
    s = read_state(me['name'])
    profile = find_profile(s, b.get('profile'))
    voice = pick_voice(b, profile)
    allow(me, sum(len(t) for t in segs))
    music = clean_music(b.get('music'))
    title = safe_name(b.get('name') or ' '.join(segs[0].split()[:5]), 40)
    folder = job_folder(profile, title)
    root, gid = os.path.basename(folder), new_id('g')
    style = b.get('style') if b.get('style') in engine.STYLES else 'radio'
    energy = b.get('energy') if b.get('energy') in engine.ENERGY else 'normal'
    clips = [None] * len(segs)
    for i in range(len(segs), 0, -1):                     # the list shows the newest first: segment 1 ends on top
        clips[i - 1] = new_clip(me, 'text', f'{title} - מקבץ {i:02d}', profile, text=segs[i - 1], voice=voice, voiceLabel=engine.voice_label(voice),
                                style=style, energy=energy, group=gid, seg=i, groupName=title, folder=folder, base=f'{root} - מקבץ {i:02d}', step='ממתין לקריין', musicOpts=music)

    for clip, text in zip(clips, segs):                   # read as written: no rewriting by a model, only the reading rules and the pronunciation rows
        settings = {'segment': clip['seg'], 'segments': len(segs), 'job': title}
        guard(me, clip, lambda clip=clip, text=text, settings=settings: read_segment(me, clip, folder, clip['base'], text, text, profile, music, settings))
    return {'ok': True, 'group': gid, 'ids': [c['id'] for c in clips]}


def segment_retry(me, b):
    """POST /api/segment/retry {id, text?}: a segment whose read failed is read again into the same folder, under the same name."""
    s = read_state(me['name'])
    old = next((c for c in s['clips'] if c['id'] == b.get('id') and c.get('status') == 'error' and c.get('group') and c.get('base')), None)
    if not old or not os.path.isdir(old.get('folder') or ''):
        raise Refuse('המקבץ לא נמצא')
    text = (b.get('text') or old.get('text') or '').strip()
    if not text or len(text) > TEXT_MAX:
        raise Refuse('צריך טקסט להקראה, עד ' + str(TEXT_MAX) + ' תווים')
    profile = find_profile(s, old.get('profile'))
    voice = old.get('voice') if engine.voice_ok(old.get('voice')) else pick_voice({}, profile)
    allow(me, len(text))
    clip = new_clip(me, 'text', old['name'], profile, text=text, voice=voice, voiceLabel=engine.voice_label(voice), style=old.get('style') or 'radio',
                    energy=old.get('energy') or 'normal', **{k: old.get(k) for k in ('group', 'seg', 'groupName', 'folder', 'base', 'musicOpts')})
    change(me['name'], lambda st: st.__setitem__('clips', [c for c in st['clips'] if c['id'] != old['id']]))
    music = old.get('musicOpts') if musiclib.get((old.get('musicOpts') or {}).get('track')) else None
    guard(me, clip, lambda: read_segment(me, clip, old['folder'], old['base'], text, text, profile, music, {'segment': old.get('seg'), 'job': old.get('groupName')}))
    return {'ok': True, 'id': clip['id']}


def group_clips(s, gid):
    """the newest finished version of every segment of a job, in order (the list is newest first, so the first ready hit of a segment wins)."""
    cur = {}
    for c in s['clips']:
        if c.get('group') == gid and c.get('seg') not in cur and c.get('status') == 'ready' and c.get('file'):
            cur[c.get('seg')] = c
    return [c for _, c in sorted(cur.items())]


# ---------------------------------------------------------------- pronunciation helpers (saying.py does the thinking)
def say_add(me, pairs, pid):
    """[(word, spoken)] -> the advertiser's list (profile id) or the room's global list. A word that is there is replaced."""
    rows = clean_say_rows([f'{w}={c}' for w, c in pairs])
    if not rows:
        raise Refuse('צריך מילה ואיך להגיד אותה')
    keys = {r.split('=', 1)[0] for r in rows}

    def fn(s):
        p = find_profile(s, pid)
        lst = p.setdefault('say', []) if p else s.setdefault('say', [])
        # a new row for a word also replaces older rows for the same word with a prefix (ביטבתה when יטבתה is saved),
        # which would otherwise win as the longer match and keep the old reading
        def stale(w):
            return w in keys or any(len(w) > len(k) and w.endswith(k) and re.fullmatch(r'[וכלבמשה]{1,3}', w[:-len(k)]) for k in keys)
        lst[:] = [r for r in lst if not stale(r.split('=', 1)[0])] + rows
        s['sayNo'] = [w for w in s.get('sayNo') or [] if w not in keys]
    change(me['name'], fn)
    return rows


def say_check(me, b):
    """POST /api/say/check {text, profile}: Gemini's list of words the narrator may misread, without the ones that already
    have a row or that the person said are fine. One request per text, kept on disk."""
    s = read_state(me['name'])
    known = {r.split('=', 1)[0] for r in say_rows(me, find_profile(s, b.get('profile')))} | set(s.get('sayNo') or [])
    try:
        props, cached = saying.check(str(b.get('text') or ''))
    except Exception as e:  # noqa: BLE001 - the check is a help, never a gate
        log(f'say check failed: {type(e).__name__}: {str(e)[:120]}')
        raise Refuse('בדיקת ההגייה לא זמינה כרגע. אפשר להפיק בלעדיה') from None
    def covered(w):  # a word that has a row, or is such a word with a prefix (ביטבתה when יטבתה has a row)
        w = str(w or '').strip()
        return w in known or any(len(w) > len(k) and w.endswith(k) and re.fullmatch(r'[וכלבמשה]{1,3}', w[:-len(k)]) for k in known)
    return {'ok': True, 'proposals': [p for p in props if not covered(p['word'])], 'cached': cached}


def _say_listen_cache(key, value=None):
    path = os.path.join(config.data_dir(), '_saylisten.json')
    with LOCK:
        try:
            with open(path, encoding='utf-8') as f:
                c = json.load(f)
        except (OSError, ValueError):
            c = {}
        if value is None:
            return c.get(key)
        c[key] = value
        for k in list(c)[:-200]:
            del c[k]
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(c, f, ensure_ascii=False)
        os.replace(path + '.tmp', path)
    return value


def say_listen(me, q, stream, length):
    """POST /api/say/listen?word=&name=rec.webm&voice=&style=&energy=   body = a few seconds of the person saying the word.
    Gemini writes up to 4 spellings, each is read by the narrator (cached), and Gemini listens to the recording and to every
    candidate and ranks them by how close they sound (vowels, stress). Answer: options best first, each already playable (url)."""
    import hashlib
    g = lambda k: (q.get(k) or [''])[0]   # noqa: E731
    word = saying.clean(g('word'), 60)
    ext = os.path.splitext(os.path.basename(g('name') or 'rec.webm'))[1].lower()
    if not word:
        raise Refuse('כותבים קודם את המילה, ואז מקליטים איך אומרים אותה')
    if ext not in TAKE_EXT or not 0 < length <= SAY_REC_MAX:
        raise Refuse('ההקלטה לא התקבלה. מקליטים שוב, כמה שניות בלבד')
    voice = g('voice')
    if not engine.voice_ok(voice):
        voice = pick_voice({})
    style = g('style') if g('style') in engine.STYLES else 'radio'
    energy = g('energy') if g('energy') in engine.ENERGY else 'normal'
    folder = os.path.join(config.data_dir(), '_say')
    os.makedirs(folder, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='ns-say-') as tmp:
        src, mp3 = os.path.join(tmp, 'in' + ext), os.path.join(tmp, 'small.mp3')
        save_body(stream, length, src)
        dur = engine.to_mp3_small(src, mp3)
        if not 0.3 <= dur <= 20:
            raise Refuse('ההקלטה קצרה או ארוכה מדי. אומרים רק את המילה, פעם או פעמיים')
        with open(mp3, 'rb') as f:
            rid = hashlib.sha256(f.read() + f'|{word}|{voice}|{energy}|{style}'.encode()).hexdigest()[:20]
        hit = _say_listen_cache(rid)
        if hit:
            return dict(hit, ok=True, cached=True)
        keep = os.path.join(folder, f'rec-{rid}.mp3')      # kept: the recording is the reference the candidates are measured against
        shutil.copyfile(mp3, keep)
        res = saying.from_recording(mp3, word)
    if not res['heard'] or not res['cands']:
        raise Refuse('לא שמעתי מילה ברורה. אפשר להקליט שוב, קרוב למיקרופון')
    cands = []
    for c in res['cands']:
        r = preview(me, {'voice': voice, 'style': style, 'energy': energy, 'text': c['spoken'], 'literal': True})
        raw = os.path.join(config.data_dir(), '_previews', r['url'].rsplit('/', 1)[1].rsplit('-', 1)[0] + '.mp3')
        cands.append(dict(c, url=r['url'], raw=raw))
    order, heard = saying.compare(keep, [c['raw'] for c in cands], word)
    ranked = [dict({k: v for k, v in cands[i].items() if k != 'raw'}, heardAs=heard[i], rank=n + 1) for n, i in enumerate(order)]
    out = {'heard': res['heard'], 'options': ranked}
    _say_listen_cache(rid, out)
    return dict(out, ok=True)


# ---------------------------------------------------------------- one deal on its own: hear it, correct it
def find_deal(s, fid, did):
    fl = next((f for f in s['flyers'] if f['id'] == fid and f.get('status') == 'ready'), None)
    d = next((x for x in (fl or {}).get('deals', []) if x['id'] == did), None)
    if not d:
        raise Refuse('המבצע לא נמצא. אפשר לרענן את העמוד')
    return fl, d


def clip_lines(c):
    """[{id, text}] the deal lines a flyer clip was read from (older clips: from the settings file in their folder)."""
    if c.get('lines'):
        return c['lines']
    sfx = (c.get('file') or '')[len(os.path.basename(c.get('folder') or '')):].strip()
    try:
        with open(os.path.join(c['folder'], 'הגדרות' + (' ' + sfx if sfx else '') + '.json'), encoding='utf-8') as f:
            return [{'id': x.get('id'), 'text': x.get('line') or ''} for x in json.load(f).get('deals') or [] if isinstance(x, dict)]
    except (OSError, ValueError, KeyError):
        return []


def deal_clips(s, fid, did):
    """finished clips of this flyer that say this deal; only the current version of each folder."""
    seen, out = set(), []
    for c in s['clips']:
        f = c.get('folder')
        if not f or f in seen:
            continue
        seen.add(f)
        if c.get('status') == 'ready' and c.get('kind') == 'flyer' and c.get('flyer') == fid and any(x.get('id') == did for x in clip_lines(c)):
            out.append(c)
    return out


def deal_save(me, b):
    """POST /api/deal/save {flyer, deal, line, redo}: the person's own spoken line for one deal ('' = back to the automatic one).
    redo: the finished clips that say this deal are read again with the corrected line (each one a new version in its folder).
    Only those clips are touched, and each is read once."""
    line = ' '.join(str(b.get('line') or '').split())[:300]

    def fn(s):
        _, d = find_deal(s, b.get('flyer'), b.get('deal'))
        d['line'] = '' if line == dealsmod.default_line(d) else line
        return dealsmod.line_of(d)
    new = change(me['name'], fn)
    s = read_state(me['name'])
    hit = deal_clips(s, b.get('flyer'), b.get('deal'))
    redone, skipped = [], []
    if b.get('redo'):
        for c in hit:
            lines = [dict(x) for x in clip_lines(c)]
            old = next(x['text'] for x in lines if x.get('id') == b.get('deal'))
            if not old or old not in (c.get('text') or ''):       # the copy of that clip was changed by hand: not ours to rewrite
                skipped.append(c['name'])
                continue
            for x in lines:
                if x.get('id') == b.get('deal'):
                    x['text'] = new
            clip_redo(me, {'id': c['id'], 'text': c['text'].replace(old, new)}, lines=lines)
            redone.append(c['name'])
    return {'ok': True, 'line': new, 'clips': [{'id': c['id'], 'name': c['name']} for c in hit], 'redone': redone, 'skipped': skipped}


def clip_music(me, b):
    """POST /api/clip/music {id, music}: a new version of a finished clip with background music. It is mixed from the clip's
    voice-only file, so the narrator is not called again and nothing is spent. Same folder, version suffix; earlier files stay."""
    s = read_state(me['name'])
    old = next((c for c in s['clips'] if c['id'] == b.get('id') and c.get('status') == 'ready'), None)
    music = clean_music(b.get('music'))
    if not music:
        raise Refuse('צריך לבחור קטע מוזיקה')
    if not old or not old.get('folder') or not os.path.isdir(old['folder']):
        raise Refuse('הקטע המקורי לא נמצא')
    folder = old['folder']
    dry = old.get('dryFile') or old['file']
    if not os.path.isfile(os.path.join(folder, dry + '.wav')):
        raise Refuse('קובץ הקול הנקי של הקטע לא נמצא בתיקייה')
    root = re.sub(r' v\d+$', '', old['file'])
    n = 2
    while os.path.exists(os.path.join(folder, f'{root} v{n}.mp3')):
        n += 1
    base = f'{root} v{n}'
    profile = find_profile(s, old.get('profile'))
    clip = new_clip(me, old['kind'], base, profile, voice=old.get('voice'), voiceLabel=old.get('voiceLabel'), style=old.get('style') or 'radio', energy=old.get('energy') or 'normal',
                    seconds=old.get('seconds'), flyer=old.get('flyer'), text=old.get('text') or '', spoken=old.get('spoken'),
                    **{k: old[k] for k in ('group', 'seg', 'groupName', 'lines') if old.get(k)})

    def work():
        step(me, clip, 'מערבב מוזיקה')
        st = engine.mix_music(os.path.join(folder, dry + '.wav'), musiclib.path_of(music['track']), os.path.join(folder, base), music, clip['style'])
        st.update(dry_name=dry, music_label=music_label(music))
        osfx = old['file'][len(os.path.basename(folder)):].strip()
        nsfx = base[len(os.path.basename(folder)):].strip()
        try:
            with open(os.path.join(folder, 'הגדרות' + (' ' + osfx if osfx else '') + '.json'), encoding='utf-8') as f:
                settings = json.load(f)
        except (OSError, ValueError):
            settings = {}
        settings.update(music=music_note(music, st), voice_only_file=dry, version_of=old['file'], duration=st['dur'], loudness_lufs=st['lufs'], true_peak_db=st['peak'],
                        lra=st['lra'], delivery_checks=st.get('checks') or [], created=clip['created'])
        with open(os.path.join(folder, 'הגדרות' + (' ' + nsfx if nsfx else '') + '.json'), 'w', encoding='utf-8') as f:
            json.dump(settings, f, ensure_ascii=False, indent=1)
        otxt = os.path.join(folder, 'מלל' + (' ' + osfx if osfx else '') + '.txt')
        if os.path.isfile(otxt):
            shutil.copyfile(otxt, os.path.join(folder, 'מלל' + (' ' + nsfx if nsfx else '') + '.txt'))
        done(me, clip, folder, st, base=base, musicOpts=music)
    guard(me, clip, work)
    return {'ok': True, 'id': clip['id']}


def music_upload(me, q, stream, length):
    """POST /api/music/upload?name=   body = the track (mp3 / wav / m4a)"""
    name = (q.get('name') or ['מוזיקה'])[0]
    base, ext = os.path.splitext(os.path.basename(name))
    if ext.lower() not in musiclib.EXT:
        raise Refuse('אפשר להעלות MP3, WAV או M4A')
    if not 0 < length <= MUSIC_MAX:
        raise Refuse('הקובץ ריק או גדול מדי (עד 60MB)')
    tmp = os.path.join(user_dir(me['name']), new_id('mu') + ext.lower())
    save_body(stream, length, tmp)
    try:
        t = musiclib.add(tmp, base)
    except ValueError as e:
        raise Refuse(str(e)) from None
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return {'ok': True, 'track': {'id': t['id'], 'name': t['name'], 'dur': t['dur']}}


def clean_say_rows(rows):
    out = []
    for r in (rows if isinstance(rows, list) else str(rows or '').split('\n'))[:200]:
        r = ' '.join(str(r).split())[:120]
        if '=' in r:
            a, c = r.split('=', 1)
            if a.strip() and c.strip():
                out.append(a.strip() + '=' + c.strip())
    return out


def clip_from_take(me, q, stream, length):
    """POST /api/take/upload?name=&mode=pro|own&voice=&energy=&style=&profile=   body = the recording"""
    name = (q.get('name') or ['rec.webm'])[0]
    ext = os.path.splitext(os.path.basename(name))[1].lower()
    if ext not in TAKE_EXT:
        raise Refuse('סוג קובץ לא נתמך (' + (ext or 'ללא סיומת') + '). אפשר הקלטה מהדפדפן או קובץ קול')
    if not 0 < length <= TAKE_MAX:
        raise Refuse('הקובץ ריק או גדול מדי (עד 80MB)')
    s = read_state(me['name'])
    g = lambda k: (q.get(k) or [''])[0]   # noqa: E731
    profile = find_profile(s, g('profile'))
    mode = 'own' if g('mode') == 'own' else 'pro'
    music = clean_music({'track': g('music'), 'level': g('mlevel'), 'intro': g('mintro'), 'tail': g('mtail'), 'start': g('mstart'), 'duck': g('mduck') != '0'})
    voice = pick_voice({'voice': g('voice')}, profile) if mode == 'pro' else ''
    updir = os.path.join(user_dir(me['name']), 'takes')
    os.makedirs(updir, exist_ok=True)
    src = os.path.join(updir, new_id('t') + ext)
    save_body(stream, length, src)
    try:
        wav = src + '.wav'
        dur = engine.to_wav(src, wav, clean=mode == 'own')
        if dur < 1:
            raise Refuse('ההקלטה קצרה מדי')
        if dur > engine.MAX_TAKE_SEC:
            raise Refuse('אפשר הקלטות עד 5 דקות. חלק אותה לקטעים')
        need = int(dur / 60 * engine.CREDITS_PER_MIN) + 1 if mode == 'pro' else 0
        allow(me, need)
    except Exception:
        for p in (src, src + '.wav'):
            if os.path.exists(p):
                os.remove(p)
        raise
    title = g('title') or ('הקלטה ' + datetime.now().strftime('%d.%m %H:%M'))
    clip = new_clip(me, 'take', title, profile, voice=voice, voiceLabel=engine.voice_label(voice) if voice else 'הקול שלי', mode=mode,
                    style=g('style') if g('style') in engine.STYLES else 'radio', energy=g('energy') if g('energy') in engine.ENERGY else 'normal',
                    text='הקלטה בקול של קריין' if mode == 'pro' else 'ההקלטה שלי, מלוטשת')

    def work():
        try:
            folder = job_folder(profile, clip['name'])
            with tempfile.TemporaryDirectory(prefix='ns-') as tmp:
                raw = wav
                if mode == 'pro':
                    step(me, clip, 'הקריין מקבל את ההקלטה')
                    raw = os.path.join(tmp, 'changed.mp3')
                    engine.change_voice(wav, raw, voice, clip['energy'])
                    spend(me['name'], need)
                step(me, clip, 'מאסטרינג')
                st = finish(me, clip, folder, raw, clip['text'], '', {'mode': mode, 'take_seconds': dur}, source=(src, 'הקלטה'), music=music)
            done(me, clip, folder, st, musicOpts=music)
        finally:
            for p in (src, wav):
                if os.path.exists(p):
                    os.remove(p)
    guard(me, clip, work)
    return {'ok': True, 'id': clip['id']}


# ---------------------------------------------------------------- flyers
def save_body(stream, length, dst):
    left = length
    with open(dst, 'wb') as f:
        while left > 0:
            chunk = stream.read(min(1024 * 1024, left))
            if not chunk:
                break
            f.write(chunk)
            left -= len(chunk)
    if left:
        os.remove(dst)
        raise Refuse('ההעלאה נקטעה באמצע. נסה שוב')


def flyer_upload(me, q, stream, length):
    """POST /api/flyer/upload?name=<file name>&profile=   body = the PDF or image"""
    name = os.path.basename((q.get('name') or ['flyer.pdf'])[0])[:120]
    ext = os.path.splitext(name)[1].lower()
    if ext not in FLYER_EXT:
        raise Refuse('אפשר להעלות PDF או תמונה (JPG, PNG)')
    if not 0 < length <= FLYER_MAX:
        raise Refuse('הקובץ ריק או גדול מדי (עד 25MB)')
    fid = new_id('f')
    folder = os.path.join(user_dir(me['name']), 'flyers')
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, fid + ext)
    save_body(stream, length, path)
    with open(path, 'rb') as f:
        head = f.read(1024)
    if FLYER_EXT[ext] not in head:
        os.remove(path)
        raise Refuse('הקובץ לא נראה כמו ' + ('PDF' if ext == '.pdf' else 'תמונה'))
    s = read_state(me['name'])
    profile = find_profile(s, (q.get('profile') or [''])[0])
    fl = {'id': fid, 'name': name, 'path': path, 'created': now(), 'status': 'working', 'profile': (profile or {}).get('id') or '', 'deals': [], 'categories': []}

    def add(st):
        st['flyers'].insert(0, fl)
        for old in st['flyers'][12:]:
            if old.get('path') and os.path.exists(old['path']):
                os.remove(old['path'])
        st['flyers'] = st['flyers'][:12]
    change(me['name'], add)

    def work():
        try:
            data = dealsmod.read_flyer(path, (profile or {}).get('store') or os.path.splitext(name)[0])
            if profile and profile.get('categories'):          # the profile's own order of categories
                order = profile['categories']
                data['categories'].sort(key=lambda c: order.index(c) if c in order else len(order))
            update_item(me['name'], 'flyers', fid, status='ready', **data)
        except Exception as e:  # noqa: BLE001
            log(f'flyer {fid} failed: {type(e).__name__}: {e}')
            msg = str(e) if isinstance(e, (ValueError, RuntimeError)) else 'הקריאה נכשלה. אפשר לנסות שוב'
            update_item(me['name'], 'flyers', fid, status='error', error=msg[:200])
    threading.Thread(target=work, daemon=True).start()
    return {'ok': True, 'id': fid}


def flyer_save(me, b):
    """POST /api/flyer/save {id, store, validity, disclaimer, deals}: what the person corrected in the table."""
    def fn(s):
        fl = next((f for f in s['flyers'] if f['id'] == b.get('id')), None)
        if not fl:
            raise Refuse('העלון לא נמצא')
        for k, n in (('store', 60), ('validity', 80), ('disclaimer', 300)):
            if k in b:
                fl[k] = ' '.join(str(b[k] or '').split())[:n]
        if isinstance(b.get('deals'), list):
            ds = [dealsmod.clean_deal(d, i) for i, d in enumerate(b['deals'][:dealsmod.MAX_DEALS]) if isinstance(d, dict)]
            ds = [d for d in ds if d['name']]
            seen = set()
            for i, d in enumerate(ds):
                if d['id'] in seen or not re.fullmatch(r'd\d+', d['id']):
                    d['id'] = f'd{1000 + i}'
                seen.add(d['id'])
            fl['deals'] = ds
            cats = [c for c in fl.get('categories', []) if any(d['category'] == c for d in ds)]
            fl['categories'] = cats + [c for c in dict.fromkeys(d['category'] for d in ds) if c not in cats]
    change(me['name'], fn)
    return {'ok': True}


# ---------------------------------------------------------------- what the page sees
def public_state(me):
    s = read_state(me['name'])
    flyers = [{k: f.get(k) for k in ('id', 'name', 'created', 'status', 'error', 'profile', 'store', 'tagline', 'branches', 'validity', 'disclaimer', 'categories', 'deals')}
              | {'openers': dealsmod.default_openers(f) if f.get('status') == 'ready' else []} for f in s['flyers']]
    clips = [{k: c.get(k) for k in ('id', 'kind', 'name', 'created', 'date', 'profile', 'profileName', 'status', 'step', 'error', 'text', 'voiceLabel', 'style',
                                    'seconds', 'dur', 'stats', 'warn', 'checks', 'note', 'notes', 'spoken', 'deals', 'tries', 'flyer', 'music', 'group', 'seg', 'groupName')} | {'dry': bool(c.get('dryFile'))} for c in s['clips']]
    return {'ok': True, 'me': me['name'], 'profiles': s['profiles'], 'say': s['say'], 'flyers': flyers, 'clips': clips,
            'voices': [{'id': v['id'], 'label': v['label']} for v in engine.voices()],
            'styles': {k: {'label': v['label'], 'hint': v['hint']} for k, v in engine.STYLES.items()},
            'energy': {k: v['label'] for k, v in engine.ENERGY.items()}, 'secondsOptions': SECONDS[:4], 'music': musiclib.public(),
            'musicOptions': {'levels': {k: v['label'] for k, v in engine.MUSIC_LEVELS.items()}, 'intros': list(engine.MUSIC_INTROS), 'tails': list(engine.MUSIC_TAILS)},
            'segMax': SEG_MAX, 'reminder': REMINDER, 'publicUrl': public_url(), 'usage': {'today': usage_today(me['name']), 'cap': me['daily_credits']}, 'credits': engine.credits(), 'textMax': TEXT_MAX,
            'ready': {'narrator': bool(config.eleven_key()), 'writer': bool(config.gemini_key())}}


def public_url():
    """the address people open (PUBLIC_URL in .env), or ''."""
    u = config.get('PUBLIC_URL').rstrip('/')
    return u if re.fullmatch(r'https?://[A-Za-z0-9.:-]+', u) else ''


def preview(me, b):
    """POST /api/preview {voice, style, energy, text}: a short sample of a choice. The narrator's read is kept per
    (voice, energy, text) and each style is mastered from it, so hearing the same sample again costs nothing."""
    import hashlib
    vid = b.get('voice') or ''
    if not engine.voice_ok(vid):
        raise Refuse('קול לא מוכר')
    style = b.get('style') if b.get('style') in engine.STYLES else 'radio'
    energy = b.get('energy') if b.get('energy') in engine.ENERGY else 'normal'
    text = ' '.join(str(b.get('text') or '').split())[:300] or engine.PREVIEW_TEXT
    text = apply_say(text, find_profile(read_state(me['name']), b.get('profile')), me) if not b.get('literal') else text
    key = hashlib.sha256(f'{vid}|{energy}|{text}'.encode()).hexdigest()[:16]
    folder = os.path.join(config.data_dir(), '_previews')
    os.makedirs(folder, exist_ok=True)
    raw, out = os.path.join(folder, key + '.mp3'), os.path.join(folder, f'{key}-{style}')
    with PREVIEW_LOCK:
        if not os.path.exists(raw) or os.path.getsize(raw) < 500:
            say_paid(me, text, vid, raw, energy)
        if not os.path.exists(out + '.mp3'):
            engine.master(raw, out, style, vid)
            if os.path.exists(out + '.wav'):
                os.remove(out + '.wav')
    return {'ok': True, 'url': f'/media/preview/{key}-{style}'}


def handle_post(me, path, b):
    if path == '/api/clip':
        return clip_from_flyer(me, b) if b.get('kind') == 'flyer' else clip_from_text(me, b)
    if path == '/api/script':
        return make_script(me, b)
    if path == '/api/clip/redo':
        return clip_redo(me, b)
    if path == '/api/spoken':        # what the narrator will be sent for this text (free)
        s = read_state(me['name'])
        rows = clean_say_rows(b.get('say')) + say_rows(me, find_profile(s, b.get('profile')))
        return {'ok': True, 'spoken': hebrew.finalize(str(b.get('text') or '')[:TEXT_MAX], rows)}
    if path == '/api/say/save':      # the room's global pronunciation list
        rows = clean_say_rows(b.get('rows'))
        change(me['name'], lambda s: s.__setitem__('say', rows))
        return {'ok': True, 'say': rows}
    if path == '/api/say/add':       # one word {word, spoken} or several {rows: [{word, spoken}]}, to an advertiser (profile id) or to the global list
        pairs = [(x.get('word', ''), x.get('spoken', '')) for x in b['rows'][:40] if isinstance(x, dict)] if isinstance(b.get('rows'), list) else [(b.get('word', ''), b.get('spoken', ''))]
        return {'ok': True, 'rows': say_add(me, pairs, b.get('profile'))}
    if path == '/api/say/check':
        return say_check(me, b)
    if path == '/api/say/reject':    # "this word is read fine": it is not proposed again
        words = [saying.clean(w, 60) for w in (b.get('words') if isinstance(b.get('words'), list) else [])[:40]]
        change(me['name'], lambda s: s.__setitem__('sayNo', list(dict.fromkeys((s.get('sayNo') or []) + [w for w in words if w]))[-400:]))
        return {'ok': True}
    if path == '/api/say/suggest':   # the usual pronunciation of one name, from what Gemini knows
        if not saying.clean(b.get('word'), 60):
            raise Refuse('כותבים קודם את המילה')
        try:
            return dict(saying.suggest(b.get('word')), ok=True)
        except RuntimeError:
            raise Refuse('Gemini לא זמין כרגע. אפשר לנסות שוב בעוד רגע') from None
    if path == '/api/segments':
        return clip_segments(me, b)
    if path == '/api/segment/retry':
        return segment_retry(me, b)
    if path == '/api/split':         # one long text -> segments on blank lines (free)
        return {'ok': True, 'segments': hebrew.split_segments(str(b.get('text') or '')[:SEG_MAX * TEXT_MAX * 2], SEG_MAX + 1)}
    if path in ('/api/deal/line', '/api/deal/hear'):
        s = read_state(me['name'])
        _, d = find_deal(s, b.get('flyer'), b.get('deal'))
        if path == '/api/deal/hear':     # the cached sample of this one line: the narrator is paid once per wording
            return preview(me, dict(b, text=dealsmod.line_of(d), literal=False, voice=pick_voice(b, find_profile(s, b.get('profile')))))
        return {'ok': True, 'line': dealsmod.line_of(d), 'auto': dealsmod.default_line(d), 'own': bool(d.get('line')),
                'clips': [{'id': c['id'], 'name': c['name']} for c in deal_clips(s, b.get('flyer'), b.get('deal'))]}
    if path == '/api/deal/save':
        return deal_save(me, b)
    if path == '/api/clip/music':
        return clip_music(me, b)
    if path == '/api/music/rename':
        try:
            return {'ok': True, 'track': musiclib.rename(str(b.get('id')), b.get('name'))}
        except ValueError as e:
            raise Refuse(str(e)) from None
    if path == '/api/music/delete':
        musiclib.delete(str(b.get('id')))
        return {'ok': True}
    if path == '/api/preview':
        return preview(me, b)
    if path == '/api/flyer/save':
        return flyer_save(me, b)
    if path == '/api/flyer/delete':
        def fn(s):
            for f in s['flyers']:
                if f['id'] == b.get('id') and f.get('path') and os.path.exists(f['path']):
                    os.remove(f['path'])
            s['flyers'] = [f for f in s['flyers'] if f['id'] != b.get('id')]
        change(me['name'], fn)
        return {'ok': True}
    if path == '/api/profile/save':
        def fn(s):
            old = find_profile(s, b.get('id'))
            p = clean_profile(b, old)
            if old:
                s['profiles'][s['profiles'].index(old)] = p
            elif len(s['profiles']) >= 60:
                raise Refuse('יש כבר הרבה מפרסמים. אפשר למחוק ישנים')
            else:
                s['profiles'].append(p)
            return p
        return {'ok': True, 'profile': change(me['name'], fn)}
    if path == '/api/profile/delete':
        change(me['name'], lambda s: s.__setitem__('profiles', [p for p in s['profiles'] if p['id'] != b.get('id')]))
        return {'ok': True}
    if path == '/api/clip/delete':
        # the clip leaves the list; its folder on disk is kept (the owner of the system clears the output folder)
        change(me['name'], lambda s: s.__setitem__('clips', [c for c in s['clips'] if c['id'] != b.get('id') or c.get('status') == 'working']))
        return {'ok': True}
    raise Refuse('פעולה לא מוכרת')


# ---------------------------------------------------------------- http
FAILS = {}            # address -> [times of wrong tokens]
LOG_LOCK = threading.Lock()


def log(msg):
    try:
        path = os.path.join(config.data_dir(), 'server.log')
        with LOG_LOCK:
            if os.path.exists(path) and os.path.getsize(path) > 512 * 1024:
                os.replace(path, path + '.old')
            with open(path, 'a', encoding='utf-8') as f:
                f.write(f'{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n')
    except OSError:
        pass


def who(token):
    if not token or len(token) < 24:
        return None
    hit = None
    for u in config.users():
        if hmac.compare_digest(u['token'].encode(), token.encode()):
            hit = u
    return hit


OPEN = {'name': 'studio', 'token': '', 'daily_credits': 0}


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'NarrationStudio'
    sys_version = ''

    def log_message(self, *a):
        pass

    def client(self):
        return (self.headers.get('X-Forwarded-For') or self.client_address[0]).split(',')[0].strip()[:60]

    def head(self, code, ctype, length, extra=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(length))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
                                                    "media-src 'self' blob:; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def send_json(self, obj, code=200, extra=None):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.head(code, 'application/json; charset=utf-8', len(body), dict({'Cache-Control': 'no-store'}, **(extra or {})))
        self.wfile.write(body)

    def me(self):
        if not config.users():                              # open studio: whoever has the address works in one shared room
            return OPEN
        m = re.search(r'(?:^|;\s*)ns=([A-Za-z0-9_-]{24,100})', self.headers.get('Cookie') or '')
        return who(m[1]) if m else None

    def send_file(self, path, ctype, download=None):
        size = os.path.getsize(path)
        start, end, code = 0, size - 1, 200
        m = re.fullmatch(r'bytes=(\d*)-(\d*)', self.headers.get('Range') or '')
        if m and (m[1] or m[2]):
            if m[1]:
                start, end = int(m[1]), min(size - 1, int(m[2]) if m[2] else size - 1)
            else:
                start = max(0, size - int(m[2]))
            if start > end or start >= size:
                return self.head(416, ctype, 0, {'Content-Range': f'bytes */{size}'})
            code = 206
        extra = {'Accept-Ranges': 'bytes', 'Cache-Control': 'private, max-age=3600'}
        if code == 206:
            extra['Content-Range'] = f'bytes {start}-{end}/{size}'
        if download:
            extra['Content-Disposition'] = "attachment; filename*=UTF-8''" + quote(download)
        self.head(code, ctype, end - start + 1, extra)
        if self.command == 'HEAD':
            return
        with open(path, 'rb') as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(256 * 1024, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            u = urlparse(self.path)
            if u.path in STATIC_FILES:
                name, ctype = STATIC_FILES[u.path]
                with open(os.path.join(STATIC, name), 'rb') as f:
                    body = f.read()
                self.head(200, ctype, len(body), {'Cache-Control': 'no-cache'})
                if self.command != 'HEAD':
                    self.wfile.write(body)
                return
            if u.path == '/api/ping':
                return self.send_json({'ok': True, 'app': 'narration-studio'})
            me = self.me()
            if not me:
                return self.send_json({'error': 'צריך להיכנס דרך הקישור האישי', 'login': True}, 401)
            if u.path == '/api/state':
                return self.send_json(public_state(me))
            m = re.fullmatch(r'/media/preview/([0-9a-f]{16}-(?:radio|classic))', u.path)
            if m:
                p = os.path.join(config.data_dir(), '_previews', m[1] + '.mp3')
                if os.path.isfile(p):
                    return self.send_file(p, 'audio/mpeg')
            m = re.fullmatch(r'/media/music/(m[0-9a-f]{10})', u.path)
            if m:
                p = musiclib.path_of(m[1])
                if p and os.path.isfile(p):
                    return self.send_file(p, MIME[os.path.splitext(p)[1]])
            m = re.fullmatch(r'/media/group/(g[0-9a-f]{10})/(zip|mp3|wav)', u.path)
            if m:
                cur = group_clips(read_state(me['name']), m[1])
                folder = cur[0].get('folder') if cur else ''
                if cur and os.path.isdir(folder) and os.path.realpath(folder).startswith(os.path.realpath(config.output_dir()) + os.sep):
                    title = safe_name(cur[0].get('groupName') or 'מקבצים', 40)
                    if m[2] == 'zip':
                        buf = io.BytesIO()
                        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_STORED) as z:
                            for c in cur:
                                for stem in (c['file'], c.get('dryFile') or ''):
                                    for ext in ('.mp3', '.wav'):
                                        if stem and os.path.isfile(os.path.join(folder, stem + ext)):
                                            z.write(os.path.join(folder, stem + ext), os.path.join(title, stem + ext))
                            z.writestr(os.path.join(title, 'מלל.txt'), '\n\n'.join(f'מקבץ {c["seg"]}\n{(c.get("text") or "").strip()}' for c in cur) + '\n')
                        body = buf.getvalue()
                        self.head(200, 'application/zip', len(body), {'Content-Disposition': "attachment; filename*=UTF-8''" + quote(title + ' - כל המקבצים.zip'), 'Cache-Control': 'no-store'})
                        if self.command != 'HEAD':
                            self.wfile.write(body)
                        return
                    joined = os.path.join(folder, os.path.basename(folder) + ' - הכל ברצף')
                    with JOIN_LOCK:                           # made again on every request: a segment may have a newer version
                        engine.join_clips([os.path.join(folder, c['file'] + '.wav') for c in cur], joined, SEG_GAP, cur[0].get('style') or 'radio')
                    return self.send_file(joined + '.' + m[2], MIME['.' + m[2]], f'{title} - הכל ברצף.{m[2]}')
            m = re.fullmatch(r'/media/(c[0-9a-f]{10})/(mp3|wav|zip|dmp3|dwav)', u.path)
            if m:
                clip = next((c for c in read_state(me['name'])['clips'] if c['id'] == m[1] and c.get('status') == 'ready'), None)
                folder = (clip or {}).get('folder') or ''
                if clip and os.path.isdir(folder) and os.path.realpath(folder).startswith(os.path.realpath(config.output_dir()) + os.sep):
                    dl = parse_qs(u.query).get('dl')
                    if m[2] == 'zip':
                        buf = io.BytesIO()
                        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_STORED) as z:
                            for name in sorted(os.listdir(folder)):
                                if os.path.isfile(os.path.join(folder, name)):
                                    z.write(os.path.join(folder, name), os.path.join(clip['file'], name))
                        body = buf.getvalue()
                        self.head(200, 'application/zip', len(body), {'Content-Disposition': "attachment; filename*=UTF-8''" + quote(clip['file'] + '.zip'), 'Cache-Control': 'no-store'})
                        if self.command != 'HEAD':
                            self.wfile.write(body)
                        return
                    stem, kind = (clip.get('dryFile') or '', m[2][1:]) if m[2][0] == 'd' else (clip['file'], m[2])
                    p = os.path.join(folder, stem + '.' + kind) if stem else ''
                    if p and os.path.isfile(p):
                        return self.send_file(p, MIME['.' + kind], stem + '.' + kind if dl else None)
            self.send_json({'error': 'לא נמצא'}, 404)
        except (BrokenPipeError, ConnectionError):
            pass
        except Exception as e:  # noqa: BLE001
            log(f'GET {self.path.split("?")[0]} failed: {type(e).__name__}: {e}')
            try:
                self.send_json({'error': 'שגיאה בשרת'}, 500)
            except Exception:  # noqa: BLE001
                pass

    def do_POST(self):
        try:
            u = urlparse(self.path)
            n = int(self.headers.get('Content-Length') or 0)
            if self.headers.get('X-NS') != '1':                 # a page of another site cannot send this header
                self.close_connection = True
                return self.send_json({'error': 'בקשה לא מוכרת'}, 400)
            if u.path == '/api/login':
                ip, t = self.client(), time.time()
                FAILS[ip] = [x for x in FAILS.get(ip, []) if t - x < 600]
                if len(FAILS[ip]) >= 10 or sum(len(v) for v in FAILS.values()) >= 200:
                    self.close_connection = True
                    return self.send_json({'error': 'יותר מדי ניסיונות. אפשר לנסות שוב בעוד כמה דקות'}, 429)
                b = json.loads(self.rfile.read(min(n, 4096)) or b'{}') if n else {}
                me = who(str(b.get('token') or ''))
                if not me:
                    FAILS[ip].append(t)
                    log(f'wrong token from {ip}')
                    return self.send_json({'error': 'הקישור לא תקף. צריך לבקש קישור חדש'}, 401)
                secure = '; Secure' if (self.headers.get('X-Forwarded-Proto') == 'https' or self.headers.get('Tailscale-User-Login')) else ''
                log(f'login {me["name"]} from {ip}')
                return self.send_json({'ok': True}, extra={'Set-Cookie': f'ns={me["token"]}; Path=/; Max-Age=7776000; HttpOnly; SameSite=Strict{secure}'})
            me = self.me()
            if not me:
                self.close_connection = True
                return self.send_json({'error': 'צריך להיכנס דרך הקישור האישי', 'login': True}, 401)
            if u.path in ('/api/flyer/upload', '/api/take/upload', '/api/music/upload', '/api/say/listen'):
                limit = FLYER_MAX if 'flyer' in u.path else MUSIC_MAX if 'music' in u.path else SAY_REC_MAX if 'say' in u.path else TAKE_MAX
                if n > limit:
                    self.close_connection = True
                    raise Refuse('הקובץ גדול מדי')
                fn = flyer_upload if 'flyer' in u.path else music_upload if 'music' in u.path else say_listen if 'say' in u.path else clip_from_take
                return self.send_json(fn(me, parse_qs(u.query), self.rfile, n))
            if n > 400 * 1024:
                self.close_connection = True
                raise Refuse('בקשה גדולה מדי')
            b = json.loads(self.rfile.read(n) or b'{}') if n else {}
            if not isinstance(b, dict):
                raise Refuse('בקשה לא תקינה')
            self.send_json(handle_post(me, u.path, b))
        except (Refuse, engine.EngineError) as e:
            self.close_connection = True
            self.send_json({'error': str(e)}, 400)
        except (ValueError, RuntimeError) as e:
            self.close_connection = True
            self.send_json({'error': str(e)[:200] or 'בקשה לא תקינה'}, 400)
        except (BrokenPipeError, ConnectionError):
            pass
        except Exception as e:  # noqa: BLE001
            log(f'POST {self.path.split("?")[0]} failed: {type(e).__name__}: {e}')
            try:
                self.send_json({'error': 'שגיאה בשרת'}, 500)
            except Exception:  # noqa: BLE001
                pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def main():
    if sys.stdout is None:                      # started windowless (pythonw): nothing to print to
        sys.stdout = sys.stderr = open(os.devnull, 'w')
    recover()
    host = config.get('HOST', '127.0.0.1')
    srv = Server((host, config.port()), Handler)
    mode = ('personal links: ' + ', '.join(u['name'] for u in config.users())) if config.users() else 'open to whoever has the address'
    log(f'listening on {host}:{config.port()}; {mode}')
    print(f'Narration Studio on http://{host}:{config.port()}  ({mode})')
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
