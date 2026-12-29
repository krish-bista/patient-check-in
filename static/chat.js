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
// The latest message always has a large line, so with no question in it that is the first sentence.
function bot(text, latest, writing) {
  const box = el('div', 'msg bot'), parts = text.split(/(?<=[.?!।])\s+(?![?!])/);
  let at = parts.findIndex(t => t.endsWith('?'));
  if (at < 0 && latest) at = 0;
  const line = (cls, t) => box.append(writing ? inWords(cls, t) : el('p', cls, t));
  if (at < 0) line('', text);
  else {
    if (at) line('', parts.slice(0, at).join(' '));
    line('ask', parts[at]);
    if (parts[at + 1]) line('', parts.slice(at + 1).join(' '));
  }
  return box;
}

// ---- how a reply arrives ----
// A skeleton, then the reply writes itself out word by word, then the answers fade in. The whole reply is in the
// page from the start, at its full size, and only its opacity changes. CSS does the fading, so to finish or cancel
// it is enough to take a class away. Every timing is in style.css.
const pace = name => parseFloat(getComputedStyle(document.documentElement).getPropertyValue(name));  // in ms
const still = () => matchMedia('(prefers-reduced-motion:reduce)').matches;
const pause = ms => new Promise(done => setTimeout(done, ms));
let writing = null, sliding = null;  // writing: {timer, answersAt} while a reply is being written

// A screen reader gets the sentence once and whole. The words on screen are hidden from it.
function inWords(cls, text) {
  const p = el('p', cls), seen = el('span');
  seen.setAttribute('aria-hidden', true);
  text.split(' ').forEach((w, i) => seen.append(i ? ' ' : '', el('span', 'w', w)));  // never split inside a word
  p.append(el('span', 'sr', text), seen);
  return p;
}
function write(boxes, after) {  // after: what fades in with the last word
  const words = boxes.flatMap(b => [...b.querySelectorAll('.w')]), fade = pace('--write-word'), wait = pace('--write-after');
  const gap = Math.min(pace('--write-gap'), (pace('--write-most') - fade) / Math.max(1, words.length - 1));
  const last = wait + gap * (words.length - 1);
  words.forEach((w, i) => { w.style.animationDelay = wait + gap * i + 'ms'; });
  $('scroll').style.setProperty('--last-word', last + 'ms');
  boxes.forEach(b => b.classList.add('writing'));
  after.forEach(b => b.classList.add('late'));
  shapes();
  writing = {answersAt: performance.now() + last, timer: setTimeout(finish, last + Math.max(fade, pace('--fast')))};
}
// The numbers or the slider have a skeleton in their place until the question above them is written.
function shapes() {
  const box = $('answers'), picker = box.querySelector('.ruler,.hours');
  if (!picker) return;
  box.classList.remove('late');
  [...box.children].forEach(b => b.classList.add('late'));
  const ghost = el('div', 'skeleton ghost'), from = box.getBoundingClientRect();
  ghost.setAttribute('aria-hidden', true);
  picker.querySelectorAll('button,output,input').forEach(b => {
    const r = b.getBoundingClientRect(), i = el('i');
    Object.assign(i.style, {left: r.left - from.left + 'px', top: r.top - from.top + 'px', width: r.width + 'px', height: r.height + 'px'});
    ghost.append(i);
  });
  box.append(ghost);
}
function finish() {  // show everything now
  if (!writing) return;
  clearTimeout(writing.timer);
  writing = null;
  document.querySelectorAll('.writing,.late').forEach(b => b.classList.remove('writing', 'late'));
  document.querySelector('.ghost')?.remove();
}
// A press that begins before the answers can be seen only finishes the text, however long it is held. It must not pick one.
let early = false;
addEventListener('pointerdown', () => {
  early = !!writing && performance.now() < writing.answersAt;
  if (early) settle(400);
  finish();
}, true);
addEventListener('keydown', () => { early = false; finish(); }, true);

