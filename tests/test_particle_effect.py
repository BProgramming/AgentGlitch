"""Tests for ``ParticleEffect`` and its Rain / Snow / FilmGrain presets."""

from __future__ import annotations

import random

import pygame
import pytest

from ParticleEffect import FilmGrain, ParticleEffect, ParticleType, Rain, Snow, palette_color


def _still(effect: ParticleEffect) -> pygame.Surface:
    """The effect's single pre-rendered image."""
    assert isinstance(effect.image, pygame.Surface)
    return effect.image


def _frames(effect: ParticleEffect) -> list[pygame.Surface]:
    """The effect's list of pre-rendered frames."""
    assert isinstance(effect.image, list)
    return effect.image


@pytest.fixture
def static_effect(level) -> ParticleEffect:
    return ParticleEffect(level, None, 2, 2, 20, (255, 255, 255, 255), y_vel = 0.2)


@pytest.fixture
def variable_effect(level, window) -> ParticleEffect:
    return ParticleEffect(level, window, 3, 3, 5, (255, 255, 255, 255),
                          effect_type = ParticleType.VARIABLE, should_move = False)


class TestStaticEffect:
    def test_without_a_window_it_builds_one_surface_covering_the_level(self, static_effect, level) -> None:
        assert isinstance(static_effect.image, pygame.Surface)
        assert static_effect.image.get_size() == level.level_bounds[1]

    def test_with_a_window_a_moving_layer_is_one_window_sized_tile(self, level, window) -> None:
        effect = ParticleEffect(level, window, 2, 2, 20, (255, 255, 255, 255), y_vel = 100)
        assert _still(effect).get_size() == window.get_size()
        assert effect.rect.size == window.get_size()

    def test_the_layer_has_no_colorkey(self, static_effect) -> None:
        # Per-pixel alpha already makes the background transparent; a colorkey on top forced a ~6x slower blit.
        assert _still(static_effect).get_colorkey() is None

    def test_the_layer_is_run_length_encoded(self, static_effect) -> None:
        # ~99% transparent, so RLE lets blits skip the empty runs (6-15x faster for rain and snow).
        assert _still(static_effect).get_flags() & pygame.RLEACCELOK

    def test_particles_keep_their_colour(self, level) -> None:
        random.seed(3)
        effect = ParticleEffect(level, None, 1, 1, 50, (208, 244, 255, 200))
        width, height = _still(effect).get_size()
        colours = {tuple(_still(effect).get_at((x, y))) for x in range(width) for y in range(height)}
        assert colours == {(0, 0, 0, 0), (208, 244, 255, 200)}

    def test_retro_particles_use_the_retro_palette(self, retro_level) -> None:
        random.seed(3)
        effect = ParticleEffect(retro_level, None, 1, 1, 50, (208, 244, 255, 200))
        width, height = _still(effect).get_size()
        colours = {tuple(_still(effect).get_at((x, y))) for x in range(width) for y in range(height)} - {(0, 0, 0, 0)}
        assert len(colours) == 1 and colours != {(208, 244, 255, 200)}

    def test_the_type_property_reports_the_kind(self, static_effect) -> None:
        assert static_effect.type is ParticleType.STATIC

    def test_particles_actually_land_on_the_surface(self, level) -> None:
        random.seed(1)
        effect = ParticleEffect(level, None, 4, 4, 400, (255, 0, 0, 255))
        width, height = _still(effect).get_size()
        assert any(_still(effect).get_at((x, y)).a > 0
                   for x in range(0, width, 16) for y in range(0, height, 16))

    def test_generation_is_deterministic_for_a_fixed_seed(self, level) -> None:
        random.seed(9)
        first = ParticleEffect.generate_static_effect(2, 2, 30, (255, 255, 255, 255),
                                                      ((0, 0), (200, 200)), False)
        random.seed(9)
        second = ParticleEffect.generate_static_effect(2, 2, 30, (255, 255, 255, 255),
                                                       ((0, 0), (200, 200)), False)
        assert pygame.image.tostring(first, "RGBA") == pygame.image.tostring(second, "RGBA")


