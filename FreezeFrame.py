from __future__ import annotations
from typing import TYPE_CHECKING, Any
import pygame
from Helpers import NORMAL_BLACK, NORMAL_WHITE, RETRO_BLACK, RETRO_WHITE

if TYPE_CHECKING:
    from Entity import Entity


class FreezeFrame:
    """A comic-book freeze frame: the picture held still, with the rest of the screen dimmed, and its
    target boxed in a bright, slightly tilted panel with an inked border and a drop shadow.

    It is a still: the game is paused for as long as it runs (see Camera.start_freeze_frame() and the engine loop).
    """
    DIM_ALPHA:        int   = 150     # how dark the rest of the screen goes (0-255)
    PANEL_PADDING:    float = 0.6     # room around the target inside the panel, as a fraction of its larger side
    PANEL_MIN_SIZE:   int   = 96      # px: the panel is never smaller than this across, however small the target
    PANEL_TILT:       float = 3.0     # degrees the panel is turned (anticlockwise), for a hand-drawn look
    INK_WIDTH:        int   = 6       # px of black outline around the panel
    PAPER_WIDTH:      int   = 3       # px of white rim outside the outline
    SHADOW_OFFSET:    int   = 10      # px the panel's drop shadow sits down and to the right
    SHADOW_ALPHA:     int   = 160     # opacity of the drop shadow (0-255)
    POP_TIME:         float = 0.15    # seconds the panel takes to pop up to full size
    POP_OVERSHOOT:    float = 1.70    # how far the pop overshoots full size before settling (0 for none)

    def __init__(
            self:     FreezeFrame,
            picture:  pygame.Surface,
            focus:    pygame.Rect | None,
            duration: float,
            target:   Entity | Any = None,
            retro:    bool         = False,
    ) -> None:
        """Hold `picture` for `duration` seconds, with the panel around `focus` (the target's rect on screen; None for
        no panel, only the dimmed picture)."""
        self.target:   Entity | Any = target
        self.duration: float        = max(duration, 0.0)
        self.elapsed:  float        = 0.0
        screen                      = picture.get_rect()
        self.backdrop: pygame.Surface        = self.__make_backdrop__(picture)
        self.panel:    pygame.Surface | None = None
        self.shadow:   pygame.Surface | None = None
        self.centre:   tuple[int, int]       = screen.center
        if focus is None:
            return

        side = max(focus.width, focus.height, 1)
        area = focus.inflate(round(side * FreezeFrame.PANEL_PADDING * 2), round(side * FreezeFrame.PANEL_PADDING * 2))
        area = area.inflate(max(FreezeFrame.PANEL_MIN_SIZE - area.width, 0), max(FreezeFrame.PANEL_MIN_SIZE - area.height, 0))
        area = area.clip(screen)
        if area.width > 0 and area.height > 0:
            self.panel  = self.__make_panel__(picture.subsurface(area), retro)
            self.shadow = self.panel.copy()
            self.shadow.fill((0, 0, 0, 255), special_flags = pygame.BLEND_RGBA_MULT)    # black, in the panel's shape
            self.shadow.set_alpha(FreezeFrame.SHADOW_ALPHA)
            # Keep the whole panel (and its shadow) on screen, as close to centred on the target as that allows.
            half_w, half_h = self.panel.get_width() // 2, self.panel.get_height() // 2
            self.centre = (
                min(max(area.centerx, half_w), max(screen.width - half_w - FreezeFrame.SHADOW_OFFSET, half_w)),
                min(max(area.centery, half_h), max(screen.height - half_h - FreezeFrame.SHADOW_OFFSET, half_h)),
            )

    @staticmethod
    def __make_backdrop__(
            picture: pygame.Surface,
    ) -> pygame.Surface:
        """The held picture, evenly dimmed."""
        backdrop = picture.copy()
        shade    = pygame.Surface(backdrop.get_size(), pygame.SRCALPHA)
        shade.fill((0, 0, 0, FreezeFrame.DIM_ALPHA))
        backdrop.blit(shade, (0, 0))
        return backdrop

    @staticmethod
    def __make_panel__(
            crop:  pygame.Surface,
            retro: bool,
    ) -> pygame.Surface:
        """The undimmed crop around the target, framed in ink and paper and turned by PANEL_TILT."""
        ink, paper = FreezeFrame.INK_WIDTH, FreezeFrame.PAPER_WIDTH
        framed = pygame.Surface((crop.get_width() + 2 * (ink + paper), crop.get_height() + 2 * (ink + paper)), pygame.SRCALPHA)
        framed.fill(RETRO_WHITE if retro else NORMAL_WHITE)
        pygame.draw.rect(framed, RETRO_BLACK if retro else NORMAL_BLACK, framed.get_rect().inflate(-2 * paper, -2 * paper))
        framed.blit(crop, (ink + paper, ink + paper))
        return pygame.transform.rotate(framed, FreezeFrame.PANEL_TILT) if FreezeFrame.PANEL_TILT else framed

    @property
    def is_finished(
            self: FreezeFrame,
    ) -> bool:
        """Whether the freeze frame has run its course."""
        return self.elapsed >= self.duration

    @property
    def pop_scale(
            self: FreezeFrame,
    ) -> float:
        """The panel's size as a fraction of full: grows from nothing over POP_TIME, overshooting a little first."""
        if FreezeFrame.POP_TIME <= 0 or self.elapsed >= FreezeFrame.POP_TIME:
            return 1.0
        t = self.elapsed / FreezeFrame.POP_TIME - 1.0
        k = FreezeFrame.POP_OVERSHOOT
        return max(0.0, 1.0 + (k + 1.0) * t ** 3 + k * t ** 2)    # ease-out-back

    def update(
            self:  FreezeFrame,
            dtime: float,
    ) -> bool:
        """Advance the freeze frame by dtime seconds and return whether it has finished."""
        self.elapsed += dtime
        return self.is_finished

    def draw(
            self: FreezeFrame,
            win:  pygame.Surface,
    ) -> None:
        """Draw the held picture: the dimmed backdrop, then the panel's shadow and the panel over the target."""
        win.blit(self.backdrop, (0, 0))
        if self.panel is None or self.shadow is None:
            return None
        scale = self.pop_scale
        if scale <= 0:
            return None
        panel, shadow = self.panel, self.shadow
        if scale != 1.0:
            size   = (max(1, round(panel.get_width() * scale)), max(1, round(panel.get_height() * scale)))
            panel  = pygame.transform.smoothscale(panel, size)
            shadow = pygame.transform.smoothscale(shadow, size)
            shadow.set_alpha(FreezeFrame.SHADOW_ALPHA)
        rect = panel.get_rect(center = self.centre)
        win.blit(shadow, rect.move(FreezeFrame.SHADOW_OFFSET, FreezeFrame.SHADOW_OFFSET))
        win.blit(panel, rect)
        return None
