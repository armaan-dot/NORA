// The TypeScript grounded scorer (src/services/grounded.ts) and its offline twin (scripts/affordance/grounded-scorer.mjs) must give
// the same top skill, the same scores (within 1e-9) and the same refusal on every recorded dev and test trial and on a generated grid.
//   npm run test:grounded-agreement
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { groundedScoreAffordances, type GroundedSignals } from '../src/services/grounded';
import { isBlockedByAffordance } from '../src/services/affordance';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

// loaded at run time, not bundled: the scorer's own modules have command-line entry points
const { makeScorer } = await import(pathToFileURL(resolve('scripts/affordance/grounded-scorer.mjs')).href);

const js = makeScorer({});
type Case = { action: string | null; holding: boolean; signals: GroundedSignals };
const fixture = JSON.parse(readFileSync('scripts/fixtures/grounded-agreement.json', 'utf8')).cases as Case[];

// generated inputs: every action x holding x a spread of signal values, including missing ones
const actions = ['pick', 'place', 'deliver_to_user', 'search_object', 'move_to_pose', 'go_home', 'open_gripper', 'close_gripper', 'clean_table', 'loop_task', 'unknown', 'impossible', 'guardrail_test', 'explicit_blocked', 'not_an_action'];
const generated: Case[] = [];
for (const action of actions) for (const holding of [false, true]) for (const target of [null, 'x']) for (const believed of [false, true])
  for (const reachable of [true, false, null]) for (const approach of [null, 0.1, 0.9, 0.99]) for (const clearance of [null, 0.004, 0.03]) for (const conf of [null, 0.05, 0.96]) {
    generated.push({ action, holding, signals: {
      nlu_confidence: conf, target, target_believed: believed, detection_confidence: believed ? 0.7 : null,
      reach_radius: believed ? 0.5 : null, max_table_reach: believed ? 0.92 : null, reachable: believed ? reachable : null,
      approach_score: believed ? approach : null, approach_clearance_m: believed ? clearance : null,
      outline_minor: believed ? 0.05 : null, grasp_width: 0.07, gripper_max_open: 0.085 } });
  }

let n = 0;
for (const [name, cases] of [['recorded', fixture], ['generated', generated]] as const) {
  for (const c of cases) {
    const ts = groundedScoreAffordances(c.action ?? '', c.holding, c.signals);
    const row = { parsed: { action: c.action, target: c.signals.target ?? null }, signals: c.signals, holding: c.holding ? 'held' : null };
    const ref = js.score(row);
    const rank: [string, number][] = ref.ranking;
    const where = `${name} ${JSON.stringify(c)}`;
    assert.equal(ts[0].skill_name, rank[0][0], `top skill differs: ${where}`);
    assert.deepEqual(ts.map((x) => x.skill_name), rank.map((x) => x[0]), `ranking order differs: ${where}`);
    ts.forEach((x, i) => assert(Math.abs(x.combined_score - rank[i][1]) < 1e-9, `score differs for ${x.skill_name}: ${x.combined_score} vs ${rank[i][1]}: ${where}`));
    const tsBlocked = isBlockedByAffordance(ts[0], c.action ?? '');
    const jsBlocked = ref.blocked ?? rank[0][1] < js.threshold;
    assert.equal(tsBlocked, jsBlocked, `refusal differs: ${where}`);
    n++;
  }
  console.log(`PASS ${name}: ${cases.length} cases agree`);
}
console.log(`PASS grounded agreement: ${n} cases, same top skill, scores within 1e-9, same refusals`);
