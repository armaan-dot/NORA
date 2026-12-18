// Grounded signals for a trial row, taken from what the app already computes (recorded by the harness at the moment of scoring):
//   nlu_confidence         the intent parser's confidence in its parse (0..1)
//   detection_confidence   the camera pipeline's confidence in the target's label at its latest sighting (0..1; null when unseen)
//   reach_margin           (max table reach - target radius from the arm base) / max table reach, clamped to 0..1; 0 when the kinematics
//                          say the point is not reachable
//   collision_clearance    planner clearance of the approach, clamped to 0..1 over 0..20 mm (the same 20 mm the app's score saturates at);
//                          0 when the planner found no collision-free approach (approach_score <= 0.1)
//   width_fit              how comfortably the object's measured narrow side (or, without a measurement, the expected grasp width of
//                          its kind) fits the open gripper: 1 at half the opening or less, falling to 0 at the full opening
//   believed               the target is in the robot's belief
// These are plain numbers for a scorer to use; nothing here decides anything. `raw` holds the unnormalised values.
// CSV: node scripts/affordance/signals.mjs --in labelled.jsonl > signals.csv
import { readFileSync } from 'node:fs';

const clamp01 = (x) => Math.min(1, Math.max(0, x));
const num = (x) => (typeof x === 'number' && Number.isFinite(x) ? x : null);

export function groundedSignals(row) {
  const s = row.signals ?? {};
  const believed = Boolean(s.target_believed);
  const radius = num(s.reach_radius), maxReach = num(s.max_table_reach);
  const width = num(s.outline_minor) ?? num(s.grasp_width), open = num(s.gripper_max_open);
  const approach = num(s.approach_score), clearance = num(s.approach_clearance_m);
  return {
    nlu_confidence: num(s.nlu_confidence) ?? num(row.parsed?.nlu_confidence),
    detection_confidence: believed ? num(s.detection_confidence) : null,
    reach_margin: believed && radius !== null && maxReach ? (s.reachable === false ? 0 : clamp01((maxReach - radius) / maxReach)) : null,
    collision_clearance: believed && approach !== null ? (approach <= 0.1 ? 0 : clearance === null ? null : clamp01(clearance / 0.02)) : null,
    width_fit: believed && width !== null && open ? clamp01((open - width) / (open / 2)) : null,
    believed,
    raw: { radius, max_reach: maxReach, reachable: s.reachable ?? null, approach_score: approach, approach_clearance_m: clearance, width, gripper_max_open: open, nearest_believed_object_m: num(s.nearest_believed_object_m), belief_age_ms: num(s.belief_age_ms) }
  };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const file = process.argv[process.argv.indexOf('--in') + 1];
  if (!file || process.argv.indexOf('--in') < 0) { console.error('usage: signals.mjs --in labelled.jsonl > signals.csv'); process.exit(2); }
  const cols = ['nlu_confidence', 'detection_confidence', 'reach_margin', 'collision_clearance', 'width_fit'];
  console.log(['id', 'split', 'kind', 'seen', 'refuse', 'right_choice', 'execution_success', 'candidate_skill', 'candidate_score', ...cols].join(','));
  for (const l of readFileSync(file, 'utf8').split('\n').filter(Boolean)) {
    const r = JSON.parse(l), g = groundedSignals(r);
    console.log([r.id, r.split, r.kind, r.seen, r.refuse, r.right_choice, r.execution_success, r.candidate_skill, r.candidate_score, ...cols.map((c) => g[c])].map((v) => v ?? '').join(','));
  }
}
