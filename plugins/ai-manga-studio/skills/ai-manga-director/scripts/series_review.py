"""Sequence real shots using the locked script, shared set, delivered take and the director's reply."""
import json
import hashlib
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from director_contract import digest, generation_resolution, project_context


class SeriesError(ValueError):
    rule = 'SERIES.REVIEW_ORDER'


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def source(root, name):
    path = (root / name).resolve(strict=True)
    return {'file':str(path.relative_to(root)) if path.is_relative_to(root) else str(path), 'sha256':digest(path)}


def order_of(board):
    rows = read(board)['rows']
    ids = [r['id'] for r in rows]
    if not ids or len(ids)!=len(set(ids)) or not all(isinstance(i,str) and i.strip() for i in ids):
        raise SeriesError("分镜表需要按顺序排列且唯一的镜号。")
    return ids


def setup(args):
    from shot_preflight import save_receipt
    root = Path(args.project).resolve(strict=True)
    project = read(root/'project.json')
    previous = project.get('series_review') or {}
    inputs = {k:source(root,getattr(args,k)) for k in ('script','storyboard','environment')}
    with (root/inputs['environment']['file']).open('rb') as stream:
        editable=stream.read(12).startswith((b'BLENDER',b'\x28\xb5\x2f\xfd',b'\x1f\x8b'))
    if not editable or not (root/inputs['environment']['file']).name.lower().endswith('.blend'):
        raise SeriesError("请登记正式台本、本片分镜表和共用 Blender 布景。")
    order = order_of(root/inputs['storyboard']['file'])
    policy = {**previous,**inputs,'version':1,'listener_enabled':previous.get('listener_enabled',False)}
    for key in ('scene_index', 'script_extract'):
        value = getattr(args, key, None)
        if value:
            policy[key] = source(root, value)
    if getattr(args, 'sets', None):
        policy['set_models'] = read(root / args.sets)
    if getattr(args,'canvas',None):project['libtv_project_id']=args.canvas.strip()
    project['series_review'] = policy
    if 'scene_index' in policy:
        from scene_openings import sequence
        sequence(project, root)
    project['resolution']='720p'
    joins = project.setdefault('previs',{}).setdefault('join_policy',{})
    joins['storyboard']=inputs['storyboard']['file']
    save_receipt(root/'project.json',project)
    print(f"已登记 {len(order)} 个拍摄单元，首镜 {order[0]}。场景建模覆盖由 scene-coverage 核对。")


def latest(root, shot):
    db = root/'handoffs/feishu-review.sqlite3'
    if not db.is_file():
        return None
    with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True)) as conn:
        conn.row_factory=sqlite3.Row
        row=conn.execute('SELECT * FROM review_delivery WHERE shot=? AND sent_ms IS NOT NULL AND message_id IS NOT NULL ORDER BY sent_ms DESC, rowid DESC LIMIT 1',(shot,)).fetchone()
    return dict(row) if row else None


def decision_path(root,shot):
    from hashlib import sha256
    return root/'handoffs'/'series-reviews'/(sha256(shot.encode()).hexdigest()+'.json')


def reviewed_delivery(root, shot, decision):
    sent = latest(root, shot)
    if sent:
        return sent
    if (decision.get('source') == 'current_chat' and decision.get('role') == 'user'
            and decision.get('shot') == shot and not decision.get('review_message_id') and decision.get('video')):
        video = (root / decision['video']).resolve()
        if video.is_relative_to((root / 'returns').resolve()) and video.is_file() and digest(video) == decision.get('sha256'):
            return {'message_id': None, 'sha256': decision['sha256'], 'video': decision['video']}
    return None


