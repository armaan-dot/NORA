"""Google Research SayCan implementation for NORA.

Grounds language model task knowledge in physical robotic affordances for
long-horizon sequential planning, based on the official open-source SayCan
repository (Ahn et al., Google Research, 2022).

References:
- Paper: "Do As I Can, Not As I Say: Grounding Language in Robotic Affordances"
- Website: https://say-can.github.io/
- Official Repo: https://github.com/google-research/google-research/tree/master/saycan
"""

from __future__ import annotations

from collections.abc import Iterable
import copy
from dataclasses import dataclass, field
import re
from typing import Any

from nora_core.affordance.environment import WorldState
from nora_core.affordance.fusion import WeightedProductFusion
from nora_core.affordance.parser import load_parser


# ── Official SayCan Few-Shot Prompt Exemplars ────────────────────────────────
# From Google Research SayCan repository
SAYCAN_EXEMPLARS: list[dict[str, Any]] = [
    {
        "query": "I spilled my drink, can you help?",
        "plan": [
            "find a sponge",
            "pick up the sponge",
            "place the sponge on the table",
            "done",
        ],
    },
    {
        "query": "I am thirsty",
        "plan": [
            "find a water bottle",
            "pick up the water bottle",
            "place the water bottle on the user",
            "done",
        ],
    },
    {
        "query": "bring me a snack",
        "plan": [
            "find a snack",
            "pick up the snack",
            "place the snack on the user",
            "done",
        ],
    },
    {
        "query": "throw the garbage away",
        "plan": [
            "find a trash",
            "pick up the trash",
            "place the trash in the trash_bin",
            "done",
        ],
    },
    {
        "query": "put the red cube on the shelf",
        "plan": [
            "find a red cube",
            "pick up the red cube",
            "place the red cube on the shelf",
            "done",
        ],
    },
]

# Spoken names of locations that differ from their world-state name
_LOCATION_ALIASES = {
    "recycling bin": "recycle_bin",
    "trash can": "trash_bin",
    "trash": "trash_bin",
    "garbage": "trash_bin",
}
_FROM_RE = re.compile(r"\b(?:from|off)\s+(?:(?:the|my|a|an)\s+)?\w+(?:\s+(?:bin|box|holder))?")
_TO_USER_RE = re.compile(r"\b(?:bring|hand|give|get|pass|fetch)\s+me\b|\b(?:to|for)\s+me\b")
_PREPOSITION_RE = re.compile(r"\b(?:onto|on|into|inside|in|(?<!next )to)\s+(the\s+|my\s+|a\s+|an\s+)?")
_PLACE_VERB_RE = re.compile(r"\b(?:put|place|drop|set|move|store|throw|leave)\b")
_NEW_LOCATION_RE = re.compile(r"\w+(?:\s+(?:bin|box|holder|rack|basket|drawer))?")

# Probability of an action the query gives no reason for; on its own it scores below the planner's threshold
_NOT_REQUESTED = 0.05


def requested_location(query: str, known: Iterable[str]) -> str:
    """Return the location the query asks to place an object at.

    A stated destination wins, even one the world does not list yet. Otherwise the
    destination follows the exemplars: needs go to the user, waste to the trash bin,
    and everything else to the table.
    """
    text = _FROM_RE.sub(" ", query.lower())
    if _TO_USER_RE.search(text):
        return "user"

    names = {name.replace("_", " "): name for name in known} | _LOCATION_ALIASES
    found = unlisted = None
    for prep in _PREPOSITION_RE.finditer(text):
        rest = text[prep.end():]
        matches = [n for n in names if re.match(rf"{re.escape(n)}\b", rest)]
        if matches:
            found = names[max(matches, key=len)]
        elif prep.group(1) and _PLACE_VERB_RE.search(text[:prep.start()]):
            new = _NEW_LOCATION_RE.match(rest)
            unlisted = "_".join(new.group().split()) if new else unlisted
    if found or unlisted:
        return found or unlisted

    if re.search(r"\b(?:bring|fetch|thirsty|hungry)\b", text):
        return "user"
    if re.search(r"\b(?:trash|garbage|rubbish)\b|\bthrow\b.*\baway\b", text):
        return "trash_bin"
    return "table"


