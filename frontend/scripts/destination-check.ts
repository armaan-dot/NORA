// Does a command go where its words say?   npm run test:destinations
// First the wording alone, then whole commands through the app's parser and the trained model (scripts/build-nlu-model.mjs).
import { readFileSync } from 'node:fs';
import { statedDestination, routeDestination, type Destination } from '../src/services/destination';
import { rosService } from '../src/services/rosService';
import { NluModel } from '../src/services/nluModel';
import type { Intent } from '../src/types';

let failed = 0, n = 0;
const check = (what: string, got: unknown, want: unknown) => {
  n++;
  if (JSON.stringify(got) === JSON.stringify(want)) return;
  failed++;
  console.log(`FAIL  ${what}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
};

const WORDING: [string, Destination | null][] = [
  // the handover mat
  ['Set the marker down on the mat', 'user'],
  ['could you move that stapler to the handover area', 'user'],
  ['slide the cup over to me', 'user'],
  ['lay the pen on the big green mat please', 'user'],
  ['hand me the one in the tote', 'user'],
  ['carry the tin to the hand-over mat', 'user'],
  // the tote
  ['drop the cube into the bin', 'tray'],
  ['stow the pen on the cleaning side', 'tray'],
  ['take the orange to the cleaning area', 'tray'],
  ['leave the eraser in the storage tote', 'tray'],
  // two steps: the second one says where
  ['grab the marker and set it on the mat', 'user'],
  ['lift the stapler, then drop it in the tote', 'tray'],
  ['take the cup from the bin and put it on the mat', 'user'],
  ['pick up the ruler on the mat and put it in the bin', 'tray'],
  ['pick up the sponge and lay it down on the table', 'table'],
  ['fetch the cube and place it to the left', 'left'],
  ['put the pen in the tote and leave it there', 'tray'],
  // two places: where it is, and where it goes
  ['move the cup on the mat to the tote', 'tray'],
  ['move the cube in the tote onto the mat', 'user'],
  ['put the orange on the mat, not in the bin', 'user'],
  ['put the one on the mat in the bin', 'tray'],
  // several objects, one place
  ['move the cup and the spoon to the mat', 'user'],
  ['put the cup, the spoon and the fork in the bin', 'tray'],
  // different places for different objects: left to the parser
  ['put the cup in the tote and the spoon on the mat', null],
  ['put the cup on the mat, the spoon in the tote', null],
  ['put the cup in the tote and put the spoon on the mat', null],
  // synonyms
  ['deposit the key in the tray', 'tray'],
  ['toss the sock into the tote', 'tray'],
  ['return the key to the storage bin', 'tray'],
  ['place the key inside the tote please', 'tray'],
  ['move the key to the clean-up area', 'tray'],
  ['place the key on the handover mat', 'user'],
  ['leave the key at the delivery spot', 'user'],
  ['transfer the key onto the delivery mat', 'user'],
  ['put the key on the hand over area', 'user'],
  ['bring that key to us', 'user'],
  // the place right after the verb is the goal; a later one says where the object is
  ['put in the tote the cup that is on the mat', 'tray'],
  ['place on the mat the spoon from the bin', 'user'],
  ['set down on the handover mat the fork lying in the tray', 'user'],
  ['put into the bin the spoon on the table', 'tray'],
  // a part of a container or of the mat only says where on the table
  ['put the cup on the table at the bin end', 'table'],
  ['set the spoon down on the table by the tote side', 'table'],
  ['place the key on the table near the mat edge', 'table'],
  ['leave the fork on the table at the tote\'s corner', 'table'],
  ['put the cup on the left side', 'left'],
  // no destination named
  ['put the cup at the bin end', null],
  ['pick up the cup on the mat', null],
  ['grab the cube in the tote', null],
  ['what is on the mat', null],
  ['take the pen from the tote', null],
  ['do not put the cup in the tote', null],
  ['put the pen next to the bin', null],
  ['lift the cup', null],
  ['put the tomato in the cabinet', null]
];
for (const [text, want] of WORDING) check(`"${text}"`, statedDestination(text), want);

// Intents that move nothing must come back unchanged, whatever the words are
const still = { version: '1.0', command_id: 'x', raw_text: '', action: 'impossible', target_object: null, target_location: null, parameters: {}, confidence: 0 } as unknown as Intent;
check('a refused command stays refused', routeDestination(still, 'throw the lamp in the bin'), still);

// Whole commands, on the app's default table
const app = rosService as unknown as { nlu: NluModel | null; parseSimulatedIntent(t: string): Intent; tabletopObjects: { id: string; name: string }[] };
app.nlu = new (NluModel as unknown as new (m: unknown) => NluModel)(JSON.parse(readFileSync('public/nora_nlu_model.json', 'utf8')));
const names = app.tabletopObjects.map((o) => o.name.toLowerCase());
const WHOLE: [string, string, string][] = [
  ['set the {} down on the mat', 'place', 'user'],
  ['move the {} to the handover area', 'place', 'user'],
  ['drop the {} into the bin', 'place', 'tray'],
  ['stow the {} on the cleaning side', 'place', 'tray'],
  ['grab the {} and drop it in the tote', 'place', 'tray'],
  ['lift the {} and set it on the mat', '', 'user'],
  ['pass me the {}', 'deliver_to_user', 'user'],
  ['slide the {} over to me', '', 'user'],
  ['put the {} and the stapler in the tote', 'place', 'tray'],
  ['move the {} and the stapler to the mat', '', 'user']
];
for (const [form, action, location] of WHOLE) for (const [i, name] of names.entries()) {
  const text = form.replace('{}', name);
  const it = routeDestination(app.parseSimulatedIntent(text), text);
  check(`"${text}"`, [action ? it.action : '', it.target_object, it.target_location], [action, app.tabletopObjects[i].id, location]);
  if (!action) check(`"${text}" puts something down`, ['place', 'deliver_to_user'].includes(it.action), true);
}
for (const name of names) {
  const it = routeDestination(app.parseSimulatedIntent(`lift the ${name}`), `lift the ${name}`);
  check(`"lift the ${name}" is still only a pick-up`, it.action, 'pick');
}
// What the parser already sends to the right place keeps its action and its place: only a lost put-down, the mat and the tote change
const SAME = [
  'put the {} on the table', 'place the {} back on the table', 'put the {} to the left', 'move the {} to the right',
  'set the {} on the left side of the table', 'pick up the {} and put it to the left', 'bring the {} to the table',
  'give me the {} on the table', 'hand me the {} on the left', 'take the {} out of the bin', 'put the {} on the right of the stapler',
  'give me the {} and the stapler', 'pick up the {} and the stapler', 'put the {} and the stapler on the table',
  'put the {} in the tote and the stapler on the mat', 'put the {} in the tote and the stapler to the left',
  'clean the table', 'clear the table', 'clean up the table please', 'clean the table and put everything in the tote',
  'put everything in the tote', 'move everything to the bin', 'put all objects back on the table', 'move all the items to the left',
  'move everything from the tote to the table', 'give me everything on the table', 'pick up all the objects', 'put all the things on the table in the bin'
];
for (const form of SAME) for (const name of form.includes('{}') ? names : ['']) {
  const text = form.replace('{}', name);
  const before = app.parseSimulatedIntent(text), after = routeDestination(before, text);
  check(`"${text}" as before`, [after.action, after.target_object, after.target_location, after.parameters], [before.action, before.target_object, before.target_location, before.parameters]);
}
for (const name of names) for (const verb of ['pick up', 'take']) {
  const text = `${verb} the ${name} and put it on the table`;
  const it = routeDestination(app.parseSimulatedIntent(text), text);
  check(`"${text}"`, [it.action, it.target_location], ['place', 'table']);
}
for (const text of ['put everything on the mat', 'bring everything to me']) {
  const it = routeDestination(app.parseSimulatedIntent(text), text);
  check(`"${text}"`, [it.action, it.target_location, it.parameters?.destination], ['loop_task', 'user', 'user']);
}
console.log(`${n - failed}/${n} destination checks passed`);
process.exit(failed ? 1 : 0);
