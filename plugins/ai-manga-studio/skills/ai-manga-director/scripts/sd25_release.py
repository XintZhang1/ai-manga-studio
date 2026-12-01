"""Verify an actual LibTV draft and bind a Feishu preview to the same run."""
import re
from urllib.parse import urlsplit

from sd25_compiler import BLOCKOUT, checked_record, digest, read, record, require, sha


BOUND = re.compile(r"\{\{(Image|Video|Audio|Mixed) (\d+)\}\}")


def canvas_reference_orders(params):
    """Use bound media for slot membership. Cached order lists can outlive a detached edge."""
    kinds = {"i": "image", "v": "video", "a": "audio", "t": "text"}
    orders = {}
    for kind in kinds.values():
        stored = params.get(kind + "ListOrder") or []
        rows = params.get(kind + "List")
        if rows is None:
            orders[kind] = stored
            continue
        bound = [item["nodeId"] for item in rows if isinstance(item, dict) and item.get("nodeId")]
        orders[kind] = list(dict.fromkeys([node for node in stored if node in bound] + bound))
    bound_nodes = {node for order in orders.values() for node in order}
    mixed = params.get("mixedListOrder") or [
        item["nodeId"] for item in (params.get("mixedList") or [])
        if isinstance(item, dict) and item.get("nodeId")
    ]
    orders["mixed"] = [node for node in mixed
                       if node in bound_nodes or params.get(kinds.get(node.split("-")[0], "") + "List") is None]
    return orders


def selection_file(root, node):
    return root / "handoffs" / "selected-takes" / (sha(node.encode()) + ".json")


def selected_resources(base, request):
    if base is None or request["intent"] not in ("extend","edit"):
        return {}
    from director_contract import project_context
    project, root = project_context(base)
    if not root or project.get("libtv_project_id") != request["projectId"]:
        return {}
    result = {}
    for node in request.get("referenceVideoNodes", []):
        path = selection_file(root, node)
        if path.is_file():
            take = record(read(path), "selected_take")
            require(take["projectId"] == request["projectId"] and take["node"] == node, "选用原片索引不匹配")
            result[node] = {"resourceId":take["resource_id"]}
            if take.get("original"):
                result[node]["original"] = take["original"]
    return result


def verify(final, snapshot, base=None):
    record(final,"official")
    req=final["request"]
    require(snapshot.get("projectId")==req["projectId"],"画布项目不同")
    n=snapshot["node"]
    d=n["data"]
    p=d["params"]
    require(n["id"]==snapshot.get("nodeId") and d.get("name")==req["name"] and p["model"]==req["model"],
            "回读镜号、节点名或模型不匹配")
    expected_settings=req["params"]
    actual_settings={**p.get("settings",{}),"count":p.get("count")}
    for key,val in expected_settings.items():
        require(actual_settings.get(key)==val,f"节点参数 {key} 与终稿不一致 ({actual_settings.get(key)!r})")
    mode=p.get("modeType")
    modes={"extend":{"extend","extendVideo","videoExtend","extend2video","video_extend","videoExtend2video"},
           "edit":{"edit","videoEdit","editVideo","edit2video","video_edit"},
           "reference":{"mixed2video"},"generate":{"frames2video" if "startFrameNode" in req else "text2video"},
           "interpolate":{"frames2video"}}
    require(mode in modes[req["intent"]],f"节点实际模式 {mode!r} 与 {req['intent']} 不符")
    orders=canvas_reference_orders(p)
    frame_ids=[req[k] for k in ("startFrameNode","endFrameNode") if k in req]
    for media in ("image","video","audio"):
        expected=req.get(f"reference{media.title()}Nodes",[]) or (frame_ids if media=="image" else [])
        actual=orders.get(media,[])
        if not actual and frame_ids and media=="image":
            actual=[p[k]["nodeId"] for k in ("startFrame","endFrame") if isinstance(p.get(k),dict) and p[k].get("nodeId")]
            orders[media]=actual
        require(len(expected)==len(actual) and set(expected)==set(actual),f"实际 {media} 素材与终稿不一致")
        if frame_ids and media=="image": require(expected==actual,"首尾帧角色已交换")
    def original(match):
        rows=orders[match[1].lower()]
        pos=int(match[2])-1
        require(0<=pos<len(rows),"节点的素材标签无法映射回实际输入")
        return "{{Node "+rows[pos]+"}}"
    raw=p["prompt"]
    canonical=BOUND.sub(original,raw)
    # Some editor versions insert ASCII spaces at a media-chip boundary.
    # Only those spaces are transport formatting; compare all remaining characters.
    def compare_text(text):
        return re.sub(r"[ \t]*(\{\{Node [iva]-[\w-]+\}\})[ \t]*",r"\1",text)
    require(compare_text(canonical)==compare_text(req["prompt"]),"画布上存在逐字差异，请重新回读本镜")
    assets={}
    for media in ("image","video","audio"):
        rows=p.get(media+"List") or []
        if media=="image" and frame_ids and not rows:
            rows=[p[k] for k in ("startFrame","endFrame") if isinstance(p.get(k),dict)]
        for item in rows:
            if isinstance(item,dict) and item.get("nodeId"):
                uri=urlsplit(item.get("url") or "")
                identity={k:item[k] for k in ("resourceId","assetId") if item.get(k)}
                if uri.hostname and uri.path:
                    identity["original"]=uri.hostname+uri.path
                require(identity,"素材槽里没有可识别的真实原件")
                assets[item["nodeId"]] = identity
    require(set(assets)==set(final["roles"]),"真实素材栏与终稿不符，排序缓存不能作为绑定依据")
    for bindings in (final.get("selected_resources", {}), selected_resources(base, req)):
        for node, chosen in bindings.items():
            actual = assets.get(node, {})
            resource = chosen["resourceId"]
            matches = actual.get("resourceId") == resource if actual.get("resourceId") else (
                chosen.get("original") and chosen["original"] == actual.get("original"))
            require(matches,
                    f"节点 {node} 的输入未绑定导演选用的原片 Resource，请回读原件")
    identity={"project":req["projectId"],"node":n["id"],"model":p["model"],"mode":mode,
              "prompt_sha256":final["prompt_sha256"],"settings":expected_settings,"assets":assets}
    return checked_record("readback",shot_id=final["shot_id"],node=n["id"],projectId=req["projectId"],
                          title=d["name"],final_sha256=final["record_sha256"],prompt=req["prompt"],
                          raw_prompt_sha256=sha(raw.encode()),fingerprint=digest(identity),settings=expected_settings,
                          roles=final["roles"],intent=req["intent"])


