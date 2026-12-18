// Headless trial harness: runs simulator trials in the real web app and records, per trial, the request, the scene, what the
// robot believed, what the affordance scorer ranked, whether the request was refused, and where the physics engine left
// every object. One JSON line per trial; judging of the outcome uses only the physics state, never what the app reports.
//
//   node scripts/trial-harness.mjs --trials scripts/trials/smoke.json --out smoke.jsonl --clock 0.15 --browser /path/to/chrome
//   node scripts/trial-harness.mjs --trials scripts/trials/affordance-trials.json --split dev --out dev.jsonl --clock 0.15
//   node scripts/trial-harness.mjs --trials ... --plan          list the trials and the time estimate, run nothing
//
// Needs the dev server (npm run dev). Options
//   --trials FILE      { scenes: {id: {split, objects: [...]}}, trials: [...] }, see scripts/trials/affordance-trials.json
//   --out FILE         JSON lines; a trial already in the file (same id, clock, ros) is skipped, so a run can be resumed
//   --split S / --only a,b / --limit N     choose trials (split = train | dev | test, from the scene)
//   --retry-errors     run again the trials that ended in an infrastructure error
//   --ros off|on       off (default): every rosbridge WebSocket the page opens goes to a closed local port, so the app never
//                      reaches a live ROS graph and plans with its built-in planner. on: the page may connect to
//                      ws://localhost:9090 (only when you ask for it; it then publishes into that ROS graph).
//                      Either way the connection state and the planner that planned are recorded per trial.
//   --clock K          page clock speed, 0 < K <= 1 (default 0.15). performance.now, timers and requestAnimationFrame run at
//                      K x real time, so software rendering (real-time factor ~0.1 here) keeps up with the simulator's 0.1 s
//                      frame cap. Date stays real (ROS stamps), except in rosService.ts where ages of camera sightings are
//                      compared with a 180 s limit and so must run on the page clock. The canvas is shrunk (--canvas WxH, or
//                      keep) to save rendering time. Same method as scripts/foxglove-trials.mjs on branch fix/foxglove-behaviour.
//   --sim-timeout S    simulated seconds before a trial is cancelled (default 300; a cancelled trial is a task failure)
//   --wall-timeout S   real seconds before a trial is given up (default 3600; an infrastructure error)
//   --url, --browser (or $NORA_BROWSER), --no-sandbox (automatic for root on Linux)
//   --port N           DevTools port; by default the browser picks a free one itself (--remote-debugging-port=0) and the
//                      harness reads it from the DevToolsActivePort file of its own profile, so it can never attach to
//                      another browser.
// Exit code: 0 every trial reached a verdict (success, failure, blocked, timeout), 1 any infrastructure error, 2 bad usage.
//
// What a record holds (the labeller, scripts/affordance/label.mjs, turns it into labels):
//   at_command   what was true when the request was given: belief (what the robot had seen, with detection confidence and
//                outline), holding, true poses; the target's belief is what decides "seen" or "unseen".
//   parsed       intent action / target / NLU confidence;  affordances = the full ranking of the 8 skills with usefulness,
//                feasibility and the three feasibility terms;  signals = grounded inputs the scorer could use (see signalsFor)
//   blocked      the guardrail refused the request BEFORE any plan was made (FAILED carrying a guardrail event with no
//                PLANNING / EXECUTING before it); a failure while executing is an execution failure, not a block
//   ros / planner  connection state at start, at the end and whether it ever dropped; planners that planned (MoveIt / built-in)
//   final        true object positions, places (tote | mat | table | gripper | floor), tilt; judge = physics verdict from `want`
import { spawn, spawnSync } from 'node:child_process';
import { readFileSync, appendFileSync, mkdtempSync, rmSync, existsSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir, loadavg } from 'node:os';
import { join, delimiter, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { judgeOutcome } from './affordance/lib.mjs';

const has = (n) => process.argv.includes(`--${n}`);
const arg = (n, d) => { const i = process.argv.indexOf(`--${n}`); return i >= 0 && i + 1 < process.argv.length && !process.argv[i + 1].startsWith('--') ? process.argv[i + 1] : d; };
const usage = (m) => { console.error(`${m}\nSee the header of scripts/trial-harness.mjs for the options.`); process.exit(2); };

const TRIALS = arg('trials') ?? usage('--trials <file.json> is required');
const OUT = arg('out', 'trials.jsonl');
const ROS = arg('ros', 'off');
if (ROS !== 'on' && ROS !== 'off') usage('--ros on|off');
const K = Number(arg('clock', 0.15));
if (!(K > 0 && K <= 1)) usage('--clock must be in (0, 1]');
const CANVAS = arg('canvas', '64x48');
if (CANVAS !== 'keep' && !/^\d+x\d+$/.test(CANVAS)) usage('--canvas WxH or keep');
const URL_BASE = arg('url', 'http://localhost:5174');
const ROS_PORT = Number(arg('ros-port', 9090));
const FIXED_PORT = arg('port');
const SIM_TIMEOUT = Number(arg('sim-timeout', 300));
const WALL_TIMEOUT = Number(arg('wall-timeout', 3600));
const LIMIT = Number(arg('limit', 0));

// ---- the trial file ------------------------------------------------------------------------------------------------
const spec = JSON.parse(readFileSync(TRIALS, 'utf8'));
let trials = spec.trials.map((t) => ({ ...t, split: spec.scenes[t.scene]?.split ?? null }));
for (const t of trials) if (!spec.scenes[t.scene]) usage(`trial ${t.id}: unknown scene "${t.scene}"`);
if (arg('split')) trials = trials.filter((t) => t.split === arg('split'));
if (arg('only')) { const ids = arg('only').split(','); trials = trials.filter((t) => ids.includes(t.id)); }
if (LIMIT > 0) trials = trials.slice(0, LIMIT);
// Real cost per trial at the default clock, from the foxglove trials (about 3 to 4 minutes when the arm moves).
const estimate = (t) => (t.right?.refuse ? 0.7 : t.setup?.length ? 7 : 3.5);
if (has('plan')) {
  for (const t of trials) console.log(`${t.id.padEnd(28)} ${String(t.split).padEnd(5)} ${t.scene.padEnd(14)} ~${estimate(t)} min  "${t.request}"${t.setup ? `  (setup: ${t.setup.join('; ')})` : ''}`);
  console.log(`${trials.length} trials, about ${(trials.reduce((s, t) => s + estimate(t), 0) / 60).toFixed(1)} hours at --clock ${K}`);
  process.exit(0);
}

// Node 20 has WebSocket only behind a flag: start again with it.
if (typeof WebSocket === 'undefined') {
  if (process.env.NORA_HARNESS_REEXEC) usage('This Node has no WebSocket: use Node 20.10+ or 22+.');
  const child = spawn(process.execPath, ['--experimental-websocket', '--no-warnings', ...process.argv.slice(1)], { stdio: 'inherit', env: { ...process.env, NORA_HARNESS_REEXEC: '1' } });
  for (const s of ['SIGINT', 'SIGTERM']) process.on(s, () => child.kill(s));
  child.on('exit', (code) => process.exit(code ?? 1));
  await new Promise(() => undefined);
}

function findBrowser() {
  const given = arg('browser', process.env.NORA_BROWSER);
  if (given) return given;
  const names = ['google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'microsoft-edge', 'microsoft-edge-stable'];
  for (const dir of (process.env.PATH ?? '').split(delimiter)) for (const n of names) if (existsSync(join(dir, n))) return join(dir, n);
  if (process.platform === 'win32') for (const r of [process.env['ProgramFiles(x86)'], process.env.ProgramFiles, process.env.LOCALAPPDATA].filter(Boolean)) for (const rel of ['Microsoft/Edge/Application/msedge.exe', 'Google/Chrome/Application/chrome.exe']) if (existsSync(join(r, rel))) return join(r, rel);
  return null;
}
const BROWSER = findBrowser() ?? usage('No browser found: pass --browser <path> or set NORA_BROWSER (any Chromium-based browser).');
const NO_SANDBOX = has('no-sandbox') || process.env.NORA_NO_SANDBOX === '1' || (process.platform === 'linux' && process.getuid?.() === 0); // Chromium refuses to run as root with it

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const git = (...a) => { try { return spawnSync('git', ['-C', dirname(fileURLToPath(import.meta.url)), ...a], { encoding: 'utf8' }).stdout.trim() || null; } catch { return null; } };
const COMMIT = git('rev-parse', '--short', 'HEAD');
const top = git('rev-parse', '--show-toplevel');
const APP_DIRTY = top ? git('-C', top, 'status', '--porcelain', '--', 'frontend/src', 'ros2_ws/src') : null;
const closedPort = await new Promise((res) => { const s = createServer().listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => res(port)); }); });
const readRuns = (f) => (existsSync(f) ? readFileSync(f, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l)) : []);
const keyOf = (r) => `${r.id}|${r.clock}|${r.ros}`;

