from __future__ import annotations
from typing import Any, TYPE_CHECKING
import time
import pygame

from Block import (
    Block,
    Hazard,
)
from Entity import Entity
from Helpers import (
    ASSETS_FOLDER,
    display_text,
    handle_exception,
    load_text_from_file,
    set_property,
)

if TYPE_CHECKING:
    from Controller import Controller
    from Level import Level


class Trigger(Entity):
    # Whether a level revert un-fires the trigger, so the player can set it off again. Triggers with lasting effects
    # do (a door unlocked, an entity spawned, an objective switched on), since what they changed is reverted with the
    # level, and so do text, cinematic and sound triggers, which replay. The rest stay fired: achievements, saves,
    # level changes and swaps, camera moves, Discord status and reverts happen once, whatever the player does after.
    REVERTS_WITH_LEVEL: bool = False

    def __init__(
            self:       Trigger,
            level:      Level,
            controller: Controller,
            x:          float,
            y:          float,
            width:      float,
            height:     float,
            value:      Any,
            fire_once:  bool = True,
            name:       str  = "Trigger",
    ) -> None:
        """Initialize a trigger region and load its configured input value."""
        super().__init__(
            level,
            controller,
            x,
            y,
            width,
            height,
            name = name,
        )
        self.fire_once = fire_once
        self.has_fired = False
        self.value     = self.__load_input__(value)

    def save(
            self: Trigger,
    ) -> dict[str, dict[str, bool]] | None: # noqa
        """Return the trigger's fired state, or None if it has not fired."""
        return {self.name: {"has_fired": self.has_fired}} if self.has_fired else None

    def load( # noqa
            self: Trigger,
            info: dict[str, Any],
    ) -> None:
        """Restore the trigger's fired state from saved data."""
        self.has_fired = info["has_fired"]
        return None

    def snapshot(
            self: Trigger,
    ) -> dict[str, Any]:
        """Return the trigger's revert-point state: whether it had fired."""
        return {"has_fired": self.has_fired}

    def restore_snapshot(
            self: Trigger,
            data: dict[str, Any],
    ) -> None:
        """Un-fire the trigger if it reverts with the level; one that does not revert keeps its current state."""
        if self.REVERTS_WITH_LEVEL:
            self.has_fired = data["has_fired"]
        return None

    def restore(
            self: Trigger,
    ) -> None:
        """Re-apply what firing this trigger left behind in the level, without firing it again.

        Called when a save is loaded, for triggers that had fired. Lasting changes (an elevator switched on, a door
        unlocked, an entity spawned) are rebuilt here; one-off events (cinematics, text, sounds, camera moves,
        achievements, saves, level changes) are not replayed. The base trigger leaves nothing behind.
        """
        return None

    @staticmethod
    def __unpack_input__(
            value: dict,
    ) -> tuple[Any, Any]:
        """Split a packed input dict into its reference and input components."""
        return value["ref"], value["input"]

    def __load_input__(
            self:  Trigger,
            value: Any,
    ) -> Any:
        """Process and return the trigger's raw input value (identity by default)."""
        return value

    def collide(
            self: Trigger,
            ent:  Entity | None,
    ) -> float: # noqa
        """Handle the player entering the trigger (no-op for the base trigger)."""
        return 0.0

    def draw(
            self:          Trigger,
            win:           pygame.Surface,
            offset_x:      float,
            offset_y:      float,
            master_volume: dict,
    ) -> None:
        """Triggers are invisible and draw nothing."""
        return None


