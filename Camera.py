from __future__ import annotations
from typing import TYPE_CHECKING
import pygame
import time
from Helpers import ASSETS_FOLDER, image_to_retro
from Level import Level
from HUD import HUD
from FreezeFrame import FreezeFrame

if TYPE_CHECKING:
    from Controller import Controller
    from Entity import Entity


class Camera:
    SCROLL_AREA_WIDTH_PCT_FIXED:  float = 0.375
    SCROLL_AREA_HEIGHT_PCT_FIXED: float = 0.25
    SCROLL_SPEED:                 float = 1000

    def __init__(
            self:         Camera,
            win:          pygame.Surface,
            focus_player: bool = True,
    ) -> None:
        """Initialize the camera's viewport, scroll regions, and background/foreground state."""
        self.level:         Level | None          = None
        self.hud:           HUD | None            = None
        self.win:           pygame.Surface        = win
        self.width:         float                 = win.get_width()
        self.scroll_width:  float                 = self.width * Camera.SCROLL_AREA_WIDTH_PCT_FIXED
        self.height:        float                 = win.get_height()
        self.scroll_height: float                 = self.height * Camera.SCROLL_AREA_HEIGHT_PCT_FIXED
        self.focus_player:  bool                  = focus_player
        self.focus_x:       float                 = 0.0
        self.focus_y:       float                 = 0.0
        self.scroll_wait_time: float              = 0.0
        self.is_following:  bool                  = False    # locked onto a moving scroll target (see scroll_to_point())
        self.freeze_frame:  FreezeFrame | None    = None     # the held picture shown instead of the level, while set
        self.offset_x:      float                 = 0.0
        self.offset_y:      float                 = 0.0
        self.bg_tileset:    list                  = []
        self.bg_image:      pygame.Surface | None = None
        self.fg_image:      pygame.Surface | None = None

    def prepare(
            self:  Camera,
            level: Level,
            hud:   HUD,
    ) -> None:
        """Attach a level and HUD and build the background and foreground layers."""
        self.level = level
        self.hud   = hud
        self.__get_background__()
        self.__get_foreground__()
        return None

    def focus_point(
            self: Camera,
            x:    float,
            y:    float,
    ) -> None:
        """Set the camera's focus point directly."""
        self.focus_x = x
        self.focus_y = y
        return None

    def scroll_to_player(
            self:  Camera,
            dtime: float,
    ) -> bool:
        """Centre the camera on the player (instantly or by scrolling) and report arrival."""
        if self.level and self.level.player and self.level.player.rect:
            if self.focus_player:
                self.focus_x = self.level.player.rect.centerx
                self.focus_y = self.level.player.rect.centery
                self.__update_offset__()
                return True
            else:
                return self.scroll_to_point(dtime, self.level.player.rect.centerx, self.level.player.rect.centery)
        return False

    def scroll_to_point(
            self:             Camera,
            dtime:            float,
            target_x:         float,
            target_y:         float,
            target_wait_time: float = 0.0,
            follow:           bool  = False,
    ) -> bool:
        """Scroll the focus toward a target point and report once it has arrived and waited target_wait_time there.

        With follow, the target is a moving entity's centre: once the focus reaches it, it stays locked on, moving
        with the target each frame, and the wait goes on counting (without follow, a target that moved would restart
        both the scroll and the wait). Use has_arrived to tell whether the focus has got there yet.
        """
        arrived = bool(self.focus_x == target_x and self.focus_y == target_y)
        if follow and self.is_following and not arrived:
            self.focus_x, self.focus_y = target_x, target_y
            self.__update_offset__()
            arrived = True
        if arrived:
            self.is_following      = follow
            self.scroll_wait_time += dtime
        else:
            self.scroll_wait_time = 0

            delta_x     = target_x - self.focus_x
            delta_y     = target_y - self.focus_y
            target_dist = (delta_x ** 2 + delta_y ** 2) ** 0.5
            adj_dist    = dtime * Camera.SCROLL_SPEED
            adj_x       = adj_dist * (delta_x / target_dist)
            adj_y       = adj_dist * (delta_y / target_dist)

            if abs(delta_x) > abs(adj_x):
                self.focus_x += adj_x
            else:
                self.focus_x = target_x

            if abs(delta_y) > abs(adj_y):
                self.focus_y += adj_y
            else:
                self.focus_y = target_y

            self.__update_offset__()
        done = bool(arrived and self.scroll_wait_time >= target_wait_time)
        if done:
            self.end_scroll()
        return done

    @property
    def has_arrived(
            self: Camera,
    ) -> bool:
        """Whether the current scroll has reached its target (and is waiting there)."""
        return self.scroll_wait_time > 0 or self.is_following

    def end_scroll(
            self: Camera,
    ) -> None:
        """Forget the current scroll's progress, so the next one starts fresh."""
        self.scroll_wait_time = 0.0
        self.is_following     = False
        return None

    def start_freeze_frame(
            self:     Camera,
            target:   Entity,
            duration: float,
    ) -> None:
        """Hold what is on screen now as a comic-book freeze frame around the target, for duration seconds.

        Call it after draw(), so the held picture is the frame just drawn. Until it finishes, draw() shows it in
        place of the level, and the engine pauses the game (see FreezeFrame).
        """
        focus = None
        if target.rect is not None:
            jitter_x, jitter_y = self.level.view_jitter if self.level else (0, 0)
            focus = target.rect.move(-round(self.offset_x + jitter_x), -round(self.offset_y + jitter_y))
        self.freeze_frame = FreezeFrame(self.win.copy(), focus, duration, target = target, retro = bool(self.level and self.level.retro))
        return None

    def __update_offset__(
            self: Camera,
    ) -> None:
        """Clamp the camera offset to keep the focus within the scroll margins and level bounds."""
        if self.level and self.level.level_bounds:
            if self.offset_x > self.focus_x - self.scroll_width:
                self.offset_x = max(self.focus_x - self.scroll_width, self.level.level_bounds[0][0])
            elif self.offset_x < self.focus_x + self.scroll_width - self.width:
                self.offset_x = min(self.focus_x + self.scroll_width - self.width, self.level.level_bounds[1][0] - self.width)

            if self.offset_y > self.focus_y - (2 * self.scroll_height):
                self.offset_y = max(self.focus_y - (2 * self.scroll_height), self.level.level_bounds[0][1])
            elif self.offset_y < self.focus_y + self.scroll_height - self.height:
                self.offset_y = min(self.focus_y + self.scroll_height - self.height, self.level.level_bounds[1][1] - self.height)
        return None

    def __get_background__(
            self: Camera,
    ) -> None:
        """Load the level background image and compute its tiling positions."""
        if self.level:
            file = ASSETS_FOLDER / "Background" / self.level.background
            if not file.is_file():
                file = ASSETS_FOLDER / "Background" / "Blue.png"

            self.bg_image = pygame.image.load(file).convert_alpha()

            if self.level.retro and self.bg_image:
                self.bg_image = image_to_retro(self.bg_image)

            if self.bg_image:
                _, _, width, height = self.bg_image.get_rect()

                self.bg_tileset = []
                if self.level and self.level.level_bounds:
                    for i in range(max((self.level.level_bounds[1][0] // width), 1)):
                        for j in range(max((self.level.level_bounds[1][1] // height), 1)):
                            self.bg_tileset.append((i * width, j * height))
        return None

    def __get_foreground__(
            self: Camera,
    ) -> None:
        """Load the optional level foreground overlay image."""
        if self.level and self.level.foreground:
            file = ASSETS_FOLDER / "Foreground" / self.level.foreground
            if file.is_file():
                self.fg_image = pygame.image.load(file).convert_alpha()
                if self.level.retro and self.fg_image:
                    self.fg_image = image_to_retro(self.fg_image)
        return None

    def draw(
            self:          Camera,
            master_volume: dict[str, float],
            glitches:      list | None = None,
    ) -> None:
        """Draw the background, level, foreground, HUD, and any glitch overlays (or the freeze frame, if one is held)."""
        if self.freeze_frame is not None:
            self.freeze_frame.draw(self.win)
            return None

        # Particle effects can nudge the whole picture (e.g. film gate weave); the HUD and glitches stay put.
        jitter_x, jitter_y = self.level.view_jitter if self.level else (0, 0)
        offset_x, offset_y = self.offset_x + jitter_x, self.offset_y + jitter_y
        visible_screen = pygame.Rect(offset_x, offset_y, self.width, self.height)

        if self.bg_image:
            if len(self.bg_tileset) == 1:
                # Clipped to the image: subsurface() refuses a rect that does not fit
                # inside the source, so a background smaller than the window would
                # otherwise take the game down on the first frame.
                # Drawn where the clipped area sits on screen, so an offset just past the edge still lines up.
                area = visible_screen.clip(self.bg_image.get_rect())
                self.win.blit(self.bg_image, (area.x - visible_screen.x, area.y - visible_screen.y), area)
            else:
                for tile in self.bg_tileset:
                    self.win.blit(self.bg_image, (tile[0] - offset_x, tile[1] - offset_y))

        if self.level:
            self.level.draw(self.win, offset_x, offset_y, master_volume)

        if self.fg_image is not None:
            area = visible_screen.clip(self.fg_image.get_rect())
            self.win.blit(self.fg_image, (area.x - visible_screen.x, area.y - visible_screen.y), area)

        if self.hud and self.level:
            self.hud.boss_hp_pct = self.level.boss_hp_pct
            self.hud.draw(self.level.formatted_time)
            if self.level.boss_hp_pct == 0:
                self.level.boss_hp_pct = None

        if glitches is not None:
            for spot in glitches:
                self.win.blit(spot[0], spot[1])
        return None

    def __fade__(
            self:       Camera,
            controller: Controller,
            direction:  str = "in",
    ) -> None:
        """Fade the screen in or out over the level, ramping music volume to match."""
        black = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
        black.fill((0, 0, 0))
        for i in range(64):
            self.draw(controller.master_volume)
            if direction == "in":
                black.set_alpha(255 - (4 * i))
                volume = (i + 1) / 64
            elif direction == "out":
                black.set_alpha(4 * i)
                volume = 1 - ((i + 1) / 64)
            else:
                volume = 1
            self.win.blit(black, (0, 0))
            pygame.display.update()
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    controller.quit()
            if pygame.mixer.music.get_busy():
                pygame.mixer.music.set_volume((controller.master_volume["background"]) * volume)
            time.sleep(0.01)
        return None

    def fade_in(
            self:       Camera,
            controller: Controller,
    ) -> None:
        """Fade the screen in from black."""
        self.__fade__(controller, direction="in")
        return None

    def fade_out(
            self:       Camera,
            controller: Controller,
    ) -> None:
        """Fade the screen out to black and clear the window."""
        self.__fade__(controller, direction="out")
        self.win.fill((0, 0, 0))
        return None
