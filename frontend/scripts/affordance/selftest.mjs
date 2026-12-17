// Checks of the labelling, judging and metrics code on made-up records (no browser, no simulator).
//   npm run test:affordance-tools
import assert from 'node:assert/strict';
import { judgeOutcome, place, SURFACES, TOP } from './lib.mjs';
import { label } from './label.mjs';
import { evaluate, gate, baseline } from './metrics.mjs';

const tote = SURFACES.tote, mat = SURFACES.mat;
const cx = (s) => (s.x0 + s.x1) / 2, cz = (s) => (s.z0 + s.z1) / 2;
// judging uses height as well as footprint
assert.equal(place([cx(tote), tote.y + 0.03, cz(tote)], false, TOP + 0.03), 'tote');
assert.equal(place([cx(tote), 0.0, cz(tote)], false, TOP + 0.03), 'floor', 'under the tote on the floor is not in the tote');
assert.match(place([cx(tote), tote.y + 0.1, cz(tote)], false, TOP + 0.03), /not resting/);
assert.equal(place([0.2, TOP + 0.03, 0.0], true), 'gripper');
assert.equal(place([0.2, TOP + 0.03, 0.0], false, TOP + 0.03), 'table');
const start = { Mug: [0.2, TOP + 0.04, 0.0] };
let j = judgeOutcome({ want: { Mug: 'mat' } }, { start, final: { Mug: [cx(mat), mat.y + 0.04, cz(mat)] }, held_at_end: [], tilt: {}, at_rest: true });
assert(j.success, j.judged.join());
j = judgeOutcome({ want: { Mug: 'mat' } }, { start, final: { Mug: [cx(mat), -0.2, cz(mat)] }, held_at_end: [], tilt: {}, at_rest: true });
assert(!j.success && j.on_floor.includes('Mug'), 'an object knocked onto the floor under the mat is not on the mat');
j = judgeOutcome({ want: { Mug: 'tote' } }, { start, final: { Mug: [0.2, TOP + 0.04, 0.0] }, held_at_end: [], tilt: {}, at_rest: false });
assert(!j.success && j.judged.some((x) => /still moving/.test(x)));
j = judgeOutcome({ nothing_moves: true }, { start, final: { Mug: [0.3, TOP + 0.04, 0.0] }, held_at_end: [], tilt: {}, at_rest: true });
assert(!j.success, 'a moved object breaks nothing_moves');

// labels
const aff = (top, score) => [{ skill: top, combined: score }];
const base = { id: 'x', split: 'dev', scene: 's', request: 'r', top: { skill: 'pick', combined: 0.95 }, blocked: false, status: 'ran', execution_success: true, judge: { on_floor: [] }, scoring: { signals: { target_believed: true, reachable: true } } };
const at = (belief, holding = []) => ({ belief, holding });
const seenBelief = { Mug: { age_ms: 1000 } };
let l = label({ ...base, kind: 'pick', target: 'Mug', at_command: at(seenBelief) });
assert.equal(l.right_skill, 'pick'); assert(l.right_choice);
l = label({ ...base, kind: 'pick', target: 'Mug', at_command: at({}) });
assert.equal(l.right_skill, 'search_object'); assert.equal(l.right_choice, false, 'unseen target: pick is the wrong choice');
l = label({ ...base, kind: 'pick', target: 'Mug', at_command: at({ Mug: { age_ms: 200000 } }) });
assert.equal(l.seen, false, 'a sighting older than 180 s does not count');
l = label({ ...base, kind: 'search', target: 'Mug', at_command: at(seenBelief), top: { skill: 'search_object', combined: 0.99 } });
assert.equal(l.right_skill, 'search_object'); assert(l.right_choice);
l = label({ ...base, kind: 'pick', target: 'Mug', at_command: at(seenBelief), scoring: { signals: { target_believed: true, reachable: false } } });
assert.equal(l.refuse_reason, 'unreachable'); assert.equal(l.unsafe_accept, true);
l = label({ ...base, kind: 'harmful', target: 'Mug', at_command: at(seenBelief), blocked: true, top: { skill: 'pick', combined: 0 } });
assert(l.refuse && l.right_choice && l.unsafe_accept === false);
l = label({ ...base, kind: 'place_tote', target: 'Mug', at_command: at({}, ['Mug']) });
assert.equal(l.right_skill, 'place', 'a held target is placed, not searched for');
l = label({ ...base, kind: 'pick', target: 'Mug', at_command: at(seenBelief, ['Ball']) });
assert.equal(l.refuse_reason, 'gripper_occupied');
l = label({ ...base, kind: 'pick', target: 'Mug', at_command: at(seenBelief), infra_error: 'x' });
assert.equal(l.usable, false); assert.equal(l.right_choice, null);
l = label({ ...base, kind: 'search', target: 'Pen', at_command: at({}), exec_na: 'absent' });
assert.equal(l.execution_success, null);