def receipts(project,root,shot):
    policy = project['series_review']
    for k in ('script','storyboard','environment'):
        ref=policy.get(k,{})
        if not ref.get('file') or source(root,ref['file'])['sha256']!=ref.get('sha256'):
            raise SeriesError(f"已登记的 {k} 原件缺失或版本已变，请核对正式制作依据。")
    order = order_of(root/policy['storyboard']['file'])
    if shot not in order:
        raise SeriesError("分镜不属于本次正式拍摄本："+str(shot))
    previous = None
    for earlier in order[:order.index(shot)]:
        path = decision_path(root,earlier)
        decision = read(path) if path.is_file() else {}
        delivery = reviewed_delivery(root, earlier, decision)
        if (not delivery or decision.get('shot')!=earlier or decision.get('decision')!='approve' or
                decision.get('sha256')!=delivery['sha256'] or decision.get('review_message_id')!=delivery['message_id'] or
                decision.get('previous_approval')!=previous or decision.get('sources')!=[policy[k]['sha256'] for k in ('script','storyboard','environment')]):
            raise SeriesError(f"{earlier} 的当前影片还未得到导演认可，请停在该镜。")
        previous=digest(path)
    return order,previous


def record(args):
    from shot_preflight import save_receipt
    root=Path(args.project).resolve(strict=True); project=read(root/'project.json')
    _,previous=receipts(project,root,args.shot)
    evidence=read(args.feedback)
    receipt=reviewed_delivery(root,args.shot,evidence)
    if not receipt: raise SeriesError("请对应已送达的飞书回片或当前对话展示的已登记真人回片。")
    vid=(root/receipt['video']).resolve(strict=True)
    if digest(vid)!=receipt['sha256']:raise SeriesError("收到意见的影片文件已变。")
    if (evidence.get('sha256')!=receipt['sha256'] or evidence.get('shot')!=args.shot or
            evidence.get('review_message_id')!=receipt['message_id']):
        raise SeriesError("审阅意见不是本镜已发送的这版影片。")
    if evidence.get('source')=='current_chat' and evidence.get('role')=='user':
        if evidence.get('subject')!='returned_video':
            raise SeriesError('认可导演稿或插件不构成已送影片的审阅意见。')
        message=evidence.get('text','')
        origin={'source':'current_chat','role':'user','message_id':evidence.get('message_id')}
    else:
        if (not args.message_id or evidence.get('review_message_id')!=receipt['message_id'] or evidence.get('status')!='feedback_available'):
            raise SeriesError("请选本人给当前飞书审阅视频的具体回复。")
        row=next((m for m in evidence.get('feedback',[]) if m['message_id']==args.message_id),{})
        if row.get('verified_reviewer') is not True or row.get('type') not in ('text','post') or row.get('association') not in ('reply','direct'):
            raise SeriesError("回复来源或发送人未通过本人的会话核验。")
        message=row.get('text','')
        origin={'source':'feishu','message_id':args.message_id,'association':row['association']}
    if not isinstance(message,str) or not message.strip():raise SeriesError("请保留导演本人对这版影片的原文。")
    if args.decision=='approve':
        if re.search(r'不(?:同意|通过|满意|行)|重做|退回|需要修改|not approved|reject',message,re.I):
            raise SeriesError('原文含有退回或修改意见，不能登记为同意这版回片。')
        return_evidence(root,args.shot,vid)
    save_receipt(decision_path(root,args.shot),{**origin,'shot':args.shot,'decision':args.decision,'text':message,
                 'review_message_id':receipt['message_id'],'sha256':receipt['sha256'],'video':receipt['video'],
                 'previous_approval':previous,'sources':[project['series_review'][k]['sha256'] for k in ('script','storyboard','environment')]})
    print(args.shot,args.decision)


def can_send(project,root,shot,path):
    receipts(project,root,shot)
    sent=latest(root,shot)
    if sent and sent["sha256"]!=digest(path):
        file=decision_path(root,shot)
        decision=read(file) if file.is_file() else {}
        if (decision.get("decision")!="revise" or decision.get("review_message_id")!=sent["message_id"]
                or decision.get("sha256")!=sent["sha256"]):
            raise SeriesError("送达后替换影片须先收到针对当前送审版的返修指令。")


