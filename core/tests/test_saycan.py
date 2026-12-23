"""Unit tests for Google Research SayCan engine in NORA."""

from __future__ import annotations

import pytest

from nora_core.affordance.environment import WorldState
from nora_core.affordance.saycan import (
    SayCanOption,
    SayCanPlan,
    SayCanPlanner,
    SayCanScorer,
)


class TestSayCanScorer:
    """Tests for SayCan language probabilities and affordance values."""

    def setup_method(self) -> None:
        self.scorer = SayCanScorer()
        self.world = WorldState.default()

    def test_pick_language_probability_high_for_explicit_object(self) -> None:
        opt = SayCanOption(action_type="pick", target_object="water_glass")
        prob = self.scorer.score_language_probability("pick up the water glass", opt)
        assert prob >= 0.85

    def test_pick_affordance_zero_when_already_holding_object(self) -> None:
        world_holding = WorldState.with_held_object("water_glass")
        opt = SayCanOption(action_type="pick", target_object="apple")
        affordance = self.scorer.score_affordance_value(opt, world_holding)
        assert affordance == 0.0

    def test_place_affordance_zero_when_gripper_empty(self) -> None:
        opt = SayCanOption(action_type="place", target_object="water_glass", target_location="table")
        affordance = self.scorer.score_affordance_value(opt, self.world)
        assert affordance == 0.0

    def test_place_affordance_one_when_holding_object(self) -> None:
        world_holding = WorldState.with_held_object("water_glass")
        opt = SayCanOption(action_type="place", target_object="water_glass", target_location="table")
        affordance = self.scorer.score_affordance_value(opt, world_holding)
        assert affordance == 1.0

    def test_unreachable_object_affordance_zero(self) -> None:
        world_unreachable = WorldState.with_unreachable_object("water_glass")
        opt = SayCanOption(action_type="pick", target_object="water_glass")
        affordance = self.scorer.score_affordance_value(opt, world_unreachable)
        assert affordance == 0.0

    def test_pick_requires_a_graspable_match(self) -> None:
        self.world.objects["apple"].is_graspable = False
        for name in ("apple", "pineapple", "app"):
            opt = SayCanOption(action_type="pick", target_object=name)
            assert self.scorer.score_affordance_value(opt, self.world) == 0.0

    def test_place_checks_held_identity_and_coordinates(self) -> None:
        world = WorldState.with_held_object("apple")
        wrong = SayCanOption(action_type="place", target_object="banana", target_location="shelf")
        assert self.scorer.score_affordance_value(wrong, world) == 0.0
        world.locations["shelf"].position = (0.0, 0.0, 2.0)
        unnamed = SayCanOption(action_type="place", target_location="shelf")
        assert self.scorer.score_affordance_value(unnamed, world) == 0.0


