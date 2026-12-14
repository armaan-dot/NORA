// Repeated pick-and-place trials in the real web app, with ROS connected or with the connection prevented, judged only
// from where the physics engine says the objects ended up. Made to compare the simulator alone with the simulator
// attached to rosbridge / MoveIt / Foxglove.
//
//   node scripts/foxglove-trials.mjs --ros on  --runs 5 --clock 0.2 --out trials.jsonl --browser /path/to/chrome
//   node scripts/foxglove-trials.mjs --ros off --runs 5 --clock 0.2 --out trials.jsonl
//   node scripts/foxglove-trials.mjs --summary trials.jsonl
//   node scripts/foxglove-trials.mjs --rejudge trials.jsonl [--out judged.jsonl]   judge saved runs again with the rules below
//
// Needs: the dev server (npm run dev), and for --ros on `ros2 launch nora_bringup sim_foxglove.launch.py`.
// Options
//   --ros on|off        on: wait for the connection AND for the scene_loader's scene to replace the default objects.
//                       off: every rosbridge WebSocket the page opens is sent to a closed local port, so the app sees
//                       the same refused connection as without ROS. Checked after every run.
//   --commands a,b      any of: ball, glass, mug, clean (default: all)
//   --runs N            runs per command (default 5)
//   --clock K           page clock speed, 0 < K <= 1 (default 1). performance.now, timers and requestAnimationFrame run at
//                       K x real time, so a slow software renderer can keep up with the simulator's 0.1 s-per-frame cap.
//                       Date stays real because ROS stamps use it, except where rosService.ts compares ages of what
//                       the camera saw (a 180 s limit), which must run on the page clock to mean the same thing.
//                       It makes ROS services and CPU-bound code look 1/K x faster to the page than they really are;
//                       the real service latencies are logged.
//   --canvas WxH|keep   size of the on-screen canvas (default 64x48; the wrist camera has its own render target)
//   --out FILE          JSON Lines, appended after every run. Runs already in the file are skipped, so a batch resumes.
//                       Infrastructure failures are kept in the file and reported; --retry-errors runs them again.
//   --url, --ros-port, --port (DevTools), --browser (or $NORA_BROWSER), --no-sandbox (automatic for root on Linux)
//   --sim-timeout S     simulated seconds before a run is stopped (default 300; counted as a task failure)
//   --wall-timeout S    real seconds before a run is given up (default 3600; counted as an infrastructure failure)
//   --plan              print commands and success criteria and exit
// Exit code: 0 every run reached a verdict (whatever it was), 1 any harness/infrastructure failure, 2 bad usage.
//
// The page is only observed: wrappers around simWorld.step / commandGripper and rosService.updateBelief record and pass on.
import { spawn, execFileSync } from 'node:child_process';
import { readFileSync, appendFileSync, mkdtempSync, rmSync, existsSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir, loadavg } from 'node:os';
import { join, delimiter, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const has = (n) => process.argv.includes(`--${n}`);
const arg = (n, d) => { const i = process.argv.indexOf(`--${n}`); return i >= 0 && i + 1 < process.argv.length && !process.argv[i + 1].startsWith('--') ? process.argv[i + 1] : d; };
const usage = (m) => { console.error(`${m}\nSee the header of scripts/foxglove-trials.mjs for the options.`); process.exit(2); };

// Success is read from the final physical state only, never from what the app says about itself: every object named in
// `want` rests on that surface (not on another object, not in the gripper), those in `upright` stand up, and nothing moves.
const COMMANDS = {
  ball: { text: 'pick up the tennis ball and put it in the tote', want: { 'Tennis Ball': 'tote' } },
  glass: { text: 'give me the water glass', want: { 'Water Glass': 'mat' }, upright: ['Water Glass'] },
  mug: { text: 'put the coffee mug on the mat', want: { 'Coffee Mug': 'mat' }, upright: ['Coffee Mug'] },
  // README and rosService.ts (buildGeneralizedLoopPlan, buildClearSteps, final log "All items transferred to tray"): the
  // camera surveys the table, every object seen on it is carried to the tote ("tray"), then the table is checked again.
  clean: { text: 'clean the table', want: { 'Water Glass': 'tote', 'Tennis Ball': 'tote', 'Coffee Mug': 'tote' } }
};
const SCENE = ['Coffee Mug', 'Tennis Ball', 'Water Glass'];

if (has('plan')) {
  for (const [k, c] of Object.entries(COMMANDS)) console.log(`${k}: "${c.text}" -> ${Object.entries(c.want).map(([o, p]) => `${o} resting ${p === 'tote' ? 'on the tote floor' : 'on the handover mat'}${c.upright?.includes(o) ? ', upright' : ''}`).join('; ')}; nothing moving`);
  process.exit(0);
}

// Where the tote, the mat and the table top are: read from the app's own source, so the judge cannot drift from it.
const SRC = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), 'utf8');
const num = (text, re, what) => { const m = text.match(re); if (!m) { console.error(`cannot read ${what} from the app's source; update the judge in foxglove-trials.mjs`); process.exit(2); } return m.slice(1).map(Number); };
const N = '(-?[\\d.]+)';
const physics = SRC('sim/physics.ts');
const [tcx, tcz, tsize, twall] = num(physics, new RegExp(`TOTE_GEOM = \\{ cx: ${N}, cz: ${N}, size: ${N}, wall: ${N},`), 'TOTE_GEOM');
const [mx0, mx1, mz0, mz1, mtop] = num(physics, new RegExp(`MAT = \\{ x0: ${N}, x1: ${N}, z0: ${N}, z1: ${N}, top: ${N} \\}`), 'MAT');
const [TOP] = num(SRC('services/rosService.ts'), new RegExp(`robotBasePos: ObjectPosition = \\{ x: ${N}, y: ${N},`), 'robotBasePos').slice(1);
const SURFACES = {
  tote: { x0: tcx - tsize / 2 + twall, x1: tcx + tsize / 2 - twall, z0: tcz - tsize / 2 + twall, z1: tcz + tsize / 2 - twall, y: TOP + twall },
  mat: { x0: mx0, x1: mx1, z0: mz0, z1: mz1, y: TOP + mtop }
};