class AchievementTrigger(Trigger):
    def __init__(
            self:       AchievementTrigger,
            level:      Level,
            controller: Controller,
            x:          float,
            y:          float,
            width:      float,
            height:     float,
            value:      Any,
            fire_once:  bool = True,
            name:       str  = "AchievementTrigger",
    ) -> None:
        """Initialize a trigger that unlocks a Steam achievement when fired."""
        super().__init__(level, controller, x, y, width, height, value, fire_once = fire_once, name = name)

    def collide(
            self: AchievementTrigger,
            ent:  Entity | None,
    ) -> float:
        """Unlock the configured achievement, returning the frame-time offset."""
        if self.fire_once and self.has_fired:
            return 0.0
        else:
            start          = time.perf_counter()
            self.has_fired = True
            if self.controller.steamworks and not self.controller.steamworks.UserStats.GetAchievement(self.value):
                self.controller.steamworks.UserStats.SetAchievement(self.value)
                self.controller.should_store_steam_stats = True
            return time.perf_counter() - start


class CameraToPlayerTrigger(Trigger):
    def __init__(
            self:       CameraToPlayerTrigger,
            level:      Level,
            controller: Controller,
            x:          float,
            y:          float,
            width:      float,
            height:     float,
            value:      Any,
            fire_once:  bool = True,
            name:       str  = "CameraToPlayerTrigger",
    ) -> None:
        """Initialize a trigger that returns the camera to the player."""
        super().__init__(level, controller, x, y, width, height, value, fire_once = fire_once, name = name)

    def collide(
            self: CameraToPlayerTrigger,
            ent:  Entity | None,
    ) -> float:
        """Clear any scroll-to-point target, returning the frame-time offset."""
        if self.fire_once and self.has_fired:
            return 0.0
        else:
            start          = time.perf_counter()
            self.has_fired = True
            self.controller.should_scroll_to_point = None
            return time.perf_counter() - start


class CameraToPointTrigger(Trigger):
    def __init__(
            self:       CameraToPointTrigger,
            level:      Level,
            controller: Controller,
            x:          float,
            y:          float,
            width:      float,
            height:     float,
            value:      Any,
            fire_once:  bool = True,
            name:       str  = "CameraToPointTrigger",
    ) -> None:
        """Initialize a trigger that scrolls the camera to a fixed point."""
        super().__init__(level, controller, x, y, width, height, value, fire_once = fire_once, name = name)

    def __load_input__(
            self:  CameraToPointTrigger,
            value: dict,
    ) -> dict[str, Any]:
        """Resolve the target coordinates (in pixels) and dwell time from the packed input."""
        block_size, input_unpacked = self.__unpack_input__(value)
        txt = input_unpacked["coords"].split(" ")
        return {"coords": (int(txt[0]) * block_size, int(txt[1]) * block_size), "time": (0.0 if input_unpacked.get("time") is None else input_unpacked["time"])}

    def collide(
            self: CameraToPointTrigger,
            ent:  Entity | None,
    ) -> float:
        """Set the camera scroll-to-point target, returning the frame-time offset."""
        if self.fire_once and self.has_fired:
            return 0.0
        else:
            start          = time.perf_counter()
            self.has_fired = True
            self.controller.should_scroll_to_point = self.value
            return time.perf_counter() - start


class CameraToEntityTrigger(Trigger):
    def __init__(
            self:       CameraToEntityTrigger,
            level:      Level,
            controller: Controller,
            x:          float,
            y:          float,
            width:      float,
            height:     float,
            value:      Any,
            fire_once:  bool = True,
            name:       str  = "CameraToEntityTrigger",
    ) -> None:
        """Initialize a trigger that scrolls the camera to an entity, optionally holding a freeze frame on arrival."""
        super().__init__(level, controller, x, y, width, height, value, fire_once = fire_once, name = name)

    def __load_input__(
            self:  CameraToEntityTrigger,
            value: dict | None,
    ) -> dict[str, Any]:
        """Read the target entity's name, the dwell time, and the freeze frame's length (0 for none)."""
        value = value or {}
        return {
            "target":      str(value.get("target") or ""),
            "time":        float(value.get("time") or 0.0),
            "freeze_time": float(value.get("freeze_time") or 0.0),
        }

    def find_target(
            self: CameraToEntityTrigger,
    ) -> Entity | None:
        """The level entity the camera goes to: the first whose name starts with the target name (as PropertyTrigger
        matches), so it is found when fired, including one spawned since the level loaded."""
        name = self.value["target"].casefold()
        if not name:
            return None
        return next((ent for ent in self.level.entities if ent.name.casefold().startswith(name) and ent.rect is not None), None)

    def collide(
            self: CameraToEntityTrigger,
            ent:  Entity | None,
    ) -> float:
        """Set the camera to scroll to the target entity and follow it, returning the frame-time offset."""
        if self.fire_once and self.has_fired:
            return 0.0
        else:
            start          = time.perf_counter()
            self.has_fired = True
            target         = self.find_target()
            if target is not None:
                # A fresh dict each time: the engine marks it once the freeze frame has been shown.
                self.controller.should_scroll_to_point = {"entity": target, "time": self.value["time"], "freeze_time": self.value["freeze_time"]}
            return time.perf_counter() - start


