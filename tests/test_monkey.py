import hashlib
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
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

    def test_other_ways_to_move_the_user_dir_are_dropped(self):
        for line in ('config/project_settings_override="res://extra.cfg"', 'config/custom_user_dir_name.macos="real"',
                     '"config/custom_user_dir_name"="real"', 'application/config/custom_user_dir_name="real"'):
            out = cli.isolate_user_dir("[application]\n" + line + "\n", "godot-monkey-abc")
            self.assertNotIn(line, out)

    def test_only_this_runs_folder_is_removed(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(cli, "data_dir", return_value=Path(d)):
            folders = [Path(d) / n for n in ("godot-monkey-abc", "godot-monkey-other", "My Game")]
            for f in folders:
                f.mkdir()
            left = cli.remove_user_dir("godot-monkey-abc", [(0, "MONKEY_USERDIR %s" % f) for f in folders])
            self.assertEqual(left, [])
            self.assertEqual([f.exists() for f in folders], [False, True, True])


def make_project(folder):
    shutil.copytree(CLEAN, folder)
    return Path(folder)


class CopyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gm-test-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.proj = make_project(self.tmp / "some folder" / "J\u00f6rg \u6e38\u620f")
        self.work = self.tmp / "godot-monkey-work"

    def copy(self):
        self.work.mkdir(parents=True)
        return cli.make_copy(self.proj, self.work, 1, cli.build_parser().parse_args(["x"]))

    @unittest.skipIf(os.name == "nt", "needs links")
    def test_links_become_plain_copies_and_loops_are_skipped(self):
        shared = self.tmp / "shared"
        shared.mkdir()
        (shared / "a.txt").write_text("real")
        (self.proj / "shared").symlink_to(shared)
        (self.proj / "a.txt").symlink_to(shared / "a.txt")
        (self.proj / "up").symlink_to("..")
        (shared / "back").symlink_to(self.proj)
        (self.proj / "dead").symlink_to("nowhere")
        (self.proj / "self").symlink_to("self")
        dest = self.copy()
        self.assertFalse([p for p in dest.rglob("*") if p.is_symlink()])
        self.assertFalse((dest / "up").exists() or (dest / "shared" / "back").exists())
        (dest / "a.txt").write_text("changed")
        (dest / "shared" / "a.txt").write_text("changed")
        self.assertEqual((shared / "a.txt").read_text(), "real")

    @unittest.skipIf(os.name == "nt", "needs POSIX file modes")
    def test_read_only_and_locked_files_do_not_keep_the_copy_alive(self):
        ro = self.proj / "assets"
        ro.mkdir()
        (ro / "a.txt").write_text("a")
        (self.proj / "b.txt").write_text("b")
        if hasattr(os, "chflags"):
            os.chflags(self.proj / "b.txt", stat.UF_IMMUTABLE)
            self.addCleanup(os.chflags, self.proj / "b.txt", 0)
        os.mkfifo(self.proj / "pipe")
        (self.proj / "project.godot").chmod(0o444)
        ro.chmod(0o555)
        self.addCleanup(ro.chmod, 0o755)
        self.assertTrue((self.copy() / "assets" / "a.txt").exists())
        shutil.rmtree(self.work)

    def test_temp_folder_inside_the_project_is_not_copied_into_itself(self):
        self.work = self.proj / "tmp" / "godot-monkey-work"
        self.assertEqual(list((self.copy() / "tmp").iterdir()), [])


class OutTests(unittest.TestCase):
    def test_only_our_own_report_is_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.assertIsNone(cli.out_problem(d / "new"))
            self.assertIsNone(cli.out_problem(d))
            (d / "report.md").write_text("my notes")
            self.assertIn("not a godot-monkey report", cli.out_problem(d))
            self.assertIn("not a folder", cli.out_problem(d / "report.md"))
            with mock.patch("sys.stderr", new=DEVNULL):
                self.assertEqual(cli.main([str(CLEAN), "--out", str(d), "--godot", sys.executable]), 2)
            self.assertEqual((d / "report.md").read_text(), "my notes")
            (d / "report.json").write_text('{"tool": "godot-monkey 0.1.0"}')
            self.assertIsNone(cli.out_problem(d))


# Stands in for Godot: makes the save folder, then acts as told by FAKE.
FAKE_GODOT = """#!%s
import os, re, subprocess, sys, time
name = re.search('custom_user_dir_name="(.*)"', open("project.godot", encoding="utf-8").read()).group(1)
os.makedirs(os.path.join(os.environ["FAKE_DATA"], name))
mode = os.environ["FAKE"]
if "--import" in sys.argv and mode != "import":
    os.rmdir(os.path.join(os.environ["FAKE_DATA"], name))
    sys.exit()
print("MONKEY_START seed=1 display=headless signature=tree", flush=True)
if mode == "child":
    p = subprocess.Popen(["sleep", "12"], start_new_session=True)
    print("MONKEY_END steps=1 stuck_ms=0", flush=True)
    sys.exit()
open(os.environ["FAKE_PID"], "w").write(str(os.getpid()))
time.sleep(60)
""" % sys.executable


@unittest.skipIf(os.name == "nt", "needs POSIX signals")
class StopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gm-test-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.data = self.tmp / ("Library/Application Support" if sys.platform == "darwin" else ".local/share")
        self.data.mkdir(parents=True)
        (self.tmp / "t").mkdir()
        self.pid = self.tmp / "pid"
        fake = self.tmp / "godot"
        fake.write_text(FAKE_GODOT)
        fake.chmod(0o755)

    def start(self, mode):
        env = dict(os.environ, HOME=str(self.tmp), TMPDIR=str(self.tmp / "t"), GODOT=str(self.tmp / "godot"),
                   FAKE=mode, FAKE_DATA=str(self.data), FAKE_PID=str(self.pid), PYTHONPATH=str(ROOT))
        env.pop("XDG_DATA_HOME", None)
        # A shell that runs the tests in the background makes them ignore Ctrl-C; undo that for the tool.
        tool = subprocess.Popen(
            [sys.executable, "-m", "godot_monkey", str(CLEAN), "--hang", "50", "--out", str(self.tmp / "o")],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        self.addCleanup(tool.stdout.close)
        self.addCleanup(tool.kill)
        return tool

    def assert_nothing_left(self):
        self.assertEqual(list((self.tmp / "t").iterdir()), [])
        self.assertEqual(list(self.data.iterdir()), [])

    def test_stopping_the_tool_stops_the_game_and_cleans_up(self):
        for mode, sig in (("import", signal.SIGINT), ("play", signal.SIGINT),
                          ("play", signal.SIGTERM), ("play", signal.SIGHUP)):
            with self.subTest(mode=mode, sig=sig):
                tool = self.start(mode)
                for _ in range(200):
                    if self.pid.exists() and self.pid.read_text():
                        break
                    time.sleep(0.05)
                game = int(self.pid.read_text())
                self.pid.unlink()
                tool.send_signal(sig)
                tool.communicate(timeout=20)
                self.assertEqual(tool.returncode, 130)
                self.assertRaises(ProcessLookupError, os.kill, game, 0)
                self.assert_nothing_left()

    def test_program_left_by_the_game_does_not_block_the_tool(self):
        t0 = time.monotonic()
        out, _ = self.start("child").communicate(timeout=30)
        self.assertLess(time.monotonic() - t0, 10)
        self.assertIn("still running", out)
        self.assert_nothing_left()


@unittest.skipUnless(HAVE_GODOT, "Godot not found")
class RealSaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gm-test-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.proj = make_project(self.tmp / "my g\u00e4me")
        self.pg = self.proj / "project.godot"

    def play(self):
        before = set(os.listdir(cli.data_dir()))
        code, _ = run_tool(self.proj, self.tmp / "o", "--seconds", "2", "--seed", "1")
        new = {n for n in set(os.listdir(cli.data_dir())) - before if n.startswith("gm-test-")}
        log = (self.tmp / "o" / "godot.log").read_text(encoding="utf-8")
        used = [x.split("MONKEY_USERDIR ")[1] for x in log.splitlines() if "MONKEY_USERDIR " in x][0]
        return code, log, used, new

    def test_autoload_writes_land_in_the_throwaway_folder_which_is_deleted(self):
        (self.proj / "early.gd").write_text(
            'extends Node\nfunc _init():\n\tvar f = FileAccess.open("user://early.txt", FileAccess.WRITE)\n'
            '\tprint("EARLY ", f.get_path_absolute())\n')
        bad = '[application]\nconfig/use_custom_user_dir=true\nconfig/custom_user_dir_name="gm-test-real"\n'
        (self.proj / "extra.cfg").write_text(bad)
        (self.proj / "override.cfg").write_text(bad)
        text = self.pg.read_text().replace(
            "[application]", '[application]\nconfig/project_settings_override="res://extra.cfg"')
        self.pg.write_text(text + '\n[autoload]\n\nEarly="*res://early.gd"\n')
        code, log, used, new = self.play()
        self.assertEqual((code, new), (0, set()))
        self.assertTrue(Path(used).name.startswith("godot-monkey-"))
        self.assertIn("EARLY " + used, log)
        self.assertFalse(Path(used).exists())

    def test_no_input_is_sent_when_user_dir_is_not_the_throwaway_one(self):
        name = "gm-test-" + self.tmp.name[-8:]
        self.addCleanup(shutil.rmtree, str(cli.data_dir() / name), True)
        real = cli.isolate_user_dir
        with mock.patch.object(cli, "isolate_user_dir", lambda text, _n: real(text, name)):
            code, log, used, _new = self.play()
        self.assertEqual((code, Path(used).name), (1, name))
        self.assertNotIn("MONKEY_INPUT", log)
        self.assertTrue(Path(used).exists())  # not ours by name, so it is left alone


if __name__ == "__main__":
    unittest.main()
