#!/usr/bin/env python3
"""Install local relay HA after intentional UE deregistration; not a failover test."""
import argparse
import json
from pathlib import Path
import subprocess
import time
import takeover as t
import multi_ue as m
from ha_ownership import owner
from relay_ha_config import with_backup, replace_binary


def wait(check, description):
    for _ in range(120):
        try:
            value = check()
            if value:
                return value
        except (RuntimeError, subprocess.CalledProcessError, KeyError, json.JSONDecodeError):
            pass
        time.sleep(.5)
    raise RuntimeError('relay installation gate timed out: ' + description)


def install(payload, result, replace_existing=False):
    t.snapshot(2)
    old = json.loads((payload / 'previous-values.json').read_text())
    values = json.loads((payload / 'values.json').read_text())
    nodepath = '/opt/cndifp/releases/' + payload.name
    configure = replace_binary if replace_existing else with_backup
    if values != configure(old, nodepath) or json.loads(m.helm('get', 'values', 'free5gc-ha', '-o', 'json')) != old:
        raise RuntimeError('staged or current values changed; no deployment modified')
    archive = '/opt/cndifp/archive/' + payload.name
    for path in ((nodepath, archive) if replace_existing else (nodepath, '/opt/cndifp/state/relay')):
        subprocess.run(['docker', 'exec', 'cndifp-ha-control-plane', 'test', '!', '-e', path], check=True, capture_output=True)
    peers = {nf: t.pod(nf)['metadata']['uid'] for nf in ('amf', 'smf', 'upf2', 'db', 'db2', 'db3')}
    subprocess.run(['docker', 'cp', str(payload), 'cndifp-ha-control-plane:' + nodepath], check=True, capture_output=True)
    result['staged_on_node'] = True
    for ue, imsi, remaining in (('ue2', 'imsi-208930000000002', 1), ('ue', 'imsi-208930000000001', 0)):
        t.run('exec', ue + '-0', '--', './nr-cli', imsi, '-e', 'deregister disable-5g')
        wait(lambda: t.snapshot(remaining), 'intentional deregistration ' + ue)
    result['intentional_deregistration_completed'] = True

    def stage(excluded):
        stage_values = dict(values, workloads={k: v for k, v in values['workloads'].items() if k not in excluded})
        path = payload / 'install-stage.json'
        path.write_text(json.dumps(stage_values))
        m.helm('upgrade', 'free5gc-ha', str(t.HERE / 'chart'), '--reset-values', '-f', str(path))

    removed = {'gnb', 'ue', 'ue2'}
    if replace_existing:
        removed.add('relay')
    stage(removed)
    for nf in sorted(removed):
        t.run('wait', '--for=delete', 'pod/' + nf + '-0', '--timeout=60s')
    if replace_existing:
        subprocess.run(['docker', 'exec', 'cndifp-ha-control-plane', 'mkdir', '-m', '700', archive], check=True, capture_output=True)
        subprocess.run(['docker', 'exec', 'cndifp-ha-control-plane', 'mv', '/opt/cndifp/state/relay', archive + '/relay'], check=True, capture_output=True)
        result['previous_socket_journal_archived'] = archive + '/relay'
        stage({'gnb', 'ue', 'ue2'})
    else:
        t.run('delete', 'pod', 'relay-0', '--wait=true', '--timeout=60s')
    wait(lambda: any('N2 HA listening at' in t.run('logs', 'relay-0', '-c', slot) for slot in ('active', 'backup')), 'new relay listener')
    stage({'ue', 'ue2'})
    wait(lambda: 'NG Setup procedure is successful' in t.run('logs', 'gnb-0'), 'new gNB NG Setup')
    result['relay_owner'] = wait(lambda: owner('relay'), 'actual relay owner locks')
    stage({'ue2'})
    wait(lambda: t.snapshot(1), 'UE1 registration')
    stage(set())
    a, s = wait(lambda: t.snapshot(2), 'two new registered UEs')
    result['peer_pods_preserved'] = all(t.pod(nf)['metadata']['uid'] == uid for nf, uid in peers.items())
    result['ping'] = {ue: '5 packets transmitted, 5 received' in t.run('exec', ue + '-0', '--', 'ping', '-n', '-c', '5', '-W', '2', '-I', 'uesimtun0', '10.204.0.1') for ue in ('ue', 'ue2')}
    result.update(amf_ready=a['Ready'], sessions=len(s['Sessions']), upfs=list(s['UPFs']))
    result['passed'] = result['peer_pods_preserved'] and result['amf_ready'] and result['sessions'] == 2 and all(result['ping'].values())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--payload', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--replace-existing', action='store_true')
    args = parser.parse_args()
    result = {'passed': False, 'scope': 'planned initial relay replacement with intentional deregistration and new UE registration; not preserved-session failover'}
    with args.output.open('x') as out:
        try:
            install(args.payload.resolve(), result, args.replace_existing)
        except Exception as exc:
            result['error'] = str(exc)
        json.dump(result, out, indent=2); out.write('\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
