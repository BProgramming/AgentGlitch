"""Tests for level revert points: dying reverts the whole level, not just the player.

``Level.take_snapshot`` records every entity that can change (``LevelSnapshot``) and
``Level.revert`` puts them back -- enemies, moving blocks, doors, breakable blocks,
objectives and the triggers with lasting effects -- then respawns the player at the
safe spot recorded with them.  ``Level.update_revert_point`` decides, once a frame,
whether the player's safe spot has moved enough to take a new one.
"""

from __future__ import annotations

import pytest

from Actor import MovementState
from Block import Block, BreakableBlock, MovingBlock
from Boss import Boss
from Helpers import MovementDirection, PathPoint
from Level import Level
from LevelSnapshot import LevelSnapshot
from NonPlayer import NonPlayer, NPCAlertState
from Projectile import Projectile
from Trigger import (
    AchievementTrigger,
    CameraToPlayerTrigger,
    CameraToPointTrigger,
    ChangeLevelTrigger,
    CinematicTrigger,
    DiscordStatusTrigger,
    ObjectiveTrigger,
    PropertyTrigger,
    RevertTrigger,
    SaveTrigger,
    SoundTrigger,
    SpawnTrigger,
    SwapLevelTrigger,
    TextTrigger,
)
from support.assets import OBJECT_DICT


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _trigger(cls, level, controller, value, **kwargs):
    trigger = cls(level, controller, 0, 0, 96, 96, value, **kwargs)
    level.triggers.append(trigger)
    return trigger


def _kill(level, ent) -> None:
    """Kill an entity and run the purge the engine runs at the end of the frame."""
    ent.die()
    level.queue_purge(ent)
    level.purge()


def _fire(level, trigger, player) -> None:
    """Fire a trigger the way the player walking into it does, purge included."""
    trigger.collide(player)
    if trigger.fire_once:
        level.queue_purge(trigger)
    level.purge()


@pytest.fixture
def lift(level, controller, image_master, block_audios) -> MovingBlock:
    block = MovingBlock(level, controller, 0, 3 * level.block_size, level.block_size, level.block_size,
                        image_master, block_audios, False, speed = 200,
                        path = [PathPoint(0, 3 * level.block_size), PathPoint(3 * level.block_size, 3 * level.block_size)])
    level.blocks.append(block)
    level.dynamic_blocks.append(block)
    return block


@pytest.fixture
def crate(level, controller, image_master, block_audios) -> BreakableBlock:
    crate = BreakableBlock(level, controller, 2 * level.block_size, 0, level.block_size, level.block_size,
                           image_master, block_audios, False, coord_x2 = 48, coord_y2 = 0)
    level.place_static(crate, 2, 0)
    return crate


@pytest.fixture
def spawn_refs(sprite_master, image_master, enemy_audios, block_audios, message_audios) -> dict:
    return {
        "objects_dict":   OBJECT_DICT,
        "sprite_master":  sprite_master,
        "image_master":   image_master,
        "enemy_audios":   enemy_audios,
        "block_audios":   block_audios,
        "message_audios": message_audios,
        "block_size":     96,
    }


