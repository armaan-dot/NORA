import type { Intent } from '../types';

/**
 * Where a command says the object should end up, read from its wording. No object names appear here: this only knows
 * the workspace's places and the words that send something to a place.
 */
export type Destination = 'user' | 'tray' | 'table' | 'left' | 'right';

// Verbs whose "in / on / at" phrase is where the object goes ("put it on the mat").
const PUT = 'put|place|set|lay|drop|move|deposit|stow|store|leave|stick|return|transfer|relocate|shift|slide|push|dump|toss|throw';
// Verbs whose "in / on / at" phrase says where the object is now ("pick up the one on the mat"); only "to / into / onto" sends it.
const TAKE = 'take|bring|carry|get|pick|grab|lift|give|hand|pass|fetch|deliver|send';

const PLACES: [Destination, string][] = [
  ['user', '(?:(?:hand[- ]?over|delivery)(?:\\s+(?:mat|area|spot|zone|station|side))?|mat)'],
  ['tray', '(?:tote|tray|bin|clean(?:ing|[- ]?up)\\s+(?:side|area|zone|station|spot))'],
  ['table', '(?:table|tabletop|desk)'],
  ['left', 'left'],
  ['right', 'right']
];

const IN = 'in|on|at|inside|within';
const TO = 'to|into|onto|toward|towards';
// Up to two describing words may stand before the place ("the green mat"), but not another preposition.
const phrase = (place: string) => `\\b(${IN}|${TO})\\s+(?:(?:the|my|your|that|this|a)\\s+)?(?:(?!(?:${IN}|${TO}|of|from|off|near|by|next|and|then)\\b)[\\w-]+\\s+){0,2}?${place}\\b`;
// A container or mat named only to say which part of something is meant ("at the bin end", "by the mat's edge") is not
// the place itself. Directions keep their nouns ("the left side"), and every part of the table is still the table.
const PART = `(?!'s\\b|\\s+(?:end|ends|edge|edges|side|sides|corner|corners|half|part|rim|lid|handle|wall|walls)\\b)`;
const PHRASES = PLACES.map(([to, words]) => ({ to, re: new RegExp(phrase(words) + (to === 'user' || to === 'tray' ? PART : ''), 'g') }));
// A place right after the verb is where it goes, whatever comes later ("put in the bin the cup on the mat")
const FRONTED = new RegExp(`\\b(?:${PUT}|${TAKE})\\s+(?:(?:back|down|away|over|it|them)\\s+)?$`);

const TO_PERSON = /\bto\s+(?:me|us|my\s+hands?)\b/g;
const PERSON_FIRST = /\b(?:give|hand|pass|bring|get|fetch|toss|throw|slide)\s+(?:me|us)\b/;
// Words just before a phrase that make it a rejected place ("not in the tote"), a description ("the one on the mat") or a neighbour ("next to the tote")
const NOT_A_GOAL = /(?:\bnot|\binstead of|\brather than|\bfrom|\bone|\bones|\bthat is|\bthat's|\bwhich is|\bthat are|\bcurrently|\blying|\bsitting|\bstanding|\bnext|\bclose)\s+$/;
const NEXT_STEP = new RegExp(`(?:[,;.]|\\band\\b|\\bthen\\b)+\\s*(?=(?:(?:and|then|now|please|just|do not|don't|never)\\s+)*(?:${PUT}|${TAKE})\\b)`);
const NEGATED = new RegExp(`\\b(?:do not|don't|dont|never)\\s+(?:\\w+\\s+)?(?:${PUT}|${TAKE})\\b`);
const PUTS = new RegExp(`\\b(?:${PUT})\\b`);
const TAKES = new RegExp(`\\b(?:${TAKE})\\b`);

/**
 * The places one step sends something to. Of several in a row the goal is the one right after the verb, or else the last
 * ("from the bin to the mat"); "and" starts another goal.
 */
function stepDestinations(step: string): Destination[] {
  if (NEGATED.test(step)) return [];
  const puts = PUTS.test(step);
  if (!puts && !TAKES.test(step)) return [];
  const found: { at: number; to: Destination; fronted?: boolean }[] = [];
  const consider = (at: number, to: Destination) => {
    if (!NOT_A_GOAL.test(step.slice(0, at))) found.push({ at, to, fronted: FRONTED.test(step.slice(0, at)) });
  };
  for (const { to, re } of PHRASES) {
    for (const m of step.matchAll(re)) if (puts || new RegExp(`^(?:${TO})$`).test(m[1])) consider(m.index, to);
  }
  for (const m of step.matchAll(TO_PERSON)) consider(m.index, 'user');
  found.sort((a, b) => a.at - b.at);
  const goals: Destination[] = [];
  let group: typeof found = [];
  found.forEach((f, i) => {
    group.push(f);
    if (i < found.length - 1 && !/\band\b|,/.test(step.slice(f.at, found[i + 1].at))) return;
    goals.push((group.find((g) => g.fronted) ?? f).to);
    group = [];
  });
  if (!goals.length && PERSON_FIRST.test(step)) return ['user'];
  return goals;
}

/**
 * The place the command names as its destination ("pick it up and put it in ..."), or null. Null as well when it names
 * different ones: an intent holds one object and one place, and the wording alone does not say which belong together.
 */
export function statedDestination(text: string): Destination | null {
  const steps = text.toLowerCase().replace(/[‘’]/g, "'").split(NEXT_STEP);
  const named = new Set(steps.flatMap(stepDestinations));
  return named.size === 1 ? [...named][0] : null;
}

/**
 * Make a parsed command go where its words say. The mat and the tote always win over the parser's guess. Another
 * stated place only counts when the parser kept the pick-up and lost the put-down. Anything that moves nothing is left alone.
 */
export function routeDestination(intent: Intent, text: string): Intent {
  const to = statedDestination(text);
  if (!to) return intent;
  if (intent.action === 'loop_task') {
    if ((to !== 'user' && to !== 'tray') || intent.parameters?.source !== 'table') return intent;
    return { ...intent, target_location: to, parameters: { ...intent.parameters, destination: to } };
  }
  if (!intent.target_object || !['pick', 'place', 'deliver_to_user'].includes(intent.action)) return intent;
  if (to === 'user') {
    return intent.target_location === 'user' ? intent : { ...intent, action: intent.action === 'pick' ? 'deliver_to_user' : intent.action, target_location: 'user' };
  }
  if (to !== 'tray' && intent.action !== 'pick') return intent;
  return { ...intent, action: 'place', target_location: to };
}
