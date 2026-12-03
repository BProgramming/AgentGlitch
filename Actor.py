from __future__ import annotations
from typing import Any, TYPE_CHECKING
import math
import pygame
import random
from enum import Enum
from SimpleVFX.SimpleVFX import (
    VisualEffect,
    ImageDirection,
)

from Block import (
    Block,
    Hazard,
    MovableBlock,
    MovingBlock,
)
from Entity import Entity
from Helpers import (
    MovementDirection,
    load_sprite_sheets,
    set_sound_source,
    RUMBLE_EFFECT_DURATION,
    RUMBLE_EFFECT_LOW,
    RUMBLE_EFFECT_HIGH, PathPoint,
)
from Objective import Objective
from Projectile import Projectile

if TYPE_CHECKING:
    from Controller import Controller
    from Level import Level


class MovementState(Enum):
    IDLE               =  0
    RUN                =  1
    CROUCH             =  2
    JUMP               =  3
    DOUBLE_JUMP        =  4
    WALL_JUMP          =  5
    FALL               =  6
    HIT                =  7
    TELEPORT           =  8
    RESIZE             =  9
    SHOOT              = 10
    IDLE_ATTACK        = 11
    CROUCH_ATTACK      = 12
    RUN_ATTACK         = 13
    FALL_ATTACK        = 14
    JUMP_ATTACK        = 15
    DOUBLE_JUMP_ATTACK = 16
    WIND_UP            = 17
    ATTACK_ANIM        = 18
    WIND_DOWN          = 19
    IDLE_CROUCH        = 20
    IDLE_CROUCH_ATTACK = 21
    DEAD               = 22

    def __str__( # noqa
            self: MovementState,
    ) -> str:
        """Return the movement state's name."""
        return self.name


