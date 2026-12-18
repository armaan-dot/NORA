// Commands given while the arm is busy wait their turn, and a held object is put down before the next pick.
//   npm run test:queue
// Runs the real rosService against the physics world. There is no renderer here, so the wrist camera is replaced by
// one that reports where the simulated objects really are. Needs public/nora_nlu_model.json (npm run build:nlu).
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

globalThis.fetch = (async () => ({ ok: true, status: 200, json: async () => JSON.parse(readFileSync('public/nora_nlu_model.json', 'utf8')) })) as any;

const { rosService } = await import('../src/services/rosService');
const { simWorld } = await import('../src/sim/world');
const { MAT } = await import('../src/sim/physics');
const svc: any = rosService;
await simWorld.ready;
await svc.nluReady;
svc.stayDisconnected = true;
svc.audioMuted = true;
svc.perceive = async () => {
  const seen = svc.catalogue
    .filter((o: any) => o.id !== svc.gripHolding?.id && simWorld.pose(o.id))
    .map((o: any) => {
      const p = simWorld.pose(o.id)!;
      return { id: o.id, position: { x: p.x, y: p.y, z: p.z }, label: o.name, confidence: 1, maskPixels: 1000, depthM: 0.5, truncated: false };
    });
  for (const d of seen) svc.perceived[d.id] = { position: d.position, stamp: Date.now(), misses: 0, refined: true };
  return svc.summarizePerception(seen);
};

const logs: string[] = [];
rosService.onLog((l) => logs.push(l.message));
const tick = () => new Promise((r) => setTimeout(r, 0));
const step = async () => { simWorld.advance(1 / 60); await tick(); };
async function until(what: string, cond: () => boolean) {
  for (let i = 0; i < 20000; i++) { if (cond()) return; await step(); }
  assert.fail(`timed out waiting for ${what}\n${logs.slice(-25).join('\n')}`);
}
async function finish(p: Promise<unknown>) {
  let done = false;
  void p.then(() => (done = true));
  await until('the commands to finish', () => done);
  for (let i = 0; i < 120; i++) await step(); // let everything come to rest
}
const pose = (id: string) => simWorld.pose(id)!;
const apart = (a: string, b: string) => Math.hypot(pose(a).x - pose(b).x, pose(a).z - pose(b).z);
const onMat = (id: string) => pose(id).x > MAT.x0 && pose(id).x < MAT.x1 && pose(id).z > MAT.z0 && pose(id).z < MAT.z1;

async function checkEnd(label: string) {
  const ball = { ...pose('tennis_ball') };
  for (let i = 0; i < 60; i++) await step();
  const moved = Math.hypot(pose('tennis_ball').x - ball.x, pose('tennis_ball').z - ball.z);
  assert(moved < 0.003, `${label}: the ball is still moving`);
  assert(pose('tennis_ball').y < 0.45 + 0.05, `${label}: the ball is not resting on the table (y ${pose('tennis_ball').y.toFixed(3)})`);
  assert(apart('tennis_ball', 'water') > 0.1, `${label}: the ball is ${apart('tennis_ball', 'water').toFixed(3)} m from the glass`);
  assert(onMat('water'), `${label}: the glass is not on the handover mat (${pose('water').x.toFixed(2)}, ${pose('water').z.toFixed(2)})`);
  assert.equal(svc.gripHolding, null, `${label}: something is still in the hand`);
  console.log(`PASS  ${label}: ball at (${pose('tennis_ball').x.toFixed(2)}, ${pose('tennis_ball').z.toFixed(2)}), ${apart('tennis_ball', 'water').toFixed(2)} m from the glass, glass on the mat`);
}
async function fresh() {
  rosService.resetToDefaultObjects();
  await finish(rosService.executeCommand('go home'));
  logs.length = 0;
}

// 1. The reported case: "thirsty" arrives while the arm is still busy with "bored".
{
  const a = rosService.executeCommand('I am bored');
  await until('the first task to be under way', () => logs.some((l) => l.includes('[Grasp]')));
  const b = rosService.executeCommand('I am thirsty');
  assert(logs.some((l) => l.startsWith('Queued')), 'the second command was not reported as queued');
  await finish(Promise.all([a, b]));
  assert(!logs.some((l) => l.includes('Task Cancelled')), 'the first task was cancelled');
  assert(logs.some((l) => l.includes('Grasp confirmed: [tennis_ball]')), 'the ball was never picked up');
  await checkEnd('queued while busy');
  if (process.env.SHOW) console.log(logs.filter((l) => /Parsed intent|Grasp confirmed|Set down|Released|^Queued|Step:|finished/.test(l)).join('\n'));
}

// 2. The arm has finished and is still holding the ball.
{
  await fresh();
  await finish(rosService.executeCommand('pick up the tennis ball'));
  assert.equal(svc.gripHolding?.id, 'tennis_ball', 'the ball was not picked up');
  await finish(rosService.executeCommand('I am thirsty'));
  await checkEnd('idle but holding');
}

// 3. Stop acts at once and drops what is waiting.
{
  await fresh();
  const a = rosService.executeCommand('pick up the tennis ball');
  const b = rosService.executeCommand('give me the water glass');
  await until('the first task to be under way', () => logs.some((l) => l.includes('[Grasp]')));
  const c = rosService.executeCommand('stop');
  await finish(Promise.all([a, b, c]));
  assert(!onMat('water'), 'the queued command ran after stop');
  assert(logs.some((l) => l.startsWith('Dropped 1 queued')), 'the queue was not cleared');
  console.log('PASS  stop: the task was abandoned and the queued command never ran');

  const d = rosService.executeCommand('pick up the tennis ball');
  const e = rosService.executeCommand('give me the water glass');
  for (let i = 0; i < 60; i++) await step();
  rosService.emergencyStop();
  await finish(Promise.all([d, e]));
  assert(!onMat('water'), 'the queued command ran after E-Stop');
  rosService.resetEmergencyStop();
  console.log('PASS  emergency stop: nothing queued survived it');
}
process.exit(0);
