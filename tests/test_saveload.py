"""Tests for ``SaveLoad`` -- the pickle-backed profile and save-game layer.

Every test here runs against a per-test stand-in for ``~/.agentglitch`` (installed by
the autouse fixture in ``conftest.py``), so nothing can read or clobber a real save.
"""

from __future__ import annotations

from typing import Any

import pickle
from pathlib import Path

import pygame
import pytest

import SaveLoad
from Block import Door, FallingHazard, MovableBlock, MovingBlock
from Helpers import DifficultyScale, PathPoint
from Trigger import ObjectiveTrigger, PropertyTrigger, Trigger


class _StubHUD:
    def __init__(self) -> None:
        self.save_icon_timer = 0.0


@pytest.fixture
def populated_level(level, player, controller, make_objective):
    """A level with a player, a fired trigger and an objective, ready to serialise."""
    trigger = Trigger(level, controller, 0, 0, 96, 96, None, name = "Autosave")
    level.triggers.append(trigger)
    make_objective(col = 5, row = 5)
    level.time = 12.5
    return level


# --------------------------------------------------------------------------- #
# player profile
# --------------------------------------------------------------------------- #
class TestSavePlayerProfile:
    def test_writes_every_setting_the_game_restores(self, controller, level,
                                                    game_data_dir: Path) -> None:
        controller.master_volume["master"] = 0.42
        controller.difficulty              = float(DifficultyScale.HARD)
        controller.player_sprite_selected  = 2
        controller.force_retro             = True

        SaveLoad.save_player_profile(controller, level)

        data = pickle.loads((game_data_dir / "profile.p").read_bytes())
        assert data["level"] == level.name
        assert data["master volume"]["master"] == 0.42
        assert data["difficulty"] == float(DifficultyScale.HARD)
        assert data["selected sprite"] == 2
        assert data["force retro"] is True
        assert data["keyboard layout"] == controller.active_keyboard_layout
        assert data["is fullscreen"] is pygame.display.is_fullscreen()
        assert data["show hud panels"] is True

    def test_without_a_level_it_falls_back_to_the_start_level(self, controller,
                                                              game_data_dir: Path) -> None:
        controller.start_level = "OPENING"
        SaveLoad.save_player_profile(controller, None)
        data = pickle.loads((game_data_dir / "profile.p").read_bytes())
        assert data["level"] == "OPENING"

    def test_without_a_level_an_existing_profile_keeps_its_level(self, controller, level,
                                                                 game_data_dir: Path) -> None:
        """Quitting from the menu must not reset the player's progress marker."""
        SaveLoad.save_player_profile(controller, level)          # level recorded
        controller.start_level = "OPENING"
        SaveLoad.save_player_profile(controller, None)           # quit from the menu
        data = pickle.loads((game_data_dir / "profile.p").read_bytes())
        assert data["level"] == level.name

    def test_overwrites_rather_than_appends(self, controller, level,
                                            game_data_dir: Path) -> None:
        SaveLoad.save_player_profile(controller, level)
        first = (game_data_dir / "profile.p").stat().st_size
        SaveLoad.save_player_profile(controller, level)
        assert (game_data_dir / "profile.p").stat().st_size == first


