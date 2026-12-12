#!/usr/bin/env python3
"""Verify AMF failover through the retained-socket relay with two existing UEs."""
import argparse
import json
from pathlib import Path
import takeover as t
import relay_takeover as r
import n2_partition as n
from ha_ownership import owner


def measure(result):
    t.snapshot(2)
    before = n.sctp_state()
    if not all(r.holds_pair(slot, before) for slot in ('active', 'backup')):
        raise RuntimeError('relay pair not replicated; no fault injected')
    relay_owner = owner('relay')
    pod = t.pod('relay')['metadata']['uid']
    result['amf'] = t.phase('amf', owner('amf'), ('ue', 'ue2'))
    after = n.sctp_state()
    result['frontend_preserved'] = before['gnb'] == after['gnb'] and len([row for row in before['relay'] if row in after['relay']]) == 1
    result['backend_replaced'] = before['amf'] != after['amf']
    result['relay_owner_preserved'] = owner('relay') == relay_owner
    result['relay_pod_preserved'] = t.pod('relay')['metadata']['uid'] == pod
    r.wait(lambda: all(r.holds_pair(slot, after) for slot in ('active', 'backup')), 'replacement backend not replicated')
    result['replacement_pair_replicated'] = True
    checks = ('frontend_preserved', 'backend_replaced', 'relay_owner_preserved', 'relay_pod_preserved', 'replacement_pair_replicated')
    result['passed'] = result['amf']['passed'] and all(result[k] for k in checks)
    if result['passed']:
        result['release'] = t.release_check('ue2', 2)
        result['passed'] = result['release']['passed']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = {'passed': False, 'scope': 'AMF owner failure with retained relay frontend and replicated replacement backend; two existing UE sessions'}
    with args.output.open('x') as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try:
                measure(result)
            except Exception as exc:
                result.update(passed=False, error=str(exc))
        result['scheduling'] = monitor.data
        result['passed'] = result['passed'] and monitor.data['max_sample_gap_ms'] < 1000
        json.dump(result, out, indent=2)
        out.write('\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