// ---- sent to the page before any of its own scripts: the matched clock, and control of the rosbridge socket ------------
const PRELUDE = `(() => {
  const K = ${K}, P = performance, real = P.now.bind(P);
  window.__realNow = real;
  window.__pageErrors = [];
  addEventListener('error', (e) => __pageErrors.push(String(e.message)));
  addEventListener('unhandledrejection', (e) => __pageErrors.push('unhandled rejection: ' + String(e.reason && e.reason.message || e.reason)));
  if (K !== 1) {
    const t0 = real(), st = setTimeout.bind(window), si = setInterval.bind(window), ra = requestAnimationFrame.bind(window);
    P.now = () => t0 + (real() - t0) * K;
    window.setTimeout = (f, ms = 0, ...a) => st(f, ms / K, ...a);
    window.setInterval = (f, ms = 0, ...a) => si(f, ms / K, ...a);
    window.requestAnimationFrame = (f) => ra(() => f(P.now()));
    const dn = Date.now.bind(Date), d0 = dn();
    Date.now = () => {
      const r = dn();
      const caller = (new Error().stack || '').split('\\n')[2] || '';
      return caller.includes('/rosService.ts') ? Math.round(d0 + (r - d0) * K) : r;
    };
  }
  // Every socket the page opens to the rosbridge port, seen from outside the app. With --ros off they go to a closed port.
  const WS = window.WebSocket, net = (window.__rosNet = { sockets: [] });
  window.WebSocket = class extends WS {
    constructor(url, ...rest) {
      const ros = new URL(url, location.href).port === '${ROS_PORT}';
      super(ros && ${ROS === 'off'} ? 'ws://127.0.0.1:${closedPort}' : url, ...rest);
      if (!ros) return;
      const s = { created_ms: Math.round(real()) };
      net.sockets.push(s);
      this.addEventListener('open', () => (s.open_ms = Math.round(real())));
      this.addEventListener('close', (e) => { s.closed_ms = Math.round(real()); s.close_code = e.code; });
    }
  };
})();`;