class TestLoadPlayerProfile:
    def test_no_profile_yields_an_empty_level_name(self, controller) -> None:
        assert SaveLoad.load_player_profile(controller) == ""

    def test_round_trips_the_settings(self, controller, level) -> None:
        controller.master_volume["background"] = 0.3
        controller.difficulty                  = float(DifficultyScale.EASIEST)
        controller.player_sprite_selected      = 2
        controller.set_keyboard_layout("WASD_MOVE")
        SaveLoad.save_player_profile(controller, level)

        fresh = type(controller)(win = controller.win)
        assert SaveLoad.load_player_profile(fresh) == level.name
        assert fresh.master_volume["background"] == 0.3
        assert fresh.difficulty == float(DifficultyScale.EASIEST)
        assert fresh.player_sprite_selected == 2
        assert fresh.active_keyboard_layout == "WASD_MOVE"

    def test_round_trips_hidden_hud_panels(self, controller, level) -> None:
        controller.show_hud_panels = False
        SaveLoad.save_player_profile(controller, level)

        fresh = type(controller)(win = controller.win)
        assert fresh.show_hud_panels is True
        SaveLoad.load_player_profile(fresh)
        assert fresh.show_hud_panels is False

    def test_force_retro_is_gated_on_owning_the_dlc(self, controller, level) -> None:
        controller.force_retro = True
        SaveLoad.save_player_profile(controller, level)

        without = type(controller)(win = controller.win)
        without.has_dlc = {}
        SaveLoad.load_player_profile(without)
        assert without.force_retro is False

        owner = type(controller)(win = controller.win)
        owner.has_dlc = {"gumshoe": True}
        SaveLoad.load_player_profile(owner)
        assert owner.force_retro is True

    def test_the_saved_gamepad_layout_is_never_restored(self, controller, level) -> None:
        """Characterisation: ``save_player_profile`` writes it, ``load`` ignores it.

        ``active_gamepad_layout`` is re-detected on connect, so the write is dead
        weight rather than a defect -- but the asymmetry is easy to misread.
        """
        controller.set_gamepad_layout("PS5")
        SaveLoad.save_player_profile(controller, level)
        fresh = type(controller)(win = controller.win)
        SaveLoad.load_player_profile(fresh)
        assert fresh.active_gamepad_layout is None

    def test_the_saved_fullscreen_preference_is_applied(
            self, controller, level, monkeypatch: pytest.MonkeyPatch,
            game_data_dir: Path) -> None:
        """The old condition was ``X and not X``, which is False for every value."""
        toggles: list[int] = []
        monkeypatch.setattr(pygame.display, "toggle_fullscreen",
                            lambda: toggles.append(1))
        monkeypatch.setattr(pygame.display, "is_fullscreen", lambda: False)

        SaveLoad.save_player_profile(controller, level)
        path = game_data_dir / "profile.p"
        data = pickle.loads(path.read_bytes())
        data["is fullscreen"] = True
        path.write_bytes(pickle.dumps(data))

        SaveLoad.load_player_profile(type(controller)(win = controller.win))
        assert toggles == [1]

    def test_a_matching_fullscreen_preference_changes_nothing(
            self, controller, level, monkeypatch: pytest.MonkeyPatch,
            game_data_dir: Path) -> None:
        toggles: list[int] = []
        monkeypatch.setattr(pygame.display, "toggle_fullscreen",
                            lambda: toggles.append(1))
        monkeypatch.setattr(pygame.display, "is_fullscreen", lambda: False)

        SaveLoad.save_player_profile(controller, level)
        SaveLoad.load_player_profile(type(controller)(win = controller.win))
        assert toggles == []

    def test_a_profile_predating_the_fullscreen_key_is_left_alone(
            self, controller, level, monkeypatch: pytest.MonkeyPatch,
            game_data_dir: Path) -> None:
        """``None != False`` would have forced an old profile into fullscreen."""
        toggles: list[int] = []
        monkeypatch.setattr(pygame.display, "toggle_fullscreen",
                            lambda: toggles.append(1))
        monkeypatch.setattr(pygame.display, "is_fullscreen", lambda: False)

        SaveLoad.save_player_profile(controller, level)
        path = game_data_dir / "profile.p"
        data = pickle.loads(path.read_bytes())
        del data["is fullscreen"]
        path.write_bytes(pickle.dumps(data))

        SaveLoad.load_player_profile(type(controller)(win = controller.win))
        assert toggles == []

    def test_a_profile_with_no_level_returns_an_empty_string(self, controller, level,
                                                             game_data_dir: Path) -> None:
        SaveLoad.save_player_profile(controller, level)
        path = game_data_dir / "profile.p"
        data = pickle.loads(path.read_bytes())
        data["level"] = None
        path.write_bytes(pickle.dumps(data))
        assert SaveLoad.load_player_profile(controller) == ""


