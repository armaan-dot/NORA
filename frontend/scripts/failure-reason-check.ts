// Failure dialog reason tests.
//   npm run test:failure-reason
import assert from 'node:assert/strict';
import { AFFORDANCE_THRESHOLD } from '../src/services/affordance';
import { failureKind, failureLabels } from '../src/services/failureReason';

const below = AFFORDANCE_THRESHOLD - 0.1;
const above = 0.94;

assert.equal(failureKind({ score: below }), 'below_threshold');
assert(failureLabels({ score: below }).badge.includes('below'));

const missing = { score: above, isMissingObject: true };
assert.equal(failureKind(missing), 'object_missing');
assert(!/below/i.test(failureLabels(missing).badge + failureLabels(missing).status), 'must not claim below threshold');
assert.equal(failureKind({ score: above }), 'execution');

assert.equal(failureKind({ score: 0, isExplicit: true }), 'explicit');
assert.equal(failureKind({ score: 0, isPhysicalTask: true }), 'physical');
assert.equal(failureKind({ score: 0, isExplicit: true, isPhysicalTask: true }), 'explicit');
// failed after the plan started, on an object the app knows: not "not found", not "not started"
const lift = { score: above, duringExecution: true };
assert.equal(failureKind(lift), 'during_execution');
const liftText = Object.values(failureLabels(lift)).join(' ');
assert(!/not found|not started|below|reject/i.test(liftText), liftText);
assert.equal(failureKind({ score: above, duringExecution: true, isMissingObject: true }), 'during_execution');
// rejected before the plan started
assert.match(failureLabels({ score: above, isMissingObject: true }).status, /Not started/);
assert.match(failureLabels({ score: below }).kicker, /not started/i);
console.log('failure reason tests passed');
