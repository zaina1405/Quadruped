const $ = id => document.getElementById(id);
const geo = await (await fetch('geometry')).json();
const bend = geo.knee_bend_sign;                       // the page shows knee bend as a positive number
const shown = (name, deg) => name === 'knee' ? deg * bend : deg;
const round = n => Math.round(n) || 0;                 // no "-0"

let state = null, tab = null, picked = 'abd', askLive = false, widePulse = false;
const hornOn = {}, typed = {}, direction = {};         // setup answers not yet sent, by joint

function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k in el) el[k] = v;
    else el.setAttribute(k, v);
  }
  el.append(...kids.flat().filter(k => k != null && k !== false));
  return el;
}

// ---- talking to the Pi ----
async function send(cmd, args = {}) {
  try {
    const r = await fetch('cmd/' + cmd, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(args) });
    if (r.ok) return true;
    toast((await r.json()).error);
  } catch { toast("Can't reach the Pi."); }
  return false;
}

// For sliders and dragging: one request at a time, always finishing on the newest value.
const queue = {};
async function sendLatest(cmd, args) {
  const q = queue[cmd] ??= {};
  q.next = args;
  if (q.busy) return;
  q.busy = true;
  while (q.next) {
    const a = q.next;
    q.next = null;
    await send(cmd, a);
  }
  q.busy = false;
}

let toastTimer;
function toast(text) {
  $('toast').textContent = text[0].toUpperCase() + text.slice(1);
  $('toast').classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $('toast').classList.remove('show'), 4500);
}

const releaseAll = () => { askLive = false; send('release'); };
$('release').onclick = releaseAll;
addEventListener('keydown', e => { if (e.key === 'Escape') releaseAll(); });
setInterval(() => fetch('cmd/ping', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => {}), 1000);

// ---- 3D ----
let view = null;
try {
  const { Leg3D } = await import('./leg3d.js');
  view = new Leg3D($('scene'), geo, (x, y, z) => sendLatest('set_foot', { x, y, z }));
} catch (e) {
  console.error(e);
  $('hint').textContent = "This browser can't show the 3D view. The controls still work.";
}

// ---- tabs ----
function showTab(name) {
  tab = name;
  for (const b of document.querySelectorAll('[data-tab]')) b.setAttribute('aria-selected', b.dataset.tab === name);
  $('setup').hidden = name !== 'setup';
  $('drive').hidden = name !== 'drive';
}
for (const b of document.querySelectorAll('[data-tab]')) b.onclick = () => showTab(b.dataset.tab);

// ---- setup ----
const GUIDE = {
  abd: {
    off: 'Unscrew the horn from the abduction servo and pull it off the shaft, so the servo can turn without moving the leg.',
    fit: 'Hold the leg so it hangs straight down, seen from the front. Push the horn on in that position and screw it down.',
    ask: 'Lean from vertical, seen from the front. 0 is straight down, plus is away from the body.',
    plus: 'Away from the body', minus: 'Toward the body',
  },
  hip: {
    off: 'Unscrew the horn from the hip servo and pull it off the shaft, so the servo can turn without moving the leg.',
    fit: 'Hold the thigh about 45° forward (forward is the side the knee points to). Push the horn on in that position and screw it down.',
    ask: 'Thigh angle from straight down. Plus is forward, the side the knee points to.',
    plus: 'Forward', minus: 'Backward',
  },
  knee: {
    off: 'Unscrew the horn from the knee servo and pull it off the shaft. Leave the pushrod attached to the horn.',
    fit: 'Bend the knee to a right angle. Push the horn on in that position and screw it down.',
    ask: 'Knee bend. 0 is a straight leg, 90 is a right angle. Measure the thigh and the shank with your phone and take the difference.',
    plus: 'It straightens', minus: 'It bends more',
  },
};

