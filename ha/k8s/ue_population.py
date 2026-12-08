#!/usr/bin/env python3
"""Increase synthetic UE population, observe concurrent traffic, return to two UEs."""
import argparse
import itertools
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time

import multi_ue as multi
import takeover as t
import baseline_probe as probe
import session_soak as soak
from ha_ownership import owner


def names(total):
    if total not in (4, 8, 16):
        raise ValueError('population stages are 4, 8 or 16 UEs')
    return ('ue',) + tuple('ue' + str(i) for i in range(2, total + 1))


def distinct_resources(checkpoint):
    resources = [multi.smf_allocations.resource_sets(s) for s in checkpoint['Sessions']]
    return {key: all(a[key].isdisjoint(b[key]) for a, b in itertools.combinations(resources, 2))
            for key in resources[0]}


def takeovers(result, ues):
    result['takeovers'] = {}
    for nf in ('amf', 'smf'):
        before = soak.containers()
        data = t.phase(nf, owner(nf), ues, preflight=soak.ready_snapshot)
        result['takeovers'][nf] = data
        if not data['passed']:
            raise RuntimeError(nf + ' takeover failed; no further faults injected')
        data['release'] = t.release_check('ue2', len(ues), preflight=soak.ready_snapshot)
        after = soak.containers()
        data['peer_containers_preserved'] = all(after[name] == value for name, value in before.items() if name != nf)
        data['passed'] = data['passed'] and data['release']['passed'] and data['peer_containers_preserved']
        if not data['passed']:
            raise RuntimeError(nf + ' post-takeover operation failed; no further faults injected')