class TestSayCanPlanner:
    """Tests for SayCan multi-step sequential planning."""

    def setup_method(self) -> None:
        self.planner = SayCanPlanner(max_steps=5)

    def test_thirsty_sequential_plan(self) -> None:
        plan = self.planner.plan("I am thirsty")
        assert len(plan.steps) >= 2
        first_step = plan.steps[0]
        assert first_step.option.action_type == "pick"
        assert first_step.option.target_object in {"water", "water_glass"}
        assert plan.completed is True

    def test_unreachable_destination_does_not_complete_after_pick(self) -> None:
        world = WorldState.default()
        world.locations["shelf"].position = (2.0, 0.0, 0.0)
        plan = self.planner.plan("put the apple on the shelf", initial_world_state=world)
        assert not plan.completed and plan.steps == []
        assert plan.final_world_state == world

    def test_unreachable_handover_is_not_a_completed_pick(self) -> None:
        world = WorldState.default()
        world.locations["user"].reachable = False
        plan = self.planner.plan("bring me the coke", initial_world_state=world)
        assert not plan.completed and plan.steps == []
        assert plan.final_world_state == world

    def test_thirsty_falls_back_to_coke_without_water(self) -> None:
        world = WorldState.default()
        for name in ("water", "water_glass"):
            del world.objects[name]
        plan = self.planner.plan("I am thirsty", initial_world_state=world)
        assert plan.steps[0].option.target_object == "coke"

    def test_plan_stops_after_the_object_is_placed(self) -> None:
        plan = self.planner.plan("bring me the coke")
        assert [s.option.action_type for s in plan.steps] == ["pick", "place", "done"]

    @pytest.mark.parametrize(
        ("query", "location"),
        [
            ("put the apple on the table", "table"),
            ("move the sponge to the storage box", "storage_box"),
            ("take the pen from the table and put it on the shelf", "shelf"),
            ("put the coke in the recycling bin", "recycle_bin"),
            ("put the apple in the tray", "tray"),
            ("bring me the coke from the shelf", "user"),
            ("put the trash away", "trash_bin"),
        ],
    )
    def test_plan_places_at_the_requested_location(self, query: str, location: str) -> None:
        plan = self.planner.plan(query)
        assert [s.option.action_type for s in plan.steps] == ["pick", "place", "done"]
        assert plan.steps[1].option.target_location == location

    @pytest.mark.parametrize("query", ["stop", "what is the weather", "asdf"])
    def test_no_plan_for_a_request_it_does_not_understand(self, query: str) -> None:
        plan = self.planner.plan(query)
        assert plan.steps == []
        assert plan.completed is False

    @pytest.mark.parametrize("query", [
        "don't pick up the apple",
        "throw the apple across the room",
        "grab the 3 kg apple",
        "grab the pen then throw the apple",
        "pick up the apple",
    ])
    def test_no_substitute_for_a_refused_or_missing_pick(self, query: str) -> None:
        world = WorldState.default()
        if query == "pick up the apple":
            del world.objects["apple"]
        plan = SayCanPlanner(score_threshold=0.0).plan(query, initial_world_state=world)
        assert not plan.steps and not plan.completed
        assert plan.final_world_state == world

    def test_corrected_object_is_the_only_pick(self) -> None:
        plan = self.planner.plan("don't grab the apple, grab the banana")
        assert [s.option.target_object for s in plan.steps if s.option.action_type == "pick"] == ["banana"]

    @pytest.mark.parametrize(("query", "action"), [
        ("don't go home, pick up the apple", "pick"),
        ("do not pick up the pen, just go home", "go_home"),
        ("don't open the gripper, grab the banana", "pick"),
    ])
    def test_negated_action_is_not_an_option(self, query: str, action: str) -> None:
        plan = self.planner.plan(query)
        assert [s.option.action_type for s in plan.steps] == [action, "done"]

    def test_open_gripper_releases_the_held_object(self) -> None:
        world = WorldState.with_held_object("apple")
        plan = self.planner.plan("open the gripper", initial_world_state=world)
        assert plan.final_world_state.robot.held_object is None
        assert not plan.final_world_state.objects["apple"].is_grasped

    @pytest.mark.parametrize(
        ("query", "actions"),
        [
            ("open the gripper", ["open_gripper", "done"]),
            ("close the gripper", ["close_gripper", "done"]),
            ("go home", ["go_home", "done"]),
        ],
    )
    def test_gripper_and_home_actions_run_once(self, query: str, actions: list[str]) -> None:
        plan = self.planner.plan(query)
        assert [s.option.action_type for s in plan.steps] == actions

    def test_two_different_actions_both_run(self) -> None:
        world = WorldState.default()
        world.robot.gripper_state = "closed"
        plan = self.planner.plan("open the gripper and go home", initial_world_state=world)
        assert [s.option.action_type for s in plan.steps] == ["open_gripper", "go_home", "done"]

    def test_spill_sequential_plan(self) -> None:
        plan = self.planner.plan("I spilled my drink, can you help?")
        assert len(plan.steps) >= 2
        first_step = plan.steps[0]
        assert first_step.option.action_type == "pick"
        assert first_step.option.target_object == "sponge"

    def test_plan_summary_string_formatting(self) -> None:
        plan = self.planner.plan("bring me the coke")
        summary = plan.summary()
        assert "SayCan Plan for:" in summary
        assert "Language P:" in summary
        assert "Affordance V:" in summary

