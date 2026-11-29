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


def plan_auto_cameras(max_shots=4, tag=DEFAULT_TAG, eye_height=170.0):
    """Shots for a level that has none yet, as ``[(name, location, rotation, source)]`` (nothing is spawned).

    * Existing camera actors the level's authors placed (their showcase views) are reused first, in label order.
    * Otherwise, from the bounds of the level's static geometry: one aerial view over a corner looking at the centre
      (worst case: everything in view), then ground-level views at eye height from points around the centre, looking
      across it. Ground points are found by tracing down onto the geometry, so they're repeatable.
    Apply the same plan to the original and the fixed copy (:func:`add_cameras`) so both are measured identically.
    """
    import math
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()
    if find_cameras(tag):
        return []
    authored = sorted([a for a in actors if isinstance(a, unreal.CameraActor)], key=lambda a: a.get_actor_label())
    plan = []
    for i, cam in enumerate(authored[:max_shots]):
        comp = cam.get_component_by_class(unreal.CameraComponent) or cam.root_component
        plan.append(("%02d_%s" % (i + 1, cam.get_actor_label().replace(" ", "")), comp.get_world_location(),
                     comp.get_world_rotation(), "authored camera " + cam.get_actor_label()))
    if plan:
        return plan

    pts = [a.get_actor_location() for a in actors if isinstance(a, unreal.StaticMeshActor)] or \
          [a.get_actor_location() for a in actors]
    xs, ys, zs = sorted(p.x for p in pts), sorted(p.y for p in pts), sorted(p.z for p in pts)
    q = lambda v, f: v[int((len(v) - 1) * f)]   # percentiles: ignore far-out stragglers (sky domes, kill planes)
    lo, hi = unreal.Vector(q(xs, .05), q(ys, .05), q(zs, .05)), unreal.Vector(q(xs, .95), q(ys, .95), q(zs, .95))
    centre = unreal.Vector((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, (lo.z + hi.z) / 2)
    size = max(hi.x - lo.x, hi.y - lo.y, 1000.0)

    def look(frm, to):
        d = to - frm
        yaw = math.degrees(math.atan2(d.y, d.x))
        pitch = math.degrees(math.atan2(d.z, math.hypot(d.x, d.y)))
        return unreal.Rotator(0.0, pitch, yaw)    # (roll, pitch, yaw)

    aerial = unreal.Vector(lo.x, lo.y, hi.z + size * 0.35)
    plan.append(("01_Aerial", aerial, look(aerial, centre), "auto: aerial over the level bounds"))
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    ring = [(0.0, 0.0), (0.25, 0.0), (-0.25, 0.15), (0.0, -0.25), (0.2, 0.25)]
    for dx, dy in ring:
        if len(plan) >= max_shots:
            break
        top = unreal.Vector(centre.x + dx * size, centre.y + dy * size, hi.z + 5000)
        hit = unreal.SystemLibrary.line_trace_single(world, top, top - unreal.Vector(0, 0, 200000),
                                                     unreal.TraceTypeQuery.ECC_VISIBILITY, False, [],
                                                     unreal.DrawDebugTrace.NONE, True)
        p = [v for v in hit.to_tuple() if isinstance(v, unreal.Vector)] if hit else []
        ground = p[0] if p else unreal.Vector(top.x, top.y, lo.z)   # no collision: fall back to the low bound
        eye = ground + unreal.Vector(0, 0, eye_height)
        target = unreal.Vector(centre.x - dx * size, centre.y - dy * size, eye.z) if (dx or dy) else \
            unreal.Vector(centre.x + size * 0.3, centre.y + size * 0.1, eye.z)
        plan.append(("%02d_Ground%d" % (len(plan) + 1, len(plan)), eye, look(eye, target), "auto: ground level"))
    return plan


def add_cameras(plan, tag=DEFAULT_TAG):
    """Spawn the shots of :func:`plan_auto_cameras` (or any ``[(name, location, rotation, ...)]``) in the open level."""
    return [add_camera(p[0], p[1], p[2], tag=tag) for p in plan]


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