def check(plan,base,snapshot=None):
    project,root=project_context(base)
    shot=plan.get('shot_id')
    active=(project.get('shot_scope') or {}).get('active')
    if shot and active and shot not in active:
        raise SeriesError("当前指定只制作 "+'、'.join(active)+"，请勿推进 "+shot)
    if 'series_review' not in project:return None
    policy=project['series_review']; order,_=receipts(project,root,shot)
    if plan.get('workflow','film')!='film' or (snapshot is not None and
            (not project.get('libtv_project_id') or snapshot.get('projectId')!=project['libtv_project_id'])):
        raise SeriesError('正式分镜须使用本剧集的剧情工作流及实际画布。')
    if not policy.get('version'):raise SeriesError("正式剧集请先登记台本、分镜表与共用布景。")
    sent=latest(root,shot)
    if sent:
        decision=decision_path(root,shot)
        verdict=read(decision) if decision.is_file() else {}
        if (verdict.get('review_message_id')!=sent['message_id'] or verdict.get('sha256')!=sent['sha256'] or
                verdict.get('decision')!='revise'):
            raise SeriesError(f'{shot} 已送审；制作须等导演对这版影片的修改指令。')
    white=(plan.get('director_contract') or {}).get('white_model',{})
    if white.get('prompt_mode')!='previs_led' or 'acting_evidence' not in white:
        raise SeriesError("正式剧集使用全长白模主导的导演稿及按镜登记的表演依据。")
    if not plan.get('director_contract',{}).get('proxy_space',{}).get('environment'):
        raise SeriesError("正式导演稿须绑定共用布景的编号空间字典。")
    def original(file):
        file=Path(file)
        return (root/file if (root/file).is_file() else Path(base)/file).resolve()
    sources=plan.get('source_files',{})
    board,_,fragment=str(sources.get('storyboard','')).partition('#')
    if original(board)!=(root/policy['storyboard']['file']).resolve() or (fragment and fragment!=shot):
        raise SeriesError("镜头的分镜原件或镜号与正式拍摄本不同。")
    registered = {(root/policy['environment']['file']).resolve(): policy['environment']['sha256']}
    for model in policy.get('set_models', []):
        registered[(root/model['blend']).resolve()] = model['sha256']
    environment = original(sources.get('environment',''))
    if environment not in registered or digest(environment) != registered[environment]:
        raise SeriesError("镜头未沿用本场已登记版本的共用布景。")
    dictionary=(Path(base)/plan['director_contract']['proxy_space']['environment']).resolve(strict=True)
    shared=read(dictionary)
    if ((dictionary.parent/shared['blend']).resolve()!=original(sources['environment']) or
            shared.get('blend_sha256')!=registered[environment]):
        raise SeriesError('镜头的空间缓存属于另一版共用布景。')
    i=order.index(shot)
    joins=(project.get('previs') or {}).get('join_policy',{})
    if i and shot in joins.get('scene_breaks',[]):
        transition=(joins.get('scene_break_evidence') or {}).get(shot,{})
        row=next(r for r in read(root/policy['storyboard']['file'])['rows'] if r['id']==shot)
        words=transition.get('words')
        if (transition.get('kind') not in {'time_jump','scene_change'} or not isinstance(words,str) or len(words.strip())<2
                or words==shot or words not in json.dumps({k:v for k,v in row.items() if k!='id'},ensure_ascii=False)):
            raise SeriesError('时空跳转须指向正式分镜表中该镜的具体转场依据。')
    from scene_openings import check_cardinality, check_set_for_shot
    scene_row = check_cardinality(plan, Path(base))
    check_set_for_shot(plan, Path(base), scene_row)
    if i and not scene_row["new_scene"]:
        from shot_join import required_file
        file=required_file(plan,base)
        if not file:raise SeriesError("承接前一镜时须提供接点记录。")
        join=read(file); prev=join['previous']; approved=reviewed_delivery(root,order[i-1],read(decision_path(root,order[i-1])))
        match=prev.get('approved_return',{})
        if ((file.parent/join['storyboard']).resolve()!=original(board) or prev['shot']!=order[i-1] or
                match.get('sha256')!=approved['sha256'] or not match.get('video') or
                (file.parent/match['video']).resolve()!=(root/approved['video']).resolve()):
            raise SeriesError("接点须取自正式分镜表中的上一镜及其已认可回片。")
    return {'status':'pass','shot':shot,'ordinal':i+1,'shots':len(order),'channel':'feishu'}


