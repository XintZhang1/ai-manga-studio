"""Check observable claims in a previs-led acting manuscript against its real camera samples."""
import re

from director_contract import CARD_FIELDS
from proxy_prompt import substantive


class ActingError(ValueError):
    rule = "PROMPT.ACTING_EVIDENCE"


# Field names describe an observable channel. Evidence is an actual excerpt of this actor's
# submitted line, allowing a held pose, an ensemble exchange and a spoken beat to differ.
CHANNELS = {
    "gaze":r"看|视|眼|望|瞥|盯|凝|目光|注目|留意|扫过|look|gaze|glance|eyes",
    "expression":r"眉|眼|睑|嘴|唇|笑|泪|脸|颊|鼻翼|面容|brow|lid|lip|smil|cheek",
    "breath":r"吸|呼|气息|一口气|屏息|喘|喉|胸|breath|inhal|exhal",
    "posture":r"头|身|髋|肩|背|肘|膝|腰|腿|下巴|脚|倾|俯|仰|坐|蹲|挺|直起|lean|shoulder|posture|kneel|head",
    "gesture":r"手|臂|肩|背|脚|腕|指|肘|转|伸|收|抬|松|握|挪|摇|点头|前倾|hand|arm|fing|turn|reach|nod",
    "contact":r"贴|碰|抵|托|握|压|靠|抓|兜|碰到|擦|扶|按|捏|触|绳|hold|touch|press|grip|rest",
    "reaction":r"见|听|等|随|才|却|察觉|回应|听到|一愣|退|缩|放松|僵|松开|react|notice|flinch|answer",
    "voice":r"声|音|字|说|语|唇|嗓|咽|吐|噎|喊|话|voice|say|whisper|speak|syllable",
    "hold":r"留|停|仍|稳|继续|保持|贴|垂|悬|待|等|未动|hold|still|stay|remain",
    "weight":r"重量|重心|承|分量|受力|落|沉|压|箱|篮|托|摆|晃|weight|settle|sway|balance",
    "timing":r"拍|才|先|随后|再|等|刚|尚|最后|顿|渐|慢|停|继续|beat|pause|then|wait"}

FILLER = re.compile(r"^(?:眼神|动作|表情|神情|呼吸|表演|姿势|目光|节奏|脸部|身体|情绪|反应|人物|演员|保持|更加|很|自然|真实|丰富|细腻|到位|流畅|生动|有层次|微妙|平静|紧张|悲伤|高兴|正常|不变|克制|[，、。 ])+$")


def concrete_excerpt(value):
    return substantive(value) and not FILLER.fullmatch(value.strip())


def detail_rows(windows, rows):
    expected = {(w["first"],actor):line for w in windows for actor,line in w["actors"].items()}
    seen, signatures = set(), set()
    if not isinstance(rows, list):
        raise ActingError("请逐拍登记每一位发给模型的演员表演原句。")
    for row in rows:
        key = (row["first"], row["actor"])
        pieces = row.get("details")
        if key in seen or key not in expected or not isinstance(pieces,dict) or not set(pieces) <= CHANNELS.keys() or len(pieces)<2:
            raise ActingError(f"{key} 缺少该演员本拍两个不同的可见或可听表演细节。")
        words = list(pieces.values())
        if (not all(concrete_excerpt(w) and w in expected[key] and re.search(CHANNELS[k],w,re.I) for k,w in pieces.items())
                or any(a in b for i,a in enumerate(words) for j,b in enumerate(words) if i!=j)):
            raise ActingError(f"{key} 的表演细节须分别引用实际分时正文里的原句，不能用空泛情绪或重复片段代替。")
        signature = tuple(sorted(words))
        if signature in signatures:
            raise ActingError(f"{key} 与其他演员或其他拍照抄了同一组表演。")
        signatures.add(signature)
        seen.add(key)
    if seen != expected.keys():
        raise ActingError(f"分时实发的演员还有漏写表演细节的拍次：{sorted(expected.keys()-seen)}")
    return len(seen)


