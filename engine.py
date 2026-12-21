"""Narration Studio - the sound side: ElevenLabs (text to speech, voice changer), and mastering with ffmpeg.

Two delivery styles:
  radio    THE DEFAULT. The delivery profile for radio / club / in-store spots (docs/delivery-profile.md): 48 kHz,
           -11.3 LUFS +-0.2, true peak under -1 dBTP, a bass shelf fitted to the voice, light compression, limiter,
           exactly 0.24 s of digital silence at each end and no fade, WAV 24-bit + MP3 320 CBR made from the WAV, dual mono.
  classic  optional. The softer social-media sound: -16 LUFS, a little warmth and room, WAV 16-bit + MP3 192.

Voices: voices.json next to this file (not committed; see voices.example.json) lists the narrators to offer:
[{"id": "<ElevenLabs voice id>", "label": "name on screen", "bass": 12}]. Without it, the account's own voices are offered.
"""
import array
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import uuid

import config

NOWIN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
SR = 48000
CREDITS_PER_MIN = 1000        # ElevenLabs voice changer: per minute of audio
MAX_TAKE_SEC = 300            # the voice changer takes at most 5 minutes a request
PAD = 0.24
STYLES = {'radio': {'label': 'רדיו', 'hint': 'פרופיל המסירה הקבוע: חזק ומלא, ‎-11.3 LUFS, WAV 24 ביט ו-MP3 320.', 'lufs': -11.3},
          'classic': {'label': 'רך', 'hint': 'עדין יותר, לסרטונים ולרשתות. ‎-16 LUFS.', 'lufs': -16.0}}
BASS_MAX = 14.0
BASS_TARGET = 3.4             # reference spot: the 20-120 Hz band sits 3.4 dB above the 500-4,000 Hz band
# how freely the narrator performs. text = eleven_v3 (stability must be 0 / 0.5 / 1), take = voice changer settings
ENERGY = {'calm': {'label': 'רגוע', 'tag': '', 'stability': 1.0,
                   'sts': {'stability': 0.75, 'similarity_boost': 0.8, 'style': 0.0, 'use_speaker_boost': True}},
          'normal': {'label': 'רגיל', 'tag': '', 'stability': 0.5,
                     'sts': {'stability': 0.5, 'similarity_boost': 0.8, 'style': 0.25, 'use_speaker_boost': True}},
          'high': {'label': 'נלהב', 'tag': '[excited]', 'stability': 0.0,
                   'sts': {'stability': 0.3, 'similarity_boost': 0.8, 'style': 0.6, 'use_speaker_boost': True}}}
PREVIEW_TEXT = 'שלום, כאן הקריין שלכם. ככה נשמעת הקריינות.'


class EngineError(ValueError):
    pass


def _run(args, timeout=600):
    r = subprocess.run([config.ffmpeg(), '-hide_banner', '-nostdin', *args], capture_output=True, creationflags=NOWIN, timeout=timeout)
    return r.returncode, r.stderr.decode('utf-8', 'ignore')


# ---------------------------------------------------------------- measuring
def _time(err):
    m = re.findall(r'time=(\d+):(\d+):([\d.]+)', err)
    return round(int(m[-1][0]) * 3600 + int(m[-1][1]) * 60 + float(m[-1][2]), 2) if m else 0.0


def measure(path, filters=None):
    """-> {dur, lufs, peak (dBTP), lra}"""
    code, err = _run(['-i', path, '-vn', '-af', ','.join((filters or []) + ['ebur128=peak=true']), '-f', 'null', '-'])
    out = {'dur': _time(err), 'lufs': None, 'peak': None, 'lra': None}
    tail = err[err.rfind('Summary:'):] if 'Summary:' in err else ''
    for key, pat in (('lufs', r'I:\s+(-?[\d.]+) LUFS'), ('peak', r'Peak:\s+(-?[\d.]+) dBFS'), ('lra', r'LRA:\s+(-?[\d.]+) LU')):
        m = re.search(pat, tail)
        if m:
            out[key] = round(float(m[1]), 1)
    return out


