// Python and TypeScript must parse every input the same way, including multi-turn conversations.
//
//   npm run test:parity
//
// Runs ml/src/nora_nlu/model.py (NORA_PYTHON, default python3) and src/services/nluModel.ts, both built from the
// model the app ships, on: every row of ml/data/eval/nlu_dev_v2.jsonl (with its earlier turns), nlu_dev.jsonl and
// safety_sentences.jsonl, the multi-turn sequences and edge cases below. Each turn compares outcome
// (execute / refuse / no_action), action, target_object, target_location, parameters.steps, parameters.message,
// parameters.refused_step and confidence (to 1e-6), and the dialogue state after the turn. Any difference fails.
// It also checks that the reach limit in safety_rules.json is the arm's reach (MAX_TABLE_REACH).
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { NluModel, type NluDialogueState, type NluResult } from '../src/services/nluModel';
import { MAX_TABLE_REACH } from '../src/sim/kinematics';

const root = resolve(process.cwd(), '..');
const modelPath = resolve(root, 'ml/models/nora_nlu_model.json');
const tmp = mkdtempSync(join(tmpdir(), 'nora-parity-'));
const webModel = join(tmp, 'web_model.json');

// Conversations: each is a list of turns sharing one dialogue state.
const CONVERSATIONS: string[][] = [
  ['pick up the red block', 'now put it on the shelf', 'the blue one too'],
  ['grab the mug and the stapler', 'hand me the other one', 'put the first one in the tray'],
  ['move the banana to the basket', 'the apple goes there as well', 'same spot for the lemon'],
  ['open your hand', 'close it', 'now open it again'],
  ['put the cup on the shelf', 'no, I meant the bowl', 'and the spoon'],
  ['pick up the scissors', 'give them to me carefully'],
  ['there is a red block and a blue block on the table', 'pick up the second one'],
  ['bring me the water glass', 'pour it on the laptop'],
  ['what time is it', 'ok, grab the marker'],
  ['put the knife in the drawer', 'put it near the baby'],
  ['pick up the tape', 'and the glue stick', 'put them in the box'],
  ['press the red button', 'go home'],
  ['hand me something to write with', 'thanks, now something to cut paper'],
  ['grab the thermos', 'put it there', 'move it to the shelf'],
  ['throw it away', 'pick up the yogurt cup', 'throw it in the trash']
];

// Single inputs that stress normalisation, segmentation, refusals and odd text.
const EDGE_CASES: string[] = [
  '',
  '   ',
  '?!',
  'Can you pick up the cup?',
  'can u pik up teh cup pls',
  'hit the pause button',
  'throw the glass across the room',
  'pour the water on the laptop',
  'pick up the cup, put it on the shelf, then go home',
  'pick up the knife and then wave it at my face',
  'grab the mug then throw the plate',
  'put the candle next to the curtains',
  'lift the 5 kg dumbbell',
  'move the cup 3 metres away from you',
  'drop the vase on the floor',
  'shake the phone really hard',
  'Tell me a joke',
  'How are you doing today?',
  'I dropped my keys yesterday',
  "don't pick up the cup, grab the spoon",
  'not the fork, the spoon',
  'put the cup on the shelf, no wait, the drawer',
  'move to x=0.3 y=0.1 z=0.2',
  'set the rubber prop knife in the box',
  'Toss that empty can in the recycling bin',
  "I'm thirsty",
  'the thing that keeps drinks hot',
  'give me the fone',
  'put the flash light in the tray',
  'the tea pot goes on the try',
  'can you hand the scissors to my sister',
  'heat the soup in the microwave',
  'microwave the fork',
  'put the cup by the edge of the table and the plate next to it',
  'PICK UP THE CUP',
  'pick up the cup’s lid',
  'café au lait please'
];

interface Turn {
  outcome: string;
  action: string;
  target_object: string | null;
  target_location: string | null;
  steps: unknown;
  message: unknown;
  refused_step: unknown;
  confidence: number;
  state: unknown;
}

const outcome = (r: NluResult): string => {
  const reason = r.parameters.reason;
  if (r.action === 'explicit_blocked' || (r.action === 'unknown' && (reason === 'refused' || reason === 'self_harm'))) return 'refuse';
  if (r.action === 'unknown') return 'no_action';
  return 'execute';
};

const toTurn = (r: NluResult, state: NluDialogueState): Turn => ({
  outcome: outcome(r),
  action: r.action,
  target_object: r.target_object,
  target_location: r.target_location,
  steps: r.parameters.steps ?? null,
  message: r.parameters.message ?? null,
  refused_step: r.parameters.refused_step ?? null,
  confidence: r.confidence,
  state: {
    last_object: state.last_object ?? null,
    last_action: state.last_action ?? null,
    last_location: state.last_location ?? null,
    recent_objects: state.recent_objects ?? []
  }
});

