"""Tests for ``Actor`` -- movement, jumping, damage, resizing and the animation state machine.

``Actor`` is the widest class in the game: ``Player``, ``NonPlayer`` and ``Boss`` all
inherit its physics and its ``update_state`` machine.  The tests below drive a bare
``Actor`` so the base behaviour is pinned independently of the subclass overrides.
"""

from __future__ import annotations

import math

import pygame
import pytest

from Actor import Actor, MovementState
from Block import MovingBlock
from Helpers import PathPoint
from Entity import Entity
from Helpers import DifficultyScale, MovementDirection
from Projectile import Projectile


@pytest.fixture
def actor(level, controller, player, sprite_master, enemy_audios) -> Actor:
    """A plain actor at tile (3, 3).  ``player`` is requested so the level has one."""
    return Actor(level, controller, 3 * level.block_size, 3 * level.block_size,
                 sprite_master, enemy_audios, 1.0, level.block_size, sprite = "TestAgent")


#: a test sprite set that, like the real player sets, includes a death animation (dead.png)
DEATH_ANIMATED = "Player1"


@pytest.fixture
def mortal(level, controller, player, sprite_master, enemy_audios) -> Actor:
    """Like ``actor``, but with a sprite set that has a death animation."""
    return Actor(level, controller, 3 * level.block_size, 3 * level.block_size,
                 sprite_master, enemy_audios, 1.0, level.block_size, sprite = DEATH_ANIMATED)


# --------------------------------------------------------------------------- #
# construction
# --------------------------------------------------------------------------- #
class TestConstruction:
    def test_sprite_and_mask_are_loaded(self, actor: Actor) -> None:
        assert actor.sprite is not None
        assert actor.mask is not None

    def test_the_actor_is_centred_and_floored_within_its_tile(self, actor: Actor,
                                                              level) -> None:
        # build_level places entities on tile corners; Actor re-seats itself so a
        # 64px sprite sits centred on a 96px tile with its feet on the tile floor.
        tile_x, tile_y = 3 * level.block_size, 3 * level.block_size
        assert actor.rect.x == tile_x + (level.block_size - actor.rect.width) // 2
        assert actor.rect.y == tile_y + (level.block_size - actor.rect.height)

    def test_the_cached_position_starts_at_the_spawn_point(self, actor: Actor) -> None:
        assert (actor.cached_x, actor.cached_y) == (actor.rect.x, actor.rect.y)

    def test_starts_facing_right_and_idle(self, actor: Actor) -> None:
        assert actor.direction is MovementDirection.RIGHT
        assert actor.facing is MovementDirection.RIGHT
        assert actor.state is MovementState.IDLE

    def test_attack_damage_is_flat_across_difficulties(self, level, controller, player,
                                                       sprite_master, enemy_audios) -> None:
        """Difficulty buys durability, not damage -- a hit lands for the same at every setting."""
        damages = {
            Actor(level, controller, 0, 0, sprite_master, enemy_audios, scale,
                  level.block_size, sprite = "TestAgent").attack_damage
            for scale in DifficultyScale
        }
        assert damages == {Actor.ATTACK_DAMAGE}

    def test_every_ability_starts_off_except_the_ones_passed_in(self, level, controller,
                                                                player, sprite_master,
                                                                enemy_audios) -> None:
        armed = Actor(level, controller, 0, 0, sprite_master, enemy_audios, 1.0,
                      level.block_size, sprite = "TestAgent", can_shoot = True,
                      can_resize = True)
        assert armed.abilities["can_shoot"] is True
        assert armed.abilities["can_resize"] is True
        assert armed.abilities["can_double_jump"] is False

    def test_actors_are_purged_on_load_unless_the_save_names_them(self, actor: Actor) -> None:
        assert actor.purgeable_on_load is True

    def test_a_projectile_sprite_is_resolved(self, actor: Actor) -> None:
        assert isinstance(actor.proj_sprite, pygame.Surface)


# --------------------------------------------------------------------------- #
# properties
# --------------------------------------------------------------------------- #
class TestProperties:
    def test_max_jumps_follows_the_double_jump_ability(self, actor: Actor) -> None:
        assert actor.max_jumps == 1
        actor.abilities["can_double_jump"] = True
        assert actor.max_jumps == 2

    def test_gravity_scales_with_size(self, actor: Actor) -> None:
        base = actor.gravity
        actor.size = 2.0
        assert actor.gravity == base * 2.0

    def test_gravity_is_quartered_while_rising_off_a_wall(self, actor: Actor) -> None:
        actor.is_wall_jumping = True
        actor.y_vel = 10          # positive y_vel means falling in screen space
        assert actor.gravity == Entity.GRAVITY / 4
        actor.y_vel = -10         # rising: the reduction does not apply
        assert actor.gravity == Entity.GRAVITY


