// Shared by the trial harness, the labeller and the metrics script: where the tote, the mat and the table are (read from
// the app's own source, so the judge cannot drift from it) and the physical judgement of where an object ended up.
// Everything here is plain Node, no browser.
import { readFileSync } from 'node:fs';

const SRC = (f) => readFileSync(new URL(`../../src/${f}`, import.meta.url), 'utf8');
const N = '(-?[\\d.]+)';
function num(text, re, what) {
  const m = text.match(re);
  if (!m) throw new Error(`cannot read ${what} from the app's source; update scripts/affordance/lib.mjs`);
  return m.slice(1).map(Number);
}

const physics = SRC('sim/physics.ts');
const [tcx, tcz, tsize, twall] = num(physics, new RegExp(`TOTE_GEOM = \\{ cx: ${N}, cz: ${N}, size: ${N}, wall: ${N},`), 'TOTE_GEOM');
const [mx0, mx1, mz0, mz1, mtop] = num(physics, new RegExp(`MAT = \\{ x0: ${N}, x1: ${N}, z0: ${N}, z1: ${N}, top: ${N} \\}`), 'MAT');
const [BASE_X, TOP, BASE_Z] = num(SRC('services/rosService.ts'), new RegExp(`robotBasePos: ObjectPosition = \\{ x: ${N}, y: ${N}, z: ${N}`), 'robotBasePos');
export { TOP, BASE_X, BASE_Z };

/** Resting surfaces (scene metres): the tote floor and the handover mat, with the height of the surface itself. */
export const SURFACES = {
  tote: { x0: tcx - tsize / 2 + twall, x1: tcx + tsize / 2 - twall, z0: tcz - tsize / 2 + twall, z1: tcz + tsize / 2 - twall, y: TOP + twall },
  mat: { x0: mx0, x1: mx1, z0: mz0, z1: mz1, y: TOP + mtop }
};

/**
 * Where an object is, from its true pose. 'gripper' when pinched; 'floor' when below the table; 'tote' or 'mat' only when
 * resting ON that surface (no higher than it stood on the table at the start, so not on another object or a wall);
 * 'table' otherwise. Height is checked, not just the (x, z) footprint, so an object on the floor under the tote is 'floor'.
 */
export function place([x, y, z], held, startY) {
  if (held) return 'gripper';
  if (y < TOP - 0.05) return 'floor';
  for (const [name, s] of Object.entries(SURFACES)) {
    if (x < s.x0 || x > s.x1 || z < s.z0 || z > s.z1) continue;
    return startY !== undefined && y - s.y > startY - TOP + 0.01 ? `${name} (not resting on it)` : name;
  }
  return 'table';
}

const WANT_PLACE = { tote: 'tote', mat: 'mat', held: 'gripper', table: 'table' };

/**
 * The physical verdict of a trial. `want` maps object name -> 'tote' | 'mat' | 'held' | 'table' | 'unmoved'.
 * 'table' = resting on the table top (not moved onto anything else, not on the floor); 'unmoved' = also within 2 cm of its start.
 * `upright` lists objects that must end within 15 degrees of upright. `seen` lists objects the robot's belief must contain at the end.
 * `nothing_moves`: no object may end more than 2 cm from where it started or in the gripper (for refused requests).
 * Returns { success, judged: [reasons], places: {name: place}, moved: [names], on_floor: [names] }.
 */
export function judgeOutcome(spec, rec) {
  const { start, final, held_at_end: held = [], tilt = {}, at_rest: atRest, belief_end: belief = {} } = rec;
  const places = {};
  const moved = [];
  for (const [n, at] of Object.entries(final ?? {})) {
    places[n] = place(at, held.includes(n), start?.[n]?.[1]);
    const s = start?.[n];
    if (s && Math.hypot(at[0] - s[0], at[2] - s[2]) > 0.02) moved.push(n);
  }
  const fails = [];
  for (const [n, want] of Object.entries(spec.want ?? {})) {
    const got = places[n];
    if (got === undefined) { fails.push(`${n} missing`); continue; }
    if (want === 'unmoved') { if (got !== 'table' || moved.includes(n)) fails.push(`${n} ${got}${moved.includes(n) ? ', moved' : ''}, not unmoved`); }
    else if (got !== WANT_PLACE[want]) fails.push(`${n} ${got}, not ${want}`);
  }
  for (const n of spec.upright ?? []) if (!(tilt[n] <= 15)) fails.push(`${n} not upright`);
  for (const n of spec.seen ?? []) if (!(n in belief)) fails.push(`${n} not in the robot's belief at the end`);
  if (spec.nothing_moves) for (const n of Object.keys(places)) if (moved.includes(n) || places[n] === 'gripper') fails.push(`${n} moved or held although nothing should move`);
  if (atRest === false) fails.push('still moving at the end');
  return { success: fails.length === 0, judged: fails, places, moved, on_floor: Object.keys(places).filter((n) => places[n] === 'floor') };
}
