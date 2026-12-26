"""Tests for the rules of a swept body: where a contact is possible."""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest

from model_assembly_checker.assembly.sweep import contact_window, extent_along, pose_offsets


class Window(unittest.TestCase):
    def test_extent_along_an_axis(self):
        bounds = (0, 1, 2, 3, 4, 5)
        self.assertEqual(extent_along(bounds, "+X"), (0, 1))
        self.assertEqual(extent_along(bounds, "+Y"), (2, 3))
        self.assertEqual(extent_along(bounds, "+Z"), (4, 5))
        with self.assertRaises(ValueError):
            extent_along(bounds, "X")

    def test_a_window_where_the_body_cannot_reach_is_empty(self):
        # The body spans 0..10 along x, the overlap lies out of its reach.
        self.assertIsNone(contact_window((0, 10), (60, 70), "+X", 40))
        self.assertIsNone(contact_window((0, 10), (-70, -60), "-X", 40))

    def test_the_window_covers_every_pose_that_can_meet(self):
        # A body of 10 mm that meets an overlap at 12..20 mm along +x.
        window = contact_window((0, 10), (12, 20), "+X", 40)
        self.assertEqual(window, (2.0, 20.0))
        for distance in pose_offsets(40, window):
            # At that distance the body spans distance..distance+10 and
            # touches the overlap.
            self.assertTrue(distance + 10 >= 12 and distance <= 20)

    def test_the_window_of_a_negative_axis_is_mirrored(self):
        window = contact_window((0, 10), (-20, -12), "-X", 40)
        self.assertEqual(window, (12.0, 30.0))
        for distance in pose_offsets(40, window):
            self.assertTrue(-distance - 10 <= -12 and 10 - distance >= -20)

    def test_the_poses_of_the_even_grid_are_kept(self):
        window = (0.0, 40.0)
        self.assertEqual(pose_offsets(40, window), [40 * k / 10 for k in range(11)])

    def test_a_narrow_window_keeps_only_its_poses(self):
        window = (32.0, 40.0)
        self.assertEqual(pose_offsets(40, window)[:3], [32.0, 36.0, 40.0])

    def test_a_contact_between_the_poses_of_the_grid_is_looked_at_closer(self):
        poses = pose_offsets(40, (33.0, 34.0))
        self.assertEqual((len(poses), poses[0], poses[5], poses[-1]), (11, 33.0, 33.5, 34.0))

    def test_no_window_means_no_pose(self):
        self.assertEqual(pose_offsets(40, None), [])


if __name__ == "__main__":
    unittest.main()