class ChangeLevelTrigger(Trigger):
    def __init__(
            self:       ChangeLevelTrigger,
            level:      Level,
            controller: Controller,
            x:          float,
            y:          float,
            width:      float,
            height:     float,
            value:      Any,
            fire_once:  bool = True,
            name:       str  = "ChangeLevelTrigger",
    ) -> None:
        """Initialize a trigger that advances to another level."""
        super().__init__(level, controller, x, y, width, height, value, fire_once = fire_once, name = name)

    def collide(
            self: ChangeLevelTrigger,
            ent:  Entity | None,
    ) -> float:
        """Queue the next level, returning the frame-time offset."""
        if self.fire_once and self.has_fired:
            return 0.0
        else:
            start          = time.perf_counter()
            self.has_fired = True
            if isinstance(self.value, str):
                self.controller.next_level = self.value.upper()
            return time.perf_counter() - start


class CinematicTrigger(Trigger):
    REVERTS_WITH_LEVEL = True    # replays after the player dies, if they set it off again

    def __init__(
            self:       CinematicTrigger,
            level:      Level,
            controller: Controller,
            x:          float,
            y:          float,
            width:      float,
            height:     float,
            value:      Any,
            fire_once:  bool = True,
            name:       str  = "CinematicTrigger",
    ) -> None:
        """Initialize a trigger that queues a cinematic."""
        super().__init__(level, controller, x, y, width, height, value, fire_once = fire_once, name = name)

    def collide(
            self: CinematicTrigger,
            ent:  Entity | None,
    ) -> float:
        """Queue the configured cinematic, returning the frame-time offset."""
        if self.fire_once and self.has_fired:
            return 0.0
        else:
            start          = time.perf_counter()
            self.has_fired = True
            if self.level.cinematics and self.level.cinematics.get(self.value):
                self.level.cinematics.queue(self.value)
            return time.perf_counter() - start


class DiscordStatusTrigger(Trigger):
    def __init__(
            self:       DiscordStatusTrigger,
            level:      Level,
            controller: Controller,
            x:          float,
            y:          float,
            width:      float,
            height:     float,
            value:      Any,
            fire_once:  bool = True,
            name:       str  = "DiscordStatusTrigger",
    ) -> None:
        """Initialize a trigger that updates the Discord rich-presence status."""
        super().__init__(level, controller, x, y, width, height, value, fire_once = fire_once, name = name)

    def __load_input__(
            self:  DiscordStatusTrigger,
            value: dict,
    ) -> dict[str, str]:
        """Resolve the Discord state and details strings from the input."""
        return {"state": value.get("state", ""), "details": value.get("details", "")}

    def collide(
            self: DiscordStatusTrigger,
            ent:  Entity | None,
    ) -> float:
        """Push the configured status to Discord, returning the frame-time offset."""
        if self.fire_once and self.has_fired:
            return 0.0
        else:
            start          = time.perf_counter()
            self.has_fired = True
            if isinstance(self.value, dict) and self.controller.discord:
                self.controller.discord.set_status(details = self.value["details"], state = self.value["state"])
            return time.perf_counter() - start


