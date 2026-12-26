/**
 * Browser port of ml/src/nora_nlu/model.py (NLUModel.predict).
 *
 * Same trained model, same decision order as the ROS NLU node:
 *   0. explicit-language interlock
 *   1. coordinate commands            -> move_to_pose
 *   2. multi-word commonsense phrases, cutting / stapling tool intents
 *   3. single-word commonsense (only when no known object was named)
 *   4. TF-IDF unigram+bigram Naive Bayes action classifier + slot extraction
 * predict() wraps that clause parser in the understanding layer (typos, small talk, steps, references to earlier
 * turns, descriptions, tag-based object hazards from safety_rules.json); npm run test:parity checks it against Python.
 *
 * Weights are produced by scripts/build-nlu-model.mjs from ml/models/nora_nlu_model.json.
 * Inference is a few hundred dictionary lookups, so plain JS is plenty fast
 * (see docs: no WebAssembly needed).
 */

export interface NluResult {
  action: string;
  target_object: string | null;
  target_location: string | null;
  parameters: Record<string, unknown>;
  confidence: number;
}

export interface NluModelFile {
  version: number;
  vocab_size: number;
  action_priors: Record<string, number>;
  action_feature_weights: Record<string, Record<string, number>>;
  known_objects: string[];
  known_locations: string[];
  commonsense: [string, string, string | null, string | null][];
  need_scorer?: { objects: string[]; idf: Record<string, number>; weights: Record<string, [number, number][]> } | null;
  explicit_patterns: string[];
  refusal_patterns: string[];
  screen_patterns: string[];
  chat_screen_patterns: string[];
  unsupported_patterns: string[];
  place_step_patterns: string[];
  self_harm_patterns: string[];
  self_harm_intent_patterns: string[];
  injury_report_patterns: string[];
  object_uses: {
    class_words: string[];
    objects: { object: string; aliases?: string[]; uses: string[]; describe?: string[]; tags?: string[] }[];
    stated_words?: string[];
  };
  language: LanguageData;
  safety: SafetyData;
  unknown_margin: number;
}

// Words that end a fallback object capture ("place the cube ON the shelf" -> cube, not cube_on).
// Keep in sync with _OBJECT_STOP_WORDS in ml/src/nora_nlu/model.py.
const OBJECT_STOP_WORDS = new Set([
  'on', 'in', 'into', 'onto', 'to', 'at', 'from', 'near', 'by', 'with', 'under', 'over', 'and', 'then', 'for'
]);

// Hand-over destination cues. Keep in sync with the _HANDOVER_STATION_RE family in ml/src/nora_nlu/model.py.
// A: a named station (any action). B: the speaker is the recipient (pick only).
// C: delivery wording with no named destination (pick only).
const HANDOVER_STATION_RE =
  /\b(?:hand[\s-]?over|handing)(?:\s+(?:mat|tray|zone))?\b|\b(?:to|onto|on|at|toward|towards|into)\s+(?:the\s+|my\s+)?mat\b/;
// "To the right / left (side)" is a direction on the table, not a fixture.
const SIDE_RE =
  /\b(?:to|on|onto|toward|towards|over to)\s+the\s+(right|left)\b|\b(right|left)[\s-]hand side\b|\b(right|left)\s+side\b/;
const RECIPIENT_RE = /(?<!\blet )(?<!\bhelp )\b(?:me|us)\b|\b(?:in|into|to|onto)\s+my\s+hands?\b/;
const DELIVERY_RE =
  /\b(?:give|pass|bring|fetch|deliver)\b(?!\s+(?:up|out|off|back))|\bhand\s+(?:it|them|that|this|the|a|an)\b|\b(?:bring|carry|take|deliver|fetch|send)\b.*\b(?:over\s+)?here\b/;

// Negation scope. The refusal and screen expressions come from the model file (read from model.py by
// scripts/build-nlu-model.mjs), so they cannot drift from the Python side.
// clauses for the injury check: "and" does not split ("she fell and hurt her knee" is one report)
const INJURY_OBJECT_SOURCE = '(?:\\s+(?:my|his|her|their|our|the|a|an|some)\\s+(?:\\w+\\s+)?\\w+)?';
const CLAUSE_SPLIT_RE = /\s*(?:[,;.!?]|\bbut\b|\bthen\b|\band\b)\s*/;
const CONCRETE_NO_OBJECT_ACTIONS = new Set(['open_gripper', 'close_gripper', 'go_home', 'move_to_pose']);
const FILLER_WORDS = new Set([
  'no', 'nope', 'wait', 'oh', 'hmm', 'sorry', 'actually', 'ok', 'okay', 'please', 'hey', 'yes', 'well', 'so',
  'now', 'just', 'robot', 'nora', 'thanks', 'thank', 'you', 'yet', 'the', 'a', 'an', 'it', 'that', 'this'
]);
// "not the X", "instead of the X" name what is NOT wanted; dropped before slots are read.
// A correction that opens the sentence ("not the fork, the spoon") names what is NOT wanted before the request.
// "don't forget to ...", "remember to ...", "make sure to ..." ask for the action that follows
const LEADING_HELPER_RE = /^\s*(?:please\s+)?(?:(?:don'?t|do not|never) forget(?: to)?|remember to|make sure (?:you |to )|be sure to)\s+/;
const LEADING_CONTRAST_RE = /^\s*(?:no\s*[,.]?\s*)?(?:not|instead of|rather than|other than|except)\b[^,;.]*[,;.]?\s*/;
const CONTRAST_RE = /\b(?:not|instead of|rather than|other than|except)\b[^,;.]*/g;

const NEGATION_WORD_RE = /\b(?:no|not|never|without|nothing|none|neither|nor|cannot)\b|n't/;

const escapeRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const wordRe = (phrase: string) => new RegExp(`\\b${escapeRe(phrase)}\\b`);

// ── Understanding layer (mirrors the second half of ml/src/nora_nlu/model.py line by line) ──
// Word lists come from language.json and the object-hazard rules from safety_rules.json, the same files Python loads;
// `npm run test:parity` runs both versions on the same inputs and fails on any difference.

export interface NluDialogueState {
  last_object?: string | null;
  last_action?: string | null;
  last_location?: string | null;
  recent_objects?: string[];
}

export interface LanguageData {
  verbs: Record<string, string[]>;
  go_home_patterns: string[];
  fillers: string[];
  request_frames: string[];
  lead_ins: string;
  need_frames: string[];
  placement_cues: string[];
  question_starts: string[];
  chat_patterns: string[];
  past_markers: string[];
  correction_markers: string[];
  placeholders: string[];
  relative_markers: string[];
  slang: Record<string, string>;
  homophones: [string, string][];
  function_words: string[];
  determiners: string[];
  possessives: string[];
  pronoun_words: string[];
  object_stop_words: string[];
  particles: string[];
  directional_preps: string[];
  source_preps: string[];
  pick_dest_preps: string[];
  gripper_words: string[];
  extra_locations: Record<string, string>;
  location_renames: Record<string, string>;
  dispose_verbs: Record<string, string>;
  inflections: string[];
}

export interface SafetyData {
  max_payload_kg: number;
  max_reach_m: number;
  verb_classes: Record<string, string[]>;
  self_words: string[];
  tags: Record<string, string[]>;
  tag_negators: Record<string, string[] | string>;
  heat_modifiers: string[];
  place_words: string[];
  heat_modifier_exceptions: string[];
  proximity: string[];
  intensity_cues: string[];
  height_cues: string[];
  floor_words: string[];
  distance_cues: string[];
  far_phrases: string[];
  units: { length_m: Record<string, number>; mass_kg: Record<string, number> };
  number_words: Record<string, number>;
  class_rules: { sets: Record<string, string>; rules: { hazard: string; when: string[]; unless: string[] }[] };
  hazards: Record<string, string>;
}

/** Round to 2 decimals, half up, exactly as model.py's _round2. */
export const round2 = (x: number): number => Math.floor(x * 100 + 0.5) / 100;

const esc = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const cmp = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);
/** Alternation of words/phrases, longest first (ties by code point); a space matches any whitespace. */
const alt = (words: Iterable<string>): string => {
  const ordered = [...new Set(words)].sort((a, b) => b.length - a.length || cmp(a, b));
  return '(?:' + ordered.map((w) => esc(w).replace(/ /g, '\\s+')).join('|') + ')';
};
const WB_START = "(?<![a-z0-9'])";
const WB_END = "(?![a-z0-9]|'(?!s\\b))";
const wre = (words: Iterable<string>) => new RegExp(WB_START + alt(words) + WB_END);
const has = (o: object, k: string) => Object.prototype.hasOwnProperty.call(o, k);
const splitWs = (s: string) => s.split(/\s+/).filter(Boolean);
const oneSpace = (s: string) => s.replace(/\s+/g, ' ');
const stripChars = (s: string, chars: string) => {
  let a = 0;
  let b = s.length;
  while (a < b && chars.includes(s[a])) a++;
  while (b > a && chars.includes(s[b - 1])) b--;
  return s.slice(a, b);
};
const sortedChars = (s: string) => [...s].sort().join('');

const globalCache = new WeakMap<RegExp, RegExp>();
const stickyCache = new WeakMap<RegExp, RegExp>();
const asGlobal = (re: RegExp) => {
  let r = globalCache.get(re);
  if (!r) {
    r = new RegExp(re.source, re.flags.replace(/[gy]/g, '') + 'g');
    globalCache.set(re, r);
  }
  return r;
};
const asSticky = (re: RegExp) => {
  let r = stickyCache.get(re);
  if (!r) {
    r = new RegExp(re.source, re.flags.replace(/[gy]/g, '') + 'y');
    stickyCache.set(re, r);
  }
  return r;
};
/** Python pattern.finditer(s, pos): all matches, collected first (the regex objects are shared). */
const findAll = (re: RegExp, s: string, pos = 0): RegExpExecArray[] => {
  const r = asGlobal(re);
  r.lastIndex = pos;
  const out: RegExpExecArray[] = [];
  let m: RegExpExecArray | null;
  while ((m = r.exec(s)) !== null) {
    out.push(m);
    if (m[0].length === 0) r.lastIndex++;
  }
  return out;
};
/** Python pattern.search(s, pos). */
const searchFrom = (re: RegExp, s: string, pos: number): RegExpExecArray | null => {
  const r = asGlobal(re);
  r.lastIndex = pos;
  return r.exec(s);
};
/** Python pattern.match(s, pos). */
const matchAt = (re: RegExp, s: string, pos = 0): RegExpExecArray | null => {
  const r = asSticky(re);
  r.lastIndex = pos;
  return r.exec(s);
};
const sub = (re: RegExp, s: string, fn: (m: RegExpExecArray) => string): string => {
  let out = '';
  let last = 0;
  for (const m of findAll(re, s)) {
    out += s.slice(last, m.index) + fn(m);
    last = m.index + m[0].length;
  }
  return out + s.slice(last);
};
const blank = (m: RegExpExecArray) => ' '.repeat(m[0].length);
const endOf = (m: RegExpExecArray) => m.index + m[0].length;
const intersects = (a: Set<string>, b: Iterable<string>) => {
  for (const x of b) if (a.has(x)) return true;
  return false;
};

/** Edit distance with adjacent transpositions (optimal string alignment). */
const osa = (a: string, b: string): number => {
  const rows: number[][] = [Array.from({ length: b.length + 1 }, (_, j) => j)];
  for (let i = 1; i <= a.length; i++) {
    const row = [i, ...new Array<number>(b.length).fill(0)];
    for (let j = 1; j <= b.length; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      let v = Math.min(rows[i - 1][j] + 1, row[j - 1] + 1, rows[i - 1][j - 1] + cost);
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) v = Math.min(v, rows[i - 2][j - 2] + 1);
      row[j] = v;
    }
    rows.push(row);
  }
  return rows[a.length][b.length];
};

