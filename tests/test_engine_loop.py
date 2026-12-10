"""Tests of ``Engine.main()``'s main loop, run for real on two small levels.

``Engine`` opens its own window when imported, so the run happens once, in a subprocess
(``tests/support/engine_run.py``, which explains what it replaces: the main menu, the per-frame input and the
mixer). It follows a script, frame by frame, and records the music at set points; each test checks one of them.

What it covers is the music: a lost music end event (one read by a screen that doesn't handle it, such as the
pause menu or a text box) used to stop the level music for good, and an intro whose end event was lost could be
played again instead of handing over to its loop. Also that a level's playlist is cleared when it ends.
"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from test_engine_import import REPO_ROOT, _bootstrap


@pytest.fixture(scope = "module")
def run() -> dict[str, dict]:
    """Run the engine through the script once, and return its snapshots by label."""
    source = _bootstrap(open_display = False) + "from support import engine_run\nengine_run.run()\n"
    result = subprocess.run([sys.executable, "-c", source], capture_output = True, text = True, timeout = 180,
                            cwd = str(REPO_ROOT))
    lines = [line for line in result.stdout.splitlines() if line.startswith("RESULT ")]
    assert result.returncode == 0 and lines, result.stderr
    return {snap["label"]: snap for snap in json.loads(lines[-1].removeprefix("RESULT "))}


@pytest.mark.slow
class TestLevelMusic:
    def test_the_level_starts_its_intro_with_the_loop_queued(self, run) -> None:
        snap = run["level start"]
        assert snap["calls"] == [["load", "lvl_intro"], ["play", "lvl_intro", 0], ["queue", "lvl_loop"]]
        assert snap["playlist"] == ["lvl_intro", "lvl_loop"]

    def test_once_the_loop_takes_over_it_loops_by_itself(self, run) -> None:
        snap = run["intro handed over to the loop"]
        assert snap["calls"] == [["play", "lvl_loop", -1]]
        assert (snap["playing"], snap["loops"]) == ("lvl_loop", -1)

    def test_the_loop_coming_round_needs_nothing_from_the_engine(self, run) -> None:
        snap = run["the loop came round"]
        assert snap["calls"] == []
        assert (snap["playing"], snap["loops"]) == ("lvl_loop", -1)


@pytest.mark.slow
class TestLostEndEvents:
    def test_a_lost_handover_event_leaves_the_boss_intro_playing_alone(self, run) -> None:
        """The fade-out handed over to the boss intro, but nothing queued the boss loop behind it."""
        snap = run["boss intro started, its end event lost"]
        assert snap["calls"] == [["fadeout"], ["queue", "boss_intro"]]
        assert (snap["playing"], snap["loops"], snap["index"]) == ("boss_intro", 0, 0)

    def test_the_main_loop_moves_a_stopped_intro_on_to_its_loop(self, run) -> None:
        """No end event reached the main loop at all: its music check found the music stopped."""
        snap = run["boss intro ended alone, its end event lost too"]
        assert snap["calls"] == [["load", "boss_loop"], ["play", "boss_loop", -1]]
        assert (snap["playing"], snap["loops"], snap["index"]) == ("boss_loop", -1, 1)

    def test_the_level_music_comes_back_from_its_intro_after_the_boss(self, run) -> None:
        snap = run["level music back after the boss"]
        assert snap["calls"] == [["fadeout"], ["queue", "lvl_intro"], ["play", "lvl_intro", 0],
                                 ["queue", "lvl_loop"]]
        assert snap["playlist"] == ["lvl_intro", "lvl_loop"]

    def test_a_loop_whose_handover_event_was_lost_plays_only_once(self, run) -> None:
        snap = run["level intro handed over, its end event lost"]
        assert (snap["playing"], snap["loops"]) == ("lvl_loop", 0)

    def test_its_end_event_starts_it_looping_again_not_the_intro(self, run) -> None:
        snap = run["the loop, played once, ended with nothing queued"]
        assert snap["calls"] == [["load", "lvl_loop"], ["play", "lvl_loop", -1]]
        assert (snap["playing"], snap["loops"]) == ("lvl_loop", -1)

    def test_no_intro_was_ever_played_twice_in_a_row(self, run) -> None:
        calls = [call for snap in run.values() for call in snap["calls"] if call[0] == "play"]
        for before, after in zip(calls, calls[1:]):
            assert not (before[1].endswith("_intro") and after[1] == before[1]), calls


@pytest.mark.slow
class TestLevelEnd:
    def test_the_music_fades_out_and_the_playlist_is_cleared(self, run) -> None:
        snap = run["main menu, visit 2"]
        assert snap["calls"] == [["fadeout"], ["unload"]]
        assert (snap["playlist"], snap["index"]) == (None, 0)

    @pytest.mark.parametrize("label", ["silent level start", "silent level, ten frames on", "main menu, visit 3"])
    def test_a_level_without_music_stays_silent(self, run, label: str) -> None:
        snap = run[label]
        assert snap["calls"] == []
        assert (snap["playing"], snap["playlist"]) == (None, None)
