"""Rebuilt exploratory KNN + constrained Viterbi; not identical to unavailable prior prototype."""
import json, numpy as np, pathlib, math
from collections import Counter
root=pathlib.Path(__file__).parent
labels=['IDLE','E_BACK','E_LEFT','P_FRONT','P_RIGHT','P_BACK','P_LEFT']
CORE=[11,12,13,14,15,16,23,24,25,26,27,28]
def states(n):
 return ([1,2]+[3,4,5,6]*100)[:n]
def get(prefix):
 p=next(x for x in (root/'recovered_poses').glob('*/pose.json') if x.parent.name.startswith(prefix)); return json.loads(p.read_text())
def features(data,mirror):
 w,h=data['width'],data['height'];points=np.full((len(data['frames']),12,2),np.nan)
 for i,(_,ps) in enumerate(data['frames']):
  if not ps:continue
  for j,k in enumerate(CORE):
   q=ps[k]
   if q and q[2]>=.35 and all(map(math.isfinite,q)):points[i,j]=[q[0]*w,q[1]*h]
 if mirror:
  points=points[:,[i^1 for i in range(12)],:]; points[:,:,0]*=-1
 sh=np.nanmean(points[:,:2],axis=1);hip=np.nanmean(points[:,6:8],axis=1)
 scale=np.nanpercentile(np.linalg.norm(sh-hip,axis=1),75)
 if not np.isfinite(scale) or scale<=0:scale=1
 p=(points-hip[:,None,:])/scale
 # relative coordinates, projected limb angles (cos/sin), shoulder and hip axis, relative height and temporal local motion
 def angle(a,b,c):
  u=p[:,a]-p[:,b];v=p[:,c]-p[:,b]
  with np.errstate(invalid='ignore',divide='ignore'):
   return np.sum(u*v,axis=1)/(np.linalg.norm(u,axis=1)*np.linalg.norm(v,axis=1))
 angles=np.stack([angle(0,2,4),angle(1,3,5),angle(0,6,8),angle(1,7,9),angle(6,8,10),angle(7,9,11),angle(8,6,7),angle(9,7,6)],axis=1)
 axes=np.concatenate([p[:,0]-p[:,1],p[:,6]-p[:,7],np.nanmean(p[:,0:2],axis=1)],axis=1)
 height=p[:,[4,5,10,11],1]
 vel=np.full((len(p),8),np.nan);vel[1:]=(p[1:,[4,5,10,11]]-p[:-1,[4,5,10,11]]).reshape(-1,8)
 return np.concatenate([p.reshape(-1,24),angles,axes,height,vel],axis=1)
def assign(x,n):
 c=x['centers'];y=np.full(n,-1,int); ss=states(len(c))
 for i,(t,s) in enumerate(zip(c,ss)):
  lo=round((c[i-1]+t)/2) if i else max(0,t-4); hi=round((t+c[i+1])/2) if i+1<len(c) else min(n,t+5)
  # near centers for phase templates: limit long staged/slow sections to center +/- 5 frames
  y[max(lo,t-5):min(hi,t+6)]=s
 if x.get('idle_before'):y[:x['idle_before']]=0
 if x.get('idle_after'):y[x['idle_after']:]=0
 return y
def train(items):
 donors=[]
 for item in items:
  p=get(item['prefix']);X=features(p,item['mirror']);Y=assign(item,len(X));donors.append((X,Y))
 return donors
def emissions(X,donors):
 costs=np.full((len(X),7),3.)
 for i,x in enumerate(X):
  per=[]
  for d,y in donors:
   delta=d-x;good=np.isfinite(delta);count=good.sum(1);dist=np.sqrt(np.nansum(delta**2,axis=1)/np.maximum(count,1));dist[count<15]=np.inf
   a=[]
   for s in range(7):
    cand=dist[y==s];a.append(np.min(cand) if len(cand) else np.inf)
   per.append(a)
  k=np.sort(np.asarray(per),axis=0)
  with np.errstate(invalid='ignore'):
   r=.75*k[0]+.25*k[min(1,len(k)-1)]
  r[~np.isfinite(r)]=2.5
  costs[i]=r
 return costs
def decode(cost,times):
 # segmental Viterbi, minimum two frames per stage, idle minimum 0.18s, legal cyclic order
 n=len(cost); cumulative=np.vstack([np.zeros(7), np.cumsum(cost*4,axis=0)]);dp=np.full((n+1,7),np.inf);back={}
 def dur(s,l,r):
  dt=(times[min(r-1,n-1)]-times[l])+(np.median(np.diff(times)) if n>1 else 1/30)
  if s==0:return 0 if dt>=.18 or l==0 or r==n else np.inf
  if dt<.055 or dt>2.2:return np.inf
  return .10*(math.log(max(dt,.055)/.25))**2
 preds={0:[1,2,3,4,5,6],1:[0],2:[1],3:[2,6],4:[3],5:[4],6:[5]}
 fps=1/max(np.median(np.diff(times)),1e-3)
 for r in range(1,n+1):
  for s in range(7):
   earliest=0 if s==0 else max(0,r-int(2.2*fps)-1)
   for l in range(earliest,r):
    penalty=dur(s,l,r)
    if not np.isfinite(penalty):continue
    if l==0:
     if s not in [0,1]:continue
     prev=-1;v=0.
    else:
     pr=preds[s];prev=pr[int(np.argmin(dp[l,pr]))];v=dp[l,prev]
    v+=cumulative[r,s]-cumulative[l,s]+penalty+(0.18 if s==0 and l>0 else 0.)
    if v<dp[r,s]:dp[r,s]=v;back[r,s]=(l,prev)
 s=int(np.argmin(dp[n]));total=float(dp[n,s]);r=n;out=np.zeros(n,int)
 while r:
  l,prev=back[r,s];out[l:r]=s;r=l;s=prev
 return total,out
def run(item,donors):
 data=get(item['prefix']);ts=np.array([x[0] for x in data['frames']])/90000
 options=[(*decode(emissions(features(data,m),donors),ts),m) for m in [False,True]]
 c,y,m=min(options,key=lambda x:x[0]);truth=item.get('centers',[])
 # expected centers, not precise segment borders
 hit=sum(y[t]==s for t,s in zip(truth,states(len(truth))))
 starts=[(i,labels[y[i]]) for i in range(len(y)) if i==0 or y[i]!=y[i-1]]
 closures=[i for i,s in starts if s=='P_BACK']
 return {'prefix':item['prefix'],'frames':len(y),'detected':data['detected'],'mirror':m,'centers_hit':int(hit),'centers_total':len(truth),'closures':closures,'segments':starts}
if __name__=='__main__':
 import warnings
 warnings.filterwarnings('ignore',category=RuntimeWarning)
 ann=json.loads((root/'pilot_annotations.json').read_text());donors=train(ann['training'])
 results=[run(it,donors)for it in ann['test']]
 (root/'rebuilt_phase_results.json').write_text(json.dumps(results,indent=2))
 for r in results:print(r,flush=True)
