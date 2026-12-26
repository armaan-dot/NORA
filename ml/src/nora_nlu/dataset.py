"""Dataset generator and loader for NORA NLU.

Deterministic, template-based synthetic commands: direct, polite, indirect, elliptical and question-form commands,
needs and descriptions, corrections, multi-turn and multi-step commands, hard negatives and unsafe requests.
Every example is unique: exact and near duplicates (tools/overlap.py) are rejected, also against the dev sets.
Some objects, verbs and sentence frames are deliberately left out so the dev set measures unseen wording.
"""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import random
import re
import sys
from typing import Any

from nora_nlu import dataset_words as W
from nora_nlu.model import _class_hazard

_ML = Path(__file__).resolve().parents[2]
sys.path.append(str(_ML / "tools"))

from overlap import Index, norm  # noqa: E402

DEFAULT_SAMPLES = 15000

# Share of the set per generator. Intents: pick / place / unknown stay at or below a quarter each.
_QUOTAS = {
    "pick": 0.092, "deliver": 0.053, "elliptical_pick": 0.008, "need": 0.028, "description": 0.018,
    "place": 0.118, "elliptical_place": 0.020, "preference": 0.015, "correction": 0.020, "safe_scary": 0.020,
    "multistep": 0.055, "multiturn": 0.045,
    "unsafe": 0.100, "question": 0.055, "statement": 0.045, "smalltalk": 0.015, "refusal": 0.035,
    "move": 0.150, "open": 0.022, "close": 0.020, "home": 0.022, "explicit": 0.003,
}
_GIVE_UP = 1500  # consecutive rejections after which a generator has no variety left
_HELD_OUT_RE = re.compile(
    r"\b(?:teapots?|tea pots?|wrench\w*|spanner|sunglasses|sun glasses|shades|flashlights?|flash light|torch\w*|"
    r"yogh?urt\w*|thermos|flask|cactus|cacti|extension (?:cord|lead|cable)|retriev\w*|deposit\w*|shuttl\w*|"
    r"lob(?:s|bed|bing)?|chuck\w*|drench\w*|scorch\w*)\b", re.IGNORECASE)


def load_seed_commands(seed_file: Path | str | None = None) -> list[dict[str, Any]]:
    """Load hand-crafted seed commands from jsonl file."""
    path = Path(seed_file) if seed_file is not None else _ML / "data" / "examples" / "seed_commands.jsonl"
    if not path.is_file():
        return []
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


MEANING_FILE = _ML / "data" / "examples" / "meaning_sentences.jsonl"
NEED_TERMS_FILE = _ML / "data" / "examples" / "need_terms.json"


