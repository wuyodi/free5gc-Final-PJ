#!/usr/bin/env python3
"""Inject scoped N3/N4/N6 network drops and verify retained two-UE sessions recover."""
import argparse
import datetime
import json
import ipaddress
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid
import integrated
import takeover as t

paired = integrated.local_module('paired_upf')


def rule(tag, ip, plane='n4'):
    if plane not in ('n3', 'n4', 'n6') or not re.fullmatch(r'cndifp-' + plane + r'-[a-f0-9]{32}', tag) or ip not in ('10.204.0.8', '10.204.0.9'):
        raise ValueError('invalid scoped network rule')
    if plane == 'n4':
        match = ['INPUT', '-s', '10.204.0.2', '-d', ip, '-p', 'udp', '--sport', '8805', '--dport', '8805']
    elif plane == 'n3':
        match = ['INPUT', '-s', '10.204.0.50', '-d', ip, '-p', 'udp', '--dport', '2152']
    else:
        pool = '10.60.0.0/16' if ip == '10.204.0.8' else '10.62.0.0/16'
        match = ['FORWARD', '-i', 'upfgtp', '-o', 'net1', '-s', pool, '-d', '10.204.0.1']
    return match + ['-m', 'comment', '--comment', tag, '-j', 'DROP']


def namespace(nf, ip):
    cid = t.status(t.pod(nf), integrated.owner(nf))['containerID'].removeprefix('containerd://')
    if not re.fullmatch(r'[a-f0-9]{64}', cid):
        raise RuntimeError('unexpected container ID')
    rows = subprocess.check_output(['docker', 'exec', 'cndifp-ha-control-plane', 'ctr', '-n', 'k8s.io', 'tasks', 'list'], text=True).splitlines()
    matches = [row.split() for row in rows[1:] if row.split() and row.split()[0] == cid]
    if len(matches) != 1 or len(matches[0]) != 3 or matches[0][2] != 'RUNNING' or not matches[0][1].isdigit():
        raise RuntimeError('cannot identify running NF task')
    command = ['docker', 'exec', 'cndifp-ha-control-plane', 'nsenter', '-t', matches[0][1], '-n']
    addresses = json.loads(subprocess.check_output(command + ['ip', '-j', 'addr', 'show', 'dev', 'net1'], text=True))
    if [v['local'] for a in addresses for v in a['addr_info'] if v['family'] == 'inet'] != [ip]:
        raise RuntimeError('NF namespace address mismatch; no rule installed')
    subprocess.run(command + ['iptables', '--version'], check=True, capture_output=True)
    return command


# Runs on the node independently of the local Python client's lifetime.
FAULT = r'''
set -eu
tag=$1
shift
cleanup() { iptables -w 2 -D "$@"; }
iptables -w 2 -I "$@"
trap 'cleanup "$@"' EXIT
trap 'exit 143' HUP INT TERM
sleep 2
if test -e /opt/cndifp/state/smf/dirty; then echo dirty_observed=1; else echo dirty_observed=0; fi
sleep 8
iptables -w 2 -nvx -L INPUT | awk -v tag="$tag" 'index($0,tag) {print "dropped_packets=" $1}'
cleanup "$@"
trap - EXIT
echo rule_removed=1
'''