// After the page has changed, start from where things were on screen and slide to where they are now.
const topOf = node => node.getBoundingClientRect().top;
function slide(node, was) {
  if (sliding) sliding.cancel();
  sliding = null;
  const by = was - topOf(node);
  if (Math.abs(by) < 1 || still()) return;
  sliding = $('scroll').firstElementChild.animate([{transform: `translateY(${by}px)`}, {transform: 'none'}],
    {duration: pace('--slide'), easing: getComputedStyle(document.documentElement).getPropertyValue('--ease-out').trim()});
}
let fresh = null;  // the first thing said in the latest answer
function toEnd() {
  const box = $('scroll');
  box.scrollTop = box.scrollHeight;
  // If it doesn't all fit, start from the top of what was just said, clear of the fade at the edge.
  // The 911 and 988 screen has no fade, and its buttons need the room.
  const room = fresh && fresh.matches('.stop') ? 8 : 28;
  if (fresh && fresh.offsetTop - room < box.scrollTop) box.scrollTop = fresh.offsetTop - room;
  edges();
}
// Text fades out at an edge of the conversation only when there is more of it past that edge.
function edges() {
  const box = $('scroll'), all = box.firstElementChild;
  box.classList.toggle('above', box.scrollTop > 1);
  box.classList.toggle('below', all.offsetTop + all.offsetHeight - box.scrollTop - box.clientHeight > 20);  // the last 12px are only space
}
$('scroll').addEventListener('scroll', edges, {passive: true});
new ResizeObserver(() => {
  edges();
  // The header and message bar leave the same room as the conversation does for its scrollbar, so all three line up.
  document.body.style.setProperty('--gutter', ($('scroll').offsetWidth - $('scroll').clientWidth) / 2 + 'px');
}).observe($('scroll'));
function button(text, action, cls) {
  const b = el('button', cls, text);
  b.type = 'button';
  b.onclick = action;
  return b;
}

// Give up on a request that never comes back, so the patient is not left waiting.
const patience = ms => AbortSignal.timeout ? AbortSignal.timeout(ms) : undefined;
async function call(path, body) {
  const r = await fetch('/api/' + path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {}),
    signal: patience(path.endsWith('/reply') ? 45000 : 12000)});  // only a reply may have to wait for the AI
  if (!r.ok) throw Object.assign(new Error('HTTP ' + r.status), {ended: r.status === 404});
  return r.json();
}

// The shape of the reply on its way: a short line, then the question.
function skeleton() {
  const box = el('div', 'wait'), shape = el('div', 'skeleton');
  shape.setAttribute('aria-hidden', true);
  shape.append(el('i'), el('i', 'big'));
  box.append(shape, el('p', 'sr', T('Reading your answer')));
  return box;
}
const firstShape = $('chat').firstElementChild;  // the shape of the first screen is in index.html, so the page is never blank

