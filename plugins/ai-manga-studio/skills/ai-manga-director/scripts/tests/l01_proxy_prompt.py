"""Replay the L01 correspondence failures with the actual project files and saved canvas nodes."""

import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import proxy_prompt as lint  # noqa: E402
from director_contract import render_prompt  # noqa: E402
from proxy_space import digest, read  # noqa: E402


def replay(project):
    base = project / "shots"
    plan = read(base / "L01_占位与表演导演稿_v06.json")
    white = plan["director_contract"]["white_model"]
    geometry = lint.load_geometry(plan, base)
    cases = []

    def record(case, observed, expected="pass"):
        cases.append({"case": case, "expected": expected, "observed": observed})

    def rejects(case, error, phrases, check, *args):
        try:
            check(*args)
        except error as exc:
            reason = str(exc)
            if not all(text in reason for text in phrases):
                raise AssertionError(f"{case} 命中其他原因。{reason}") from exc
            record(case, reason, "blocked")
        else:
            raise AssertionError(f"{case} 应当拦截")

    for version in ("v04", "v05"):
        prior = read(base / f"L01_试镜导演稿_{version}.json")
        saved = read(base / f"L01_送拍回读_{version}.json")
        text = saved["node"]["data"]["params"]["prompt"]
        rules = lint.audit(prior, base, saved, text)
        if {name for name, r in rules.items() if r["status"] == "blocked"} != {
            lint.ObjectPromptError.rule,
            lint.ReferenceMatchError.rule,
        }:
            raise AssertionError(version + " 的实际送拍词未同时拦截")
        record(
            version + " 实际画布正文及附件",
            {"prompt_sha256": sha256(text.encode()).hexdigest(), "rules": rules},
            "blocked",
        )

    rejects("v06 要求已经出画的裁缝铺墙角继续产生视差", lint.ObjectPromptError,
            ("F120–177", "B03", "画外"), lint.verify_objects, plan, geometry)
    # Isolate the original character and reference regressions from the separate roof error.
    roof_beat = next(beat for beat in white["beats"] if beat["key"] == "F120–177")
    roof_beat["items"] = [item for item in roof_beat["items"] if item["id"] != "B03"]
    current = render_prompt(plan)
    facts = lint.verify_objects(plan, geometry)
    lint.check_prompt_objects(white, current)
    if (facts["visible_meshes"], facts["visible_actors"], facts["actor_beats"]) != (54, 8, 28):
        raise AssertionError("实际入画数或演员分拍覆盖数量改变")
    record("修订稿逐个对应原片中实际入画的几何与表演", facts)
    rows = white["screen_bindings"]
    for case, key, changes, phrase in (
        ("两名演员的柱位对调", "C01.01", {"point": rows["C08.01"]["point"]}, "画面定位"),
        ("女孩使用侍女的定妆", "C01.01", {"looks": rows["C08.01"]["looks"]}, "定妆"),
        ("把女孩的视线标记留下作静物", "C01.02", {"use": "set"}, "方向标记"),
    ):
        edited = deepcopy(plan)
        edited["director_contract"]["white_model"]["screen_bindings"][key].update(changes)
        rejects(case, lint.ObjectPromptError, (key, phrase), lint.verify_objects, edited, geometry)
    edited = deepcopy(plan)
    del edited["director_contract"]["white_model"]["screen_bindings"]["C08.01"]
    rejects("整根侍女占位柱漏写", lint.ObjectPromptError, ("C08.01",), lint.verify_objects, edited, geometry)

    last = white["beats"][-1]
    maid = next(x for x in last["items"] if x["id"] == "C08")
    short_text = current.replace(lint.performance_line(maid), "", 1)
    rejects(
        "实际正文漏写侍女收势",
        lint.ObjectPromptError,
        (last["key"], "C08"),
        lint.check_prompt_objects,
        white,
        short_text,
    )

    snapshot = read(base / "L01_送拍回读_v05.json")
    params = snapshot["node"]["data"]["params"]
    actual_text = params["prompt"]
    count = lint.verify_image_slots(plan, snapshot, base, actual_text)
    record("实际六个图片槽、白模视频槽及其正文标记", {"images": count, "video": white["reference"]})
    if count != 6:
        raise AssertionError("L01 实际图片数不同")
    if "【C01_FACE】{{Image 1}}" not in actual_text:
        raise AssertionError("实际 v05 的女孩头像标记不同")
    swap = actual_text.replace("【C01_FACE】{{Image 1}}", "【C01_FACE】{{Image 3}}", 1)
    rejects(
        "画布正文把女孩头像指向侍女",
        lint.ReferenceMatchError,
        ("C01_FACE", "素材槽"),
        lint.verify_image_slots,
        plan,
        snapshot,
        base,
        swap,
    )
    reread = read(base / "L01_v05_复核时画布正文与素材.json")
    mixed_text = reread["node"]["data"]["params"]["prompt"]
    if "【C01_FACE】{{Mixed 1}}" not in mixed_text:
        raise AssertionError("复核时实际画布的混合素材顺序改变")
    mixed_count = lint.verify_image_slots(plan, reread, base, mixed_text)
    record("当前画布混合编号逐项解析到同六张原图", {"images": mixed_count, "node": reread["nodeId"]})
    mixed_swap = mixed_text.replace("【C01_FACE】{{Mixed 1}}", "【C01_FACE】{{Mixed 3}}", 1)
    rejects(
        "混合素材槽把女孩头像指向侍女",
        lint.ReferenceMatchError,
        ("C01_FACE", "素材槽"),
        lint.verify_image_slots,
        plan,
        reread,
        base,
        mixed_swap,
    )
    swapped_node = deepcopy(snapshot)
    images = swapped_node["node"]["data"]["params"]["imageList"]
    images[0]["url"] = images[2]["url"]
    rejects(
        "节点号相同但实际图片换源",
        lint.ReferenceMatchError,
        ("C01_FACE", "换源"),
        lint.verify_image_slots,
        plan,
        swapped_node,
        base,
        actual_text,
    )
    wrong_video = deepcopy(snapshot)
    wrong_video["node"]["data"]["params"]["videoList"][0]["url"] = read(base / "L01_送拍回读_v04.json")[
        "node"
    ]["data"]["params"]["videoList"][0]["url"]
    rejects(
        "实景参考仍配到前版白模视频",
        lint.ReferenceMatchError,
        ("实际白模视频已换源",),
        lint.verify_image_slots,
        plan,
        wrong_video,
        base,
        actual_text,
    )

    key = "L01_MARKET"
    ref = next(r for r in plan["references"] if r["id"] == key)
    entry = white["scene_registration"][key]
    plate, photo = base / entry["plate"], base / ref["path"]
    generation = lint.verify_creation(entry, base, key, plate, photo)
    record("当前市集原图的真实制图调用包含当版白模 F000", generation)
    origin_path = base / entry["creation_receipt"]
    origin = read(origin_path)
    header, rows = lint.reference_brief(plan, geometry, key)
    new_prompt = "\n".join([header, *rows.values()])
    new_count = lint.check_brief_text(key, rows, new_prompt)
    if new_count != 10 or "本拍" not in rows["E03"] or "可见上下沿" not in rows["E04"]:
        raise AssertionError("首帧制图稿没有覆盖应有的五名群演和五处地标")
    record("新制图稿在制图前按 F000 锁住五人与五处地标", new_count)
    rejects(
        "v05 的真实制图词只为两位前景演员给出精确定位",
        lint.ReferenceMatchError,
        ("实际制图词", "E03", "E04", "E05"),
        lint.check_brief_text,
        key,
        rows,
        origin["prompt"],
    )
    history = base / "L01_v04_布景偏差复核"
    historical = read(history / "首帧参考图溯源.json")
    old_plate = history / "历史制图实际输入_F000_v01.png"
    if digest(old_plate) != historical["creation_input"]["decoded_png_sha256"]:
        raise AssertionError("归档的旧白模首帧与制图历史回执不符")
    for item in [*origin["inputs"], origin["output"]]:
        item["path"] = str((origin_path.parent / item["path"]).resolve())
    with TemporaryDirectory() as tmp:
        receipt = Path(tmp) / "origin.json"
        checked = dict(entry, creation_receipt=str(receipt))
        stale = deepcopy(origin)
        stale["inputs"] = [{"path": str(old_plate), "sha256": digest(old_plate)}]
        receipt.write_text(json.dumps(stale, ensure_ascii=False), encoding="utf-8")
        rejects(
            "替入 v01 真实历史制图底片",
            lint.ReferenceMatchError,
            ("真实制图输入中没有",),
            lint.verify_creation,
            checked,
            base,
            key,
            plate,
            photo,
        )
        stale = deepcopy(origin)
        stale["prompt"] = historical["creation_input"]["original_image_generation_prompt"]
        stale["prompt_sha256"] = sha256(stale["prompt"].encode()).hexdigest()
        receipt.write_text(json.dumps(stale, ensure_ascii=False), encoding="utf-8")
        rejects(
            "替入 v04 沿用参考图的真实制图指令",
            lint.ReferenceMatchError,
            ("ROUGH GEOGRAPHY",),
            lint.verify_creation,
            checked,
            base,
            key,
            plate,
            photo,
        )

    rejects(
        "当前完整首帧五个人物配准",
        lint.ReferenceMatchError,
        ("E03", "E04", "E05"),
        lint.verify_photo,
        plan,
        base,
        geometry,
    )
    positives = deepcopy(plan)
    checked = positives["director_contract"]["white_model"]["scene_registration"][key]
    # Isolate the known aligned region for a positive control. The full-shot case above keeps all five actors.
    excluded = {"E03", "E04", "E05"}
    checked["landmarks"] = [a for a in checked["landmarks"] if a["id"] not in excluded]
    physical, visible, end, bounds = geometry
    local = physical, {k: v for k, v in visible.items() if k not in excluded}, end, bounds
    result = lint.verify_photo(positives, base, local)
    record("局部正对照，仅核验摊主、顾客及五处固定地标", result[key]["anchors"])
    missing_table = deepcopy(positives)
    layout = missing_table["director_contract"]["white_model"]["scene_registration"][key]
    layout["landmarks"] = [a for a in layout["landmarks"] if a["id"] != "A04"]
    rejects(
        "删除构图职责要求的摊桌落点",
        lint.ReferenceMatchError,
        ("同帧地标", "A04"),
        lint.verify_photo,
        missing_table,
        base,
        local,
    )
    aligned = next(a for a in checked["landmarks"] if a["id"] == "E02")
    aligned["photo_y_extent"][0] += 0.14
    rejects(
        "顾客中心对齐但可见身高失真",
        lint.ReferenceMatchError,
        ("E02", "可见身高"),
        lint.verify_photo,
        positives,
        base,
        local,
    )
    led = read(base / "L01_屋顶连续运镜导演稿_v07.json")
    draft = read(base / "L01_屋顶转场复核/画布v07草稿回读.json")
    sent = draft["node"]["data"]["params"]["prompt"]
    checked = lint.audit(led, base, draft, sent)
    if {key for key,row in checked.items() if row["status"]!="pass"} != {"PROMPT.ACTING_EVIDENCE"}:
        raise AssertionError(checked)
    if "(-26." in sent or "墙角沿街侧产生连续视差" in sent or "【人物运动轨迹】" in sent:
        raise AssertionError("白模主导稿重复指挥了机位或送出了本地世界状态")
    record("v07 保留正确白模运镜和编号，缺少扩写后的演员依据", checked, "blocked")
    edited = deepcopy(led)
    short = edited["director_contract"]["white_model"]["performance_windows"]
    short[2]["actors"]["C01"] = "在棚前眨眼。"
    rejects("提前要求露脸", lint.ObjectPromptError, ("C01", "同帧"), lint.verify_objects, edited, geometry)
    edited = deepcopy(led)
    arrival_window = edited["director_contract"]["white_model"]["performance_windows"][3]
    arrival_window["actors"]["C08"] = "F165 " + arrival_window["actors"]["C08"]
    rejects("同一窗口内提前四帧提示侍女表演", lint.ObjectPromptError, ("C08", "F165", "同帧"), lint.verify_objects, edited, geometry)
    arrival_window["actors"]["C08"] = led["director_contract"]["white_model"]["performance_windows"][3]["actors"]["C08"]
    arrival_window["arrivals"]["C08"]["frame"] = 170
    rejects("把已经露面的侍女再当成首次入画", lint.ObjectPromptError, ("C08", "F170", "边界"), lint.verify_objects, edited, geometry)
    edited = deepcopy(led)
    events = [cue for beat in edited["director_contract"]["white_model"]["beats"] for cue in beat["screen_events"]]
    girl = next(e for e in events if e["mesh"] == "C01.01" and e["event"] == "enter")
    girl["point"] = list(geometry[1]["C01.01"][216])
    rejects("把镜尾的画右投影写成少女入画位置", lint.ObjectPromptError, ("F164", "落点"), lint.verify_objects, edited, geometry)
    girl.update(frame=165, point=list(geometry[1]["C01.01"][165]))
    rejects("把第二个可见帧当首次入画", lint.ObjectPromptError, ("F165", "边界"), lint.verify_objects, edited, geometry)
    wrong = sent.replace("右前景最后一角屋瓦退出", "转到房子和双人", 1)
    rejects("草稿实发过渡词被换成另一个构图", lint.ObjectPromptError, ("当拍表演",),
            lint.check_prompt_objects, led["director_contract"]["white_model"], wrong)
    return {"shot": "L01", "status": "pass", "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = replay(args.project.resolve(strict=True))
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(report['cases'])} 个实际素材及针对性回归用例符合预期")