def preview_text(audit):
    record(audit,"readback")
    s=audit["settings"]
    duration=s.get("duration","跟随源片")
    names="\n".join(f"{node}　{purpose}" for node,purpose in audit["roles"].items())
    link=f"https://www.liblib.tv/canvas?projectId={audit['projectId']}&focusNodeId={audit['node']}"
    return (f"{audit['title']}｜送审，待你确认\n{duration} 秒 · {s['resolution']} · {audit['intent']}\n"
            f"{link}\n\n{audit['prompt']}"+(f"\n\n素材对照\n{names}" if names else "")+
            "\n\n如同意生成，请直接回复这条预演“通过，可以生成”。有改动请直接回复修改意见。")


def explicitly_approved(text):
    # Accept an unqualified decision. Notes, questions, silence and delivery events
    # never grant release and are left for the director to interpret.
    clean=re.sub(r"[\s，,。.!！、]+","",str(text))
    passed=r"(?:这条|这版|本版)提示词(?:已)?(?:审核)?通过"
    if re.fullmatch(passed,clean):
        return True
    clean=re.sub(r"^(?:我确认(?:这条|这版|本版)(?:提示词|预演)|"+passed+")","",clean)
    clean=clean.removeprefix("请")
    return clean in {"通过","同意","批准","确认生成","可以生成","同意生成","批准生成","通过可以生成",
                     "审核通过","可以拍","开拍","确认开拍","这版通过","这版可以生成","按这版生成","可以提交生成"}


def prompt_decision(audit,receipt,*,channel,message_id,user_id,reply_to,text):
    record(audit,"readback")
    record(receipt,"feishu")
    require(receipt["fingerprint"]==audit["fingerprint"] and reply_to==receipt["message_id"],
            "批准意见必须对应这个版本的提示词预演")
    require(channel in ("feishu","codex") and user_id and message_id and explicitly_approved(text),
            "等待导演明确确认本版提示词")
    require(message_id!=receipt["message_id"],"飞书发送回执不是导演的回复")
    return checked_record("director_approval",channel=channel,reviewer=user_id,message_id=message_id,
                          preview_message_id=reply_to,reply=text,fingerprint=audit["fingerprint"])


def run_request(final, snapshot, receipt, approval, base=None):
    audit=verify(final,snapshot,base)
    require(not BLOCKOUT.search(audit["prompt"]) and not any(BLOCKOUT.search(detail) for detail in audit["roles"].values()),
            "3.0 送拍仅使用无白模素材和表演指令")
    record(receipt,"feishu")
    require(receipt.get("fingerprint")==audit["fingerprint"] and
            receipt.get("text_sha256")==sha(preview_text(audit).encode()) and
            re.fullmatch("om_[A-Za-z0-9]+",receipt.get("message_id","")),"缺少这版节点的飞书实发回执")
    record(approval,"director_approval")
    require(approval.get("fingerprint")==audit["fingerprint"] and
            approval.get("preview_message_id")==receipt["message_id"] and
            approval.get("message_id")!=receipt["message_id"] and approval.get("reviewer")
            and explicitly_approved(approval.get("reply")),"这版提示词缺少导演明确批准")
    args={"projectId":audit["projectId"],"node":audit["node"],"run":True,
          "idempotencyKey":"sd25-run-"+audit["fingerprint"][:40]}
    revision=(snapshot.get("revision") or {}).get("token")
    if revision: args["expectedRevision"]=revision
    return args
