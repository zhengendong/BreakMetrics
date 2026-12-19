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
