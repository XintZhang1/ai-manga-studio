"""Local identity/background approval record; never infers user consent."""
from pathlib import Path
import hashlib
import director_contract


def inspect(plan, base, require=False):
    base = Path(base) if base is not None else Path.cwd()
    project, project_root = director_contract.project_context(base)
    records = project.get('asset_confirmations', plan.get('asset_confirmations', {}))
    issues = []
    if not isinstance(records, dict):
        records = {}
    sources = project.get('identity_sources', plan.get('identity_sources', {}))
    characters = records.get('characters', {})

    def current_file(source, root, label):
        try:
            path = (root / source['path']).resolve(strict=True)
            with path.open('rb') as stream:
                actual = hashlib.file_digest(stream, 'sha256').hexdigest()
            if actual != source.get('sha256'):
                issues.append(f'{label}: actual image changed; show and confirm the new version.')
        except (OSError, KeyError, TypeError) as exc:
            issues.append(f'{label}: confirmed image cannot be verified ({exc}).')

    for cid in plan.get('identity_map', {}):
        record = characters.get(cid, {})
        expected = {(x.get('path'), x.get('sha256')) for x in sources.get(cid, [])}
        approved = {(x.get('path'), x.get('sha256')) for x in record.get('sources', [])}
        if record.get('status') != 'confirmed_by_user' or not record.get('quote') or not expected or approved != expected:
            issues.append(f'{cid}: confirm the actual character images and record the user reply with their current paths/hashes.')
        else:
            for source in sources[cid]:
                current_file(source, project_root if 'identity_sources' in project else base, cid)
    scene = project.get('scene_policy', plan.get('scene_policy', {}))
    bg = records.get('background', {})
    if scene.get('mode') == 'source_video':
        if not scene.get('user_decision'):
            issues.append('Record the user request to retain the source-video setting.')
        refs = {ref.get('id'): ref for ref in plan.get('references', [])}
        ref = refs.get(scene.get('reference_id'), {})
        source = scene.get('source', {})
        provenance = ref.get('provenance', {})
        if (ref.get('role') != 'motion' or provenance.get('kind') != 'motion_video'
                or provenance.get('source_path') != source.get('path')
                or provenance.get('source_sha256') != source.get('sha256')):
            issues.append('Source-video setting must bind the registered original motion source.')
        current_file(source, project_root if 'scene_policy' in project else base, 'source setting')
    elif not scene or scene.get('mode') != 'locked_master':
        issues.append('Prepare and show the actual background master image before upload/generation.')
    elif (bg.get('status') != 'confirmed_by_user' or not bg.get('quote')
          or bg.get('scene_id') != scene.get('scene_id') or bg.get('source') != scene.get('source')):
        issues.append('Confirm the actual background master image; a changed scene path/hash requires new background confirmation.')
    else:
        current_file(scene['source'], project_root if 'scene_policy' in project else base, 'background')
    result = {'ready': not issues, 'upload_allowed': not issues, 'generation_allowed': not issues,
              'blockers': issues, 'scope': 'Confirmed character sources and an authorized source-video setting or confirmed background image.'}
    if require and issues:
        raise ValueError('Character/background confirmation required before upload or generation: ' + ' '.join(issues))
    return result
