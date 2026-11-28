"""Locate the installed hejo checker; never carry a second policy implementation."""
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys


def regular(path):
    if path.resolve() != path.absolute():
        raise ValueError('GOOGLE_COMPAT_UNSAFE_PATH')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 4 * 1024 * 1024:
            raise ValueError('GOOGLE_COMPAT_INVALID_FILE')
        return stream.read()


def unique(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError('GOOGLE_COMPAT_INVALID_RECEIPT')
        value[key] = item
    return value


class InstalledChecker:
    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)
        receipt = json.loads(regular(self.root / 'hejo/install-receipt.json'), object_pairs_hook=unique)
        link = self.root / 'plugins/hejo'
        if (not isinstance(receipt, dict) or type(receipt.get('version')) is not int or receipt.get('version') not in (1, 2)
                or receipt.get('status') != 'installed' or not link.is_symlink()
                or link.parent.resolve() != link.parent):
            raise ValueError('GOOGLE_COMPAT_INSTALL_REQUIRED')
        targets = [item for item in receipt.get('targets', []) if isinstance(item, dict)
                   and item.get('kind') == 'link' and item.get('path') == 'plugins/hejo']
        if (len(targets) != 1 or targets[0].get('state') != 'applied'
                or not isinstance(targets[0].get('after'), str)):
            raise ValueError('GOOGLE_COMPAT_RECEIPT_MISMATCH')
        after = Path(targets[0]['after'])
        if not after.is_absolute():
            after = link.parent / after
        gate = link.resolve(strict=True)
        if gate.name != 'gate' or not gate.is_dir() or after.resolve(strict=True) != gate:
            raise ValueError('GOOGLE_COMPAT_RECEIPT_MISMATCH')
        self.path = gate.parent / 'install/check_google_compat.py'
        self.source = regular(self.path).decode('utf-8')
        self.fingerprint = hashlib.sha256(self.source.encode()).hexdigest()

    def check(self, target, *, bundle=False, kit_only=False):
        # The captured current policy survives directory replacement/rollback.
        # Only component selection and the verified root/target cross this API.
        result = subprocess.run([sys.executable, '-I', '-B', '-c', self.source,
                                 '--home', str(self.root), '--component', 'team-kit', '--target', str(target),
                                 *(['--bundle'] if bundle else ['--kit-only'] if kit_only else [])],
                                capture_output=True, text=True, timeout=20)
        if result.returncode:
            raise ValueError('GOOGLE_COMPAT_DENIED')


def gateway_stopped(root):
    path = root / 'gateway_state.json'
    if not path.exists():
        return
    pid = json.loads(regular(path)).get('pid')
    if pid:
        try:
            os.kill(int(pid), 0)
        except ProcessLookupError:
            return
        raise ValueError('GATEWAY_MUST_BE_STOPPED')


def current_policy(checker):
    """Load only the already verified/captured policy, never the candidate policy."""
    policy = {'__name__': '_pinned_google_compat'}
    exec(compile(checker.source, str(checker.path), 'exec'), policy)
    if not callable(policy.get('verify_bundle')):
        raise ValueError('GOOGLE_BUNDLE_CHECKER_REQUIRED')
    return policy


def deploy_bundle(root, source):
    """Stage the entire facility unit; the existing owner mutex owns all writes."""
    from hermes_facility.config_assembly import checked_path, locked
    root, source = Path(root).absolute(), Path(source).absolute()
    if root.resolve(strict=True) != root or source.resolve(strict=True) != source:
        raise ValueError('UNSAFE_BUNDLE_ROOT')
    if root == source or source.is_relative_to(root) or root.is_relative_to(source):
        raise ValueError('BUNDLE_SOURCE_REQUIRED')
    checker = InstalledChecker(root)
    policy = current_policy(checker)
    checker.check(source, bundle=True)
    with locked(checked_path(root, 'owner/.app-connect.lock')):
        gateway_stopped(root)
        from hermes_facility.plugin_store import require_no_pending_deployment
        require_no_pending_deployment(root)
        checker.check(source, bundle=True)
        return _bundle_locked(root, source, checker, policy)