function jogger(name) {
  const step = d => h('button', { onclick: () => send('jog', { joint: name, delta: d, wide: widePulse }), 'aria-label': `Move pulse by ${d} microseconds` }, (d > 0 ? '+' : '−') + Math.abs(d));
  return h('div', { className: 'stack' },
    h('div', { className: 'jog' }, [-50, -15, -5, 5, 15, 50].map(step)),
    h('p', { className: 'pulse small soft', id: 'pulse' }),
    h('label', { className: 'pick small' },
      h('input', { type: 'checkbox', checked: widePulse, onchange: e => { widePulse = e.target.checked; } }),
      'Allow the full 500 to 2500 µs range'));
}

function setupStep(j) {
  if (j.calibrated) return 5;
  if (j.hasRef) return 4;
  if (!j.powered) return 1;
  return hornOn[j.name] ? 3 : 2;
}

function renderSetup() {
  const j = state.joints.find(j => j.name === picked), guide = GUIDE[picked], step = setupStep(j);
  const again = () => { hornOn[picked] = false; delete typed[picked]; delete direction[picked]; widePulse = false; };

  const bodies = {
    1: () => {
      const go = h('button', { className: 'power', disabled: true, onclick: () => { again(); send('power_joint', { joint: picked, center: true }); } }, 'Power and centre it');
      return [
        h('p', {}, guide.off),
        h('div', { className: 'row' }, h('label', { htmlFor: 'channel' }, 'Plugged into channel'),
          h('select', { id: 'channel', onchange: e => send('set_channel', { joint: picked, channel: +e.target.value }).then(() => { lastSetup = null; }) },
            [...Array(16).keys()].map(c => h('option', { value: c, selected: c === j.channel }, String(c))))),
        h('label', { className: 'pick' }, h('input', { type: 'checkbox', onchange: e => { go.disabled = !e.target.checked || !state.connected; } }), 'The horn is off and nothing can catch'),
        h('div', { className: 'row' }, go),
        h('p', { className: 'small soft' }, 'The shaft will turn quickly and stop at the middle of its 300° travel.'),
      ];
    },
    2: () => [
      h('p', {}, 'Did the shaft stop by itself? If it keeps spinning, the servo is in continuous mode. Release it and switch it to standard mode with the Studica programmer.'),
      h('p', {}, guide.fit),
      h('div', { className: 'row' }, h('button', { className: 'main', onclick: () => { hornOn[picked] = true; } }, 'The horn is on')),
    ],
    3: () => {
      typed[picked] ??= round(shown(picked, j.ref));
      const pick = d => h('label', { className: 'pick' },
        h('input', { type: 'radio', name: 'dir', checked: direction[picked] === d, onchange: () => { direction[picked] = d; save.disabled = false; } }), d > 0 ? guide.plus : guide.minus);
      const save = h('button', { className: 'main', disabled: !direction[picked], onclick: () => {
        const v = typed[picked];
        if (!Number.isFinite(v)) return toast('Type the angle first.');
        send('set_reference', { joint: picked, angle: picked === 'knee' ? v * bend : v, dir: direction[picked] });
      } }, 'Save angle');
      return [
        h('p', {}, 'Nudge the servo a little. Which way does the leg go when you press plus?'),
        jogger(picked),
        h('fieldset', {}, h('legend', {}, 'Plus moves the leg'), pick(1), pick(-1)),
        h('div', { className: 'row' }, h('label', { htmlFor: 'angle' }, 'Angle right now'),
          h('input', { id: 'angle', type: 'number', step: 'any', value: typed[picked], oninput: e => { typed[picked] = e.target.valueAsNumber; } }), '°'),
        h('p', { className: 'small soft' }, guide.ask + ' The leg on screen follows what you type, so match it to the real one.'),
        h('div', { className: 'row' }, save),
      ];
    },
    4: () => j.powered ? [
      h('p', {}, 'Walk it to each end of its travel. Stop just before anything touches or the servo starts to buzz, then mark it.'),
      jogger(picked),
      h('div', { className: 'row' },
        h('button', { className: j.min == null ? 'main' : '', onclick: () => send('mark_limit', { joint: picked, end: 'min' }) }, j.min == null ? 'Mark − end' : `− end: ${round(j.min)} µs`),
        h('button', { className: j.max == null ? 'main' : '', onclick: () => send('mark_limit', { joint: picked, end: 'max' }) }, j.max == null ? 'Mark + end' : `+ end: ${round(j.max)} µs`)),
    ] : [
      h('p', {}, 'This servo is off. When you power it, it snaps back to where it was, so hold the leg near that position and keep your fingers clear.'),
      h('div', { className: 'row' }, h('button', { className: 'power', disabled: !state.connected, onclick: () => send('power_joint', { joint: picked }) }, 'Power it again')),
    ],
  };
  const titles = ['Centre the servo', 'Refit the horn', 'Tell the app the angle', 'Mark the ends'];

  $('setup').replaceChildren(
    h('div', { className: 'joints' }, state.joints.map(o => h('button', { 'aria-pressed': o.name === picked, onclick: () => { picked = o.name; } },
      o.label, h('span', { className: 'small ' + (o.powered ? 'on' : o.calibrated ? 'done' : 'soft') }, o.powered ? 'Powered' : o.calibrated ? 'Done' : 'Not set')))),
    step === 5
      ? h('div', { className: 'stack' },
        h('h2', {}, `${j.label} is set`),
        h('p', {}, `Range ${rangeText(j)}, from ${round(j.min)} to ${round(j.max)} µs on channel ${j.channel}.`),
        state.ready ? h('div', { className: 'row' }, h('button', { className: 'main', onclick: () => showTab('drive') }, 'Go to Drive')) : h('p', { className: 'soft' }, 'Pick the next joint above.'),
        h('div', { className: 'row' }, h('button', { onclick: () => { again(); hornOn[picked] = j.powered; send('reset_joint', { joint: picked }); } }, 'Redo setup')))
      : h('ol', { className: 'steps' }, titles.map((t, i) => h('li', { className: i + 1 < step ? 'past' : i + 1 > step ? 'todo' : '' },
        h('h2', {}, `${i + 1}. ${t}`), i + 1 === step && bodies[step]()))),
    step > 1 && step < 5 ? h('div', { className: 'row' }, h('button', { onclick: () => { again(); const joint = picked; send('release', { joint }).then(() => send('reset_joint', { joint })); } }, 'Start this servo over')) : '',
  );
}

