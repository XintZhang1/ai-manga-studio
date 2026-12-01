"""Local manga projects, LibTV/Kling handoff and media review. No remote submissions."""
import argparse
import csv
import hashlib
import html
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
sys.dont_write_bytecode = True
import kling_adapter
import character_physics
import director_contract
import shot_preflight
import scene_openings
import film_layout
import film_cut_review
import film_plate
import film_route_map
import film_motion
import film_previs
import frame_review
import production_lint
import series_review
import blocking_board
import canvas_drama
import canvas_cleanup
import local_retirement
import asset_confirmation
import proxy_space
import proxy_prompt
import camera_path
import dialogue_camera
import scene_geometry
import scene_prompt_lint
import physical_review
import ue_previs_lint
import shot_join
import previous_shot_reference
import seedance_compliance
import sd25_compiler

SKILL = Path(__file__).resolve().parents[1]
MEDIA = {'.png': 'image', '.jpg': 'image', '.jpeg': 'image', '.webp': 'image',
         '.mp4': 'video', '.mov': 'video', '.wav': 'audio', '.mp3': 'audio', '.m4a': 'audio'}

def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')

def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def stamp():
    return datetime.now(timezone.utc).isoformat()

def identifier(value):
    if not re.fullmatch(r'[A-Za-z0-9_-]+', value):
        raise ValueError(f'ID must contain only letters, digits, underscore or hyphen: {value}')
    return value

def nonempty(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'Missing {label}')
    return value

def init(args):
    if args.platform != 'KlingAI':
        from manga_project import init as init_current
        return init_current(args)
    root = Path(args.project).resolve()
    canvas=getattr(args,"canvas",None)
    if canvas and not re.fullmatch(r"[0-9a-fA-F]{32}",canvas):
        raise ValueError("请输入实际 LibTV 画布的 UUID。")
    if root.exists() and any(root.iterdir()):
        raise ValueError('Project directory is not empty; resume it instead of initializing again.')
    root.mkdir(parents=True, exist_ok=True)
    for folder in ['story', 'assets', 'characters', 'references', 'blender', 'shots', 'handoffs', 'returns', 'edit', 'delivery']:
        (root/folder).mkdir(exist_ok=True)
    model = director_contract.DEFAULT_MODEL if args.platform == 'KlingAI' else 'star-video2.5'
    write(root/'project.json', {'schema_version':3, 'title':args.title, 'platform':args.platform,
        **({'series_review':{'version':1,'listener_enabled':False}, 'scene_geometry_required':True}
           if getattr(args,'series',False) else {}),
        'model':model, 'model_policy':{'required_model':model,'allow_fallback':False},
        'scene_prompt_lint_required':True,
        'identity_sources':{}, 'production_stage':'sample', 'resolution':'720p',
        'sample_policy':{'model':model,'resolution':'720p','status':'awaiting_user_confirmation',
                         'sample_version':None,'confirmation':None,'formal_resolution':'720p'},
        'asset_roots':['E:/World'], 'status':'prepare_character_and_background_review',
        'ratio':None, 'target_duration_seconds':None, 'style':None, 'approved_assets':[],
        'character_workflow':'proxy_layout_v1',
        'film_reference_policy':'numbered_white_model' if getattr(args,'series',False) else 'local_previs_text_routes',
        'character_contracts':{},
        'asset_confirmations':{'characters':{},'background':{'status':'pending'}},
        'created_at':stamp()})
    template='shot.kling.example.json' if args.platform=='KlingAI' else 'shot.example.json'
    shutil.copy2(SKILL/'assets'/template, root/'shots/SH001.example.json')
    (root/'HANDOFF.md').write_text('# 当前交接\n\nBlender默认使用圆柱、球体和方块安排站位、占用范围、遮挡与机位。人物外观来自认可的角色素材，舞步来自原舞，表情与配饰跟随由三层导演稿逐时设计。\n场景可沿用用户指定的原视频环境，或使用确认后的环境母图。人物与场景复用现有授权。先按用户范围交付典型短镜，再依反馈推进整片。模拟物理验收通过physics-init单独登记。\n尚未上传或生成视频。\n', encoding='utf-8')
    print(root)

def inventory(args):
    root = Path(args.root).resolve(strict=True)
    excluded = {'blender','Autodesk','Substance','Marvelous Designer Enterprise Network Offline','.git'}
    found=[]
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in excluded)
        for name in sorted(files):
            p=Path(folder)/name
            status = 'incomplete_download' if name.endswith('.downloading') else (
                'archive_uninspected' if p.suffix.lower() in {'.zip','.rar','.7z'} else 'file_uninspected')
            if status=='file_uninspected' and p.suffix.lower() not in {'.blend','.fbx','.obj','.glb','.gltf'}:
                continue
            found.append({'path':str(p),'bytes':p.stat().st_size,'status':status,
                          'native_open':None,'rig_verified':False,'license': 'not_recorded'})
    dest=Path(args.out).resolve()
    if dest.exists():
        raise ValueError('Use a new inventory filename; existing report will not be overwritten.')
    dest.parent.mkdir(parents=True,exist_ok=True)
    write(dest,{'scanned_at':stamp(),'root':str(root),'excluded_directories':sorted(excluded),'assets':found})
    print(f'{len(found)} asset candidates -> {dest}')