@dataclass
class SayCanOption:
    """A parameterized robotic skill (option) in the SayCan framework.

    Attributes
    ----------
    action_type:
        Primitive skill type (``"pick"``, ``"place"``, ``"open_gripper"``,
        ``"close_gripper"``, ``"go_home"``, ``"done"``).
    target_object:
        Target entity string if applicable.
    target_location:
        Destination location string if applicable.
    description:
        Natural language option string (e.g. ``"pick up the water glass"``).
    """

    action_type: str
    target_object: str | None = None
    target_location: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        if not self.description:
            if self.action_type == "pick":
                self.description = f"pick up the {self.target_object or 'object'}"
            elif self.action_type == "place":
                self.description = f"place the {self.target_object or 'object'} on the {self.target_location or 'table'}"
            elif self.action_type == "open_gripper":
                self.description = "open the gripper"
            elif self.action_type == "close_gripper":
                self.description = "close the gripper"
            elif self.action_type == "go_home":
                self.description = "return to home pose"
            elif self.action_type == "done":
                self.description = "done"


@dataclass
class SayCanStepResult:
    """Scoring evaluation for a candidate option at planning step t.

    Attributes
    ----------
    option:
        The candidate SayCanOption.
    language_prob:
        Task-grounding probability $P(a | \\text{query}) \\in [0, 1]$.
    affordance_val:
        World-grounding value function $V(a | s) \\in [0, 1]$.
    combined_score:
        Fused score $P^{w_u} \\times V^{w_f} \\in [0, 1]$.
    feasible:
        True if physical affordance is non-zero.
    """

    option: SayCanOption
    language_prob: float
    affordance_val: float
    combined_score: float
    feasible: bool = True


@dataclass
class SayCanPlan:
    """Multi-step sequential plan produced by the SayCan planning loop.

    Attributes
    ----------
    query:
        The operator instruction.
    steps:
        Sequence of executed SayCanStepResults.
    total_steps:
        Count of planned actions.
    completed:
        True if plan ended with "done" action.
    final_world_state:
        Final world state after simulated execution.
    """

    query: str
    steps: list[SayCanStepResult] = field(default_factory=list)
    total_steps: int = 0
    completed: bool = False
    final_world_state: WorldState | None = None

    def summary(self) -> str:
        """Formatted string summary of the multi-step plan."""
        lines = [f"SayCan Plan for: \"{self.query}\""]
        for idx, step in enumerate(self.steps, 1):
            opt = step.option.description
            lines.append(
                f"  {idx}. {opt:<35} | Language P: {step.language_prob:.3f} | "
                f"Affordance V: {step.affordance_val:.3f} | Score: {step.combined_score:.3f}"
            )
        lines.append(f"Plan Status: {'Completed' if self.completed else 'Truncated'}")
        return "\n".join(lines)