const ends = j => j.limits.map(a => shown(j.name, a)).sort((a, b) => a - b);
const rangeText = j => ends(j).map(a => round(a) + '°').join(' to ');

// ---- drive ----
const held = new Set();                                // sliders under the user's finger
function slider(id, label, onInput) {
  const input = h('input', { type: 'range', step: 'any', id });
  const out = h('output', { htmlFor: id });
  const lo = h('span'), hi = h('span');
  input.addEventListener('pointerdown', () => held.add(id));
  for (const t of ['pointerup', 'pointercancel', 'change', 'blur']) input.addEventListener(t, () => held.delete(id));
  input.addEventListener('input', () => onInput(+input.value));
  const el = h('div', { className: 'slider' }, h('label', { htmlFor: id }, label), out, input, h('div', { className: 'ends small soft' }, lo, hi));
  return {
    el,
    set(min, max, value, unit, reading = value) {
      if (+input.min !== min) input.min = min;
      if (+input.max !== max) input.max = max;
      input.step = 'any';
      if (!held.has(id)) input.value = value;
      out.textContent = round(reading) + unit;
      lo.textContent = round(min) + unit;
      hi.textContent = round(max) + unit;
    },
  };
}

const jointSliders = {}, footSliders = [];
const liveBox = h('div', { className: 'live stack' });
const moveBox = h('div', { className: 'moves' });
const stopBtn = h('button', { onclick: () => send('stop') }, 'Stop move');
const tempoOut = h('output');
const tempo = h('input', { type: 'range', id: 'tempo', min: 0.25, max: 1.5, step: 0.05, value: 1, oninput: e => { sendLatest('set_tempo', { value: +e.target.value }); } });
tempo.addEventListener('pointerdown', () => held.add('tempo'));
tempo.addEventListener('change', () => held.delete('tempo'));

