from dataclasses import replace
from types import SimpleNamespace
import math
import unittest

from gestures import DEFAULT_RANGE, GestureControl, Hand, describe_hand, media_pose, orientation


class GestureTests(unittest.TestCase):
    def setUp(self):
        self.hand = Hand("Right", ((100, 100, 0),) * 21, True, 65, 0.45, "vertical", None)
        self.control = GestureControl()
        self.time = 0.0
        self.level = 35.0
        self.cap = 60
        self.commands = []

    def run_frames(self, hand, seconds, sensitivity=3, calibrating=False):
        written = []
        for _ in range(round(seconds / 0.04)):
            volume, command = self.control.update(
                hand, self.time, self.level, self.cap, sensitivity, DEFAULT_RANGE, calibrating
            )
            self.time += 0.04
            if volume is not None:
                written.append(volume)
                self.level = volume
            if command is not None:
                self.commands.append(command)
        return written

    def test_angle_thresholds_and_small_pinches(self):
        self.assertEqual(orientation(40, 12, 60), "horizontal")
        self.assertIsNone(orientation(40, 40, 60))
        self.assertEqual(orientation(12, 40, 60), "vertical")
        self.assertIsNone(orientation(1, 1, 60))

    def test_vertical_engages_and_writes_within_a_few_frames(self):
        diagonal = replace(self.hand, orientation=None, distance=0.72)
        self.assertEqual(self.run_frames(diagonal, 0.24), [])
        self.assertEqual(self.run_frames(self.hand, 0.08), [])
        self.assertIsNone(self.control.active_orientation)
        self.assertEqual(self.run_frames(diagonal, 0.04), [])
        self.assertEqual(self.run_frames(self.hand, 0.20), [])
        self.assertEqual(self.control.active_orientation, "vertical")
        self.assertTrue(self.run_frames(replace(self.hand, distance=0.475), 0.08))

    def test_diagonal_and_brief_horizontal_stop_writes_before_switching_mode(self):
        self.run_frames(self.hand, 0.72)
        self.assertEqual(self.control.mode, "volume")
        self.assertEqual(self.run_frames(replace(self.hand, distance=0.8, orientation=None), 0.4), [])
        self.assertEqual(self.control.mode, "volume")
        horizontal = replace(self.hand, distance=0.8, orientation="horizontal")
        self.assertEqual(self.run_frames(horizontal, 0.16), [])
        self.assertEqual(self.control.mode, "volume")
        self.assertEqual(self.run_frames(horizontal, 0.36), [])
        self.assertEqual(self.control.mode, "held")
        self.assertEqual(self.run_frames(replace(self.hand, distance=0.78), 0.8), [])
        self.assertEqual(self.level, 35)
        self.assertEqual(self.control.mode, "volume")
        self.assertTrue(self.run_frames(replace(self.hand, distance=0.33), 0.8))
        self.assertLess(self.level, 35)

    def test_pause_holds_then_reanchors_at_a_different_distance(self):
        self.run_frames(self.hand, 0.72)
        self.control.paused = True
        pose = replace(self.hand, distance=0.84, pose="pause")
        self.assertEqual(self.run_frames(pose, 1.2), [])
        self.assertEqual(self.commands, [])
        self.assertEqual(self.control.mode, "held")
        self.control.paused = False
        new_pinch = replace(self.hand, distance=0.74)
        self.assertEqual(self.run_frames(new_pinch, 0.8), [])
        self.assertTrue(self.run_frames(replace(new_pinch, distance=0.86), 0.8))

    def test_loss_clipping_hardware_gap_and_hand_change_discard_motion(self):
        self.run_frames(self.hand, 0.72)
        changed = replace(self.hand, distance=0.8)
        for interrupted in (None, replace(self.hand, complete=False)):
            self.assertEqual(self.run_frames(interrupted, 0.04), [])
            self.assertFalse(self.control.stable)
            self.assertEqual(self.run_frames(changed, 0.78), [])
        self.time += 0.4
        self.assertEqual(self.run_frames(self.hand, 0.78), [])
        self.assertEqual(self.run_frames(replace(changed, side="Left"), 0.78), [])

    def test_pose_fires_once_and_requires_a_visible_neutral_release(self):
        palm = replace(self.hand, pose="pause")
        self.run_frames(palm, 0.65)
        self.assertEqual(self.commands, [])
        self.run_frames(palm, 2)
        self.assertEqual(self.commands, ["pause"])
        next_pose = replace(self.hand, pose="next")
        self.run_frames(None, 0.4)
        self.run_frames(next_pose, 1.4)
        self.assertEqual(self.commands, ["pause"])
        for action in ("next", "previous", "play"):
            self.run_frames(self.hand, 0.32)
            self.run_frames(replace(self.hand, pose=action), 1.12)
        self.assertEqual(self.commands, ["pause", "next", "previous", "play"])
        self.assertEqual(self.level, 35)

    def test_releasing_media_pose_clears_progress(self):
        self.run_frames(self.hand, 0.4)
        palm = replace(self.hand, pose="pause")
        self.run_frames(palm, 0.4)
        self.assertEqual(self.control.pose_candidate, "pause")
        self.assertGreater(self.control.pose_progress, 0.4)
        self.run_frames(self.hand, 0.04)
        self.assertIsNone(self.control.pose_candidate)
        self.assertEqual(self.control.pose_progress, 0)
        self.run_frames(palm, 0.4)
        self.assertEqual(self.commands, [])
        self.run_frames(palm, 0.4)
        self.assertEqual(self.commands, ["pause"])

    def test_sensitivity_and_rate_limit(self):
        results = []
        for sensitivity in (1, 3, 5):
            self.setUp()
            self.run_frames(replace(self.hand, distance=0.30), 0.72)
            writes = self.run_frames(replace(self.hand, distance=0.80), 0.40, sensitivity)
            self.assertGreater(len(writes), 0)
            self.assertLessEqual(max(b - a for a, b in zip([35] + writes, writes)), 4.21)
            results.append(self.level)
        self.assertEqual(results, sorted(set(results)))

    def test_cap_limits_gesture_writes_and_allows_continued_lowering(self):
        self.level = 54
        self.run_frames(replace(self.hand, distance=0.18), 0.8)
        self.assertEqual(max(self.run_frames(replace(self.hand, distance=1.2), 1.8)), 60)
        self.assertTrue(self.control.cap_reached)
        self.level = 60.00001  # Windows returns a floating-point scalar.
        self.assertLess(min(self.run_frames(replace(self.hand, distance=0.45), 0.9)), 59)
        self.assertFalse(self.control.cap_reached)
        self.level = 85
        self.control.hold_volume()
        self.assertEqual(self.run_frames(self.hand, 0.78), [])
        self.assertEqual(self.run_frames(replace(self.hand, distance=0.58), 0.78), [])
        self.assertTrue(self.control.cap_reached)
        self.assertTrue(all(value <= self.cap for value in
                            self.run_frames(replace(self.hand, distance=0.30), 0.78)))
        self.assertLess(self.level, 60)

    def test_calibration_disables_controls(self):
        self.run_frames(self.hand, 0.72)
        self.assertEqual(self.run_frames(replace(self.hand, distance=0.82, pose="play"), 2, calibrating=True), [])
        self.assertEqual(self.commands, [])
        self.assertEqual(self.control.mode, "held")