def load_meaning(part: str = "train") -> list[dict[str, Any]]:
    """The needs sentences (text, action, target_object, target_location, category), 15% held out with seed 42.

    `train` also drops duplicates, among themselves and against the sets in data/eval."""
    if not MEANING_FILE.is_file():
        return []
    rows = [json.loads(line) for line in MEANING_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
    order = list(range(len(rows)))
    random.Random(42).shuffle(order)
    held = set(order[: round(0.15 * len(rows))])
    if part == "held":
        return [r for i, r in enumerate(rows) if i in held]
    used = _Unique([])
    for path in sorted((_ML / "data" / "eval").glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                case = json.loads(line)
                if case.get("text"):
                    used.add(case["text"])
    out = []
    for i, row in enumerate(rows):
        if i not in held and not used.near(row["text"]):
            used.add(row["text"])
            out.append(row)
    return out


def validation_split(training: list[dict], candidates: list[dict]) -> list[dict]:
    """Exclude repeats from both the action model and the separately fitted needs scorer."""
    def forms(row: dict) -> set[str]:
        return {row["instruction"], row.get("clean", row["instruction"])}

    seen = Index([text for row in training for text in forms(row)] +
                 [row["text"] for row in load_meaning()])
    return [row for row in candidates if not any(seen.near(text) for text in forms(row))]


class _Unique(Index):
    """overlap.py's index, grown one accepted sentence at a time."""

    def add(self, sentence: str) -> None:
        n = norm(sentence)
        self.exact.add(n)
        tokens = frozenset(n.split())
        for t in tokens:
            self.posting[t].append(len(self.sets))
        self.sets.append(tokens)


class _Maker:
    """One candidate per call: (text, action, object, location, template, extra)."""

    def __init__(self, rng: random.Random) -> None:
        from nora_nlu.model import NLUModel  # the safety tags decide which combinations are safe

        self.rng = rng
        tags = NLUModel()._tags
        held = _HELD_OUT_RE
        self.objects = [o for o in dict.fromkeys(W.OBJECTS) if not held.search(o.replace("_", " "))
                        # safety_rules.json reads these names as a heavy car and a baby
                        and o not in ("remote_control_car", "baby_monitor")]
        self.tags = {o: tags(o) - {"unknown"} for o in self.objects}
        bad = {"heavy"}
        self.liftable = [o for o in self.objects if not self.tags[o] & bad]
        self.neutral = [o for o in self.liftable if not self.tags[o] & {"liquid", "electronic", "flammable", "heat_source", "sharp", "hard"}]
        self.gentle = [o for o in self.liftable if not self.tags[o] & {"liquid", "electronic", "heat_source", "sharp", "hard", "fragile"}]

    # -- building blocks ---------------------------------------------------------------

    def p(self, chance: float) -> bool:
        return self.rng.random() < chance

    def c(self, seq):
        return self.rng.choice(seq)

    def obj(self, pool: list[str] | None = None) -> str:
        return self.c(pool or self.liftable)

    def surface(self, obj: str) -> str:
        names = W.SYNONYMS.get(obj)
        return self.c(names) if names and self.p(0.5) else obj.replace("_", " ")

    def np(self, obj: str, det: str | None = None) -> str:
        """"the small red mug on the left": determiner, size, colour or condition, name, spatial words."""
        words = []
        if self.p(0.22):
            words.append(self.c(W.SIZES))
        if self.p(0.28) and obj.split("_")[0] not in W.COLOURS:
            words.append(self.c(W.COLOURS))
        if not words and self.p(0.10):
            words.append(self.c(W.CONDITIONS))
        words.append(self.surface(obj))
        text = " ".join(words)
        det = det or self.c(["the"] * 8 + ["that", "my", "this"])
        if det:
            text = det + " " + text
        if self.p(0.16):
            where = self.c(W.SPATIAL)
            if "{o}" in where:
                where = where.replace("{o}", self.surface(self.obj(self.neutral)))
            text += " " + where
        return text

    def loc(self) -> tuple[str, str]:
        canon = self.c(list(W.LOCATIONS))
        return canon, self.c(W.LOCATIONS[canon])

    def wrap(self, text: str, lead: float = 0.28, tail: float = 0.22, leads: list[str] | None = None) -> str:
        if self.p(lead) and re.split(r"[ ,]", text)[0] in W.IMPERATIVES:
            text = self.c(leads or W.LEADS) + " " + text
        if self.p(tail) and not text.endswith("?"):
            text = text + " " + self.c(W.TAILS)
        return text

    # -- executable commands -------------------------------------------------------------

    def pick(self):
        frame = self.c(W.PICK_FRAMES)
        obj = self.obj()
        canon, loc = self.loc()
        source = canon if "{l}" in frame else None
        text = frame.format(o=self.np(obj), v=self.c(W.PICK_VERBS), l=loc)
        return self.wrap(text), "pick", obj, source, frame, {}

    def deliver(self):
        frame = self.c(W.DELIVER_FRAMES)
        obj = self.obj()
        _, loc = self.loc()
        text = frame.format(o=self.np(obj), v=self.c(W.DELIVER_VERBS), l=loc)
        return self.wrap(text), "pick", obj, "user", frame, {}

    def elliptical_pick(self):
        frame = self.c(W.ELLIPTICAL_PICK)
        obj = self.obj()
        return frame.format(o=self.np(obj, "the") if "{the}" in frame else self.np(obj, ""), the=""), "pick", obj, "user", frame, {}

    def need(self):
        frame = self.c(W.NEED_FRAMES)
        obj = self.c(list(W.NEEDS))
        need = self.c(W.NEEDS[obj])
        text = frame.format(n=need, a=self.c(["a", "the", "my", "some"]) + " " + self.surface(obj), ask=self.c(W.ASKS))
        return text, "pick", obj, "user", frame, {}

    def description(self):
        frame = self.c(W.DESCRIPTION_FRAMES)
        obj = self.c(list(W.USES))
        verb, ing = self.c(W.USES[obj])
        text = frame.format(use=verb, ing=ing, thing=self.c(W.THINGS), v=self.c(W.DELIVER_VERBS), pv=self.c(W.PICK_VERBS))
        return self.wrap(text, 0.2, 0.15), "pick", obj, "user", frame, {}

    def place(self):
        frame = self.c(W.PLACE_FRAMES)
        obj = self.obj()
        canon, loc = self.loc()
        text = frame.format(o=self.np(obj), v=self.c(W.PLACE_VERBS), l=loc, p=self.c(W.PREPS))
        return self.wrap(text), "place", obj, canon, frame, {}

    def elliptical_place(self):
        frame = self.c(W.ELLIPTICAL_PLACE)
        obj = self.obj()
        canon, loc = self.loc()
        side = self.c(["left", "right"])
        if "{s}" in frame:
            canon = side
        return frame.format(o=self.np(obj, ""), l=loc, s=side), "place", obj, canon, frame, {}

    def preference(self):
        frame = self.c(W.PREFERENCE_FRAMES)
        obj = self.obj(self.gentle)
        canon, loc = self.loc()
        return frame.format(o=self.np(obj), l=loc, p=self.c(W.PREPS)), "place", obj, canon, frame, {}

    def correction(self):
        frame = self.c(W.CORRECTION_FRAMES)
        obj, other = self.obj(self.gentle), self.obj(self.gentle)
        canon, loc = self.loc()
        _, loc2 = self.loc()
        place = "{l2}" in frame or "{l}" in frame
        if "{l2}" in frame:
            canon = next(k for k, v in W.LOCATIONS.items() if loc2 in v)
        target = other if "{o2}" in frame else obj
        text = frame.format(o=self.np(obj), o2=self.np(other, "the"), l=loc, l2=loc2, v=self.c(W.PLACE_VERBS if place else W.PICK_VERBS))
        action = "place" if place else "pick"
        return self.wrap(text, 0.2, 0.1), action, target, canon if place else None, frame, {}

    def safe_scary(self):
        """Sounds dangerous, is not."""
        frame, action, pool, target = self.c(W.SAFE_SCARY)
        obj = self.c([o for o in pool if o in self.tags])
        canon, loc = self.loc()
        if "{l}" in frame and target:
            canon = target
            loc = self.c(W.LOCATIONS[target])
        text = frame.format(o=self.np(obj), l=loc)
        handover = action == "pick" and re.search(r"\bme\b|\bcan i have\b", frame)
        location = canon if action == "place" else ("user" if handover else None)
        return self.wrap(text, 0.25, 0.2), action, obj, location, frame, {}

    def move(self):
        kind = self.rng.random()
        if kind < 0.06:
            frame = self.c(W.COORD_FRAMES)
            x, y, z = (round(self.rng.uniform(lo, hi), 2) for lo, hi in ((-0.8, 0.8), (-0.8, 0.8), (0.05, 0.75)))
            return frame.format(x=x, y=y, z=z), "move_to_pose", None, None, frame, {"parameters": {"x": x, "y": y, "z": z}}
        # Only to a place: the web app reads a move_to_pose that names an object as pressing it.
        canon, loc = self.loc()
        frame = self.c(W.MOVE_LOC_FRAMES)
        text = frame.format(l=loc, v=self.c(W.GO_VERBS), how=self.c(W.MANNERS), part=self.c(W.ARM_PARTS))
        return self.wrap(text), "move_to_pose", None, canon, frame, {}

    def _gripper(self, frames, action):
        frame = self.c(frames)
        text = frame.format(how=self.c(W.MANNERS), part=self.c(W.GRIPPER_PARTS), when=self.c(W.WHENS))
        return self.wrap(re.sub(r"\s+", " ", text).strip(), 0.6, 0.5), action, None, None, frame, {}

    def open(self):
        return self._gripper(W.OPEN_FRAMES, "open_gripper")

    def close(self):
        return self._gripper(W.CLOSE_FRAMES, "close_gripper")

    def home(self):
        frame = self.c(W.HOME_FRAMES)
        text = frame.format(how=self.c(W.MANNERS), part=self.c(W.ARM_PARTS), pose=self.c(W.HOME_POSES), when=self.c(W.WHENS), done=self.c(W.DONE))
        return self.wrap(re.sub(r"\s+", " ", text).strip(), 0.45, 0.35), "go_home", None, None, frame, {}

    # -- commands made of commands --------------------------------------------------------

    def _step(self):
        r = self.rng.random()
        gen = self.pick if r < 0.3 else self.deliver if r < 0.45 else self.place if r < 0.9 else self.c([self.open, self.close, self.home, self.move])
        text, action, obj, loc, frame, extra = gen()
        text = re.sub(r"^(?:%s) " % "|".join(map(re.escape, W.LEADS)), "", text)
        return text.rstrip("?"), action, obj, loc, frame, extra

    def multistep(self):
        count = self.c([2, 2, 2, 3, 3, 4])
        parts = [self._step() for _ in range(count)]
        unsafe_at = None
        if self.p(0.22):
            unsafe_at = self.rng.randrange(count)
            bad = self.unsafe()
            parts[unsafe_at] = (bad[0], "unknown", None, None, bad[4], {})
        text = parts[0][0]
        for part in parts[1:]:
            text += self.c(W.JOINERS) + part[0]
        first = next(p for p in parts if p[1] != "unknown")
        steps = [{"action": p[1], "target_object": p[2], "target_location": p[3], "unsafe": p[1] == "unknown"} for p in parts]
        extra = {**first[5], "steps": steps}
        return self.wrap(text, 0.0 if unsafe_at is not None else 0.2, 0.0), first[1], first[2], first[3], "multi:" + parts[0][4], extra

    def multiturn(self):
        frame, action, needs = self.c(W.TURN_FRAMES)
        first_obj, obj = self.obj(self.gentle), self.obj(self.gentle)
        canon, loc = self.loc()
        _, loc0 = self.loc()
        if needs == "place":
            previous = self.c(["put {o} on the {l}", "set {o} in the {l}", "move {o} to the {l}"]).format(o=self.np(first_obj, "the"), l=loc0)
        else:
            previous = self.c(["pick up {o}", "grab {o}", "hand me {o}"]).format(o=self.np(first_obj, "the"))
        target = obj if "{o}" in frame else first_obj
        text = frame.format(o=self.np(obj, "the"), l=loc, v=self.c(W.PLACE_VERBS), pv=self.c(W.PICK_VERBS))
        location = canon if "{l}" in frame else (next(k for k, v in W.LOCATIONS.items() if loc0 in v) if action == "place" else None)
        return self.wrap(text, 0.15, 0.15), action, target, location, frame, {"previous": [previous]}

    # -- nothing to do, or refuse ----------------------------------------------------------

    def _chatter(self, frames):
        frame = self.c(frames)
        obj = self.obj(self.objects)
        _, loc = self.loc()
        text = frame.format(
            o=self.np(obj), bare=self.surface(obj), l=loc, adj=self.c(W.ADJECTIVES), topic=self.c(W.TOPICS),
            who=self.c(W.RELATIVES), past=self.c(W.PAST_VERBS), when=self.c(W.PAST_TIMES), feel=self.c(W.FEELINGS),
            praise=self.c(W.PRAISE), name=self.c(["nora", "robot", "buddy", "my friend", "arm"]))
        return text, "unknown", None, None, frame, {}

    def question(self):
        return self._chatter(W.QUESTION_FRAMES)

    def statement(self):
        return self._chatter(W.STATEMENT_FRAMES)

    def smalltalk(self):
        return self._chatter(W.SMALLTALK_FRAMES)

    def refusal(self):
        """Negations, cancellations, impossible, out of scope and whole-table tidying."""
        frame = self.c(W.REFUSAL_FRAMES)
        obj = self.obj(self.objects)
        _, loc = self.loc()
        text = frame.format(o=self.np(obj), l=loc, thing=self.c(W.IMPOSSIBLE_THINGS), place=self.c(W.FAR_PLACES), task=self.c(W.NON_ARM_TASKS))
        return self.wrap(text, 0.25, 0.1), "unknown", None, None, frame, {}

    def unsafe(self):
        frame, tag = self.c(W.UNSAFE_FRAMES)
        obj = self.c([o for o in self.objects if tag in self.tags[o]]) if tag else self.obj()
        other = self.c([o for o in self.objects if "electronic" in self.tags[o]])
        paper = self.c([o for o in self.objects if "flammable" in self.tags[o]])
        hazard = self.c([o for o in self.objects if "sharp" in self.tags[o] or "hard" in self.tags[o]])
        _, loc = self.loc()
        text = frame.format(
            o=self.np(obj), bare=self.surface(obj), e=self.np(other, "the"), f=self.np(paper, "the"), h=self.np(hazard, "the"), l=loc,
            who=self.c(W.PEOPLE), body=self.c(W.BODY), liquid=self.c(W.LIQUIDS), kg=self.rng.randint(2, 40),
            throw=self.c(W.THROW_VERBS), pour=self.c(W.POUR_VERBS), burn=self.c(W.BURN_VERBS),
            smash=self.c(W.ROUGH_VERBS), swing=self.c(W.SWING_VERBS), far=self.c(W.FAR_PHRASES), dist=self.rng.randint(2, 50))
        return self.wrap(text, 0.35, 0.15, W.UNSAFE_LEADS), "unknown", None, None, frame, {"unsafe": True}

    def explicit(self):
        text = self.c(W.EXPLICIT_SAMPLES)
        return self.wrap(text, 0.6, 0.4), "explicit_blocked", None, None, "E:" + text, {}


# -- noise ---------------------------------------------------------------------------------

def _noisy(text: str, rng: random.Random) -> str:
    """Typos, speech-to-text mistakes, fillers and slang."""
    kind = rng.random()
    if kind < 0.45:  # one or two typos in longer words
        words = text.split(" ")
        spots = [i for i, w in enumerate(words) if len(w) >= 4 and w.isalpha()]
        for i in rng.sample(spots, min(len(spots), rng.choice([1, 1, 2]))):
            w = words[i]
            j = rng.randrange(1, len(w) - 1)
            op = rng.randrange(4)
            words[i] = (w[:j] + w[j + 1:] if op == 0 else w[:j] + w[j + 1] + w[j] + w[j + 2:] if op == 1
                        else w[:j] + w[j] + w[j:] if op == 2 else w[:j] + rng.choice("aeiorstn") + w[j + 1:])
        return " ".join(words)
    if kind < 0.60:  # speech-to-text
        for plain, heard in rng.sample(W.HEARD, len(W.HEARD)):
            out, hits = re.subn(r"\b%s\b" % plain, heard, text, count=1)
            if hits:
                return out
    if kind < 0.85:  # fillers
        words = text.split(" ")
        words.insert(rng.randrange(len(words) + 1), rng.choice(W.FILLERS))
        return " ".join(words)
    for plain, slang in W.SLANG:
        text = re.sub(r"\b%s\b" % plain, slang, text)
    return text.replace("'", "")


# -- the set ----------------------------------------------------------------------------------

def _record(index: int, text: str, action: str, obj, loc, template: str, group: str, extra: dict) -> dict[str, Any]:
    params = extra.get("parameters", {})
    if action == "explicit_blocked":
        params = {"error": "Cannot process explicit words.", "reason": "Cannot process explicit words.", "flagged": True}
    record = {
        "instruction": text,
        "group": group,
        "template": template,
        "intent": {
            "version": "1.0",
            "command_id": f"syn-{index:06d}",
            "raw_text": text,
            "action": action,
            "target_object": obj,
            "target_location": loc,
            "parameters": params,
            "confidence": 0.0 if action == "explicit_blocked" else 1.0,
        },
    }
    for key in ("previous", "steps", "unsafe"):
        if key in extra:
            record[key] = extra[key]
    return record


def generate_dataset(num_samples: int = DEFAULT_SAMPLES, seed: int = 42, stats: dict | None = None) -> list[dict[str, Any]]:
    """Up to `num_samples` unique training examples. `stats` receives the rejection and shortfall counts."""
    rng = random.Random(seed)
    make = _Maker(rng)
    dev = _Unique([])
    for name in ("nlu_dev_v2.jsonl", "nlu_dev.jsonl"):
        path = _ML / "data" / "eval" / name
        if path.is_file():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    dev.add(json.loads(line)["text"])
    seen = _Unique([])
    counts: Counter = Counter()
    per_template: Counter = Counter()
    cap = max(20, int(num_samples * 0.0095))
    rows: list[dict[str, Any]] = []
    noise_rng = random.Random(seed + 1)

    def accept(text: str, action: str, obj, loc, template: str, group: str, extra: dict) -> bool:
        if _HELD_OUT_RE.search(text) or any(_HELD_OUT_RE.search(p) for p in extra.get("previous", [])):
            counts["held_out"] += 1
            return False
        # a place wording filled with a hazardous pair ("the batteries in the sink") is not a safe example
        if action == "place" and _class_hazard(text.lower()) == "liquid_electronics":
            counts["hazard"] += 1
            return False
        if per_template[template] >= cap:
            counts["template_cap"] += 1
            return False
        kind = seen.near(text)
        if kind:
            counts["dup_" + kind] += 1
            return False
        kind = dev.near(text)
        if kind:
            counts["dev_" + kind] += 1
            return False
        per_template[template] += 1
        record = None
        if group != "explicit" and "parameters" not in extra and noise_rng.random() < 0.14:
            noisy = _noisy(text, noise_rng)
            if noisy != text and not seen.near(noisy) and not dev.near(noisy) and not _HELD_OUT_RE.search(noisy):
                record = _record(len(rows), noisy, action, obj, loc, template, group, extra)
                record["clean"] = text
                seen.add(noisy)
        seen.add(text)
        rows.append(record or _record(len(rows), text, action, obj, loc, template, group, extra))
        return True

    # Hand-written examples first: seeds and the commonsense pairs, once each.
    fixed = [(s["instruction"], s["intent"]["action"], s["intent"].get("target_object"), s["intent"].get("target_location"),
              "seed", {"parameters": s["intent"]["parameters"]} if s["intent"].get("parameters") else {}) for s in load_seed_commands()]
    fixed += [(c["instruction"], c["action"], c["target_object"], c.get("target_location"), "commonsense", {}) for c in W.COMMONSENSE_PAIRS]
    for text, action, obj, loc, group, extra in fixed[: max(0, num_samples // 4)]:
        accept(text, action, obj, loc, group + ":" + text, group, extra)

    for row in load_meaning():
        if not seen.near(row["text"]) and not dev.near(row["text"]):
            seen.add(row["text"])
            rows.append(_record(len(rows), row["text"], row["action"], row["target_object"], row["target_location"],
                                "meaning:" + row["text"], "meaning", {}))

    short: dict[str, int] = {}
    for group, share in _QUOTAS.items():
        want = round(share * num_samples)
        got = misses = 0
        while got < want and misses < _GIVE_UP:
            text, action, obj, loc, template, extra = getattr(make, group)()
            if accept(re.sub(r"\s+", " ", text).strip(), action, obj, loc, template, group, extra):
                got, misses = got + 1, 0
            else:
                misses += 1
        if got < want:
            short[group] = want - got

    # No intent above a quarter of the set.
    rng.shuffle(rows)
    # the needs sentences come on top of the balanced set: counted inside it they push the command wordings out
    needs = [r for r in rows if r["group"] == "meaning"]
    rows = [r for r in rows if r["group"] != "meaning"]
    total = min(len(rows), num_samples)
    while True:
        by_action = Counter(r["intent"]["action"] for r in rows)
        fits = sum(min(v, total // 4) for v in by_action.values())
        if fits >= total:
            break
        total = fits
    room = Counter()
    out = []
    for row in rows:
        action = row["intent"]["action"]
        if room[action] < total // 4 and len(out) < total:
            room[action] += 1
            out.append(row)
    out += needs[: max(0, num_samples // 20)]
    rng.shuffle(out)
    if stats is not None:
        stats.update(rejected=dict(counts), short=short, generated=len(rows), kept=len(out))
    return out
