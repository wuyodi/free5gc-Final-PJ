"""Supplementary 5/10/20 UE runs from LIVE-08. All adaptations are process-local."""
from mechanism import D,lab,guard,cache,t,soak,owner,suite,probe
import multi_ue as multi,ue_population as pop
import argparse,inspect,time,json,os,sys,fcntl,subprocess,re,datetime,shutil
from pathlib import Path
def instrument(fn,changes):
 src=inspect.getsource(fn)
 for old,new in changes:
  if src.count(old)!=1:raise RuntimeError('unexpected source '+old)
  src=src.replace(old,new)
 exec(compile(src,'<external-'+fn.__name__+'>','exec'),fn.__globals__)
instrument(pop.takeovers,[("for nf in ('amf', 'smf'):", "for nf in ('smf',):")])
instrument(multi.subscriber,[('<= 16','<= 20'),('through 16','through 20')])
instrument(pop.names,[('4, 8, 16','5, 10, 20'),('4, 8 or 16','5, 10 or 20')])
instrument(soak.containers,[("'upf2', 'relay'","'upf', 'upf-standby', 'relay', 'relay-standby'")])
instrument(pop.measure,[("result['traffic'][ue] = probe.traffic(output.read())","raw=output.read(); (stage_out / (ue+'.normal.ping.txt')).write_text(raw); result['traffic'][ue] = probe.traffic(raw)")])
enroll=multi.add_ue
def counted(payload,number=2,**kw):
 enroll(payload,number,**kw)
 a,s=soak.ready_snapshot(number)
 with (pop.stage_out/'enrollment.jsonl').open('a') as f:
  print(json.dumps(dict(at=lab.stamp(),expected=number,registered=len(a['UEs']),sessions=len(s['Sessions']))),file=f)
multi.add_ue=counted
def wait_replies(outputs):
 deadline=time.monotonic()+8
 while True:
  if all(b'icmp_seq=' in os.pread(out.fileno(),8192,0) for out in outputs.values()):return
  if time.monotonic()>deadline:raise RuntimeError('missing pre-fault coverage')
  time.sleep(.1)
t.wait_replies=wait_replies
instrument(t.phase,[('        # Per-UE traffic','        wait_replies(outputs)\n        # Per-UE traffic'),
 ('        fault_start = time.monotonic()', '        epoch=time.time(); globals()["last_trigger"]=epoch\n        fault_start = time.monotonic()'),
 ('            output = outputs[ue].read()',"""            output = outputs[ue].read()
            (stage_out/(ue+'.'+nf+'.ping.txt')).write_text(output)"""),
 ('result = {"victim": active,','result = {"epoch":epoch,"victim": active,')])
phase=t.phase
def trial(nf,*args,**kwargs):
 with open(t.stage_out/(nf+'-owner.log'),'w') as log:
  monitor=subprocess.Popen(t.K+['logs',nf+'-0','-c',args[0],'-f','--timestamps'],stdout=log,stderr=log)
  try: data=phase(nf,*args,**kwargs)
  finally:
   if monitor.poll() is None: monitor.terminate()
   monitor.wait(timeout=10)
 data.setdefault('epoch',t.last_trigger)
 if data.get('passed'):
  mark='HA restored UE bindings' if nf=='amf' else 'SMF HA owner ready: restored sessions='
  lines=t.run('logs',nf+'-0','-c',data['survivor'],'--timestamps').splitlines()
  stamps=[datetime.datetime.fromisoformat(s.split()[0][:26]+'+00:00').timestamp() for s in lines if mark in s]
  times=[x for x in stamps if x>=data['epoch']]
  data['observed_restore_ms']=round(1000*(min(times)-data['epoch']),3) if times else None
  data['observed_owner']=owner(nf)
  data['passed'] &= data['observed_owner']==data['survivor']
 lab.dump(t.stage_out/(nf+'-timing.json'),data)
 return data
t.phase=trial
def run(total,out):
 if total==5 and os.getenv('RESUME_UE2')=='1':
  prov=lab.owned()
  if (out/'enrollment.jsonl').exists() or prov!=json.loads((out/'deployment/provenance.json').read_text()) or prov['split_target']!='both':
   raise RuntimeError('cannot resume')
  soak.ready_snapshot(1)
 else:
  guard()
  lab.fresh(argparse.Namespace(variant='ha',output=out/'deployment',images=None,network_cache=cache,split_target='both'))
  prov=lab.owned()
 pop.stage_out=t.stage_out=out
 lab.add_ue(None)
 probe.check_versions(prov,'ha')
 pop.stage_out=t.stage_out=out
 payload=lab.K8/'runtime'/('p4-pop-'+str(time.time_ns()))
 a,s=soak.ready_snapshot(2)
 r={'initial_ues':len(a['UEs']),'initial_sessions':len(s['Sessions']),'total':total,'started':lab.stamp(),'passed':False}
 try:
  from collect_trace import collect,follow,stop
  streams=follow(out,t.K)
  with t.smf.fault.SchedulingMonitor() as mon:
   pop.measure(r,payload,total,True)
  r['scheduling']=mon.data
  r['passed']=bool(r.get('functional_passed') and not mon.data['clock_steps'] and mon.data['max_sample_gap_ms']<1000 and all(d['passed'] for d in r['takeovers'].values()))
 except Exception as exc:
  if 'mon' in locals(): r['scheduling']=mon.data
  r['error']=str(exc)
  raise
 finally:
  r['finished']=lab.stamp()
  lab.dump(out/'population.json',r)
  if 'streams' in locals(): stop(streams)
  collect(out,t.K)
 if not r['passed']:raise RuntimeError('population failed')
 suite.recycle(prov)
if __name__=='__main__':
 with (lab.HERE/'lab.py').open() as lock:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  for total in map(int,sys.argv[1:]):
   pop.names(total)
   (D/'phase').write_text('smf-only-'+str(total))
   run(total,D/('isolate-'+str(total)))
   print('Verified',total,flush=True)
