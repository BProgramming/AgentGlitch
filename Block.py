from __future__ import annotations
from typing import Any, TYPE_CHECKING
import math
import random
import pygame
from pathlib import Path
from Entity import Entity
from Helpers import (
    handle_exception,
    MovementDirection,
    load_sprite_sheets,
    set_sound_source,
    ASSETS_FOLDER,
    image_to_retro,
    PathPoint,
)
from SimpleVFX.SimpleVFX import VisualEffect, ImageDirection

if TYPE_CHECKING:
    from Actor import Actor
    from Controller import Controller
    from Level import Level


class Block(Entity):
    def __init__(
            self:         Block,
            level:        Level,
            controller:   Controller,
            x:            float,
            y:            float,
            width:        float,
            height:       float,
            image_master: dict,
            audios:       dict,
            is_stacked:   bool,
            coord_x:      int  = 0,
            coord_y:      int  = 0,
            is_blocking:  bool = True,
            name:         str  = "Block",
    ) -> None:
        """Initialize a static block from the terrain sheet at the given tile coordinates."""
        super().__init__(level, controller, x, y, width, height, is_blocking = is_blocking, name = name)
        self.sprite     = self.load_image(ASSETS_FOLDER / "Terrain" / "Terrain.png", width, height, image_master, coord_x, coord_y, retro = self.level.retro)
        self.mask       = pygame.mask.from_surface(self.sprite) if self.sprite else None
        self.is_stacked = is_stacked
        self.audios     = audios
        # Sub-pixel movement carried between frames; rects are integer-only, so dropping the fraction every frame
        # made moving blocks frame-rate dependent (and faster upward than downward, since int() truncates toward 0).
        self.x_remainder: float = 0.0
        self.y_remainder: float = 0.0

    def carry_x(
            self: Block,
            dx:   float,
    ) -> None:
        """Move the rect horizontally by dx, keeping the sub-pixel fraction for the next frame."""
        if self.rect:
            total            = self.x_remainder + dx
            step             = int(total)
            self.x_remainder = total - step
            self.rect.x     += step
        return None

    def carry_y(
            self: Block,
            dy:   float,
    ) -> None:
        """Move the rect vertically by dy, keeping the sub-pixel fraction for the next frame."""
        if self.rect:
            total            = self.y_remainder + dy
            step             = int(total)
            self.y_remainder = total - step
            self.rect.y     += step
        return None

    @property
    def gravity(
            self: Block,
    ) -> float:
        """Return the gravity acceleration (px/s^2) every falling block uses: the same as everything else."""
        return super().gravity

    def save(
            self: Block,
    ) -> dict | None: # noqa
        """Return the block's saved state, or None once it has been destroyed."""
        if self.hp != 0:
            return super().save()
        else:
            return None

    def snapshot(
            self: Block,
    ) -> dict[str, Any]:
        """Return the block's revert-point state: its saved state (position, path progress, lock, fall) and more."""
        data  = super().snapshot()
        saved = self.save()
        if saved:
            data.update(saved[self.name])
        return data

    def restore_snapshot(
            self: Block,
            data: dict[str, Any],
    ) -> None:
        """Put the block back as snapshot() recorded it, through the same load() a save file uses."""
        self.load(data)
        super().restore_snapshot(data)
        return None

    def save_position(
            self: Block,
    ) -> dict[str, Any]:
        """Return where a block that moves is, sub-pixel fraction included, for its save data."""
        return {"x y": (self.rect.x, self.rect.y), "remainder": (self.x_remainder, self.y_remainder)}

    def load_position(
            self: Block,
            data: dict[str, Any],
    ) -> None:
        """Put a moving block back where its save data says it was. Saves made before blocks recorded a position
        have none, and leave the block where the level placed it."""
        if data.get("x y") is not None:
            self.rect.x, self.rect.y = data["x y"]
        if data.get("remainder") is not None:
            self.x_remainder, self.y_remainder = data["remainder"]
        return None

    def play_sound(
            self: Block,
            name: str,
    ) -> None:
        """Play a named sound effect positioned relative to the player."""
        if self.audios.get(name.upper()) is not None:
            active_audio_channel = pygame.mixer.find_channel()
            if active_audio_channel is not None:
                active_audio_channel.play(self.audios[name.upper()][random.randrange(len(self.audios[name.upper()]))])
                set_sound_source(self.rect, self.level.player.rect, self.controller.master_volume["non-player"], active_audio_channel)
        return None

    @staticmethod
    def load_image(
            path:         Path,
            width:        float,
            height:       float,
            image_master: dict,
            coord_x:      int,
            coord_y:      int,
            retro:        bool = False,
    ) -> pygame.Surface | None:
        """Load and cache a block-sized slice of the terrain sheet, applying retro tinting if needed."""
        path = Path(path)
        if path.is_file():
            retro_path = path.with_name(path.stem + "_retro.png")
            if retro and retro_path.is_file():
                path = retro_path
            if image_master.get(path) is None:
                image_master[path] = pygame.image.load(path).convert_alpha()
            surface = pygame.Surface((width // 2, height // 2), pygame.SRCALPHA)
            rect    = pygame.Rect(coord_x, coord_y, width // 2, height // 2)
            surface.blit(image_master[path], (0, 0), rect)
            if retro:
                surface = image_to_retro(surface)
            return pygame.transform.scale2x(surface)
        else:
            handle_exception(f"File {FileNotFoundError(path.resolve())} not found.")
            return None


class BreakableBlock(Block):
    GET_HIT_COOLDOWN = 1
    BREAK_EFFECT     = 0.05

    def __init__(
            self:         BreakableBlock,
            level:        Level,
            controller:   Controller,
            x:            float,
            y:            float,
            width:        float,
            height:       float,
            image_master: dict,
            audios:       dict,
            is_stacked:   bool,
            coord_x:      int = 0,
            coord_y:      int = 0,
            coord_x2:     int = 0,
            coord_y2:     int = 0,
            name:         str = "BreakableBlock",
    ) -> None:
        """Initialize a breakable block with both intact and damaged terrain sprites."""
        super().__init__(level, controller, x, y, width, height, image_master, audios, is_stacked, coord_x = coord_x, coord_y = coord_y, name = name)
        self.sprite_intact  = self.sprite
        self.sprite_damaged = self.load_image(ASSETS_FOLDER / "Terrain" / "Terrain.png", width, height, image_master, coord_x2, coord_y2, retro = self.level.retro)
        self.cooldowns.update({"get_hit": 0})
        self.purgeable_on_load = True

    def get_hit(
            self: BreakableBlock,
            ent:  Entity,
    ) -> float:
        """Damage the block on the first hit and destroy it on the second."""
        dtime_offset = 0.0
        if self.rect and self.cooldowns["get_hit"] <= 0:
            if self.hp == self.max_hp:
                self.hp     = self.max_hp // 2
                self.sprite = self.sprite_damaged
                self.mask   = pygame.mask.from_surface(self.sprite) if self.sprite else None
                self.cooldowns["get_hit"] += BreakableBlock.GET_HIT_COOLDOWN
            else:
                dtime_offset += self.die()
                self.level.visual_effects_manager.spawn( # noqa
                    VisualEffect(
                        self,
                        self.level.visual_effects_manager.image_master, # noqa
                        image_name = "BREAKBURST", # noqa
                        alpha      = 128,
                        scale      = (self.rect.width, self.rect.height),
                    ),
                    time = BreakableBlock.BREAK_EFFECT,
                )
            self.play_sound("smash_box")
        return dtime_offset

    def restore_snapshot(
            self: BreakableBlock,
            data: dict[str, Any],
    ) -> None:
        """Put the block back, intact or cracked as it was then."""
        super().restore_snapshot(data)
        self.sprite = self.sprite_intact if self.hp >= self.max_hp else self.sprite_damaged
        self.mask   = pygame.mask.from_surface(self.sprite) if self.sprite else None
        return None


class MovingBlock(Block):
    VELOCITY_TARGET = 500
    PATH_STOP_TIME  = 1

    def __init__(
            self:               MovingBlock,
            level:              Level,
            controller:         Controller,
            x:                  float,
            y:                  float,
            width:              float,
            height:             float,
            image_master:       dict,
            audios:             dict,
            is_stacked:         bool,
            is_enabled:         bool                   = True,
            hold_for_collision: bool                   = False,
            speed:              float                  = VELOCITY_TARGET,
            path:               list[PathPoint] | None = None,
            coord_x:            int                    = 0,
            coord_y:            int                    = 0,
            is_blocking:        bool                   = True,
            name:               str                    = "MovingBlock",
    ) -> None:
        """Initialize a block that travels along a path and pushes actors it touches."""
        Block.__init__(
            self,
            level,
            controller,
            x,
            y,
            width,
            height,
            image_master,
            audios,
            is_stacked,
            coord_x     = coord_x,
            coord_y     = coord_y,
            is_blocking = is_blocking,
            name        = name,
        )
        self.speed             = speed
        self.is_enabled        = is_enabled
        self.hold              = hold_for_collision
        self.patrol_path       = path
        self.patrol_path_index = 0
        if self.patrol_path and self.rect:
            min_dist = math.dist((self.rect.x, self.rect.y), (self.patrol_path[0].x, self.patrol_path[0].y))
            for i in range(len(self.patrol_path)):
                dist = math.dist((self.rect.x, self.rect.y), (self.patrol_path[i].x, self.patrol_path[i].y))
                if dist < min_dist:
                    min_dist               = dist
                    self.patrol_path_index = i
            self.direction = self.facing = (MovementDirection.RIGHT if self.patrol_path[self.patrol_path_index].x - self.rect.x > 0 else MovementDirection.LEFT)
        self.x_vel = self.y_vel = 0.0
        self.should_move_horiz = self.should_move_vert = True
        self.cooldowns.update({"wait": 0.0})

    def save(
            self: MovingBlock,
    ) -> dict:
        """Return the block's position and where it is along its path, so a reload carries on from there."""
        return {
            self.name: {
                "hp":         self.hp,
                **self.save_position(),
                "path index": self.patrol_path_index,
                "direction":  int(self.direction) if self.direction is not None else None,
                "wait":       self.cooldowns["wait"],
                "is_enabled": self.is_enabled,
                "hold":       self.hold,
            },
        }

    def load(
            self: MovingBlock,
            data: dict[str, Any],
    ) -> None:
        """Restore the block's position, path progress and whether it is running."""
        super().load(data)
        self.load_position(data)
        if data.get("path index") is not None and self.patrol_path and -len(self.patrol_path) <= data["path index"] < len(self.patrol_path):
            self.patrol_path_index = data["path index"]
        if data.get("direction") is not None:
            self.direction = self.facing = MovementDirection(data["direction"])
        if data.get("wait") is not None:
            self.cooldowns["wait"] = data["wait"]
        self.load_attribute(data, "is_enabled")
        self.load_attribute(data, "hold")
        return None

    def increment_patrol_index(
            self: MovingBlock,
    ) -> None:
        """Advance the path index, reversing direction at either end of the path."""
        self.patrol_path_index = self.__next_patrol_index__(self.patrol_path_index)
        return None

    def __next_patrol_index__(
            self:  MovingBlock,
            index: int,
    ) -> int:
        """The path index after `index`: forward (0, 1, ...) until the end, then back (-1, -2, ...) to the start."""
        if self.patrol_path:
            index = index - 1 if index < 0 else index + 1
            if index >= len(self.patrol_path) - 1:
                index = -1
            elif index <= -len(self.patrol_path):
                index = 0
        return index

    def path_ahead(
            self:    MovingBlock,
            horizon: float,
    ) -> list[pygame.Rect]:
        """The ground the block will cover in the next `horizon` seconds of its path, waits at waypoints included.

        One rect per leg, spanning the block from where the leg starts to where it ends, or to where the block will
        be when time runs out. A disabled or held block isn't going anywhere yet, so it covers only where it is.
        Slowed time is ignored, so this errs toward too much ground, never too little.
        """
        if self.rect is None:
            return []
        covered = [self.rect.copy()]
        speed   = float(abs(self.speed))
        if not self.is_enabled or self.hold or not self.patrol_path or speed == 0:
            return covered
        budget = horizon - max(self.cooldowns["wait"], 0.0)
        index  = self.patrol_path_index
        x, y   = float(self.rect.x), float(self.rect.y)
        for _ in range(2 * len(self.patrol_path)):    # there and back again covers everywhere it can reach
            if budget <= 0:
                break
            point  = self.patrol_path[index]
            dx, dy = point.x - x, point.y - y
            reach  = speed * budget                   # each axis moves at full speed on its own (see patrol())
            end_x  = x + math.copysign(min(abs(dx), reach), dx)
            end_y  = y + math.copysign(min(abs(dy), reach), dy)
            start  = pygame.Rect(round(x), round(y), self.rect.width, self.rect.height)
            covered.append(start.union(start.move(round(end_x - x), round(end_y - y))))
            budget -= max(abs(dx), abs(dy)) / speed
            if point.wait:
                budget -= MovingBlock.PATH_STOP_TIME
            index = self.__next_patrol_index__(index)
            x, y  = end_x, end_y
        return covered

    def patrol(
            self:  MovingBlock,
            dtime: float,
    ) -> None:
        """Move toward the current waypoint, pausing at flagged wait points."""
        self.should_move_horiz = self.should_move_vert = False
        if self.rect and self.patrol_path and self.cooldowns["wait"] <= 0:
            top_speed = float(abs(self.speed))
            target_x = self.patrol_path[self.patrol_path_index].x - self.rect.x
            if target_x != 0:
                self.direction = (MovementDirection.RIGHT if target_x >= 0 else MovementDirection.LEFT)
                if self.direction:
                    wanted         = abs(target_x) / dtime              # no faster than lands it on the waypoint
                    self.x_vel     = (wanted if wanted < top_speed else top_speed) * float(self.direction)
                    self.should_move_horiz = True
            else:
                self.x_remainder = 0.0

            target_y = self.patrol_path[self.patrol_path_index].y - self.rect.y
            if target_y != 0:
                wanted     = abs(target_y) / dtime
                self.y_vel = (wanted if wanted < top_speed else top_speed) * (1.0 if target_y >= 0 else -1.0)
                self.should_move_vert = True
            else:
                self.y_remainder = 0.0

            if not self.should_move_horiz and not self.should_move_vert:
                if self.patrol_path[self.patrol_path_index].wait:
                    self.cooldowns["wait"] = MovingBlock.PATH_STOP_TIME
                self.increment_patrol_index()
        return None

    def collide(
            self: MovingBlock,
            ent:  Entity,
    ) -> bool:
        """Transfer this block's velocity to a pushable colliding entity."""
        if self.hold and self.is_enabled and ent == self.level.player:
            self.hold = False
        if (hasattr(ent, "push_x") and ent.rect and self.rect and
                (ent.rect.y < self.rect.y or
                 (hasattr(ent, "is_wall_jumping") and ent.is_wall_jumping) or
                 (ent.rect.x >= self.rect.x and ent.direction == self.direction == MovementDirection.RIGHT) or
                 (ent.rect.x <= self.rect.x and ent.direction == self.direction == MovementDirection.LEFT))):
            ent.push_x = self.x_vel # noqa
        if hasattr(ent, "push_y"):
            ent.push_y = self.y_vel # noqa
        return self.is_blocking

    def move(
            self: MovingBlock,
            dx:   float,
            dy:   float,
    ) -> None:
        """Move the block by the given deltas, clamping to level bounds and the current waypoint."""
        if self.rect:
            if dx != 0:
                if self.rect.left + dx < self.level.level_bounds[0][0]:
                    self.rect.left   = self.rect.width
                    self.x_vel       = 0.0
                    self.x_remainder = 0.0
                elif self.rect.right + dx > self.level.level_bounds[1][0]:
                    self.rect.right  = self.level.level_bounds[1][0] - self.rect.width
                    self.x_vel       = 0.0
                    self.x_remainder = 0.0
                else:
                    self.carry_x(dx)

            if dy != 0:
                if self.rect.top + dy < self.level.level_bounds[0][1]:
                    self.y_vel *= -0.5
                    self.y_remainder = 0.0
                elif self.rect.top + dy > self.level.level_bounds[1][1]:
                    self.y_vel       = 0.0
                    self.y_remainder = 0.0
                elif self.patrol_path:
                    target   = self.rect.y + self.y_remainder + dy
                    waypoint = self.patrol_path[self.patrol_path_index].y
                    if (self.y_vel > 0 and target > waypoint) or (self.y_vel < 0 and target < waypoint):
                        self.rect.y      = int(waypoint)
                        self.y_remainder = 0.0
                    else:
                        self.carry_y(dy)
        return None

    def loop(
            self:  MovingBlock,
            dtime: float,
    ) -> float:
        """Advance the block's motion for one frame and run the base entity loop."""
        if self.is_enabled and not self.hold:
            if not self.should_move_horiz:
                self.x_vel = 0.0

            if not self.should_move_vert:
                self.y_vel = 0.0

            if self.x_vel != 0 or self.y_vel != 0:
                if self.level.player.is_slow_time:
                    self.x_vel /= 2
                    self.y_vel /= 2

                riders = self.__riders__(dtime) if self.y_vel > 0 else []
                self.move(self.x_vel * dtime, self.y_vel * dtime)
                for rider in riders:
                    self.__carry_rider__(rider)
        return super().loop(dtime)

    def __riders__(
            self:  MovingBlock,
            dtime: float,
    ) -> list:
        """Return the actors standing on top of this block (feet within one frame's travel of its top)."""
        tolerance = math.ceil(abs(self.y_vel) * dtime) + 2
        riders    = []
        for actor in [self.level.player] + list(getattr(self.level, "enemies", [])):
            rect = getattr(actor, "rect", None)
            if (rect and actor.y_vel >= 0
                    and abs(rect.bottom - self.rect.top) <= tolerance
                    and rect.left + (rect.width // 4) <= self.rect.right
                    and rect.right - (rect.width // 4) >= self.rect.left):
                riders.append(actor)
        return riders

    def __carry_rider__(
            self:  MovingBlock,
            rider: Actor,
    ) -> None:
        """Keep a rider's feet on this block's top as it descends, instead of letting them free-fall after it.

        Actors update before blocks each frame, so a descending block always drops out from under its rider; left
        to gravity, the rider fell, caught up, landed and fell again (a visible hop every few frames).
        """
        if self.rect and rider.rect:
            rider.rect.bottom = self.rect.top
            rider.y_vel       = 0.0
            rider.y_remainder = 0.0
        return None


class Door(MovingBlock):
    VELOCITY_TARGET = 500

    def __init__(
            self:             Door,
            level:            Level,
            controller:       Controller,
            x:                float,
            y:                float,
            width:            float,
            height:           float,
            image_master:     dict,
            audios:           dict,
            is_stacked:       bool,
            speed:            float      = VELOCITY_TARGET,
            direction:        int        = -1,
            is_locked:        bool       = False,
            coord_x:          int        = 0,
            coord_y:          int        = 0,
            locked_coord_x:   int | None = None,
            locked_coord_y:   int | None = None,
            unlocked_coord_x: int | None = None,
            unlocked_coord_y: int | None = None,
            name:             str        = "Door",
    ) -> None:
        """Initialize a sliding door with optional distinct locked and unlocked sprites."""
        super().__init__(
            level,
            controller,
            x,
            y,
            width,
            height,
            image_master,
            audios,
            is_stacked,
            speed   = speed,
            coord_x = coord_x,
            coord_y = coord_y,
            name    = name,
        )
        if is_locked:
            self.is_locked = True
            if locked_coord_x is not None and locked_coord_y is not None and unlocked_coord_x is not None and unlocked_coord_y is not None:
                self.locked_sprite   = self.load_image(ASSETS_FOLDER / "Terrain" / "Terrain.png", width, height, image_master, locked_coord_x, locked_coord_y, retro = self.level.retro)
                self.locked_mask     = pygame.mask.from_surface(self.locked_sprite) if self.locked_sprite else None
                self.unlocked_sprite = self.load_image(ASSETS_FOLDER / "Terrain" / "Terrain.png", width, height, image_master, unlocked_coord_x, unlocked_coord_y, retro = self.level.retro)
                self.unlocked_mask   = pygame.mask.from_surface(self.unlocked_sprite) if self.unlocked_sprite else None
                self.sprite          = self.locked_sprite
                self.mask            = self.locked_mask
            else:
                self.locked_sprite = self.unlocked_sprite = self.sprite
                self.locked_mask   = self.unlocked_mask   = self.mask
        else:
            self.is_locked = False
            if locked_coord_x is not None and locked_coord_y is not None and unlocked_coord_x is not None and unlocked_coord_y is not None:
                self.locked_sprite   = self.load_image(ASSETS_FOLDER / "Terrain" / "Terrain.png", width, height, image_master, locked_coord_x, locked_coord_y, retro = self.level.retro)
                self.locked_mask     = pygame.mask.from_surface(self.locked_sprite) if self.locked_sprite else None
                self.unlocked_sprite = self.load_image(ASSETS_FOLDER / "Terrain" / "Terrain.png", width, height, image_master, unlocked_coord_x, unlocked_coord_y, retro = self.level.retro)
                self.unlocked_mask   = pygame.mask.from_surface(self.unlocked_sprite) if self.unlocked_sprite else None
                self.sprite          = self.unlocked_sprite
                self.mask            = self.unlocked_mask
            else:
                self.locked_sprite = self.unlocked_sprite = self.sprite
                self.locked_mask   = self.unlocked_mask   = self.mask
        self.patrol_path_open   = [PathPoint(x, y + (height * direction))]
        self.patrol_path_closed = [PathPoint(x, y)]
        self.is_open            = False
        self.direction          = self.facing = MovementDirection.LEFT

    def save(
            self: Door,
    ) -> dict:
        """Return the door's position and path progress, plus whether it is open and whether it is locked."""
        data = super().save()
        data[self.name].update({"is_open": self.is_open, "is_locked": self.is_locked})
        return data

    def load(
            self: Door,
            data: dict[str, Any],
    ) -> None:
        """Restore the door mid-slide, heading the way it was going, with the sprite for its lock state; quietly,
        unlike open() and close()."""
        if data.get("is_open") is not None:
            self.is_open     = data["is_open"]
            self.patrol_path = self.patrol_path_open if self.is_open else self.patrol_path_closed
        if data.get("is_locked") is not None:
            if data["is_locked"]:
                self.lock()
            else:
                self.unlock()
        super().load(data)
        return None

    def open(
            self: Door,
    ) -> None:
        """Open the door if unlocked, playing the appropriate sound."""
        if not self.is_locked:
            self.patrol_path = self.patrol_path_open
            self.is_open     = True
            self.play_sound("door")
        else:
            self.play_sound("door_locked")
        return None

    def close(
            self: Door,
    ) -> None:
        """Close the door and play the door sound."""
        self.patrol_path = self.patrol_path_closed
        self.is_open     = False
        self.play_sound("door")
        return None

    def toggle_open(
            self: Door,
    ) -> None:
        """Toggle the door open or closed (only opening if unlocked)."""
        if self.is_open:
            self.close()
        elif not self.is_locked:
            self.open()
        return None

    def unlock(
            self: Door,
    ) -> None:
        """Unlock the door and switch to its unlocked sprite."""
        self.is_locked = False
        self.sprite    = self.unlocked_sprite
        self.mask      = self.unlocked_mask
        return None

    def lock(
            self: Door,
    ) -> None:
        """Lock the door and switch to its locked sprite."""
        self.is_locked = True
        self.sprite    = self.locked_sprite
        self.mask      = self.locked_mask
        return None

    def toggle_lock(
            self: Door,
    ) -> None:
        """Toggle the door's locked state."""
        if self.is_locked:
            self.unlock()
        else:
            self.lock()
        return None

    def collide(
            self: Door,
            ent:  Entity,
    ) -> bool:
        """Open the door for entities that can open doors and are touching it from below."""
        if ent.abilities and ent.abilities.get("can_open_doors") is not None and ent.abilities["can_open_doors"] and ent.rect and self.rect and ent.rect.bottom > self.rect.top:
            self.open()
        return True

    def loop(
            self:  Door,
            dtime: float,
    ) -> float:
        """Sync the door's sprite to its lock state and close it once the player is far away."""
        if (self.is_locked and self.sprite == self.unlocked_sprite) or (not self.is_locked and self.sprite == self.locked_sprite):
            self.is_locked = not self.is_locked
            self.toggle_lock()
        if not self.is_open and self.rect and self.rect.y == self.patrol_path_closed[0].y:
            return 0.0
        else:
            if self.rect and self.level.player.rect and math.dist((self.level.player.rect.centerx, self.level.player.rect.centery), (self.rect.centerx, self.rect.centery)) > math.sqrt(self.rect.height ** 2 + (1.5 * self.rect.width) ** 2):
                self.close()
            return super().loop(dtime)


class MovableBlock(Block):
    def __init__(
            self:         MovableBlock,
            level:        Level,
            controller:   Controller,
            x:            float,
            y:            float,
            width:        float,
            height:       float,
            image_master: dict,
            audios:       dict,
            is_stacked:   bool,
            coord_x:      int = 0,
            coord_y:      int = 0,
            name:         str = "MovableBlock",
    ) -> None:
        """Initialize a player-pushable block that resets if it falls off the map."""
        super().__init__(level, controller, x, y, width, height, image_master, audios, is_stacked, coord_x = coord_x, coord_y = coord_y, name = name)
        self.start_x, self.start_y = int(x), int(y)
        self.x_vel = self.y_vel = self.push_x = self.push_y = 0.0
        self.should_move_horiz = self.should_move_vert = True

    def save(
            self: MovableBlock,
    ) -> dict:
        """Return where the block has been pushed to, and how it is moving."""
        return {
            self.name: {
                "hp":       self.hp,
                **self.save_position(),
                "velocity": (self.x_vel, self.y_vel),
                "push_x":   self.push_x,
            },
        }

    def load(
            self: MovableBlock,
            data: dict[str, Any],
    ) -> None:
        """Restore where the block was pushed to, and how it was moving."""
        super().load(data)
        self.load_position(data)
        if data.get("velocity") is not None:
            self.x_vel, self.y_vel = data["velocity"]
        self.load_attribute(data, "push_x")
        return None

    def collide(
            self: MovableBlock,
            ent:  Entity,
    ) -> bool:
        """Transfer this block's velocity to a pushable colliding entity."""
        if hasattr(ent, "push_x"):
            ent.push_x = self.x_vel # noqa
        if hasattr(ent, "push_y") and self.rect and ent.rect and self.rect.top >= ent.rect.bottom:
            ent.push_y = self.y_vel # noqa
        return True

    def get_collisions(
            self: MovableBlock,
    ) -> None:
        """Resolve collisions against nearby blocks and hazards, halting motion on contact."""
        self.should_move_horiz = self.should_move_vert = True
        if self.rect:
            for ent in self.level.get_entities_in_range((self.rect.x, self.rect.y), blocks_only = True, include_hazards = True):
                if ent != self and pygame.sprite.collide_rect(self, ent): # noqa
                    if pygame.sprite.collide_mask(self, ent) and ent.collide(self): # noqa
                        self.collide(ent)
                        overlap = self.rect.clip(ent.rect)
                        if overlap.width < overlap.height:
                            if self.x_vel <= 0 and self.rect.left == overlap.left:
                                self.rect.left         = ent.rect.right
                                self.should_move_horiz = False
                                self.x_remainder       = 0.0
                            elif self.x_vel >= 0 and self.rect.right == overlap.right:
                                self.rect.right        = ent.rect.left
                                self.should_move_horiz = False
                                self.x_remainder       = 0.0
                        if overlap.width > overlap.height:
                            if self.y_vel > 0 and self.rect.bottom == overlap.bottom:
                                self.should_move_vert = False
                            elif self.y_vel < 0 and self.rect.top == overlap.top:
                                self.rect.top    = ent.rect.bottom
                                self.y_vel      *= -0.5
                                self.y_remainder = 0.0
                if not self.should_move_horiz and not self.should_move_vert:
                    break
        return None

    def move(
            self: MovableBlock,
            dx:   float,
            dy:   float,
    ) -> None:
        """Move the block by the given deltas, resetting to its start if it falls off the map."""
        if self.rect:
            if dx != 0:
                if self.rect.left + dx < self.level.level_bounds[0][0]:
                    self.rect.left   = self.rect.width
                    self.x_vel       = 0.0
                    self.x_remainder = 0.0
                elif self.rect.right + dx > self.level.level_bounds[1][0]:
                    self.rect.right  = self.level.level_bounds[1][0] - self.rect.width
                    self.x_vel       = 0.0
                    self.x_remainder = 0.0
                else:
                    self.carry_x(dx)

            if dy != 0:
                if self.rect.top + dy < self.level.level_bounds[0][1]:
                    self.y_vel      *= -0.5
                    self.y_remainder = 0.0
                elif self.rect.top + dy > self.level.level_bounds[1][1]:
                    self.rect.x      = self.start_x
                    self.rect.y      = self.start_y
                    self.x_vel       = 0.0
                    self.x_remainder = self.y_remainder = 0.0
                else:
                    self.carry_y(dy)
        return None

    def loop(
            self:  MovableBlock,
            dtime: float,
    ) -> float:
        """Apply push/gravity, resolve collisions, and run the base entity loop."""
        self.push_x *= max(0.0, 1 - (2 * dtime))
        self.push_y = 0.0
        self.get_collisions()
        if not self.should_move_horiz:
            self.x_vel = 0.0

        if self.should_move_vert:
            self.y_vel += self.gravity * dtime
        else:
            self.y_vel       = 0.0
            self.y_remainder = 0.0

        if self.x_vel + self.push_x != 0.0 or self.y_vel + self.push_y != 0.0:
            self.move((self.x_vel + self.push_x) * dtime, (self.y_vel + self.push_y) * dtime)

        return super().loop(dtime)


class Hazard(Block):
    ATTACK_DAMAGE = 99

    def __init__(
            self:          Hazard,
            level:         Level,
            controller:    Controller,
            x:             float,
            y:             float,
            width:         float,
            height:        float,
            image_master:  dict,
            sprite_master: dict,
            audios:        dict,
            difficulty:    float,
            hit_sides:     str        = "UDLR",
            sprite:        str | None = None,
            coord_x:       int        = 0,
            coord_y:       int        = 0,
            attack_damage: float      = ATTACK_DAMAGE,
            name:          str        = "Hazard",
    ) -> None:
        """Initialize a damaging hazard with animated sprites and active hit sides."""
        super().__init__(
            level,
            controller,
            x,
            (y + width - height),
            width,
            height,
            image_master,
            audios,
            False,
            coord_x = coord_x,
            coord_y = coord_y,
            name    = name,
        )
        self.difficulty    = difficulty
        self.difficulty    = difficulty
        self.attack_damage = attack_damage * difficulty
        self.is_attacking  = True
        self.hit_sides     = hit_sides.upper()
        if sprite is not None:
            avail_sprites = load_sprite_sheets("Sprites", sprite, sprite_master, direction = False, retro = self.level.retro)
            if self.level.retro and avail_sprites.get("ANIMATE_RETRO") is not None:
                self.sprites = avail_sprites["ANIMATE_RETRO"]
            else:
                self.sprites = avail_sprites["ANIMATE"]
        else:
            self.sprites = [self.sprite]
        self.animation_count: float = 0.0
        self.sprite          = None
        self.update_sprite()
        self.update_geo()

    def set_difficulty(
            self:  Hazard,
            scale: float,
    ) -> None:
        if scale == self.difficulty:
            return None

        if self.attack_damage is not None:
            self.attack_damage *= scale / self.difficulty
        self.difficulty     = scale
        return None

    def update_sprite(
            self: Hazard,
    ) -> int:
        """Advance the hazard's animation and return the active frame index."""
        active_index = math.floor((self.animation_count / Hazard.ANIMATION_DELAY) % len(self.sprites))
        if active_index >= len(self.sprites):
            active_index         = 0
            self.animation_count = 0
        self.sprite = self.sprites[active_index]
        return active_index

    def update_geo(
            self: Hazard,
    ) -> None:
        """Recompute the hazard's rect and collision mask from its current sprite."""
        if self.sprite and self.rect:
            self.rect = self.sprite.get_rect(topleft=(self.rect.x, self.rect.y))
            self.mask = pygame.mask.from_surface(self.sprite) if self.sprite else None
        return None

    def loop(
            self:  Hazard,
            dtime: float,
    ) -> float:
        """Advance the hazard's animation and run the base entity loop."""
        self.animation_count += dtime
        return super().loop(dtime)

    def draw(
            self:          Hazard,
            win:           pygame.Surface,
            offset_x:      float,
            offset_y:      float,
            master_volume: dict[str, float],
    ) -> None:
        """Update and blit the hazard's animated sprite if it is within view."""
        if self.rect:
            adj_x = self.rect.x - offset_x
            adj_y = self.rect.y - offset_y
            if -self.rect.width < adj_x <= win.get_width() and -self.rect.height < adj_y <= win.get_height():
                self.update_sprite()
                self.update_geo()
                if self.sprite:
                    win.blit(self.sprite, (adj_x, adj_y))
        return None


class MovingHazard(MovingBlock, Hazard):
    VELOCITY_TARGET = 500
    ATTACK_DAMAGE   = 99

    def __init__(
            self:          MovingHazard,
            level:         Level,
            controller:    Controller,
            x:             float,
            y:             float,
            width:         float,
            height:        float,
            image_master:  dict,
            sprite_master: dict,
            audios:        dict,
            difficulty:    float,
            is_stacked:    bool,
            speed:         float                  = VELOCITY_TARGET,
            path:          list[PathPoint] | None = None,
            hit_sides:     str                    = "UDLR",
            sprite:        str | None             = None,
            coord_x:       int                    = 0,
            coord_y:       int                    = 0,
            attack_damage: float                  = ATTACK_DAMAGE,
            name:          str                    = "MovingHazard",
    ) -> None:
        """Initialize a hazard that travels along a path while dealing damage."""
        MovingBlock.__init__(
            self,
            level,
            controller,
            x,
            y,
            width,
            height,
            image_master,
            audios,
            is_stacked,
            hold_for_collision = False,
            speed              = speed,
            path               = path,
            coord_x            = coord_x,
            coord_y            = coord_y,
            name               = name,
        )
        self.difficulty    = difficulty
        self.attack_damage = attack_damage * difficulty
        self.is_attacking  = True
        self.hit_sides     = hit_sides.upper()
        if sprite is not None:
            avail_sprites = load_sprite_sheets("Sprites", sprite, sprite_master, direction = False, retro = self.level.retro)
            if self.level.retro and avail_sprites.get("ANIMATE_RETRO") is not None:
                self.sprites = avail_sprites["ANIMATE_RETRO"]
            else:
                self.sprites = avail_sprites["ANIMATE"]
        else:
            self.sprites = [self.sprite]
        self.animation_count: float = 0.0
        self.sprite          = None
        self.update_sprite()

    def loop(
            self:  MovingHazard,
            dtime: float,
    ) -> float:
        """Advance the moving hazard using the MovingBlock loop."""
        return MovingBlock.loop(self, dtime)


class FallingHazard(Hazard):
    ATTACK_DAMAGE  = 99
    RESET_DELAY    = 2.5
    LANDING_EFFECT = 0.05

    def __init__(
            self:          FallingHazard,
            level:         Level,
            controller:    Controller,
            x:             float,
            y:             float,
            width:         float,
            height:        float,
            image_master:  dict,
            sprite_master: dict,
            audios:        dict,
            difficulty:    float,
            hit_sides:     str        = "D",
            drop_x:        float      = 0,
            drop_y:        float      = 0,
            fire_once:     bool       = True,
            sprite:        str | None = None,
            coord_x:       int        = 0,
            coord_y:       int        = 0,
            attack_damage: float      = ATTACK_DAMAGE,
            name:          str        = "FallingHazard",
    ) -> None:
        """Initialize a hazard that drops when the player passes beneath its trigger zone."""
        super().__init__(
            level,
            controller,
            x,
            y,
            width,
            height,
            image_master,
            sprite_master,
            audios,
            difficulty,
            hit_sides     = hit_sides,
            sprite        = sprite,
            coord_x       = coord_x,
            coord_y       = coord_y,
            attack_damage = attack_damage,
            name          = name,
        )
        self.start_x     = self.rect.x if self.rect else 0
        self.start_y     = self.rect.y if self.rect else 0
        self.drop_x      = drop_x
        self.drop_y      = drop_y
        self.fire_once   = fire_once
        self.has_fired:   bool  = False
        self.should_fire: bool  = False
        self.y_vel:       float = 0.0
        # pygame.Rect is integer-only, so the sub-pixel part of each step is carried
        # here rather than being truncated away frame by frame.
        self.fall_offset: float = 0.0
        self.resting_on:  Entity | None = None   # What it last landed on, so landing effects play once per contact.
        # The name of what it rested on when the game was saved: resolved on its first frame after a reload (when
        # everything has its loaded position), so landing back on it doesn't replay the landing effects.
        self.resting_on_name: str | None = None
        self.cooldowns.update({"reset_time": 0.0, "landing_effect": 0.0})
        # A fire-once hazard that has fallen is gone, so it is missing from the save: don't rebuild it on a reload.
        self.purgeable_on_load = fire_once

    def save(
            self: FallingHazard,
    ) -> dict:
        """Return where the hazard is, whether it has dropped, and how its fall and reset are going."""
        return {
            self.name: {
                "hp":          self.hp,
                **self.save_position(),
                "has_fired":   self.has_fired,
                "should_fire": self.should_fire,
                "y_vel":       self.y_vel,
                "fall_offset": self.fall_offset,
                "reset_time":  self.cooldowns["reset_time"],
                "resting_on":  getattr(self.resting_on, "name", None),
            },
        }

    def load(
            self: FallingHazard,
            data: dict[str, Any],
    ) -> None:
        """Restore the hazard mid-fall, landed, or waiting to reset, as it was when saved."""
        super().load(data)
        self.load_position(data)
        self.load_attribute(data, "has_fired")
        self.load_attribute(data, "should_fire")
        self.load_attribute(data, "y_vel")
        self.load_attribute(data, "fall_offset")
        if data.get("reset_time") is not None:
            self.cooldowns["reset_time"] = data["reset_time"]
        self.resting_on      = None
        self.resting_on_name = data.get("resting_on")
        self.update_sprite()
        return None

    @property
    def is_falling(
            self: FallingHazard,
    ) -> bool:
        """Return whether the hazard is dropping (or has just been knocked loose and is about to)."""
        return (self.has_fired or self.should_fire) and self.cooldowns["reset_time"] <= 0

    def __carry_riders__(
            self: FallingHazard,
    ) -> None:
        """Bring any hazards resting on this one along with it, all the way up the stack.

        Hazards update in a fixed order, so one riding on another could otherwise only follow where the lower one
        was last frame, trailing it by a few pixels.
        """
        column = self.level.falling_hazards.get(int(self.rect.x / self.level.block_size)) if self.rect else None
        for rider in list(column or []):
            if rider is not self and rider.resting_on is self and rider.rect and rider.is_falling:
                rider.rect.bottom = self.rect.top
                rider.y_vel       = self.y_vel
                rider.fall_offset = 0.0
                rider.__carry_riders__()
        return None

    def __first_blocker__(
            self: FallingHazard,
            step: int,
    ) -> Entity | None:
        """Return the highest thing under the hazard that this frame's fall of `step` px would reach, if any."""
        ents = self.level.get_entities_in_range((self.rect.x, self.rect.y + step), blocks_only=True)
        # falling hazards in the same column too, so one can land on (and knock loose) another
        column = self.level.falling_hazards.get(int(self.rect.x / self.level.block_size))
        if column is not None:
            ents = ents + list(column)
        blocker, blocker_top = None, None
        for ent in ents:
            rect = getattr(ent, "rect", None)
            if ent is self or not rect or rect.right <= self.rect.left or rect.left >= self.rect.right:
                continue
            # anything whose top lies within this frame's fall (or that it is already overlapping)
            if rect.top < self.rect.bottom + step + 1 and rect.bottom > self.rect.bottom - 1:
                if blocker_top is None or rect.top < blocker_top:
                    blocker, blocker_top = ent, rect.top
        return blocker

    def update_sprite(
            self: FallingHazard,
    ) -> int:
        """Choose the falling, landed, or animated idle frame and return its index."""
        if hasattr(self, "has_fired") and self.has_fired:
            if self.y_vel != 0:
                active_index = -2
            else:
                active_index = -1 # noqa
        else:
            active_index = math.floor((self.animation_count / FallingHazard.ANIMATION_DELAY) % (len(self.sprites) - 2))
            if active_index >= len(self.sprites) - 2:
                active_index         = 0
                self.animation_count = 0
        self.sprite = self.sprites[active_index]
        return active_index

    def loop(
            self:  FallingHazard,
            dtime: float,
    ) -> float:
        """Handle triggering, falling, landing on other hazards, and resetting."""
        dtime_offset = 0.0
        if not self.has_fired:
            if self.rect and self.level.player.rect and abs(self.level.player.rect.x - self.rect.x) <= self.drop_x and self.level.player.rect.top >= self.rect.bottom and abs(self.level.player.rect.y - self.rect.y) <= self.drop_y:
                self.should_fire = True

            if self.should_fire:
                self.has_fired = True
                self.play_sound("block_drop")
            else:
                self.animation_count += dtime
                return dtime_offset

        should_reset  = bool(self.cooldowns["reset_time"] > 0)
        dtime_offset += super().loop(dtime)
        should_reset  = should_reset and bool(self.cooldowns["reset_time"] <= 0)

        if should_reset:
            self.should_fire = False
            if self.fire_once:
                self.die()
                return dtime_offset
            else:
                self.rect.x      = self.start_x
                self.rect.y      = self.start_y
                self.has_fired   = False
                self.y_vel       = 0
                self.fall_offset = 0.0
                self.resting_on  = None

        if self.rect and self.has_fired and self.cooldowns["reset_time"] <= 0:
            self.y_vel += self.gravity * dtime
            total = self.fall_offset + (self.y_vel * dtime)
            step  = int(total)

            # Sweep this frame's fall before taking it and stop exactly on whatever is in the way. Collision used to
            # be checked after the fact, so a hazard sank up to a frame's fall into what it hit and was then snapped
            # back up onto it -- a visible upward hop on every landing, repeated at each link of a cascade.
            blocker = self.__first_blocker__(step)
            if self.resting_on_name is not None:
                if blocker is not None and getattr(blocker, "name", None) == self.resting_on_name:
                    self.resting_on = blocker       # still sitting where it was saved: not a fresh landing
                self.resting_on_name = None
            if blocker is None:
                self.resting_on   = None
                self.fall_offset  = total - step
                self.rect.y      += step
            else:
                self.rect.bottom = blocker.rect.top
                self.fall_offset = 0.0
                if blocker is not self.resting_on:
                    self.resting_on = blocker
                    self.play_sound("block_land")
                    self.level.visual_effects_manager.spawn( # noqa
                        VisualEffect(
                            self,
                            self.level.visual_effects_manager.image_master, # noqa
                            image_name = "LANDBURST", # noqa
                            direction  = ImageDirection.BOTTOM,
                            alpha      = 128,
                            scale      = (self.rect.width * 2, self.rect.height / 2),
                        ),
                        time = FallingHazard.LANDING_EFFECT,
                    )
                    if isinstance(blocker, FallingHazard) and not blocker.has_fired:
                        blocker.should_fire = True     # knock it loose: the cascade
                if isinstance(blocker, FallingHazard) and blocker.is_falling:
                    self.y_vel = blocker.y_vel       # ride down on it rather than stopping dead and re-hitting it
                else:
                    self.y_vel = 0
                    if not (isinstance(blocker, FallingHazard) and blocker.should_fire and not blocker.has_fired):
                        self.cooldowns["reset_time"] += FallingHazard.RESET_DELAY
            self.__carry_riders__()

            if self.rect.y > self.level.level_bounds[1][1]:
                self.cooldowns["reset_time"] += FallingHazard.RESET_DELAY

        return dtime_offset
