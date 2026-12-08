#!/usr/bin/env python3
"""Install a local UPF standby to avoid waiting for kubelet after an owner crash."""
import argparse
import datetime
import json
from pathlib import Path
import shutil
import subprocess
import time
import integrated
from upf_ha_config import with_backup
import multi_ue as m
from paired_upf import stable_identity
import takeover as t


def enable(payload, result):
    before_a, before_s = t.snapshot(2)
    for ue in ('ue', 'ue2'):
        if '3 packets transmitted, 3 received' not in t.run('exec', ue + '-0', '--', 'ping', '-n', '-c', '3', '-W', '2', '-I', 'uesimtun0', '10.204.0.1'):
            raise RuntimeError('baseline traffic failed; no deployment changed')
    old = t.pod('upf')
    peers = {nf: t.pod(nf)['metadata']['uid'] for nf in ('amf', 'smf', 'relay', 'ue', 'ue2')}
    t.run('exec', 'upf-0', '-c', 'active', '--', 'flock', '--version')
    nodepath = '/opt/cndifp/releases/' + payload.name
    values = with_backup(json.loads(m.helm('get', 'values', 'free5gc-ha', '-o', 'json')), nodepath)
    payload.mkdir(mode=0o700)
    shutil.copy2(t.HERE / 'upf-owner.sh', payload / 'upf-owner.sh')
    path = payload / 'values.json'
    path.write_text(json.dumps(values))
    subprocess.run(['docker', 'exec', 'cndifp-ha-control-plane', 'test', '!', '-e', nodepath], check=True)
    subprocess.run(['docker', 'cp', str(payload), 'cndifp-ha-control-plane:' + nodepath], check=True)
    m.helm('upgrade', 'free5gc-ha', str(t.HERE / 'chart'), '--reset-values', '-f', str(path))
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    probes = {}
    result['traffic'] = {}
    try:
        for ue in ('ue', 'ue2'):
            probes[ue] = subprocess.Popen(t.K + ['exec', ue + '-0', '--', 'ping', '-D', '-n', '-c', '600', '-i', '.1', '-W', '2', '-I', 'uesimtun0', '10.204.0.1'], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        t.run('delete', 'pod', 'upf-0', '--wait=true', '--timeout=50s')
        for _ in range(80):
            try:
                owner = integrated.owner('upf')
                log = t.run('logs', 'smf-0', '-c', integrated.owner('smf'), '--since-time', since)
                if 'HA UPF restoration completed: sessions=2' in log:
                    after_a, after_s = t.snapshot(2)
                    break
            except (RuntimeError, subprocess.CalledProcessError, KeyError):
                pass
            time.sleep(.5)
        else:
            raise RuntimeError('UPF standby deployment did not restore both sessions')
    finally:
        for ue, probe in probes.items():
            try:
                output, _ = probe.communicate(timeout=75)
            except subprocess.TimeoutExpired:
                probe.kill()
                output, _ = probe.communicate()
            result['traffic'][ue] = t.smf.fault.ping_metrics(output)
    after = t.pod('upf')
    backup = 'backup' if owner == 'active' else 'active'
    state = t.status(after, backup)['state']['running']
    result.update(owner=owner, standby_waiting='UPF HA waiting for local owner' in t.run('logs', 'upf-0', '-c', backup, '--since-time', state['startedAt']),
        new_upf_pod=old['metadata']['uid'] != after['metadata']['uid'],
        peers_preserved=all(t.pod(nf)['metadata']['uid'] == uid for nf, uid in peers.items()),
        amf_refs_preserved=t.smf.amf.session_refs(before_a) == t.smf.amf.session_refs(after_a),
        counts_preserved=t.smf.amf.counts(before_a) == t.smf.amf.counts(after_a),
        session_identity_preserved=stable_identity(before_s) == stable_identity(after_s))
    checks = ('standby_waiting', 'new_upf_pod', 'peers_preserved', 'amf_refs_preserved', 'counts_preserved', 'session_identity_preserved')
    if not all(result[k] for k in checks):
        raise RuntimeError('UPF standby installation invariants failed')
    result['release'] = t.release_check('ue2', 2)
    result['passed'] = result['release']['passed'] and all(x['reply_window_bounded'] for x in result['traffic'].values())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--payload', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = {'passed': False, 'scope': 'planned whole UPF Pod replacement to install local standby; measured installation interruption is separate from subsequent container-fault target'}
    with args.output.open('x') as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try:
                enable(args.payload.resolve(), result)
            except Exception as exc:
                result.update(passed=False, error=str(exc))
        result['scheduling'] = monitor.data
        result['passed'] = result['passed'] and monitor.data['max_sample_gap_ms'] < 1000
        json.dump(result, out, indent=2)
        out.write('\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
