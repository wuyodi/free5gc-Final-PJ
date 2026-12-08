"""Shared local UPF ownership configuration for fresh and existing deployments."""
import copy


def with_backup(values, nodepath):
    values = copy.deepcopy(values)
    spec = values['workloads']['upf']
    if len(spec['containers']) != 1 or spec['containers'][0]['name'] != 'active':
        raise RuntimeError('requires the existing single UPF active slot')
    primary = spec['containers'][0]
    if primary['command'] != ['/bin/sh', '/ha-upf-entrypoint.sh']:
        raise RuntimeError('requires the guarded UPF entrypoint')
    if any(v['name'] in ('ha-owner', 'ha-lock') for v in spec['volumes']):
        raise RuntimeError('UPF owner volume names already in use')
    spec['volumes'] += [
        {'name': 'ha-owner', 'hostPath': {'path': nodepath + '/upf-owner.sh', 'type': 'File'}},
        {'name': 'ha-lock', 'hostPath': {'path': '/opt/cndifp/state/upf', 'type': 'DirectoryOrCreate'}}]
    primary['command'] = ['/bin/sh', '/ha-upf-owner.sh']
    primary['volumeMounts'] += [{'name': 'ha-owner', 'mountPath': '/ha-upf-owner.sh', 'readOnly': True}, {'name': 'ha-lock', 'mountPath': '/ha-upf'}]
    backup = copy.deepcopy(primary)
    backup['name'] = 'backup'
    backup.pop('ports', None)
    spec['containers'].append(backup)
    spec.setdefault('initContainers', []).append({'name': 'private-upf-lock', 'image': primary['image'], 'imagePullPolicy': 'Never',
        'command': ['/bin/sh', '-ec', 'chmod 700 /ha-upf'], 'volumeMounts': [{'name': 'ha-lock', 'mountPath': '/ha-upf'}]})
    return values

