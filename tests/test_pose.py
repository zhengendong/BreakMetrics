import unittest
from backend.pose import acceptable_pose, crop_box
class PoseTests(unittest.TestCase):
    def test_crop_reverses_source_aspect_dimensions(self):
        self.assertEqual(crop_box(1280,720,[.25,100/720,980/1280,680/720]),(320,100,980,680))
    def test_small_region_rejected(self):
        with self.assertRaises(ValueError): crop_box(1280,720,[.25,.25,.26,.26])
    def test_large_jump_blanked(self):
        self.assertFalse(acceptable_pose((.9,.5),(.4,.5)))
        self.assertTrue(acceptable_pose((.5,.58),(.4,.5)))