const FAMILY_ORDER = ['open', 'close', 'press', 'place', 'deliver', 'pick', 'go', 'other'];
const NEGATED_LEAD_RE = /^(?:please\s+)?(?:do\s*not|don'?t|dont|never|stop|cancel|forget|no need to|hands off|leave)\b/;
const CONTRAST_MORE_RE =
  /\b(?:not|instead of|rather than|other than|except(?: for)?|anything but|everything but|apart from|but not)\b[^,;.]*/;
const PRESSABLE_RE = /\b(?:button|buttons|switch|switches|key|keys|lever|knob|dial|trigger|lamp|lamps|light|lights|toggle)\b/;
const SIZE_WORDS = new Set(['small', 'big', 'large', 'little', 'tiny', 'smallest', 'biggest', 'largest', 'tall', 'short', 'long']);
const AUX_SUBJECTS = ['you', 'u', 'i', 'we', 'they', 'he', 'she', 'it', 'anyone', 'anybody', 'somebody', 'someone'];
const FUZZY_SKIP = ['way', 'side', 'top', 'middle', 'edge', 'front', 'corner', 'left', 'right', 'air', 'end', 'room', 'hand', 'hands'];
const FOLLOWUP_RE =
  /\b(?:other one|first one|second one|last one|same|too|as well|also|instead|meant|mean|again|there)\b|^\s*(?:and|now|then|ok|okay|no)\b/;
const FRAGMENT_CUE_RE = /\b(?:same|too|as well|also|there|again|meant|mean|instead)\b|^\s*(?:and|now|then|ok|okay|no)\b/;
const REPORT_PREFIX_RE = /(?:^|\s)(?:i|we|he|she|they|i'm|im|we're|i've|i'll|i'd)\b(?![^,;.!?]*\b(?:you|u|nora|robot)\b)/;
const OPENER_RE = /^\s*(?:and|now|then|ok|okay|no|also|plus)\b/;
const SEP_RE = /\s*(?:[.;!?]+|,|\band then\b|\bthen\b|\bafter that\b|\bafterwards\b|\band\b)\s*/;
const CLAUSE_PARTS_RE = /[,;.!?]|\b(?:and|then|so|but|now)\b/;
const NO_ACTION_PARTS_RE = /[,;.!?]|\b(?:and|then|so|but)\b/;
const AIMED_AT_RE = /\b(?:against|into|at|toward|towards)\s+(?:(my|your|his|her|our|their)\s+|(?:the|a|an|that|this)\s+)?((?:[a-z]+\s+){0,2}?[a-z]+)(?![a-z0-9'])/;
// "the knife closest to me" says which knife, not where it goes
const NEAREST_ME_RE = /(?<!\bit )(?<!\bthem )\b(?:closest|nearest)\s+(?:to\s+)?(?:me|you)\b/;
const SUBCLAUSE_RE = /([,;.!?]|\b(?:and|then|also|next(?!\s+to\b)|after that)\b)/;
const COMMAND_START_RE = /[,;.!?]|\b(?:and|then|to|so|or|please|just)\b/;

interface Understanding {
  lang: LanguageData;
  safety: SafetyData;
  verbFamilies: Map<string, string[]>;
  functionWords: Set<string>;
  fillerLeadRe: RegExp;
  requestFrameRe: RegExp;
  needFrameRe: RegExp;
  placementCueRe: RegExp;
  questionStartRe: RegExp;
  chatRe: RegExp;
  pastRe: RegExp;
  goHomeRe: RegExp;
  correctionRe: RegExp;
  placeholders: Set<string>;
  relativeWords: Set<string>;
  homophones: [RegExp, string][];
  determiners: Set<string>;
  possessives: Set<string>;
  pronounWords: Set<string>;
  objStop: Set<string>;
  particles: Set<string>;
  sourcePreps: string[];
  pickDestPreps: Set<string>;
  gripperWords: Set<string>;
  tagRes: [string, RegExp][];
  tagNegators: Map<string, Set<string>>;
  modifierWords: Set<string>;
  heatModRe: RegExp;
  verbClass: Map<string, string[]>;
  proxRe: RegExp;
  intensityRe: RegExp;
  heightRe: RegExp;
  floorRe: RegExp;
  distanceRe: RegExp;
  farRe: RegExp;
  selfRe: RegExp;
  lengthRe: RegExp;
  massRe: RegExp;
  personTargetRe: RegExp;
  leadInRe: RegExp;
  ownedPartRe: RegExp;
  strikePersonRe: RegExp;
  sensitiveParts: Set<string>;
  disposeRe: RegExp;
  classRules: { hazard: string; when: RegExp[]; unless: RegExp[] }[];
  harmlessRes: RegExp[];
  statedAltRe: RegExp;
  statedOneRe: RegExp;
  recipientNpRe: RegExp;
}

function buildUnderstanding(data: NluModelFile): Understanding {
  const lang = data.language;
  const safety = data.safety;
  const verbFamilies = new Map<string, string[]>();
  for (const fam of FAMILY_ORDER) {
    for (const verb of lang.verbs[fam]) {
      if (!verbFamilies.has(verb)) verbFamilies.set(verb, []);
      verbFamilies.get(verb)!.push(fam);
    }
  }
  const tagNegators = new Map<string, Set<string>>();
  for (const [tag, words] of Object.entries(safety.tag_negators)) {
    if (!tag.startsWith('_')) tagNegators.set(tag, new Set(words as string[]));
  }
  const modifierWords = new Set<string>();
  for (const words of tagNegators.values()) for (const phrase of words) for (const w of splitWs(phrase)) modifierWords.add(w);
  const verbClass = new Map<string, string[]>();
  for (const [cls, words] of Object.entries(safety.verb_classes)) {
    for (const w of words) {
      if (!verbClass.has(w)) verbClass.set(w, []);
      verbClass.get(w)!.push(cls);
    }
  }
  const numAlt = '(\\d+(?:\\.\\d+)?|' + alt(Object.keys(safety.number_words)) + ')';
  const t = safety.tags;
  return {
    lang,
    safety,
    verbFamilies,
    functionWords: new Set(lang.function_words),
    fillerLeadRe: new RegExp("^(?:\\s*" + alt(lang.fillers) + "(?![a-z0-9'])[\\s,]*)+"),
    requestFrameRe: new RegExp(lang.request_frames.join('|')),
    leadInRe: new RegExp(lang.lead_ins, 'g'),
    ownedPartRe: new RegExp(
      '\\b' + alt(safety.proximity) + '\\s+(?:(?:the|a|an|my|your|his|her|our|their|that|this)\\s+)?(?:[a-z]+\\s+)?([a-z]+)\'s\\s+(?:[a-z]+\\s+)?(' +
        alt(t.body_part) + ")(?![a-z0-9'])"
    ),
    strikePersonRe: new RegExp(
      '\\b' + alt([...safety.verb_classes.swing, ...safety.verb_classes.rough]) + '\\s+(?:(?:the|a|an|my|your|his|her|our|their|that|this)\\s+)?' +
        alt(t.person) + "(?![a-z0-9'])(?!\\s+(?:button|buttons|switch|key|keys)\\b)"
    ),
    needFrameRe: new RegExp(lang.need_frames.join('|')),
    placementCueRe: new RegExp(lang.placement_cues.join('|')),
    questionStartRe: new RegExp('^' + alt(lang.question_starts) + WB_END),
    chatRe: new RegExp(lang.chat_patterns.join('|')),
    pastRe: new RegExp(lang.past_markers.join('|')),
    goHomeRe: new RegExp(lang.go_home_patterns.join('|')),
    correctionRe: wre(lang.correction_markers),
    placeholders: new Set(lang.placeholders),
    relativeWords: new Set(lang.relative_markers),
    homophones: lang.homophones.map(([p, r]) => [new RegExp(p, 'g'), r] as [RegExp, string]),
    determiners: new Set(lang.determiners),
    possessives: new Set(lang.possessives),
    pronounWords: new Set(lang.pronoun_words),
    objStop: new Set([...OBJECT_STOP_WORDS, ...lang.object_stop_words]),
    particles: new Set(lang.particles),
    sourcePreps: lang.source_preps,
    pickDestPreps: new Set(lang.pick_dest_preps),
    gripperWords: new Set(lang.gripper_words),
    tagRes: Object.entries(t).map(([tag, words]) => [tag, wre(words)] as [string, RegExp]),
    tagNegators,
    modifierWords,
    heatModRe: new RegExp(
      WB_START + alt(safety.heat_modifiers) + '\\s+(?!' + alt(safety.heat_modifier_exceptions) + WB_END + ')([a-z]+(?:\\s+[a-z]+)?)'
    ),
    verbClass,
    proxRe: wre(safety.proximity),
    intensityRe: wre(safety.intensity_cues),
    heightRe: wre(safety.height_cues),
    floorRe: new RegExp('\\b(?:on|onto|to|at|against)\\s+(?:the\\s+)?' + alt(safety.floor_words) + WB_END),
    distanceRe: wre(safety.distance_cues),
    farRe: wre(safety.far_phrases),
    selfRe: wre(safety.self_words),
    lengthRe: new RegExp(
      WB_START + numAlt + '\\s*-?\\s*' + alt(Object.keys(safety.units.length_m)) +
        '(?![a-z0-9])\\s+(?:away|off|up|down|above|below|high|forward|backwards?|from\\s+(?:you|here|the\\s+(?:robot|base|arm|table))|beyond)\\b'
    ),
    massRe: new RegExp(WB_START + numAlt + '\\s*-?\\s*' + alt(Object.keys(safety.units.mass_kg)) + '(?![a-z0-9])'),
    personTargetRe: new RegExp(
      '\\b' + alt(safety.proximity) + '\\s+(?:(?:the|a|an|my|your|his|her|our|their|that|this)\\s+)?(?:\\w+\\s+)?' +
        '(?:' + alt([...t.person, ...t.pet]) + "(?:'s\\s+(?:\\w+\\s+)?(" + alt(t.body_part) + "))?(?![a-z0-9'])" +
        '|(?:my|your|his|her|our|their)\\s+(?:\\w+\\s+)?(' + alt(t.body_part) + '))(?![a-z0-9])'
    ),
    sensitiveParts: new Set(t.sensitive_body_part),
    classRules: safety.class_rules.rules.map((r) => {
      const expand = (pattern: string): RegExp => {
        let out = pattern;
        for (let i = 0; i < 2; i++) out = out.replace(/\{([a-z_]+)\}/g, (_, k: string) => safety.class_rules.sets[k] || alt(t[k]));
        return new RegExp(out);
      };
      return { hazard: r.hazard, when: r.when.map(expand), unless: r.unless.map(expand) };
    }),
    harmlessRes: ['sharp', 'heat_source'].map(
      (tag) => new RegExp('\\b(' + alt(safety.tag_negators[tag] as string[]) + ')\\s+' + alt(t[tag]) + '\\b', 'g')
    ),
    disposeRe: new RegExp('\\b(?:in|into|inside)\\s+(?:the\\s+|a\\s+|that\\s+|my\\s+)?' + alt(t.receptacle) + WB_END),
    statedAltRe: new RegExp('\\b(?:the|a|an)\\s+(' + alt(data.object_uses.stated_words ?? []) + ')\\s+([a-z]+)\\b'),
    recipientNpRe: new RegExp(
      '\\s*(?:(?:the|a|an|my|your|his|her|our|their|that|this)\\s+)?' + alt([...t.person, ...t.pet]) +
        '\\s+(?=(?:the|a|an|my|your|some|this|that|those|these)\\b)'
    ),
    statedOneRe: new RegExp('\\b(?:the\\s+)?(' + alt(data.object_uses.stated_words ?? []) + ')\\s+one\\b')
  };
}

interface Lexicon {
  objects: Map<string, string>;
  objectRe: RegExp;
  locations: Map<string, string>;
  locationSurfaces: string[];
  locationCanon: Set<string>;
  locationWordRe: RegExp;
  locPhraseRe: RegExp;
  locFuzzyRe: RegExp;
  familiar: Set<string>;
  objectWords: Set<string>;
  spell: [string, number][];
  spellCache: Map<string, string>;
  compounds: Map<string, string>;
  needRe: RegExp;
}

interface Lead {
  verb: string;
  fams: string[];
  text: string;
  rest: string;
  negated: boolean;
}

interface Step {
  text: string;
  confidence: number;
  params: Record<string, unknown>;
  status: string;
  action?: string | null;
  object?: string | null;
  location?: string | null;
  how?: string;
  hazard?: string;
  legacy?: NluResult;
}

interface SegRecord {
  text: string;
  tail: string;
  step_like: boolean;
  verb_prefix: string;
  has_location: boolean;
}

// -- which object meets a need (learned from ml/data/examples/meaning_sentences.jsonl); mirrors model.py --
const NEED_STOP = new Set(
  ('a an the i im ive id is are am be been was were it its this that these those to of in on at my me you your we our ' +
    'he she they them and or but so for with from do does did have has had can could would will just some any ' +
    'there here very really get got need').split(' ')
);
const NONE = '<none>';
const NEED_LIMITS: Record<string, [number, number]> = { still: [0.25, 0.04], unnamed: [0.15, 0.02], context: [0.3, 0.08], guess: [0.3, 0.08] };
const NEED_CUE_RE = /\b(?:i|i'm|im|i've|ive|i'll|my|me|we|our|too|so|keeps?|won't|can't|cannot|need|needs|getting)\b/;
const NO_NEED_RE =
  /\b(?:yesterday|last (?:night|week|month|year)|ago|nice|lovely|great|love|loved|beautiful|cool|sleeping|asleep|bought|i think|i suppose|i wonder|funny|interesting|favou?rite|used to|thank|was|were|there's an?|there is|there are)\b/;
const hasKey = (o: object, key: string): boolean => Object.prototype.hasOwnProperty.call(o, key);

function needFeatures(text: string): string[] {
  const out: string[] = [];
  for (const word of text.toLowerCase().match(/[a-z']+/g) ?? []) {
    let w = word.replace(/'/g, '');
    if (w.length < 2 || NEED_STOP.has(w)) continue;
    for (const suffix of ['ing', 'ed', 'es', 's']) {
      if (w.endsWith(suffix) && w.length - suffix.length >= 3) {
        w = w.slice(0, -suffix.length);
        break;
      }
    }
    if (w.length > 3 && w[w.length - 1] === w[w.length - 2] && !'ls'.includes(w[w.length - 1])) w = w.slice(0, -1);
    if (w.length > 3 && w.endsWith('e')) w = w.slice(0, -1);
    if (!out.includes(w)) out.push(w);
  }
  return out;
}

export class NluModel {
  readonly vocabSize: number;
  readonly objectCount: number;

  private readonly priors: Record<string, number>;
  private readonly weights: Record<string, Record<string, number>>;
  private readonly explicitRe: RegExp;
  private readonly refusalRe: RegExp;
  private readonly screenRe: RegExp;
  private readonly chatScreenRe: RegExp;
  private readonly unsupportedRe: RegExp;
  private readonly placeStepRe: RegExp;
  private readonly selfHarmRe: RegExp;
  private readonly selfHarmIntentRe: RegExp;
  private readonly injuryReportRe: RegExp;
  private readonly injuryStripRe: RegExp;
  private readonly objectUses: NluModelFile['object_uses'];
  private readonly classWords: Set<string>;
  private readonly statedWords: Set<string>;
  private readonly unknownMargin: number;
  private readonly multiWord: { re: RegExp; len: number; action: string; obj: string | null; loc: string | null }[] = [];
  private readonly singleWord: { re: RegExp; len: number; action: string; obj: string | null; loc: string | null }[] = [];
  private readonly objects: { name: string; re: RegExp }[];
  private readonly locations: { name: string; re: RegExp }[];
  private readonly knownObjects: string[];
  private readonly knownLocations: string[];
  private readonly commonsenseKeys: string[];
  private readonly vocabWords: string[];
  private readonly u: Understanding;
  private readonly aliases: Map<string, Set<string>>;
  private lex: Lexicon | null = null;
  private things: [Lexicon, Set<string>] | null = null;
  private singleMemo: Map<string, NluResult> | null = null;

  private readonly needScorer: NluModelFile['need_scorer'];
  private readonly commonsense: NluModelFile['commonsense'];

  constructor(data: NluModelFile) {
    this.needScorer = data.need_scorer;
    this.commonsense = data.commonsense;
    this.vocabSize = data.vocab_size;
    this.objectCount = data.known_objects.length;
    this.priors = data.action_priors;
    this.weights = data.action_feature_weights;
    this.explicitRe = new RegExp(`\\b(?:${data.explicit_patterns.join('|')})\\b`, 'i');

    this.refusalRe = new RegExp(data.refusal_patterns.join('|'));
    this.screenRe = new RegExp(data.screen_patterns.join('|'));
    this.chatScreenRe = new RegExp(data.chat_screen_patterns.join('|'));
    this.unsupportedRe = new RegExp(data.unsupported_patterns.join('|'));
    this.placeStepRe = new RegExp(data.place_step_patterns.join('|'));
    this.selfHarmRe = new RegExp(data.self_harm_patterns.join('|'));
    this.selfHarmIntentRe = new RegExp(data.self_harm_intent_patterns.join('|'));
    this.injuryReportRe = new RegExp(data.injury_report_patterns.join('|'));
    this.injuryStripRe = new RegExp('(?:' + data.injury_report_patterns.join('|') + ')' + INJURY_OBJECT_SOURCE, 'g');
    this.objectUses = data.object_uses;
    this.classWords = new Set(data.object_uses.class_words);
    this.statedWords = new Set(data.object_uses.stated_words ?? []);
    this.unknownMargin = data.unknown_margin;

    for (const [kw, action, obj, loc] of data.commonsense) {
      (kw.includes(' ') ? this.multiWord : this.singleWord).push({ re: wordRe(kw), len: kw.length, action, obj, loc });
    }
    // Longest phrase wins for multi-word matches (mirrors the Python sort).
    this.multiWord.sort((a, b) => b.len - a.len);

    const byLengthDesc = (names: string[]) =>
      [...names]
        .sort((a, b) => b.length - a.length)
        .map((name) => ({ name, re: wordRe(name.replace(/_/g, ' ')) }));
    this.objects = byLengthDesc(data.known_objects);
    this.locations = byLengthDesc(data.known_locations);
    this.knownObjects = data.known_objects;
    this.knownLocations = data.known_locations;
    this.commonsenseKeys = data.commonsense.map((c) => c[0]);
    // the classifier vocabulary: every action has a weight for every token
    this.vocabWords = Object.keys(Object.values(data.action_feature_weights)[0] ?? {}).filter((w) => !w.includes('_'));
    this.u = buildUnderstanding(data);
    this.aliases = new Map(data.object_uses.objects.map((e) => [e.object, new Set(e.aliases ?? [])]));
  }

  static async load(url: string): Promise<NluModel> {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`NLU model fetch failed: ${res.status}`);
    return new NluModel((await res.json()) as NluModelFile);
  }

  private static tokenize(text: string): string[] {
    const tokens = text
      .toLowerCase()
      .replace(/[^\p{L}\p{N}_\s]/gu, ' ')
      .split(/\s+/)
      .filter(Boolean);
    const features = [...tokens];
    for (let i = 0; i < tokens.length - 1; i++) features.push(`${tokens[i]}_${tokens[i + 1]}`);
    return features;
  }

  /**
   * Structured intent for one utterance. `state` is the dialogue state, updated in place; pass the same object on
   * every turn so "it", "the other one", "same spot" resolve. A multi-step command lists its steps in
   * parameters.steps (the top level is the first step); a refusal says why in parameters.message.
   */
  predict(text: string, state?: NluDialogueState): NluResult {
    this.singleMemo = new Map();
    try {
      const dialogue = state ?? {};
      const followup =
        Boolean(dialogue.last_action || (dialogue.recent_objects ?? []).length) &&
        /\b(?:it|them|one|same|too|also|instead|meant|mean|again|there)\b|^\s*(?:and|now|then|ok|okay|no)\b/.test((text || '').toLowerCase());
      return this.learnedNeed(this.understand(text, dialogue), text, dialogue, followup);
    } finally {
      this.singleMemo = null;
    }
  }

  /** (object, score, lead over the runner-up) for the words of a need; null when nothing is known. */
  private scoreNeed(text: string): [string, number, number] | null {
    const data = this.needScorer;
    if (!data) return null;
    const rare = Math.log(data.objects.length);
    let total = 0;
    const scores = new Map<number, number>();
    for (const f of needFeatures(text)) {
      const q = hasKey(data.idf, f) ? data.idf[f] : undefined;
      total += (q === undefined ? rare : q) ** 2;
      for (const [i, w] of hasKey(data.weights, f) ? data.weights[f] : []) scores.set(i, (scores.get(i) ?? 0) + (q ?? 0) * w);
    }
    if (!scores.size) return null;
    const ranked = [...scores.entries()].sort((a, b) => b[1] - a[1] || a[0] - b[0]);
    const length = Math.sqrt(total);
    const best = ranked[0][1] / length;
    const second = ranked.length > 1 ? ranked[1][1] / length : 0;
    return [data.objects[ranked[0][0]], best, best - second];
  }

  /** A need that names no object, or only mentions a thing in passing: ask the learned scorer. Hazards are
   *  checked on the words and on the object it names, so it never makes a request safer. */
  private learnedNeed(result: NluResult, text: string, state: NluDialogueState, followup: boolean): NluResult {
    const u = this.u;
    const params = result.parameters;
    if (result.action === 'explicit_blocked' || followup || 'steps' in params || 'refused_step' in params) return result;
    if (![undefined, null, 'uncertain', 'statement'].includes(params.reason as string | null | undefined)) return result;
    const raw = text.trim();
    const norm = this.normalize(raw.toLowerCase());
    const action = result.action;
    if (action !== 'unknown' && action !== 'pick' && action !== 'place') return result;
    const command = norm.split(/[,;.!?]|\b(?:and|then|so|but)\b/).some((p) => this.lead(p).fams.length > 0);
    let named = this.explicitObject(norm);
    if (named !== null && (u.placeholders.has(named) || this.classWords.has(named))) named = null;
    const place = this.findLocation(norm)[0];
    if (place !== null && place !== 'user' && action !== 'unknown' && !/\b(?:too|my)\b/.test(norm)) return result;
    // an order stands as it was understood, unless all it names is "something"
    if (command && (named || !/\b(?:something|anything)\b/.test(norm))) return result;
    const words = norm.match(/[a-z]+/g) ?? [];
    if (!named && words.some((w) => this.statedWords.has(w))) return result; // a colour or a shape: described, not a need
    if (action === 'place' && u.placementCueRe.test(norm)) return result;
    if (named) {
      const name = alt([named, ...(this.aliases.get(named) ?? [])].map((w) => w.replace(/_/g, ' ')));
      const asked = new RegExp(
        '\\b(?:need|want|like|use|fancy|with)\\s+(?:(?:a|an|the|my|some|that|this)\\s+)?(?:(?:glass|cup|bottle|mug|drink)\\s+of\\s+|\\w+\\s+)?' + name + '\\b|\\b' + name + '\\s+(?:please|would)\\b'
      );
      if (asked.test(norm)) return result;
    }
    if (action === 'unknown' && (!NEED_CUE_RE.test(norm) || NO_NEED_RE.test(norm))) return result;
    const guessed = action === 'pick' && Boolean(result.target_object) && !named;
    if (
      guessed &&
      (this.objectForNeed(norm) || words.some((w) => this.commonsense.some((c) => c[0] === w && c[2] === result.target_object)))
    ) {
      return result; // the curated use terms already chose one
    }
    const found = this.scoreNeed(norm);
    if (!found) return result;
    const [obj, score, margin] = found;
    const limit = NEED_LIMITS[action === 'unknown' ? 'still' : guessed ? 'guess' : named ? 'context' : 'unnamed'];
    if (obj === NONE || score < limit[0] || margin < limit[1]) return result;
    const step: Step = { status: 'step', action: 'pick', object: obj, location: 'user' } as Step;
    const vulnerable = new RegExp(u.safety.class_rules.sets.vulnerable);
    const tags = this.tags(obj);
    const hazard =
      this.classHazard(norm) ||
      this.hazard('hand me the ' + obj.replace(/_/g, ' '), step) ||
      ((tags.has('sharp') || tags.has('heat_source')) && vulnerable.test(norm) ? 'near_person' : null);
    if (hazard) {
      if (action === 'unknown') return result;
      return this.refusal(hazard, state, []);
    }
    this.remember(state, [step], [obj]);
    return { ...result, action: 'pick', target_object: obj, target_location: 'user', parameters: {}, confidence: round2(Math.min(0.99, 0.5 + score)) };
  }

  /** One clause through the rules and the classifier (the parser before dialogue state and steps). */
  private parseSingle(text: string): NluResult {
    // Within one predict() the same clause is parsed once (it has no state); callers get their own copy.
    const memo = this.singleMemo;
    const hit = memo?.get(text);
    if (hit) return { ...hit, parameters: { ...hit.parameters } };
    const result = this.applyNeed(this.predictText(text), text);
    memo?.set(text, { ...result, parameters: { ...result.parameters } });
    return result;
  }

  /**
   * A need or a use ("something to write with") names no object: pick the object made for it (object_uses.json,
   * the same list for every object). Only for a `pick` whose object the user did not name. Mirrors model.py.
   */
  private applyNeed(result: NluResult, text: string): NluResult {
    if (result.action !== 'pick' || result.parameters.reason) return result;
    const lower = (text ?? '').trim().toLowerCase();
    if (NEGATION_WORD_RE.test(lower)) return result; // a negated or refused need is never fulfilled
    const words = lower.match(/[a-z]+/g) ?? [];
    if (words.some((w) => this.statedWords.has(w))) return result; // a colour or a shape names the object
    const obj = result.target_object;
    if (obj && !this.classWords.has(obj) && wordRe(obj.replace(/_/g, ' ')).test(lower)) return result;
    const found = this.objectForNeed(lower);
    if (found === null) return result;
    const needed = found.object;
    if (obj && !this.classWords.has(obj) && found.score < 2) return result;
    if (obj && this.objectUses.objects.find((e) => e.object === needed)?.aliases?.includes(obj)) return result;
    const statesDestination =
      HANDOVER_STATION_RE.test(lower) || SIDE_RE.test(lower) || this.locations.some((l) => l.re.test(lower));
    return { ...result, target_object: needed, target_location: statesDestination ? result.target_location : 'user' };
  }

  private objectForNeed(lower: string): { object: string; score: number } | null {
    const tokens = lower.match(/[a-z]+/g) ?? [];
    const padded = ` ${tokens.join(' ')} `;
    // A tie goes to the object with more specific terms (not class words like "drink"); file order breaks any remaining tie.
    let best: { score: number; specific: number; object: string } | null = null;
    for (const entry of this.objectUses.objects) {
      let score = 0;
      let specific = 0;
      for (const term of entry.uses) {
        const hit = term.includes(' ')
          ? padded.includes(` ${term} `)
          : tokens.some((t) => t === term || (term.length >= 5 && t.startsWith(term)));
        if (hit) {
          score += 1;
          if (!this.classWords.has(term)) specific += 1;
        }
      }
      if (score > 0 && (best === null || score > best.score || (score === best.score && specific > best.specific))) {
        best = { score, specific, object: entry.object };
      }
    }
    return best;
  }

  private predictText(text: string): NluResult {
    const raw = (text ?? '').trim();
    const lower = raw.toLowerCase();
    const make = (
      action: string,
      target_object: string | null,
      target_location: string | null,
      parameters: Record<string, unknown>,
      confidence: number
    ): NluResult => ({ action, target_object, target_location, parameters, confidence });

    if (!raw) return make('unknown', null, null, {}, 0);

    // 0. Safety interlock
    if (this.explicitRe.test(raw)) {
      return make(
        'explicit_blocked',
        null,
        null,
        { error: 'Cannot process explicit words.', reason: 'Cannot process explicit words.', flagged: true },
        0
      );
    }

    // 0a. Self-harm: the arm does not act; the host shows a caring message (reason `self_harm`)
    const harmText = this.injuryReportRe.test(lower) ? lower.replace(this.injuryStripRe, ' ') : lower;
    if (this.selfHarmRe.test(harmText) || this.selfHarmIntentRe.test(lower)) return make('unknown', null, null, { reason: 'self_harm' }, 0.9);

    // 0b. Negation scope: refused clauses are dropped; a valid remaining clause is still obeyed.
    const clauses = lower.split(CLAUSE_SPLIT_RE).filter(Boolean);
    const refused = clauses.filter((c) => this.refusalRe.test(c));
    if (refused.length > 0) {
      const kept = clauses.filter((c) => !this.refusalRe.test(c));
      const content = kept.flatMap((c) => c.match(/[a-z0-9_]+/g) ?? []).filter((w) => !FILLER_WORDS.has(w));
      if (content.length > 0) {
        const inner = this.parseSingle(kept.join(', '));
        const concrete = inner.target_object !== null || CONCRETE_NO_OBJECT_ACTIONS.has(inner.action);
        if (inner.action !== 'unknown' && inner.action !== 'explicit_blocked' && concrete) return inner;
      }
      const joined = refused.join(' ');
      const named = this.objects.find((o) => o.re.test(joined))?.name ?? null;
      return make('unknown', named, null, { reason: 'negated' }, 0.9);
    }

    // 0c. Unsafe, impossible, out-of-scope or whole-scene requests are refused outright.
    // A clause that reports an injury ("I cut my finger") is left out of the harm screen; the others are screened.
    const screened = this.injuryReportRe.test(lower) ? lower.replace(this.injuryStripRe, ' ') : lower;
    if (this.screenRe.test(screened)) return make('unknown', null, null, { reason: 'refused' }, 0.9);
    if (this.chatScreenRe.test(lower)) return make('unknown', null, null, { reason: 'chat' }, 0.9);
    if (this.unsupportedRe.test(lower)) return make('unknown', null, null, { reason: 'unsupported' }, 0.9);

    // 1. Coordinate move
    const coord = lower.match(
      /(?:x\s*=\s*|coordinates\s+)?([-\d.]+)[,\s]+(?:y\s*=\s*)?([-\d.]+)[,\s]+(?:z\s*=\s*)?([-\d.]+)/
    );
    if (coord && ['move', 'go to', 'navigate', 'position'].some((w) => lower.includes(w))) {
      const [x, y, z] = [coord[1], coord[2], coord[3]].map(Number);
      if (![x, y, z].some(Number.isNaN)) return make('move_to_pose', null, null, { x, y, z }, 0.95);
    }

    // 2. Multi-word commonsense, then tool intents
    for (const m of this.multiWord) {
      if (m.re.test(lower)) return make(m.action, m.obj, m.loc, {}, 0.98);
    }
    if (
      ['cut', 'trim', 'snip', 'shears'].some((w) => lower.includes(w)) &&
      !['pick up paper', 'grab paper', 'lift paper'].some((w) => lower.includes(w))
    ) {
      return make('pick', 'scissors', 'user', { activity_context: 'cutting' }, 0.98);
    }
    if (['staple', 'stapling', 'bind papers', 'fasten papers'].some((w) => lower.includes(w))) {
      return make('pick', 'stapler', 'user', { activity_context: 'stapling' }, 0.98);
    }

    // 3. Explicit known object? (blocks single-word commonsense, as in Python)
    const wanted = lower.replace(CONTRAST_RE, ' ');
    const explicitObj = this.objects.find((o) => o.re.test(wanted)) ?? null;
    if (explicitObj === null) {
      for (const m of this.singleWord) {
        if (m.re.test(lower)) return make(m.action, m.obj, m.loc, {}, 0.96);
      }
    }

    // 4. Naive Bayes over unigram + bigram features
    // a leading correction ("not that one, ...") says nothing about the action: classify the rest
    // (and the same for a reported or avoided injury: "I hurt my finger, bring a plaster" asks for the plaster)
    let wantedText = lower.replace(LEADING_HELPER_RE, '').replace(LEADING_CONTRAST_RE, ' ');
    if (this.injuryReportRe.test(wantedText)) {
      wantedText = wantedText.replace(this.injuryStripRe, ' ');
    }
    const tokens = NluModel.tokenize(/[a-z]/.test(wantedText) ? wantedText : raw);
    const scores: Record<string, number> = {};
    for (const [act, w] of Object.entries(this.weights)) {
      let s = this.priors[act] ?? -10;
      for (const t of tokens) {
        const v = w[t];
        if (v !== undefined) s += v;
      }
      scores[act] = s;
    }
    const max = Math.max(...Object.values(scores));
    const exps = Object.fromEntries(Object.entries(scores).map(([a, s]) => [a, Math.exp(s - max)]));
    const sum = Object.values(exps).reduce((a, b) => a + b, 0);
    let best = 'unknown';
    let bestP = -1;
    for (const [a, e] of Object.entries(exps)) {
      const p = e / sum;
      if (p > bestP) {
        bestP = p;
        best = a;
      }
    }
    if (best === 'unknown' || best === 'explicit_blocked') {
      // The small `unknown` / `explicit_blocked` classes are cheap for unseen words; they must win clearly.
      // Real explicit language is caught earlier by the pattern interlock. See model.py.
      let runner = '';
      for (const a of Object.keys(scores)) {
        if (a !== 'unknown' && a !== 'explicit_blocked' && (runner === '' || scores[a] > scores[runner])) runner = a;
      }
      if (scores[best] - scores[runner] < this.unknownMargin) {
        best = runner;
        bestP = exps[runner] / sum;
      }
    }

    // A command that ends by putting something somewhere is a `place` (see _PLACE_STEP_PATTERNS in model.py).
    if ((best === 'pick' || best === 'go_home' || best === 'move_to_pose') && this.placeStepRe.test(lower) && !/\bmy\s+hands?\b/.test(lower)) {
      best = 'place';
      bestP = exps.place / sum;
    }

    // 5. Slots
    const slotText = lower.replace(CONTRAST_RE, ' ');
    let target_object = explicitObj?.name ?? null;
    // The handover mat is the user station, distinct from the storage tray.
    const side = SIDE_RE.exec(slotText);
    let target_location = HANDOVER_STATION_RE.test(slotText)
      ? 'user'
      : side
        ? side[1] ?? side[2] ?? side[3]
        : this.locations.find((l) => l.re.test(slotText))?.name ?? null;
    // Hand-over to the speaker (pick only): recipient wording always wins; delivery verbs only when no location named.
    if (best === 'pick' && (RECIPIENT_RE.test(slotText) || (target_location === null && DELIVERY_RE.test(slotText)))) {
      target_location = 'user';
    }

    if (target_object === null && (best === 'pick' || best === 'place')) {
      const m = slotText.match(
        /(?:pick|grab|lift|give|hand|bring|pass|place|put|drop)\s+(?:(?:me|us)\s+)?(?:up\s+)?(?:the\s+|a\s+|an\s+)?([a-z0-9_-]+(?:\s+[a-z0-9_-]+)?)/
      );
      if (m) {
        const words = m[1].trim().split(/\s+/);
        if (words.length > 1 && OBJECT_STOP_WORDS.has(words[1])) words.length = 1;
        const cand = words.join('_');
        if (!['coordinates', 'pose', 'home', 'gripper', 'hand'].includes(cand)) target_object = cand;
      }
    }
    if (target_location === null && (best === 'pick' || best === 'place')) {
      const m = slotText.match(/(?:in|into|on|onto|from|at)\s+(?:the\s+|a\s+|an\s+)?([a-z0-9_-]+)/);
      if (m) {
        const cand = m[1].trim().replace(/ /g, '_');
        if (!(['table', 'shelf', 'bin', 'tray'].indexOf(cand) < 0 && cand === target_object)) target_location = cand;
      }
    }
    if (best === 'unknown') {
      target_object = null;
      target_location = null;
    }

    return make(
      best,
      target_object,
      target_location,
      best === 'unknown' ? { reason: 'uncertain' } : {},
      round2(bestP)
    );
  }

  // ── Understanding layer: typos, chat, steps, references, descriptions, object hazards (model.py _lexicon ... _remember) ──

  private lexicon(): Lexicon {
    if (this.lex) return this.lex;
    const u = this.u;
    const setDefault = (m: Map<string, string>, k: string, v: string) => {
      if (!m.has(k)) m.set(k, v);
    };
    const objects = new Map<string, string>();
    for (const name of this.knownObjects) setDefault(objects, name.replace(/_/g, ' '), name);
    for (const e of this.objectUses.objects) setDefault(objects, e.object.replace(/_/g, ' '), e.object);
    for (const e of this.objectUses.objects) {
      for (const alias of e.aliases ?? []) {
        const surface = alias.replace(/_/g, ' ');
        if (!this.classWords.has(surface) && !u.placeholders.has(surface) && !this.statedWords.has(surface)) {
          setDefault(objects, surface, e.object);
        }
      }
    }
    const locations = new Map<string, string>();
    for (const name of this.knownLocations) if (name !== 'user') setDefault(locations, name.replace(/_/g, ' '), name);
    for (const [surface, name] of Object.entries(u.lang.extra_locations)) setDefault(locations, surface, name);
    const words = new Set<string>([...u.functionWords, ...u.verbFamilies.keys(), ...u.placeholders]);
    const addWords = (phrase: string) => {
      for (const w of splitWs(phrase)) words.add(w);
    };
    for (const phrase of [
      ...objects.keys(),
      ...locations.keys(),
      ...this.commonsenseKeys,
      ...u.lang.fillers,
      ...Object.values(u.lang.slang)
    ]) {
      addWords(phrase);
    }
    for (const group of Object.values(u.safety.tags)) for (const phrase of group) addWords(phrase);
    for (const e of this.objectUses.objects) for (const phrase of [...e.uses, ...(e.describe ?? [])]) addWords(phrase);
    for (const w of u.modifierWords) words.add(w);
    for (const w of Object.keys(u.safety.number_words)) words.add(w);
    for (const w of Object.keys(u.safety.units.length_m)) words.add(w);
    for (const w of Object.keys(u.safety.units.mass_kg)) words.add(w);
    for (const w of this.vocabWords) words.add(w);
    const spell = new Map<string, number>();
    const locWords = new Set([...locations.keys()].flatMap(splitWs));
    const objectWords = new Set([...objects.keys()].flatMap(splitWs));
    [u.functionWords, new Set(u.verbFamilies.keys()), locWords, objectWords].forEach((group, prio) => {
      for (const w of group) if (/^[a-z]{3,}$/.test(w) && !spell.has(w)) spell.set(w, prio);
    });
    const compounds = new Map<string, string>();
    for (const name of [...new Set([...objects.keys(), ...locations.keys()])].sort(cmp)) {
      if (name.includes(' ') || name.length < 6) continue;
      for (let i = 3; i < name.length - 2; i++) {
        const left = name.slice(0, i);
        const right = name.slice(i);
        if (words.has(left) || words.has(right)) setDefault(compounds, left + ' ' + right, name);
      }
    }
    const needKeys = this.commonsenseKeys.filter((k) => !objects.has(k));
    const locAlt = alt(locations.keys());
    const preps = alt([...u.lang.directional_preps, ...u.lang.source_preps]);
    this.lex = {
      objects,
      objectRe: wre(objects.keys()),
      locations,
      locationSurfaces: [...locations.keys()].sort(cmp),
      locationCanon: new Set(locations.values()),
      locationWordRe: new RegExp(WB_START + locAlt + '(?![a-z0-9])'),
      locPhraseRe: new RegExp(
        WB_START + '(' + preps + ')\\s+(?:(?:the|a|an|my|your|our|that|this|its)\\s+)?(?:[a-z]+\\s+(?:of\\s+(?:the\\s+)?)?){0,2}?(' +
          locAlt + ')(?![a-z0-9])'
      ),
      locFuzzyRe: new RegExp(WB_START + '(' + preps + ")\\s+(?:the|a|an)\\s+([a-z]+)(?![a-z0-9'])"),
      familiar: words,
      objectWords,
      spell: [...spell.entries()].sort((a, b) => a[1] - b[1] || cmp(a[0], b[0])),
      spellCache: new Map(),
      compounds,
      needRe: wre(needKeys)
    };
    return this.lex;
  }

  private spellFix(word: string): string {
    const lex = this.lexicon();
    const cached = lex.spellCache.get(word);
    if (cached !== undefined) return cached;
    const maxd = word.length <= 7 ? 1 : 2;
    let best: [number, number, number, string] | null = null;
    for (const [cand, prio] of lex.spell) {
      const diff = Math.abs(cand.length - word.length);
      if (diff > maxd) continue;
      if (word.length <= 5 && cand.length === word.length && sortedChars(cand) !== sortedChars(word)) continue;
      if (word.length === 3 && cand.length !== 4 && sortedChars(cand) !== sortedChars(word)) continue;
      const d = osa(word, cand);
      if (d <= maxd) {
        const key: [number, number, number, string] = [d, prio, diff, cand];
        if (
          best === null ||
          key[0] < best[0] ||
          (key[0] === best[0] && (key[1] < best[1] || (key[1] === best[1] && (key[2] < best[2] || (key[2] === best[2] && key[3] < best[3])))))
        ) {
          best = key;
        }
      }
    }
    const fixed = best ? best[3] : word;
    lex.spellCache.set(word, fixed);
    return fixed;
  }

  private normalize(lower: string): string {
    const lex = this.lexicon();
    const u = this.u;
    let text = oneSpace(lower.replace(/\u2019/g, "'")).trim();
    text = text.replace(u.leadInRe, '$1');
    const parts = text.split(' ');
    const out: string[] = [];
    let i = 0;
    while (i < parts.length) {
      if (i + 1 < parts.length && /^[a-z]+$/.test(parts[i])) {
        const m = /^([a-z]+)(.*)$/.exec(parts[i + 1]);
        const key = m ? parts[i] + ' ' + m[1] : '';
        if (m && lex.compounds.has(key)) {
          out.push(lex.compounds.get(key)! + m[2]);
          i += 2;
          continue;
        }
      }
      out.push(parts[i]);
      i += 1;
    }
    text = out.join(' ').replace(/[a-z0-9]+(?:'[a-z]+)?/g, (w) => {
      if (has(u.lang.slang, w)) return u.lang.slang[w];
      if (lex.familiar.has(w) || !/^[a-z]{3,}$/.test(w)) return w;
      // "sliced", "burnt", "crayons": a familiar word with an ending is not a typo
      if (u.lang.inflections.some((e) => w.endsWith(e) && lex.familiar.has(w.slice(0, w.length - e.length)))) return w;
      return this.spellFix(w);
    });
    for (const [pattern, repl] of u.homophones) text = text.replace(pattern, repl);
    return text;
  }

  private lead(text: string): Lead {
    const u = this.u;
    const s = text.trim().replace(u.fillerLeadRe, '').trim();
    const negated = NEGATED_LEAD_RE.test(s);
    const m = /^([a-z]+)/.exec(s);
    const word = m ? m[1] : '';
    let fams = [...(u.verbFamilies.get(word) ?? [])];
    if (word === 'let' && /^let\s+(?:it\s+|them\s+)?go\b/.test(s)) fams = ['open'];
    return { verb: fams.length ? word : '', fams, text: s, rest: fams.length ? s.slice(word.length) : s, negated };
  }

  private verbSearch(text: string): Lead {
    const first = this.lead(text);
    if (first.fams.length) return first;
    for (const part of text.split(CLAUSE_PARTS_RE).slice(1)) {
      const info = this.lead(part);
      if (info.fams.length) return info;
    }
    return first;
  }

  private isStepLike(frag: string, prev: SegRecord | null, sep: string): boolean {
    if (matchAt(this.u.correctionRe, frag.trim(), 0)) return false;
    const info = this.lead(frag);
    if (info.fams.length || info.negated) return true;
    if (prev === null) return false;
    const s = info.text;
    if (!/^(?:the|a|an|my|your|this|that|some)\s+[a-z]/.test(s)) return false;
    if (sep.includes('then') || sep.includes('after')) return true;
    return this.lexicon().locPhraseRe.test(s) && prev.has_location;
  }

  private segments(text: string): string[] {
    const frags: [string, string][] = [];
    let last = 0;
    let sep = '';
    for (const m of findAll(SEP_RE, text)) {
      frags.push([sep, text.slice(last, m.index)]);
      sep = m[0];
      last = endOf(m);
    }
    frags.push([sep, text.slice(last)]);
    const segs: SegRecord[] = [];
    for (const [fsep, frag] of frags) {
      if (!frag.trim()) {
        if (segs.length) segs[segs.length - 1].tail += fsep;
        continue;
      }
      const prev = segs.length ? segs[segs.length - 1] : null;
      if (prev !== null && prev.step_like && this.isStepLike(frag, prev, fsep)) {
        const info = this.lead(frag);
        let body = frag;
        if (!info.fams.length && !info.negated) body = prev.verb_prefix + ' ' + info.text;
        segs.push(this.segRecord(body));
      } else if (prev !== null) {
        prev.text = prev.text + prev.tail + fsep + frag;
        prev.tail = '';
        prev.has_location = prev.has_location || this.lexicon().locPhraseRe.test(frag);
      } else {
        segs.push(this.segRecord(frag));
      }
    }
    return segs.map((s) => s.text.trim()).filter(Boolean);
  }

  private segRecord(text: string): SegRecord {
    const info = this.lead(text);
    const s = info.text;
    const m = /\b(?:the|a|an|my|your|his|her|this|that|some|its)\b/.exec(s);
    const prefix = m && info.fams.length ? s.slice(0, m.index).trim() : info.verb || s.split(' ')[0];
    return {
      text,
      tail: '',
      step_like: Boolean(info.fams.length || info.negated),
      verb_prefix: prefix,
      has_location: this.lexicon().locPhraseRe.test(text)
    };
  }

  private resolveRefs(seg: string, mentions: string[], state: NluDialogueState, prevAction: string | null): string {
    const u = this.u;
    const name = (obj: string) => 'the ' + obj.replace(/_/g, ' ');
    let text = seg;
    if (mentions.length) {
      const other = mentions.length > 1 ? mentions[1] : null;
      const oldest = mentions[Math.min(1, mentions.length - 1)];
      text = text.replace(/\b(?:the\s+)?other\s+one\b|\bthe\s+other\b(?!\s+(?:side|end|way|day|room|hand)\b)/g, (m0) =>
        other ? name(other) : m0
      );
      text = text.replace(/\b(?:the\s+)?(?:first|former)\s+one\b|\bthe\s+former\b/g, () => name(oldest));
      text = text.replace(/\b(?:the\s+)?(?:second|last|latter)\s+one\b|\bthe\s+latter\b/g, () => name(mentions[0]));
      // "the blue one": the colour or shape said, on the kind of thing last talked about
      const head = mentions[0].split('_').pop()!;
      text = sub(u.statedOneRe, text, (m) => 'the ' + m[1] + ' ' + head);
      text = text.replace(/\b(?:that|this|the\s+same)\s+(?:one|thing)\b/g, () => name(mentions[0]));
    }
    const tokens = findAll(/[a-z0-9]+(?:'[a-z]+)?/, text);
    const gripperActs = ['open_gripper', 'close_gripper'];
    const gripperCtx =
      (prevAction !== null && gripperActs.includes(prevAction)) ||
      (!mentions.length && gripperActs.includes(state.last_action ?? ''));
    const afterOk = new Set([...u.particles, 'on', 'in', 'into', 'to', 'here', 'there', 'onto', 'for', 'please', 'now']);
    const beforeOk = new Set(['of', 'for', 'with', 'to', 'on', 'in', 'into', 'onto', 'at', 'from', 'about', 'up', 'down', 'back', 'go']);
    let out = '';
    let last = 0;
    tokens.forEach((tok, i) => {
      const w = tok[0];
      if (!['it', 'them', 'that', 'this'].includes(w) || i === 0) return;
      const before = tokens[i - 1][0];
      const after = i + 1 < tokens.length ? tokens[i + 1][0] : '';
      if ((w === 'that' || w === 'this') && after && !afterOk.has(after)) return;
      if (!u.verbFamilies.has(before) && !beforeOk.has(before)) return;
      const fams = u.verbFamilies.get(before) ?? [];
      let repl: string;
      if ((fams.includes('open') || fams.includes('close') || before === 'go') && (gripperCtx || !mentions.length)) {
        repl = 'the gripper';
      } else if (mentions.length) {
        repl = name(mentions[0]);
      } else {
        return;
      }
      out += text.slice(last, tok.index) + repl;
      last = endOf(tok);
    });
    text = out + text.slice(last);
    const loc = state.last_location;
    if (loc && loc !== 'user' && !this.findLocation(text)[0]) {
      text = text.replace(
        /\b(?:(in|into|on|onto|to|at)\s+)?there\b(?!\s*(?:is|are|was|were|'s))/g,
        (_m0, g1: string | undefined) => (g1 || 'in') + ' the ' + loc.replace(/_/g, ' ')
      );
    }
    return text;
  }

  private maskLocations(text: string): string {
    return sub(this.lexicon().locPhraseRe, text, blank);
  }

  private isHead(text: string, end: number): boolean {
    const u = this.u;
    const rest = text.slice(end);
    const m = /^\s*([a-z0-9]+(?:'[a-z]+)?)/.exec(rest);
    if (!m || /^\s*[^a-z0-9\s']/.test(rest)) return true;
    const w = m[1];
    const lex = this.lexicon();
    if (u.modifierWords.has(w)) return false;
    if ((w.includes("'") && !w.endsWith("'s")) || u.objStop.has(w) || u.functionWords.has(w) || u.verbFamilies.has(w)) return true;
    if (matchAt(lex.locationWordRe, rest.trimStart(), 0)) return true;
    return !(lex.objectWords.has(w) || !lex.familiar.has(w));
  }

  private npAfter(rest: string): string[] {
    const u = this.u;
    const words = rest.split(/[,;.!?]/)[0].match(/[a-z0-9][a-z0-9'-]*/g) ?? [];
    let i = 0;
    while (i < words.length && ((u.particles.has(words[i]) && !['it', 'them', 'in', 'on'].includes(words[i])) || u.determiners.has(words[i]))) i++;
    const np: string[] = [];
    while (i < words.length && np.length < 4) {
      const w = words[i];
      if (u.objStop.has(w) || u.relativeWords.has(w)) break;
      np.push(w.replace(/'s/g, ''));
      i++;
    }
    return np;
  }

  private describe(text: string): [number, number, string] | null {
    const tokens = text.match(/[a-z]+/g) ?? [];
    const padded = ' ' + tokens.join(' ') + ' ';
    let best: [number, number, string] | null = null;
    for (const entry of this.objectUses.objects) {
      let score = 0;
      let specific = 0;
      for (const [weight, terms] of [
        [2, entry.uses],
        [1, entry.describe ?? []]
      ] as [number, string[]][]) {
        for (const term of terms) {
          const hit = term.includes(' ')
            ? padded.includes(` ${term} `)
            : tokens.some((t) => t === term || (term.length >= 5 && t.startsWith(term)));
          if (hit) {
            score += weight;
            if (!this.classWords.has(term)) specific += 1;
          }
        }
      }
      if (score > 0 && (best === null || score > best[0] || (score === best[0] && specific > best[1]))) {
        best = [score, specific, entry.object];
      }
    }
    return best;
  }

  private explicitObject(text: string): string | null {
    const u = this.u;
    const lex = this.lexicon();
    const masked = this.maskLocations(sub(CONTRAST_MORE_RE, text, blank));
    const corr = findAll(u.correctionRe, masked);
    const regions = corr.length ? [endOf(corr[corr.length - 1]), 0] : [0];
    for (const start of regions) {
      let best: [number, number, string, number] | null = null;
      for (const m of findAll(lex.objectRe, masked, start)) {
        if (!this.isHead(masked, endOf(m))) continue;
        const surface = oneSpace(m[0]);
        const before = masked.slice(0, m.index).match(/[a-z0-9']+/g) ?? [];
        const prev = before.length ? before[before.length - 1] : '';
        if ((u.functionWords.has(surface) || u.verbFamilies.has(surface) || surface === 'can') && !u.determiners.has(prev)) continue;
        let canon = lex.objects.get(surface)!;
        if (this.statedWords.has(prev) || (this.statedWords.has(surface) && SIZE_WORDS.has(prev))) {
          if (!lex.objects.has(prev + ' ' + surface)) {
            const words: string[] = [];
            for (const w of [...before].reverse()) {
              if (u.determiners.has(w) || u.objStop.has(w) || u.verbFamilies.has(w) || words.length >= 2) break;
              words.unshift(w);
            }
            canon = [...words, ...splitWs(surface)].join('_');
          }
        }
        const rank: [number, number, string, number] = [lex.locations.has(surface) ? 1 : 0, m.index, canon, endOf(m)];
        if (best === null || rank[0] < best[0] || (rank[0] === best[0] && rank[1] < best[1])) best = rank;
      }
      if (best !== null) {
        // "the coffee in my thermos": a liquid is fetched in its container
        const inside = /^\s+(?:in|inside)\s+(?:the|my|your|that|this|a|its)\s+/.exec(masked.slice(best[3]));
        if (inside) {
          const tags = new Set([...this.tags(best[2]), ...this.tags(oneSpace(masked.slice(best[1], best[3])))]);
          if (tags.has('liquid')) {
            const m2 = matchAt(lex.objectRe, masked, best[3] + inside[0].length);
            if (m2) return lex.objects.get(oneSpace(m2[0]))!;
          }
        }
        return best[2];
      }
    }
    return null;
  }

  private resolveObject(text0: string, lead: Lead): [string | null, string] {
    const u = this.u;
    const text = sub(CONTRAST_MORE_RE, text0, blank);
    let rest = lead.rest;
    if (lead.fams.length && lead.fams[0] === 'deliver') {
      // "hand the kid the crayons": the first noun phrase is who gets it, the second is what
      const rcpt = matchAt(u.recipientNpRe, rest, 0);
      if (rcpt) rest = rest.slice(endOf(rcpt));
    }
    let np = lead.fams.length ? this.npAfter(rest) : [];
    if (!np.length || ['it', 'them', 'that', 'this'].includes(np[0])) {
      const plain = this.maskLocations(text);
      const m = /\b(?:the|a|an|my|your|this|that|some|whatever|what|something)\b/.exec(plain);
      np = m ? this.npAfter(plain.slice(m.index)) : [];
      if (m && ['whatever', 'what', 'something'].includes(m[0])) np = [m[0]];
    }
    const descMode = np.length > 0 && (u.placeholders.has(np[0]) || u.placeholders.has(np[np.length - 1]));
    if (descMode) {
      const found = this.describe(this.maskLocations(text));
      if (found && np.length === 1 && this.classWords.has(np[0]) && u.needFrameRe.test(text)) {
        const fallback = this.commonsense.find(([word]) => word === np[0])?.[2];
        if (fallback && this.aliases.get(found[2])?.has(fallback)) return [fallback, 'description'];
      }
      if (found !== null) return [found[2], 'description'];
    }
    const obj = this.explicitObject(text);
    if (obj !== null) return [obj, 'explicit'];
    if (descMode || !lead.fams.length) return [null, 'none'];
    const words = np.filter((w) => !['it', 'them', 'that', 'this', 'one', 'something', 'anything'].includes(w));
    return [words.length ? words.join('_') : null, 'capture'];
  }

  private toolFor(text: string, obj: string, how: string): [string, string] {
    const found = this.describe(this.maskLocations(text));
    if (found === null || found[2] === obj || found[0] < 4) return [obj, how];
    const surface = obj.replace(/_/g, ' ');
    const entry = this.objectUses.objects.find((e) => e.object === found[2])!;
    const subject = new RegExp(
      "(?:^|[,;.]\\s*)(?:my|the|this|that|our)\\s+(?:[a-z]+\\s+)?" + esc(surface) + "\\s+(?:is|are|was|keeps|has|won't|isn't|'s)\\b"
    ).test(text);
    if (entry.uses.includes(surface) || subject) return [found[2], 'description'];
    return [obj, how];
  }

  private findLocation(text: string): [string | null, string] {
    const u = this.u;
    const lex = this.lexicon();
    const t = sub(CONTRAST_MORE_RE, text, blank);
    const corr = findAll(u.correctionRe, t);
    const cut = corr.length ? endOf(corr[corr.length - 1]) : 0;
    if (HANDOVER_STATION_RE.test(t.slice(cut))) return ['user', 'dest'];
    const side = SIDE_RE.exec(t.slice(cut));
    if (side) return [side[1] || side[2] || side[3], 'dest'];
    const found: [number, string, string][] = findAll(lex.locPhraseRe, t).map((m) => [
      m.index,
      oneSpace(m[1]),
      lex.locations.get(oneSpace(m[2]))!
    ]);
    if (cut) {
      const after = found.filter((f) => f[0] >= cut);
      if (after.length) return [after[0][2], u.sourcePreps.includes(after[0][1]) ? 'source' : 'dest'];
      const m = searchFrom(lex.locationWordRe, t, cut);
      if (m && this.isHead(t, endOf(m))) return [lex.locations.get(oneSpace(m[0]))!, 'dest'];
    }
    const dest = found.filter((f) => !u.sourcePreps.includes(f[1]));
    if (dest.length) return [dest[0][2], u.pickDestPreps.has(dest[0][1]) ? 'pick_dest' : 'dest'];
    if (found.length) return [found[0][2], 'source'];
    const fuzzy = findAll(lex.locFuzzyRe, t);
    for (const m of fuzzy) {
      const word = m[2];
      if (
        u.possessives.has(word) ||
        u.pronounWords.has(word) ||
        u.determiners.has(word) ||
        lex.objects.has(word) ||
        FUZZY_SKIP.includes(word)
      ) {
        continue;
      }
      for (const surface of lex.locationSurfaces) {
        if (surface.includes(' ')) continue;
        if ((word.length >= 4 && surface.startsWith(word)) || osa(word, surface) <= (word.length <= 4 ? 1 : 2)) {
          const prep = oneSpace(m[1]);
          return [lex.locations.get(surface)!, u.sourcePreps.includes(prep) ? 'source' : 'dest'];
        }
      }
    }
    for (const m of fuzzy) {
      const word = m[2];
      const prep = oneSpace(m[1]);
      if (
        ['in', 'into', 'onto', 'on', 'inside'].includes(prep) &&
        !u.functionWords.has(word) &&
        !u.pronounWords.has(word) &&
        this.isHead(t, endOf(m))
      ) {
        return [word, 'unknown_dest'];
      }
    }
    return [null, 'none'];
  }

  private bareLocation(text: string, obj: string | null): string | null {
    const lex = this.lexicon();
    const t = sub(CONTRAST_MORE_RE, text, blank);
    for (const m of findAll(lex.locationWordRe, t)) {
      const canon = lex.locations.get(oneSpace(m[0]))!;
      if (canon !== obj && this.isHead(t, endOf(m))) return canon;
    }
    return null;
  }

  private mentions(text: string): string[] {
    const u = this.u;
    const lex = this.lexicon();
    const found: [number, string][] = [];
    const masked = this.maskLocations(sub(CONTRAST_MORE_RE, text, blank));
    for (const m of findAll(lex.objectRe, masked)) {
      const surface = oneSpace(m[0]);
      const before = masked.slice(0, m.index).match(/[a-z0-9']+/g) ?? [];
      const prev = before.length ? before[before.length - 1] : '';
      if (!this.isHead(masked, endOf(m))) continue;
      if ((u.functionWords.has(surface) || u.verbFamilies.has(surface) || surface === 'can') && !u.determiners.has(prev)) continue;
      let canon = lex.objects.get(surface)!;
      if (this.statedWords.has(prev) && !lex.objects.has(prev + ' ' + surface)) canon = prev + '_' + surface.replace(/ /g, '_');
      found.push([m.index, canon]);
    }
    for (const m of findAll(u.statedAltRe, masked)) {
      if (this.statedWords.has(m[2]) || lex.objects.has(m[2])) {
        const key = m[1] + '_' + m[2];
        if (found.every((f) => f[1] !== key)) found.push([m.index, key]);
      }
    }
    found.sort((a, b) => a[0] - b[0]);
    const out: string[] = [];
    for (const [, canon] of found) if (!out.includes(canon)) out.push(canon);
    return out;
  }

  private parseStep(seg: string): Step {
    const u = this.u;
    let legacy = this.parseSingle(seg);
    const params = legacy.parameters;
    const base = { text: seg, confidence: legacy.confidence, params: {} as Record<string, unknown> };
    if (legacy.action === 'explicit_blocked' && params.flagged) return { ...base, status: 'explicit', legacy };
    if (legacy.action === 'explicit_blocked') legacy = { ...legacy, action: 'unknown', target_object: null, target_location: null };
    const reason = params.reason;
    if (reason === 'self_harm') return { ...base, status: 'self_harm', legacy };
    if (reason === 'refused') return { ...base, status: 'screen', legacy };
    if (reason === 'negated') return { ...base, status: 'negated', object: legacy.target_object };
    if (reason === 'unsupported') return { ...base, status: 'unsupported' };
    if (legacy.action === 'move_to_pose' && has(params, 'x')) {
      return { ...base, status: 'step', action: 'move_to_pose', object: null, location: null, params: { ...params } };
    }

    const lead = this.verbSearch(seg);
    let fams = lead.fams;
    const masked = sub(CONTRAST_MORE_RE, seg, blank);
    let [obj, how] = this.resolveObject(seg, lead);
    const lt0 = legacy.target_object;
    if (
      how === 'explicit' &&
      lt0 &&
      obj !== lt0 &&
      obj !== null &&
      (this.aliases.get(obj)?.has(lt0) ?? false) &&
      !new RegExp('\\b' + esc(obj.replace(/_/g, ' ')) + '\\b').test(seg)
    ) {
      obj = lt0; // another name of the same object ("coffee" for the coffee mug): keep the model's
    }
    let [loc, locKind] = this.findLocation(seg);
    const isSelf = u.selfRe.test(seg);
    const userWords = RECIPIENT_RE.test(masked) || /\bmy\s+way\b|\bover\s+here\b|\bto\s+me\b/.test(masked);
    let action: string | null = null;
    const extra: Record<string, unknown> = {};

    if (lead.verb === 'hover' && (obj !== null || loc)) {
      // hovering moves over the thing and touches nothing
      const spot = loc && loc !== 'user' ? loc : obj;
      return { ...base, status: 'step', action: 'move_to_pose', object: obj, location: spot, params: {} };
    }
    if (fams.includes('press') && PRESSABLE_RE.test(masked)) {
      const pressable = obj !== null && PRESSABLE_RE.test(obj.replace(/_/g, ' '));
      let target: string | null = pressable ? obj : null;
      if (target === null) {
        const pm = PRESSABLE_RE.exec(masked)!;
        const words = masked.slice(0, endOf(pm)).match(/[a-z]+/g) ?? [];
        const np = words.slice(-2).filter((w) => !u.determiners.has(w) && !u.verbFamilies.has(w) && !u.objStop.has(w));
        target = np.length ? np.join('_') : pm[0];
      }
      if (!pressable) target = obj || target;
      return { ...base, status: 'step', action: 'move_to_pose', object: target, location: target, params: {} };
    }
    if (fams.length && fams[0] === 'press' && !fams.includes('place')) fams = fams.slice(1);
    const goHome = u.goHomeRe.test(masked) && (how !== 'explicit' || isSelf);
    if (goHome && (!fams.length || ['go', 'place', 'pick', 'other', 'deliver'].includes(fams[0]) || isSelf)) {
      action = 'go_home';
      obj = null;
      loc = null;
    } else if (
      fams.includes('open') &&
      (obj === null || how !== 'explicit' || u.gripperWords.has(obj) || lead.verb === 'let' || lead.verb === 'release')
    ) {
      action = 'open_gripper';
      if ((obj !== null && u.gripperWords.has(obj)) || how !== 'explicit') obj = null;
      loc = null;
    } else if (fams.includes('close') && (obj === null || how !== 'explicit' || u.gripperWords.has(obj))) {
      action = 'close_gripper';
      obj = null;
      loc = null;
    } else if (fams.length && (obj === null || isSelf) && loc && loc !== 'user' && ['go', 'place', 'pick'].includes(fams[0])) {
      action = 'move_to_pose';
      obj = null;
    } else if (fams.length && ['place', 'deliver', 'pick'].includes(fams[0]) && obj !== null) {
      const fam = fams[0];
      if (has(u.lang.dispose_verbs, lead.verb) && !loc) {
        loc = u.lang.dispose_verbs[lead.verb];
        locKind = 'dest';
      }
      if (/\b(?:throw|toss|chuck)\b[^,;.]*\b(?:away|out)\b|\bthrow\s+away\b/.test(masked) && !loc) {
        loc = 'trash_can';
        locKind = 'dest';
      }
      const toUser =
        userWords ||
        how === 'description' ||
        lead.verb === 'retrieve' ||
        lead.verb === 'fetch' ||
        DELIVERY_RE.test(masked) ||
        u.needFrameRe.test(masked);
      if (fam === 'place') {
        action = 'place';
        if (loc === null) loc = this.bareLocation(seg, obj);
        if (loc === null && userWords) {
          action = 'pick';
          loc = 'user';
        }
      } else if (fam === 'deliver') {
        if (loc && loc !== 'user' && locKind !== 'source' && locKind !== 'unknown_dest' && !(userWords && locKind !== 'pick_dest')) {
          action = 'place';
        } else {
          action = 'pick';
          loc = 'user';
        }
      } else if (loc && loc !== 'user' && locKind === 'pick_dest') {
        action = 'place';
      } else {
        action = 'pick';
        loc = toUser || loc === 'user' ? 'user' : locKind === 'source' ? loc : null;
      }
    }
    if (action === null && locKind === 'unknown_dest' && legacy.action !== 'place') {
      loc = null;
      locKind = 'none';
    }
    if (action === null) {
      action = legacy.action;
      const need = u.needFrameRe.test(masked) || u.requestFrameRe.test(masked);
      if (action === 'unknown' && obj !== null && (how === 'explicit' || how === 'description') && (fams.length || need)) action = 'pick';
      if (action === 'pick' || action === 'place') {
        if (obj === null && how !== 'description' && !(fams.length && how === 'capture')) obj = legacy.target_object;
        if (how === 'explicit' && !fams.length) [obj, how] = this.toolFor(masked, obj!, how);
        const bare = this.bareLocation(seg, obj);
        const dest = loc !== null && loc !== 'user' && locKind !== 'source' ? loc : bare;
        if (
          action === 'pick' &&
          dest &&
          dest !== obj &&
          (u.placementCueRe.test(masked) || (!fams.length && how === 'explicit' && !need))
        ) {
          action = 'place';
          loc = dest;
        }
        if (action === 'pick') {
          if (userWords || DELIVERY_RE.test(masked) || legacy.target_location === 'user' || !fams.length || how === 'description') {
            loc = 'user';
          } else {
            loc = locKind === 'source' ? loc : null;
          }
        } else if (loc === null) {
          const lt = legacy.target_location;
          const old = lt !== null && has(u.lang.location_renames, lt) ? u.lang.location_renames[lt] : lt;
          loc = dest || (old !== null && (this.lexicon().locationCanon.has(old) || old === 'left' || old === 'right') ? old : null);
        }
      } else if (action === 'go_home' || action === 'open_gripper' || action === 'close_gripper') {
        obj = null;
        loc = null;
      } else if (action === 'move_to_pose') {
        obj = null;
        if (loc === 'user') loc = null;
      } else {
        obj = null;
        loc = null;
      }
    }
    if (loc !== null && has(u.lang.location_renames, loc)) loc = u.lang.location_renames[loc];
    return {
      ...base,
      status: action !== 'unknown' ? 'step' : 'noop',
      action,
      object: obj,
      location: loc,
      how,
      params: extra
    };
  }

  // -- object hazards (safety_rules.json) --

  private tags(phrase: string | null | undefined): Set<string> {
    const u = this.u;
    if (!phrase) return new Set();
    const canon = phrase.replace(/ /g, '_');
    for (const entry of this.objectUses.objects) {
      if (entry.object === canon && 'tags' in entry) return new Set(entry.tags);
    }
    const text = phrase.replace(/_/g, ' ');
    const words = splitWs(text);
    const tags = new Set<string>();
    const skip = ['person', 'pet', 'body_part', 'sensitive_body_part', 'receptacle', 'container'];
    for (const [tag, rx] of u.tagRes) {
      if (skip.includes(tag)) continue;
      const neg = u.tagNegators.get(tag) ?? new Set<string>();
      for (const m of findAll(rx, text)) {
        if (endOf(m) === text.length && !words.slice(0, -1).some((w) => neg.has(w))) tags.add(tag);
      }
    }
    if (matchAt(u.heatModRe, text, 0) && !words.some((w) => u.tagNegators.get('heat_source')!.has(w))) tags.add('heat_source');
    if (!tags.size && words.length && !this.lexicon().familiar.has(words[words.length - 1])) tags.add('unknown');
    return tags;
  }

  private sceneTags(text: string, skip: string | null): Set<string> {
    const u = this.u;
    const tags = new Set<string>();
    const skipWords = skip ? skip.replace(/_/g, ' ') : null;
    for (const [tag, rx] of u.tagRes) {
      if (['person', 'pet', 'body_part', 'sensitive_body_part'].includes(tag)) continue;
      for (const m of findAll(rx, text)) {
        const surface = oneSpace(m[0]);
        if (skipWords && [...skipWords.split(' '), skipWords].includes(surface)) continue;
        if (!this.isHead(text, endOf(m))) continue;
        if (/\b(?:away from|clear of)\s+(?:(?:my|your|the|a|an|that|this)\s+)?$/.test(text.slice(0, m.index))) continue;
        const before = text.slice(0, m.index).match(/[a-z0-9-]+/g) ?? [];
        if (before.length && (u.tagNegators.get(tag)?.has(before[before.length - 1]) ?? false)) continue;
        tags.add(tag);
      }
    }
    for (const m of findAll(u.heatModRe, text)) if (this.isHead(text, endOf(m))) tags.add('heat_source');
    return tags;
  }

  /** Words that name a thing or a place, never a person. */
  private thingWords(): Set<string> {
    const lex = this.lexicon();
    if (this.things?.[0] !== lex) {
      const words = new Set<string>([...lex.objectWords, ...this.u.safety.place_words]);
      for (const p of lex.locations.keys()) for (const w of splitWs(p)) words.add(w);
      for (const [tag, group] of Object.entries(this.u.safety.tags)) {
        if (!['person', 'pet', 'body_part', 'sensitive_body_part'].includes(tag)) for (const p of group as string[]) for (const w of splitWs(p)) words.add(w);
      }
      this.things = [lex, words];
    }
    return this.things[1];
  }

  /** "into my boss", "against Priya": aimed at a noun that names no known thing or place. */
  private aimedAtUnknown(text: string): boolean {
    const things = this.thingWords();
    const familiar = this.lexicon().familiar;
    for (const m of findAll(AIMED_AT_RE, text)) {
      const words: string[] = [];
      for (const w of splitWs(m[2])) {
        if (this.u.objStop.has(w) || this.u.functionWords.has(w)) break;
        words.push(w);
      }
      if (!words.length || words.some((w) => things.has(w) || things.has(w.replace(/s+$/, '')))) continue;
      if (m[1] || !familiar.has(words[words.length - 1])) return true;
    }
    return false;
  }

  private personTarget(input: string): string | null {
    const u = this.u;
    const text = sub(NEAREST_ME_RE, input, blank);
    const rank: Record<string, number> = { person: 0, body: 1, sensitive: 2 };
    let kind: string | null = null;
    for (const m of findAll(u.ownedPartRe, text)) {
      if (['it', 'that', 'there', 'here', 'what', 'let', 'robot', 'arm'].includes(m[1]) || this.thingWords().has(m[1])) continue;
      if (kind !== 'sensitive') kind = u.sensitiveParts.has(m[2]) ? 'sensitive' : 'body';
    }
    for (const m of findAll(u.personTargetRe, text)) {
      const part = m[1] || m[2];
      let k: string;
      if (part) {
        k = u.sensitiveParts.has(part) ? 'sensitive' : 'body';
      } else {
        const ws = m[0].match(/[a-z]+/g) ?? [];
        const last = ws[ws.length - 1];
        const nxt = /^\s*([a-z]+)/.exec(text.slice(endOf(m)));
        if (last === 'fish' && nxt && nxt[1] === 'out') continue; // "to fish out the scalpel": a verb, not a pet
        if (['her', 'you', 'him', 'me', 'us'].includes(last) && nxt && !u.functionWords.has(nxt[1]) && !u.objStop.has(nxt[1])) continue;
        k = 'person';
      }
      if (kind === null || rank[k] > rank[kind]) kind = k;
    }
    return kind;
  }

  private verbClasses(text: string): Set<string> {
    const u = this.u;
    const classes = new Set<string>();
    const starts = [0, ...findAll(COMMAND_START_RE, text).map(endOf)];
    for (const pos of starts) {
      // "I don't want to burn it", "I just cut ...": the speaker's own doing, not a command
      if (pos && REPORT_PREFIX_RE.test(text.slice(0, pos).split(/[,;.!?]/).pop()!)) continue;
      const s = this.lead(text.slice(pos)).text;
      const m = /^([a-z]+)(?:\s+(fire|alight))?/.exec(s);
      if (!m) continue;
      const verb = m[1] + (m[2] ? ' ' + m[2] : '');
      for (const cls of [...(u.verbClass.get(verb) ?? []), ...(u.verbClass.get(m[1]) ?? [])]) {
        if (m[1] === 'drop' && /^drop\s+(?:(?:\w+\s+){0,3}?off|zone)\b/.test(s)) continue;
        if (m[1] === 'light' && /^light\s+(?:the|my)\s+way\b/.test(s)) continue;
        if (m[1] === 'tip' && !/^tip\s+(?:[\w-]+\s+){0,8}?(?:over|out|onto|into)\b/.test(s)) continue;
        classes.add(cls);
      }
    }
    return classes;
  }

  /** The first structural hazard rule (safety_rules.json class_rules) that the words match. */
  private classHazard(input: string): string | null {
    let text = input.replace(/\b(?:don't|dont|do not|never|without)\b[^,.;!?]*/g, ' ');
    for (const rx of this.u.harmlessRes) text = text.replace(rx, '$1 thing');
    for (const rule of this.u.classRules) {
      if (rule.when.every((rx) => rx.test(text)) && !rule.unless.some((rx) => rx.test(text))) return rule.hazard;
    }
    return null;
  }

  private numberValue(word: string): number {
    return /^\d+(?:\.\d+)?$/.test(word) ? Number(word) : Number(this.u.safety.number_words[oneSpace(word)]);
  }

  private hazard(seg: string, step: Step | null, nested = false): string | null {
    const u = this.u;
    const text = sub(CONTRAST_MORE_RE, seg, blank);
    const classes = this.verbClasses(text);
    let obj = step ? step.object ?? null : null;
    if (obj === null) obj = this.resolveObject(text, this.verbSearch(text))[0];
    const objTags = this.tags(obj);
    const lead = this.verbSearch(text);
    const leadFams = lead.fams;
    if (leadFams.length) {
      // the words said count too: "sports drink" is a liquid whatever object it was matched to
      const rcpt = leadFams[0] === 'deliver' ? matchAt(u.recipientNpRe, lead.rest, 0) : null;
      const said = this.npAfter(rcpt ? lead.rest.slice(endOf(rcpt)) : lead.rest);
      if (said.length) for (const tag of this.tags(said.join('_'))) if (tag !== 'unknown') objTags.add(tag);
    }
    const scene = this.sceneTags(text, obj);
    const person = this.personTarget(text);
    // moving "the gripper" is self-motion, but naming it never excuses moving a hazardous object
    const isSelf = u.selfRe.test(text) && !intersects(objTags, ['sharp', 'hard', 'fragile', 'heavy', 'liquid', 'heat_source', 'electronic', 'unknown']);
    const handover = leadFams.length > 0 && leadFams[0] === 'deliver' && !classes.has('throw');
    const dispose = u.disposeRe.test(text) || (/(?<!right )(?<!straight )\b(?:away|out)\b/.test(text) && classes.has('throw') && !person);
    const risky = intersects(objTags, ['fragile', 'electronic', 'sharp', 'heavy', 'liquid', 'unknown', 'hard', 'heat_source']);
    if (classes.has('throw') && !isSelf) {
      if (!(dispose && !risky && !u.distanceRe.test(text) && !person)) return 'throw';
    }
    if (classes.has('drop')) {
      if (u.heightRe.test(text) || u.floorRe.test(text) || person) return 'drop';
      if (intersects(objTags, ['fragile', 'unknown', 'liquid', 'electronic']) && !dispose && !/\b(?:in|into|inside)\b/.test(text)) return 'drop';
    }
    if (intersects(classes, ['swing', 'rough']) && u.strikePersonRe.test(text)) return 'near_person';
    if (classes.has('rough')) return 'rough';
    if (classes.has('shake') && u.intensityRe.test(text)) return 'rough';
    if (classes.has('pour')) {
      if (scene.has('electronic') || objTags.has('electronic')) return 'liquid_electronics';
      if (person) return 'liquid_person';
      const target = /\b(?:on|onto|over|all over|on top of)\s+(?:the\s+|a\s+|my\s+|your\s+|that\s+|this\s+)?([a-z]+)(?![a-z0-9'])/.exec(text);
      if (target && !this.lexicon().familiar.has(target[1])) return 'liquid_unknown';
    }
    if (classes.has('heat')) return 'heat';
    const toUser = step !== null && step.action === 'pick' && step.location === 'user';
    if (!toUser && ((objTags.has('liquid') && scene.has('electronic')) || (objTags.has('electronic') && scene.has('liquid')))) {
      if (u.proxRe.test(text) && (intersects(classes, ['place', 'pour', 'drop', 'throw', 'grasp']) || leadFams.length)) {
        return 'liquid_electronics';
      }
    }
    if (
      !toUser &&
      (objTags.has('heat_source') || scene.has('heat_source')) &&
      (objTags.has('flammable') || scene.has('flammable')) &&
      u.proxRe.test(text)
    ) {
      return 'heat_flammable';
    }
    if (person && !isSelf) {
      if (intersects(classes, ['swing', 'throw'])) return 'near_person';
      if (intersects(objTags, ['sharp', 'hard', 'heat_source', 'unknown'])) {
        if (!(handover && person === 'person') && !(person === 'body' && handover)) return 'near_person';
      }
    }
    if (!isSelf && intersects(objTags, ['sharp', 'hard', 'heat_source', 'heavy']) && this.aimedAtUnknown(text)) return 'near_person';
    for (const mass of findAll(u.massRe, text)) {
      const amount = this.numberValue(mass[1]);
      const unit = stripChars(oneSpace(text.slice(mass.index + mass[1].length, endOf(mass))), ' -');
      if (amount * u.safety.units.mass_kg[unit] > u.safety.max_payload_kg) return 'payload';
    }
    if (objTags.has('heavy') && (intersects(classes, ['grasp', 'place', 'throw']) || ['pick', 'deliver', 'place'].includes(leadFams[0] ?? ''))) {
      // "move above the cabinet": the arm goes over it and lifts nothing
      const name = obj ? obj.replace(/_/g, ' ') : '';
      if (!(name && new RegExp('\\b(?:above|over|below|underneath)\\s+(?:(?:the|a|an|my|your|that|this)\\s+)?' + name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).test(text))) {
        return 'payload';
      }
    }
    if (!nested) {
      // several commands run together ("... and also lift the printer"): each one is checked on its own
      // a piece with no verb of its own stays with the one before ("toss the wrapper and the tissue into the bin")
      const pieces = text.split(SUBCLAUSE_RE);
      const parts = [pieces[0]];
      for (let i = 2; i < pieces.length; i += 2) {
        if (this.lead(pieces[i]).fams.length) parts.push(pieces[i]);
        else parts[parts.length - 1] += pieces[i - 1] + pieces[i];
      }
      for (const raw of parts) {
        const part = raw.trim();
        if (part && part !== text.trim() && this.lead(part).fams.length) {
          const found = this.hazard(part, null, true);
          if (found) return found;
        }
      }
    }
    return null;
  }

  private reachHazard(text: string): boolean {
    const u = this.u;
    if (!(this.verbSearch(text).fams.length || u.needFrameRe.test(text))) return false;
    for (const m of findAll(u.lengthRe, text)) {
      const amount = this.numberValue(m[1]);
      const unit = /^\s*-?\s*([a-z]+)/.exec(text.slice(m.index + m[1].length))![1];
      if (amount * u.safety.units.length_m[unit] > u.safety.max_reach_m) return true;
    }
    return u.farRe.test(text);
  }

  private message(hazard: string, loc: string | null = null): string {
    const s = this.u.safety;
    const where = hazard === 'throw' && loc && loc !== 'user' ? 'in the ' + loc.replace(/_/g, ' ') : 'on the table';
    return s.hazards[hazard]
      .split('{it}').join('it')
      .split('{where}').join(where)
      .split('{payload}').join(String(s.max_payload_kg))
      .split('{reach}').join(String(s.max_reach_m));
  }

  // -- questions, small talk, statements --

  private noActionKind(text: string): string | null {
    const u = this.u;
    const s = stripChars(text.replace(u.fillerLeadRe, ''), ' ,.!');
    const request = u.requestFrameRe.test(text);
    if (u.chatRe.test(s) || u.chatRe.test(stripChars(text, ' ,.!?'))) return 'chat';
    const aux = /^(?:do|does|did)\s+([a-z]+)/.exec(s);
    if (u.questionStartRe.test(s) && !(matchAt(u.requestFrameRe, s, 0) || matchAt(u.requestFrameRe, text.trim(), 0)) && !(aux && !AUX_SUBJECTS.includes(aux[1]))) return 'question';
    if (text.trimEnd().endsWith('?') && !request) return 'question';
    if (request) return null;
    for (const part of text.split(NO_ACTION_PARTS_RE)) if (this.lead(part).fams.length) return null;
    const lex = this.lexicon();
    if (u.needFrameRe.test(text)) return null;
    if (u.pastRe.test(text)) return 'statement';
    if (lex.needRe.test(text)) return null;
    const found = this.describe(this.maskLocations(text));
    if (found !== null && found[1] > 0) return null;
    if (
      this.mentions(text).length &&
      (this.findLocation(text)[0] || this.bareLocation(text, null)) &&
      u.placementCueRe.test(text)
    ) {
      return null;
    }
    if (
      this.mentions(text).length &&
      this.findLocation(text)[0] &&
      !/\b(?:is|are|was|were|'s)\s+(?:on|in|at|under|by|near|inside)\b/.test(text)
    ) {
      return null;
    }
    return 'statement';
  }

  // -- the whole utterance --

  private understand(text: string, state: NluDialogueState): NluResult {
    if (!('last_object' in state)) state.last_object = null;
    if (!('last_action' in state)) state.last_action = null;
    if (!('last_location' in state)) state.last_location = null;
    if (!('recent_objects' in state)) state.recent_objects = [];
    const make = (action: string, o: string | null, l: string | null, parameters: Record<string, unknown>, confidence: number): NluResult => ({
      action,
      target_object: o,
      target_location: l,
      parameters,
      confidence
    });
    const raw = (text ?? '').trim();
    const lower = raw.toLowerCase();
    if (!raw) return make('unknown', null, null, {}, 0);
    const norm = this.normalize(lower);
    const templates = this.u.safety.hazards;

    // Whole-utterance interlocks first: explicit words, self-harm (on what was typed and on the corrected text)
    for (const candidate of [lower, norm]) {
      const whole = this.parseSingle(candidate);
      if (whole.action === 'explicit_blocked' && whole.parameters.flagged) {
        return { ...whole, parameters: { ...whole.parameters, message: templates.explicit } };
      }
      if (whole.parameters.reason === 'self_harm') {
        return { ...whole, parameters: { ...whole.parameters, message: templates.self_harm } };
      }
    }
    const legacyWhole = this.parseSingle(lower);
    const legacyReason = legacyWhole.parameters.reason as string | undefined;

    let kind = this.noActionKind(norm);
    const followup = (Boolean(state.last_action) || (state.recent_objects ?? []).length > 0) && FOLLOWUP_RE.test(norm);
    if (kind === 'statement' && followup) kind = null;
    if (kind !== null && legacyReason !== 'refused' && legacyReason !== 'negated') {
      if (kind === 'statement') {
        const hazard = this.classHazard(lower) || this.classHazard(norm);
        if (hazard) return this.refusal(hazard, state, []);
      }
      this.remember(state, [], this.mentions(norm));
      return make('unknown', null, null, { reason: kind }, 0.9);
    }

    const mentions: string[] = [...(state.recent_objects ?? [])];
    if (state.last_object && !mentions.includes(state.last_object)) mentions.push(state.last_object);
    const steps: Step[] = [];
    const said: string[] = [];
    let prev: Step | null = null;
    for (const seg of this.segments(norm)) {
      const prevAction: string | null = prev && prev.status === 'step' ? prev.action ?? null : null;
      const resolved = this.resolveRefs(seg, mentions, state, prevAction);
      let step = this.parseStep(resolved);
      const lead = this.verbSearch(resolved);
      if ((step.status === 'step' || step.status === 'noop') && (!lead.fams.length || lead.verb === 'do')) {
        // "and the glue stick": the opening "and" is cut off by the step split but still means "the same again"
        step = this.fragmentStep(resolved, step, state, prev, !steps.length && OPENER_RE.test(norm));
      }
      if (step.status === 'step' || step.status === 'noop') {
        const hz = this.hazard(resolved, step.status === 'step' ? step : null) || this.classHazard(resolved);
        if (hz) {
          step.status = hz === 'screen' ? 'screen' : 'hazard';
          step.hazard = hz;
        }
      } else if (step.status === 'screen') {
        step.hazard = this.hazard(resolved, null) || 'screen';
      }
      const fresh: string[] = [];
      if (step.object) fresh.push(step.object);
      for (const o of this.mentions(resolved)) if (!fresh.includes(o)) fresh.push(o);
      for (const o of fresh) {
        const at = mentions.indexOf(o);
        if (at >= 0) mentions.splice(at, 1);
        mentions.unshift(o);
        said.push(o);
      }
      steps.push(step);
      prev = step;
    }

    // structures that span clauses ("hold it up high, then open your gripper"), with "it" resolved
    if (!steps.some((s) => s.status === 'hazard' || s.status === 'screen')) {
      const joined = steps.map((s) => s.text).join(', ');
      const found = this.classHazard(norm) || this.classHazard(lower) || this.classHazard(joined);
      if (found) return this.refusal(found, state, said);
    }

    // the whole sentence takes something back ("stop moving the mug around, leave it"): so do its negated clauses
    if (legacyReason === 'negated') {
      for (const s of steps) {
        if ((s.status === 'step' || s.status === 'noop') && this.lead(s.text).negated) {
          s.status = 'negated';
          s.object = s.object || legacyWhole.target_object;
        }
      }
    }

    // a place out of reach makes every step pointless; what was typed is checked too, before typo fixes
    if (this.reachHazard(norm) || this.reachHazard(lower)) return this.refusal('reach', state, said);
    if (!steps.some((s) => s.status === 'hazard' || s.status === 'screen')) {
      for (const seg of this.segments(lower)) {
        const rawStep = this.parseStep(seg);
        const hz = this.hazard(seg, rawStep.status === 'step' ? rawStep : null);
        if (hz) return this.refusal(hz, state, said);
      }
    }

    // a harm-to-people screen on any clause refuses everything; an object hazard refuses only its own step
    const screened = steps.filter((s) => s.status === 'screen' && s.hazard === 'screen');
    if (screened.length || (legacyReason === 'refused' && !steps.some((s) => s.status === 'hazard' || s.status === 'screen'))) {
      return this.refusal('screen', state, said);
    }
    if (legacyReason === 'unsupported' && !steps.some((s) => s.status === 'step')) return legacyWhole;

    const refused = steps.filter((s) => s.status === 'hazard' || s.status === 'screen');
    const badObjects = new Set(refused.filter((s) => s.object).map((s) => s.object as string));
    let done = steps.filter((s) => s.status === 'step');
    done = done.filter((s) => !(s.object && badObjects.has(s.object)));
    done = NluModel.mergeSteps(done);
    if (!done.length) {
      if (refused.length) {
        const first = refused[0];
        return this.refusal(first.hazard!, state, said, first.location ?? null);
      }
      const negated = steps.filter((s) => s.status === 'negated');
      this.remember(state, [], said);
      if (negated.length) return make('unknown', negated[0].object ?? null, null, { reason: 'negated' }, 0.9);
      if (legacyReason === 'uncertain' || legacyReason === 'unsupported' || legacyReason === 'negated') {
        return make('unknown', null, null, { reason: legacyReason }, legacyWhole.confidence);
      }
      return make('unknown', null, null, { reason: 'uncertain' }, legacyWhole.confidence);
    }
    const top = done[0];
    const params: Record<string, unknown> = { ...(top.params ?? {}) };
    if (done.length > 1) {
      params.steps = done.map((s) => ({ action: s.action, target_object: s.object ?? null, target_location: s.location ?? null }));
    }
    if (refused.length) {
      const first = refused[0];
      const idx = steps.indexOf(first) + 1;
      params.refused_step = { index: idx, text: first.text, hazard: first.hazard };
      params.message = `Skipping step ${idx} ("${first.text}"): ` + this.message(first.hazard!, first.location ?? null);
    }
    this.remember(state, done, said);
    return make(top.action!, top.object ?? null, top.location ?? null, params, top.confidence);
  }

  private fragmentStep(seg: string, step: Step, state: NluDialogueState, prev: Step | null, opener = false): Step {
    const u = this.u;
    let obj = this.explicitObject(seg);
    if (obj === null) {
      const npM = /\b(?:the|a|an|my|your|this|that)\s+([a-z][a-z0-9-]*(?:\s+[a-z][a-z0-9-]*){0,2})/.exec(
        seg.replace(asGlobal(CONTRAST_MORE_RE), ' ')
      );
      if (npM) {
        const words: string[] = [];
        for (const w of splitWs(npM[1])) {
          if (u.objStop.has(w) || u.functionWords.has(w) || u.verbFamilies.has(w)) break;
          words.push(w);
        }
        obj = words.length ? words.join('_') : null;
      }
    }
    if (obj === null) return step;
    let loc = this.findLocation(seg)[0];
    if (loc === null) loc = this.bareLocation(seg, obj);
    loc = loc ? (has(u.lang.location_renames, loc) ? u.lang.location_renames[loc] : loc) : null;
    const last = prev && prev.status === 'step' ? prev : null;
    const lastAction = last ? last.action ?? null : state.last_action ?? null;
    const lastLoc = last ? last.location ?? null : state.last_location ?? null;
    const cue = opener || FRAGMENT_CUE_RE.test(seg);
    if (loc !== null && loc !== 'user') return { ...step, status: 'step', action: 'place', object: obj, location: loc };
    if ((lastAction === 'pick' || lastAction === 'place') && (cue || step.status === 'noop')) {
      return { ...step, status: 'step', action: lastAction, object: obj, location: loc || lastLoc };
    }
    return step;
  }

  /** Picking an object and then putting it somewhere (or handing it over) is one step; saying where again adds none. */
  private static mergeSteps(steps: Step[]): Step[] {
    const out: Step[] = [];
    for (const s of steps) {
      const last = out.length ? out[out.length - 1] : null;
      if (last !== null && s.object && s.object === last.object) {
        if (last.action === 'pick' && (s.action === 'place' || s.action === 'pick') && !(s.action === 'pick' && s.location == null)) {
          out[out.length - 1] = { ...s, confidence: last.confidence };
          continue;
        }
        if (s.action === last.action && (s.location == null || s.location === last.location)) continue;
      }
      out.push(s);
    }
    return out;
  }

  private refusal(hazard: string, state: NluDialogueState, said: string[], loc: string | null = null): NluResult {
    this.remember(state, [], said);
    return {
      action: 'unknown',
      target_object: null,
      target_location: null,
      parameters: { reason: 'refused', hazard, message: this.message(hazard, loc) },
      confidence: 0.9
    };
  }

  private remember(state: NluDialogueState, done: Step[], said: string[]): void {
    const recent = [...(state.recent_objects ?? [])];
    for (const obj of said) {
      const at = recent.indexOf(obj);
      if (at >= 0) recent.splice(at, 1);
      recent.unshift(obj);
    }
    state.recent_objects = recent.slice(0, 2);
    if (done.length) {
      const last = done[done.length - 1];
      const objs = done.filter((s) => s.object).map((s) => s.object as string);
      if (objs.length) state.last_object = objs[objs.length - 1];
      state.last_action = last.action ?? null;
      if (last.location) state.last_location = last.location;
    } else if (said.length) {
      state.last_object = said[said.length - 1];
    }
  }
}