# --------------------------------------------------------------------------- #
# save game
# --------------------------------------------------------------------------- #
class TestSave:
    def test_no_level_writes_nothing(self, controller, game_data_dir: Path) -> None:
        SaveLoad.save(None, None, controller)
        assert not (game_data_dir / "save.p").exists()

    def test_writes_level_metadata_and_every_entity(self, populated_level, controller,
                                                    game_data_dir: Path) -> None:
        controller.active_objective = "Packet"
        SaveLoad.save(populated_level, None, controller)

        data = pickle.loads((game_data_dir / "save.p").read_bytes())
        assert data["level"] == populated_level.name
        assert data["time"] == 12.5
        assert data["objective"] == "Packet"
        assert populated_level.player.name in data
        assert populated_level.objectives[0].name in data

    def test_triggers_that_never_fired_are_omitted(self, populated_level, controller,
                                                   game_data_dir: Path) -> None:
        # Trigger.save returns None until has_fired, which keeps save files small.
        SaveLoad.save(populated_level, None, controller)
        data = pickle.loads((game_data_dir / "save.p").read_bytes())
        assert "Autosave (0, 0)" not in data

        populated_level.triggers[0].has_fired = True
        SaveLoad.save(populated_level, None, controller)
        data = pickle.loads((game_data_dir / "save.p").read_bytes())
        assert data["Autosave (0, 0)"] == {"has_fired": True}

    def test_collected_objectives_are_saved_even_though_they_left_the_level(
            self, populated_level, controller, game_data_dir: Path) -> None:
        objective = populated_level.objectives.pop()
        populated_level.objectives_collected.append(objective)
        SaveLoad.save(populated_level, None, controller)
        data = pickle.loads((game_data_dir / "save.p").read_bytes())
        assert objective.name in data

    def test_the_hud_save_indicator_is_lit(self, populated_level, controller) -> None:
        hud: Any = _StubHUD()       # SaveLoad.save only lights the HUD's save icon
        SaveLoad.save(populated_level, hud, controller)
        assert hud.save_icon_timer == 1.0


class TestLoadPart1:
    def test_no_save_file_yields_none(self) -> None:
        assert SaveLoad.load_part1() is None

    def test_returns_the_pickled_dict(self, populated_level, controller) -> None:
        SaveLoad.save(populated_level, None, controller)
        data = SaveLoad.load_part1()
        assert data is not None and data["level"] == populated_level.name

    def test_a_pickled_none_yields_none(self, game_data_dir: Path) -> None:
        (game_data_dir / "save.p").write_bytes(pickle.dumps(None))
        assert SaveLoad.load_part1() is None


class TestLoadPart2:
    def test_missing_data_or_level_reports_failure(self, populated_level,
                                                   controller) -> None:
        assert SaveLoad.load_part2(None, populated_level, controller) is False
        assert SaveLoad.load_part2({}, None, controller) is False

    def test_restores_time_and_active_objective(self, populated_level, controller) -> None:
        assert SaveLoad.load_part2(
            {"time": 7.5, "objective": "Intel"}, populated_level, controller) is True
        assert populated_level.time == 7.5
        assert controller.active_objective == "Intel"

    def test_absent_time_and_objective_reset_to_defaults(self, populated_level,
                                                         controller) -> None:
        populated_level.time        = 99.0
        controller.activate_objective("Stale", True)
        SaveLoad.load_part2({}, populated_level, controller)
        assert populated_level.time == 0.0
        assert controller.active_objective is None

    def test_entities_present_in_the_save_are_restored(self, populated_level,
                                                       controller) -> None:
        objective = populated_level.objectives[0]
        SaveLoad.load_part2({objective.name: {"hp": 40}}, populated_level, controller)
        assert objective.hp == 40

    def test_purgeable_entities_missing_from_the_save_are_removed(
            self, populated_level, controller, make_enemy) -> None:
        """An enemy the player killed before saving must not come back."""
        enemy = make_enemy(col = 3, row = 3)
        assert enemy.purgeable_on_load is True
        SaveLoad.load_part2({}, populated_level, controller)
        assert enemy not in populated_level.enemies

    def test_non_purgeable_entities_missing_from_the_save_survive(
            self, populated_level, controller, make_block) -> None:
        block = make_block(col = 2, row = 7)
        assert block.purgeable_on_load is False
        SaveLoad.load_part2({}, populated_level, controller)
        assert block in populated_level.blocks

    def test_an_already_fired_trigger_is_purged_rather_than_reloaded(
            self, populated_level, controller) -> None:
        trigger = populated_level.triggers[0]
        trigger.has_fired = True
        SaveLoad.load_part2({trigger.name: {"has_fired": True}}, populated_level,
                            controller)
        assert trigger not in populated_level.triggers

    def test_the_purge_is_applied_before_returning(self, populated_level, controller,
                                                   make_enemy) -> None:
        make_enemy(col = 3, row = 3)
        SaveLoad.load_part2({}, populated_level, controller)
        assert all(not bucket for bucket in populated_level.purge_queue.values())


