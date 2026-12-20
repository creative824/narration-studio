"""Narration Studio - settings. They come from a `.env` file next to this file (never committed; see .env.example)
or from real environment variables. Keys are read on the server only and are never sent to the browser.

  GEMINI_API_KEY, ELEVENLABS_API_KEY   the two services
  SECRETS_FILE                         optional: a JSON file holding {"gemini_api_key", "elevenlabs_api_key"} instead
  ACCESS_TOKENS                        empty = the studio is open to whoever has the address. To require personal links:
                                       name:token,name2:token2   (make one: python config.py add <name>)
  DAILY_CREDITS                        0 = no limit of our own. A number = narrator characters a person may use per day
  PUBLIC_URL                           the address people open, shown at the bottom of the page
  PORT (8795), HOST (127.0.0.1), OUTPUT_DIR (./output), FFMPEG, GEMINI_MODELS
"""
import json
import os
import re
import secrets
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
ENV = os.environ.get('NARRATION_STUDIO_ENV') or os.path.join(HERE, '.env')
MODELS = 'gemini-3-flash-preview,gemini-flash-latest,gemini-3.5-flash,gemini-flash-lite-latest'
_C = {'at': 0, 'v': None}


def _env():
    """the .env file, re-read when it changes (so a link can be added or revoked without a restart)."""
    try:
        at = os.path.getmtime(ENV)
    except OSError:
        at = -1
    if _C['v'] is None or at != _C['at']:
        v = {}
        try:
            with open(ENV, encoding='utf-8-sig') as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith('#') and '=' in line:
                        k, val = line.split('=', 1)
                        v[k.strip()] = val.strip().strip('"').strip("'")
        except OSError:
            pass
        _C.update(at=at, v=v)
    return _C['v']


def get(name, default=''):
    return (_env().get(name) or os.environ.get(name) or default).strip()


def _secret(name):
    v = get(name.upper())
    if not v and get('SECRETS_FILE'):
        try:
            with open(get('SECRETS_FILE'), encoding='utf-8') as f:
                v = (json.load(f).get(name) or '').strip()
        except (OSError, ValueError):
            v = ''
    return v


def gemini_key():
    return _secret('gemini_api_key')


def eleven_key():
    return _secret('elevenlabs_api_key')


def gemini_models():
    return [m.strip() for m in get('GEMINI_MODELS', MODELS).split(',') if m.strip()]


def port():
    return int(get('PORT', '8795'))


def data_dir():
    d = os.path.join(HERE, 'data')
    os.makedirs(d, exist_ok=True)
    return d


def output_dir():
    d = get('OUTPUT_DIR') or os.path.join(HERE, 'output')
    os.makedirs(d, exist_ok=True)
    return d


def ffmpeg():
    c = get('FFMPEG')
    if c and os.path.isfile(c):
        return c
    w = shutil.which('ffmpeg')
    if w:
        return w
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        return 'ffmpeg'


def users():
    """[{name, token, daily_credits}] - one entry per person who holds a link. name:token[:daily_credits]"""
    out = []
    for part in get('ACCESS_TOKENS').split(','):
        bits = part.strip().split(':')
        if len(bits) >= 2 and re.fullmatch(r'[a-z0-9-]{1,24}', bits[0]) and len(bits[1]) >= 24:
            daily = int(bits[2]) if len(bits) > 2 and bits[2].isdigit() else int(get('DAILY_CREDITS', '0') or 0)
            out.append({'name': bits[0], 'token': bits[1], 'daily_credits': daily})
    return out


def _set(key, value):
    lines = []
    try:
        with open(ENV, encoding='utf-8-sig') as f:
            lines = f.read().splitlines()
    except OSError:
        pass
    hit = False
    for i, line in enumerate(lines):
        if line.strip().startswith(key + '='):
            lines[i], hit = f'{key}={value}', True
    if not hit:
        lines.append(f'{key}={value}')
    with open(ENV + '.tmp', 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    os.replace(ENV + '.tmp', ENV)


if __name__ == '__main__':
    import sys
    a = sys.argv[1:]
    cur = [u for u in users()]
    if a[:1] == ['add'] and len(a) >= 2 and re.fullmatch(r'[a-z0-9-]{1,24}', a[1]):
        cur = [u for u in cur if u['name'] != a[1]] + [{'name': a[1], 'token': secrets.token_urlsafe(32), 'daily_credits': None}]
        _set('ACCESS_TOKENS', ','.join(f'{u["name"]}:{u["token"]}' for u in cur))
        print(f'added "{a[1]}". Link: <address>/#k=<token>  - the token is in {ENV} (ACCESS_TOKENS)')
    elif a[:1] == ['remove'] and len(a) == 2:
        _set('ACCESS_TOKENS', ','.join(f'{u["name"]}:{u["token"]}' for u in cur if u['name'] != a[1]))
        print('removed', a[1])
    else:
        print('settings file:', ENV)
        print('people with a link:', ', '.join(u['name'] for u in cur) or 'none')
        print('keys:', 'gemini', 'yes' if gemini_key() else 'MISSING', '| elevenlabs', 'yes' if eleven_key() else 'MISSING')
        print('usage: python config.py add <name>   |   python config.py remove <name>   (name: a-z 0-9 -)')
