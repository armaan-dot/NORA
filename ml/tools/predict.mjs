// Run one checkout's web NLU over a JSONL case file; print one prediction per line.
// usage: node predict.mjs <repo_root> <cases.jsonl>
// Builds that checkout's web model into a temp dir and bundles its nluModel.ts with this repo's esbuild.
import { spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const esbuild = createRequire(resolve(here, '../../frontend/package.json'))('esbuild');
const root = resolve(process.argv[2]);
const tmp = mkdtempSync(join(tmpdir(), 'nora-pred-'));
const webModel = join(tmp, 'web_model.json');

const built = spawnSync(process.execPath, [join(root, 'frontend/scripts/build-nlu-model.mjs')], {
  env: { ...process.env, NORA_NLU_MODEL_IN: join(root, 'ml/models/nora_nlu_model.json'), NORA_NLU_MODEL_OUT: webModel },
  encoding: 'utf8'
});
if (built.status !== 0) throw new Error(`building the web model failed: ${built.stderr}`);

const entry = join(root, 'frontend/src/services/nluModel.ts');
if (!existsSync(entry)) throw new Error(`missing ${entry}`);
const bundle = join(tmp, 'nlu.mjs');
esbuild.buildSync({ entryPoints: [entry], bundle: true, platform: 'node', format: 'esm', outfile: bundle, logLevel: 'warning' });
const { NluModel } = await import(pathToFileURL(bundle).href);
const model = new NluModel(JSON.parse(readFileSync(webModel, 'utf8')));

for (const line of readFileSync(process.argv[3], 'utf8').split('\n')) {
  if (!line.trim()) continue;
  const c = JSON.parse(line);
  // A checkout without dialogue state ignores the second argument.
  const state = {};
  for (const earlier of c.previous ?? []) model.predict(earlier, state);
  const { command_id, ...result } = model.predict(c.text, state);
  console.log(JSON.stringify({ id: c.id, ...result }));
}
