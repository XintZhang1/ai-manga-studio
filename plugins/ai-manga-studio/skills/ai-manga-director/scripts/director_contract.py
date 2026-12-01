"""Local director contract checks. Separate from physics acceptance and cloud authorization."""
import hashlib
import json
import math
from pathlib import Path

DEFAULT_MODEL = 'kling-video-v4_0'
SEEDANCE_SAMPLE_MODEL = 'star-video2.5-draft'
GLOBAL_FIELDS = ('purpose', 'setting', 'spatial_layout', 'camera', 'lighting',
                 'style', 'identity_preservation', 'motion_adaptation')
CARD_FIELDS = ('objective', 'emotion', 'trigger', 'face', 'gaze_body',
               'breath_rhythm', 'end_state', 'avoid')
CHARACTER_STATE_FIELDS = ('position', 'facing', 'pose', 'support', 'gaze', 'expression')
PROP_STATE_FIELDS = ('count', 'owner', 'hand', 'other_hand')
IDENTITY_KINDS = {'original_character_image', 'approved_character_image', 'identity_derivative'}
IDENTITY_OPERATIONS = {'crop', 'resize', 'format_conversion'}


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def project_context(base):
    if base is None:
        return {}, None
    base = Path(base).resolve()
    for folder in [base, *base.parents]:
        path = folder / 'project.json'
        if path.is_file():
            return json.loads(path.read_text(encoding='utf-8-sig')), folder
    return {}, None


def generation_resolution(model):
    """Return the required output size for the generation model."""
    return '1080p' if model == 'magi-2' else '720p'


def sample_policy_issues(plan, project):
    """Validate the user's output size across sample and formal generation."""
    if plan.get('platform') not in {'LibTV', 'KlingAI'}:
        return []
    resolution = plan.get('resolution') or plan.get('generation', {}).get('arguments', {}).get('resolution')
    model = plan.get('model')
    expected = generation_resolution(model)
    if model == SEEDANCE_SAMPLE_MODEL or resolution != expected:
        return [f'New video generation requires a {expected}-capable model and resolution={expected}.']
    return []