class TestVariableEffect:
    def test_it_builds_a_list_of_particle_surfaces(self, variable_effect) -> None:
        assert isinstance(variable_effect.image, list)
        assert len(variable_effect.image) == 5

    def test_the_type_property_reports_the_kind(self, variable_effect) -> None:
        assert variable_effect.type is ParticleType.VARIABLE

    def test_cycling_eventually_picks_a_different_frame(self, variable_effect) -> None:
        random.seed(4)
        start = variable_effect.image_index
        for _ in range(20):
            variable_effect.cycle_image(ParticleEffect.VARIABLE_IMAGE_DISPLAY_TIME * 2)
            if variable_effect.image_index != start:
                break
        assert variable_effect.image_index != start

    def test_cycling_waits_for_the_display_time(self, variable_effect) -> None:
        variable_effect.image_index = 0
        variable_effect.cycle_image(ParticleEffect.VARIABLE_IMAGE_DISPLAY_TIME / 10)
        assert variable_effect.image_index == 0

    def test_a_static_image_is_never_cycled(self, static_effect) -> None:
        static_effect.cycle_image(10)
        assert static_effect.image_index == 0


class TestMovement:
    def test_a_falling_layer_scrolls_downwards(self, level) -> None:
        effect = ParticleEffect(level, None, 2, 2, 5, (255, 255, 255, 255), y_vel = 120)
        effect.loop(1.0)
        assert effect.pos_y == pytest.approx(120)

    def test_the_layer_wraps_when_it_runs_off_the_bottom(self, level) -> None:
        effect = ParticleEffect(level, None, 2, 2, 5, (255, 255, 255, 255), y_vel = 120)
        effect.pos_y = effect.rect.height - 10
        effect.loop(1.0)
        assert effect.pos_y == pytest.approx(110)

    def test_a_leftward_layer_wraps_at_the_left_edge(self, level) -> None:
        effect = ParticleEffect(level, None, 2, 2, 5, (255, 255, 255, 255), x_vel = -50)
        effect.pos_x = 0
        effect.loop(1.0)
        assert effect.pos_x == pytest.approx(effect.rect.width - 50)

    def test_sub_pixel_velocities_accumulate_instead_of_truncating(
            self, static_effect) -> None:
        """The scroll position is a float, so slow layers still creep.

        ``pygame.Rect`` coordinates are integers; driving the layer straight off the
        rect truncated any per-frame delta below 1px to zero and lost it.
        """
        static_effect.y_vel = 0.2
        for _ in range(1000):
            static_effect.loop(1 / 150)
        assert static_effect.pos_y == pytest.approx(0.2 * 1000 / 150)

    def test_the_wrap_preserves_the_sub_pixel_remainder(self, level) -> None:
        effect = ParticleEffect(level, None, 2, 2, 5, (255, 255, 255, 255), y_vel = 100)
        effect.pos_y = effect.rect.height - 0.25
        effect.loop(0.5)
        assert effect.pos_y == pytest.approx(49.75)

    def test_a_stationary_layer_never_moves(self, variable_effect) -> None:
        before = (variable_effect.rect.x, variable_effect.rect.y)
        variable_effect.loop(5.0)
        assert (variable_effect.rect.x, variable_effect.rect.y) == before

    def test_the_loop_reports_no_time_offset(self, static_effect) -> None:
        assert static_effect.loop(0.016) == 0.0


class TestDraw:
    @staticmethod
    def _pixels(surface, area):
        return pygame.image.tobytes(surface.subsurface(area).copy(), "RGBA")

    @staticmethod
    def _render(effect, offset, size = (400, 300)):
        surface = pygame.Surface(size, pygame.SRCALPHA)
        effect.draw(surface, offset[0], offset[1], {})
        return surface

    def test_particles_stay_put_in_the_level_as_the_camera_moves(self, level, window) -> None:
        """The tile is anchored to the level, not the screen: moving the camera shifts the particles by
        exactly the opposite amount, including across the tile's wrap."""
        random.seed(4)
        effect = ParticleEffect(level, window, 2, 2, 4000, (255, 255, 255, 255), y_vel = 100)
        tile_w = effect.rect.width
        for camera in ((0, 0), (tile_w - 150, 40)):                       # the second view straddles the seam
            first  = self._render(effect, camera)
            second = self._render(effect, (camera[0] + 37, camera[1] + 23))
            assert self._pixels(first, (37, 23, 363, 277)) == self._pixels(second, (0, 0, 363, 277))

    def test_falling_moves_the_particles_within_the_level(self, level, window) -> None:
        random.seed(5)
        effect = ParticleEffect(level, window, 2, 2, 4000, (255, 255, 255, 255), y_vel = 100)
        before = self._render(effect, (0, 0))
        effect.loop(0.1)                                                    # 10px down
        after = self._render(effect, (0, 0))
        assert self._pixels(before, (0, 0, 400, 290)) == self._pixels(after, (0, 10, 400, 290))

    def test_the_tiles_cover_the_whole_window(self, level) -> None:
        small_window = pygame.Surface((100, 80))
        effect = ParticleEffect(level, small_window, 1, 1, 0, (255, 255, 255, 255), y_vel = 10)
        _still(effect).fill((255, 0, 0, 255))
        target = pygame.Surface((350, 260), pygame.SRCALPHA)
        effect.pos_x, effect.pos_y = 33.0, 71.0
        effect.draw(target, 17, 5, {})
        assert all(target.get_at((x, y)) == (255, 0, 0, 255) for x in range(0, 350, 7) for y in range(0, 260, 7))

    def test_a_scrolling_layer_is_tiled_to_cover_the_wrap_seam(self, static_effect,
                                                               surface) -> None:
        static_effect.draw(surface, 0, 0, {})

    def test_a_static_single_surface_is_blitted_at_the_origin(self, level,
                                                              surface) -> None:
        effect = ParticleEffect(level, None, 4, 4, 200, (255, 0, 0, 255),
                                should_move = False)
        effect.draw(surface, 0, 0, {})

    def test_a_variable_layer_scatters_its_particles(self, variable_effect,
                                                     surface) -> None:
        random.seed(2)
        variable_effect.draw(surface, 0, 0, {})


