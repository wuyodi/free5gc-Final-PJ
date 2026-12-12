#!/usr/bin/env python3
"""Common two-UE observation for upstream and HA; never requires a checkpoint."""
import argparse
import datetime
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time

import takeover as t
from ha_ownership import owner

GATEWAY = '10.204.0.1'


def configure(namespace, gateway):
    global GATEWAY
    if len(namespace) > 63 or not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]*[a-z0-9])?', namespace):
        raise ValueError('invalid Kubernetes namespace')
    address = str(ipaddress.IPv4Address(gateway))
    t.K = t.K[:-1] + [namespace]
    GATEWAY = address


UES = {'ue': 'imsi-208930000000001', 'ue2': 'imsi-208930000000002'}
EVENTS = ('Sending Initial Registration', 'Authentication Request received',
          'Sending PDU Session Establishment Request', 'Radio link failure detected')


def session(text):
    ids = re.findall(r'^PDU Session(\d+):\s*$', text, re.M)
    states = re.findall(r'^ state: (\S+)\s*$', text, re.M)
    addresses = re.findall(r'^ address: (\S+)\s*$', text, re.M)
    if len(ids) != 1 or states != ['PS-ACTIVE'] or len(addresses) != 1:
        raise RuntimeError('requires exactly one active IPv4 Session per UE')
    address = ipaddress.IPv4Address(addresses[0])
    if not 1 <= int(ids[0]) <= 15:
        raise RuntimeError('invalid Session ID')
    return {'id': int(ids[0]), 'address': str(address)}


def sessions():
    return {ue: session(t.run('exec', ue + '-0', '--', './nr-cli', imsi, '-e', 'ps-list'))
            for ue, imsi in UES.items()}


def traffic(output):
    counts = re.search(r'(\d+) packets transmitted, (\d+) received', output)
    sent, received = map(int, counts.groups()) if counts else (0, 0)
    result = dict(t.smf.fault.ping_metrics(output), sent=sent, received=received)
    result['loss_percent'] = round(100 * (sent - received) / sent, 3) if sent else None
    # An unbounded window must not look like a short recovery based on pre-fault replies.
    result['bounded_max_reply_gap_ms'] = result['max_observed_reply_gap_ms'] if result['reply_window_bounded'] else None
    return result


def final_ping(ue):
    try:
        output = t.run('exec', ue + '-0', '--', 'ping', '-n', '-c', '5', '-W', '2', '-I', 'uesimtun0', GATEWAY)
    except subprocess.CalledProcessError as exc:
        # Expected packet loss is a measured failure, not a broken measurement tool.
        if exc.returncode == 1 and re.search(r'5 packets transmitted, \d+ received', exc.output or ''):
            return False
        raise
    return '5 packets transmitted, 5 received' in output