# --------------------------------------------------------------------------- #
# the player
# --------------------------------------------------------------------------- #
class TestPlayer:
    def test_the_player_respawns_at_the_safe_spot_recorded_with_the_level(self, level, player) -> None:
        player.cached_x, player.cached_y = 100, 200
        level.take_snapshot()
        player.cached_x, player.cached_y = 700, 200    # a newer safe spot, with no revert point taken there
        player.rect.topleft = (900, 0)
        player.hp = 0
        level.revert()
        assert player.rect.topleft == (100, 200)
        assert player.hp == player.max_hp

    def test_deaths_still_count_and_the_timer_keeps_running(self, level, player) -> None:
        level.time = 12.0
        level.take_snapshot()
        level.time = 30.0
        level.revert()
        assert player.deaths_this_level == 1
        assert level.time == 30.0

    def test_kills_since_the_revert_point_are_undone(self, level, player, make_enemy) -> None:
        enemy = make_enemy()
        level.take_snapshot()
        _kill(level, enemy)
        assert player.kills_this_level == 1
        level.revert()
        assert player.kills_this_level == 0

    def test_abilities_granted_since_the_revert_point_are_taken_back(self, level, controller, player) -> None:
        trigger = _trigger(PropertyTrigger, level, controller, {"target": "Player", "property": "can_double_jump", "value": True})
        level.take_snapshot()
        _fire(level, trigger, player)
        assert player.abilities["can_double_jump"] is True
        level.revert()
        assert player.abilities["can_double_jump"] is False
        assert trigger in level.triggers and not trigger.has_fired

    def test_without_a_revert_point_only_the_player_reverts(self, level, player, make_enemy) -> None:
        enemy = make_enemy()
        _kill(level, enemy)
        player.cached_x, player.cached_y = 300, 100
        level.revert()
        assert player.rect.topleft == (300, 100)
        assert enemy not in level.enemies


# --------------------------------------------------------------------------- #
# enemies
# --------------------------------------------------------------------------- #
class TestEnemies:
    def test_an_enemy_killed_since_comes_back_where_it_was(self, level, player, make_enemy) -> None:
        enemy = make_enemy()
        enemy.rect.topleft = (400, 96)
        level.take_snapshot()
        enemy.rect.topleft = (450, 96)
        _kill(level, enemy)
        assert enemy not in level.enemies
        level.revert()
        assert enemy in level.enemies
        assert enemy.hp == enemy.max_hp
        assert enemy.rect.topleft == (400, 96)
        assert enemy.cooldowns["dead"] == 0

    def test_an_enemy_goes_back_to_its_patrol_and_calms_down(self, level, player, make_enemy) -> None:
        enemy = make_enemy()
        enemy.patrol_path_index, enemy.direction, enemy.x_vel = 1, MovementDirection.RIGHT, 0.0
        level.take_snapshot()
        enemy.alert_state       = NPCAlertState.PURSUE
        enemy.patrol_path_index = 3
        enemy.direction         = MovementDirection.LEFT
        enemy.x_vel             = -250.0
        enemy.state             = MovementState.RUN
        enemy.queued_message    = "Halt!"
        level.revert()
        assert enemy.alert_state is NPCAlertState.PATROL
        assert enemy.patrol_path_index == 1
        assert enemy.direction is MovementDirection.RIGHT
        assert enemy.x_vel == 0.0
        assert enemy.queued_message is None

    def test_shots_in_the_air_are_cleared(self, level, controller, player, make_enemy) -> None:
        enemy = make_enemy(can_shoot = True)
        level.take_snapshot()
        enemy.active_projectiles.append(Projectile(level, controller, 100, 100, (500, 100), 1000, 10, 1.0, sprite = enemy.proj_sprite))
        level.revert()
        assert enemy.active_projectiles == []

    def test_a_boss_killed_since_gets_its_health_bar_back(self, level, controller, player, sprite_master, enemy_audios) -> None:
        boss = Boss(level, controller, 5 * level.block_size, level.block_size, sprite_master, enemy_audios, 1.0,
                    level.block_size, sprite = "TestAgent", hp = 500)
        level.enemies.append(boss)
        boss.is_on_screen = True
        level.boss_hp_pct = 1.0
        level.take_snapshot()
        _kill(level, boss)
        assert level.boss_hp_pct == 0
        level.revert()
        assert boss in level.enemies and boss.hp == boss.max_hp
        assert level.boss_hp_pct == 1.0 and boss.is_on_screen

    def test_an_enemy_spawned_since_is_removed_and_its_trigger_can_fire_again(
            self, level, controller, player, spawn_refs) -> None:
        spawner = _trigger(SpawnTrigger, level, controller, {"ref": spawn_refs, "input": {"name": "E", "coords": "2 3"}})
        level.take_snapshot()
        _fire(level, spawner, player)
        assert len(level.enemies) == 1 and level.enemies_available == 1
        level.revert()
        assert level.enemies == [] and level.enemies_available == 0
        assert spawner in level.triggers and not spawner.has_fired
        _fire(level, spawner, player)
        assert len(level.enemies) == 1