def measure(result, payload, total, fault_takeovers=False):
    ues = names(total)
    if not re.fullmatch('[a-z][a-z0-9-]{0,35}', payload.name):
        raise ValueError('payload name must be a short lowercase Kubernetes label')
    _, original = soak.ready_snapshot(2)
    values = json.loads(multi.helm('get', 'values', 'free5gc-ha', '-o', 'json'))
    deployed = {k for k in values['workloads'] if k == 'ue' or k.startswith('ue') and k[2:].isdigit()}
    if deployed != {'ue', 'ue2'}:
        raise RuntimeError('requires exactly two baseline UE workloads; no changes made')
    if not all(probe.final_ping(ue) for ue in ('ue', 'ue2')):
        raise RuntimeError('baseline traffic failed; no changes made')
    peers = soak.containers()
    payload.mkdir(mode=0o700)
    (payload / 'previous-values.json').write_text(json.dumps(values, indent=2) + '\n')
    result.update(total=total, enrollment=[], cleanup_pending=True)
    for index in range(3, total + 1):
        began = time.monotonic()
        stage = payload / (payload.name + '-ue' + str(index))
        multi.add_ue(stage, index, preflight=soak.ready_snapshot)
        result['enrollment'].append({'ue': 'ue' + str(index), 'observed_add_seconds': round(time.monotonic() - began, 3)})
        print('Population ready: %d UEs' % index, flush=True)
    _, checkpoint = soak.ready_snapshot(total)
    result['distinct_resources'] = distinct_resources(checkpoint)
    result['sdm_counts'] = sorted(u['PduSessionCount'] for u in checkpoint['UEs'].values())
    result['serialized_smf_payload_bytes'] = len(json.dumps(checkpoint))
    originals = {'Sessions': [s for s in checkpoint['Sessions'] if s['Fields']['Identifier'] in probe.UES.values()]}
    result['baseline_sessions_preserved'] = t.smf.session_identity(original) == t.smf.session_identity(originals)
    if not all(result['distinct_resources'].values()) or result['sdm_counts'] != [1] * total or not result['baseline_sessions_preserved']:
        raise RuntimeError('population state inconsistent; traffic measurement not started')
    result['traffic'] = {}
    processes, outputs = {}, {}
    with tempfile.TemporaryDirectory(prefix='ue-population-') as directory:
        try:
            for ue in ues:
                outputs[ue] = open(Path(directory) / ue, 'w+')
                processes[ue] = subprocess.Popen(t.K + ['exec', ue + '-0', '--', 'ping', '-D', '-n', '-c', '300', '-i', '.1', '-W', '2', '-I', 'uesimtun0', '10.204.0.1'], stdout=outputs[ue], stderr=subprocess.STDOUT, text=True)
            deadline = time.monotonic() + 50
            for process in processes.values():
                process.wait(timeout=max(.1, deadline - time.monotonic()))
        finally:
            for ue, output in outputs.items():
                process = processes.get(ue)
                if process is not None and process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
                output.seek(0)
                result['traffic'][ue] = probe.traffic(output.read())
                output.close()
    result['traffic_passed'] = all(v['sent'] == 300 and v['received'] == 300 and v['reply_window_bounded'] for v in result['traffic'].values())
    if fault_takeovers:
        if not result['traffic_passed'] or soak.containers() != peers:
            raise RuntimeError('population traffic or peer containers unstable; no fault injected')
        takeovers(result, ues)
        # Each phase checked only its intended owner restarted; retain that expected state for cleanup.
        peers = soak.containers()
        result['cleanup_container_baseline'] = 'after verified intentional AMF/SMF owner restarts'
    result['release'] = t.release_check('ue2', total, preflight=soak.ready_snapshot)
    if not result['release']['passed']:
        raise RuntimeError('population control operation failed; retain state for diagnosis')
    _, before_cleanup = soak.ready_snapshot(total)
    baseline = {'Sessions': [s for s in before_cleanup['Sessions'] if s['Fields']['Identifier'] in probe.UES.values()]}
    expected_values = json.loads((payload / (payload.name + '-ue' + str(total)) / 'values.json').read_text())
    if json.loads(multi.helm('get', 'values', 'free5gc-ha', '-o', 'json')) != expected_values:
        raise RuntimeError('live values changed; no workload removed')
    for index in range(total, 2, -1):
        ue = 'ue' + str(index)
        imsi = multi.subscriber(index)[0]
        t.run('exec', ue + '-0', '--', './nr-cli', imsi, '-e', 'deregister disable-5g')
        multi.wait_pair(index - 1)
    multi.helm('upgrade', 'free5gc-ha', str(t.HERE / 'chart'), '--reset-values', '-f', str(payload / 'previous-values.json'))
    for ue in ues[2:]:
        t.run('wait', '--for=delete', 'pod/' + ue + '-0', '--timeout=50s')
    _, after = soak.ready_snapshot(2)
    result['baseline_preserved_after_cleanup'] = t.smf.session_identity(baseline) == t.smf.session_identity(after)
    result['peers_preserved'] = soak.containers() == peers
    result['final_ping'] = {ue: probe.final_ping(ue) for ue in ('ue', 'ue2')}
    result['cleanup_pending'] = False
    result['functional_passed'] = (result['traffic_passed'] and result['baseline_preserved_after_cleanup']
        and result['peers_preserved'] and all(result['final_ping'].values()))
    result['retained_test_fixtures'] = 'Subscriber seed records, completed seed Jobs and private payloads retained; extra UE Pods and network attachments removed.'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--total', type=int, choices=(4, 8, 16), required=True)
    parser.add_argument('--payload', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--fault-takeovers', action='store_true', help='inject sequential AMF then SMF owner SIGKILL after healthy population traffic')
    args = parser.parse_args()
    result = {'passed': False, 'scope': 'single VM UE population and low-rate concurrent ICMP; not saturation capacity or NF horizontal scaling', 'fault_takeovers_requested': args.fault_takeovers}
    with args.output.open('x') as output:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try:
                measure(result, args.payload.resolve(), args.total, args.fault_takeovers)
            except Exception as exc:
                result['error'] = str(exc)
        result['scheduling'] = monitor.data
        result['passed'] = result.get('functional_passed', False) and monitor.data['max_sample_gap_ms'] < 1000
        json.dump(result, output, indent=2)
        output.write('\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