def measure(result, nf, binary_sha256, inject):
    if nf not in ('amf', 'smf', 'upf2') or not re.fullmatch('[a-f0-9]{64}', binary_sha256):
        raise ValueError('known NF and full expected binary SHA256 required')
    before = t.pod(nf)
    slots = {c['name'] for c in before['spec']['containers']}
    if slots not in ({'active'}, {'active', 'backup'}):
        raise RuntimeError('unsupported container layout; no fault injected')
    active = owner(nf) if 'backup' in slots else 'active'
    executable = './upf' if nf == 'upf2' else './' + nf
    for slot in sorted(slots):
        actual = t.run('exec', nf + '-0', '-c', slot, '--', 'sha256sum', executable).split()[0]
        if actual != binary_sha256:
            raise RuntimeError('binary differs from expected; no fault injected')
    initial = sessions()
    if len({s['address'] for s in initial.values()}) != 2:
        raise RuntimeError('duplicate UE address; no fault injected')
    peers = {p: t.pod(p)['metadata']['uid'] for p in ('amf', 'smf', 'upf2', 'relay', 'gnb', 'ue', 'ue2') if p != nf}
    for ue in UES:
        if '3 packets transmitted, 3 received' not in t.run('exec', ue + '-0', '--', 'ping', '-n', '-c', '3', '-W', '2', '-I', 'uesimtun0', GATEWAY):
            raise RuntimeError('baseline ping failed; no fault injected')
    result.update(binary_sha256=binary_sha256, initial_sessions=initial, owner_before=active,
                  container_count=len(slots), pod_spec_sha256=hashlib.sha256(json.dumps(before['spec'], sort_keys=True).encode()).hexdigest())
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    result['started_at'] = since
    victim = t.status(before, active)
    probes, files = {}, {}
    result['traffic'] = {}
    try:
        for ue in UES:
            files[ue] = tempfile.TemporaryFile(mode='w+')
            probes[ue] = subprocess.Popen(t.K + ['exec', ue + '-0', '--', 'ping', '-D', '-n', '-c', '300', '-i', '.1', '-W', '2', '-I', 'uesimtun0', GATEWAY], stdout=files[ue], stderr=subprocess.STDOUT, text=True)
        time.sleep(1)
        if any(p.poll() is not None for p in probes.values()):
            raise RuntimeError('probe exited before fault; no fault injected')
        if inject:
            result['fault_at'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
            t.kill_container(victim)
            result['fault_injected'] = True
        deadline = time.monotonic() + 45
        for probe in probes.values():
            probe.wait(timeout=max(.1, deadline - time.monotonic()))
    finally:
        for ue, file in files.items():
            probe = probes.get(ue)
            if probe is not None and probe.poll() is None:
                probe.kill()
                probe.wait(timeout=5)
            file.seek(0)
            result['traffic'][ue] = traffic(file.read())
            file.close()
    after = t.pod(nf)
    result['same_pod'] = before['metadata']['uid'] == after['metadata']['uid']
    result['peers_preserved'] = all(t.pod(p)['metadata']['uid'] == uid for p, uid in peers.items())
    result['victim_restarted'] = t.status(after, active)['containerID'] != victim['containerID']
    result['restart_delta'] = t.status(after, active)['restartCount'] - victim['restartCount']
    result['unexpected_ue_events'] = {}
    for ue in UES:
        log = t.run('logs', ue + '-0', '--since-time', since)
        result['unexpected_ue_events'][ue] = {event: log.count(event) for event in EVENTS}
    try:
        result['sessions_preserved'] = sessions() == initial
    except RuntimeError:
        result['sessions_preserved'] = False
    # Deliberate release comes after continuity observation and has its own event window.
    release_since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    t.run('exec', 'ue2-0', '--', './nr-cli', UES['ue2'], '-e', 'ps-release ' + str(initial['ue2']['id']))
    release = {'command_received': False, 'replacement_established': False}
    for _ in range(40):
        log = t.run('logs', 'ue2-0', '--since-time', release_since)
        release.update(command_received='PDU Session Release Command received' in log,
                       replacement_established='PDU Session establishment is successful' in log)
        if all(release.values()):
            break
        time.sleep(.5)
    result['release'] = release
    result['final_ping'] = {ue: final_ping(ue) for ue in UES}
    try:
        final = sessions()
        result['other_session_preserved'] = final['ue'] == initial['ue']
    except RuntimeError:
        result['other_session_preserved'] = False
    result['completed'] = True
    result['service_continuity_passed'] = (result['same_pod'] and result['peers_preserved'] and result['sessions_preserved']
        and all(v['sent'] == 300 and v['reply_window_bounded'] and v['bounded_max_reply_gap_ms'] is not None and v['bounded_max_reply_gap_ms'] < 1000 for v in result['traffic'].values())
        and not any(n for events in result['unexpected_ue_events'].values() for n in events.values()) and all(release.values())
        and all(result['final_ping'].values()) and result['other_session_preserved']
        and (result['victim_restarted'] if inject else result['restart_delta'] == 0))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--namespace', default='free5gc-ha')
    parser.add_argument('--gateway', default='10.204.0.1')
    parser.add_argument('--nf', choices=('amf', 'smf', 'upf2'), required=True)
    parser.add_argument('--binary-sha256', required=True)
    parser.add_argument('--inject', action='store_true')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    configure(args.namespace, args.gateway)
    result = {'completed': False, 'passed': False, 'fault_injected': False,
              'namespace': args.namespace, 'gateway': GATEWAY,
              'scope': 'single target NF, two UEs, external Session/control observations; not proof of internal NAS or PFCP identity preservation'}
    with args.output.open('x') as output:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try:
                measure(result, args.nf, args.binary_sha256, args.inject)
            except Exception as exc:
                result['error'] = str(exc)
        result['scheduling'] = monitor.data
        result['passed'] = result.get('service_continuity_passed', False) and monitor.data['max_sample_gap_ms'] < 1000
        json.dump(result, output, indent=2)
        output.write('\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
