import os,sys,time,json,hashlib,threading,argparse
from http.client import HTTPConnection
from pathlib import Path
from http.server import ThreadingHTTPServer
from backend.server import Handler,Store
parser=argparse.ArgumentParser(description="Actual local upload-to-evaluation regression; no private data shipped")
parser.add_argument("--success",required=True,type=Path)
parser.add_argument("--failure",required=True,type=Path)
parser.add_argument("--expected-cycles",type=int,default=5)
parser.add_argument("--data",type=Path,default=Path("runtime/mvp_acceptance"))
args=parser.parse_args()
root=Path.cwd()
runtime=args.data.resolve()
runtime.mkdir(parents=True,exist_ok=True)
assert os.environ['BREAKMETRICS_OFFLINE_POSE']=='required'
host='127.0.0.1'
http=ThreadingHTTPServer((host,0),Handler)
http.preview_hosts=set();http.store=Store(runtime,root/'models/pose_landmarker_heavy.task')
port=http.server_port
threading.Thread(target=http.serve_forever,daemon=True).start()
def req(path,method='GET',body=None,headers=None,accepted=(200,)):
 c=HTTPConnection(host,port,timeout=30)
 try:
  c.request(method,path,body,headers or {});r=c.getresponse();raw=r.read()
  assert r.status in accepted,(path,r.status,raw[:160])
  return json.loads(raw) if r.getheader('Content-Type','').startswith('application/json') else raw
 finally:c.close()
def wait(id):
 previous=None; start=time.monotonic()
 for _ in range(720):
  j=req('/api/clips/'+id);stage=j.get('pipeline',{}).get('stage')
  if stage!=previous:print("stage",stage,flush=True);previous=stage
  if j['status'] in ('ready','failed'):return j,round(time.monotonic()-start,1)
  time.sleep(.5)
 raise TimeoutError('job')
def upload(p,label):
 print("IMPORT",label,flush=True)
 r=req('/api/clips','POST',p.read_bytes(),{'Content-Type':'application/octet-stream','X-Filename':label+'.mp4'},accepted=(202,))
 j,elapsed=wait(r['id']);print("status",j['status'],j.get('pipeline'),"seconds",elapsed,flush=True)
 if j['status']!='ready':raise RuntimeError(j.get('error'))
 return r['id'],j,elapsed
def measure(id,j,label,elapsed):
 base='/api/clips/'+id
 p=req(base+'/pose');s=req(base+'/segmentation');a=req(base+'/analysis');m=req(base+'/frame-metrics')
 ev=a.get('evaluation'); image=json.loads((runtime/id/'image_pose.json').read_text()) if (runtime/id/'image_pose.json').exists() else None
 print("RESULT",label, "frames",len(p['frames']),"detected",p['detected'],"isolated",p.get('network_isolation'),"image isolated",(image or {}).get('network_isolation'),"confirmed",a['cycles']['confirmedCycles'],"segments",len(s['segments']),"evaluated",len(ev['segments']) if ev else 0,"frame metrics",len(m['frames']),flush=True)
 assert p.get('network_isolation')=='linux-seccomp-deny-network-v1'
 assert len(m['frames'])==len(p['frames'])
 if ev:
  assert image and image['network_isolation']=='linux-seccomp-deny-network-v1'
  assert ev['stale'] is False and ev['score'] is None
  prompt=req(base+'/ai-coach/prompt',accepted=(200,409))
  print("AI PROMPT",bool(prompt.get('messages')),"(preview only)",flush=True)
 else: print("NO EVALUATION",j['pipeline']['evaluation'],flush=True)
 return {"clip":label,"id":id,"frames":len(p['frames']),"detected":p['detected'],"confirmed":a['cycles']['confirmedCycles'],"segments":len(s['segments']),"evaluation_segments":len(ev['segments']) if ev else 0,"elapsed_s":elapsed,"pipeline":j['pipeline'],"image_frames":len(image['frames']) if image else 0}
try:
 assert req('/api/health')['ok']
 assert b'html' in req('/')[:100]
 # Real user-authorized silent footage. The kernel worker guard was independently
 # proven with a synthetic blank video in both VIDEO and IMAGE before this test.
 # All upload traffic below is solely local loopback; no AI generation requested.
 id,j,elapsed=upload(args.success.resolve(),'five-circle-regression')
 out=[measure(id,j,'five-circle-regression',elapsed)]
 assert j['pipeline']['stage']=='done' and j['pipeline']['evaluation']['status']=='ready',j
 assert out[0]['confirmed']==args.expected_cycles and out[0]['evaluation_segments']>0,out[0]
 pdir=runtime/id
 def h(name):return hashlib.sha256((pdir/name).read_bytes()).hexdigest()
 unchanged={n:h(n) for n in ('pose.json','image_pose.json','segmentation.json','play.mp4')}
 old=json.loads((pdir/'evaluation.json').read_text())
 ref=json.loads((root/'standards/flare/reference/v0.1.0-pilot.json').read_text())
 ref['reference_version']='0.1.0-pilot-integration-test-only'
 refpath=runtime/'reference-test-only.json';refpath.write_text(json.dumps(ref))
 os.environ['BREAKMETRICS_REFERENCE']=str(refpath)
 req('/api/clips/'+id+'/reanalyze','POST',json.dumps({'mode':'evaluation'}),{'Content-Type':'application/json'},accepted=(202,))
 j,elapsed=wait(id); new=json.loads((pdir/'evaluation.json').read_text())
 assert j['pipeline']['stage']=='done' and j['pipeline']['evaluation']['status']=='ready',j
 assert all(h(n)==v for n,v in unchanged.items())
 assert new['reference_version']==ref['reference_version'] and new['evaluation_revision']!=old['evaluation_revision']
 assert (pdir/'history'/f"evaluation-{old['evaluation_revision']}.json").exists()
 print("EVALUATION-ONLY PASS",elapsed,old['evaluation_revision'],new['evaluation_revision'],new['reference_version'],flush=True)
 # Restore production pilot through the same evaluation-only pathway.
 del os.environ['BREAKMETRICS_REFERENCE']
 req('/api/clips/'+id+'/reanalyze','POST',json.dumps({'mode':'evaluation'}),{'Content-Type':'application/json'},accepted=(202,))
 restored,_=wait(id);assert restored['pipeline']['evaluation']['referenceVersion']=='0.1.0-pilot'
 print("REFERENCE RESTORED",flush=True)
 # Exercise actual failure and no false score, not an invented segmentation fixture.
 path=args.failure.resolve()
 id,j,elapsed=upload(path,'incomplete-start-regression')
 out.append(measure(id,j,'incomplete-start-regression',elapsed))
 print("FAILURE EXPECTED 0, got",out[-1]['confirmed'],flush=True)
 assert out[-1]["confirmed"]==0
 (runtime/'acceptance-summary.json').write_text(json.dumps(out,indent=2))
finally:
 http.shutdown();http.store.worker.shutdown(wait=True);http.server_close()
