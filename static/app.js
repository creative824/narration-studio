/* Narration Studio - the page. Server: server.py. Four ways in (flyer, text, segments, recording), one shelf of finished clips.
   An advertiser ("מפרסם") is a saved set of audio and script settings; picking one fills everything in.
   Every choice has a small play button: the sample is made once on the server and kept. */
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const LS = 'narration-studio-ui';
  const ui = Object.assign({ tab: 'flyer', ad: '', voice: '', style: 'radio', energy: 'normal', flyer: '', cats: [], opener: '', openerCustom: '', seconds: 20, count: 0,
    closer: 'short', closerText: '', text: '', segs: [''], segName: '', segGroup: '', sayMode: 'ask', takeMode: 'pro', music: { track: '', level: 'medium', intro: 0, tail: 1, start: 'random', duck: true } }, (() => { try { return JSON.parse(localStorage.getItem(LS) || '{}'); } catch { return {}; } })());
  const T = { draft: null, busy: '', err: {}, open: {}, redo: {}, lastSeg: 0, wrec: null, checkDone: null, deal: null, rec: null, saveTimer: 0, dirtyFlyer: null, deskSig: '', shelfSig: '', tableOpen: false };
  let S = null;
  const A = new Audio(); let playing = '';
  const save = () => { try { localStorage.setItem(LS, JSON.stringify(ui)); } catch { /* private mode */ } };
  const UNITS = [['', 'מחיר'], ['kg', 'לק"ג'], ['unit', 'ליח\''], ['100g', 'ל-100 ג\''], ['pack', 'למארז'], ['liter', 'לליטר']];
  const CLOSERS = [['short', 'תוקף המבצעים'], ['full', 'תוקף, מלאי וט.ל.ח'], ['custom', 'משפט משלי'], ['none', 'בלי סיום']];
  const ICON = { play: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4.5v15l13-7.5z" fill="currentColor"/></svg>',
    pause: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 4.5h4.5v15H6zM13.5 4.5H18v15h-4.5z" fill="currentColor"/></svg>',
    mic: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3" fill="currentColor"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>',
    stop: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor"/></svg>' };

  function toast(msg) { const t = $('toast'); t.textContent = msg; t.classList.add('show'); clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove('show'), 3800); }

  async function api(path, body, raw) {
    const r = await fetch(path, { method: body === undefined ? 'GET' : 'POST', credentials: 'same-origin',
      headers: body === undefined ? {} : Object.assign({ 'X-NS': '1' }, raw ? {} : { 'Content-Type': 'application/json' }), body: body === undefined ? undefined : raw ? body : JSON.stringify(body) });
    let j = {};
    try { j = await r.json(); } catch { /* not json */ }
    if (r.status === 401 && j.login) { gate(); throw new Error(j.error); }
    if (!r.ok || j.error) throw new Error(j.error || 'הפעולה נכשלה');
    return j;
  }

  function gate(msg) {
    S = null; clearTimeout(schedule.t);
    $('top').innerHTML = brand();
    $('desk').innerHTML = `<div class="gate"><h1>הכניסה בקישור אישי</h1><p>${esc(msg || 'כדי להיכנס פותחים את הקישור שקיבלת. אם הוא לא עובד, מבקשים קישור חדש ממי ששלח אותו.')}</p></div>`;
    $('shelf').innerHTML = '';
  }

  // ---------------------------------------------------------------- state
  const ad = () => (S.profiles || []).find((p) => p.id === ui.ad) || null;
  const flyer = () => (S.flyers || []).find((f) => f.id === ui.flyer) || (S.flyers || [])[0] || null;
  const voiceId = () => ((S.voices || []).some((v) => v.id === ui.voice) ? ui.voice : ((S.voices || [])[0] || {}).id || '');
  const musicNow = () => ((S.music || []).some((t) => t.id === ui.music.track) ? ui.music : Object.assign({}, ui.music, { track: '' }));
  const sound = () => ({ voice: voiceId(), style: ui.style, energy: ui.energy, profile: ui.ad, music: musicNow() });
  const openerText = () => (ui.opener === '__custom' ? ui.openerCustom : ui.opener);

  function applyAd(p) {
    if (!p) return;
    Object.assign(ui, { voice: p.voice || ui.voice, style: p.style || 'radio', energy: p.energy || 'normal', seconds: p.seconds || 20, count: p.count || 0,
      closer: p.closer || 'short', closerText: p.closerText || '', opener: (p.openers || [])[0] || '', openerCustom: '',
      music: Object.assign({ track: '', level: 'medium', intro: 0, tail: 1, start: 'random', duck: true }, p.music || {}) });
    T.draft = null; save();
  }

  async function refresh(force) {
    let s;
    try { s = await api('/api/state'); } catch { return; }
    if (T.dirtyFlyer) s.flyers = s.flyers.map((f) => (f.id === T.dirtyFlyer.id ? T.dirtyFlyer : f));
    S = s;
    const deskSig = JSON.stringify([s.flyers.map((f) => [f.id, f.status]), s.profiles, s.voices.length, s.ready, s.music]);
    const shelfSig = JSON.stringify([s.clips, s.publicUrl]);
    renderTop();
    if (force || deskSig !== T.deskSig) { T.deskSig = deskSig; renderDesk(); }
    if (force || shelfSig !== T.shelfSig) { T.shelfSig = shelfSig; renderShelf(); }
    schedule();
  }
  function schedule() {
    clearTimeout(schedule.t);
    const busy = S && (S.clips.some((c) => c.status === 'working') || S.flyers.some((f) => f.status === 'working'));
    schedule.t = setTimeout(refresh, busy ? 2200 : 25000);
  }

  // one sample at a time; the button shows it is on its way
  async function hear(el, body, path) {
    if (el.disabled) return;
    const old = el.innerHTML; el.disabled = true; el.innerHTML = '<span class="spin"></span>';
    try { const r = await api(path || '/api/preview', body); A.pause(); playing = ''; A.src = r.url; await A.play().catch(() => {}); if (S) renderShelf(); }
    catch (err) { toast(err.message); }
    el.disabled = false; el.innerHTML = old;
  }

  // ---------------------------------------------------------------- top
  const brand = () => '<div class="brand"><i><b></b><b></b><b></b><b></b></i>אולפן קריינות</div>';
  function renderTop() {
    const u = S.usage || { today: 0, cap: 0 }, c = S.credits, n = (x) => Number(x).toLocaleString('he-IL');
    // with a daily limit of our own the meter shows it; otherwise what is left in the narrator account this month
    const [text, pct] = u.cap ? [`היום: ${n(u.today)} מתוך ${n(u.cap)} תווים`, u.today / u.cap] : c ? [`נשארו ${n(c.left)} מתוך ${n(c.limit)} תווים החודש`, c.left / (c.limit || 1)] : ['', 0];
    $('top').innerHTML = `${brand()}${text ? `<div class="meter" title="כל תו שהקריין מקריא נספר ביתרה של ElevenLabs.">${text}<div><span></span></div></div>` : ''}`;
    const bar = $('top').querySelector('.meter span'); if (bar) bar.style.width = Math.min(100, Math.round(pct * 100)) + '%';
  }

  // ---------------------------------------------------------------- desk
  function adsRow() {
    const cur = ad();
    return `<div class="ads" role="group" aria-label="מפרסמים">
      ${(S.profiles || []).map((p) => `<button class="ad" data-a="ad" data-id="${p.id}" aria-pressed="${p.id === ui.ad}"><span class="av">${esc((p.name || '?').trim()[0])}</span><span class="nm">${esc(p.name)}</span></button>`).join('')}
      <button class="ad new" data-a="ad-new">+ מפרסם חדש</button><button class="ad new" data-a="say-global" title="מילים שנאמרות לא נכון, לכל המפרסמים">הגייה כללית</button></div>
      ${cur ? `<div class="adbar"><span>עובדים על <b>${esc(cur.name)}</b>. הקבצים נשמרים בתיקייה שלו.</span><button class="link" data-a="ad-edit">עריכה</button><button class="link" data-a="ad-keep">לשמור את ההגדרות של עכשיו</button><button class="link" data-a="ad-none">בלי מפרסם</button></div>`
    : (S.profiles || []).length ? '' : '<div class="adbar">מפרסם זוכר קריין, פתיחים, סיום ואורך, כך שלא מגדירים כל פעם מחדש.</div>'}`;
  }

  function soundPanel() {
    const v = voiceId();
    return `<div class="panel"><span class="lab">קריין. הכפתור ▶ משמיע דוגמה</span>
      <div class="chips">${(S.voices || []).map((x) => `<span class="voice ${x.id === v ? 'on' : ''}"><button data-a="voice" data-id="${x.id}" aria-pressed="${x.id === v}">${esc(x.label)}</button><button data-a="hear-voice" data-id="${x.id}" aria-label="דוגמה לקול ${esc(x.label)}">▶</button></span>`).join('') || '<span class="hint">אין קולות זמינים כרגע.</span>'}</div>
      <div class="row"><div><span class="lab">סגנון צליל</span><div class="seg">${Object.entries(S.styles).map(([k, s]) => `<button data-a="set" data-k="style" data-v="${k}" aria-pressed="${ui.style === k}">${esc(s.label)}</button><button class="hear" data-a="hear-style" data-v="${k}" aria-label="דוגמה בסגנון ${esc(s.label)}">▶</button>`).join('')}</div></div>
      <div><span class="lab">אנרגיה</span><div class="seg">${Object.entries(S.energy).map(([k, l]) => `<button data-a="set" data-k="energy" data-v="${k}" aria-pressed="${ui.energy === k}">${esc(l)}</button>`).join('')}</div></div></div>
      <p class="hint">${esc((S.styles[ui.style] || {}).hint || '')} הדוגמאות של הסגנון הן אותו משפט, מעובד בשתי הדרכים.</p></div>`;
  }

  function openersOf(f) {
    const out = [];
    ((ad() || {}).openers || []).concat(f.openers || []).forEach((o) => { if (o && !out.includes(o)) out.push(o); });
    return out;
  }
  const notesHtml = (notes, ok) => ((notes || []).length ? `<ul class="notes ${ok === false ? 'bad' : ''}">${notes.map((n) => `<li>${esc(n)}</li>`).join('')}</ul>` : '');

  function flyerPanel() {
    const f = flyer();
    const picker = (S.flyers || []).length > 1 ? `<select class="in" data-f="flyer" aria-label="עלון">${S.flyers.map((x) => `<option value="${x.id}" ${f && x.id === f.id ? 'selected' : ''}>${esc(x.store || x.name)}, ${esc((x.created || '').slice(5, 10).split('-').reverse().join('.'))}</option>`).join('')}</select>` : '';
    const drop = `<label class="drop" data-drop><b>${f ? 'עלון אחר' : 'מעלים עלון מבצעים'}</b><span>PDF או תמונה. המערכת קוראת את המבצעים ומחלקת לקטגוריות.</span><input type="file" data-f="flyer-file" accept="application/pdf,image/png,image/jpeg,image/webp,.pdf" hidden></label>`;
    const err = T.err.flyer ? `<p class="err">${esc(T.err.flyer)}</p>` : '';
    if (T.busy === 'flyer') return '<div class="panel"><p><span class="spin"></span> מעלה את העלון…</p></div>';
    if (!f) return `<div class="panel">${drop}${err}</div>`;
    if (f.status === 'working') return `<div class="panel"><h2>קורא את העלון</h2><p><span class="spin"></span> ${esc(f.name)}. זה לוקח כחצי דקה.</p></div>`;
    if (f.status === 'error') return `<div class="panel"><h2>העלון לא נקרא</h2><p class="err">${esc(f.error || '')}</p><div class="acts"><button class="btn line" data-a="flyer-del">להסיר אותו</button></div></div><div class="panel">${drop}</div>`;
    const on = f.deals.filter((d) => d.on !== false);
    const cats = f.categories || [];
    ui.cats = ui.cats.filter((c) => cats.includes(c));
    const ops = openersOf(f);
    if (ui.opener !== '__custom' && ui.opener !== '' && !ops.includes(ui.opener)) ui.opener = ops[0] || '';
    const d = T.draft && T.draft.flyer === f.id ? T.draft : null;
    const spin = (k) => (T.busy === k ? '<span class="spin"></span>' : '');
    return `<div class="panel">
      <div class="flyhead"><h2>${esc((ad() || {}).store || f.store || 'עלון')}</h2>${f.validity ? `<span class="valid">${esc(f.validity)}</span>` : ''}<span class="hint" style="margin:0">${on.length} מבצעים</span><button class="link" data-a="flyer-del">הסרה</button></div>
      ${picker}
      <span class="lab">על מה הקטע? בלי בחירה, מכל העלון</span>
      <div class="chips">${cats.map((c) => `<button class="chip" data-a="cat" data-v="${esc(c)}" aria-pressed="${ui.cats.includes(c)}">${esc(c)}<span class="n">${on.filter((x) => x.category === c).length}</span></button>`).join('')}</div>
      <details class="table" ${T.tableOpen ? 'open' : ''}><summary>טבלת המבצעים, לתיקון ולסימון</summary>
        <div class="deals">${cats.map((c) => `<div class="cat-h">${esc(c)}</div>` + f.deals.map((x, i) => (x.category !== c ? '' : `<div class="deal ${x.on === false ? 'off' : ''}" data-i="${i}">
          <input type="checkbox" data-d="on" ${x.on === false ? '' : 'checked'} aria-label="לכלול את ${esc(x.name)}">
          <input class="in" data-d="name" value="${esc(x.name)}" aria-label="שם המוצר">
          <input class="in price" data-d="price" inputmode="decimal" value="${x.price == null ? '' : Number(x.price).toFixed(2)}" aria-label="מחיר">
          <select class="in" data-d="unit" aria-label="יחידה">${UNITS.map(([k, l]) => `<option value="${k}" ${x.unit === k ? 'selected' : ''}>${l}</option>`).join('')}</select>
          <div class="tags"><button type="button" class="mini" data-a="deal-hear" data-i="${i}" title="לשמוע רק את המבצע הזה" aria-label="לשמוע את ${esc(x.name)}">▶</button><button type="button" class="mini" data-a="deal-fix" data-i="${i}" title="לתקן את מה שהקריין אומר על המבצע הזה, או הגייה של מילה">תיקון</button>${x.line ? '<span class="own">נוסח מתוקן</span>' : ''}${x.qty > 1 ? `<span>${x.qty} ב-</span>` : ''}${(x.badges || []).map((b) => `<b>${esc(b)}</b>`).join('')}${x.details ? `<span>${esc(x.details)}</span>` : ''}${x.limits ? `<span>${esc(x.limits)}</span>` : ''}
            <select data-d="category" aria-label="קטגוריה">${cats.map((k) => `<option ${k === x.category ? 'selected' : ''}>${esc(k)}</option>`).join('')}</select></div></div>`)).join('')).join('')}</div></details>
      <span class="lab">פתיח</span>
      <div class="with-play"><select class="in" data-f="opener">${ops.map((o) => `<option value="${esc(o)}" ${ui.opener === o ? 'selected' : ''}>${esc(o)}</option>`).join('')}<option value="" ${ui.opener === '' ? 'selected' : ''}>שהמערכת תכתוב פתיח</option><option value="__custom" ${ui.opener === '__custom' ? 'selected' : ''}>פתיח משלי…</option></select>
        <button class="hear" data-a="hear-opener" aria-label="לשמוע את הפתיח בקול שנבחר" ${ui.opener === '' ? 'disabled' : ''}>▶ לשמוע</button></div>
      ${ui.opener === '__custom' ? `<input class="in gap" data-f="openerCustom" value="${esc(ui.openerCustom)}" placeholder="למשל: מעדני בשר ודגים, המבצעים של השבוע!" maxlength="160" aria-label="פתיח משלי">` : ''}
      <div class="row"><div><span class="lab">אורך הקטע</span><div class="seg">${S.secondsOptions.map((n) => `<button data-a="set" data-k="seconds" data-v="${n}" aria-pressed="${ui.seconds === n}">${n} שנ'</button>`).join('')}</div></div>
        <div><span class="lab">כמה מבצעים</span><select class="in" data-f="count"><option value="0">כמה שנכנסים באורך</option>${[1, 2, 3, 4, 5, 6, 8].map((n) => `<option value="${n}" ${ui.count === n ? 'selected' : ''}>${n} מבצעים</option>`).join('')}</select></div>
        <div><span class="lab">סיום</span><select class="in" data-f="closer">${CLOSERS.map(([k, l]) => `<option value="${k}" ${ui.closer === k ? 'selected' : ''}>${l}</option>`).join('')}</select></div></div>
      ${ui.closer === 'custom' ? `<input class="in gap" data-f="closerText" value="${esc(ui.closerText)}" placeholder="משפט הסיום, כמו שהקריין אומר אותו" maxlength="160" aria-label="משפט סיום משלי">` : ''}
      ${d ? `<div class="draft"><div class="fit"><strong>${d.est} שנ'</strong><span class="${d.est > d.seconds + 0.5 ? 'over' : ''}">צפי, מתוך ${d.seconds}</span><span>${d.n} מבצעים</span><span class="hint" style="margin:0">האורך הסופי נמדד אחרי ההקראה ומתוקן לבד</span></div>
        <textarea class="in" rows="6" data-f="draftText" maxlength="1500" aria-label="המלל של הקטע">${esc(d.text)}</textarea>
        ${sayTools('draftText')}
        <span class="lab">כך זה יישלח לקריין (מספרים, הגייה): ההקראה מתחילה רק אחרי "להפיק קריינות"</span><p class="spoken" dir="auto" data-spoken>${esc(T.spoken || '')}</p>
        <p class="hint">${(d.notes || []).length ? 'Gemini עבר על המלל מול העלון. מה שתוקן:' : 'Gemini עבר על המלל מול העלון ולא מצא מה לתקן.'}</p>${notesHtml(d.notes, d.reviewOk)}</div>` : ''}
      ${err}${T.busy === 'write' || T.busy === 'each' ? '<p class="hint">כותב את המלל ובודק אותו מול העלון. זה לוקח עד דקה וחצי.</p>' : ''}
      <div class="acts">${d ? `<button class="btn go" data-a="produce" ${T.busy ? 'disabled' : ''}>${spin('produce')}להפיק קריינות</button><button class="btn line" data-a="write" ${T.busy ? 'disabled' : ''}>${spin('write')}לכתוב מחדש</button>`
    : `<button class="btn go" data-a="write" ${T.busy ? 'disabled' : ''}>${spin('write')}לכתוב מלל</button>`}
        <button class="btn line" data-a="each" ${T.busy ? 'disabled' : ''} title="קטע נפרד לכל קטגוריה שסומנה, או לכל הקטגוריות">${spin('each')}קטע לכל קטגוריה</button></div>
    </div><div class="panel">${drop}</div>`;
  }

  // ---------------------------------------------------------------- background music
  const MD = { track: '', level: 'medium', intro: 0, tail: 1, start: 'random', duck: true };
  function musicFields(m, lib) {
    m = Object.assign({}, MD, m || {});
    const O = S.musicOptions || { levels: {}, intros: [], tails: [] };
    const opt = (list, cur) => list.map(([k, l]) => `<option value="${esc(k)}" ${String(cur) === String(k) ? 'selected' : ''}>${esc(l)}</option>`).join('');
    const tr = [['', 'בלי מוזיקה']].concat((S.music || []).map((t) => [t.id, t.name]));
    return `<div data-mroot><div class="row"><div style="flex:3 1 220px"><span class="lab">מוזיקת רקע</span><select class="in" name="m_track">${opt(tr, m.track)}</select></div>
      <div style="flex:0 0 auto"><button type="button" class="hear" data-a="hear-music" aria-label="לשמוע את המוזיקה">▶</button></div>
      ${lib ? '<div style="flex:0 0 auto"><button type="button" class="hear" data-a="music-lib">+ מוזיקה / ניהול</button></div>' : ''}</div>
      <div class="row"><div><span class="lab">עוצמה</span><select class="in" name="m_level">${opt(Object.entries(O.levels), m.level)}</select></div>
        <div><span class="lab">מוזיקה לפני הקול</span><select class="in" name="m_intro">${opt(O.intros.map((n) => [n, n ? n + ' שניות' : 'בלי']), m.intro)}</select></div>
        <div><span class="lab">מוזיקה אחרי הקול</span><select class="in" name="m_tail">${opt(O.tails.map((n) => [n, n + ' שניות']), m.tail)}</select></div>
        <div><span class="lab">נקודת התחלה</span><select class="in" name="m_start">${opt([['random', 'אקראית'], ['begin', 'מההתחלה']], m.start)}</select></div></div>
      <label class="hint" style="display:block;margin-top:8px"><input type="checkbox" name="m_duck" ${m.duck ? 'checked' : ''}> המוזיקה נחלשת מעצמה כשהקריין מדבר, וחוזרת בין המשפטים</label></div>`;
  }
  function readMusic(root) {
    const g = (n) => root.querySelector(`[name="m_${n}"]`);
    return { track: g('track').value, level: g('level').value, intro: Number(g('intro').value), tail: Number(g('tail').value), start: g('start').value, duck: g('duck').checked };
  }
  function musicPanel() {
    return `<div class="panel" data-mpanel>${musicFields(musicNow(), true)}<p class="hint">המוזיקה נערבבת אחרי עיבוד הקול, והעוצמה הסופית נבדקת שוב (${esc(((S.styles || {})[ui.style] || {}).label || '')}). הקול הנקי נשמר בתיקייה לצד הקובץ עם המוזיקה.</p></div>`;
  }
  function musicLibDialog() {
    const rows = (S.music || []).map((t) => `<div class="sayrow" data-mid="${t.id}" style="display:flex;gap:8px;align-items:center;margin:6px 0"><button type="button" class="hear" data-a="hear-track" data-id="${t.id}" aria-label="ניגון">▶</button>
      <span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(t.name)}">${esc(t.name)}</span><small>${secs(t.dur)} ש'</small>
      <button type="button" class="link" data-a="music-rename" data-id="${t.id}">שם</button><button type="button" class="link" data-a="music-del" data-id="${t.id}">מחיקה</button></div>`).join('');
    $('dlg').innerHTML = `<form method="dialog"><h2>מוזיקה</h2>${rows || '<p class="hint">עוד אין קטעי מוזיקה. מעלים קובץ MP3, WAV או M4A.</p>'}
      <p class="err" data-dlg-err hidden></p><div class="acts"><label class="btn go" style="cursor:pointer">+ מוזיקה<input type="file" data-f="music-file" accept="audio/*,.mp3,.wav,.m4a" hidden></label><button class="btn line" value="cancel">סגירה</button></div>
      <p class="hint">רק מוזיקה שיש לך רשות להשתמש בה בפרסומת. הקבצים נשמרים בשרת בלבד.</p></form>`;
    if (!$('dlg').open) $('dlg').showModal();
  }
  function musicClipDialog(c) {
    $('dlg').innerHTML = `<form method="dialog" data-musicform="${c.id}"><h2>הוספת מוזיקה</h2><p class="hint">נוצרת גרסה חדשה באותה תיקייה, מהקול הנקי של "${esc(c.name)}". הקריין לא מקריא שוב ולא נספרים תווים.</p>
      ${musicFields(Object.assign({}, musicNow(), musicNow().track ? {} : { track: ((S.music || [])[0] || {}).id || '' }))}<p class="err" data-dlg-err hidden></p>
      <div class="acts"><button class="btn go" value="save">להכין גרסה עם מוזיקה</button><button class="btn line" value="cancel" formnovalidate>ביטול</button></div></form>`;
    $('dlg').showModal();
  }
  async function uploadMusic(file) {
    if (!file) return;
    const err = $('dlg').querySelector('[data-dlg-err]');
    try { await api(`/api/music/upload?name=${encodeURIComponent(file.name)}`, file, true); toast('המוזיקה נוספה'); await refresh(true); musicLibDialog(); }
    catch (e) { if (err) { err.hidden = false; err.textContent = e.message; } else toast(e.message); }
  }
  function playTrack(id) {
    if (A.src.endsWith('/media/music/' + id) && !A.paused) return A.pause();
    playing = ''; A.src = '/media/music/' + id; A.play().catch(() => toast('הקובץ לא נטען')); if (S) renderShelf();
  }

  // the pronunciation tools under any text: fix one word (type / record / ask Gemini), or let Gemini look over the whole text
  const SAY_MODES = [['ask', 'לשאול אותי'], ['auto', 'לתקן לבד'], ['off', 'בלי בדיקה']];
  function sayTools(key) {
    return `<div class="acts" style="margin:6px 0"><button class="btn line" data-a="fix-say" data-t="${key}" title="מסמנים מילה בטקסט, ואז מקליטים או כותבים איך אומרים אותה. בלי ניקוד">תקן הגייה</button>
      <button class="btn line" data-a="say-check" data-t="${key}" ${T.busy ? 'disabled' : ''} title="Gemini מחפש שמות, מותגים ומילים לועזיות שהקריין עלול לקרוא לא נכון">${T.busy === 'check' ? '<span class="spin"></span>' : ''}בדיקת הגייה</button></div>
      <div class="saymode"><span class="lab">בדיקת הגייה של Gemini לפני ההקראה</span><div class="seg">${SAY_MODES.map(([k, l]) => `<button data-a="set" data-k="sayMode" data-v="${k}" aria-pressed="${ui.sayMode === k}">${l}</button>`).join('')}</div></div>`;
  }
  const taOf = (key) => document.querySelector(key === 'seg' ? `[data-f="seg"][data-i="${T.lastSeg || 0}"]` : `[data-f="${key}"]`);
  const textOf = (key) => (key === 'seg' ? ui.segs.map((t) => t.trim()).filter(Boolean).join('\n\n') : (taOf(key) || {}).value || '');

  // ---------------------------------------------------------------- segments: one box per segment, a clip per box
  const splitSegs = (t) => String(t || '').replace(/\r\n?/g, '\n').split(/\n(?:[ \t\u00a0\u200e\u200f]*\n)+/)
    .map((p) => p.split('\n').map((l) => l.replace(/[ \t\u00a0]+/g, ' ').trim()).filter(Boolean).join('\n')).filter(Boolean);
  function segsPanel() {
    if (!Array.isArray(ui.segs) || !ui.segs.length) ui.segs = [''];
    const n = ui.segs.length, full = ui.segs.filter((t) => t.trim()).length;
    return `<div class="panel"><h2>קריינות לפי מקבצים</h2>
      <p class="hint">כל מקבץ הופך לקטע נפרד, באותו קריין, סגנון ומוזיקה. אפשר להדביק טקסט ארוך לתוך מקבץ: שורת רווח בין פסקאות מחלקת אותו לבד.</p>
      <span class="lab">שם לעבודה. ריק: המילים הראשונות</span><input class="in" data-f="segName" value="${esc(ui.segName)}" maxlength="40" placeholder="למשל: מבצעי סוף שבוע">
      ${ui.segs.map((t, i) => `<div class="segbox"><div class="seghead"><b>מקבץ ${i + 1}</b><span class="hint" style="margin:0"><span data-segcount="${i}">${t.length}</span> תווים</span>
        <span class="sp"><button type="button" class="mini" data-a="seg-up" data-i="${i}" ${i ? '' : 'disabled'} aria-label="להעלות את מקבץ ${i + 1}">↑</button><button type="button" class="mini" data-a="seg-down" data-i="${i}" ${i < n - 1 ? '' : 'disabled'} aria-label="להוריד את מקבץ ${i + 1}">↓</button><button type="button" class="mini" data-a="seg-del" data-i="${i}" aria-label="למחוק את מקבץ ${i + 1}">✕</button></span></div>
        <textarea class="in" rows="3" data-f="seg" data-i="${i}" maxlength="${S.textMax}" dir="auto" placeholder="${i ? 'הטקסט של המקבץ הזה' : 'כותבים או מדביקים כאן את המקבץ הראשון'}">${esc(t)}</textarea></div>`).join('')}
      <button type="button" class="btn line addseg" data-a="seg-add" ${n >= (S.segMax || 20) ? 'disabled' : ''}>+ מקבץ</button>
      <details class="table" ${T.pasteOpen ? 'open' : ''} data-segpaste><summary>טקסט ארוך אחד, לחלק לפי שורות רווח</summary>
        <textarea class="in gap" rows="5" data-f="segPaste" dir="auto" placeholder="מדביקים כאן את כל הטקסט. כל פסקה שמופרדת בשורה ריקה תהפוך למקבץ.">${esc(T.paste || '')}</textarea>
        <div class="acts" style="margin-top:8px"><button type="button" class="btn line" data-a="seg-split">לחלק למקבצים</button></div></details>
      ${sayTools('seg')}
      ${T.err.segs ? `<p class="err">${esc(T.err.segs)}</p>` : ''}
      <div class="acts"><button class="btn go" data-a="speak-segs" ${T.busy || !full ? 'disabled' : ''}>${T.busy === 'segs' ? '<span class="spin"></span>' : ''}להפיק ${full > 1 ? full + ' מקבצים' : 'מקבץ'}</button></div></div><div id="segres"></div>`;
  }
  function segGroups() {
    const g = {};
    (S.clips || []).forEach((c) => { if (!c.group) return; g[c.group] = g[c.group] || { id: c.group, name: c.groupName, segs: {} }; if (!g[c.group].segs[c.seg]) g[c.group].segs[c.seg] = c; });
    return g;
  }
  function segRow(c) {
    const nm = `מקבץ ${c.seg}`, short = esc((c.text || '').replace(/\s+/g, ' ').slice(0, 70));
    if (c.status === 'working') return `<div class="clip work"><div class="play"><span class="spin"></span></div><div class="nm">${nm}</div><div class="meta">${esc(c.step || 'בהכנה')}</div></div>`;
    const open = T.open['s' + c.id], txt = T.redo[c.id] == null ? (c.text || '') : T.redo[c.id];
    if (c.status === 'error') return `<div class="clip bad"><div class="play" style="background:var(--soft);color:var(--ink)">!</div><div class="nm">${nm}</div><div class="meta err" style="margin:0;white-space:normal">${esc(c.error || 'נכשל')}</div>
      <div class="more"><textarea class="in" rows="3" data-redo="${c.id}" maxlength="1500" dir="auto">${esc(txt)}</textarea><div class="acts" style="margin:6px 0"><button class="btn line" data-a="seg-retry" data-id="${c.id}">לנסות שוב</button></div></div></div>`;
    const on = playing === c.id && !A.paused, ver = / v(\d+)$/.exec(c.name);
    return `<div class="clip"><button class="play ${on ? 'on' : ''}" data-a="play" data-id="${c.id}" aria-label="${on ? 'להשהות' : 'לנגן'} את ${nm}">${on ? ICON.pause : ICON.play}</button>
      <button class="nm" data-a="seg-open" data-id="${c.id}" aria-expanded="${!!open}">${nm}${ver ? ` (גרסה ${ver[1]})` : ''}</button><span class="len">${secs(c.dur)}</span><div class="meta">${short}</div>
      ${(c.warn || []).map((w) => `<div class="warn">${esc(w)}</div>`).join('')}${playing === c.id ? `<div class="bar"><span data-bar="${c.id}"></span></div>` : ''}
      <div class="more"><div class="dl"><a href="/media/${c.id}/mp3?dl=1">MP3</a><a href="/media/${c.id}/wav?dl=1">WAV</a><button data-a="seg-open" data-id="${c.id}">${open ? 'לסגור' : 'לתקן ולהקריא שוב'}</button></div>
      ${open ? `<textarea class="in gap" rows="3" data-redo="${c.id}" maxlength="1500" dir="auto">${esc(txt)}</textarea>${c.spoken && c.spoken !== c.text ? `<p class="hint" dir="auto">נשלח לקריין: ${esc(c.spoken)}</p>` : ''}
        <div class="acts" style="margin:6px 0"><button class="btn line" data-a="clip-redo" data-id="${c.id}">להקריא מחדש רק את המקבץ הזה</button></div>` : ''}</div></div>`;
  }
  function renderSegRes() {
    const el = $('segres'); if (!el) return;
    const gs = segGroups(), g = gs[ui.segGroup] || Object.values(gs)[0];
    if (!g) { el.innerHTML = ''; return; }
    const rows = Object.keys(g.segs).map(Number).sort((a, b) => a - b).map((k) => g.segs[k]);
    const ready = (S.clips || []).some((c) => c.group === g.id && c.status === 'ready');
    el.innerHTML = `<div class="panel"><h2>${esc(g.name || 'מקבצים')}</h2><p class="hint" style="margin:0 0 10px">${rows.filter((c) => c.status === 'ready').length} מתוך ${rows.length} מקבצים מוכנים. כל מקבץ מתנגן, יורד ומתוקן בנפרד.</p>
      ${rows.map(segRow).join('')}${ready ? `<div class="clip-all dl"><a href="/media/group/${g.id}/zip">להוריד הכול (ZIP)</a><a href="/media/group/${g.id}/mp3">קובץ אחד ברצף, MP3</a><a href="/media/group/${g.id}/wav">ברצף, WAV</a></div>` : ''}</div>`;
  }

  function textPanel() {
    return `<div class="panel"><h2>טקסט לקריינות</h2>
      <textarea class="in" rows="6" data-f="text" maxlength="${S.textMax}" placeholder="כותבים כאן את מה שהקריין יקריא">${esc(ui.text)}</textarea>
      ${sayTools('text')}
      <span class="lab">כך זה יישלח לקריין</span><p class="spoken" dir="auto" data-spoken>${esc(T.spoken || '')}</p>
      <p class="hint"><span data-count>${ui.text.length}</span> מתוך ${S.textMax} תווים. לפני ההקראה Gemini עובר על המלל: עברית, מספרים ומחירים במילים. ההערות שלו מופיעות על הקטע.</p>
      ${T.err.text ? `<p class="err">${esc(T.err.text)}</p>` : ''}
      <div class="acts"><button class="btn go" data-a="speak" ${T.busy ? 'disabled' : ''}>${T.busy === 'speak' ? '<span class="spin"></span>' : ''}להפיק קריינות</button></div></div>`;
  }

  function takePanel() {
    const r = T.rec;
    return `<div class="panel"><h2>הקלטה שהופכת לקריינות</h2>
      <div class="seg"><button data-a="set" data-k="takeMode" data-v="pro" aria-pressed="${ui.takeMode === 'pro'}">בקול של הקריין</button><button data-a="set" data-k="takeMode" data-v="own" aria-pressed="${ui.takeMode === 'own'}">בקול שלי, מלוטש</button></div>
      <p class="hint">${ui.takeMode === 'pro' ? 'הקצב, העצירות וההדגשות שלך, בקול של הקריין שנבחר למטה. דקה של הקלטה נספרת כאלף תווים.' : 'ההקלטה שלך עוברת ניקוי ומאסטרינג. לא נספר במכסה.'}</p>
      <div class="recrow">${r && r.on ? `<button class="rec on" data-a="rec-stop" aria-label="לעצור ולשלוח">${ICON.stop}</button><div><div class="t" data-rec-t>0:00</div><div class="hint">מקליט. לחיצה עוצרת ושולחת.</div></div>`
    : `<button class="rec" data-a="rec" ${T.busy ? 'disabled' : ''} aria-label="להתחיל להקליט">${ICON.mic}</button><div><b>${T.busy === 'take' ? 'שולח את ההקלטה…' : 'להקליט עכשיו'}</b><div class="hint">או <label class="link" style="cursor:pointer">להעלות קובץ קול<input type="file" data-f="take-file" accept="audio/*,.mp3,.wav,.m4a,.aac,.ogg,.opus,.flac,.amr,.3gp,.webm,.mp4,.mov" hidden></label>, עד 5 דקות</div></div>`}</div>
      ${T.err.take ? `<p class="err">${esc(T.err.take)}</p>` : ''}</div>`;
  }

  function renderDesk() {
    const tabs = [['flyer', 'עלון מבצעים', 'PDF שהופך לקטעים'], ['text', 'טקסט', 'כותבים, הקריין מקריא'], ['segs', 'מקבצים', 'קטע נפרד לכל מקבץ'], ['take', 'הקלטה', 'הקול שלך, מקצועי']];
    const act = document.activeElement, key = act && act.dataset ? act.dataset.f : '', pos = act && act.selectionStart, actI = act && act.dataset ? act.dataset.i : '';
    const deals = $('desk').querySelector('.deals'), scroll = deals ? deals.scrollTop : 0;
    $('desk').innerHTML = `${adsRow()}
      <div class="ways" role="tablist">${tabs.map(([k, l, h]) => `<button role="tab" data-a="tab" data-v="${k}" aria-selected="${ui.tab === k}">${l}<small>${h}</small></button>`).join('')}</div>
      ${!S.ready.narrator ? '<div class="panel"><p class="err" style="margin:0">חסר מפתח ElevenLabs בשרת, אז אי אפשר להפיק קול.</p></div>' : ''}
      ${ui.tab === 'flyer' ? flyerPanel() : ui.tab === 'text' ? textPanel() : ui.tab === 'segs' ? segsPanel() : takePanel()}
      ${soundPanel()}${musicPanel()}`;
    if (key && ['text', 'draftText', 'openerCustom', 'closerText', 'seg', 'segName', 'segPaste'].includes(key)) { const el = $('desk').querySelector(key === 'seg' ? `[data-f="seg"][data-i="${actI}"]` : `[data-f="${key}"]`); if (el) { el.focus(); try { el.setSelectionRange(pos, pos); } catch { /* not a text field */ } } }
    const d2 = $('desk').querySelector('.deals'); if (d2) d2.scrollTop = scroll;
    renderSegRes();
  }

  // ---------------------------------------------------------------- shelf
  const secs = (n) => (n == null ? '' : (Math.round(n * 10) / 10).toFixed(1));
  function dayLabel(d) {
    const today = new Date(), iso = (x) => `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, '0')}-${String(x.getDate()).padStart(2, '0')}`;
    const y = new Date(today); y.setDate(y.getDate() - 1);
    return d === iso(today) ? 'היום' : d === iso(y) ? 'אתמול' : d.split('-').reverse().join('.');
  }
  function clipBox(c) {
    if (c.status === 'working') return `<div class="clip work"><div class="play"><span class="spin"></span></div><div class="nm">${esc(c.name)}</div><div class="meta">${esc(c.step || 'בהכנה')}</div></div>`;
    if (c.status === 'error') return `<div class="clip bad"><button class="play" data-a="clip-del" data-id="${c.id}" aria-label="להסיר מהרשימה">✕</button><div class="nm">${esc(c.name)}</div><div class="meta err" style="margin:0;white-space:normal">${esc(c.error || 'נכשל')}</div></div>`;
    const open = T.open[c.id], on = playing === c.id && !A.paused;
    const meta = [c.voiceLabel, (S.styles[c.style] || {}).label, c.deals ? `${c.deals} מבצעים` : '', c.music ? 'מוזיקה: ' + c.music : '', (c.created || '').slice(11, 16)].filter(Boolean).join(', ');
    return `<div class="clip"><button class="play ${on ? 'on' : ''}" data-a="play" data-id="${c.id}" aria-label="${on ? 'להשהות' : 'לנגן'} את ${esc(c.name)}">${on ? ICON.pause : ICON.play}</button>
      <button class="nm" data-a="clip-open" data-id="${c.id}" aria-expanded="${!!open}" title="${esc(c.name)}">${esc(c.name)}</button>
      <span class="len" title="${c.seconds ? `יעד ${c.seconds} שניות` : 'אורך בשניות'}">${secs(c.dur)}</span><div class="meta">${esc(meta)}</div>
      ${c.note ? `<div class="warn">${esc(c.note)}</div>` : ''}${(c.warn || []).map((w) => `<div class="warn">${esc(w)}</div>`).join('')}
      ${playing === c.id ? `<div class="bar"><span data-bar="${c.id}"></span></div>` : ''}
      ${open ? `<div class="more">${c.kind !== 'take' && c.text ? `<span class="lab">תיקון אחרי הקראה: מתקנים את הטקסט, ואז מקריאים מחדש (גרסה חדשה באותה תיקייה)</span><textarea class="in" rows="4" data-redo="${c.id}" maxlength="1500" dir="auto">${esc(T.redo[c.id] == null ? c.text : T.redo[c.id])}</textarea>
        ${c.spoken && c.spoken !== c.text ? `<p class="hint" dir="auto">נשלח לקריין: ${esc(c.spoken)}</p>` : ''}<div class="acts" style="margin:6px 0"><button class="btn line" data-a="clip-redo" data-id="${c.id}">להקריא מחדש עם התיקון</button></div>` : `<p dir="auto">${esc(c.text || '')}</p>`}
        ${(c.notes || []).length ? `<p class="hint">הערות הבדיקה של Gemini:</p>${notesHtml(c.notes)}` : ''}
        <div class="dl"><a href="/media/${c.id}/mp3?dl=1">MP3</a><a href="/media/${c.id}/wav?dl=1">WAV</a><a href="/media/${c.id}/zip">כל התיקייה (ZIP)</a>${c.group ? `<a href="/media/group/${c.group}/zip">כל המקבצים (ZIP)</a><a href="/media/group/${c.group}/mp3">המקבצים ברצף, MP3</a>` : ''}
        ${c.dry ? `<a href="/media/${c.id}/dmp3?dl=1">קול בלבד MP3</a><a href="/media/${c.id}/dwav?dl=1">קול בלבד WAV</a>` : ''}<button data-a="clip-music" data-id="${c.id}">הוסף מוזיקה</button>
        ${c.text && c.kind !== 'take' ? `<button data-a="clip-reuse" data-id="${c.id}">להשתמש במלל שוב</button>` : ''}<button data-a="clip-del" data-id="${c.id}">להסיר מהרשימה</button></div>
        ${(c.checks || []).length ? `<ul class="checks">${c.checks.map((k) => `<li class="${k[0] === '✗' ? 'no' : ''}">${esc(k)}</li>`).join('')}</ul>` : ''}
        <p class="hint">${esc(S.reminder || '')}${c.profileName ? ` מפרסם: ${esc(c.profileName)}.` : ''}</p></div>` : ''}</div>`;
  }
  function renderShelf() {
    const clips = S.clips || [];
    const foot = S.publicUrl ? `<p class="hint foot">הכתובת של האולפן כרגע: <span dir="ltr">${esc(S.publicUrl)}</span>. נכנסים אליה עם הקישור האישי.</p>` : '';
    renderSegRes();
    if (!clips.length) { $('shelf').innerHTML = `<h2>מה שהופק</h2><p class="empty">עוד אין קטעים. הקטע הראשון שתפיק יופיע כאן, עם הורדה של MP3, WAV ותיקייה מלאה.</p>${foot}`; return; }
    let html = '<h2>מה שהופק</h2>', day = '';
    clips.forEach((c) => { if (c.date !== day) { day = c.date; html += `<div class="day">${dayLabel(day)}</div>`; } html += clipBox(c); });
    $('shelf').innerHTML = html + foot;
  }
  A.addEventListener('timeupdate', () => { const b = document.querySelector(`[data-bar="${playing}"]`); if (b && A.duration) b.style.width = (A.currentTime / A.duration * 100) + '%'; });
  ['play', 'pause', 'ended'].forEach((ev) => A.addEventListener(ev, () => { if (S && playing) renderShelf(); }));


  // ---------------------------------------------------------------- pronunciation rows: written -> how it is said, each with a ▶ test
  // every row can be typed, recorded (the microphone: say the word, Gemini writes a spelling the narrator reads the same way)
  // or asked from Gemini (the usual Israeli pronunciation of a name or a brand). Nobody has to type niqqud.
  const optsHtml = (say, ops, heard) => `${say ? `<span class="hint" style="margin:0">${heard ? 'שמעתי' : 'נהגה'}: <b dir="ltr">${esc(say)}</b></span>` : ''}${(ops || []).map((o) => `<button type="button" class="chip" data-a="say-opt" data-v="${esc(o.spoken)}" title="${esc(o.kind)}. לחיצה בוחרת ומשמיעה">${esc(o.spoken)}<span class="n">${esc(o.kind)}</span></button>`).join('')}`;
  // after a recording: up to 4 spellings already read by the narrator, ranked by how close they sound to the recording
  const rankedHtml = (say, ops) => `${say ? `<span class="hint" style="margin:0">שמעתי: <b dir="ltr">${esc(say)}</b>. מהקרוב להקלטה אל הרחוק:</span>` : ''}${(ops || []).map((o, i) => `<span class="cand${i ? '' : ' best'}" data-url="${esc(o.url || '')}" data-v="${esc(o.spoken)}"><b>${i + 1}</b><span class="sp">${esc(o.spoken)}</span>${o.heardAs ? `<i dir="ltr" title="מה Gemini שומע בהקראה הזו">${esc(o.heardAs)}</i>` : ''}<button type="button" class="hear" data-a="say-cand" aria-label="לשמוע">▶</button><button type="button" class="hear" data-a="say-keep">שמור</button></span>`).join('')}`;
  function sayRow(r, o) {
    o = o || {};
    const [w, c] = Array.isArray(r) ? r : String(r || '').split('=');
    return `<div class="sayrow">${o.check ? '<input type="checkbox" data-ck checked aria-label="לשמור את התיקון הזה">' : ''}
      <input class="in" data-sw value="${esc(w || '')}" ${o.check ? 'readonly' : ''} placeholder="איך זה כתוב (יטבתה)" aria-label="המילה כפי שהיא כתובה"><input class="in" data-sc value="${esc(c || '')}" placeholder="איך להגיד" aria-label="איך הקריין אומר אותה">
      <button type="button" class="hear" data-a="say-rec" title="להקליט איך אומרים את המילה" aria-label="להקליט איך אומרים את המילה">${ICON.mic}</button><button type="button" class="hear" data-a="say-ai" title="הצעה של Gemini לפי ההגייה המקובלת">Gemini</button><button type="button" class="hear" data-a="say-hear" aria-label="לשמוע">▶</button>${o.check || o.single ? '' : '<button type="button" class="link" data-a="say-del" aria-label="למחוק שורה">✕</button>'}
      <div class="sayopts" data-sayopts>${o.options ? optsHtml(o.say, o.options) : ''}</div></div>`;
  }
  const sayEditor = (rows) => `<div class="saylist" data-saylist>${(rows || []).map((r) => sayRow(r)).join('')}</div><button type="button" class="link" data-a="say-add">+ מילה</button>`;
  const sayRead = (root) => [...root.querySelectorAll('.sayrow')].filter((r) => r.querySelector('[data-sw]') && !(r.querySelector('[data-ck]') && !r.querySelector('[data-ck]').checked))
    .map((r) => `${r.querySelector('[data-sw]').value.trim()}=${r.querySelector('[data-sc]').value.trim()}`).filter((x) => /^[^=]+=.+$/.test(x));
  const sayPairs = (root) => sayRead(root).map((x) => ({ word: x.split('=')[0], spoken: x.slice(x.indexOf('=') + 1) }));
  const sayHome = () => (ui.ad && ad() ? 'אצל ' + ad().name : 'בהגייה הכללית');
  const wordBody = (spoken) => ({ voice: voiceId(), style: ui.style, energy: ui.energy, text: spoken, literal: true });
  function sayDialog() {
    $('dlg').innerHTML = `<form method="dialog" data-sayform><h2>הגייה כללית</h2>
      <p class="hint">מילים שנאמרות לא נכון אצל כל המפרסמים. מפרסם יכול להגדיר הגייה משלו, והיא קודמת. לא צריך ניקוד: המיקרופון מקליט איך אומרים את המילה, Gemini מציע את ההגייה המקובלת, ו-▶ משמיע את התוצאה (עולה כמה תווים).</p>
      ${sayEditor(S.say)}<p class="err" data-dlg-err hidden></p>
      <div class="acts"><button class="btn go" value="save">לשמור</button><button class="btn line" value="cancel" formnovalidate>ביטול</button></div></form>`;
    $('dlg').showModal();
  }
  function setOptions(row, r, heard) {
    row.querySelector('[data-sc]').value = r.options[0].spoken;
    row.querySelector('[data-sayopts]').innerHTML = r.options[0].url ? rankedHtml(r.heard, r.options) : optsHtml(r.heard, r.options, heard);
    const ck = row.querySelector('[data-ck]'); if (ck) ck.checked = true;
    if (r.options[0].url) { A.pause(); playing = ''; A.src = r.options[0].url; A.play().catch(() => {}); return; }
    hear(row.querySelector('[data-a="say-hear"]'), wordBody(r.options[0].spoken));
  }
  // the microphone on a row: a few seconds of the person saying the word. Click again to stop (it stops by itself after 6 seconds)
  async function recWord(btn) {
    if (T.wrec) { if (T.wrec.btn === btn) T.wrec.mr.stop(); return; }
    const row = btn.closest('.sayrow'), word = row.querySelector('[data-sw]').value.trim();
    if (!word) return toast('כותבים קודם את המילה, ואז מקליטים איך אומרים אותה');
    if (!navigator.mediaDevices || !window.MediaRecorder) return toast('הדפדפן הזה לא מאפשר הקלטה כאן. אפשר לבקש הצעה מ-Gemini');
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } }); }
    catch (e) { return toast(e && e.name === 'NotAllowedError' ? 'אין הרשאה למיקרופון. מאשרים אותה בדפדפן' : 'המיקרופון לא נפתח'); }
    const mime = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/webm'].find((m) => MediaRecorder.isTypeSupported(m)) || '';
    const mr = new MediaRecorder(stream, mime ? { mimeType: mime } : {}), chunks = [], t0 = Date.now(), old = btn.innerHTML;
    const timer = setTimeout(() => { if (mr.state === 'recording') mr.stop(); }, 6000);
    btn.innerHTML = ICON.stop; btn.classList.add('recon'); btn.setAttribute('aria-label', 'לעצור את ההקלטה');
    mr.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    mr.onstop = async () => {
      clearTimeout(timer); stream.getTracks().forEach((x) => x.stop()); T.wrec = null; btn.classList.remove('recon'); btn.setAttribute('aria-label', 'להקליט איך אומרים את המילה');
      if (Date.now() - t0 < 600 || !btn.isConnected) { btn.innerHTML = old; if (btn.isConnected) toast('ההקלטה קצרה מדי. לוחצים, אומרים את המילה, ולוחצים שוב'); return; }
      btn.innerHTML = '<span class="spin"></span>'; btn.disabled = true;
      try {
        const type = mr.mimeType || mime || 'audio/webm';
        const r = await api(`/api/say/listen?word=${encodeURIComponent(word)}&voice=${encodeURIComponent(voiceId() || '')}&style=${ui.style}&energy=${ui.energy}&name=rec.${type.includes('mp4') ? 'm4a' : 'webm'}`, new Blob(chunks, { type }), true);
        if (row.isConnected) setOptions(row, r, true);
      } catch (e) { toast(e.message); }
      btn.disabled = false; btn.innerHTML = old;
    };
    mr.start(); T.wrec = { mr, btn };
    toast('מקליט. אומרים את המילה ולוחצים שוב לעצירה');
  }
  async function askWord(btn) {
    const row = btn.closest('.sayrow'), word = row.querySelector('[data-sw]').value.trim();
    if (!word) return toast('כותבים קודם את המילה');
    if (btn.disabled) return;
    const old = btn.innerHTML; btn.disabled = true; btn.innerHTML = '<span class="spin"></span>';
    try { const r = await api('/api/say/suggest', { word }); if (!r.options.length) toast('ל-Gemini אין כתיב אחר להציע. אפשר להקליט איך אומרים'); else if (row.isConnected) setOptions(row, r, false); }
    catch (e) { toast(e.message); }
    btn.disabled = false; btn.innerHTML = old;
  }
  // one word: selected in the text (or typed in the box), then recorded / asked / typed. Saved for the advertiser, or for everyone with no advertiser
  function fixPronunciation(ta) {
    const w = ta ? ta.value.slice(ta.selectionStart, ta.selectionEnd).trim().slice(0, 60) : '';
    T.fixTa = ta || null;
    $('dlg').innerHTML = `<form method="dialog" data-fixform><h2>תיקון הגייה</h2>
      <p class="hint">לא צריך ניקוד. ${w ? '' : 'כותבים את המילה (או מסמנים אותה בטקסט לפני שלוחצים "תקן הגייה"), ואז: '}המיקרופון מקליט איך אומרים אותה, "Gemini" מציע את ההגייה המקובלת, ואפשר גם לכתוב לבד כתיב שנשמע נכון. ▶ משמיע את המילה בקול של הקריין.</p>
      <div class="saylist">${sayRow([w, ''], { single: true })}</div>
      <p class="hint">נשמר ${esc(sayHome())}. מכאן והלאה המילה תיאמר כך בכל קטע.</p><p class="err" data-dlg-err hidden></p>
      <div class="acts"><button class="btn go" value="save">לשמור</button><button class="btn line" value="cancel" formnovalidate>ביטול</button></div></form>`;
    $('dlg').showModal();
  }
  // Gemini's list for a whole text. Checked rows are saved, unchecked ones are not proposed again
  function checkDialog(props, producing) {
    $('dlg').innerHTML = `<form method="dialog" data-checkform><h2>בדיקת הגייה</h2>
      <p class="hint">Gemini מצא מילים שהקריין עלול לקרוא לא נכון, והציע איך לכתוב אותן כדי שייאמרו נכון. ▶ משמיע את ההצעה, והמיקרופון מאפשר להקליט במקומה. מה שמסומן נשמר ${esc(sayHome())}; מה שלא מסומן לא יוצע שוב.</p>
      <div class="saylist">${props.map((p) => sayRow([p.word, p.spoken], { check: true, say: p.say, options: p.options })).join('')}</div><p class="err" data-dlg-err hidden></p>
      <div class="acts"><button class="btn go" value="save">${producing ? 'לשמור ולהפיק' : 'לשמור'}</button>${producing ? '<button class="btn line" value="skip" formnovalidate>להפיק בלי תיקונים</button>' : ''}<button class="btn line" value="cancel" formnovalidate>ביטול</button></div></form>`;
    $('dlg').showModal();
  }
  // before the narrator is paid: the check, by the chosen mode. -> false when the person backed out
  async function sayGate(text) {
    if (ui.sayMode === 'off' || !S.ready.writer || !text.trim()) return true;
    let props;
    try { props = (await api('/api/say/check', { text, profile: ui.ad })).proposals || []; } catch { return true; }
    if (ui.sayMode === 'auto') {
      props = props.filter((p) => p.sure);
      if (props.length) { try { await api('/api/say/add', { rows: props.map((p) => ({ word: p.word, spoken: p.spoken })), profile: ui.ad }); toast('הגייה תוקנה לבד: ' + props.map((p) => p.word).join(', ')); } catch { /* the read goes on */ } }
      return true;
    }
    if (!props.length) return true;
    return new Promise((res) => { checkDialog(props, true); T.checkDone = res; });
  }
  async function sayCheckNow(key) {
    const text = textOf(key);
    if (!text.trim()) return toast('כותבים קודם טקסט');
    if (T.busy) return;
    T.busy = 'check'; renderDesk();
    let r = null, msg = '';
    try { r = await api('/api/say/check', { text, profile: ui.ad }); } catch (e) { msg = e.message; }
    T.busy = ''; renderDesk();
    if (!r) return toast(msg);
    if (!r.proposals.length) return toast('Gemini לא מצא מילים שצריך לתקן');
    T.fixTa = taOf(key); checkDialog(r.proposals, false);
  }
  $('dlg').addEventListener('close', () => {
    if (T.wrec) T.wrec.mr.stop();
    if (T.checkDone) { const f = T.checkDone; T.checkDone = null; f(false); }
  });
  // one deal of the flyer: what the narrator says for it, heard and corrected on its own
  async function dealDialog(i) {
    const f = flyer(), d = f && f.deals[i]; if (!d) return;
    let r;
    try { await flushDeals(); r = await api('/api/deal/line', { flyer: f.id, deal: d.id }); } catch (e) { return toast(e.message); }
    T.deal = { flyer: f.id, deal: d.id, auto: r.auto };
    const k = r.clips.length;
    $('dlg').innerHTML = `<form method="dialog" data-dealform><h2>תיקון מבצע</h2>
      <p class="hint">${esc(d.name)}. זה מה שהקריין אומר על המבצע הזה, כאן ובכל קטע שייכתב מהעלון. ▶ מקריא רק את השורה הזאת.</p>
      <span class="lab">מה הקריין אומר</span><div class="with-play"><textarea class="in" rows="2" name="line" maxlength="300" dir="auto">${esc(r.line)}</textarea><button type="button" class="hear" data-a="deal-hear-line">▶ לשמוע</button></div>
      ${r.own ? '<p class="hint"><button type="button" class="link" data-a="deal-auto">לחזור לנוסח האוטומטי</button></p>' : ''}
      <span class="lab">מילה שנאמרת לא נכון? כותבים אותה כאן, ואז מקליטים איך אומרים או מבקשים הצעה מ-Gemini</span>
      <div class="saylist">${sayRow(['', ''], { single: true })}</div><p class="hint"><button type="button" class="link" data-a="deal-word">לקחת את המילה שסימנתי בשורה למעלה</button>. ההגייה נשמרת ${esc(sayHome())}.</p>
      ${k ? `<label class="hint" style="display:block;margin-top:10px"><input type="checkbox" name="redo"> להקריא מחדש גם את ${k === 1 ? 'הקטע' : k + ' הקטעים'} שכבר הופקו עם המבצע הזה (${esc(r.clips.map((c) => c.name).join(', '))}). רק הם מוקראים שוב, כגרסה חדשה באותה תיקייה, וזה נספר במכסה.</label>` : ''}
      <p class="err" data-dlg-err hidden></p><div class="acts"><button class="btn go" value="save">לשמור</button><button class="btn line" value="cancel" formnovalidate>ביטול</button></div></form>`;
    $('dlg').showModal();
  }
  async function spokenOf(text) {
    T.spoken = '';
    if (!document.querySelector('[data-spoken]')) return;
    if (!text || !text.trim()) { const el = document.querySelector('[data-spoken]'); if (el) el.textContent = ''; return; }
    try { const r = await api('/api/spoken', { text, profile: ui.ad }); T.spoken = r.spoken; } catch { return; }
    const el = document.querySelector('[data-spoken]'); if (el) el.textContent = T.spoken;
  }

  // ---------------------------------------------------------------- advertiser form (audio and script settings only)
  function adForm(p) {
    p = p || { name: '', store: '', voice: voiceId(), style: 'radio', energy: ui.energy, openers: [], closer: 'short', closerText: '', seconds: 20, count: 0, categories: [], say: [], folder: '' };
    const opt = (list, cur) => list.map(([k, l]) => `<option value="${esc(k)}" ${String(cur) === String(k) ? 'selected' : ''}>${esc(l)}</option>`).join('');
    $('dlg').innerHTML = `<form method="dialog" data-adform="${p.id || ''}"><h2>${p.id ? 'עריכת מפרסם' : 'מפרסם חדש'}</h2>
      <span class="lab">שם המפרסם</span><input class="in" name="name" value="${esc(p.name)}" maxlength="40" required placeholder="למשל: סופר מזוז">
      <span class="lab">איך הקריין אומר את שם העסק</span><input class="in" name="store" value="${esc(p.store === p.name ? '' : p.store)}" maxlength="60" placeholder="רק אם שונה מהשם, למשל: מזוז, הסופר של יבנה">
      <div class="row"><div><span class="lab">קריין</span><select class="in" name="voice">${opt(S.voices.map((v) => [v.id, v.label]), p.voice)}</select></div>
        <div><span class="lab">סגנון צליל</span><select class="in" name="style">${opt(Object.entries(S.styles).map(([k, s]) => [k, s.label]), p.style)}</select></div>
        <div><span class="lab">אנרגיה</span><select class="in" name="energy">${opt(Object.entries(S.energy), p.energy)}</select></div></div>
      <span class="lab">פתיחים, אחד בכל שורה. הראשון הוא ברירת המחדל</span><textarea class="in" name="openers" rows="3" placeholder="מזוז, המבצעים של השבוע!">${esc((p.openers || []).join('\n'))}</textarea>
      <div class="acts" style="margin-top:8px"><button type="button" class="hear" data-a="hear-ad">▶ לשמוע את הפתיח הראשון בהגדרות האלה</button></div>
      <div class="row"><div><span class="lab">סיום</span><select class="in" name="closer">${opt(CLOSERS, p.closer)}</select></div>
        <div><span class="lab">אורך רגיל</span><select class="in" name="seconds">${opt(S.secondsOptions.map((n) => [n, n + ' שניות']), p.seconds)}</select></div>
        <div><span class="lab">מבצעים בקטע</span><select class="in" name="count">${opt([[0, 'כמה שנכנסים']].concat([1, 2, 3, 4, 5, 6, 8].map((n) => [n, String(n)])), p.count)}</select></div></div>
      <span class="lab">משפט סיום משלי, כשבוחרים "משפט משלי"</span><input class="in" name="closerText" value="${esc(p.closerText || '')}" maxlength="160">
      <span class="lab">סדר הקטגוריות המועדף, אחת בכל שורה</span><textarea class="in" name="categories" rows="2" placeholder="בשר ועוף&#10;דגים">${esc((p.categories || []).join('\n'))}</textarea>
      <span class="lab">הגייה: מילה שנאמרת לא נכון, ואיך להגיד אותה (אפשר עם ניקוד). ▶ משמיע</span>${sayEditor(p.say)}
      <span class="lab">מוזיקת רקע כברירת מחדל למפרסם הזה</span>${musicFields(p.music)}
      <span class="lab">שם התיקייה לקבצים. ריק: שם המפרסם</span><input class="in" name="folder" value="${esc(p.folder || '')}" maxlength="40">
      <p class="err" data-dlg-err hidden></p>
      <div class="acts"><button class="btn go" value="save">לשמור מפרסם</button><button class="btn line" value="cancel" formnovalidate>ביטול</button>${p.id ? '<button class="link" value="delete" formnovalidate style="margin-inline-start:auto">למחוק את המפרסם</button>' : ''}</div></form>`;
    $('dlg').showModal();
  }
  $('dlg').addEventListener('submit', async (e) => {
    const f = e.target, act = (e.submitter || {}).value, id = f.dataset.adform;
    if (act === 'cancel') return;
    e.preventDefault();
    if (!act && !f.hasAttribute('data-adform')) return;               // Enter inside a field is not a decision
    if (f.dataset.musicform) {
      const m = readMusic(f), err = f.querySelector('[data-dlg-err]');
      if (!m.track) { err.hidden = false; err.textContent = 'צריך לבחור קטע מוזיקה'; return; }
      try { await api('/api/clip/music', { id: f.dataset.musicform, music: m }); toast('גרסה עם מוזיקה בהכנה. היא תופיע ברשימה'); $('dlg').close(); T.open[f.dataset.musicform] = false; refresh(true); }
      catch (e2) { err.hidden = false; err.textContent = e2.message; }
      return;
    }
    const dErr = (m) => { const el = f.querySelector('[data-dlg-err]'); el.hidden = false; el.textContent = m; };
    if (f.hasAttribute('data-fixform')) {
      const rows = sayPairs(f);
      if (!rows.length) return dErr('צריך את המילה ואיך להגיד אותה. אפשר להקליט או לבקש הצעה מ-Gemini');
      try { await api('/api/say/add', { rows, profile: ui.ad }); toast('נשמר ' + sayHome()); $('dlg').close(); await refresh(false); if (T.fixTa) spokenOf(T.fixTa.value); }
      catch (e2) { dErr(e2.message); }
      return;
    }
    if (f.hasAttribute('data-checkform')) {
      const done = T.checkDone; T.checkDone = null;
      try {
        if (act === 'save') {
          const rows = sayPairs(f), no = [...f.querySelectorAll('.sayrow')].filter((r) => !r.querySelector('[data-ck]').checked).map((r) => r.querySelector('[data-sw]').value);
          if (rows.length) await api('/api/say/add', { rows, profile: ui.ad });
          if (no.length) await api('/api/say/reject', { words: no });
          if (rows.length) toast(`${rows.length} תיקוני הגייה נשמרו ${sayHome()}`);
        }
      } catch (e2) { T.checkDone = done; return dErr(e2.message); }
      $('dlg').close(); if (done) done(true); else { await refresh(false); if (T.fixTa) spokenOf(T.fixTa.value); }
      return;
    }
    if (f.hasAttribute('data-dealform')) {
      try {
        const rows = sayPairs(f);
        if (rows.length) await api('/api/say/add', { rows, profile: ui.ad });
        const r = await api('/api/deal/save', { flyer: T.deal.flyer, deal: T.deal.deal, line: f.querySelector('[name="line"]').value, redo: !!(f.querySelector('[name="redo"]') || {}).checked });
        toast(r.redone.length ? `נשמר. ${r.redone.length === 1 ? 'הקטע מוקרא' : r.redone.length + ' קטעים מוקראים'} מחדש` + (r.skipped.length ? `. ${r.skipped.length} קטעים שהמלל שלהם נערך ביד לא שונו` : '') : r.skipped.length ? 'נשמר. הקטע לא הוקרא מחדש כי המלל שלו נערך ביד; אפשר לתקן אותו ברשימה' : 'התיקון נשמר');
        T.draft = null; T.tableOpen = true; $('dlg').close(); refresh(true);
      } catch (e2) { dErr(e2.message); }
      return;
    }
    if (f.hasAttribute('data-sayform')) {
      try { await api('/api/say/save', { rows: sayRead(f) }); toast('ההגייה הכללית נשמרה'); $('dlg').close(); refresh(true); }
      catch (err) { const el = f.querySelector('[data-dlg-err]'); el.hidden = false; el.textContent = err.message; }
      return;
    }
    try {
      if (act === 'delete') {
        if (!confirm('למחוק את המפרסם? הקטעים שכבר הופקו נשארים.')) return;
        await api('/api/profile/delete', { id }); if (ui.ad === id) ui.ad = '';
      } else {
        const b = Object.fromEntries(new FormData(f).entries()); b.id = id; b.say = sayRead(f); b.music = readMusic(f);
        const r = await api('/api/profile/save', b); ui.ad = r.profile.id; applyAd(r.profile); toast('המפרסם נשמר');
      }
      save(); $('dlg').close(); refresh(true);
    } catch (err) { const el = f.querySelector('[data-dlg-err]'); el.hidden = false; el.textContent = err.message; }
  });

  // ---------------------------------------------------------------- actions
  function scriptBody(f, cats) {
    return Object.assign({ flyer: f.id, categories: cats, opener: openerText(), closer: ui.closer, closerText: ui.closerText, seconds: ui.seconds, count: ui.count }, sound());
  }
  async function flushDeals() {
    clearTimeout(T.saveTimer);
    const f = T.dirtyFlyer; if (!f) return;
    await api('/api/flyer/save', { id: f.id, deals: f.deals }); T.dirtyFlyer = null;
  }
  async function run(kind, errKey, fn) {
    if (T.busy) return;
    T.busy = kind; T.err[errKey] = ''; renderDesk();
    try { await fn(); } catch (e) { T.err[errKey] = e.message || 'הפעולה נכשלה'; }
    T.busy = ''; if (S) await refresh(true);
  }
  const write = () => run('write', 'flyer', async () => {
    const f = flyer(); await flushDeals();
    const r = await api('/api/script', scriptBody(f, ui.cats));
    spokenOf(r.text);
    T.draft = { flyer: f.id, script: r.script, n: r.n, text: r.text, auto: r.text, est: r.est, seconds: r.seconds, notes: r.notes, reviewOk: r.reviewOk, label: ui.cats.join(' ו') };
  });
  const produce = () => run('produce', 'flyer', async () => {
    const d = T.draft;
    if (!(await sayGate(d.text))) return;
    await api('/api/clip', Object.assign({ kind: 'flyer', flyer: d.flyer, script: d.script, n: d.n, text: d.text === d.auto ? '' : d.text, seconds: d.seconds, count: ui.count, label: d.label, notes: d.notes }, sound()));
    T.draft = null; toast('הקטע בהכנה. הוא יופיע ברשימה');
  });
  const each = () => run('each', 'flyer', async () => {
    const f = flyer(); await flushDeals();
    const cats = ui.cats.length ? ui.cats.slice() : (f.categories || []).slice();
    if (cats.length > 3 && !confirm(`להפיק ${cats.length} קטעים, אחד לכל קטגוריה?`)) return;
    for (const c of cats) {
      const r = await api('/api/script', scriptBody(f, [c]));
      await api('/api/clip', Object.assign({ kind: 'flyer', flyer: f.id, script: r.script, n: r.n, seconds: r.seconds, count: ui.count, label: c, notes: r.notes }, sound()));
      await refresh();
    }
    toast(`${cats.length} קטעים בהכנה`);
  });
  const speakSegs = () => run('segs', 'segs', async () => {
    const segs = ui.segs.map((t) => t.trim()).filter(Boolean);
    if (!segs.length) throw new Error('כותבים קודם לפחות מקבץ אחד');
    if (!(await sayGate(segs.join('\n\n')))) return;
    const r = await api('/api/segments', Object.assign({ segments: segs, name: ui.segName }, sound()));
    ui.segGroup = r.group; save(); toast(`${segs.length > 1 ? segs.length + ' מקבצים' : 'המקבץ'} בהכנה`);
  });
  function setSegs(list) { ui.segs = list.length ? list.slice(0, S.segMax || 20) : ['']; save(); renderDesk(); }
  const speak = () => run('speak', 'text', async () => {
    if (!(await sayGate(ui.text))) return;
    await api('/api/clip', Object.assign({ kind: 'text', text: ui.text }, sound()));
    toast('הקטע בהכנה. הוא יופיע ברשימה');
  });
  async function uploadFlyer(file) {
    if (!file) return;
    await run('flyer', 'flyer', async () => {
      const r = await api(`/api/flyer/upload?name=${encodeURIComponent(file.name)}&profile=${encodeURIComponent(ui.ad)}`, file, true);
      ui.flyer = r.id; ui.cats = []; T.draft = null; save();
    });
  }
  async function uploadTake(blob, name) {
    await run('take', 'take', async () => {
      const mu = musicNow(), q = new URLSearchParams({ name, mode: ui.takeMode, voice: voiceId(), style: ui.style, energy: ui.energy, profile: ui.ad,
        music: mu.track, mlevel: mu.level, mintro: mu.intro, mtail: mu.tail, mstart: mu.start, mduck: mu.duck ? '1' : '0' });
      await api('/api/take/upload?' + q, blob, true);
      toast('ההקלטה בעיבוד. היא תופיע ברשימה');
    });
  }

  // a Bluetooth headset mic records like a phone call; when one is the default, the device's own mic is used instead
  const BAD_MIC = /bluetooth|hands-?free|airpods|buds|בלוטות|דיבורית/i;
  async function startRec() {
    T.err.take = '';
    if (!navigator.mediaDevices || !window.MediaRecorder) { T.err.take = 'הדפדפן הזה לא מאפשר הקלטה כאן. אפשר להעלות קובץ במקום.'; return renderDesk(); }
    try {
      const want = { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 };
      let stream = await navigator.mediaDevices.getUserMedia({ audio: want });
      try {
        const mics = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === 'audioinput' && d.label && d.deviceId !== 'default' && d.deviceId !== 'communications');
        const cur = (stream.getAudioTracks()[0] || {}).label || '', good = mics.find((m) => !BAD_MIC.test(m.label) && !/stereo mix|virtual|loopback/i.test(m.label));
        if (BAD_MIC.test(cur) && good) { const s2 = await navigator.mediaDevices.getUserMedia({ audio: Object.assign({ deviceId: { exact: good.deviceId } }, want) }); stream.getTracks().forEach((x) => x.stop()); stream = s2; }
      } catch { /* keep the default mic */ }
      const mime = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/webm'].find((m) => MediaRecorder.isTypeSupported(m)) || '';
      const mr = new MediaRecorder(stream, Object.assign({ audioBitsPerSecond: 192000 }, mime ? { mimeType: mime } : {}));
      const chunks = [], t0 = Date.now();
      const tick = setInterval(() => { const s = Math.floor((Date.now() - t0) / 1000), el = document.querySelector('[data-rec-t]'); if (el) el.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; if (s >= 300 && mr.state === 'recording') mr.stop(); }, 500);
      mr.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
      mr.onstop = () => {
        stream.getTracks().forEach((x) => x.stop()); clearInterval(tick);
        const type = mr.mimeType || mime || 'audio/webm', sec = (Date.now() - t0) / 1000;
        T.rec = null;
        if (sec < 1.5) { T.err.take = 'ההקלטה קצרה מדי.'; return renderDesk(); }
        uploadTake(new Blob(chunks, { type }), 'rec.' + (type.includes('mp4') ? 'm4a' : 'webm'));
      };
      mr.start(1000);
      T.rec = { on: true, mr };
      renderDesk();
    } catch (e) {
      T.err.take = e && e.name === 'NotAllowedError' ? 'אין הרשאה למיקרופון. מאשרים אותה בדפדפן, או מעלים קובץ.' : 'המיקרופון לא נפתח. אפשר להעלות קובץ במקום.';
      renderDesk();
    }
  }

  document.addEventListener('click', async (e) => {
    const el = e.target.closest('[data-a]'); if (!el || !S) return;
    const a = el.dataset.a, id = el.dataset.id;
    if (a === 'tab') { ui.tab = el.dataset.v; save(); return renderDesk(); }
    if (a === 'set') { const k = el.dataset.k; ui[k] = k === 'seconds' ? Number(el.dataset.v) : el.dataset.v; if (k === 'seconds') T.draft = null; save(); return renderDesk(); }
    if (a === 'voice') { ui.voice = id; save(); return renderDesk(); }
    if (a === 'hear-voice') return hear(el, { voice: id, style: ui.style, energy: ui.energy });
    if (a === 'hear-style') return hear(el, { voice: voiceId(), style: el.dataset.v, energy: ui.energy });
    if (a === 'hear-opener') { const t = openerText(); if (!t.trim()) return toast('כותבים קודם פתיח'); return hear(el, { voice: voiceId(), style: ui.style, energy: ui.energy, text: t }); }
    if (a === 'hear-ad') { const f = new FormData(el.closest('form')); return hear(el, { voice: f.get('voice'), style: f.get('style'), energy: f.get('energy'), text: String(f.get('openers') || '').split('\n').map((x) => x.trim()).filter(Boolean)[0] || '' }); }
    if (a === 'ad') { ui.ad = id; applyAd(ad()); return renderDesk(); }
    if (a === 'ad-none') { ui.ad = ''; save(); return renderDesk(); }
    if (a === 'ad-new') return adForm(null);
    if (a === 'say-global') return sayDialog();
    if (a === 'say-add') { el.previousElementSibling.insertAdjacentHTML('beforeend', sayRow('')); return; }
    if (a === 'say-rec') return recWord(el);
    if (a === 'say-ai') return askWord(el);
    if (a === 'say-cand') { const c = el.closest('.cand'); const row = el.closest('.sayrow'); row.querySelector('[data-sc]').value = c.dataset.v; A.pause(); playing = ''; A.src = c.dataset.url; A.play().catch(() => {}); return; }
    if (a === 'say-keep') {
      const c = el.closest('.cand'), row = el.closest('.sayrow'), w = row.querySelector('[data-sw]').value.trim();
      row.querySelector('[data-sc]').value = c.dataset.v;
      if (row.querySelector('[data-ck]')) { row.querySelector('[data-ck]').checked = true; return toast('נבחר. נשמר כשמאשרים'); }
      if (row.closest('[data-saylist]')) { return toast('נבחר. נשמר כשלוחצים "לשמור" בתחתית'); }
      el.disabled = true;
      return api('/api/say/add', { word: w, spoken: c.dataset.v, profile: ui.ad }).then(() => { toast('נשמר ' + sayHome()); return refresh(false); }).catch((e) => toast(e.message)).finally(() => { el.disabled = false; });
    }
    if (a === 'say-opt') { const row = el.closest('.sayrow'); row.querySelector('[data-sc]').value = el.dataset.v; const ck = row.querySelector('[data-ck]'); if (ck) ck.checked = true; return hear(el, wordBody(el.dataset.v)); }
    if (a === 'say-check') return sayCheckNow(el.dataset.t);
    if (a === 'seg-add') return setSegs(ui.segs.concat(''));
    if (a === 'seg-del') { const i = Number(el.dataset.i); if (ui.segs[i].trim() && !confirm(`למחוק את מקבץ ${i + 1}?`)) return; return setSegs(ui.segs.filter((_, k) => k !== i)); }
    if (a === 'seg-up' || a === 'seg-down') { const i = Number(el.dataset.i), j = a === 'seg-up' ? i - 1 : i + 1, l = ui.segs.slice(); if (j < 0 || j >= l.length) return; [l[i], l[j]] = [l[j], l[i]]; return setSegs(l); }
    if (a === 'seg-split') {
      const ta = document.querySelector('[data-f="segPaste"]');
      if (!ta || !ta.value.trim()) return toast('מדביקים קודם את הטקסט');
      try { const r = await api('/api/split', { text: ta.value }); const cur = ui.segs.filter((t) => t.trim()); if (cur.length && !confirm(`להחליף את ${cur.length === 1 ? 'המקבץ שכבר כתוב' : cur.length + ' המקבצים שכבר כתובים'} ב-${r.segments.length} מקבצים מהטקסט?`)) return; T.paste = ''; T.pasteOpen = false; setSegs(r.segments); toast(`הטקסט חולק ל-${Math.min(r.segments.length, S.segMax || 20)} מקבצים` + (r.segments.length > (S.segMax || 20) ? `. אפשר עד ${S.segMax} בעבודה אחת, השאר לא נכנסו` : '')); }
      catch (err) { toast(err.message); }
      return;
    }
    if (a === 'speak-segs') return speakSegs();
    if (a === 'seg-open') { T.open['s' + id] = !T.open['s' + id]; return renderSegRes(); }
    if (a === 'seg-retry') {
      const ta = el.closest('.clip').querySelector('[data-redo]');
      try { await api('/api/segment/retry', { id, text: ta ? ta.value : '' }); delete T.redo[id]; } catch (err) { toast(err.message); }
      return refresh(true);
    }
    if (a === 'deal-hear') { const f = flyer(), d = f && f.deals[Number(el.dataset.i)]; if (!d) return; try { await flushDeals(); } catch (err) { return toast(err.message); } return hear(el, { flyer: f.id, deal: d.id, voice: voiceId(), style: ui.style, energy: ui.energy, profile: ui.ad }, '/api/deal/hear'); }
    if (a === 'deal-fix') return dealDialog(Number(el.dataset.i));
    if (a === 'deal-auto') { el.closest('form').querySelector('[name="line"]').value = T.deal.auto; return; }
    if (a === 'deal-word') { const f = el.closest('form'), ta = f.querySelector('[name="line"]'), w = ta.value.slice(ta.selectionStart, ta.selectionEnd).trim(); if (!w) return toast('מסמנים קודם מילה בשורה למעלה'); f.querySelector('[data-sw]').value = w; return; }
    if (a === 'deal-hear-line') {
      const f = el.closest('form'); let t = f.querySelector('[name="line"]').value.trim();
      if (!t) return toast('כותבים קודם מה הקריין אומר');
      sayPairs(f).forEach((p) => { t = t.split(p.word).join(p.spoken); });          // the word being corrected is heard before it is saved
      return hear(el, { voice: voiceId(), style: ui.style, energy: ui.energy, text: t, profile: ui.ad });
    }
    if (a === 'say-del') { el.closest('.sayrow').remove(); return; }
    if (a === 'say-hear') { const c = el.closest('.sayrow').querySelector('[data-sc]').value.trim(); if (!c) return toast('כותבים קודם איך להגיד'); return hear(el, { voice: voiceId(), style: ui.style, energy: ui.energy, text: c, literal: true }); }
    if (a === 'fix-say') return fixPronunciation(taOf(el.dataset.t));
    if (a === 'clip-redo') {
      const ta = el.closest('.clip').querySelector('[data-redo]');
      if (!ta || !ta.value.trim()) return;
      if (!confirm('להקריא מחדש עם הטקסט שתוקן? זה נספר במכסה. הגרסה הקודמת נשארת בתיקייה.')) return;
      try { await api('/api/clip/redo', { id, text: ta.value }); toast('גרסה חדשה בהכנה. היא תופיע ברשימה'); T.open[id] = false; T.open['s' + id] = false; delete T.redo[id]; } catch (err) { toast(err.message); }
      return refresh(true);
    }
    if (a === 'hear-music') { const sel = el.closest('[data-mroot]').querySelector('[name="m_track"]'); if (!sel.value) return toast('בוחרים קודם קטע מוזיקה'); return playTrack(sel.value); }
    if (a === 'hear-track') return playTrack(id);
    if (a === 'music-lib') return musicLibDialog();
    if (a === 'music-rename') {
      const t = (S.music || []).find((x) => x.id === id), n = t && prompt('שם חדש לקטע', t.name);
      if (n && n.trim()) { try { await api('/api/music/rename', { id, name: n }); await refresh(true); musicLibDialog(); } catch (err) { toast(err.message); } }
      return;
    }
    if (a === 'music-del') {
      if (!confirm('למחוק את קטע המוזיקה מהספרייה? קבצים שכבר הופקו איתו לא ישתנו.')) return;
      try { await api('/api/music/delete', { id }); if (A.src.endsWith('/media/music/' + id)) A.pause(); await refresh(true); musicLibDialog(); } catch (err) { toast(err.message); }
      return;
    }
    if (a === 'clip-music') { const c = S.clips.find((x) => x.id === id); if (c) musicClipDialog(c); return; }
    if (a === 'ad-edit') return adForm(ad());
    if (a === 'ad-keep') {
      const p = ad(); if (!p) return;
      const f = flyer(), op = openerText();
      const openers = op ? [op].concat((p.openers || []).filter((o) => o !== op)) : p.openers;
      const order = f && f.categories && ui.cats.length ? ui.cats.concat(f.categories.filter((c) => !ui.cats.includes(c))) : p.categories;
      try { await api('/api/profile/save', Object.assign({}, p, { voice: voiceId(), style: ui.style, energy: ui.energy, seconds: ui.seconds, count: ui.count, closer: ui.closer, closerText: ui.closerText, openers, categories: order, music: musicNow() })); toast(`ההגדרות נשמרו ל${p.name}`); refresh(true); }
      catch (err) { toast(err.message); }
      return;
    }
    if (a === 'cat') { const v = el.dataset.v; ui.cats = ui.cats.includes(v) ? ui.cats.filter((c) => c !== v) : ui.cats.concat(v); T.draft = null; save(); return renderDesk(); }
    if (a === 'write') return write();
    if (a === 'produce') return produce();
    if (a === 'each') return each();
    if (a === 'speak') return speak();
    if (a === 'flyer-del') { const f = flyer(); if (!f || !confirm('להסיר את העלון מהרשימה?')) return; try { await api('/api/flyer/delete', { id: f.id }); } catch (err) { toast(err.message); } ui.flyer = ''; T.draft = null; T.dirtyFlyer = null; return refresh(true); }
    if (a === 'rec') return startRec();
    if (a === 'rec-stop') { if (T.rec && T.rec.on) { T.rec.on = false; T.rec.mr.stop(); } return; }
    if (a === 'play') {
      if (playing === id) { if (A.paused) A.play().catch(() => {}); else A.pause(); return; }
      playing = id; A.src = `/media/${id}/mp3`; A.play().catch(() => toast('הקובץ לא נטען')); return renderShelf();
    }
    if (a === 'clip-open') { T.open[id] = !T.open[id]; return renderShelf(); }
    if (a === 'clip-reuse') { const c = S.clips.find((x) => x.id === id); if (c) { ui.text = c.text || ''; ui.tab = 'text'; save(); renderDesk(); window.scrollTo({ top: 0 }); } return; }
    if (a === 'clip-del') { if (!confirm('להסיר את הקטע מהרשימה? התיקייה שלו נשארת שמורה.')) return; if (playing === id) { A.pause(); playing = ''; } try { await api('/api/clip/delete', { id }); } catch (err) { toast(err.message); } return refresh(true); }
  });

  document.addEventListener('input', (e) => {
    const el = e.target, k = el.dataset && el.dataset.f;
    if (k === 'text') { clearTimeout(T.spTimer); T.spTimer = setTimeout(() => spokenOf(el.value), 600); ui.text = el.value; const c = document.querySelector('[data-count]'); if (c) c.textContent = el.value.length; save(); }
    if (k === 'draftText' && T.draft) { T.draft.text = el.value; clearTimeout(T.spTimer); T.spTimer = setTimeout(() => spokenOf(el.value), 600); }
    if (k === 'openerCustom' || k === 'closerText' || k === 'segName') { ui[k] = el.value; save(); }
    if (k === 'seg') { const i = Number(el.dataset.i); ui.segs[i] = el.value; const c = document.querySelector(`[data-segcount="${i}"]`); if (c) c.textContent = el.value.length; const b = document.querySelector('[data-a="speak-segs"]'); if (b && !T.busy) b.disabled = !ui.segs.some((t) => t.trim()); save(); }
    if (k === 'segPaste') T.paste = el.value;
    if (el.dataset && el.dataset.redo) T.redo[el.dataset.redo] = el.value;
  });
  document.addEventListener('focusin', (e) => { if (e.target.dataset && e.target.dataset.f === 'seg') T.lastSeg = Number(e.target.dataset.i); });
  // a long text pasted into a segment box: blank lines between paragraphs split it into segments by themselves
  document.addEventListener('paste', (e) => {
    const el = e.target; if (!el.dataset || el.dataset.f !== 'seg' || !S) return;
    const parts = splitSegs((e.clipboardData || window.clipboardData).getData('text'));
    if (parts.length < 2) return;
    e.preventDefault();
    const i = Number(el.dataset.i), l = ui.segs.slice(), head = el.value.slice(0, el.selectionStart).trim(), tail = el.value.slice(el.selectionEnd).trim();
    parts[0] = (head ? head + ' ' : '') + parts[0]; if (tail) parts[parts.length - 1] += ' ' + tail;
    l.splice(i, 1, ...parts);
    const max = S.segMax || 20;
    setSegs(l); toast(l.length > max ? `אפשר עד ${max} מקבצים בעבודה אחת. השאר לא נכנסו` : `הטקסט חולק ל-${parts.length} מקבצים`);
  });
  document.addEventListener('change', (e) => {
    const el = e.target, k = el.dataset && el.dataset.f;
    if (k === 'flyer-file') return uploadFlyer(el.files[0]);
    if (k === 'music-file') { const f = el.files[0]; el.value = ''; return uploadMusic(f); }
    if (k === 'take-file') { const f = el.files[0]; if (f) uploadTake(f, f.name); return; }
    if (k === 'flyer') { ui.flyer = el.value; ui.cats = []; T.draft = null; save(); return renderDesk(); }
    if (k === 'opener' || k === 'closer') { ui[k] = el.value; T.draft = null; save(); return renderDesk(); }
    if (k === 'openerCustom' || k === 'closerText') { T.draft = null; return; }
    if (k === 'count') { ui.count = Number(el.value); T.draft = null; save(); return renderDesk(); }
    const mp = el.closest && el.closest('[data-mpanel]');
    if (mp) { ui.music = readMusic(mp); save(); return; }
    const row = el.closest('.deal'), dk = el.dataset && el.dataset.d, f = S && flyer();
    if (row && dk && f) {
      const d = f.deals[Number(row.dataset.i)];
      if (dk === 'on') { d.on = el.checked; row.classList.toggle('off', !el.checked); }
      else if (dk === 'price') { const n = parseFloat(String(el.value).replace(',', '.')); if (isFinite(n)) d.price = n; }
      else d[dk] = el.value;
      T.dirtyFlyer = f; T.draft = null; T.tableOpen = true;
      clearTimeout(T.saveTimer); T.saveTimer = setTimeout(() => flushDeals().catch((err) => toast(err.message)), 900);
      if (dk === 'category' || dk === 'on') renderDesk();
    }
  });
  document.addEventListener('toggle', (e) => { if (e.target.matches && e.target.matches('details.table')) { if (e.target.hasAttribute('data-segpaste')) T.pasteOpen = e.target.open; else T.tableOpen = e.target.open; } }, true);
  ['dragover', 'dragleave', 'drop'].forEach((ev) => document.addEventListener(ev, (e) => {
    const z = e.target.closest && e.target.closest('[data-drop]'); if (!z) return;
    e.preventDefault(); z.classList.toggle('over', ev === 'dragover');
    if (ev === 'drop' && e.dataTransfer.files[0]) uploadFlyer(e.dataTransfer.files[0]);
  }));

  // ---------------------------------------------------------------- entry: the link's #k=<token> becomes a cookie
  (async function start() {
    const m = /[#&]k=([A-Za-z0-9_-]{24,100})/.exec(location.hash);
    if (m) {
      history.replaceState(null, '', location.pathname);
      try { await api('/api/login', { token: m[1] }); } catch (e) { return gate(e.message); }
    }
    try { S = await api('/api/state'); } catch { return; }
    if (ui.ad && !ad()) ui.ad = '';
    refresh(true);
  })();
})();