def duration(path):
    return _time(_run(['-i', path, '-vn', '-f', 'null', '-'])[1])


def peaks(path, n=48):
    """the outline of the sound for the screen: n numbers 0..1."""
    r = subprocess.run([config.ffmpeg(), '-v', 'error', '-nostdin', '-i', path, '-vn', '-ac', '1', '-ar', '4000', '-f', 's16le', '-'],
                       capture_output=True, creationflags=NOWIN, timeout=300)
    a = array.array('h')
    a.frombytes(r.stdout[:len(r.stdout) // 2 * 2])
    if not a:
        return []
    step = max(1, len(a) // n)
    out = [max(abs(min(a[i:i + step])), max(a[i:i + step])) / 32768 for i in range(0, step * n, step) if a[i:i + step]]
    top = max(out) or 1
    return [round(min(1.0, v / top), 2) for v in out]


def _bands(path, filters):
    """(level of 20-120 Hz) - (level of 500-4,000 Hz) in dB, after the filters. None when numpy is missing."""
    try:
        import numpy as np
    except ImportError:
        return None
    r = subprocess.run([config.ffmpeg(), '-v', 'error', '-nostdin', '-i', path, '-vn', '-af', ','.join(filters + ['aresample=16000']),
                        '-ac', '1', '-f', 's16le', '-'], capture_output=True, creationflags=NOWIN, timeout=300)
    x = np.frombuffer(r.stdout[:len(r.stdout) // 2 * 2], dtype=np.int16).astype(np.float64)
    if len(x) < 8000:
        return None
    p = np.abs(np.fft.rfft(x)) ** 2
    f = np.fft.rfftfreq(len(x), 1 / 16000)
    lo, mid = p[(f >= 20) & (f < 120)].sum(), p[(f >= 500) & (f < 4000)].sum()
    if lo <= 0 or mid <= 0:
        return None
    return 10 * float(np.log10(lo / mid))


def fit_bass(path, voice_id=''):
    """dB for the 120 Hz shelf. A voice tuned by ear (its "bass" in voices.json) keeps its number; another is fitted so
    its lows sit against its mids the way the reference spot does, never past BASS_MAX."""
    known = next((v.get('bass') for v in voices() if v['id'] == voice_id), None)
    if isinstance(known, (int, float)):
        return float(known)
    base = _bands(path, [])
    if base is None:
        return 10.0
    if base >= BASS_TARGET:
        return 0.0
    lo, hi = 0.0, BASS_MAX
    for _ in range(5):
        g = (lo + hi) / 2
        d = _bands(path, [f'bass=g={g:.1f}:f=120:w=0.6'])
        if d is None:
            return 10.0
        if d < BASS_TARGET:
            lo = g
        else:
            hi = g
    return round((lo + hi) / 2, 1)


# ---------------------------------------------------------------- mastering
TRIM = ('silenceremove=start_periods=1:start_threshold=-60dB:start_silence=0', 'areverse',
        'silenceremove=start_periods=1:start_threshold=-60dB:start_silence=0', 'areverse')


def master_radio(src, out_base, voice_id='', tempo=1.0):
    """src -> out_base.wav (24-bit, 48 kHz, dual mono) + out_base.mp3 (320 CBR) -> stats. The chain, in order:
    (opening ramp when the first phrase sits apart from the rest), 48 kHz, bass shelf, compressor, gain found by
    bisection (measured after the limiter, which eats part of it), limiter, silence trimmed at both ends, exactly
    0.24 s of silence added at each end. Loudness is measured on the dual-mono file, as the reference was."""
    pre = ['aformat=channel_layouts=mono', f'aresample={SR}']
    if abs(tempo - 1.0) > 0.005:
        pre.append(f'atempo={tempo:.4f}')
    bass = fit_bass(src, voice_id)
    chain = [f'bass=g={bass}:f=120:w=0.6', 'acompressor=threshold=-6.5dB:ratio=1.4:attack=36.48:release=1:knee=1.6:makeup=1.9275']
    target = STYLES['radio']['lufs']
    ramp, ceiling = [], 0.8                  # 0.8 is the reference ceiling; lowered only if the true peak still passes -1 dBTP
    for _ in range(4):
        st = _radio_pass(src, out_base, pre + ramp + chain, f'alimiter=limit={ceiling}:attack=7:release=120:level=0', target)
        gap = opening_gap(out_base + '.wav', st['dur'])
        if st['peak'] is not None and st['peak'] > -1.0 and ceiling > 0.61:
            ceiling = round(ceiling - 0.1, 1)
        elif gap is not None and abs(gap) > 0.5 and not ramp:
            ramp = opening_ramp(gap)
        else:
            break
    st.update(bass=bass, style='radio')
    st['warn'], st['checks'] = delivery_checks(out_base + '.wav', st, target, gap)
    return st


def _radio_pass(src, out_base, head, limit, target):
    stereo = 'aformat=channel_layouts=stereo'
    lo, hi = -18.0, 30.0             # the reference searches 0..30 for a raw voice; a narrator file that arrives loud needs less than 0
    for _ in range(13):
        gain = (lo + hi) / 2
        now = measure(src, head + [f'volume={gain:.2f}dB', limit, *TRIM, f'adelay={int(PAD * 1000)}:all=1', f'apad=pad_dur={PAD}', stereo])['lufs']
        if now is None:
            raise EngineError('העיבוד נכשל במדידת העוצמה')
        if now < target:
            lo = gain
        else:
            hi = gain
    gain = (lo + hi) / 2
    tail = [f'volume={gain:.2f}dB', limit, *TRIM, f'adelay={int(PAD * 1000)}:all=1', f'apad=pad_dur={PAD}', stereo]
    wav, mp3 = out_base + '.wav', out_base + '.mp3'
    code, err = _run(['-y', '-i', src, '-vn', '-af', ','.join(head + tail), '-ac', '2', '-ar', str(SR), '-c:a', 'pcm_s24le', wav])
    if code or not os.path.exists(wav):
        raise EngineError('העיבוד נכשל: ' + (err.strip().splitlines() or ['שגיאה לא ידועה'])[-1][:160])
    _run(['-y', '-i', wav, '-c:a', 'libmp3lame', '-b:a', '320k', '-ar', str(SR), '-ac', '2', mp3])
    st = measure(wav)
    st['gain'] = round(gain, 1)
    return st


def opening_gap(wav, dur):
    """LU by which the rest of the file is louder than its first 2.5 s (negative: the opening is the louder part)."""
    if dur < 6 + 2 * PAD:
        return None
    a, b = measure(wav, [f'atrim=start={PAD}:end={PAD + 2.5}'])['lufs'], measure(wav, [f'atrim=start={PAD + 2.5}'])['lufs']
    return None if a is None or b is None else round(b - a, 1)


def opening_ramp(gap):
    """step 1 of the delivery chain: bring the first phrase to the level of the rest and ease back over 0.4 s.
    (The reference asks for the ramp to sit inside a pause; here it ends 2.5 s in.)"""
    g = 10 ** (max(-4.0, min(4.0, gap)) / 20)
    return [f"volume='if(lt(t,2.1),{g:.4f},if(lt(t,2.5),{g:.4f}-({g:.4f}-1)*(t-2.1)/0.4,1))':eval=frame"]


def delivery_checks(wav, st, target, gap=None):
    """the checks before delivery -> (warnings for the person, the full list of what was measured)."""
    warn, checks = [], []

    def check(ok, text, loud=False):
        checks.append(('✓ ' if ok else '✗ ') + text)
        if not ok and loud:
            warn.append(text)
    if st['lufs'] is not None:
        check(abs(st['lufs'] - target) <= 0.2, f'עוצמה {st["lufs"]} LUFS (יעד {target}, סטייה עד 0.2)', True)
    if st['peak'] is not None:
        check(st['peak'] <= -1.0, f'True Peak {st["peak"]} dBTP (תקרה ‎-1.0)', True)
    if st['lra'] is not None:
        check(st['lra'] <= 1.7, f'טווח דינמי LRA {st["lra"]} LU (יעד עד 1.7)')
    if gap is not None:
        check(abs(gap) <= 0.5, f'הפתיחה מול השאר: הפרש {abs(gap):.1f} LU (עד 0.5)')
    try:
        import numpy as np
        r = subprocess.run([config.ffmpeg(), '-v', 'error', '-nostdin', '-i', wav, '-ac', '1', '-f', 's32le', '-'], capture_output=True, creationflags=NOWIN, timeout=300)
        x = np.frombuffer(r.stdout[:len(r.stdout) // 4 * 4], dtype=np.int32)
        nz = np.flatnonzero(x)
        if len(nz):
            head, tail = nz[0] / SR, (len(x) - 1 - nz[-1]) / SR
            check(abs(head - PAD) < 0.02 and abs(tail - PAD) < 0.02, f'שתיקה בקצוות: {head:.2f} ו-{tail:.2f} שניות (יעד {PAD})', True)
            check(int(np.abs(x).max()) < 2 ** 31 - 256, 'אין דגימות ב-0 dBFS', True)
    except ImportError:
        pass
    return warn, checks


def master_classic(src, out_base, voice_id='', tempo=1.0):
    f = ['aformat=channel_layouts=mono', f'aresample={SR}']
    if abs(tempo - 1.0) > 0.005:
        f.append(f'atempo={tempo:.4f}')
    f += ['highpass=f=75:p=2', 'deesser=i=0.3:m=0.4:f=0.5:s=o', 'acompressor=threshold=-20dB:ratio=3:attack=8:release=160:makeup=1:knee=6',
          'equalizer=f=180:t=q:w=1:g=2.5', 'aecho=0.8:0.6:40|70:0.22|0.13']
    limit = 'alimiter=limit=0.84:attack=3:release=60:level=false'
    target = STYLES['classic']['lufs']
    now = measure(src, f)['lufs']
    if now is None:
        raise EngineError('העיבוד נכשל במדידת העוצמה')
    lift = target - now
    for _ in range(3):
        now = measure(src, f + [f'volume={lift:.2f}dB', limit])['lufs']
        if now is None or abs(target - now) < 0.3:
            break
        lift += target - now
    wav, mp3 = out_base + '.wav', out_base + '.mp3'
    code, err = _run(['-y', '-i', src, '-vn', '-af', ','.join(f + [f'volume={lift:.2f}dB', limit, *TRIM, 'adelay=80:all=1', 'apad=pad_dur=0.15']),
                      '-ac', '1', '-ar', str(SR), '-c:a', 'pcm_s16le', wav])
    if code or not os.path.exists(wav):
        raise EngineError('העיבוד נכשל: ' + (err.strip().splitlines() or ['שגיאה לא ידועה'])[-1][:160])
    _run(['-y', '-i', wav, '-c:a', 'libmp3lame', '-b:a', '192k', mp3])
    st = measure(wav)
    st.update(style='classic', warn=[], checks=[])
    return st


def master(src, out_base, style='radio', voice_id='', tempo=1.0):
    return (master_radio if style == 'radio' else master_classic)(src, out_base, voice_id, tempo)


# ---------------------------------------------------------------- background music
# the music's base level against the voice (LU, when the voice is silent); under the voice the ducking takes it down further
MUSIC_LEVELS = {'soft': {'label': 'שקט', 'db': -6.0}, 'medium': {'label': 'בינוני', 'db': -3.0}, 'strong': {'label': 'חזק', 'db': 0.0}}   # 20.12 user: couldn't hear the music - raised
MUSIC_INTROS = (0.0, 0.5, 1.0)       # seconds of music heard before the voice starts
MUSIC_TAILS = (0.5, 1.0, 1.5, 2.0)   # seconds of music heard after the voice ends (fades out)


def clean_music_opts(m):
    """-> {track, level, intro, tail, start, duck} with every value inside its allowed set, or None when no track is chosen."""
    if not isinstance(m, dict) or not str(m.get('track') or '').strip():
        return None

    def pick(v, allowed, default):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return default
        return min(allowed, key=lambda a: abs(a - v))
    return {'track': str(m['track'])[:20], 'level': m.get('level') if m.get('level') in MUSIC_LEVELS else 'medium',
            'intro': pick(m.get('intro'), MUSIC_INTROS, 0.0), 'tail': pick(m.get('tail'), MUSIC_TAILS, 1.0),
            'start': 'begin' if m.get('start') == 'begin' else 'random', 'duck': m.get('duck') is not False}


def mix_music(voice_wav, track, out_base, opts, style='radio', seed=None):
    """The voice-only master + a library track -> out_base.wav / .mp3, mastered to the style's loudness again.
    The voice file keeps its own edge silence; the music starts and ends inside it (so the edges stay digital silence),
    sits `intro` s before the voice and `tail` s after it (fading out), ducks under the voice, and the whole mix is brought back to
    the delivery loudness / true peak with the same limiter. No narrator call: this costs nothing."""
    import random
    import tempfile
    lead, trail = (PAD, PAD) if style == 'radio' else (0.08, 0.15)
    ch = 2 if style == 'radio' else 1
    target = STYLES[style]['lufs']
    vdur = duration(voice_wav)
    vm = measure(voice_wav)
    if not vdur or vm['lufs'] is None:
        raise EngineError('לא הצלחתי למדוד את הקריינות')
    intro, tail = opts['intro'], opts['tail']
    total = intro + vdur + tail
    mdur = total - lead - trail
    with tempfile.TemporaryDirectory(prefix='ns-mix-') as tmp:
        full = os.path.join(tmp, 'track.wav')
        code, err = _run(['-y', '-i', track, '-vn', '-ac', str(ch), '-ar', str(SR), '-c:a', 'pcm_s16le', full])
        tdur = duration(full) if code == 0 and os.path.exists(full) else 0
        if tdur < 3:
            raise EngineError('קובץ המוזיקה לא נקרא')
        start = 0.0
        if opts['start'] == 'random' and tdur - mdur > 1:
            start = round((random.Random(seed) if seed is not None else random).uniform(0, tdur - mdur - 0.5), 2)
        seg = os.path.join(tmp, 'seg.wav')
        if tdur - start >= mdur:
            args = ['-y', '-ss', f'{start}', '-i', full, '-t', f'{mdur:.3f}']
        else:                                                    # a short track repeats from its beginning
            start = 0.0
            args = ['-y', '-stream_loop', '-1', '-i', full, '-t', f'{mdur:.3f}']
        code, err = _run(args + ['-c:a', 'pcm_s16le', seg])
        sm = measure(seg)
        if code or sm['lufs'] is None:
            raise EngineError('לא הצלחתי להכין את קטע המוזיקה')
        gain = max(-30.0, min(24.0, vm['lufs'] + MUSIC_LEVELS[opts['level']]['db'] - sm['lufs']))
        fd = min(mdur / 2, tail + 0.6)
        music = [f'volume={gain:.2f}dB', 'afade=t=in:st=0:d=0.3', f'afade=t=out:st={mdur - fd:.3f}:d={fd:.3f}']
        if lead:
            music.append(f'adelay={int(lead * 1000)}:all=1')
        music.append(f'apad=whole_dur={total:.3f}')
        voice = ([f'adelay={int(intro * 1000)}:all=1'] if intro else []) + [f'apad=whole_dur={total:.3f}']
        if opts.get('duck', True):
            graph = (f"[1:a]{','.join(music)}[m];[0:a]{','.join(voice)},asplit=2[v][sc];"
                     "[m][sc]sidechaincompress=threshold=0.05:ratio=4:attack=60:release=600:makeup=1[md];[v][md]amix=inputs=2:normalize=0:duration=longest[mix]")
        else:
            graph = f"[1:a]{','.join(music)}[m];[0:a]{','.join(voice)}[v];[v][m]amix=inputs=2:normalize=0:duration=longest[mix]"
        raw = os.path.join(tmp, 'mix.wav')
        code, err = _run(['-y', '-i', voice_wav, '-i', seg, '-filter_complex', graph, '-map', '[mix]', '-t', f'{total:.3f}', '-ar', str(SR), '-ac', str(ch),
                          '-c:a', 'pcm_f32le', raw])
        if code or not os.path.exists(raw):
            raise EngineError('המיקס נכשל: ' + (err.strip().splitlines() or ['שגיאה לא ידועה'])[-1][:160])
        ceiling = 0.8
        now = measure(raw)['lufs']
        if now is None:
            raise EngineError('העיבוד נכשל במדידת העוצמה')
        g = target - now
        for _ in range(10):
            m = measure(raw, [f'volume={g:.2f}dB', f'alimiter=limit={ceiling}:attack=7:release=120:level=0'])
            if m['lufs'] is None:
                raise EngineError('העיבוד נכשל במדידת העוצמה')
            ok_peak = m['peak'] is None or m['peak'] <= -1.0
            if abs(m['lufs'] - target) <= 0.05 and ok_peak:
                break
            if not ok_peak and ceiling > 0.55:
                ceiling = round(ceiling - 0.05, 2)
            g += target - m['lufs']
        chain = f'volume={g:.2f}dB,alimiter=limit={ceiling}:attack=7:release=120:level=0'
        wav, mp3 = out_base + '.wav', out_base + '.mp3'
        code, err = _run(['-y', '-i', raw, '-af', chain, '-ac', str(ch), '-ar', str(SR), '-c:a', 'pcm_s24le' if style == 'radio' else 'pcm_s16le', wav])
        if code or not os.path.exists(wav):
            raise EngineError('העיבוד נכשל: ' + (err.strip().splitlines() or ['שגיאה לא ידועה'])[-1][:160])
        _run(['-y', '-i', wav, '-c:a', 'libmp3lame', '-b:a', '320k' if style == 'radio' else '192k', '-ar', str(SR), '-ac', str(ch), mp3])
    st = measure(wav)
    st.update(style=style, mix_gain=round(g, 1), music_start=start, music_gain_db=round(gain, 1), warn=[], checks=[])
    if style == 'radio':
        st['warn'], st['checks'] = delivery_checks(wav, st, target, None)
    return st


def join_clips(wavs, out_base, gap=0.6, style='radio'):
    """finished masters, in order -> one file (out_base.wav / .mp3) with `gap` seconds of silence between them.
    Nothing is re-processed: every part keeps its own loudness, and its own edge silence is part of the pause."""
    if not wavs:
        raise EngineError('אין קטעים מוכנים לחיבור')
    ch = 2 if style == 'radio' else 1
    args, graph = [], ''
    for i, w in enumerate(wavs):
        args += ['-i', w]
        graph += f'[{i}:a]aformat=sample_rates={SR}:channel_layouts={"stereo" if ch == 2 else "mono"}' + (f',apad=pad_dur={gap}' if i < len(wavs) - 1 else '') + f'[a{i}];'
    graph += ''.join(f'[a{i}]' for i in range(len(wavs))) + f'concat=n={len(wavs)}:v=0:a=1[out]'
    wav, mp3 = out_base + '.wav', out_base + '.mp3'
    code, err = _run(['-y', *args, '-filter_complex', graph, '-map', '[out]', '-ar', str(SR), '-ac', str(ch), '-c:a', 'pcm_s24le' if style == 'radio' else 'pcm_s16le', wav])
    if code or not os.path.exists(wav):
        raise EngineError('החיבור נכשל: ' + (err.strip().splitlines() or ['שגיאה לא ידועה'])[-1][:160])
    _run(['-y', '-i', wav, '-c:a', 'libmp3lame', '-b:a', '320k' if style == 'radio' else '192k', '-ar', str(SR), '-ac', str(ch), mp3])
    return duration(wav)


def to_mp3_small(src, dst):
    """a short microphone clip -> a small mono mp3 a model can listen to -> seconds."""
    code, err = _run(['-y', '-i', src, '-vn', '-ac', '1', '-ar', '16000', '-af', 'highpass=f=70', '-c:a', 'libmp3lame', '-b:a', '48k', dst], timeout=60)
    if code or not os.path.exists(dst):
        raise EngineError('ההקלטה לא נקראה כקובץ קול')
    return duration(dst)


def to_wav(src, dst, clean=False):
    """any upload -> a mono 48 kHz working copy. clean: a light tidy-up for a raw microphone take."""
    f = ['aformat=channel_layouts=mono', f'aresample={SR}']
    if clean:
        f += ['highpass=f=75:p=2', 'afftdn=nr=12:nf=-45', 'adeclick']
    code, err = _run(['-y', '-i', src, '-vn', '-af', ','.join(f), '-c:a', 'pcm_s16le', dst])
    if code or not os.path.exists(dst):
        raise EngineError('הקובץ הזה לא נקרא כקובץ קול')
    return duration(dst)


# ---------------------------------------------------------------- ElevenLabs
def _http_error(e):
    raw = e.read().decode('utf-8', 'ignore')
    try:
        det = json.loads(raw).get('detail')
        msg = (det.get('message') or det.get('status')) if isinstance(det, dict) else str(det)
    except ValueError:
        msg = raw[:160]
    if e.code in (401, 403):
        return 'המפתח של ElevenLabs לא תקין'
    if e.code == 429:
        return 'ElevenLabs עמוס כרגע. אפשר לנסות שוב בעוד דקה'
    return f'ElevenLabs סירב ({e.code}): {str(msg)[:140]}'


_SUB = {'at': 0, 'v': None}
_VOICES = {'at': 0, 'v': None, 'file_at': None}


def credits(fresh=False):
    """ElevenLabs credits left this month -> {left, limit} or None. Cached 5 minutes."""
    if not fresh and _SUB['v'] is not None and time.time() - _SUB['at'] < 300:
        return _SUB['v']
    key = config.eleven_key()
    if not key:
        return None
    try:
        r = json.load(urllib.request.urlopen(urllib.request.Request('https://api.elevenlabs.io/v1/user/subscription', headers={'xi-api-key': key}), timeout=15))
        _SUB.update(at=time.time(), v={'left': max(0, int(r.get('character_limit', 0)) - int(r.get('character_count', 0))),
                                       'limit': int(r.get('character_limit', 0))})
    except Exception:  # noqa: BLE001 - no network: the screen simply shows no balance
        _SUB.update(at=time.time())
    return _SUB['v']


def voices():
    """[{id, label, bass?}] - voices.json when it exists, else the voices of the ElevenLabs account (cached an hour)."""
    path = os.path.join(config.HERE, 'voices.json')
    try:
        at = os.path.getmtime(path)
    except OSError:
        at = None
    if at is not None:
        if _VOICES['file_at'] != at:
            try:
                with open(path, encoding='utf-8') as f:
                    v = [x for x in json.load(f) if isinstance(x, dict) and re.fullmatch(r'[A-Za-z0-9]{10,40}', str(x.get('id') or ''))]
                _VOICES.update(v=[{'id': x['id'], 'label': str(x.get('label') or x['id'])[:40], 'bass': x.get('bass')} for x in v], file_at=at)
            except (OSError, ValueError):
                _VOICES.update(v=[], file_at=at)
        return _VOICES['v']
    if _VOICES['v'] is None or time.time() - _VOICES['at'] > 3600:
        out = []
        if config.eleven_key():
            try:
                req = urllib.request.Request('https://api.elevenlabs.io/v2/voices?page_size=100', headers={'xi-api-key': config.eleven_key()})
                with urllib.request.urlopen(req, timeout=20) as r:
                    out = [{'id': v['voice_id'], 'label': (v.get('name') or v['voice_id'])[:40]} for v in json.load(r).get('voices', []) if v.get('voice_id')]
            except Exception:  # noqa: BLE001
                out = _VOICES['v'] or []
        _VOICES.update(v=out, at=time.time())
    return _VOICES['v']


def voice_ok(vid):
    return any(v['id'] == vid for v in voices())


def voice_label(vid):
    return next((v['label'] for v in voices() if v['id'] == vid), vid)


def _tts_call(text, voice_id, model, out, stability=None):
    body = {'text': text, 'model_id': model}
    if stability is not None:
        body['voice_settings'] = {'stability': stability}
    req = urllib.request.Request(
        f'https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?output_format=mp3_44100_192',
        data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
        headers={'xi-api-key': config.eleven_key(), 'Content-Type': 'application/json', 'Accept': 'audio/mpeg'})
    with urllib.request.urlopen(req, timeout=240) as r:
        data = r.read()
    if len(data) < 500:
        raise EngineError('ElevenLabs החזיר קובץ ריק')
    with open(out, 'wb') as f:
        f.write(data)


def with_energy(text, energy):
    """the text as it is sent to the narrator: an [excited] tag on every other sentence for the lively setting."""
    E = ENERGY.get(energy) or ENERGY['normal']
    if not E['tag'] or '[' in text:
        return text
    parts = [p.strip() for p in re.findall(r'[^.!?]+[.!?]*', text) if p.strip()]
    return ' '.join((E['tag'] + ' ' + p) if i % 2 == 0 else p for i, p in enumerate(parts))


def speak(text, voice_id, out, energy='normal'):
    """text -> mp3 in the narrator's voice. The expressive model first; the older one (which would read [tags] aloud,
    so they are taken out) when the account or the voice does not have it."""
    if not config.eleven_key():
        raise EngineError('אין מפתח ElevenLabs במערכת')
    E = ENERGY.get(energy) or ENERGY['normal']
    spoken = with_energy(text, energy)
    try:
        try:
            _tts_call(spoken, voice_id, 'eleven_v3', out, E['stability'])
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):
                raise
            _tts_call(re.sub(r'\[[^\]]{1,40}\]\s*', '', spoken), voice_id, 'eleven_multilingual_v2', out)
    except urllib.error.HTTPError as e:
        raise EngineError(_http_error(e)) from None
    except urllib.error.URLError as e:
        raise EngineError(f'אין חיבור ל-ElevenLabs ({str(e)[:80]})') from None
    return len(spoken)


def change_voice(src_wav, out, voice_id, energy='normal'):
    """a recorded take -> the same performance (pace, pauses, emphasis) in the narrator's voice."""
    key = config.eleven_key()
    if not key:
        raise EngineError('אין מפתח ElevenLabs במערכת')
    b = uuid.uuid4().hex

    def call(model):
        fields = {'model_id': model, 'remove_background_noise': 'true',
                  'voice_settings': json.dumps((ENERGY.get(energy) or ENERGY['normal'])['sts'])}
        body = bytearray()
        for k, v in fields.items():
            body += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        with open(src_wav, 'rb') as f:
            data = f.read()
        body += f'--{b}\r\nContent-Disposition: form-data; name="audio"; filename="take.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode() + data + f'\r\n--{b}--\r\n'.encode()
        req = urllib.request.Request(f'https://api.elevenlabs.io/v1/speech-to-speech/{voice_id}?output_format=mp3_44100_192', data=bytes(body),
                                     headers={'xi-api-key': key, 'Content-Type': f'multipart/form-data; boundary={b}', 'Accept': 'audio/mpeg'})
        with urllib.request.urlopen(req, timeout=300) as r, open(out, 'wb') as f:
            shutil.copyfileobj(r, f)
    try:
        try:
            call('eleven_voice_changer_v2')
        except urllib.error.HTTPError as e:
            if e.code not in (400, 404, 422):
                raise
            call('eleven_multilingual_sts_v2')
    except urllib.error.HTTPError as e:
        raise EngineError(_http_error(e)) from None
    except urllib.error.URLError as e:
        raise EngineError(f'אין חיבור ל-ElevenLabs ({str(e)[:80]})') from None
    if os.path.getsize(out) < 2000:
        raise EngineError('ElevenLabs החזיר קובץ ריק')