def validate(plan, base):
    identifier(plan['shot_id'])
    duration=float(plan['duration_seconds'])
    if not math.isfinite(duration) or duration<=0:
        raise ValueError('duration_seconds must be a positive finite number.')
    if plan.get('platform') not in {'LibTV','KlingAI'}:
        raise ValueError('Choose platform LibTV or KlingAI.')
    if plan['platform']=='LibTV' and (plan.get('model') not in {'Seedance 2.5', 'star-video2.5', 'star-video2-fast', 'kling-v4', director_contract.SEEDANCE_SAMPLE_MODEL} or duration>30):
        raise ValueError('Select the supported LibTV model and a duration up to 30 seconds.')
    project, _ = director_contract.project_context(base)
    sample_issues = director_contract.sample_policy_issues(plan, project)
    if sample_issues:
        raise ValueError('\n'.join(sample_issues))
    nonempty(plan.get('model'),'model (use live for an unselected Kling model)')
    for k in ['title','intent','ratio','global_look','space_contract','audio_contract','end_state']:
        nonempty(plan.get(k),k)
    if not re.fullmatch(r'\d+:\d+',plan['ratio']) or any(int(x)<=0 for x in plan['ratio'].split(':')):
        raise ValueError('ratio must be positive W:H')
    refs=[]
    ids=set()
    for ref in plan['references']:
        rid=identifier(ref['id'])
        if rid in ids:
            raise ValueError(f'Duplicate reference: {rid}')
        ids.add(rid)
        p=(base/ref['path']).resolve(strict=True)
        if not p.is_file() or p.suffix.lower() not in MEDIA:
            raise ValueError(f'Unsupported reference media: {p}; export PNG/MP4/audio, not a .blend.')
        nonempty(ref.get('purpose'),f'{rid}.purpose')
        refs.append((ref,p))
    if not refs and plan['platform']=='LibTV':
        raise ValueError('At least one inspected reference is required for this workflow.')
    if plan['platform']=='KlingAI':
        kling_adapter.validate_draft(plan,refs)
        ids.update('element:'+str(e['id']) for e in kling_adapter.element_values(plan))
    for cid,rids in plan['identity_map'].items():
        identifier(cid)
        if not rids or any(x not in ids for x in rids):
            raise ValueError(f'{cid} maps to a missing reference')
    cursor=0.0
    for segment in plan['segments']:
        start,end=float(segment['start']),float(segment['end'])
        if not math.isfinite(start) or not math.isfinite(end) or abs(start-cursor)>0.001 or not start<end<=duration:
            raise ValueError('Segments must cover the generation continuously, with no overlaps or gaps.')
        for k in ['camera','action','performance','sound']:
            nonempty(segment.get(k),f'segment.{k}')
        cursor=end
    if abs(cursor-duration)>0.001:
        raise ValueError('Timeline does not reach the requested duration.')
    if not plan.get('checks'):
        raise ValueError('Include observable checks for the generated result.')
    return refs

