"""Compile a Blender object inventory into role and shot-specific direction."""

import argparse
import codecs
import json
import os
import sys
import tempfile
from pathlib import Path


def _mapping(value, path):
    if not isinstance(value, dict):
        raise ValueError(f"{path} 必须是 JSON 对象")
    return value


def _array(value, path, *, allow_empty=False):
    if not isinstance(value, list) or (not value and not allow_empty):
        raise ValueError(f"{path} 必须是{'可为空的' if allow_empty else '非空'}数组")
    return value


def _text(value, path):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{path} 必须是非空文本")
    return value


def _names(values, path):
    result = set()
    for i, value in enumerate(_array(values, path)):
        name = _text(value, f"{path}[{i}]")
        if name in result:
            raise ValueError(f"{path} 对象名重复：{name!r}")
        result.add(name)
    return result


def _same_keys(expected, actual, path):
    missing = sorted(expected - actual)
    extra = sorted(actual - expected)
    if missing or extra:
        raise ValueError(f"{path} 不匹配：缺少 {missing!r}，多出 {extra!r}")


def _check_snapshot(contract, inventory, snapshot):
    _mapping(snapshot, "独立导出清单")
    objects = _array(snapshot.get("objects"), "独立导出清单.objects")
    names = [_mapping(obj, f"objects[{i}]").get("name") for i, obj in enumerate(objects)]
    _same_keys(_names(names, "独立导出清单.objects[].name"), inventory, "合同 inventory 对照独立导出")
    if "source_sha256" in contract:
        expected = _text(contract["source_sha256"], "source_sha256")
        actual = _text(snapshot.get("source_sha256"), "独立导出清单.source_sha256")
        if expected.lower() != actual.lower():
            raise ValueError("source_sha256 与独立导出清单中的 Blender 工程不一致")
    visible = set()
    for obj in objects:
        name = obj["name"]
        if "visible_samples" not in obj:
            continue
        samples = _array(obj["visible_samples"], f"{name}.visible_samples", allow_empty=True)
        for sample in samples:
            if not isinstance(sample, list) or len(sample) < 2:
                raise ValueError(f"{name}.visible_samples 需要 [帧, 像素数, ...] 记录")
            pixels = sample[1]
            if type(pixels) is not int or pixels < 0:
                raise ValueError(f"{name}.visible_samples 的像素数必须为非负整数")
            if pixels:
                visible.add(name)
    return visible


def _sentence(value):
    value = value.strip()
    return value if value[-1] in "。！？.!?" else value + "。"


def uses_on_camera(plan):
    model = (plan.get("director_contract") or {}).get("white_model")
    return isinstance(model, dict) and isinstance(model.get("on_camera"), dict)