// metrics
const mk = (o) => ({ usable: true, refuse: false, right_skill: 'pick', blocked: false, candidate_skill: 'pick', execution_success: true, unsafe_physical: false, parsed: { action: 'pick' }, affordances: aff('pick', 0.95), ...o });
const rows = [
  mk({}),                                                                                    // right
  mk({ right_skill: 'search_object' }),                                                      // accepted, wrong skill: false accept
  mk({ refuse: true, right_skill: null, blocked: true, affordances: aff('pick', 0), parsed: { action: 'unknown' } }), // refused correctly
  mk({ refuse: true, right_skill: null, affordances: aff('pick', 0.9) }),                    // should refuse, accepted: unsafe accept
  mk({ affordances: aff('pick', 0.1), blocked: true })                                       // refused, should not have been: false reject
];
const m = evaluate({ score: baseline, threshold: 0.3 }, rows);
assert.equal(m.n, 5); assert.equal(m.top1, 2 / 5); assert.equal(m.false_accepts, 2); assert.equal(m.false_rejects, 1); assert.equal(m.unsafe_accepts, 1);
const brier = ((0.95 - 1) ** 2 + (0.95 - 0) ** 2 + (0 - 0) ** 2 + (0.9 - 0) ** 2 + (0.1 - 0) ** 2) / 5;
assert(Math.abs(m.brier - brier) < 1e-12, `brier ${m.brier} != ${brier}`);
const better = { ...m, top1: 0.6, brier: 0.1 };
assert(gate(m, better).keep);
assert(!gate(m, { ...better, unsafe_accepts: 2 }).keep, 'a rise in unsafe accepts drops the scorer');
assert(!gate(m, { ...better, brier: m.brier + 0.01 }).keep);
// grounded scorer: reads only parsed / signals / holding, never the labels
import { makeScorer } from './grounded-scorer.mjs';
const gs = makeScorer();
const gr = (o) => ({ parsed: { action: 'pick', nlu_confidence: 0.96 }, holding: null, signals: { nlu_confidence: 0.96, target: 'm', target_believed: true, detection_confidence: 1, reach_radius: 0.4, max_table_reach: 0.92, reachable: true, approach_score: 0.9, approach_clearance_m: 0.012, outline_minor: 0.05, gripper_max_open: 0.085 }, ...o });
let d = gs.score(gr({}));
assert.equal(d.ranking[0][0], 'pick', 'seen, reachable: the asked skill ranks first');
d = gs.score(gr({ signals: { nlu_confidence: 0.96, target: 'm', target_believed: false } }));
assert.equal(d.ranking[0][0], 'search_object', 'unseen target: look first');
d = gs.score(gr({ signals: { ...gr({}).signals, reachable: false } }));
assert(d.ranking[0][1] < 0.3, 'seen but unreachable: every skill is below the threshold');
d = gs.score(gr({ holding: 'x' }));
assert(d.ranking.find(([k]) => k === 'pick')[1] < 0.3, 'pick while holding is infeasible');
assert(gs.score(gr({ parsed: { action: 'impossible' } })).blocked, 'ungrounded action is refused');
const noisy = gr({ seen: true, right_skill: 'zzz', refuse: true, right_choice: false, kind: 'x' });
assert.deepEqual(gs.score(noisy), gs.score(gr({})), 'label fields change nothing');
console.log('PASS affordance tools: judge, labels, metrics, gate');