class LandmarkTests(unittest.TestCase):
    def make_pose(self, raised, thumb):
        points = [(300, 325, 0)]
        points.extend({
            "wide": [(281, 312, 0), (263, 299, 0), (244, 290, 0), (221, 276, 0)],
            "tucked": [(281, 312, 0), (278, 298, 3), (289, 283, 12), (310, 275, 15)],
            "up": [(280, 312, 0), (272, 291, 0), (269, 268, 0), (267, 246, 0)],
        }[thumb])
        for index, x in enumerate((282, 300, 318, 336)):
            points.extend([(x, 262, 0), (x, 235, 0), (x, 211, 0), (x, 188, 0)] if index in raised
                          else [(x, 262, 0), (x, 249, -11), (x, 264, -23), (x, 286, -22)])
        return tuple(points)

    def test_media_pose_geometry(self):
        for raised, thumb, expected in (
            ((0, 1, 2, 3), "wide", "pause"), ((), "up", "play"),
            ((0, 1), "tucked", "next"), ((0, 1, 2), "tucked", "previous"),
            ((0,), "wide", None), ((0, 1), "wide", None),
        ):
            with self.subTest(pose=expected):
                self.assertEqual(media_pose(self.make_pose(raised, thumb), 63), expected)

    def test_marks_a_hand_with_a_clipped_landmark_and_uses_square_pixel_distances(self):
        width, height = 900, 500
        points = list(self.make_pose((0, 1, 2, 3), "wide"))

        def describe():
            landmarks = [SimpleNamespace(x=x / width, y=y / height, z=z / width) for x, y, z in points]
            return describe_hand(landmarks, "Left", width, height)

        hand = describe()
        self.assertTrue(hand.complete)
        self.assertAlmostEqual(hand.distance, math.dist(points[4][:2], points[8][:2]) / 63)
        self.assertAlmostEqual(hand.angle, math.degrees(math.atan2(88, 61)))
        points[20] = (2, 100, 0)
        self.assertFalse(describe().complete)
        self.assertIsNone(describe().pose)


if __name__ == "__main__":
    unittest.main()