class SayCanScorer:
    """Computes SayCan Language Model probabilities and Affordance Value functions.

    Parameters
    ----------
    usefulness_weight:
        Weight for language model task probability (default 0.6).
    feasibility_weight:
        Weight for physical affordance value (default 0.4).
    """

    def __init__(
        self,
        usefulness_weight: float = 0.6,
        feasibility_weight: float = 0.4,
    ) -> None:
        self.fusion = WeightedProductFusion({
            "usefulness": usefulness_weight,
            "feasibility": feasibility_weight,
        })

    def score_language_probability(
        self,
        query: str,
        option: SayCanOption,
        history: list[str] | None = None,
    ) -> float:
        """Estimate $P(a | \\text{query})$ via semantic goal alignment.

        Computes task relevance using semantic matching with SayCan exemplars,
        intent action tokens, and target objects.
        """
        lower = query.lower()
        opt_text = option.description.lower()
        hist = history or []

        # 1. Termination condition ("done")
        if option.action_type == "done":
            # Every exemplar ends pick, place, done: above any pick (0.98 at most), so the plan does not loop
            if hist and hist[-1] == "place":
                return 0.99
            # Once any skill has been executed, 'done' becomes attractive
            if hist:
                return 0.85
            return _NOT_REQUESTED

        # A gripper or home action that has been done is not needed again
        if option.action_type in {"open_gripper", "close_gripper", "go_home"} and option.action_type in hist:
            return _NOT_REQUESTED

        # 2. Check direct object mention in query
        obj = (option.target_object or "").replace("_", " ")
        obj_mentioned = bool(obj and re.search(rf"\b{re.escape(obj)}\b", lower))

        # 3. Check action match
        action_prob = 0.15
        if option.action_type == "pick":
            if any(w in lower for w in ["pick", "grab", "get", "bring", "hand", "take", "lift"]):
                action_prob = 0.85
            elif any(w in lower for w in ["thirsty", "hungry", "cold", "mess", "spill", "dirty"]):
                action_prob = 0.80
            elif "place" in lower or "put" in lower:
                action_prob = 0.20
        elif option.action_type == "place":
            if any(w in lower for w in ["place", "put", "throw", "drop", "store", "move"]):
                action_prob = 0.85
            elif "pick" in hist and any(w in lower for w in ["thirsty", "hungry", "bring"]):
                action_prob = 0.75  # Placing/delivering to user after pick
        elif option.action_type == "open_gripper":
            action_prob = 0.90 if "open" in lower else _NOT_REQUESTED
        elif option.action_type == "close_gripper":
            action_prob = 0.90 if "close" in lower else _NOT_REQUESTED
        elif option.action_type == "go_home":
            action_prob = 0.90 if "home" in lower else _NOT_REQUESTED

        # Combine action likelihood with object specificity
        if obj_mentioned and option.action_type in {"pick", "place"}:
            return round(min(0.98, action_prob * 1.15), 4)
        elif option.action_type in {"pick", "place"} and not obj_mentioned:
            # Check commonsense category
            if "thirsty" in lower and option.target_object in {"water", "water_glass"}:
                return 0.90
            if "thirsty" in lower and option.target_object in {"coke", "bottle"}:
                return 0.85  # Other drinks are the second choice
            if "hungry" in lower and option.target_object in {"snack", "chips_bag", "apple", "banana"}:
                return 0.90
            if "spill" in lower and option.target_object in {"sponge", "cloth"}:
                return 0.92
            if "trash" in lower and option.target_object in {"trash", "garbage", "empty_can"}:
                return 0.90
            return _NOT_REQUESTED

        return round(action_prob, 4)

    def score_affordance_value(
        self,
        option: SayCanOption,
        world_state: WorldState,
    ) -> float:
        """Evaluate physical affordance value function $V(a | s) \\in [0, 1]$."""
        robot = world_state.robot

        # "done" is always physically feasible
        if option.action_type == "done":
            return 1.0

        if option.action_type == "pick":
            # Feasibility: Robot must not currently be holding an object
            if robot.held_object is not None or robot.gripper_state == "holding":
                return 0.0

            target = option.target_object
            if not target:
                return 0.0

            # Grounding check: target object MUST physically exist in world_state.objects!
            # If the object is not detected/present on the tabletop, affordance is strictly 0.0.
            target_key = target if target in world_state.objects else target.lower().replace(" ", "_")
            obj = world_state.objects.get(target_key)
            if obj is None or not obj.available_for_pick:
                return 0.0
            if not robot.is_reachable(*obj.position):
                return 0.0
            if obj.is_obstructed:
                return 0.20
            return 1.0

        if option.action_type == "place":
            # Feasibility: Robot MUST be holding the target object (or any object)
            if not robot.holds(option.target_object):
                return 0.0

            # Destination location reachability
            loc = world_state.placement_location(option.target_location)
            return float(loc.in_reach(robot))

        if option.action_type == "open_gripper":
            return 1.0 if robot.gripper_state != "open" else 0.3

        if option.action_type == "close_gripper":
            return 1.0 if robot.gripper_state == "open" else 0.2

        if option.action_type in {"go_home", "move_to_pose"}:
            return 1.0

        return 0.0

    def evaluate_option(
        self,
        query: str,
        option: SayCanOption,
        world_state: WorldState,
        history: list[str] | None = None,
    ) -> SayCanStepResult:
        """Compute combined SayCan score $S(a) = P(a | query)^{w_u} \\times V(a | s)^{w_f}$."""
        p_lang = self.score_language_probability(query, option, history)
        v_aff = self.score_affordance_value(option, world_state)
        combined = self.fusion.fuse(p_lang, v_aff)

        return SayCanStepResult(
            option=option,
            language_prob=p_lang,
            affordance_val=v_aff,
            combined_score=round(combined, 4),
            feasible=v_aff > 0.0,
        )


