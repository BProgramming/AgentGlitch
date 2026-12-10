import pygame
from pathlib import Path
from SimpleVFX.SimpleVFX import VisualEffectsManager

from Block import Block
from SteamworksConnection import SteamworksConnection
from Helpers import (
    load_json_dict,
    load_object_dicts,
    load_levels,
    load_audios,
    display_text,
    DifficultyScale,
    handle_exception,
    load_text_from_file,
    ASSETS_FOLDER,
    GAME_DATA_FOLDER,
    load_images,
    image_to_retro,
    glitch,
)
from DiscordConnection import DiscordConnection

# This happens in the middle of imports because some classes require the pygame display
# to be available before they can be imported.
pygame.init()
steamworks = SteamworksConnection()
discord    = DiscordConnection()
discord.set_status(details="In the menu:", state="Gathering intel")

WIDTH, HEIGHT = 1920, 1080
FPS_TARGET    = 150

icon = ASSETS_FOLDER / "Icons" / "icon_small.png"
if icon.is_file():
    pygame.display.set_icon(pygame.image.load(icon))
else:
    handle_exception(f"File {FileNotFoundError(icon.resolve())} not found.")

WINDOW = pygame.display.set_mode((WIDTH, HEIGHT), flags=pygame.SCALED)
pygame.display.set_caption("AGENT GLITCH")


import math
import random
import time as tm
import traceback
from Cinematic import CinematicsManager
from Controller import Controller
from Level import Level
from Actor import Actor
from HUD import HUD
from NonPlayer import NonPlayer
from Camera import Camera
from SaveLoad import (
    load_player_profile,
    load_part1,
    load_part2,
)


