"""Match LibTV's Seedance approvals to the exact originals being sent."""

from pathlib import Path

from director_contract import project_context
from film_motion import media_key
from proxy_space import read


MEDIA_KINDS = ("image", "video", "audio")
PASS = {"approved", "exempt"}


class ComplianceBlocked(ValueError):
    rule = "REF.SEEDANCE_COMPLIANCE"

    def __init__(self, report):
        self.compliance = report
        names = "、".join(row["id"] for row in report["media"] if row["status"] not in PASS)
        super().__init__("须先完成 Seedance 素材合规校验：" + names)


def applies(model):
    return str(model).casefold().startswith(("star-video", "seedance"))


def native_result(data, original):
    if data.get("type") == "video" and data.get("assetVideoCertifiedInPlace") is True:
        checked = data.get("assetVideoComplianceCheckedAtMs")
        asset = data.get("assetVideoAssetId")
        if type(checked) in (int, float) and checked > 0 and isinstance(asset, str) and asset.strip():
            return {"status": "approved", "source": "libtv_read_node", "checked_at_ms": checked, "asset_id": asset}
    proof = data.get("portraitComplianceSource") or {}
    checked = proof.get("checkedAtMs")
    if (media_key(proof.get("url")) != original or type(checked) not in (int, float)
            or not checked > 0 or data.get("portraitComplianceCheckedAtMs") != checked):
        return None
    if proof.get("exempt") is True and data.get("portraitCompliantExempt") is True:
        return {"status": "exempt", "source": "libtv_read_node", "checked_at_ms": checked}
    asset = proof.get("assetId")
    if isinstance(asset, str) and asset.strip() and data.get("portraitAssetId") == asset:
        return {"status": "approved", "source": "libtv_read_node", "checked_at_ms": checked, "asset_id": asset}
    return None


def observed_result(observation, kind, original, at):
    checked = observation.get("checked_at_ms")
    state = observation.get("status")
    artifact = observation.get("evidence")
    message = observation.get("platform_text")
    if (observation.get("source") != "libtv_seedance_native_ui" or observation.get("kind") != kind
            or state not in PASS | {"rejected", "pending"} or media_key(observation.get("url")) != original
            or type(checked) not in (int, float) or not checked > 0
            or not isinstance(message, str) or not message.strip()
            or not isinstance(artifact, str) or not artifact or not (at / artifact).is_file()):
        return None
    return {"status": state, "source": observation["source"], "checked_at_ms": checked,
            "platform_text": message, "evidence": str((at / artifact).resolve())}


def review(plan, base, snapshot=None):
    if not applies(plan.get("model")):
        return None
    base = Path(base or ".")
    live = (snapshot or {}).get("node", snapshot or {}).get("data", {}).get("params", {})
    slots = {
        (kind, row.get("nodeId")): row.get("url")
        for kind in MEDIA_KINDS for row in (live.get(kind + "List") or [])
    }
    references = [(ref["kind"], ref.get("node"), ref["id"])
                  for ref in plan.get("references", []) if ref.get("kind") in MEDIA_KINDS]
    declared = {(kind, node) for kind, node, _ in references}
    references.extend((kind, node, node or kind) for kind, node in slots if (kind, node) not in declared)
    if not references:
        return None

    context, project_root = project_context(base)
    live_project = (snapshot or {}).get("projectId")
    project = context.get("libtv_project_id") or live_project
    receipt = plan.get("seedance_compliance")
    evidence_base = base if receipt else project_root
    receipt = receipt or context.get("seedance_compliance")
    receipt_path = evidence_base / receipt if receipt else None
    evidence = read(receipt_path) if receipt_path and receipt_path.is_file() else {}
    rows = []
    for kind, node, ref in references:
        record = {"id": ref, "kind": kind, "node": node, "status": "unverified"}
        raw = (evidence.get("sources") or {}).get(node, {})
        asset = raw.get("node") or {}
        data = asset.get("data") or {}
        urls = data.get("url") or []
        original = media_key(urls[0]) if isinstance(urls, list) and len(urls) == 1 else None
        if (not node or not project or evidence.get("projectId") != project or raw.get("projectId") != project
                or live_project not in (None, project) or raw.get("nodeId") != node
                or asset.get("id") != node or data.get("type") != kind or not original):
            record["reason"] = "缺少当前画布上该素材的唯一原件回读"
        elif snapshot is not None and media_key(slots.get((kind, node))) != original:
            record["reason"] = "画布参考栏原件与校验记录不一致"
        else:
            note = (evidence.get("observations") or {}).get(node, {})
            observed = observed_result(note, kind, original, receipt_path.parent)
            native = native_result(data, original)
            result = max((row for row in (observed, native) if row),
                         key=lambda row: row["checked_at_ms"], default=None)
            record["url"] = urls[0]
            if result:
                record.update(result)
            else:
                record["reason"] = "当前原件缺少 Seedance 平台通过或免检记录"
        rows.append(record)
    return {"status": "passed" if all(row["status"] in PASS for row in rows) else "blocked",
            "projectId": project, "shot": plan.get("shot_id"), "model": plan["model"], "media": rows}


def require(plan, base, snapshot=None):
    result = review(plan, base, snapshot)
    if result and result["status"] != "passed":
        raise ComplianceBlocked(result)
    return result


def command(args):
    from shot_preflight import save_receipt

    path = Path(args.plan).resolve()
    output = Path(args.out).resolve()
    snapshot = Path(args.node_readback).resolve() if args.node_readback else None
    if output in (path, snapshot):
        raise ValueError("请将素材合规结果写入独立回执。")
    result = review(read(path), path.parent, read(snapshot) if snapshot else None)
    save_receipt(output, result or {"status": "not_applicable"})
    if result and result["status"] == "blocked":
        raise ComplianceBlocked(result)
    print("Seedance 素材合规校验：" + (result["status"] if result else "不适用"))
