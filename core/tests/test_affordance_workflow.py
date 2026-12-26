"""Unit tests for NORA Affordance scoring and end-to-end workflow."""

from __future__ import annotations

from pathlib import Path
import tempfile

import pytest

from nora_core.affordance import (
    AffordanceMetricsLogger,
    AffordanceScorer,
    AffordanceWorkflow,
    WorldState,
)
from nora_core.intent import Intent


class TestAffordanceScoring:
    """Test unit scoring behaviour of AffordanceScorer."""

    def test_direct_pick_usefulness_and_feasibility(self) -> None:
        world = WorldState.default()
        scorer = AffordanceScorer(world_state=world)
        intent = Intent.from_dict({
            "raw_text": "pick up the water glass",
            "action": "pick",
            "target_object": "water_glass",
            "confidence": 0.95,
        })

        score = scorer.score(intent, "pick")
        assert score.skill_name == "pick"
        assert score.usefulness >= 0.85
        assert score.feasibility == 1.0
        assert score.combined_score >= 0.85
        assert score.breakdown["reachability"] == 1.0
        assert score.breakdown["preconditions"] == 1.0

    def test_unreachable_object_drops_feasibility_to_zero(self) -> None:
        world = WorldState.with_unreachable_object("water_glass")
        scorer = AffordanceScorer(world_state=world)
        intent = Intent.from_dict({
            "raw_text": "pick up the water glass",
            "action": "pick",
            "target_object": "water_glass",
            "confidence": 0.95,
        })

        score = scorer.score(intent, "pick")
        assert score.breakdown["reachability"] == 0.0
        assert score.feasibility == 0.0
        assert score.combined_score == 0.0

    def test_cannot_pick_when_already_holding_object(self) -> None:
        world = WorldState.with_held_object("water_glass")
        scorer = AffordanceScorer(world_state=world)
        intent = Intent.from_dict({
            "raw_text": "pick up the apple",
            "action": "pick",
            "target_object": "apple",
            "confidence": 0.95,
        })

        score = scorer.score(intent, "pick")
        assert score.breakdown["preconditions"] == 0.0
        assert score.feasibility == 0.0
        assert score.combined_score == 0.0

    def test_place_feasible_only_when_holding_object(self) -> None:
        # 1. When empty: place is infeasible
        world_empty = WorldState.default()
        scorer_empty = AffordanceScorer(world_state=world_empty)
        intent_place = Intent.from_dict({
            "raw_text": "place the water glass on the table",
            "action": "place",
            "target_object": "water_glass",
            "target_location": "table",
            "confidence": 0.95,
        })
        score_empty = scorer_empty.score(intent_place, "place")
        assert score_empty.feasibility == 0.0
        assert score_empty.combined_score == 0.0

        # 2. When holding object: place is fully feasible
        world_holding = WorldState.with_held_object("water_glass")
        scorer_holding = AffordanceScorer(world_state=world_holding)
        score_holding = scorer_holding.score(intent_place, "place")
        assert score_holding.feasibility == 1.0
        assert score_holding.combined_score >= 0.85

    def test_obstructed_object_penalizes_collision_subscore(self) -> None:
        world = WorldState.with_obstructed_object("water_glass")
        scorer = AffordanceScorer(world_state=world)
        intent = Intent.from_dict({
            "raw_text": "pick up the water glass",
            "action": "pick",
            "target_object": "water_glass",
            "confidence": 0.95,
        })

        score = scorer.score(intent, "pick")
        assert score.breakdown["collision_free"] == 0.20
        assert score.feasibility == pytest.approx(0.20)
        assert score.combined_score < 0.60


