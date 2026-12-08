import unittest

from rcom.video_overlay import VideoOverlay


class OverlayTests(unittest.TestCase):
    def test_strip_is_left_aligned_white_on_blue_with_only_top_right_rounded(self):
        overlay = VideoOverlay(1280,720)
        pixels = bytes((12,20,30))*(1280*720)
        data = dict(step=2,total=5,mode="Position",target=-100,velocity=200,position=-50,observedAt=10)
        result,text = overlay.render(pixels,data,10)
        self.assertEqual(len(result),len(pixels))
        self.assertIn("Mode: Position,  Target: -100 10⁻³ rev",text)
        self.assertEqual(result[:1280*3],pixels[:1280*3])
        top = (720-overlay.strip_height)*1280*3
        self.assertEqual(result[top:top+3],bytes(overlay.blue))
        corner=top+(overlay.strip_width-1)*3
        self.assertEqual(result[corner:corner+3],bytes((12,20,30)))
        self.assertIn(b"\xff\xff\xff",result[top:])
        self.assertLessEqual(overlay.strip_width,1280)
        self.assertTrue(all(n>0 for n in overlay.rows))

    def test_stale_or_missing_actuals_are_unknown_instead_of_zero(self):
        overlay=VideoOverlay(640,400)
        data=dict(step=1,total=2,mode="Velocity",target=500,velocity=450,position=100,observedAt=10)
        text=overlay.label(data,12)
        self.assertIn("Target: 500 RPM",text)
        self.assertIn("Current Velocity: — RPM,  Current Position: — 10⁻³ rev",text)
