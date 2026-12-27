"""Offline Windows release checks. No system input or live game required."""
import ast
import unittest
from pathlib import Path
from unittest.mock import patch

import health
import positions
import respawn
import roblox_window as rw
import studio


class ReleaseTests(unittest.TestCase):
    def test_release_has_no_ai_entry_point(self):
        source = Path(__file__).with_name("pulse.py").read_text(encoding="utf-8")
        self.assertIn("AI Supervisor  ·  Coming soon", source)
        self.assertNotIn("--check-supervisor", source)
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                for name in node.names:
                    self.assertNotIn(name.name, {"monitoring", "astra", "ai_panel", "supervisor"})
            if isinstance(node, ast.ImportFrom):
                self.assertNotIn(node.module, {"monitoring", "astra", "ai_panel", "supervisor"})

    def test_scaling(self):
        points = [[400, 300, 3], [799, 599, 1]]
        self.assertTrue(positions.bind_legacy(points, (0, 0, 800, 600)))
        self.assertEqual(positions.offset(points[0], (1600, 900)), (800, 450))
        self.assertEqual(positions.offset(points[1], (1600, 900)), (1599, 899))
        self.assertFalse(positions.bind_legacy(points, (0, 0, 1920, 1080)))
        self.assertEqual(positions.offset(points[0], (800, 600)), (400, 300))

    def test_invalid_legacy_point(self):
        points = [[0, 0, 1], [800, 300, 1]]
        with self.assertRaises(RuntimeError):
            positions.bind_legacy(points, (0, 0, 800, 600))
        self.assertEqual(len(points[0]), 3)

    def test_low_and_full(self):
        h = health.Health()
        node = {"low_hp": "rest", "full_hp": "train"}
        self.assertIsNone(h.observe("low_hp", node))
        self.assertEqual(h.observe("low_hp", node), "low_hp")
        h.latched = "low_hp"
        self.assertIsNone(h.observe("low_hp", node))
        for _ in range(5):
            self.assertIsNone(h.observe("full_hp", node))
        self.assertEqual(h.observe("full_hp", node), "full_hp")

    def test_death_once_per_camera(self):
        d = respawn.Detector()
        with patch.object(respawn, "aerial", side_effect=[True, True, False, False]):
            self.assertFalse(d.update(None, 0))
            self.assertTrue(d.paused)
            self.assertFalse(d.update(None, 1))
            self.assertTrue(d.update(None, 2))
            self.assertFalse(d.paused)
            self.assertFalse(d.update(None, 3))

    def test_studio_routes(self):
        nodes = studio.first()
        nodes["start"]["next"] = "train"
        nodes["train"] = dict(kind="preset", next=None, low_hp="rest")
        nodes["rest"] = dict(kind="wait", next=None, full_hp="train")
        self.assertEqual(studio.path_order(nodes), ["train", "rest"])

    def test_focus_recovery(self):
        with patch.object(rw, "find", return_value=3), patch.object(rw, "pid", return_value=42), patch.object(rw, "u") as api, patch.object(rw, "bounds", return_value=(0,0,800,600)):
            api.IsIconic.return_value = False
            api.GetForegroundWindow.return_value = 7
            session = rw.Session(False, True, False)
            self.assertTrue(session.poll())
            api.GetForegroundWindow.return_value = 3
            self.assertTrue(session.poll())
            session.stable = 0
            self.assertIsNone(session.poll())
