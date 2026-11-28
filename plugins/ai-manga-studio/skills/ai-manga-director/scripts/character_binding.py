"""Require the approved cast's own image slots in LibTV generation drafts."""

from director_contract import IDENTITY_KINDS, project_context
from film_layout import read


class CharacterBindingError(ValueError):
    rule = "REF.CHARACTER_BINDING"

    def __init__(self, report):
        self.report = report
        super().__init__("人物定妆实绑未通过：" + "；".join(report["issues"]))


def reviewed_plan(plan, project, root):
    parent = project.get("formal_series_project")
    if parent and root:
        path = (root / parent).resolve()
        if path.name != "project.json" or path.parent not in root.parents:
            raise ValueError("镜头审阅记录须指向本制作项目的上级 project.json")
        project, root = read(path), path.parent
    shot = plan.get("shot_id")
    if not root or not shot:
        return {}, None
    approved_plans = {key: run.get("reviewed_director_plan") or run.get("plan")
                      for key, run in project.get("preproduction_runs", {}).items()
                      if run.get("shot", key.rpartition("_")[0]) == shot}
    approved = approved_plans.get(shot + "_" + str(plan.get("version", "")))
    if not approved:
        latest = max((key for key, path in approved_plans.items() if path), default=None)
        approved = approved_plans.get(latest)
    if not approved:
        return {}, None
    path = (root / approved).resolve(strict=True)
    if not path.is_relative_to(root):
        raise ValueError("审阅版导演稿应在本制作项目内")
    source = read(path)
    if source.get("shot_id") != shot:
        raise ValueError("审阅版导演稿的镜号与实发稿不同")
    return source, path


def cast_ids(plan):
    cast = set(plan.get("identity_map") or {})
    native = plan.get("native_first_frame")
    if isinstance(native, dict):
        cast.update(native.get("text_cast") or {})
    for beat in plan.get("segments", []):
        for side in ("entry_state", "exit_state"):
            cast.update((beat.get(side) or {}).get("characters") or {})
    for beat in (plan.get("director_contract", {}).get("white_model") or {}).get("performance_windows", []):
        cast.update(beat.get("actors") or {})
    return cast


def audit(plan, base, snapshot=None, *, layout=None, enforce=True):
    project, root = project_context(base)
    if plan.get("platform", plan.get("provider", project.get("platform"))) != "LibTV":
        return None
    reviewed, source = reviewed_plan(plan, project, root)
    cast = cast_ids(plan) | cast_ids(reviewed)
    if root and layout is None and isinstance(project.get("film_layout"), str):
        layout = read(root / project["film_layout"])
    if layout:
        row = next((row for row in layout.get("shots", []) if row.get("id") == plan.get("shot_id")), {})
        cast.update(row.get("proxy_cast") or {})
        cast.update(row.get("visible_background_ids") or ())
    if not cast:
        return None

    declared = plan.get("identity_map") or {}
    required = reviewed.get("identity_map") or {}
    approved = {r["id"]: r for r in reviewed.get("references", []) if r.get("role") == "identity"}
    refs = {r["id"]: r for r in plan.get("references", []) if r.get("role") == "identity"}
    live = (snapshot or {}).get("node", snapshot or {}).get("data", {}).get("params", {})
    slots = {entry.get("nodeId"): entry for entry in (live.get("imageList") or []) if isinstance(entry, dict)}
    proof, issues, owners = {}, [], {}
    for person in sorted(cast):
        ids = declared.get(person) or []
        if not ids:
            issues.append(f"{person} 缺少自己的定妆原件绑定")
            continue
        missing = set(required.get(person) or []) - set(ids)
        if missing:
            issues.append(f"{person} 缺审阅版定妆图 {'、'.join(sorted(missing))}")
        proof[person] = []
        for rid in ids:
            ref = refs.get(rid, {})
            node = ref.get("node")
            original = ref.get("provenance") or {}
            if ref.get("kind") != "image" or original.get("kind") not in IDENTITY_KINDS or not isinstance(node, str) or not node.strip():
                issues.append(f"{person}/{rid} 未关联自己的原始定妆图节点")
                continue
            prior = approved.get(rid)
            if prior and ((prior.get("node") and prior["node"] != node)
                          or prior.get("sha256") != ref.get("sha256")):
                issues.append(f"{person}/{rid} 的定妆原件与审阅版不符")
            owner = owners.setdefault(node, person)
            if owner != person:
                issues.append(f"{person} 和 {owner} 共用了人物图节点 {node}")
            if snapshot is not None and not slots.get(node, {}).get("url"):
                issues.append(f"{person}/{rid} 未进入生成节点的实际图片栏")
            proof[person].append({"id": rid, "node": node})
    receipt = {"rule": CharacterBindingError.rule, "status": "blocked" if issues else "passed",
               "shot": plan.get("shot_id"), "actors": proof, "required_cast": sorted(cast), "issues": issues,
               "source": str(source) if source else None, "actual_slots_checked": snapshot is not None}
    if issues and enforce:
        raise CharacterBindingError(receipt)
    return receipt
