"""Prepare local Kling plans against a sanitized who_am_i snapshot. Never submits."""
import json
import math
import re
import director_contract
import asset_confirmation

VIDEO_TOOLS = {'text_to_video', 'image_to_video', 'omni_ref_video', 'motion_control'}
ROLES = {'start_frame', 'end_frame', 'keyframe', 'identity', 'style', 'layout',
         'motion', 'video', 'audio'}


def element_values(plan):
    value = plan.get('generation', {}).get('arguments', {}).get('elements')
    if value is None:
        return []
    if not isinstance(value, str):
        raise ValueError('Kling argument values must be strings, including elements JSON.')
    values = json.loads(value)
    if not isinstance(values, list) or any(not isinstance(x, dict) or not x.get('id') or not x.get('bindName') for x in values):
        raise ValueError('elements must be a JSON array of real id/bindName objects from element_get.')
    if len({str(x['id']) for x in values}) != len(values):
        raise ValueError('Duplicate Element ID')
    return values


def validate_draft(plan, refs):
    generation = plan.get('generation', {})
    if generation.get('tool', 'auto') not in VIDEO_TOOLS | {'auto'}:
        raise ValueError('Choose a Kling video tool or auto; image asset creation follows the Kling skill separately.')
    if generation.get('sound', 'unspecified') not in {'silent', 'generated', 'source', 'unspecified'}:
        raise ValueError('generation.sound must be silent/generated/source/unspecified')
    if generation.get('shot_mode', 'flexible') not in {'flexible', 'continuous_preferred', 'continuous_required'}:
        raise ValueError('generation.shot_mode must be flexible/continuous_preferred/continuous_required')
    for ref, path in refs:
        if ref.get('role') not in ROLES:
            raise ValueError(f"Give {ref['id']} an explicit Kling reference role.")
        if path.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.mp4', '.wav', '.mp3'}:
            raise ValueError(f'{path.name}: prepare a supported Kling upload format first; no silent conversion.')
    if generation.get('tool') == 'text_to_video' and (refs or element_values(plan)):
        raise ValueError('text_to_video cannot retain image/video references or Elements; select a compatible tool.')


def media_kind(slot):
    if slot in {'first_image', 'tail_image', 'image'} or slot.startswith(('image_', 'keyframe_')):
        return 'image'
    if slot == 'video' or slot.startswith('video_'):
        return 'video'
    if slot.startswith('audio_'):
        return 'audio'
    raise ValueError(f'Unrecognized slot role {slot}; review its live definition before extending this adapter.')


def token(slot):
    fixed = {'first_image': '首帧参考', 'tail_image': '尾帧参考', 'image': '主体图', 'video': '动作视频'}
    if slot in fixed:
        return fixed[slot]
    for prefix, label in [('image_', '图片'), ('video_', '视频'), ('audio_', '音频'), ('keyframe_', '关键帧')]:
        if slot.startswith(prefix):
            return label + slot[len(prefix):]
    return slot


