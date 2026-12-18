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

