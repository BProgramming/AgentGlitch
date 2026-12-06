from __future__ import annotations
from typing import Any, TYPE_CHECKING
import pickle

from Block import Block

if TYPE_CHECKING:
    from Entity import Entity
    from Level import Level


class LevelSnapshot:
    """The whole level as it was when the player last stood on safe ground: their revert point.

    Dying reverts every enemy, moving block, door, hazard, objective and lasting trigger to this state, not just the
    player. Each entity records its own state (see Entity.snapshot()), and the set is pickled at once, so the copy
    shares nothing with the live level and can be restored any number of times. The level's lists are copied as
    references, which puts back entities removed since (killed, broken, collected) and drops ones spawned since.

    Plain static blocks never change, so they are left out: that is most of a level, and most of the cost.
    """

    # The level's entity lists, restored by membership: (attribute, kind), kind "list", "grid" or "columns".
    LISTS: tuple[tuple[str, str], ...] = (
        ("triggers",             "list"),
        ("blocks",               "list"),
        ("dynamic_blocks",       "list"),
        ("hazards",              "list"),
        ("enemies",              "list"),
        ("objectives",           "list"),
        ("objectives_collected", "list"),
        ("triggers_fired",       "list"),
        ("static_blocks",        "grid"),
        ("doors",                "columns"),
        ("falling_hazards",      "columns"),
    )

    def __init__(
            self:  LevelSnapshot,
            level: Level,
    ) -> None:
        """Record the level as it is now."""
        seen: dict[int, Entity] = {}
        for ent in level.entities + level.objectives_collected + level.triggers_fired:
            if type(ent) is not Block and id(ent) not in seen:
                seen[id(ent)] = ent
        self.entities: list[Entity]   = list(seen.values())
        self.lists:    dict[str, Any] = {name: LevelSnapshot._copy_list(getattr(level, name), kind) for name, kind in LevelSnapshot.LISTS}
        self.player_point: tuple[float, float] = (level.player.cached_x, level.player.cached_y)

        values = {
            "enemies_available":    level.enemies_available,
            "objectives_available": level.objectives_available,
            "boss_hp_pct":          level.boss_hp_pct,
            "active_objective":     level.player.controller.active_objective,
        }
        self.state: bytes = pickle.dumps(([ent.snapshot() for ent in self.entities], values), pickle.HIGHEST_PROTOCOL)

    @staticmethod
    def _copy_list(
            value: Any,
            kind:  str,
    ) -> Any:
        """Copy one of the level's lists, a level deep: the entities themselves are shared."""
        if kind == "grid":
            return [list(row) for row in value]
        if kind == "columns":
            return {key: list(column) for key, column in value.items()}
        return list(value)

    def restore(
            self:  LevelSnapshot,
            level: Level,
    ) -> None:
        """Put the level back as it was. The player's safe spot is set here; Player.revert() moves them to it."""
        entity_states, values = pickle.loads(self.state)
        triggers_now = {id(trigger) for trigger in level.triggers}

        for name, kind in LevelSnapshot.LISTS:
            setattr(level, name, LevelSnapshot._copy_list(self.lists[name], kind))
        for queue in level.purge_queue.values():
            queue.clear()

        level.enemies_available    = values["enemies_available"]
        level.objectives_available = values["objectives_available"]
        level.boss_hp_pct          = values["boss_hp_pct"]
        controller = level.player.controller
        if controller.active_objective != values["active_objective"]:
            # Before the entities: this switches the group's objectives on, and their own state then wins.
            controller.activate_objective(values["active_objective"], True, popup = False)

        for ent, data in zip(self.entities, entity_states):
            ent.restore_snapshot(data)

        # Triggers that don't revert keep their current state (see Trigger.REVERTS_WITH_LEVEL): one that fired and
        # left the level since stays gone, and is recorded as fired, so a save still knows about it.
        spent = [trigger for trigger in level.triggers if not trigger.REVERTS_WITH_LEVEL and id(trigger) not in triggers_now]
        if spent:
            spent_ids      = {id(trigger) for trigger in spent}
            level.triggers = [trigger for trigger in level.triggers if id(trigger) not in spent_ids]
            fired_ids      = {id(trigger) for trigger in level.triggers_fired}
            level.triggers_fired += [trigger for trigger in spent if trigger.has_fired and id(trigger) not in fired_ids]
        return None