function buildDrive() {
  const foot = [['Forward', -100, 100], ['Outward', -70, 70], ['Height', -180, -60]];
  foot.forEach(([label], i) => footSliders.push(slider('foot' + i, label, v => {
    const p = footGoal = footGoal.with(i, v);
    sendLatest('set_foot', { x: p[0], y: p[1], z: p[2] });
  })));
  footSliders.ranges = foot.map(f => f.slice(1));
  for (const j of state.joints) {
    jointSliders[j.name] = slider('j-' + j.name, j.name === 'knee' ? 'Knee bend' : j.label, v => sendLatest('set_angle', { joint: j.name, angle: j.name === 'knee' ? v * bend : v }));
  }
  $('drive').append(liveBox,
    h('section', { className: 'stack' }, h('div', { className: 'row', style: 'justify-content:space-between' }, h('h2', {}, 'Moves'),
      h('div', { className: 'row' }, stopBtn, h('button', { onclick: () => send('home') }, 'Stand'))), moveBox,
      h('div', { className: 'slider' }, h('label', { htmlFor: 'tempo' }, 'Tempo'), tempoOut, tempo)),
    h('section', { className: 'stack' }, h('h2', {}, 'Joints'), Object.values(jointSliders).map(s => s.el)),
    h('section', { className: 'stack' }, h('h2', {}, 'Foot position'), footSliders.map(s => s.el)));
}

function renderLive() {
  const partly = !state.live && state.joints.some(j => j.powered);
  let kids;
  if (state.live) {
    kids = [h('p', {}, h('b', {}, state.sim ? 'Pretend servos are powered.' : 'The real leg is following.')), h('p', { className: 'soft small' }, 'Release lets it go limp. If it keeps fighting something, cut the servo supply.')];
  } else if (!state.ready) {
    kids = [h('p', {}, h('b', {}, 'Screen only. '), 'Everything here moves the model. Finish Setup to drive the real leg.'), partly && h('p', {}, 'Release the servos to use the model.')];
  } else if (!askLive) {
    kids = [h('p', {}, h('b', {}, 'Screen only. '), 'The real servos are off.'),
      h('div', { className: 'row' }, h('button', { className: 'power', disabled: !state.connected, onclick: () => { askLive = true; send('show_start'); } }, 'Go live'))];
  } else {
    kids = [h('p', {}, 'The real leg will snap to the pose on screen at full speed. Move it close to that pose by hand, then get your fingers clear.'),
      h('div', { className: 'row' }, h('button', { className: 'power', onclick: () => { askLive = false; send('go_live'); } }, 'Power all three'),
        h('button', { onclick: () => { askLive = false; } }, 'Not yet'))];
  }
  liveBox.replaceChildren(...kids.filter(Boolean));
}

function renderMoves() {
  moveBox.replaceChildren(...state.moves.map(m => h('button', {
    className: state.move?.key === m.key ? 'playing' : '', disabled: !m.ok, onclick: () => { askLive = false; send('play', { move: m.key }); },
  }, h('b', {}, m.label), h('span', { className: 'small soft' }, m.ok ? m.desc + (m.scale < 1 ? `, at ${round(m.scale * 100)}% size to fit` : '') : 'Out of range: ' + m.why))));
  stopBtn.disabled = !state.move;
}

let footGoal = [0, 0, -130];
function updateDrive() {
  for (const j of state.joints) {
    const [lo, hi] = ends(j);
    jointSliders[j.name].set(lo, hi, shown(j.name, j.target), '°', shown(j.name, j.angle));
  }
  if (![...held].some(k => k.startsWith('foot')) && !queue.set_foot?.busy) footGoal = [...state.foot];
  footSliders.forEach((s, i) => s.set(...footSliders.ranges[i], state.foot[i], ' mm'));
  if (!held.has('tempo')) tempo.value = state.tempo;
  const cap = state.moves.find(m => m.key === state.move?.key)?.maxTempo ?? Infinity;
  tempoOut.textContent = Math.min(state.tempo, cap).toFixed(2) + '×' + (state.tempo > cap ? ' (servo speed limit)' : '');
}

