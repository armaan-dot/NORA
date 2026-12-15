/**
 * Browser port of ml/src/nora_nlu/model.py (NLUModel.predict).
 *
 * Same trained model, same decision order as the ROS NLU node:
 *   0. explicit-language interlock
 *   1. coordinate commands            -> move_to_pose
 *   2. multi-word commonsense phrases, cutting / stapling tool intents
 *   3. single-word commonsense (only when no known object was named)
 *   4. TF-IDF unigram+bigram Naive Bayes action classifier + slot extraction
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
  explicit_patterns: string[];
  refusal_patterns: string[];
  screen_patterns: string[];
  unsupported_patterns: string[];
  place_step_patterns: string[];
  self_harm_patterns: string[];
  self_harm_intent_patterns: string[];
  injury_report_patterns: string[];
  object_uses: { class_words: string[]; objects: { object: string; aliases?: string[]; uses: string[] }[]; stated_words?: string[] };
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

export class NluModel {
  readonly vocabSize: number;
  readonly objectCount: number;

  private readonly priors: Record<string, number>;
  private readonly weights: Record<string, Record<string, number>>;
  private readonly explicitRe: RegExp;
  private readonly refusalRe: RegExp;
  private readonly screenRe: RegExp;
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

  constructor(data: NluModelFile) {
    this.vocabSize = data.vocab_size;
    this.objectCount = data.known_objects.length;
    this.priors = data.action_priors;
    this.weights = data.action_feature_weights;
    this.explicitRe = new RegExp(`\\b(?:${data.explicit_patterns.join('|')})\\b`, 'i');

    this.refusalRe = new RegExp(data.refusal_patterns.join('|'));
    this.screenRe = new RegExp(data.screen_patterns.join('|'));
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

  predict(text: string): NluResult {
    return this.applyNeed(this.predictText(text), text);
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
        const inner = this.predict(kept.join(', '));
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
      Math.round(bestP * 100) / 100
    );
  }
}
