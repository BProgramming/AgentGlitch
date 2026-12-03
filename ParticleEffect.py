from __future__ import annotations
from typing import TYPE_CHECKING
import math
import pygame
import random
from enum import Enum

from Helpers import image_to_retro, NORMAL_WHITE

if TYPE_CHECKING:
    from Level import Level


class ParticleType(Enum):
    STATIC   = 0
    VARIABLE = 1
    OVERLAY  = 2    # a set of full-window frames (e.g. film grain), one shown per effect frame


def palette_color(
        color:    tuple[int, int, int, int],
        is_retro: bool,
) -> tuple[int, int, int, int]:
    """Return a colour as it appears in the level's palette (retro levels are greyscale tinted with RETRO_WHITE)."""
    if not is_retro:
        return color
    swatch = pygame.Surface((1, 1), pygame.SRCALPHA)
    swatch.fill(color)
    r, g, b, a = image_to_retro(swatch).get_at((0, 0))
    return r, g, b, a


class ParticleEffect:
    VARIABLE_IMAGE_DISPLAY_TIME = 0.1

    def __init__(
            self:        ParticleEffect,
            level:       Level,
            win:         pygame.Surface | None,
            width:       int,
            height:      int,
            amount:      int,
            color:       tuple[int, int, int, int],
            x_vel:       float        = 0.0,
            y_vel:       float        = 0.0,
            effect_type: ParticleType = ParticleType.STATIC,
            should_move: bool         = True,
            frame_rate:  float        = -1,
            jitter:      int          = 0,
    ) -> None:
        """Initialize a particle effect, generating its static, variable or overlay particle image(s).

        frame_rate: how many times a second the effect's random state changes (which frame or scatter it shows, its
            jitter). -1 means it isn't pinned to a rate and changes every rendered frame.
        jitter: the most the whole picture is nudged, in px, each effect frame (gate weave); 0 turns it off.
        """
        self.effect_type = effect_type
        self.image: pygame.Surface | list[pygame.Surface] | None = None
        self.image_index:  int   = 0
        self.image_count:  float = 0.0
        self.should_move:  bool  = should_move
        # Moving layers (rain, snow) are one window-sized tile repeated across the level, anchored to the level so
        # each particle stays where it is in the world: memory stays fixed however big the level is. Without a
        # window to size the tile from, fall back to the level's own size.
        if win is not None:
            bounds: tuple[tuple[int, int], tuple[int, int]] = ((0, 0), (win.get_width(), win.get_height()))
        else:
            bounds: tuple[tuple[int, int], tuple[int, int]] = level.level_bounds
        if self.effect_type == ParticleType.STATIC:
            static = self.generate_static_effect(width, height, amount, color, bounds, level.retro)
            self.image = static
            # The layer is ~99% transparent, so run-length encode it: blits then skip the transparent runs instead of
            # blending every pixel, which is 6-15x faster for rain and snow. (Blended pixels can come out 1/255
            # different per channel from a plain blit; invisible.) pygame encodes it on the first draw, a one-off of
            # about 2 ms; reading pixels back from it afterwards is slow, which nothing in the game does.
            static.set_alpha(255, pygame.RLEACCEL)
        elif self.effect_type == ParticleType.VARIABLE:
            self.image = self.generate_variable_effect(width, height, amount, color, level.retro)
        elif self.effect_type == ParticleType.OVERLAY:
            self.image = self.generate_overlay_frames(width, height, amount, color, bounds[1], level.retro)
        # Overlay frames whose pixels are stored premultiplied by alpha are drawn with BLEND_PREMULTIPLIED.
        self.premultiplied: bool = False
        self.rect:  pygame.Rect = pygame.Rect(0, 0, bounds[1][0], bounds[1][1])
        # pygame.Rect coordinates are integers, so a sub-pixel step truncates to zero
        # and is lost rather than accumulating.  The scroll position lives here as a
        # float; self.rect carries the layer's tile size (its width and height) only.
        self.pos_x: float       = 0.0
        self.pos_y: float       = 0.0
        self.x_vel: float       = x_vel
        self.y_vel: float       = y_vel

        self.frame_rate:    float                                       = frame_rate
        self.jitter:        int                                         = jitter
        self.jitter_offset: tuple[int, int]                             = (0, 0)
        self.scatter:       list[tuple[pygame.Surface, tuple[int, int]]] = []
        # Start a whole period in, so the first loop rolls the first effect frame straight away.
        self.frame_time:    float                                       = self.frame_period

    @property
    def frame_period(
            self: ParticleEffect,
    ) -> float:
        """Seconds per effect frame, or 0 when the effect isn't pinned to a frame rate."""
        return 1.0 / self.frame_rate if self.frame_rate > 0 else 0.0

    @property
    def type(
            self: ParticleEffect,
    ) -> ParticleType:
        """Return the particle effect's type."""
        return self.effect_type

    @staticmethod
    def generate_static_effect(
            width:    int,
            height:   int,
            amount:   int,
            color:    tuple[int, int, int, int],
            bounds:   tuple[tuple[int, int], tuple[int, int]],
            is_retro: bool,
    ) -> pygame.Surface:
        """Build a single surface with `amount` particles scattered across the bounds."""
        if is_retro:
            swatch = pygame.Surface((1, 1), pygame.SRCALPHA)
            swatch.fill(color)
            color  = tuple(image_to_retro(swatch).get_at((0, 0)))

        # No colorkey: the surface already has per-pixel alpha, and a colorkey on top forces pygame's much slower
        # blit path (about 6x slower for a full-window layer). Particles are filled straight in rather than blitted,
        # which gives the same pixels on a transparent surface for a fraction of the cost.
        image = pygame.Surface(bounds[1], pygame.SRCALPHA)
        for i in range(amount):
            image.fill(color, (random.randint(0, bounds[1][0]), random.randint(0, bounds[1][1]), width, height))

        return image

    @staticmethod
    def generate_variable_effect(
            width:    int,
            height:   int,
            amount:   int,
            color:    tuple[int, int, int, int],
            is_retro: bool,
    ) -> list[pygame.Surface]:
        """Build a list of randomly sized circular/rectangular particle surfaces."""
        images = []
        for i in range(amount):
            if random.randint(0, 1) == 0:
                radius           = random.randint(1, width) * random.randint(1, width)
                border_thickness = random.randint(0, 1)
                particle         = pygame.Surface(((radius + border_thickness) * 2, (radius + border_thickness) * 2), pygame.SRCALPHA)
                pygame.draw.circle(particle, color, (radius, radius), radius, border_thickness)
            else:
                particle = pygame.Surface((random.randint(0, width), random.randint(0, height)), pygame.SRCALPHA)
                particle.fill(color)

            if is_retro:
                particle = image_to_retro(particle)

            images.append(particle)
        return images

    @staticmethod
    def generate_overlay_frames(
            width:    int,
            height:   int,
            amount:   int,
            color:    tuple[int, int, int, int],
            size:     tuple[int, int],
            is_retro: bool,
    ) -> list[pygame.Surface]:
        """Build `amount` full-size frames of monochrome noise in width x height blocks: each block is either a light
        speck in `color` or a dark one, mostly faint, with color's alpha as the strongest. Built from random bytes with
        byte-level table lookups, so even a full-window frame takes milliseconds."""
        light       = palette_color(color, is_retro)
        cols, rows  = math.ceil(size[0] / width), math.ceil(size[1] / height)
        # Map each random byte to a block: above the midpoint is light, below is dark, and alpha grows with the square
        # of the distance from the midpoint, so most of the grain is faint with a few stronger specks.
        strength    = [abs(v - 127.5) / 127.5 for v in range(256)]
        alpha_table = bytes(round(light[3] * s * s) for s in strength)
        rgb_tables  = [bytes(light[c] if v > 127 else 0 for v in range(256)) for c in range(3)]

        frames = []
        for _ in range(amount):
            noise      = random.randbytes(cols * rows)
            pixels     = bytearray(cols * rows * 4)
            for channel in range(3):
                pixels[channel::4] = noise.translate(rgb_tables[channel])
            pixels[3::4] = noise.translate(alpha_table)
            frame = pygame.image.frombytes(bytes(pixels), (cols, rows), "RGBA")
            frame = pygame.transform.scale(frame, (cols * width, rows * height))       # nearest-neighbour: crisp blocks
            frames.append(frame.subsurface((0, 0, size[0], size[1])).copy())
        return frames

    def move(
            self:  ParticleEffect,
            dtime: float,
    ) -> None:
        """Scroll the particle layer, wrapping it around the bounds."""
        if self.x_vel != 0:
            self.pos_x += self.x_vel * dtime
            if self.pos_x < 0:
                self.pos_x += self.rect.width
            elif self.pos_x > self.rect.width:
                self.pos_x -= self.rect.width
        if self.y_vel != 0:
            self.pos_y += self.y_vel * dtime
            if self.pos_y < 0:
                self.pos_y += self.rect.height
            elif self.pos_y > self.rect.height:
                self.pos_y -= self.rect.height
        return None

    def cycle_image(
            self:  ParticleEffect,
            dtime: float,
    ) -> None:
        """Periodically switch to a different random frame for variable effects."""
        self.image_count += dtime
        if isinstance(self.image, list) and self.image_count > ParticleEffect.VARIABLE_IMAGE_DISPLAY_TIME:
            self.image_count = 0
            for i in range(2):
                next_ind = random.randint(0, len(self.image) - 1)
                if self.image_index != next_ind:
                    self.image_index = next_ind
                    break
        return None

    def next_image_index(
            self: ParticleEffect,
    ) -> int:
        """Pick a random image index, different from the current one when there is a choice."""
        if not isinstance(self.image, list) or len(self.image) < 2:
            return 0
        index = random.randrange(len(self.image) - 1)
        return index + 1 if index >= self.image_index else index

    def new_frame(
            self: ParticleEffect,
    ) -> None:
        """Roll the effect's random state for a new effect frame: the jitter, the overlay frame shown, and where a
        scattered effect's particles land. Subclasses extend this for their own per-frame state."""
        self.jitter_offset = (random.randint(-self.jitter, self.jitter), random.randint(-self.jitter, self.jitter)) if self.jitter > 0 else (0, 0)
        if self.effect_type == ParticleType.OVERLAY:
            self.image_index = self.next_image_index()
        elif isinstance(self.image, list) and not self.should_move:
            width, height = self.rect.width, self.rect.height
            self.scatter  = [(image, (random.randint(-image.get_width(), width + image.get_width()), random.randint(-image.get_height(), height + image.get_height())))
                             for image in self.image if random.randint(0, 1) == 1]
        return None

    def loop(
            self:  ParticleEffect,
            dtime: float,
    ) -> float:
        """Advance the effect for one frame, scrolling it if it moves and rolling a new effect frame when one is due."""
        if self.should_move:
            self.move(dtime)
        if self.frame_rate > 0:
            self.frame_time += dtime
            if self.frame_time >= self.frame_period:
                # Skip any frames missed during a long hitch rather than rolling several at once.
                self.frame_time %= self.frame_period
                self.new_frame()
        return 0.0

    def draw(
            self:          ParticleEffect,
            win:           pygame.Surface,
            offset_x:      float,
            offset_y:      float,
            master_volume: dict[str, float], # noqa - Not used, just here for consistency with other draw methods
    ) -> None:
        """Draw the particle layer: an overlay frame, a tiled scrolling layer, or a static or scattered one."""
        if self.frame_rate <= 0:
            self.new_frame()            # not pinned to a rate: a new random state every rendered frame

        if self.effect_type == ParticleType.OVERLAY:
            if isinstance(self.image, list) and self.image:
                win.blit(self.image[self.image_index], (0, 0), special_flags=(pygame.BLEND_PREMULTIPLIED if self.premultiplied else 0))
        elif self.should_move:
            image = self.image[self.image_index] if isinstance(self.image, list) else self.image
            if image:
                # Tile the layer across the window, anchored to the level: the camera offset moves the tiles, and
                # the scroll position moves the particles within them, so neither follows the screen.
                tile_w, tile_h = self.rect.width, self.rect.height
                start_x = -((offset_x - self.pos_x) % tile_w)
                start_y = -((offset_y - self.pos_y) % tile_h)
                x = start_x
                while x < win.get_width():
                    y = start_y
                    while y < win.get_height():
                        win.blit(image, (x, y))
                        y += tile_h
                    x += tile_w
        else:
            if isinstance(self.image, pygame.Surface):
                win.blit(self.image, (0, 0))
            elif isinstance(self.image, list):
                for image, position in self.scatter:
                    win.blit(image, position)
        return None


