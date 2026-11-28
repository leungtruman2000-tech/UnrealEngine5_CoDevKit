"""Benchmark camera helpers (editor only).

Benchmark cameras are ordinary camera actors carrying an actor tag ``<tag>:<ShotName>``
(default tag ``Bench``). The runtime benchmark (``codev.bench``) visits them sorted by ShotName.
"""

import unreal

DEFAULT_TAG = "Bench"


def find_cameras(tag=DEFAULT_TAG):
    """Return ``[(shot_name, actor)]`` for every camera tagged ``<tag>:<ShotName>``, sorted by name."""
    prefix = tag + ":"
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()
    shots = []
    for actor in actors:
        if not isinstance(actor, unreal.CameraActor):
            continue
        for t in actor.tags:
            name = str(t)
            if name.startswith(prefix):
                shots.append((name[len(prefix):], actor))
    return sorted(shots, key=lambda s: s[0])


def add_camera(shot_name, location, rotation, focal_length=24.0, tag=DEFAULT_TAG, folder="_Benchmark"):
    """Spawn (or move, if it exists) a CineCamera tagged ``<tag>:<shot_name>``.

    ``location`` is an ``unreal.Vector``; ``rotation`` an ``unreal.Rotator``.
    """
    for name, actor in find_cameras(tag):
        if name == shot_name:
            actor.set_actor_location_and_rotation(location, rotation, False, False)
            return actor
    sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    cam = sub.spawn_actor_from_class(unreal.CineCameraActor, location, rotation)
    cam.set_actor_label("BENCH_" + shot_name)
    cam.set_folder_path(folder)
    cam.tags = [unreal.Name(tag + ":" + shot_name)]
    comp = cam.get_cine_camera_component()
    comp.set_editor_property("current_focal_length", focal_length)
    comp.focus_settings.focus_method = unreal.CameraFocusMethod.DISABLE
    return cam


def pilot(shot_name, tag=DEFAULT_TAG):
    """Look through a benchmark camera in the level viewport (game view on, 100% screen percentage).

    Puts the viewport *at* the camera's view instead of piloting the actor: a piloted camera follows every later
    viewport move, which once rotated a benchmark camera to look at the sky and got saved with the level.
    """
    for name, actor in find_cameras(tag):
        if name == shot_name:
            les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
            les.eject_pilot_level_actor()
            les.editor_set_game_view(True)
            comp = actor.get_component_by_class(unreal.CameraComponent) or actor.root_component
            unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).set_level_viewport_camera_info(
                comp.get_world_location(), comp.get_world_rotation())
            unreal.SystemLibrary.execute_console_command(None, "r.ScreenPercentage 100")
            return actor
    raise RuntimeError("No benchmark camera named %r (tag %r)" % (shot_name, tag))


def screenshot(shot_name, path, width=1280, height=720, tag=DEFAULT_TAG):
    """Queue a high-res screenshot through a benchmark camera.

    Screenshots are asynchronous and a new request replaces a pending one, so take one per
    editor tick (e.g. one per Python call when driving the editor remotely).
    """
    for name, actor in find_cameras(tag):
        if name == shot_name:
            return unreal.AutomationLibrary.take_high_res_screenshot(width, height, path, actor)
    raise RuntimeError("No benchmark camera named %r (tag %r)" % (shot_name, tag))
