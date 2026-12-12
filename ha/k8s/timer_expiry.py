#!/usr/bin/env python3
"""Exercise real idle timer expiry after AMF takeover; requires staged T3512=30 lab config."""
import argparse
import datetime
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
import idle_takeover as idle
import integrated
import multi_ue as m
import takeover as t


def signal_container(cid, signal):
    if signal not in ('SIGSTOP', 'SIGCONT') or not re.fullmatch(r'[a-f0-9]{64}', cid):
        raise ValueError('invalid paused UE container or signal')
    subprocess.run(['docker', 'exec', 'cndifp-ha-control-plane', 'ctr', '-n', 'k8s.io', 'tasks', 'kill', '--signal', signal, cid], check=True, capture_output=True, timeout=15)


def wait_snapshot(expected, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            return t.snapshot(expected)
        except (RuntimeError, subprocess.CalledProcessError):
            time.sleep(.25)
    raise RuntimeError('checkpoint did not settle at expected UE count')


def ue1(cp):
    return {'Sessions': [s for s in cp['Sessions'] if s['Fields']['Identifier'] != idle.UE2]}


def transfer(saved, result):
    a, s = t.snapshot(2)
    old = t.pod('amf')
    owner = integrated.owner('amf')
    backup = 'backup' if owner == 'active' else 'active'
    standby = t.status(old, backup)['containerID']
    t.kill_container(t.status(old, owner))
    for _ in range(100):
        try:
            restored_a, restored_s = t.snapshot(2)
            if integrated.owner('amf') == backup:
                break
        except (RuntimeError, subprocess.CalledProcessError):
            pass
        time.sleep(.2)
    else:
        raise RuntimeError('AMF timer-phase takeover failed')
    after = t.pod('amf')
    result.update(deadline_preserved=idle.idle_ue(restored_a).get('Idle') == saved,
        counts_preserved=t.smf.amf.counts(a) == t.smf.amf.counts(restored_a),
        refs_preserved=t.smf.amf.session_refs(a) == t.smf.amf.session_refs(restored_a),
        smf_preserved=t.smf.session_identity(s) == t.smf.session_identity(restored_s),
        same_pod=old['metadata']['uid'] == after['metadata']['uid'],
        same_standby=standby == t.status(after, backup)['containerID'])
    result['passed'] = all(result.values())
    if not result['passed']:
        raise RuntimeError('timer-phase takeover invariants failed')


def measure(result):
    _, initial_s = t.snapshot(2)
    config = t.run('exec', 'amf-0', '-c', 'active', '--', 'cat', '/free5gc/config/amfcfg.yaml')
    if not re.search(r'^\s*t3512Value:\s*30\s*(?:#.*)?$', config, re.MULTILINE):
        raise RuntimeError('requires staged T3512=30 configuration; no UE re-registration')
    # Explicit re-registration obtains the test timer; never edit persisted deadlines.
    t.run('exec', 'ue2-0', '--', './nr-cli', idle.UE2, '-e', 'deregister disable-5g')
    wait_snapshot(1)
    t.run('delete', 'pod', 'ue2-0', '--wait=true', '--timeout=50s')
    a, s = wait_snapshot(2, 55)
    if idle.idle_ue(a)['Data']['T3512Value'] != 30:
        raise RuntimeError('new UE did not negotiate the staged test timer; no pause or fault injected')
    if t.smf.session_identity(ue1(initial_s)) != t.smf.session_identity(ue1(s)):
        raise RuntimeError('UE1 changed during intentional UE2 re-registration')
    result['intentional_new_registration'] = True
    t.run('exec', 'ue2-0', '--', 'sysctl', '-w', 'net.ipv6.conf.uesimtun0.disable_ipv6=1')
    for name in ('ue', 'ue2'):
        if '3 packets transmitted, 3 received' not in idle.ping(name, 3):
            raise RuntimeError('baseline traffic failed')
    a, s = t.snapshot(2)
    uid = idle.gnb_ue_id(t.run('exec', 'gnb-0', '--', './nr-cli', idle.GNB, '-e', 'ue-list'), idle.idle_ue(a)['AmfUEID'])
    t.run('exec', 'gnb-0', '--', './nr-cli', idle.GNB, '-e', 'ue-release ' + uid)
    for _ in range(50):
        try:
            a, s = t.snapshot(2)
            saved = idle.idle_ue(a).get('Idle')
            if saved and saved['Phase'] == 'mobile' and 'cm-state: CM-IDLE' in idle.status():
                break
        except (RuntimeError, subprocess.CalledProcessError):
            pass
        time.sleep(.2)
    else:
        raise RuntimeError('UE2 did not settle idle; no pause or fault injected')
    mobile_deadline = idle.deadline_time(saved['Deadline'])
    implicit_deadline = mobile_deadline + datetime.timedelta(seconds=saved['ImplicitDuration'] / 1e9)
    remaining = (implicit_deadline - datetime.datetime.now(datetime.timezone.utc)).total_seconds()
    if not 500 < remaining < 550:
        raise RuntimeError('unexpected real timer duration; no pause or fault injected')
    result['timer_seconds'] = {'t3512': 30, 'mobile_plus_margin': 270, 'implicit': saved['ImplicitDuration'] / 1e9}
    cid = t.pod('ue2')['status']['containerStatuses'][0]['containerID'].removeprefix('containerd://')
    paused = False
    with tempfile.TemporaryFile(mode='w+t') as output:
        probe = subprocess.Popen(t.K + ['exec', 'ue-0', '--', 'ping', '-D', '-n', '-c', '5600', '-i', '.1', '-W', '2', '-I', 'uesimtun0', '10.204.0.1'], text=True, stdout=output, stderr=subprocess.STDOUT)
        try:
            signal_container(cid, 'SIGSTOP')
            paused = True
            print('UE2 paused; taking over during mobile reachability', flush=True)
            transfer(saved, result.setdefault('mobile_takeover', {}))
            end = time.monotonic() + remaining + 30
            while time.monotonic() < end:
                a, _ = wait_snapshot(2, 10)
                phase = idle.idle_ue(a).get('Idle')
                if phase and phase['Phase'] == 'implicit':
                    break
                time.sleep(2)
            else:
                raise RuntimeError('mobile reachability did not expire')
            result['implicit_deadline_preserved'] = idle.deadline_time(phase['Deadline']) == implicit_deadline
            if not result['implicit_deadline_preserved']:
                raise RuntimeError('implicit deadline extended or changed')
            print('Mobile reachability expired; taking over during implicit deregistration', flush=True)
            transfer(phase, result.setdefault('implicit_takeover', {}))
            while time.monotonic() < end:
                try:
                    final_a, final_s = t.snapshot(1)
                    break
                except (RuntimeError, subprocess.CalledProcessError):
                    time.sleep(2)
            else:
                raise RuntimeError('implicit expiry did not remove UE2 and its SMF Session')
            now = datetime.datetime.now(datetime.timezone.utc)
            result['expiry_observed_after_deadline_ms'] = round((now - implicit_deadline).total_seconds() * 1000, 3)
            result['ue1_preserved'] = t.smf.session_identity(ue1(s)) == t.smf.session_identity(final_s)
            result['expired_ue_removed'] = all(u['Data']['Supi'] != idle.UE2 for u in final_a['UEs'])
            print('Implicit expiry removed UE2 and SMF Session; finishing UE1 traffic probe', flush=True)
        except Exception as exc:
            print('Timer path aborted: ' + str(exc), flush=True)
            raise
        finally:
            if paused:
                signal_container(cid, 'SIGCONT')
            try:
                probe.wait(timeout=630)
            except subprocess.TimeoutExpired:
                probe.kill()
                probe.wait()
            output.seek(0)
            data = output.read()
            result['ue1_traffic'] = dict(t.smf.fault.ping_metrics(data), all_received='5600 packets transmitted, 5600 received' in data)
    result['passed'] = (result['ue1_preserved'] and result['expired_ue_removed'] and result['expiry_observed_after_deadline_ms'] >= 0 and result['ue1_traffic']['all_received'] and result['ue1_traffic']['reply_window_bounded'])


def restore_normal(values_path, result):
    values = json.loads(values_path.read_text())
    spec = values['workloads']['amf']
    names = {v['name'] for c in spec['containers'] for v in c['volumeMounts'] if v['mountPath'] == '/free5gc/config/amfcfg.yaml'}
    paths = {v['hostPath']['path'] for v in spec['volumes'] if v['name'] in names}
    if len(names) != 2 or len(paths) != 1:
        raise RuntimeError('ambiguous normal AMF config; no cleanup mutation')
    config = subprocess.check_output(['docker', 'exec', 'cndifp-ha-control-plane', 'cat', paths.pop()], text=True)
    if not re.search(r'^\s*t3512Value:\s*3600\s*(?:#.*)?$', config, re.MULTILINE):
        raise RuntimeError('normal config must restore T3512=3600; no cleanup mutation')
    t.run('exec', 'ue2-0', '--', './nr-cli', idle.UE2, '-e', 'deregister disable-5g')
    before_a, before_s = wait_snapshot(1)
    old_pod = t.pod('amf')['metadata']['uid']
    m.helm('upgrade', 'free5gc-ha', str(t.HERE / 'chart'), '--reset-values', '-f', str(values_path))
    probe = subprocess.Popen(t.K + ['exec', 'ue-0', '--', 'ping', '-D', '-n', '-c', '300', '-i', '.1', '-W', '2', '-I', 'uesimtun0', '10.204.0.1'], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        t.run('delete', 'pod', 'amf-0', '--wait=true', '--timeout=50s')
        after_a, after_s = wait_snapshot(1, 55)
        result['new_amf_pod'] = old_pod != t.pod('amf')['metadata']['uid']
        result['ue1_preserved'] = t.smf.amf.session_refs(before_a) == t.smf.amf.session_refs(after_a) and t.smf.amf.counts(before_a) == t.smf.amf.counts(after_a) and t.smf.session_identity(before_s) == t.smf.session_identity(after_s)
        if not result['ue1_preserved']:
            raise RuntimeError('UE1 changed while restoring normal AMF config')
        t.run('delete', 'pod', 'ue2-0', '--wait=true', '--timeout=50s')
        a, _ = wait_snapshot(2, 55)
        result['normal_timer_restored'] = idle.idle_ue(a)['Data']['T3512Value'] == 3600
        result['ping'] = {name: '5 packets transmitted, 5 received' in idle.ping(name, 5) for name in ('ue', 'ue2')}
    finally:
        try:
            output, _ = probe.communicate(timeout=45)
        except subprocess.TimeoutExpired:
            probe.kill()
            output, _ = probe.communicate()
        result['ue1_traffic'] = dict(t.smf.fault.ping_metrics(output), all_received='300 packets transmitted, 300 received' in output)
    result['passed'] = all(result[k] for k in ('new_amf_pod', 'ue1_preserved', 'normal_timer_restored')) and all(result['ping'].values()) and result['ue1_traffic']['all_received'] and result['ue1_traffic']['reply_window_bounded']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--restore-values', type=Path, help='restore saved normal values and deliberately re-register UE2 after the expiry test')
    args = parser.parse_args()
    result = {'passed': False, 'scope': 'single VM, UE2 intentionally unreachable, actual negotiated T3512=30 plus standard 240-second margins; AMF takeover in mobile and implicit phases; SMF, UPF, relay survive'}
    if args.restore_values:
        result['scope'] = 'restore normal AMF timer configuration, preserve UE1, deliberately re-register UE2'
    with args.output.open('x') as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try:
                if args.restore_values:
                    restore_normal(args.restore_values.resolve(), result)
                else:
                    measure(result)
            except Exception as exc:
                result.update(passed=False, error=str(exc))
        result['scheduling'] = monitor.data
        result['passed'] = result['passed'] and monitor.data['max_sample_gap_ms'] < 1000
        json.dump(result, out, indent=2)
        out.write('\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