def _bundle_locked(root, source, checker, policy):
    import importlib.machinery
    import importlib.util
    import shutil
    import tempfile
    from hermes_facility import plugin_store as hosts
    from hermes_facility.config_assembly import checked_path, workspace_manifest, yaml_load, atomic_write
    from hermes_execution.google_workspace import TOOLS

    kit_name = 'plugin-store/team-kit'
    paths = policy['BUNDLE_PATHS']
    current_kit = checked_path(root, kit_name)
    declaration = policy['verify_bundle'](source)
    # First full upgrade accepts only the explicitly pinned predecessor, not
    # arbitrary local modifications. Later bundles validate their own identity.
    if policy['bundle_declaration'](current_kit) is None:
        checker.check(current_kit)
        policy['verify_bundle'](root, declaration['predecessor'])
    else:
        checker.check(root, bundle=True)
    # Existing link ledger is authoritative when present; never bless drift.
    ledger_path = checked_path(root, 'plugin-store/links.json')
    if ledger_path.exists(): hosts.check(root)
    ledger = hosts.read_links(root)
    stage = Path(tempfile.mkdtemp(prefix='.team-kit-deploy-', dir=root / 'plugin-store'))
    before_root, after_root = stage / 'before', stage / 'after'
    nodes, inputs, created_directories = [], {}, set()
    complete = False
    started = False

    def file_state(path):
        if not path.exists() and not path.is_symlink(): return None
        return {'data': regular(path).hex(), 'mode': path.stat().st_mode & 0o777}

    def tree_state(path):
        if not path.exists(): return None
        return {'kit': policy['kit_identity'](path),
                'support': (policy['file_identity'](path / 'google-connection-support.json')
                            if (path / 'google-connection-support.json').exists() else None),
                'mode': path.stat().st_mode & 0o777}

    def host_state(path):
        value = hosts.snapshot(root, path)
        modes = {} if path.is_symlink() else {p.name: p.stat().st_mode & 0o777
                    for p in path.iterdir() if not p.is_symlink() and p.is_file()}
        return {'host': value, 'modes': modes, 'mode': path.lstat().st_mode & 0o777}

    def remember_parents(path):
        for parent in path.parents:
            if parent == root: break
            if not parent.exists(): created_directories.add(parent)

    def add_file(path, after):
        checked_path(root, str(path.relative_to(root)))
        before = file_state(path)
        if before != after:
            remember_parents(path)
            nodes.append({'kind': 'file', 'path': str(path.relative_to(root)), 'before': before, 'after': after})

    def state(node):
        path = checked_path(root, node['path'])
        if node['kind'] == 'kit': return tree_state(path)
        if node['kind'] == 'host': return host_state(path)
        return file_state(path)

    def put(node, value, *, restoring=False):
        path = checked_path(root, node['path'])
        if node['kind'] == 'kit':
            if restoring:
                if path.exists(): shutil.rmtree(path)
                shutil.copytree(before_root / kit_name, path, symlinks=True)
            else:
                path.rename(stage / 'displaced-kit')
                (after_root / kit_name).rename(path)
        elif node['kind'] == 'host':
            hosts.restore_host(root, path, value['host'])
            if not path.is_symlink():
                path.chmod(value['mode'])
                for name, mode in value['modes'].items(): (path / name).chmod(mode)
        elif value is None: path.unlink(missing_ok=True)
        else:
            atomic_write(path, bytes.fromhex(value['data']))
            path.chmod(value['mode'])

    try:
        before_kit_state = tree_state(current_kit)
        for parent in (before_root / 'plugin-store', after_root / 'plugin-store'):
            parent.mkdir(parents=True)
        shutil.copytree(current_kit, before_root / kit_name, symlinks=True,
                        ignore=shutil.ignore_patterns(*hosts.SKIP, '*.pyc'))
        shutil.copytree(source / kit_name, after_root / kit_name, symlinks=True,
                        ignore=shutil.ignore_patterns(*hosts.SKIP, '*.pyc'))
        for name in paths:
            target, candidate = checked_path(root, name), source / name
            old = file_state(target)
            if old is not None:
                dest = before_root / name; dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(bytes.fromhex(old['data'])); dest.chmod(old['mode'])
            dest = after_root / name; dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(candidate, dest)
        checker.check(after_root, bundle=True)
        assert tree_state(before_root / kit_name) == before_kit_state
        nodes.append({'kind': 'kit', 'path': kit_name, 'before': before_kit_state,
                      'after': tree_state(after_root / kit_name)})
        for name in paths: add_file(root / name, file_state(after_root / name))

        # Execute the candidate assembler with its existing, pinned SOUL
        # dependency. Only public facility code is staged, no owner copies.
        dependency = checked_path(root, 'bin/hermes-soul-assemble')
        inputs[dependency] = policy['file_identity'](dependency)
        shutil.copy2(dependency, after_root / 'bin/hermes-soul-assemble')
        loader = importlib.machinery.SourceFileLoader('_bundle_skill_assembler', str(after_root / 'bin/hermes-skill-assemble'))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        assembler = importlib.util.module_from_spec(spec); loader.exec_module(assembler)
        for name in ('owner/team.yaml', 'owner/vault.yaml', 'owner/skill-assembly.yaml', 'owner/skill-policy.yaml'):
            path = checked_path(root, name); inputs[path] = policy['file_identity'](path) if path.exists() else None
        manual = 'shared/secretary-skills/employee-google-workspace/SKILL.md'
        new_manual = file_state(after_root / manual)
        old_manual = file_state(root / manual)
        roster, vault, plan = assembler.prepare(root,
            sources={manual: (bytes.fromhex(new_manual['data']), new_manual['mode'])},
            previous_sources={manual: bytes.fromhex(old_manual['data'])} if old_manual else {}, only_sources={manual})
        selected = {agent for agent, relative, *_ in plan
                    if relative == 'productivity/employee-google-workspace/SKILL.md'}
        for agent, relative, path, old, data, mode in plan:
            # This transaction upgrades only this manual, not unrelated skills.
            if relative != 'productivity/employee-google-workspace/SKILL.md': continue
            current = file_state(path)
            add_file(path, {'data': data.hex(), 'mode': current['mode'] if current else mode})
        # No generated copies of private owner inputs survive this preparation.
        del roster, vault
        canonical = regular(after_root / 'plugin-store/team-delegation/plugin.yaml')
        for plugin in hosts.PLUGINS:
            children = [p.name for p in (after_root / kit_name).iterdir()] if plugin == 'team-kit' else None
            for path in [root / 'plugins' / plugin, *sorted(root.glob('profiles/*/plugins/' + plugin))]:
                old = host_state(path)
                node = old['host']
                profile = 'default' if path.parent == root / 'plugins' else path.parents[1].name
                body = regular(root / 'plugin-store' / plugin / 'plugin.yaml') if 'link' in node else regular(path / 'plugin.yaml')
                if 'link' in node:
                    body = regular(after_root / kit_name / 'plugin.yaml') if plugin == 'team-kit' else canonical
                    after = old
                else:
                    if plugin == 'team-delegation': body = workspace_manifest(body, canonical, list(TOOLS) if profile in selected else [])
                    after = {'host': hosts.overlay(root, path, body, children=children),
                             'modes': old['modes'], 'mode': old['mode']}
                    if after != old:
                        nodes.append({'kind': 'host', 'path': str(path.relative_to(root)), 'before': old, 'after': after})
                entry = next(e for e in ledger['entries'] if e['path'] == str(path.relative_to(root)))
                entry['manifest_sha'] = hosts.fingerprint(body)
        # Staged dependency is not a bundle member and is never installed.
        (after_root / 'bin/hermes-soul-assemble').unlink()
        add_file(ledger_path, {'data': (json.dumps(ledger, ensure_ascii=False, indent=2) + '\n').encode().hex(),
                              'mode': (file_state(ledger_path) or {}).get('mode', 0o600)})
        (stage / 'transaction.json').write_text(json.dumps({'version': 1, 'nodes': nodes}, sort_keys=True))
        (stage / 'transaction.json').chmod(0o600)
        # Check inputs and every destination before the first write; each CAS
        # below catches edits during a multi-file update as well.
        for path, value in inputs.items():
            if (policy['file_identity'](path) if path.exists() else None) != value: raise ValueError('BUNDLE_INPUT_CHANGED')
        for node in nodes:
            if state(node) != node['before']: raise ValueError('BUNDLE_TARGET_CHANGED')
        applied = []
        try:
            for node in nodes:
                if InstalledChecker(root).fingerprint != checker.fingerprint: raise ValueError('CHECKER_CHANGED')
                gateway_stopped(root)
                if state(node) != node['before']: raise ValueError('BUNDLE_TARGET_CHANGED')
                started = True
                for path, value in inputs.items():
                    if (policy['file_identity'](path) if path.exists() else None) != value:
                        raise ValueError('BUNDLE_INPUT_CHANGED')
                applied.append(node)
                put(node, node['after'])
                if state(node) != node['after']: raise ValueError('BUNDLE_WRITE_MISMATCH')
            gateway_stopped(root)
            for path, value in inputs.items():
                if (policy['file_identity'](path) if path.exists() else None) != value:
                    raise ValueError('BUNDLE_INPUT_CHANGED')
            checker.check(root, bundle=True)
            hosts.check(root, deployment=stage)
            complete = True
        except BaseException:
            # Policy remains the captured current checker. The entire previous
            # snapshot was validated before mutation; its byte/mode identity
            # must still match, even if the previous release was kit-only.
            # The prior snapshot is an internal member of this full transaction,
            # not a kit-only deployment. Reuse the pinned policy's version check
            # and validate every captured body/mode before restoring any member.
            policy['check_component'](root, before_root / kit_name, 'team-kit')
            if tree_state(before_root / kit_name) != before_kit_state: raise ValueError('BUNDLE_RECOVERY_CHANGED')
            for node in reversed(applied):
                actual = state(node)
                # A failed write may leave this member untouched. Do not make
                # recovery depend on writing an already-correct member again.
                if actual == node['before']: continue
                allowed = actual in (node['before'], node['after'])
                if node['kind'] == 'kit' and actual is None: allowed = True
                if node['kind'] == 'host': allowed |= hosts.in_transition(actual['host'], node['before']['host'], node['after']['host'])
                if node['kind'] == 'file' and actual and node['after'] and actual['data'] == node['after']['data']:
                    allowed = actual['mode'] in {node['after']['mode'], (node['before'] or node['after'])['mode']}
                if not allowed: raise ValueError('BUNDLE_RECOVERY_CONFLICT')
                put(node, node['before'], restoring=True)
                if state(node) != node['before']: raise ValueError('BUNDLE_RECOVERY_FAILED')
            for path in sorted(created_directories, key=lambda p: len(p.parts), reverse=True):
                if path.exists(): path.rmdir()
            complete = True
            raise
    finally:
        if complete or not started: shutil.rmtree(stage)
    print('TEAM_BUNDLE_DEPLOYED checker=' + checker.fingerprint + '; gateway not restarted')