def settings(plan, snapshot):
    if (plan.get('director_contract') or {}).get('white_model',{}).get('prompt_mode')!='previs_led':return
    planned=plan.get('sample_policy') or {}
    resolution=generation_resolution(plan.get('model'))
    if str(plan.get('resolution') or planned.get('resolution') or '').lower()!=resolution or planned.get('count',1)!=1:
        raise SeriesError(f"此模型逐镜试拍须为 {resolution}、单条。")
    if snapshot is None:return
    params=snapshot.get('node',snapshot)['data']['params']; actual=params.get('settings',{})
    if (str(actual.get('resolution','')).lower()!=resolution or params.get('count')!=1 or
            float(actual.get('duration',0))!=plan['duration_seconds'] or actual.get('ratio')!=plan['ratio']):
        raise SeriesError("画布实际清晰度、条数、时长或画幅与本镜不符。")


def endpoint_images(plan,base):
    from shot_join import match_endpoint, required_file
    images=[]
    for r in plan.get('references',[]):
        if r.get('kind')!='image':continue
        kind=(r.get('provenance') or {}).get('kind')
        if kind in {'contact_sheet','review_grid','intermediate_frame','obsolete_endpoint'}:
            raise SeriesError("审片多格、中间帧或旧版接点不能作为衔接图送拍。")
        if kind in {'return_endpoint','continuity_frame','first_frame','last_frame'} or r.get('role') in {'continuity','continuity_frame','endpoint'}:images.append(r)
    if len(images)>1:raise SeriesError("单镜最多带一张衔接截图。")
    if not images:return []
    ref=images[0]; meta=ref.get('provenance') or {}; base=Path(base)
    if meta.get('endpoint') not in ('first','last') or not meta.get('source_path') or not ref.get('path'):
        raise SeriesError("衔接图须登记所选影片、首帧或末帧和原件。")
    movie=(base/meta['source_path']).resolve(strict=True); still=(base/ref['path']).resolve(strict=True)
    if digest(movie)!=meta.get('source_sha256') or digest(still)!=ref.get('sha256'):
        raise SeriesError("衔接图或所选影片已换版。")
    j=required_file(plan,base)
    if j:
        approved=read(j)['previous'].get('approved_return')
        if approved and (meta['endpoint']!='last' or meta['source_sha256']!=approved['sha256']):
            raise SeriesError("承接已认可影片时必须用该片实际末帧。")
        if approved and approved.get('capture_kind') == 'libtv_canvas' and (
                still != (j.parent / approved['last_frame']).resolve()
                or ref['sha256'] != approved.get('last_frame_sha256')):
            raise SeriesError("画布截帧须与接点登记使用同一张图片原件。")
    capture = meta.get('capture_kind')
    if capture is not None and (capture != 'libtv_canvas' or not j or not approved or capture != approved.get('capture_kind')):
        raise SeriesError("画布截帧须登记到实际回片的接点记录。")
    match=match_endpoint(movie,still,meta['endpoint']=='last',capture_kind=capture)
    if match is None or meta.get('frame',match['frame_index'])!=match['frame_index']:
        raise SeriesError("衔接图像素或帧号并非所选影片的实际端点。")
    return [{'id':ref['id'],'frame':match['frame_index'],'sha256':ref['sha256'],'comparison':match['comparison']}]


