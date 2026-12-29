const $ = id => document.getElementById(id);
let run = 0, id = null, busy = false, state = null, patients = [], swears = null, langs = {}, lang = 'en';
// Every sentence on the page is fixed text. T() finds its translation, or keeps the English.
const T = s => (langs[lang] && langs[lang].text[s]) || s;
// Hide swear words, using the same pattern as the server. The real words still go to the AI.
const clean = t => swears ? t.replace(swears, w => w[0] + '*'.repeat(w.length - 1)) : t;

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
function paint() {  // show the fixed parts of the page in the chosen language
  document.documentElement.lang = lang;
  $('lang').value = lang;
  $('langName').textContent = langs[lang] ? langs[lang].name : '';
  document.querySelectorAll('[data-t]').forEach(e => { e.dataset.t = e.dataset.t || e.textContent; e.textContent = T(e.dataset.t); });
  document.querySelectorAll('[data-ta]').forEach(e => e.setAttribute('aria-label', T(e.dataset.ta)));
  $('secret').placeholder = T('Type your password');
  // The English notice always stays, with the patient's language below it.
  $('notice2').hidden = lang === 'en';
  $('notice2').textContent = T($('notice').textContent);
  talkLook(!!ear);
}
function add(node) { $('chat').append(node); return node; }

// One thing the chat says. The question in it is set large, and anything before or after it stays small.
function bot(text) {
  const box = el('div', 'msg bot'), parts = text.split(/(?<=[.?!।])\s+(?![?!])/), at = parts.findIndex(t => t.endsWith('?'));
  if (at < 0) box.append(el('p', '', text));
  else {
    if (at) box.append(el('p', '', parts.slice(0, at).join(' ')));
    box.append(el('p', 'ask', parts[at]));
    if (parts[at + 1]) box.append(el('p', '', parts.slice(at + 1).join(' ')));
  }
  return box;
}
let fresh = null;  // the first thing said in the latest answer
function toEnd() {
  const box = $('scroll');
  box.scrollTop = box.scrollHeight;
  // If it doesn't all fit, start from the top of what was just said.
  if (fresh && fresh.offsetTop - 12 < box.scrollTop) box.scrollTop = fresh.offsetTop - 12;
}
function button(text, action, cls) {
  const b = el('button', cls, text);
  b.type = 'button';
  b.onclick = action;
  return b;
}