def verify(plan, geometry, *, required=False):
    white = plan['director_contract']['white_model']
    clips = white['performance_windows']
    proof = white.get('acting_evidence')
    if proof is None and not required:
        return None
    if not isinstance(proof, dict):
        raise ActingError("白模主导的正式镜头须登记表演依据 acting_evidence。")
    physical, visible, last, _ = geometry
    frames = round(plan['duration_seconds'] * plan['fps'])
    control = plan.get('frame_control') or {}
    if (control.get('total_frames') != frames or control.get('index_base') != 0 or
            control.get('fps',plan['fps']) != plan['fps'] or control.get('source_end_frame',last) != last or
            control.get('source_frames') != last + 1 or last not in {frames - 1, frames}):
        raise ActingError("表演时基、源帧数与实际白模尾帧不符。")
    cast = {m: row['owner'] for m,row in physical.items() if m in visible and row['role']=='actor'}
    actor_frames = {}
    for mesh, owner in cast.items():
        actor_frames.setdefault(owner,set()).update(visible[mesh])
    for seg in plan['segments']:
        start,end=(round(seg[k]*plan['fps']) for k in ('start','end'))
        if not any(any(start<=f<end for f in samples) for samples in actor_frames.values()):
            continue
        card = seg.get('performance_card') or {}
        if not all(substantive(card.get(k)) for k in CARD_FIELDS) or len({card[k].strip() for k in CARD_FIELDS}) != len(CARD_FIELDS):
            raise ActingError("逐拍表演卡需要分别说明目的、变化、触发、脸、目光与身体、呼吸、落点和克制的反应。")
    for a,b in zip(plan['segments'],plan['segments'][1:]):
        if not a.get('exit_state') or a['exit_state'] != b.get('entry_state'):
            raise ActingError("相邻表演段的人物或持物接续状态不同。")

    def actor_line(actor, frame, words=None):
        if type(frame) is not int or frame not in actor_frames.get(actor, ()):
            raise ActingError(f"{actor} 在 F{frame} 没有可见的演员轮廓。")
        win = next((w for w in clips if w['first']<=frame<=w['last']), {})
        line = win.get('actors',{}).get(actor, '')
        if not line or (words is not None and (not substantive(words) or words not in line)):
            raise ActingError(f"{actor} F{frame} 的表演依据与该拍实际演员正文不同。")
        return line

    detailed = detail_rows(clips, proof.get('actor_details'))
    typed = {(actor,int(f)) for w in clips for actor, text in w['actors'].items() for f in re.findall(r'F(\d+)',text)}
    bound = set()
    for event in proof.get('timed_objects',[]):
        actor, mesh, frame, kind = (event[k] for k in ('actor','mesh','frame','event'))
        line = actor_line(actor,frame,event['words'])
        stamp = re.search(rf'F0*{frame}(?!\d)((?:(?!F\d)[^。！？；;\n])*)',line)
        if not stamp or event['words'] not in stamp[1]:
            raise ActingError(f"{mesh} 的表演文字未绑定同一句的 F{frame}。")
        hits = visible.get(mesh,{})
        if (kind not in {'enter','leave','visible'} or frame not in hits or
                (kind=='enter' and frame-1 in hits) or (kind=='leave' and frame+1 in hits)):
            raise ActingError(f"{mesh} F{frame} 的可见性或出入画边界与实际几何不同。")
        if physical[mesh]['role'] != 'prop' and physical[mesh]['owner'] != actor:
            raise ActingError(f"{mesh} 的身体或演员所属与 {actor} 不符。")
        if physical[mesh]['role']=='prop':
            owner = physical[mesh]['owner']
            seg = next(seg for seg in plan['segments'] if round(seg['start']*plan['fps'])<=frame<round(seg['end']*plan['fps']))
            state = seg['entry_state'].get('props',{}).get(owner,{})
            entry = next(e for e in white['entries'] if e['id']==owner)
            declared = str(state.get('owner') or entry.get('controls',''))
            if not re.search(r'(?<![A-Za-z0-9_])'+re.escape(actor)+r'(?![A-Za-z0-9_])',declared):
                end = seg['exit_state'].get('props',{}).get(owner,{})
                transfers = plan.get('director_contract',{}).get('prop_transfers',[])
                matching = [x for x in transfers if x.get('prop')==owner and x.get('to')==actor and type(x.get('frame')) is int and x['frame']<=frame]
                if not matching or actor not in str(end.get('owner','')).split():
                    raise ActingError(f"{mesh} 未登记由 {actor} 持有。")
        bound.add((actor,frame))
    if typed != bound:
        raise ActingError(f"正文中逐帧指定的动作须对应演员或具体物件。缺失 {sorted(typed-bound)}，多出 {sorted(bound-typed)}")
    arcs = proof.get('beats')
    if not isinstance(arcs,list) or (bool(cast) and not arcs):
        raise ActingError("有可见演员的镜头须登记本镜关键表演的触发、动作和收束。")
    for beat in arcs:
        marks = [beat[k] for k in ('trigger','action','settle')]
        times = []
        for m in marks:
            actor_line(m['actor'],m['frame'],m['words'])
            times.append(m['frame'])
        if not times[0] <= times[1] <= times[2] or times[0] == times[2] or len({m['words'] for m in marks})!=3:
            raise ActingError("关键表演的触发、动作和收束须按实际可见时间顺序分开。")
    hold = proof.get('tail_hold')
    if hold is not None:
        n = hold['frames']
        if type(n) is not int or not 0<n<=frames or clips[-1]['first']!=frames-n or clips[-1]['last']!=frames-1:
            raise ActingError("镜尾留拍长度与实际送拍时间窗不符。")
        for actor,words in hold.get('actors',{}).items():
            actor_line(actor,frames-n,words)
            if not all(f in actor_frames[actor] for f in range(frames-n,last+1)):
                raise ActingError(f"{actor} 在镜尾留拍期间出画。")
    return {'status':'pass','local_cards':len(plan['segments']),'timed_objects':len(proof.get('timed_objects',[])),
            'actor_windows':detailed,'acting_beats':len(arcs),'held_frames':hold['frames'] if hold else 0,'source_frames':last+1}
