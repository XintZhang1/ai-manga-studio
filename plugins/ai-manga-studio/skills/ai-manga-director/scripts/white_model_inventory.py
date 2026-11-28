"""Inventory the active Blender scene and measure visible silhouettes over a shot.

Run Blender in background with --python-exit-code 1 -P this_file -- --out manifest.json
[--start 241 --end 528 --step 1 --percent 25]. The source .blend is never saved.
The visibility pass uses opaque Workbench silhouettes. Transparent materials, reflection,
shadows and tiny/subpixel details require a check against the original render.
"""
import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

import bpy
import numpy as np


def camera_pass(scene, percent):
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_percentage = percent
    scene.render.film_transparent = True
    scene.render.use_sequencer = False
    scene.render.use_compositing = False
    scene.display.render_aa = "OFF"
    shade = scene.display.shading
    shade.light = "FLAT"
    shade.color_type = "OBJECT"
    shade.show_shadows = False
    shade.show_cavity = False
    shade.show_specular_highlight = False
    shade.show_object_outline = False
    shade.show_xray = False
    scene.view_settings.view_transform = "Raw"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0
    scene.view_settings.gamma = 1
    scene.render.dither_intensity = 0
    settings = scene.render.image_settings
    if hasattr(settings, "media_type"):
        settings.media_type = "IMAGE"
    settings.file_format = "PNG"
    settings.color_mode = "RGBA"
    settings.color_depth = "8"


def silhouette_samples(scene, path, count, *, bounds=False):
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        image.colorspace_settings.name = "Non-Color"
        width, height = image.size[:]
        buffer = np.empty(len(image.pixels), dtype=np.float32)
        image.pixels.foreach_get(buffer)
    finally:
        bpy.data.images.remove(image)
    pixels = np.rint(buffer.reshape(height, width, 4)[::-1] * 255).astype(np.int32)
    rgb = pixels[:, :, :3]
    valid = (pixels[:, :, 3] == 255) & np.all(rgb % 8 == 4, axis=2)
    codes = rgb[:, :, 0] // 8 + (rgb[:, :, 1] // 8 << 5) + (rgb[:, :, 2] // 8 << 10)
    yy, xx = np.nonzero(valid & (codes > 0) & (codes <= count))
    ids = codes[yy, xx]
    totals = np.bincount(ids, minlength=count + 1)
    sum_x = np.bincount(ids, weights=xx, minlength=count + 1)
    sum_y = np.bincount(ids, weights=yy, minlength=count + 1)
    # The pixel nearest each silhouette's centroid is guaranteed to lie on that object.
    distance = (xx - sum_x[ids] / totals[ids]) ** 2 + (yy - sum_y[ids] / totals[ids]) ** 2
    order = np.lexsort((distance, ids))
    groups, first = np.unique(ids[order], return_index=True)
    samples = [(int(i), int(totals[i]), int(xx[index]), int(yy[index]))
               for i, index in zip(groups, order[first])]
    if not bounds:
        return samples
    left = np.full(count + 1, width)
    top = np.full(count + 1, height)
    right = np.zeros(count + 1, dtype=int)
    bottom = np.zeros(count + 1, dtype=int)
    np.minimum.at(left, ids, xx)
    np.minimum.at(top, ids, yy)
    np.maximum.at(right, ids, xx)
    np.maximum.at(bottom, ids, yy)
    return [(i, pixels, x, y, int(left[i]), int(top[i]), int(right[i])+1, int(bottom[i])+1)
            for i, pixels, x, y in samples]


def object_row(obj):
    data = obj.data
    keys = getattr(data, "shape_keys", None)
    return {
        "name": obj.name, "type": obj.type, "parent": obj.parent.name if obj.parent else None,
        "collections": sorted(c.name for c in obj.users_collection),
        "hidden_render_at_start": bool(obj.hide_render),
        "materials": sorted({slot.material.name for slot in obj.material_slots if slot.material}),
        "has_object_animation": bool(obj.animation_data),
        "has_data_animation": bool(getattr(data, "animation_data", None)),
        "has_shape_animation": bool(keys and keys.animation_data),
        "blocking_id": obj.get("blocking_id"), "production_id": obj.get("production_id"),
        "instance_collection": obj.instance_collection.name if obj.instance_collection else None,
        "instance_sources": (sorted(member.name for member in obj.instance_collection.all_objects)
                             if obj.instance_type == "COLLECTION" and obj.instance_collection else []),
        "constraints": [{"name": c.name, "type": c.type,
                         "target": getattr(getattr(c, "target", None), "name", None),
                         "subtarget": getattr(c, "subtarget", None)} for c in obj.constraints],
        "transform_changed_on_sample": False, "visible_samples": []
    }


