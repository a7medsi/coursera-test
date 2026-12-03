"""Floor plan -> Blender scene + walkthrough camera.

Runs three ways, unchanged:
  1. Pasted into Higgsfield 3D Jutsu (`scene_builder_3d_run_python`): set PLAN = {...} above it.
  2. Inside Blender (Scripting tab, or via blender-mcp): set PLAN or PLAN_PATH.
  3. Headless: blender -b -P floorplan_to_blender.py -- plan.json [out_dir]
     Env: RENDER_ENGINE=CYCLES (no GPU), RENDER_VIDEO=1 (also write camera_move.mp4),
          FRAME_STEP=n (render every n-th frame of the video, for quick drafts)

Plan format (metres, origin bottom-left of the plan, +Y = up on the drawing):
{
  "wall_height": 2.7, "wall_thickness": 0.15,
  "rooms":   [{"name": "Living", "polygon": [[0,0],[6,0],[6,4],[0,4]]}, ...],
  "walls":   [{"from": [0,0], "to": [6,0]}, ...],          # optional: derived from room edges if absent
  "doors":   [{"at": [3,4], "width": 0.9, "height": 2.1}],   # point on a wall centreline
  "windows": [{"at": [0,2], "width": 1.6, "sill": 0.9, "height": 1.3}],
  "path":    [[1,1],[3,2],[3,5],[5,7]],                      # the line drawn over the plan
  "camera":  {"height": 1.5, "speed": 0.9, "room_speed": 0.35, "fps": 24, "lens": 18}
}
"""
import json
import math
import os
import sys

import bpy
from mathutils import Vector

# ---------------------------------------------------------------- helpers


def _clean_scene():
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for coll in (bpy.data.meshes, bpy.data.materials, bpy.data.cameras, bpy.data.lights, bpy.data.curves):
        for block in list(coll):
            if block.users == 0:
                coll.remove(block)


def _mat(name, rgb, rough=0.8):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    if m.node_tree is None:  # Blender < 5 creates materials without nodes
        m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
        bsdf.inputs["Roughness"].default_value = rough
    m.diffuse_color = (*rgb, 1.0)
    return m