# --------------------------------------------------------------------------- #
# fired triggers: saved, and restored on load without firing again
# --------------------------------------------------------------------------- #
class _RecordingTrigger(Trigger):
    """Counts fires (the one-off event: a cinematic, text...) and restores (the lasting change)."""
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.fires, self.restores = 0, 0

    def collide(self, ent) -> float:
        if self.fire_once and self.has_fired:
            return 0.0
        self.has_fired = True
        self.fires += 1
        return 0.0

    def restore(self) -> None:
        self.restores += 1


class TestFiredTriggers:
    @pytest.fixture(autouse = True)
    def _with_player(self, player) -> None:
        """level.entities always includes the player."""

    @pytest.fixture
    def elevator(self, level, controller, image_master, block_audios) -> MovingBlock:
        here = PathPoint(3 * level.block_size, 3 * level.block_size)
        lift = MovingBlock(level, controller, here.x, here.y, level.block_size, level.block_size, image_master,
                           block_audios, False, speed = 200, path = [here], is_enabled = False, name = "el_20u")
        level.blocks.append(lift)
        level.dynamic_blocks.append(lift)
        return lift

    @pytest.fixture
    def switch_on(self, level, controller) -> PropertyTrigger:
        trigger = PropertyTrigger(level, controller, 0, 0, 0, 0,
                                  {"target": "el_20u", "property": "is_enabled", "value": True}, name = "t_unlock_el")
        level.triggers.append(trigger)
        return trigger

    def test_a_walk_through_trigger_is_saved_after_it_leaves_the_level(self, level, controller, player) -> None:
        trigger = _RecordingTrigger(level, controller, player.rect.x, player.rect.y, 96, 96, None, name = "t_hint")
        level.triggers.append(trigger)
        player.get_triggers()
        level.purge()
        assert trigger not in level.triggers                  # fire-once: removed as soon as it fired
        SaveLoad.save(level, None, controller)
        data = SaveLoad.load_part1()
        assert data is not None and data[trigger.name] == {"has_fired": True}

    def test_loading_switches_the_elevator_back_on(self, level, controller, elevator, switch_on) -> None:
        switch_on.collide(None)
        assert elevator.is_enabled
        SaveLoad.save(level, None, controller)
        elevator.is_enabled, switch_on.has_fired = False, False   # as a freshly built level has them
        SaveLoad.load_part2(SaveLoad.load_part1(), level, controller)
        assert elevator.is_enabled is True
        assert switch_on not in level.triggers                    # and it can't fire again

    def test_a_fired_trigger_is_restored_not_fired_again(self, level, controller) -> None:
        trigger = _RecordingTrigger(level, controller, 0, 0, 96, 96, None, name = "t_cinematic")
        level.triggers.append(trigger)
        SaveLoad.load_part2({trigger.name: {"has_fired": True}}, level, controller)
        assert (trigger.fires, trigger.restores) == (0, 1)
        assert trigger.has_fired is True

    def test_an_objective_collected_on_load_does_not_refire_its_trigger(self, level, controller,
                                                                        make_objective) -> None:
        trigger   = _RecordingTrigger(level, controller, 0, 0, 0, 0, None, name = "t_unlock")
        objective = make_objective(col = 4, row = 4)
        objective.trigger = [trigger]
        level.triggers.append(trigger)
        SaveLoad.load_part2({trigger.name: {"has_fired": True}, objective.name: {"hp": 0}}, level, controller)
        assert (trigger.fires, trigger.restores) == (0, 1)

    def test_triggers_that_never_fired_are_left_alone(self, level, controller) -> None:
        trigger = _RecordingTrigger(level, controller, 0, 0, 96, 96, None, name = "t_later")
        level.triggers.append(trigger)
        SaveLoad.load_part2({}, level, controller)
        assert (trigger.fires, trigger.restores, trigger.has_fired) == (0, 0, False)
        assert trigger in level.triggers

    def test_saved_entity_state_wins_over_a_restore(self, level, controller, make_block) -> None:
        block   = make_block(col = 2, row = 2)
        trigger = PropertyTrigger(level, controller, 0, 0, 0, 0, {"target": block.name, "property": "hp", "value": 5},
                                  name = "t_damage")
        level.triggers.append(trigger)
        SaveLoad.load_part2({trigger.name: {"has_fired": True}, block.name: {"hp": 7}}, level, controller)
        assert block.hp == 7

    def test_restoring_an_objective_trigger_activates_quietly(self, level, controller, make_objective) -> None:
        objective = make_objective(col = 4, row = 4, is_active = False, name = "obj_k (1, 1)")
        trigger   = ObjectiveTrigger(level, controller, 0, 0, 96, 96, {"target": "obj_k", "value": True},
                                     name = "t_keycards")
        level.triggers.append(trigger)
        SaveLoad.load_part2({trigger.name: {"has_fired": True}}, level, controller)
        assert objective.is_active is True
        assert controller.activate_objective_calls == []      # no popup, current objective untouched

    def test_save_load_save_load_keeps_everything(self, level, controller, player, elevator, switch_on) -> None:
        hint = _RecordingTrigger(level, controller, player.rect.x, player.rect.y, 96, 96, None, name = "t_hint")
        level.triggers.append(hint)
        player.get_triggers()
        switch_on.collide(None)
        level.purge()
        for _ in range(2):
            SaveLoad.save(level, None, controller)
            elevator.is_enabled = False
            level.triggers = [hint, switch_on]                # rebuilt from the level file: unfired, both present
            level.triggers_fired = []
            hint.has_fired = switch_on.has_fired = False
            SaveLoad.load_part2(SaveLoad.load_part1(), level, controller)
            assert elevator.is_enabled is True
            assert level.triggers == []
            assert {t.name for t in level.triggers_fired} == {hint.name, switch_on.name}


