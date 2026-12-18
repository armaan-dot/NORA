// Builds public/nora_nlu_model.json from the Python NLU sources so the web app
// runs the *same* trained model the ROS node uses (single source of truth).
//
//   ml/models/nora_nlu_model.json   -> priors, per-action feature weights, known objects/locations
//   ml/src/nora_nlu/model.py        -> commonsense map + explicit-language patterns
//   ml/src/nora_nlu/language.json, safety_rules.json, object_uses.json -> embedded as they are
//
// Runs automatically before `npm run dev` and `npm run build`.
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
// NORA_NLU_MODEL_IN / NORA_NLU_MODEL_OUT let a scratch-trained model be converted without touching the committed one.
const modelPath = process.env.NORA_NLU_MODEL_IN ?? resolve(root, 'ml/models/nora_nlu_model.json');
const model = JSON.parse(readFileSync(modelPath, 'utf8'));
const py = readFileSync(resolve(root, 'ml/src/nora_nlu/model.py'), 'utf8');

function block(startMarker, endPattern) {
  const start = py.indexOf(startMarker);
  if (start < 0) throw new Error(`marker not found: ${startMarker}`);
  const rest = py.slice(start + startMarker.length);
  const end = rest.search(endPattern);
  if (end < 0) throw new Error(`end not found for: ${startMarker}`);
  return rest.slice(0, end);
}

// Commonsense keyword -> {action, target_object, target_location}
const commonsense = [];
for (const line of block('_COMMONSENSE_MAP: dict[str, dict[str, Any]] = {', /^}/m).split('\n')) {
  const m = line.match(/^\s*"([^"]+)":\s*\{(.*)\},?\s*(?:#.*)?$/);
  if (!m) continue;
  const fields = Object.fromEntries([...m[2].matchAll(/"(\w+)":\s*"([^"]*)"/g)].map((f) => [f[1], f[2]]));
  commonsense.push([m[1], fields.action, fields.target_object ?? null, fields.target_location ?? null]);
}

// Pattern lists are Python raw strings; the regex syntax is JS-compatible.

// Every line of a pattern list must be `r"...",`, a comment or blank: anything else would be dropped from the web
// model and the web app would act where Python refuses, so fail instead.
const patternList = (marker) =>
  block(marker, /^\]/m)
    .split('\n')
    .map((line, i) => ({ line, i }))
    .filter(({ line }) => line.trim() !== '' && !line.trim().startsWith('#'))
    .map(({ line, i }) => {
      const m = line.match(/^\s*r"([^"]+)",\s*$/);
      if (!m) throw new Error(`cannot parse a pattern line in ${marker} (line ${i + 1} of the list): ${line.trim()}`);
      return m[1];
    });
const explicit = patternList('_EXPLICIT_WORDS_PATTERNS = [');
const refusal = patternList('_REFUSAL_PATTERNS = [');
const screen = patternList('_SCREEN_PATTERNS = [');
const chatScreen = patternList('_CHAT_SCREEN_PATTERNS = [');
const unsupported = patternList('_UNSUPPORTED_PATTERNS = [');
const placeStep = patternList('_PLACE_STEP_PATTERNS = [');
const selfHarm = patternList('_SELF_HARM_PATTERNS = [');
const selfHarmIntent = patternList('_SELF_HARM_INTENT_PATTERNS = [');
const injuryReport = patternList('_INJURY_REPORT_PATTERNS = [');
const marginM = py.match(/^UNKNOWN_MARGIN\s*=\s*([0-9.]+)/m);
if (!marginM || refusal.length < 2 || screen.length < 10) throw new Error('could not parse refusal/screen patterns');

if (commonsense.length < 20 || explicit.length < 20) {
  throw new Error(`suspiciously small parse: commonsense=${commonsense.length} explicit=${explicit.length}`);
}

const objectUses = JSON.parse(readFileSync(resolve(root, 'ml/src/nora_nlu/object_uses.json'), 'utf8'));
if (!objectUses.objects?.length || !objectUses.class_words?.length) throw new Error('object_uses.json is empty');
// Word lists of the understanding layer and the object-hazard rules: the same files model.py loads.
const language = JSON.parse(readFileSync(resolve(root, 'ml/src/nora_nlu/language.json'), 'utf8'));
const safety = JSON.parse(readFileSync(resolve(root, 'ml/src/nora_nlu/safety_rules.json'), 'utf8'));
if (!language.verbs || !safety.tags || !safety.hazards) throw new Error('language.json or safety_rules.json is incomplete');

// Weights are kept at full precision so the web scores match Python to 1e-6 (npm run test:parity).
const weights = model.action_feature_weights;

const out = {
  version: 1,
  vocab_size: Object.keys(model.vocabulary).length,
  action_priors: model.action_priors,
  action_feature_weights: weights,
  known_objects: model.known_objects,
  known_locations: model.known_locations,
  need_scorer: model.need_scorer,
  commonsense,
  explicit_patterns: explicit,
  refusal_patterns: refusal,
  screen_patterns: screen,
  chat_screen_patterns: chatScreen,
  unsupported_patterns: unsupported,
  place_step_patterns: placeStep,
  self_harm_patterns: selfHarm,
  self_harm_intent_patterns: selfHarmIntent,
  injury_report_patterns: injuryReport,
  object_uses: { class_words: objectUses.class_words, stated_words: objectUses.stated_words, objects: objectUses.objects },
  language,
  safety,
  unknown_margin: Number(marginM[1])
};

const dest = process.env.NORA_NLU_MODEL_OUT ?? resolve(root, 'frontend/public/nora_nlu_model.json');
mkdirSync(dirname(dest), { recursive: true });
writeFileSync(dest, JSON.stringify(out));
console.log(`nlu model -> public/nora_nlu_model.json (${out.vocab_size} tokens, ${commonsense.length} commonsense, ${explicit.length} explicit patterns, ${model.known_objects.length} objects)`);
