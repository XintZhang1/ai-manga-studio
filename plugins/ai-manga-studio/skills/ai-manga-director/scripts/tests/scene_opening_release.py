"""Regression cases for the difference between a scene opening and a continuous join."""
import copy
import json
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from director_contract import digest
from scene_openings import check_cardinality, observed_cast, verify_sources
from shot_join import media_frame


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf8")


def reject(action, fragment):
    try:
        action()
    except ValueError as error:
        assert fragment in str(error), str(error)
    else:
        raise AssertionError("Unexpected pass: " + fragment)


with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    board = root / "board.json"
    save(board, {"rows": [{"id": "a", "scene": "house"}, {"id": "b", "scene": "house"},
                          {"id": "c", "scene": "bridge"}, {"id": "d", "scene": "house"}]})
    save(root / "project.json", {"series_review": {"storyboard": {"file": board.name, "sha256": digest(board)}},
                                 "previs": {"join_policy": {"storyboard": board.name, "records": {"b": "b.join.json"}}}})
    image = {"id": "OPEN", "kind": "image", "role": "scene"}
    plan = {"shot_id": "a", "references": [image], "director_contract": {"white_model": {
        "scene_registration": {"OPEN": {"frame": 0, "basis": "generated_from_previs"}}}}}
    assert check_cardinality(plan, root)["new_scene"]
    for shot in ("c", "d"):
        assert check_cardinality({**plan, "shot_id": shot}, root)["new_scene"]
    for candidates in ([], [image, image]):
        reject(lambda: check_cardinality({**plan, "references": candidates}, root), "仅需一张")
    mannequin = {"id": "DRESSED", "kind": "image", "role": "layout", "provenance": {"kind": "cast_blocking"}}
    reject(lambda: check_cardinality({**plan, "references": [image, mannequin]}, root), "额外的空间示意图")
    late = copy.deepcopy(plan)
    late["director_contract"]["white_model"]["scene_registration"]["OPEN"]["frame"] = 1
    reject(lambda: check_cardinality(late, root), "实际 F000")
    reject(lambda: check_cardinality({**plan, "shot_id": "b"}, root), "上一镜选用回片")
    clip = root / "selected.avi"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"FFV1"), 24, (64, 36))
    assert writer.isOpened()
    for value in (20, 90, 170):
        writer.write(np.full((36, 64, 3), value, dtype=np.uint8))
    writer.release()
    pixels, frame, count, _ = media_frame(clip, True)
    assert frame == 2 and count == 3
    tail = root / "last.png"
    assert cv2.imwrite(str(tail), pixels)
    selected = {"video": clip.name, "sha256": digest(clip)}
    join = {"storyboard": board.name, "previous": {"shot": "a", "approved_return": selected}}
    save(root / "b.join.json", join)
    endpoint = {"id": "TAIL", "role": "continuity", "kind": "image", "path": tail.name, "sha256": digest(tail),
                "provenance": {"kind": "return_endpoint", "endpoint": "last", "frame": frame,
                               "source_path": clip.name, "source_sha256": digest(clip)}}
    follow = {**plan, "shot_id": "b", "references": [endpoint]}
    assert check_cardinality(follow, root)["new_scene"] is False
    endpoint["provenance"]["frame"] = 1
    reject(lambda: check_cardinality(follow, root), "实际端点")
    endpoint["provenance"]["frame"] = frame
    join["previous"]["shot"] = "c"
    save(root / "b.join.json", join)
    reject(lambda: check_cardinality(follow, root), "正式上一镜")
    receipt = root / "r.json"
    printed = {"path": tail.name, "sha256": digest(tail)}
    save(receipt, {"inputs": [{**printed, "role": "white_model_frame"}, {**printed, "role": "posed_mannequin"}]})
    reject(lambda: verify_sources(plan, root, {"plate": tail.name, "creation_receipt": receipt.name}), "人形模型输入")
    geometry = ({"p": {"role": "actor", "owner": "a"}}, {"p": {0: (.2, .5)}}, 0, {})
    mark = {"owner": "a", "occupant": "performer", "bodies": 1, "proxy_visible": False}
    notes = {"actors": {"p": mark}, "observer": "frame 0", "stray_proxies": []}
    assert observed_cast(plan, geometry, 0, notes) == ["p"]
    mark["bodies"] = 2
    reject(lambda: observed_cast(plan, geometry, 0, notes), "唯一")
    mark["bodies"] = 1
    notes["stray_proxies"] = ["pole at the actor's feet"]
    reject(lambda: observed_cast(plan, geometry, 0, notes), "木桩")
print("Passed scene changes, continuations, exact decoded tail, extra mannequin, duplicate actor and stray pole.")