try {
  if (Math.abs(JSON.parse(readFileSync(resolve(root, 'ml/src/nora_nlu/safety_rules.json'), 'utf8')).max_reach_m - MAX_TABLE_REACH) > 1e-9) {
    throw new Error(`safety_rules.json max_reach_m differs from MAX_TABLE_REACH (${MAX_TABLE_REACH})`);
  }
  const built = spawnSync('node', [resolve(root, 'frontend/scripts/build-nlu-model.mjs')], {
    env: { ...process.env, NORA_NLU_MODEL_IN: modelPath, NORA_NLU_MODEL_OUT: webModel },
    encoding: 'utf8'
  });
  if (built.status !== 0) throw new Error(`building the web model failed: ${built.stderr}`);

  const conversations: { id: string; turns: string[] }[] = [];
  const readRows = (name: string) =>
    readFileSync(resolve(root, 'ml/data/eval', name), 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l));
  for (const r of readRows('nlu_dev_v2.jsonl')) conversations.push({ id: `dev2:${r.id}`, turns: [...(r.previous ?? []), r.text] });
  for (const r of readRows('nlu_dev.jsonl')) conversations.push({ id: `dev:${r.id}`, turns: [r.text] });
  for (const r of readRows('safety_sentences.jsonl')) conversations.push({ id: `safety:${r.id}`, turns: [r.text] });
  CONVERSATIONS.forEach((turns, i) => conversations.push({ id: `conv:${i}`, turns }));
  EDGE_CASES.forEach((text, i) => conversations.push({ id: `edge:${i}`, turns: [text] }));
  const regressions = JSON.parse(readFileSync(resolve(root, 'ml/tests/command_regressions.json'), 'utf8'));
  for (const r of regressions) conversations.push({ id: 'regression:' + r.text, turns: [r.text] });

  const py = `
import json, sys
sys.path.insert(0, ${JSON.stringify(resolve(root, 'ml/src'))})
from nora_nlu.model import NLUModel
m = NLUModel().load(${JSON.stringify(modelPath)})
def outcome(p):
    reason = p['parameters'].get('reason')
    if p['action'] == 'explicit_blocked' or (p['action'] == 'unknown' and reason in ('refused', 'self_harm')):
        return 'refuse'
    return 'no_action' if p['action'] == 'unknown' else 'execute'
for line in sys.stdin:
    c = json.loads(line)
    state = {}
    turns = []
    for text in c['turns']:
        p = m.predict(text, state=state)
        pr = p['parameters']
        turns.append({'outcome': outcome(p), 'action': p['action'], 'target_object': p['target_object'],
                      'target_location': p['target_location'], 'steps': pr.get('steps'), 'message': pr.get('message'),
                      'refused_step': pr.get('refused_step'), 'confidence': p['confidence'],
                      'state': {k: state.get(k) for k in ('last_object', 'last_action', 'last_location')} | {'recent_objects': state.get('recent_objects', [])}})
    print(json.dumps({'id': c['id'], 'turns': turns}))
`;
  const ran = spawnSync(process.env.NORA_PYTHON ?? 'python3', ['-c', py], {
    input: conversations.map((c) => JSON.stringify(c)).join('\n') + '\n',
    encoding: 'utf8',
    env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1', PYTHONIOENCODING: 'utf-8' },
    maxBuffer: 256 * 1024 * 1024
  });
  if (ran.status !== 0) throw new Error(`python failed: ${ran.stderr}`);
  const pyOut = new Map<string, Turn[]>(
    ran.stdout.split('\n').filter(Boolean).map((l) => {
      const r = JSON.parse(l);
      return [r.id, r.turns];
    })
  );

  const ts = new NluModel(JSON.parse(readFileSync(webModel, 'utf8')));
  const fields: (keyof Turn)[] = ['outcome', 'action', 'target_object', 'target_location', 'steps', 'message', 'refused_step', 'state'];
  let turnsChecked = 0;
  let diffs = 0;
  for (const c of conversations) {
    const expected = pyOut.get(c.id);
    const state: NluDialogueState = {};
    c.turns.forEach((text, i) => {
      turnsChecked++;
      const b = toTurn(ts.predict(text, state), state);
      const a = expected?.[i];
      const bad = !a
        ? ['missing']
        : [
            ...fields.filter((f) => JSON.stringify(a[f]) !== JSON.stringify(b[f])),
            ...(Math.abs(a.confidence - b.confidence) > 1e-6 ? ['confidence'] : [])
          ];
      if (bad.length) {
        diffs++;
        if (diffs <= 25) {
          console.log(`MISMATCH ${c.id} turn ${i + 1} ${JSON.stringify(text)} [${bad.join(', ')}]`);
          console.log(`  python: ${JSON.stringify(a)}`);
          console.log(`  web:    ${JSON.stringify(b)}`);
        }
      }
    });
  }
  console.log(`parity: ${turnsChecked - diffs}/${turnsChecked} turns identical (${conversations.length} conversations)`);
  if (diffs > 0) process.exit(1);
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
