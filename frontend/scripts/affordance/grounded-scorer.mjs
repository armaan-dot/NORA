// Candidate replacement for the hand-set affordance score, built from grounded signals (see signals.mjs). Offline, for tuning
// and evaluation on recorded trials; it is NOT in the app. If it beats the baseline on the test split it gets ported to
// src/services/affordance.ts, with the same parameters.
//
//   score(skill) = usefulness(skill)^A  x  feasibility(skill)^(1 - A)          (same weighted product, same 0.30 refusal rule)
//   usefulness   how well the skill answers the parsed request, given how sure the parser was and what the robot has seen
//     asked skill (the parsed action; place with an empty gripper asks for pick, loops ask for pick)   nlu_confidence
//     search_object when the target is not believed on the table (the arm must look first)      nlu_confidence
//     search_object for a search request          nlu_confidence
//     any other skill                              OTHER x nlu_confidence
//     search_object when the target IS believed    SEEN_SEARCH x nlu_confidence
//   feasibility  product of terms, each = FLOOR + (1 - FLOOR) x signal, only for the skills that use it:
//     reach       reach_margin (0 when the kinematics say unreachable)            pick, deliver_to_user, place, move_to_pose
//     clearance   collision_clearance (planner clearance, 0 = no approach)         pick, deliver_to_user, move_to_pose
//     detection   detection_confidence of the target; 0 when a named target is not believed on the table (nothing was detected)   pick, deliver_to_user
//     width       width_fit (narrow side against the open gripper)                pick, deliver_to_user
//     gripper     holding something: pick infeasible; place / deliver need a held object
//   A signal that was not recorded (target not believed, planner not run) counts as 1: the term is neutral.
// Only `parsed`, `signals` and `holding` of a row are read, never the labels, and the parameters below are tuned on the dev
// split only (tune.mjs). Parameter names carry no scene, object or sentence.
import { readFileSync, existsSync } from 'node:fs';
import { groundedSignals } from './signals.mjs';

export const SKILLS = ['deliver_to_user', 'search_object', 'pick', 'place', 'move_to_pose', 'open_gripper', 'close_gripper', 'go_home'];
export const UNGROUNDED = ['unknown', 'impossible', 'guardrail_test', 'explicit_blocked'];
// The parser's confidence is the classifier's raw probability for its best action; for a parse the app accepts it can be near 0 (many
// close actions), which says nothing against the request. It scales usefulness only down to this floor.
export const NLU_FLOOR = 0.5;
export const DEFAULTS = { A: 0.6, OTHER: 0.1, SEEN_SEARCH: 0.1, FLOOR_REACH: 0.05, FLOOR_CLEARANCE: 0.3, FLOOR_DETECTION: 0.5, FLOOR_WIDTH: 0.5, OCCUPIED: 0.1, threshold: 0.30 };
const USES = {
  reach: ['pick', 'deliver_to_user', 'place', 'move_to_pose'],
  clearance: ['pick', 'deliver_to_user', 'move_to_pose'],
  detection: ['pick', 'deliver_to_user'],
  width: ['pick', 'deliver_to_user']
};
// The skill a parsed action asks for. A place request with an empty gripper starts with a pick (the app's transfer plan does), and
// the loop actions (clean the table, loops) work through objects, so they ask for a pick.
const LOOPS = ['clean_table', 'rerack_table', 'loop_task'];
const askedSkill = (action, holding) => {
  if (action === 'place') return holding ? 'place' : 'pick';
  if (LOOPS.includes(action)) return 'pick';
  return SKILLS.includes(action) ? action : null;
};
const term = (floor, signal) => (signal === null || signal === undefined ? 1 : floor + (1 - floor) * signal);

export function makeScorer(params = {}) {
  const P = { ...DEFAULTS, ...params };
  const score = (row) => {
    const action = row.parsed?.action;
    if (UNGROUNDED.includes(action)) return { ranking: SKILLS.map((s) => [s, 0]), blocked: true };
    const g = groundedSignals({ signals: row.signals, parsed: row.parsed });
    const conf = Math.max(g.nlu_confidence ?? 1, NLU_FLOOR);
    const holding = Boolean(row.holding);
    const asked = askedSkill(action, holding);
    const named = Boolean(row.signals?.target ?? row.parsed?.target);
    const ranking = SKILLS.map((skill) => {
      let u;
      if (skill === asked) u = conf;
      else if (skill === 'search_object') u = (row.signals?.target ?? row.parsed?.target) && !g.believed && !holding ? conf : P.SEEN_SEARCH * conf;
      else u = P.OTHER * conf;
      let f = 1;
      if (USES.reach.includes(skill)) f *= term(P.FLOOR_REACH, g.reach_margin);
      if (USES.clearance.includes(skill)) f *= term(P.FLOOR_CLEARANCE, g.collision_clearance);
      if (USES.detection.includes(skill)) f *= term(P.FLOOR_DETECTION, g.believed ? g.detection_confidence : named && !holding ? 0 : null);
      if (USES.width.includes(skill)) f *= term(P.FLOOR_WIDTH, g.width_fit);
      if (holding && skill === 'pick') f *= P.OCCUPIED;
      if (!holding && skill === 'place') f *= P.OCCUPIED;
      return [skill, Math.pow(Math.max(u, 0), P.A) * Math.pow(Math.max(f, 0), 1 - P.A)];
    }).sort((a, b) => b[1] - a[1]);
    return { ranking };
  };
  return { score, threshold: P.threshold, params: P };
}

// Used by metrics.mjs as `--scorer scripts/affordance/grounded-scorer.mjs`: reads grounded-params.json next to this file if tuned.
const paramFile = new URL('./grounded-params.json', import.meta.url);
const tuned = existsSync(paramFile) ? JSON.parse(readFileSync(paramFile, 'utf8')) : {};
const built = makeScorer(tuned);
export default built.score;
export const threshold = built.threshold;