class TestAffordanceWorkflow:
    """Test end-to-end execution of AffordanceWorkflow."""

    @pytest.mark.parametrize("threshold", [0.0, 0.25])
    @pytest.mark.parametrize("condition", ["missing", "hidden", "ungraspable", "grasped"])
    def test_invalid_pick_never_changes_world(self, condition: str, threshold: float) -> None:
        world = WorldState.default()
        if condition == "missing":
            del world.objects["apple"]
        elif condition == "hidden":
            world.objects["apple"].is_visible = False
        elif condition == "ungraspable":
            world.objects["apple"].is_graspable = False
        else:
            world.objects["apple"].is_grasped = True
        workflow = AffordanceWorkflow(world_state=world, score_threshold=threshold)
        result = workflow.run("pick up the apple")
        assert not result.success and result.executed_skill is None and not result.plan
        assert result.final_world_state == world

    @pytest.mark.parametrize("target", ["banana", "apple"])
    def test_invalid_place_keeps_object_in_gripper(self, target: str) -> None:
        world = WorldState.with_held_object("apple")
        if target == "apple":
            world.locations["shelf"].position = (2.0, 0.0, 0.0)
        workflow = AffordanceWorkflow(world_state=world, score_threshold=0.0)
        result = workflow.run(f"place the {target} on the shelf")
        assert not result.success and result.executed_skill is None and not result.plan
        assert result.final_world_state == world

    def test_scoring_does_not_register_a_destination(self) -> None:
        world = WorldState.with_held_object("apple")
        workflow = AffordanceWorkflow(world_state=world)
        preview = workflow.run("place the apple in the tray", execute=False)
        assert preview.success and preview.final_world_state == world
        assert workflow.run("place the apple in the tray").success
        assert workflow.world_state.objects["apple"].position == workflow.world_state.locations["tray"].position

    def test_commonsense_thirsty_workflow(self) -> None:
        workflow = AffordanceWorkflow()
        result = workflow.run("I am thirsty")

        assert result.success is True
        assert result.executed_skill == "pick"
        assert len(result.plan) > 0
        assert result.plan[0].skill_name == "pick"
        assert result.final_world_state.robot.gripper_state == "holding"
        assert result.final_world_state.robot.held_object == "water"

    def test_parser_refusal_reaches_workflow(self) -> None:
        result = AffordanceWorkflow().run("grab the 3 kg apple")
        assert not result.success and result.executed_skill is None
        assert result.intent.parameters["hazard"] == "payload"
        assert result.intent.parameters["message"] in result.message

    def test_missing_parser_cannot_trigger_keyword_actions(self, monkeypatch) -> None:
        monkeypatch.setattr("nora_core.affordance.workflow.load_parser", lambda path: None)
        world = WorldState.with_held_object("apple")
        result = AffordanceWorkflow(world_state=world).run("do not open the gripper")
        assert not result.plan and result.final_world_state == world
        assert "Shared NLU unavailable" in result.message

    def test_pick_and_then_place_workflow_sequence(self) -> None:
        workflow = AffordanceWorkflow()

        # Step 1: Pick up water glass
        res_pick = workflow.run("pick up the water glass")
        assert res_pick.success is True
        assert res_pick.executed_skill == "pick"
        assert workflow.world_state.robot.held_object == "water_glass"

        # Step 2: Now place on table
        res_place = workflow.run("place the water glass on the table")
        assert res_place.success is True
        assert res_place.executed_skill == "place"
        assert workflow.world_state.robot.held_object is None
        assert workflow.world_state.robot.gripper_state == "open"

    def test_unreachable_command_rejected_by_planner(self) -> None:
        workflow = AffordanceWorkflow()
        unreachable_world = WorldState.with_unreachable_object("water_glass")

        result = workflow.run(
            "pick up the water glass",
            world_state_override=unreachable_world,
        )

        assert result.success is False
        assert result.executed_skill is None
        assert "No viable skill passed affordance threshold" in result.message

    def test_pick_refused_while_holding_another_object(self) -> None:
        workflow = AffordanceWorkflow(world_state=WorldState.with_held_object("water_glass"))

        result = workflow.run("pick up the apple")

        assert result.success is False
        assert result.executed_skill is None
        assert "Requested skill was 'pick'" in result.message
        assert workflow.world_state.robot.held_object == "water_glass"

    @pytest.mark.parametrize("utterance", ["stop", "what is the weather", "asdf"])
    @pytest.mark.parametrize("holding", [False, True])
    def test_nothing_runs_for_a_request_it_does_not_understand(
        self, utterance: str, holding: bool
    ) -> None:
        world = WorldState.with_held_object("water_glass") if holding else WorldState.default()
        workflow = AffordanceWorkflow(world_state=world)
        before = workflow.world_state.robot.held_object

        result = workflow.run(utterance)

        assert result.success is False
        assert result.executed_skill is None
        assert result.plan == []
        assert workflow.world_state.robot.held_object == before

    def test_higher_scoring_skill_never_replaces_the_requested_one(self) -> None:
        workflow = AffordanceWorkflow(world_state=WorldState.with_obstructed_object("water_glass"))

        result = workflow.run("pick up the water glass")

        best = max(result.scores, key=lambda s: s.combined_score)
        assert best.skill_name != "pick"
        assert result.executed_skill == "pick"

    def test_explicit_words_are_refused_without_an_error(self) -> None:
        workflow = AffordanceWorkflow()

        result = workflow.run("pick up the damn apple")

        assert result.success is False
        assert result.executed_skill is None
        assert "Cannot process explicit words" in result.message
        assert workflow.world_state.robot.held_object is None

    def test_metrics_logger_saves_valid_csv(self) -> None:
        logger = AffordanceMetricsLogger()
        workflow = AffordanceWorkflow(metrics_logger=logger)

        workflow.run("pick up the water glass")
        assert len(logger.records) > 0

        with tempfile.TemporaryDirectory() as tmp_dir:
            csv_path = Path(tmp_dir) / "metrics.csv"
            logger.save_csv(csv_path)
            assert csv_path.exists()
            content = csv_path.read_text(encoding="utf-8")
            assert "skill_name" in content
            assert "combined_score" in content
            assert "pick" in content

    def test_workflow_result_to_dict_format(self) -> None:
        workflow = AffordanceWorkflow()
        result = workflow.run("open the gripper")

        res_dict = result.to_dict()
        assert res_dict["utterance"] == "open the gripper"
        assert res_dict["executed_skill"] == "open_gripper"
        assert res_dict["success"] is True
        assert "robot_state_after" in res_dict
        assert len(res_dict["scores"]) == 6