# --------------------------------------------------------------------------- #
# blocks
# --------------------------------------------------------------------------- #
class TestBlocks:
    def test_a_moving_block_goes_back_along_its_path(self, level, player, lift: MovingBlock) -> None:
        lift.rect.x, lift.x_remainder, lift.patrol_path_index = 40, 0.25, 1
        level.take_snapshot()
        lift.rect.x, lift.x_remainder, lift.patrol_path_index = 250, 0.75, -1
        lift.cooldowns["wait"] = 0.6
        level.revert()
        assert (lift.rect.x, lift.x_remainder, lift.patrol_path_index) == (40, 0.25, 1)
        assert lift.cooldowns["wait"] == 0.0

    def test_a_lift_switched_on_since_is_switched_off_again(self, level, controller, player, lift: MovingBlock) -> None:
        lift.is_enabled = False
        lift.name       = "Lift"
        trigger = _trigger(PropertyTrigger, level, controller, {"target": "Lift", "property": "is_enabled", "value": True})
        level.take_snapshot()
        _fire(level, trigger, player)
        assert lift.is_enabled
        level.revert()
        assert not lift.is_enabled
        assert trigger in level.triggers and not trigger.has_fired

    def test_a_door_unlocked_since_is_locked_again_with_its_locked_sprite(
            self, level, controller, player, make_door) -> None:
        door = make_door(is_locked = True, name = "Vault")
        level.blocks.append(door)
        trigger = _trigger(PropertyTrigger, level, controller, {"target": "Vault", "property": "is_locked", "value": False})
        level.take_snapshot()
        _fire(level, trigger, player)
        door.unlock()
        level.revert()
        assert door.is_locked
        assert door.sprite is door.locked_sprite

    def test_a_crate_broken_since_is_back_and_intact(self, level, player, crate: BreakableBlock) -> None:
        level.take_snapshot()
        crate.get_hit(player)
        crate.cooldowns["get_hit"] = 0
        crate.get_hit(player)
        level.queue_purge(crate)
        level.purge()
        assert crate not in level.blocks and level.static_blocks[0][2] is None
        level.revert()
        assert crate in level.blocks and level.static_blocks[0][2] is crate
        assert crate.hp == crate.max_hp
        assert crate.sprite is crate.sprite_intact

    def test_a_crate_cracked_before_the_revert_point_stays_cracked(self, level, player, crate: BreakableBlock) -> None:
        crate.get_hit(player)
        level.take_snapshot()
        crate.cooldowns["get_hit"] = 0
        crate.get_hit(player)
        level.queue_purge(crate)
        level.purge()
        level.revert()
        assert crate.hp == crate.max_hp // 2
        assert crate.sprite is crate.sprite_damaged

    def test_plain_blocks_are_left_out_of_the_snapshot(self, level, player, make_block, lift: MovingBlock) -> None:
        ground = make_block()
        snapshot = LevelSnapshot(level)
        assert ground not in snapshot.entities
        assert lift in snapshot.entities and player in snapshot.entities