class Actor(Entity):
    SIZE:                  int = 64
    VELOCITY_TARGET:       int = 400
    VELOCITY_JUMP:         int = 500
    MIN_FALL_VEL:          int = 100
    MAX_SHOOT_DISTANCE:    int = 500
    HORIZ_PUSH_DECAY_RATE: int = 200
    # Wall-jump tuning: pushing off a wall throws the actor away from it, and that same wall can't be re-grabbed
    # for a moment, so climbing a single wall takes steering back in with the right timing rather than mashing.
    WALL_JUMP_PUSH:        float = 350.0   # px/s of outward shove on push-off
    WALL_JUMP_PUSH_TIME:   float = 0.25    # seconds for that shove to fade to nothing
    WALL_REGRAB_DELAY:     float = 0.30    # seconds before the wall just left can be grabbed again
    WALL_REGRAB_STRICT:    bool  = True    # touching that wall during the delay restarts it (no hugging the wall)
    ATTACK_DAMAGE:         int = 10

    GET_HIT_COOLDOWN:           float = 1.00
    LAUNCH_PROJECTILE_COOLDOWN: float = 1.00
    RESIZE_COOLDOWN:            float = 3.00
    RESIZE_DELAY:               float = 0.50
    RESIZE_SCALE_LIMIT:         float = 1.50
    RESIZE_EFFECT:              float = 0.05
    HEAL_DELAY:                 float = 5.00
    DOUBLE_JUMP_EFFECT_TRAIL:   float = 0.08
    DEATH_TIME:                 float = 1.50
    BARK_TIME:                  float = 2.00

    def __init__(
            self:          Actor,
            level:         Level,
            controller:    Controller,
            x:             float,
            y:             float,
            sprite_master: dict[str, dict[str, list[pygame.Surface]]],
            audios:        dict[str, list[pygame.mixer.Sound]],
            difficulty:    float,
            block_size:    float,
            can_shoot:     bool       = False,
            can_resize:    bool       = False,
            width:         float      = SIZE,
            height:        float      = SIZE,
            attack_damage: float      = ATTACK_DAMAGE,
            sprite:        str | None = None,
            proj_sprite:   str | None = None,
            name:          str        = "Actor",
    ) -> None:
        """Initialize an actor's movement, abilities, cooldowns, sprites, and audio state."""
        super().__init__(level, controller, x, y, width, height, name = name)
        self.difficulty: float = difficulty
        self.purgeable_on_load = True

        self.direction: MovementDirection = MovementDirection.RIGHT
        self.facing:    MovementDirection = MovementDirection.RIGHT

        self.is_hostile:    bool  = False
        self.is_attacking:  bool  = False
        self.attack_damage: float = attack_damage

        self.abilities: dict[str, bool] = {
            "can_double_jump": False,
            "can_open_doors":  False,
            "can_move_blocks": False,
            "can_block":       False,
            "can_shoot":       can_shoot,
            "can_teleport":    False,
            "can_resize":      can_resize,
            "can_wall_jump":   False,
            "can_bullet_time": False,
            "can_heal":        False,
        }
        self.cooldowns.update(
            {
                "bark":                    0.0,
                "get_hit":                 0.0,
                "launch_projectile":       0.0,
                "resize":                  0.0,
                "resize_delay":            0.0,
                "resize_effect":           0.0,
                "heal":                    0.0,
                "attack":                  0.0,
                "doublejump_effect_trail": 0.0,
                "wall_regrab":             0.0,
                # Every actor needs this key, not just the player: die() and
                # update_state both gate the death animation on its presence.
                "dead":                    0.0,
            }
        )
        self.cached_cooldowns: dict[str, float] = self.cooldowns.copy()

        self.patrol_path:       list[PathPoint] | None = None
        self.x_vel:             float                  = 0.0
        self.y_vel:             float                  = 0.0
        self.x_remainder:       float                  = 0.0  # Sub-pixel horizontal movement carried between frames.
        self.y_remainder:       float                  = 0.0  # Sub-pixel vertical movement carried between frames.
        self.x_accel_time:      float                  = 0.0
        self.x_accel_max_time:  float                  = 0.0
        self.target_vel:        float                  = Actor.VELOCITY_TARGET
        self.push_x:            float                  = 0.0
        self.push_y:            float                  = 0.0
        self.teleport_distance: float                  = 0.0
        self.should_move_horiz: bool                   = False
        self.should_move_vert:  bool                   = True
        self.is_crouching:      bool                   = False
        self.is_wall_jumping:   bool                   = False
        self.wall_side:         MovementDirection | None = None  # Side of the wall being clung to while wall-jumping.
        self.ground_blocks:     list[Entity]             = []    # Blocks the actor is standing on this frame.
        self.wall_push_x:       float                    = 0.0   # Outward shove from the last wall push-off (px/s).
        self.last_wall_side:    MovementDirection | None = None  # Wall most recently pushed off (for the re-grab delay).
        # Side a block is stopping horizontal movement on this frame (set by get_collisions), or None.
        self.blocked_side:      MovementDirection | None = None
        self.jump_count:        int                    = 0

        self.state:               MovementState = MovementState.IDLE
        self.state_changed:       bool          = False
        self.idle_count:          int           = 0
        self.animation_count:     float         = 0
        self.is_final_anim_frame: bool          = False
        self.is_animated_attack:  bool          = False

        self.size:               float = 1.0
        self.size_target:        float = 1.0
        self.cached_size:        float = 1.0
        self.cached_size_target: float = 1.0

        self.sprite_name: str                             = sprite if sprite else "UnarmedAgent"
        self.sprites:     dict[str, list[pygame.Surface]] = load_sprite_sheets("Sprites", (sprite if sprite else "UnarmedAgent"), sprite_master, direction = True, retro = self.level.retro)
        self.sprite:      pygame.Surface | None           = None

        self.proj_sprite:        pygame.Surface | None = load_sprite_sheets("Projectiles", (proj_sprite if proj_sprite else "Bullet"), sprite_master, retro = self.level.retro)[(proj_sprite if proj_sprite else "Bullet").upper()][0]
        self.active_projectiles: list[Projectile]      = []

        self.audios:               dict[str, list[pygame.mixer.Sound]] = audios
        self.audio_trigger_frames: dict[str, list[int]]                = {
            "TELEPORT":    [0],
            "RUN":         [4, 10],
            "JUMP":        [0],
            "DOUBLE_JUMP": [0],
            "CROUCH":      [0],
            "HIT":         [0],
            "RESIZE":      [0],
        }
        self.active_audio:         pygame.mixer.Sound | None   = None
        self.active_audio_time:    float                       = 0.0
        self.active_audio_channel: pygame.mixer.Channel | None = None

        self.update_sprite()
        self.update_geo()
        if self.rect:
            self.rect.x += int(block_size - self.rect.width) // 2
            self.rect.y += int(block_size - self.rect.height)
            self.cached_x: float = self.rect.x
            self.cached_y: float = self.rect.y

    @property
    def max_jumps(
            self: Actor,
    ) -> int:
        """Return the maximum number of jumps available to the actor."""
        return 2 if self.abilities["can_double_jump"] else 1

    @property
    def gravity(
            self: Actor,
    ) -> float:
        """Return the actor's gravity, scaled by size and reduced during a wall jump."""
        return super().gravity * (self.size / (1 + (3 if self.is_wall_jumping and self.y_vel > 0 else 0)))

    def save(
            self: Actor,
    ) -> dict:
        """Return a serializable dict of the actor's persistent state, including projectiles."""
        projectiles = []
        for proj in self.active_projectiles:
            projectiles.append(proj.save())
        return {
            self.name: {
                "hp":          self.hp,
                "cached x y":  (self.cached_x, self.cached_y),
                "cooldowns":   self.cached_cooldowns,
                "size":        self.size,
                "size_target": self.size_target,
                "projectiles": projectiles,
            },
        }

    def load(
            self: Actor,
            data: dict[str, Any],
    ) -> None:
        """Restore the actor's position, cooldowns, size, and active projectiles from saved data."""
        self.rect.x, self.rect.y = self.cached_x, self.cached_y = data["cached x y"]

        self.cooldowns = self.cached_cooldowns = data["cooldowns"]

        self.load_attribute(data, "hp")
        self.load_attribute(data, "size")
        self.load_attribute(data, "size_target")

        for proj in data["projectiles"]:
            if self.rect:
                self.active_projectiles.append(
                    Projectile(
                        self.level,
                        self.controller,
                        self.rect.centerx + (self.rect.width * self.facing // 3),
                        self.rect.centery,
                        None,
                        0,
                        self.attack_damage,
                        self.difficulty,
                        sprite = self.proj_sprite,
                        name   = f"{self.name}'s projectile #{len(self.active_projectiles) + 1}",
                    ),
                )
            self.active_projectiles[-1].load(list(proj.values())[0])

        self.update_sprite()
        self.update_geo()

        return None

    def set_difficulty(
            self:  Actor,
            scale: float,
    ) -> None:
        if scale == self.difficulty:
            return None

        self.difficulty = scale

        for proj in self.active_projectiles:
            proj.set_difficulty(scale)
            proj.attack_damage = self.attack_damage

        return None

    def resize(
            self:   Actor,
            target: float,
    ) -> None:
        """Begin resizing the actor toward a target scale and start the resize cooldown."""
        if self.hp > 0 and self.size_target != target:
            self.size_target               = target
            self.attack_damage             *= target
            self.cooldowns["resize"]       = Actor.RESIZE_DELAY
            self.cooldowns["resize_delay"] = Actor.RESIZE_DELAY

        return None

    def grow(
            self: Actor,
    ) -> None:
        """Resize the actor up toward the maximum scale if able."""
        if self.hp > 0 >= self.cooldowns["resize"] and self.abilities["can_resize"]:
            self.resize(min(self.size_target * Actor.RESIZE_SCALE_LIMIT, Actor.RESIZE_SCALE_LIMIT))
        return None

    def shrink(
            self: Actor,
    ) -> None:
        """Resize the actor down toward the minimum scale if able."""
        if self.hp > 0 >= self.cooldowns["resize"] and self.abilities["can_resize"]:
            self.resize(max(self.size_target / Actor.RESIZE_SCALE_LIMIT, 1 / Actor.RESIZE_SCALE_LIMIT))
        return None

    def move(
            self: Actor,
            dx:   float,
            dy:   float,
    ) -> None:
        """Move the actor by the given deltas, clamping to level bounds and handling top/bottom limits."""
        if self.rect:
            if dx != 0:
                if self.rect.left + dx < self.level.level_bounds[0][0] - (self.rect.width // 5):
                    self.rect.left   = -self.rect.width // 5
                    self.x_remainder = 0.0
                elif self.rect.right + dx > self.level.level_bounds[1][0] + (self.rect.width // 5):
                    self.rect.right  = self.level.level_bounds[1][0] + (self.rect.width // 5)
                    self.x_remainder = 0.0
                else:
                    # Same sub-pixel carry as the vertical axis below; truncating cost ~10% of run speed at 150 FPS.
                    total            = self.x_remainder + dx
                    step             = int(total)
                    self.x_remainder = total - step
                    self.rect.x     += step

            if dy != 0:
                if self.rect.top + dy < self.level.level_bounds[0][1]:
                    self.hit_head()
                elif self.rect.top + dy > self.level.level_bounds[1][1]:
                    self.die()  # die()'s frame-time offset is discarded here; move() returns None
                else:
                    # Rects are integer-only, so carry the fractional part to the next frame instead of dropping it.
                    # Truncating every frame cost ~30% of the jump height at 150 FPS and made it frame-rate dependent.
                    total            = self.y_remainder + dy
                    step             = int(total)
                    self.y_remainder = total - step
                    self.rect.y     += step

        return None

    def cache(
            self: Actor,
    ) -> None:
        """Cache the actor's position and state when it is idle, healthy, and on safe ground (its revert point)."""
        if (
                self.rect and
                self.is_on_safe_ground and
                self.cooldowns["get_hit"] <= 0 and
                self.state in (MovementState.IDLE, MovementState.IDLE_CROUCH, MovementState.RUN, MovementState.CROUCH) and
                self.hp         == self.max_hp and
                self.jump_count == 0 and
                self.y_vel      == 0
        ):
            self.cached_x, self.cached_y = self.rect.x, self.rect.y
            self.cached_size        = self.size
            self.cached_size_target = self.size_target
            self.cached_cooldowns   = self.cooldowns.copy()

        return None

    @property
    def is_on_safe_ground(
            self: Actor,
    ) -> bool:
        """Return whether the actor is centred over plain static terrain, i.e. somewhere safe to revert to.

        Only a plain Block qualifies: moving blocks, doors, crates, breakable blocks and hazards can move, vanish
        or hurt, so a revert point on one could later be mid-air, inside something, or deadly.
        """
        return bool(self.rect) and any(
            type(block) is Block and block.is_blocking and block.rect.left <= self.rect.centerx < block.rect.right
            for block in self.ground_blocks
        )

    def revert(
            self: Actor,
    ) -> int:
        """Revert the actor to its cached state (no-op for the base actor)."""
        return 0

    def jump(
            self: Actor,
    ) -> None:
        """Make the actor jump if able, spawning trail VFX and handling wall-jump push-off."""
        if self.rect and self.hp > 0 and self.jump_count < self.max_jumps:
            self.should_move_vert = True
            self.y_vel            = -Actor.VELOCITY_JUMP
            self.jump_count       += 1

            if self.jump_count > 1:
                rotation = (self.x_vel / self.y_vel) * 30
                self.level.visual_effects_manager.spawn( # noqa
                    VisualEffect(
                        self,
                        self.level.visual_effects_manager.image_master, # noqa
                        image_name = "JUMPLINES", # noqa
                        direction  = [ImageDirection.BOTTOM, (ImageDirection.RIGHT if self.facing == MovementDirection.RIGHT else ImageDirection.LEFT)],
                        rotation   = rotation,
                        alpha      = 64,
                        offset     = (self.rect.width // 2, 0),
                        scale      = (self.rect.width // 2, self.rect.height),
                    ),
                    time = Actor.DOUBLE_JUMP_EFFECT_TRAIL,
                )

            if self.is_wall_jumping:
                # Push off away from the wall. This used to swap the current direction, which assumed the actor
                # was facing the wall: pressing away first made it push 16px *into* the wall and face it, so it
                # re-grabbed the wall on the next frame and stayed in the wall-jump state.
                away                 = (self.wall_side or self.direction).swap()
                self.last_wall_side  = self.wall_side or away.swap()
                self.is_wall_jumping = False
                self.wall_side       = None
                self.direction       = self.facing = away
                self.move(away * self.rect.width // 4, 0)
                self.wall_push_x               = float(away) * Actor.WALL_JUMP_PUSH
                self.cooldowns["wall_regrab"]  = Actor.WALL_REGRAB_DELAY

        self.is_crouching = False

        return None

    def land(
            self: Actor,
    ) -> float:
        """Stop vertical motion on landing, applying fall damage and rumble for big drops."""
        dtime_offset = 0.0
        self.should_move_vert = False

        if self.y_vel > 2 * Actor.VELOCITY_JUMP:
            self.hp -= self.y_vel * self.y_vel / (18000 * self.size)
            if self.hp <= 0:
                dtime_offset += self.die()
            elif self == self.level.player and self.controller.gamepad is not None:
                self.controller.gamepad.rumble(RUMBLE_EFFECT_LOW, RUMBLE_EFFECT_LOW, RUMBLE_EFFECT_DURATION)

        self.y_vel           = 0.0
        self.y_remainder     = 0.0
        self.jump_count      = 0
        self.is_wall_jumping = False

        return dtime_offset

    def hit_head(
            self: Actor,
    ) -> None:
        """Reverse and dampen vertical velocity when the actor hits a ceiling."""
        self.y_vel       *= -0.5
        self.y_remainder  = 0.0
        return None

    def play_attack_audio(
            self:        Actor,
            attack_type: str,
    ) -> None:
        """Play an attack sound, positioned relative to the player for non-player actors."""
        if attack_type in self.audios:
            active_audio_channel = pygame.mixer.find_channel()

            if active_audio_channel is not None:
                active_audio_channel.play(self.audios[attack_type][random.randrange(len(self.audios[attack_type]))])

                if self == self.level.player:
                    active_audio_channel.set_volume(self.controller.master_volume["player"])
                else:
                    set_sound_source(self.rect, self.level.player.rect, self.controller.master_volume["non-player"], active_audio_channel)

        return None

    def shoot_at_target(
            self:   Actor,
            target: tuple[int, int],
    ) -> None:
        """Launch a projectile toward the target if able, on cooldown, and alive."""
        if self.rect and self.hp > 0 >= self.cooldowns["launch_projectile"]:
            adj_target = target[0], self.rect.centery
            proj = Projectile(
                self.level,
                self.controller,
                self.rect.centerx,
                self.rect.centery,
                adj_target,
                Actor.MAX_SHOOT_DISTANCE,
                self.attack_damage,
                self.difficulty,
                sprite = self.proj_sprite,
                name   = f"{self.name}'s projectile #{(len(self.active_projectiles) + 1)}",
            )
            self.active_projectiles.append(proj)

            self.is_attacking                   = True
            self.cooldowns["launch_projectile"] = Actor.LAUNCH_PROJECTILE_COOLDOWN
            self.play_attack_audio("ATTACK_RANGE")

        return None

    def get_hit(
            self: Actor,
            ent:  Entity,
    ) -> float:
        """Apply damage from an attacker, refresh hit/heal cooldowns, and die if depleted."""
        # A corpse lingers for DEATH_TIME so its death animation can play, and it is
        # still a collidable sprite for all of it.  Without this it would keep taking
        # hits, and every one of them would re-run die() -- crediting the player with
        # the same kill again and again.
        if self.hp <= 0:
            return 0.0

        self.cooldowns["get_hit"] = Actor.GET_HIT_COOLDOWN
        self.cooldowns["heal"]    = Actor.HEAL_DELAY * self.difficulty

        dtime_offset: float = 0.0
        if ent.attack_damage is not None:
            self.hp -= ent.attack_damage
            if self.hp <= 0:
                dtime_offset += self.die()

        return dtime_offset

    def get_collisions(
            self: Actor,
    ) -> float:
        """Resolve collisions with actors, hazards, objectives, and blocks, returning the frame-time offset."""
        rect = self.rect
        if not rect:
            return 0.0

        collided = False
        dtime_offset: float = 0.0
        self.blocked_side  = None
        self.ground_blocks = []

        if self == self.level.player:
            ents = self.level.get_entities_in_range((rect.x, rect.y))
        elif self.is_hostile:
            ents = [self.level.player] + self.level.get_entities_in_range((rect.x, rect.y), blocks_only = True, include_doors = True)
        else:
            ents = self.level.get_entities_in_range((rect.x, rect.y), blocks_only = True, include_doors = True)

        for ent in ents:
            ent_rect = ent.rect
            ent_mask = ent.mask
            if ent_rect and ent_mask and rect.colliderect(ent_rect):
                if pygame.sprite.collide_mask(self, ent): # noqa
                    if self.mask and (isinstance(ent, Actor) or isinstance(ent, Objective)):
                        overlap = self.mask.overlap_mask(ent_mask, (0, 0)).get_rect()
                    else:
                        overlap = rect.clip(ent_rect)

                    if isinstance(ent, Actor) and ent != self.level.player:
                        if ent.facing == (MovementDirection.RIGHT if rect.centerx - ent_rect.centerx >= 0 else MovementDirection.LEFT) and ent.is_attacking and self.cooldowns["get_hit"] <= 0:
                            dtime_offset += self.get_hit(ent)
                    elif isinstance(ent, Hazard):
                        if ent.is_attacking and self.cooldowns["get_hit"] <= 0:
                            if overlap.width <= overlap.height and ((rect.x <= ent_rect.x and "L" in ent.hit_sides) or (rect.x >= ent_rect.x and "R" in ent.hit_sides)):
                                dtime_offset += self.get_hit(ent)

                            if overlap.width >= overlap.height and ((rect.y <= ent_rect.y and "U" in ent.hit_sides) or (rect.y >= ent_rect.y and "D" in ent.hit_sides)):
                                dtime_offset += self.get_hit(ent)
                    elif isinstance(ent, Objective) and self == self.level.player:
                        dtime_offset += ent.get_hit(self)

                    if ent.collide(self):
                        self.collide(ent)
                        if overlap.width <= overlap.height and (self.x_vel == 0 or self.direction == (MovementDirection.RIGHT if self.x_vel >= 0 else MovementDirection.LEFT)):
                            if self.abilities["can_move_blocks"] and isinstance(ent, MovableBlock) and ent.should_move_horiz and self.direction == (MovementDirection.RIGHT if ent_rect.centerx - rect.centerx >= 0 else MovementDirection.LEFT):
                                ent.push_x = self.x_vel * self.size

                            if (isinstance(ent, Actor) and ent.is_hostile) or not isinstance(ent, Actor):
                                # A pushable block the actor can move is pushed rather than treated as a wall.
                                is_wall = not isinstance(ent, Actor) and not (self.abilities["can_move_blocks"] and isinstance(ent, MovableBlock))
                                if self.x_vel <= 0 and rect.centerx > ent_rect.centerx:
                                    rect.left        = ent_rect.right - (rect.width // 5)
                                    self.x_vel       = 0.0
                                    self.x_remainder = 0.0
                                    if is_wall:
                                        self.blocked_side = MovementDirection.LEFT
                                        self.wall_push_x  = max(self.wall_push_x, 0.0)
                                elif self.x_vel >= 0 and rect.centerx <= ent_rect.centerx:
                                    rect.right       = ent_rect.left + (rect.width // 5)
                                    self.x_vel       = 0.0
                                    self.x_remainder = 0.0
                                    if is_wall:
                                        self.blocked_side = MovementDirection.RIGHT
                                        self.wall_push_x  = min(self.wall_push_x, 0.0)

                            collided = True

                        effective_width = overlap.width - (self.rect.width // 5 if self.is_wall_jumping else 0) # noqa
                        if effective_width >= overlap.height:
                            if self.y_vel >= 0 and not ent.is_stacked and rect.bottom == overlap.bottom:
                                rect.bottom = ent_rect.top
                                dtime_offset += self.land()
                                self.ground_blocks.append(ent)
                            elif self.y_vel < 0 and rect.top == overlap.top:
                                rect.top = ent_rect.bottom
                                self.hit_head()

                        wall_side   = MovementDirection.RIGHT if overlap.centerx - rect.centerx >= 0 else MovementDirection.LEFT
                        just_left   = wall_side == self.last_wall_side and self.cooldowns.get("wall_regrab", 0.0) > 0
                        if just_left and collided and Actor.WALL_REGRAB_STRICT:
                            # Hugging the wall you just pushed off keeps you locked out: to climb a single wall you
                            # have to ride the shove out and time your return for just after the delay ends.
                            self.cooldowns["wall_regrab"] = Actor.WALL_REGRAB_DELAY
                        if collided and self.should_move_vert and self.abilities["can_wall_jump"] and not self.is_wall_jumping and self.direction == wall_side and not just_left:
                            self.y_vel           = min(self.y_vel, 0.0)
                            self.jump_count      = 0
                            self.is_wall_jumping = True
                            self.wall_side       = self.direction
                elif isinstance(ent, Objective) and self == self.level.player and ent.sprite is None:
                    dtime_offset += ent.get_hit(self)
            elif ent_rect.top <= rect.bottom <= ent_rect.bottom and rect.left + (rect.width // 4) <= ent_rect.right and rect.right - (rect.width // 4) >= ent_rect.left: # noqa
                if isinstance(ent, MovingBlock) or isinstance(ent, MovableBlock):
                    ent.collide(self)

                # Standing on the block if the actor is at least as far above it as beside it (45 degrees or steeper).
                if abs(rect.centery - ent_rect.centery) >= abs(rect.centerx - ent_rect.centerx): # noqa
                    self.should_move_vert = False
                    self.ground_blocks.append(ent)

                    if rect.bottom != ent_rect.top: # noqa
                        rect.bottom = ent_rect.top # noqa

        if self.y_vel != 0 and not collided and self.is_wall_jumping:
            if self.direction == MovementDirection.RIGHT:
                dist_x = (0, 1)
            else:
                dist_x = (1, 0)

            check_blocks = len(self.level.get_entities_in_range((rect.x, rect.y), dist_x = dist_x, blocks_only = True, include_doors = False))

            if check_blocks == 0:
                self.is_wall_jumping = False

        return dtime_offset

    @property
    def has_death_animation(
            self: Actor,
    ) -> bool:
        """Whether the actor's sprite set includes a death animation (dead.png). Only those actors linger in the DEAD
        state for DEATH_TIME; the rest are removed as soon as they die."""
        return bool(self.sprites) and all(f"{str(MovementState.DEAD)}_{str(side)}" in self.sprites for side in (MovementDirection.LEFT, MovementDirection.RIGHT))

    def die(
            self: Actor,
    ) -> float:
        """Mark the actor dead, start the death cooldown, and rumble on player death."""
        super().die()

        if self.hp <= 0 and self.has_death_animation and self.cooldowns.get("dead") is not None and self.cooldowns["dead"] <= 0:
            self.cooldowns["dead"] = Actor.DEATH_TIME

            if self == self.level.player and self.controller.gamepad:
                self.controller.gamepad.rumble(RUMBLE_EFFECT_HIGH, RUMBLE_EFFECT_HIGH, RUMBLE_EFFECT_DURATION)

        return 0.0

    def update_state(
            self: Actor,
    ) -> None:
        """Select the actor's animation state from its movement, attack, and status flags."""
        old = self.state
        if self.hp <= 0 and self.has_death_animation and self.cooldowns.get("dead") is not None:
            if self.state != MovementState.DEAD:
                self.state           = MovementState.DEAD
                self.animation_count = 0
        elif self.size_target != self.size:
            # kept separate so the animation keeps playing until the cooldown ends
            if self.state != MovementState.RESIZE:
                self.state           = MovementState.RESIZE
                self.animation_count = 0
        # this is for boss enemies with complex attack animations
        elif self.is_animated_attack and self.is_attacking:
            if self.state not in [MovementState.WIND_UP, MovementState.ATTACK_ANIM, MovementState.WIND_DOWN]:
                self.state           = MovementState.WIND_UP
                self.animation_count = 0
            elif self.is_final_anim_frame:
                if self.state == MovementState.WIND_UP:
                    self.state           = MovementState.ATTACK_ANIM
                    self.animation_count = 0
                elif self.state == MovementState.ATTACK_ANIM:
                    self.state           = MovementState.WIND_DOWN
                    self.animation_count = 0
                else:
                    self.is_attacking = False
                    self.update_state()
                    return None
        elif self.cooldowns["get_hit"] > 0:
            # kept separate so the animation keeps playing until the cooldown ends
            if self.state != MovementState.HIT:
                self.state           = MovementState.HIT
                self.animation_count = 0
        else:
            if self.teleport_distance != 0:
                # kept separate so the animation keeps playing until the cooldown ends
                if self.state != MovementState.TELEPORT:
                    self.state           = MovementState.TELEPORT
                    self.animation_count = 0
            elif self.should_move_vert and (self.is_wall_jumping or self.y_vel > Actor.MIN_FALL_VEL or self.y_vel < 0):
                if self.abilities["can_wall_jump"] and self.is_wall_jumping:
                    if self.state != MovementState.WALL_JUMP:
                        self.state           = MovementState.WALL_JUMP
                        self.animation_count = 0
                elif self.y_vel > Actor.MIN_FALL_VEL:
                    if self.is_attacking and self.state != MovementState.FALL_ATTACK:
                        if self.state != MovementState.FALL:
                            self.animation_count = 0
                        self.state = MovementState.FALL_ATTACK
                    elif not self.is_attacking and self.state != MovementState.FALL:
                        if self.state != MovementState.FALL_ATTACK:
                            self.animation_count = 0
                        self.state = MovementState.FALL
                elif self.jump_count > 1:
                    if self.is_attacking and self.state != MovementState.DOUBLE_JUMP_ATTACK:
                        if self.state != MovementState.DOUBLE_JUMP:
                            self.animation_count = 0
                        self.state = MovementState.DOUBLE_JUMP_ATTACK
                    elif not self.is_attacking and self.state != MovementState.DOUBLE_JUMP:
                        if self.state != MovementState.DOUBLE_JUMP_ATTACK:
                            self.animation_count = 0
                        self.state = MovementState.DOUBLE_JUMP
                else:
                    if self.is_attacking and self.state != MovementState.JUMP_ATTACK:
                        if self.state != MovementState.JUMP:
                            self.animation_count = 0
                        self.state = MovementState.JUMP_ATTACK
                    elif not self.is_attacking and self.state != MovementState.JUMP:
                        if self.state != MovementState.JUMP_ATTACK:
                            self.animation_count = 0
                        self.state = MovementState.JUMP
            elif self.should_move_horiz:
                if self.is_crouching:
                    if self.is_attacking and self.state != MovementState.CROUCH_ATTACK:
                        if self.state != MovementState.CROUCH:
                            self.animation_count = 0
                        self.state = MovementState.CROUCH_ATTACK
                    elif not self.is_attacking and self.state != MovementState.CROUCH:
                        if self.state != MovementState.CROUCH_ATTACK:
                            self.animation_count = 0
                        self.state = MovementState.CROUCH
                else:
                    if self.is_attacking and self.state != MovementState.RUN_ATTACK:
                        if self.state != MovementState.RUN:
                            self.animation_count = 0
                        self.state = MovementState.RUN_ATTACK
                    elif not self.is_attacking and self.state != MovementState.RUN:
                        if self.state != MovementState.RUN_ATTACK:
                            self.animation_count = 0
                        self.state = MovementState.RUN
            else:
                if self.is_crouching:
                    if self.is_attacking and self.state != MovementState.IDLE_CROUCH_ATTACK:
                        if self.state not in (MovementState.IDLE, MovementState.IDLE_ATTACK, MovementState.IDLE_CROUCH, MovementState.IDLE_CROUCH_ATTACK):
                            self.animation_count = 0
                        self.state = MovementState.IDLE_CROUCH_ATTACK
                    elif not self.is_attacking and self.state != MovementState.IDLE_CROUCH:
                        if self.state not in (MovementState.IDLE, MovementState.IDLE_ATTACK, MovementState.IDLE_CROUCH, MovementState.IDLE_CROUCH_ATTACK):
                            self.animation_count = 0
                        self.state = MovementState.IDLE_CROUCH
                else:
                    if self.is_attacking and self.state != MovementState.IDLE_ATTACK:
                        if self.state not in (MovementState.IDLE, MovementState.IDLE_ATTACK, MovementState.IDLE_CROUCH, MovementState.IDLE_CROUCH_ATTACK):
                            self.animation_count = 0
                        self.state = MovementState.IDLE_ATTACK
                    elif not self.is_attacking and self.state != MovementState.IDLE:
                        if self.state not in (MovementState.IDLE, MovementState.IDLE_ATTACK, MovementState.IDLE_CROUCH, MovementState.IDLE_CROUCH_ATTACK):
                            self.animation_count = 0
                        self.state = MovementState.IDLE

            if f"{str(self.state)}_{str(self.facing)}" not in self.sprites:
                self.state = old

        self.state_changed = bool(old != self.state)

        return None

    def current_frame(
            self: Actor,
    ) -> pygame.Surface | None:
        """Return the sprite for the actor's current state, facing and size without advancing the animation, setting
        flags or queueing audio (unlike update_sprite), e.g. for copying into an effect."""
        frames = self.sprites.get(f"{str(self.state)}_{str(self.facing)}") if self.sprites else None
        if not frames:
            return self.sprite
        sprite = frames[math.floor((self.animation_count / Actor.ANIMATION_DELAY) % len(frames))]
        return pygame.transform.smoothscale_by(sprite, self.size) if sprite and self.size != 1 else sprite

    def update_sprite(
            self: Actor,
    ) -> int:
        """Advance the actor's animation, scale by size, trigger step audio, and return the frame index."""
        active_sprites = self.sprites[f"{str(self.state)}_{str(self.facing)}"]
        active_index   = math.floor((self.animation_count / Actor.ANIMATION_DELAY) % len(active_sprites))

        if active_index == len(active_sprites) - 1:
            self.is_final_anim_frame = True
        else:
            self.is_final_anim_frame = False

            if active_index >= len(active_sprites):
                active_index         = 0
                self.animation_count = 0

        self.sprite = active_sprites[active_index]
        if self.sprite and self.size != 1:
            self.sprite = pygame.transform.smoothscale_by(self.sprite, self.size)

        if self.audios is not None and (self.state_changed or self.state == MovementState.RUN) and self.audio_trigger_frames.get(str(self.state)) is not None:
            if self.audios.get(str(self.state).replace("_ATTACK", "")) is not None and active_index in self.audio_trigger_frames[str(self.state).replace("_ATTACK", "")]:
                self.active_audio = self.audios[str(self.state).replace("_ATTACK", "")][random.randrange(len(self.audios[str(self.state).replace("_ATTACK", "")]))]

                if self.active_audio_channel is not None:
                    self.active_audio_channel.stop()
                    self.active_audio_channel = None

        return active_index

    def update_geo(
            self: Actor,
    ) -> None:
        """Recompute the actor's rect and collision mask from its current sprite."""
        if self.sprite and self.rect:
            self.rect = self.sprite.get_rect(topleft=(self.rect.x, self.rect.y))
            self.mask = pygame.mask.from_surface(self.sprite)
        return None

    def loop(
            self:  Actor,
            dtime: float,
    ) -> float:
        """Advance the actor: healing, projectiles, resizing, motion, caching, and state."""
        dtime_offset: float = super().loop(dtime)

        self.animation_count += dtime

        if self.abilities["can_heal"] and 0 < self.hp < self.max_hp and self.cooldowns["heal"] <= 0:
            self.hp = min(self.max_hp, self.hp + ((self.max_hp * dtime) / (50 * self.difficulty)))

        if len(self.active_projectiles) > 0:
            for proj in self.active_projectiles:
                if proj.hp <= 0:
                    self.active_projectiles.remove(proj)
                else:
                    dtime_offset += proj.loop(dtime)

        if (self == self.level.player or self.patrol_path is not None) and self.state != MovementState.WIND_UP and self.state != MovementState.WIND_DOWN:
            if self.push_x > 0:
                self.push_x = max(self.push_x - (Actor.HORIZ_PUSH_DECAY_RATE * dtime), 0)
            elif self.push_x < 0:
                self.push_x = min(self.push_x + (Actor.HORIZ_PUSH_DECAY_RATE * dtime), 0)

            if self.wall_push_x != 0:
                fade             = (Actor.WALL_JUMP_PUSH / Actor.WALL_JUMP_PUSH_TIME) * dtime
                self.wall_push_x = max(self.wall_push_x - fade, 0.0) if self.wall_push_x > 0 else min(self.wall_push_x + fade, 0.0)

            self.push_y           = 0
            self.should_move_vert = True

            if self.hp <= 0:
                # The dead don't move under their own power (a held key or a patrol would otherwise keep them
                # running) or get shoved; gravity still applies below, so a body killed mid-air drops to the floor.
                self.should_move_horiz = False
                self.push_x            = 0.0
                self.wall_push_x       = 0.0

            dtime_offset += self.get_collisions()

            if self.rect and self.cooldowns["resize_delay"] <= 0:
                if self.size != self.size_target:
                    if self.size > self.size_target:
                        self.rect.y += self.rect.height // 3
                    else:
                        self.rect.y -= self.rect.height // 2

                    scale_factor = self.size_target * 1.25

                    if self.size_target == 1:
                        if self.size < self.size_target:
                            scale_factor *= 1.5
                        else:
                            scale_factor /= 1.5

                    self.size = self.size_target

                    self.level.visual_effects_manager.spawn( # noqa
                        VisualEffect(
                            self,
                            self.level.visual_effects_manager.image_master, # noqa
                            image_name       = "RESIZEBURST", # noqa
                            alpha            = 128,
                            scale            = (self.rect.width * scale_factor, self.rect.height * scale_factor),
                            linked_to_source = True,
                        ),
                        time = Actor.RESIZE_EFFECT,
                    )

                if self.should_move_horiz and self.blocked_side is not None and self.direction == self.blocked_side:
                    # Pushing into a wall: stay put, and don't let the acceleration ramp build up while stationary
                    # (it used to, so clearing the wall launched the actor at full speed from a standstill).
                    self.x_accel_time = 0.0
                    self.x_vel        = 0.0
                elif self.should_move_horiz:
                    if self.x_accel_time < self.x_accel_max_time and abs(self.x_vel) < self.target_vel:
                        self.x_accel_time += dtime
                        self.x_vel = float(self.direction) * self.target_vel * math.sqrt(self.x_accel_time / self.x_accel_max_time)
                    else:
                        self.x_vel = float(self.direction) * self.target_vel
                else:
                    self.x_accel_time = 0.0
                    self.x_vel        = 0.0

                if self.should_move_vert:
                    self.y_vel += self.gravity * dtime

                if self.x_vel + self.push_x + self.wall_push_x != 0 or self.y_vel + self.push_y != 0:
                    if self.level.player.is_slow_time and self != self.level.player:
                        self.x_vel /= 2
                        self.y_vel /= 2

                    if self.state in (MovementState.CROUCH, MovementState.CROUCH_ATTACK, MovementState.IDLE_CROUCH, MovementState.IDLE_CROUCH_ATTACK):
                        self.x_vel *= 0.75

                    self.move((self.x_vel + self.push_x + self.wall_push_x) * dtime, (self.y_vel + self.push_y) * dtime)
            else:
                self.move(self.push_x * dtime, self.push_y * dtime)

        self.cache()
        self.update_state()

        return dtime_offset

    def draw(
            self:          Actor,
            win:           pygame.Surface,
            offset_x:      float,
            offset_y:      float,
            master_volume: dict[str, float],
    ) -> None:
        """Draw the actor's projectiles and sprite, and manage positional attack audio."""
        if self.rect:
            adj_x_image   = self.rect.x - offset_x
            adj_y_image   = self.rect.y - offset_y
            window_width  = win.get_width()
            window_height = win.get_height()

            if len(self.active_projectiles) > 0:
                for proj in self.active_projectiles:
                    proj.draw(win, offset_x, offset_y, master_volume)

            if self.sprite and self.rect and -self.rect.width < adj_x_image <= window_width and -self.rect.height < adj_y_image <= window_height:
                self.update_sprite()
                self.update_geo()

                win.blit(self.sprite, (adj_x_image, adj_y_image))

            if self.active_audio:
                if not self.active_audio_channel:
                    self.active_audio_channel = pygame.mixer.find_channel()

                    if self.active_audio_channel:
                        self.active_audio_channel.play(self.active_audio)

                if self.active_audio_channel and self.active_audio_channel.get_busy():
                    if self == self.level.player:
                        if self.active_audio_channel:
                            self.active_audio_channel.set_volume(master_volume["player"])
                    else:
                        set_sound_source(self.rect, self.level.player.rect, self.controller.master_volume["non-player"], self.active_audio_channel)
                else:
                    self.active_audio         = None
                    self.active_audio_channel = None

        return None