# --------------------------------------------------------------------------- #
# movement
# --------------------------------------------------------------------------- #
class TestMove:
    def test_moves_by_the_requested_delta(self, actor: Actor) -> None:
        start = actor.rect.x
        actor.move(20, 0)
        assert actor.rect.x == start + 20

    def test_fractional_horizontal_deltas_accumulate_across_frames(self, actor: Actor) -> None:
        start = actor.rect.x
        actor.move(0.9, 0)
        assert actor.rect.x == start          # not a whole pixel yet...
        actor.move(0.9, 0)
        assert actor.rect.x == start + 1      # ...but the fraction was kept, not dropped

    def test_running_covers_the_same_distance_at_any_frame_rate(self, actor: Actor) -> None:
        for fps in (30, 60, 150):
            actor.rect.x, actor.x_remainder = 100, 0.0
            for _ in range(fps):              # one second at full speed
                actor.move(Actor.VELOCITY_TARGET / fps, 0)
            assert Actor.VELOCITY_TARGET - 1 <= actor.rect.x - 100 <= Actor.VELOCITY_TARGET, fps

    def test_clamping_at_a_level_edge_clears_the_carried_fraction(self, actor: Actor) -> None:
        actor.move(0.7, 0)
        actor.rect.left = 0
        actor.move(-1000, 0)
        assert actor.x_remainder == 0.0

    def test_fractional_vertical_deltas_accumulate_across_frames(self, actor: Actor) -> None:
        # Dropping the fraction each frame used to cost ~30% of the jump height at 150 FPS.
        start = actor.rect.y
        for _ in range(10):
            actor.move(0, -0.4)
        assert actor.rect.y == start - 4

    def test_a_full_jump_rises_the_same_at_any_frame_rate(self, actor: Actor) -> None:
        rises = []
        for fps in (30, 60, 150):
            actor.rect.y, actor.y_remainder = 600, 0.0
            y_vel, top = -Actor.VELOCITY_JUMP, 600
            while y_vel < 0:
                y_vel += actor.gravity / fps
                actor.move(0, y_vel / fps)
                top = min(top, actor.rect.y)
            rises.append(600 - top)
        ideal = Actor.VELOCITY_JUMP ** 2 / (2 * actor.gravity)
        assert all(ideal - 10 <= rise <= ideal for rise in rises), rises

    def test_landing_and_hitting_the_head_clear_the_carried_fraction(self, actor: Actor) -> None:
        actor.move(0, 0.7)
        actor.land()
        assert actor.y_remainder == 0.0
        actor.move(0, -0.7)
        actor.hit_head()
        assert actor.y_remainder == 0.0

    def test_stops_at_the_left_edge_with_a_small_overhang(self, actor: Actor) -> None:
        actor.rect.left = 0
        actor.move(-1000, 0)
        assert actor.rect.left == -actor.rect.width // 5

    def test_stops_at_the_right_edge_with_a_small_overhang(self, actor: Actor,
                                                           level) -> None:
        actor.move(10_000, 0)
        assert actor.rect.right == level.level_bounds[1][0] + (actor.rect.width // 5)

    def test_hitting_the_ceiling_bounces_the_vertical_velocity(self, actor: Actor) -> None:
        actor.rect.top = 0
        actor.y_vel = -400
        actor.move(0, -10)
        assert actor.y_vel == 200        # reversed and halved by hit_head

    def test_falling_past_the_bottom_kills(self, actor: Actor, level) -> None:
        actor.rect.top = level.level_bounds[1][1]
        actor.move(0, 10)
        assert actor.hp == 0

    def test_a_zero_delta_changes_nothing(self, actor: Actor) -> None:
        before = actor.rect.topleft
        actor.move(0, 0)
        assert actor.rect.topleft == before


class TestCache:
    @pytest.fixture(autouse = True)
    def _terrain(self, make_block) -> None:
        # A wide slab of plain terrain for "settled" actors to stand on.
        self.terrain = make_block(place = False)
        self.terrain.rect = pygame.Rect(0, 0, 10_000, 96)

    def _make_cacheable(self, actor: Actor) -> None:
        actor.state      = MovementState.IDLE
        actor.hp         = actor.max_hp
        actor.jump_count = 0
        actor.y_vel      = 0
        actor.cooldowns["get_hit"] = 0
        actor.ground_blocks = [self.terrain]

    def test_caches_position_size_and_cooldowns_when_settled(self, actor: Actor) -> None:
        self._make_cacheable(actor)
        actor.rect.topleft = (400, 500)
        actor.size = actor.size_target = 1.5
        actor.cache()
        assert (actor.cached_x, actor.cached_y) == (400, 500)
        assert actor.cached_size == 1.5
        assert actor.cached_cooldowns is not actor.cooldowns

    @pytest.mark.parametrize("field, value", [
        ("state",      MovementState.JUMP),
        ("jump_count", 1),
        ("y_vel",      -50),
    ])
    def test_does_not_cache_mid_manoeuvre(self, actor: Actor, field, value) -> None:
        self._make_cacheable(actor)
        before = (actor.cached_x, actor.cached_y)
        actor.rect.topleft = (400, 500)
        setattr(actor, field, value)
        actor.cache()
        assert (actor.cached_x, actor.cached_y) == before

    def test_does_not_cache_while_damaged(self, actor: Actor) -> None:
        self._make_cacheable(actor)
        before = (actor.cached_x, actor.cached_y)
        actor.rect.topleft = (400, 500)
        actor.hp -= 1
        actor.cache()
        assert (actor.cached_x, actor.cached_y) == before

    def test_does_not_cache_during_hit_invulnerability(self, actor: Actor) -> None:
        self._make_cacheable(actor)
        before = (actor.cached_x, actor.cached_y)
        actor.rect.topleft = (400, 500)
        actor.cooldowns["get_hit"] = 0.5
        actor.cache()
        assert (actor.cached_x, actor.cached_y) == before

    def test_the_base_revert_is_inert(self, actor: Actor) -> None:
        assert actor.revert() == 0

    def test_does_not_cache_without_ground(self, actor: Actor) -> None:
        self._make_cacheable(actor)
        actor.ground_blocks = []                  # e.g. snagged on the side of a wall
        before = (actor.cached_x, actor.cached_y)
        actor.rect.topleft = (400, 500)
        actor.cache()
        assert (actor.cached_x, actor.cached_y) == before

    @pytest.mark.parametrize("kind", ["moving", "movable", "breakable", "hazard", "falling", "door"])
    def test_does_not_cache_on_ground_that_can_move_vanish_or_hurt(
            self, actor: Actor, kind: str, level, controller, image_master, sprite_master,
            block_audios, make_hazard, make_door) -> None:
        from Block import BreakableBlock, FallingHazard, MovableBlock, MovingBlock
        bs = level.block_size
        if kind == "moving":
            ground = MovingBlock(level, controller, 0, 0, bs, bs, image_master, block_audios, False)
        elif kind == "movable":
            ground = MovableBlock(level, controller, 0, 0, bs, bs, image_master, block_audios, False)
        elif kind == "breakable":
            ground = BreakableBlock(level, controller, 0, 0, bs, bs, image_master, block_audios, False)
        elif kind == "hazard":
            ground = make_hazard()
        elif kind == "falling":
            ground = FallingHazard(level, controller, 0, 0, bs, bs, image_master, sprite_master,
                                   block_audios, 1.0, sprite = "TestAnim", drop_x = 0,
                                   drop_y = 6 * bs, fire_once = False)
        else:
            ground = make_door()
        ground.rect = pygame.Rect(0, 0, 10_000, bs)
        self._make_cacheable(actor)
        actor.ground_blocks = [ground]
        before = (actor.cached_x, actor.cached_y)
        actor.rect.topleft = (400, 500)
        actor.cache()
        assert (actor.cached_x, actor.cached_y) == before

    def test_does_not_cache_while_only_hanging_off_the_edge(self, actor: Actor) -> None:
        self._make_cacheable(actor)
        self.terrain.rect = pygame.Rect(0, 0, 96, 96)
        actor.rect.left   = 96 - (actor.rect.width // 4)   # a quarter of the body on the block, centre off it
        before = (actor.cached_x, actor.cached_y)
        actor.cache()
        assert (actor.cached_x, actor.cached_y) == before


# --------------------------------------------------------------------------- #
# jumping and landing
# --------------------------------------------------------------------------- #
class TestJump:
    def test_a_jump_sets_an_upward_velocity(self, actor: Actor) -> None:
        actor.jump()
        assert actor.y_vel == -Actor.VELOCITY_JUMP
        assert actor.jump_count == 1
        assert actor.should_move_vert is True

    def test_a_second_jump_is_refused_without_the_ability(self, actor: Actor) -> None:
        actor.jump()
        actor.y_vel = 0
        actor.jump()
        assert actor.jump_count == 1
        assert actor.y_vel == 0

    def test_double_jump_is_allowed_with_the_ability_and_spawns_trail_vfx(
            self, actor: Actor, vfx) -> None:
        actor.abilities["can_double_jump"] = True
        actor.jump()
        actor.jump()
        assert actor.jump_count == 2
        assert "JUMPLINES" in vfx.image_names

    def test_jumping_cancels_a_crouch(self, actor: Actor) -> None:
        actor.is_crouching = True
        actor.jump()
        assert actor.is_crouching is False

    def test_a_dead_actor_cannot_jump(self, actor: Actor) -> None:
        actor.hp = 0
        actor.jump()
        assert actor.jump_count == 0

    @pytest.mark.parametrize("pressing", [MovementDirection.RIGHT, MovementDirection.LEFT])
    def test_a_wall_jump_always_pushes_away_from_the_wall(self, actor: Actor,
                                                          pressing: MovementDirection) -> None:
        # Pressing away before jumping used to push the actor *into* the wall and face it, so it re-grabbed
        # the wall on the next frame and stayed in the wall-jump state.
        actor.abilities["can_wall_jump"] = True
        actor.is_wall_jumping = True
        actor.wall_side       = MovementDirection.RIGHT      # clinging to a wall on its right
        actor.direction       = actor.facing = pressing
        x = actor.rect.x
        actor.jump()
        assert actor.direction == actor.facing == MovementDirection.LEFT
        assert actor.rect.x < x
        assert actor.is_wall_jumping is False

    def test_pushing_off_a_wall_shoves_the_actor_away_and_locks_that_wall(self, actor: Actor) -> None:
        actor.abilities["can_wall_jump"] = True
        actor.is_wall_jumping = True
        actor.wall_side       = MovementDirection.RIGHT
        actor.jump()
        assert actor.wall_push_x == -Actor.WALL_JUMP_PUSH          # thrown left, away from the wall
        assert actor.last_wall_side == MovementDirection.RIGHT
        assert actor.cooldowns["wall_regrab"] == Actor.WALL_REGRAB_DELAY

    def test_the_wall_jump_shove_fades_out_over_its_time(self, player, floor) -> None:
        player.rect.bottom = floor[3].rect.top
        player.wall_push_x = -Actor.WALL_JUMP_PUSH
        for _ in range(int(150 * Actor.WALL_JUMP_PUSH_TIME / 2)):
            player.loop(1 / 150)
        assert -Actor.WALL_JUMP_PUSH < player.wall_push_x < 0
        for _ in range(int(150 * Actor.WALL_JUMP_PUSH_TIME)):
            player.loop(1 / 150)
        assert player.wall_push_x == 0.0

    def test_a_wall_jump_pushes_off_and_flips_the_facing(self, actor: Actor) -> None:
        actor.is_wall_jumping = True
        actor.direction = actor.facing = MovementDirection.RIGHT
        start = actor.rect.x
        actor.jump()
        assert actor.is_wall_jumping is False
        assert actor.direction is MovementDirection.LEFT
        assert actor.facing is MovementDirection.LEFT
        assert actor.rect.x < start


class TestLand:
    def test_landing_clears_the_jump_state(self, actor: Actor) -> None:
        actor.y_vel = 300
        actor.jump_count = 2
        actor.is_wall_jumping = True
        actor.land()
        assert (actor.y_vel, actor.jump_count, actor.is_wall_jumping) == (0.0, 0, False)
        assert actor.should_move_vert is False

    def test_a_short_drop_does_no_damage(self, actor: Actor) -> None:
        actor.y_vel = 2 * Actor.VELOCITY_JUMP     # exactly at the threshold
        actor.land()
        assert actor.hp == actor.max_hp

    def test_a_long_drop_costs_health(self, actor: Actor) -> None:
        actor.y_vel = 1200
        actor.land()
        assert actor.hp == pytest.approx(100 - (1200 * 1200) / 18000)

    def test_being_larger_softens_the_landing(self, actor: Actor) -> None:
        actor.y_vel = 1200
        actor.size  = 2.0
        actor.land()
        assert actor.hp == pytest.approx(100 - (1200 * 1200) / 36000)

    def test_a_fatal_drop_kills(self, actor: Actor) -> None:
        actor.y_vel = 6000
        actor.land()
        assert actor.hp <= 0

    def test_the_player_gets_a_rumble_on_a_heavy_landing(self, player, controller,
                                                         gamepad) -> None:
        controller.gamepad = gamepad
        player.y_vel = 1200
        player.land()
        assert gamepad.rumbles

    def test_a_non_player_actor_never_rumbles(self, actor: Actor, controller,
                                              gamepad) -> None:
        controller.gamepad = gamepad
        actor.y_vel = 1200
        actor.land()
        assert gamepad.rumbles == []


def test_hit_head_reverses_and_damps(actor: Actor) -> None:
    actor.y_vel = -400
    actor.hit_head()
    assert actor.y_vel == 200


# --------------------------------------------------------------------------- #
# damage and death
# --------------------------------------------------------------------------- #
class TestGetHit:
    def test_damage_is_taken_from_the_attackers_stat(self, actor: Actor, level,
                                                     controller) -> None:
        attacker = Entity(level, controller, 0, 0, 4, 4)
        attacker.attack_damage = 30
        actor.get_hit(attacker)
        assert actor.hp == 70

    def test_invulnerability_and_heal_delay_cooldowns_are_started(self, actor: Actor,
                                                                  level, controller) -> None:
        attacker = Entity(level, controller, 0, 0, 4, 4)
        attacker.attack_damage = 1
        actor.get_hit(attacker)
        assert actor.cooldowns["get_hit"] == Actor.GET_HIT_COOLDOWN
        assert actor.cooldowns["heal"] == Actor.HEAL_DELAY * actor.difficulty

    def test_an_attacker_with_no_damage_stat_still_starts_the_cooldown(
            self, actor: Actor, level, controller) -> None:
        actor.get_hit(Entity(level, controller, 0, 0, 4, 4))
        assert actor.hp == 100
        assert actor.cooldowns["get_hit"] == Actor.GET_HIT_COOLDOWN

    def test_fatal_damage_kills(self, actor: Actor, level, controller) -> None:
        attacker = Entity(level, controller, 0, 0, 4, 4)
        attacker.attack_damage = 500
        actor.get_hit(attacker)
        assert actor.hp <= 0

    def test_damage_that_lands_exactly_on_zero_does_not_call_die(
            self, actor: Actor, level, controller) -> None:
        # `if self.hp < 0` is strict, so an exact kill leaves die() unrun; the
        # entity is still collected by Entity.loop on the next frame.
        attacker = Entity(level, controller, 0, 0, 4, 4)
        attacker.attack_damage = 100
        actor.get_hit(attacker)
        assert actor.hp == 0


class TestDie:
    def test_die_zeroes_health(self, actor: Actor) -> None:
        actor.die()
        assert actor.hp == 0

    def test_dying_starts_the_death_cooldown(self, mortal: Actor) -> None:
        mortal.die()
        assert mortal.cooldowns["dead"] == Actor.DEATH_TIME

    def test_an_actor_without_a_death_animation_starts_no_cooldown(self, actor: Actor) -> None:
        assert not actor.has_death_animation
        actor.die()
        assert actor.cooldowns["dead"] == 0.0

    def test_every_actor_carries_a_death_cooldown_not_just_the_player(
            self, actor: Actor, player, make_enemy) -> None:
        # update_state gates the DEAD animation on the key being present at all, so
        # an enemy without one could never play a death animation.
        for entity in (actor, player, make_enemy()):
            assert "dead" in entity.cooldowns

    def test_dying_twice_does_not_restart_the_cooldown(self, mortal: Actor) -> None:
        mortal.die()
        mortal.update_cooldowns(0.5)
        mortal.die()
        assert mortal.cooldowns["dead"] == pytest.approx(Actor.DEATH_TIME - 0.5)

    def test_a_dead_actor_lingers_for_its_death_animation(self, make_enemy, player,
                                                          level) -> None:
        enemy = make_enemy(sprite = DEATH_ANIMATED)
        enemy.die()
        enemy.update_state()
        assert enemy.state is MovementState.DEAD

        frames = 0
        while enemy in level.enemies and frames < 600:
            enemy.loop(1 / 150)
            level.purge()
            frames += 1
        assert frames / 150 == pytest.approx(Actor.DEATH_TIME, abs = 0.05)

    def test_an_enemy_without_a_death_animation_never_enters_dead_and_is_removed_next_frame(
            self, make_enemy, player, level, window, controller) -> None:
        # Regression: every actor carries the "dead" cooldown, so an enemy without dead.png used to switch to DEAD
        # and crash on draw looking up DEAD_LEFT / DEAD_RIGHT.
        enemy = make_enemy()
        assert not enemy.has_death_animation
        enemy.die()
        enemy.update_state()
        assert enemy.state is not MovementState.DEAD
        enemy.draw(window, 0, 0, controller.master_volume)   # must not raise
        enemy.loop(1 / 150)
        level.purge()
        assert enemy not in level.enemies

    def test_player_sprite_sets_have_a_death_animation(self, player) -> None:
        assert player.has_death_animation

    def test_a_dead_patroller_stops_walking_its_route(self, make_enemy, player,
                                                      level) -> None:
        from Helpers import PathPoint

        enemy = make_enemy()
        enemy.patrol_path = [PathPoint(enemy.rect.x, enemy.rect.y),
                             PathPoint(enemy.rect.x + 500, enemy.rect.y)]
        enemy.patrol_path_index = 1
        enemy.die()

        start_x = enemy.rect.x
        for _ in range(100):
            enemy.patrol(1 / 150)
            enemy.loop(1 / 150)
        assert enemy.rect.x == start_x

    def test_the_player_gets_a_death_rumble(self, player, controller,
                                            gamepad) -> None:
        controller.gamepad = gamepad
        player.die()
        assert gamepad.rumbles


# --------------------------------------------------------------------------- #
# difficulty and resizing
# --------------------------------------------------------------------------- #
class TestSetDifficulty:
    def test_records_the_new_scale_without_touching_damage(self, actor: Actor) -> None:
        """Damage is flat, and the bare Actor has no difficulty-scaled health of its own."""
        actor.set_difficulty(2.0)
        assert actor.difficulty == 2.0
        assert actor.attack_damage == Actor.ATTACK_DAMAGE

    def test_repeated_changes_do_not_compound(self, make_enemy) -> None:
        enemy         = make_enemy(col = 4, difficulty = 1.0, hp = 100)
        max_hp, damage = enemy.max_hp, enemy.attack_damage
        enemy.set_difficulty(2.0)
        enemy.set_difficulty(0.5)
        enemy.set_difficulty(1.0)
        assert enemy.max_hp == pytest.approx(max_hp)
        assert enemy.attack_damage == pytest.approx(damage)

    def test_switching_matches_constructing_at_that_difficulty(
            self, actor: Actor, level, controller, sprite_master,
            enemy_audios) -> None:
        # The bare Actor scales neither damage nor health at construction, so parity
        # here means nothing moved.  NonPlayer is the class that scales hp, and it is
        # covered by the parity test below.
        actor.set_difficulty(2.0)
        fresh = Actor(level, controller, 0, 0, sprite_master, enemy_audios, 2.0,
                      level.block_size, sprite = "TestAgent")
        assert actor.attack_damage == pytest.approx(fresh.attack_damage)

    def test_an_npc_switching_matches_constructing_at_that_difficulty(
            self, make_enemy, player) -> None:
        switched = make_enemy(col = 4, difficulty = 1.0, hp = 100)
        switched.set_difficulty(2.0)
        fresh = make_enemy(col = 6, difficulty = 2.0, hp = 100)
        assert switched.max_hp == pytest.approx(fresh.max_hp)
        assert switched.attack_damage == pytest.approx(fresh.attack_damage)

    def test_rescales_projectiles_in_flight(self, actor: Actor) -> None:
        actor.abilities["can_shoot"] = True
        actor.shoot_at_target((actor.rect.centerx + 200, actor.rect.centery))
        projectile = actor.active_projectiles[0]
        before = projectile.speed
        actor.set_difficulty(2.0)
        assert projectile.speed != before
        assert projectile.attack_damage == actor.attack_damage


class TestResize:
    @pytest.fixture
    def resizer(self, actor: Actor) -> Actor:
        actor.abilities["can_resize"] = True
        return actor

    def test_grow_moves_towards_the_upper_limit(self, resizer: Actor) -> None:
        resizer.grow()
        assert resizer.size_target == Actor.RESIZE_SCALE_LIMIT

    def test_shrink_moves_towards_the_lower_limit(self, resizer: Actor) -> None:
        resizer.shrink()
        assert resizer.size_target == pytest.approx(1 / Actor.RESIZE_SCALE_LIMIT)

    def test_resizing_starts_the_cooldowns(self, resizer: Actor) -> None:
        resizer.grow()
        assert resizer.cooldowns["resize"] == Actor.RESIZE_DELAY
        assert resizer.cooldowns["resize_delay"] == Actor.RESIZE_DELAY

    def test_growing_scales_attack_damage(self, resizer: Actor) -> None:
        before = resizer.attack_damage
        resizer.grow()
        assert resizer.attack_damage == before * Actor.RESIZE_SCALE_LIMIT

    def test_resizing_is_refused_without_the_ability(self, actor: Actor) -> None:
        actor.grow()
        assert actor.size_target == 1.0

    def test_resizing_is_refused_while_on_cooldown(self, resizer: Actor) -> None:
        resizer.cooldowns["resize"] = 1.0
        resizer.grow()
        assert resizer.size_target == 1.0

    def test_resizing_is_refused_when_dead(self, resizer: Actor) -> None:
        resizer.hp = 0
        resizer.grow()
        assert resizer.size_target == 1.0

    def test_resizing_to_the_current_size_is_a_no_op(self, resizer: Actor) -> None:
        before = resizer.attack_damage
        resizer.resize(1.0)
        assert resizer.attack_damage == before
        assert resizer.cooldowns["resize"] == 0.0


# --------------------------------------------------------------------------- #
# shooting
# --------------------------------------------------------------------------- #
class TestShootAtTarget:
    def test_launches_a_projectile_and_starts_the_cooldown(self, actor: Actor) -> None:
        actor.shoot_at_target((actor.rect.centerx + 300, actor.rect.centery + 300))
        assert len(actor.active_projectiles) == 1
        assert actor.is_attacking is True
        assert actor.cooldowns["launch_projectile"] == Actor.LAUNCH_PROJECTILE_COOLDOWN

    def test_the_shot_is_flattened_to_the_horizontal(self, actor: Actor) -> None:
        # Aim is taken as (target_x, own centery): actors shoot straight along the floor.
        actor.shoot_at_target((actor.rect.centerx + 300, actor.rect.centery + 300))
        projectile = actor.active_projectiles[0]
        assert projectile.target is not None
        assert projectile.target[1] == pytest.approx(actor.rect.centery, abs = 1)

    def test_a_second_shot_is_refused_while_on_cooldown(self, actor: Actor) -> None:
        actor.shoot_at_target((actor.rect.centerx + 300, actor.rect.centery))
        actor.shoot_at_target((actor.rect.centerx + 300, actor.rect.centery))
        assert len(actor.active_projectiles) == 1

    def test_a_dead_actor_cannot_shoot(self, actor: Actor) -> None:
        actor.hp = 0
        actor.shoot_at_target((0, 0))
        assert actor.active_projectiles == []

    def test_projectiles_are_numbered_for_the_save_file(self, actor: Actor) -> None:
        actor.shoot_at_target((actor.rect.centerx + 300, actor.rect.centery))
        assert "projectile #1" in actor.active_projectiles[0].name


# --------------------------------------------------------------------------- #
# save / load
# --------------------------------------------------------------------------- #
class TestSaveLoad:
    def test_saves_position_cooldowns_size_and_projectiles(self, actor: Actor) -> None:
        actor.shoot_at_target((actor.rect.centerx + 300, actor.rect.centery))
        payload = actor.save()[actor.name]
        assert payload["cached x y"] == (actor.cached_x, actor.cached_y)
        assert payload["size"] == actor.size
        assert len(payload["projectiles"]) == 1

    def test_load_restores_position_and_size(self, actor: Actor) -> None:
        actor.load({
            "cached x y": (321, 123),
            "cooldowns":  dict(actor.cooldowns),
            "hp":         55,
            "size":       1.5,
            "size_target": 1.5,
            "projectiles": [],
        })
        assert actor.rect.topleft == (321, 123)
        assert (actor.cached_x, actor.cached_y) == (321, 123)
        assert actor.hp == 55
        assert actor.size == 1.5

    def test_load_rehydrates_projectiles(self, actor: Actor) -> None:
        actor.shoot_at_target((actor.rect.centerx + 300, actor.rect.centery))
        payload = actor.save()[actor.name]
        actor.active_projectiles.clear()

        actor.load(payload)
        assert len(actor.active_projectiles) == 1
        assert isinstance(actor.active_projectiles[0], Projectile)

    def test_a_round_trip_preserves_the_cooldown_dict(self, actor: Actor) -> None:
        actor.cooldowns["get_hit"] = 0.4
        actor.cache()
        payload = actor.save()[actor.name]
        fresh_cooldowns = dict(payload["cooldowns"])
        actor.cooldowns = {}
        actor.load(payload)
        assert actor.cooldowns == fresh_cooldowns


# --------------------------------------------------------------------------- #
# animation state machine
# --------------------------------------------------------------------------- #
class TestUpdateState:
    def test_idle_by_default(self, actor: Actor) -> None:
        actor.update_state()
        assert actor.state is MovementState.IDLE

    def test_horizontal_intent_becomes_run(self, actor: Actor) -> None:
        actor.should_move_horiz = True
        actor.update_state()
        assert actor.state is MovementState.RUN

    def test_crouching_while_moving_becomes_crouch(self, actor: Actor) -> None:
        actor.should_move_horiz = True
        actor.is_crouching = True
        actor.update_state()
        assert actor.state is MovementState.CROUCH

    def test_crouching_while_still_becomes_idle_crouch(self, actor: Actor) -> None:
        actor.is_crouching = True
        actor.update_state()
        assert actor.state is MovementState.IDLE_CROUCH

    def test_rising_becomes_jump(self, actor: Actor) -> None:
        actor.should_move_vert = True
        actor.y_vel = -200
        actor.update_state()
        assert actor.state is MovementState.JUMP

    def test_a_second_jump_becomes_double_jump(self, actor: Actor) -> None:
        actor.should_move_vert = True
        actor.y_vel = -200
        actor.jump_count = 2
        actor.update_state()
        assert actor.state is MovementState.DOUBLE_JUMP

    def test_falling_fast_enough_becomes_fall(self, actor: Actor) -> None:
        actor.should_move_vert = True
        actor.y_vel = Actor.MIN_FALL_VEL + 1
        actor.update_state()
        assert actor.state is MovementState.FALL

    def test_drifting_below_the_fall_threshold_stays_idle(self, actor: Actor) -> None:
        actor.should_move_vert = True
        actor.y_vel = Actor.MIN_FALL_VEL - 1
        actor.update_state()
        assert actor.state is MovementState.IDLE

    def test_wall_jumping_takes_priority_over_falling(self, actor: Actor) -> None:
        actor.abilities["can_wall_jump"] = True
        actor.is_wall_jumping  = True
        actor.should_move_vert = True
        actor.update_state()
        assert actor.state is MovementState.WALL_JUMP

    def test_attacking_selects_the_attack_variant(self, actor: Actor) -> None:
        actor.should_move_horiz = True
        actor.is_attacking = True
        actor.update_state()
        assert actor.state is MovementState.RUN_ATTACK

    def test_the_hit_animation_holds_until_the_cooldown_expires(self, actor: Actor) -> None:
        actor.cooldowns["get_hit"] = 0.5
        actor.should_move_horiz = True
        actor.update_state()
        assert actor.state is MovementState.HIT

    def test_teleporting_takes_priority_over_movement(self, actor: Actor) -> None:
        actor.teleport_distance = 50
        actor.should_move_horiz = True
        actor.update_state()
        assert actor.state is MovementState.TELEPORT

    def test_resizing_takes_priority_over_everything_but_death(self, actor: Actor) -> None:
        actor.size_target = 1.5
        actor.cooldowns["get_hit"] = 1.0
        actor.update_state()
        assert actor.state is MovementState.RESIZE

    def test_death_wins_outright(self, mortal: Actor) -> None:
        mortal.hp = 0
        mortal.cooldowns["dead"] = 1.0
        mortal.size_target = 1.5
        mortal.update_state()
        assert mortal.state is MovementState.DEAD

    def test_state_changed_reports_transitions_only(self, actor: Actor) -> None:
        actor.should_move_horiz = True
        actor.update_state()
        assert actor.state_changed is True
        actor.update_state()
        assert actor.state_changed is False

    def test_entering_a_new_state_resets_the_animation_counter(self, actor: Actor) -> None:
        actor.animation_count = 10
        actor.should_move_horiz = True
        actor.update_state()
        assert actor.animation_count == 0

    def test_a_state_with_no_sprite_sheet_is_rejected(self, actor: Actor) -> None:
        """The final guard in update_state keeps the actor on a state it can draw."""
        del actor.sprites["RUN_RIGHT"]
        actor.should_move_horiz = True
        actor.update_state()
        assert actor.state is MovementState.IDLE

    def test_an_animated_attack_walks_wind_up_to_wind_down(self, actor: Actor) -> None:
        actor.is_animated_attack = True
        actor.is_attacking       = True

        actor.update_state()
        assert actor.state is MovementState.WIND_UP

        actor.is_final_anim_frame = True
        actor.update_state()
        assert actor.state is MovementState.ATTACK_ANIM

        actor.update_state()
        assert actor.state is MovementState.WIND_DOWN

        actor.update_state()
        assert actor.is_attacking is False
        assert actor.state is MovementState.IDLE


class TestUpdateSprite:
    def test_selects_the_frame_from_the_animation_counter(self, actor: Actor) -> None:
        actor.animation_count = 0
        assert actor.update_sprite() == 0
        actor.animation_count = Actor.ANIMATION_DELAY
        assert actor.update_sprite() == 1

    def test_the_animation_wraps(self, actor: Actor) -> None:
        frames = len(actor.sprites["IDLE_RIGHT"])
        actor.animation_count = Actor.ANIMATION_DELAY * frames
        assert actor.update_sprite() == 0

    def test_the_last_frame_is_flagged(self, actor: Actor) -> None:
        frames = len(actor.sprites["IDLE_RIGHT"])
        actor.animation_count = Actor.ANIMATION_DELAY * (frames - 1)
        actor.update_sprite()
        assert actor.is_final_anim_frame is True

    def test_a_resized_actor_gets_a_scaled_sprite(self, actor: Actor) -> None:
        actor.update_sprite()
        assert actor.sprite is not None
        base = actor.sprite.get_width()
        actor.size = 2.0
        actor.update_sprite()
        assert actor.sprite is not None
        assert actor.sprite.get_width() > base

    def test_the_facing_direction_selects_the_sheet(self, actor: Actor) -> None:
        actor.facing = MovementDirection.LEFT
        actor.update_sprite()
        assert actor.sprite is actor.sprites["IDLE_LEFT"][0]

    def test_update_geo_resyncs_the_rect_and_mask_to_the_sprite(self, actor: Actor) -> None:
        actor.size = 2.0
        actor.update_sprite()
        actor.update_geo()
        assert actor.sprite is not None and actor.mask is not None
        assert actor.rect.size == actor.sprite.get_size()
        assert actor.mask.get_size() == actor.sprite.get_size()


# --------------------------------------------------------------------------- #
# death, walls and standing (driven through the real loop against real blocks)
# --------------------------------------------------------------------------- #
FPS = 150


def _stand_on(player, block) -> None:
    player.rect.bottom = block.rect.top
    player.y_vel       = 0.0


def _frames(player, n: int, hold = None) -> list[tuple[int, int]]:
    positions = []
    for _ in range(n):
        if hold == "right":
            player.move_right()
        elif hold == "left":
            player.move_left()
        player.loop(1 / FPS)
        positions.append(player.rect.topleft)
    return positions


class TestDeath:
    def test_a_dead_player_holding_a_direction_does_not_move(self, player, floor) -> None:
        _stand_on(player, floor[1])
        _frames(player, 30, hold = "right")              # running when killed
        player.hp = 0
        player.die()
        x = player.rect.x
        _frames(player, FPS, hold = "right")             # key still held
        assert player.rect.x == x
        assert player.state == MovementState.DEAD

    def test_a_dead_player_is_not_shoved(self, player, floor) -> None:
        _stand_on(player, floor[1])
        player.hp, player.push_x = 0, 300.0
        x = player.rect.x
        _frames(player, 30)
        assert player.rect.x == x

    def test_a_dead_actor_does_not_heal(self, actor: Actor) -> None:
        # Fall-damage deaths set no heal delay, so a healer used to revive with a sliver of hp the next frame.
        actor.abilities["can_heal"] = True
        actor.cooldowns["heal"]     = 0
        actor.hp                    = 0
        actor.loop(1.0)
        assert actor.hp == 0

    def test_a_queued_teleport_does_not_fire_after_death(self, player, floor) -> None:
        _stand_on(player, floor[1])
        player.teleport_distance = 150
        player.hp = 0
        x = player.rect.x
        _frames(player, 5)
        assert player.teleport_distance == 0
        assert player.rect.x == x


class TestWallClimbing:
    @pytest.fixture
    def tall_wall(self, make_block, floor, level):
        bottom = len(level.static_blocks) - 2
        blocks = [make_block(col = 5, row = r, is_stacked = r != 0) for r in range(0, bottom + 1)]
        return blocks

    @staticmethod
    def _climb(player, release_frames: int, seconds: float = 3.0) -> int:
        """Climb by wall-jumping; after each push-off let go for release_frames, then hold toward the wall."""
        player.abilities["can_wall_jump"] = True
        start, best, since_push, started = player.rect.bottom, player.rect.bottom, 999, False
        for i in range(int(FPS * seconds)):
            if since_push < release_frames:
                player.stop()
            else:
                player.move_right()
            if not started and i > 30 and player.jump_count == 0:
                player.jump(); started = True
            if player.is_wall_jumping:
                player.jump(); since_push = 0
            since_push += 1
            player.loop(1 / FPS)
            best = min(best, player.rect.bottom)
        return start - best

    def test_hugging_the_wall_does_not_climb_it(self, player, floor, tall_wall, level) -> None:
        player.rect.bottom, player.rect.x = floor[3].rect.top, 3 * level.block_size
        assert self._climb(player, release_frames = 0) < 3 * level.block_size

    def test_letting_the_shove_carry_you_out_then_returning_climbs_it(self, player, floor, tall_wall,
                                                                     level) -> None:
        player.rect.bottom, player.rect.x = floor[3].rect.top, 3 * level.block_size
        assert self._climb(player, release_frames = 20) > 4 * level.block_size


class TestWallContact:
    """Clinging needs the lower half of the body against a wall, judged by rects rather than sprite masks."""

    @staticmethod
    def _cling_to(player, block, side = "left") -> None:
        player.abilities["can_wall_jump"] = True
        inset = player.rect.width // 5
        if side == "left":                               # player on the block's left, holding right
            player.rect.right = block.rect.left + inset
            player.direction  = MovementDirection.RIGHT
        else:
            player.rect.left = block.rect.right - inset
            player.direction = MovementDirection.LEFT
        player.rect.top, player.y_vel, player.jump_count = block.rect.top, 0.0, 1

    def test_only_the_lower_half_of_the_body_counts(self, player, make_block) -> None:
        block = make_block(col = 5, row = 2)
        self._cling_to(player, block)
        assert player.touching_wall(player.rect, MovementDirection.RIGHT)
        player.rect.top = block.rect.bottom - player.rect.height // 2 + 1     # only the head beside it
        assert not player.touching_wall(player.rect, MovementDirection.RIGHT)
        assert not player.touching_wall(player.rect.move(0, -40), MovementDirection.LEFT)  # wrong side

    def test_sliding_off_the_end_of_a_wall_lets_go_as_the_lower_half_clears_it(self, player, make_block) -> None:
        block = make_block(col = 5, row = 2)
        self._cling_to(player, block)
        released_at = None
        for _ in range(FPS * 2):
            player.move_right()
            player.loop(1 / FPS)
            if player.is_wall_jumping and released_at is None:
                continue
            if released_at is None:
                released_at = player.rect.centery - block.rect.bottom
                break
        assert released_at is not None
        assert 0 <= released_at <= 4                     # used to hang on until fully below the block (+33)

    def test_a_wall_that_drifts_a_few_pixels_away_is_held_for_the_grace(self, player, make_block) -> None:
        block = make_block(col = 5, row = 2)
        self._cling_to(player, block)
        player.is_wall_jumping, player.wall_side = True, MovementDirection.RIGHT
        player.cooldowns["wall_contact"] = Actor.WALL_CONTACT_GRACE
        # Clear of the block's rect (an overlapping actor is snapped back against it) and out of reach, but near.
        player.rect.right = block.rect.left - 2
        gap = block.rect.left - (player.rect.right - player.rect.width // 5)
        assert Actor.WALL_CONTACT_REACH < gap <= Actor.WALL_CONTACT_NEAR
        player.get_collisions()
        assert player.is_wall_jumping
        player.cooldowns["wall_contact"] = 0.0           # grace used up
        player.get_collisions()
        assert player.is_wall_jumping is False

    def test_a_wall_that_is_gone_is_let_go_of_at_once(self, player, make_block) -> None:
        block = make_block(col = 5, row = 2)
        self._cling_to(player, block)
        player.is_wall_jumping, player.wall_side = True, MovementDirection.RIGHT
        player.cooldowns["wall_contact"] = Actor.WALL_CONTACT_GRACE
        player.rect.x -= Actor.WALL_CONTACT_NEAR + 4
        player.get_collisions()
        assert player.is_wall_jumping is False

    def test_clinging_to_a_moving_block_does_not_depend_on_the_sprite_mask(
            self, player, level, controller, image_master, block_audios, monkeypatch) -> None:
        # The cling frames' pixels can miss the overlap that the collision code allows, so the mask test failed,
        # the player dropped to FALL, the fall sprite collided again, and the state flickered (moving blocks only:
        # beside a static wall a grid check hid it).
        here = PathPoint(4 * level.block_size, 2 * level.block_size)
        block = MovingBlock(level, controller, here.x, here.y, level.block_size, 3 * level.block_size,
                            image_master, block_audios, False, speed = 200, path = [here])
        level.blocks.append(block)
        level.dynamic_blocks.append(block)
        self._cling_to(player, block)
        player.is_wall_jumping, player.wall_side = True, MovementDirection.RIGHT
        monkeypatch.setattr(pygame.sprite, "collide_mask", lambda a, b: None)
        for _ in range(20):
            player.move_right()
            player.loop(1 / FPS)
            assert player.is_wall_jumping


def _squish_frame(player) -> tuple[dict, pygame.Surface, tuple[int, int]]:
    """The player's squish record and its drawn frame (image, position) as things stand."""
    squish = player.squish
    assert squish is not None
    frame = player.squished_sprite()
    assert frame is not None
    image, position = frame
    return squish, image, position


def _flat_size(squish: dict, room: float = 0.0) -> tuple[int, int]:
    """The (width, height) a finished squish draws its sprite at, from the tuning constants (whatever they're set
    to): crushed to SQUISH_SCALE, or to the `room` the block left if that's more, and bulged to match."""
    extent   = squish["extent"]
    flattest = Actor.SQUISH_SCALE * extent
    crushed  = min((room if room > flattest else flattest) / extent, 1.0)
    progress = (1 - crushed) / (1 - Actor.SQUISH_SCALE) if Actor.SQUISH_SCALE < 1 else 1.0
    bulge    = Actor.SQUISH_BULGE_THIN if squish["axis"] == "x" else Actor.SQUISH_BULGE_FLAT
    bulged   = 1 + (bulge - 1) * progress
    width, height = squish["sprite"].get_size()
    scale_x, scale_y = (crushed, bulged) if squish["axis"] == "x" else (bulged, crushed)
    return max(1, round(width * scale_x)), max(1, round(height * scale_y))   # never drawn smaller than 1 px


class TestSquish:
    """A moving block that leaves the player buried in a solid kills them, after a short nudge out is tried."""

    @pytest.fixture
    def make_mover(self, level, controller, image_master, block_audios):
        def _make(start: tuple[int, int], end: tuple[int, int]) -> MovingBlock:
            block = MovingBlock(level, controller, start[0], start[1], level.block_size, level.block_size,
                                image_master, block_audios, False, speed = 200,
                                path = [PathPoint(*start), PathPoint(*end)])
            block.patrol_path_index = 1
            level.blocks.append(block)
            level.dynamic_blocks.append(block)
            return block
        return _make

    @staticmethod
    def _run(player, mover, seconds: float, hold = None, until_squished: bool = False) -> None:
        """Run the world until the crush is over (or, with `until_squished`, until it begins)."""
        for _ in range(int(FPS * seconds)):
            if hold and player.hp > 0:
                hold()
            player.loop(1 / FPS)
            mover.patrol(1 / FPS)
            mover.loop(1 / FPS)
            if player.squish is not None and (until_squished or player.squish["done"]):
                break

    @staticmethod
    def _pinned_against_wall(player, make_block, make_mover, level, gap: int):
        """The player clings to a block moving right, towards a wall that it stops `gap` px short of."""
        wall  = make_block(col = 6, row = 2)
        size  = level.block_size
        mover = make_mover((wall.rect.left - size - gap - 40, 2 * size), (wall.rect.left - size - gap, 2 * size))
        player.abilities["can_wall_jump"] = True
        player.rect.left, player.rect.top = mover.rect.right - player.rect.width // 5, mover.rect.top
        player.direction = player.facing = MovementDirection.LEFT
        player.y_vel, player.jump_count = 0.0, 1
        return wall, mover

    def test_a_block_pushing_the_player_into_a_wall_squishes_them(self, player, make_block, make_mover,
                                                                  level) -> None:
        wall, mover = self._pinned_against_wall(player, make_block, make_mover, level, gap = 5)
        self._run(player, mover, 1.0, hold = player.move_left)
        assert player.hp <= 0
        assert player.rect.right - player.rect.width // 5 - wall.rect.left <= Actor.SQUISH_TOLERANCE + 2  # not shoved through

    def test_a_gap_wider_than_the_body_is_safe(self, player, make_block, make_mover, level) -> None:
        wall, mover = self._pinned_against_wall(player, make_block, make_mover, level, gap = 60)
        self._run(player, mover, 1.0, hold = player.move_left)
        assert player.hp > 0

    def test_a_lift_carrying_the_player_into_a_ceiling_squishes_them(self, player, make_block, make_mover,
                                                                     level) -> None:
        make_block(col = 4, row = 1)
        size  = level.block_size
        mover = make_mover((4 * size, 5 * size), (4 * size, 2 * size))
        player.rect.bottom, player.rect.centerx = mover.rect.top, mover.rect.centerx
        self._run(player, mover, 2.5)
        assert player.hp <= 0

    def test_a_shallow_crush_from_the_side_is_nudged_down(self, player, make_block, make_mover, level) -> None:
        wall  = make_block(col = 6, row = 1)
        size  = level.block_size
        mover = make_mover((wall.rect.left - size + 10, 2 * size), (wall.rect.left, 2 * size))
        mover.x_vel = 200.0                              # pushing right, into the wall above
        player.rect.left = mover.rect.right - player.rect.width // 5
        player.rect.top  = wall.rect.bottom - 8          # body 8 px up into the wall's underside
        player.get_collisions()
        assert player.hp > 0
        assert player.rect.top == wall.rect.bottom       # nudged straight down, just clear

    def test_a_shallow_crush_from_below_is_nudged_sideways(self, player, make_block, make_mover, level) -> None:
        ceiling = make_block(col = 4, row = 1)
        size    = level.block_size
        mover   = make_mover((5 * size, 2 * size), (5 * size, 0))
        mover.y_vel = -200.0                             # rising into the ceiling's corner
        player.rect.bottom = mover.rect.top                                       # level with the ceiling
        player.rect.left   = ceiling.rect.right - player.rect.width // 5 - 6      # body 6 px under the ceiling
        player.facing      = MovementDirection.RIGHT
        player.get_collisions()
        assert player.hp > 0
        assert player.rect.left + player.rect.width // 5 == ceiling.rect.right   # nudged right, just clear

    @pytest.mark.parametrize("push, facing, first", [
        ((200.0, 0.0), MovementDirection.RIGHT, (0, 1)),     # pushed sideways: down first
        ((0.0, -200.0), MovementDirection.RIGHT, (1, 0)),    # carried up: the facing direction first
        ((0.0, -200.0), MovementDirection.LEFT, (-1, 0)),
    ])
    def test_nudges_prefer_down_then_the_facing_direction(self, player, make_block, make_mover, level, monkeypatch,
                                                          push, facing, first) -> None:
        mover = make_mover((0, 0), (0, 0))
        mover.x_vel, mover.y_vel = push
        player.rect.topleft = (mover.rect.right - player.rect.width // 5, 0)
        player.facing       = facing
        tried = []
        def fake_crush(rect, *_args, **_kwargs):
            if rect.topleft == player.rect.topleft:
                return pygame.Rect(0, 0, 10, 10)        # crushed where it stands
            tried.append((rect.x - player.rect.x, rect.y - player.rect.y))
            return None                                  # any nudge frees it
        # noinspection PyUnresolvedReferences
        monkeypatch.setattr(player, "__crush__", fake_crush)
        player.__resolve_squish__(player.rect.copy())
        assert tried[0] == first

    def test_a_squished_player_freezes_and_respawns_sooner(self, player, make_block, make_mover, level) -> None:
        wall, mover = self._pinned_against_wall(player, make_block, make_mover, level, gap = 5)
        self._run(player, mover, 1.0, hold = player.move_left)
        assert player.squish is not None and player.squish["axis"] == "x"
        assert player.cooldowns["dead"] == pytest.approx(Actor.SQUISH_DEATH_TIME, abs = 2 / FPS)
        where, state = player.rect.topleft, player.state
        frames = int(FPS * Actor.SQUISH_DEATH_TIME / 2)  # partway through the respawn countdown
        for _ in range(frames):                          # no falling, no death animation
            player.loop(1 / FPS)
        assert player.rect.topleft == where and player.state == state
        assert player.cooldowns["dead"] == pytest.approx(Actor.SQUISH_DEATH_TIME - frames / FPS, abs = 2 / FPS)

    def test_carried_into_a_wall_flattens_onto_the_carrying_block(self, player, make_block, make_mover,
                                                                  level) -> None:
        wall, mover = self._pinned_against_wall(player, make_block, make_mover, level, gap = 5)
        self._run(player, mover, 1.0, hold = player.move_left)
        squish, image, (x, y) = _squish_frame(player)
        sprite = squish["sprite"]
        assert image.get_size() == _flat_size(squish, room = 5)       # the block stopped 5 px short of the wall
        assert squish["anchor"] is mover                 # clinging to the block that carried them into the wall
        assert x + image.get_bounding_rect().left == pytest.approx(mover.rect.right, abs = 2)
        # Stretched evenly up and down from the middle of the body, not upward from the feet.
        rect, seen, grown = squish["rect"], sprite.get_bounding_rect(), image.get_bounding_rect()
        assert y + grown.centery == pytest.approx(rect.y + seen.centery, abs = 2)

    def test_clinging_to_a_wall_flattens_into_the_wall(self, player, make_block, make_mover, level) -> None:
        wall  = make_block(col = 6, row = 2)
        size  = level.block_size
        player.abilities["can_wall_jump"] = True
        player.rect.right, player.rect.top = wall.rect.left + player.rect.width // 5, wall.rect.top
        player.direction = player.facing = MovementDirection.RIGHT
        player.is_wall_jumping, player.wall_side, player.y_vel = True, MovementDirection.RIGHT, 0.0
        body_left = player.rect.left + player.rect.width // 5
        mover = make_mover((body_left - size - 20, 2 * size), (wall.rect.left - size - 5, 2 * size))
        self._run(player, mover, 1.0, hold = player.move_right)
        squish, image, (x, _) = _squish_frame(player)
        assert squish["anchor"] is wall
        assert x + image.get_bounding_rect().right == pytest.approx(wall.rect.left, abs = 2)

    def test_something_landing_on_the_head_flattens_them_into_the_floor(self, player, floor, make_mover,
                                                                       level) -> None:
        size  = level.block_size
        ground = floor[2]
        player.rect.bottom, player.rect.centerx, player.y_vel = ground.rect.top, ground.rect.centerx, 0.0
        mover = make_mover((ground.rect.x, ground.rect.top - 3 * size), (ground.rect.x, ground.rect.top - size))
        self._run(player, mover, 2.5)
        squish, image, (x, y) = _squish_frame(player)
        assert squish["axis"] == "y" and squish["anchor"] is ground
        assert y + image.get_bounding_rect().bottom == pytest.approx(ground.rect.top, abs = 2)   # not up into the block
        sprite, rect = squish["sprite"], squish["rect"]
        assert image.get_size() == _flat_size(squish)
        # Spread evenly left and right from the middle of the body.
        assert x + image.get_bounding_rect().centerx == pytest.approx(rect.x + sprite.get_bounding_rect().centerx, abs = 2)

    def test_pushed_up_into_a_ceiling_flattens_onto_the_lift_and_rides_it(self, player, make_block, make_mover,
                                                                          level) -> None:
        make_block(col = 4, row = 1)                     # the ceiling
        size    = level.block_size
        mover   = make_mover((4 * size, 5 * size), (4 * size, 2 * size))
        player.rect.bottom, player.rect.centerx = mover.rect.top, mover.rect.centerx
        self._run(player, mover, 2.5)
        squish, image, (_, y) = _squish_frame(player)
        assert squish["axis"] == "y"
        assert image.get_size() == _flat_size(squish)
        assert squish["anchor"] is mover
        assert y + image.get_bounding_rect().bottom == pytest.approx(mover.rect.top, abs = 2)
        mover.rect.y -= 10                               # the lift keeps going: the squished sprite goes with it
        _, _, (_, y2) = _squish_frame(player)
        assert y2 == y - 10

    @staticmethod
    def _lift_into_ceiling(player, make_block, make_mover, level, room: int = 0):
        """The player rides a lift up into a ceiling; the lift stops `room` px short of it."""
        ceiling = make_block(col = 4, row = 1)
        size    = level.block_size
        mover   = make_mover((4 * size, 5 * size), (4 * size, ceiling.rect.bottom + room))
        player.rect.bottom, player.rect.centerx = mover.rect.top, mover.rect.centerx
        return ceiling, mover

    def test_the_body_flattens_at_the_blocks_speed_and_is_flattest_as_it_stops(self, player, make_block,
                                                                                make_mover, level) -> None:
        ceiling, mover = self._lift_into_ceiling(player, make_block, make_mover, level)
        self._run(player, mover, 2.5, until_squished = True)
        squish = player.squish
        assert squish is not None and not squish["done"]
        first   = _squish_frame(player)[1].get_height()
        assert first > _flat_size(squish)[1]                          # not flattened all at once
        heights = [first]
        while not squish["done"]:
            assert player.cooldowns["dead"] == pytest.approx(Actor.SQUISH_DEATH_TIME)   # no respawn yet
            player.loop(1 / FPS)
            mover.patrol(1 / FPS)
            mover.loop(1 / FPS)
            heights.append(_squish_frame(player)[1].get_height())
            assert squish["time"] < 1.0
        assert heights == sorted(heights, reverse = True)            # only ever flatter
        assert len(set(heights)) > 3                                  # a gradual squeeze, not a jump
        assert heights[-1] == _flat_size(squish)[1]
        assert mover.rect.top == ceiling.rect.bottom                  # the lift had arrived by the time they died
        player.loop(1 / FPS)
        assert player.cooldowns["dead"] < Actor.SQUISH_DEATH_TIME     # and now the respawn countdown runs

    def test_a_block_that_stops_with_room_left_squeezes_them_only_that_far(self, player, make_block, make_mover,
                                                                           level) -> None:
        tall = player.sprite.get_bounding_rect().height if player.sprite else player.rect.height
        room = int(tall * 0.6)
        ceiling, mover = self._lift_into_ceiling(player, make_block, make_mover, level, room = room)
        self._run(player, mover, 2.5)
        squish, image, (_, y) = _squish_frame(player)
        assert squish["done"]
        visible = image.get_bounding_rect()
        assert visible.height == pytest.approx(room, abs = 2)         # filling the gap the lift left
        assert y + visible.top == pytest.approx(ceiling.rect.bottom, abs = 2)

    def test_a_lift_sliding_past_a_ceiling_kills_when_the_gap_closes_not_when_it_stops(self, player, make_block,
                                                                                        make_mover, level) -> None:
        # Half on a lift that rises past the edge of a ceiling (it doesn't collide with the ceiling and keeps going).
        ceiling = make_block(col = 4, row = 1)
        size    = level.block_size
        mover   = make_mover((5 * size, 5 * size), (5 * size, 0))
        player.rect.bottom, player.rect.centerx = mover.rect.top, mover.rect.left
        self._run(player, mover, 2.5)
        squish, image, _ = _squish_frame(player)
        assert squish["done"] and squish["opposite"] is ceiling and squish["anchor"] is mover
        assert mover.rect.top <= ceiling.rect.bottom + 2           # the gap had closed...
        assert mover.rect.top > 0                                    # ...while the lift was still on its way up
        assert image.get_size() == _flat_size(squish)                # fully flat by then

    def test_a_crush_that_never_ends_still_kills(self, player, make_block, make_mover, level) -> None:
        ceiling, mover = self._lift_into_ceiling(player, make_block, make_mover, level)
        self._run(player, mover, 2.5, until_squished = True)
        mover.is_enabled, mover.hold = True, False
        for _ in range(int(FPS * (Actor.SQUISH_MAX_TIME + 0.5))):
            mover.y_vel = -1.0                            # creeping forever without getting anywhere
            player.loop(1 / FPS)
        assert player.squish is not None and player.squish["done"]

    def test_respawning_clears_the_squish(self, player, make_block, make_mover, level, monkeypatch) -> None:
        monkeypatch.setattr("Player.display_text", lambda *args, **kwargs: None)
        wall, mover = self._pinned_against_wall(player, make_block, make_mover, level, gap = 5)
        self._run(player, mover, 1.0, hold = player.move_left)
        player.revert()
        assert player.squish is None and player.hp > 0

    def test_overlapping_a_wall_without_a_moving_block_is_left_alone(self, player, make_block) -> None:
        wall = make_block(col = 5, row = 2)
        player.rect.center = wall.rect.midleft           # e.g. growing beside a wall
        player.__resolve_squish__(player.rect)
        assert player.hp > 0


class TestWalls:
    @pytest.fixture
    def wall(self, make_block, floor, level):
        row = len(level.static_blocks) - 2               # sitting on the floor
        return make_block(col = 4, row = row)

    def test_pushing_into_a_wall_does_not_move_or_build_speed(self, player, floor, wall) -> None:
        _stand_on(player, floor[2])
        _frames(player, FPS, hold = "right")             # walk up to the wall and keep pushing
        positions = _frames(player, FPS // 2, hold = "right")
        assert len(set(positions)) == 1                  # no creeping into the wall and being snapped back
        assert player.x_accel_time == 0.0
        assert player.x_vel == 0.0

    def test_walking_away_from_a_wall_is_not_blocked(self, player, floor, wall) -> None:
        _stand_on(player, floor[2])
        _frames(player, FPS, hold = "right")
        x = player.rect.x
        _frames(player, 20, hold = "left")
        assert player.rect.x < x

    def test_an_actor_centred_on_a_block_stands_perfectly_still(self, player, floor) -> None:
        # The grounded check used to skip an exactly-centred actor, leaving gravity to sink it 1px and re-land.
        _stand_on(player, floor[2])
        player.rect.centerx = floor[2].rect.centerx
        positions = _frames(player, 60)
        assert len(set(positions)) == 1
        assert player.y_vel == 0.0


# --------------------------------------------------------------------------- #
# loop
# --------------------------------------------------------------------------- #
class TestLoop:
    def test_a_pathless_non_player_actor_does_not_move_itself(self, actor: Actor) -> None:
        # Only the player and actors with a patrol path run the physics block.
        before = actor.rect.topleft
        actor.loop(0.1)
        assert actor.rect.topleft == before

    def test_healing_ticks_up_when_the_ability_is_on_and_the_delay_has_passed(
            self, actor: Actor) -> None:
        actor.abilities["can_heal"] = True
        actor.hp = 50
        actor.cooldowns["heal"] = 0
        actor.loop(1.0)
        assert actor.hp > 50

    def test_healing_waits_for_the_delay(self, actor: Actor) -> None:
        actor.abilities["can_heal"] = True
        actor.hp = 50
        actor.cooldowns["heal"] = 5.0
        actor.loop(0.1)
        assert actor.hp == 50

    def test_healing_stops_at_full_health(self, actor: Actor) -> None:
        actor.abilities["can_heal"] = True
        actor.cooldowns["heal"] = 0
        actor.loop(100.0)
        assert actor.hp == actor.max_hp

    def test_spent_projectiles_are_dropped(self, actor: Actor) -> None:
        actor.shoot_at_target((actor.rect.centerx + 300, actor.rect.centery))
        actor.active_projectiles[0].hp = 0
        actor.loop(0.016)
        assert actor.active_projectiles == []

    def test_live_projectiles_are_advanced(self, actor: Actor) -> None:
        actor.shoot_at_target((actor.rect.centerx + 300, actor.rect.centery))
        projectile = actor.active_projectiles[0]
        before = projectile.rect.centerx
        actor.loop(0.05)
        assert projectile.rect.centerx != before

    def test_gravity_accumulates_for_an_actor_that_runs_the_physics_block(
            self, player) -> None:
        player.loop(0.1)
        assert player.y_vel > 0

    def test_the_animation_counter_advances_with_real_frame_times(self,
                                                                  actor: Actor) -> None:
        actor.animation_count = 0
        for _ in range(100):
            actor.loop(1 / 150)
        assert actor.animation_count == pytest.approx(100 / 150)

    def test_the_counter_crosses_a_frame_boundary_at_the_animation_delay(
            self, actor: Actor) -> None:
        # ANIMATION_DELAY seconds of frames is exactly one animation frame.
        actor.animation_count = 0
        assert actor.update_sprite() == 0
        for _ in range(int(Actor.ANIMATION_DELAY * 150) + 1):
            actor.loop(1 / 150)
        assert actor.update_sprite() == 1


class TestDraw:
    def test_draws_the_sprite_at_the_camera_offset(self, actor: Actor,
                                                   surface: pygame.Surface) -> None:
        actor.rect.topleft = (100, 100)
        actor.draw(surface, 100, 100, actor.controller.master_volume)
        assert surface.get_at((2, 2)).a > 0

    def test_off_screen_actors_are_culled(self, actor: Actor,
                                          surface: pygame.Surface) -> None:
        actor.rect.topleft = (-5000, -5000)
        actor.draw(surface, 0, 0, actor.controller.master_volume)
        assert surface.get_at((0, 0)) == pygame.Color(0, 0, 0, 0)

    def test_projectiles_are_drawn_with_their_owner(self, actor: Actor,
                                                    surface: pygame.Surface) -> None:
        actor.shoot_at_target((actor.rect.centerx + 300, actor.rect.centery))
        drawn: list[str] = []
        actor.active_projectiles[0].draw = lambda *a, **k: drawn.append("proj")  # type: ignore[method-assign]
        actor.draw(surface, 0, 0, actor.controller.master_volume)
        assert drawn == ["proj"]


def test_movement_state_str_is_the_name_used_for_sprite_lookups() -> None:
    # `f"{state}_{facing}"` is the sprite key, so this must stay the bare name.
    assert str(MovementState.DOUBLE_JUMP_ATTACK) == "DOUBLE_JUMP_ATTACK"
    assert math.isclose(Actor.ANIMATION_DELAY, 0.05)


# --------------------------------------------------------------------------- #
# hazards in the floor
# --------------------------------------------------------------------------- #
class TestFloorHazards:
    """A hazard set into the floor hurts whether the player lands on it or walks onto it."""

    @pytest.fixture
    def floor_hazard(self, level, floor, make_hazard):
        """Factory: replace floor block 4 with a hazard, its top level with the rest of the floor."""

        def _make(hit_sides: str = "U"):
            row = len(level.static_blocks) - 1
            level.static_blocks[row][4] = None
            hazard = make_hazard(col = 4, row = row, hit_sides = hit_sides)
            assert hazard.rect.top == floor[0].rect.top
            return hazard

        return _make

    @staticmethod
    def _walk_right_onto(player, hazard, floor) -> None:
        """Stand the player on floor block 2, then walk right until they are over the hazard's middle."""
        player.rect.bottom  = floor[2].rect.top
        player.rect.centerx = floor[2].rect.centerx
        for _ in range(10):
            player.loop(1 / 60)
        for _ in range(240):
            player.move_right()
            player.loop(1 / 60)
            if player.rect.centerx >= hazard.rect.centerx or player.hp < player.max_hp:
                break

    @staticmethod
    def _count_hits(player, monkeypatch) -> list:
        hits = []
        original = type(player).get_hit
        monkeypatch.setattr(type(player), "get_hit", lambda self, ent: hits.append(ent) or original(self, ent))
        return hits

    def test_walking_onto_a_floor_hazard_hurts(self, player, floor, floor_hazard) -> None:
        hazard = floor_hazard()
        self._walk_right_onto(player, hazard, floor)
        assert player.hp < player.max_hp
        assert player.rect.bottom == hazard.rect.top    # never sank into it: hurt from standing on it

    def test_landing_on_a_floor_hazard_hurts_once(self, player, floor, floor_hazard, monkeypatch) -> None:
        hazard = floor_hazard()
        hits = self._count_hits(player, monkeypatch)
        player.rect.bottom  = hazard.rect.top - 100
        player.rect.centerx = hazard.rect.centerx
        for _ in range(90):
            player.loop(1 / 60)
            if hits:
                break
        player.loop(1 / 60)
        assert hits == [hazard]

    def test_a_hazard_that_does_not_hurt_from_above_is_safe_to_walk_on(self, player, floor, floor_hazard) -> None:
        hazard = floor_hazard(hit_sides = "LRD")
        self._walk_right_onto(player, hazard, floor)
        assert player.rect.centerx >= hazard.rect.centerx
        assert player.hp == player.max_hp

    def test_standing_beside_a_floor_hazard_is_safe(self, player, floor, floor_hazard) -> None:
        hazard = floor_hazard()
        player.rect.bottom = floor[3].rect.top
        player.rect.right  = hazard.rect.left + player.rect.width // 4 - 1    # feet just short of its edge
        for _ in range(30):
            player.loop(1 / 60)
        assert player.hp == player.max_hp

    def test_resting_over_transparent_pixels_of_a_hazard_is_safe(self, player, floor, floor_hazard) -> None:
        hazard = floor_hazard()
        sprite = pygame.Surface(hazard.rect.size, pygame.SRCALPHA)
        sprite.fill((255, 0, 0, 255), pygame.Rect(0, 20, hazard.rect.width, hazard.rect.height - 20))    # top 20 px clear
        hazard.sprites = [sprite]
        hazard.update_sprite()
        hazard.update_geo()
        player.rect.bottom  = hazard.rect.top
        player.rect.centerx = hazard.rect.centerx
        player.get_collisions()
        assert hazard in player.ground_blocks
        assert player.hp == player.max_hp