// ---- every update from the Pi ----
let lastSetup, lastLive, lastMoves, lastPower, shownPose = null;
const changed = (a, b) => JSON.stringify(a) !== b;

function update(s) {
  state = s;
  if (!tab) { buildDrive(); showTab(s.ready || s.sim ? 'drive' : 'setup'); picked = s.joints.find(j => !j.calibrated)?.name ?? 'abd'; }
  drawPage();
}

function drawPage() {
  const s = state, on = s.joints.filter(j => j.powered);
  const setupKey = [picked, hornOn[picked], s.connected, s.ready, s.joints.map(j => [j.powered, j.calibrated, j.hasRef, j.min, j.max, j.channel])];
  if (changed(setupKey, lastSetup)) { lastSetup = JSON.stringify(setupKey); renderSetup(); }
  const liveKey = [s.live, s.ready, askLive, s.connected, on.length];
  if (changed(liveKey, lastLive)) { lastLive = JSON.stringify(liveKey); renderLive(); }
  const movesKey = [s.moves, s.move];
  if (changed(movesKey, lastMoves)) { lastMoves = JSON.stringify(movesKey); renderMoves(); }
  updateDrive();
  const pj = s.joints.find(j => j.name === picked);
  if ($('pulse')) $('pulse').textContent = `Pulse ${round(pj.us)} µs` + (pj.moving ? ', moving' : '') + '. 5 µs is about 0.75° at the servo.';

  $('release').hidden = !on.length;
  $('status').className = !s.connected ? 'bad' : on.length ? 'hot' : '';
  const where = s.sim ? 'Simulation' : 'Servo board';
  $('status').textContent = !s.connected ? 'No servo board' : on.length ? `${where}: ${on.length === 3 ? 'all servos' : on.map(j => j.label.toLowerCase()).join(', ')} powered` : `${where}: servos off`;
  const text = s.fault || s.notice;
  $('banner').hidden = !text;
  $('banner').className = s.fault ? '' : 'info';
  if (text) {
    $('banner').firstElementChild.textContent = text;
    $('banner').lastElementChild.textContent = s.fault ? 'Reconnect' : 'OK';
    $('banner').lastElementChild.onclick = () => send(s.fault ? 'connect' : 'dismiss');
  }

  $('readout').replaceChildren(...[
    ['Foot', `${s.foot.map(round).join(', ')} mm`],
    ['Knee servo', `${round(s.horn)}°`],
    ['Knee per servo degree', s.ratio.toFixed(2) + '°'],
  ].map(([k, v]) => h('div', {}, h('dt', {}, k), h('dd', {}, v))));

  if (!view) return;
  const typing = tab === 'setup' && setupStep(pj) === 3 && Number.isFinite(typed[picked]);
  shownPose = s.joints.map(j => typing && j.name === picked ? shown(j.name, typed[picked]) : j.angle);
  view.addTrail(s.foot);
  const power = Object.fromEntries(s.joints.map(j => [j.name, j.powered]));
  if (changed(power, lastPower)) { lastPower = JSON.stringify(power); view.setPower(power); }
}

// Updates come at 25 Hz; ease between them so motion looks smooth.
let drawn = null;
(function animate() {
  if (shownPose && view) {
    drawn = drawn ? drawn.map((a, i) => Math.abs(shownPose[i] - a) < 0.02 ? shownPose[i] : a + (shownPose[i] - a) * 0.35) : shownPose;
    view.setPose(drawn);
  }
  requestAnimationFrame(animate);
})();

const events = new EventSource('events');
events.onmessage = e => update(JSON.parse(e.data));
events.onerror = () => {
  $('status').className = 'bad';
  $('status').textContent = 'Lost contact with the Pi. Cut the servo supply if the leg needs to stop.';
};
