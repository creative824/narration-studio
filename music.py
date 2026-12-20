"""Narration Studio - the music library: tracks people upload for background music (data/music/, never committed).
data/music/index.json = [{id, name, file, dur, added}]; the audio sits next to it as <id><ext>."""
import json
import os
import re
import threading
import uuid
from datetime import datetime

import config
import engine

LOCK = threading.RLock()
EXT = ('.mp3', '.wav', '.m4a', '.aac', '.ogg')
MAX_TRACKS = 80
MAX_BYTES = 60 * 1024 * 1024
MAX_SEC = 15 * 60
MIME = {'.mp3': 'audio/mpeg', '.wav': 'audio/wav', '.m4a': 'audio/mp4', '.aac': 'audio/aac', '.ogg': 'audio/ogg'}


def lib_dir():
    d = os.path.join(config.data_dir(), 'music')
    os.makedirs(d, exist_ok=True)
    return d


def _index_path():
    return os.path.join(lib_dir(), 'index.json')


def tracks():
    try:
        with open(_index_path(), encoding='utf-8') as f:
            rows = json.load(f)
    except (OSError, ValueError):
        return []
    return [t for t in rows if isinstance(t, dict) and re.fullmatch(r'm[0-9a-f]{10}', str(t.get('id'))) and os.path.isfile(os.path.join(lib_dir(), str(t.get('file'))))]


def _write(rows):
    with open(_index_path() + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    os.replace(_index_path() + '.tmp', _index_path())


def get(tid):
    return next((t for t in tracks() if t['id'] == tid), None)


def path_of(tid):
    t = get(tid)
    return os.path.join(lib_dir(), t['file']) if t else None


def clean_name(n):
    return ' '.join(re.sub(r'[\x00-\x1f<>]', ' ', str(n or '')).split())[:60]


def add(src, name):
    """a file already on disk (any location) -> a library track. The file is copied in, not moved. Raises ValueError (Hebrew)."""
    ext = os.path.splitext(src)[1].lower()
    if ext not in EXT:
        raise ValueError('אפשר להעלות MP3, WAV או M4A')
    with LOCK:
        if len(tracks()) >= MAX_TRACKS:
            raise ValueError('יש כבר הרבה קטעי מוזיקה. אפשר למחוק ישנים')
        tid = 'm' + uuid.uuid4().hex[:10]
        dst = os.path.join(lib_dir(), tid + ext)
        with open(src, 'rb') as a, open(dst, 'wb') as b:
            while True:
                chunk = a.read(1024 * 1024)
                if not chunk:
                    break
                b.write(chunk)
        dur = engine.duration(dst)
        if dur < 3 or dur > MAX_SEC:
            os.remove(dst)
            raise ValueError('הקובץ לא נקרא כמוזיקה (או שהוא קצר מ-3 שניות או ארוך מ-15 דקות)')
        t = {'id': tid, 'name': clean_name(name) or 'מוזיקה', 'file': tid + ext, 'dur': round(dur, 1), 'added': datetime.now().isoformat(timespec='seconds')}
        _write(tracks() + [t])
        return t


def rename(tid, name):
    with LOCK:
        rows, name = tracks(), clean_name(name)
        t = next((x for x in rows if x['id'] == tid), None)
        if not t or not name:
            raise ValueError('צריך שם לקטע')
        t['name'] = name
        _write(rows)
        return t


def delete(tid):
    with LOCK:
        rows = tracks()
        t = next((x for x in rows if x['id'] == tid), None)
        if t:
            _write([x for x in rows if x['id'] != tid])
            try:
                os.remove(os.path.join(lib_dir(), t['file']))
            except OSError:
                pass


def public():
    return [{'id': t['id'], 'name': t['name'], 'dur': t.get('dur')} for t in tracks()]