const readRuns = (f) => (existsSync(f) ? readFileSync(f, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l)) : []);
const keyOf = (r) => `${r.ros}|${r.command}|${r.run}|${r.clock}`;
if (has('rejudge')) { rejudge(arg('rejudge') ?? usage('--rejudge <file.jsonl>'), arg('out')); process.exit(0); }
if (has('summary')) { summary(readRuns(arg('summary') ?? usage('--summary <file.jsonl>'))); process.exit(0); }

function summary(all) {
  const last = [...new Map(all.map((r) => [keyOf(r), r])).values()];
  for (const ros of ['on', 'off']) for (const c of Object.keys(COMMANDS)) {
    const rs = last.filter((r) => r.ros === ros && r.command === c);
    if (!rs.length) { console.log(`ROS ${ros.padEnd(3)} ${c.padEnd(5)} not run`); continue; }
    const ok = rs.filter((r) => !r.infra_error);
    const mean = (f) => (ok.length ? (ok.reduce((s, r) => s + f(r), 0) / ok.length).toFixed(2) : '-');
    console.log(`ROS ${ros.padEnd(3)} ${c.padEnd(5)} success ${ok.filter((r) => r.success).length}/${ok.length}  infra failures ${rs.length - ok.length}  page RTF ${mean((r) => r.rtf_page)}  real RTF ${mean((r) => r.rtf_real)}  real s/run ${mean((r) => r.total_real_s)}`);
    for (const r of rs) console.log(`    #${r.run} ${line(r)}`);
  }
}
// Judges again every run in a file from its saved fields, prints what changes, and with --out writes the judged runs.
function rejudge(file, out) {
  const all = readRuns(file);
  for (const r of all) {
    if (r.infra_error && !r.final) continue;
    const before = r.infra_error ? `infrastructure failure: ${r.infra_error}` : r.success ? 'success' : 'fail';
    const held = Object.keys(r.final).filter((n) => r.final[n].place === 'gripper' || r.held_at_end?.includes(n));
    delete r.infra_error;
    Object.assign(r, judge(r.command, r.ros, Object.fromEntries(Object.entries(r.final).map(([n, f]) => [n, f.at])), held, r.start, r.final_tilt_deg, r.at_rest, r.ros_connected_throughout));
    const after = r.infra_error ? `infrastructure failure: ${r.infra_error}` : r.success ? 'success' : 'fail';
    console.log(`${before === after ? 'same   ' : 'CHANGED'} ROS ${r.ros} ${r.command} #${r.run}: ${before}${before === after ? '' : ` -> ${after}`} | ${Object.entries(r.final).map(([n, f]) => `${n}:${f.place}`).join(' ')}`);
  }
  if (out) appendFileSync(out, all.map((r) => JSON.stringify(r) + '\n').join(''));
  summary(all);
}

