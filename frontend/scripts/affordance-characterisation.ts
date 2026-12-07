// Characterisation test for the web affordance scorer (RosBridgeService.computeLocalAffordances).
// It records what the scorer returns today over a grid built from the code's own tables, so a refactor can be
// checked for identical output.
//   check:   npm run test:affordance
//   record:  npm run test:affordance -- --record      (only when the scorer is meant to change; commit the fixture)
//
// EVERY case of the grid is re-run and compared with the recorded output. The fixture stores each distinct output once
// (numbers to 12 significant digits) and, for every case, the index of its output, and is gzipped, so it stays small. Numbers are
// compared with a relative tolerance (1e-9), because Math.pow can differ in the last bit between platforms; keys, strings
// and everything else must match exactly. The grid is built only from committed sources (the scorer's own tables, the
// default objects, the category map, the seed commands), not from the trained NLU model, which is generated and gitignored.
// Run it through npm: the paths below are relative to frontend/.
import { createHash } from 'node:crypto';
import { gzipSync, gunzipSync } from 'node:zlib';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { dirname } from 'node:path';
import { rosService, CATEGORY_SEARCH_MAP, DEFAULT_TABLETOP_OBJECTS } from '../src/services/rosService';
import { SEED_COMMANDS } from '../src/data/seedCommands';

const FIXTURE = 'scripts/fixtures/affordance-characterisation.json.gz';
const svc = rosService as any;

// Actions: every one the scorer's branches name, plus the NLU priors and seed-command actions, plus an unknown one.
const SCORER_ACTIONS = [
  'deliver_to_user', 'search_object', 'pick', 'place', 'move_to_pose', 'open_gripper', 'close_gripper', 'go_home',
  'clean_table', 'rerack_table', 'loop_task', 'reset_table', 'scatter_objects', 'delete_all_objects', 'delete_object',
  'unknown', 'impossible', 'guardrail_test', 'explicit_blocked', 'not_an_action'
];
const actions = [...new Set([...SCORER_ACTIONS, ...SEED_COMMANDS.map((s) => s.intent.action)])];

// Targets: sentinel values the scorer tests for, every default object id and name, category keys, seed targets.
const SPECIAL_TARGETS: (string | null)[] = [null, '', 'null', 'none', 'all_objects', 'all', 'tabletop_workspace', 'no_such_thing', 'RED_CUBE'];
const objectTargets = [...new Set([
  ...DEFAULT_TABLETOP_OBJECTS.flatMap((o) => [o.id, o.name]),
  ...Object.keys(CATEGORY_SEARCH_MAP),
  ...SEED_COMMANDS.map((s) => s.intent.target_object).filter((t): t is string => !!t)
])];
const targets = [...SPECIAL_TARGETS, ...objectTargets];
// Extra object names, generated: every candidate id the category map looks for (so each category can resolve to a known
// object) and plain fillers that match nothing. They are run through a reduced grid (see below).
const vocabObjects: string[] = [...new Set([
  ...Object.values(CATEGORY_SEARCH_MAP).flatMap((c: any) => c.candidateIds as string[]),
  ...Array.from({ length: 40 }, (_, i) => `filler_object_${i}`)
])];
const locations: (string | null)[] = [null, ...new Set(['table', 'tray', 'user', 'mat', ...SEED_COMMANDS.map((s) => s.intent.target_location).filter((l): l is string => !!l)])];

// Scene states of the things the scorer reads from the simulator, stubbed on the service.
type Scene = { name: string; belief: 'unseen' | 'near' | 'far'; approach: number | null };
const scenes: Scene[] = [
  { name: 'unseen', belief: 'unseen', approach: null },
  { name: 'near_clear', belief: 'near', approach: 0.99 },
  { name: 'near_tight', belief: 'near', approach: 0.85 },
  { name: 'near_blocked', belief: 'near', approach: 0.1 },
  { name: 'far', belief: 'far', approach: null }
];
const holdings = [false, true];

const known = [...DEFAULT_TABLETOP_OBJECTS, ...vocabObjects.filter((n) => !DEFAULT_TABLETOP_OBJECTS.some((o) => o.id === n)).map((n) => ({
  id: n, name: n.replace(/_/g, ' '), shape: 'box', color: '#888', position: { x: 0.1, y: 0.505, z: 0.05 }, state: 'table', isCustom: false
}))] as any[];
svc.known = () => known;
const FAR = { x: 2.5, y: 0.505, z: 2.5 };

function setScene(sc: Scene, holding: boolean) {
  svc.gripHolding = holding ? { id: 'held', width: 0.04, drop: 0, major: 0.04 } : null;
  svc.beliefPosition = (id: string) => {
    if (sc.belief === 'unseen') return null;
    if (sc.belief === 'far') return FAR;
    const o = known.find((k) => k.id === id);
    return o ? { ...o.position } : { x: 0.1, y: 0.505, z: 0.05 };
  };
  svc.assessApproach = () => ({ score: sc.approach ?? 0.1, clearance: null, detail: 'stub' });
}

