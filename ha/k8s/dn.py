#!/usr/bin/env python3
"""Add a private DN probe Pod and verify downlink reachability through the primary UPF."""
import argparse
import copy
import ipaddress
import json
from pathlib import Path
import subprocess
import multi_ue as m
import takeover as t


def with_dn(values):
    if 'dn' in values['workloads'] or 'dn' in values['networks'] or '10.204.0.60' in values['networks'].values():
        raise RuntimeError('DN name or address already in use; no changes made')
    if values['networks'].get('upf') != '10.204.0.8':
        raise RuntimeError('requires the primary lab UPF endpoint')
    result = copy.deepcopy(values)
    image = values['workloads']['ue']['containers'][0]['image']
    result['networks']['dn'] = '10.204.0.60'
    result['workloads']['dn'] = {
        'nodeSelector': {'kubernetes.io/hostname': 'cndifp-ha-control-plane'},
        'automountServiceAccountToken': False,
        'initContainers': [{'name': 'ue-route', 'image': image, 'imagePullPolicy': 'Never',
            'command': ['ip', 'route', 'add', '10.60.0.0/16', 'via', '10.204.0.8', 'dev', 'net1'],
            'securityContext': {'capabilities': {'drop': ['ALL'], 'add': ['NET_ADMIN']}}}],
        'containers': [{'name': 'probe', 'image': image, 'imagePullPolicy': 'Never',
            'command': ['sleep', 'infinity'],
            'securityContext': {'capabilities': {'drop': ['ALL'], 'add': ['NET_RAW']}}}]}
    return result


def ping(ip, count=5):
    if ipaddress.IPv4Address(ip) not in ipaddress.IPv4Network('10.60.0.0/16'):
        raise ValueError('not a lab UE address')
    return subprocess.run(t.K + ['exec', 'dn-0', '--', 'ping', '-n', '-c', str(count), '-W', '2', '-I', '10.204.0.60', ip],
        text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=count * 3 + 15)


def deploy(payload, result):
    before_a, before_s = t.snapshot(2)
    peers = {nf: t.pod(nf)['metadata']['uid'] for nf in ('amf', 'smf', 'upf', 'relay', 'gnb', 'ue', 'ue2')}
    values = with_dn(json.loads(m.helm('get', 'values', 'free5gc-ha', '-o', 'json')))
    payload.mkdir(mode=0o700)
    path = payload / 'values.json'
    path.write_text(json.dumps(values, indent=2))
    m.helm('upgrade', 'free5gc-ha', str(t.HERE / 'chart'), '--reset-values', '-f', str(path))
    t.run('wait', '--for=condition=Ready', 'pod/dn-0', '--timeout=55s')
    result['downlink'] = {}
    for session in before_s['Sessions']:
        fields = session['Fields']
        probe = ping(fields['PDUAddress'])
        result['downlink'][fields['Identifier']] = {'exit_code': probe.returncode, 'output': probe.stdout,
            'passed': '5 packets transmitted, 5 received' in probe.stdout}
    after_a, after_s = t.snapshot(2)
    result['peers_preserved'] = all(t.pod(nf)['metadata']['uid'] == uid for nf, uid in peers.items())
    result['session_identity_preserved'] = t.smf.session_identity(before_s) == t.smf.session_identity(after_s)
    result['amf_refs_preserved'] = t.smf.amf.session_refs(before_a) == t.smf.amf.session_refs(after_a)
    result['passed'] = all(result[k] for k in ('peers_preserved', 'session_identity_preserved', 'amf_refs_preserved')) and all(x['passed'] for x in result['downlink'].values())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--payload', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = {'passed': False, 'scope': 'single-node synthetic DN 10.204.0.60, primary UPF, connected two-UE downlink baseline; no paging/failover'}
    with args.output.open('x') as out:
        try:
            deploy(args.payload.resolve(), result)
        except Exception as exc:
            result.update(passed=False, error=str(exc))
        json.dump(result, out, indent=2)
        out.write('\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
