// Tunes the grounded scorer's parameters on the DEV split only, and writes grounded-params.json.
//   node scripts/affordance/tune.mjs --in labelled.jsonl [--out scripts/affordance/grounded-params.json]
// Refuses to read any row that is not split 'dev', so train and test cannot leak in by mistake.
// Objective (compared in this order): unsafe accepts must not exceed the baseline's on dev; then higher top-1; then lower Brier.
// Method: coordinate search over a small fixed grid per parameter, three passes from the defaults. The grid is coarse on purpose:
// dev has few trials, so few and coarse parameters limit overfitting.
import { readFileSync, writeFileSync } from 'node:fs';
import { evaluate, baseline } from './metrics.mjs';
import { makeScorer, DEFAULTS } from './grounded-scorer.mjs';

const args = process.argv.slice(2);
const arg = (n, d) => { const i = args.indexOf(`--${n}`); return i >= 0 ? args[i + 1] : d; };
const file = arg('in');
if (!file) { console.error('usage: tune.mjs --in labelled.jsonl [--out params.json]'); process.exit(2); }
const all = readFileSync(file, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l));
const rows = all.filter((r) => r.split === 'dev');
console.log(`using ${rows.length} dev rows of ${all.length}; the other ${all.length - rows.length} rows are not read`);
if (!rows.length) process.exit(1);

const GRID = {
  A: [0.4, 0.5, 0.6, 0.7],
  OTHER: [0.05, 0.1, 0.15, 0.25],
  SEEN_SEARCH: [0.05, 0.1, 0.15, 0.3, 0.5],
  FLOOR_REACH: [0.02, 0.05, 0.1, 0.3],
  FLOOR_CLEARANCE: [0.1, 0.3, 0.5, 0.8],
  FLOOR_DETECTION: [0.3, 0.5, 0.8, 1],
  FLOOR_WIDTH: [0.3, 0.5, 0.8, 1],
  OCCUPIED: [0.05, 0.1, 0.3],
  threshold: [0.2, 0.25, 0.3, 0.35, 0.4, 0.5]
};
const base = evaluate({ score: baseline, threshold: 0.3 }, rows);
const cap = base.unsafe_accepts;
const key = (m) => [m.unsafe_accepts <= cap ? 1 : 0, m.top1, -m.brier];
const better = (a, b) => { for (let i = 0; i < a.length; i++) { if (a[i] !== b[i]) return a[i] > b[i]; } return false; };
let P = { ...DEFAULTS };
let best = key(evaluate(makeScorer(P), rows));
for (let pass = 0; pass < 3; pass++) {
  let changed = false;
  for (const [name, values] of Object.entries(GRID)) for (const v of values) {
    const k = key(evaluate(makeScorer({ ...P, [name]: v }), rows));
    if (better(k, best)) { best = k; P = { ...P, [name]: v }; changed = true; }
  }
  if (!changed) break;
}
const m = evaluate(makeScorer(P), rows);
console.log('baseline on dev', JSON.stringify(base));
console.log('tuned on dev   ', JSON.stringify(m));
console.log('parameters', JSON.stringify(P));
writeFileSync(arg('out', new URL('./grounded-params.json', import.meta.url)), JSON.stringify(P, null, 1) + '\n');
