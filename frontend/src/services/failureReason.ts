import { AFFORDANCE_THRESHOLD } from './affordance';

export type FailureKind = 'explicit' | 'physical' | 'during_execution' | 'object_missing' | 'below_threshold' | 'execution';

export interface FailureFacts {
  isExplicit?: boolean;
  isPhysicalTask?: boolean;
  isMissingObject?: boolean;
  // true when the arm had already started the plan (grasp, lift or tracking failed)
  duringExecution?: boolean;
  score: number;
  threshold?: number;
}

// Why a task was rejected, in priority order. A missing object is named as such even when the score is also low.
export function failureKind(f: FailureFacts): FailureKind {
  if (f.isExplicit) return 'explicit';
  if (f.isPhysicalTask) return 'physical';
  if (f.duringExecution) return 'during_execution';
  if (f.isMissingObject) return 'object_missing';
  if (f.score < (f.threshold ?? AFFORDANCE_THRESHOLD)) return 'below_threshold';
  return 'execution';
}

export function failureLabels(f: FailureFacts): { badge: string; status: string; kicker: string; pill: string } {
  const t = (f.threshold ?? AFFORDANCE_THRESHOLD).toFixed(2);
  const before = { kicker: 'Task not started', pill: 'Rejected' };
  switch (failureKind(f)) {
    case 'explicit': return { ...before, badge: 'Explicit language', status: 'Not started: explicit language' };
    case 'physical': return { ...before, badge: 'Physical task, not a tabletop action', status: 'Not started: physical task' };
    case 'during_execution': return { kicker: 'Task failed', pill: 'Failed', badge: 'Failed while carrying out the task', status: 'Started, then failed' };
    case 'object_missing': return { ...before, badge: 'Object not found', status: 'Not started: object not found' };
    case 'below_threshold': return { ...before, badge: `Score below the ${t} threshold`, status: 'Not started: score too low' };
    default: return { ...before, badge: 'Score passed, but the task was rejected', status: 'Not started: task was rejected' };
  }
}