class ObjectiveTrigger(Trigger):
    REVERTS_WITH_LEVEL = True

    def __init__(
            self:       ObjectiveTrigger,
            level:      Level,
            controller: Controller,
            x:          float,
            y:          float,
            width:      float,
            height:     float,
            value:      Any,
            fire_once:  bool = True,
            name:       str  = "ObjectiveTrigger",
    ) -> None:
        """Initialize a trigger that activates or deactivates an objective."""
        super().__init__(level, controller, x, y, width, height, value, fire_once = fire_once, name = name)

    def __load_input__(
            self:  ObjectiveTrigger,
            value: dict,
    ) -> dict[str, str | bool]:
        """Resolve the objective target name and active flag from the input."""
        return {"target": value["target"], "value": value["value"]}

    def collide(
            self: ObjectiveTrigger,
            ent:  Entity | None,
    ) -> float:
        """Apply the objective activation, returning the frame-time offset."""
        if self.fire_once and self.has_fired:
            return 0.0
        else:
            start          = time.perf_counter()
            self.has_fired = True
            if self.value and isinstance(self.value, dict) and isinstance(self.value["target"], str) and isinstance(self.value["value"], bool):
                self.controller.activate_objective(self.value["target"], self.value["value"])
            return time.perf_counter() - start

    def restore(
            self: ObjectiveTrigger,
    ) -> None:
        """Re-activate (or deactivate) the target objectives, without the popup or changing the current objective."""
        if self.value and isinstance(self.value, dict) and isinstance(self.value["target"], str) and isinstance(self.value["value"], bool):
            group = self.value["target"].casefold().split(" ")[0]
            for objective in self.level.objectives:
                if objective.name.casefold().split(" ")[0] == group:
                    objective.is_active = self.value["value"]
        return None


class PropertyTrigger(Trigger):
    REVERTS_WITH_LEVEL = True

    def __init__(
            self:       PropertyTrigger,
            level:      Level,
            controller: Controller,
            x:          float,
            y:          float,
            width:      float,
            height:     float,
            value:      Any,
            fire_once:  bool = True,
            name:       str  = "PropertyTrigger",
    ) -> None:
        """Initialize a trigger that sets a property on matching entities."""
        super().__init__(level, controller, x, y, width, height, value, fire_once = fire_once, name = name)

    def collide(
            self: PropertyTrigger,
            ent:  Entity | None,
    ) -> float:
        """Apply the configured property change, returning the frame-time offset."""
        if self.fire_once and self.has_fired:
            return 0.0
        else:
            start          = time.perf_counter()
            self.has_fired = True
            set_property(self, self.value)
            return time.perf_counter() - start

    def restore(
            self: PropertyTrigger,
    ) -> None:
        """Set the property again (e.g. an elevator's is_enabled, a door's is_locked)."""
        set_property(self, self.value)
        return None


class RevertTrigger(Trigger):
    def __init__(
            self:       RevertTrigger,
            level:      Level,
            controller: Controller,
            x:          float,
            y:          float,
            width:      float,
            height:     float,
            value:      Any,
            fire_once:  bool = True,
            name:       str  = "RevertTrigger",
    ) -> None:
        """Initialize a trigger that reverts the level, and the player, to the last revert point."""
        super().__init__(level, controller, x, y, width, height, value, fire_once = fire_once, name = name)

    def collide(
            self: RevertTrigger,
            ent:  Entity | None,
    ) -> float:
        """Revert the level and the player, returning the frame-time offset."""
        if self.fire_once and self.has_fired:
            return 0.0
        else:
            start          = time.perf_counter()
            self.has_fired = True
            self.level.revert()
            return time.perf_counter() - start


