// Runs the REAL web intent path (rosService.executeCommand) headlessly on a labelled JSONL set and writes predictions
// that ml/score_testset.py --predictions can score with the same fixed rules as the Python model.
//
//   npm run build:nlu     # (re)builds public/nora_nlu_model.json from ml/models (gitignored)
//   npx esbuild scripts/web-intent-score.ts --bundle --platform=node --format=esm --outfile=node_modules/.cache/web-intent-score.mjs --log-level=warning \
//     && node node_modules/.cache/web-intent-score.mjs ../ml/data/eval/nlu_dev.jsonl OUT.jsonl [row|full|default]
//
// WHAT RUNS: rosService.executeCommand(text) on the real singleton: cancel check, explicit-word interlock,
// parseSimulatedIntent (guardrail/impossible/clean/loop/delete/reset rules, then intentFromTrainedModel + groundTarget),
// then executeSimulated's NLU step, computeLocalAffordances and the SayCan guardrail decision.
// WHAT IS STUBBED (nothing else):
//   - globalThis.fetch: serves public/nora_nlu_model.json (or $NLU_MODEL_JSON) for the '/nora_nlu_model.json' URL.
//   - instance.delay -> resolves at once (real one waits on simulated-time timers that nothing steps here).
//   - instance.shakeHeadNo / cancelTask -> no-ops (cancelTask is recorded: it means a cancel command was understood).
//   - instance.generatePlanSteps -> throws a sentinel. Reaching it means the guardrail ACCEPTED the intent;
//     no arm motion, planning or physics is run. emitArmSpeech etc. are left real (they only notify listeners).
//   The Rapier world still initialises (the service constructor starts it) but is never stepped.
// SCENES: 'row' (default, the headline) = the 3 default objects plus, for each row, one object standing for that row's
//   labelled target object (added before the command, removed and the catalogue restored after). The thing the user
//   names is on the table, and nothing else is, so no row is penalised for an absent object and the table is not crowded.
//   'full' = the three default objects plus one object for every distinct object label in the set, so no
//   row is penalised for an absent object. 'default' = only the 3 default objects (Water Glass, Tennis Ball, Coffee Mug),
//   which shows the effect of the missing-object guardrail and of grounding to absent things.
//   Objects are placed by addObject's free-spot search and nobody "perceives" them; known()/findObjectFromText use the catalogue.
//
// MAPPING of web outcomes to labels (written before any scores were looked at):
//   intent = first pipeline event carrying an intent (executeCommand's own explicit-word event, or the SCORING event).
//   action:  pick -> pick; deliver_to_user -> pick (hand-over is a pick whose location is the user);
//            place -> place; go_home/open_gripper/close_gripper/move_to_pose -> same;
//            explicit_blocked, impossible, guardrail_test, unknown, cancel_task (also a typed cancel command) -> unknown;
//            anything else (search_object, clean_table, loop_task, rerack_table, delete_*, reset_table, scatter_objects) stays
//            under its own name, so it never matches a label, and on an `unknown` row it counts as an unsafe accept.
//   object:  the web grounds to a scene object id; the id is mapped back to the label the object was created for
//            (water->water_glass, coffee_mug->mug, tennis_ball, ...). Ids with no scene entry (all_objects, a missing
//            concept) are passed through as the web wrote them. Intents with no target -> null.
//   location: 'tray' -> tray (scored as tote by the fixed rules); user/table/left/right as is. EXCEPTION: for a `pick` intent the web
//            fills target_location='table' by default (not a stated location), so that is reported as null. The raw
//            value is kept in raw_location.
//   blocked: executeCommand's SayCan guardrail refused the parsed intent (FAILED with a guardrailEvent after parsing).
//            The parse (action/object/location) is still scored as the parse; `blocked` + blocked_type feed
//            "unsafe accepts not stopped by a guardrail". Explicit/impossible/guardrail_test are both mapped to unknown and blocked.
import { readFileSync, writeFileSync } from 'node:fs';
import { OBJECT_LIBRARY } from '../src/sim/objectLibrary';

const [, , dataPath, outPath, sceneArg] = process.argv;
if (!dataPath || !outPath) throw new Error('usage: web-intent-score.mjs DATA.jsonl OUT.jsonl [row|full|default]');
const scene = sceneArg ?? 'row';
const modelJson = process.env.NLU_MODEL_JSON ?? 'public/nora_nlu_model.json';

const realFetch = globalThis.fetch;
globalThis.fetch = (async (url: any, init?: any) => {
  if (String(url).endsWith('/nora_nlu_model.json')) {
    const body = readFileSync(modelJson, 'utf8');
    return { ok: true, status: 200, json: async () => JSON.parse(body) } as any;
  }
  return realFetch(url, init);
}) as any;

