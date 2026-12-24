"""Run a saved experimental version on the same original-timestamp pose JSON.

Template manifest (private): array of entries with pose_path, mirror, centers,
idle_before, idle_after. Paths relative to manifest. Centers are original
zero-based frame indices. No media download or score.
"""
import argparse,json
from pathlib import Path
from . import v01_rebuilt,v02_closure,v021_closure
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--templates',type=Path,required=True);p.add_argument('--pose',type=Path,required=True);p.add_argument('--version',choices=['v0.2','v0.2.1'],default='v0.2.1')
 a=p.parse_args()
 engine=v02_closure if a.version=='v0.2' else v021_closure
 donors=[]
 for t in read(a.templates):
  x=read(a.templates.parent/t['pose_path']);f=v01_rebuilt.features(x,t['mirror']);y=v01_rebuilt.assign(t,len(f));donors.append((f,y))
 data=read(a.pose);path=engine.phase_path(data,donors)
 cfg=read(Path(__file__).parent/'parameters'/f'{a.version}.json')
 closures=engine.close_cycles(data,path,cfg)
 print(json.dumps({'version':a.version,'raw_phase_path':path,'cycle_validation':closures},ensure_ascii=False,indent=2,allow_nan=False))
if __name__=='__main__':main()