type Case = { key: string; run: () => unknown };
const cases: Case[] = [];
function add(action: string, isLoop: boolean | undefined, target: string | null | undefined, loc: string | null, sc: Scene, holding: boolean) {
  const key = [action, `loop=${isLoop}`, `t=${target === undefined ? '<undef>' : JSON.stringify(target)}`, `loc=${loc}`, sc.name, holding ? 'holding' : 'empty'].join('|');
  cases.push({
    key,
    run: () => {
      setScene(sc, holding);
      const intent: any = { raw_text: 'x', action, target_object: target, target_location: loc, parameters: isLoop === undefined ? {} : { is_loop: isLoop }, confidence: 1 };
      try { return svc.computeLocalAffordances(intent); } catch (e) { return { error: String((e as Error).message) }; }
    }
  });
}
// main grid: every action x loop flag x target x scene x holding (location varied only on a slice, it is not an input)
for (const a of actions) for (const l of [undefined, false, true]) for (const t of [...targets, undefined]) for (const sc of scenes) for (const h of holdings) add(a, l, t, null, sc, h);
for (const a of actions) for (const loc of locations) add(a, false, 'red_cube', loc, scenes[1], false);
// generated object vocabulary through the object-bearing actions
for (const o of vocabObjects) for (const a of ['pick', 'deliver_to_user', 'search_object', 'place']) for (const sc of [scenes[0], scenes[1], scenes[4]]) add(a, false, o, 'table', sc, false);
// missing parameters object
cases.push({ key: 'parameters=undefined', run: () => { setScene(scenes[1], false); return svc.computeLocalAffordances({ raw_text: 'x', action: 'pick', target_object: 'red_cube', target_location: null, confidence: 1 }); } });

const round12 = (v: unknown) => JSON.parse(JSON.stringify(v, (_k, x) => (typeof x === 'number' && Number.isFinite(x) ? Number(x.toPrecision(12)) : x)));
const gridFingerprint = createHash('sha256').update(JSON.stringify(cases.map((c) => c.key))).digest('hex').slice(0, 16);

/** Same shape, same strings, numbers within a relative tolerance. Returns a description of the first difference, or null. */
function diff(a: unknown, b: unknown, path = ''): string | null {
  if (typeof a === 'number' && typeof b === 'number') {
    return Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(a), Math.abs(b)) ? null : `${path}: ${a} != ${b}`;
  }
  if (a === null || b === null || typeof a !== 'object' || typeof b !== 'object') return a === b ? null : `${path}: ${JSON.stringify(a)} != ${JSON.stringify(b)}`;
  if (Array.isArray(a) !== Array.isArray(b)) return `${path}: array vs object`;
  const ka = Object.keys(a as object), kb = Object.keys(b as object);
  if (ka.join() !== kb.join()) return `${path}: keys ${ka} != ${kb}`;
  for (const k of ka) { const d = diff((a as any)[k], (b as any)[k], `${path}.${k}`); if (d) return d; }
  return null;
}

const rle = (xs: number[]) => { const o: [number, number][] = []; for (const x of xs) { const l = o[o.length - 1]; if (l && l[0] === x) l[1]++; else o.push([x, 1]); } return o; };
const unrle = (o: [number, number][]) => o.flatMap(([x, n]) => Array<number>(n).fill(x));

if (process.argv.includes('--record')) {
  const outputs: unknown[] = [];
  const seen = new Map<string, number>();
  const index = cases.map((c) => {
    const out = round12(c.run());
    const s = JSON.stringify(out);
    if (!seen.has(s)) { seen.set(s, outputs.length); outputs.push(out); }
    return seen.get(s)!;
  });
  mkdirSync(dirname(FIXTURE), { recursive: true });
  writeFileSync(FIXTURE, gzipSync(JSON.stringify({
    gridCases: cases.length, gridFingerprint,
    note: 'outputs = every distinct scorer output; cases = run-length list of [index into outputs, number of consecutive grid cases]',
    outputs, cases: rle(index)
  }) + '\n', { level: 9 }));
  console.log(`grid ${cases.length} cases, ${outputs.length} distinct outputs -> ${FIXTURE}`);
} else {
  const fx = JSON.parse(gunzipSync(readFileSync(FIXTURE)).toString('utf8'));
  let bad = 0;
  if (fx.gridCases !== cases.length || fx.gridFingerprint !== gridFingerprint) { console.log(`FAIL grid changed: ${cases.length} cases / ${gridFingerprint}, fixture ${fx.gridCases} / ${fx.gridFingerprint}`); bad++; }
  const index = unrle(fx.cases);
  if (index.length !== cases.length) { console.log(`FAIL fixture has ${index.length} cases, grid ${cases.length}`); bad++; }
  else cases.forEach((c, i) => {
    const d = diff(round12(c.run()), fx.outputs[index[i]]);
    if (d && bad++ < 10) console.log(`FAIL ${c.key}${d}`);
  });
  console.log(bad ? `FAIL characterisation: ${bad} mismatches` : `PASS characterisation: all ${cases.length} grid cases (${fx.outputs.length} distinct outputs) match the recorded scorer output`);
  process.exitCode = bad ? 1 : 0;
}
process.exit(process.exitCode ?? 0);
