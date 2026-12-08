#!/usr/bin/env python3
"""Verify periodic registration, connected/deactivated AMF takeover, and original-Session recovery."""
import argparse
import datetime
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
import integrated
import takeover as t
idle=integrated.local_module('idle_takeover')
timers=integrated.local_module('timer_expiry')
paired=integrated.local_module('paired_upf')
dn=integrated.local_module('dn')


def wake_packet_counts(output):
    counts=re.search(r'(\d+) packets transmitted, (\d+) received',output)
    if not counts:
        raise RuntimeError('missing wake packet summary')
    sent,received=map(int,counts.groups())
    if sent!=10 or not 0<=received<=sent:
        raise RuntimeError('unexpected wake packet count')
    return {'sent':sent,'received':received,'lost':sent-received}


def measure(r):
    _, initial_s=t.snapshot(2)
    config=t.run('exec','amf-0','-c','active','--','cat','/free5gc/config/amfcfg.yaml')
    if not re.search(r'^\s*t3512Value:\s*30\s*(?:#.*)?$',config,re.MULTILINE):
        raise RuntimeError('requires staged T3512=30; no UE re-registration')
    t.run('exec','ue2-0','--','./nr-cli',idle.UE2,'-e','deregister disable-5g')
    timers.wait_snapshot(1)
    t.run('delete','pod','ue2-0','--wait=true','--timeout=55s')
    a,s=timers.wait_snapshot(2,60)
    r['ue1_preserved_during_ue2_registration']=t.smf.session_identity(timers.ue1(initial_s))==t.smf.session_identity(timers.ue1(s))
    if idle.idle_ue(a)['Data']['T3512Value']!=30:raise RuntimeError('UE2 timer not negotiated')
    t.run('exec','ue2-0','--','sysctl','-w','net.ipv6.conf.uesimtun0.disable_ipv6=1');idle.ping('ue2',3)
    a,s=t.snapshot(2);original=paired.stable_identity(s)
    ip=next(x['Fields']['PDUAddress'] for x in s['Sessions'] if x['Fields']['Identifier']==idle.UE2)
    uid=idle.gnb_ue_id(t.run('exec','gnb-0','--','./nr-cli',idle.GNB,'-e','ue-list'),idle.idle_ue(a)['AmfUEID'])
    since=datetime.datetime.now(datetime.timezone.utc).isoformat()
    with tempfile.TemporaryFile(mode='w+t') as traffic:
        probe=subprocess.Popen(t.K+['exec','ue-0','--','ping','-D','-n','-c','600','-i','.1','-W','2','-I','uesimtun0','10.204.0.1'],stdout=traffic,stderr=subprocess.STDOUT,text=True)
        try:
            t.run('exec','gnb-0','--','./nr-cli',idle.GNB,'-e','ue-release '+uid)
            print('Waiting for periodic registration under candidate',flush=True)
            time.sleep(38)
            a,s=t.snapshot(2);u=idle.idle_ue(a)
            log=t.run('logs','amf-0','-c',integrated.owner('amf'),'--since-time',since)
            r['periodic_completed']='RegistrationType: Periodic Registration Updating' in log and 'Handle Registration Complete' in log
            r['connected_deactivated']=u.get('Idle') is None and all(x['Released'] and x.get('DeactivationAccepted') for x in u['Sessions'])
            r['checkpoint_version']=a['Version']
            if not r['periodic_completed'] or not r['connected_deactivated']:raise RuntimeError('periodic connected/deactivated boundary not observed')
            owner=integrated.owner('amf');backup='backup' if owner=='active' else 'active';beforepod=t.pod('amf');standby=t.status(beforepod,backup)['containerID']
            t.kill_container(t.status(beforepod,owner))
            for _ in range(100):
                try:
                    after_a,after_s=t.snapshot(2)
                    if integrated.owner('amf')==backup:break
                except Exception:pass
                time.sleep(.2)
            else:raise RuntimeError('AMF takeover failed')
            r['same_pod_and_standby']=beforepod['metadata']['uid']==t.pod('amf')['metadata']['uid'] and standby==t.status(t.pod('amf'),backup)['containerID']
            r['takeover_preserved_counts_refs_sessions']=t.smf.amf.counts(a)==t.smf.amf.counts(after_a) and t.smf.amf.session_refs(a)==t.smf.amf.session_refs(after_a) and t.smf.session_identity(s)==t.smf.session_identity(after_s)
            r['deactivation_preserved']=idle.idle_ue(after_a)['Sessions']==u['Sessions']
            reply=dn.ping(ip,10)
            r['wake_packets']=wake_packet_counts(reply.stdout)
            r['wake_output']=reply.stdout
            r['wake_received']=r['wake_packets']['received']
            final=dn.ping(ip,5)
            r['dn_recovery']=r['wake_received']>=9 and final.returncode==0 and '5 packets transmitted, 5 received' in final.stdout
            a,s=timers.wait_snapshot(2)
            r['session_identity_preserved']=original==paired.stable_identity(s)
            r['uplink']='5 packets transmitted, 5 received' in idle.ping('ue2',5)
        finally:
            try:probe.wait(timeout=75)
            except subprocess.TimeoutExpired:probe.kill();probe.wait()
            traffic.seek(0);out=traffic.read();r['ue1_traffic']=dict(t.smf.fault.ping_metrics(out),all_received='600 packets transmitted, 600 received' in out)
    r['passed']=all(r.get(k,False) for k in ('ue1_preserved_during_ue2_registration','periodic_completed','connected_deactivated','same_pod_and_standby','takeover_preserved_counts_refs_sessions','deactivation_preserved','dn_recovery','session_identity_preserved','uplink')) and r['ue1_traffic']['all_received'] and r['ue1_traffic']['reply_window_bounded']

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    result={'passed':False,'scope':'single VM; real T3512=30 periodic registration; connected/deactivated AMF takeover; wake allows at most one missing reply out of ten, followed by five of five downlink and uplink replies'}
    with args.output.open('x') as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try: measure(result)
            except Exception as exc: result.update(passed=False,error=str(exc))
        result['scheduling']=monitor.data
        result['passed']=result['passed'] and monitor.data['max_sample_gap_ms']<1000
        json.dump(result,out,indent=2);out.write('\n')
    print(json.dumps(result,indent=2))
    raise SystemExit(0 if result['passed'] else 1)