# --------------------------------------------------------------------------- #
# round trip
# --------------------------------------------------------------------------- #
def test_save_then_load_round_trips_the_whole_level(populated_level, controller) -> None:
    objective = populated_level.objectives[0]
    objective.hp = 33
    populated_level.time = 4.25
    controller.active_objective = "Packet"

    SaveLoad.save(populated_level, None, controller)
    populated_level.time = 0
    objective.hp = 100
    controller.active_objective = None

    assert SaveLoad.load_part2(SaveLoad.load_part1(), populated_level, controller) is True
    assert populated_level.time == 4.25
    assert objective.hp == 33
    assert controller.active_objective == "Packet"


class TestMovingObjectsKeepTheirPlace:
    """Everything that moves is saved where it is, and a reload puts it back there instead of at its level start.

    A reload rebuilds the level from its file, so each test saves, swaps in a freshly built twin (same name, start
    position) as the level would, and loads the save into that.
    """

    @pytest.fixture(autouse = True)
    def _with_player(self, player) -> None:
        """level.entities always includes the player."""

    @staticmethod
    def _reload(level, controller, old, fresh):
        """Save, replace `old` with its freshly built twin wherever the level files it, then load the save."""
        SaveLoad.save(level, None, controller)
        for group in (level.blocks, level.dynamic_blocks, level.hazards, *level.falling_hazards.values(),
                      *level.doors.values()):
            if old in group:
                group[group.index(old)] = fresh
        assert SaveLoad.load_part2(SaveLoad.load_part1(), level, controller) is True
        return fresh

    @pytest.fixture
    def make_lift(self, level, controller, image_master, block_audios):
        def make() -> MovingBlock:
            path = [PathPoint(1 * level.block_size, 3 * level.block_size), PathPoint(6 * level.block_size, 3 * level.block_size)]
            return MovingBlock(level, controller, path[0].x, path[0].y, level.block_size, level.block_size,
                               image_master, block_audios, False, speed = 200, path = path, name = "lift")
        return make

    def test_a_lift_carries_on_from_where_it_was(self, level, controller, make_lift) -> None:
        lift = make_lift()
        level.blocks.append(lift)
        level.dynamic_blocks.append(lift)
        for _ in range(37):                      # part-way along, with a sub-pixel fraction carried
            lift.patrol(1 / 150)
            lift.loop(1 / 150)
        where, index, remainder = lift.rect.topleft, lift.patrol_path_index, lift.x_remainder
        assert where != (1 * level.block_size, 3 * level.block_size)

        loaded = self._reload(level, controller, lift, make_lift())
        assert loaded.rect.topleft == where
        assert loaded.patrol_path_index == index
        assert loaded.x_remainder == pytest.approx(remainder)
        loaded.patrol(1 / 150)
        loaded.loop(1 / 150)
        assert loaded.rect.x > where[0]           # still heading for the same waypoint

    def test_a_lift_paused_at_a_waypoint_finishes_its_pause(self, level, controller, make_lift) -> None:
        lift = make_lift()
        level.blocks.append(lift)
        level.dynamic_blocks.append(lift)
        lift.cooldowns["wait"] = 0.4
        loaded = self._reload(level, controller, lift, make_lift())
        assert loaded.cooldowns["wait"] == pytest.approx(0.4)

    def test_a_save_without_positions_leaves_the_block_where_the_level_put_it(self, level, controller,
                                                                              make_lift) -> None:
        lift = make_lift()
        level.blocks.append(lift)
        level.dynamic_blocks.append(lift)
        SaveLoad.load_part2({lift.name: {"hp": 100}}, level, controller)     # a save from before this change
        assert lift.rect.topleft == (1 * level.block_size, 3 * level.block_size)
        assert lift.patrol_path_index == 0

    @pytest.fixture
    def make_door(self, level, controller, image_master, block_audios):
        def make(is_locked: bool = False) -> Door:
            return Door(level, controller, 4 * level.block_size, 5 * level.block_size, level.block_size,
                        level.block_size, image_master, block_audios, False, is_locked = is_locked, name = "door")
        return make

    def test_a_half_open_door_stays_half_open_and_keeps_opening(self, level, controller, make_door) -> None:
        door = make_door()
        level.blocks.append(door)
        level.doors[4] = [door]
        door.open()
        door.rect.y -= 30
        loaded = self._reload(level, controller, door, make_door())
        assert loaded.rect.y == door.rect.y
        assert loaded.is_open is True
        assert loaded.patrol_path is loaded.patrol_path_open

    def test_an_unlocked_door_stays_unlocked(self, level, controller, make_door) -> None:
        door = make_door(is_locked = True)
        level.blocks.append(door)
        level.doors[4] = [door]
        door.unlock()
        loaded = self._reload(level, controller, door, make_door(is_locked = True))
        assert loaded.is_locked is False
        assert loaded.sprite is loaded.unlocked_sprite

    def test_a_pushed_crate_stays_where_it_was_pushed(self, level, controller, image_master, block_audios) -> None:
        def make() -> MovableBlock:
            return MovableBlock(level, controller, 2 * level.block_size, 5 * level.block_size, level.block_size,
                                level.block_size, image_master, block_audios, False, name = "crate")
        crate = make()
        level.blocks.append(crate)
        level.dynamic_blocks.append(crate)
        crate.rect.x += 150
        crate.push_x = 40.0
        loaded = self._reload(level, controller, crate, make())
        assert loaded.rect.topleft == crate.rect.topleft
        assert loaded.push_x == 40.0

    @pytest.fixture
    def make_crusher(self, level, controller, image_master, sprite_master, block_audios):
        def make(fire_once: bool = False) -> FallingHazard:
            return FallingHazard(level, controller, 2 * level.block_size, 1 * level.block_size, level.block_size,
                                 level.block_size, image_master, sprite_master, block_audios, 1.0,
                                 sprite = "TestAnim", drop_x = 0, drop_y = 0, fire_once = fire_once, name = "crusher")
        return make

    @staticmethod
    def _drop(level, make_crusher, make_block, fire_once: bool = False) -> FallingHazard:
        make_block(col = 2, row = 5)
        crusher = make_crusher(fire_once)
        level.hazards.append(crusher)
        level.falling_hazards[2] = [crusher]
        crusher.should_fire = True
        for _ in range(60):
            crusher.loop(0.05)
            if crusher.has_fired and crusher.y_vel == 0.0:
                break
        return crusher

    def test_a_landed_crusher_stays_down_until_its_reset(self, level, controller, make_crusher, make_block,
                                                         vfx) -> None:
        crusher = self._drop(level, make_crusher, make_block)
        assert crusher.cooldowns["reset_time"] > 0
        landed, reset = crusher.rect.topleft, crusher.cooldowns["reset_time"]
        bursts = len(vfx.spawned_named("LANDBURST"))

        loaded = self._reload(level, controller, crusher, make_crusher())
        assert loaded.rect.topleft == landed
        assert loaded.has_fired is True
        assert loaded.cooldowns["reset_time"] == pytest.approx(reset)
        loaded.loop(0.05)
        assert len(vfx.spawned_named("LANDBURST")) == bursts      # no second landing

    def test_a_crusher_saved_mid_fall_keeps_falling(self, level, controller, make_crusher, make_block) -> None:
        make_block(col = 2, row = 6)
        crusher = make_crusher()
        level.hazards.append(crusher)
        level.falling_hazards[2] = [crusher]
        crusher.should_fire = True
        for _ in range(4):
            crusher.loop(0.05)
        assert crusher.y_vel > 0
        where, speed = crusher.rect.y, crusher.y_vel

        loaded = self._reload(level, controller, crusher, make_crusher())
        assert (loaded.rect.y, loaded.y_vel) == (where, pytest.approx(speed))
        loaded.loop(0.05)
        assert loaded.rect.y > where

    def test_a_crusher_resting_where_it_was_saved_does_not_land_again(self, level, controller, make_crusher,
                                                                      make_block, vfx) -> None:
        block   = make_block(col = 2, row = 5)
        crusher = make_crusher()
        level.hazards.append(crusher)
        level.falling_hazards[2] = [crusher]
        crusher.load({"hp": 100, "x y": (block.rect.x, block.rect.top - crusher.rect.height),
                      "has_fired": True, "y_vel": 0.0, "reset_time": 0.0, "resting_on": block.name})
        crusher.loop(0.01)
        assert crusher.resting_on is block
        assert vfx.spawned_named("LANDBURST") == []

    def test_a_fallen_fire_once_crusher_does_not_come_back(self, level, controller, make_crusher,
                                                           make_block) -> None:
        crusher = self._drop(level, make_crusher, make_block, fire_once = True)
        crusher.cooldowns["reset_time"] = 0.01
        crusher.loop(0.05)                        # the reset delay runs out: a fire-once crusher dies
        crusher.loop(0.05)                        # and is queued for removal
        level.purge()
        assert crusher not in level.hazards

        SaveLoad.save(level, None, controller)
        fresh = make_crusher(fire_once = True)    # the reloaded level builds it again at its start
        level.hazards.append(fresh)
        level.falling_hazards[2] = [fresh]
        SaveLoad.load_part2(SaveLoad.load_part1(), level, controller)
        assert fresh not in level.hazards
