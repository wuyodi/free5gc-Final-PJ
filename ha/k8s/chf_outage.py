#!/usr/bin/env python3
"""Temporarily reject SMF-to-CHF traffic, release UE2, then verify durable cleanup."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import select
import subprocess
import tempfile
import time
import uuid

import baseline_probe
import ha_ownership
import multi_ue
import n4_partition
import report_replay
import session_soak
import takeover as t


def rule(tag):
    if not re.fullmatch(r'cndifp-chf-[a-f0-9]{32}', tag):
        raise ValueError('invalid CHF fault tag')
    return ['OUTPUT', '-s', '10.204.0.2', '-d', '10.204.0.16', '-p', 'tcp', '--dport', '8000',
            '-m', 'comment', '--comment', tag, '-j', 'REJECT', '--reject-with', 'tcp-reset']


# The node-side watchdog remains effective if the Python/Docker client disappears.
FAULT = r'''
set -eu
tag=$1
shift
cleanup() { iptables -w 2 -D "$@" 2>/dev/null || true; }
iptables -w 2 -I "$@"
(sleep 20; cleanup "$@") >/dev/null 2>&1 &
guard=$!
trap 'cleanup "$@"; kill "$guard" 2>/dev/null || true' EXIT
trap 'exit 143' HUP INT TERM
echo rule_installed=1
sleep 15
iptables -w 2 -nvx -L OUTPUT | awk -v tag="$tag" 'index($0,tag) {print "rejected_packets=" $1}'
cleanup "$@"
if iptables -w 2 -C "$@" 2>/dev/null; then exit 1; fi
echo rule_removed=1
'''


def release_summary(cp, ref):
    if cp.get('Version') not in (5, 6) or not isinstance(cp.get('ChargingReleases'), dict):
        raise RuntimeError('requires v5/v6 release outbox')
    task = cp['ChargingReleases'].get(ref)
    if task is None:
        return None
    if any(s['Fields']['Ref'] == ref for s in cp.get('Sessions') or []):
        raise RuntimeError('release task still overlaps a live Session')
    pending = task['Pending']
    kind = pending['Kind']
    sequence = pending['Body']['invocationSequenceNumber']
    if kind not in (1, 2) or sequence < 0 or (kind == 1 and not task.get('Final')):
        raise RuntimeError('unexpected cleanup task')
    return {'kind': kind, 'sequence': sequence,
            'pending_sha256': hashlib.sha256(json.dumps(pending, sort_keys=True, separators=(',', ':')).encode()).hexdigest(),
            'ordered_final': bool(task.get('Final'))}


def fault_proof(output):
    lines = output.splitlines()
    counters = [int(x.split('=', 1)[1]) for x in lines if x.startswith('rejected_packets=')]
    if len(counters) != 1 or counters[0] < 1 or lines.count('rule_removed=1') != 1:
        raise RuntimeError('CHF rejection or rule cleanup was not proven')
    return counters[0]


def network_path(info):
    paths = [n.get('path', '') for n in info.get('Spec', {}).get('linux', {}).get('namespaces', []) if n.get('type') == 'network']
    if len(paths) != 1 or not re.fullmatch(r'/proc/[1-9][0-9]*/ns/net', paths[0]):
        raise RuntimeError('unexpected Pod network namespace path')
    return paths[0]


def stable_namespace():
    owner_ns = n4_partition.namespace('smf', '10.204.0.2')
    cid = t.status(t.pod('smf'), ha_ownership.owner('smf'))['containerID'].removeprefix('containerd://')
    if not re.fullmatch(r'[a-f0-9]{64}', cid):
        raise RuntimeError('invalid SMF container identity')
    node = ['docker', 'exec', 'cndifp-ha-control-plane']
    info = json.loads(subprocess.check_output(node + ['ctr', '-n', 'k8s.io', 'containers', 'info', cid], text=True))
    path = network_path(info)
    inodes = subprocess.check_output(node + ['stat', '-Lc', '%i', path, '/proc/' + owner_ns[-2] + '/ns/net'], text=True).split()
    if len(inodes) != 2 or inodes[0] != inodes[1]:
        raise RuntimeError('Pod and owner network namespaces differ')
    return node + ['nsenter', '--net=' + path]


def handoff_ready(samples):
    return len(samples) >= 2 and len({s['pending_sha256'] for s in samples}) == 1


def usage_summary(cp, released_ref):
    sessions = [s['Fields'] for s in cp['Sessions'] if s['Fields']['Ref'] != released_ref]
    if len(sessions) != 1:
        raise RuntimeError('expected one surviving Session')
    reports = sessions[0].get('UrrReports') or []
    identities = {(r['UpfId'], r['UrrId'], r['URSEQN']) for r in reports if r.get('URSEQN') is not None}
    return {'reports': len(reports), 'volume': sum(r['TotalVolume'] for r in reports),
            'zero_volume_reports': sum(r['TotalVolume'] == 0 for r in reports),
            'trigger_types': dict(Counter(r.get('ReportTpye', '') for r in reports)),
            'urr_counts': dict(Counter(str(r['UrrId']) for r in reports)),
            'identities': sorted(hashlib.sha256(json.dumps(x).encode()).hexdigest() for x in identities)}


def usage_grew(samples):
    return len(samples) >= 2 and any(s['reports'] > samples[0]['reports'] and
        s['volume'] > samples[0]['volume'] and set(s['identities']) > set(samples[0]['identities'])
        for s in samples[1:])


def measure(result, pending_update=False, handoff=False, startup_usage=False):
    if startup_usage and not handoff:
        raise ValueError('startup usage requires handoff')
    before_a, before = session_soak.ready_snapshot(2)
    if before['Version'] not in (5, 6) or before['ChargingReleases']:
        raise RuntimeError('requires clean v5/v6 with empty outbox; no fault injected')
    selected = [s for s in before['Sessions'] if s['Fields']['Identifier'] == multi_ue.subscriber(2)[0]]
    if len(selected) != 1 or not selected[0]['Fields'].get('ChargingDataRef'):
        raise RuntimeError('UE2 charging Session unavailable; no fault injected')
    ref = selected[0]['Fields']['Ref']
    other = lambda cp: {'Sessions': [s for s in cp['Sessions'] if s['Fields']['Ref'] != ref and s['Fields']['Identifier'] != multi_ue.subscriber(2)[0]]}
    original_other = t.smf.session_identity(other(before))
    def peer_state(nf):
        pod = t.pod(nf)
        return (pod['metadata']['uid'], sorted((s['name'], s['containerID'], s['restartCount']) for s in pod['status']['containerStatuses']))
    peers = {nf: peer_state(nf) for nf in ('amf', 'smf', 'upf2', 'relay', 'chf', 'ue')}
    smf_owner = ha_ownership.owner('smf')
    before_smf = t.pod('smf')
    original_smf_status = t.status(before_smf, smf_owner)
    original_smf = original_smf_status['containerID']
    standby = 'backup' if smf_owner == 'active' else 'active'
    if handoff:
        peers.pop('smf')
    if not all(baseline_probe.final_ping(ue) for ue in ('ue', 'ue2')):
        raise RuntimeError('baseline traffic failed; no fault injected')
    ns = stable_namespace()
    tag = 'cndifp-chf-' + uuid.uuid4().hex
    scoped = rule(tag)
    result['outbox_observations'] = []
    if startup_usage:
        result['startup_usage_observations'] = []
    with tempfile.TemporaryFile(mode='w+') as traffic:
        probe = subprocess.Popen(t.K + ['exec', 'ue-0', '--', 'ping', '-D', '-n', '-c', '300', '-i', '.1', '-W', '2', '-I', 'uesimtun0', '10.204.0.1'], stdout=traffic, stderr=subprocess.STDOUT, text=True)
        fault = None
        try:
            if probe.poll() is not None:
                raise RuntimeError('traffic probe exited early; no fault injected')
            fault = subprocess.Popen(ns + ['sh', '-c', FAULT, 'chf-fault', tag] + scoped, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            if not select.select([fault.stdout], [], [], 5)[0] or fault.stdout.readline().strip() != 'rule_installed=1':
                raise RuntimeError('CHF fault did not confirm installation; no UE released')
            result['fault_injected'] = True
            expected_pending = None
            if pending_update:
                result['pending_update_probe_payload_bytes'] = 1200
                sent = t.run('exec', 'ue2-0', '--', 'ping', '-n', '-c', '5', '-s', '1200', '-i', '.1', '-W', '2', '-I', 'uesimtun0', '10.204.0.1')
                if '5 packets transmitted, 5 received' not in sent:
                    raise RuntimeError('UE2 traffic did not survive CHF rejection; no deregistration issued')
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    cp = report_replay.settled(deadline)
                    fields = next(s['Fields'] for s in cp['Sessions'] if s['Fields']['Ref'] == ref)
                    pending = fields.get('PendingCharging')
                    if pending and pending['Kind'] == 1:
                        expected_pending = hashlib.sha256(json.dumps(pending, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
                        result['pre_release_pending_update'] = True
                        break
                    time.sleep(.1)
                if expected_pending is None:
                    raise RuntimeError('no pending update observed; no deregistration issued')
            t.run('exec', 'ue2-0', '--', './nr-cli', multi_ue.subscriber(2)[0], '-e', 'deregister disable-5g')
            result['intentional_ue2_deregistration'] = True
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline and fault.poll() is None:
                try:
                    standby_before = startup_usage and result.get('handoff_injected') and ha_ownership.owner('smf') == standby
                    cp = report_replay.checkpoint()
                    summary = release_summary(cp, ref)
                    if summary is not None:
                        result['outbox_observations'].append(summary)
                        if standby_before and ha_ownership.owner('smf') == standby:
                            if subprocess.run(ns + ['iptables', '-w', '2', '-C'] + scoped, capture_output=True).returncode == 0:
                                result['startup_usage_observations'].append(usage_summary(cp, ref))
                        if handoff and not result.get('handoff_injected') and handoff_ready(result['outbox_observations']):
                            if subprocess.run(ns + ['iptables', '-w', '2', '-C'] + scoped, capture_output=True).returncode != 0:
                                raise RuntimeError('CHF fault already ended; no owner stopped')
                            if ha_ownership.owner('smf') != smf_owner or t.status(t.pod('smf'), smf_owner)['containerID'] != original_smf:
                                raise RuntimeError('SMF owner changed before injection')
                            t.kill_container(original_smf_status, 'SIGTERM')
                            result['handoff_injected'] = True

                except subprocess.CalledProcessError:
                    pass  # The checkpoint can be dirty while a request completes.
                time.sleep(.25)
            stdout, stderr = fault.communicate(timeout=10)
            if fault.returncode:
                raise RuntimeError('node-side CHF fault failed: ' + stderr[-300:])
            result['rejected_packets'] = fault_proof(stdout)
            result['rule_removed'] = subprocess.run(ns + ['iptables', '-w', '2', '-C'] + scoped, capture_output=True).returncode == 1
            if not result['rule_removed']:
                raise RuntimeError('fault rule still present')
            samples = result['outbox_observations']
            result['stable_persisted_request'] = len(samples) >= 2 and len({s['pending_sha256'] for s in samples}) == 1
            if pending_update:
                result['ordered_update_preserved'] = bool(samples) and all(s['kind'] == 1 and s['ordered_final'] and s['pending_sha256'] == expected_pending for s in samples)
                result['stable_persisted_request'] = result['stable_persisted_request'] and result['ordered_update_preserved']
            if not result['stable_persisted_request']:
                raise RuntimeError('did not observe the same detached request twice during outage')
            deadline = time.monotonic() + 30
            while True:
                cp = report_replay.settled(time.monotonic() + 5)
                if not cp['ChargingReleases'] and len(cp['Sessions']) == 1 and not any(s['Fields'].get('PendingCharging') or s['Fields'].get('UrrReports') for s in cp['Sessions']):
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError('CHF cleanup did not settle after connectivity returned')
                time.sleep(.5)
            result['original_ue1_session_preserved'] = t.smf.session_identity(other(cp)) == original_other
            result['outbox_empty_after_recovery'] = True
            if startup_usage:
                result['startup_usage_grew'] = usage_grew(result['startup_usage_observations'])
                result['usage_empty_after_recovery'] = not any(s['Fields'].get('UrrReports') for s in cp['Sessions'])
            session_soak.ready_snapshot(1)
            t.run('delete', 'pod', 'ue2-0', '--wait=true', '--timeout=30s')
            t.run('wait', '--for=condition=Ready', 'pod/ue2-0', '--timeout=60s')
            multi_ue.wait_pair(2)
            _, final = session_soak.ready_snapshot(2)
            result['restored_two_ues'] = True
            result['outbox_remaining'] = len(final['ChargingReleases'])
            result['pending_remaining'] = sum(s['Fields'].get('PendingCharging') is not None for s in final['Sessions'])
            result['peers_preserved'] = all(peer_state(nf) == state for nf, state in peers.items())
            result['original_ue1_session_preserved'] = result['original_ue1_session_preserved'] and t.smf.session_identity(other(final)) == original_other
            result['smf_owner_preserved'] = ha_ownership.owner('smf') == smf_owner and t.status(t.pod('smf'), smf_owner)['containerID'] == original_smf
            if handoff:
                after_smf = t.pod('smf')
                after_owner = ha_ownership.owner('smf')
                result['restart_deltas'] = {slot: t.status(after_smf, slot)['restartCount'] - t.status(before_smf, slot)['restartCount'] for slot in ('active', 'backup')}
                result['original_standby_owns'] = after_owner == standby and t.status(after_smf, standby)['containerID'] == t.status(before_smf, standby)['containerID']
                result['normal_owner_exit'] = t.status(after_smf, smf_owner).get('lastState', {}).get('terminated', {}).get('exitCode') == 0
                result['same_smf_pod'] = after_smf['metadata']['uid'] == before_smf['metadata']['uid']
                result['handoff_passed'] = bool(result.get('handoff_injected')) and result['original_standby_owns'] and result['normal_owner_exit'] and result['same_smf_pod'] and result['restart_deltas'] == {smf_owner:1, standby:0}
            result['ping'] = {ue: baseline_probe.final_ping(ue) for ue in ('ue', 'ue2')}
        finally:
            if fault is not None and fault.poll() is None:
                # Wait for the bounded node-side cleanup; never leave a deliberate fault behind.
                try: fault.communicate(timeout=25)
                except subprocess.TimeoutExpired:
                    subprocess.run(ns + ['iptables', '-w', '2', '-D'] + scoped, capture_output=True)
                    fault.kill(); fault.communicate(timeout=5)
            check = subprocess.run(ns + ['iptables', '-w', '2', '-C'] + scoped, capture_output=True)
            if check.returncode == 0:
                subprocess.run(ns + ['iptables', '-w', '2', '-D'] + scoped, check=True, capture_output=True)
            result['cleanup_verified'] = subprocess.run(ns + ['iptables', '-w', '2', '-C'] + scoped, capture_output=True).returncode == 1
            try: probe.wait(timeout=45)
            except subprocess.TimeoutExpired: probe.kill(); probe.wait(timeout=5)
            traffic.seek(0)
            output = traffic.read()
            result['ue1_traffic'] = dict(t.smf.fault.ping_metrics(output), all_received='300 packets transmitted, 300 received' in output)
    result['passed'] = all(result.get(k) for k in ('cleanup_verified', 'rule_removed', 'stable_persisted_request', 'original_ue1_session_preserved', 'outbox_empty_after_recovery', 'restored_two_ues', 'peers_preserved', ('handoff_passed' if handoff else 'smf_owner_preserved'))) and result['outbox_remaining'] == result['pending_remaining'] == 0 and all(result['ping'].values()) and result['ue1_traffic']['all_received'] and result['ue1_traffic']['reply_window_bounded']
    if startup_usage:
        result['passed'] = result['passed'] and result.get('startup_usage_grew', False) and result.get('usage_empty_after_recovery', False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--pending-update', action='store_true')
    parser.add_argument('--handoff', action='store_true')
    parser.add_argument('--startup-usage', action='store_true')
    args = parser.parse_args()
    if args.startup_usage and not args.handoff:
        parser.error('--startup-usage requires --handoff')
    result = {'passed': False, 'scope': '15-second SMF-to-live-CHF TCP rejection with intentional UE2 deregistration and recreation; UE1 continuity; no CHF restart or arbitrary dirty recovery'}
    if args.pending_update:
        result['scope'] = '15-second live CHF network rejection with pending update before UE2 deregistration, ordered final termination and recreation; UE1 continuity; no CHF restart'
    if args.handoff:
        result['scope'] += '; SIGTERM owner handoff with nonempty outbox while CHF still unavailable, original standby must survive'
    if args.startup_usage:
        result['scope'] += '; require new queued usage identities and positive volume after standby owns while CHF is blocked, then empty queue after recovery; not complete accounting proof'
    with args.output.open('x') as output:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try: measure(result, args.pending_update, args.handoff, args.startup_usage)
            except Exception as error: result.update(passed=False, error=str(error))
        result['scheduling'] = monitor.data
        result['passed'] = result['passed'] and monitor.data['max_sample_gap_ms'] < 1000
        json.dump(result, output, indent=2); output.write('\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
