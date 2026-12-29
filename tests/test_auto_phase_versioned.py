import json,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from research.auto_phase import v01_rebuilt, v02_closure, v021_closure
BASE=Path(__file__).resolve().parents[1]/'research'/'auto_phase'/'parameters'
def config(s):return json.loads((BASE/f'{s}.json').read_text(encoding="utf-8"))
def pose(n=160):return {'width':640,'height':480,'frames':[[i*3000,None] for i in range(n)]}
def evidence(data,vis):
 n=len(data['frames']);return np.ones(n,dtype=bool),np.full(n,1.5),np.full(n,.8)
def path(seq):return {'segments':seq,'closures':[x[0] for x in seq if x[1]=='P_BACK']}
class PhaseVersions(unittest.TestCase):
 def test_recurrence_parity(self):
  rng=np.random.default_rng(42)
  for n in (32,54):
   costs=rng.uniform(0,1,(n,7));t=np.arange(n)/30
   old=v01_rebuilt.decode(costs,t);new=v02_closure.fast_decode(costs,t)
   self.assertAlmostEqual(old[0],new[0],places=8);np.testing.assert_array_equal(old[1],new[1])
 def test_startup_period_not_repeat_prior(self):
  p=path([(0,'IDLE'),(6,'E_BACK'),(60,'E_LEFT'),(68,'P_FRONT'),(76,'P_RIGHT'),(85,'P_BACK'),(95,'P_LEFT'),(101,'P_FRONT'),(112,'P_RIGHT'),(122,'P_BACK'),(135,'IDLE')])
  with patch.object(v02_closure,'pose_evidence',evidence),patch.object(v021_closure,'pose_evidence',evidence):
   a=v02_closure.close_cycles(pose(),p,config('v0.2'))
   b=v021_closure.close_cycles(pose(),p,config('v0.2.1'))
  self.assertEqual(a['supported_closures'],[85]);self.assertEqual(b['supported_closures'],[85,122])
 def test_spurious_short_restart_rejected(self):
  p=path([(0,'IDLE'),(20,'E_BACK'),(22,'E_LEFT'),(24,'P_FRONT'),(26,'P_RIGHT'),(33,'P_BACK'),(39,'IDLE')])
  with patch.object(v021_closure,'pose_evidence',evidence):r=v021_closure.close_cycles(pose(),p,config('v0.2.1'))
  self.assertEqual(r['rejected_closures'],[33]);self.assertEqual(r['episodes'][0]['terminal_state'],'REJECTED_RESTART')
 def test_imbalanced_drill_rejected(self):
  p=path([(0,'E_BACK'),(2,'E_LEFT'),(4,'P_FRONT'),(6,'P_RIGHT'),(54,'P_BACK'),(66,'IDLE')])
  with patch.object(v021_closure,'pose_evidence',evidence):r=v021_closure.close_cycles(pose(),p,config('v0.2.1'))
  self.assertEqual(r['rejected_closures'],[54])
 def test_missing_return_uncertain_not_false_confirm(self):
  p=path([(0,'IDLE'),(6,'E_BACK'),(14,'E_LEFT'),(22,'P_FRONT'),(30,'P_RIGHT'),(38,'P_BACK'),(48,'IDLE')])
  def missing(data,vis):
   g,k,h=evidence(data,vis);g[38:45]=False;return g,k,h
  with patch.object(v021_closure,'pose_evidence',missing):r=v021_closure.close_cycles(pose(),p,config('v0.2.1'))
  self.assertEqual(r['uncertain_closures'],[38]);self.assertEqual(r['supported_closures'],[])
if __name__=='__main__':unittest.main()
