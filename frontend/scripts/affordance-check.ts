// Affordance scoring tests: unit tests of the formula, threshold and tables, then the characterisation grid.
//   npm run test:affordance
import assert from 'node:assert/strict';
import {
  AFFORDANCE_THRESHOLD, CANDIDATE_SKILLS, combineScore, feasibilityOf, feasibilityTermsFor, isBlockedByAffordance, isLoopIntent,
  isTargetMissing, scoreAffordances, usefulnessFor, zeroAffordances, type AffordanceScene
} from '../src/services/affordance';

const near: AffordanceScene = { isHolding: false, targetDistFromBase: 0.3, isTargetOutOfReach: false, isTargetMissing: false, approachScore: 0.99, maxTableReach: 0.8 };
const close = (a: number, b: number, what: string) => assert(Math.abs(a - b) < 1e-12, `${what}: ${a} != ${b}`);
let n = 0;
const pass = (name: string) => { n++; console.log(`PASS  ${name}`); };

// formula: usefulness^0.6 x feasibility^0.4, clamped to 0..1
close(combineScore(1, 1), 1, 'unit');
// fixed values worked out by hand (0.25^0.6 = 0.4353, 0.25^0.4 = 0.5743), so the two exponents cannot be swapped or changed unseen
close(combineScore(0.25, 1), 0.435275281648062, 'usefulness exponent 0.6');
close(combineScore(1, 0.25), 0.574349177498517, 'feasibility exponent 0.4');
close(combineScore(0.5, 0.5), 0.5, 'equal inputs give the same value');
close(combineScore(0, 0.9), 0, 'zero usefulness');
close(combineScore(0.9, 0), 0, 'zero feasibility');
assert(combineScore(2, 2) === 1, 'clamped above');
assert(combineScore(0.9, 0.5) > combineScore(0.5, 0.9), 'usefulness weighs more than feasibility');
pass('formula: usefulness^0.6 x feasibility^0.4, clamped');

// feasibility: product of the three terms, capped at 1
close(feasibilityOf({ reachability: 0.5, collision_free: 0.5, object_state: 0.5 }), 0.125, 'product');
assert(feasibilityOf({ reachability: 2, collision_free: 2, object_state: 2 }) === 1);
pass('feasibility: product of reachability, collision and object state');

// threshold: strictly below 0.30 blocks; the guardrail also blocks unknown/impossible/guardrail_test regardless of score
const sc = (combined_score: number) => ({ skill_name: 'pick', usefulness: 1, feasibility: 1, combined_score });
assert.equal(AFFORDANCE_THRESHOLD, 0.30);
assert(isBlockedByAffordance(sc(0.2999999), 'pick'));
assert(!isBlockedByAffordance(sc(0.30), 'pick'));
assert(!isBlockedByAffordance(sc(0.99), 'pick'));
assert(isBlockedByAffordance(undefined, 'pick'));
for (const a of ['unknown', 'impossible', 'guardrail_test']) assert(isBlockedByAffordance(sc(0.99), a), a);
assert(!isBlockedByAffordance(sc(0.99), 'explicit_blocked'), 'explicit_blocked is blocked through its zero score, not this rule');
pass('threshold: block below 0.30, at 0.30 passes, ungrounded actions always blocked');

// usefulness table
assert.equal(usefulnessFor('pick', 'pick', false), 0.98, 'skill === action wins before the table');
assert.equal(usefulnessFor('search_object', 'pick', false), 0.92);
assert.equal(usefulnessFor('place', 'pick', false), 0.15);
assert.equal(usefulnessFor('pick', 'clean_table', true), 0.95);
assert.equal(usefulnessFor('go_home', 'reset_table', false), 0.96);
assert.equal(usefulnessFor('pick', 'not_an_action', false), 0.15);
assert.equal(usefulnessFor('place', 'go_home', false), 0.15);
pass('usefulness: hand-set table values');

// loop and missing-target rules
assert(isLoopIntent('clean_table', false) && isLoopIntent('pick', true) && !isLoopIntent('pick', undefined));
assert(isTargetMissing('red_cube', 'pick', false, false));
assert(!isTargetMissing('red_cube', 'pick', false, true));
for (const t of ['none', 'all', 'all_objects', 'tabletop_workspace', null, '']) assert(!isTargetMissing(t, 'pick', false, false), String(t));
for (const t of ['banana', 'RED_CUBE', 'null']) assert(isTargetMissing(t, 'pick', false, false), `${t} is an ordinary unseen name`);
assert(!isTargetMissing('red_cube', 'clean_table', true, false));
pass('target-missing: sentinels, loops and seen targets are not missing');

