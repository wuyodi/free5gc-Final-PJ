import argparse,json,os,subprocess,time
from pathlib import Path
parser=argparse.ArgumentParser(description='Verify fixed secondary IP and exclusive single-node IPAM lease')
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args()
out=args.output.resolve().open('x')
os.chdir(Path(__file__).resolve().parents[2])
K=['ha/k8s/tools/kubectl','--kubeconfig','ha/k8s/runtime/kubeconfig']
ns='cndifp-network-check'
def run(*args):return subprocess.check_output(K+list(args),text=True,stderr=subprocess.STDOUT,timeout=100)
def apply(obj):return subprocess.run(K+['apply','-f','-'],input=json.dumps(obj),text=True,check=True,capture_output=True).stdout
def pod(name,nad):
 return {'apiVersion':'v1','kind':'Pod','metadata':{'name':name,'namespace':ns,'annotations':{'k8s.v1.cni.cncf.io/networks':nad}},'spec':{'terminationGracePeriodSeconds':1,'restartPolicy':'Never','containers':[{'name':'probe','image':'busybox@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec','command':['sleep','3600']}]}}
def ready(name):run('-n',ns,'wait','--for=condition=Ready','pod/'+name,'--timeout=90s')
def address(name):
 p=json.loads(run('-n',ns,'get','pod',name,'-o','json'))
 return [a for n in json.loads(p['metadata']['annotations']['k8s.v1.cni.cncf.io/network-status']) if n['name'].endswith('/a') for a in n.get('ips',[])]
r={'scope':'single kind node, secondary bridge network only; no NF or SCTP failover','passed':False}
# A dedicated fresh namespace prevents touching other experiments.
created=False
try:
 run('create','namespace',ns)
 created=True
 for name,ip in [('a','10.204.0.240'),('b','10.204.0.241')]:
  config={'cniVersion':'0.3.1','name':'cndifp-check-'+name,'type':'bridge','bridge':'ha-core','isGateway':True,'ipMasq':False,'ipam':{'type':'host-local','subnet':'10.204.0.0/24','rangeStart':ip,'rangeEnd':ip,'gateway':'10.204.0.1'}}
  apply({'apiVersion':'k8s.cni.cncf.io/v1','kind':'NetworkAttachmentDefinition','metadata':{'name':name,'namespace':ns},'spec':{'config':json.dumps(config)}})
  apply(pod(name,name));ready(name)
 r['initial_fixed_ip']=address('a')==['10.204.0.240']
 r['ping']= '3 packets transmitted, 3 packets received' in run('-n',ns,'exec','a','--','ping','-c','3','-W','2','10.204.0.241')
 apply(pod('contender','a'))
 for _ in range(30):
  events=run('-n',ns,'get','events','--field-selector','involvedObject.name=contender','-o','json')
  if 'no IP addresses available' in events:break
  time.sleep(1)
 r['duplicate_rejected']='no IP addresses available' in events
 if not r['duplicate_rejected']:raise RuntimeError('expected explicit IPAM exhaustion evidence')
 run('-n',ns,'delete','pod','a','--wait=true','--timeout=60s','--grace-period=1')
 ready('contender')
 r['replacement_fixed_ip']=address('contender')==['10.204.0.240']
 r['replacement_ping']='3 packets transmitted, 3 packets received' in run('-n',ns,'exec','contender','--','ping','-c','3','-W','2','10.204.0.241')
 r['passed']=all(r[k] for k in ('initial_fixed_ip','ping','duplicate_rejected','replacement_fixed_ip','replacement_ping'))
except Exception as exc:r['error']=str(exc)
finally:
 if created:
  try:run('delete','namespace',ns,'--wait=true','--timeout=90s')
  except Exception as exc:r.update(passed=False,cleanup_error=str(exc))
 json.dump(r,out,indent=2);out.write('\n');out.close()
 print(json.dumps(r,indent=2))
if not r['passed']:raise SystemExit(1)