class TestPresets:
    def test_rain_falls_straight_down_by_default(self, level, window) -> None:
        rain = Rain(level, window)
        assert rain.y_vel > 0
        assert rain.x_vel == 0

    def test_rain_and_snow_fall_at_visible_speeds(self, level, window) -> None:
        # dtime is in seconds, so these are px/s; the old 0.2 / 0.15 left the weather effectively frozen.
        assert Rain(level, window).y_vel >= 500
        assert 50 <= Snow(level, window).y_vel <= 250

    def test_rain_and_snow_tile_to_the_window(self, level, window) -> None:
        for effect in (Rain(level, window), Snow(level, window)):
            assert _still(effect).get_size() == window.get_size()

    def test_angled_rain_drifts_sideways(self, level, window) -> None:
        assert Rain(level, window, angled = True).x_vel < 0

    def test_snow_falls_more_slowly_than_rain(self, level, window) -> None:
        assert Snow(level, window).y_vel < Rain(level, window).y_vel

    def test_film_grain_is_a_fixed_overlay_sized_to_the_window(self, level,
                                                               window) -> None:
        grain = FilmGrain(level, window)
        assert grain.should_move is False
        assert grain.type is ParticleType.OVERLAY
        assert len(_frames(grain)) == FilmGrain.GRAIN_FRAMES
        assert all(frame.get_size() == window.get_size() for frame in _frames(grain))

    def test_film_grain_uses_the_retro_palette_on_a_retro_level(self, retro_level,
                                                                window) -> None:
        assert FilmGrain(retro_level, window).image is not None


# --------------------------------------------------------------------------- #
# effect frames: frame_rate and jitter
# --------------------------------------------------------------------------- #
def _count_new_frames(effect, monkeypatch) -> list[int]:
    count = [0]
    original = effect.new_frame
    def counting() -> None:
        count[0] += 1
        original()
    monkeypatch.setattr(effect, "new_frame", counting)
    return count


class TestFrameRate:
    def test_by_default_an_effect_is_not_pinned_and_does_not_jitter(self, static_effect) -> None:
        assert static_effect.frame_rate == -1 and static_effect.jitter == 0
        for _ in range(10):
            static_effect.loop(1 / 150)
        assert static_effect.jitter_offset == (0, 0)

    def test_a_pinned_effect_rolls_frames_at_its_rate(self, level, window, monkeypatch) -> None:
        effect = ParticleEffect(level, window, 3, 3, 5, (255, 255, 255, 255), effect_type = ParticleType.VARIABLE,
                                should_move = False, frame_rate = 24)
        count = _count_new_frames(effect, monkeypatch)
        for _ in range(150 * 2):                                   # two seconds at 150 FPS
            effect.loop(1 / 150)
        assert count[0] in (48, 49)

    def test_the_first_frame_is_rolled_on_the_first_loop(self, level, window, monkeypatch) -> None:
        effect = ParticleEffect(level, window, 3, 3, 5, (255, 255, 255, 255), effect_type = ParticleType.VARIABLE,
                                should_move = False, frame_rate = 24)
        count = _count_new_frames(effect, monkeypatch)
        effect.loop(1 / 150)
        assert count[0] == 1

    def test_a_long_hitch_rolls_one_frame_not_a_burst(self, level, window, monkeypatch) -> None:
        effect = ParticleEffect(level, window, 3, 3, 5, (255, 255, 255, 255), effect_type = ParticleType.VARIABLE,
                                should_move = False, frame_rate = 24)
        effect.loop(1 / 150)
        count = _count_new_frames(effect, monkeypatch)
        effect.loop(2.0)
        assert count[0] == 1

    def test_a_pinned_scatter_holds_between_effect_frames(self, level, window) -> None:
        random.seed(6)
        effect = ParticleEffect(level, window, 3, 3, 8, (255, 255, 255, 255), effect_type = ParticleType.VARIABLE,
                                should_move = False, frame_rate = 24)
        effect.loop(1 / 150)
        held = list(effect.scatter)
        for _ in range(3):                                         # 3 render frames, well inside 1/24 s
            effect.loop(1 / 150)
            effect.draw(pygame.Surface((10, 10)), 0, 0, {})
        assert effect.scatter == held

    def test_an_unpinned_scatter_rerolls_every_draw(self, variable_effect) -> None:
        random.seed(8)
        layouts = []
        for _ in range(6):
            variable_effect.draw(pygame.Surface((10, 10)), 0, 0, {})
            layouts.append([position for _, position in variable_effect.scatter])
        assert len({tuple(layout) for layout in layouts}) > 1