class SaveTrigger(Trigger):
    def __init__(
            self:       SaveTrigger,
            level:      Level,
            controller: Controller,
            x:          float,
            y:          float,
            width:      float,
            height:     float,
            value:      Any,
            fire_once:  bool = True,
            name:       str  = "SaveTrigger",
    ) -> None:
        """Initialize a trigger that saves the game when fired."""
        super().__init__(level, controller, x, y, width, height, value, fire_once = fire_once, name = name)

    def collide(
            self: SaveTrigger,
            ent:  Entity | None,
    ) -> float:
        """Save the game and player profile, returning the frame-time offset."""
        if self.fire_once and self.has_fired:
            return 0.0
        else:
            start          = time.perf_counter()
            self.has_fired = True
            self.controller.save()
            self.controller.save_player_profile()
            self.level.take_snapshot()    # dying after a save never reverts the level to before it
            return time.perf_counter() - start


class SoundTrigger(Trigger):
    REVERTS_WITH_LEVEL = True    # replays after the player dies, if they set it off again

    def __init__(
            self:       SoundTrigger,
            level:      Level,
            controller: Controller,
            x:          float,
            y:          float,
            width:      float,
            height:     float,
            value:      Any,
            fire_once:  bool = True,
            name:       str  = "SoundTrigger",
    ) -> None:
        """Initialize a trigger that plays a sound effect when fired."""
        super().__init__(level, controller, x, y, width, height, value, fire_once = fire_once, name = name)

    def __load_input__(
            self:  SoundTrigger,
            value: str,
    ) -> pygame.mixer.Sound | None:
        """Load the trigger's sound file, or None if it is missing or not audio."""
        path = ASSETS_FOLDER / "SoundEffects" / "triggers" / value
        if not path.is_file() or len(value) < 4 or (value[-4:] != ".wav" and value[-4:] != ".mp3"):
            return None
        else:
            return pygame.mixer.Sound(path)

    def collide(
            self: SoundTrigger,
            ent:  Entity | None,
    ) -> float:
        """Play the configured sound, returning the frame-time offset."""
        if self.fire_once and self.has_fired:
            return 0.0
        else:
            start          = time.perf_counter()
            self.has_fired = True
            if self.value is not None and isinstance(self.value, pygame.mixer.Sound):
                pygame.mixer.find_channel(force = True).play(self.value)
            return time.perf_counter() - start


class SpawnTrigger(Trigger):
    REVERTS_WITH_LEVEL = True

    def __init__(
            self:       SpawnTrigger,
            level:      Level,
            controller: Controller,
            x:          float,
            y:          float,
            width:      float,
            height:     float,
            value:      Any,
            fire_once:  bool = True,
            name:       str  = "SpawnTrigger",
    ) -> None:
        """Initialize a trigger that spawns a new entity when fired."""
        super().__init__(level, controller, x, y, width, height, value, fire_once = fire_once, name = name)

    def __load_input__(
            self:  SpawnTrigger,
            value: dict,
    ) -> dict[str, Any] | None:
        """Record the recipe for the entity to spawn, or None if the token is unknown."""
        refs, input_unpacked = self.__unpack_input__(value)
        element = input_unpacked["name"]

        if not element or refs["objects_dict"].get(element) is None:
            return None

        j, i = tuple(map(int, input_unpacked["coords"].split(" ")))
        return {"refs": refs, "element": element, "row": i, "column": j}

    def __spawn__(
            self: SpawnTrigger,
    ) -> Entity | None:
        """Build a fresh entity from the recorded recipe."""
        from EntityFactory import build_entity

        if not isinstance(self.value, dict):
            return None

        refs  = self.value["refs"]
        entry = refs["objects_dict"][self.value["element"]]
        return build_entity(
            entry["type"].upper(),
            entry["data"],
            self.value["element"],
            self.level,
            self.controller,
            self.value["row"],
            self.value["column"],
            refs["block_size"],
            refs["objects_dict"],
            refs["sprite_master"],
            refs["image_master"],
            refs["enemy_audios"],
            refs["block_audios"],
            refs["message_audios"],
            is_stacked = False,
        )

    def collide(
            self: SpawnTrigger,
            ent:  Entity | None,
    ) -> float:
        """Build a fresh entity, file it into the level, and return the frame-time offset."""
        if self.fire_once and self.has_fired:
            return 0.0
        else:
            start          = time.perf_counter()
            self.has_fired = True
            self.__add_spawn__()
            return time.perf_counter() - start

    def restore(
            self: SpawnTrigger,
    ) -> None:
        """Spawn the entity again; its own saved state (or its absence, if it was destroyed) is applied after."""
        self.__add_spawn__()
        return None

    def __add_spawn__(
            self: SpawnTrigger,
    ) -> None:
        """Build the entity and file it into the level."""
        from NonPlayer import NonPlayer
        from Objective import Objective
        spawned = self.__spawn__()
        if spawned is not None:
            spawned.link_triggers(self.level.triggers)

            if isinstance(spawned, Trigger):
                self.level.triggers.append(spawned)
            elif isinstance(spawned, NonPlayer):
                self.level.enemies.append(spawned)
                self.level.enemies_available += 1
            elif isinstance(spawned, Hazard):
                self.level.hazards.append(spawned)
            elif isinstance(spawned, Block):
                self.level.blocks.append(spawned)
            elif isinstance(spawned, Objective):
                self.level.objectives.append(spawned)
                self.level.objectives_available += 1
        return None