def inspect(plan, base=None, entries=None, require=False):
    """Verify declared sources and timed direction; never certify artistic quality or physics."""
    result = {'version': 1, 'applicable': plan.get('platform') == 'KlingAI' or bool(plan.get('director_contract')),
              'ready': True, 'blockers': [], 'verified_identity_sources': [],
              'scope': 'Model lock, source identity, director content and state continuity only; physics and live provider review are separate.'}
    if not result['applicable']:
        return result
    issues = result['blockers']
    base = Path(base).resolve() if base is not None else Path.cwd()
    try:
        project, project_root = project_context(base)
    except (OSError, ValueError) as exc:
        project, project_root = {}, None
        issues.append(f'Cannot inspect project policy: {exc}')
    issues.extend(sample_policy_issues(plan, project))
    supplied_policy = plan.get('model_policy')
    is_kling = plan.get('platform') == 'KlingAI'
    default_model = DEFAULT_MODEL if is_kling else plan.get('model')
    policy = project.get('model_policy', supplied_policy or
                         {'required_model': default_model, 'allow_fallback': False})
    if not isinstance(policy, dict):
        policy = {}
    required_model = policy.get('required_model')
    if not isinstance(required_model, str) or not required_model or (is_kling and not required_model.startswith('kling-video-')) or policy.get('allow_fallback') is not False:
        issues.append('model_policy must pin a canonical required_model with allow_fallback=false.')
    if project.get('model_policy') and supplied_policy is not None and (
            not isinstance(supplied_policy, dict) or
            any(supplied_policy.get(key) != policy.get(key) for key in ('required_model', 'allow_fallback'))):
        issues.append('Shot model_policy cannot override the project model lock; record an explicit user model change in the project first.')
    if plan.get('model') != required_model:
        issues.append(f"Selected model {plan.get('model')} violates required model {required_model}; never downgrade for a tool feature.")
    result['model_policy'] = policy
    result['policy_source'] = str(project_root / 'project.json') if project_root else 'shot_or_default'

    contract = plan.get('director_contract', {})
    if not isinstance(contract, dict):
        contract = {}
    if contract.get('version') != 1 or contract.get('profile') != 'reference_performance':
        issues.append('director_contract requires version=1 and profile=reference_performance.')

    def text(value, label):
        if not isinstance(value, str) or not value.strip():
            issues.append(f'Missing concrete {label}.')

    global_card = contract.get('global', {})
    if not isinstance(global_card, dict):
        global_card = {}
    for key in GLOBAL_FIELDS:
        text(global_card.get(key), f'director_contract.global.{key}')

    source_roles = contract.get('reference_roles', {})
    if not isinstance(source_roles, dict):
        source_roles = {}
    refs = plan.get('references', [])
    if not isinstance(refs, list):
        refs = []
    refs_by_id = {r['id']: r for r in refs if isinstance(r, dict) and 'id' in r}
    entry_by_id = {r['id']: r for r in entries or []}
    if set(source_roles) != set(refs_by_id):
        issues.append('director_contract.reference_roles must assign every reference exactly once.')
    identity_map = plan.get('identity_map', {})
    if not isinstance(identity_map, dict):
        identity_map = {}
        issues.append('identity_map must map each character to original identity references.')
    native_frame = plan.get('native_first_frame')
    text_cast = {}
    if native_frame is not None:
        frame = native_frame if isinstance(native_frame, dict) else {}
        reference_id = frame.get('reference')
        endpoint = refs_by_id.get(reference_id, {}) if isinstance(reference_id, str) else {}
        provenance = endpoint.get('provenance')
        casting = frame.get('text_cast')
        if (frame.get('intent') != 'generate' or frame.get('role') != 'startFrameNode'
                or plan.get('input_mode') != 'generate' or len(refs) != 1 or identity_map
                or endpoint.get('kind') != 'image' or endpoint.get('role') != 'continuity'
                or not isinstance(provenance, dict) or provenance.get('kind') != 'return_endpoint'
                or not frame.get('node') or frame['node'] != endpoint.get('node')
                or not isinstance(casting, dict) or not casting or any(
                    not isinstance(cid, str) or not cid.strip() or not isinstance(name, str) or not name.strip()
                    for cid, name in casting.items())):
            issues.append('native_first_frame requires one original endpoint in startFrameNode and a named text cast.')
        else:
            text_cast = casting
    character_ids = set(identity_map) | set(text_cast)
    sources = project.get('identity_sources', plan.get('identity_sources', {}))
    if not isinstance(sources, dict):
        sources = {}
    source_base = project_root if 'identity_sources' in project and project_root else base
    registered = {}
    hashes = {}

    def verified_path(value, expected, label, relative_base):
        try:
            if not isinstance(value, str) or not value.strip():
                raise ValueError('missing source path')
            path = (relative_base / value).resolve(strict=True)
            if not path.is_file():
                raise ValueError('source is not a file')
            if not isinstance(expected, str) or len(expected) != 64:
                raise ValueError('missing SHA-256')
            key = str(path)
            if key not in hashes:
                hashes[key] = digest(path)
            if hashes[key] != expected.lower():
                raise ValueError('file differs from recorded SHA-256')
            return path
        except (OSError, ValueError) as exc:
            issues.append(f'{label}: {exc}')
            return None

    for cid, rids in identity_map.items():
        registered[cid] = set()
        originals = sources.get(cid)
        if not isinstance(originals, list) or not originals:
            issues.append(f'{cid}: register confirmed original pictures in identity_sources before preparing generation.')
            originals = []
        for source in originals:
            if not isinstance(source, dict):
                issues.append(f'{cid}: identity_sources entries need path and sha256.')
                continue
            path = verified_path(source.get('path'), source.get('sha256'), f'{cid} identity source', source_base)
            if path and path.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp'}:
                issues.append(f'{cid}: identity source must be an original image.')
            elif path:
                registered[cid].add(str(path))
                result['verified_identity_sources'].append({'character_id': cid, 'path': str(path), 'sha256': hashes[str(path)]})
        if not isinstance(rids, list) or not rids:
            issues.append(f'{cid}: identity_map needs original image references.')
            continue
        for rid in rids:
            ref = refs_by_id.get(rid, {})
            provenance = ref.get('provenance', {})
            if not isinstance(provenance, dict):
                provenance = {}
            if ref.get('role') != 'identity' or not isinstance(provenance.get('kind'), str) or provenance['kind'] not in IDENTITY_KINDS:
                issues.append(f'{cid}/{rid}: identity_map only accepts identity references traced to original character images; Blender renders and motion cannot define identity.')
                continue
            original = verified_path(provenance.get('source_path'), provenance.get('source_sha256'), f'{rid} original provenance', base)
            if original and str(original) not in registered[cid]:
                issues.append(f'{cid}/{rid}: provenance is not a registered original identity source.')
            entry = entry_by_id.get(rid, {})
            ref_path = entry.get('source', ref.get('path'))
            try:
                ref_path = (base / ref_path).resolve(strict=True)
                if ref_path.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp'}:
                    issues.append(f'{rid}: identity reference is not an image.')
                operations = provenance.get('operations')
                if provenance.get('kind') in {'original_character_image', 'approved_character_image'}:
                    if original != ref_path or operations != []:
                        issues.append(f'{rid}: direct original identity must use the registered original file and operations=[].')
                elif not isinstance(operations, list) or not operations or any(not isinstance(x, str) or x not in IDENTITY_OPERATIONS for x in operations) or original == ref_path:
                    issues.append(f'{rid}: identity_derivative requires a different upload file and only recorded crop/resize/format_conversion operations.')
            except (OSError, TypeError, ValueError) as exc:
                issues.append(f'{rid}: cannot inspect identity upload file: {exc}')

    mapped_ids = {rid for ids in identity_map.values() if isinstance(ids, list) for rid in ids}
    for rid, ref in refs_by_id.items():
        role = source_roles.get(rid, {})
        if not isinstance(role, dict):
            role = {}
        for key in ('provides', 'excludes'):
            if not isinstance(role.get(key), list) or not role[key] or any(not isinstance(x, str) or not x.strip() for x in role[key]):
                issues.append(f'{rid}: reference_roles.{key} must name concrete source responsibilities.')
        provides = role.get('provides') if isinstance(role.get('provides'), list) else []
        excludes = role.get('excludes') if isinstance(role.get('excludes'), list) else []
        if all(isinstance(x, str) for x in provides + excludes) and set(provides) & set(excludes):
            issues.append(f'{rid}: source responsibilities cannot both provide and exclude the same attribute.')
        if ref.get('role') == 'identity':
            if rid not in mapped_ids or 'identity' not in provides:
                issues.append(f'{rid}: identity reference must be mapped to a character and explicitly provide identity.')
        elif 'identity' in provides:
            issues.append(f'{rid}: a non-identity reference cannot supply target identity.')
        provenance = ref.get('provenance', {})
        if not isinstance(provenance, dict):
            provenance = {}
        kind = provenance.get('kind') if isinstance(provenance.get('kind'), str) else ''
        if kind == 'blender_spatial':
            if ref.get('role') != 'layout':
                issues.append(f'{rid}: approximate Blender footage needs role=layout, not authoritative motion.')
            if not {'positioning', 'approximate_effects'} <= set(provides) or not {'identity', 'motion', 'prop_grip'} <= set(excludes):
                issues.append(f'{rid}: Blender spatial reference only supplies positioning/approximate effects and excludes identity/motion/prop_grip.')
            verified_path(provenance.get('source_path'), provenance.get('source_sha256'), f'{rid} spatial provenance', base)
        elif kind == 'libtv_depth_motion':
            if (ref.get('role') != 'motion_aux' or 'pose_depth' not in provides
                    or not {'identity', 'environment', 'timing', 'prop_grip'} <= set(excludes)):
                issues.append(f'{rid}: depth supplies auxiliary pose and depth cues only.')
            primary_id = provenance.get('motion_reference_id')
            primary = refs_by_id.get(primary_id, {}) if isinstance(primary_id, str) else {}
            source = primary.get('provenance', {})
            if (primary.get('role') != 'motion' or not isinstance(source, dict) or source.get('kind') != 'motion_video'
                    or any(provenance.get(key) != source.get(key) for key in ('source_path', 'source_sha256'))):
                issues.append(f'{rid}: depth must trace to the same original choreography as its primary reference.')
            media = ref.get('media', {})
            primary_media = primary.get('media', {})
            if (not isinstance(media, dict) or not isinstance(primary_media, dict)
                    or not media.get('source_range_frames') or media.get('has_audio') is not False
                    or media['source_range_frames'] != primary_media.get('source_range_frames')):
                issues.append(f'{rid}: bind a silent depth clip aligned to the primary source frame range.')
            if not all(isinstance(provenance.get(key), str) and provenance[key].strip()
                       for key in ('depth_project_id', 'depth_node_id', 'depth_resource_id')):
                issues.append(f'{rid}: record the actual LibTV depth result and its resource.')
            verified_path(provenance.get('depth_path'), provenance.get('depth_sha256'), f'{rid} depth result', base)
            verified_path(ref.get('path'), ref.get('sha256'), f'{rid} aligned depth clip', base)
        elif kind == 'blender_route_map':
            # A top-down PNG is spatial evidence, even when it comes from an animated Blender scene.
            image = verified_path(ref.get('path'), ref.get('sha256'), f'{rid} static route map', base)
            source = verified_path(provenance.get('source_path'), provenance.get('source_sha256'),
                                   f'{rid} route map source', base)
            if (ref.get('role') != 'layout' or not image or image.suffix.lower() != '.png'
                    or not source or source.suffix.lower() != '.blend'):
                issues.append(f'{rid}: a Blender route map must bind a static layout PNG and its native scene.')
        elif ref.get('role') == 'motion' or kind.startswith('blender'):
            if ref.get('role') != 'motion' or provenance.get('kind') not in {'blender_motion', 'motion_video'}:
                issues.append(f'{rid}: Blender reference footage must have role=motion and explicit motion provenance.')
            if 'motion' not in provides or 'identity' not in excludes:
                issues.append(f'{rid}: motion supplies behavior and must explicitly exclude identity.')
            verified_path(provenance.get('source_path'), provenance.get('source_sha256'), f'{rid} motion provenance', base)

    # A project can select original choreography with or without Blender staging.
    # This is a scoped production choice, not a requirement for unrelated films.
    dance_policy = project.get('dance_reference_policy', plan.get('dance_reference_policy'))
    workflow = project.get('character_workflow') or plan.get('character_workflow')
    if workflow == 'modeled_reference_v1' and len(identity_map) == 1:
        if not any(r.get('provenance', {}).get('kind') in {'blender_spatial', 'blender_motion'}
                   and entry_by_id.get(r['id'], {}).get('kind') == 'video' for r in refs_by_id.values()):
            issues.append('Modeled single-character production needs a Blender preview video.')
        if isinstance(dance_policy, dict) and dance_policy.get('mode') != 'source_motion_blender_spatial':
            issues.append('Modeled dance needs the source dance and Blender spatial preview.')
    if dance_policy is not None:
        if not isinstance(dance_policy, dict) or dance_policy.get('mode') not in {'source_motion_blender_spatial', 'source_motion_only'}:
            issues.append('Unknown dance_reference_policy; explicitly select the reference authority.')
        else:
            if plan.get('dance_reference_policy') != dance_policy:
                issues.append('Shot must retain the current project dance_reference_policy.')
            motion_id = dance_policy.get('motion_reference_id')
            dual = dance_policy.get('mode') == 'source_motion_blender_spatial'
            spatial_id = dance_policy.get('spatial_reference_id')
            motion = refs_by_id.get(motion_id, {})
            spatial = refs_by_id.get(spatial_id, {})
            if dual and (not motion or not spatial or motion_id == spatial_id):
                issues.append('Dual reference dance requires distinct original choreography and Blender spatial videos.')
            if motion.get('role') != 'motion' or motion.get('provenance', {}).get('kind') != 'motion_video':
                issues.append('Original choreography, not a Blender render, must be the authoritative motion video.')
            if dual and (spatial.get('role') != 'layout' or spatial.get('provenance', {}).get('kind') != 'blender_spatial'):
                issues.append('Blender must remain a spatial/approximate-effects reference in this production.')
            if not dual:
                if spatial_id or any(str(r.get('provenance', {}).get('kind', '')).startswith('blender') for r in refs):
                    issues.append('Source-only comparison cannot retain a Blender video or spatial_reference_id.')
                text(dance_policy.get('user_decision'), 'source-only user_decision')
            if not {'motion', 'timing', 'prop_grip'} <= set(source_roles.get(motion_id, {}).get('provides', [])):
                issues.append('Original choreography must explicitly control motion, timing and prop grip.')
            source = dance_policy.get('motion_source', {})
            registered_motion = verified_path(source.get('path'), source.get('sha256'), 'Original choreography source', project_root or base)
            actual = motion.get('provenance', {})
            actual_motion = verified_path(actual.get('source_path'), actual.get('source_sha256'), 'Motion video source', base)
            if registered_motion != actual_motion:
                issues.append('Motion reference must derive from the registered original dance video.')
            a, b = motion.get('media', {}), spatial.get('media', {})
            if not a.get('source_range_frames') or (dual and any(a.get(k) != b.get(k) for k in ('source_range_frames', 'fps', 'frame_count'))):
                issues.append('Original and Blender clips must cover the same source frame range, frame count and fps.')
            audio_policy = plan.get('reference_audio', {})
            silent_picture = audio_policy.get('mode') == 'silent_picture_reference'
            if silent_picture:
                text(audio_policy.get('reason'), 'Silent picture reference reason')
                final_audio = audio_policy.get('final_audio_source', {})
                final_audio_path = verified_path(final_audio.get('path'), final_audio.get('sha256'), 'Final original audio source', project_root or base)
                if a.get('has_audio') is not False or final_audio_path != registered_motion:
                    issues.append('Silent picture references must declare no audio and retain the registered original source for final audio.')
            elif a.get('has_audio') is not True:
                issues.append('Keep source audio on the original dance reference, or explicitly declare silent_picture_reference and its final audio source.')
            if dual and b.get('has_audio') is not False:
                issues.append('Blender spatial video must be silent.')
            bounds = dance_policy.get('output_duration_range_seconds', [])
            try:
                if len(bounds) != 2 or not float(bounds[0]) <= float(plan.get('duration_seconds', 0)) <= float(bounds[1]):
                    raise ValueError()
            except (TypeError, ValueError):
                issues.append('Shot duration must obey the user-selected short-shot duration range.')
            cuts = plan.get('cut_contract', {})
            for key in ('scene_id', 'camera_id', 'entry_cut', 'exit_cut'):
                text(cuts.get(key), f'cut_contract.{key}')
            result['dance_reference_policy'] = dance_policy

    # Opt-in scene identity contract: a written palace name is not a shared scene asset.
    scene = project.get('scene_policy', plan.get('scene_policy'))
    if scene is not None:
        if isinstance(scene, dict) and scene.get('mode') == 'source_video':
            text(scene.get('user_decision'), 'source-video setting user_decision')
            ref = refs_by_id.get(scene.get('reference_id'), {})
            source = scene.get('source', {})
            registered_scene = verified_path(source.get('path'), source.get('sha256'), 'Source setting', project_root or base)
            provenance = ref.get('provenance', {})
            actual_scene = verified_path(provenance.get('source_path'), provenance.get('source_sha256'), 'Setting reference', base)
            if not registered_scene or actual_scene != registered_scene or provenance.get('kind') != 'motion_video':
                issues.append('Source-video setting must bind the registered motion video.')
            if 'environment' not in source_roles.get(scene.get('reference_id'), {}).get('provides', []):
                issues.append('Assign environment authority to the source-video reference.')
            if plan.get('scene_policy') != scene:
                issues.append('Shot must retain the project scene_policy.')
            result['scene_policy'] = scene
        elif not isinstance(scene, dict) or scene.get('mode') != 'locked_master':
            issues.append('scene_policy requires mode=locked_master.')
        else:
            if plan.get('scene_policy') != scene:
                issues.append('Shot must retain the project scene_policy.')
            rid = scene.get('reference_id')
            ref = refs_by_id.get(rid, {})
            source = scene.get('source', {})
            registered_scene = verified_path(source.get('path'), source.get('sha256'), 'Locked scene master', project_root or base)
            actual_scene = verified_path(ref.get('path'), source.get('sha256'), 'Scene reference input', base)
            if ref.get('role') != 'layout' or ref.get('provenance', {}).get('kind') != 'scene_image':
                issues.append('Locked scene needs a distinct layout image with provenance.kind=scene_image.')
            if not registered_scene or actual_scene != registered_scene:
                issues.append('Scene reference must bind the recorded master image itself.')
            roles = source_roles.get(rid, {})
            if 'environment' not in roles.get('provides', []) or not {'identity', 'motion'} <= set(roles.get('excludes', [])):
                issues.append('Scene image controls environment and excludes actor identity and motion.')
            if not isinstance(scene.get('invariants'), list) or not scene['invariants']:
                issues.append('Locked scene needs concrete architectural and lighting invariants.')
            else:
                for invariant in scene['invariants']:
                    text(invariant, 'scene invariant')
            if plan.get('cut_contract', {}).get('scene_id') != scene.get('scene_id') or not scene.get('scene_id'):
                issues.append('Cut contract must retain the locked scene_id.')
            result['scene_policy'] = scene

    props = contract.get('props')
    if not isinstance(props, list):
        issues.append('director_contract.props must explicitly list props, or [] when none are present.')
        props = []
    prop_by_id = {}
    for prop in props:
        if not isinstance(prop, dict) or not isinstance(prop.get('id'), str) or not prop['id'] or prop['id'] in prop_by_id:
            issues.append('Each prop needs a unique id.')
            continue
        prop_by_id[prop['id']] = prop
        if type(prop.get('count')) is not int or prop['count'] < 1 or not isinstance(prop.get('owner'), str) or prop['owner'] not in character_ids:
            issues.append(f"{prop['id']}: prop count and owning character must be explicit.")
        for key in ('hand', 'other_hand', 'continuity'):
            text(prop.get(key), f"prop {prop['id']}.{key}")

    def check_state(state, label):
        if not isinstance(state, dict) or not isinstance(state.get('characters'), dict) or not isinstance(state.get('props'), dict):
            issues.append(f'{label} needs characters and props objects.')
            return
        if set(state['characters']) != character_ids:
            issues.append(f'{label}.characters must cover the declared cast exactly.')
        for cid, value in state['characters'].items():
            value = value if isinstance(value, dict) else {}
            for key in CHARACTER_STATE_FIELDS:
                text(value.get(key), f'{label}.{cid}.{key}')
        if set(state['props']) != set(prop_by_id):
            issues.append(f'{label}.props must cover the prop inventory exactly; no duplicate or untracked prop.')
        for pid, prop in prop_by_id.items():
            value = state['props'].get(pid)
            if not isinstance(value, dict) or type(value.get('count')) is not int or any(value.get(key) != prop.get(key) for key in PROP_STATE_FIELDS):
                issues.append(f'{label}.{pid} violates prop count/owner/hand/free-hand continuity.')

    cursor, previous = 0.0, None
    segments = plan.get('segments', [])
    if not isinstance(segments, list) or not segments:
        segments = []
        issues.append('A concrete timed performance is required in segments.')
    try:
        duration = float(plan.get('duration_seconds', 0))
    except (ValueError, TypeError):
        duration = 0
    for index, segment in enumerate(segments, 1):
        if not isinstance(segment, dict):
            issues.append(f'Segment {index} must be a director card.')
            continue
        try:
            start, end = float(segment['start']), float(segment['end'])
            if not all(math.isfinite(x) for x in (start, end, duration)) or abs(start-cursor) > .001 or not start < end <= duration:
                issues.append(f'Segment {index}: timeline must continuously cover 0 to duration without overlaps or gaps.')
            cursor = end
        except (KeyError, TypeError, ValueError):
            issues.append(f'Segment {index}: numeric start/end required.')
        for key in ('camera', 'action', 'performance', 'sound'):
            text(segment.get(key), f'segment {index}.{key}')
        card = segment.get('performance_card', {})
        if not isinstance(card, dict):
            card = {}
        for key in CARD_FIELDS:
            text(card.get(key), f'segment {index}.performance_card.{key}')
        check_state(segment.get('entry_state'), f'segment {index}.entry_state')
        check_state(segment.get('exit_state'), f'segment {index}.exit_state')
        if previous is not None and previous != segment.get('entry_state'):
            issues.append(f'Segment {index}: entry_state must equal the preceding exit_state; resolve the boundary before generation.')
        previous = segment.get('exit_state')
    if not math.isfinite(duration) or duration <= 0 or abs(cursor-duration) > .001:
        issues.append('Director timeline does not cover the full requested duration.')
    result['ready'] = not issues
    if require and issues:
        raise ValueError('Director contract blocked:\n- ' + '\n- '.join(issues))
    return result