def scene_sources(scene):
    """Include detached source collections used by instancers in this scene."""
    objects = set(scene.objects)
    pending = list(objects)
    while pending:
        instancer = pending.pop()
        collection = instancer.instance_collection
        if instancer.instance_type != "COLLECTION" or not collection:
            continue
        for source in collection.all_objects:
            if source not in objects:
                objects.add(source)
                pending.append(source)
    return sorted(objects, key=lambda ob: ob.name)


def animation_curves(owner):
    from bpy_extras.anim_utils import animdata_get_channelbag_for_assigned_slot

    animation = owner.animation_data
    if not animation:
        return []
    bag = animdata_get_channelbag_for_assigned_slot(animation) if animation.action else None
    curves = list(bag.fcurves) if bag else list(getattr(animation.action, "fcurves", ()))
    return curves + list(animation.drivers)


def set_id_colors(objects):
    # This mutation is limited to the background inspection process.
    for index, obj in enumerate(objects, 1):
        for curve in animation_curves(obj):
            if curve.data_path == "color":
                curve.mute = True
        obj.color = (*[(((index >> shift) & 31) * 8 + 4) / 255 for shift in (0, 5, 10)], 1)


def extract(args):
    scene = bpy.context.scene
    start = args.start if args.start is not None else scene.frame_start
    end = args.end if args.end is not None else scene.frame_end
    if end < start or args.step < 1 or not 1 <= args.percent <= 100:
        raise ValueError("Invalid frame interval or resolution percentage")
    scene.frame_set(start)
    if not scene.camera:
        raise ValueError("The active scene has no camera")
    objects = scene_sources(scene)
    if len({ob.name for ob in objects}) != len(objects):
        raise ValueError("Linked objects with identical names need distinct local names for the contract")
    if len(objects) > 32767:
        raise ValueError("Split the scene into shot view layers before running this 32767-ID pass")
    path = Path(bpy.data.filepath)
    if not path.is_file():
        raise ValueError("Open a saved Blender source file")
    rows = [object_row(ob) for ob in objects]
    origins = np.array([np.array(ob.matrix_world) for ob in objects])
    set_id_colors(objects)
    for curve in animation_curves(scene):
        if curve.data_path.startswith("display.shading."):
            curve.mute = True
    camera_pass(scene, args.percent)
    frames = sorted(set(range(start, end + 1, args.step)) | {end})
    cameras = []
    with tempfile.TemporaryDirectory(prefix="white-model-ids-") as tmp:
        for frame in frames:
            scene.frame_set(frame)
            cameras.append(scene.camera.name)
            differences = np.max(np.abs(np.array([np.array(ob.matrix_world) for ob in objects]) - origins), axis=(1, 2))
            for index in np.flatnonzero(differences > 0.00001):
                rows[index]["transform_changed_on_sample"] = True
            for index, pixels, x, y, left, top, right, bottom in silhouette_samples(
                    scene, Path(tmp) / "ids.png", len(rows), bounds=True):
                rows[index - 1]["visible_samples"].append([frame, pixels, x, y])
                rows[index - 1].setdefault("visible_bounds", []).append([frame, left, top, right, bottom])
    return {
        "source": str(path), "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "scene": scene.name, "blender_version": bpy.app.version_string, "frame_start": start,
        "frame_end": end, "sampled_frames": frames, "cameras_at_sampled_frames": cameras,
        "sample_width": scene.render.resolution_x * args.percent // 100,
        "sample_height": scene.render.resolution_y * args.percent // 100,
        "sample_columns": ["blend_frame", "opaque_pixel_count", "interior_pixel_x", "interior_pixel_y_from_top"],
        "method": "Workbench opaque ID silhouettes from the active camera. Workbench can color an instanced collection as its instancer; such samples locate the assembly, and instance_sources lists its members without claiming individual visibility. Missing pixels do not establish invisibility in the source render.",
        "objects": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--start", type=int)
    parser.add_argument("--end", type=int)
    parser.add_argument("--step", type=int, default=1, help="Sample every frame by default; increase only for a draft inspection")
    parser.add_argument("--percent", type=int, default=25)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    if not bpy.app.background:
        parser.error("Use a background Blender session. This process temporarily replaces render settings.")
    if args.out.resolve() == Path(bpy.data.filepath).resolve():
        parser.error("The output JSON must differ from the Blender source")
    result = extract(args)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), "utf-8")


if __name__ == "__main__":
    main()




