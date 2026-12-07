// Headless trial harness: runs simulator trials in the real web app and records, per trial, the request, the
// scene, the skill the scorer chose, whether that was the right choice, and whether execution succeeded.
//
//   node scripts/trial-harness.mjs --trials scripts/trials/smoke.json --url http://localhost:5174 --out trials-out.json
//     [--limit N] [--timeout 120000] [--port 9333] [--edge "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"]
//
// It starts Edge headless (software GL), drives it over the DevTools protocol with Node's built-in WebSocket, and opens
// the app with ?debug, which exposes window.__nora (rosService, simWorld, ...) and window.__noraView (see src/main.tsx
// and src/components/ThreeCanvas.tsx). Every trial gets a fresh page load so belief, grip and arm pose start clean.
// The dev server must already be running (npm run dev). Only JSON strings cross the CDP boundary: never return or await
// the OpenCV.js module from a page promise (it is thenable and never resolves).
//
// Trial file: JSON array of
//   { id, request, scene: [{ name, shape, color?, x, z, yaw? }],
//     expect: { blocked: bool, action?, target?, top_skill?, outcome?: { object, state: 'tray'|'user'|'table'|'held' } } }
// "right choice" = every field given in expect.{blocked, action, target, top_skill} matches what the system chose.
// "execution success" = the pipeline ended in DONE and, if expect.outcome is given, the object ended in that state.
import { spawn } from 'node:child_process';
import { readFileSync, writeFileSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const arg = (name, dflt) => { const i = process.argv.indexOf(`--${name}`); return i > 0 ? process.argv[i + 1] : dflt; };
const URL_BASE = arg('url', 'http://localhost:5174');
const TRIALS = arg('trials');
const OUT = arg('out', 'trials-out.json');
const PORT = Number(arg('port', 9333));
const TIMEOUT = Number(arg('timeout', 120000));
const LIMIT = Number(arg('limit', 0));
const EDGE = arg('edge', 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe');
if (!TRIALS) { console.error('usage: --trials <file.json> [--url ..] [--out ..] [--limit N]'); process.exit(2); }

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---- Edge + CDP ---------------------------------------------------------------------------------------------------
const profile = mkdtempSync(join(tmpdir(), 'nora-trials-'));
const edge = spawn(EDGE, [
  '--headless=new', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', `--remote-debugging-port=${PORT}`,
  `--user-data-dir=${profile}`, '--no-first-run', '--no-default-browser-check', '--window-size=1280,800', 'about:blank'
], { stdio: 'ignore' });

async function connect() {
  for (let i = 0; i < 100; i++) {
    try {
      const targets = await (await fetch(`http://127.0.0.1:${PORT}/json`)).json();
      const page = targets.find((t) => t.type === 'page');
      if (page) return new Promise((res, rej) => { const ws = new WebSocket(page.webSocketDebuggerUrl); ws.onopen = () => res(ws); ws.onerror = rej; });
    } catch { /* not up yet */ }
    await sleep(200);
  }
  throw new Error('Edge did not expose a debugging endpoint');
}
const ws = await connect();
let nextId = 1;
const pending = new Map();
ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id && pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); } };
const cdp = (method, params = {}) => new Promise((res, rej) => {
  const id = nextId++;
  pending.set(id, (d) => (d.error ? rej(new Error(`${method}: ${d.error.message}`)) : res(d.result)));
  ws.send(JSON.stringify({ id, method, params }));
});
/** Evaluate in the page; the expression must produce a string (JSON) or a primitive. */
async function evaluate(expression, timeout = TIMEOUT) {
  const r = await Promise.race([
    cdp('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }),
    sleep(timeout).then(() => { throw new Error(`page evaluation timed out after ${timeout} ms`); })
  ]);
  if (r.exceptionDetails) throw new Error(`page error: ${r.exceptionDetails.exception?.description ?? r.exceptionDetails.text}`);
  return r.result.value;
}
async function openApp() {
  await cdp('Page.navigate', { url: `${URL_BASE}/?debug` });
  for (let i = 0; i < 300; i++) {
    const ready = await evaluate(`Boolean(window.__nora && window.__nora.simWorld && window.__nora.simWorld.isReady && window.__noraView)`, 10000).catch(() => false);
    if (ready) return;
    await sleep(500);
  }
  throw new Error('app did not become ready (window.__nora / __noraView missing)');
}

// ---- the in-page trial runner (its source is sent as text; it returns a JSON string) ---------------------------------
const RUN_TRIAL = `(async (trial, timeoutMs) => {
  const { rosService: ros, simWorld: sim } = window.__nora;
  const frame = () => new Promise((r) => requestAnimationFrame(() => r()));
  const out = { events: [], guardrail: null, error: null };
  ros.clearAllObjects();
  await frame();
  const ids = {};
  for (const o of trial.scene) {
    const obj = ros.addObject({ name: o.name, shape: o.shape, color: o.color || '#cc3333', zone: 'auto' });
    ros.setObjectPosition(obj.id, { x: o.x, y: obj.position.y, z: o.z }, o.yaw || 0);
    ids[o.name] = obj.id;
  }
  await sim.until(() => sim.allAtRest(), 2);
  await frame();
  out.scene = ros.getObjects().map((o) => ({ id: o.id, name: o.name, x: o.position.x, z: o.position.z, state: o.state }));

  const stop1 = ros.onPipelineProgress((e) => {
    out.events.push({ stage: e.stage, action: e.intent && e.intent.action, target: e.intent && e.intent.target_object,
      top: e.affordances && e.affordances[0] ? { skill: e.affordances[0].skill_name, score: e.affordances[0].combined_score,
        usefulness: e.affordances[0].usefulness, feasibility: e.affordances[0].feasibility } : null,
      ranking: e.affordances ? e.affordances.map((a) => [a.skill_name, a.combined_score]) : null, error: e.error || null });
  });
  const stop2 = ros.onGuardrail((g) => { if (g && g.active) out.guardrail = { type: g.type, score: g.score, threshold: g.threshold, reason: g.reason }; });
  let timer;
  try {
    await Promise.race([
      ros.executeCommand(trial.request),
      new Promise((_, rej) => { timer = setTimeout(() => rej(new Error('trial timed out')), timeoutMs); })
    ]);
  } catch (e) { out.error = String(e && e.message || e); }
  clearTimeout(timer);
  stop1(); stop2();
  out.final_objects = ros.getObjects().map((o) => ({ id: o.id, name: o.name, x: o.position.x, z: o.position.z, state: o.state }));
  out.ids = ids;
  return JSON.stringify(out);
})`;

// ---- scoring of a trial ---------------------------------------------------------------------------------------------
function judge(trial, raw) {
  const events = raw.events;
  const last = events[events.length - 1];
  const parsed = [...events].reverse().find((e) => e.action);
  const scored = [...events].reverse().find((e) => e.top);
  const chosen = scored ? scored.top : null;
  const blocked = Boolean(raw.guardrail) || (last ? last.stage === 'FAILED' && !scored : true);
  const ex = trial.expect ?? {};
  const checks = {};
  if ('blocked' in ex) checks.blocked = ex.blocked === blocked;
  if (ex.action) checks.action = parsed?.action === ex.action;
  if (ex.target) checks.target = parsed?.target === ex.target;
  if (ex.top_skill) checks.top_skill = chosen?.skill === ex.top_skill;
  const rightChoice = Object.keys(checks).length ? Object.values(checks).every(Boolean) : null;
  let success = last?.stage === 'DONE' && !raw.error;
  if (success && ex.outcome) {
    const id = raw.ids[ex.outcome.object] ?? ex.outcome.object;
    success = raw.final_objects.find((o) => o.id === id)?.state === ex.outcome.state;
  }
  return {
    id: trial.id, request: trial.request, scene: raw.scene,
    parsed: parsed ? { action: parsed.action, target: parsed.target } : null,
    candidate_skill: chosen, ranking: scored?.ranking ?? null,
    blocked, guardrail: raw.guardrail,
    expect: ex, checks, right_choice: rightChoice,
    final_stage: last?.stage ?? null, execution_success: Boolean(success),
    error: raw.error ?? last?.error ?? null, final_objects: raw.final_objects
  };
}

// ---- main -----------------------------------------------------------------------------------------------------------
const results = [];
try {
  let trials = JSON.parse(readFileSync(TRIALS, 'utf8'));
  if (LIMIT > 0) trials = trials.slice(0, LIMIT);
  for (const trial of trials) {
    const t0 = Date.now();
    try {
      await openApp();
      const raw = JSON.parse(await evaluate(`${RUN_TRIAL}(${JSON.stringify(trial)}, ${TIMEOUT - 5000})`));
      results.push({ ...judge(trial, raw), wall_ms: Date.now() - t0 });
    } catch (e) {
      results.push({ id: trial.id, request: trial.request, harness_error: String(e.message), wall_ms: Date.now() - t0 });
    }
    const r = results[results.length - 1];
    console.log(`${r.id}: ${r.harness_error ? `HARNESS ERROR ${r.harness_error}` : `skill=${r.candidate_skill?.skill ?? '-'} blocked=${r.blocked} right=${r.right_choice} stage=${r.final_stage} success=${r.execution_success}`} (${r.wall_ms} ms)`);
  }
  writeFileSync(OUT, JSON.stringify({ when: new Date().toISOString(), url: URL_BASE, results }, null, 2));
  console.log(`wrote ${results.length} trial(s) to ${OUT}`);
} finally {
  try { ws.close(); } catch { /* closed */ }
  edge.kill();
  await sleep(500);
  try { rmSync(profile, { recursive: true, force: true }); } catch { /* profile still locked: harmless */ }
  process.exit(0);
}
