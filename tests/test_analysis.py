import unittest
from backend.analysis import empty_report

class AnalysisContractTests(unittest.TestCase):
    def test_stub_cannot_be_mistaken_for_a_score(self):
        report=empty_report("example")
        self.assertEqual(report['action'],'flare')
        self.assertEqual(report['schemaVersion'],1)
        self.assertIsNone(report['rubricVersion'])
        self.assertEqual(set(report['stages']),{"entry","connection"})
        for stage in report['stages'].values():
            self.assertEqual(stage,{"status":"unconfigured","score":None,"suggestions":[]})

from backend.analysis import report as analysis_report

class EvaluationViewTests(unittest.TestCase):
    def _evaluation(self):
        return {"status":"independent_pilot_diagnostic_not_score","score":None,
                "reference_version":"0.1.0-pilot","anchor_source":"manual_reviewed",
                "mirror":False,"limitations":[],
                "results":[{"attempt":1,"cycle":2,"phase":"P_LEFT",
                            "anchor_frame":62,"end_frame":68,"anchor_s":2.07,
                            "window_frames":[62,63],
                            "metrics":{"left_knee_angle":{
                                "crosschecked_video_value":172.0,
                                "crosschecked_frames":[62],"deviation":"inside",
                                "outside_distance":0,"evidence_status":"multiple",
                                "reference":{"target":165.0,"lower":150.0,"upper":179.0,
                                             "circular_offsets":False,"dancers":6,"windows":9}},
                                       "trunk_tilt":{
                                "crosschecked_video_value":58.0,
                                "crosschecked_frames":[62],"deviation":"inside",
                                "outside_distance":0,"evidence_status":"multiple",
                                "reference":{"target":55.0,"lower":-17.0,"upper":9.0,
                                             "circular_offsets":True,"dancers":4,"windows":8}}}}]}

    def test_evaluation_is_descriptive_never_scored(self):
        report=analysis_report("example",self._evaluation())
        self.assertEqual(report['stages']['connection']['status'],'ready')
        self.assertIsNone(report['stages']['connection']['score'])
        seg=report['evaluation']['segments'][0]
        self.assertEqual(seg['anchorSource'],'manual_reviewed')
        self.assertIsNone(seg['anchorConfidence'])
        by_key={m['key']:m for m in seg['metrics']}
        self.assertEqual(by_key['trunk_tilt']['displayValue'],3.0)

    def test_manual_correction_is_fallback_not_overwrite(self):
        report=analysis_report("example",self._evaluation(),{0:60})
        seg=report['evaluation']['segments'][0]
        self.assertEqual(seg['anchorFrame'],60)
        self.assertEqual(seg['anchorSource'],'manual_corrected')
        self.assertTrue(seg['anchorCorrected'])

from backend.analysis import frame_metrics

class FrameMetricsTests(unittest.TestCase):
    def _pose(self):
        pts=[None]*33
        for k,(x,y) in {11:(.45,.3),12:(.55,.3),13:(.4,.45),14:(.6,.45),
                        15:(.38,.6),16:(.62,.6),23:(.46,.55),24:(.54,.55),
                        25:(.4,.75),26:(.6,.75),27:(.35,.95),28:(.65,.95)}.items():
            pts[k]=[x,y,.99]
        return {"width":640,"height":360,"timebase":90000,
                "frames":[[0,pts],[3003,None]]}
    def _ev(self):
        return {"mirror":False,"scale_px":90.0,"results":[
            {"metrics":{"left_knee_angle":{},"landmark.11.x":{}}}]}
    def test_frame_metrics_no_interpolation(self):
        fm=frame_metrics(self._pose(),self._ev())
        self.assertIsNotNone(fm['frames'][0]['metrics']['left_knee_angle'])
        self.assertFalse(fm['frames'][1]['hasPose'])
        self.assertIsNone(fm['frames'][1]['metrics']['left_knee_angle'])
        self.assertNotIn('landmark.11.x',fm['frames'][0]['metrics'])


class PipelineReportTests(unittest.TestCase):
    def test_frame_metrics_without_evaluation(self):
        pose = FrameMetricsTests()._pose()
        fm = frame_metrics(pose, None)
        self.assertEqual(fm['status'], 'no_evaluation')
        self.assertFalse(fm['mirrorKnown'])
        self.assertIsNotNone(fm['frames'][0]['metrics']['left_knee_angle'])
        self.assertTrue(fm['metricMeta'])

    def test_pending_correction_marks_stale_with_original(self):
        ev = EvaluationViewTests()._evaluation()
        report = analysis_report("example", ev, {"a1-c2-P_LEFT-1": 60})
        view = report['evaluation']
        self.assertTrue(view['stale'])
        seg = view['segments'][0]
        self.assertEqual(seg['segmentId'], 'a1-c2-P_LEFT-1')
        self.assertEqual(seg['anchorFrame'], 60)
        self.assertEqual(seg['originalAnchorFrame'], 62)

    def test_cycles_candidate_vs_confirmed(self):
        seg = {"segments": [], "episodes": [], "cycles": [
            {"attemptId": 1, "cycleId": 1, "startFrame": 0,
             "closureFrame": 30, "status": "supported", "reasons": []},
            {"attemptId": 1, "cycleId": 2, "startFrame": 30,
             "closureFrame": None, "status": "incomplete",
             "reasons": ["未闭合"]}]}
        report = analysis_report("example", None, segmentation=seg)
        self.assertEqual(report['cycles']['candidateCycles'], 2)
        self.assertEqual(report['cycles']['confirmedCycles'], 1)
        self.assertIsNone(report['score'])