def _box(name, centre, size, rot_z=0.0, mat=None):
    mesh = bpy.data.meshes.new(name)
    sx, sy, sz = (s / 2 for s in size)
    verts = [(x, y, z) for x in (-sx, sx) for y in (-sy, sy) for z in (-sz, sz)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    ob = bpy.data.objects.new(name, mesh)
    ob.location = centre
    ob.rotation_euler = (0, 0, rot_z)
    if mat:
        ob.data.materials.append(mat)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def _poly_area_centroid(poly):
    a = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
        c = x0 * y1 - x1 * y0
        a += c
        cx += (x0 + x1) * c
        cy += (y0 + y1) * c
    a *= 0.5
    if abs(a) < 1e-9:
        return 0.0, (poly[0][0], poly[0][1])
    return abs(a), (cx / (6 * a), cy / (6 * a))


def _point_in_poly(p, poly):
    x, y = p
    inside = False
    for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
            inside = not inside
    return inside


def _derive_walls(rooms):
    """Room edges become walls. Collinear overlapping edges (shared or partly shared
    between neighbouring rooms) are merged so no two walls overlap."""
    lines = {}
    for r in rooms:
        p = r["polygon"]
        for a, b in zip(p, p[1:] + p[:1]):
            a, b = Vector(a), Vector(b)
            d = b - a
            if d.length < 1e-6:
                continue
            u = d.normalized()
            if u.x < -1e-9 or (abs(u.x) < 1e-9 and u.y < 0):
                u = -u
            n = Vector((-u.y, u.x))
            key = (round(math.atan2(u.y, u.x), 3), round(n.dot(a), 3))
            t0, t1 = sorted((u.dot(a), u.dot(b)))
            lines.setdefault(key, (u, n.dot(a), []))[2].append([t0, t1])
    walls = []
    for u, off, spans in lines.values():
        spans.sort()
        merged = [spans[0]]
        for t0, t1 in spans[1:]:
            if t0 <= merged[-1][1] + 1e-3:
                merged[-1][1] = max(merged[-1][1], t1)
            else:
                merged.append([t0, t1])
        n = Vector((-u.y, u.x))
        for t0, t1 in merged:
            a, b = u * t0 + n * off, u * t1 + n * off
            walls.append({"from": [a.x, a.y], "to": [b.x, b.y]})
    return walls


def _openings_on(wall, openings, tol):
    """Return [(t_start, t_end, z0, z1)] along the wall (in metres) for openings that sit on it."""
    a, b = Vector(wall["from"]), Vector(wall["to"])
    d = b - a
    length = d.length
    if length < 1e-6:
        return []
    u = d / length
    res = []
    for o in openings:
        p = Vector(o["at"])
        t = (p - a).dot(u)
        dist = (p - (a + u * t)).length
        if dist <= tol and -1e-6 <= t <= length + 1e-6:
            half = o["width"] / 2
            z0 = o.get("sill", 0.0)
            res.append((max(0.0, t - half), min(length, t + half), z0, z0 + o["height"]))
    return sorted(res)


# ---------------------------------------------------------------- build


def build(plan):
    scene = bpy.context.scene
    H = plan.get("wall_height", 2.7)
    T = plan.get("wall_thickness", 0.15)
    rooms = plan["rooms"]
    walls = plan.get("walls") or _derive_walls(rooms)
    openings = [dict(o, sill=0.0) for o in plan.get("doors", [])] + list(plan.get("windows", []))

    m_wall = _mat("MAT_wall", (0.86, 0.84, 0.80), 0.9)
    m_floor = _mat("MAT_floor", (0.62, 0.50, 0.38), 0.6)
    m_ceiling = _mat("MAT_ceiling", (0.92, 0.92, 0.90), 0.95)

    # floors + ceilings per room
    for r in rooms:
        pts = r["polygon"]
        name = r["name"].replace(" ", "_")
        for kind, z, mat in (("FLOOR", 0.0, m_floor), ("CEIL", H, m_ceiling)):
            me = bpy.data.meshes.new(f"ENV_{kind}_{name}")
            me.from_pydata([(x, y, z) for x, y in pts], [], [list(range(len(pts)))])
            me.update()
            ob = bpy.data.objects.new(me.name, me)
            ob.data.materials.append(mat)
            ob["room"] = r["name"]
            scene.collection.objects.link(ob)
            if kind == "CEIL":
                ob.hide_viewport = True  # keep the preview open from above; renders still see it
                ob["ceiling"] = True

    # walls, split around door/window openings
    n = 0
    for w in walls:
        a, b = Vector(w["from"]), Vector(w["to"])
        d = b - a
        L = d.length
        if L < 1e-6:
            continue
        u = d / L
        ang = math.atan2(d.y, d.x)
        segs = []  # (t0, t1, z0, z1)
        cursor = 0.0
        for t0, t1, z0, z1 in _openings_on(w, openings, T):
            if t0 > cursor:
                segs.append((cursor, t0, 0.0, H))
            if z0 > 0:
                segs.append((t0, t1, 0.0, z0))  # under a window
            if z1 < H:
                segs.append((t0, t1, z1, H))  # lintel
            cursor = max(cursor, t1)
        if cursor < L:
            segs.append((cursor, L, 0.0, H))
        for t0, t1, z0, z1 in segs:
            if t1 - t0 < 1e-3 or z1 - z0 < 1e-3:
                continue
            # extend only at the wall's own ends (by T/2) so corners close without overlaps
            e0 = T / 2 if t0 < 1e-6 else 0.0
            e1 = T / 2 if t1 > L - 1e-6 else 0.0
            t0, t1 = t0 - e0, t1 + e1
            mid = a + u * ((t0 + t1) / 2)
            _box(f"ENV_wall_{n:03d}", (mid.x, mid.y, (z0 + z1) / 2), (t1 - t0, T, z1 - z0), ang, m_wall)
            n += 1

    # light rig: sun + soft fill
    sun = bpy.data.lights.new("LGT_key", "SUN")
    sun.energy = 3.0
    sun.angle = math.radians(3)
    ob = bpy.data.objects.new("LGT_key", sun)
    ob.rotation_euler = (math.radians(50), 0, math.radians(35))
    scene.collection.objects.link(ob)
    xs = [p[0] for r in rooms for p in r["polygon"]]
    ys = [p[1] for r in rooms for p in r["polygon"]]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    fill = bpy.data.lights.new("LGT_fill", "POINT")
    fill.energy = 400
    ob = bpy.data.objects.new("LGT_fill", fill)
    ob.location = (cx, cy, H - 0.3)
    scene.collection.objects.link(ob)
    if scene.world is None:
        scene.world = bpy.data.worlds.new("World")
    scene.world.color = (0.35, 0.37, 0.40)

    return {"walls": n, "rooms": len(rooms), "bounds": [min(xs), min(ys), max(xs), max(ys)], "height": H}


def camera_path(plan):
    """Camera flies along plan['path'] at eye height; slows to room_speed near each room centre."""
    scene = bpy.context.scene
    cam_cfg = plan.get("camera", {})
    h = cam_cfg.get("height", 1.5)
    v_fast = cam_cfg.get("speed", 0.9)  # m/s in corridors / doorways
    v_slow = cam_cfg.get("room_speed", 0.35)  # m/s while inside a room's core
    fps = cam_cfg.get("fps", 24)
    path = [Vector((x, y)) for x, y in plan["path"]]
    rooms = plan["rooms"]

    # resample path every 0.1 m
    pts = [path[0]]
    for a, b in zip(path, path[1:]):
        seg = b - a
        steps = max(1, int(seg.length / 0.1))
        pts += [a + seg * (i / steps) for i in range(1, steps + 1)]

    centres = [(_poly_area_centroid(r["polygon"])[1], math.sqrt(_poly_area_centroid(r["polygon"])[0]) / 2, r["name"]) for r in rooms]

    def speed_at(p):
        best = v_fast
        for (cx, cy), radius, _ in centres:
            dist = (p - Vector((cx, cy))).length
            k = max(0.0, min(1.0, dist / max(radius, 0.5)))  # 0 at centre, 1 at edge
            best = min(best, v_slow + (v_fast - v_slow) * (k * k))
        return best

    # time-parametrise
    times = [0.0]
    for a, b in zip(pts, pts[1:]):
        mid = (a + b) / 2
        times.append(times[-1] + (b - a).length / speed_at(mid))

    cam_data = bpy.data.cameras.new("CAM_walk")
    cam_data.lens = cam_cfg.get("lens", 18)
    cam_data.clip_start = 0.05
    cam = bpy.data.objects.new("CAM_walk", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.rotation_mode = "XYZ"

    # smoothed look-ahead direction, keyed every ~1/4 s
    look_ahead = 8  # samples (~0.8 m)
    step_t = 0.25
    next_t = 0.0
    prev_yaw = None
    room_marks = []
    for i, (p, t) in enumerate(zip(pts, times)):
        if t + 1e-9 < next_t and i != len(pts) - 1:
            continue
        next_t += step_t
        j = min(len(pts) - 1, i + look_ahead)
        d = pts[j] - p if j != i else (p - pts[max(0, i - 1)])
        yaw = math.atan2(d.y, d.x) - math.pi / 2
        if prev_yaw is not None:  # unwrap to avoid spins
            while yaw - prev_yaw > math.pi:
                yaw -= 2 * math.pi
            while yaw - prev_yaw < -math.pi:
                yaw += 2 * math.pi
        prev_yaw = yaw
        frame = 1 + round(t * fps)
        cam.location = (p.x, p.y, h)
        cam.rotation_euler = (math.radians(88), 0, yaw)
        cam.keyframe_insert("location", frame=frame)
        cam.keyframe_insert("rotation_euler", frame=frame)
        for r in rooms:
            if _point_in_poly((p.x, p.y), r["polygon"]) and (not room_marks or room_marks[-1][0] != r["name"]):
                room_marks.append((r["name"], frame))

    scene.render.fps = fps
    scene.frame_start = 1
    scene.frame_end = 1 + round(times[-1] * fps)

    # room "hold" frames = slowest point inside each room: good stills for step 3
    stills = []
    for name in dict.fromkeys(n for n, _ in room_marks):
        poly = next(r["polygon"] for r in rooms if r["name"] == name)
        inside = [(speed_at(p), round(t * fps) + 1) for p, t in zip(pts, times) if _point_in_poly((p.x, p.y), poly)]
        if inside:
            stills.append({"room": name, "frame": min(inside)[1]})

    # path line object so the route is visible in previews
    curve = bpy.data.curves.new("GUIDE_path", "CURVE")
    curve.dimensions = "3D"
    spl = curve.splines.new("POLY")
    spl.points.add(len(path) - 1)
    for k, v in enumerate(path):
        spl.points[k].co = (v.x, v.y, 0.02, 1)
    curve.bevel_depth = 0.04
    guide = bpy.data.objects.new("GUIDE_path", curve)
    guide.data.materials.append(_mat("MAT_guide", (0.95, 0.2, 0.1), 0.5))
    guide.hide_render = True
    scene.collection.objects.link(guide)

    return {"seconds": round(times[-1], 1), "frames": scene.frame_end, "fps": fps, "route": [n for n, _ in room_marks], "stills": stills}


def _render(path, w=960, h=540):
    """EEVEE by default; set RENDER_ENGINE=CYCLES on machines without a GPU/EGL."""
    s = bpy.context.scene
    engine = os.environ.get("RENDER_ENGINE", "BLENDER_EEVEE")
    s.render.engine = engine
    if engine == "CYCLES":
        s.cycles.samples = 24
        s.cycles.use_denoising = True
    s.render.resolution_x, s.render.resolution_y = w, h
    s.render.resolution_percentage = 100
    s.render.filepath = path
    s.render.image_settings.file_format = "PNG"
    bpy.ops.render.render(write_still=True)


def render_camera_move(path, w=640, h=360, frame_step=1):
    """Rough camera-move MP4 (step 2): the driving video for Seedance in step 4."""
    s = bpy.context.scene
    s.render.engine = os.environ.get("RENDER_ENGINE", "BLENDER_WORKBENCH")
    if s.render.engine == "CYCLES":
        s.cycles.samples = 4
        s.cycles.use_denoising = True
    s.render.resolution_x, s.render.resolution_y = w, h
    s.render.resolution_percentage = 100
    s.frame_step = frame_step
    s.render.image_settings.media_type = "VIDEO"
    s.render.image_settings.file_format = "FFMPEG"
    s.render.ffmpeg.format = "MPEG4"
    s.render.ffmpeg.codec = "H264"
    s.render.filepath = path
    bpy.ops.render.render(animation=True)
    s.frame_step = 1
    s.render.image_settings.media_type = "IMAGE"


def preview_camera(plan, info):
    """Top-down orthographic camera over the whole plan (ceilings hidden from render)."""
    x0, y0, x1, y1 = info["bounds"]
    cd = bpy.data.cameras.new("CAM_plan")
    cd.type = "ORTHO"
    cd.ortho_scale = max(x1 - x0, y1 - y0) * 1.15
    ob = bpy.data.objects.new("CAM_plan", cd)
    ob.location = ((x0 + x1) / 2, (y0 + y1) / 2, 20)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def run(plan, out_dir=None):
    _clean_scene()
    info = build(plan)
    walk = camera_path(plan) if plan.get("path") else None
    plan_cam = preview_camera(plan, info)
    result = {"scene": info, "walkthrough": walk}
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        scene = bpy.context.scene
        walk_cam = scene.camera
        ceilings = [o for o in scene.objects if o.get("ceiling")]
        for c in ceilings:
            c.hide_render = True
        scene.camera = plan_cam
        _render(os.path.join(out_dir, "preview_top.png"), 1024, 1024)
        guide = scene.objects.get("GUIDE_path")
        if guide:
            guide.hide_render = False
            _render(os.path.join(out_dir, "preview_path.png"), 1024, 1024)
            guide.hide_render = True
        for c in ceilings:
            c.hide_render = False
        if walk:
            scene.camera = walk_cam
            for s in walk["stills"]:
                scene.frame_set(s["frame"])
                _render(os.path.join(out_dir, f"room_{s['room'].replace(' ', '_')}.png"))
            if os.environ.get("RENDER_VIDEO"):
                step = int(os.environ.get("FRAME_STEP", "1"))
                render_camera_move(os.path.join(out_dir, "camera_move.mp4"), frame_step=step)
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(os.path.join(out_dir, "walkthrough.blend")))
    return result


if __name__ == "__main__":
    if "PLAN" in globals():  # pasted into a Blender session / 3D Jutsu with PLAN defined above
        result = run(globals()["PLAN"])
    else:
        argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
        plan_path = globals().get("PLAN_PATH") or (argv[0] if argv else None)
        with open(plan_path) as f:
            plan = json.load(f)
        out = argv[1] if len(argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(plan_path)), "out")
        result = run(plan, out)
    print(json.dumps(result, indent=2))
