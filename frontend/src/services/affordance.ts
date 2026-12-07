// SayCan-style affordance scoring for the web app: how useful a skill is for the request, how feasible it is in the
// current scene, and the combination that decides whether the arm acts. Pure functions, no simulator imports.
// The simulator-facing facts (what the arm holds, where the target is believed to be, whether a planner found an
// approach) are gathered by rosService and passed in as an AffordanceScene.
//
// The usefulness values are hand-set; they are not learned or measured.
import type { AffordanceScore } from '../types';

/** Candidate skills, in the order they are scored (ties keep this order after the sort). */
export const CANDIDATE_SKILLS = [
  'deliver_to_user',
  'search_object',
  'pick',
  'place',
  'move_to_pose',
  'open_gripper',
  'close_gripper',
  'go_home'
] as const;

/** combined = usefulness^USEFULNESS_EXPONENT x feasibility^FEASIBILITY_EXPONENT */
export const USEFULNESS_EXPONENT = 0.6;
export const FEASIBILITY_EXPONENT = 0.4;
/** The arm refuses a request whose best skill scores below this. */
export const AFFORDANCE_THRESHOLD = 0.30;

/** Actions that score zero for every skill without looking at the scene. */
export const UNGROUNDED_ACTIONS = ['unknown', 'impossible', 'guardrail_test', 'explicit_blocked'];
const LOOP_ACTIONS = ['clean_table', 'rerack_table', 'loop_task'];
const REACH_SKILLS = ['pick', 'deliver_to_user', 'place', 'move_to_pose'];

/** What the scorer needs to know about the scene. */
export interface AffordanceScene {
  /** The gripper holds an object. */
  isHolding: boolean;
  /** Distance of the believed target from the arm base, or null when the target has not been seen. */
  targetDistFromBase: number | null;
  /** The believed target is outside the arm's reach (only meaningful when targetDistFromBase is not null). */
  isTargetOutOfReach: boolean;
  /** A named target that the robot has not seen on the table yet. */
  isTargetMissing: boolean;
  /** Planner score of the approach to the target (0..1), or null when no approach was planned. */
  approachScore: number | null;
  /** Largest distance from the base the arm can work at; scales the reachability term. */
  maxTableReach: number;
}

export interface FeasibilityTerms {
  reachability: number;
  collision_free: number;
  object_state: number;
}

export function isLoopIntent(action: string, isLoopParam: unknown): boolean {
  return Boolean(isLoopParam) || LOOP_ACTIONS.includes(action);
}

export function isUngroundedAction(action: string): boolean {
  return UNGROUNDED_ACTIONS.includes(action);
}

/** True for a named target (not a sentinel such as none/all) that the robot has not seen on the table. */
export function isTargetMissing(targetName: string | null | undefined, action: string, isLoop: boolean, targetExistsOnTable: boolean): boolean {
  return Boolean(
    targetName &&
    targetName !== 'none' &&
    targetName !== 'all_objects' &&
    targetName !== 'all' &&
    targetName !== 'tabletop_workspace' &&
    !isLoop &&
    action !== 'clean_table' &&
    !targetExistsOnTable
  );
}

/** Hand-set usefulness of a skill for a requested action. */
export function usefulnessFor(skill: string, action: string, isLoop: boolean): number {
  let usefulness = 0.15;
  if (skill === action) {
    usefulness = 0.98;
  } else if (action === 'deliver_to_user') {
    if (skill === 'deliver_to_user') usefulness = 0.98;
    else if (skill === 'search_object') usefulness = 0.92;
    else if (skill === 'pick') usefulness = 0.82;
    else if (skill === 'move_to_pose') usefulness = 0.72;
    else if (skill === 'open_gripper') usefulness = 0.60;
    else if (skill === 'close_gripper') usefulness = 0.45;
    else usefulness = 0.18;
  } else if (action === 'search_object') {
    if (skill === 'search_object') usefulness = 0.99;
    else if (skill === 'move_to_pose') usefulness = 0.70;
    else if (skill === 'pick') usefulness = 0.25;
    else usefulness = 0.12;
  } else if (action === 'place') {
    if (skill === 'place') usefulness = 0.98;
    else if (skill === 'open_gripper') usefulness = 0.75;
    else if (skill === 'move_to_pose') usefulness = 0.70;
    else if (skill === 'search_object') usefulness = 0.45;
    else usefulness = 0.15;
  } else if (action === 'pick') {
    if (skill === 'pick') usefulness = 0.97;
    else if (skill === 'search_object') usefulness = 0.92;
    else if (skill === 'move_to_pose') usefulness = 0.70;
    else if (skill === 'open_gripper') usefulness = 0.60;
    else if (skill === 'close_gripper') usefulness = 0.55;
    else usefulness = 0.15;
  } else if (isLoop) {
    if (skill === 'search_object') usefulness = 0.96;
    else if (skill === 'pick') usefulness = 0.95;
    else if (skill === 'place') usefulness = 0.92;
    else if (skill === 'move_to_pose') usefulness = 0.85;
    else if (skill === 'open_gripper') usefulness = 0.75;
    else if (skill === 'go_home') usefulness = 0.85;
    else usefulness = 0.40;
  } else if (action === 'reset_table' || action === 'scatter_objects') {
    if (skill === 'go_home') usefulness = 0.96;
    else usefulness = 0.35;
  } else if (action === 'delete_all_objects' || action === 'delete_object') {
    if (skill === 'go_home') usefulness = 0.98;
    else usefulness = 0.35;
  } else if (action === 'go_home') {
    if (skill === 'go_home') usefulness = 0.98;
    else if (skill === 'move_to_pose') usefulness = 0.55;
    else usefulness = 0.15;
  } else if (action === 'open_gripper') {
    if (skill === 'open_gripper') usefulness = 0.98;
    else usefulness = 0.15;
  } else if (action === 'close_gripper') {
    if (skill === 'close_gripper') usefulness = 0.98;
    else usefulness = 0.15;
  }
  return usefulness;
}