let restored = '';  // typed words put back in the box after a failed send
let unsent = [];    // {text, heard} for typed or spoken words that never got an answer. They go along with the next one, in case they are an emergency
async function act(path, body, mine, {secret, typed} = {}) {  // secret: a password, so never show it
  if (busy || !state) return;
  const mine_run = run;  // if another check-in starts while waiting, this answer is dropped
  busy = true;
  const spoke = !!(body && body.heard && body.heard.length);
  const card = [...document.querySelectorAll('.stop')].pop();  // the 911 message stays in view, and still, whatever happens next
  hush();
  quiet();
  finish();
  if ($('text').value === spoken.text) type('');  // spoken, then answered another way
  $('secret').value = '';
  $('send').disabled = true;
  // Keep the height the answers had, so the question stays where it is while the patient waits.
  const asked = document.querySelector('.now') || $('chat').lastElementChild, was = topOf(asked);
  const calm = card || $('report').firstChild;  // a record is under the conversation, so there is no question to hold still
  // Only as far as the screen goes: answers further down were never seen, and holding their height would leave a blank screen.
  const end = Math.min($('answers').getBoundingClientRect().bottom, $('scroll').getBoundingClientRect().bottom - 12);
  if (!calm) $('chat').style.minHeight = end - topOf($('chat')) + 'px';
  $('answers').replaceChildren();
  document.querySelectorAll('.sum button').forEach(b => b.remove());
  const bubble = mine && add(el('div', 'msg me', secret ? '••••••' : clean(mine)));
  const wait = add(skeleton()), least = pause(pace('--wait-least'));
  fresh = card || bubble || wait;
  toEnd();
  if (!calm) slide(asked, was);
  const slow = setTimeout(() => { wait.append(el('p', '', T('One moment, I’m still reading that…'))); toEnd(); }, 5000);
  try {
    // The turn tells the server which question this answers, in case its last reply never got here.
    const s = await call(path, {lang, ...body, secret: !!secret, turn: state.log.length, unsent: unsent.filter(u => u.text !== body.text)});
    if (s.stage !== 'stopped') await least;  // an emergency never waits
    if (mine_run !== run) return;
    unsent = [];
    show(s, wait, bubble);
  } catch (e) {
    await least;
    if (mine_run !== run) return;
    const was = topOf(wait);
    wait.remove();
    $('chat').style.minHeight = '';
    if (typed && !secret && !unsent.some(u => u.text === body.text)) unsent.push({text: body.text, heard: body.heard || []});
    const sorry = add(bot(T(e.ended ? 'This check-in has ended. Please start again.' : 'I lost the connection. Please send that again.')));
    if (e.ended) onlyStart(T('Start a new check-in'));
    else {
      if (secret) $('secret').value = body.text;  // nothing has to be typed twice
      else if (typed && !$('text').value) type(restored = body.text);
      if (state.stage === 'confirming' && !state.choices) summary();
      controls();
    }
    fresh = card || sorry;
    toEnd();
    if (!card) slide(fresh, was);
  } finally { clearTimeout(slow); }
  busy = false;
  $('send').disabled = false;
  // After talking, stay on Talk. On a phone, focusing the box would open the keyboard on top of the slider.
  if (fresh && fresh.matches('.stop')) fresh.querySelector('h2')?.focus({preventScroll: true});  // never a call button, so a repeated Enter can't dial
  else if (spoke) $('talk').focus();
  else if (matchMedia('(pointer:fine)').matches) $(state && state.secret ? 'secret' : 'text').focus();
}

// There is no check-in to go on with, so the only thing to press is a fresh start.
function onlyStart(label, keep) {
  state = id = null;
  $('form').hidden = true;
  $('step').textContent = '';
  $('bar').firstElementChild.style.width = 0;
  $('answers').replaceChildren(button(label, () => start(keep), 'main'));
  settle();
}

function show(s, wait, bubble) {
  const begun = !!state, boxes = [], was = topOf(begun ? wait : wait.querySelector('.big'));
  finish();
  if (s.missed && bubble) bubble.remove();  // this answer came too late to be used, so don't show it as if it was
  if (begun) $('scroll').classList.remove('first');
  wait.remove();
  $('chat').style.minHeight = '';
  document.querySelectorAll('.now').forEach(m => m.classList.remove('now'));
  if (restored && $('text').value === restored) type('');  // it was for the question before
  restored = '';
  state = s;
  id = s.id;
  const over = s.stage === 'stopped';
  if (s.lang !== lang) { lang = s.lang; paint(); }
  const written = !over && !still();
  if (over) {  // nothing may cover the 911 message, or still be moving when it arrives
    $('scroll').getAnimations({subtree: true}).forEach(a => a.cancel());
    if ($('easy').open) $('easy').close();
    $('panel').hidden = true;
    $('how').setAttribute('aria-expanded', false);
  }
  fresh = null;
  s.messages.forEach((m, i) => {
    const last = i === s.messages.length - 1;
    let box;
    if (over && last) {
      const title = el('h2', '', T(s.stop.kind === 'medical' ? 'Call 911 now' : 'Call or text 988, or call 911 in danger'));
      title.tabIndex = -1;
      box = el('div', 'msg stop ' + s.stop.kind);
      box.setAttribute('role', 'alert');
      box.append(title, calls(s.stop.kind === 'medical' ? ['911'] : ['988', '911']), el('p', '', m));
    } else boxes.push(box = bot(m, last, written));
    if (last && !over) box.classList.add('now');
    add(box);
    fresh = over && last ? box : fresh || box;  // nothing may push the 911 message out of view
  });
  if (!begun) fresh = document.querySelector('.now');  // on a small screen the first question matters more than the hello
  const lands = begun ? fresh : fresh && fresh.querySelector('.ask');
  if (s.stage === 'confirming' && !s.choices) {
    summary();
    if (innerHeight <= 700) fresh = document.querySelector('.now .ask') || fresh;  // room for the button under the summary
  }
  if (s.stage === 'done' || over) record(over);
  controls();
  log();
  toEnd();
  if (written) write(boxes, [$('answers'), $('report'), ...(s.stage === 'confirming' && !s.choices ? [$('chat').lastElementChild] : [])]);
  if (!over && lands) slide(lands, was);
  aloud = (over ? [fresh.querySelector('h2').textContent + '.'] : []).concat(s.messages,
    s.stage === 'confirming' && !s.choices ? s.summary.map(r => `${r.label}: ${r.shown}.`) : []);
  say();
}

