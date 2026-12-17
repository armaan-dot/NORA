// Affordance score built from grounded signals instead of hand-set tables: how sure the parser was, whether the target is
// on the table in the robot's belief, whether the arm can reach it, whether the planner found a clear approach, and whether
// the object fits the open gripper. Pure functions. The parameters are the defaults that were tested on recorded simulator
// trials (scripts/affordance/grounded-scorer.mjs is the offline twin; test:grounded-agreement checks both give the same result).
//
//   score(skill) = usefulness^A x feasibility^(1 - A); the request is refused when the best score is under 0.30
//   usefulness   asked skill: nlu confidence; search_object when a named target is not believed on the table: nlu confidence;
//                any other skill: OTHER x confidence; search_object when the target is believed: SEEN_SEARCH x confidence
//   feasibility  product of terms, each FLOOR + (1 - FLOOR) x signal; a signal that is missing counts as 1
import type { AffordanceScore } from '../types';
import { CANDIDATE_SKILLS, UNGROUNDED_ACTIONS } from './affordance';

export interface GroundedParams {
  A: number; OTHER: number; SEEN_SEARCH: number;
  FLOOR_REACH: number; FLOOR_CLEARANCE: number; FLOOR_DETECTION: number; FLOOR_WIDTH: number;
  OCCUPIED: number; threshold: number;
}
export const GROUNDED_DEFAULTS: GroundedParams = { A: 0.6, OTHER: 0.1, SEEN_SEARCH: 0.1, FLOOR_REACH: 0.05, FLOOR_CLEARANCE: 0.3, FLOOR_DETECTION: 0.5, FLOOR_WIDTH: 0.5, OCCUPIED: 0.1, threshold: 0.30 };

/** What the scorer reads. Same fields, same units as the `signals` the trial harness records. */
export interface GroundedSignals {
  nlu_confidence?: number | null;
  /** The target named by the parsed intent (null/undefined/'' when the request names none). */
  target?: string | null;
  /** The named target is in the robot's belief (seen on the table recently). */
  target_believed?: boolean;
  detection_confidence?: number | null;
  /** Distance of the believed target from the arm base, the arm's reach, and the kinematics' verdict. */
  reach_radius?: number | null;
  max_table_reach?: number | null;
  reachable?: boolean | null;
  /** The planner's approach check: its score and the clearance it found (m). */
  approach_score?: number | null;
  approach_clearance_m?: number | null;
  /** Measured narrow side of the object (m), else the expected grasp width of its kind, and the open gripper width. */
  outline_minor?: number | null;
  grasp_width?: number | null;
  gripper_max_open?: number | null;
}

/** The parser's confidence is the classifier's raw probability for its best action; for a parse the app accepts it can be near 0
 * (many close actions), which says nothing against the request. It scales usefulness only down to this floor. */
export const NLU_FLOOR = 0.5;
const USES: Record<string, string[]> = {
  reach: ['pick', 'deliver_to_user', 'place', 'move_to_pose'],
  clearance: ['pick', 'deliver_to_user', 'move_to_pose'],
  detection: ['pick', 'deliver_to_user'],
  width: ['pick', 'deliver_to_user']
};
const LOOPS = ['clean_table', 'rerack_table', 'loop_task'];
const clamp01 = (x: number) => Math.min(1, Math.max(0, x));
const num = (x: unknown): number | null => (typeof x === 'number' && Number.isFinite(x) ? x : null);
const term = (floor: number, signal: number | null | undefined) => (signal === null || signal === undefined ? 1 : floor + (1 - floor) * signal);

/** The skill a parsed action asks for: place with an empty gripper starts with a pick, loops work through objects by picking. */
function askedSkill(action: string, holding: boolean): string | null {
  if (action === 'place') return holding ? 'place' : 'pick';
  if (LOOPS.includes(action)) return 'pick';
  return (CANDIDATE_SKILLS as readonly string[]).includes(action) ? action : null;
}

/** Score every candidate skill for a parsed action, best first. Ungrounded actions score zero for every skill. */
export function groundedScoreAffordances(action: string, holding: boolean, s: GroundedSignals, P: GroundedParams = GROUNDED_DEFAULTS): AffordanceScore[] {
  if (UNGROUNDED_ACTIONS.includes(action)) {
    return CANDIDATE_SKILLS.map((skill) => ({ skill_name: skill, usefulness: 0, feasibility: 0, combined_score: 0, breakdown: { reachability: 0, collision_free: 0, object_state: 0 } }));
  }
  const believed = Boolean(s.target_believed);
  const radius = num(s.reach_radius), maxReach = num(s.max_table_reach);
  const width = num(s.outline_minor) ?? num(s.grasp_width), open = num(s.gripper_max_open);
  const approach = num(s.approach_score), clearance = num(s.approach_clearance_m);
  const detection = believed ? num(s.detection_confidence) : null;
  const reachMargin = believed && radius !== null && maxReach ? (s.reachable === false ? 0 : clamp01((maxReach - radius) / maxReach)) : null;
  const clearanceSig = believed && approach !== null ? (approach <= 0.1 ? 0 : clearance === null ? null : clamp01(clearance / 0.02)) : null;
  const widthFit = believed && width !== null && open ? clamp01((open - width) / (open / 2)) : null;
  const conf = Math.max(num(s.nlu_confidence) ?? 1, NLU_FLOOR);
  const named = Boolean(s.target);
  const asked = askedSkill(action, holding);

  const results = CANDIDATE_SKILLS.map((skill): AffordanceScore => {
    let u: number;
    if (skill === asked) u = conf;
    else if (skill === 'search_object') u = named && !believed && !holding ? conf : P.SEEN_SEARCH * conf;
    else u = P.OTHER * conf;
    const reach = USES.reach.includes(skill) ? term(P.FLOOR_REACH, reachMargin) : 1;
    const clear = USES.clearance.includes(skill) ? term(P.FLOOR_CLEARANCE, clearanceSig) : 1;
    const det = USES.detection.includes(skill) ? term(P.FLOOR_DETECTION, believed ? detection : named && !holding ? 0 : null) : 1;
    const wid = USES.width.includes(skill) ? term(P.FLOOR_WIDTH, widthFit) : 1;
    let state = det * wid;
    if (holding && skill === 'pick') state *= P.OCCUPIED;
    if (!holding && skill === 'place') state *= P.OCCUPIED;
    const f = reach * clear * state;
    return {
      skill_name: skill,
      usefulness: u,
      feasibility: f,
      combined_score: Math.pow(Math.max(u, 0), P.A) * Math.pow(Math.max(f, 0), 1 - P.A),
      breakdown: { reachability: reach, collision_free: clear, object_state: state, fusion: 'grounded_weighted_product' }
    };
  });
  return results.sort((a, b) => b.combined_score - a.combined_score);
}