def measure(result, plane='n4'):
    if plane not in ('n3', 'n4', 'n6'):
        raise ValueError('unsupported network plane')
    before_a, before_s = t.snapshot(2)
    names = set(before_s['UPFs'])
    if names not in ({'UPF'}, {'UPF2'}):
        raise RuntimeError('requires both sessions on a single lab UPF; no rule installed')
    name = next(iter(names))
    if any(s['SelectedUPF'] != name for s in before_s['Sessions']):
        raise RuntimeError('unexpected session placement; no rule installed')
    nf, ip = ('upf', '10.204.0.8') if name == 'UPF' else ('upf2', '10.204.0.9')
    tag = 'cndifp-' + plane + '-' + uuid.uuid4().hex
    scoped = rule(tag, ip, plane)
    if plane == 'n6':
        pool = ipaddress.ip_network('10.60.0.0/16' if nf == 'upf' else '10.62.0.0/16')
        if any(ipaddress.ip_address(s['Fields']['PDUAddress']) not in pool for s in before_s['Sessions']):
            raise RuntimeError('UE address outside scoped N6 pool; no rule installed')
    fault_script = FAULT if plane == 'n4' else FAULT.replace('sleep 2', 'sleep 1').replace('sleep 8', 'sleep 2').replace('-L INPUT', '-L ' + scoped[0])
    for ue in ('ue', 'ue2'):
        if '3 packets transmitted, 3 received' not in t.run('exec', ue + '-0', '--', 'ping', '-n', '-c', '3', '-W', '2', '-I', 'uesimtun0', '10.204.0.1'):
            raise RuntimeError('baseline traffic failed; no rule installed')
    command = namespace(nf, ip)
    pods = {n: t.pod(n) for n in ('amf', 'smf', nf, 'relay', 'ue', 'ue2')}
    identities = lambda p: {s['name']: s['containerID'] for s in p['status']['containerStatuses']}
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    result.update(upf=nf, plane=plane, blocked_seconds=10 if plane == 'n4' else 3, traffic={})
    probes = {}
    with tempfile.TemporaryDirectory(prefix='n4-probes-') as directory:
        try:
            for ue in ('ue', 'ue2'):
                output = open(Path(directory) / ue, 'w+')
                try:
                    probe = subprocess.Popen(t.K + ['exec', ue + '-0', '--', 'ping', '-D', '-n', '-c', '300', '-i', '.1', '-W', '2', '-I', 'uesimtun0', '10.204.0.1'], text=True, stdout=output, stderr=subprocess.STDOUT)
                except Exception:
                    output.close()
                    raise
                probes[ue] = (probe, output)
            time.sleep(.5)
            fault = subprocess.run(command + ['sh', '-ec', fault_script, 'sh', tag, *scoped], text=True, capture_output=True, timeout=20)
            result['fault_exit_code'] = fault.returncode
            result['fault_observations'] = fault.stdout.strip().splitlines()
            dropped = re.search(r'^dropped_packets=(\d+)$', fault.stdout, re.MULTILINE)
            result['packets_blocked'] = int(dropped[1]) if dropped else 0
            if plane == 'n4':
                result['pfcp_packets_blocked'] = result['packets_blocked']
            result['dirty_observed'] = 'dirty_observed=1' in fault.stdout
            if fault.returncode:
                raise RuntimeError('scoped fault command failed: ' + fault.stderr[-300:])
        finally:
            # Extra cleanup if the node-side command did not finish normally.
            try:
                saved = subprocess.check_output(command + ['iptables-save', '-t', 'filter'], text=True)
                if tag in saved:
                    subprocess.run(command + ['iptables', '-w', '2', '-D', *scoped], check=True, capture_output=True)
                result['rule_removed'] = tag not in subprocess.check_output(command + ['iptables-save', '-t', 'filter'], text=True)
            except Exception as exc:
                result['rule_removed'] = False
                result['cleanup_error'] = str(exc)
            for ue, (probe, output) in probes.items():
                try:
                    try:
                        probe.wait(timeout=45)
                    except subprocess.TimeoutExpired:
                        probe.kill(); probe.wait()
                    output.seek(0)
                    data = output.read()
                    result['traffic'][ue] = dict(t.smf.fault.ping_metrics(data), all_received='300 packets transmitted, 300 received' in data)
                finally:
                    output.close()
    after_a, after_s = t.snapshot(2)
    result['containers_preserved'] = all(identities(p) == identities(t.pod(n)) and p['metadata']['uid'] == t.pod(n)['metadata']['uid'] for n, p in pods.items())
    result['refs_counts_preserved'] = t.smf.amf.session_refs(before_a) == t.smf.amf.session_refs(after_a) and t.smf.amf.counts(before_a) == t.smf.amf.counts(after_a)
    result['session_identity_preserved'] = paired.stable_identity(before_s) == paired.stable_identity(after_s)
    result['upf_epoch_preserved'] = before_s['UPFs'][name]['RecoveryTime'] == after_s['UPFs'][name]['RecoveryTime']
    log = t.run('logs', 'smf-0', '-c', integrated.owner('smf'), '--since-time', since)
    result['restoration_completed'] = 'HA UPF restoration completed: sessions=2' in log
    events = ('Sending Initial Registration', 'Authentication Request received', 'Sending PDU Session Establishment Request', 'Radio link failure detected')
    result['unexpected_ue_events'] = {ue: {event: log.count(event) for event in events} for ue in ('ue', 'ue2') for log in [t.run('logs', ue + '-0', '--since-time', since)]}
    checks = ['rule_removed', 'containers_preserved', 'refs_counts_preserved', 'session_identity_preserved', 'upf_epoch_preserved']
    if plane == 'n4':
        checks += ['dirty_observed', 'restoration_completed']
    else:
        result['pfcp_session_identity_preserved'] = t.smf.session_identity(before_s) == t.smf.session_identity(after_s)
        result['final_ping'] = {ue: '5 packets transmitted, 5 received' in t.run('exec', ue + '-0', '--', 'ping', '-n', '-c', '5', '-W', '2', '-I', 'uesimtun0', '10.204.0.1') for ue in ('ue', 'ue2')}
        result['data_recovered'] = all(result['final_ping'].values())
        result['data_interruption_observed'] = all(v['max_consecutive_missing_replies'] > 0 for v in result['traffic'].values())
        checks += ['pfcp_session_identity_preserved', 'data_recovered', 'data_interruption_observed']
    result['functional_passed'] = all(result[k] for k in checks) and result['packets_blocked'] > 0 and not any(v for e in result['unexpected_ue_events'].values() for v in e.values()) and all(x['reply_window_bounded'] for x in result['traffic'].values())
    if result['functional_passed']:
        result['release'] = t.release_check('ue2', 2)
        result['functional_passed'] = result['release']['passed']
    result['passed'] = result['functional_passed']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--plane', choices=('n3', 'n4', 'n6'), default='n4')
    args = parser.parse_args()
    result = {'passed': False, 'scope': 'single VM, ten-second inbound SMF-to-UPF PFCP drop; GTP-U and all NF processes survive; no physical network failure domain'}
    if args.plane != 'n4':
        result['scope'] = 'single VM, three-second ' + args.plane.upper() + ' drop of the two lab UE uplink probe flows; NF processes and Session state survive; interruption is imposed, not an NF failover latency measurement'
    with args.output.open('x') as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try:
                measure(result, args.plane)
            except Exception as exc:
                result.update(passed=False, error=str(exc))
        result['scheduling'] = monitor.data
        result['passed'] = result['passed'] and monitor.data['max_sample_gap_ms'] < 1000
        json.dump(result, out, indent=2); out.write('\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