// Numbers to press on the emergency screen. Only an icon and the number, so there is nothing to translate.
function calls(numbers) {
  const box = el('div', 'calls');
  numbers.forEach(n => {
    const a = el('a');
    a.href = 'tel:' + n;
    a.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${PHONE}"/></svg>`;
    a.append(n);
    box.append(a);
  });
  return box;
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

// The record for the care team, in English. It is shown with plain labels, and what is saved stays the same.
const LABELS = {mood: 'Mood', pain: 'Pain', sleep_hours: 'Sleep', symptoms: 'Symptoms', confirmed: 'Confirmed'};
const label = k => LABELS[k] || (k[0].toUpperCase() + k.slice(1)).replaceAll('_', ' ');
function shown(k, v) {
  if (k === 'sleep_hours' && v !== '') return `${v} ${v === 1 ? 'hour' : 'hours'}`;
  if (k === 'pain' && v !== '') return `${v} out of 10`;
  if (v !== '') return String(v);
  const said = state.patient_words[k], row = state.summary.find(r => r.key === k);
  if (row && said && row.shown === T('None')) return 'None';  // the patient said there was nothing
  return said && said !== '(no clear answer)' ? 'Skipped' : 'Not answered';
}
function record(over) {  // over: an emergency, so it is folded away under the 911 message
  const box = el(over ? 'details' : 'div', 'record');
  const when = new Date(state.finished_at || state.started_at).toLocaleString('en-US', {dateStyle: 'medium', timeStyle: 'short'});
  box.append(el(over ? 'summary' : 'h2', '', 'Record for the care team'), el('p', 'who', `${state.patient === 'Guest' ? 'Guest' : `Patient ${state.name ? `${state.name} (${state.patient})` : state.patient}`}, ${when}${state.language === 'English' ? '' : ', chat in ' + state.language}`));
  if (state.look_first.length && !over) box.append(el('p', 'first', 'Look at first: ' + state.look_first.join(', ')));
  const list = el('dl');
  const english = state.english_by_ai || {};
  const row = (k, v, said, en) => {
    const r = el('div'), cell = el('dd', '', v);
    if (said && ![v, '(pressed Skip)', `(picked ${v})`].includes(said)) cell.append(el('small', '', said.startsWith('(') ? said : `“${said}”`.replace(/ \(meant “(.*)”\)”$/, '” (meant “$1”)')));
    if (en) cell.append(el('small', '', `English, translated by AI: ${en}`));
    r.append(el('dt', '', k), cell);
    list.append(r);
  };
  Object.entries(state.record).forEach(([k, v]) => {
    const text = shown(k, v);
    if (!over || v !== '' || text === 'None') row(label(k), text, state.patient_words[k], english[k]);
  });
  state.extras.forEach(x => row(x.label, x.text, '', english[x.key]));
  if (state.stop) row('Stopped by', `“${state.stop.patient_words}”`);
  state.for_care_team.forEach((q, i) => row('Patient asks', `“${q}”`, '', (english.for_care_team || [])[i]));
  box.append(list);
  if (!state.saved) box.append(el('p', 'who', 'Guest check-in: shown here only, not saved.'));
  $('report').replaceChildren(box);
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
    const b = button(String(n), () => choose(q, n));
    b.style.setProperty('--deep', Math.round(6 + share * 36) + '%');
    b.setAttribute('aria-label', `${n} ${q.unit || ''}`.trim());
    box.append(b);
  }
  return box;
}