# --------------------------------------------------------------------------- #
# objectives and triggers
# --------------------------------------------------------------------------- #
class TestObjectivesAndTriggers:
    def test_an_objective_collected_since_can_be_collected_again(self, level, controller, player, make_objective) -> None:
        objective = make_objective(name = "Packet 1")
        controller.active_objective = "Packet"
        level.take_snapshot()
        objective.get_hit(player)
        level.queue_purge(objective)
        level.purge()
        assert level.objectives_collected == [objective] and controller.active_objective is None
        level.revert()
        assert objective in level.objectives and level.objectives_collected == []
        assert objective.hp > 0 and objective.is_active
        assert controller.active_objective == "Packet"

    def test_a_text_trigger_fired_since_replays(self, level, controller, player, message_audios, display_texts) -> None:
        text = _trigger(TextTrigger, level, controller, {"ref": message_audios, "input": {"file": "message.txt"}})
        level.take_snapshot()
        _fire(level, text, player)
        level.revert()
        assert text in level.triggers and not text.has_fired
        shown = len(display_texts)
        _fire(level, text, player)
        assert len(display_texts) == shown + 1

    def test_a_cinematic_trigger_fired_since_replays(self, level, controller, player) -> None:
        from Cinematic import CinematicsManager

        level.cinematics = CinematicsManager({"name": "intro", "type": "slide", "file": "slide.png"}, controller)
        cinematic = _trigger(CinematicTrigger, level, controller, "intro")
        level.take_snapshot()
        _fire(level, cinematic, player)
        level.cinematics.clear_queue()
        level.revert()
        _fire(level, cinematic, player)
        assert level.cinematics.queued == ["intro"]

    def test_a_sound_trigger_fired_since_replays(self, level, controller, player) -> None:
        sound = _trigger(SoundTrigger, level, controller, "beep.wav")
        level.take_snapshot()
        _fire(level, sound, player)
        level.revert()
        assert sound in level.triggers and not sound.has_fired

    def test_a_text_trigger_fired_before_the_revert_point_does_not_replay(self, level, controller, player, message_audios) -> None:
        text = _trigger(TextTrigger, level, controller, {"ref": message_audios, "input": {"file": "message.txt"}})
        _fire(level, text, player)
        level.take_snapshot()
        level.revert()
        assert text not in level.triggers and text.has_fired

    @pytest.mark.parametrize("cls", [CinematicTrigger, SoundTrigger, TextTrigger, PropertyTrigger, SpawnTrigger, ObjectiveTrigger])
    def test_these_triggers_revert_with_the_level(self, cls) -> None:
        assert cls.REVERTS_WITH_LEVEL

    @pytest.mark.parametrize("cls", [AchievementTrigger, CameraToPlayerTrigger, CameraToPointTrigger, ChangeLevelTrigger,
                                     DiscordStatusTrigger, RevertTrigger, SaveTrigger, SwapLevelTrigger])
    def test_these_triggers_stay_fired(self, cls) -> None:
        assert not cls.REVERTS_WITH_LEVEL

    def test_a_one_off_trigger_fired_since_stays_fired_and_gone(self, level, controller, player) -> None:
        camera = _trigger(CameraToPlayerTrigger, level, controller, None)
        level.take_snapshot()
        _fire(level, camera, player)
        level.revert()
        assert camera not in level.triggers
        assert camera.has_fired and camera in level.triggers_fired

    def test_a_save_point_becomes_the_revert_point(self, level, controller, player, make_enemy) -> None:
        enemy = make_enemy()
        level.take_snapshot()
        _kill(level, enemy)
        save = _trigger(SaveTrigger, level, controller, None)
        _fire(level, save, player)
        level.revert()
        assert enemy not in level.enemies
        assert controller.save_calls == 1

    def test_a_revert_trigger_reverts_the_level_too(self, level, controller, player, make_enemy) -> None:
        enemy = make_enemy()
        level.take_snapshot()
        _kill(level, enemy)
        _fire(level, _trigger(RevertTrigger, level, controller, None), player)
        assert enemy in level.enemies and enemy.hp > 0


