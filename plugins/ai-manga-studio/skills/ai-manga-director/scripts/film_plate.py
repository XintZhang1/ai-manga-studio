"""Render a film camera's set-only reference in a disposable Blender process."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import film_layout


def proof_path(image):
    return image.with_suffix(".plate.json")


def verify(image, metadata, frame, stages, master):
    if not isinstance(metadata, dict) or not metadata.get("file") or image.suffix.lower() not in {".png", ".mp4"}:
        raise ValueError("附加净景必须来自本镜机位的独立布景导出。完整带人站位运动视频由 film-motion 导出。")
    layout = film_layout.validate(master)
    row = next(r for r in layout["shots"] if r["id"] == stages["film_source"]["shot"])
    proof = film_layout.read(image.parent / metadata["file"])
    if image.suffix.lower() == ".mp4":
        time_matches = frame is None and proof.get("frames") == row["frames"]
    else:
        time_matches = (type(frame) is int and 0 <= frame <= row["frames"][1] - row["frames"][0]
                        and proof.get("frame") == row["frames"][0] + frame)
    if (not time_matches or proof.get("kind") not in {"set_only", "spatial_guide"} or proof.get("shot") != row["id"]
            or proof.get("scene") != layout["scene"] or proof.get("camera") != row["camera"]
            or proof.get("blend_sha256") != layout["blend_sha256"]
            or proof.get("sha256") != film_layout.digest(image)):
        raise ValueError("净景图与本镜机位、帧号、母版或画面指纹不一致，请从母版重新导出。")
    if proof["kind"] == "spatial_guide":
        guide = image.parent / proof["guide"]
        if proof.get("guide_sha256") != film_layout.digest(guide) or film_layout.read(guide).get("shot") != row["id"]:
            raise ValueError("空间标记已改动，请从本镜重新导出。")
    return proof


def exclude_surfaces(objects):
    """Remove drawable proxies from the disposable render scene, preserving their rig transforms."""
    for obj in objects:
        obj.hide_render = True
        if obj.type not in {"EMPTY", "ARMATURE"} or obj.instance_collection:
            for collection in list(obj.users_collection):
                collection.objects.unlink(obj)


def native(master, shot_id, frame_index, output, terrain, guide_path=None):
    import bpy

    layout = film_layout.read(master)
    row = next(r for r in layout["shots"] if r["id"] == shot_id)
    scene = bpy.data.scenes[layout["scene"]]
    bpy.context.window.scene = scene
    frame = row["frames"][0] + (frame_index or 0)
    scene.frame_set(frame)
    camera = bpy.data.objects[row["camera"]]
    if scene.camera != camera:
        raise ValueError("The active timeline camera does not match the shot")
    if guide_path:
        import spatial_guide
        guide = film_layout.read(guide_path)
        guide_frames = [frame] if frame_index is not None else range(row["frames"][0], row["frames"][1] + 1)
        anchors = spatial_guide.sample_markers(scene, guide, row, guide_frames)
    roots = {bpy.data.objects[name] for s in layout["shots"] for kind in ("proxy_cast", "background_cast")
             for name in s.get(kind, {}).values()}
    people = set(roots)
    for root in roots:
        people.update(root.children_recursive)
    collections = [bpy.data.collections[name] for name in dict.fromkeys([*layout["sets"].values(), *terrain])]
    environment = {obj for collection in collections for obj in collection.all_objects}
    for name in row.get("set_prop_roots", []):
        root=scene.objects[name]
        # Keep the hull and cargo in the prop collection. The separately rigged
        # boatman and his accessories are excluded even though they move with it.
        members=set(root.users_collection)
        environment.update(o for o in (root, *root.children_recursive)
                           if members.intersection(o.users_collection) and o not in people)
    if not environment or roots & environment:
        raise ValueError("Put the environment and the rehearsal cast in separate collections")
    # Separate rig pieces can be constrained to a joint without being its child.
    for root in roots:
        for group in root.users_collection:
            if group != scene.collection and environment.isdisjoint(group.all_objects):
                people.update(group.all_objects)
    attachments = {obj for obj in scene.objects
                   if any(getattr(c, "target", None) in people for c in obj.constraints)}
    for obj in attachments:
        people.add(obj)
        people.update(obj.children_recursive)
    excluded = []
    for obj in scene.objects:
        if obj.type in {"LIGHT", "CAMERA"}:
            continue
        if obj not in environment or obj in people or obj.type in {"ARMATURE", "FONT", "GREASEPENCIL", "GPENCIL"}:
            excluded.append(obj)
        elif obj.instance_collection and any(o in people or o not in environment for o in obj.instance_collection.all_objects):
            raise ValueError(f"Set instance {obj.name} also contains objects outside the set")
    if not guide_path and frame_index is not None:
        excluded_set = set(excluded)
        retained = sorted(obj.name for obj in environment
                          if obj not in excluded_set and not obj.hide_render)
    exclude_surfaces(excluded)
    if any(not o.hide_render for o in people if o.type not in {"LIGHT", "CAMERA"}):
        raise ValueError("A rehearsal performer is still renderable")
    # In this child process only. No save of the .blend file or its animation.
    scene.render.film_transparent = False
    scene.render.use_sequencer = False
    scene.render.use_compositing = False
    scene.render.use_stamp = False
    scene.render.resolution_percentage = 100
    if guide_path:
        spatial_guide.draw(scene, guide, anchors, guide_frames)
    fmt = scene.render.image_settings
    moving = frame_index is None
    if hasattr(fmt, "media_type"):
        fmt.media_type = "VIDEO" if moving else "IMAGE"
    if moving:
        scene.frame_start, scene.frame_end = row["frames"]
        scene.frame_step = 1
        fmt.file_format = "FFMPEG"
        scene.render.ffmpeg.format = "MPEG4"
        scene.render.ffmpeg.codec = "H264"
        scene.render.ffmpeg.audio_codec = "NONE"
    else:
        fmt.file_format = "PNG"
        fmt.color_mode = "RGB"
    scene.render.filepath = str(output)
    bpy.ops.render.render(animation=moving, write_still=not moving, scene=scene.name)
    time_range = {"frames": row["frames"]} if moving else {"frame": frame}
    proof = {"kind": "set_only", "shot": shot_id, "scene": scene.name, "camera": camera.name, **time_range,
             "blend_sha256": film_layout.digest(bpy.data.filepath), "sha256": film_layout.digest(output),
             "environment": [c.name for c in collections], "set_prop_roots": row.get("set_prop_roots", []),
             "excluded_proxy_objects": len(people)}
    if guide_path:
        proof.update(kind="spatial_guide", guide=str(guide_path), guide_sha256=film_layout.digest(guide_path))
    elif not moving:
        proof["retained_objects"] = retained
    proof_path(output).write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding="utf8")


def command(args):
    master = Path(args.layout).resolve()
    layout = film_layout.validate(master)
    row = next((s for s in layout["shots"] if s["id"] == args.shot), None)
    if row is None or (args.frame is not None and not 0 <= args.frame <= row["frames"][1] - row["frames"][0]):
        raise ValueError("Choose a frame inside the specified shot (first frame is zero)")
    output = Path(args.out).resolve()
    expected_suffix = ".mp4" if args.frame is None else ".png"
    if output.suffix.lower() != expected_suffix:
        raise ValueError("Use a PNG for one frame, or omit --frame to render a set-only MP4")
    blender = args.blender or shutil.which("blender")
    if not blender:
        raise ValueError("Specify the Blender executable with --blender")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        staged = Path(directory) / output.name
        guide = Path(args.spatial_guide).resolve(strict=True) if getattr(args, "spatial_guide", None) else None
        args_list = [str(blender), "--background", "--factory-startup", "--disable-autoexec", str(master.parent / layout["blend"]),
                     "--python-exit-code", "1", "--python", str(Path(__file__).resolve()), "--",
                     str(master), args.shot, str(args.frame) if args.frame is not None else "-", str(staged),
                     str(guide) if guide else "-", *args.shared_collection]
        subprocess.run(args_list, check=True)
        if guide:
            metadata = film_layout.read(proof_path(staged))
            metadata["guide"] = os.path.relpath(guide, output.parent)
            proof_path(staged).write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf8")
        os.replace(staged, output)
        os.replace(proof_path(staged), proof_path(output))
    print(f"{args.shot}: {row['camera']}, set-only reference {output.name}")


if __name__ == "__main__":
    master_path, shot, frame, image, guide, *terrain = sys.argv[sys.argv.index("--") + 1:]
    native(Path(master_path), shot, None if frame == "-" else int(frame), Path(image), terrain,
           Path(guide) if guide != "-" else None)

