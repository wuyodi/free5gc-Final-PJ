#!/usr/bin/env python3
"""Exercise UE2 signalling through a three-second N2 drop with existing SCTP associations."""
import argparse
import datetime
import json
from pathlib import Path
import re
import select
import subprocess
import tempfile
import time
import uuid
import integrated
import n4_partition as network
import takeover as t


def associations(text):
    lines = [line.split() for line in text.splitlines() if line.strip()]
    if not lines or lines[0][:7] != ['ASSOC', 'SOCK', 'STY', 'SST', 'ST', 'HBKT', 'ASSOC-ID']:
        raise RuntimeError('unknown SCTP association table')
    result = []
    for row in lines[1:]:
        if len(row) < 16 or row[14] != '<->' or row[4] != '3':
            raise RuntimeError('requires established single-address SCTP associations')
        result.append([row[i] for i in (6, 10, 11, 12, 13, 15)])
    return sorted(result)


def sctp_state():
    result = {}
    for nf, count in (('amf', 1), ('relay', 2), ('gnb', 1)):
        command = ['exec', nf + '-0']
        if nf == 'amf':
            command += ['-c', integrated.owner(nf)]
        elif nf == 'relay':
            slots = t.pod(nf)['status']['containerStatuses']
            command += ['-c', integrated.owner(nf) if len(slots) > 1 else slots[0]['name']]
        result[nf] = associations(t.run(*command, '--', 'cat', '/proc/net/sctp/assocs'))
        if len(result[nf]) != count:
            raise RuntimeError('unexpected SCTP association count; no fault injected')
    return result


def rule(tag):
    if not re.fullmatch(r'cndifp-n2-[a-f0-9]{32}', tag):
        raise ValueError('invalid N2 fault tag')
    return ['INPUT', '-s', '10.204.0.19', '-d', '10.204.0.18', '-p', 'sctp', '--dport', '38412', '-m', 'comment', '--comment', tag, '-j', 'DROP']


FAULT = r'''
set -eu
tag=$1
shift
cleanup() { iptables -w 2 -D "$@"; }
iptables -w 2 -I "$@"
trap 'cleanup "$@"' EXIT
trap 'exit 143' HUP INT TERM
echo installed
sleep 3
iptables -w 2 -nvx -L INPUT | awk -v tag="$tag" 'index($0,tag) {print "dropped_packets=" $1}'
cleanup "$@"
trap - EXIT
echo removed
'''


def measure(result):
    t.snapshot(2)
    before = sctp_state()
    for ue in ('ue', 'ue2'):
        if '3 packets transmitted, 3 received' not in t.run('exec', ue + '-0', '--', 'ping', '-n', '-c', '3', '-W', '2', '-I', 'uesimtun0', '10.204.0.1'):
            raise RuntimeError('baseline traffic failed; no rule installed')
    command = network.namespace('amf', '10.204.0.18')
    tag = 'cndifp-n2-' + uuid.uuid4().hex
    scoped = rule(tag)
    pods = {nf: t.pod(nf) for nf in ('amf', 'smf', 'relay', 'gnb', 'ue', 'ue2')}
    identities = lambda p: {s['name']: s['containerID'] for s in p['status']['containerStatuses']}
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    fault = None
    with tempfile.TemporaryFile(mode='w+t') as output:
        probe = subprocess.Popen(t.K + ['exec', 'ue-0', '--', 'ping', '-D', '-n', '-c', '300', '-i', '.1', '-W', '2', '-I', 'uesimtun0', '10.204.0.1'], text=True, stdout=output, stderr=subprocess.STDOUT)
        try:
            fault = subprocess.Popen(command + ['sh', '-ec', FAULT, 'sh', tag, *scoped], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if not select.select([fault.stdout], [], [], 5)[0] or fault.stdout.readline().strip() != 'installed':
                raise RuntimeError('fault installation not confirmed; no Session operation')
            if fault.poll() is not None:
                raise RuntimeError('fault finished before Session operation')
            started = time.monotonic()
            result['release_during_fault'] = t.release_check('ue2', 2)
            result['operation_elapsed_ms'] = round((time.monotonic() - started) * 1000, 3)
            observations, _ = fault.communicate(timeout=10)
            result['fault_exit_code'] = fault.returncode
            dropped = re.search(r'^dropped_packets=(\d+)$', observations, re.MULTILINE)
            result['sctp_packets_blocked'] = int(dropped[1]) if dropped else 0
        finally:
            try:
                if fault is not None and fault.poll() is None:
                    fault.communicate(timeout=10)
            except Exception as exc:
                result['fault_wait_error'] = str(exc)
            try:
                saved = subprocess.check_output(command + ['iptables-save', '-t', 'filter'], text=True)
                if tag in saved:
                    subprocess.run(command + ['iptables', '-w', '2', '-D', *scoped], check=True, capture_output=True)
                result['rule_removed'] = tag not in subprocess.check_output(command + ['iptables-save', '-t', 'filter'], text=True)
            except Exception as exc:
                result.update(rule_removed=False, cleanup_error=str(exc))
            try:
                probe.wait(timeout=45)
            except subprocess.TimeoutExpired:
                probe.kill(); probe.wait()
            output.seek(0)
            data = output.read()
            result['ue1_traffic'] = dict(t.smf.fault.ping_metrics(data), all_received='300 packets transmitted, 300 received' in data)
    t.snapshot(2)
    result['associations_preserved'] = before == sctp_state()
    result['containers_preserved'] = all(identities(p) == identities(t.pod(nf)) and p['metadata']['uid'] == t.pod(nf)['metadata']['uid'] for nf, p in pods.items())
    result['unexpected_registration_authentication'] = {}
    for ue in ('ue', 'ue2'):
        log = t.run('logs', ue + '-0', '--since-time', since)
        result['unexpected_registration_authentication'][ue] = {event: log.count(event) for event in ('Sending Initial Registration', 'Authentication Request received', 'Radio link failure detected')}
    result['final_ping'] = {ue: '5 packets transmitted, 5 received' in t.run('exec', ue + '-0', '--', 'ping', '-n', '-c', '5', '-W', '2', '-I', 'uesimtun0', '10.204.0.1') for ue in ('ue', 'ue2')}
    result['passed'] = (result['fault_exit_code'] == 0 and result['sctp_packets_blocked'] > 0 and result['rule_removed'] and result['associations_preserved'] and result['containers_preserved'] and result['release_during_fault']['passed'] and result['ue1_traffic']['all_received'] and result['ue1_traffic']['reply_window_bounded'] and all(result['final_ping'].values()) and not any(n for events in result['unexpected_registration_authentication'].values() for n in events.values()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = {'passed': False, 'scope': 'single VM, three-second relay-to-AMF SCTP drop; sockets and NF processes survive; UE2 deliberately releases/recreates Session; UE1 must remain continuous'}
    with args.output.open('x') as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try:
                measure(result)
            except Exception as exc:
                result.update(passed=False, error=str(exc))
        result['scheduling'] = monitor.data
        result['passed'] = result['passed'] and monitor.data['max_sample_gap_ms'] < 1000
        json.dump(result, out, indent=2); out.write('\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
