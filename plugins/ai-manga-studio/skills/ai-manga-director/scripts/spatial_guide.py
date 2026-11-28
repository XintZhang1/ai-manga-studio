"""Draw a camera-space blocking guide in a disposable Blender scene."""
import math


def point(value):
    if not isinstance(value, list) or len(value) != 3 or not all(
            isinstance(component, (int, float)) and math.isfinite(component) for component in value):
        raise ValueError("示意点需要三个有限的 Blender 坐标。")
    return tuple(value)


def sample_markers(scene, spec, shot, frames):
    """Read animated ground contacts before hiding any keyed performers or props."""
    from mathutils import Vector

    if spec.get("shot") != shot["id"] or not (spec.get("paths") or spec.get("markers")):
        raise ValueError("请为当前镜头填写岸线、通道或位置标记。")
    cast = {**shot.get("proxy_cast", {}), **shot.get("background_cast", {})}
    anchors = []
    for marker in spec.get("markers", []):
        if "cast" in marker:
            root = scene.objects[cast[marker["cast"]]]
            anchors.append((root, Vector(point(marker.get("offset", [0, 0, 0])))))
        else:
            anchors.append((None, Vector(point(marker["point"]))))
    samples = [[] for _ in anchors]
    previous = scene.frame_current
    for frame in frames:
        scene.frame_set(frame)
        if scene.camera.name != shot["camera"]:
            raise ValueError("空间示意跨出了本镜摄影机的有效时段。")
        for positions, (root, offset) in zip(samples, anchors):
            positions.append(tuple(root.matrix_world @ offset if root else offset))
    scene.frame_set(previous)
    return samples


def draw(scene, spec, samples, frames):
    import bpy

    # Surfaces still occlude marks in depth. Every visible surface shares the
    # background color, so no facade, foliage, clothing, shading or texture is exported.
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.dither_intensity = 0
    scene.view_settings.view_transform = "Raw"
    scene.view_settings.look = "None"
    scene.view_settings.exposure, scene.view_settings.gamma = 0, 1
    shade = scene.display.shading
    shade.light, shade.color_type = "FLAT", "OBJECT"
    shade.show_shadows = shade.show_cavity = shade.show_specular_highlight = False
    shade.show_object_outline = shade.show_xray = False
    shade.background_type = "WORLD"
    paper = (.89, .91, .92)
    if not scene.world:
        scene.world = bpy.data.worlds.new("Guide paper")
    scene.world.color = paper
    for obj in scene.objects:
        obj.color = (*paper, 1)
    ink = (.16, .30, .37, 1)
    for path in spec.get("paths", []):
        points = [point(value) for value in path["points"]]
        if len(points) < 2:
            raise ValueError("通路线至少有两个三维定位点。")
        curve = bpy.data.curves.new(path["name"], "CURVE")
        curve.dimensions = "3D"
        curve.bevel_depth = .060
        curve.bevel_resolution = 2
        spline = curve.splines.new("POLY")
        spline.points.add(len(points) - 1)
        for control, xyz in zip(spline.points, points):
            control.co = (*xyz, 1)
        obj = bpy.data.objects.new(path["name"], curve)
        scene.collection.objects.link(obj)
        obj.color = ink
    for marker, positions in zip(spec.get("markers", []), samples):
        radius = .13 if "cast" in marker else .24
        bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, radius=radius, location=positions[0])
        obj = bpy.context.object
        obj.name = marker["name"]
        obj.color = (.54, .30, .16, 1) if "cast" in marker else ink
        if len(frames) > 1 and any(p != positions[0] for p in positions[1:]):
            for frame, pos in zip(frames, positions):
                obj.location = pos
                obj.keyframe_insert(data_path="location", frame=frame)
    scene.frame_set(frames[0])
