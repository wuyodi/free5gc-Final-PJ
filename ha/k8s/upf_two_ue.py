#!/usr/bin/env python3
"""Restore two existing UE sessions after their single UPF owner fails."""
import argparse
import datetime
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
import takeover as t
import session_soak as soak
from ha_ownership import owner
from paired_upf import stable_identity


def measure(result):
    before_a, before_s = soak.ready_snapshot(2)
    names = list(before_s['UPFs'])
    if len(names) != 1 or names[0] not in ('UPF', 'UPF2'):
        raise RuntimeError('requires two settled UEs on one known UPF; no fault injected')
    nf = names[0].lower()
    before, smf_before = t.pod(nf), t.pod('smf')
    active = owner(nf)
    backup = 'backup' if active == 'active' else 'active'
    if 'running' not in t.status(before, backup).get('state', {}):
        raise RuntimeError('UPF standby unavailable; no fault injected')
    for ue in ('ue', 'ue2'):
        if '3 packets transmitted, 3 received' not in t.run('exec', ue + '-0', '--', 'ping', '-n', '-c', '3', '-W', '2', '-I', 'uesimtun0', '10.204.0.1'):
            raise RuntimeError('baseline traffic failed; no fault injected')
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    result.update(upf=nf, victim=active, traffic={})
    probes = {}
    with tempfile.TemporaryDirectory(prefix='upf-pair-probes-') as directory:
        try:
            for ue in ('ue', 'ue2'):
                output = open(Path(directory) / ue, 'w+')
                process = subprocess.Popen(t.K + ['exec', ue + '-0', '--', 'ping', '-D', '-n', '-c', '300', '-i', '.1', '-W', '2', '-I', 'uesimtun0', '10.204.0.1'], stdout=output, stderr=subprocess.STDOUT, text=True)
                probes[ue] = process, output
            time.sleep(1)
            t.kill_container(t.status(before, active))
            result['fault_injected'] = True
        finally:
            for ue, (process, output) in probes.items():
                try:
                    try: process.wait(timeout=45)
                    except subprocess.TimeoutExpired: process.kill(); process.wait()
                    output.seek(0)
                    text = output.read()
                    packets = re.search(r'(\d+) packets transmitted, (\d+) received', text)
                    result['traffic'][ue] = dict(t.smf.fault.ping_metrics(text), sent=int(packets[1]) if packets else 0, received=int(packets[2]) if packets else 0)
                finally: output.close()
    after_a, after_s = soak.ready_snapshot(2)
    after = t.pod(nf)
    result['pod_preserved'] = after['metadata']['uid'] == before['metadata']['uid']
    result['original_standby_owns'] = owner(nf) == backup and t.status(after, backup)['containerID'] == t.status(before, backup)['containerID']
    result['victim_restarted'] = t.status(after, active)['containerID'] != t.status(before, active)['containerID']
    result['smf_preserved'] = all(t.status(t.pod('smf'), slot)['containerID'] == t.status(smf_before, slot)['containerID'] for slot in ('active', 'backup'))
    result['identity_preserved'] = stable_identity(before_s) == stable_identity(after_s)
    result['nas_refs_preserved'] = t.smf.amf.counts(before_a) == t.smf.amf.counts(after_a) and t.smf.amf.session_refs(before_a) == t.smf.amf.session_refs(after_a)
    logs = t.run('logs', 'smf-0', '-c', owner('smf'), '--since-time', since)
    result['two_sessions_restored'] = 'HA UPF restoration completed: sessions=2' in logs
    events = ('Sending Initial Registration', 'Authentication Request received', 'Sending PDU Session Establishment Request', 'Radio link failure detected')
    result['unexpected_ue_events'] = {ue: {event: log.count(event) for event in events} for ue in ('ue', 'ue2') for log in [t.run('logs', ue + '-0', '--since-time', since)]}
    checks = ('pod_preserved', 'original_standby_owns', 'victim_restarted', 'smf_preserved', 'identity_preserved', 'nas_refs_preserved', 'two_sessions_restored')
    result['functional_passed'] = all(result[k] for k in checks) and not any(n for events in result['unexpected_ue_events'].values() for n in events.values())
    result['below_1s'] = all(v['sent'] == 300 and v['reply_window_bounded'] and v['max_observed_reply_gap_ms'] is not None and v['max_observed_reply_gap_ms'] < 1000 for v in result['traffic'].values())
    if result['functional_passed']:
        result['release'] = t.release_check('ue2', 2, preflight=soak.ready_snapshot)
        result['functional_passed'] = result['release']['passed']
    result['passed'] = result['functional_passed'] and result['below_1s']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = {'passed': False, 'scope': 'single VM, two UEs, one UPF owner SIGKILL; Pod and SMF survive; usage gap not restored'}
    with args.output.open('x') as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try: measure(result)
            except Exception as exc: result.update(passed=False, error=str(exc))
        result['scheduling'] = monitor.data
        result['passed'] = result['passed'] and monitor.data['max_sample_gap_ms'] < 1000
        json.dump(result, out, indent=2); out.write('\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