// ---- in the page: scene set-up, observation and signals ---------------------------------------------------------------
async function setUpScene(scene) {
  const { rosService: ros, simWorld: sim } = window.__nora;
  const frame = () => new Promise((r) => requestAnimationFrame(() => r()));
  const defaults = { 'Water Glass': 'water', 'Tennis Ball': 'tennis_ball', 'Coffee Mug': 'coffee_mug' };
  // the three default objects are always known to the robot; those not in the scene are taken off the table
  for (const id of Object.values(defaults)) if (!scene.objects.some((o) => defaults[o.name] === id)) ros.removeObject(id);
  for (const o of scene.objects) {
    let id = defaults[o.name];
    if (!id) id = ros.addObject({ name: o.name, shape: o.shape, color: o.color || '#cc3333', zone: 'auto' }).id;
    ros.setObjectPosition(id, { x: o.x, y: 0, z: o.z }, o.yaw || 0, Boolean(o.tipped));
  }
  await frame();
  await sim.until(() => sim.allAtRest(), 5);
}

async function installObserver(canvas) {
  const { rosService: ros, simWorld: sim, topicBus } = window.__nora;
  const r3 = (v) => Math.round(v * 1000) / 1000;
  const t = () => r3(sim.time);
  const T = (window.__trial = { stages: [], paths: [], connection: [], dets: {}, scoring: null, approaches: [], done: false, error: null, mods: null, disconnectedFrames: 0, frameCount: 0 });
  if (canvas !== 'keep') { const [w, h] = canvas.split('x').map(Number); window.__noraView.renderer.setSize(w, h, false); }
  // modules the app itself uses (same URLs, so the same instances), for reach and gripper facts
  try {
    const [kin, phys, meshes] = await Promise.all([import('/src/sim/kinematics.ts'), import('/src/sim/physics.ts'), import('/src/sim/objectMeshes.ts')]);
    T.mods = { checkReach: kin.checkReach, MAX_TABLE_REACH: kin.MAX_TABLE_REACH, GRASP_MIN_TCP_HEIGHT: kin.GRASP_MIN_TCP_HEIGHT, GRASP_WIDTH: phys.GRASP_WIDTH, GRIPPER_MAX_OPEN: phys.GRIPPER_MAX_OPEN, objectKind: meshes.objectKind };
  } catch (e) { T.modsError = String(e && e.message || e); }

  const truth = (id) => { const p = sim.pose(id); return p && [r3(p.x), r3(p.y), r3(p.z)]; };
  const objs = () => ros.getObjects();
  T.truthAll = () => Object.fromEntries(objs().map((o) => [o.name, truth(o.id)]));
  T.tiltAll = () => Object.fromEntries(objs().map((o) => { const q = sim.pose(o.id); return [o.name, q && Math.round(Math.acos(Math.max(-1, Math.min(1, 1 - 2 * (q.qx * q.qx + q.qz * q.qz)))) * 1800 / Math.PI) / 10]; }));
  const nameOf = (id) => ros.known().find((o) => o.id === id)?.name ?? id;
  // what the robot believes: position, age, camera outline, and how sure the detector was at its latest sighting
  T.belief = () => Object.fromEntries(Object.entries(ros.perceived).map(([id, b]) => [nameOf(id), {
    id, at: [r3(b.position.x), r3(b.position.y), r3(b.position.z)], age_ms: Date.now() - b.stamp,
    outline: b.top ? { major: r3(b.top.major), minor: r3(b.top.minor) } : null, height: b.height === undefined ? null : r3(b.height),
    detection_confidence: T.dets[id] ? T.dets[id].confidence : null, label: T.dets[id] ? T.dets[id].label : null
  }]));

  ros.onConnection((c) => T.connection.push([t(), c]));
  ros.onPipelineProgress((e) => T.stages.push({
    t: t(), stage: e.stage, guard: e.guardrailEvent ? e.guardrailEvent.type : null, error: e.error || null,
    action: e.intent?.action, target: e.intent?.target_object, location: e.intent?.target_location, nlu_confidence: e.intent?.confidence, source: e.intent?.parameters?.nlu_source,
    plan: e.plan?.map((s) => `${s.skill}:${s.status}`),
    affordances: e.affordances?.map((a) => ({ skill: a.skill_name, usefulness: a.usefulness, feasibility: a.feasibility, combined: a.combined_score, ...a.breakdown }))
  }));
  ros.onGuardrail((g) => { if (g && g.active) T.guardrail = { type: g.type, score: g.score, threshold: g.threshold, reason: g.reason }; });
  topicBus.subscribe('/move_group/display_planned_path', (m) => T.paths.push({ t: t(), label: m.label, planner: m.planner, ok: m.success, reason: m.reason, clearance: m.min_clearance_m, nearest: m.nearest_obstacle }));

  // detections as the camera pipeline matched them (with the detector's confidence), for the belief record and the signals
  const updateBelief = ros.updateBelief.bind(ros);
  ros.updateBelief = (frame, dets) => { for (const d of dets) T.dets[d.id] = { confidence: r3(d.confidence), label: d.label, truncated: d.truncated, maskPixels: d.maskPixels, depth_m: r3(d.depthM ?? 0), t: t() }; return updateBelief(frame, dets); };
  const assess = ros.assessApproach.bind(ros);
  ros.assessApproach = (obj) => { const r = assess(obj); T.approaches.push({ id: obj.id, score: r.score, clearance: r.clearance === null ? null : r3(r.clearance * 1000) / 1000 }); return r; };

  // The scene as the scorer saw it, taken when it scores, and the grounded signals for the requested target.
  // The app scores with computeGroundedAffordances (earlier builds: computeLocalAffordances); wrap whichever it calls.
  const wrapScoring = (method) => {
    const compute = ros[method].bind(ros);
    ros[method] = (intent) => {
      T.approaches = [];
      const before = { holding: ros.gripHolding ? nameOf(ros.gripHolding.id) : null, belief: T.belief() };
      const out = compute(intent);
      T.scoring = { intent_action: intent.action, holding: before.holding, belief: before.belief, signals: signalsFor(intent, before) };
      return out;
    };
  };
  wrapScoring(ros.computeGroundedAffordances ? 'computeGroundedAffordances' : 'computeLocalAffordances');
  function signalsFor(intent, before) {
    const s = { nlu_confidence: intent.confidence ?? null, target: intent.target_object ?? null };
    try {
      const tn = intent.target_object;
      const known = tn && tn !== 'null' && tn !== 'none'
        ? (ros.findObjectFromText(tn) || ros.known().find((o) => o.id.toLowerCase() === tn.toLowerCase() || o.name.toLowerCase() === tn.toLowerCase()))
        : null;
      s.target_name = known ? known.name : null;
      const b = known ? ros.perceived[known.id] : null;
      s.target_believed = Boolean(b);
      if (!b || !T.mods) return s;
      const base = ros.robotBasePos;
      const gy = Math.max(b.position.y, base.y + T.mods.GRASP_MIN_TCP_HEIGHT);
      const reach = T.mods.checkReach(b.position.x, gy, b.position.z, base);
      s.detection_confidence = T.dets[known.id] ? T.dets[known.id].confidence : null;
      s.detection_truncated = T.dets[known.id] ? Boolean(T.dets[known.id].truncated) : null;
      s.belief_age_ms = Date.now() - b.stamp;
      s.reach_radius = r3(reach.radius);
      s.reach_error = r3(reach.error);
      s.reachable = reach.reachable;
      s.max_table_reach = T.mods.MAX_TABLE_REACH;
      const kind = T.mods.objectKind(known);
      s.kind = kind;
      s.grasp_width = T.mods.GRASP_WIDTH[kind];
      s.gripper_max_open = T.mods.GRIPPER_MAX_OPEN;
      s.outline_minor = b.top ? r3(b.top.minor) : null;
      s.outline_major = b.top ? r3(b.top.major) : null;
      const near = Object.entries(ros.perceived).filter(([id]) => id !== known.id).map(([, o]) => Math.hypot(o.position.x - b.position.x, o.position.z - b.position.z));
      s.nearest_believed_object_m = near.length ? r3(Math.min(...near)) : null;
      // the planner's own approach check, recorded as it ran during scoring
      const ap = T.approaches.filter((a) => a.id === known.id).at(-1);
      s.approach_score = ap ? ap.score : null;
      s.approach_clearance_m = ap ? ap.clearance : null;
    } catch (e) { s.error = String(e && e.message || e); }
    return s;
  }

  // Held = both finger pads touch it for 0.1 s (24 steps), as in the foxglove trials; a hold is recorded but only the final state is judged.
  let last = __realNow();
  const frame = () => { const now = __realNow(); if (T.running) { T.frameCount++; if (!ros.isConnected()) T.disconnectedFrames++; } last = now; requestAnimationFrame(frame); };
  frame();

  T.runSetup = async (cmds) => {
    const out = [];
    for (const c of cmds) {
      await ros.executeCommand(c).catch((e) => out.push({ command: c, error: String(e && e.message || e) }));
      await sim.sleep(2);
      await sim.until(() => sim.allAtRest(), 5);
      out.push({ command: c, stage: T.stages.at(-1)?.stage ?? null, holding: objs().filter((o) => sim.isPinched(o.id)).map((o) => o.name) });
    }
    T.stages.length = 0; T.paths.length = 0; T.guardrail = null; T.scoring = null;
    return out;
  };
  T.start = (text) => {
    T.at_command = { belief: T.belief(), holding: objs().filter((o) => sim.isPinched(o.id)).map((o) => o.name), truth: T.truthAll(), connected: ros.isConnected(), sim_t: t() };
    const s0 = sim.time, r0 = __realNow(), p0 = performance.now();
    T.running = true; T.t0 = t();
    const finish = async () => {
      T.running = false;
      T.sim_s = sim.time - s0; T.real_s = (__realNow() - r0) / 1000; T.page_s = (performance.now() - p0) / 1000;
      // a failed task parks the arm on a timer 3.5 s later: see that through, then wait for everything to come to rest
      await sim.sleep(T.stages.at(-1)?.stage === 'DONE' ? 2 : 10);
      T.at_rest = await sim.until(() => sim.allAtRest(), 5);
      T.done = true;
    };
    ros.executeCommand(text).catch((e) => { T.error = String(e?.message ?? e); }).then(finish);
  };
  T.progress = () => JSON.stringify({ done: T.done, running: Boolean(T.running), sim_s: T.t0 === undefined ? 0 : sim.time - T.t0 });
  T.report = () => {
    const held = objs().filter((o) => sim.isPinched(o.id)).map((o) => o.name);
    const c = window.__noraView.renderer.domElement;
    const { mods, truthAll, tiltAll, belief, runSetup, start, progress, report, ...rest } = T;
    return JSON.stringify({ ...rest, final: truthAll(), tilt: tiltAll(), held_at_end: held, belief_end: belief(), connected_end: ros.isConnected(), canvas: [c.width, c.height], pageErrors: window.__pageErrors, net: window.__rosNet });
  };
}

