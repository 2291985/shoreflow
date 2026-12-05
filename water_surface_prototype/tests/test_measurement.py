"""Known-motion and invalid-measurement tests, using no river precision claims."""
import copy
import json
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import flowcore
from demo import make_demo
from flowcore import analyze, homography, project, validate


class MeasurementTests(unittest.TestCase):
    def test_known_motion_and_direction(self):
        for dx, dy in [(3,0),(-2,0),(2,2)]:
            with self.subTest(dx=dx,dy=dy):
                result=analyze(make_demo(dx=dx,dy=dy,count=5))
                self.assertEqual(result['status'],'exploratory')
                self.assertGreater(result['summary']['valid_grid_coverage'],0.8)
                self.assertAlmostEqual(result['summary']['median_vx_m_s'],dx*.1,delta=.01)
                self.assertAlmostEqual(result['summary']['median_vy_m_s'],-dy*.1,delta=.01)

    def test_variable_timestamps_change_physical_speed(self):
        payload=make_demo(count=5)
        for i,frame in enumerate(payload['frames']):
            frame['t']=i*.2
        result=analyze(payload)
        self.assertAlmostEqual(result['summary']['median_speed_m_s'],.15,delta=.01)

    def test_scale_changes_velocity(self):
        payload=make_demo(count=5)
        payload['calibration']['width_m']*=2
        result=analyze(payload)
        self.assertAlmostEqual(result['summary']['median_vx_m_s'],.6,delta=.02)

    def test_low_texture_rejects_instead_of_filling(self):
        result=analyze(make_demo(flat=True,count=5))
        self.assertEqual(result['status'],'rejected')
        self.assertIsNone(result['summary']['median_speed_m_s'])
        self.assertEqual(result['summary']['valid_cells'],0)

    def test_camera_motion_rejects(self):
        result=analyze(make_demo(camera_dx=2,count=5))
        self.assertEqual(result['status'],'rejected')
        self.assertIn('camera_motion',result['rejection_counts'])

    def test_excessive_displacement_rejects(self):
        result=analyze(make_demo(dx=13,count=5))
        self.assertEqual(result['status'],'rejected')
        self.assertIsNone(result['summary']['median_speed_m_s'])

    def test_invalid_calibration_and_timing(self):
        cases=[]
        p=make_demo(count=4);p['frames'][2]['t']=p['frames'][1]['t'];cases.append(p)
        p=make_demo(count=4);p['calibration']['points'][2]=p['calibration']['points'][1];cases.append(p)
        p=make_demo(count=4);p['calibration']['width_m']=float('nan');cases.append(p)
        p=make_demo(count=4);p['calibration']['water_plane_confirmed']=False;cases.append(p)
        p=make_demo(count=4);p['fixed_camera_confirmed']=False;cases.append(p)
        p=make_demo(count=4);p['source_kind']='real_video';cases.append(p)
        p=make_demo(count=4);p['frames'][0]['gray_b64']='bad';cases.append(p)
        for i,p in enumerate(cases):
            with self.subTest(case=i), self.assertRaises(ValueError):validate(p)

    def test_perspective_mapping_is_not_single_scale(self):
        h=homography([[60,20],[260,20],[300,220],[20,220]],2,3)
        self.assertAlmostEqual(project(h,60,20)[0],0,places=8)
        self.assertAlmostEqual(project(h,300,220)[1],0,places=8)
        top=project(h,170,40)[0]-project(h,160,40)[0]
        bottom=project(h,170,200)[0]-project(h,160,200)[0]
        self.assertGreater(top,bottom)

    def test_static_region_intersection_is_rejected(self):
        payload=make_demo(count=4)
        payload['static_region']=[0,90,319,120]
        with self.assertRaises(ValueError):validate(payload)

    def test_zero_motion_has_no_direction(self):
        result=analyze(make_demo(dx=0,count=4))
        self.assertEqual(result['status'],'exploratory')
        self.assertLess(result['summary']['median_speed_m_s'],.01)
        self.assertTrue(all(v['direction_deg'] is None for v in result['vectors'] if v['valid']))

    @unittest.skipUnless(flowcore.BACKEND=='opencv','OpenCV backend not available')
    def test_opencv_backend_agrees_with_pure_python(self):
        # The two implementations must stay interchangeable: same status,
        # same accepted cells, and speeds within a pixel-sampling tolerance.
        for kw in [dict(dx=3),dict(dx=2,dy=2),dict(dx=-2)]:
            with self.subTest(**kw):
                payload=make_demo(count=6,**kw)
                try:
                    flowcore.BACKEND='opencv'
                    fast=analyze(payload)
                    flowcore.BACKEND='python'
                    slow=analyze(payload)
                finally:
                    flowcore.BACKEND='opencv' if flowcore._np is not None and flowcore._cv2 is not None else 'python'
                self.assertEqual(fast['status'],slow['status'])
                self.assertEqual(fast['summary']['valid_cells'],slow['summary']['valid_cells'])
                self.assertAlmostEqual(fast['summary']['median_speed_m_s'],slow['summary']['median_speed_m_s'],delta=.005)


if __name__=='__main__':unittest.main()
