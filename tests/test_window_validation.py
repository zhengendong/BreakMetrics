import unittest
from research.window_validation import weighted_quantile,training_summary,compare,aggregate
class WindowValidationTests(unittest.TestCase):
 def test_equal_dancer_weight_not_frame_weight(self):
  self.assertEqual(weighted_quantile({'a':[10]*100,'b':[100]},.9),100)
  self.assertEqual(weighted_quantile({'a':[10]*100,'b':[100]},.5),10)
  self.assertEqual(weighted_quantile({'a':[10],'b':[]},.9),10)
 def test_insufficient_dancers_no_interval(self):
  self.assertIsNone(training_summary({'a':[10,20]},'left_knee_angle')['equal_dancer_window_band'])
 def test_holdout_observation_not_in_training(self):
  def w(d,v):return {'dancer_id':d,'clip':d,'anchor_frame':1,'metrics':{'left_knee_angle':{'crosschecked_video_value':v,'crosschecked_frames':[1]}}}
  r=compare('P_FRONT','left_knee_angle',[w('a',150),w('b',170)],[w('c',180)],'heldout')
  self.assertEqual(len(r),1);self.assertEqual(r[0]['training_dancers'],2);self.assertFalse(r[0]['in_window_minmax'])
 def test_macro_not_dominated_by_repeat_windows(self):
  rr=[{'dancer_id':'A','in_dancer_median_range':True,'in_weighted_p10_p90':True,'in_window_minmax':True}]*10+[{'dancer_id':'B','in_dancer_median_range':False,'in_weighted_p10_p90':False,'in_window_minmax':False}]
  self.assertEqual(aggregate(rr)['in_weighted_p10_p90_macro'],.5)
if __name__=='__main__':unittest.main()