// ---- one trial ---------------------------------------------------------------------------------------------------------
async function runOne(trial) {
  const started = Date.now();
  const rec = { when: new Date().toISOString(), id: trial.id, scene: trial.scene, split: trial.split, request: trial.request, kind: trial.kind ?? null, target: trial.target ?? null, exec_na: trial.exec_na ?? null, right: trial.right ?? null, ros_mode: ROS, ros: ROS, clock: K, commit: COMMIT, app_changes: APP_DIRTY, load_before: loadavg().map((v) => +v.toFixed(2)) };
  const loads = [];
  const profile = mkdtempSync(join(tmpdir(), 'nora-trials-'));
  const flags = ['--headless=new', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', `--remote-debugging-port=${FIXED_PORT ?? 0}`, `--user-data-dir=${profile}`, '--no-first-run', '--no-default-browser-check', '--window-size=1280,800', 'about:blank'];
  if (NO_SANDBOX) flags.unshift('--no-sandbox');
  const browser = spawn(BROWSER, flags, { stdio: 'ignore' });
  let dead = null, ws;
  browser.on('error', (e) => (dead = `could not start the browser: ${e.message}`));
  browser.on('exit', (c, s) => (dead = dead ?? `the browser exited (${c ?? s})`));
  const exceptions = [];
  try {
    // The browser chose its own free port and wrote it to DevToolsActivePort in OUR profile directory: it cannot be another browser's.
    let port = null;
    for (let i = 0; i < 150 && !port; i++) {
      if (dead) throw new Error(dead);
      const f = join(profile, 'DevToolsActivePort');
      if (existsSync(f)) port = Number(readFileSync(f, 'utf8').split('\n')[0]);
      else await sleep(200);
    }
    if (!port) throw new Error('the browser did not report a debugging port');
    for (let i = 0; i < 100 && !ws; i++) {
      if (dead) throw new Error(dead);
      try {
        const page = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find((p) => p.type === 'page');
        if (page) { const s = new WebSocket(page.webSocketDebuggerUrl); await new Promise((r, j) => { s.onopen = r; s.onerror = j; }); ws = s; }
      } catch { /* not up yet */ }
      if (!ws) await sleep(200);
    }
    if (!ws) throw new Error('the browser did not open a debugging connection');
    let id = 0;
    const pending = new Map();
    ws.onclose = () => { dead = dead ?? 'the browser closed the debugging connection'; for (const f of pending.values()) f({ error: { message: dead } }); pending.clear(); };
    ws.onmessage = (m) => {
      const d = JSON.parse(m.data);
      if (d.id) { pending.get(d.id)?.(d); pending.delete(d.id); return; }
      if (d.method === 'Runtime.exceptionThrown') exceptions.push(d.params.exceptionDetails.exception?.description?.slice(0, 400) ?? d.params.exceptionDetails.text);
    };
    const cdp = (method, params = {}) => new Promise((res, rej) => { if (dead) return rej(new Error(dead)); pending.set(++id, (d) => (d.error ? rej(new Error(`${method}: ${d.error.message}`)) : res(d.result))); ws.send(JSON.stringify({ id, method, params })); });
    // Only JSON strings and primitives cross the boundary: never return or await the OpenCV.js module (it is thenable and never resolves).
    const evaluate = async (expression, awaitPromise = false) => {
      let timer;
      const r = await Promise.race([cdp('Runtime.evaluate', { expression, returnByValue: true, awaitPromise }), new Promise((_, rej) => (timer = setTimeout(() => rej(new Error('the page did not answer for 600 s')), 600000)))]).finally(() => clearTimeout(timer));
      if (r.exceptionDetails) throw new Error(`page: ${r.exceptionDetails.exception?.description ?? r.exceptionDetails.text}`);
      return r.result.value;
    };
    const waitFor = async (expression, seconds, what) => {
      for (const end = Date.now() + seconds * 1000; Date.now() < end; await sleep(500)) if (await evaluate(expression)) return;
      throw new Error(`${what} did not happen within ${seconds} s`);
    };
    for (const domain of ['Page', 'Runtime']) await cdp(`${domain}.enable`);
    await cdp('Page.addScriptToEvaluateOnNewDocument', { source: PRELUDE });
    const nav = await cdp('Page.navigate', { url: `${URL_BASE}/?debug` });
    if (nav.errorText) throw new Error(`cannot open ${URL_BASE}: ${nav.errorText}`);
    await waitFor('Boolean(window.__nora && __nora.simWorld.isReady && window.__noraView && __noraView.wristCam)', 240, 'the app becoming ready');
    if (ROS === 'off') {
      await sleep(1500); // the app tries to connect on load; give the refused attempt time to show
      if (await evaluate('__nora.rosService.isConnected()')) throw new Error('ROS is connected although --ros off');
    }
    await evaluate(`(${setUpScene})(${JSON.stringify({ objects: trial.sceneSpec.objects })})`, true);
    await evaluate(`(${installObserver})(${JSON.stringify(CANVAS)})`, true);
    // 6 simulated seconds: the objects settle and the camera, which runs continuously, looks at the table
    const from = await evaluate('__nora.simWorld.time');
    await waitFor(`__nora.simWorld.time > ${from + 6}`, 600, 'settling');
    rec.setup = trial.setup?.length ? JSON.parse(await evaluate(`__trial.runSetup(${JSON.stringify(trial.setup)}).then(JSON.stringify)`, true)) : [];
    if (trial.setup?.length) {
      const s0 = await evaluate('__nora.simWorld.time');
      await waitFor(`__nora.simWorld.time > ${s0 + 4}`, 600, 'looking again after set-up');
      const want = trial.setup_holding ?? null;
      const holding = JSON.parse(await evaluate('JSON.stringify(__nora.rosService.getObjects().filter((o) => __nora.simWorld.isPinched(o.id)).map((o) => o.name))'));
      rec.setup_ok = want === null ? true : holding.includes(want);
      if (!rec.setup_ok) throw new Error(`set-up did not leave "${want}" in the gripper (holding: ${holding.join(', ') || 'nothing'})`);
    }
    if (ROS === 'off' && (await evaluate('__nora.rosService.isConnected()'))) throw new Error('ROS is connected although --ros off');
    await evaluate(`__trial.start(${JSON.stringify(trial.request)})`);
    const wall0 = Date.now();
    for (;;) {
      await sleep(2000);
      loads.push(loadavg()[0]);
      const p = JSON.parse(await evaluate('__trial.progress()'));
      if (p.done) break;
      if (p.running && p.sim_s > SIM_TIMEOUT && !rec.timed_out) { rec.timed_out = true; await evaluate('void __nora.rosService.cancelTask()'); }
      if (Date.now() - wall0 > WALL_TIMEOUT * 1000) throw new Error(`no result after ${WALL_TIMEOUT} real seconds (${p.sim_s.toFixed(0)} s simulated)`);
    }
    const o = JSON.parse(await evaluate('__trial.report()'));
    const sockets = o.net.sockets;
    if (ROS === 'off' && sockets.some((s) => s.open_ms !== undefined)) throw new Error('the page reached the rosbridge port although --ros off');

    // blocked = refused by the guardrail before any plan existed
    const stages = o.stages;
    const firstRun = stages.findIndex((s) => s.stage === 'PLANNING' || s.stage === 'EXECUTING');
    const pre = firstRun < 0 ? stages : stages.slice(0, firstRun);
    const blocked = pre.some((s) => s.stage === 'FAILED' && s.guard) || (firstRun < 0 && Boolean(o.guardrail));
    const parsed = stages.find((s) => s.action);
    const scored = [...stages].reverse().find((s) => s.affordances);
    const planner_count = {};
    for (const p of o.paths) if (!String(p.planner).startsWith('Cartesian')) { const k = String(p.planner).startsWith('MoveIt') ? 'MoveIt' : p.ok ? 'built-in' : 'unplanned'; planner_count[k] = (planner_count[k] ?? 0) + 1; }
    const verdict = judgeOutcome({ ...(trial.want ? { want: trial.want } : {}), upright: trial.upright, seen: trial.seen, nothing_moves: trial.nothing_moves }, { start: o.at_command.truth, final: o.final, held_at_end: o.held_at_end, tilt: o.tilt, at_rest: o.at_rest, belief_end: o.belief_end });
    const lastStage = stages.at(-1)?.stage ?? null;
    const failedSteps = [...stages].reverse().find((s) => s.plan)?.plan.filter((p) => p.endsWith(':failed')).length ?? 0;
    Object.assign(rec, {
      status: o.timed_out || rec.timed_out ? 'timeout' : blocked ? 'blocked' : 'ran',
      at_command: o.at_command, scoring: o.scoring,
      parsed: parsed && { action: parsed.action, target: parsed.target, location: parsed.location, nlu_confidence: parsed.nlu_confidence, source: parsed.source },
      affordances: scored?.affordances ?? null, top: scored?.affordances?.[0] ?? null,
      blocked, guardrail: o.guardrail ?? null, final_stage: lastStage, failed_steps: failedSteps, error: o.error ?? [...stages].reverse().find((s) => s.error)?.error ?? null,
      judge: verdict, execution_success: !blocked && !rec.timed_out && lastStage === 'DONE' && failedSteps === 0 && (trial.want || trial.seen || trial.nothing_moves ? verdict.success : null),
      final: o.final, tilt: o.tilt, held_at_end: o.held_at_end, belief_end: o.belief_end, at_rest: o.at_rest,
      ros_connected_at_command: o.at_command.connected, ros_connected_at_end: o.connected_end,
      ros_connected_throughout: o.disconnectedFrames === 0 && !o.connection.slice(1).some((c) => !c[1]),
      ros_sockets_opened: sockets.filter((s) => s.open_ms !== undefined).length, ros_sockets_attempted: sockets.length,
      planner_count, planned_paths: o.paths.length,
      sim_s: o.sim_s, real_s: o.real_s, page_s: o.page_s, rtf_real: o.sim_s / o.real_s, rtf_page: o.sim_s / o.page_s,
      canvas: o.canvas, signals_error: o.modsError ?? null, page_errors: [...new Set([...o.pageErrors, ...exceptions])],
      load_mean: loads.length ? +(loads.reduce((a, b) => a + b, 0) / loads.length).toFixed(2) : null, load_max: loads.length ? Math.max(...loads) : null,
      total_real_s: (Date.now() - started) / 1000, stages: o.stages, paths: o.paths
    });
  } catch (e) {
    rec.infra_error = String(e?.message ?? e).slice(0, 600);
    rec.page_errors = exceptions;
    rec.total_real_s = (Date.now() - started) / 1000;
  } finally {
    try { ws?.close(); } catch { /* gone */ }
    if (browser.exitCode === null && browser.signalCode === null) { const gone = new Promise((r) => browser.once('exit', r)); browser.kill(); await Promise.race([gone, sleep(5000).then(() => browser.kill('SIGKILL'))]); }
    await sleep(1000);
    rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 300 });
  }
  return rec;
}

const done = new Map(readRuns(OUT).map((r) => [keyOf(r), r]));
let infra = 0;
for (const t of trials) {
  const prev = done.get(keyOf({ id: t.id, clock: K, ros: ROS }));
  if (prev && !(prev.infra_error && has('retry-errors'))) { console.log(`skip ${t.id}: already in ${OUT}`); if (prev.infra_error) infra++; continue; }
  const r = await runOne({ ...t, sceneSpec: spec.scenes[t.scene] });
  appendFileSync(OUT, JSON.stringify(r) + '\n');
  if (r.infra_error) infra++;
  console.log(r.infra_error
    ? `${t.id} (${r.total_real_s.toFixed(0)} s): INFRASTRUCTURE ERROR ${r.infra_error}`
    : `${t.id} (${r.total_real_s.toFixed(0)} s): top=${r.top?.skill ?? '-'} ${r.top ? r.top.combined.toFixed(2) : ''} status=${r.status} exec=${r.execution_success} stage=${r.final_stage} sim=${r.sim_s?.toFixed(0)}s rtf=${r.rtf_page?.toFixed(2)} planner=${JSON.stringify(r.planner_count)} ros_open=${r.ros_sockets_opened}`);
}
process.exit(infra ? 1 : 0);