def return_evidence(root,shot,video):
    from shot_preflight import media_info
    import frame_review
    checksum=digest(video); w,h,_,_=media_info(video)
    if min(w,h)!=720:raise SeriesError("送审片实际尺寸不是 720p。")
    matches=[]
    for f in (root/'returns').glob('*.review.json'):
        row=read(f)
        if row.get('shot_id',row.get('shot'))==shot and row.get('sha256')==checksum:matches.append((f,row))
    if len(matches)!=1:raise SeriesError("请为这条实际回片登记唯一的逐帧影像审查记录。")
    f,row=matches[0]; notes=row.get('visual_review',{})
    declared=(f.parent/row['file']).resolve()
    if not declared.is_file():declared=(root/row['file']).resolve(strict=True)
    if digest(declared)!=checksum:raise SeriesError('审片记录中的原件和送审文件内容不同。')
    project = read(root / 'project.json')
    if 'scene_index' in project.get('series_review', {}):
        from proxy_prompt import load_geometry
        from scene_openings import observed_cast
        if not row.get('director_plan') or not row.get('cast_observation'):
            raise SeriesError("此版回片须登记原导演稿及其首帧逐人占位辨认。")
        manuscript = (f.parent / row['director_plan']).resolve(strict=True)
        observation = (f.parent / row['cast_observation']).resolve(strict=True)
        plan, measured = read(manuscript), read(observation)
        if (plan.get('shot_id') != shot or measured.get('shot') != shot or
                (observation.parent / measured['media']).resolve() != declared or
                measured.get('sha256') != checksum or type(measured.get('frame')) is not int or measured['frame'] != 0):
            raise SeriesError("回片首帧的逐人辨认与实际影片或导演稿不符。")
        observed_cast(plan, load_geometry(plan, manuscript.parent), 0, measured)
    if not isinstance(notes,dict) or not all(isinstance(notes.get(k),str) and len(notes[k].strip())>=4 and notes[k].strip().lower() not in {'已检查','通过','pass','checked'} for k in ('identity_and_body','background','camera_and_buildings','watermark')):
        raise SeriesError("回片缺少人物相似度与体态、背景动态、运镜布景或水印的实际观察。")
    record=(row.get('frame_playback') or {}).get('visible_frame_receipt')
    if not record:raise SeriesError("缺本版视频的逐帧可见回放凭据。")
    frame_review.verify(video,read(f.parent/record))
    return f


def feishu_delivery_shot(project, root, shot, path):
    from frame_review import verify
    from shot_preflight import media_info
    entry = project.get('previs', {}).get('review_videos', {}).get(shot)
    if entry and (root / entry['delivery']).resolve() == path.resolve():
        receipts(project, root, shot)
        original = (root / entry['video']).resolve(strict=True)
        blend = (root / entry['blend']).resolve(strict=True)
        dimensions = media_info(original)[:2]
        if (min(dimensions) != 720 or digest(path) != entry['sha256'] or digest(original) != entry['sha256']
                or digest(blend) != entry['blend_sha256']):
            raise SeriesError('飞书白模附件与登记的本镜工程、720p 预演不符。')
        verify(original, read(root / entry['frame_playback']))
        return shot + '-previs'
    can_send(project, root, shot, path)
    return_evidence(root, shot, path)
    return shot


def readback_for_generation(spec,base):
    if isinstance(spec,str):
        path=(Path(base)/spec).resolve(strict=True)
        spec,base=read(path),path.parent
    location=((spec or {}).get('blender_reference') or {}).get('canvas_readback')
    if not location:raise SeriesError('准备实际生成时，须在本镜送拍规格登记真实画布读回 canvas_readback。')
    snapshot=read(Path(base)/location)
    return snapshot,snapshot.get('node',snapshot)['data']['params']['prompt']


