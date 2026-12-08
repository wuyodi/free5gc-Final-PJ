#!/usr/bin/env python3
"""Bounded repeated UE2 Session churn with uninterrupted UE1 traffic; no faults."""
import argparse
import datetime
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time

import takeover as t
import baseline_probe as probe
from ha_ownership import owner


def containers():
    return {nf: {'pod': p['metadata']['uid'],
                 'containers': {s['name']: (s['containerID'], s['restartCount'])
                                for s in p['status']['containerStatuses']}}
            for nf in ('amf', 'smf', 'upf2', 'relay', 'ue', 'ue2') for p in [t.pod(nf)]}


def ready_snapshot(expected=2):
    deadline = time.monotonic() + 5
    while True:
        try:
            return t.snapshot(expected)
        except subprocess.CalledProcessError as exc:
            # Only an explicit dirty preflight may be transient; don't hide transport failures.
            if exc.returncode != 1 or exc.cmd[-3:] not in (
                    ['sh', '-c', 'test ! -e /ha/dirty'], ['sh', '-c', 'test ! -e /ha-smf/dirty']):
                raise
        if time.monotonic() >= deadline:
            raise RuntimeError('checkpoint stayed dirty for 5 seconds; no further release issued')
        time.sleep(.2)


def sample():
    start = time.monotonic()
    a, s = ready_snapshot(2)
    data = {'amf_ready': a['Ready'], 'sessions': len(s['Sessions']),
            'sdm_counts': sorted(u['PduSessionCount'] for u in s['UEs'].values()),
            'charging_refs_present': all(x['Fields'].get('ChargingDataRef') for x in s['Sessions']),
            'serialized_checkpoint_bytes': {'amf': len(json.dumps(a)), 'smf_payload': len(json.dumps(s))},
            'checkpoint_observation_ms': round((time.monotonic() - start) * 1000, 3)}
    data['rss_kib'] = {}
    for nf in ('amf', 'smf'):
        status = t.run('exec', nf + '-0', '-c', owner(nf), '--', 'cat', '/proc/1/status')
        match = re.search(r'^VmRSS:\s+(\d+) kB$', status, re.M)
        if not match:
            raise RuntimeError('missing owner RSS measurement')
        data['rss_kib'][nf] = int(match[1])
    if data['sdm_counts'] != [1, 1] or not data['charging_refs_present']:
        raise RuntimeError('subscription or charging references did not settle')
    return data


def measure(result, cycles=20, interval=30):
    if cycles < 1 or interval < 10:
        raise ValueError('positive cycle count and interval >= 10 seconds required')
    result['initial'] = sample()
    before = containers()
    if not all(probe.final_ping(ue) for ue in ('ue', 'ue2')):
        raise RuntimeError('initial traffic failed; no Session released')
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    duration = cycles * interval
    start = time.monotonic()
    result.update(started_at=since, requested_duration_seconds=duration, requested_cycles=cycles, cycles=[])
    with tempfile.TemporaryFile(mode='w+') as output:
        process = subprocess.Popen(t.K + ['exec', 'ue-0', '--', 'ping', '-D', '-n', '-w', str(duration), '-i', '.1', '-W', '2', '-I', 'uesimtun0', '10.204.0.1'], stdout=output, stderr=subprocess.STDOUT, text=True)
        try:
            for index in range(cycles):
                # Leave half an interval at either end to observe traffic before/after churn.
                due = start + (index + .5) * interval
                while time.monotonic() < due:
                    time.sleep(max(0, min(1, due - time.monotonic())))
                if process.poll() is not None:
                    raise RuntimeError('continuous UE1 probe exited before final cycle')
                began = time.monotonic()
                release = t.release_check('ue2', 2, preflight=ready_snapshot)
                current = sample()
                cycle = {'index': index + 1, 'elapsed_seconds': round(time.monotonic() - start, 3),
                         'operation_seconds': round(time.monotonic() - began, 3), 'release': release, 'sample': current}
                result['cycles'].append(cycle)
                print('Session churn cycle %d/%d: ready=%s release=%s' % (index + 1, cycles, current['amf_ready'], release['passed']), flush=True)
                if not release['passed']:
                    raise RuntimeError('Session churn failed; no further release issued')
            process.wait(timeout=max(10, start + duration + 15 - time.monotonic()))
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            output.seek(0)
            result['continuous_ue1'] = probe.traffic(output.read())
            result['elapsed_seconds'] = round(time.monotonic() - start, 3)
    result['final'] = sample()
    result['containers_unchanged'] = containers() == before
    result['final_ping'] = {ue: probe.final_ping(ue) for ue in ('ue', 'ue2')}
    result['ue_events'] = {}
    for ue in ('ue', 'ue2'):
        log = t.run('logs', ue + '-0', '--since-time', since)
        result['ue_events'][ue] = {event: log.count(event) for event in probe.EVENTS}
    events = result['ue_events']
    result['expected_ue_events'] = (not any(events['ue'].values())
        and events['ue2']['Sending PDU Session Establishment Request'] == cycles
        and not any(n for event, n in events['ue2'].items() if event != 'Sending PDU Session Establishment Request'))
    traffic = result['continuous_ue1']
    result['functional_passed'] = (len(result['cycles']) == cycles and result['elapsed_seconds'] >= duration
        and result['containers_unchanged'] and result['expected_ue_events'] and all(result['final_ping'].values())
        and traffic['sent'] > 0 and traffic['sent'] == traffic['received'] and traffic['reply_window_bounded'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--cycles', type=int, default=20)
    parser.add_argument('--interval', type=int, default=30)
    args = parser.parse_args()
    result = {'passed': False, 'scope': 'bounded two-UE Session churn; UE1 continuous, UE2 intentionally replaced; not capacity or long-term availability proof'}
    with args.output.open('x') as output:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try:
                measure(result, args.cycles, args.interval)
            except Exception as exc:
                result['error'] = str(exc)
        result['scheduling'] = monitor.data
        result['passed'] = result.get('functional_passed', False) and monitor.data['max_sample_gap_ms'] < 1000
        json.dump(result, output, indent=2)
        output.write('\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