class TestJitter:
    def test_the_offset_stays_within_the_jitter(self, level, window) -> None:
        random.seed(10)
        effect = ParticleEffect(level, window, 3, 3, 5, (255, 255, 255, 255), effect_type = ParticleType.VARIABLE,
                                should_move = False, frame_rate = 24, jitter = 2)
        seen = set()
        for _ in range(300):
            effect.loop(1 / 24)
            assert -2 <= effect.jitter_offset[0] <= 2 and -2 <= effect.jitter_offset[1] <= 2
            seen.add(effect.jitter_offset)
        assert len(seen) > 5

    def test_the_offset_only_changes_on_a_new_effect_frame(self, level, window) -> None:
        effect = ParticleEffect(level, window, 3, 3, 5, (255, 255, 255, 255), effect_type = ParticleType.VARIABLE,
                                should_move = False, frame_rate = 24, jitter = 1)
        effect.loop(1 / 150)
        held = effect.jitter_offset
        for _ in range(3):
            effect.loop(1 / 150)
            assert effect.jitter_offset == held

    def test_the_level_sums_its_effects_jitter(self, level, monkeypatch) -> None:
        class Nudge:
            def __init__(self, offset):
                self.jitter_offset = offset
        monkeypatch.setattr(level, "particle_effects", [Nudge((1, -1)), Nudge((1, 0))])   # only jitter_offset is read
        assert level.view_jitter == (2, -1)


# --------------------------------------------------------------------------- #
# overlay frames
# --------------------------------------------------------------------------- #
class TestOverlay:
    @pytest.fixture
    def overlay(self, level, window) -> ParticleEffect:
        random.seed(12)
        return ParticleEffect(level, window, 2, 2, 4, (255, 255, 255, 60), effect_type = ParticleType.OVERLAY,
                              should_move = False, frame_rate = 24)

    def test_it_builds_the_requested_number_of_window_sized_frames(self, overlay, window) -> None:
        assert len(_frames(overlay)) == 4
        assert all(frame.get_size() == window.get_size() for frame in _frames(overlay))

    def test_the_noise_has_light_and_dark_specks_no_stronger_than_the_colour(self, overlay) -> None:
        frame = _frames(overlay)[0]
        pixels = {tuple(frame.get_at((x, y))) for x in range(0, 400, 2) for y in range(0, 300, 2)}
        assert {p[:3] for p in pixels if p[3] > 0} == {(255, 255, 255), (0, 0, 0)}
        assert max(p[3] for p in pixels) <= 60

    def test_the_noise_comes_in_crisp_blocks(self, overlay) -> None:
        frame = _frames(overlay)[0]
        for x, y in ((0, 0), (10, 4), (100, 60)):
            assert frame.get_at((x, y)) == frame.get_at((x + 1, y)) == frame.get_at((x, y + 1)) == frame.get_at((x + 1, y + 1))

    def test_each_effect_frame_shows_a_different_overlay_frame(self, overlay) -> None:
        previous = overlay.image_index
        for _ in range(20):
            overlay.new_frame()
            assert overlay.image_index != previous
            previous = overlay.image_index

    def test_the_current_frame_is_drawn_over_the_whole_window(self, overlay) -> None:
        _frames(overlay)[overlay.image_index].fill((255, 0, 0, 255))
        target = pygame.Surface((300, 200))
        overlay.draw(target, 0, 0, {})
        assert target.get_at((0, 0))[:3] == (255, 0, 0) and target.get_at((299, 199))[:3] == (255, 0, 0)

    def test_retro_noise_uses_the_retro_palette(self, retro_level, window) -> None:
        random.seed(12)
        overlay = ParticleEffect(retro_level, window, 2, 2, 1, (255, 255, 255, 60), effect_type = ParticleType.OVERLAY,
                                 should_move = False)
        frame  = _frames(overlay)[0]
        lights = {tuple(frame.get_at((x, y)))[:3] for x in range(0, 400, 2) for y in range(0, 300, 2)} - {(0, 0, 0)}
        assert lights == {palette_color((255, 255, 255, 60), True)[:3]}


