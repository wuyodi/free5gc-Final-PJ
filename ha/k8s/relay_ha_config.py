"""Configure the single-gNB relay as two processes in one Pod network namespace."""
import copy
import re


def replace_binary(values, nodepath):
    if not re.fullmatch(r'/opt/cndifp/releases/[a-zA-Z0-9_-]+', nodepath):
        raise ValueError('invalid immutable relay release path')
    values = copy.deepcopy(values)
    spec = values['workloads']['relay']
    if [c['name'] for c in spec['containers']] != ['active', 'backup']:
        raise RuntimeError('requires existing two-slot relay HA')
    binary_names = set()
    for c, slot in zip(spec['containers'], ('a', 'b')):
        if c.get('command') != ['/free5gc/n2relay'] or c.get('args') != ['-listen', '10.204.0.19:38412', '-backend', '10.204.0.18:38412', '-ha-dir', '/ha-relay', '-ha-slot', slot]:
            raise RuntimeError('unexpected relay HA command')
        mounts = [m for m in c['volumeMounts'] if m['mountPath'] == '/free5gc/n2relay']
        if len(mounts) != 1 or not mounts[0].get('readOnly') or {'name': 'relay-state', 'mountPath': '/ha-relay'} not in c['volumeMounts']:
            raise RuntimeError('unexpected relay HA mounts')
        binary_names.add(mounts[0]['name'])
    volumes = [v for v in spec['volumes'] if v['name'] in binary_names]
    if len(binary_names) != 1 or len(volumes) != 1 or volumes[0].get('hostPath', {}).get('type') != 'File':
        raise RuntimeError('requires one shared relay binary')
    if {'name': 'relay-state', 'hostPath': {'path': '/opt/cndifp/state/relay', 'type': 'DirectoryOrCreate'}} not in spec['volumes']:
        raise RuntimeError('unexpected relay state directory')
    volumes[0]['hostPath']['path'] = nodepath + '/n2relay'
    return values


def with_backup(values, nodepath):
    if not re.fullmatch(r'/opt/cndifp/releases/[a-zA-Z0-9_-]+', nodepath):
        raise ValueError('invalid immutable relay release path')
    values = copy.deepcopy(values)
    spec = values['workloads']['relay']
    if len(spec['containers']) != 1 or spec['containers'][0]['name'] != 'active':
        raise RuntimeError('requires a single relay active slot')
    primary = spec['containers'][0]
    expected = ['./n2relay', '-listen', '10.204.0.19:38412', '-backend', '10.204.0.18:38412']
    if primary.get('args') != expected or primary.get('command'):
        raise RuntimeError('requires the audited single-gNB relay endpoints')
    if any(v['name'] == 'relay-state' for v in spec['volumes']):
        raise RuntimeError('relay state volume already exists')
    mounts = [m for m in primary['volumeMounts'] if m['mountPath'] == '/free5gc/n2relay']
    if len(mounts) != 1 or not mounts[0].get('readOnly'):
        raise RuntimeError('requires one read-only relay binary mount')
    volumes = [v for v in spec['volumes'] if v['name'] == mounts[0]['name']]
    if len(volumes) != 1 or volumes[0].get('hostPath', {}).get('type') != 'File':
        raise RuntimeError('requires a staged relay binary file')
    volumes[0]['hostPath']['path'] = nodepath + '/n2relay'
    spec['volumes'].append({'name': 'relay-state', 'hostPath': {'path': '/opt/cndifp/state/relay', 'type': 'DirectoryOrCreate'}})
    primary['command'] = ['/free5gc/n2relay']
    primary['args'] = expected[1:] + ['-ha-dir', '/ha-relay', '-ha-slot', 'a']
    primary['volumeMounts'].append({'name': 'relay-state', 'mountPath': '/ha-relay'})
    backup = copy.deepcopy(primary)
    backup['name'] = 'backup'
    backup['args'][-1] = 'b'
    backup.pop('ports', None)
    spec['containers'].append(backup)
    spec.setdefault('initContainers', []).append({
        'name': 'private-relay-state', 'image': primary['image'], 'imagePullPolicy': 'Never',
        'command': ['/bin/sh', '-ec', 'chmod 700 /ha-relay'],
        'volumeMounts': [{'name': 'relay-state', 'mountPath': '/ha-relay'}]})
    return values