class SwapLevelTrigger(Trigger):
    def __init__(
            self:       SwapLevelTrigger,
            level:      Level,
            controller: Controller,
            x:          float,
            y:          float,
            width:      float,
            height:     float,
            value:      Any,
            fire_once:  bool = True,
            name:       str  = "SwapLevelTrigger",
    ) -> None:
        """Initialize a trigger that hot-swaps to the level's linked hot-swap level."""
        super().__init__(level, controller, x, y, width, height, value, fire_once = fire_once, name = name)

    def collide(
            self: SwapLevelTrigger,
            ent:  Entity | None,
    ) -> float:
        """Request a hot-swap of the level, returning the frame-time offset."""
        if self.fire_once and self.has_fired:
            return 0.0
        else:
            start          = time.perf_counter()
            self.has_fired = True
            self.controller.should_hot_swap_level = True
            return time.perf_counter() - start


class TextTrigger(Trigger):
    REVERTS_WITH_LEVEL = True    # replays after the player dies, if they set it off again

    def __init__(
            self:       TextTrigger,
            level:      Level,
            controller: Controller,
            x:          float,
            y:          float,
            width:      float,
            height:     float,
            value:      Any,
            fire_once:  bool = True,
            name:       str  = "TextTrigger",
    ) -> None:
        """Initialize a trigger that displays a block of text (with optional audio)."""
        super().__init__(level, controller, x, y, width, height, value, fire_once = fire_once, name = name)

    def __load_input__(
            self:  TextTrigger,
            value: dict,
    ) -> dict[str, Any | None] | None:
        """Resolve the text lines, type-out flag, and optional audio from the packed input."""
        message_audios, input_unpacked = self.__unpack_input__(value)
        audio = None
        if input_unpacked.get("audio") is not None:
            if message_audios.get(input_unpacked["audio"]) is None:
                handle_exception(f'Audio file {input_unpacked["audio"]} not found.')
                return None
            else:
                audio = message_audios.get(input_unpacked["audio"])
        if input_unpacked.get("type") is None:
            should_type = True
        else:
            should_type = input_unpacked["type"]
        text = load_text_from_file(input_unpacked["file"])
        return {"text": text, "should_type": should_type, "audio": audio}

    def collide(
            self: TextTrigger,
            ent:  Entity | None,
    ) -> float:
        """Display the configured text, returning the frame-time offset."""
        if self.fire_once and self.has_fired:
            return 0.0
        else:
            start          = time.perf_counter()
            self.has_fired = True
            if isinstance(self.value, dict):
                display_text(
                    self.value["text"],
                    self.controller,
                    audio            = self.value["audio"],
                    should_type_text = self.value["should_type"],
                    retro            = self.level.retro,
                )
            return time.perf_counter() - start