# --------------------------------------------------------------------------- #
# property triggers: every change they make since the revert point is undone
# --------------------------------------------------------------------------- #
class TestPropertyLog:
    def test_a_plain_block_a_trigger_destroyed_since_is_back(self, level, controller, player, make_block) -> None:
        cover = make_block(col = 3, row = 2, name = "cov")
        trigger = _trigger(PropertyTrigger, level, controller, {"target": "cov", "property": "hp", "value": 0})
        level.take_snapshot()
        _fire(level, trigger, player)
        assert cover not in level.blocks and level.static_blocks[2][3] is None
        level.revert()
        assert cover.hp == 100
        assert cover in level.blocks and level.static_blocks[2][3] is cover

    def test_any_property_is_undone_even_one_the_snapshot_does_not_record(self, level, controller, player, make_enemy) -> None:
        enemy = make_enemy(name = "Guard")
        trigger = _trigger(PropertyTrigger, level, controller, {"target": "Guard", "property": "spot_range", "value": 1})
        before = enemy.spot_range
        level.take_snapshot()
        _fire(level, trigger, player)
        assert enemy.spot_range == 1
        level.revert()
        assert enemy.spot_range == before

    def test_an_ability_that_was_never_set_is_removed_again(self, level, controller, player) -> None:
        trigger = _trigger(PropertyTrigger, level, controller, {"target": "Player", "property": "can_fly", "value": True})
        level.take_snapshot()
        _fire(level, trigger, player)
        assert player.abilities["can_fly"] is True
        level.revert()
        assert "can_fly" not in player.abilities

    def test_a_property_changed_twice_goes_back_to_its_first_value(self, level, controller, player, make_enemy) -> None:
        enemy = make_enemy(name = "Guard")
        first  = _trigger(PropertyTrigger, level, controller, {"target": "Guard", "property": "spot_range", "value": 1})
        second = _trigger(PropertyTrigger, level, controller, {"target": "Guard", "property": "spot_range", "value": 2})
        before = enemy.spot_range
        level.take_snapshot()
        _fire(level, first, player)
        _fire(level, second, player)
        level.revert()
        assert enemy.spot_range == before

    def test_a_trigger_that_fires_repeatedly_is_undone_completely(self, level, controller, player, make_enemy) -> None:
        enemy = make_enemy(name = "Guard")
        trigger = _trigger(PropertyTrigger, level, controller, {"target": "Guard", "property": "spot_range", "value": 1},
                           fire_once = False)
        before = enemy.spot_range
        level.take_snapshot()
        _fire(level, trigger, player)
        enemy.spot_range = 5
        _fire(level, trigger, player)
        level.revert()
        assert enemy.spot_range == before

    def test_a_change_made_before_the_revert_point_stays(self, level, controller, player, make_enemy) -> None:
        enemy = make_enemy(name = "Guard")
        trigger = _trigger(PropertyTrigger, level, controller, {"target": "Guard", "property": "spot_range", "value": 1})
        _fire(level, trigger, player)
        level.take_snapshot()
        assert level.property_log == []
        level.revert()
        assert enemy.spot_range == 1

    def test_dying_twice_from_the_same_point_undoes_each_change_once(self, level, controller, player, make_enemy) -> None:
        enemy = make_enemy(name = "Guard")
        trigger = _trigger(PropertyTrigger, level, controller, {"target": "Guard", "property": "spot_range", "value": 1})
        before = enemy.spot_range
        level.take_snapshot()
        _fire(level, trigger, player)
        level.revert()
        assert level.property_log == []
        enemy.spot_range = 7    # changed by something other than a trigger, after the revert
        level.revert()
        assert enemy.spot_range == 7
        _fire(level, trigger, player)
        level.revert()
        assert enemy.spot_range == 7

    def test_without_a_revert_point_nothing_is_undone(self, level, controller, player, make_enemy) -> None:
        enemy = make_enemy(name = "Guard")
        trigger = _trigger(PropertyTrigger, level, controller, {"target": "Guard", "property": "spot_range", "value": 1})
        _fire(level, trigger, player)
        level.revert()
        assert enemy.spot_range == 1


