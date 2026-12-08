#!/usr/bin/env python3
"""Replay one zero-volume lab report after a clean SMF owner replacement."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import secrets
import re
import subprocess
import time
import takeover as t
import session_soak as soak
import ha_ownership
import n4_partition

NODE = ['docker', 'exec', 'cndifp-ha-control-plane']


def timestamp(value):
    # Python 3.10 accepts microseconds, while Go emits RFC3339 nanoseconds.
    value = re.sub(r"(\.\d{6})\d+(?=Z|[+-])", r"\1", value)
    result = datetime.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('report expiry must include timezone')
    return result


def checkpoint():
    text = subprocess.check_output(NODE + ['sh', '-c', 'test ! -e /opt/cndifp/state/smf/dirty && cat /opt/cndifp/state/smf/checkpoint.json && test ! -e /opt/cndifp/state/smf/dirty'], text=True, timeout=5)
    envelope = json.loads(text)
    raw = text.split('"Payload":', 1)[1].lstrip()
    payload, end = json.JSONDecoder().raw_decode(raw)
    if hashlib.sha256(raw[:end].encode()).hexdigest() != envelope['SHA256']:
        raise RuntimeError('checkpoint checksum mismatch')
    if payload['Version'] not in (4, 5, 6):
        raise RuntimeError('requires v4, v5 or v6 checkpoint')
    if payload['Version'] >= 5 and not isinstance(payload.get('ChargingReleases'), dict):
        raise RuntimeError('missing charging release outbox')
    return payload


def settled(deadline):
    while True:
        try:
            return checkpoint()
        except subprocess.CalledProcessError as error:
            if error.returncode != 1 or time.monotonic() >= deadline:
                raise
            time.sleep(.02)


def session(cp, ref):
    return next(s['Fields'] for s in cp['Sessions'] if s['Fields']['Ref'] == ref)


# The node-side watchdog survives loss of the Python client; the exact rule
# affects only this probe port, not UPF's PFCP socket on 8805.
DROP_FIRST = r"""
set -eu
tag=$1
shift
cleanup() {
 iptables -w 2 -C INPUT -s 10.204.0.2 -d 10.204.0.9 -p udp --sport 8805 --dport 57041 -m comment --comment "$tag" -j DROP 2>/dev/null &&
 iptables -w 2 -D INPUT -s 10.204.0.2 -d 10.204.0.9 -p udp --sport 8805 --dport 57041 -m comment --comment "$tag" -j DROP
 return 0
}
iptables -w 2 -I INPUT -s 10.204.0.2 -d 10.204.0.9 -p udp --sport 8805 --dport 57041 -m comment --comment "$tag" -j DROP
(sleep 5; cleanup) >/dev/null 2>&1 &
guard=$!
trap 'cleanup; kill "$guard" 2>/dev/null || true' EXIT
trap 'exit 143' HUP INT TERM
"$@" -expect-timeout
iptables -w 2 -nvx -L INPUT | awk -v tag="$tag" 'index($0,tag) {print "dropped_packets=" $1}'
cleanup
if iptables -w 2 -C INPUT -s 10.204.0.2 -d 10.204.0.9 -p udp --sport 8805 --dport 57041 -m comment --comment "$tag" -j DROP 2>/dev/null; then exit 1; fi
echo rule_removed=1
"""


def loss_output(output):
    lines = output.splitlines()
    responses = [json.loads(line) for line in lines if line.startswith('{')]
    counters = [int(line.split('=', 1)[1]) for line in lines if line.startswith('dropped_packets=')]
    if len(responses) != 1 or not responses[0].get('response_timeout') or counters != [1] or lines.count('rule_removed=1') != 1:
        raise RuntimeError('scoped response loss or rule cleanup was not proven; no owner stopped')
    return responses[0]


def measure(result, probe, drop_first=False):
    before_a, before_s = soak.ready_snapshot(2)
    assert before_s['Version'] in (4, 5, 6)
    owner = ha_ownership.owner('smf')
    original = t.status(t.pod('smf'), owner)
    ns = n4_partition.namespace('upf2', '10.204.0.9')
    directory = '/opt/cndifp/releases/report-replay-probe-' + ('loss-first' if drop_first else 'first')
    target = directory + '/probe'
    subprocess.run(NODE + ['mkdir', '-p', directory], check=True, capture_output=True)
    subprocess.run(['docker', 'cp', str(probe), 'cndifp-ha-control-plane:' + target], check=True, capture_output=True)
    result['probe_sha256'] = hashlib.sha256(probe.read_bytes()).hexdigest()
    assert subprocess.check_output(NODE + ['sha256sum', target], text=True).split()[0] == result['probe_sha256']
    cp = settled(time.monotonic() + 5)
    fields = cp['Sessions'][0]['Fields']
    ref = fields['Ref']
    pfcp = fields['PFCPContext']['10.204.0.9']
    upf_id = cp['UPFs']['UPF2']['UUID']
    urr = next(k for k, info in fields['ChargingInfo'].items() if info['UpfId'] == upf_id)
    sequence = secrets.randbelow(0xfffff) + 0xf00000
    assert not any(e['Sequence'] == sequence for s in cp['Sessions'] for e in (s['Fields'].get('PFCPReportReplies') or []))
    probe_args = [target, '-seid', str(pfcp['LocalSEID']), '-sequence', str(sequence), '-urr', str(urr)]
    if drop_first:
        probe_args += ['-port', '57041']
    command = ns + probe_args
    before_sequence = fields['ChargingSequence']
    started = time.monotonic()
    if drop_first:
        tag = 'cndifp-report-' + secrets.token_hex(16)
        output = subprocess.check_output(ns + ['sh', '-c', DROP_FIRST, '--', tag] + probe_args, text=True, timeout=8)
        first = loss_output(output)
        result.update(first_response_received=False, dropped_packets=1, drop_rule_removed=True)
    else:
        first = json.loads(subprocess.check_output(command, text=True, timeout=4))
        result['first_response_received'] = True
    cp = settled(started + 5)
    fields = session(cp, ref)
    entry = next(e for e in fields['PFCPReportReplies'] if e['Sequence'] == sequence and e['Digest'] == first['request_sha256'])
    assert fields['ChargingSequence'] == before_sequence + 1 and fields['PendingCharging'] is None
    expires = timestamp(entry['Expires'])
    result.update(first_accepted=True, committed_reply=True, initial_invocation_delta=1, fault_signal='SIGTERM')
    t.kill_container(original, 'SIGTERM')
    result['owner_stop_requested'] = True
    next_owner = 'backup' if owner == 'active' else 'active'
    while time.monotonic() - started < 10:
        try:
            if ha_ownership.owner('smf') == next_owner:
                logs = t.run('logs', 'smf-0', '-c', next_owner, '--tail=100')
                if 'SMF HA resumed existing PFCP association' in logs:
                    break
        except (RuntimeError, subprocess.CalledProcessError):
            pass
        time.sleep(.05)
    else:
        raise RuntimeError('new owner not ready within replay window; packet not resent')
    cp = settled(started + 10)
    fields = session(cp, ref)
    assert any(e == entry for e in fields['PFCPReportReplies'])
    assert fields['ChargingSequence'] == before_sequence + 1
    remaining = (expires - datetime.datetime.now(datetime.timezone.utc)).total_seconds()
    if remaining < 2:
        raise RuntimeError('insufficient replay retention remains; packet not resent')
    result['retention_remaining_before_retry_ms'] = round(remaining * 1000, 3)
    second = json.loads(subprocess.check_output(command, text=True, timeout=4))
    result['retry_completed_ms'] = round((time.monotonic() - started) * 1000, 3)
    cp = settled(time.monotonic() + 5)
    fields = session(cp, ref)
    result.update(owner_changed=True, identical_request=first['request_sha256'] == second['request_sha256'], identical_response=(first['response_sha256'] == second['response_sha256']) if not drop_first else None, response_matches_checkpoint=second['remote_seid'] == entry['RemoteSEID'], retry_invocation_delta=fields['ChargingSequence'] - (before_sequence + 1), pending_after=fields['PendingCharging'] is not None)
    after_a, after_s = soak.ready_snapshot(2)
    result['original_sessions_preserved'] = t.smf.session_identity(before_s) == t.smf.session_identity(after_s)
    result['amf_refs_preserved'] = t.smf.amf.session_refs(before_a) == t.smf.amf.session_refs(after_a)
    result['passed'] = result['identical_request'] and (drop_first or result['identical_response']) and result['response_matches_checkpoint'] and result['retry_invocation_delta'] == 0 and not result['pending_after'] and result['original_sessions_preserved'] and result['amf_refs_preserved']
    if result['passed']:
        result['release'] = t.release_check('ue2', 2, preflight=soak.ready_snapshot)
        result['passed'] = result['release']['passed']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--probe', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--drop-first-response', action='store_true')
    args = parser.parse_args()
    result = {'passed': False, 'scope': 'zero-volume report exact-packet retry after clean SIGTERM takeover; first response received, not actual response loss or dirty recovery'}
    if args.drop_first_response:
        result['scope'] = 'zero-volume report with one scoped UDP response dropped, then clean SIGTERM takeover and exact retry; not dirty recovery'
    with args.output.open('x') as output:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try:
                measure(result, args.probe, args.drop_first_response)
            except Exception as error:
                result.update(passed=False, error=str(error))
        result['scheduling'] = monitor.data
        result['passed'] = result['passed'] and monitor.data['max_sample_gap_ms'] < 1000
        json.dump(result, output, indent=2)
        output.write('\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)


if __name__ == '__main__':
    main()
