"""Read-only probe executed inside the Unreal Editor by lint-ue-shot."""
import hashlib
import json
import os
import traceback
from pathlib import Path
import unreal as u


def xyz(v):return [float(v.x),float(v.y),float(v.z)]


def sample(request,session=None):
    project=Path(u.Paths.convert_relative_path_to_full(u.Paths.get_project_file_path())).resolve()
    if project!=Path(request["project"]).resolve():raise ValueError("Wrong project")
    levels=u.get_editor_subsystem(u.LevelEditorSubsystem)
    if session is None or session.get("map")!=request["map"]:
        if not levels.load_level(request["map"]):raise ValueError("Map did not load")
        if session is not None:session.update(map=request["map"],sequence=None)
    world=u.get_editor_subsystem(u.UnrealEditorSubsystem).get_editor_world()
    sequence=u.EditorAssetLibrary.load_asset(request["sequence"]);player=u.LevelSequenceEditorBlueprintLibrary
    if not isinstance(sequence,u.LevelSequence):raise ValueError("Sequence not found")
    if session is None or session.get("sequence")!=request["sequence"]:
        if not player.open_level_sequence(sequence):raise ValueError("Sequencer did not open")
        if session is not None:session["sequence"]=request["sequence"]
    rate=sequence.get_display_rate();lo=request["start"];hi=request["end"]
    if lo<sequence.get_playback_start() or hi>sequence.get_playback_end() or hi<=lo:raise ValueError("Sampling beyond the native playback range")
    actors=u.get_editor_subsystem(u.EditorActorSubsystem).get_all_level_actors()
    by_name={}
    for actor in actors:by_name.setdefault(actor.get_actor_label(),[]).append(actor)
    def actor_for(label):
        matches=by_name.get(label,[])
        if len(matches)!=1:raise ValueError("Actor binding is missing or ambiguous: "+str(label))
        return matches[0]
    deps={project,*(p.resolve() for p in (project.parent/"Config").glob("Default*.ini"))}
    for pkg,extension in ((request["map"],".umap"),(request["sequence"],".uasset")):
        deps.add((project.parent/"Content"/(pkg.split(".",1)[0][6:]+extension)).resolve())
    def asset_file(asset):
        if not asset:return
        name=asset.get_path_name().split(".",1)[0]
        if name.startswith("/Game/"):deps.add((project.parent/"Content"/(name[6:]+".uasset")).resolve())
    # Force freshness for directly referenced clips and imported material/mesh dependencies.
    registry=u.AssetRegistryHelpers.get_asset_registry()
    queue=[request["map"].split(".",1)[0],request["sequence"].split(".",1)[0]];seen=set()
    opts=u.AssetRegistryDependencyOptions(include_hard_package_references=True,include_soft_package_references=True)
    while queue:
        package=queue.pop()
        if package in seen:continue
        seen.add(package)
        for child in registry.get_dependencies(package,opts) or []:
            n=str(child)
            if n.startswith("/Game/") and n not in seen:
                path=project.parent/"Content"/(n[6:]+".uasset")
                if path.is_file():deps.add(path.resolve());queue.append(n)
    cuts=[sec for track in sequence.find_tracks_by_type(u.MovieSceneCameraCutTrack) for sec in track.get_sections()]
    jobs=[];samples={};meshes={};ignored=[]
    player.set_current_time(lo);player.force_update()
    bound=set()
    for b in sequence.get_bindings():
        for obj in player.get_bound_objects(sequence.get_binding_id(b)):
            if obj:bound.add(obj.get_path_name())
    for c in request["checks"]:
        kind=c["kind"];actor=None;comp=None;support=None;bone=c.get("bone")
        if kind!="surface":
            actor=actor_for(c["actor"]);comps=actor.get_components_by_class(u.SkeletalMeshComponent)
            matches=[p for p in comps if p.get_name()==c["component"]]
            if len(matches)!=1:raise ValueError("Skeletal component missing: "+c["component"])
            comp=matches[0]
            if actor.get_path_name() not in bound and comp.get_path_name() not in bound:raise ValueError("Actor or skeleton not bound in Sequencer: "+c["actor"])
            bones=([c["from_bone"],c["to_bone"]] if kind=="clear_segment" else [bone,c["left_bone"],c["right_bone"]] if kind=="support_span" else [bone])
            for b in bones:
                if comp.get_bone_index(b)<0:raise ValueError("Missing native bone "+str(b))
            if actor not in ignored:ignored.append(actor)
            mesh=comp.get_editor_property("skeletal_mesh_asset");asset_file(mesh);asset_file(mesh.skeleton)
            meshes[c["actor"]]=mesh.get_path_name()
        if kind in ("plant","surface","clear_segment"):
            support=actor_for(c["surface"])
            responses=[(p.get_collision_enabled(),p.get_collision_response_to_channel(u.CollisionChannel.ECC_VISIBILITY))
                       for p in support.get_components_by_class(u.PrimitiveComponent)]
            if not any(mode in (u.CollisionEnabled.QUERY_ONLY,u.CollisionEnabled.QUERY_AND_PHYSICS)
                       and str(response.name).upper() in ("ECR_BLOCK","BLOCK") for mode,response in responses):
                raise ValueError("Support does not block visibility queries: "+c["surface"]+" "+str(responses))
        if kind=="contact_pair":
            partner=actor_for(c["partner_actor"])
            matches=[v for v in partner.get_components_by_class(u.SkeletalMeshComponent) if v.get_name()==c["partner_component"]]
            if len(matches)!=1 or matches[0].get_bone_index(c["partner_bone"])<0:raise ValueError("Missing partner contact socket")
            support=matches[0]
            if partner.get_path_name() not in bound and support.get_path_name() not in bound:raise ValueError("Partner not bound in Sequencer")
            mesh=support.get_editor_property("skeletal_mesh_asset");asset_file(mesh);asset_file(mesh.skeleton)
            meshes[c["partner_actor"]]=mesh.get_path_name()
        jobs.append((c,comp,support));samples[c["id"]]=[]
    camframes=[];cameras=[]
    def point(comp,b,offset):
        pose=comp.get_socket_transform(b,u.RelativeTransformSpace.RTS_WORLD)
        return u.MathLibrary.transform_location(pose,u.Vector(*offset))
    for f in range(lo,hi):
        player.set_current_time(f);player.force_update()
        if player.get_current_time()!=f:raise ValueError("Frame seek failed")
        matching=[c for c in cuts if c.get_start_frame()<=f<c.get_end_frame()]
        if len(matching)==1:
            views=player.get_bound_objects(matching[0].get_camera_binding_id())
            if any(isinstance(v,(u.CineCameraActor,u.CameraActor,u.CameraComponent)) for v in views):
                camframes.append(f)
                view=views[0].get_path_name()
                if not cameras or cameras[-1]["path"]!=view:cameras.append({"frame":f,"path":view})
        for c,comp,support in jobs:
            a,b=c.get("range",[lo,hi])
            if not a<=f<b:continue
            typ=c["kind"];item={"frame":f};samples[c["id"]].append(item)
            if typ=="clear_segment":
                start=point(comp,c["from_bone"],c.get("from_offset_cm",[0,0,0]));end=point(comp,c["to_bone"],c.get("to_offset_cm",[0,0,0]))
                hit=u.SystemLibrary.sphere_trace_single(world,start,end,c["radius_cm"],u.TraceTypeQuery.TRACE_TYPE_QUERY1,True,[a for a in actors if a!=support],u.DrawDebugTrace.NONE,True)
                item.update({"from":xyz(start),"to":xyz(end)})
            else:
                p=u.Vector(*c["world_cm"]) if typ=="surface" else point(comp,c["bone"],c.get("offset_cm",[0,0,0]))
                item["point"]=xyz(p)
                if typ in ("motion","ballistic"):continue
                if typ=="contact_pair":
                    item["partner_point"]=xyz(point(support,c["partner_bone"],c.get("partner_offset_cm",[0,0,0])))
                    continue
                if typ=="support_span":
                    item["left"]=xyz(point(comp,c["left_bone"],c.get("left_offset_cm",[0,0,0])))
                    item["right"]=xyz(point(comp,c["right_bone"],c.get("right_offset_cm",[0,0,0])))
                    continue
                start=p+u.Vector(0,0,c.get("ray_up_cm",8));end=p-u.Vector(0,0,c.get("ray_down_cm",20))
                hit=u.SystemLibrary.line_trace_single(world,start,end,u.TraceTypeQuery.TRACE_TYPE_QUERY1,True,ignored,u.DrawDebugTrace.NONE,True)
                item["support_local_point"]=xyz(u.MathLibrary.inverse_transform_location(support.get_actor_transform(),p))
            values=hit.to_tuple() if hit else None
            item["blocking"]=bool(values and values[0])
            item["hit_actor"]=values[9].get_actor_label() if item["blocking"] and values[9] else None
            if item["blocking"]:item.update(impact=xyz(values[5]),normal=xyz(values[7]))
    def hashfile(p):
        stat=p.stat();key=(str(p),stat.st_size,stat.st_mtime_ns)
        hashes=session.setdefault("hashes",{}) if session is not None else {}
        if key in hashes:return hashes[key]
        h=hashlib.sha256()
        with p.open("rb") as stream:
            for chunk in iter(lambda:stream.read(1024*1024),b""):h.update(chunk)
        hashes[key]=h.hexdigest();return hashes[key]
    settings=u.get_default_object(u.PhysicsSettings)
    physics={key:settings.get_editor_property(key) for key in ("default_gravity_z","substepping","max_substep_delta_time","max_substeps")}
    world_settings=u.GameplayStatics.get_actor_of_class(world,u.WorldSettings)
    if world_settings and hasattr(world_settings,"get_gravity_z"):
        physics["world_gravity_z"]=world_settings.get_gravity_z()
    elif world_settings:
        physics["world_gravity_z"]=(world_settings.get_editor_property("global_gravity_z")
                                   if world_settings.get_editor_property("global_gravity_set") else physics["default_gravity_z"])
    return dict(schema="ai-manga-ue-observations-v2",nonce=request["nonce"],request_sha256=request["request_sha256"],
                probe_sha256=hashfile(Path(__file__)),physics=physics,
                project=str(project),map=request["map"],sequence=request["sequence"],engine_version=u.SystemLibrary.get_engine_version(),
                display_rate=[rate.numerator,rate.denominator],assets={str(p):hashfile(p) for p in deps},samples=samples,
                camera_frames=camframes,camera_cuts=cameras,skeletal_meshes=meshes)


if __name__=="__main__":
    req=json.loads(Path(os.environ["AI_MANGA_UE_REQUEST"]).read_text(encoding="utf-8"))
    try:res=sample(req)
    except Exception:res={"nonce":req["nonce"],"error":traceback.format_exc()}
    Path(req["output"]).write_text(json.dumps(res,ensure_ascii=False),encoding="utf-8")
