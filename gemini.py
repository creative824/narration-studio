"""Narration Studio - a small Gemini client (text and vision). The key comes from config, server side only."""
import base64
import json
import time
import urllib.error
import urllib.request

import config


def _gen(model, body, timeout=180):
    r = urllib.request.Request(f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent',
                               data=json.dumps(body).encode('utf-8'),
                               headers={'Content-Type': 'application/json', 'x-goog-api-key': config.gemini_key()})
    return json.load(urllib.request.urlopen(r, timeout=timeout))


_REST = {}            # model -> time until which it is skipped (out of quota, or not answering)


def text(parts, temperature=0.4, as_json=False, timeout=75):
    """parts: [{'text': ...}, {'image': path}, {'audio': path, 'mime': 'audio/mp3'}] -> the model's answer (a str, or the parsed JSON when as_json).
    Models are tried in order. One that is out of quota rests for 30 minutes and one that timed out for 10, so the
    next request does not wait on it again."""
    if not config.gemini_key():
        raise RuntimeError('אין מפתח Gemini במערכת')
    body_parts = []
    for p in parts:
        if 'image' in p or 'audio' in p:
            with open(p.get('image') or p['audio'], 'rb') as f:
                body_parts.append({'inline_data': {'mime_type': p.get('mime') or 'image/png', 'data': base64.b64encode(f.read()).decode()}})
        else:
            body_parts.append({'text': p['text']})
    cfg = {'temperature': temperature}
    if as_json:
        cfg['responseMimeType'] = 'application/json'
    err = None
    models = config.gemini_models()
    for attempt in range(2):
        for m in [x for x in models if _REST.get(x, 0) < time.time()] or models[-1:]:
            try:
                res = _gen(m, {'contents': [{'parts': body_parts}], 'generationConfig': cfg}, timeout)
                out = ''.join(x.get('text', '') for x in res['candidates'][0]['content']['parts']).strip()
                if as_json:
                    out = out.strip('`').removeprefix('json').strip()
                    return json.loads(out)
                return out
            except urllib.error.HTTPError as e:
                err = e
                if e.code == 429:
                    _REST[m] = time.time() + 1800
            except (TimeoutError, OSError) as e:
                err = e
                _REST[m] = time.time() + 600
            except Exception as e:  # noqa: BLE001 - a broken answer: next model
                err = e
        time.sleep(3)
    raise RuntimeError(f'Gemini לא ענה ({str(err)[:120]})')
