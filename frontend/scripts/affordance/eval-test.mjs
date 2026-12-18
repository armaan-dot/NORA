// The one evaluation of the tuned scorer on the TEST split. Refuses to run twice (a lock file records the first run).
//   node scripts/affordance/eval-test.mjs --in labelled.jsonl --lock /path/to/test-eval.lock
import { readFileSync, writeFileSync, existsSync } from 'node:fs';
import { evaluate, gate, baseline } from './metrics.mjs';
import { makeScorer } from './grounded-scorer.mjs';

const args = process.argv.slice(2);
const arg = (n) => { const i = args.indexOf(`--${n}`); return i >= 0 ? args[i + 1] : undefined; };
const file = arg('in'), lock = arg('lock');
if (!file || !lock) { console.error('usage: eval-test.mjs --in labelled.jsonl --lock FILE'); process.exit(2); }
if (existsSync(lock)) { console.error(`the test split was already evaluated (${lock}): ${readFileSync(lock, 'utf8').split('\n')[0]}`); process.exit(1); }
// tuned parameters if a grounded-params.json exists, otherwise the scorer's defaults
const pf = new URL('./grounded-params.json', import.meta.url);
const params = existsSync(pf) ? JSON.parse(readFileSync(pf, 'utf8')) : {};
const rows = readFileSync(file, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l)).filter((r) => r.split === 'test');
const b = evaluate({ score: baseline, threshold: 0.3 }, rows);
const c = evaluate(makeScorer(params), rows);
const g = gate(b, c);
const out = { when: new Date().toISOString(), params, baseline: b, grounded: c, gate: g };
writeFileSync(lock, `evaluated ${out.when}\n${JSON.stringify(out, null, 1)}\n`);
console.log(JSON.stringify(out, null, 1));
console.log(g.keep ? 'KEEP the grounded scorer' : 'DROP the grounded scorer (keep the baseline)');
