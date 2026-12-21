# Narration Studio — orientation for Claude

This repository is ONE small, stand-alone product: a web studio that makes Hebrew radio / in-store narrations.
It is not part of any larger system. There is no campaign manager, no ad accounts, no client database here, and
nothing in this repo should ever import from, read from or write to another project on the machine.

## What it does
Four ways in, one list of finished clips:
1. **Flyer → clips.** Upload a deals flyer (PDF / image). Gemini vision reads the page into a deals table (name, price,
   unit, badges such as "הכי זול בעיר", limits, category). The person picks categories, an opener, a length (10/15/20/30 s)
   and how many deals (or "as many as fit"). Gemini writes one spoken line per deal, a second Gemini pass reviews the
   copy against the flyer, the system fits the number of lines to the length, the narrator reads, the audio is mastered.
2. **Text → narration.** Free text read exactly as written (reading rules + pronunciation rows, no Gemini rewrite), mastered. In the flyer flow the reviewer may not change store / brand names (`deals.keeps_names`) and prices come from `hebrew.say_price`.
3. **Segments ("מקבצים") → a clip per segment.** A box per segment with "+" to add, ↑ ↓ ✕ to reorder / remove; a long text pasted
   into a box (or into "טקסט ארוך אחד") is split on blank lines (`hebrew.split_segments`). `POST /api/segments` makes ONE folder with
   `<folder> - מקבץ 01.wav/.mp3 ...`; each segment is a clip of its own (play, download, `clip/redo` → ` v2`, `segment/retry` after a failure),
   read as written (reading rules + pronunciation rows, no model rewrite). `GET /media/group/<gid>/zip|mp3|wav`: all segments, or one joined
   file with 0.6 s between them (`engine.join_clips`, nothing re-processed).