class Rain(ParticleEffect):
    FALL_SPEED   = 900.0    # px/s: about 9 m/s at roughly a block per metre, quicker than anything the player does
    ANGLED_DRIFT = -225.0   # px/s sideways when angled (a quarter of the fall speed)

    def __init__(
            self:   Rain,
            level:  Level,
            win:    pygame.Surface | None = None,
            angled: bool                  = False,
    ) -> None:
        """Initialize a rain particle effect, one window-sized tile repeated across the level."""
        color  = (208, 244, 255, 200)
        bounds = win.get_size() if win is not None else level.level_bounds[1]
        amount = bounds[0] * bounds[1] // 600
        super().__init__(level, win, 1, 8, amount, color, x_vel=(0.0 if not angled else Rain.ANGLED_DRIFT), y_vel=Rain.FALL_SPEED)


class Snow(ParticleEffect):
    FALL_SPEED   = 120.0    # px/s: snowflakes drift down at around 1 m/s
    ANGLED_DRIFT = -40.0    # px/s sideways when angled (a third of the fall speed)

    def __init__(
            self:   Snow,
            level:  Level,
            win:    pygame.Surface | None = None,
            angled: bool                  = False,
    ) -> None:
        """Initialize a snow particle effect, one window-sized tile repeated across the level."""
        color  = (235, 245, 245, 200)
        bounds = win.get_size() if win is not None else level.level_bounds[1]
        amount = bounds[0] * bounds[1] // 1000
        super().__init__(level, win, 3, 3, amount, color, x_vel=(0.0 if not angled else Snow.ANGLED_DRIFT), y_vel=Snow.FALL_SPEED)


