// Writes scripts/fixtures/grounded-agreement.json from recorded trials: only the scorer's INPUTS (parsed action, whether the
// gripper held something, and the grounded signals), never labels, scene names or outcomes.
//   node scripts/affordance/build-agreement-fixture.mjs /path/to/full.jsonl
import { readFileSync, writeFileSync } from 'node:fs';
const file = process.argv[2];
if (!file) { console.error('usage: build-agreement-fixture.mjs full.jsonl'); process.exit(2); }
const last = new Map();
for (const l of readFileSync(file, 'utf8').split('\n').filter(Boolean)) { const r = JSON.parse(l); if (!r.infra_error && r.scoring?.signals) last.set(r.id, r); }
const cases = [...last.values()].map((r, i) => ({ n: i, action: r.parsed?.action ?? null, holding: (r.at_command?.holding ?? []).length > 0, signals: r.scoring.signals }));
const out = new URL('../fixtures/grounded-agreement.json', import.meta.url);
writeFileSync(out, JSON.stringify({ note: 'inputs of the grounded scorer from recorded dev and test trials; no labels', cases }) + '\n');
console.log(`${cases.length} cases -> ${out.pathname}`);
