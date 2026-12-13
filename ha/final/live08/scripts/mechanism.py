"""Observe LIVE-08 without editing its checkout. Run from repo root with PYTHONPATH=ha/person4:ha/k8s."""
import argparse,fcntl,json,os,re,sys,time,threading,subprocess
from pathlib import Path
import lab,probe,suite,report
import takeover as t,session_soak as soak
from ha_ownership import owner
D=Path(os.environ['D'])
cache=Path(os.environ['P4_NETWORK_CACHE']) if os.getenv('P4_NETWORK_CACHE') else None
def guard():
 if lab.read('git','rev-parse','HEAD')!='19ce1d817759e9cbef9b1c6c348156d24c73729c' or lab.read('docker','ps','-aq'):
  raise RuntimeError('wrong revision or occupied Docker')
def states(n):
 a,s=soak.ready_snapshot(2)
 checkpoint_at=lab.stamp()
 p=t.pod(n)
 ids={k:v['containerID'] for k,v in probe.slots(p).items()}
 roles={nf:owner(nf,nf in ('relay','upf')) for nf in ('amf','smf','upf','relay')}
 addr={slot:probe.split_address('upf',slot) for slot in ('active','backup')}
 valid=all(ips==(['10.204.0.8'] if slot==roles['upf'] else []) for slot,ips in addr.items())
 if not valid or set(ids)!={'active','backup'} or not probe.ready(p):raise RuntimeError('standby or service address mismatch')
 return dict(at=lab.stamp(),checkpoint_at=checkpoint_at,created=p["metadata"]["creationTimestamp"],
             ready_since=next(v["lastTransitionTime"] for v in p["status"]["conditions"] if v["type"]=="Ready"),
             container_starts={k:v["state"]["running"]["startedAt"] for k,v in probe.slots(p).items()},pod=p['metadata']['uid'],containers=ids,owners=roles,unique_service_address=valid),a,s
def ctx(a):
 return {x['Data']['Supi']:([x[k] for k in ('RanUEID','AmfUEID','RanID','InitialContextSetup')], [x['Data'][k] for k in ('Guti','Tmsi','SecurityContextAvailable','UnauthenticatedSupi')]) for x in a['UEs']}
def compare(before,after,old,new,n):
 b,a,s=before;c,x,y=after
 checks=dict(pod_recreated=b['pod']!=c['pod'],both_containers_recreated=set(b['containers'].values()).isdisjoint(c['containers'].values()),
    contexts=ctx(a)==ctx(x) and len(ctx(a))==2 and all(u['Data']['SecurityContextAvailable'] for u in x['UEs']),
    nas_ul_dl=t.smf.amf.counts(a)==t.smf.amf.counts(x),
    amf_refs=t.smf.amf.session_refs(a)==t.smf.amf.session_refs(x),
    smf_session_identity=t.smf.session_identity(s)==t.smf.session_identity(y),
    ue_sessions_and_ip=old==new,other_owners=all(b['owners'][k]==c['owners'][k] for k in b['owners'] if k!=n))
 marker='HA owner acquired; restored 2 UE contexts' if n=='amf' else 'SMF HA owner ready: restored sessions=2'
 logs=t.run('logs',n+'-0','-c',c['owners'][n],'--timestamps')
 checks['restore_logged']=marker in logs
 def counts(cp):return {k:t.smf.amf.counts(cp)[v] for k,v in probe.UES.items()}
 return dict(before=b,after=c,checks=checks,passed=all(checks.values()),nas_before=counts(a),nas_after=counts(x),target=n,restore_marker=marker,restored_at=next((l.split()[0] for l in logs.splitlines() if marker in l),None))
def run(n,root):
 guard()
 row=next(r for r in suite.cases('pod-both',1) if r['target']==n)
 out=root/row['run_id']
 sessions=probe.sessions
 seen=[]
 def capture():
  values=sessions()
  state=states(n)
  if not seen: seen.append((state,values))
  else:lab.dump(out/'context.json',compare(seen[0][0],state,seen[0][1],values,n))
  return values
 probe.sessions=capture
 try:
  result=suite.trial(argparse.Namespace(suite='pod-both',output=root,images=None,upstream=None,upstream_commit=None,network_cache=cache),row)
 finally:probe.sessions=sessions
 extra=json.loads((out/'context.json').read_text())
 print(n,result['passed'],extra['checks'],flush=True)
 return result['passed'] and extra['passed']
if __name__=='__main__':
 with (lab.HERE/'lab.py').open() as lock:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  root=D/'mechanism';root.mkdir()
  ok=[]
  for n in ('amf','smf'):
   (D/'phase').write_text('pod-'+n)
   ok.append(run(n,root))
  if not all(ok):sys.exit(1)