def prop_text(prop, label):
    """Render prop constraints without exposing repeated machine field names."""
    hands = {'right': '右手', 'left': '左手', 'both': '双手', 'none': '不持握'}
    free_hands = {'right': '左手', 'left': '右手'}
    free_states = {'empty': '空手', 'holding': '持物', 'not_applicable': '不适用',
                   'source_assist_only': '不持第二件道具，仅在原舞明确接触时辅助触扇、收展'}
    opening_states = {'closed': '合拢', 'open': '展开', 'opening': '正在展开',
                      'closing': '正在收拢', 'partially_open': '部分展开', 'half_open': '半开'}
    hand = prop.get('hand', '[待补充]')
    if hand == 'none':
        description = f"{label}：共{prop.get('count', '[待补充]')}件，所在或归属为{prop.get('owner', '[待补充]')}。"
        if prop.get('opening'):
            description += '开合为' + opening_states.get(prop['opening'], prop['opening']) + '。'
        return description + prop.get('continuity', '')
    text = (f"{label}：共{prop.get('count', '[待补充]')}件，由{prop.get('owner', '[待补充]')}"
            f"的{hands.get(hand, hand)}持握；{free_hands.get(hand, '另一只手')}保持"
            f"{free_states.get(prop.get('other_hand'), prop.get('other_hand', '[待补充]'))}")
    if 'opening' in prop:
        text += '；开合为' + str(opening_states.get(prop['opening'], prop['opening']))
    if prop.get('continuity'):
        text += '。连续要求：' + prop['continuity']
    return text + '。'