/** Reachability, collision and object-state terms of a skill in the given scene. */
export function feasibilityTermsFor(skill: string, scene: AffordanceScene): FeasibilityTerms {
  let reachability = 0.94;
  let collision_free = 0.96;
  let object_state = 0.98;

  // Active perception: a target that has not been seen does not make the skill infeasible, the arm looks first.
  if (scene.isTargetMissing) {
    if (skill === 'search_object') {
      reachability = 0.95;
      collision_free = 0.98;
      object_state = 0.95;
    } else if (REACH_SKILLS.includes(skill)) {
      reachability = 0.94;
      collision_free = 0.96;
      object_state = 0.90;
    }
  } else if (scene.targetDistFromBase !== null) {
    if (scene.isTargetOutOfReach) {
      if (REACH_SKILLS.includes(skill)) {
        reachability = 0.05;
        collision_free = 0.30;
      }
    } else {
      reachability = Math.min(0.99, Math.max(0.78, 0.98 - (scene.targetDistFromBase / scene.maxTableReach) * 0.10));
    }
  }

  if (scene.isHolding) {
    if (skill === 'pick') {
      reachability = 0.25;
      collision_free = 0.40;
      object_state = 0.10; // gripper occupied
    } else if (skill === 'place' || skill === 'deliver_to_user') {
      reachability = 0.96;
      collision_free = 0.98;
      object_state = 0.99;
    } else if (skill === 'open_gripper') {
      reachability = 1.0;
      collision_free = 0.99;
      object_state = 0.99;
    } else if (skill === 'close_gripper') {
      reachability = 0.3;
      collision_free = 0.5;
      object_state = 0.15;
    }
  } else {
    if (skill === 'place') {
      reachability = 0.30;
      collision_free = 0.50;
      object_state = 0.10; // nothing in the gripper to place
    } else if (skill === 'pick') {
      if (!scene.isTargetOutOfReach) {
        reachability = 0.95;
        collision_free = 0.97;
        object_state = 0.98;
      }
    } else if (skill === 'deliver_to_user') {
      if (!scene.isTargetOutOfReach) {
        reachability = 0.94;
        collision_free = 0.96;
        object_state = 0.97;
      }
    } else if (skill === 'search_object') {
      reachability = 0.99;
      collision_free = 0.99;
      object_state = 0.99;
    }
  }

  // Collision feasibility comes from the planner when it ran
  if (scene.approachScore !== null && ['pick', 'deliver_to_user', 'move_to_pose'].includes(skill)) {
    collision_free = Math.min(collision_free, scene.approachScore);
  }
  return { reachability, collision_free, object_state };
}

export function feasibilityOf(terms: FeasibilityTerms): number {
  return Math.min(1.0, terms.reachability * terms.collision_free * terms.object_state);
}

/** Weighted product of usefulness and feasibility, clamped to 0..1. */
export function combineScore(usefulness: number, feasibility: number): number {
  const combined = Math.pow(usefulness, USEFULNESS_EXPONENT) * Math.pow(feasibility, FEASIBILITY_EXPONENT);
  return Math.min(1.0, Math.max(0.0, combined));
}

/** All candidate skills with a zero score (used for ungrounded requests). */
export function zeroAffordances(): AffordanceScore[] {
  return CANDIDATE_SKILLS.map((skill) => ({
    skill_name: skill,
    usefulness: 0.0,
    feasibility: 0.0,
    combined_score: 0.0,
    breakdown: { reachability: 0.0, collision_free: 0.0, object_state: 0.0 }
  }));
}

/** Score every candidate skill for a requested action in a scene, best first. */
export function scoreAffordances(action: string, isLoop: boolean, scene: AffordanceScene): AffordanceScore[] {
  if (isUngroundedAction(action)) return zeroAffordances();
  const results: AffordanceScore[] = CANDIDATE_SKILLS.map((skill) => {
    const terms = feasibilityTermsFor(skill, scene);
    const usefulness = usefulnessFor(skill, action, isLoop);
    const feasibility = feasibilityOf(terms);
    return {
      skill_name: skill,
      usefulness,
      feasibility,
      combined_score: combineScore(usefulness, feasibility),
      breakdown: { ...terms, fusion: 'weighted_product' }
    };
  });
  results.sort((a, b) => b.combined_score - a.combined_score);
  return results;
}

/** The guardrail rule: refuse when nothing scored, the best score is under the threshold, or the request is ungrounded. */
export function isBlockedByAffordance(top: AffordanceScore | undefined, action: string): boolean {
  return !top || top.combined_score < AFFORDANCE_THRESHOLD || action === 'unknown' || action === 'impossible' || action === 'guardrail_test';
}