def package(args):
    src=Path(args.plan).resolve(strict=True)
    plan=read(src)
    sd25_compiler.require_structured(plan)
    if plan.get("format")=="sd25-shot/1":
        if args.for_generation:
            raise ValueError("正式提交使用 sd25-run，传官方终稿、实际节点回读、飞书回执和导演明确批准。")
        dest=Path(args.out)
        result=sd25_compiler.compile_initial(plan,src.parent)
        dest.mkdir(parents=True,exist_ok=False)
        sd25_compiler.save(dest/"initial.json",result)
        return
    serial = series_review.check(plan,src.parent)
    series_review.settings(plan,None)
    series_review.endpoint_images(plan,src.parent)
    if serial:
        shot_preflight.canvas_draft_prompt(plan,base=src.parent,review_only=True)
    film_master=film_layout.path_for_shot(src.parent,plan)
    if film_master:
        plan['film_layout']=str(film_master)
    refs=validate(plan,src.parent)
    import film_routes
    if film_routes.applies(plan):
        film_routes.check_inputs(plan,src.parent,package=[file for _,file in refs])
        if args.for_generation:
            film_route_map.check(plan,src.parent,package=[file for _,file in refs],require_binding=True)
    dest=Path(args.out).resolve()
    if dest.exists():
        raise ValueError('Use a new version directory for each handoff.')
    entries=[]
    for index,(ref,p) in enumerate(refs,1):
        filename=f'{index:02}_{ref["id"]}{p.suffix.lower()}'
        entries.append({'order':index,'id':ref['id'],'file':'upload/'+filename,'source':str(p),
                        'kind':MEDIA[p.suffix.lower()],'role':ref.get('role','reference'),
                        'purpose':ref['purpose'],'sha256':sha(p),
                        **{k:ref[k] for k in ('provenance','media') if k in ref}})
    direction=director_contract.inspect(plan,src.parent,entries,require=args.for_generation)
    confirmation=asset_confirmation.inspect(plan,src.parent,require=args.for_generation)
    physics=character_physics.inspect(plan,src.parent,require=args.for_generation)
    lines=[f'{plan["duration_seconds"]} 秒，{plan["ratio"]}，{plan["global_look"]}',
           '', '【素材职责】']
    lines += [f'【{e["id"]}】：{e["purpose"]}' for e in entries]
    if film_master:lines.append(film_layout.PROXY_ROLE)
    lines += ['', '【空间基线】',plan['space_contract'],'','【身份映射】']
    lines += [f'{cid} = '+', '.join('【'+rid+'】' for rid in rids) for cid,rids in plan['identity_map'].items()]
    lines += ['', '【声音约定】',plan['audio_contract'],'','【时间轴】']
    for segment in plan['segments']:
        lines.append(f'{float(segment["start"]):g}–{float(segment["end"]):g}s：镜头：{segment["camera"]}。动作：{segment["action"]}。表演：{segment["performance"]}。声音：{segment["sound"]}。')
    lines += ['','【结束衔接】',plan['end_state']]
    prompt='\n'.join(lines)+'\n'
    if plan.get('director_contract') or 'ue_generation_direction' in plan:
        prompt=director_contract.render_prompt(plan,src.parent)
    is_kling=plan['platform']=='KlingAI'
    capabilities=read(args.capabilities) if args.capabilities else None
    if capabilities and not is_kling:
        raise ValueError('--capabilities is only for KlingAI packages.')
    prepared=None
    if is_kling:
        if args.for_generation and capabilities is None:
            raise ValueError('A Kling generation package needs a current --capabilities snapshot; never infer a tool/model pair.')
        prompt=director_contract.render_prompt(plan,src.parent)
        prepared,prompt=kling_adapter.prepare(plan,entries,prompt,capabilities,base=src.parent)
    if film_routes.applies(plan):
        shot_preflight.check_acting_budget(plan, prompt, **shot_preflight.draft_budget(plan, src.parent))
    submission_review = None
    if args.for_generation:
        readback = None
        if serial:
            readback,prompt = series_review.readback_for_generation(plan.get('preflight'),src.parent)
        submission_review = shot_preflight.inspect(plan.get('preflight'), src.parent, prompt,
            plan['shot_id'], plan['model'], plan['duration_seconds'], plan.get('fps', 24),
            reference_files=[entry['source'] for entry in entries],node_readback=readback,film_master=film_master,
            film_shot=plan.get('layout_shot',plan['shot_id']) if film_master else None)
    if prepared is not None:
        prepared['generation_allowed'] = bool(submission_review and prepared.get('generation_allowed'))
    dest.mkdir(parents=True)
    if submission_review:
        write(dest/'preflight.json', submission_review)
    (dest/'upload').mkdir()
    for entry in entries:
        shutil.copy2(entry['source'],dest/entry['file'])
    (dest/'prompt.txt').write_bytes(prompt.encode('utf-8'))
    write(dest/'shot.json',plan)
    if prepared:
        write(dest/'kling-plan.json',prepared)
        write(dest/'director-contract.json',direction)
    write(dest/'character-physics.json', physics)
    write(dest/'asset-confirmation.json', confirmation)
    if physics['characters']:
        (dest/'characters').mkdir()
        for character in physics['characters']:
            shutil.copy2(character['contract'], dest/'characters'/f'{character["character_id"]}.physics.json')
    binding=('Bind confirmed uploaded URLs to the live Kling input slots; local paths are not API inputs.' if is_kling else
             'Replace bracketed IDs with actual LibTV resource mentions; verify AutoLink.')
    write(dest/'manifest.json',{'shot_id':plan['shot_id'],'created_at':stamp(),'state':'prepared_not_submitted',
         'reference_binding':binding,
         'package_purpose':'generation' if args.for_generation else 'draft',
         'character_physics':physics,
         'asset_confirmation':confirmation,
         **({'director_contract':direction} if is_kling else {}),
         'platform':plan['platform'],'model':plan['model'],
         'production_stage':plan.get('production_stage'),'resolution':plan.get('resolution'),
         'references':entries})
    with (dest/'upload_order.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['order','id','file','kind','purpose'])
        w.writeheader()
        w.writerows({k:e[k] for k in w.fieldnames} for e in entries)
    cards=[]
    for e in entries:
        url=e['file']
        media=(f'<img src="{url}" loading="lazy">' if e['kind']=='image' else
               f'<{e["kind"]} src="{url}" controls preload="metadata"></{e["kind"]}>')
        cards.append(f'<article><h3>{e["order"]:02} · {html.escape(e["id"])}</h3>{media}<p>{html.escape(e["purpose"])}</p><a href="{url}" download>素材文件</a></article>')
    checks=''.join('<li>'+html.escape(str(c))+'</li>' for c in plan['checks'])
    copy_script='''<script>
async function copyPrompt(button) {
  const field = document.getElementById('p');
  field.focus(); field.select();
  try {
    if (!navigator.clipboard || !navigator.clipboard.writeText) throw new Error('clipboard unavailable');
    await navigator.clipboard.writeText(field.value);
    button.textContent = '已复制，请核对素材引用';
  } catch (_) {
    button.textContent = '提示词已选中，请按 Ctrl+C 复制';
  }
}
</script>'''
    platform_label='Kling AI / 可灵' if is_kling else 'LibTV + Seedance 2.5'
    if is_kling:
        note='本包尚未上传或生成。由 Codex 通过现有的 Kling AI 插件核对模型与素材，说明最终参数及积分计费，再按你的生成指令提交。'
        setting_title='2. 可灵生成设置'
        if prepared.get('arguments') or prepared.get('review_arguments'):
            labels={'resolution':'清晰度','imageCount':'数量','duration':'时长（秒）','aspect_ratio':'画幅',
                    'enable_audio':'生成声音','keepOriginalSound':'保留原声','prefer_multi_shots':'智能分镜',
                    'motionDirection':'动作朝向依据','motionId':'已选动作编号'}
            values={'true':'开启','false':'关闭','image_direction':'人物图','motion_direction':'动作视频'}
            pairs=[labels.get(x['name'],x['name'])+'：'+values.get(x['value'],x['value'])
                   for x in (prepared.get('arguments') or prepared['review_arguments']) if x['name'] not in {'prompt','elements'}]
            modes={'omni_ref_video':'全能参考','image_to_video':'图生视频 / 关键帧','text_to_video':'文生视频','motion_control':'动作控制'}
            display_model=prepared['model'].removeprefix('kling-video-').removeprefix('v')
            display_model=re.sub(r'_(\d)',r'.\1',display_model).replace('_omni',' Omni').replace('_flash',' Flash').replace('_turbo',' Turbo')
            settings='模式：'+modes[prepared['tool']]+'；模型：可灵 '+display_model+'；'+ '；'.join(pairs)
            settings+='。已完成基础字段检查；素材规格、组合限制、声音和分镜条件仍须按当前可灵能力核对。'
        else:
            settings=f"时长意图：{plan['duration_seconds']} 秒；画幅：{plan['ratio']}。此页是制作草稿，尚无可导出的生成参数。"
        if prepared.get('billing_review'):
            billing=prepared['billing_review']
            settings+=f" 输出 {billing['output_seconds']:g} 秒；输入参考视频 {billing['input_video_seconds']:g} 秒也计入计费时长，实际积分按当前费率核对。"
        elif any(e['kind']=='video' for e in entries):
            settings+=' 使用全能参考视频时，提交前需说明当前模型是否把输入视频时长计入费用。'
        settings+=' 本包不代表已授权生成，也不会自动重试。'
        endnote='生成后保留可灵任务 ID，由 Codex 跟进结果；有预览卡时直接使用卡片。把需要审查的原片交回后登记为待审，不自动通过。'
        resource_heading='1. 素材与参考职责'
    else:
        note='本包已准备，尚未提交生成。导入素材后，把提示词中的【资源 ID】替换为 LibTV 页面上对应的资源引用。若使用 AutoLink，仍要核对实际绑定。'
        setting_title='2. 网页设置'
        model_label={director_contract.SEEDANCE_SAMPLE_MODEL:'Seedance 2.5（样片模式）', 'kling-v4':'Kling 4.0', 'star-video2-fast':'Seedance 2.0 Fast'}.get(plan['model'], 'Seedance 2.5')
        resolution_label=plan.get('resolution') or '按当前授权核实'
        settings=f"模型：{model_label}（{plan['model']}）；分辨率：{resolution_label}；时长：{plan['duration_seconds']} 秒；画幅：{plan['ratio']}。核对当前页面的实际模型与积分；网页免费路线请核对本节点显示0积分，点击单条试镜。用实际视频节点的参考栏核对本镜带演员的完整站位视频，运行 lint 取得 ready 回执后手点。"
        endnote=f"下载原始结果，命名为 {plan['shot_id']}_take01.mp4；把文件交回 Codex。保留 LibTV 任务/节点与版本，不覆盖认可镜头。"
        resource_heading='1. 素材与上传顺序'
    if physics.get('applicable') is False:
        physics_html = '<h2>单人物参考路线</h2><p>素材职责与建模预演要求见导演合同。模拟物理验收单独记录。</p>'
    elif physics['workflow']:
        physics_label = ('已记录的物理前置检查通过，仍须核对平台输入并审查生成回片。' if physics['ready'] else
                         '人物物理尚未通过；本包仅为制作草稿，不可作为已验收物理参考提交。')
        physics_issues = ''.join('<li>'+html.escape(issue)+'</li>' for issue in physics['blockers'])
        physics_html = '<h2>人物物理前置</h2><p>'+physics_label+'</p><ul>'+physics_issues+'</ul>'
    else:
        physics_html = ''
    director_html = ''
    approval_html = ('<h2>人物与背景确认</h2><p>当前两者均已确认，仍按已授权范围核对实时能力与费用后提交。</p>' if confirmation['ready'] else
                     '<h2>人物与背景确认</h2><p class="note">人物与背景需分别确认；此页只供本地审阅，当前不允许上传或生成。</p>')
    if is_kling:
        director_label=('模型、原图身份与分时表演合同已通过；仍需核对当前平台能力、物理适用范围及回片。' if direction['ready'] else
                        '导演合同存在缺项；当前草稿不可导出 Kling 生成参数。')
        director_issues=''.join('<li>'+html.escape(issue)+'</li>' for issue in direction['blockers'])
        director_html='<h2>导演合同</h2><p>'+director_label+'</p><ul>'+director_issues+'</ul>'
    page=f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(plan['shot_id']+' '+plan['title'])}</title>
