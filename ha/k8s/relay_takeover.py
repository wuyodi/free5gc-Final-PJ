#!/usr/bin/env python3
"""Kill the local relay owner and verify both original SCTP legs and UE sessions."""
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
import integrated
import n2_partition as n2

SOCKETS = r'''for fd in /proc/1/fd/*; do link=$(readlink "$fd"); case "$link" in socket:*) echo "$link";; esac; done'''


def holds_pair(slot, state):
    expected = {row[1] for row in state['relay']}
    if len(expected) != 2:
        raise RuntimeError('requires exactly two established relay sockets')
    actual = set(re.findall(r'socket:\[(\d+)\]', t.run('exec', 'relay-0', '-c', slot, '--', 'sh', '-ec', SOCKETS)))
    return expected <= actual


def wait(check, message):
    for _ in range(120):
        try:
            if check(): return
        except (RuntimeError, subprocess.CalledProcessError, KeyError):
            pass
        time.sleep(.25)
    raise RuntimeError(message)


def measure(result):
    before_a, before_s = soak.ready_snapshot(2)
    active = integrated.owner('relay')
    backup = 'backup' if active == 'active' else 'active'
    sockets = n2.sctp_state()
    if not holds_pair(active, sockets) or not holds_pair(backup, sockets):
        raise RuntimeError('both relay slots must hold the original pair; no fault injected')
    before = t.pod('relay')
    peers = {nf: t.pod(nf)['metadata']['uid'] for nf in ('amf', 'smf', 'upf2', 'gnb', 'ue', 'ue2')}
    for ue in ('ue', 'ue2'):
        if '3 packets transmitted, 3 received' not in t.run('exec', ue + '-0', '--', 'ping', '-n', '-c', '3', '-W', '2', '-I', 'uesimtun0', '10.204.0.1'):
            raise RuntimeError('baseline traffic failed; no fault injected')
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    result.update(victim=active, expected_owner=backup, standby_holds_both_sockets=True, traffic={})
    probes = {}
    with tempfile.TemporaryDirectory(prefix='relay-probes-') as directory:
        try:
            for ue in ('ue', 'ue2'):
                output = open(Path(directory) / ue, 'w+')
                probe = subprocess.Popen(t.K + ['exec', ue + '-0', '--', 'ping', '-D', '-n', '-c', '300', '-i', '.1', '-W', '2', '-I', 'uesimtun0', '10.204.0.1'], stdout=output, stderr=subprocess.STDOUT, text=True)
                probes[ue] = probe, output
            time.sleep(.5)
            if t.run('exec', 'relay-0', '-c', active, '--', 'head', '-c', '1', '/ha-relay/relay-owner.lock') != '0':
                raise RuntimeError('relay transaction in flight; no fault injected')
            t.kill_container(t.status(before, active))
            result['fault_injected'] = True
            wait(lambda: integrated.owner('relay') == backup, 'original standby did not become owner')
            result['original_standby_owns'] = t.status(t.pod('relay'), backup)['containerID'] == t.status(before, backup)['containerID']
        finally:
            for ue, (probe, output) in probes.items():
                try:
                    try: probe.wait(timeout=45)
                    except subprocess.TimeoutExpired: probe.kill(); probe.wait()
                    output.seek(0); text = output.read()
                    result['traffic'][ue] = dict(t.smf.fault.ping_metrics(text), all_received='300 packets transmitted, 300 received' in text)
                finally: output.close()
    wait(lambda: holds_pair(active, sockets), 'restarted standby did not retain original sockets')
    after_a, after_s = soak.ready_snapshot(2)
    result['sctp_identity_preserved'] = n2.sctp_state() == sockets
    result['relay_pod_preserved'] = t.pod('relay')['metadata']['uid'] == before['metadata']['uid']
    result['peers_preserved'] = all(t.pod(nf)['metadata']['uid'] == uid for nf, uid in peers.items())
    result['victim_container_restarted'] = t.status(t.pod('relay'), active)['containerID'] != t.status(before, active)['containerID']
    result['refs_counts_preserved'] = t.smf.amf.session_refs(before_a) == t.smf.amf.session_refs(after_a) and t.smf.amf.counts(before_a) == t.smf.amf.counts(after_a)
    result['session_identity_preserved'] = t.smf.session_identity(before_s) == t.smf.session_identity(after_s)
    result['standby_rebuilt'] = holds_pair(active, sockets)
    events = ('Sending Initial Registration', 'Authentication Request received', 'Sending PDU Session Establishment Request', 'Radio link failure detected')
    result['unexpected_ue_events'] = {ue: {event: log.count(event) for event in events} for ue in ('ue', 'ue2') for log in [t.run('logs', ue + '-0', '--since-time', since)]}
    checks = ('original_standby_owns', 'sctp_identity_preserved', 'relay_pod_preserved', 'peers_preserved', 'victim_container_restarted', 'refs_counts_preserved', 'session_identity_preserved', 'standby_rebuilt')
    result['passed'] = all(result[k] for k in checks) and all(v['all_received'] and v['reply_window_bounded'] for v in result['traffic'].values()) and not any(v for events in result['unexpected_ue_events'].values() for v in events.values())
    if result['passed']:
        result['release'] = t.release_check('ue2', 2, preflight=soak.ready_snapshot)
        result['passed'] = result['release']['passed']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = {'passed': False, 'scope': 'single-VM same-Pod relay owner container SIGKILL at a settled boundary; original socket holders and namespace survive'}
    with args.output.open('x') as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try: measure(result)
            except Exception as exc: result.update(passed=False, error=str(exc))
        result['scheduling'] = monitor.data
        result['passed'] = result['passed'] and monitor.data['max_sample_gap_ms'] < 1000
        json.dump(result, out, indent=2); out.write('\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