def preflight(spec,base,plan,plan_base,snapshot,prompt,count,limit,basis,unit):
    from shot_preflight import canvas_draft_prompt,media_info
    import film_route_map, film_routes, film_preproduction, production_lint
    if snapshot is None:raise SeriesError("正式送拍须回读本镜真实画布节点。")
    if spec['shot']!=plan['shot_id'] or spec['model']!=plan['model']:
        raise SeriesError("送拍规格的镜号或模型与实际导演稿不符。")
    draft=canvas_draft_prompt(plan,snapshot,base=plan_base,budget=dict(limit=limit,unit=unit))
    if draft['prompt']!=prompt:raise SeriesError("待拍正文和实际画布正文不同。")
    sources=plan['source_files'];project,root=project_context(plan_base)
    from scene_openings import policy_for
    from proxy_prompt import scene_refs
    row = policy_for(plan, plan_base)
    if row and row['new_scene']:
        reviewed = project['series_review'].get('approved_scene_openings', {}).get(plan['shot_id'], {})
        scene = scene_refs(plan)[0]
        if (reviewed.get('decision') != 'approve' or reviewed.get('role') != 'user' or
                not str(reviewed.get('text','')).strip() or reviewed.get('sha256') != scene.get('sha256')):
            raise SeriesError("须先取得导演对这一张开场图的审阅确认，再正式送拍。")
    def file(k):
        path=Path(sources[k])
        return (root/path if (root/path).is_file() else plan_base/path).resolve(strict=True)
    blend,video=file('scene'),file('preview')
    if (base/spec['blend']).resolve()!=blend or (base/spec['preview']).resolve()!=video:
        raise SeriesError("送拍工程或预演与导演稿的可编辑原件不同。")
    ref=next(r for r in plan['references'] if r['id']==plan['director_contract']['white_model']['reference'])
    if (plan_base/ref['path']).resolve()!=video or ref.get('sha256')!=digest(video):
        raise SeriesError("画布运动来源不是本镜正式预演。")
    motion=film_routes.check_inputs(plan,plan_base,video,snapshot,legacy=spec.get('blocking_motion'),spec_base=base)
    with blend.open('rb') as stream:
        if blend.suffix.lower()!='.blend' or not stream.read(12).startswith((b'BLENDER',b'\x28\xb5\x2f\xfd',b'\x1f\x8b')):
            raise SeriesError('本镜必须绑定真实可编辑的 Blender 工程。')
    w,h,rate,frames=media_info(video)
    if min(w,h)!=720 or rate!=plan['fps'] or frames!=plan['frame_control']['source_frames']:
        raise SeriesError("实拍预演的 720p 尺寸、帧率或完整源帧数错误。")
    rw,rh=(int(n) for n in plan['ratio'].split(':'))
    if abs(w*rh-h*rw)>max(rw,rh):raise SeriesError('预演实际画幅与送拍摄影不符。')
    layout=file('previs_index')
    indexed=read(layout)
    if (layout.parent/indexed['blend']).resolve()!=blend or indexed['blend_sha256']!=digest(blend):
        raise SeriesError('走位索引使用了另一份镜头工程。')
    topdown=film_route_map.check(plan,plan_base,snapshot=snapshot,layout_path=layout,require_binding=True)
    hashes={'blend':digest(blend),'preview':digest(video),'layout':digest(layout)}
    if (base/spec['layout']).resolve()!=layout or spec['review'].get('artifacts')!=hashes or spec['review'].get('status')!='reviewed':
        raise SeriesError("请核对当版实际布景、预演与走位索引。")
    if not all(isinstance(spec['review'].get(k),str) and spec['review'][k].strip() for k in ('space','action','camera','join')):
        raise SeriesError('当版预演须记录空间、动作、摄影和接点的实际观察。')
    tags={**motion,'status':'ready','input_proof':motion}
    checks=film_preproduction.facts(layout,plan,plan_base,snapshot)
    native={**draft,'film_source':draft['series_review'],'blocking_motion':tags,'topdown_routes':topdown,
            'blender_input':{'numbered_objects':list(plan['director_contract']['white_model']['screen_bindings'])},
            'film_preproduction':checks}
    report=production_lint.submission(spec,base,plan,native,prompt,snapshot,None,hashes)
    if report['status']!='ready':raise production_lint.LintBlocked(report)
    return {**native,'status':'ready','shot':plan['shot_id'],'model':plan['model'],'fps':plan['fps'],
            'prompt_sha256':hashlib.sha256(prompt.encode()).hexdigest(),'preview_dimensions':[w,h],'unit':unit,'count':count,'limit':limit,'limit_basis':basis,'frames':frames,
            'artifacts':hashes,'production_lint':report}