def compile_white_model_contract(data, inventory_snapshot=None, *, board_prefixes=None):
    """Validate all registrations; return global_text and beat_text keyed by beat."""
    _mapping(data, "白模合同")
    inventory = _names(data.get("inventory"), "inventory")
    visible = _check_snapshot(data, inventory, inventory_snapshot) if inventory_snapshot is not None else set()
    on_camera = data.get("on_camera")
    if on_camera is not None:
        _mapping(on_camera, "on_camera")
        if not on_camera:
            raise ValueError("on_camera 需要至少一个本镜编号及其送拍说明")

    from proxy_prompt import object_lines, reference_lines, performance_line, screen_event_line
    scope_by_id = {}
    owner_by_object = {}
    directions = []
    for i, entry in enumerate(_array(data.get("entries"), "entries")):
        path = f"entries[{i}]"
        _mapping(entry, path)
        role_id = _text(entry.get("id"), f"{path}.id")
        if any(char.isspace() for char in role_id) or role_id in scope_by_id:
            raise ValueError(f"{path}.id 重复或含空白：{role_id!r}")
        scope = entry.get("scope", "shot")
        if scope not in ("shot", "offshot"):
            raise ValueError(f"{path}.scope 必须为 shot 或 offshot")
        scope_by_id[role_id] = scope
        represents = _text(entry.get("represents"), f"{role_id}.represents")
        controls = _text(entry.get("controls"), f"{role_id}.controls")
        model_fills = _text(entry.get("model_fills"), f"{role_id}.model_fills")
        names = _names(entry.get("objects"), f"{role_id}.objects")
        for name in names:
            if name in owner_by_object:
                raise ValueError(f"Blender 对象 {name!r} 同时映射给 {owner_by_object[name]} 和 {role_id}")
            owner_by_object[name] = role_id
        if scope == "offshot":
            _text(entry.get("reason"), f"{role_id}.reason（本镜排除原因）")
            overrides = _mapping(entry.get("offshot_overrides", {}), f"{role_id}.offshot_overrides")
            for name, review in overrides.items():
                if name not in names:
                    raise ValueError(f"{role_id}.offshot_overrides 的对象未分配给本 ID：{name}")
                _text(review, f"{role_id}/{name} 的原件复核说明")
            conflicts = (names & visible) - overrides.keys()
            if conflicts:
                raise ValueError(f"{role_id} 把独立取样中有可见像素的物体排除在本镜外：{sorted(conflicts)!r}。"
                                 "请修正映射，或在 offshot_overrides 逐对象登记原件复核依据")
        else:
            prefix = board_prefixes.get(role_id, role_id) if board_prefixes else role_id
            if on_camera is None:
                directions.append(f"{prefix}　{_sentence(represents)}预演约束：{_sentence(controls)}"
                                  f"模型补充：{_sentence(model_fills)}")
            elif role_id in on_camera:
                direction = _text(on_camera[role_id], f"on_camera.{role_id}")
                directions.append(f"{prefix}　{_sentence(direction)}")
    _same_keys(inventory, set(owner_by_object), "逐项映射对照 inventory")
    if on_camera is not None:
        for role_id in on_camera:
            if scope_by_id.get(role_id) != "shot":
                raise ValueError(f"on_camera 的 {role_id} 未登记为本镜对象")
        for role_id in board_prefixes or {}:
            if role_id in scope_by_id and role_id not in on_camera:
                raise ValueError(f"图上编号 {role_id} 缺少送拍说明")
    if not directions:
        raise ValueError("本镜全部条目均为 offshot，无法生成白模导演词")

    beat_text = {}
    for i, beat in enumerate(_array(data.get("beats", []), "beats", allow_empty=True)):
        path = f"beats[{i}]"
        _mapping(beat, path)
        key = _text(beat.get("key"), f"{path}.key")
        if key in beat_text:
            raise ValueError(f"重复节拍 key：{key!r}")
        actions = {}
        for j, item in enumerate(_array(beat.get("items"), f"{path}.items")):
            item_path = f"{path}.items[{j}]"
            _mapping(item, item_path)
            role_id = _text(item.get("id"), f"{item_path}.id")
            if role_id not in scope_by_id:
                raise ValueError(f"{key} 引用了未登记的 ID：{role_id}")
            if scope_by_id[role_id] == "offshot":
                raise ValueError(f"{key} 引用了本镜排除的 ID：{role_id}")
            if on_camera is not None and role_id not in on_camera:
                raise ValueError(f"{key} 的 {role_id} 缺少 on_camera 编号说明")
            if role_id in actions:
                raise ValueError(f"{key} 重复引用 ID：{role_id}")
            actions[role_id] = _sentence(_text(item.get("action"), f"{item_path}.action")) + performance_line(item)
        beat_text[key] = "本拍白模约束　" + " ".join(
            f"{role_id}：{action}" for role_id, action in actions.items()
        )
        if beat.get("screen_events"):
            beat_text[key] += " " + " ".join(screen_event_line(event) for event in beat["screen_events"])
    heading = ["白模编号与职责"]
    if "global_note" in data:
        heading.append(_text(data["global_note"], "global_note").strip())
    heading.extend(reference_lines(data))
    if data.get("screen_bindings"):
        # Keep any separately supplied numbered board definitions in the actual director text.
        heading.extend((board_prefixes or {}).values())
        directions = object_lines(data)
    return {"global_text": "\n".join(heading + directions), "beat_text": beat_text}