def state_text(state):
    if not isinstance(state, dict):
        return '[待补充]'
    labels = {'position': '位置', 'facing': '朝向', 'pose': '姿态', 'support': '支撑',
              'gaze': '视线', 'expression': '表情'}
    parts = []
    for cid, character in state.get('characters', {}).items():
        parts.append('人物' + cid + '：' + '；'.join(labels.get(k, k) + '为' + str(v)
                                                   for k, v in character.items()) + '。')
    for pid, prop in state.get('props', {}).items():
        parts.append(prop_text(prop, '道具' + pid))
    return '\n'.join(parts) or '[待补充]'


def render_prompt(plan, base=None):
    """Include all three direction layers and exact boundary states in the actual prompt."""
    if "ue_generation_direction" in plan:
        from ue_previs_lint import render_direction
        return render_direction(plan,base or Path.cwd())
    import film_routes
    import previs_direction
    if previs_direction.selected(plan):
        from proxy_prompt import first_actor_cues, load_geometry
        cues = first_actor_cues(plan, load_geometry(plan, Path(base))) if base is not None else ()
        return previs_direction.render(plan, cues)
    from white_model_contract import uses_on_camera
    focused = uses_on_camera(plan)
    contract = plan.get('director_contract', {})
    if not isinstance(contract, dict):
        contract = {}
    global_card = contract.get('global', {})
    global_card = global_card if isinstance(global_card, dict) else {}
    source_roles = contract.get('reference_roles', {})
    source_roles = source_roles if isinstance(source_roles, dict) else {}
    labels = {'purpose': '生成目的', 'setting': '场景', 'spatial_layout': '空间关系',
              'camera': '摄影基线', 'lighting': '光线', 'style': '画面风格',
              'identity_preservation': '原始人物身份', 'motion_adaptation': '动态转移',
              'objective': '表演目的', 'emotion': '情绪推进', 'trigger': '节拍与触发',
              'face': '面部起势/峰值/收束', 'gaze_body': '视线/身体/支撑',
              'breath_rhythm': '呼吸与节奏', 'end_state': '表演落点', 'avoid': '禁止反应'}
    lines = [f"{plan['duration_seconds']} 秒，{plan['ratio']}，{plan['global_look']}", '', '【全局导演层】']
    lines += [f'{labels[k]}：{global_card.get(k, "[待补充]")}' for k in GLOBAL_FIELDS]
    lines += ['', '【素材职责与身份映射】']
    if plan.get("film_layout"):
        from film_layout import PROXY_ROLE, SCENERY_ROLE, describes_proxy_role
        if not describes_proxy_role(global_card.get('motion_adaptation','')):
            lines.append(PROXY_ROLE)
        lines.append(SCENERY_ROLE)
        if contract.get('scene_rendering'):
            lines.append(contract['scene_rendering'])
    for ref in plan['references']:
        role = source_roles.get(ref['id'], {})
        role = role if isinstance(role, dict) else {}
        if focused:
            sources = "、".join(role.get("provides", []))
            excludes = "、".join(role.get("excludes", []))
            line = f'【{ref["id"]}】{ref["purpose"]}'
            if sources:
                line += f' 取用{sources}。'
            if excludes:
                line += f' 不取用{excludes}。'
            lines.append(line)
        else:
            lines.append(f'【{ref["id"]}】：{ref["purpose"]}；提供：{", ".join(role.get("provides", []))}；不得提供：{", ".join(role.get("excludes", []))}。')
        if not film_routes.applies(plan) and contract.get('blocking_authority', {}).get('reference') == ref['id']:
            from production_lint import direction_line
            lines[-1] += ' ' + direction_line(plan, ref['id'])
        provenance = ref.get('provenance', {})
        if isinstance(provenance, dict) and provenance.get('kind') == 'libtv_depth_motion':
            primary = provenance.get('motion_reference_id') or '待绑定原舞'
            lines.append(f'【{ref["id"]}】与【{primary}】在同一原片区间对齐。仅用深度画面补充姿态、重心与空间层次，节拍和扇柄接触以原舞为准。成片使用角色原图的外貌与服装。')
    lines += [f'{cid} = ' + ', '.join('【'+rid+'】' for rid in rids) for cid, rids in plan['identity_map'].items()]
    native_frame = plan.get('native_first_frame')
    text_cast = native_frame.get('text_cast') if isinstance(native_frame, dict) else None
    if isinstance(text_cast, dict):
        lines += [f'{cid} = {name}' for cid, name in text_cast.items()]
    white_model = contract.get('white_model')
    white_beats = {}
    if white_model is not None:
        import re
        from white_model_contract import compile_white_model_contract
        compiled = compile_white_model_contract(white_model)
        rate = plan.get('fps', 24)
        for key, beat in compiled['beat_text'].items():
            window = re.fullmatch(r'F(\d+)(?:\s*[-–—]\s*F?(\d+))?', key)
            if not window:
                raise ValueError(f'白模节拍 {key!r} 需要零基帧号，如 F000–049。')
            first = int(window.group(1))
            last = int(window.group(2) or first)
            owners = [i for i, segment in enumerate(plan['segments'])
                      if round(segment['start'] * rate) <= first < round(segment['end'] * rate)]
            if len(owners) != 1 or not first <= last < round(plan['duration_seconds'] * rate):
                raise ValueError(f'白模节拍 {key!r} 超出镜头范围或起始帧未能归入唯一表演段。')
            white_beats.setdefault(owners[0], []).append((first, f'{key} {beat}'))
    if 'blocking_objects' in contract:
        from blocking_board import prompt_lines
        lines.extend(prompt_lines(contract['blocking_objects'], white_model=white_model))
    elif white_model is not None:
        lines.extend(compiled['global_text'].splitlines())
    policy = plan.get('dance_reference_policy', {})
    if policy.get('mode') in {'source_motion_blender_spatial', 'source_motion_only'}:
        lines += ['', '【动作依据与冲突优先级】',
                  '【'+policy['motion_reference_id']+'】决定准确舞步、节拍、四肢轨迹、持物和真实接触。角色图定义演员身份与服装，场景职责由 scene_policy 指定。']
        if policy.get('mode') == 'source_motion_blender_spatial':
            lines += ['【'+policy['spatial_reference_id']+'】只辅助人物站位、占画幅和近似效果；其握持、关节碰撞、动作漂移或未验证物理不得覆盖原舞。']
        lines += ['原始人物图决定演员外观。若文字动作窗口与原舞存在差异，沿原舞真实时间，不延长停顿、不改速补齐。']
        cuts = plan.get('cut_contract', {})
        lines += ['【独立短镜头与剪辑切点】', '场景：'+cuts.get('scene_id', ''),
                  '机位：'+cuts.get('camera_id', ''), '入点：'+cuts.get('entry_cut', ''),
                  '出点：'+cuts.get('exit_cut', '')]
    scene = plan.get('scene_policy', {})
    if scene.get('mode') == 'source_video':
        lines += ['', '【原片场景】', '【'+scene['reference_id']+'】同时提供原片环境、光线和地面关系。']
    if scene.get('mode') == 'locked_master':
        lines += ['', '【统一场景母图】', '【'+scene['reference_id']+'】是场景 '+scene['scene_id']+' 的唯一外观母图；保持建筑结构与灯光关系，切机位只改变观看位置，不重新设计宫殿。']
        lines += ['场景不变量：'+x for x in scene.get('invariants', [])]
    lines += ['', '【空间基线】', plan['space_contract'], '', '【道具唯一性与持握】']
    for prop in contract.get('props', []):
        lines.append(prop_text(prop, prop.get('name', '道具' + prop['id'])))
    lines += ['', '【声音约定】', plan['audio_contract'], '', '【分时镜头与表演卡】']
    if film_routes.applies(plan):
        lines.extend(film_routes.prompt_lines(plan))
    previous_exit = None
    for segment_index, segment in enumerate(plan['segments']):
        card = segment.get('performance_card', {})
        card = card if isinstance(card, dict) else {}
        entry_text = ('承接上一段结束状态。' if previous_exit is not None and previous_exit == segment.get('entry_state')
                      else state_text(segment.get('entry_state')))
        lines += [f'{float(segment["start"]):g}–{float(segment["end"]):g}s',
                  '进入状态：' + entry_text,
                  f'摄影：{segment["camera"]}', f'动作路径：{segment["action"]}',
                  f'可见表演：{segment["performance"]}', f'声音：{segment["sound"]}']
        if focused:
            missing = [k for k in CARD_FIELDS if not isinstance(card.get(k), str) or not card[k].strip()]
            if missing:
                raise ValueError(f'第 {segment_index + 1} 拍缺导演原稿的表演维度 {missing}')
        else:
            lines += [f'{labels[k]}：{card.get(k, "[待补充]")}' for k in CARD_FIELDS]
        lines.extend(line for _, line in sorted(white_beats.get(segment_index, [])))
        from production_lint import choices, event_line
        rate = plan.get('fps', 24)
        for event in choices(plan):
            if round(segment['start'] * rate) <= event['first'] < round(segment['end'] * rate):
                lines.append(event_line(event))
        if segment.get('accessory_direction'):
            lines.append('配饰跟随：' + segment['accessory_direction'])
        exit_state = segment.get('exit_state')
        if contract.get('compact_intermediate_states') and segment is not plan['segments'][-1]:
            before = segment.get('entry_state', {})
            changed = {}
            for group, rows in exit_state.items():
                prior = before.get(group, {})
                changed[group] = {key: value for key, value in rows.items() if value != prior.get(key)}
                if group == 'characters':
                    changed[group] = {key: {attr: val for attr, val in value.items()
                                            if val != prior.get(key, {}).get(attr)}
                                      for key, value in changed[group].items()}
            delta = state_text(changed) if any(changed.values()) else '本拍保持进入状态。'
            lines.append('离开状态：其余人物与道具承前。' + delta)
        else:
            lines.append('离开状态：' + state_text(exit_state))
        previous_exit = segment.get('exit_state')
    lines += ['', '【结束衔接】', plan['end_state']]
    from frame_continuity import render_notes
    return render_notes(plan, '\n'.join(lines) + '\n', '【分时镜头与表演卡】')