class FilmGrain(ParticleEffect):
    """Old film-reel imperfections: grain with exposure flicker and a vignette, scratches that persist and drift,
    and dust and hairs that flash up for a frame or two, all changing at film's 24 frames a second, with a 1 px
    gate weave of the whole picture."""
    FRAME_RATE      = 24        # film frames per second
    JITTER          = 1         # px of gate weave
    GRAIN_FRAMES    = 6         # pre-made grain frames to cycle through (each is a full window, ~8 MB at 1080p)
    GRAIN_SIZE      = 2         # px per grain block: one pixel of the game's 2x pixel art
    GRAIN_ALPHA     = 40        # strongest grain speck; most are much fainter
    VIGNETTE_ALPHA  = 120       # darkness in the very corners
    FLICKER_ALPHA   = 14        # exposure flicker: each frame lightens or darkens by up to this much
    MAX_SCRATCHES   = 3
    SCRATCH_CHANCE  = 0.05      # per film frame, while below MAX_SCRATCHES
    SCRATCH_LIFE    = (24, 96)  # film frames (1-4 seconds)
    DUST_CHANCE     = 0.5       # per film frame
    HAIR_CHANCE     = 0.05      # per film frame
    DUST_LIFE       = (1, 3)    # film frames
    HAIR_LIFE       = (2, 6)    # film frames

    def __init__(
            self:  FilmGrain,
            level: Level,
            win:   pygame.Surface,
    ) -> None:
        """Initialize the film overlay, sized to the window."""
        self.scratches: list[dict] = []
        self.specks:    list[dict] = []
        super().__init__(level, win, FilmGrain.GRAIN_SIZE, FilmGrain.GRAIN_SIZE, FilmGrain.GRAIN_FRAMES,
                         (255, 255, 255, FilmGrain.GRAIN_ALPHA), effect_type=ParticleType.OVERLAY, should_move=False,
                         frame_rate=FilmGrain.FRAME_RATE, jitter=FilmGrain.JITTER)
        self.light = palette_color(NORMAL_WHITE, level.retro)
        self.__bake_flicker_and_vignette__()
        self.scratch_strips = self.__make_scratch_strips__()
        self.dust, self.hairs = self.__make_dust__(), self.__make_hairs__()

    def __bake_flicker_and_vignette__(
            self: FilmGrain,
    ) -> None:
        """Composite each grain frame over its own flicker level and the vignette, so drawing stays one blit. Done
        premultiplied, because pygame's plain alpha-on-alpha blit isn't a true "over" and would muddy the grain."""
        width, height = self.rect.size
        vignette = self.__make_vignette__((width, height)).premul_alpha()
        frames   = []
        assert isinstance(self.image, list)          # the raw grain frames generate_overlay_frames made
        for grain in self.image:
            flicker = random.randint(-FilmGrain.FLICKER_ALPHA, FilmGrain.FLICKER_ALPHA)
            frame   = pygame.Surface((width, height), pygame.SRCALPHA)
            frame.fill((*self.light[:3], -flicker) if flicker < 0 else (0, 0, 0, flicker))
            frame   = frame.premul_alpha()
            frame.blit(vignette, (0, 0), special_flags=pygame.BLEND_PREMULTIPLIED)
            frame.blit(grain.premul_alpha(), (0, 0), special_flags=pygame.BLEND_PREMULTIPLIED)
            frames.append(frame)
        straight = FilmGrain.__unpremultiply__(frames)
        # A plain alpha blit is about twice as fast as a premultiplied one, so convert back when numpy is available
        # (it ships with the game as an OpenCV dependency); otherwise draw the premultiplied frames as they are.
        self.image         = straight if straight is not None else frames
        self.premultiplied = straight is None
        return None

    @staticmethod
    def __unpremultiply__(
            frames: list[pygame.Surface],
    ) -> list[pygame.Surface] | None:
        """Convert premultiplied frames back to ordinary (straight) alpha, or return None without numpy."""
        try:
            import numpy
        except ImportError:
            return None
        # rgb * (255 / alpha), looked up per alpha value rather than divided per pixel (fully transparent stays 0).
        scale     = numpy.array([0.0] + [255.0 / a for a in range(1, 256)], dtype=numpy.float32)
        converted = []
        for frame in frames:
            pixels = numpy.frombuffer(pygame.image.tobytes(frame, "RGBA"), dtype=numpy.uint8).reshape(-1, 4).copy()
            rgb    = pixels[:, :3] * scale[pixels[:, 3]][:, None] + 0.5
            pixels[:, :3] = numpy.minimum(rgb, 255).astype(numpy.uint8)
            frame = pygame.image.frombytes(pixels.tobytes(), frame.get_size(), "RGBA")
            # Match the display's pixel format, or every blit converts the whole frame on the fly (~15 ms).
            converted.append(frame.convert_alpha() if pygame.display.get_surface() is not None else frame)
        return converted

    @staticmethod
    def __make_vignette__(
            size: tuple[int, int],
    ) -> pygame.Surface:
        """Black that thickens towards the corners, built small and smoothly scaled up."""
        cols, rows = 64, 36
        alphas     = bytearray()
        for y in range(rows):
            for x in range(cols):
                dx, dy   = (x + 0.5) / cols * 2 - 1, (y + 0.5) / rows * 2 - 1
                distance = math.sqrt(dx * dx + dy * dy) / math.sqrt(2)          # 0 at the centre, 1 in the corners
                t        = min(max((distance - 0.45) / 0.55, 0.0), 1.0)
                alphas  += bytes((0, 0, 0, round(FilmGrain.VIGNETTE_ALPHA * t * t * (3 - 2 * t))))
        return pygame.transform.smoothscale(pygame.image.frombytes(bytes(alphas), (cols, rows), "RGBA"), size)

    def __make_scratch_strips__(
            self: FilmGrain,
    ) -> list[pygame.Surface]:
        """Full-height strips for scratches: light (emulsion scraped off) and dark, mostly one art pixel wide."""
        strips = []
        for color in ((*self.light[:3], 110), (0, 0, 0, 130)):
            for width in (2, 2, 4):
                strip = pygame.Surface((width, self.rect.height), pygame.SRCALPHA)
                strip.fill(color)
                strips.append(strip)
        return strips

    def __make_dust__(
            self: FilmGrain,
            count: int = 12,
    ) -> list[pygame.Surface]:
        """Irregular specks of dirt, mostly dark with a few light ones, drawn at art-pixel scale."""
        specks = []
        for i in range(count):
            size  = random.randint(2, 5)
            color = (*self.light[:3], 190) if i % 4 == 0 else (0, 0, 0, 210)
            speck = pygame.Surface((size + 2, size + 2), pygame.SRCALPHA)
            for _ in range(random.randint(1, 3)):
                pygame.draw.circle(speck, color, (random.randint(1, size), random.randint(1, size)), random.randint(1, max(1, size // 2)))
            specks.append(pygame.transform.scale2x(speck))
        return specks

    @staticmethod
    def __make_hairs__(
            count: int = 5,
    ) -> list[pygame.Surface]:
        """Thin curling dark hairs, from a random walk, drawn at art-pixel scale."""
        hairs = []
        for _ in range(count):
            size   = random.randint(24, 48)
            x, y   = size / 2, size / 2
            angle  = random.uniform(0, 2 * math.pi)
            points = [(x, y)]
            for _ in range(random.randint(12, 28)):
                angle += random.uniform(-0.6, 0.6)
                x      = min(max(x + math.cos(angle) * 1.5, 0), size - 1)
                y      = min(max(y + math.sin(angle) * 1.5, 0), size - 1)
                points.append((x, y))
            hair = pygame.Surface((size, size), pygame.SRCALPHA)
            pygame.draw.lines(hair, (0, 0, 0, 190), False, points, 1)
            hairs.append(pygame.transform.scale2x(hair))
        return hairs

    def new_frame(
            self: FilmGrain,
    ) -> None:
        """Advance the film by one frame: age and drift scratches, flash dust and hairs, and spawn new ones."""
        super().new_frame()
        width, height = self.rect.size

        self.scratches = [s for s in self.scratches if s["age"] < s["life"]]
        if len(self.scratches) < FilmGrain.MAX_SCRATCHES and random.random() < FilmGrain.SCRATCH_CHANCE:
            self.scratches.append({"x": random.uniform(0, width), "vx": random.uniform(-0.6, 0.6),
                                   "strip": random.choice(self.scratch_strips), "life": random.randint(*FilmGrain.SCRATCH_LIFE),
                                   "age": 0, "segments": []})
        for scratch in self.scratches:
            scratch["age"] += 1
            scratch["x"]    = (scratch["x"] + scratch["vx"] + random.uniform(-0.5, 0.5)) % width
            scratch["segments"] = self.__scratch_segments__(height)

        self.specks = [s for s in self.specks if s["life"] > 1]
        for speck in self.specks:
            speck["life"] -= 1
        if random.random() < FilmGrain.DUST_CHANCE:
            for _ in range(random.choice((1, 1, 1, 2))):
                image = random.choice(self.dust)
                self.specks.append({"image": image, "life": random.randint(*FilmGrain.DUST_LIFE),
                                    "pos": (random.randrange(width), random.randrange(height))})
        if random.random() < FilmGrain.HAIR_CHANCE:
            image = pygame.transform.rotate(random.choice(self.hairs), random.choice((0, 90, 180, 270)))
            self.specks.append({"image": image, "life": random.randint(*FilmGrain.HAIR_LIFE),
                                "pos": (random.randrange(width), random.randrange(height))})
        return None

    @staticmethod
    def __scratch_segments__(
            height: int,
    ) -> list[tuple[int, int]]:
        """Which stretches of a scratch show this frame: sometimes none, usually the full height, sometimes broken."""
        if random.random() < 0.12:
            return []
        segments = [(0, height)]
        if random.random() < 0.35:
            for _ in range(random.randint(1, 2)):
                gap_start = random.randrange(height)
                gap_end   = gap_start + random.randint(20, 160)
                segments  = [part for top, bottom in segments
                             for part in ((top, min(bottom, gap_start)), (max(top, gap_end), bottom)) if part[1] > part[0]]
        return segments

    def draw(
            self:          FilmGrain,
            win:           pygame.Surface,
            offset_x:      float,
            offset_y:      float,
            master_volume: dict[str, float],
    ) -> None:
        """Draw the grain frame, then the current scratches, dust and hairs."""
        super().draw(win, offset_x, offset_y, master_volume)
        for scratch in self.scratches:
            x = int(scratch["x"]) // 2 * 2                              # stay on the art-pixel grid
            for top, bottom in scratch["segments"]:
                win.blit(scratch["strip"], (x, top), (0, top, scratch["strip"].get_width(), bottom - top))
        for speck in self.specks:
            win.blit(speck["image"], speck["pos"])
        return None