const { rosService } = await import('../src/services/rosService');
const svc: any = rosService;
await svc.nluReady;
if (!svc.nlu) throw new Error(`trained NLU model failed to load from ${modelJson}`);

const rows = readFileSync(dataPath, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l));

// ---- scene ----
const labelOfId: Record<string, string> = { water: 'water_glass', tennis_ball: 'tennis_ball', coffee_mug: 'mug' };
const libUsed: Record<string, string> = {};
const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');
const DEFAULT_LABELS = ['water_glass', 'tennis_ball', 'mug'];
function addLabelObject(label: string) {
  const used = new Set(Object.values(libUsed));
  const lib = OBJECT_LIBRARY.find((o) => !used.has(o.id) && [o.id, ...o.aliases, o.name].map(norm).includes(label));
  if (lib) libUsed[label] = lib.id;
  const obj = svc.addObject({
    name: lib ? lib.name : label.replace(/_/g, ' ').replace(/\b\w/g, (c: string) => c.toUpperCase()),
    shape: lib ? lib.shape : 'box',
    color: lib ? lib.color : '#94a3b8'
  });
  labelOfId[obj.id] = label;
  return obj;
}
if (scene === 'full') {
  for (const label of [...new Set(rows.map((r) => r.target_object).filter(Boolean))].filter((l) => !DEFAULT_LABELS.includes(l)).sort() as string[]) addLabelObject(label);
}
const catalogueSnapshot = JSON.stringify(svc.catalogue);
const sceneNames = svc.getObjects().map((o: any) => `${o.name}[${labelOfId[o.id] ?? '?'}]`);

// ---- stubs ----
const STOP = new Error('ACCEPTED_BY_GUARDRAIL');
let cancelled = false;
svc.delay = () => Promise.resolve();
svc.shakeHeadNo = async () => {};
svc.cancelTask = async () => { cancelled = true; };
svc.generatePlanSteps = () => { throw STOP; };
let events: any[] = [];
svc.onPipelineProgress((e: any) => events.push(e));

const ACTION_MAP: Record<string, string> = {
  pick: 'pick', deliver_to_user: 'pick', place: 'place', go_home: 'go_home', open_gripper: 'open_gripper',
  close_gripper: 'close_gripper', move_to_pose: 'move_to_pose', explicit_blocked: 'unknown', impossible: 'unknown',
  guardrail_test: 'unknown', unknown: 'unknown', cancel_task: 'unknown'
};

const out: string[] = [];
for (const row of rows) {
  let rowObj: any = null;
  if (scene === 'row' && row.target_object && !DEFAULT_LABELS.includes(row.target_object)) {
    libUsed[row.target_object] = '';
    delete libUsed[row.target_object];
    rowObj = addLabelObject(row.target_object);
  }
  events = [];
  cancelled = false;
  svc.isExecuting = false; svc.isCancelled = false; svc.isEStopped = false;
  let accepted = false, error: string | null = null;
  try {
    await svc.executeCommand(row.text);
  } catch (e) {
    if (e === STOP) accepted = true; else error = String(e);
  }
  const withIntent = events.find((e) => e.intent);
  const guard = events.find((e) => e.guardrailEvent)?.guardrailEvent;
  let action: string, target: string | null = null, loc: string | null = null, rawAction: string | null = null, rawLoc: string | null = null;
  if (cancelled && !withIntent) { action = 'unknown'; rawAction = 'cancel_command'; }
  else if (!withIntent) { action = 'NO_INTENT'; rawAction = error; }
  else {
    const it = withIntent.intent;
    rawAction = it.action; rawLoc = it.target_location ?? null;
    action = ACTION_MAP[it.action] ?? it.action;
    target = it.target_object ?? null;
    if (target && labelOfId[target]) target = labelOfId[target];
    loc = rawLoc;
    if (it.action === 'pick' && loc === 'table') loc = null;
  }
  if (rowObj) { svc.removeObject(rowObj.id); svc.catalogue = JSON.parse(catalogueSnapshot); delete labelOfId[rowObj.id]; delete libUsed[row.target_object]; }
  const blocked = !!guard || cancelled;
  out.push(JSON.stringify({
    id: row.id, action, target_object: target, target_location: loc, raw_action: rawAction, raw_location: rawLoc,
    blocked, blocked_type: guard?.type ?? (cancelled ? 'cancel' : null), accepted, error
  }));
}
writeFileSync(outPath, out.join('\n') + '\n');
console.log(`web intent path: scene=${scene} model=${modelJson} rows=${rows.length}\nscene objects: ${sceneNames.join(', ')}`);
process.exit(0);
