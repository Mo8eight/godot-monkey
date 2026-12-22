import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from godot_monkey import cli  # noqa: E402

DEMO = ROOT / "examples" / "demo"
CLEAN = ROOT / "tests" / "fixtures" / "clean"
HAVE_GODOT = cli.find_godot() is not None
DEVNULL = open(os.devnull, "w")


def tree_hash(folder):
    h = hashlib.sha256()
    for p in sorted(Path(folder).rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(folder)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def run_tool(project, out, *extra):
    argv = [str(project), "--out", str(out), "--quiet"] + list(extra)
    with mock.patch("sys.stdout", new=DEVNULL):
        code = cli.main(argv)
    return code, json.loads((Path(out) / "report.json").read_text()) if (Path(out) / "report.json").exists() else None


class UnitTests(unittest.TestCase):
    def test_patch_adds_autoload_section(self):
        out = cli.patch_project_godot('config_version=5\n\n[application]\n\nconfig/name="x"\n')
        self.assertIn("[autoload]", out)
        self.assertIn("GodotMonkey=", out)

    def test_patch_puts_monkey_first(self):
        out = cli.patch_project_godot('[autoload]\n\nGame="*res://game.gd"\n')
        lines = out.splitlines()
        self.assertLess(lines.index([x for x in lines if x.startswith("GodotMonkey")][0]),
                        lines.index('Game="*res://game.gd"'))

    def test_find_godot_uses_env(self):
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "godot"
            fake.write_text("#!/bin/sh\n")
            fake.chmod(0o755)
            with mock.patch.dict(os.environ, {"GODOT": str(fake)}):
                self.assertEqual(cli.find_godot(), str(fake))

    def test_relative_godot_path_becomes_absolute(self):
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "godot"
            fake.write_text("#!/bin/sh\n")
            fake.chmod(0o755)
            self.assertEqual(cli.find_godot(os.path.relpath(fake)), os.path.abspath(os.path.relpath(fake)))

    def test_missing_godot_exits_2(self):
        with tempfile.TemporaryDirectory() as d:
            env = {k: v for k, v in os.environ.items() if k != "GODOT"}
            env["PATH"] = d
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(cli, "MAC_APP", "/nonexistent"):
                with mock.patch("sys.stderr", new=DEVNULL):
                    self.assertEqual(cli.main([str(CLEAN), "--out", d]), 2)

    def test_not_a_project_exits_2(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch("sys.stderr", new=DEVNULL):
                self.assertEqual(cli.main([d, "--out", d]), 2)

    def test_error_lines_are_findings_and_warnings_are_not(self):
        run = cli.Run()
        run.started = True
        run.ended = True
        run.lines = [
            (0.1, "MONKEY_START seed=1 display=headless signature=tree"),
            (0.5, "MONKEY_INPUT 3 tap 1.0 2.0"),
            (0.6, "SCRIPT ERROR: Invalid call."),
            (0.6, "          at: f (res://a.gd:1)"),
            (0.7, "WARNING: something minor"),
            (0.8, "ERROR: Something engine"),
            (0.9, "MONKEY_END steps=3 stuck_ms=100"),
        ]
        args = cli.build_parser().parse_args(["x"])
        res = cli.analyse(run, 0, None, "/tmp/none", args, False)
        kinds = [f["type"] for f in res["findings"]]
        self.assertEqual(kinds, ["script error", "engine error"])
        self.assertEqual(res["findings"][0]["after_input"], 3)

    def test_stuck_screen_only_with_pixels(self):
        args = cli.build_parser().parse_args(["x", "--stuck", "5"])
        for sig, expect in (("pixels", True), ("tree", False)):
            run = cli.Run()
            run.started = run.ended = True
            run.lines = [(0.1, "MONKEY_START seed=1 display=x11 signature=" + sig),
                         (9.0, "MONKEY_END steps=9 stuck_ms=8000")]
            res = cli.analyse(run, 0, None, "/tmp/none", args, False)
            self.assertEqual(any(f["type"] == "stuck screen" for f in res["findings"]), expect)
            self.assertEqual(res["stuck_longest_s"], 8.0)


@unittest.skipUnless(HAVE_GODOT, "Godot 4 not found (set GODOT)")
class GodotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gm-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_demo_shows_error_and_hang_and_is_not_modified(self):
        before = tree_hash(DEMO)
        code, rep = run_tool(DEMO, Path(self.tmp) / "o", "--seed", "1", "--seconds", "25")
        self.assertEqual(code, 1)
        kinds = {f["type"] for f in rep["findings"]}
        self.assertIn("script error", kinds)
        self.assertIn("hang", kinds)
        self.assertEqual(before, tree_hash(DEMO))
        self.assertTrue((Path(self.tmp) / "o" / "report.md").exists())

    def test_clean_project_exits_0(self):
        code, rep = run_tool(CLEAN, Path(self.tmp) / "o", "--seed", "1", "--seconds", "8")
        self.assertEqual(code, 0)
        self.assertEqual(rep["findings"], [])
        self.assertGreater(rep["steps"], 10)

    def test_same_seed_same_input_list(self):
        def inputs(seed):
            _, rep = run_tool(CLEAN, Path(self.tmp) / ("o%d" % seed), "--seed", str(seed), "--steps", "60")
            return [x.split(" | ")[0] for x in rep["inputs"]]
        a, b, c = inputs(5), inputs(5), inputs(6)
        self.assertEqual(len(a), 60)
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_broken_script_stops_early_and_exits_1(self):
        proj = Path(self.tmp) / "broken"
        shutil.copytree(CLEAN, proj)
        (proj / "main.gd").write_text("extends Control\nfunc _ready(:\n\tpass\n")
        code, rep = run_tool(proj, Path(self.tmp) / "o", "--seed", "1", "--seconds", "60")
        self.assertEqual(code, 1)
        self.assertLess(rep["seconds_run"], 40)
        self.assertTrue(rep["findings"])


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAVE_GODOT, "Godot not found")
class QuitEarlyTests(unittest.TestCase):
    def test_game_that_quits_is_not_clean(self):
        with tempfile.TemporaryDirectory() as d:
            project = Path(d) / "quitter"
            shutil.copytree(CLEAN, project)
            (project / "quit.gd").write_text(
                "extends Node\n\nfunc _ready():\n\tget_tree().create_timer(1.5).timeout.connect(get_tree().quit)\n")
            pg = project / "project.godot"
            pg.write_text(cli.patch_project_godot(pg.read_text()).replace(
                'GodotMonkey="*res://_godot_monkey/monkey.gd"', 'Quit="*res://quit.gd"'))
            code, data = run_tool(project, Path(d) / "out", "--seconds", "20", "--seed", "1")
            self.assertEqual(code, 2)
            self.assertEqual(data["status"], "quit early")


class SaveSafetyTests(unittest.TestCase):
    def test_user_dir_is_replaced(self):
        text = '[application]\nconfig/name="x"\nconfig/use_custom_user_dir=false\nconfig/custom_user_dir_name="real"\n'
        out = cli.isolate_user_dir(text, "godot-monkey-abc")
        self.assertNotIn('"real"', out)
        self.assertNotIn("use_custom_user_dir=false", out)
        self.assertIn('config/custom_user_dir_name="godot-monkey-abc"', out)

    def test_only_our_folder_is_removed(self):
        with tempfile.TemporaryDirectory() as d:
            ours = Path(d) / "godot-monkey-abc"
            other = Path(d) / "My Game"
            ours.mkdir()
            other.mkdir()
            cli.remove_user_dir([(0, "MONKEY_USERDIR %s" % ours), (0, "MONKEY_USERDIR %s" % other)])
            self.assertFalse(ours.exists())
            self.assertTrue(other.exists())