class SayCanPlanner:
    """Long-horizon sequential planner implementing the SayCan algorithm.

    At each step $t$:
    $$a_t^* = \\arg\\max_{a \\in \\Pi} P(a | \\text{query}, a_{1:t-1})^{w_u} \\times V(a | s_t)^{w_f}$$
    Simulates execution of $a_t^*$, updates $s_{t+1}$, and repeats until $a_t^* == \\text{\"done\"}$.

    Parameters
    ----------
    max_steps:
        Maximum plan length (default 6).
    score_threshold:
        Minimum score required for step continuation (default 0.20).
    """

    def __init__(self, max_steps: int = 6, score_threshold: float = 0.20) -> None:
        self.max_steps = max_steps
        self.score_threshold = score_threshold
        self.scorer = SayCanScorer()
        self._parser = load_parser()

    def generate_option_space(
        self, world_state: WorldState, destination: str | None = None
    ) -> list[SayCanOption]:
        """Generate discrete candidate options from the available world entities.

        With *destination*, the only place option is the one for that location.
        """
        options: list[SayCanOption] = []

        # 1. Pick options for each object in the scene
        for obj_name in sorted(world_state.objects.keys()):
            options.append(SayCanOption(action_type="pick", target_object=obj_name))

        # 2. Place options for locations
        for loc_name in [destination] if destination else sorted(world_state.locations.keys()):
            options.append(
                SayCanOption(
                    action_type="place",
                    target_object=world_state.robot.held_object,
                    target_location=loc_name,
                )
            )

        # 3. Gripper and home primitive actions
        options.append(SayCanOption(action_type="open_gripper"))
        options.append(SayCanOption(action_type="close_gripper"))
        options.append(SayCanOption(action_type="go_home"))

        # 4. Termination option
        options.append(SayCanOption(action_type="done"))

        return options

    def plan(
        self,
        query: str,
        initial_world_state: WorldState | None = None,
    ) -> SayCanPlan:
        """Run the multi-step SayCan sequential planning loop."""
        state = copy.deepcopy(initial_world_state if initial_world_state is not None else WorldState.default())
        # This scorer reads the original query, including any refused clauses.
        parsed = self._parser.parse(query) if self._parser else None
        if (not parsed or parsed["action"] in {"unknown", "explicit_blocked"}
                or "refused_step" in parsed["parameters"]):
            return SayCanPlan(query=query, final_world_state=state)

        # Score only actions that survived negation and corrections. A placement can
        # require a pick first, and bringing something to the user requires a placement.
        steps = parsed["parameters"].get("steps") or [parsed]
        allowed = {step["action"] for step in steps} | {"done"}
        if any(step.get("target_location") == "user" for step in steps):
            allowed.add("place")
        if "place" in allowed:
            allowed.add("pick")
        # Only constrain explicit names. An indirect need may have several solutions.
        named = {
            target for step in steps
            if (target := step.get("target_object"))
            and re.search(rf"\b{re.escape(target.replace('_', ' '))}\b", query.lower())
        }
        plan_steps: list[SayCanStepResult] = []
        action_history: list[str] = []
        destination = requested_location(query, state.locations)

        for step_idx in range(self.max_steps):
            options = self.generate_option_space(state, destination)
            scored_candidates: list[SayCanStepResult] = []

            for opt in options:
                if opt.action_type not in allowed:
                    continue
                if named and opt.action_type in {"pick", "place"} and opt.target_object not in named:
                    continue
                step_res = self.scorer.evaluate_option(query, opt, state, action_history)
                if step_res.language_prob > _NOT_REQUESTED and step_res.feasible:
                    scored_candidates.append(step_res)

            # Rank by combined score descending
            if not scored_candidates:
                break
            scored_candidates.sort(key=lambda s: s.combined_score, reverse=True)
            best_candidate = scored_candidates[0]

            # Stop if best candidate score is below threshold or no feasible candidate
            if best_candidate.combined_score < self.score_threshold:
                break

            # A pick must not be reported as a completed delivery to an unreachable destination.
            if (best_candidate.option.action_type == "pick"
                    and "place" in allowed
                    and not state.placement_location(destination).in_reach(state.robot)):
                break

            plan_steps.append(best_candidate)
            action_history.append(best_candidate.option.action_type)

            # Check termination
            if best_candidate.option.action_type == "done":
                return SayCanPlan(
                    query=query,
                    steps=plan_steps,
                    total_steps=len(plan_steps),
                    completed=True,
                    final_world_state=state,
                )

            # Transition world state for next horizon step
            self._apply_transition(best_candidate.option, state)

        return SayCanPlan(
            query=query,
            steps=plan_steps,
            total_steps=len(plan_steps),
            completed=any(s.option.action_type == "done" for s in plan_steps),
            final_world_state=state,
        )

    @staticmethod
    def _apply_transition(option: SayCanOption, state: WorldState) -> None:
        """Apply simulated physical outcome of *option* to *state*."""
        robot = state.robot
        if option.action_type == "pick" and option.target_object:
            robot.gripper_state = "holding"
            robot.held_object = option.target_object
            if option.target_object in state.objects:
                state.objects[option.target_object].is_grasped = True
        elif option.action_type == "place":
            held = robot.held_object
            robot.gripper_state = "open"
            robot.held_object = None
            if held and held in state.objects and option.target_location:
                loc = state.get_or_create_location(option.target_location)
                state.objects[held].is_grasped = False
                state.objects[held].position = loc.position
        elif option.action_type == "open_gripper":
            if robot.held_object in state.objects:
                state.objects[robot.held_object].is_grasped = False
            robot.gripper_state = "open"
            robot.held_object = None
        elif option.action_type == "close_gripper":
            robot.gripper_state = "closed"
        elif option.action_type == "go_home":
            robot.current_pose = "home"
