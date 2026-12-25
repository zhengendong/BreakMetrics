import os
import unittest
from unittest.mock import patch
from backend import pipeline
from research.auto_phase.adapter_v021 import load_donors, segment

class OpenModelTests(unittest.TestCase):
    def test_clean_checkout_default_model(self):
        with patch.dict(os.environ, {}, clear=True):
            func, path = pipeline.load_segmenter()
        self.assertIs(func, segment)
        self.assertEqual(path.name, "v0.2.1.npz")
        donors, version = load_donors(path)
        self.assertEqual(len(donors), 6)
        self.assertTrue(version.startswith("knn-open-v0.2.1-"))
        for x,y in donors:
            self.assertEqual(x.shape[1], 50)
            self.assertTrue((y >= 0).all())

    def test_custom_segmenter_no_unrequested_model(self):
        with patch.dict(os.environ, {"BREAKMETRICS_SEGMENTER": "os:getcwd"}, clear=True):
            func, path = pipeline.load_segmenter()
        self.assertIs(func, os.getcwd)
        self.assertIsNone(path)
