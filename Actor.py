from __future__ import annotations
from typing import Any, TYPE_CHECKING, cast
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
    # Clinging needs the lower half of the body against the wall; brief losses of contact (a moving wall pulling
    # a frame ahead, sub-pixel jitter) are bridged so the state doesn't stutter between clinging and falling.
    WALL_CONTACT_REACH:    int   = 3       # px beyond the body's edge that still counts as touching the wall
    WALL_CONTACT_NEAR:     int   = 16      # px gap to a wall still beside the body that the grace below bridges
    WALL_CONTACT_GRACE:    float = 0.10    # seconds a wall can be out of reach (but near) before the actor lets go
    # Squish: a moving block that leaves the player buried in a solid block kills them, rather than shoving them
    # through it. Small overlaps are ignored, and a short nudge out of the overlap is tried first.
    SQUISH_TOLERANCE:      int   = 4       # px the body may be pressed into a solid before it counts as crushed
    SQUISH_NUDGE:          int   = 12      # px the player may be nudged to escape a crush
    # A squished player freezes where they were crushed (no death animation, no falling) and flattens against the
    # wall or ceiling as the block closes in, at the block's speed, fully flat by the time the crush ends (the block
    # stops, or meets what it is crushing them against); then they respawn, sooner than after an ordinary death.
    SQUISH_DEATH_TIME:     float = 0.20    # seconds from the end of the crush to the respawn
    SQUISH_MAX_TIME:       float = 2.00    # longest a crush can last, in case the block never stops
    SQUISH_SCALE:          float = 0.00    # the crushed dimension, as a fraction of the sprite
    SQUISH_BULGE_FLAT:     float = 2.00    # width when flattened between a floor and a ceiling, as a multiple
    SQUISH_BULGE_THIN:     float = 1.50    # height when squeezed thin between walls, as a multiple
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

    # What a level revert point records about an actor, beyond hp, cooldowns and position (see snapshot()).
    SNAPSHOT_ATTRIBUTES: tuple[str, ...] = (
        "x_vel", "y_vel", "x_remainder", "y_remainder", "x_accel_time", "push_x", "push_y", "wall_push_x",
        "direction", "facing", "state", "jump_count", "size", "size_target", "is_hostile", "is_crouching",
        "is_wall_jumping", "wall_side", "last_wall_side", "should_move_horiz", "should_move_vert",
        "teleport_distance", "cached_x", "cached_y", "cached_size", "cached_size_target",
    )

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
                "wall_contact":            0.0,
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
        # Set when squished: the frozen sprite, the crushed axis, the face it's flattened against, and its age.
        self.squish:            dict | None            = None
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
        self.cached_this_frame:  bool  = False  # whether cache() moved the revert point this frame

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

    def snapshot(
            self: Actor,
    ) -> dict[str, Any]:
        """Return the actor's revert-point state: where it is and how it is moving right now, not its last safe spot."""
        data = super().snapshot()
        data.update({attribute: getattr(self, attribute) for attribute in Actor.SNAPSHOT_ATTRIBUTES})
        data["x y"]              = (self.rect.x, self.rect.y) if self.rect else None
        data["cached_cooldowns"] = self.cached_cooldowns
        data["abilities"]        = self.abilities
        return data

    def restore_snapshot(
            self: Actor,
            data: dict[str, Any],
    ) -> None:
        """Put the actor back as snapshot() recorded it, with no shots in the air and nothing half-finished."""
        super().restore_snapshot(data)
        for attribute in Actor.SNAPSHOT_ATTRIBUTES:
            setattr(self, attribute, data[attribute])
        if self.rect and data["x y"] is not None:
            self.rect.x, self.rect.y = data["x y"]
        self.cached_cooldowns   = data["cached_cooldowns"]
        self.abilities          = data["abilities"]
        self.active_projectiles = []
        self.squish             = None
        self.is_attacking       = False
        self.ground_blocks      = []
        self.blocked_side       = None
        self.animation_count    = 0
        return None

    def cache(
            self: Actor,
    ) -> None:
        """Cache the actor's position and state when it is idle, healthy, and on safe ground (its revert point)."""
        self.cached_this_frame = False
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
            self.cached_this_frame  = True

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
                                        self.wall_push_x  = self.wall_push_x if self.wall_push_x > 0 else 0.0
                                elif self.x_vel >= 0 and rect.centerx <= ent_rect.centerx:
                                    rect.right       = ent_rect.left + (rect.width // 5)
                                    self.x_vel       = 0.0
                                    self.x_remainder = 0.0
                                    if is_wall:
                                        self.blocked_side = MovementDirection.RIGHT
                                        self.wall_push_x  = self.wall_push_x if self.wall_push_x < 0 else 0.0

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
                        if (collided and self.should_move_vert and self.abilities["can_wall_jump"] and not self.is_wall_jumping
                                and self.direction == wall_side and not just_left and self.touching_wall(rect, wall_side)):
                            self.y_vel           = min(self.y_vel, 0.0)
                            self.jump_count      = 0
                            self.is_wall_jumping = True
                            self.wall_side       = self.direction
                            self.cooldowns["wall_contact"] = Actor.WALL_CONTACT_GRACE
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

                    # Standing on a hazard hurts as landing on it does. Walking onto one from level floor never sinks
                    # into it, so the overlap check above (which catches a landing) never sees it.
                    if isinstance(ent, Hazard) and ent.is_attacking and "U" in ent.hit_sides and self.cooldowns["get_hit"] <= 0 and self.__is_on_pixels__(rect, ent):
                        dtime_offset += self.get_hit(ent)

        if self == self.level.player and self.hp > 0:
            dtime_offset += self.__resolve_squish__(rect)

        if self.is_wall_jumping:
            side = self.wall_side or self.direction
            if self.touching_wall(rect, side):
                self.cooldowns["wall_contact"] = Actor.WALL_CONTACT_GRACE
            elif self.cooldowns.get("wall_contact", 0.0) <= 0 or not self.touching_wall(rect, side, Actor.WALL_CONTACT_NEAR):
                # Let go once the grace runs out, or at once when there's no wall beside the lower body at all
                # (slid off its end): the grace is for a wall that drifted a few pixels away, not one that ended.
                self.is_wall_jumping = False
                self.wall_side       = None

        return dtime_offset

    def __is_on_pixels__(
            self: Actor,
            rect: pygame.Rect,
            ent:  Entity,
    ) -> bool:
        """Whether the actor's visible pixels rest on the entity's: they would overlap if the actor were 1 px lower.

        Judged on pixels, as a landing is (see get_collisions()), so feet over a transparent corner don't count.
        Without both masks to go on, resting on the rect is enough.
        """
        if self.mask is None or ent.mask is None or ent.rect is None or self.mask.get_size() != rect.size:
            return True
        return ent.mask.overlap(self.mask, (rect.x - ent.rect.x, rect.y + 1 - ent.rect.y)) is not None

    def touching_wall(
            self: Actor,
            rect:  pygame.Rect,
            side:  MovementDirection,
            reach: int | None = None,
    ) -> bool:
        """Whether the lower half of the actor's body is against a blocking block on the given side.

        The body's edge sits a fifth of the sprite in from the rect's (the collision code lets that transparent
        margin overlap walls), and up to `reach` pixels past that edge (default WALL_CONTACT_REACH) still count.
        """
        inset = rect.width // 5
        reach = Actor.WALL_CONTACT_REACH if reach is None else reach
        left  = rect.right - inset if side == MovementDirection.RIGHT else rect.left + inset - reach
        probe = pygame.Rect(left, rect.centery, reach, rect.bottom - rect.centery)
        return any(ent.rect.colliderect(probe) for ent in self.__solids_near__(rect))

    def __solids_near__(
            self: Actor,
            rect: pygame.Rect,
    ) -> list:
        """Blocking blocks (static, moving and doors) close enough to the rect to touch it."""
        candidates = self.level.get_entities_in_range((rect.x, rect.y), dist_x = (1, 2), dist_y = (1, 2), blocks_only = True, include_doors = True)
        candidates += getattr(self.level, "dynamic_blocks", [])
        return [ent for ent in candidates if ent is not self and isinstance(ent, Block) and getattr(ent, "is_blocking", True) and ent.rect is not None]

    def __crush__(
            self:      Actor,
            rect:      pygame.Rect,
            solids:    list,
            tolerance: int = SQUISH_TOLERANCE,
    ) -> pygame.Rect | None:
        """Where the body is pressed more than `tolerance` px into a solid, the overlapping area; else None.

        Judged on the sprite's visible pixels inside the body (the rect minus the side margins the collision code
        lets overlap walls), so transparent padding brushing a block never counts.
        """
        inset = rect.width // 5
        body  = rect.inflate(-2 * inset, 0)
        for ent in solids:
            clip = body.clip(ent.rect)
            if clip.width <= tolerance or clip.height <= tolerance:
                continue
            if self.mask is not None and self.mask.get_size() == rect.size:
                overlap = self.mask.overlap_mask(pygame.Mask(clip.size, fill = True), (clip.x - rect.x, clip.y - rect.y))
                # get_bounding_rects() returns a list of rects (pygame's type stub wrongly says a single Rect).
                pixels  = cast(list[pygame.Rect], cast(object, overlap.get_bounding_rects()))
                if not pixels:
                    continue
                clip = pixels[0].unionall(pixels[1:]).move(rect.x, rect.y)
            if clip.width > tolerance and clip.height > tolerance:
                return clip
        return None

    def __resolve_squish__(
            self: Actor,
            rect: pygame.Rect,
    ) -> float:
        """Nudge the player out of a crush caused by a moving block, or kill them if no short nudge frees them.

        Without this, a moving block shoved the player through walls: the collision code snaps an actor out of
        each block in turn, and the moving block's snap (resolved last) pushed them into the wall.
        """
        reach   = rect.inflate(2, 2)
        solids  = self.__solids_near__(rect.inflate(2 * Actor.SQUISH_NUDGE, 2 * Actor.SQUISH_NUDGE))
        movers  = [ent for ent in solids if isinstance(ent, MovingBlock) and ent.rect.colliderect(reach)]
        if not movers:
            return 0.0                                   # only moving blocks squish (resizing beside a wall doesn't)
        crush = self.__crush__(rect, solids)
        if crush is None:
            return 0.0

        # Pushed sideways: try down, then up. Carried up or down: try the facing direction, then the other. The
        # other axis is tried after that. The push comes from the fastest mover touching the player (or, if they've
        # all stopped, from the overlap's shape: a tall overlap is a squeeze from the sides).
        mover    = max(movers, key = lambda ent: abs(ent.x_vel) + abs(ent.y_vel))
        sideways_push = abs(mover.x_vel) >= abs(mover.y_vel) if mover.x_vel or mover.y_vel else crush.height >= crush.width
        facing   = 1 if self.facing == MovementDirection.RIGHT else -1
        vertical = [(0, d) for d in range(1, Actor.SQUISH_NUDGE + 1)] + [(0, -d) for d in range(1, Actor.SQUISH_NUDGE + 1)]
        sideways = [(facing * d, 0) for d in range(1, Actor.SQUISH_NUDGE + 1)] + [(-facing * d, 0) for d in range(1, Actor.SQUISH_NUDGE + 1)]
        for dx, dy in (vertical + sideways if sideways_push else sideways + vertical):
            if self.__crush__(rect.move(dx, dy), solids, tolerance = 0) is None:      # a nudge must free them fully
                rect.move_ip(dx, dy)
                if dx:
                    self.x_remainder = 0.0
                if dy:
                    self.y_remainder = 0.0
                return 0.0

        side, anchor = self.__squish_anchor__(rect, solids, sideways_push, mover)
        fallback     = {"right": crush.left, "left": crush.right, "bottom": rect.bottom}[side]
        sprite       = self.sprite if self.sprite is not None else self.current_frame()
        seen         = sprite.get_bounding_rect() if sprite is not None else rect
        extent       = (seen.width or rect.width) if sideways_push else (seen.height or rect.height)
        squish: dict = {
            "sprite":    sprite,
            "axis":      "x" if sideways_push else "y",
            # The surface the body is flattened against (and follows if it keeps moving), and which side it's on.
            "anchor":    anchor,
            "side":      side,
            "face":      fallback,                       # used if there's no anchor block to follow
            # What's pressing in from the other side: the room left between it and the anchor is how thick the body is.
            "opposite":  self.__squish_opposite__(rect, solids, side, anchor, mover),
            "extent":    extent,                         # the visible body's size along the crushed axis
            "rect":      rect.copy(),
            "time":      0.0,
            "done":      False,                          # set once the crush is over and the respawn countdown runs
            "thickness": Actor.SQUISH_SCALE * extent,
        }
        self.squish = squish
        if squish["opposite"] is None:
            squish["done"] = True                        # nothing to follow: fully flat at once
        else:
            # The crush ends when the blocks stop or when they meet, whichever is first: a lift can carry a player
            # half on it into a ceiling it slides past, and keep going.
            start = self.__squish_gap__()
            end   = self.__squish_gap__(at_end = True)
            squish["start_gap"] = start
            squish["end_gap"]   = 0.0 if end < 0 else start if end > start else end
        self.hp = 0
        dtime_offset = self.die()
        self.cooldowns["dead"] = Actor.SQUISH_DEATH_TIME
        self.x_vel = self.y_vel = self.push_x = self.push_y = self.wall_push_x = 0.0
        return dtime_offset

    def __squish_anchor__(
            self:          Actor,
            rect:          pygame.Rect,
            solids:        list,
            sideways_push: bool,
            mover:         Entity,
    ) -> tuple[str, Entity | None]:
        """The surface a squished player is pinned to, and which side of them it's on.

        Crushed from above or below: whatever is under their feet (the floor when something lands on their head,
        the lift when it pushes them up into something). Crushed from the side: what they were clinging to (a wall,
        or the moving block that carried them into one); otherwise the side away from the block that pushed them.
        """
        inset = rect.width // 5
        body  = rect.inflate(-2 * inset, 0)
        if not sideways_push:
            under = [ent for ent in solids if rect.centery < ent.rect.top <= rect.bottom + 2
                     and ent.rect.left < body.right and ent.rect.right > body.left]
            return "bottom", min(under, key = lambda ent: abs(ent.rect.top - rect.bottom), default = None)
        if self.is_wall_jumping and self.wall_side is not None:
            side = "right" if self.wall_side == MovementDirection.RIGHT else "left"
        else:
            side = "right" if mover.rect.centerx < rect.centerx else "left"
        lower = pygame.Rect(body.x, rect.centery, body.width, rect.bottom - rect.centery)
        if side == "right":
            beside = [ent for ent in solids if rect.centerx < ent.rect.left <= rect.right + 2
                      and ent.rect.top < lower.bottom and ent.rect.bottom > lower.top]
            return side, min(beside, key = lambda ent: abs(ent.rect.left - body.right), default = None)
        beside = [ent for ent in solids if rect.left - 2 <= ent.rect.right < rect.centerx
                  and ent.rect.top < lower.bottom and ent.rect.bottom > lower.top]
        return side, min(beside, key = lambda ent: abs(ent.rect.right - body.left), default = None)

    @staticmethod
    def __squish_opposite__(
            rect:   pygame.Rect,
            solids: list,
            side:   str,
            anchor: Entity | None,
            mover:  Entity,
    ) -> Entity | None:
        """What presses in on a squished player from the side away from their anchor: the solid reaching furthest
        into the middle of the body from that side (normally the moving block, or the ceiling or wall a lift or
        block carries them into)."""
        inset = rect.width // 5
        body  = rect.inflate(-2 * inset, 0)
        if side == "bottom":
            above = [ent for ent in solids if ent is not anchor and ent.rect.centery < rect.centery
                     and rect.top - 2 <= ent.rect.bottom <= rect.bottom
                     and ent.rect.left < body.right and ent.rect.right > body.left]
            found = max(above, key = lambda ent: ent.rect.bottom, default = None)
        else:
            middle = rect.inflate(0, -rect.height // 2)
            beside = [ent for ent in solids if ent is not anchor
                      and ent.rect.top < middle.bottom and ent.rect.bottom > middle.top
                      and (rect.left - 2 <= ent.rect.right <= rect.right and ent.rect.centerx < rect.centerx
                           if side == "right" else
                           rect.left <= ent.rect.left <= rect.right + 2 and ent.rect.centerx > rect.centerx)]
            if side == "right":
                found = max(beside, key = lambda ent: ent.rect.right, default = None)
            else:
                found = min(beside, key = lambda ent: ent.rect.left, default = None)
        if found is None and mover is not anchor:
            found = mover
        return found

    def __squish_gap__(
            self:   Actor,
            at_end: bool = False,
    ) -> float:
        """The room left between the squished player's anchor and what presses in from the other side. With
        `at_end`, the room there will be once the blocks closing in reach the waypoints they are heading for."""
        squish = self.squish
        assert squish is not None
        side   = squish["side"]
        axis   = squish["axis"]

        def where(ent: Entity) -> pygame.Rect:
            if at_end and isinstance(ent, MovingBlock) and ent.patrol_path and self.__squish_toward__(ent) > 0:
                point = ent.patrol_path[ent.patrol_path_index]
                return ent.rect.move(point.x - ent.rect.x, 0) if axis == "x" else ent.rect.move(0, point.y - ent.rect.y)
            return ent.rect

        anchor, opposite = squish["anchor"], squish["opposite"]
        if anchor is not None and anchor.rect is not None:
            face = {"right": where(anchor).left, "left": where(anchor).right, "bottom": where(anchor).top}[side]
        else:
            face = squish["face"]
        far = {"right": where(opposite).right, "left": where(opposite).left, "bottom": where(opposite).bottom}[side]
        return float(far - face if side == "left" else face - far)

    def __squish_toward__(
            self: Actor,
            ent:  Entity | None,
    ) -> float:
        """How fast (px/s) `ent`, one of the two things crushing the player, is closing in on the other."""
        if ent is None or (isinstance(ent, MovingBlock) and (not ent.is_enabled or ent.hold)):
            return 0.0
        squish   = self.squish
        assert squish is not None
        velocity = float(getattr(ent, "x_vel" if squish["axis"] == "x" else "y_vel", 0.0) or 0.0)
        # The anchor sits on `side` of the player and the opposite block on the other, so they close in opposite ways.
        sign     = 1.0 if squish["side"] == "left" else -1.0
        return sign * velocity if ent is squish["anchor"] else -sign * velocity

    def __squish_thickness__(
            self: Actor,
    ) -> float:
        """How thick the squished body is drawn along the crushed axis.

        It follows the room left between the blocks, so it flattens at their speed. If they will close up tighter
        than SQUISH_SCALE allows, that last stretch is shared out over the whole crush, so the body reaches its
        flattest exactly as the block arrives.
        """
        squish = self.squish
        assert squish is not None
        if squish["done"]:
            return squish["thickness"]
        extent     = squish["extent"]
        flattest   = Actor.SQUISH_SCALE * extent
        gap        = self.__squish_gap__()
        start, end = squish["start_gap"], squish["end_gap"]
        final      = end if end > flattest else flattest
        if start > final and start > end:
            thickness = final + (gap - end) * (start - final) / (start - end)
            thickness = final if thickness < final else thickness
        else:
            thickness = gap
        if thickness < flattest:
            thickness = flattest
        return extent if thickness > extent else thickness

    def __squish_closing__(
            self: Actor,
    ) -> bool:
        """Whether the crush is still going on: the blocks are still closing in, with room left between them."""
        squish = self.squish
        assert squish is not None
        if squish["time"] >= Actor.SQUISH_MAX_TIME or self.__squish_gap__() <= 0:
            return False
        return self.__squish_toward__(squish["anchor"]) + self.__squish_toward__(squish["opposite"]) > 0

    def squished_sprite(
            self: Actor,
    ) -> tuple[pygame.Surface, tuple[int, int]] | None:
        """The squished sprite and its world position, flattening as the block closes in; None if not squished."""
        if self.squish is None or self.squish["sprite"] is None:
            return None
        crushed  = self.__squish_thickness__() / self.squish["extent"]
        progress = (1 - crushed) / (1 - Actor.SQUISH_SCALE) if Actor.SQUISH_SCALE < 1 else 1.0
        progress = 0.0 if progress < 0 else 1.0 if progress > 1 else progress
        bulge    = Actor.SQUISH_BULGE_THIN if self.squish["axis"] == "x" else Actor.SQUISH_BULGE_FLAT
        bulged   = 1 + (bulge - 1) * progress
        sprite   = self.squish["sprite"]
        rect     = self.squish["rect"]
        width, height = sprite.get_size()
        scale_x, scale_y = (crushed, bulged) if self.squish["axis"] == "x" else (bulged, crushed)
        size_x   = round(width * scale_x)
        size_y   = round(height * scale_y)
        size     = (size_x if size_x > 0 else 1, size_y if size_y > 0 else 1)
        image    = pygame.transform.scale(sprite, size)
        # Pin the visible pixels (not the transparent padding) to the face that crushed them; along the other axis the
        # bulge spreads evenly from the centre of the visible pixels.
        seen     = sprite.get_bounding_rect()
        left, right   = round(seen.left * scale_x), round(seen.right * scale_x)
        top, bottom   = round(seen.top * scale_y), round(seen.bottom * scale_y)
        side   = self.squish["side"]
        anchor = self.squish["anchor"]
        if anchor is not None and anchor.rect is not None:
            face = {"right": anchor.rect.left, "left": anchor.rect.right, "bottom": anchor.rect.top}[side]
        else:
            face = self.squish["face"]
        if side == "bottom":                             # flattened down onto what's under their feet
            x = rect.x + round((seen.left + seen.right) / 2) - (left + right) // 2
            y = face - bottom
        else:                                            # squeezed thin against the wall or block
            x = face - right if side == "right" else face - left
            y = rect.y + round((seen.top + seen.bottom) / 2) - (top + bottom) // 2
        return image, (x, y)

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
        self.cached_this_frame = False    # cache() sets it again; a squished actor returns before reaching it


        if self.squish is not None:
            self.squish["time"] += dtime                 # frozen where crushed: no falling, no death animation
            if not self.squish["done"]:
                if self.__squish_closing__():
                    self.cooldowns["dead"] = Actor.SQUISH_DEATH_TIME     # the respawn countdown waits for the block
                else:
                    self.squish["thickness"] = self.__squish_thickness__()
                    self.squish["done"]      = True
            return dtime_offset

        self.animation_count += dtime

        can_heal_now = self.abilities["can_heal"] and self.cooldowns["heal"] <= 0
        if can_heal_now and 0 < self.hp < self.max_hp:
            self.hp = min(self.max_hp, self.hp + ((self.max_hp * dtime) / (50 * self.difficulty)))

        if len(self.active_projectiles) > 0:
            for proj in self.active_projectiles:
                if proj.hp <= 0:
                    self.active_projectiles.remove(proj)
                else:
                    dtime_offset += proj.loop(dtime)

        if (self == self.level.player or self.patrol_path is not None) and self.state != MovementState.WIND_UP and self.state != MovementState.WIND_DOWN:
            # Both pushes decay towards zero without overshooting it (written out rather than with max/min, whose
            # type stubs blur the result's type).
            decay = Actor.HORIZ_PUSH_DECAY_RATE * dtime
            if self.push_x > 0:
                self.push_x = self.push_x - decay if self.push_x > decay else 0.0
            elif self.push_x < 0:
                self.push_x = self.push_x + decay if -self.push_x > decay else 0.0

            if self.wall_push_x != 0:
                fade = (Actor.WALL_JUMP_PUSH / Actor.WALL_JUMP_PUSH_TIME) * dtime
                if self.wall_push_x > 0:
                    self.wall_push_x = self.wall_push_x - fade if self.wall_push_x > fade else 0.0
                else:
                    self.wall_push_x = self.wall_push_x + fade if -self.wall_push_x > fade else 0.0

            self.push_y           = 0.0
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

                if self.x_vel + self.push_x + float(self.wall_push_x) != 0 or self.y_vel + self.push_y != 0:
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

            squished = self.squished_sprite()
            if squished is not None:
                image, (x, y) = squished
                win.blit(image, (x - offset_x, y - offset_y))
            elif self.sprite and self.rect and -self.rect.width < adj_x_image <= window_width and -self.rect.height < adj_y_image <= window_height:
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
