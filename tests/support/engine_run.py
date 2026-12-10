"""Drive the real ``Engine.main()`` through two small levels, for ``tests/test_engine_loop.py``.

``Engine`` opens its own 1920x1080 window when it is imported, so this runs in a subprocess (see
``tests/test_engine_import.py`` for why), after ``bootstrap.boot(open_display = False)``. :func:`run` prints one line,
``RESULT <json>``, which the tests read.

The engine itself runs unchanged. Only its edges are replaced:

* ``Controller.main`` (the main menu) returns straight away: a new game the first time, so ``LOOPLEVEL`` starts
  (the start level), then ``SILENTLEVEL`` from the level select, then it stops the engine.
* ``Controller.handle_continuous_input``, which the main loop calls once a frame after the frame's events and the
  music check, runs the script below instead of reading the keyboard. Its frame numbers count from 1 in each level.
* ``pygame.mixer.music`` is :class:`FakeMusic`, which plays nothing: a track ends only when the script says so,
  and then does what SDL_mixer and pygame do (post the end event, start the queued track).

Each level is a single floor with the player on it.
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any, Callable

import pygame

import Helpers
from support.assets import OBJECT_DICT


class StopEngine(Exception):
    """Raised from the main menu to end ``Engine.main()``, which otherwise never returns."""


class FakeMusic:
    """``pygame.mixer.music`` without audio. Tracks end only when :meth:`end_track` is called."""

    NAMES = ("load", "play", "queue", "get_busy", "fadeout", "unload", "set_endevent", "set_volume", "get_volume")

    def __init__(self) -> None:
        self.loaded:   Path | None = None
        self.queued:   Path | None = None
        self.endevent: int | None  = None
        self.playing               = False
        self.loops                 = 0
        self.calls: list[list]     = []    # every call that changes what plays, in order

    def install(self) -> None:
        for name in FakeMusic.NAMES:
            setattr(pygame.mixer.music, name, getattr(self, name))

    def load(self, path: Any, *args: Any, **kwargs: Any) -> None:
        self.calls.append(["load", Path(path).stem])
        self.loaded, self.queued, self.playing = Path(path), None, False

    def play(self, loops: int = 0, start: float = 0.0, fade_ms: int = 0) -> None:
        if self.loaded is None:
            raise pygame.error("music not loaded")
        self.calls.append(["play", self.loaded.stem, loops])
        self.playing, self.loops = True, loops

    def queue(self, path: Any, *args: Any, **kwargs: Any) -> None:
        self.calls.append(["queue", Path(path).stem])
        self.queued = Path(path)

    def get_busy(self) -> bool:
        return self.playing

    def fadeout(self, milliseconds: int) -> None:
        self.calls.append(["fadeout"])    # the fade ends at the next end_track(fading = True)

    def unload(self) -> None:
        self.calls.append(["unload"])
        self.loaded, self.queued, self.playing = None, None, False

    def set_endevent(self, event: int | None = None) -> None:
        self.endevent = event

    def set_volume(self, volume: float) -> None:
        return None

    @staticmethod
    def get_volume() -> float:
        return 1.0

    def end_track(self, fading: bool = False) -> None:
        """The playing track reaches its end, or its fade-out does. A track set to loop forever has no end."""
        if not self.playing or (self.loops == -1 and not fading):
            return
        if self.endevent is not None:
            pygame.event.post(pygame.event.Event(self.endevent))
        if self.queued is not None:
            self.loaded, self.queued, self.loops = self.queued, None, 0
        else:
            self.playing = False


def _png(path: Path, size: tuple[int, int]) -> None:
    path.parent.mkdir(parents = True, exist_ok = True)
    surface = pygame.Surface(size)
    surface.fill((10, 10, 10))
    pygame.image.save(surface, str(path))


def build_assets() -> None:
    """Add what the engine needs beyond the synthetic tree: screens, sounds by their game names, music, the levels."""
    root = Helpers.ASSETS_FOLDER
    _png(root / "TitleScreens" / "title.png", (320, 180))
    _png(root / "LoadingScreens" / "loading.png", (320, 180))
    shutil.copytree(root / "SoundEffects" / "player", root / "SoundEffects" / "Actors", dirs_exist_ok = True)
    shutil.copytree(root / "SoundEffects" / "blocks", root / "SoundEffects" / "Blocks", dirs_exist_ok = True)
    for name in ("lvl_intro", "lvl_loop", "boss_intro", "boss_loop"):
        (root / "Music" / f"{name}.mp3").write_bytes(b"\x00")    # never decoded: FakeMusic plays nothing

    grid = [",".join([""] * 10)] * 4 + [",".join(["", "P"] + [""] * 8), ",".join(["B"] * 10)]
    for name in ("looplevel", "silentlevel"):
        (root / "Levels" / f"{name}.agl").write_text("\n".join(grid) + "\n")
        objects = {"P": OBJECT_DICT["P"], "B": OBJECT_DICT["B"]}
        (root / "ReferenceDicts" / "GameObjects" / f"{name}.agd").write_text(json.dumps(objects))
    (root / "ReferenceDicts" / "meta.agd").write_text(json.dumps({
        "MAIN_MENU":   {"start_level": "LOOPLEVEL"},
        "LOOPLEVEL":   {"name": "Loop Level", "block_size": "96", "background": "Test.png",
                        "music": "lvl_intro.mp3 lvl_loop.mp3"},
        "SILENTLEVEL": {"name": "Silent Level", "block_size": "96", "background": "Test.png"},
    }))


def run() -> None:
    build_assets()
    time.sleep = lambda seconds: None                  # the title screen and camera fades only wait
    pygame.display.toggle_fullscreen = lambda: 0       # the dummy video driver has no fullscreen
    music = FakeMusic()
    music.install()

    import Engine
    from Controller import Controller

    snapshots: list[dict] = []
    calls_seen = 0

    def snapshot(controller: Controller, label: str) -> None:
        """Record the music as it stands, and the mixer calls since the last snapshot."""
        nonlocal calls_seen
        snapshots.append({
            "label":    label,
            "calls":    music.calls[calls_seen:],
            "playing":  music.loaded.stem if music.playing and music.loaded else None,
            "loops":    music.loops,
            "playlist": [Path(track).stem for track in controller.music] if controller.music else None,
            "index":    controller.music_index,
        })
        calls_seen = len(music.calls)

    def swallow() -> None:
        """A screen that reads the events without handling the music's (the pause menu, a text box, a cinematic)."""
        pygame.event.get()

    def boss_appears(controller: Controller) -> None:
        """What Boss.__queue_music__ does when the boss comes on screen (the music is busy, so it is queued)."""
        pygame.mixer.music.fadeout(1000)
        controller.queue_track_list(music = Helpers.validate_file_list("Music", ["boss_intro.mp3", "boss_loop.mp3"], "mp3"))

    def boss_leaves(controller: Controller) -> None:
        """What Boss.__queue_music__ does when the boss dies or leaves the screen."""
        pygame.mixer.music.fadeout(1000)
        controller.queue_track_list()

    def end_level(controller: Controller) -> None:
        controller.goto_main = True    # the main loop breaks right after this frame's input

    # (level, frame) -> what happens on that frame, after its events and the music check have been handled.
    script: dict[tuple[str, int], Callable[[Controller], None]] = {
        # The level music starts, and its intro hands over to the loop with the end event delivered.
        ("LOOPLEVEL", 1):  lambda c: snapshot(c, "level start"),
        ("LOOPLEVEL", 2):  lambda c: music.end_track(),
        ("LOOPLEVEL", 4):  lambda c: snapshot(c, "intro handed over to the loop"),
        ("LOOPLEVEL", 5):  lambda c: music.end_track(),
        ("LOOPLEVEL", 7):  lambda c: snapshot(c, "the loop came round"),
        # The boss arrives. Both of its end events are lost, so only the main loop's music check is left.
        ("LOOPLEVEL", 8):  boss_appears,
        ("LOOPLEVEL", 9):  lambda c: (music.end_track(fading = True), swallow()),
        ("LOOPLEVEL", 10): lambda c: snapshot(c, "boss intro started, its end event lost"),
        ("LOOPLEVEL", 11): lambda c: (music.end_track(), swallow()),
        ("LOOPLEVEL", 12): lambda c: snapshot(c, "boss intro ended alone, its end event lost too"),
        # The boss goes. The level intro's end event is lost, then the loop's (played once) is delivered.
        ("LOOPLEVEL", 13): boss_leaves,
        ("LOOPLEVEL", 14): lambda c: music.end_track(fading = True),
        ("LOOPLEVEL", 16): lambda c: snapshot(c, "level music back after the boss"),
        ("LOOPLEVEL", 17): lambda c: (music.end_track(), swallow()),
        ("LOOPLEVEL", 18): lambda c: snapshot(c, "level intro handed over, its end event lost"),
        ("LOOPLEVEL", 19): lambda c: music.end_track(),
        ("LOOPLEVEL", 21): lambda c: snapshot(c, "the loop, played once, ended with nothing queued"),
        ("LOOPLEVEL", 22): end_level,
        # A level with no music: nothing may start, whatever the last level left behind.
        ("SILENTLEVEL", 1):  lambda c: snapshot(c, "silent level start"),
        ("SILENTLEVEL", 10): lambda c: snapshot(c, "silent level, ten frames on"),
        ("SILENTLEVEL", 11): end_level,
    }
    frames = {"level": None, "frame": 0}

    def scripted_input(controller: Controller) -> float:
        if frames["level"] != controller.level.name:
            frames["level"], frames["frame"] = controller.level.name, 0
        frames["frame"] += 1
        action = script.get((controller.level.name, frames["frame"]))
        if action is not None:
            action(controller)
        if frames["frame"] > 100:
            raise RuntimeError(f"the script never ended {controller.level.name}")
        return 0.0

    menu_visits = {"count": 0}

    def scripted_menu(controller: Controller) -> bool:
        menu_visits["count"] += 1
        if menu_visits["count"] == 1:
            controller.player_sprite_selected = 1    # what the sprite picker sets
            return True                              # a new game: the start level
        snapshot(controller, f"main menu, visit {menu_visits['count']}")
        if menu_visits["count"] == 2:
            controller.level_selected = "SILENTLEVEL"
            return False
        raise StopEngine()

    Controller.main                     = scripted_menu    # type: ignore[method-assign]
    Controller.handle_continuous_input  = scripted_input   # type: ignore[method-assign]

    try:
        Engine.main(Engine.WINDOW)
    except StopEngine:
        pass
    print("RESULT " + json.dumps(snapshots))