// scenes
{
  const r = scoreAffordances('pick', false, near);
  assert.equal(r.length, CANDIDATE_SKILLS.length);
  assert.equal(r[0].skill_name, 'pick');
  assert(r[0].combined_score >= AFFORDANCE_THRESHOLD);
  for (let i = 1; i < r.length; i++) assert(r[i - 1].combined_score >= r[i].combined_score, 'sorted');
  assert.equal(r[0].breakdown?.fusion, 'weighted_product');
  pass('scene: reachable target, pick ranks first and passes the threshold');
}
{
  const r = scoreAffordances('pick', false, { ...near, isHolding: true });
  const pick = r.find((x) => x.skill_name === 'pick')!;
  assert(pick.combined_score < AFFORDANCE_THRESHOLD, `pick while holding scored ${pick.combined_score}`);
  pass('scene: holding an object makes pick infeasible');
}
{
  // Known behaviour, pinned so a change is noticed: an out-of-reach pick is NOT refused. Pick itself scores low, but
  // search_object scores high and ranks first, so the guardrail passes the request.
  const out: AffordanceScene = { ...near, isTargetOutOfReach: true, approachScore: null, targetDistFromBase: 1.5 };
  const r = scoreAffordances('pick', false, out);
  assert(r.find((x) => x.skill_name === 'pick')!.combined_score < AFFORDANCE_THRESHOLD, 'the pick skill itself is infeasible');
  assert.equal(feasibilityTermsFor('pick', out).reachability, 0.05);
  assert.equal(r[0].skill_name, 'search_object', 'the best skill for an out-of-reach pick is to search');
  assert(!isBlockedByAffordance(r[0], 'pick'), 'so the request is not refused by the threshold');
  pass('scene: out-of-reach pick is infeasible as a skill but the request is not blocked (search_object ranks first)');
}
{
  // reachability term: 0.98 - 0.10 x distance / reach, clamped to 0.78..0.99. The clamp is only hit with distances the
  // real scene never produces, so it is tested on the function directly.
  const reach = (d: number) => feasibilityTermsFor('move_to_pose', { ...near, targetDistFromBase: d, approachScore: null }).reachability;
  close(reach(0.4), 0.93, 'half of the reach');
  close(reach(0), 0.98, 'at the base');
  close(reach(-1), 0.99, 'upper clamp');
  close(reach(3), 0.78, 'lower clamp');
  pass('reachability term: linear in distance, clamped to 0.78..0.99');
}
{
  // planner approach score caps collision feasibility only for pick, deliver_to_user and move_to_pose, and zero blocks them
  const zero = scoreAffordances('pick', false, { ...near, approachScore: 0 });
  assert.equal(zero.find((x) => x.skill_name === 'pick')!.combined_score, 0);
  const mid = scoreAffordances('pick', false, { ...near, approachScore: 0.5 });
  assert.equal(mid.find((x) => x.skill_name === 'pick')!.breakdown!.collision_free, 0.5);
  const place = scoreAffordances('place', false, { ...near, isHolding: true, approachScore: 0.1 });
  assert.equal(place.find((x) => x.skill_name === 'place')!.breakdown!.collision_free, 0.98, 'place is not capped by the approach');
  for (const k of ['deliver_to_user', 'move_to_pose']) assert.equal(scoreAffordances(k, false, { ...near, approachScore: 0.2 }).find((x) => x.skill_name === k)!.breakdown!.collision_free, 0.2, k);
  pass('planner approach score: caps pick, deliver_to_user and move_to_pose, zero scores zero');
}
{
  const miss: AffordanceScene = { ...near, targetDistFromBase: null, isTargetMissing: true, approachScore: null };
  const r = scoreAffordances('pick', false, miss);
  assert(r[0].combined_score >= AFFORDANCE_THRESHOLD, 'an unseen target does not block: the arm looks first');
  pass('scene: unseen target still passes (active perception)');
}
{
  const r = scoreAffordances('place', false, near);
  assert(r.find((x) => x.skill_name === 'place')!.combined_score < AFFORDANCE_THRESHOLD, 'place with an empty gripper is infeasible');
  pass('scene: place with an empty gripper is infeasible');
}
{
  for (const a of ['unknown', 'impossible', 'guardrail_test', 'explicit_blocked']) {
    const r = scoreAffordances(a, false, near);
    assert.deepEqual(r, zeroAffordances());
    assert(r.every((x) => x.combined_score === 0));
  }
  pass('ungrounded actions score zero for every skill');
}
{
  const r = scoreAffordances('pick', false, { ...near, approachScore: 0.1 });
  assert.equal(r.find((x) => x.skill_name === 'pick')!.breakdown!.collision_free, 0.1);
  const clear = scoreAffordances('pick', false, near).find((x) => x.skill_name === 'pick')!.breakdown!.collision_free;
  assert.equal(clear, 0.97, 'planner score above the table value does not raise it');
  pass('planner approach score caps collision feasibility');
}

console.log(`${n} unit groups passed`);
await import('./affordance-characterisation');
