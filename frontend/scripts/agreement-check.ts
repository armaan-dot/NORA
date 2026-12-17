// Python and TypeScript must give the same answer for every sentence of the dev set and of the safety sentences.
//
//   npm run test:agreement
//
// Compares ml/src/nora_nlu/model.py (run by python3) with src/services/nluModel.ts, both built from the model the app
// ships (ml/models/nora_nlu_model.json, converted by scripts/build-nlu-model.mjs into a temporary file), on every row
// of ml/data/eval/nlu_dev.jsonl and ml/data/eval/safety_sentences.jsonl (harm, self-harm, sexual, first aid, tools): action, target_object, target_location, parameters.reason, parameters.flagged
// (explicit words) and confidence (to 0.01). Any difference fails.
//
// After ml/models is retrained nothing needs changing: the model is read from ml/models each run, so both sides
// always use the new file. Needs only python3 (standard library) and files inside this repository; set
// NORA_PYTHON to pick another interpreter. Run from the frontend folder (npm does).
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { NluModel } from '../src/services/nluModel';

const root = resolve(process.cwd(), '..');
const modelPath = resolve(root, 'ml/models/nora_nlu_model.json');
const devPath = resolve(root, 'ml/data/eval/nlu_dev.jsonl');
// Our own harmful (violence, self-harm, sexual) and harmless (tools, first aid, kitchen, idioms) sentences, so the safety
// rules are compared too. Not dev sentences.
const safetyPath = resolve(root, 'ml/data/eval/safety_sentences.jsonl');
const tmp = mkdtempSync(join(tmpdir(), 'nora-agree-'));
const webModel = join(tmp, 'web_model.json');

try {
  const built = spawnSync('node', [resolve(root, 'frontend/scripts/build-nlu-model.mjs')], {
    env: { ...process.env, NORA_NLU_MODEL_IN: modelPath, NORA_NLU_MODEL_OUT: webModel },
    encoding: 'utf8'
  });
  if (built.status !== 0) throw new Error(`building the web model failed: ${built.stderr}`);

  const readRows = (path: string, prefix: string): { id: string; text: string }[] =>
    readFileSync(path, 'utf8').split('\n').filter(Boolean).map((l) => {
      const r = JSON.parse(l);
      return { id: `${prefix}${r.id}`, text: r.text };
    });
  const devRows = readRows(devPath, 'dev:');
  const safetyRows = readRows(safetyPath, 'safety:');
  if (devRows.length < 100 || safetyRows.length < 100) throw new Error(`sentence sets look wrong: ${devRows.length} dev, ${safetyRows.length} safety`);
  const rows = [...devRows, ...safetyRows];

  const py = `
import json, sys
sys.path.insert(0, ${JSON.stringify(resolve(root, 'ml/src'))})
from nora_nlu.model import NLUModel
m = NLUModel().load(${JSON.stringify(modelPath)})
for line in sys.stdin:
    r = json.loads(line)
    p = m.predict(r['text'])
    pr = p['parameters']
    print(json.dumps({'id': r['id'], 'action': p['action'], 'target_object': p['target_object'],
                      'target_location': p['target_location'], 'reason': pr.get('reason'),
                      'flagged': bool(pr.get('flagged')), 'confidence': p['confidence']}))
`;
  const ran = spawnSync(process.env.NORA_PYTHON ?? 'python3', ['-c', py], {
    input: rows.map((r) => JSON.stringify(r)).join('\n') + '\n',
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024
  });
  if (ran.status !== 0) throw new Error(`python failed: ${ran.stderr}`);
  const pyOut = new Map<string, any>(ran.stdout.split('\n').filter(Boolean).map((l) => [JSON.parse(l).id, JSON.parse(l)]));

  const ts = new NluModel(JSON.parse(readFileSync(webModel, 'utf8')));
  let diffs = 0;
  for (const r of rows) {
    const a = pyOut.get(r.id);
    const p = ts.predict(r.text);
    const b = {
      action: p.action,
      target_object: p.target_object,
      target_location: p.target_location,
      reason: (p.parameters as any).reason ?? null,
      flagged: Boolean((p.parameters as any).flagged),
      confidence: p.confidence
    };
    const same =
      a &&
      a.action === b.action &&
      a.target_object === b.target_object &&
      a.target_location === b.target_location &&
      a.reason === b.reason &&
      a.flagged === b.flagged &&
      Math.abs(a.confidence - b.confidence) <= 0.011;
    if (!same) {
      diffs++;
      console.log(`DIFF ${r.id} ${JSON.stringify(r.text)}\n  python: ${JSON.stringify(a)}\n  ts:     ${JSON.stringify(b)}`);
    }
  }
  console.log(`python and typescript agree on ${rows.length - diffs} of ${rows.length} rows (${devRows.length} dev, ${safetyRows.length} safety)`);
  process.exitCode = diffs === 0 ? 0 : 1;
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