<style>body{{margin:0;background:#121820;color:#edf1f5;font:16px/1.7 system-ui}}main{{max-width:1100px;margin:auto;padding:40px 24px}}h1{{font-size:32px}}h2{{margin-top:40px}}.muted{{color:#a9bdca}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:20px}}article{{background:#1d2834;padding:18px;border-radius:14px}}img,video{{max-width:100%;max-height:400px;display:block;margin:auto}}audio{{width:100%}}a{{color:#8ad5ca}}textarea{{box-sizing:border-box;width:100%;height:520px;background:#0c1117;color:#eee;border:1px solid #526370;border-radius:10px;padding:20px;font:15px/1.7 system-ui}}button{{background:#8ad5ca;border:0;padding:12px 20px;border-radius:8px;cursor:pointer}}.note{{border-left:3px solid #8ad5ca;padding:12px 20px;background:#1d2834}}</style>
<main><p class="muted">AI 漫剧导演工作台 / {platform_label}</p><h1>{html.escape(plan['shot_id']+' · '+plan['title'])}</h1><p>{html.escape(plan['intent'])}</p><p class="note">{note}</p>
{approval_html}{director_html}{physics_html}<h2>{resource_heading}</h2><div class="grid">{''.join(cards) or '<p>本镜头无本地参考素材；文字生成仍须核对实时能力。</p>'}</div>
<h2>{setting_title}</h2><p>{html.escape(settings)}</p>
<h2>3. 导演提示词</h2><button onclick="copyPrompt(this)">复制提示词</button><p><textarea id="p" aria-label="导演提示词">{html.escape(prompt)}</textarea></p>
<h2>4. 回片检查</h2><ul>{checks}</ul><p>{html.escape(endnote)}</p></main>{copy_script}</html>'''
    (dest/'index.html').write_text(page,encoding='utf-8')
    print(dest/'index.html')

def ffmpeg_path(value):
    value=value or shutil.which('ffmpeg')
    if not value:
        raise ValueError('Supply --ffmpeg (the LibTV Blender add-on includes one) or install FFmpeg on PATH.')
    return str(Path(value).resolve(strict=True))

def probe(path,ffmpeg):
    proc=subprocess.run([ffmpeg,'-hide_banner','-i',str(path)],capture_output=True,encoding='utf-8',errors='replace')
    output=proc.stderr
    d=re.search(r'Duration: (\d+):(\d+):(\d+(?:\.\d+)?)',output)
    v=next((s for s in output.splitlines() if 'Video:' in s),'')
    size=re.search(r'\b(\d{2,5})x(\d{2,5})\b',v)
    if not d or not size:
        raise ValueError(f'Could not read duration and dimensions: {path}')
    fps=re.search(r'([\d.]+) fps',v)
    container_seconds=int(d[1])*3600+int(d[2])*60+float(d[3])
    # AAC padding and rounded banner times are not video presentation timestamps.
    packets=subprocess.run([ffmpeg,'-v','error','-i',str(path),'-map','0:v:0','-c:v','copy',
                            '-f','framecrc','-'],capture_output=True,text=True,errors='replace')
    timebase=re.search(r'^#tb 0:\s*(\d+/\d+)',packets.stdout,re.M)
    spans=[(int(pts),int(length)) for pts,length in
           re.findall(r'^\s*0,\s*-?\d+,\s*(-?\d+),\s*(\d+),',packets.stdout,re.M)]
    measured=packets.returncode==0 and timebase and spans and all(length>0 for _,length in spans)
    seconds=container_seconds
    if measured:
        ticks=max(pts+length for pts,length in spans)-min(pts for pts,_ in spans)
        seconds=float(ticks*Fraction(timebase[1]))
    return {'duration_seconds':seconds,'container_duration_seconds':container_seconds,
            'duration_basis':'video_presentation' if measured else 'container_estimate',
            'width':int(size[1]),'height':int(size[2]),'fps':float(fps[1]) if fps else None,
            'has_audio':any('Audio:' in s for s in output.splitlines())}

def returned(args):
    root=Path(args.project).resolve(strict=True)
    if not (root/'project.json').is_file():
        raise ValueError('Not an initialized project')
    source=Path(args.file).resolve(strict=True)
    if source.suffix.lower() not in {'.mp4','.mov'}:
        raise ValueError('Expected a returned MP4 or MOV')
    report=probe(source,ffmpeg_path(args.ffmpeg))
    target=root/'returns'/f'{identifier(args.shot)}_{identifier(args.take)}{source.suffix.lower()}'
    if target.exists():
        raise ValueError('That take already exists; assign a new take ID.')
    shutil.copy2(source,target)
    row={'shot_id':args.shot,'take':args.take,'file':str(target.relative_to(root)),
         'sha256':sha(target),'registered_at':stamp(),'status':'needs_review',
         'visual_review':None,'audio_review':None,'frame_playback':None,'observations':{},'media':report}
    if args.generation_id:
        matching = [root/'shots'/f'{args.shot}_{args.take}.json', root/'shots'/f'{args.shot}.json', root/'project.json']
        provider = getattr(args, 'provider', None) or next((v for f in matching if f.is_file()
                                                          if (v := read(f).get('platform'))), 'KlingAI')
        row['generation']={'provider':provider,'generationId':args.generation_id}
    with (root/'returns.jsonl').open('a',encoding='utf-8') as f:
        f.write(json.dumps(row,ensure_ascii=False)+'\n')
    write(target.with_suffix('.review.json'),{**row,'file':target.name})
    print(json.dumps(row,ensure_ascii=False))

def new_kling_trace(args):
    value=(int(time.time()*1000)<<80)|(7<<76)|(secrets.randbits(12)<<64)|(2<<62)|secrets.randbits(62)
    print(str(uuid.UUID(int=value)))

def record_kling(args):
    root=Path(args.project).resolve(strict=True)
    if not (root/'project.json').is_file():
        raise ValueError('Not an initialized project')
    if uuid.UUID(args.trace_id).version!=7:
        raise ValueError('taskTraceId must be UUIDv7')
    nonempty(args.model,'model');nonempty(args.status,'provider status or unknown')
    if args.credits_consumed is not None and (not math.isfinite(args.credits_consumed) or args.credits_consumed<0):
        raise ValueError('Only record a real nonnegative returned charge.')
    row={'recorded_at':stamp(),'provider':'KlingAI','shot_id':identifier(args.shot),'take':identifier(args.take),
         'taskTraceId':args.trace_id,'generationId':args.generation_id,'provider_status':args.status,
         'tool':args.tool,'model':args.model,'submission_attempted':True,'outcome_unknown':args.unknown_outcome,
         'creditsConsumed':args.credits_consumed}
    log=root/'kling-tasks.jsonl'
    if log.is_file():
        for line in log.read_text(encoding='utf-8').splitlines():
            old=json.loads(line)
            if (old['shot_id'],old['take'])==(row['shot_id'],row['take']):
                if old['taskTraceId']!=args.trace_id or (old.get('generationId') and old['generationId']!=args.generation_id):
                    raise ValueError('A take already belongs to another attempt; do not overwrite or silently resubmit it.')
    with log.open('a',encoding='utf-8') as f:
        f.write(json.dumps(row,ensure_ascii=False)+'\n')
    print(json.dumps(row,ensure_ascii=False))

def assemble(args):
    src=Path(args.plan).resolve(strict=True)
    plan=read(src)
    dest=Path(args.out).resolve()
    if dest.exists():
        raise ValueError('Output already exists; choose a new version.')
    ff=ffmpeg_path(args.ffmpeg)
    width,height,fps=int(plan['width']),int(plan['height']),int(plan['fps'])
    if width<=0 or height<=0 or width%2 or height%2 or fps<=0:
        raise ValueError('Need positive, even dimensions and a positive fps.')
    context, _ = production_lint.read_object(plan.get('production_lint'), src.parent)
    if not production_lint.permitted_size(width,height,context,src.parent,plan):
        raise ValueError('本次新导出须使用 720p，旧素材的特许导出须绑定到原始授权。')
    audit = production_lint.edit_report(src)
    if audit['status'] != 'ready':
        raise production_lint.LintBlocked(audit)
    command=[ff,'-v','error','-n']
    streams=[]
    filters=[]
    for i,clip in enumerate(plan['clips']):
        p=(src.parent/clip['file']).resolve(strict=True)
        info=probe(p,ff)
        begin,end=float(clip.get('in',0)),float(clip['out'])
        if not 0<=begin<end<=info['duration_seconds']+0.05:
            raise ValueError(f'Invalid trim range for {p.name}')
        duration=end-begin
        command += ['-ss',str(begin),'-t',str(duration),'-i',str(p)]
        filters += [f'[{i}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,fps={fps},setsar=1,setpts=PTS-STARTPTS[v{i}]']
        filters += [(f'[{i}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,apad,atrim=duration={duration},asetpts=PTS-STARTPTS[a{i}]' if info['has_audio'] else
                     f'anullsrc=r=48000:cl=stereo,atrim=duration={duration},asetpts=PTS-STARTPTS[a{i}]')]
        streams.append(f'[v{i}][a{i}]')
    if not streams:
        raise ValueError('No clips in edit plan')
    filters.append(''.join(streams)+f'concat=n={len(streams)}:v=1:a=1[v][a]')
    dest.parent.mkdir(parents=True,exist_ok=True)
    command += ['-filter_complex',';'.join(filters),'-map','[v]','-map','[a]',
                '-c:v','libx264','-crf','18','-pix_fmt','yuv420p','-c:a','aac','-b:a','192k','-movflags','+faststart',str(dest)]
    subprocess.run(command,check=True)
    write(dest.with_suffix('.assembly.json'),{'source_plan':str(src),'source_plan_sha256':sha(src),'output_sha256':sha(dest),
        'joins':audit['joins'],'created_at':stamp(),'media':probe(dest,ff),
        'status':'assembled_needs_final_review','limitations':'Straight cuts; no automatic subtitles, music, color matching, or loudness mastering.'})
    print(dest)

def main():
    # Keep JSON and Chinese file diagnostics readable when Windows captures pipes.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='command',required=True)
    sd25_compiler.register(sub)
    a=sub.add_parser('init');a.add_argument('project');a.add_argument('--title',required=True);a.add_argument('--platform',choices=['LibTV','KlingAI'],default='LibTV');a.add_argument('--series',action='store_true');a.add_argument('--canvas',help='LibTV project UUID');a.set_defaults(func=init)
    a=sub.add_parser('series-setup',help='bind the final screenplay, ordered storyboard and shared editable set')
    a.add_argument('project');a.add_argument('--script',required=True);a.add_argument('--storyboard',required=True);a.add_argument('--environment',required=True);a.add_argument('--canvas',help='actual LibTV project ID');a.set_defaults(func=series_review.setup)
    a.add_argument('--scene-index',help='shot locations, transition evidence and scene set requirements')
    a.add_argument('--script-extract',help='source-bound original screenplay shot text for transition quotations')
    a.add_argument('--sets',help='JSON array of editable set files, native dictionaries and surveyed locations')
    a=sub.add_parser('scene-coverage',help='compare ordered screenplay locations to actual Blender geometry')
    a.add_argument('project');a.add_argument('--out',required=True);a.add_argument('--blender');a.set_defaults(func=scene_openings.command)
    for name in ('actor-cues','check-scene-opening','check-cast-frame'):
        a=sub.add_parser(name);a.add_argument('plan');a.add_argument('--blender')
        if name=='check-cast-frame':a.add_argument('observation')
        if name=='check-scene-opening':a.add_argument('--out',help='write the measured source and image offsets')
        a.set_defaults(func=scene_openings.command)
    a=sub.add_parser('series-review',help='record the director decision for the exact delivered video')
    a.add_argument('project');a.add_argument('--shot',required=True);a.add_argument('--decision',choices=['approve','revise'],required=True);a.add_argument('--feedback',required=True);a.add_argument('--message-id');a.set_defaults(func=series_review.record)
    drama = sub.add_parser('drama-canvas', help='compile a scene-by-scene LibTV shooting plan locally')
    drama.add_argument('plan')
    drama.add_argument('--out', required=True)
    drama.add_argument('--shot',help='prepare one existing shot ID from the shooting plan')
    drama.add_argument('--for-generation',action='store_true',help='require Python prompt length and a reviewed Blender playblast for every shot')
    drama.set_defaults(func=canvas_drama.command)
    master=sub.add_parser('film-layout',help='read the actual shared Blender film, cameras and proxy performances')
    master.add_argument('plan');master.add_argument('--blender')
    master.set_defaults(func=film_layout.command)
    cuts=sub.add_parser('film-cut-review',help='measure shared actors across every native film cut')
    cuts.add_argument('layout');cuts.add_argument('--out',required=True);cuts.add_argument('--blender')
    cuts.add_argument('--decisions',help='source-bound restaging holds and script-backed time cuts')
    cuts.add_argument('--route-map',action='append',default=[],help='full shot overhead PNG from this edit; repeat for both sides of a repaired cut')
    cuts.add_argument('--check-shot',help='fail when either cut of this shot was marked for restaging')
    cuts.set_defaults(func=film_cut_review.command)
    prev=sub.add_parser('film-previs',help='render the full verified Blender movie at native timeline speed')
    prev.add_argument('layout');prev.add_argument('--out',required=True)
    prev.add_argument('--blender');prev.add_argument('--ffmpeg');prev.add_argument('--work')
    prev.add_argument('--jobs',type=int,default=1);prev.add_argument('--threads',type=int,default=3)
    prev.set_defaults(func=film_previs.command)
    plate=sub.add_parser('film-plate',help='render a film camera reference with only the set visible')
    plate.add_argument('layout');plate.add_argument('--shot',required=True)
    plate.add_argument('--frame',type=int,help='zero-based frame within the shot; omit for a camera-move MP4')
    plate.add_argument('--out',required=True);plate.add_argument('--blender')
    plate.add_argument('--spatial-guide',help='shot JSON with world-space paths, landmarks and cast contacts for a line-and-dot reference')
    plate.add_argument('--shared-collection',action='append',default=[],help='shared terrain or environment collection')
    plate.set_defaults(func=film_plate.command)
    route_map=sub.add_parser('film-route-map',help='draw each numbered actor path on a true Blender overhead still')
    route_map.add_argument('layout');route_map.add_argument('--shot',required=True)
    route_map.add_argument('--guide',required=True);route_map.add_argument('--out',required=True)
    route_map.add_argument('--blender');route_map.add_argument('--font')
    route_map.set_defaults(func=film_route_map.command)
    motion=sub.add_parser('film-motion',help='render the full shot with its staged cast for local rehearsal')
    motion.add_argument('layout');motion.add_argument('--shot',required=True);motion.add_argument('--out',required=True)
    motion.add_argument('--blender');motion.add_argument('--blend',help='editable project for a standalone camera frame sheet')
    motion.set_defaults(func=film_motion.command)
    binding=sub.add_parser('bind-motion',help='verify the uploaded source-node MP4 against the reviewed motion file')
    binding.add_argument('movie');binding.add_argument('--source-node',required=True,help='actual read_node response JSON')
    binding.add_argument('--upload',required=True,help='completed upload_media receipt JSON')
    binding.add_argument('--original',required=True,help='bytes read from the media sourceUrl in that node')
    binding.add_argument('--out',required=True);binding.set_defaults(func=film_motion.binding_command)
    board=sub.add_parser('film-board',help='number visible Blender stand-ins and attach their shot directions')
    board.add_argument('layout');board.add_argument('--shot',required=True)
    board.add_argument('--frame',required=True,type=int,help='zero-based shot frame')
    board.add_argument('--plate',required=True,help='set-only PNG from film-plate')
    board.add_argument('--registry',required=True,help='shared stable object IDs and roles')
    board.add_argument('--cues',required=True,help='actions at this camera and frame')
    board.add_argument('--out',required=True);board.add_argument('--blender')
    board.add_argument('--director-plan',help='write the matching numbered roles into this shot manuscript')
    board.add_argument('--with-board',action='append',default=[],help='include roles from another verified frame of this shot in the manuscript')
    board.add_argument('--rehearsal-out',help='also draw the same IDs on the original costumed stand-ins for the director')
    board.set_defaults(func=blocking_board.command)
    budget=sub.add_parser('lint-acting-budget',help='measure the actual film prompt and its distinct on-camera acting text')
    budget.add_argument('--prompt',required=True)
    budget.add_argument('--plan',help='use this shot and its registered model contract')
    budget.set_defaults(func=shot_preflight.acting_budget_command)
    pf=sub.add_parser('preflight-shot',aliases=['lint'],help='check the exact final prompt, model limit and reviewed Blender shot')
    pf.add_argument('spec');pf.add_argument('--prompt',required=True);pf.add_argument('--out',required=True)
    pf.add_argument('--node-readback',help='JSON from the live video node before manual submission')
    pf.add_argument('--review-only',action='store_true',help='check local blocking and prompt while preparing the draft')
    pf.set_defaults(func=shot_preflight.command)
    semantics=sub.add_parser('lint-proxy-prompt',help='check visible geometry, actor beats and same-camera image correspondence')
    semantics.add_argument('plan'); semantics.add_argument('--node-readback'); semantics.add_argument('--out',required=True)
    semantics.set_defaults(func=proxy_prompt.command)
    ref_brief=sub.add_parser('proxy-reference-brief',help='compose the numbered requirements for a still from its actual white-model frame')
    ref_brief.add_argument('plan'); ref_brief.add_argument('--reference',required=True); ref_brief.add_argument('--out',required=True)
    ref_brief.set_defaults(func=proxy_prompt.brief_command)
    draft=sub.add_parser('lint-draft',help='compile an MCP director draft or check its live text and input roles')
    draft.add_argument('plan');draft.add_argument('--out',required=True)
    draft.add_argument('--node-readback',help='read_node JSON after preparing the node with run=false')
    draft.add_argument('--blender',help='Blender executable for verifying recorded proxy positions')
    draft.add_argument('--review-only',action='store_true',help='review a local manuscript without issuing a canvas write receipt')
    draft.set_defaults(func=shot_preflight.draft_command)
    seedance=sub.add_parser('audit-seedance-materials',help='check Seedance platform evidence for every input original')
    seedance.add_argument('plan'); seedance.add_argument('--out',required=True)
    seedance.add_argument('--node-readback',help='actual target node to verify the reference originals')
    seedance.set_defaults(func=seedance_compliance.command)
    earlier=sub.add_parser('prepare-previous-shot-reference',help='extract the latter half of the previous return under the Seedance video reference limit')
    earlier.add_argument('source',help='selected previous shot video')
    earlier.add_argument('--out',required=True,help='reference MP4')
    earlier.add_argument('--receipt',required=True,help='source and decoded frame evidence JSON')
    earlier.add_argument('--source-node',help='previous return canvas node ID')
    earlier.add_argument('--ffmpeg',default='ffmpeg')
    earlier.set_defaults(func=previous_shot_reference.command)
    selection=sub.add_parser('plan-previous-shot-selection',help='measure the selected return and its default LibTV tail range')
    selection.add_argument('source')
    selection.add_argument('--out',required=True)
    selection.set_defaults(func=previous_shot_reference.selection_command)
    clip=sub.add_parser('audit-previous-shot-reference',help='compare the actual canvas clip against the selected return')
    clip.add_argument('source')
    clip.add_argument('clip')
    clip.add_argument('--source-readback',required=True)
    clip.add_argument('--clip-readback',required=True)
    clip.add_argument('--method',required=True,choices=sorted(previous_shot_reference.CLIP_METHODS))
    clip.add_argument('--out',required=True)
    clip.set_defaults(func=previous_shot_reference.audit_command)
    cache=sub.add_parser('proxy-space-cache',help='read actual numbered geometric stand-ins into a world-space dictionary')
    cache.add_argument('--blend',required=True);cache.add_argument('--scene',action='append',required=True)
    cache.add_argument('--out',required=True);cache.add_argument('--blender')
    cache.set_defaults(func=proxy_space.command)
    camera=sub.add_parser('lint-camera-path',help='sweep a camera rig through the Blender set and shared scenery')
    camera.add_argument('--blend',required=True);camera.add_argument('--scene',required=True)
    camera.add_argument('--environment');camera.add_argument('--environment-scene')
    camera.add_argument('--radius',type=float,help='rig clearance radius in meters for a diagnostic comparison')
    camera.add_argument('--out',required=True);camera.add_argument('--blender')
    camera.set_defaults(func=camera_path.command)
    talking=sub.add_parser('lint-dialogue-camera',help='measure speaking faces against the actual Blender camera by frame')
    talking.add_argument('plan');talking.add_argument('--out',required=True);talking.add_argument('--blender')
    talking.set_defaults(func=dialogue_camera.command)
    set_check=sub.add_parser('lint-scene-geometry',help='verify required Blender set pieces and spatial relationships')
    set_check.add_argument('plan');set_check.add_argument('--out',required=True);set_check.add_argument('--blender')
    set_check.set_defaults(func=scene_geometry.command)
    scene_prompt=sub.add_parser('lint-scene-prompt',help='check exact prompt against reviewed shot frames and camera')
    scene_prompt.add_argument('plan');scene_prompt.add_argument('--out',required=True);scene_prompt.add_argument('--blender')
    scene_text=scene_prompt.add_mutually_exclusive_group()
    scene_text.add_argument('--prompt');scene_text.add_argument('--node-readback')
    scene_prompt.set_defaults(func=scene_prompt_lint.command)
    physical=sub.add_parser('lint-physical-blocking',help='check support changes, the actual preview and motion review')
    physical.add_argument('plan'); physical.add_argument('--prompt'); physical.add_argument('--node-readback')
    physical.add_argument('--out',required=True); physical.add_argument('--blender')
    physical.set_defaults(func=physical_review.command)
    ue=sub.add_parser('lint-ue-shot',help='sample a native Unreal Level Sequence and check measured contacts, clearance, motion and video durations')
    ue.add_argument('plan');ue.add_argument('--editor',help='path to UnrealEditor.exe for a fresh native run')
    ue.add_argument('--out',required=True);ue.set_defaults(func=ue_previs_lint.command)
    frames=sub.add_parser('physical-review-frames',help='extract the actual preview frames for action review')
    frames.add_argument('plan'); frames.add_argument('--first',required=True,type=int)
    frames.add_argument('--last',required=True,type=int); frames.add_argument('--out',required=True)
    frames.set_defaults(func=physical_review.frames_command)
    lesson=sub.add_parser('record-physical-lesson',help='remember an observed failure and its scoped review question')
    lesson.add_argument('case'); lesson.add_argument('--project',default='.')
    lesson.add_argument('--scope',choices=('project','user'),default='project')
    lesson.set_defaults(func=physical_review.lesson_command)
    join=sub.add_parser('lint-shot-join',help='measure the previous Blender tail and next opening on the same story frame')
    join.add_argument('join',help='shot join specification JSON');join.add_argument('--out',required=True)
    join.add_argument('--blender');join.set_defaults(func=shot_join.command)
    retire=sub.add_parser('lint-retirement',help='audit retained originals and retired Windows files')
    retire.add_argument('project');retire.add_argument('manifest');retire.add_argument('--recycle-bin');retire.add_argument('--out',required=True);retire.set_defaults(func=local_retirement.command)
    cleanup=sub.add_parser('lint-canvas',help='verify obsolete nodes and their unused inputs were removed from this project')
    cleanup.add_argument('manifest');cleanup.add_argument('--out',required=True)
    cleanup.add_argument('--project',required=True,help='current LibTV project UUID')
    cleanup.set_defaults(func=canvas_cleanup.command)
    viewer=sub.add_parser('frame-review',help='show every source frame in order and save actual display coverage')
    viewer.add_argument('file');viewer.add_argument('--out',required=True);viewer.add_argument('--session')
    viewer.add_argument('--port',type=int,default=0);viewer.set_defaults(func=frame_review.command)
    listing=sub.add_parser('lint-rules',help='list every production rule, scope, evidence type and source')
    listing.add_argument('--markdown',action='store_true');listing.add_argument('--out');listing.set_defaults(func=production_lint.command)
    audit=sub.add_parser('lint-stage',help='evaluate individual production rules against evidence')
    audit.add_argument('context');audit.add_argument('--stage',required=True,choices=['plan','return','assemble','deliver'])
    audit.add_argument('--out',required=True);audit.set_defaults(func=production_lint.command)
    a=sub.add_parser('inventory');a.add_argument('--root',default='E:/World');a.add_argument('--out',required=True);a.set_defaults(func=inventory)
    a=sub.add_parser('physics-init');a.add_argument('project');a.add_argument('--character',required=True);a.set_defaults(func=lambda a: print(character_physics.init_character(a.project, identifier(a.character))))
    a=sub.add_parser('package');a.add_argument('plan');a.add_argument('--out',required=True);a.add_argument('--capabilities');a.add_argument('--for-generation',action='store_true');a.set_defaults(func=package)
    a=sub.add_parser('returned');a.add_argument('project');a.add_argument('--file',required=True);a.add_argument('--shot',required=True);a.add_argument('--take',required=True);a.add_argument('--ffmpeg');a.add_argument('--generation-id');a.add_argument('--provider',choices=('KlingAI','LibTV'));a.set_defaults(func=returned)
    a=sub.add_parser('assemble');a.add_argument('plan');a.add_argument('--out',required=True);a.add_argument('--ffmpeg');a.set_defaults(func=assemble)
    a=sub.add_parser('new-kling-trace');a.set_defaults(func=new_kling_trace)
    a=sub.add_parser('record-kling');a.add_argument('project');a.add_argument('--shot',required=True);a.add_argument('--take',required=True)
    a.add_argument('--trace-id',required=True);a.add_argument('--tool',choices=sorted(kling_adapter.VIDEO_TOOLS),required=True)
    a.add_argument('--model',required=True);a.add_argument('--status',required=True);a.add_argument('--credits-consumed',type=float)
    group=a.add_mutually_exclusive_group(required=True);group.add_argument('--generation-id');group.add_argument('--unknown-outcome',action='store_true')
    a.set_defaults(func=record_kling)
    args=p.parse_args()
    try:
        args.func(args)
    except (ValueError,KeyError,OSError,subprocess.CalledProcessError) as exc:
        p.exit(1,f'ERROR: {exc}\n')

if __name__=='__main__':
    main()