def prepare(plan, entries, prompt, capabilities=None, base=None):
    """An executable API request still needs live checks, authorization and uploaded URLs."""
    gen = plan.get('generation', {})
    tool, model = gen.get('tool', 'auto'), plan.get('model', 'live')
    direction = director_contract.inspect(plan, base, entries, require=capabilities is not None)
    if direction['ready']:
        # The callable adapter must not accept a short replacement prompt that drops the checked cards.
        prompt = director_contract.render_prompt(plan, base)
    result = {'provider': 'KlingAI', 'tool': tool, 'model': model,
              'state': 'draft_requires_live_discovery', 'submitted': False,
              'director_contract': direction,
              'rationale': plan['intent'], 'input_bindings': [],
              'remaining_checks': ['Reuse the installed Kling AI skill and connection.',
                  'Inspect media, live input descriptions and combined limits; this helper is not a complete provider validator.',
                  'Resolve Elements with element_get; preserve exact IDs and resource types.',
                  'Upload only when requested; replace local bindings with confirmed uploaded URLs.',
                  'Show effective settings and billing, then submit at most once when authorized.']}
    confirmation = asset_confirmation.inspect(plan, base)
    result['asset_confirmation'] = confirmation
    result['upload_allowed'] = confirmation['ready'] and direction['ready']
    result['generation_allowed'] = confirmation['ready'] and direction['ready'] and capabilities is not None
    if capabilities is None:
        if not direction['ready']:
            result['state'] = 'draft_blocked_director_contract'
        elif not confirmation['ready']:
            result['state'] = 'awaiting_character_and_background_confirmation'
            result['remaining_checks'] = confirmation['blockers'] + result['remaining_checks']
        return result, prompt
    if tool == 'auto' or model == 'live':
        raise ValueError('Select a canonical tool/model pair from live discovery before using --capabilities.')
    groups = capabilities.get('availableModels', {})
    models = groups.get(tool, {}).get('models', [])
    definition = next((m for m in models if m['model'] == model), None)
    if definition is None:
        raise ValueError(f'No live declaration for {tool} / {model}; aliases are not canonical model names.')
    argspec = {a['name']: a for a in definition.get('arguments', [])}
    slots = {s['name']: s for s in definition.get('inputs', [])}
    args = dict(gen.get('arguments', {}))
    if any(not isinstance(v, str) for v in args.values()):
        raise ValueError('All Kling argument values must be strings.')
    if set(args) - set(argspec):
        raise ValueError('Undeclared Kling arguments: ' + ', '.join(sorted(set(args) - set(argspec))))
    if 'prompt' in args:
        raise ValueError('Do not override prompt in generation.arguments; it is composed from the shot plan.')
    if 'duration' in argspec:
        duration = format(float(plan['duration_seconds']), 'g')
        if 'duration' in args and args['duration'] != duration:
            raise ValueError('Kling duration disagrees with the shot timeline.')
        args['duration'] = duration
    if 'aspect_ratio' in argspec:
        if 'aspect_ratio' in args and args['aspect_ratio'] != plan['ratio']:
            raise ValueError('Kling aspect_ratio disagrees with the shot plan.')
        args['aspect_ratio'] = plan['ratio']
    elif gen.get('ratio_policy', 'explicit') != 'source':
        raise ValueError('This pair has no aspect_ratio argument; source-composition behavior must be explicitly accepted.')
    if 'imageCount' in argspec:
        args.setdefault('imageCount', '1')
    if model == 'kling-video-v4_0' and tool == 'omni_ref_video':
        seconds = float(plan['duration_seconds'])
        if not math.isfinite(seconds) or not seconds.is_integer() or not 3 <= seconds <= 30:
            raise ValueError('The verified Kling 4.0 Omni-Ref path requires an integer output duration from 3 to 30 seconds.')
        if gen.get('shot_mode') in {'continuous_preferred', 'continuous_required'}:
            raise ValueError('Kling 4.0 Omni-Ref requires prefer_multi_shots=true; do not downgrade the model to promise a continuous shot.')
        args.setdefault('resolution', '720p')
        args.setdefault('prefer_multi_shots', 'true')
        if args['prefer_multi_shots'] != 'true':
            raise ValueError('The verified Kling 4.0 Omni-Ref contract only supports prefer_multi_shots=true.')
        video_seconds = 0.0
        for entry in entries:
            if entry['kind'] != 'video':
                continue
            media = entry.get('media', {})
            if not isinstance(media, dict) or media.get('sha256') != entry['sha256']:
                raise ValueError(f"{entry['id']}: record measured video duration bound to the actual MP4 SHA-256 in media.")
            try:
                source_seconds = float(media.get('duration_seconds', 0))
            except (TypeError, ValueError):
                source_seconds = 0
            if not math.isfinite(source_seconds) or not 3 <= source_seconds <= 30:
                raise ValueError(f"{entry['id']}: Kling 4.0 Omni-Ref input video must be 3–30 seconds.")
            video_seconds += source_seconds
        if video_seconds > 30:
            raise ValueError('Kling 4.0 Omni-Ref combined input-video duration must not exceed 30 seconds; also inspect video Elements before upload.')
        result['billing_review'] = {'output_seconds': seconds, 'input_video_seconds': video_seconds,
            'input_video_seconds_are_billable': True,
            'note': 'Kling 4.0 Omni-Ref bills input-video duration as well as output duration; resolve video Elements and the live rate before submission. No price or credit consumption is inferred here.'}
    bindings = gen.get('bindings', {})
    if set(bindings) != {e['id'] for e in entries}:
        raise ValueError('Bind every reference ID exactly once; do not drop a user-required reference.')
    used = set()
    for entry in entries:
        slot = bindings[entry['id']]
        if slot not in slots or slot in used:
            raise ValueError(f'Undeclared or duplicate input slot: {slot}')
        used.add(slot)
        if media_kind(slot) != entry['kind']:
            raise ValueError(f"{entry['id']} media type does not match {slot}")
        role = entry['role']
        expected = {'start_frame': 'first_image', 'end_frame': 'tail_image'}
        if role in expected and slot != expected[role]:
            raise ValueError(f'{role} must use {expected[role]}, not an identity/reference slot.')
        if role == 'keyframe' and not slot.startswith('keyframe_'):
            raise ValueError('An ordered keyframe must use a keyframe input.')
        if slot in {'first_image', 'tail_image'} and role != {'first_image': 'start_frame', 'tail_image': 'end_frame'}[slot]:
            raise ValueError(f'{slot} changes the frame composition; do not silently convert an identity reference.')
        if slot.startswith('keyframe_') and role != 'keyframe':
            raise ValueError('keyframe_* requires an explicit keyframe role.')
        if tool == 'motion_control' and slot == 'video' and role != 'motion':
            raise ValueError('Motion control needs an explicit motion-source video.')
        result['input_bindings'].append({'name': slot, 'reference_id': entry['id'],
            'file': entry['file'], 'kind': entry['kind'], 'role': role,
            'sha256': entry['sha256'], 'purpose': entry['purpose']})
        prompt = prompt.replace('【' + entry['id'] + '】', token(slot))
    for slot, spec in slots.items():
        if spec.get('required') and slot not in used:
            raise ValueError(f'Missing required Kling input: {slot}')
    elements = element_values(plan)
    for element in elements:
        key = '【element:' + str(element['id']) + '】'
        prompt = prompt.replace(key, '<<<' + str(element['id']) + '>>>')
    if tool == 'text_to_video' and (entries or elements or '<<<' in prompt):
        raise ValueError('Text-to-video cannot use media or Element references.')
    if tool == 'image_to_video' and not entries and not elements:
        raise ValueError('Image-to-video requires an actual image or supported Element.')
    if elements and 'elements' not in argspec:
        raise ValueError('This tool/model does not support Elements.')
    max_elements = argspec.get('elements', {}).get('maxItems')
    if max_elements is not None and len(elements) > max_elements:
        raise ValueError('Too many Elements for this pair.')
    if tool == 'motion_control':
        if ('video' in used) == bool(args.get('motionId')):
            raise ValueError('Motion control needs exactly one motion source: video OR motionId.')
        if args.get('motionId') and not re.fullmatch(r'[1-9]\d*', args['motionId']):
            raise ValueError('motionId must be the real numeric ID from motion_library_list.')
        seconds = float(gen.get('motion_duration_seconds', 0))
        if not math.isfinite(seconds) or seconds <= 0 or abs(seconds-float(plan['duration_seconds'])) > 0.05:
            raise ValueError('Record measured motion duration and align the shot timeline; do not invent a duration argument.')
        if args.get('motionDirection') == 'image_direction' and not 3 <= seconds <= 10:
            raise ValueError('image_direction requires a 3–10 second motion source in the current contract.')
    def effective(name):
        return args.get(name, argspec.get(name, {}).get('default'))
    sound = gen.get('sound', 'unspecified')
    if sound == 'unspecified':
        raise ValueError('Choose generation.sound explicitly before exporting a payload; provider audio defaults must not decide the soundtrack.')
    if sound == 'source' and model == 'kling-video-v4_0' and tool == 'omni_ref_video':
        args.setdefault('keepOriginalSound', 'true')
        args.setdefault('enable_audio', 'false')
        if args['keepOriginalSound'] != 'true' or args['enable_audio'] != 'false':
            raise ValueError('Retained source sound on Kling 4.0 requires keepOriginalSound=true and enable_audio=false.')
    if sound == 'silent':
        if tool != 'motion_control' and 'enable_audio' not in argspec:
            raise ValueError('This pair does not declare a sound-off control; a silent prompt alone is insufficient.')
        for name in ('enable_audio', 'keepOriginalSound'):
            if name in argspec:
                args.setdefault(name, 'false')
                if args[name] != 'false':
                    raise ValueError('Silent output conflicts with an enabled sound source.')
    if sound == 'generated' and effective('enable_audio') != 'true':
        raise ValueError('Generated sound requires a declared and enabled audio control.')
    if sound == 'source' and effective('keepOriginalSound') != 'true':
        raise ValueError('Source sound requires keepOriginalSound=true on a compatible pair.')
    if effective('enable_audio') == effective('keepOriginalSound') == 'true':
        raise ValueError('New generated audio and retained source sound are mutually exclusive.')
    if effective('keepOriginalSound') == 'true' and not any(e['kind']=='video' for e in entries) and not args.get('motionId'):
        raise ValueError('Source sound requested without a source video or saved motion.')
    if gen.get('shot_mode') == 'continuous_required':
        raise ValueError('A hard unbroken-shot guarantee needs provider evidence; this helper cannot certify it.')
    if gen.get('shot_mode') == 'continuous_preferred' and 'prefer_multi_shots' in argspec:
        args.setdefault('prefer_multi_shots', 'false')
        if args['prefer_multi_shots'] != 'false':
            raise ValueError('Continuous-shot preference conflicts with requested smart splitting.')
    args['prompt'] = prompt
    for name, value in args.items():
        allowed = argspec[name].get('allowedValues')
        if allowed is not None and value not in allowed:
            raise ValueError(f'{name}={value} is not supported by {tool}/{model}: {allowed}')
    for name, spec in argspec.items():
        if spec.get('required') and name not in args:
            raise ValueError(f'Missing required Kling argument: {name}')
    result.update(state='prepared_requires_media_and_live_review', arguments=[{'name':k,'value':v} for k,v in args.items()],
        live_defaults_not_overridden={n:s['default'] for n,s in argspec.items() if n not in args and 'default' in s},
        capability_version=capabilities.get('mcpVersion'), capability_checked_at=capabilities.get('checked_at'),
        provider_conditions={'description':definition.get('description'),
            'arguments':definition.get('arguments',[]),'inputs':definition.get('inputs',[]),
            'mediaConstraints':definition.get('mediaConstraints',[])})
    if not confirmation['ready']:
        result['state'] = 'awaiting_character_and_background_confirmation'
        result['review_arguments'] = result.pop('arguments')
        result['remaining_checks'] = confirmation['blockers'] + result['remaining_checks']
    return result, prompt
