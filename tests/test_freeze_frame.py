"""Tests for ``FreezeFrame`` -- the comic-book freeze frame: a held picture, dimmed, with its target boxed in a bright panel that pops up."""

from __future__ import annotations

import pygame
import pytest

from FreezeFrame import FreezeFrame
from Helpers import NORMAL_BLACK, NORMAL_WHITE


GREY = (200, 200, 200, 255)


@pytest.fixture
def picture() -> pygame.Surface:
    surface = pygame.Surface((640, 480), pygame.SRCALPHA)
    surface.fill(GREY)
    return surface


@pytest.fixture
def window() -> pygame.Surface:
    return pygame.Surface((640, 480), pygame.SRCALPHA)


def _settled(picture: pygame.Surface, focus: pygame.Rect | None, duration: float = 2.0) -> FreezeFrame:
    """A freeze frame whose panel has finished popping up."""
    frame = FreezeFrame(picture, focus, duration)
    frame.update(FreezeFrame.POP_TIME)
    return frame


class TestTiming:
    def test_it_runs_for_its_duration(self, picture) -> None:
        frame = FreezeFrame(picture, pygame.Rect(300, 200, 40, 60), 1.0)
        assert not frame.update(0.6)
        assert frame.update(0.4)
        assert frame.is_finished

    def test_a_zero_length_freeze_frame_is_over_at_once(self, picture) -> None:
        assert FreezeFrame(picture, None, 0.0).is_finished

    def test_it_remembers_its_target(self, picture) -> None:
        target = object()
        assert FreezeFrame(picture, None, 1.0, target = target).target is target


class TestLook:
    def test_the_rest_of_the_screen_is_dimmed(self, picture, window) -> None:
        _settled(picture, pygame.Rect(300, 200, 40, 60)).draw(window)
        corner = window.get_at((5, 5))
        assert sum(corner[:3]) < sum(GREY[:3]) * 0.6

    def test_the_dim_is_even_across_the_screen(self, picture, window) -> None:
        _settled(picture, pygame.Rect(300, 200, 40, 60)).draw(window)
        outside = {tuple(window.get_at((x, y))) for x in range(0, 200, 3) for y in range(0, 150, 3)}
        assert len(outside) == 1

    def test_the_target_is_shown_undimmed(self, picture, window) -> None:
        _settled(picture, pygame.Rect(300, 200, 40, 60)).draw(window)
        assert window.get_at((320, 230)) == GREY

    def test_the_held_picture_does_not_change_with_the_source(self, picture, window) -> None:
        frame = _settled(picture, pygame.Rect(300, 200, 40, 60))
        picture.fill((255, 0, 0, 255))
        frame.draw(window)
        assert window.get_at((320, 230)) == GREY

    def test_the_panel_is_inked_around_the_target(self, picture, window) -> None:
        focus = pygame.Rect(300, 200, 40, 60)
        _settled(picture, focus).draw(window)
        # Walk left from the target's centre: undimmed grey, then the panel's ink outline, then its paper rim.
        row  = [tuple(window.get_at((x, focus.centery))) for x in range(focus.centerx, 0, -1)]
        ink  = row.index(NORMAL_BLACK)
        rim  = row.index(NORMAL_WHITE)
        assert set(row[:ink]) == {GREY}
        assert ink < rim < 200

    def test_a_small_target_still_gets_a_panel_of_the_minimum_size(self, picture) -> None:
        frame = FreezeFrame(picture, pygame.Rect(300, 200, 4, 4), 1.0)
        assert frame.panel is not None
        assert min(frame.panel.get_size()) >= FreezeFrame.PANEL_MIN_SIZE

    def test_the_panel_stays_on_screen_for_a_target_at_the_edge(self, picture) -> None:
        frame = FreezeFrame(picture, pygame.Rect(620, 450, 40, 60), 1.0)
        assert frame.panel is not None
        rect = frame.panel.get_rect(center = frame.centre)
        assert picture.get_rect().contains(rect)

    def test_without_a_target_there_is_only_the_dimmed_picture(self, picture, window) -> None:
        frame = _settled(picture, None)
        assert frame.panel is None
        frame.draw(window)
        assert sum(window.get_at((320, 240))[:3]) < sum(GREY[:3]) * 0.6

    def test_a_target_off_screen_gets_no_panel(self, picture) -> None:
        assert FreezeFrame(picture, pygame.Rect(5000, 5000, 40, 60), 1.0).panel is None


class TestPop:
    def test_the_panel_grows_in_and_then_holds_at_full_size(self, picture) -> None:
        frame = FreezeFrame(picture, pygame.Rect(300, 200, 40, 60), 1.0)
        assert frame.pop_scale == 0.0
        frame.update(FreezeFrame.POP_TIME / 3)
        assert 0.0 < frame.pop_scale < 1.0
        frame.update(FreezeFrame.POP_TIME)
        assert frame.pop_scale == 1.0

    def test_the_pop_overshoots_before_settling(self, picture) -> None:
        frame = FreezeFrame(picture, pygame.Rect(300, 200, 40, 60), 1.0)
        peak = 0.0
        for _ in range(20):
            frame.update(FreezeFrame.POP_TIME / 20)
            peak = max(peak, frame.pop_scale)
        assert peak > 1.0

    def test_mid_pop_frames_draw_without_error(self, picture, window) -> None:
        frame = FreezeFrame(picture, pygame.Rect(300, 200, 40, 60), 1.0)
        for _ in range(5):
            frame.draw(window)
            frame.update(FreezeFrame.POP_TIME / 4)