# --------------------------------------------------------------------------- #
# restoring
# --------------------------------------------------------------------------- #
class TestRestoring:
    def test_reverting_twice_to_the_same_point_gives_the_same_level(self, level, player, make_enemy, lift) -> None:
        enemy = make_enemy()
        level.take_snapshot()
        for _ in range(2):
            _kill(level, enemy)
            enemy.cooldowns["get_hit"] = 0.8
            lift.rect.x = 250
            level.revert()
            assert enemy in level.enemies and enemy.hp == enemy.max_hp
            assert enemy.cooldowns["get_hit"] == 0.0
            assert lift.rect.x == 0

    def test_changes_after_a_revert_do_not_leak_into_the_revert_point(self, level, player, make_enemy) -> None:
        enemy = make_enemy()
        level.take_snapshot()
        level.revert()
        level.enemies.clear()
        level.revert()
        assert level.enemies == [enemy]

    def test_anything_queued_for_removal_is_forgotten(self, level, player, make_enemy) -> None:
        enemy = make_enemy()
        level.take_snapshot()
        level.queue_purge(enemy)
        level.revert()
        level.purge()
        assert enemy in level.enemies


# --------------------------------------------------------------------------- #
# when a revert point is taken
# --------------------------------------------------------------------------- #
class TestUpdateRevertPoint:
    @pytest.fixture
    def safe_player(self, level, player):
        """A player who has just cached a new safe spot, half a second after the last revert point."""
        level.take_snapshot()
        player.cached_x += 50
        player.cached_this_frame = True
        return player

    def test_a_new_point_is_taken_when_the_safe_spot_moves(self, level, safe_player) -> None:
        old = level.revert_snapshot
        assert level.update_revert_point(Level.REVERT_SNAPSHOT_INTERVAL)
        assert level.revert_snapshot is not old
        assert level.revert_snapshot.player_point == (safe_player.cached_x, safe_player.cached_y)

    def test_at_most_one_point_is_taken_per_interval(self, level, safe_player) -> None:
        assert not level.update_revert_point(Level.REVERT_SNAPSHOT_INTERVAL / 2)
        assert level.update_revert_point(Level.REVERT_SNAPSHOT_INTERVAL / 2)
        safe_player.cached_x += 50
        assert not level.update_revert_point(Level.REVERT_SNAPSHOT_INTERVAL / 2)

    def test_no_point_is_taken_while_the_player_is_not_somewhere_safe(self, level, safe_player) -> None:
        safe_player.cached_this_frame = False
        assert not level.update_revert_point(1.0)

    def test_no_point_is_taken_while_the_player_stands_still(self, level, safe_player) -> None:
        safe_player.cached_x -= 50
        assert not level.update_revert_point(1.0)

    def test_no_point_is_taken_while_an_enemy_hunts_the_player(self, level, safe_player, make_enemy) -> None:
        make_enemy().alert_state = NPCAlertState.PURSUE
        assert not level.update_revert_point(1.0, (0, 0), 2000)

    def test_a_hunting_enemy_out_of_range_does_not_count(self, level, safe_player, make_enemy) -> None:
        make_enemy().alert_state = NPCAlertState.SEARCH
        assert level.update_revert_point(1.0, (10_000, 10_000), 2000)

    @pytest.fixture
    def make_elevator(self, level, controller, image_master, block_audios, safe_player):
        """Factory: a lift over the player's safe spot, from `top` px above their head down to `bottom`."""

        def _make(top: int, bottom: int, speed: float = 200, **kwargs) -> MovingBlock:
            size, x = level.block_size, safe_player.cached_x
            y_top = safe_player.cached_y - size - top
            block = MovingBlock(level, controller, x, y_top, size, size, image_master, block_audios, False,
                                speed = speed, path = [PathPoint(x, y_top), PathPoint(x, safe_player.cached_y - size + bottom)], **kwargs)
            level.blocks.append(block)
            level.dynamic_blocks.append(block)
            return block

        return _make

    def test_no_point_is_taken_under_a_lift_about_to_crush_the_player(self, level, safe_player, make_elevator) -> None:
        make_elevator(top = 100, bottom = safe_player.rect.height, speed = 200)
        assert level.is_in_crush_path()
        assert not level.update_revert_point(1.0)

    def test_a_lift_too_far_off_to_arrive_in_time_does_not_count(self, level, safe_player, make_elevator) -> None:
        make_elevator(top = round(200 * Level.REVERT_CRUSH_HORIZON) + 50, bottom = safe_player.rect.height, speed = 200)
        assert level.update_revert_point(1.0)

    def test_a_lift_waiting_out_the_horizon_does_not_count(self, level, safe_player, make_elevator) -> None:
        make_elevator(top = 10, bottom = safe_player.rect.height).cooldowns["wait"] = Level.REVERT_CRUSH_HORIZON + 0.1
        assert level.update_revert_point(1.0)

    def test_a_lift_that_stops_above_the_player_does_not_count(self, level, safe_player, make_elevator) -> None:
        make_elevator(top = 100, bottom = 0)
        assert level.update_revert_point(1.0)

    def test_a_disabled_or_held_lift_does_not_count(self, level, safe_player, make_elevator) -> None:
        make_elevator(top = 10, bottom = safe_player.rect.height, is_enabled = False)
        make_elevator(top = 10, bottom = safe_player.rect.height, hold_for_collision = True)
        assert level.update_revert_point(1.0)

    @pytest.mark.parametrize(("stop_time", "crushes"), [(0.5, True), (Level.REVERT_CRUSH_HORIZON, False)])
    def test_a_lift_heading_away_counts_if_it_comes_back_in_time(self, level, safe_player, make_elevator, monkeypatch, stop_time, crushes) -> None:
        monkeypatch.setattr(MovingBlock, "PATH_STOP_TIME", stop_time)
        lift = make_elevator(top = 30, bottom = safe_player.rect.height, speed = 1000)
        lift.patrol_path[0].wait = True
        lift.patrol_path_index   = 0     # heading up, away from the player, to wait at the top before coming down
        lift.rect.y             += 20
        assert level.is_in_crush_path() is crushes

    def test_a_dead_or_friendly_enemy_does_not_count(self, level, safe_player, make_enemy) -> None:
        dead, friendly = make_enemy(), make_enemy(is_hostile = False)
        dead.alert_state = friendly.alert_state = NPCAlertState.PURSUE
        dead.hp = 0
        assert level.update_revert_point(1.0, (0, 0), 2000)

    def test_cache_flags_the_frames_it_moves_the_safe_spot(self, level, player, floor) -> None:
        player.rect.bottom = floor[0].rect.top
        player.ground_blocks = [floor[1]]
        player.rect.centerx  = floor[1].rect.centerx
        player.cache()
        assert player.cached_this_frame
        player.hp -= 1
        player.cache()
        assert not player.cached_this_frame

    def test_a_squished_player_never_leaves_the_flag_set(self, level, player) -> None:
        player.cached_this_frame = True
        player.squish = {"time": 0.0, "done": True}
        player.loop(1 / 150)
        assert not player.cached_this_frame

    def test_no_point_is_taken_while_the_player_is_dead(self, level, safe_player) -> None:
        safe_player.hp = 0
        assert not level.update_revert_point(1.0)


def test_everything_in_a_snapshot_survives_pickling(level, player, make_enemy, lift, crate) -> None:
    """The snapshot pickles its state in one go: one unpicklable value (a Surface, a Sound) would break it."""
    make_enemy()
    assert isinstance(LevelSnapshot(level).state, bytes)
    assert all(type(ent) is not Block for ent in LevelSnapshot(level).entities)
    assert any(isinstance(ent, NonPlayer) for ent in LevelSnapshot(level).entities)