def main(
        win: pygame.Surface,
) -> None:
    """Run the full game: menus, loading, the main play loop, and level transitions."""
    pygame.mouse.set_visible(False)
    clock = pygame.time.Clock()

    levels       = load_levels("Levels")
    objects_dict = load_object_dicts("ReferenceDicts/GameObjects")
    meta_dict    = load_json_dict("ReferenceDicts", "meta.agd")

    if not levels or not objects_dict or not meta_dict:
        return None

    controller = Controller(None, win, main_menu_music=(None if meta_dict.get("MAIN_MENU") is None or meta_dict["MAIN_MENU"].get("music") is None else list(meta_dict["MAIN_MENU"]["music"].split(" "))), steamworks=steamworks, discord=discord)
    controller.has_dlc.update(steamworks.has_dlc())
    controller.start_level = meta_dict["MAIN_MENU"]["start_level"]

    if meta_dict.get("MAIN_MENU") is not None and meta_dict["MAIN_MENU"].get("start_cinematics") is not None:
        start_cinematics = meta_dict["MAIN_MENU"]["start_cinematics"]
    else:
        start_cinematics = []
    if meta_dict.get("MAIN_MENU") is not None and meta_dict["MAIN_MENU"].get("recap_cinematics") is not None:
        recap_cinematics = meta_dict["MAIN_MENU"]["recap_cinematics"]
    else:
        recap_cinematics = []
    if meta_dict.get("MAIN_MENU") is not None and meta_dict["MAIN_MENU"].get("end_cinematics") is not None:
        end_cinematics = meta_dict["MAIN_MENU"]["end_cinematics"]
    else:
        end_cinematics = []

    cinematics_files: list = start_cinematics + recap_cinematics + end_cinematics
    cinematics             = CinematicsManager(cinematics_files, controller)
    loading_screens        = load_images("LoadingScreens", None)

    if meta_dict.get("MAIN_MENU") is not None and meta_dict["MAIN_MENU"].get("title_screen") is not None:
        title_screen_file = ASSETS_FOLDER / "TitleScreens" / meta_dict["MAIN_MENU"]["title_screen"]
    else:
        title_screen_file = ASSETS_FOLDER / "TitleScreens" / "title.png"

    if meta_dict.get("MAIN_MENU") is not None and meta_dict["MAIN_MENU"].get("title_screen_retro") is not None:
        title_screen_retro_file = ASSETS_FOLDER / "TitleScreens" / meta_dict["MAIN_MENU"]["title_screen_retro"]
    else:
        title_screen_retro_file = title_screen_file

    camera = Camera(win)

    if pygame.joystick.get_count() > 0:
        controller.enable_gamepad(notify=False)

    while True:
        if len(load_player_profile(controller)) == 0:
            pygame.display.toggle_fullscreen()
        if not controller.goto_main:
            for cinematic in start_cinematics:
                if cinematic is not None:
                    cinematics.play(cinematic["name"], win)
        controller.refresh_selector_images()
        pygame.mixer.music.set_volume(controller.master_volume["background"])
        new_game = False
        if title_screen_file.is_file():
            slide              = pygame.image.load(title_screen_file).convert_alpha()
            scale_factor       = min(win.get_width() / slide.get_width(), win.get_height() / slide.get_height())
            slide              = pygame.transform.scale_by(slide, scale_factor)
            slide_retro        = pygame.image.load(title_screen_retro_file).convert_alpha()
            scale_factor_retro = min(win.get_width() / slide_retro.get_width(), win.get_height() / slide_retro.get_height())
            slide_retro        = image_to_retro(pygame.transform.scale_by(slide_retro, scale_factor_retro))
            controller.main_menu.clear_normal = slide.copy()
            controller.main_menu.clear_retro  = slide_retro.copy()
            black = pygame.Surface((win.get_width(), win.get_height()), pygame.SRCALPHA)
            black.fill((0, 0, 0))
            if not controller.goto_main:
                for i in range(64):
                    win.blit((slide_retro if controller.retro else slide), ((win.get_width() - slide.get_width()) // 2, (win.get_height() - slide.get_height()) // 2))
                    black.set_alpha(255 - (4 * i))
                    win.blit(black, (0, 0))
                    pygame.display.update()
                    tm.sleep(0.01)
            controller.main_menu.buttons[1].is_enabled = (GAME_DATA_FOLDER / "save.p").is_file()
            new_game = controller.main()
            for i in range(64):
                win.blit((slide_retro if controller.retro else slide), ((win.get_width() - slide.get_width()) // 2, (win.get_height() - slide.get_height()) // 2))
                black.set_alpha(4 * i)
                win.blit(black, (0, 0))
                pygame.display.update()
                tm.sleep(0.01)
        else:
            handle_exception(f"File {FileNotFoundError(title_screen_file.resolve())} not found.")
        controller.goto_main = False
        load_data = None
        cur_level: str | None = None
        while True:
            # THIS PART LOADS EVERYTHING: #
            win.fill((0, 0, 0))
            if loading_screens:
                loading_screen: pygame.Surface | None = list(loading_screens.values())[random.randint(0, len(loading_screens) - 1)]
            else:
                loading_screen: pygame.Surface | None = None
            if loading_screen and controller.retro:
                loading_screen = image_to_retro(loading_screen)
            if loading_screen:
                scale_factor   = min(win.get_width() / loading_screen.get_width(), win.get_height() / loading_screen.get_height())
                loading_screen = pygame.transform.scale_by(loading_screen, scale_factor)
            if loading_screen:
                win.blit(loading_screen, ((win.get_width() - loading_screen.get_width()) / 2, (win.get_height() - loading_screen.get_height()) / 2))
            display_text("Loading mission... [1/3]", controller, min_pause_time=0, should_sleep=False, retro=controller.retro, background=True)
            should_load = False
            if new_game:
                cur_level = meta_dict["MAIN_MENU"]["start_level"]
                controller.save_player_profile()
                new_game = False
            elif controller.goto_load:
                load_data = load_part1()
                cur_level = load_player_profile(controller)
                if load_data and cur_level == load_data["level"]:
                    should_load = True
            elif controller.goto_restart:
                controller.goto_restart = False
            elif controller.level_selected is not None:
                cur_level = controller.level_selected
                controller.level_selected = None
            controller.goto_load = False
            win.fill((0, 0, 0))
            if loading_screen:
                win.blit(loading_screen, ((win.get_width() - loading_screen.get_width()) / 2, (win.get_height() - loading_screen.get_height()) / 2))
            display_text("Loading mission... [2/3]", controller, min_pause_time=0, should_sleep=False, retro=controller.retro, background=True)
            player_audio = enemy_audio = load_audios("Actors")
            block_audio   = load_audios("Blocks")
            message_audio = load_audios("Messages", dir2=cur_level, suppress_error=True)
            vfx_manager   = VisualEffectsManager(str(Path(ASSETS_FOLDER / "VisualEffects").resolve()))
            win.fill((0, 0, 0))
            if loading_screen:
                win.blit(loading_screen, ((win.get_width() - loading_screen.get_width()) / 2, (win.get_height() - loading_screen.get_height()) / 2))
            display_text("Loading mission... [3/3]", controller, min_pause_time=0, should_sleep=False, retro=controller.retro, background=True)
            controller.level = level = Level(cur_level or "", levels, meta_dict, objects_dict, {}, {}, player_audio or {}, enemy_audio or {}, block_audio or {}, message_audio or {}, vfx_manager, win, controller, loading_screen or pygame.Surface((0, 0), pygame.SRCALPHA))

            win.fill((0, 0, 0))
            if loading_screen:
                win.blit(loading_screen, ((win.get_width() - loading_screen.get_width()) / 2, (win.get_height() - loading_screen.get_height()) / 2))
            display_text("Loading agent...", controller, min_pause_time=0, should_sleep=False, retro=level.retro, background=True)

            win.fill((0, 0, 0))
            if loading_screen:
                win.blit(loading_screen, ((win.get_width() - loading_screen.get_width()) / 2, (win.get_height() - loading_screen.get_height()) / 2))
            display_text("Initializing controls...", controller, min_pause_time=0, should_sleep=False, retro=level.retro, background=True)
            controller.hud = hud = HUD(level.player, win, retro=level.retro, panels_visible=controller.show_hud_panels)

            if should_load:
                load_part2(load_data, controller.level, controller)
            controller.save()

            win.fill((0, 0, 0))
            if loading_screen:
                win.blit(loading_screen, ((win.get_width() - loading_screen.get_width()) / 2, (win.get_height() - loading_screen.get_height()) / 2))
            funny_loading_text = ["Applying finishing touches", "Applying one last coat of paint", "Almost done", "Any minute now", "Nearly there", "One more thing", "Tidying up", "Training agent", "Catching the train", "Finishing lunch", "Folding laundry"]
            display_text(f"{funny_loading_text[random.randint(0, len(funny_loading_text) - 1)]}...", controller, min_pause_time=0, should_sleep=False, retro=level.retro, background=True)

            camera.prepare(level, hud)
            camera.scroll_to_player(0)

            if controller.discord:
                controller.discord.set_status(details="On a mission:", state=controller.level.display_name)

            # FROM HERE, THE LEVEL ACTUALLY STARTS: #
            if not should_load and level.cinematics is not None and level.start_cinematic is not None:
                for cinematic in level.start_cinematic:
                    if cinematic is not None:
                        level.cinematics.play(cinematic, win)

            if level.music is not None:
                controller.queue_track_list()
                pygame.mixer.music.set_volume(controller.master_volume["background"])
                pygame.mixer.music.set_endevent(pygame.USEREVENT)
                pygame.mixer.music.play(fade_ms=2000)
                controller.cycle_music()

            camera.fade_in(controller)
            if not should_load and level.start_message is not None:
                display_text(load_text_from_file(level.start_message) or "", controller, should_type_text=True, retro=level.retro)

            camera.draw(controller.master_volume, glitches=None)
            if controller.active_objective is None:
                controller.activate_objective(None, True)
            else:
                controller.activate_objective(controller.active_objective, True)
            level.take_snapshot()    # the first revert point: where the level starts, or where the save left it
            dtime_offset: float = 0.0
            glitch_timer = 0
            glitches     = None
            death_frozen = False    # whether this death has had its freeze frame yet
            clock.tick(FPS_TARGET)

            # MAIN GAME LOOP: #
            while True:
                dtime: float = (clock.tick(FPS_TARGET) / 1000) - dtime_offset
                dtime_offset = 0.0

                # A freeze frame holds the picture and pauses the game (level clock included) until it ends. Only
                # quitting, controllers coming and going, the music and released keys are dealt with meanwhile.
                if camera.freeze_frame is not None:
                    for event in pygame.event.get():
                        match event.type:
                            case pygame.QUIT:
                                controller.save()
                                controller.quit()
                            case pygame.JOYDEVICEADDED:
                                dtime_offset += controller.enable_gamepad(notify=True, device_index=event.device_index)
                            case pygame.JOYDEVICEREMOVED:
                                dtime_offset += controller.on_device_removed(event, notify=True)
                            case pygame.KEYUP | pygame.JOYBUTTONUP:
                                level.player.stop()
                            case pygame.USEREVENT:
                                controller.handle_music_end()
                            case _:
                                pass
                    controller.keep_music_playing()    # after the events, so it never acts on an end event still waiting
                    finished   = camera.freeze_frame.update(dtime)
                    respawning = finished and camera.freeze_frame.target is level.player and level.player.hp <= 0
                    if not respawning:
                        if finished:
                            camera.freeze_frame = None
                        camera.draw(controller.master_volume, glitches=glitches)
                        pygame.display.update()
                        continue
                    # A death's freeze frame stands in for the respawn wait, and stays on screen until the respawn
                    # below, so its message is shown over it.
                    level.player.cooldowns["dead"] = 0.0

                level.time += dtime

                hud.update(dtime)
                if hud.save_icon_timer > 0:
                    hud.save_icon_timer -= dtime
                if glitch_timer > 0:
                    glitch_timer -= dtime
                    if glitch_timer <= 0:
                        glitch_timer = 0
                        glitches     = None

                while level.cinematics is not None and len(level.cinematics.queued) > 0:
                    dtime_offset += level.cinematics.play_queue(win)

                for event in pygame.event.get():
                    match event.type:
                        case pygame.QUIT:
                            controller.save()
                            controller.quit()
                        case pygame.JOYDEVICEADDED:
                            dtime_offset += controller.enable_gamepad(notify=True, device_index=event.device_index)
                        case pygame.JOYDEVICEREMOVED:
                            dtime_offset += controller.on_device_removed(event, notify=True)
                        case pygame.KEYDOWN:
                            dtime_offset += controller.handle_single_input(event.key)
                        case pygame.KEYUP:
                            # DEV ONLY if event.key == pygame.K_F2:
                            # DEV ONLY    level.gen_background()
                            level.player.stop()
                        case pygame.JOYBUTTONDOWN:
                            dtime_offset += controller.handle_single_input(event.button)
                        case pygame.JOYBUTTONUP:
                            level.player.stop()
                        case pygame.USEREVENT:
                            controller.handle_music_end()
                        case _:
                            pass
                # A lost music end event (see Controller.handle_music_end()) leaves the music stopped: start it again.
                # After the events, so it never acts on an end event still waiting to be handled.
                controller.keep_music_playing()
                dtime_offset += controller.handle_continuous_input()
                if (controller.goto_load and (GAME_DATA_FOLDER / "save.p").is_file()) or controller.goto_main or controller.goto_restart or (controller.next_level is not None):
                    break

                if level.player.hp <= 0 and level.player.cooldowns.get("dead") is not None and level.player.cooldowns["dead"] <= 0:
                    camera.freeze_frame = None    # a death's freeze frame lasts until here (it is still what's on screen)
                    if controller.difficulty >= DifficultyScale.HARDEST:
                        controller.goto_restart = True
                        break
                    else:
                        dtime_offset += level.revert()

                vfx_manager.manage(dtime)

                for ent in level.entities:
                    if (not isinstance(ent, Actor) and not type(ent) is Block) or (isinstance(ent, Actor) and ent.rect and math.dist(ent.rect.center, (camera.focus_x, camera.focus_y)) < win.get_width() * 1.5):
                        if hasattr(ent, "patrol") and callable(ent.patrol):
                            ent.patrol(dtime)
                        dtime_offset += ent.loop(dtime)
                        if isinstance(ent, NonPlayer) and ent.queued_message is not None:
                            dtime_offset += ent.play_queued_message()
                level.purge()
                level.update_revert_point(dtime, (camera.focus_x, camera.focus_y), win.get_width() * 1.5)

                for effect in level.particle_effects:
                    effect.loop(dtime)

                if level.can_glitch and glitch_timer <= 0 and random.randint(0, 100) / 100 > level.player.hp / level.player.max_hp:
                    glitches     = glitch((1 - max(level.player.hp / level.player.max_hp, 0)) / 2, win)
                    glitch_timer = 0.1

                camera.draw(controller.master_volume, glitches=glitches)

                # Freeze frames start here, so the picture they hold is the frame just drawn. A dying player gets one
                # once the death is under way (a crush, once it has flattened them). It lasts DEATH_TIME, the wait before
                # an ordinary death's respawn, for every death, and the respawn comes as it ends.
                player = level.player
                if player.hp > 0:
                    death_frozen = False
                elif not death_frozen and player.cooldowns["dead"] > 0 and (player.squish is None or player.squish["done"]):
                    death_frozen = True
                    camera.start_freeze_frame(player, Actor.DEATH_TIME)
                if controller.should_freeze_frame is not None:
                    if camera.freeze_frame is None:
                        camera.start_freeze_frame(*controller.should_freeze_frame)
                    controller.should_freeze_frame = None
                if camera.freeze_frame is not None:
                    camera.draw(controller.master_volume)

                pygame.display.update()

                scroll = controller.should_scroll_to_point
                if scroll is not None:
                    camera.focus_player = False
                    entity = scroll.get("entity")
                    if entity is not None and entity.rect is not None:
                        target_x, target_y = entity.rect.center
                    elif entity is not None:
                        target_x, target_y = camera.focus_x, camera.focus_y    # the entity is gone: end here
                    else:
                        target_x, target_y = scroll["coords"]
                    if camera.scroll_to_point(dtime, target_x, target_y, target_wait_time=scroll["time"], follow=entity is not None):
                        camera.focus_player = True
                        controller.should_scroll_to_point = None
                    if entity is not None and scroll.get("freeze_time") and not scroll.get("frozen") and entity.rect is not None and (camera.has_arrived or controller.should_scroll_to_point is None):
                        scroll["frozen"] = True
                        controller.should_freeze_frame = (entity, scroll["freeze_time"])
                else:
                    camera.scroll_to_player(dtime)

                if controller.should_hot_swap_level:
                    controller.should_hot_swap_level = False
                    if level.hot_swap_level is not None:
                        cur_time                 = level.time
                        cur_target_time          = level.target_time
                        cur_deaths               = level.player.deaths_this_level
                        cur_kills                = level.player.kills_this_level
                        cur_been_hit             = level.player.been_hit_this_level
                        cur_been_seen            = level.player.been_seen_this_level
                        cur_enemies_available    = level.enemies_available
                        cur_objectives_collected = level.objectives_collected
                        cur_objectives_available = level.objectives_available
                        cur_achievements         = level.achievements
                        controller.level = level = level.hot_swap_level
                        controller.hud   = hud   = HUD(level.player, win, retro=level.retro, panels_visible=controller.show_hud_panels)
                        controller.active_objective = None
                        camera.prepare(level, hud)
                        level.time        += cur_time
                        level.target_time += cur_target_time
                        level.player.deaths_this_level   += cur_deaths
                        level.player.kills_this_level    += cur_kills
                        level.player.been_hit_this_level  = bool(cur_been_hit or level.player.been_hit_this_level)
                        level.player.been_seen_this_level = bool(cur_been_seen or level.player.been_seen_this_level)
                        level.enemies_available    += cur_enemies_available
                        level.objectives_collected += cur_objectives_collected
                        level.objectives_available += cur_objectives_available
                        level.achievements.update(cur_achievements)
                        controller.activate_objective(None, True, popup=False)
                        level.take_snapshot()    # never revert across the swap: the old level's revert point is gone

            if controller.music is not None:
                pygame.mixer.music.fadeout(1000)
                pygame.mixer.music.unload()
            controller.music       = None    # the next level starts with no playlist until it sets its own
            controller.music_index = 0

            controller.should_store_steam_stats = bool(controller.should_store_steam_stats or level.award_achievements(controller.steamworks))

            if controller.should_store_steam_stats and controller.steamworks is not None:
                controller.should_store_steam_stats = False
                win.fill((0, 0, 0))
                display_text("Updating your steam achievements...", controller, min_pause_time=0, should_sleep=False, retro=level.retro)
                while True:
                    if controller.steamworks.UserStats.StoreStats():
                        break
                    else:
                        for event in pygame.event.get():
                            if event.type == pygame.QUIT:
                                controller.quit()

            if controller.goto_main:
                controller.level = None
                controller.hud   = None
                break
            elif controller.next_level is not None:
                if level.end_message is not None:
                    display_text(load_text_from_file(level.end_message) or "", controller, should_type_text=True, retro=level.retro)
                controller.save_player_profile()
                camera.fade_out(controller)
                if level.cinematics is not None and level.end_cinematic is not None:
                    for cinematic in level.end_cinematic:
                        if cinematic is not None:
                            level.cinematics.play(cinematic, win)
                for cinematic in recap_cinematics:
                    cinematics.cinematics[cinematic["name"]].text = ["Mission successful."] + level.get_recap_text()
                    cinematics.play(cinematic["name"], win)
                cur_level = controller.next_level
                controller.next_level = None

        if not controller.goto_main:
            for cinematic in end_cinematics:
                if cinematic is not None:
                    cinematics.play(cinematic["name"], win)


if __name__ == "__main__":
    try:
        main(WINDOW)
    except Exception as e:
        traceback.print_exception(e)
        handle_exception(str(e))