function line(r) {
  if (r.infra_error) return `INFRASTRUCTURE FAILURE: ${r.infra_error}`;
  const planners = Object.entries(r.planner_count).map(([k, v]) => `${k} ${v}`).join(', ');
  return `${r.success ? 'SUCCESS' : 'FAIL   '} ${Object.entries(r.final).map(([n, f]) => `${n}:${f.place}`).join(' ')} | grasped ${r.grasped.join(',') || '-'} | drops ${r.drops.length} | ${planners} | stage ${r.final_stage} | sim ${r.sim_s.toFixed(0)} s, page RTF ${r.rtf_page.toFixed(2)}, load ${r.load_mean}${r.error ? ` | ${r.error.slice(0, 110)}` : ''}`;
}

const ROS = arg('ros');
if (ROS !== 'on' && ROS !== 'off') usage('--ros on|off is required');
const RUNS = Number(arg('runs', 5));
const K = Number(arg('clock', 1));
if (!(K > 0 && K <= 1)) usage('--clock must be in (0, 1]');
const IDS = arg('commands', Object.keys(COMMANDS).join(',')).split(',');
for (const c of IDS) if (!COMMANDS[c]) usage(`unknown command "${c}"`);
const CANVAS = arg('canvas', '64x48');
if (CANVAS !== 'keep' && !/^\d+x\d+$/.test(CANVAS)) usage('--canvas WxH or keep');
const OUT = arg('out', 'foxglove-trials.jsonl');
const URL_BASE = arg('url', 'http://localhost:5174');
const ROS_PORT = Number(arg('ros-port', 9090));
const PORT = Number(arg('port', 9334));
const SIM_TIMEOUT = Number(arg('sim-timeout', 300));
const WALL_TIMEOUT = Number(arg('wall-timeout', 3600));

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
  return null;
}
const BROWSER = findBrowser() ?? usage('No browser found: pass --browser <path> or set NORA_BROWSER (any Chromium-based browser).');
const NO_SANDBOX = has('no-sandbox') || (process.platform === 'linux' && process.getuid?.() === 0); // Chromium refuses to run as root with it

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const git = (...a) => { try { return execFileSync('git', ['-C', dirname(fileURLToPath(import.meta.url)), ...a], { encoding: 'utf8' }).trim(); } catch { return null; } };
const COMMIT = git('rev-parse', '--short', 'HEAD');
const top = git('rev-parse', '--show-toplevel');
const APP_DIRTY = top ? git('-C', top, 'status', '--porcelain', '--', 'frontend/src', 'ros2_ws/src') : null;
const closedPort = await new Promise((res) => { const s = createServer().listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => res(port)); }); });