async function call(path, body) {
  const r = await fetch('/api/' + path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
  if (!r.ok) throw Object.assign(new Error((await r.json().catch(() => ({}))).detail || 'Something went wrong.'), {ended: r.status === 404});
  return r.json();
}

function dots() {
  const d = el('div', 'dots');
  d.setAttribute('aria-label', T('Reading your answer'));
  d.setAttribute('role', 'img');
  d.append(el('i'), el('i'), el('i'));
  return d;
}

async function act(path, body, mine, secret) {  // secret: a password, so never show it
  if (busy) return;
  const mine_run = run;  // if another check-in starts while waiting, this answer is dropped
  busy = true;
  const spoke = !!(body && body.heard && body.heard.length);
  hush();
  quiet();
  if ($('text').value === spoken.text) type('');  // spoken, then answered another way
  $('secret').value = '';
  $('send').disabled = true;
  $('answers').replaceChildren();
  document.querySelectorAll('.sum button').forEach(b => b.remove());
  document.querySelectorAll('.now').forEach(m => m.classList.remove('now'));
  if (mine) add(el('div', 'msg me', secret ? '••••••' : clean(mine)));
  const wait = add(dots());
  fresh = null;
  toEnd();
  const slow = setTimeout(() => { wait.replaceChildren(el('p', '', T('One moment, I’m still reading that…'))); }, 5000);
  try {
    const s = await call(path, body);
    if (mine_run !== run) return;
    show(s, wait);
  } catch (e) {
    if (mine_run !== run) return;
    wait.remove();
    fresh = add(bot(T(e.message.includes('fetch') ? 'I lost the connection. Please send that again.' : e.message)));
    if (e.ended) {
      $('form').hidden = true;
      $('answers').append(button(T('Start a new check-in'), () => start(), 'main'));
    } else if (state) {
      if (secret) $('secret').value = body.text;  // nothing has to be typed twice
      else if (path.endsWith('/reply') && !state.secret && !$('text').value) type(body.text);
      if (state.stage === 'confirming' && !state.choices) summary();
      controls();
    }
    toEnd();
  } finally { clearTimeout(slow); }
  busy = false;
  $('send').disabled = false;
  // After talking, stay on Talk. On a phone, focusing the box would open the keyboard on top of the slider.
  if (spoke) $('talk').focus();
  else if (matchMedia('(pointer:fine)').matches) $(state && state.secret ? 'secret' : 'text').focus();
}

function show(s, wait) {
  wait.remove();
  state = s;
  id = s.id;
  const over = s.stage === 'stopped';
  if (s.lang !== lang) { lang = s.lang; paint(); }
  fresh = null;
  s.messages.forEach((m, i) => {
    const last = i === s.messages.length - 1;
    let box;
    if (over && last) {
      box = el('div', 'msg stop');
      box.setAttribute('role', 'alert');
      box.append(el('strong', '', T(s.stop.kind === 'medical' ? 'Call 911 now' : 'Call or text 988, or call 911 in danger')), el('span', '', m));
    } else box = bot(m);
    if (last && !over) box.classList.add('now');
    add(box);
    fresh = over && last ? box : fresh || box;  // nothing may push the 911 message out of view
  });
  if (s.stage === 'confirming' && !s.choices) summary();
  if (s.stage === 'done' || over) { document.querySelectorAll('.record').forEach(r => r.remove()); record(); }
  controls();
  log();
  toEnd();
  aloud = (over ? [fresh.querySelector('strong').textContent + '.'] : []).concat(s.messages,
    s.stage === 'confirming' && !s.choices ? s.summary.map(r => `${r.label}: ${r.shown}.`) : []);
  say();
}

function summary() {
  const list = el('ul', 'sum');
  state.summary.forEach(row => {
    const d = el('li');
    const b = button(T('Change'), () => act(id + '/change', {key: row.key}, T('Change') + ': ' + row.label.toLowerCase()), 'quiet');
    b.setAttribute('aria-label', T('Change') + ': ' + row.label);
    d.append(el('span', '', row.label), el('b', '', row.shown), b);
    list.append(d);
  });
  add(list);
}

function record() {
  const box = el('div', 'record');
  const when = new Date(state.finished_at || state.started_at).toLocaleString('en-US', {dateStyle: 'medium', timeStyle: 'short'});
  box.append(el('h2', '', 'Record for the care team'), el('p', 'who', `Patient ${state.name ? `${state.name} (${state.patient})` : state.patient}, ${when}${state.language === 'English' ? '' : ', chat in ' + state.language}`));
  if (state.look_first.length) box.append(el('p', 'first', 'Look at first: ' + state.look_first.join(', ')));
  const t = el('table');
  const english = state.english_by_ai || {};
  const row = (k, v, said, en) => {
    const r = el('tr'), cell = el('td', '', v);
    if (said && said !== String(v)) cell.append(el('small', '', said.startsWith('(') ? said : `“${said}”`.replace(/ \(meant “(.*)”\)”$/, '” (meant “$1”)')));
    if (en) cell.append(el('small', '', `English, translated by AI: ${en}`));
    r.append(el('td', '', k), cell);
    t.append(r);
  };
  Object.entries(state.record).forEach(([k, v]) => row(k, v === '' ? '(empty)' : v, state.patient_words[k], english[k]));
  state.extras.forEach(x => row(x.label.toLowerCase(), x.text, '', english[x.key]));
  if (state.stop) row('stopped by', `“${state.stop.patient_words}”`);
  state.for_care_team.forEach((q, i) => row('patient asks', `“${q}”`, '', (english.for_care_team || [])[i]));
  box.append(t);
  if (!state.saved) box.append(el('p', 'who', 'Guest check-in: shown here only, not saved.'));
  add(box);
}

const reply = (text, cls) => button(text, () => act(id + '/reply', {text}, text), cls);
const choose = (q, value) => act(id + '/choose', {value}, `${value} ${q.unit || ''}`.trim());

// Mood: one face for each word, from the lowest to the highest.
function faces(q) {
  const box = el('div', 'faces'), all = Object.values(q.words);
  all.forEach((word, i) => {
    const b = reply(word), up = i / (all.length - 1) - 0.5;  // -0.5 is the saddest, 0.5 the happiest
    b.insertAdjacentHTML('afterbegin', `<svg viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r="17"/>`
      + `<path d="M14 15v1.5M26 15v1.5M${13 - Math.abs(up) * 2} ${26 - up * 5}Q20 ${26 + up * 15} ${27 + Math.abs(up) * 2} ${26 - up * 5}"/></svg>`);
    box.append(b);
  });
  return box;
}

// Pain: every number is there to press.
function ruler(q) {
  const box = el('div', 'ruler');
  for (let n = q.min; n <= q.max; n++) {
    const share = (n - q.min) / (q.max - q.min);
    const b = button(String(n), () => choose(q, n), share < 0.5 ? '' : 'deep');
    b.style.setProperty('--deep', Math.round(share < 0.5 ? 8 + share * 60 : 60 + share * 40) + '%');
    b.setAttribute('aria-label', `${n} ${q.unit || ''}`.trim());
    box.append(b);
  }
  return box;
}

// Sleep: press less or more, or move the slider.
function hours(q) {
  const box = el('div', 'hours'), row = el('div', 'row'), out = el('output', 'unset', T('Press − or +, or move the slider'));
  const bar = el('input');
  Object.assign(bar, {type: 'range', min: q.min, max: q.max, step: q.slider.step});
  bar.value = q.slider.start ?? (q.min + q.max) / 2;
  bar.setAttribute('aria-label', q.label);
  const words = () => `${Number(bar.value)} ${q.unit || ''}`.trim();
  const use = button(T('Use this answer'), () => choose(q, Number(bar.value)), 'main');
  use.disabled = true;  // nothing is chosen until the patient touches it
  const moved = () => {
    out.className = '';
    out.textContent = words();
    bar.setAttribute('aria-valuetext', words());
    use.disabled = false;
  };
  const nudge = by => () => { if (prefs.big) settle(350); if (!use.disabled) bar.value = Number(bar.value) + by * q.slider.step; moved(); };
  const less = button('−', nudge(-1)), more = button('+', nudge(1));
  less.setAttribute('aria-label', T('Less'));
  more.setAttribute('aria-label', T('More'));
  bar.oninput = bar.onclick = moved;
  row.append(less, out, more);
  box.append(row, bar, use);
  return box;
}

// Everything the patient can press for this question, right under it.
function controls() {
  const box = $('answers'), pick = el('div', 'pick'), aside = el('div', 'aside'), q = state.question;
  const over = state.stage === 'done' || state.stage === 'stopped';
  box.replaceChildren();
  $('form').hidden = over;
  $('text').hidden = state.secret;
  $('secret').hidden = !state.secret;
  $('talk').hidden = !Speech || state.secret;
  if (over) pick.append(button(T('Start a new check-in'), () => start(), 'main'));
  else if (state.choices) state.choices.forEach((w, i) => pick.append(reply(w, i || state.secret || state.stage === 'name' ? '' : 'main')));
  else if (state.stage === 'confirming') pick.append(button(T("Yes, that's right"), () => act(id + '/reply', {text: T('Yes')}, T('Yes')), 'main'));
  else {
    if (q.words) box.append(faces(q));
    else if (q.slider) box.append(q.whole && q.max - q.min <= 10 ? ruler(q) : hours(q));
    if (q.none) pick.append(reply(q.none));
  }
  if (state.stage === 'asking' && !q.extra) {
    aside.append(button(T('Skip this question'), () => act(id + '/skip', {}, T('Skip')), 'quiet'));
  }
  if (!over && state.can_go_back) aside.prepend(button(T('Go back'), () => act(id + '/back', {}, T('Go back')), 'quiet'));
  if (prefs.aloud && window.speechSynthesis) aside.append(button(T('Hear it again'), () => { if (!ear) say(); }, 'quiet'));
  if (pick.children.length) box.append(pick);
  if (aside.children.length) box.append(aside);
  settle();
  progress();
}

function progress() {
  const {at, of} = state.progress;
  $('step').textContent = T(state.signing_in ? 'Sign in' : {asking: 'Question {at} of {of}', confirming: 'Check your answers', done: 'Finished', stopped: 'Stopped'}[state.stage])
    .replace('{at}', at + 1).replace('{of}', of);
  $('bar').firstElementChild.style.width = (state.signing_in ? 0 : state.stage === 'asking' ? at / of : 1) * 100 + '%';
}

function log() {
  $('log').replaceChildren(...[...state.log].reverse().map(step => {
    const box = el('div', 'read');
    box.append(el('b', '', `“${step.reply}”`));
    const list = el('ol');
    step.steps.forEach(s => list.append(el('li', /failed|problem|Stopped/.test(s) ? 'bad' : '', s)));
    box.append(list);
    return box;
  }));
  if (!state.log.length) $('log').append(el('p', '', 'Answer a question to see how it was read.'));
}

function lines() {
  const p = patients.find(p => p.id === $('patient').value);
  $('lines').replaceChildren(...Object.values(p ? p.replies : {}).flat().map(t => button(t, () => { type(t); if (innerWidth <= 1000) panel(false); $('text').focus(); })));
}

// ---- easier to see and use ----
const TEXT = [20, 24, 28];
let prefs = {text: 0, strong: matchMedia('(prefers-contrast: more)').matches, big: false, aloud: false};
try { prefs = {...prefs, ...JSON.parse(localStorage.getItem('easier') || '{}')}; } catch (e) { /* not saved, so use the usual look */ }
if (!TEXT[prefs.text]) prefs.text = 0;

function applyPrefs() {
  document.documentElement.style.setProperty('--size', TEXT[prefs.text] + 'px');
  document.body.classList.toggle('strong', prefs.strong);
  document.body.classList.toggle('big', prefs.big);
  document.querySelectorAll('[data-text]').forEach(b => b.setAttribute('aria-pressed', Number(b.dataset.text) === prefs.text));
  document.querySelectorAll('[data-pref]').forEach(b => b.setAttribute('aria-checked', prefs[b.dataset.pref]));
  try { localStorage.setItem('easier', JSON.stringify(prefs)); } catch (e) { /* works for this visit only */ }
}
function changePrefs(change) {
  const spoke = prefs.aloud;
  prefs = {...prefs, ...change};
  applyPrefs();
  if (!prefs.aloud) quiet();
  else if (!spoke) say();
}
document.querySelectorAll('[data-text]').forEach(b => b.onclick = () => changePrefs({text: Number(b.dataset.text)}));
document.querySelectorAll('[data-pref]').forEach(b => b.onclick = () => changePrefs({[b.dataset.pref]: !prefs[b.dataset.pref]}));
$('allOn').onclick = () => { changePrefs({text: 2, strong: true, big: true, aloud: true}); $('easy').close(); };
$('easyDone').onclick = () => $('easy').close();
$('easy').onclose = () => { if (state && !busy) controls(); grow(); toEnd(); };
$('easier').onclick = () => { settle(); $('easy').showModal(); };

// Reading aloud uses the browser's own voice.
let aloud = [];
function quiet() { if (window.speechSynthesis) speechSynthesis.cancel(); }
function say() {
  if (!prefs.aloud || !window.speechSynthesis) return;
  quiet();
  let words = aloud, speech = langs[lang] ? langs[lang].speech : 'en-CA';
  const voices = speechSynthesis.getVoices();  // empty until the browser has loaded them
  if (voices.length && !voices.some(v => v.lang.slice(0, 2) === speech.slice(0, 2))) {
    if (state.stage !== 'stopped') {
      $('hint').textContent = T("This device has no voice for this language, so it can't read the questions aloud.");
      toEnd();
      return;
    }
    // An emergency is still read out, in English, so that someone nearby may hear it.
    words = [state.stop.kind === 'medical' ? 'Call 911 now.' : 'Call or text 988, or call 911 in danger.'];
    speech = 'en-CA';
  }
  // One sentence at a time, because some browsers cut off long speech.
  words.join(' ').split(/(?<=[.?!।])\s+(?![?!])/).filter(Boolean).forEach(t => {
    const u = new SpeechSynthesisUtterance(t);
    u.lang = speech;
    u.rate = 0.95;
    speechSynthesis.speak(u);
  });
}

// A shaky hand often taps twice. When the buttons change, the second tap would land on a new
// button, so taps are ignored for a moment. Keyboards and screen readers are not held up.
let steadyAt = 0;
function settle(ms = 600) { steadyAt = performance.now() + ms; }
addEventListener('click', e => {
  if (e.detail && performance.now() < steadyAt && e.target.closest('#answers button, .sum button, footer button, dialog button')) {
    e.preventDefault();
    e.stopImmediatePropagation();
  }
}, true);

// ---- talking ----
// The browser turns speech into text. It works in Chrome, Edge and Safari; elsewhere the button is hidden.
const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
const PAUSE = 2500;  // stop listening after this much silence, so "It's a 4. No wait..." isn't cut off
const PROBLEMS = {
  'not-allowed': 'The microphone is blocked. Allow it in your browser, or type your reply.',
  'service-not-allowed': 'Talking isn’t available in this browser. Please type your reply.',
  'audio-capture': 'I can’t find a microphone. Please type your reply.',
  'network': 'Talking needs an internet connection. Please type your reply.',
};
const MIC = 'M12 15a4 4 0 0 0 4-4V6a4 4 0 0 0-8 0v5a4 4 0 0 0 4 4zm7-4a7 7 0 0 1-6 6.9V21h-2v-3.1A7 7 0 0 1 5 11h2a5 5 0 0 0 10 0z';
const STOP = 'M8 6h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2z';
let ear = null, spoken = {text: '', heard: []};

function talkLook(on) {
  $('form').classList.toggle('on', on);
  $('talk').setAttribute('aria-label', T(on ? 'Stop listening' : 'Talk'));
  $('talk').innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${on ? STOP : MIC}"/></svg>`;
  $('text').placeholder = T(on ? 'Listening…' : Speech ? 'Type or talk' : 'Type your answer');
}
function hush() {  // stop listening and ignore anything still on its way
  if (ear) { const e = ear; ear = null; clearTimeout(e.timer); e.abort(); }
  $('hint').textContent = '';
  talkLook(false);
}
function listen() {
  if (busy) return;
  if (ear) { ear.stop(); return; }
  quiet();  // so it doesn't hear itself
  settle();
  const e = ear = new Speech();
  let problem = '';
  e.lang = langs[lang] ? langs[lang].speech : 'en-CA';
  e.continuous = true;
  e.interimResults = true;
  e.maxAlternatives = 5;
  spoken = {text: '', heard: []};
  type('');
  const wait = ms => { clearTimeout(e.timer); e.timer = setTimeout(() => e.stop(), ms); };
  e.onresult = ev => {
    if (ear !== e) return;
    const parts = [...ev.results];
    const text = parts.map(r => r[0].transcript.trim()).join(' ').trim();
    spoken = {text, heard: text ? [text, ...parts.flatMap(r => [...r].map(a => a.transcript.trim()))] : []};
    type(text);
    wait(PAUSE);
  };
  e.onerror = ev => { problem = T(PROBLEMS[ev.error] || ''); };
  e.onend = () => {
    if (ear !== e) return;
    clearTimeout(e.timer);
    ear = null;
    talkLook(false);
    $('hint').textContent = problem || T(spoken.text ? 'Is that right? Send it, fix the words, or tap the mic to try again.' : 'I didn’t hear anything. Tap the mic to try again, or type your answer.');
    if (spoken.text) $('send').focus();
  };
  try { e.start(); } catch (x) { hush(); return; }
  talkLook(true);
  $('hint').textContent = '';
  wait(10000);
}

async function start() {
  hush();
  quiet();
  const mine_run = ++run;
  busy = true;
  $('send').disabled = true;
  $('answers').replaceChildren();
  $('chat').replaceChildren();
  $('form').hidden = false;
  type('');
  $('secret').value = '';
  $('secret').hidden = true;
  $('text').hidden = false;
  $('talk').hidden = !Speech;
  const wait = add(dots());
  try {
    const s = await call('start', {patient: $('patient').value, lang});
    if (mine_run !== run) return;
    swears = new RegExp(s.swears, 'gi');
    show(s, wait);
    fresh = document.querySelector('.now');  // on a small screen the first question matters more than the hello
    toEnd();
    if (!s.ai_ready) $('hint').textContent = 'Setup needed: no AI key was found, so typed replies can’t be read yet. See README.md.';
  } catch (e) { wait.replaceWith(bot('The check-in could not start. Check that app.py is running, then refresh this page.')); }
  if (mine_run !== run) return;
  busy = false;
  $('send').disabled = false;
}

$('form').onsubmit = e => {
  e.preventDefault();
  const secret = !!(state && state.secret), t = $(secret ? 'secret' : 'text').value.trim();
  if (!t || busy) return;
  // If a password was typed after the ID, show only the ID.
  const typedId = state.signing_in && t.match(/\bp?[\s-]*\d{4}\b/i);
  const said = t === spoken.text ? spoken.heard : [];  // if they fixed the words, trust what they typed
  type('');
  act(id + '/reply', {text: t, heard: said}, typedId ? typedId[0].trim() : t, secret);
};
// The box grows with the words, so a long spoken answer can be read before sending.
function grow() {
  const t = $('text');
  t.style.height = '';
  if (t.value) t.style.height = Math.max(t.clientHeight, t.scrollHeight) + 'px';
  if (ear) t.scrollTop = t.scrollHeight;  // keep the newest words in view
  toEnd();
}
function type(text) { $('text').value = text; grow(); }
$('text').oninput = grow;
$('text').onkeydown = e => {
  if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return;
  e.preventDefault();
  $('form').requestSubmit();
};
function panel(open) {
  $('panel').hidden = !open;
  $('how').setAttribute('aria-expanded', open);
  if (open) $('close').focus(); else $('how').focus();
  toEnd();
}
$('how').onclick = () => panel($('panel').hidden);
$('close').onclick = () => panel(false);
$('talk').hidden = !Speech;
$('talk').onclick = listen;
talkLook(false);
applyPrefs();
addEventListener('resize', toEnd);
fetch('/api/patients').then(r => r.json()).then(p => {
  patients = p;
  $('patient').append(el('option', '', 'Demo: type your own'));
  $('patient').firstChild.value = '';
  $('patient').append(...p.map(x => { const o = el('option', '', `${x.id}: ${x.tests}`); o.value = x.id; return o; }));
  $('patient').onchange = () => { lines(); start(); };
  lines();
});
$('lang').onchange = () => {
  const code = $('lang').value;
  if (busy) { $('lang').value = lang; return; }
  if (!id || !state.log.length) { lang = code; paint(); start(); return; }  // nothing said yet, so begin again in it
  act(id + '/language', {lang: code}).then(() => { if (lang !== code) $('lang').value = lang; });
};
fetch('/api/languages').then(r => r.json()).then(all => {
  langs = all;
  $('lang').append(...Object.entries(all).map(([code, l]) => { const o = el('option', '', l.name); o.value = code; o.lang = code; return o; }));
  paint();
}).catch(() => { $('langs').hidden = true; }).finally(start);
