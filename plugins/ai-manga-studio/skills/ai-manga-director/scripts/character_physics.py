"""Local evidence gate for physics reference handoffs; never runs/accepts a simulation."""
import hashlib
import json
from pathlib import Path

MODE = 'physics_first_v1'
DOMAINS = {
    'clothing_footwear': '衣物/鞋子自然状态（含相关毛发接触）',
    'muscle_soft_tissue': '肌肉/软组织',
    'facial_expression': '面部表情模拟',
    'movement_dynamics': '动作力度',
    'environment_interaction': '环境交互',
}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def new_contract(character_id):
    return {
        'schema_version': 1, 'workflow': MODE, 'character_id': character_id,
        'asset_id': None, 'scope_id': None,
        'scope': {'character_revision': None, 'scene_revision': None,
                  'motion_revision': None, 'source_time_range_seconds': None},
        'source_inputs': [],
        'appearance_policy': '允许投影面部；身份由原参考确定，不要求重复1A细雕。',
        'domains': {key: {'status': 'pending', 'scope_id': None,
                           'observations': '', 'evidence': []} for key in DOMAINS},
        'motion_exports': [],
        'blockers': ['尚未核对当前角色、动作、环境及五类物理证据'],
    }


def init_character(project, character_id):
    root = Path(project).resolve(strict=True)
    project_path = root / 'project.json'
    data = read(project_path)
    dest = root / 'characters' / f'{character_id}.physics.json'
    if dest.exists():
        raise ValueError('Character contract exists; resume its actual evidence instead of overwriting it.')
    contracts = data.setdefault('character_contracts', {})
    if character_id in contracts:
        raise ValueError('Character already registered; inspect the existing contract path.')
    dest.parent.mkdir(exist_ok=True)
    write(dest, new_contract(character_id))
    contracts[character_id] = dest.relative_to(root).as_posix()
    data['character_workflow'] = MODE
    write(project_path, data)
    return dest


def inspect(plan, base, require=False):
    """Check declared evidence integrity/scope. A ready result is not a physics proof."""
    project_path = next((p / 'project.json' for p in [base, *base.parents]
                         if (p / 'project.json').is_file()), None)
    project = read(project_path) if project_path else {}
    mode = plan.get('character_workflow') or project.get('character_workflow')
    if mode in {'reference_video_v1', 'modeled_reference_v1', 'proxy_layout_v1'} and project.get('character_workflow') != MODE:
        return {'workflow': mode, 'ready': False, 'applicable': False,
                'blockers': [], 'characters': [],
                'note': 'Video reference workflow. Simulation acceptance is evaluated separately when a physics contract applies.'}
    # A project already in this workflow cannot silently opt out in one shot.
    active = mode == MODE or project.get('character_workflow') == MODE
    blockers, characters = [], []
    if not active:
        if require:
            raise ValueError('Generation handoff needs physics-init and current character contracts first.')
        return {'workflow': None, 'ready': False, 'blockers': [], 'characters': [],
                'note': 'Legacy draft; no physics readiness is claimed.'}
    digest_cache = {}

    def fingerprint(row, relative_to, label):
        if not isinstance(row, dict) or not row.get('path') or not row.get('sha256'):
            blockers.append(f'{label}: 缺文件路径或SHA256')
            return None
        path = (relative_to / row['path']).resolve()
        if not path.is_file():
            blockers.append(f'{label}: 文件不存在 {path}')
            return None
        if path not in digest_cache:
            with path.open('rb') as stream:
                digest_cache[path] = hashlib.file_digest(stream, 'sha256').hexdigest()
        if digest_cache[path] != row['sha256']:
            blockers.append(f'{label}: 文件已变化，证据失效 {path.name}')
        return path

    cids = list(plan.get('identity_map', {}))
    if not cids:
        blockers.append('人物物理流程的镜头尚未登记identity_map')
    scope_id = plan.get('physics_scope_id')
    if not scope_id:
        blockers.append('镜头缺physics_scope_id（角色/场景/动作/时间范围）')
    for cid in cids:
        override = plan.get('character_contracts', {}).get(cid)
        contract_path = ((base / override) if override else
                         (project_path.parent / project.get('character_contracts', {}).get(cid, ''))
                         if project_path else None)
        if contract_path is None or not contract_path.is_file():
            blockers.append(f'{cid}: 尚未登记真实人物物理合同')
            continue
        contract_path = contract_path.resolve()
        contract = read(contract_path)
        if contract.get('workflow') != MODE or contract.get('character_id') != cid:
            blockers.append(f'{cid}: 合同模式或人物ID不匹配')
        if not scope_id or contract.get('scope_id') != scope_id:
            blockers.append(f'{cid}: 镜头与合同物理范围不匹配')
        scope = contract.get('scope', {})
        if not all(scope.get(k) for k in ('character_revision', 'scene_revision', 'motion_revision',
                                          'source_time_range_seconds')):
            blockers.append(f'{cid}: 未明确角色、场景、动作版本或原时间段')
        sources = contract.get('source_inputs', [])
        if not sources:
            blockers.append(f'{cid}: 缺物理输入快照')
        for row in sources:
            fingerprint(row, contract_path.parent, cid + '输入')
        summary = {}
        for key, label in DOMAINS.items():
            domain = contract.get('domains', {}).get(key, {})
            status = domain.get('status', 'pending')
            summary[key] = status
            if status != 'passed':
                blockers.append(f'{cid} {label}: {status}')
            if not scope_id or domain.get('scope_id') != scope_id:
                blockers.append(f'{cid} {label}: 检查范围不匹配')
            if not domain.get('observations') or not domain.get('evidence'):
                blockers.append(f'{cid} {label}: 缺实际观察/证据')
            for row in domain.get('evidence', []):
                fingerprint(row, contract_path.parent, f'{cid} {label}')
        blockers.extend(f'{cid}: {issue}' for issue in contract.get('blockers', []))
        exports = contract.get('motion_exports', [])
        if not exports:
            blockers.append(f'{cid}: 缺经过审查的物理运动视频')
        for export in exports:
            media = fingerprint(export, contract_path.parent, cid + '物理视频')
            ref = next((r for r in plan.get('references', [])
                        if r['id'] == export.get('reference_id')), None)
            if (export.get('scope_id') != scope_id or media is None or
                    media.suffix.lower() not in {'.mp4', '.mov'} or ref is None or
                    (base / ref['path']).resolve() != media):
                blockers.append(f'{cid}: 物理视频范围/镜头素材绑定不匹配')
        with contract_path.open('rb') as stream:
            contract_sha = hashlib.file_digest(stream, 'sha256').hexdigest()
        characters.append({'character_id': cid, 'contract': str(contract_path),
                           'sha256': contract_sha, 'scope_id': contract.get('scope_id'),
                           'domains': summary})
    result = {'workflow': MODE, 'ready': not blockers, 'blockers': blockers, 'characters': characters,
              'note': '仅核对已记录状态、范围、文件与哈希；不代替真实物理及画面验收。'}
    if require and blockers:
        raise ValueError('物理前置尚未通过，不能生成就绪包：\n' + '\n'.join(blockers))
    return result