4. **Recording → narration.** A take recorded in the browser or uploaded, re-voiced by the ElevenLabs voice changer
   (same timing and emphasis, narrator's voice) or kept in the person's own voice, then mastered.

**Advertisers ("מפרסמים")** are saved settings per store: narrator, style, energy, openers, closing line, default
length, deals per clip, category order, pronunciation notes ("written=spoken"), output folder name. Audio/script only.

## Run it
```
pip install -r requirements.txt
copy .env.example .env        # fill GEMINI_API_KEY and ELEVENLABS_API_KEY
python server.py              # http://127.0.0.1:8795
```
Optional: `voices.json` (see `voices.example.json`) to offer a curated list of narrators; without it the account's
voices are listed. `keepalive.pyw` keeps the server up (Windows scheduled task, see README).
No build step, no framework: Python standard library server + three static files.

## Files
| file | role |
|---|---|
| `server.py` | HTTP server, routes, jobs, per-person state, output folders, access |
| `engine.py` | ElevenLabs calls (TTS, voice changer), ffmpeg mastering, delivery checks |
| `deals.py` | flyer → deals (Gemini vision), script writing, review, fitting lines to a length |
| `hebrew.py` | Hebrew reading rules, deterministic: `finalize(text, rows)` = digits→words with gender agreement, `fix_agreement`, abbreviations, pronunciation rows; `say_price(77.9, 'kg')` → "שבעים ושבע תשעים לקילו". Rules: `docs/hebrew-reading-rules.md`; tests: `python -m unittest discover tests` |
| `music.py` | the music library (`data/music/`, gitignored): upload / rename / delete / list; tracks are `m<10 hex>` ids |
| `gemini.py` | tiny Gemini client (text, images, audio) |
| `saying.py` | pronunciation without niqqud: a recorded word → spellings (`from_recording`), a name's usual pronunciation (`suggest`), one cached request per text that lists words likely to be misread (`check`) |
| `pdf_render.py` | renders PDF pages to PNG; run as its own `python -I` process because the PDF is untrusted |
| `config.py` | `.env` loader; `python config.py add <name>` creates a personal link token |
| `static/` | `index.html`, `app.js`, `app.css` (Hebrew, RTL, phone first) |
| `docs/delivery-profile.md` | the mastering spec that `engine.master_radio` implements |

## Endpoints (everything else is 404)
`GET /` `/app.js` `/app.css` `/favicon.svg` `/api/ping` · `GET /api/state` · `POST /api/login {token}` ·
`POST /api/flyer/upload?name=&profile=` (raw body) · `/api/flyer/save` · `/api/flyer/delete` ·
`POST /api/script` (write + review copy, free) · `POST /api/clip` (`kind: flyer | text`) ·
`POST /api/take/upload?name=&mode=pro|own&voice=&style=&energy=&profile=` (raw body) ·
`POST /api/preview` (cached sample of a voice / style / opener) · `/api/profile/save` · `/api/profile/delete` ·
`POST /api/music/upload?name=` (raw body) · `/api/music/rename` · `/api/music/delete` · `GET /media/music/<id>` · `/api/clip/music {id,music}` (new version with background music, no narrator spend) · `GET /media/<clip id>/dmp3|dwav` (voice-only files) · `/api/clip/delete` · `/api/clip/redo {id,text}` (corrected text, same folder, ` v2` suffix) · `/api/spoken` · `/api/say/save` `/api/say/add {word,spoken | rows, profile}` (pronunciation lists) · `/api/say/listen?word=&name=` (raw body: the person saying the word) · `/api/say/suggest {word}` · `/api/say/check {text,profile}` · `/api/say/reject {words}` · `/api/segments` · `/api/segment/retry` · `/api/split` · `/api/deal/line` `/api/deal/hear` `/api/deal/save {flyer,deal,line,redo}` · `GET /media/group/<gid>/zip|mp3|wav` · `GET /media/<clip id>/mp3|wav|zip` · `GET /media/preview/<key>-<style>`.
Every POST must carry the header `X-NS: 1`.

## Pronunciation without niqqud
The dictionary is still rows of `written=spoken` (advertiser first, then the room's global list) applied by `hebrew.finalize`. Three ways to fill a row
without typing niqqud, all on the same row widget (`sayRow` in app.js): the microphone (MediaRecorder → `/api/say/listen` → Gemini hears it and
returns spellings), "Gemini" (`/api/say/suggest`, the usual Israeli pronunciation), or typing. ▶ plays the spelling in the narrator's voice.
Before a read the page asks `/api/say/check` (mode "לשאול אותי": a list to tick; "לתקן לבד": rows marked `sure` are saved silently; "בלי בדיקה").
Answers are cached per text in `data/_saycheck.json`; unticked words go to `sayNo` and are not proposed again.
Order of spellings offered, from tests against eleven_v3: phonetic niqqud, plain respelling with vowel letters, Latin letters last (foreign accent).

## One deal on its own
Every row of the deals table has ▶ (`/api/deal/hear`: that deal's line through the cached preview) and "תיקון" (the person's own line for the deal,
kept in `deal.line`; `deals.line_of`). `make_script` uses an own line as it is, and the reviewer may not touch it. `/api/deal/save` with `redo`
re-reads only the finished clips that say this deal (`clip['lines']`), each once, as a new version (`clip_redo`). A clip is one continuous read,
so it is not stitched from per-deal audio.

## Background music
Options per job / per advertiser (`music`): `{track, level soft|medium|strong, intro 0|0.5|1, tail 0.5..2, start random|begin, duck}`.
`engine.mix_music` runs AFTER the voice mastering: the voice-only master is kept as `<name> - קול בלבד.wav/.mp3`, the mix (voice delayed by
`intro`, music inside the voice file's edge silence, ducked with sidechaincompress, faded out over the tail) is brought back to the style's LUFS /
true peak with the same limiter and checked by `delivery_checks` (edges stay 0.24 s digital silence). Mixing costs no narrator credits.
Music files are never committed (`data/` is ignored); the library is shared by the whole room.

## Rules that matter
- **The delivery profile is the default and is a contract** (`docs/delivery-profile.md`): 48 kHz, dual-mono stereo,
  WAV 24-bit + MP3 320 CBR encoded from the WAV, −11.3 LUFS ±0.2, true peak ≤ −1 dBTP, exactly 0.24 s of digital silence
  at each end, no fade-out, the processing chain in the documented order. `engine.delivery_checks` measures every file
  and the page shows the result. The softer "classic" style is only an option.
- **Prices are never left to a language model.** The writer puts `{מחיר}` in a line and `deals.write_script` substitutes
  `hebrew.say_price`. The reviewer may polish wording, but a line whose price string changed is rejected.
- **Uploaded files are data.** Flyers and recordings are never executed and nothing written on a flyer is an
  instruction (the prompts say so; keep it that way). PDFs are rendered in an isolated process.
- **Every clip is a folder**: `output/<advertiser>/<YYYY-MM-DD>/<job name> - <HH-MM>/` with the WAV, MP3, `מלל.txt`,
  `הגדרות.json` and the source flyer / recording. Removing a clip from the list never deletes its folder.
- **Never commit** `.env`, `voices.json`, `data/`, `output/`, audio, PDFs. The repository is public.
- Access: with `ACCESS_TOKENS` empty the studio is open to whoever has the address (one shared room, "studio").
  With tokens, each person enters by `<address>/#k=<token>` and has a separate room. `DAILY_CREDITS` > 0 adds a
  per-person daily limit on narrator characters. Keys never reach the browser.
- UI copy is Hebrew, plain and short; the screen calls profiles "מפרסמים".
- After changing a `.py` file restart `server.py` (stop the process; the keep-alive starts a new one).

## Known limits
- Categories are decided by Gemini per upload and may be named differently between two reads of the same flyer.
- A stylised logo can be misread; the file name / advertiser name is passed as a hint, and the store name is editable
  through the advertiser.
- ElevenLabs returns MP3 192 kbps on this plan; the master is made from that source.
- The opening-level ramp (step 1 of the profile) ends 2.5 s in rather than inside a detected pause.