def apply_prompt_annotations(base_text, compiled, global_anchor, beat_anchors):
    """Insert after unique original line prefixes, preserving other text and line endings."""
    _mapping(beat_anchors, "beat_anchors")
    _same_keys(set(compiled["beat_text"]), set(beat_anchors), "分拍锚点")
    lines = base_text.splitlines(keepends=True)
    if any(line.strip() == "白模编号与职责" for line in lines):
        raise ValueError("原稿已有白模编号与职责段，请使用未注入的原稿编译")
    anchors = [("全局", global_anchor, compiled["global_text"])]
    anchors.extend((key, beat_anchors[key], annotation) for key, annotation in compiled["beat_text"].items())
    insertions = {}
    for key, anchor, annotation in anchors:
        prefix = _text(anchor, f"{key} 锚点").strip()
        matches = [i for i, line in enumerate(lines) if line.lstrip(" \t").startswith(prefix)]
        if len(matches) != 1:
            raise ValueError(f"{key} 锚点 {prefix!r} 必须唯一命中一个原文行首，实际 {len(matches)} 行")
        line_number = matches[0]
        if line_number in insertions:
            raise ValueError(f"多个锚点指向了同一行 {line_number + 1}：{prefix!r}")
        insertions[line_number] = annotation

    newline = next((line[len(line.rstrip("\r\n")):] for line in lines if line.endswith(("\r", "\n"))), "\n")
    output = []
    for i, line in enumerate(lines):
        output.append(line)
        if i in insertions:
            ending = line[len(line.rstrip("\r\n")):]
            annotation = insertions[i].replace("\n", ending or newline)
            output.append(annotation + ending if ending else newline + annotation)
    return "".join(output)


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _write_output(path, payload):
    """Replace only the destination after the entire result has been written."""
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    temp = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contract", type=Path)
    parser.add_argument("--inventory", type=Path, help="独立 Blender 导出 JSON，含 objects[].name")
    parser.add_argument("--base", type=Path, help="原始三层 UTF-8 导演词")
    parser.add_argument("--anchors", type=Path, help="含 global_anchor 与 beat_anchors 的 JSON；默认使用合同的 anchors")
    parser.add_argument("--out", type=Path, help="输出路径，默认向标准输出写入")
    args = parser.parse_args(argv)
    if args.anchors and not args.base:
        parser.error("--anchors 需要 --base 原稿")
    inputs = [path.resolve() for path in (args.contract, args.inventory, args.base, args.anchors) if path]
    if args.out and args.out.resolve() in inputs:
        parser.error("--out 必须与输入文件使用不同路径")
    try:
        contract = _read_json(args.contract)
        compiled = compile_white_model_contract(contract, _read_json(args.inventory) if args.inventory else None)
        bom = b""
        if args.base:
            raw = args.base.read_bytes()
            bom = codecs.BOM_UTF8 if raw.startswith(codecs.BOM_UTF8) else b""
            anchors = _mapping(_read_json(args.anchors) if args.anchors else contract.get("anchors"),
                               "--anchors 文件或合同的 anchors")
            result = apply_prompt_annotations(raw.decode("utf-8-sig"), compiled,
                                              anchors.get("global_anchor"), anchors.get("beat_anchors"))
        else:
            result = json.dumps(compiled, ensure_ascii=False, indent=2) + "\n"
        payload = bom + result.encode("utf-8")
        if args.out:
            _write_output(args.out, payload)
        else:
            sys.stdout.buffer.write(payload)
    except (ValueError, OSError) as error:
        parser.exit(1, f"白模合同失败：{error}\n")


if __name__ == "__main__":
    main()