// Sleep: press less or more, or move the slider.
function hours(q) {
  const box = el('div', 'hours'), row = el('div', 'row'), out = el('output', 'unset', T('Press − or +, or move the slider'));
  const bar = el('input', 'unset');
  Object.assign(bar, {type: 'range', min: q.min, max: q.max, step: q.slider.step});
  bar.value = q.slider.start ?? (q.min + q.max) / 2;
  bar.setAttribute('aria-label', q.label);
  const words = () => `${Number(bar.value)} ${q.unit || ''}`.trim();
  const use = button(T('Use this answer'), () => choose(q, Number(bar.value)), 'main');
  use.disabled = true;  // nothing is chosen until the patient touches it
  const moved = () => {
    out.className = bar.className = '';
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
  box.classList.toggle('pinned', state.stage === 'done');
  $('form').hidden = over;
  $('text').hidden = state.secret;
  $('secret').hidden = !state.secret;
  $('talk').hidden = !Speech || state.secret;
  if (over) pick.append(button(T('Start a new check-in'), () => start(), state.stage === 'done' ? 'main' : ''));
  else if (state.choices) state.choices.forEach((w, i) => pick.append(reply(w, i || state.secret || state.stage === 'name' ? '' : 'main')));
  else if (state.stage === 'confirming') pick.append(button(T("Yes, that's right"), () => act(id + '/reply', {text: T('Yes')}, T('Yes')), 'main'));
  else {
    if (q.words) box.append(faces(q));
    else if (q.slider && state.show_picker) box.append(q.whole && q.max - q.min <= 10 ? ruler(q) : hours(q));
    if (q.none) pick.append(reply(q.none));
  }
  if (state.stage === 'asking' && !q.extra) {
    aside.append(button(T('Skip this question'), () => act(id + '/skip', {}, T('Skip')), 'quiet'));
  }
  if (!over && state.can_go_back) aside.prepend(button(T('Go back'), () => act(id + '/back', {}, T('Go back')), 'quiet'));
  if (pick.children.length) box.append(pick);
  if (aside.children.length) box.append(aside);
  hearAgain();
  settle();
  progress();
}
// Added or removed by itself when the setting changes, so an answer being picked is not lost.
function hearAgain() {
  const old = $('answers').querySelector('.hear'), wanted = prefs.aloud && window.speechSynthesis;
  if (old && !wanted) old.remove();
  if (old || !wanted) return;
  let aside = $('answers').querySelector('.aside');
  if (!aside) $('answers').append(aside = el('div', 'aside'));
  aside.append(button(T('Hear it again'), () => { if (!ear) say(); }, 'quiet hear'));
}

function progress() {
  const {at, of} = state.progress;
  $('step').textContent = T(state.signing_in ? 'Sign in' : {asking: 'Question {at} of {of}', confirming: 'Check your answers', done: 'Finished', stopped: 'Stopped'}[state.stage])
    .replace('{at}', at + 1).replace('{of}', of);
  $('bar').firstElementChild.style.width = (state.signing_in || state.stage === 'stopped' ? 0 : state.stage === 'asking' ? at / of : 1) * 100 + '%';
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
$('easy').onclose = () => { if (state && !busy) hearAgain(); grow(); toEnd(); };
$('easier').onclick = () => { settle(); $('easy').showModal(); };

// Reading aloud uses the browser's own voice.
let aloud = [];
function quiet() { if (window.speechSynthesis) speechSynthesis.cancel(); }
function say() {
  if (!prefs.aloud || !window.speechSynthesis || !state) return;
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
function settle(ms = 600) { steadyAt = Math.max(steadyAt, performance.now() + ms); }
addEventListener('click', e => {
  if (e.detail && (early || performance.now() < steadyAt) && e.target.closest('#answers button, .sum button, .stop a, footer button, dialog button')) {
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
const PHONE = 'M6.600 10.800c1.400 2.800 3.800 5.100 6.600 6.600l2.200-2.200c.3-.3.7-.4 1-.2 1.100.4 2.300.6 3.600.6.600 0 1 .4 1 1V20c0 .6-.4 1-1 1C10.600 21 3 13.400 3 4c0-.6.4-1 1-1h3.500c.6 0 1 .4 1 1 0 1.200.2 2.400.6 3.600.1.300 0 .700-.2 1z';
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

// The languages load once. If that fails, they are fetched again with the next try to start.
async function loadLanguages() {
  if (langs.en) return;
  try {
    const r = await fetch('/api/languages', {signal: patience(12000)}), all = await r.json();
    if (!r.ok) throw new Error('HTTP ' + r.status);
    langs = all;
    $('lang').replaceChildren(...Object.entries(all).map(([code, l]) => { const o = el('option', '', l.name); o.value = code; o.lang = code; return o; }));
    paint();
  } catch (e) { /* the check-in still works in English */ }
  $('langs').hidden = !langs.en;
}

async function start(keep) {  // keep: words typed before the first question was there
  hush();
  quiet();
  finish();
  if (sliding) sliding.cancel();
  const mine_run = ++run;
  busy = true;
  $('send').disabled = true;
  $('answers').replaceChildren();
  $('answers').classList.remove('pinned');
  $('chat').style.minHeight = '';
  $('scroll').classList.add('first');
  $('report').replaceChildren();
  state = id = null;
  $('step').textContent = '';
  $('bar').firstElementChild.style.width = 0;
  $('form').hidden = false;
  unsent = [];
  if (!keep) type('');
  $('secret').value = '';
  $('secret').hidden = true;
  $('text').hidden = false;
  $('talk').hidden = !Speech;
  const wait = firstShape, least = pause(pace('--wait-least'));
  if ($('chat').firstElementChild !== wait) $('chat').replaceChildren(wait);
  wait.lastElementChild.textContent = T('Reading your answer');
  toEnd();
  try {
    loadLanguages();  // not waited for: the first question can be shown without it
    const s = await call('start', {patient: $('patient').value, lang});
    await least;
    if (mine_run !== run) return;
    swears = new RegExp(s.swears, 'gi');
    show(s, wait);
    if (!s.ai_ready) $('hint').textContent = 'Setup needed: no AI key was found, so typed replies can’t be read yet. See README.md.';
  } catch (e) {
    await least;
    if (mine_run !== run) return;
    wait.replaceWith(bot(T('The check-in could not start. Please try again.'), true));
    $('chat').lastChild.classList.add('now');
    onlyStart(T('Try again'), true);
  }
  busy = false;
  $('send').disabled = false;
}

$('form').onsubmit = e => {
  e.preventDefault();
  if (busy || !state) return;
  const secret = state.secret, box = $(secret ? 'secret' : 'text'), t = box.value.trim();
  if (!t) { box.focus(); return; }  // Send with nothing typed shows where to type
  // If a password was typed after the ID, show only the ID.
  const typedId = state.signing_in && t.match(/\bp?[\s-]*\d{4}\b/i);
  const said = t === spoken.text ? spoken.heard : [];  // if they fixed the words, trust what they typed
  type('');
  act(id + '/reply', {text: t, heard: said}, typedId ? typedId[0].trim() : t, {secret, typed: true});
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
  if (!id || !state.log.length && !unsent.length) { lang = code; paint(); start(); return; }  // nothing said yet, so begin again in it
  act(id + '/language', {lang: code}).then(() => { if (lang !== code) $('lang').value = lang; });
};
start(true);
