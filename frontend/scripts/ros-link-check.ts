// Does the app keep one rosbridge connection, and keep reading the arm while connected?   npm run test:ros-link
// Runs the app's service in Node against a stand-in WebSocket, so it needs no ROS. One part per process, because the
// service is a single instance: joint | connection | late | off | decode
import { rosService } from '../src/services/rosService';
import { simWorld } from '../src/sim/world';

type Handler = (e: unknown) => void;
class FakeSocket {
  static all: FakeSocket[] = [];
  static CONNECTING = 0; static OPEN = 1; static CLOSING = 2; static CLOSED = 3;
  /** What happens to new sockets: 'open' and 'refuse' act by themselves, 'wait' leaves it to the test. */
  static server: 'wait' | 'open' | 'refuse' = 'wait';
  readyState = 0;
  sent: any[] = [];
  onopen: Handler | null = null; onclose: Handler | null = null; onerror: Handler | null = null; onmessage: Handler | null = null;
  private l: Record<string, Handler[]> = {};
  constructor(public url: string) { FakeSocket.all.push(this); const s = FakeSocket.server; if (s !== 'wait') setTimeout(() => (s === 'open' ? this.open() : this.fail()), 5); }
  addEventListener(t: string, h: Handler) { (this.l[t] ??= []).push(h); }
  removeEventListener() { /* not needed */ }
  private fire(t: string, e: unknown) { (this as any)['on' + t]?.(e); this.l[t]?.forEach((h) => h(e)); }
  open() { this.readyState = 1; this.fire('open', {}); }
  fail() { this.readyState = 3; this.fire('error', {}); this.fire('close', { code: 1006 }); }
  close() { if (this.readyState >= 2) return; this.readyState = 2; setTimeout(() => { this.readyState = 3; this.fire('close', { code: 1000 }); }, 5); }
  send(d: string) { this.sent.push(JSON.parse(d)); }
}
(globalThis as any).WebSocket = FakeSocket;
const tick = (ms = 20) => new Promise((r) => setTimeout(r, ms));
const settled = async () => { // every socket made so far has been opened or refused
  for (let n = -1, same = 0; same < 5; await tick()) { same = n === FakeSocket.all.length && !FakeSocket.all.some((s) => s.readyState % 2 === 0) ? same + 1 : 0; n = FakeSocket.all.length; }
};
const URL_A = 'ws://localhost:9090', URL_B = 'ws://localhost:9191';
let failed = 0;
const check = (name: string, ok: boolean, detail: unknown) => { if (!ok) failed++; console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}: ${JSON.stringify(detail)}`); };
const subs = (topic: string) => FakeSocket.all.filter((s) => s.readyState === 1).flatMap((s) => s.sent).filter((m) => m.op === 'subscribe' && m.topic === topic).length;
const live = () => FakeSocket.all.filter((s) => s.readyState === 1).length;

/** Runs one command with the physics stepped along, and returns the last stage it reported. */
async function run(text: string): Promise<string> {
  let stage = '', done = false;
  const off = rosService.onPipelineProgress((e) => { if (e.stage) stage = e.stage; });
  void rosService.executeCommand(text).then(() => (done = true));
  for (let i = 0; i < 6000 && !done; i++) { simWorld.advance(1 / 60); await tick(1); }
  off();
  return done ? stage : `still running at ${stage}`;
}
const HOME = 'move to the home position';

const which = process.argv[2];
await simWorld.ready;

if (which === 'connection') {
  // React StrictMode runs the effect twice on mount; both calls come before any socket has opened.
  rosService.init(URL_A); rosService.init(URL_A);
  await tick();
  FakeSocket.all.forEach((s) => s.open());
  await tick(50);
  check('two init() calls before the first opens leave one live socket', live() === 1, { created: FakeSocket.all.length, live: live() });
  check('one subscription to /nora/command', subs('/nora/command') === 1, subs('/nora/command'));
  check('connected', rosService.isConnected(), rosService.isConnected());

  // Another address chosen while connected, and the old socket closes late
  rosService.init(URL_B);
  check('not connected while the new address is opening', !rosService.isConnected(), rosService.isConnected());
  await tick();
  const b = FakeSocket.all.filter((s) => s.url.includes('9191'));
  b.forEach((s) => s.open());
  await tick(50);
  check('still connected after the replaced connection has closed', rosService.isConnected() && live() === 1, { connected: rosService.isConnected(), live: live() });

  // Replaced before it ever opened: the late socket must be closed and ignored
  rosService.init('ws://localhost:9292');
  await tick();
  const late = FakeSocket.all.at(-1)!;
  rosService.init(URL_A);
  await tick();
  FakeSocket.all.at(-1)!.open();
  if (late.readyState === 0) late.open();
  await tick(50);
  check('a replaced connection that opens late is closed', live() === 1 && rosService.isConnected(), { live: live(), connected: rosService.isConnected(), url: FakeSocket.all.find((s) => s.readyState === 1)?.url });

  // The server goes away: the same address can be tried again
  FakeSocket.all.find((s) => s.readyState === 1)!.fail();
  check('disconnected when the live connection closes', !rosService.isConnected(), rosService.isConnected());
  const n = FakeSocket.all.length;
  rosService.init(URL_A);
  await tick();
  check('the same address can be connected again', FakeSocket.all.length === n + 1, FakeSocket.all.length - n);
} else if (which === 'late') {
  // ROS is started after the page: the next command connects, once
  FakeSocket.server = 'refuse';
  rosService.init(URL_A); rosService.init(URL_A);
  await tick(100);
  await settled();
  check('refused at first', !rosService.isConnected() && live() === 0, { created: FakeSocket.all.length });
  const before = FakeSocket.all.length;
  FakeSocket.server = 'open';
  const stage = await run(HOME);
  await settled();
  check('one command makes exactly one connection', FakeSocket.all.length === before + 1 && live() === 1 && rosService.isConnected(), { new: FakeSocket.all.length - before, live: live() });
  check('one subscription to /nora/command', subs('/nora/command') === 1, subs('/nora/command'));
  check('the command finishes', stage === 'DONE', stage);
  await run(HOME);
  check('the next command keeps that connection', FakeSocket.all.length === before + 1 && live() === 1, { new: FakeSocket.all.length - before });

  // Lost in the middle of a task: nothing is opened before the next command
  const task = run(HOME);
  await tick(100);
  check('a task is running', rosService.isTaskExecuting(), rosService.isTaskExecuting());
  FakeSocket.all.find((s) => s.readyState === 1)!.fail();
  const lost = await task;
  check('no new connection in the middle of a task, which still finishes', FakeSocket.all.length === before + 1 && lost === 'DONE', { new: FakeSocket.all.length - before, stage: lost });
  await run(HOME);
  await settled();
  check('the next command connects again', FakeSocket.all.length === before + 2 && live() === 1, { new: FakeSocket.all.length - before, live: live() });

  // Disconnected on purpose: commands leave it that way
  rosService.disconnect();
  await tick(50);
  const asked = await run(HOME);
  check('no connection after disconnect()', FakeSocket.all.length === before + 2 && live() === 0 && asked === 'DONE', { new: FakeSocket.all.length - before, live: live(), stage: asked });
  rosService.init(URL_A);
  await tick(50);
  check('init() connects after disconnect()', rosService.isConnected() && live() === 1, { live: live() });
} else if (which === 'off') {
  FakeSocket.server = 'refuse';
  rosService.init(URL_A);
  await tick(100);
  await settled();
  for (let i = 1; i <= 2; i++) {
    const before = FakeSocket.all.length;
    const stage = await run(HOME);
    await settled();
    check(`without ROS command ${i} finishes, after one refused try`, stage === 'DONE' && FakeSocket.all.length === before + 1 && !rosService.isConnected(), { stage, tries: FakeSocket.all.length - before });
  }
  // A server that never answers must not hold the command up
  FakeSocket.server = 'wait';
  const before = FakeSocket.all.length;
  const stages = [await run(HOME), await run(HOME)];
  await tick(100);
  check('commands finish while a connection is still opening, and do not open more', stages.every((s) => s === 'DONE') && FakeSocket.all.length === before + 1, { stages, tries: FakeSocket.all.length - before });
} else if (which === 'decode') {
  // roslib reports a message it cannot decode as an error, while the socket stays open
  rosService.init(URL_A);
  await tick();
  FakeSocket.all.forEach((s) => s.open());
  await tick(50);
  const s0 = FakeSocket.all[0];
  (s0 as any).onmessage?.({ data: 'not json {' });
  await tick(20);
  check('still connected after an undecodable message', rosService.isConnected() && s0.readyState === 1, { connected: rosService.isConnected(), open: s0.readyState === 1 });
  FakeSocket.server = 'open';
  const stage = await run(HOME);
  await settled();
  check('a command afterwards keeps that one connection', rosService.isConnected() && FakeSocket.all.length === 1 && stage === 'DONE', { connected: rosService.isConnected(), sockets: FakeSocket.all.length, stage });
  // The settings dialog forces a new connection to the same address
  rosService.init(URL_A, true);
  await tick(100);
  await settled();
  check('init(same address, force) replaces the connection', rosService.isConnected() && live() === 1 && FakeSocket.all.length === 2 && s0.readyState === 3, { connected: rosService.isConnected(), live: live(), sockets: FakeSocket.all.length });
  check('one subscription to /nora/command after it', subs('/nora/command') === 1, subs('/nora/command'));
} else if (which === 'joint') {
  rosService.init(URL_A);
  await tick();
  FakeSocket.all.forEach((s) => s.open());
  await tick(50);
  let pageEvents = 0;
  rosService.onJointStates(() => pageEvents++);
  const start = simWorld.jointPositions();
  const goal = start.map((v, i) => v + [0.4, -0.2, 0.3, 0.1, 0, 0.5][i]);
  const move = simWorld.followPath([start, goal], { speed: 0.6 });
  let finished = false;
  void move.then(() => (finished = true));
  let frames = 0;
  for (; frames < 400 && !finished; frames++) { simWorld.advance(1 / 60); await tick(1); }
  simWorld.advance(1 / 60);
  const believed = rosService.getCurrentJointPositions().slice(0, 6), actual = simWorld.jointPositions();
  const err = Math.max(...believed.map((v, i) => Math.abs(v - actual[i])));
  check('connected', rosService.isConnected(), rosService.isConnected());
  check('the arm moved', Math.abs(actual[0] - start[0]) > 0.3, { joint1: [start[0], actual[0]] });
  check('joint angles the planner reads match the simulated arm', err < 1e-9, { max_error_rad: err });
  check('one in-page joint message per frame', pageEvents === frames + 1, { frames: frames + 1, pageEvents });
  const js = FakeSocket.all.flatMap((s) => s.sent).filter((m) => m.op === 'publish' && m.topic === '/joint_states');
  const stamps = js.map((m) => m.msg.header.stamp.sec + m.msg.header.stamp.nanosec / 1e9);
  const gaps = stamps.slice(1).map((v, i) => v - stamps[i]);
  check('only the 33 ms mirror sends /joint_states to ROS', js.length > 3 && Math.min(...gaps) > 0.015 && new Set(js.map((m) => m.msg.name.length)).size === 1, { messages: js.length, min_gap_s: Math.min(...gaps), names_per_message: js[0]?.msg.name.length });
} else {
  check('known part', false, which);
}
process.exit(failed ? 1 : 0);