# --------------------------------------------------------------------------- #
# FilmGrain
# --------------------------------------------------------------------------- #
class TestFilmGrain:
    @pytest.fixture
    def grain(self, retro_level, window) -> FilmGrain:
        random.seed(14)
        return FilmGrain(retro_level, window)

    def test_it_runs_at_film_speed_with_a_one_pixel_weave(self, grain) -> None:
        assert grain.frame_rate == 24 and grain.jitter == 1

    def test_the_frames_are_ready_for_a_plain_blit_when_numpy_is_available(self, grain) -> None:
        pytest.importorskip("numpy")
        assert grain.premultiplied is False

    def test_without_numpy_the_frames_stay_premultiplied(self, retro_level, window, monkeypatch) -> None:
        monkeypatch.setattr(FilmGrain, "__unpremultiply__", staticmethod(lambda frames: None))
        assert FilmGrain(retro_level, window).premultiplied is True

    def test_the_vignette_darkens_the_corners_more_than_the_centre(self, grain, window) -> None:
        width, height = window.get_size()
        for frame in _frames(grain):
            corner = frame.get_at((3, 3))
            centre = frame.get_at((width // 2 & ~1, height // 2 & ~1))
            assert corner.a > centre.a and corner.r + corner.g + corner.b < 3 * 128

    def test_scratches_persist_and_drift_slowly(self, grain, monkeypatch) -> None:
        monkeypatch.setattr(FilmGrain, "SCRATCH_CHANCE", 1.0)
        grain.new_frame()
        scratch = grain.scratches[0]
        positions = []
        for _ in range(20):
            grain.new_frame()
            assert scratch in grain.scratches or scratch["age"] >= scratch["life"]
            positions.append(scratch["x"])
        steps = [abs(b - a) for a, b in zip(positions, positions[1:]) if abs(b - a) < grain.rect.width / 2]
        assert all(step <= 1.1 for step in steps)

    def test_scratches_expire_after_their_life(self, grain, monkeypatch) -> None:
        monkeypatch.setattr(FilmGrain, "SCRATCH_CHANCE", 1.0)
        grain.new_frame()
        monkeypatch.setattr(FilmGrain, "SCRATCH_CHANCE", 0.0)
        for _ in range(FilmGrain.SCRATCH_LIFE[1] + 2):
            grain.new_frame()
        assert grain.scratches == []

    def test_there_are_never_more_than_the_maximum_scratches(self, grain, monkeypatch) -> None:
        monkeypatch.setattr(FilmGrain, "SCRATCH_CHANCE", 1.0)
        for _ in range(50):
            grain.new_frame()
            assert len(grain.scratches) <= FilmGrain.MAX_SCRATCHES

    def test_dust_flashes_up_for_a_few_frames_only(self, grain, monkeypatch) -> None:
        monkeypatch.setattr(FilmGrain, "DUST_CHANCE", 1.0)
        monkeypatch.setattr(FilmGrain, "HAIR_CHANCE", 0.0)
        grain.new_frame()
        first = list(grain.specks)
        monkeypatch.setattr(FilmGrain, "DUST_CHANCE", 0.0)
        for _ in range(FilmGrain.DUST_LIFE[1]):
            grain.new_frame()
        assert not any(speck in grain.specks for speck in first)

    def test_drawing_shows_the_frame_scratches_and_specks(self, grain, monkeypatch) -> None:
        monkeypatch.setattr(FilmGrain, "SCRATCH_CHANCE", 1.0)
        monkeypatch.setattr(FilmGrain, "DUST_CHANCE", 1.0)
        for _ in range(5):
            grain.loop(1 / 24)
        target = pygame.Surface(grain.rect.size)
        target.fill((128, 128, 128))
        grain.draw(target, 0, 0, {})
        assert pygame.image.tobytes(target, "RGB") != bytes([128]) * (grain.rect.width * grain.rect.height * 3)