// ---- sent to the page before any of its own scripts ---------------------------------------------------------------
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
    window.__pageDateCalls = 0;
    Date.now = () => {
      const r = dn();
      const caller = (new Error().stack || '').split('\\n')[2] || '';
      if (!caller.includes('/rosService.ts')) return r;
      window.__pageDateCalls++;
      return Math.round(d0 + (r - d0) * K);
    };
  }
  // Every socket the page opens to the rosbridge port, and every service call on it, seen from outside the app.
  const WS = window.WebSocket, net = (window.__rosNet = { sockets: [], calls: [] }), open = new Map();
  window.WebSocket = class extends WS {
    constructor(url, ...rest) {
      const ros = new URL(url, location.href).port === '${ROS_PORT}';
      super(ros && ${ROS === 'off'} ? 'ws://127.0.0.1:${closedPort}' : url, ...rest);
      if (!ros) return;
      const s = { created_ms: Math.round(real()) };
      net.sockets.push(s);
      this.addEventListener('open', () => (s.open_ms = Math.round(real())));
      this.addEventListener('close', (e) => { s.closed_ms = Math.round(real()); s.close_code = e.code; });
      this.addEventListener('message', (e) => {
        if (typeof e.data !== 'string' || !e.data.includes('"service_response"')) return;
        const a = JSON.parse(e.data), c = open.get(a.id), r = a.values && a.values.motion_plan_response;
        if (!c) return;
        open.delete(a.id);
        c.real_ms = Math.round(real() - c.sent_ms);
        c.result = a.result;
        if (r) { c.error_code = r.error_code.val; c.points = r.trajectory.joint_trajectory.points.length; c.planning_s = r.planning_time; }
      });
    }
    send(data) {
      if (typeof data === 'string' && data.includes('"call_service"')) {
        const q = JSON.parse(data), mp = q.args && q.args.motion_plan_request;
        const c = { service: q.service, sent_ms: Math.round(real()) };
        if (mp) { c.start = mp.start_state.joint_state.position; c.goal = mp.goal_constraints[0].joint_constraints.map((j) => j.position); }
        net.calls.push(c);
        open.set(q.id, c);
      }
      return super.send(data);
    }
  };
})();`;

// ---- the observer that runs in the page ----------------------------------------------------------------------------
function installObserver(canvas) {
  const { rosService: ros, simWorld: sim, topicBus } = window.__nora;
  const r3 = (v) => Math.round(v * 1000) / 1000;
  const t = () => r3(sim.time);
  const T = (window.__trial = { log: [], stages: [], paths: [], motions: [], frames: [], holds: [], grip: [], connection: [], done: false, error: null, disconnectedFrames: 0, frameCount: 0, longestFrameMs: 0 });
  if (canvas !== 'keep') { const [w, h] = canvas.split('x').map(Number); window.__noraView.renderer.setSize(w, h, false); }

  // a point in the gripper frame, from the link poses the physics engine is using
  const gripperPoint = (x, y, z) => { const e = sim.frames[7].elements; return [r3(e[0] * x + e[4] * y + e[8] * z + e[12]), r3(e[1] * x + e[5] * y + e[9] * z + e[13]), r3(e[2] * x + e[6] * y + e[10] * z + e[14])]; };
  const tcp = () => gripperPoint(0, 0, 0.115);
  const name = (id) => ros.getObjects().find((o) => o.id === id)?.name ?? id;
  const truth = (id) => { const p = sim.pose(id); return p && [r3(p.x), r3(p.y), r3(p.z)]; };
  T.names = () => Object.fromEntries(ros.getObjects().map((o) => [o.id, o.name]));
  T.truthAll = () => Object.fromEntries(ros.getObjects().map((o) => [o.name, truth(o.id)]));
  // angle between the object's own up axis and vertical, in degrees: upside down is 180, not 0
  T.tiltAll = () => Object.fromEntries(ros.getObjects().map((o) => { const q = sim.pose(o.id); return [o.name, q && Math.round(Math.acos(Math.max(-1, Math.min(1, 1 - 2 * (q.qx * q.qx + q.qz * q.qz)))) * 1800 / Math.PI) / 10]; }));
  T.belief = () => Object.fromEntries(ros.getBelief().map((b) => [b.name, [r3(b.position.x), r3(b.position.y), r3(b.position.z)]]));

  ros.onConnection((c) => T.connection.push([t(), c]));
  ros.onLog((l) => { if (!/Advertising new channel|Removing channel/.test(l.message)) T.log.push([t(), l.levelName, l.nodeName, l.message, l.fromRos ? 1 : 0]); });
  ros.onPipelineProgress((e) => T.stages.push({ t: t(), stage: e.stage, action: e.intent?.action, target: e.intent?.target_object, location: e.intent?.target_location, source: e.intent?.parameters?.nlu_source, plan: e.plan?.map((s) => `${s.skill}:${s.status}`), error: e.error }));
  topicBus.subscribe('/move_group/display_planned_path', (m) => {
    const believed = ros.getCurrentJointPositions().slice(0, 6), actual = sim.jointPositions();
    T.paths.push({ t: t(), label: m.label, planner: m.planner, ok: m.success, reason: m.reason, waypoints: m.waypoints, clearance: m.min_clearance_m, nearest: m.nearest_obstacle,
      believed_q: believed.map(r3), actual_q: actual.map(r3), joint_error_rad: r3(Math.max(...believed.map((v, i) => Math.abs(v - actual[i])))),
      planned_from: m.tcp_path[0].map(r3), actual_tcp: tcp(), planned_to: m.tcp_path.at(-1).map(r3) });
  });
  topicBus.subscribe('/nora/controller/state', (m) => T.motions.push({ t: t(), label: m.label, completed: m.completed, planned_s: m.planned_duration_s, actual_s: m.actual_duration_s, peak_error_rad: m.peak_tracking_error_rad, saturated: m.saturated_joints, tcp: tcp() }));

  const updateBelief = ros.updateBelief.bind(ros);
  ros.updateBelief = (frame, dets) => {
    T.frames.push({ t: t(), cam_used: frame.position.map(r3), cam_true: gripperPoint(0, -0.036, 0.056), seen: frame.detections.map((d) => d.label),
      matched: dets.map((d) => {
        const near = ros.getObjects().map((o) => [o.name, truth(o.id)]).filter((o) => o[1]).map(([n, p]) => [n, r3(Math.hypot(p[0] - d.position.x, p[2] - d.position.z))]).sort((a, b) => a[1] - b[1])[0];
        const p = truth(d.id);
        return { object: name(d.id), label: d.label, confidence: r3(d.confidence), truncated: d.truncated, at: [r3(d.position.x), r3(d.position.y), r3(d.position.z)], true_at: p, error_m: p && r3(Math.hypot(p[0] - d.position.x, p[2] - d.position.z)), nearest_object: near?.[0] };
      }) });
    return updateBelief(frame, dets);
  };

  // Held = both finger pads touch it for 0.1 s. Let go = not for 0.05 s. A drop is letting go with no opening command since.
  const commandGripper = sim.commandGripper.bind(sim);
  let opened = false;
  sim.commandGripper = (gap, force) => {
    const opening = gap > sim.fingerGap + 0.001;
    if (opening) opened = true;
    T.grip.push({ t: t(), gap: r3(gap), from: r3(sim.fingerGap), opening, tcp: tcp(), supported: sim.tactile.supported, holding: [...track].filter(([, s]) => s.held).map(([id]) => name(id)) });
    return commandGripper(gap, force);
  };
  const track = new Map();
  const step = sim.step.bind(sim);
  sim.step = () => {
    step();
    for (const id of sim.objectIds()) {
      let s = track.get(id);
      if (!s) track.set(id, (s = { on: 0, off: 0, held: null }));
      if (sim.isPinched(id)) { s.on++; s.off = 0; s.lastPose = truth(id); } else { s.off++; if (s.off >= 12) s.on = 0; }
      if (!s.held && s.on >= 24) { opened = false; s.held = { object: name(id), from: t(), picked_at: truth(id) }; T.holds.push(s.held); }
      if (s.held) s.held.max_height = Math.max(s.held.max_height ?? 0, truth(id)[1]);
      if (s.held && s.off >= 12) { s.held.to = r3(sim.time - 12 / 240); s.held.let_go_at = s.lastPose; s.held.dropped = !opened; s.held.during = T.paths.at(-1)?.label; s.held = null; }
    }
  };

  let last = __realNow();
  const frame = () => {
    const now = __realNow();
    if (T.running) { T.frameCount++; T.longestFrameMs = Math.max(T.longestFrameMs, Math.round(now - last)); if (!ros.isConnected()) T.disconnectedFrames++; }
    last = now;
    requestAnimationFrame(frame);
  };
  frame();

  T.start = (text) => {
    T.belief0 = T.belief(); T.truth0 = T.truthAll();
    const s0 = sim.time, r0 = __realNow(), p0 = performance.now();
    T.running = true;
    T.t0 = t();
    const finish = async () => {
      T.running = false;
      T.sim_s = sim.time - s0; T.real_s = (__realNow() - r0) / 1000; T.page_s = (performance.now() - p0) / 1000;
      // A failed task parks the arm on a timer 3.5 s later; see that through as well before reading the result.
      await sim.sleep(T.stages.at(-1)?.stage === 'DONE' ? 2 : 10);
      T.at_rest = await sim.until(() => sim.allAtRest(), 5);
      T.done = true;
    };
    ros.executeCommand(text).catch((e) => { T.error = String(e?.message ?? e); }).then(finish);
  };
  T.progress = () => JSON.stringify({ done: T.done, running: Boolean(T.running), sim_s: T.t0 === undefined ? 0 : sim.time - T.t0 });
  T.report = () => {
    const { names, truthAll, tiltAll, belief, start, progress, report, ...rest } = T;
    const held = ros.getObjects().filter((o) => sim.isPinched(o.id)).map((o) => o.name);
    const c = window.__noraView.renderer.domElement;
    return JSON.stringify({ ...rest, final: truthAll(), tilt: T.tiltAll(), held_at_end: held, belief_end: belief(), names: names(), canvas: [c.width, c.height], pageErrors: window.__pageErrors, net: window.__rosNet, pageDateCalls: window.__pageDateCalls ?? null });
  };
}

// Where an object is. In the tote or on the mat counts only resting on that surface: no higher than it stood on the table
// at the start (the scene starts with every object upright on the table), so not on top of another object or a wall.
function place([x, y, z], held, startY) {
  if (held) return 'gripper';
  if (y < TOP - 0.05) return 'floor';
  for (const [name, s] of Object.entries(SURFACES)) {
    if (x < s.x0 || x > s.x1 || z < s.z0 || z > s.z1) continue;
    return startY !== undefined && y - s.y > startY - TOP + 0.01 ? `${name} (not resting on it)` : name;
  }
  return 'table';
}
// Upright: tilted at most 15 degrees where the tilt was recorded; else (older runs) standing at its starting height above the surface
function upright(at, placeName, startY, tiltDeg) {
  return tiltDeg != null ? tiltDeg <= 15 : Math.abs(at[1] - SURFACES[placeName].y - (startY - TOP)) <= 0.005;
}

// The verdict, the same for ROS on and off. A ROS-on run whose link dropped says nothing about ROS on: infrastructure failure.
function judge(command, ros, finalAt, held, start, tiltDeg, atRest, connected) {
  const c = COMMANDS[command];
  const final = Object.fromEntries(Object.entries(finalAt).map(([n, p]) => [n, { place: place(p, held.includes(n), start?.[n]?.[1]), at: p }]));
  const fails = [];
  for (const [n, want] of Object.entries(c.want)) {
    if (final[n]?.place !== want) fails.push(`${n} ${final[n]?.place ?? 'missing'}, not ${want}`);
    else if (c.upright?.includes(n) && !upright(final[n].at, want, start[n][1], tiltDeg?.[n])) fails.push(`${n} not upright`);
  }
  if (!atRest) fails.push('still moving at the end');
  const r = { final, success: fails.length === 0, judged: fails };
  if (ros === 'on' && connected === false) r.infra_error = 'the ROS link dropped during the run';
  return r;
}

async function runOne(command, run) {
  const started = Date.now();
  const rec = { when: new Date().toISOString(), ros: ROS, command, run, clock: K, text: COMMANDS[command].text, commit: COMMIT, app_changes: APP_DIRTY, load_before: loadavg().map((v) => +v.toFixed(2)) };
  const loads = [];
  if (await fetch(`http://127.0.0.1:${PORT}/json`).then(() => true, () => false)) return { ...rec, infra_error: `DevTools port ${PORT} is already in use (another batch still running?)`, total_real_s: 0 };
  const profile = mkdtempSync(join(tmpdir(), 'nora-trials-'));
  const flags = ['--headless=new', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, '--no-first-run', '--no-default-browser-check', '--window-size=1280,800', 'about:blank'];
  if (NO_SANDBOX) flags.unshift('--no-sandbox');
  const browser = spawn(BROWSER, flags, { stdio: 'ignore' });
  let dead = null;
  browser.on('error', (e) => (dead = `could not start the browser: ${e.message}`));
  browser.on('exit', (c, s) => (dead = dead ?? `the browser exited (${c ?? s})`));
  let ws;
  const exceptions = [];
  try {
    for (let i = 0; i < 100 && !ws; i++) {
      if (dead) throw new Error(dead);
      try {
        const page = (await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()).find((p) => p.type === 'page');
        if (page) { const s = new WebSocket(page.webSocketDebuggerUrl); await new Promise((r, j) => { s.onopen = r; s.onerror = j; }); ws = s; }
      } catch { /* not up yet */ }
      if (!ws) await sleep(200);
    }
    if (!ws) throw new Error('the browser did not open a debugging port');
    let id = 0;
    const pending = new Map();
    ws.onclose = () => { dead = dead ?? 'the browser closed the debugging connection'; for (const f of pending.values()) f({ error: { message: dead } }); pending.clear(); };
    ws.onmessage = (m) => {
      const d = JSON.parse(m.data);
      if (d.id) { pending.get(d.id)?.(d); pending.delete(d.id); return; }
      const p = d.params;
      if (d.method === 'Runtime.exceptionThrown') exceptions.push(p.exceptionDetails.exception?.description?.slice(0, 400) ?? p.exceptionDetails.text);
    };
    const cdp = (method, params = {}) => new Promise((res, rej) => { if (dead) return rej(new Error(dead)); pending.set(++id, (d) => (d.error ? rej(new Error(`${method}: ${d.error.message}`)) : res(d.result))); ws.send(JSON.stringify({ id, method, params })); });
    const evaluate = async (expression) => {
      let timer;
      const r = await Promise.race([cdp('Runtime.evaluate', { expression, returnByValue: true }), new Promise((_, rej) => (timer = setTimeout(() => rej(new Error('the page did not answer for 120 s')), 120000)))]).finally(() => clearTimeout(timer));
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
    const defaults = "['water','tennis_ball','coffee_mug']";
    if (ROS === 'on') {
      await waitFor('__nora.rosService.isConnected()', 60, 'the rosbridge connection');
      await waitFor(`(() => { const o = __nora.rosService.getObjects(); return o.length === 3 && !o.some((x) => ${defaults}.includes(x.id)); })()`, 60, "the scene_loader's scene replacing the default objects");
    }
    await evaluate(`(${installObserver})(${JSON.stringify(CANVAS)})`);
    // 6 simulated seconds to settle, look at the table once or twice, and catch up after loading
    const from = await evaluate('__nora.simWorld.time');
    await waitFor(`__nora.simWorld.time > ${from + 6}`, 600, 'settling');
    const names = JSON.parse(await evaluate('JSON.stringify(__nora.rosService.getObjects().map((o) => o.name).sort())'));
    if (JSON.stringify(names) !== JSON.stringify(SCENE)) throw new Error(`unexpected scene: ${names}`);
    if (ROS === 'off' && (await evaluate('__nora.rosService.isConnected()'))) throw new Error('ROS is connected although it should be off');

    await evaluate(`__trial.start(${JSON.stringify(COMMANDS[command].text)})`);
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
    const net = o.net;
    if (ROS === 'off' && net.sockets.some((s) => s.open_ms !== undefined)) throw new Error('the page reached the rosbridge port although ROS should be off');

    const parsed = o.stages.find((s) => s.action);
    const verdict = judge(command, ROS, o.final, o.held_at_end, o.truth0, o.tilt, o.at_rest, ROS === 'on' ? o.disconnectedFrames === 0 && !o.connection.slice(1).some((c) => !c[1]) : null);
    const { final } = verdict;
    const targets = Object.keys(COMMANDS[command].want);
    const t1 = o.holds[0]?.from ?? Infinity;
    const sight = {};
    for (const n of targets) {
      const of = o.frames.filter((f) => f.t >= o.t0).map((f) => ({ f, m: f.matched.find((m) => m.object === n) })).filter((x) => x.m);
      const first = of[0], at = of.filter((x) => x.f.t < (o.holds.find((h) => h.object === n)?.from ?? t1)).at(-1);
      sight[n] = { first: first && { t: first.f.t, ...first.m }, before_grasp: at && { t: at.f.t, ...at.m } };
    }
    const moveit = net.calls.filter((c) => c.service === '/plan_kinematic_path' && 'error_code' in c);
    const planner_count = {};
    for (const p of o.paths) if (p.t >= o.t0 && !p.planner.startsWith('Cartesian')) { const k = p.planner.startsWith('MoveIt') ? 'MoveIt' : p.ok ? 'built-in' : 'unplanned'; planner_count[k] = (planner_count[k] ?? 0) + 1; }
    const lat = net.calls.filter((c) => c.real_ms !== undefined).map((c) => c.real_ms).sort((a, b) => a - b);
    Object.assign(rec, {
      success: verdict.success, judged: verdict.judged, ...(verdict.infra_error && { infra_error: verdict.infra_error }), final_tilt_deg: o.tilt, held_at_end: o.held_at_end,
      final_stage: o.stages.at(-1)?.stage ?? null, error: o.error ?? [...o.stages].reverse().find((s) => s.error)?.error ?? null,
      parsed: parsed && { action: parsed.action, target: o.names[parsed.target] ?? parsed.target, location: parsed.location, source: parsed.source },
      vision: sight, grasped: o.holds.map((h) => h.object), holds: o.holds, drops: o.holds.filter((h) => h.dropped),
      final, start: o.truth0, belief_start: o.belief0, belief_end: o.belief_end, at_rest: o.at_rest,
      planner_count, moveit_codes: moveit.map((c) => c.error_code), max_joint_error_rad: Math.max(0, ...o.paths.filter((p) => p.t >= o.t0).map((p) => p.joint_error_rad)),
      max_camera_pose_error_m: Math.max(0, ...o.frames.filter((f) => f.t >= o.t0).map((f) => Math.hypot(...f.cam_used.map((v, i) => v - f.cam_true[i])))),
      ros_connected_throughout: ROS === 'on' ? o.disconnectedFrames === 0 && !o.connection.slice(1).some((c) => !c[1]) : null,
      ros_connections: net.sockets.filter((s) => s.open_ms !== undefined).length, ros_sockets: net.sockets, ros_attempts_refused: ROS === 'off' ? net.sockets.length : null,
      service_real_ms: lat.length ? { n: lat.length, median: lat[lat.length >> 1], max: lat.at(-1), unanswered: net.calls.length - lat.length } : null,
      sim_s: o.sim_s, real_s: o.real_s, page_s: o.page_s, rtf_real: o.sim_s / o.real_s, rtf_page: o.sim_s / o.page_s, fps_real: o.frameCount / o.real_s, longest_frame_real_ms: o.longestFrameMs,
      canvas: o.canvas, page_date_calls: o.pageDateCalls, page_errors: [...new Set([...o.pageErrors, ...exceptions])],
      load_mean: +(loads.reduce((a, b) => a + b, 0) / loads.length).toFixed(2), load_max: Math.max(...loads),
      total_real_s: (Date.now() - started) / 1000,
      detail: { t0: o.t0, stages: o.stages, paths: o.paths, motions: o.motions, grip: o.grip, frames: o.frames, services: net.calls, connection: o.connection, log: o.log }
    });
  } catch (e) {
    rec.infra_error = String(e?.message ?? e).slice(0, 600);
    rec.page_errors = exceptions;
    rec.total_real_s = (Date.now() - started) / 1000;
  } finally {
    try { ws?.close(); } catch { /* gone */ }
    if (browser.exitCode === null && browser.signalCode === null) { const gone = new Promise((r) => browser.once('exit', r)); browser.kill(); await Promise.race([gone, sleep(5000).then(() => browser.kill('SIGKILL'))]); }
    await sleep(3000); // lets rosbridge and the scene_loader notice the page has gone before the next one opens
    rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 300 });
  }
  return rec;
}

const done = new Map(readRuns(OUT).map((r) => [keyOf(r), r]));
let infra = 0;
for (const command of IDS) for (let run = 1; run <= RUNS; run++) {
  const prev = done.get(keyOf({ ros: ROS, command, run, clock: K }));
  if (prev && !(prev.infra_error && has('retry-errors'))) { console.log(`skip ROS ${ROS} ${command} #${run}: already in ${OUT}`); if (prev.infra_error) infra++; continue; }
  const r = await runOne(command, run);
  appendFileSync(OUT, JSON.stringify(r) + '\n');
  if (r.infra_error) infra++;
  console.log(`ROS ${ROS} ${command} #${run} (${r.total_real_s.toFixed(0)} s): ${line(r)}`);
}
process.exit(infra ? 1 : 0);
