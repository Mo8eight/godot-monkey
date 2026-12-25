import hashlib
import io
import json
import os
import re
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
sys.path.insert(0, str(ROOT / "addons"))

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
            old = os.getcwd()
            os.chdir(d)  # on Windows there is no relative path from one drive to another
            try:
                self.assertEqual(cli.find_godot("godot"), os.path.abspath("godot"))
            finally:
                os.chdir(old)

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

    def test_inputs_after_the_last_beat_are_counted(self):
        run = cli.Run()
        run.started = True
        run.lines = [(0.1, "MONKEY_BEAT ms=1 step=3 stuck_ms=0"), (0.2, "MONKEY_INPUT 4 tap 1.0 2.0"),
                     (0.3, "MONKEY_INPUT 5 tap 1.0 2.0")]
        res = cli.analyse(run, -9, "hang", "/tmp/none", cli.build_parser().parse_args(["x"]), False)
        self.assertEqual((res["steps"], res["findings"][0]["after_input"]), (5, 5))

    def test_the_save_path_with_the_user_name_is_hidden(self):
        home = "/home/jane-doe/.local/share"
        for saves in (home, "/mnt/jane-doe/custom"):  # the expected folder, and another one Godot reports
            run = cli.Run()
            run.started = run.ended = True
            run.lines = [(0.1, "MONKEY_USERDIR %s/godot-monkey-abc" % saves),
                         (0.2, "SCRIPT ERROR: cannot open %s/godot-monkey-abc/a.dat" % saves),
                         (0.2, "          at: f (%s/b.gd:1)" % saves)]
            with mock.patch.object(cli, "data_dir", return_value=Path(home)):
                res = cli.analyse(run, 0, None, "/tmp/none", cli.build_parser().parse_args(["x"]), False)
            self.assertEqual(res["findings"][0]["message"],
                             "SCRIPT ERROR: cannot open <saves>/godot-monkey-abc/a.dat\n          at: f (<saves>/b.gd:1)")

    def test_the_save_path_is_hidden_after_text_without_a_line_end(self):
        for before in ("Loading..", "ERROR: no save yet "):
            run = cli.Run()
            run.feed(io.StringIO(before + "MONKEY_USERDIR /mnt/jane-doe/custom/godot-monkey-abc\n"))
            self.assertEqual(run.lines[0][1], before)
            clean = cli.cleaner("/tmp/none", cli.save_parents(run.lines))
            self.assertEqual(clean(run.lines[1][1]), "MONKEY_USERDIR <saves>/godot-monkey-abc")

    def test_a_long_log_does_not_look_up_the_same_path_again(self):
        real = os.path.realpath
        with mock.patch("os.path.realpath", side_effect=real) as looked_up:
            self.findings("tick\n" * 1000)
        self.assertLess(looked_up.call_count, 10)

    def test_a_save_folder_near_the_top_does_not_garble_the_log(self):
        with mock.patch.object(cli, "data_dir", return_value=Path("/")):
            self.assertEqual(cli.save_parents([(0, "MONKEY_USERDIR /x"), (0, "MONKEY_USERDIR ")]), [])

    def test_a_button_text_is_not_a_load_failure(self):
        args = cli.build_parser().parse_args(["x"])
        for text, expect in (('MONKEY_INPUT 1 button 0 | Retry "Cannot load save"', None),
                             ('ERROR: Failed to load script "res://a.gd"', "script did not load")):
            run = cli.Run()
            run.t0 -= 5
            run.started, run.last_beat, run.lines = True, time.monotonic(), [(0.1, text)]
            proc = mock.Mock()
            proc.poll.side_effect = [None, 0]  # runs for one more look, then ends
            self.assertEqual(cli.watch(proc, run, args), expect)

    def test_a_cut_off_input_line_is_skipped(self):
        for cut in ("MONKEY_INPUT", "MONKEY_INPUT ", "MONKEY_INPUT x"):
            run = cli.Run()
            run.started = True
            run.lines = [(0.1, "MONKEY_INPUT 4 tap 1.0 2.0"), (0.2, "SCRIPT ERROR: x"), (0.3, cut)]
            res = cli.analyse(run, -9, "hang", "/tmp/none", cli.build_parser().parse_args(["x"]), False)
            self.assertEqual((res["steps"], len(res["findings"])), (4, 2))

    def test_text_without_a_line_end_hides_nothing(self):
        # printraw("Loading..") puts the next line, ours or an error, on the same line
        run = cli.Run()
        run.feed(io.StringIO("Loading..MONKEY_START seed=1 display=headless signature=tree\n"
                             "MONKEY_INPUT 1 press \"SCRIPT ERROR: no\"\n"
                             "50%SCRIPT ERROR: x\n          at: f (res://a.gd:1)\n"
                             ".USER SCRIPT ERROR: y\n   at: f (res://a.gd:2)\n"
                             "..MONKEY_END steps=1 stuck_ms=0\n"))
        self.assertEqual((run.started, run.ended), (True, True))
        res = cli.analyse(run, 0, None, "/tmp/none", cli.build_parser().parse_args(["x"]), False)
        self.assertEqual([f["message"].split("\n")[0] for f in res["findings"]],
                         ["SCRIPT ERROR: x", "USER SCRIPT ERROR: y"])

    def findings(self, output, code=0, killed=None):
        run = cli.Run()
        run.feed(io.StringIO("MONKEY_START seed=1 display=headless signature=tree\n" + output +
                             ("" if code or killed else "MONKEY_END steps=1 stuck_ms=0\n")))
        res = cli.analyse(run, code, killed, "/tmp/none", cli.build_parser().parse_args(["x"]), False)
        return [(f["type"], f["message"].split("\n")[0]) for f in res["findings"]]

    def test_error_words_inside_a_games_own_text_are_not_an_error(self):
        for words in ("SCRIPT ERROR: ", "USER SCRIPT ERROR: ", "SHADER ERROR: "):
            for healthy in ("[console] filter: %shidden\n",
                            "filter: %shidden\nWARNING: x\n     at: push_warning (core/v.cpp:1)\n",
                            "WARNING: old log had %sx\n     at: push_warning (core/v.cpp:1)\n",
                            "WARNING: old log had %sx\n   at: push_warning (core/v.cpp:1)\n",
                            "50%%WARNING: old log had %sx\n     at: push_warning (core/v.cpp:1)\n",
                            "50%%WARNING: old log had %sx\n   at: push_warning (core/v.cpp:1)\n",
                            "filter: %shid WARNING: x\n   at: push_warning (core/v.cpp:1)\n",
                            "WARNING: two lines\nwith %sx\n     at: push_warning (core/v.cpp:1)\n",
                            "WARNING: two lines\nwith %sx\n   at: push_warning (core/v.cpp:1)\n",
                            "filter: %shidden\n50%%WARNING: x\n   at: push_warning (core/v.cpp:1)\n"):
                with self.subTest(text=healthy % words):
                    self.assertEqual(self.findings(healthy % words), [])

    def test_a_real_error_after_a_games_text_is_found(self):
        at = "\n          at: f (res://a.gd:1)\n"
        for before in ("50%", "WARNING: low battery ", "filter: SCRIPT ERROR: no ", "filter: SCRIPT ERROR: no\n50%"):
            for message in ("x", "two\nlines"):
                with self.subTest(before=before, message=message):
                    found = self.findings(before + "SCRIPT ERROR: " + message + at)
                    self.assertEqual(found, [("script error", "SCRIPT ERROR: " + message.split("\n")[0])])

    def test_one_crash_is_one_finding(self):
        text = ("%s: Program crashed with signal 11\nEngine version: x\n[0] 1a2b (main+1a) - handle_crash(int)\n"
                "[1] 1a2c (main+1b) - f\n-- END OF C++ BACKTRACE --\n")
        for name, code, killed in (("handle_crash", -11, None), ("handle_crash", -6, None), ("handle_crash", 134, None),
                                   ("CrashHandlerException", 0xC0000005, None), ("handle_crash", -9, "hang")):
            with self.subTest(code=code, killed=killed):
                line = (text % name).split("\n")[0]
                self.assertEqual(self.findings(text % name, code, killed), [("crash", line)])
        self.assertEqual([k for k, _m in self.findings("", -11)], ["crash"])  # no text at all
        # words of the game itself do not hide how it really ended
        self.assertEqual(self.findings("Program crashed last time\n", 3)[-1][0], "exit code")
        self.assertEqual(self.findings("Program crashed last time\n", -9, "hang")[-1][0], "hang")

    def test_one_crash_is_one_finding_with_other_crash_words_around_it(self):
        real = "handle_crash: Program crashed with signal 11"
        text = "%s" + real + "\nEngine version: x\nDumping the backtrace. %s\n[0] 1a2b (main+1a) - f\n%s"
        for parts in (("", "Program crashed. Send this to us", ""), ("", "handle_crash", ""),
                      ("", real, ""), ("", "Sorry!\nProgram crashed. Send this to us", ""),
                      ("", "x", "saving after: Program crashed\n"), ("last time: Program crashed\n", "x", "")):
            for code, killed in ((-11, None), (134, None), (-9, "hang")):
                with self.subTest(parts=parts, code=code, killed=killed):
                    self.assertEqual(self.findings(text % parts, code, killed), [("crash", real)])

    def test_crash_words_in_a_games_own_text_do_not_hide_how_it_ended(self):
        words = "handle_crash: Program crashed with signal 11"
        for text in ("[12] %s\n", "MONKEY_INPUT 1 button 0 | B \"%s\"\n", "old log: %s\n",
                     "ERROR: upload failed\n   %s\n", "ERROR: %s\n   at: push_error (core/v.cpp:1)\n"):
            for code, killed, kind in ((-9, "hang", "hang"), (3, None, "exit code"), (-9, "startup", "could not finish"),
                                       (-11, None, "crash")):
                with self.subTest(text=text, code=code, killed=killed):
                    last = self.findings(text % words, code, killed)[-1:]
                    self.assertEqual([k for k, _m in last], [kind])
                    self.assertNotIn(words, last[0][1])

    def test_what_a_game_prints_is_not_a_load_failure(self):
        run = cli.Run()
        run.t0 -= 5
        run.started, run.last_beat = True, time.monotonic()
        run.lines = [(0.1, "Cannot load cloud save, starting a new game")]
        proc = mock.Mock()
        proc.poll.side_effect = [None, 0]
        self.assertIsNone(cli.watch(proc, run, cli.build_parser().parse_args(["x"])))

    def test_the_load_finding_does_not_blame_a_script_for_a_push_error(self):
        kind, message = self.findings("ERROR: Cannot load cloud save\n   at: push_error (core/v.cpp:1)\n", -9,
                                      "script did not load")[-1]
        self.assertEqual(kind, "script load failure")
        self.assertIn("or the game's own push_error()", message)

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


def play_steps(max_steps, seconds=30):
    """Run _process() of monkey.gd as Python, which it nearly is. Return what it printed and what it sent."""
    code = (ROOT / "addons" / "godot_monkey" / "monkey.gd").read_text(encoding="utf-8")
    body = re.search(r"^func _process\(.*?\n(.*?)\n\n\nfunc ", code, re.M | re.S).group(1)
    body = re.sub(r"\bvar (\w+) :=", r"\1 =", body).replace(".is_empty()", ".is_empty").replace("fn.call()", "fn()")
    body = re.sub(r"% \[(.*?)\]\)$", r"% (\1))", body, flags=re.M | re.S)  # Python formats with a tuple

    class Queue(list):
        is_empty = property(lambda q: not q)

        def pop_front(self):
            return self.pop(0)

    out = []
    clock = iter(range(1, 10**9, 16))
    env = {
        "cfg": {"seed": 1, "seconds": seconds, "interval_ms": 50, "start_delay_ms": 500, "max_steps": max_steps},
        "step": 0, "start_ms": 0, "next_input_ms": 0, "next_beat_ms": 0, "last_change_ms": 0, "stuck_max_ms": 0,
        "finished": False, "use_pixels": False, "queue": Queue(), "true": True, "false": False,
        "Time": mock.Mock(**{"get_ticks_msec.side_effect": lambda: next(clock)}),
        "DisplayServer": mock.Mock(**{"get_name.return_value": "headless"}),
        "get_tree": mock.Mock(), "_beat": lambda _now: None, "print": out.append,
    }

    def do_input():  # like a click: three frames
        env["step"] += 1
        out.append("MONKEY_INPUT %d" % env["step"])
        for part in ("move", "press", "release"):
            env["queue"].append([lambda text="%s %d" % (part, env["step"]): out.append(text)])

    env["_do_input"] = do_input
    names = [k for k, v in env.items() if isinstance(v, (int, bool))]
    exec("def _process():\n\tglobal %s\n%s" % (", ".join(names), body), env)
    for _ in range(10000):
        env["_process"]()
        if env["finished"]:
            return out
    raise AssertionError("the run never ended")


class StepsTests(unittest.TestCase):
    def test_the_last_input_of_steps_is_sent_in_full(self):
        for steps in (1, 3):
            out = play_steps(steps)
            self.assertEqual(out[-5:], ["MONKEY_INPUT %d" % steps, "move %d" % steps, "press %d" % steps,
                                        "release %d" % steps, "MONKEY_END steps=%d stuck_ms=0" % steps])

    def test_seconds_still_end_a_run_with_steps(self):
        self.assertRegex(play_steps(10**6, seconds=2)[-1], r"^MONKEY_END steps=\d\d? ")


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

    def test_the_last_input_of_steps_reaches_the_game(self):
        proj = make_project(Path(self.tmp) / "p")
        (proj / "echo.gd").write_text(
            "extends Node\nfunc _input(e):\n\tif e is InputEventMouseButton or e is InputEventKey:\n"
            '\t\tprint("GOT ", "press" if e.pressed else "release")\n')
        with (proj / "project.godot").open("a") as f:
            f.write('\n[autoload]\n\nEcho="*res://echo.gd"\n')
        run_tool(proj, Path(self.tmp) / "o", "--seed", "1", "--steps", "3")  # seed 1: input 3 is a key
        log = (Path(self.tmp) / "o" / "godot.log").read_text()
        last = log.split("MONKEY_INPUT 3 key Down")[1]
        self.assertLess(last.index("GOT press"), last.index("GOT release"))
        self.assertNotIn("MONKEY_INPUT 4", log)

    def slow_project(self):
        proj = make_project(Path(self.tmp) / "slow")
        main = proj / "main.gd"
        main.write_text(main.read_text().replace(
            "func _ready() -> void:\n", "func _ready() -> void:\n\tOS.delay_msec(4000)\n"))
        self.assertIn("delay_msec", main.read_text())
        return proj

    def test_slow_load_is_not_a_hang(self):
        code, rep = run_tool(self.slow_project(), Path(self.tmp) / "o", "--seed", "1", "--seconds", "2", "--hang", "2")
        self.assertEqual((code, rep["findings"]), (0, []))
        self.assertGreater(rep["steps"], 10)  # loading does not eat the play time

    def test_load_longer_than_startup_is_reported(self):
        code, rep = run_tool(self.slow_project(), Path(self.tmp) / "o", "--seed", "1", "--startup", "2")
        self.assertEqual(code, 1)
        self.assertIn("--startup", rep["findings"][0]["message"])

    def test_report_shows_the_text_on_a_button(self):
        _, rep = run_tool(DEMO, Path(self.tmp) / "o", "--seed", "1", "--seconds", "4")
        self.assertTrue([x for x in rep["inputs"] if x.endswith('"Save"')], rep["inputs"])

    def test_a_project_without_stretch_is_played_at_its_own_size(self):
        # A new Godot project has no stretch mode. Without a window its screen was 64 x 64: no far button was ever hit.
        proj = make_project(Path(self.tmp) / "plain")
        pg = proj / "project.godot"
        pg.write_text(re.sub(r"window/.*\n", "", pg.read_text()))
        self.assertNotIn("stretch", pg.read_text())
        (proj / "main.gd").write_text(
            "extends Control\nfunc _ready() -> void:\n\tprint(\"SCREEN \", get_viewport_rect().size)\n\tvar b := Button.new()\n"
            "\tb.position = Vector2(900, 500)\n\tb.text = \"Far\"\n\tb.pressed.connect(_far)\n\tadd_child(b)\n"
            "func _far() -> void:\n\tvar n: Node = null\n\tn.get_name()\n")
        code, rep = run_tool(proj, Path(self.tmp) / "o", "--seed", "1", "--seconds", "15")
        self.assertIn("SCREEN (1152", (Path(self.tmp) / "o" / "godot.log").read_text())
        self.assertEqual((code, [f["type"] for f in rep["findings"]][:1]), (1, ["script error"]))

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

    def test_settings_that_hide_errors_are_dropped(self):
        for line in ("run/disable_stderr=true", "run/disable_stdout=true", "run/disable_stderr.debug=true"):
            out = cli.isolate_user_dir("[application]\n" + line + "\n", "godot-monkey-abc")
            self.assertNotIn("disable_std", out)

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


class MainSceneTests(unittest.TestCase):
    def test_a_project_without_a_main_scene_is_refused_with_a_reason(self):
        with tempfile.TemporaryDirectory() as d:
            pg = Path(d) / "project.godot"
            for bad in ("", '[application]\nconfig/name="x"\n', '[application]\nrun/main_scene=""\n'):
                pg.write_text("config_version=5\n" + bad, encoding="utf-8")
                self.assertIn("no main scene", cli.project_problem(Path(d)))
            for good in ('run/main_scene="res://a.tscn"', 'run/main_scene="uid://abc"', 'run/main_scene.macos="res://a.tscn"'):
                pg.write_text("config_version=5\n[application]\n" + good + "\n", encoding="utf-8")
                self.assertIsNone(cli.project_problem(Path(d)))


class CopyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gm-test-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.proj = make_project(self.tmp / "some folder" / "J\u00f6rg \u6e38\u620f")
        self.work = self.tmp / "godot-monkey-work"

    def copy(self):
        self.work.mkdir(parents=True)
        return cli.make_copy(self.proj, self.work, 1, cli.build_parser().parse_args(["x"]))

    def test_project_binary_is_not_copied(self):
        # Godot reads project.binary before project.godot: with it, user:// would be the real save folder
        (self.proj / "project.binary").write_bytes(b"ECFG")
        self.assertFalse((self.copy() / "project.binary").exists())
        self.assertTrue((self.proj / "project.binary").exists())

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
            for long in ("a" * 300, "new/" + "a" * 300, "a" * 300 + "/new", "/".join(["a" * 200] * 30)):
                self.assertIn("name is too long", cli.out_problem(d / long) or "")
                self.assertIn("name is too long", cli.out_problem(long) or "")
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
if "--version" in sys.argv:
    sys.exit(print("4.8.stable.stand-in"))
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
            preexec_fn=lambda: [signal.signal(s, signal.SIG_DFL) for s in (signal.SIGINT, signal.SIGQUIT)])
        self.addCleanup(tool.stdout.close)
        self.addCleanup(tool.kill)
        return tool

    def assert_nothing_left(self):
        self.assertEqual(list((self.tmp / "t").iterdir()), [])
        self.assertEqual(list(self.data.iterdir()), [])

    def test_stopping_the_tool_stops_the_game_and_cleans_up(self):
        for mode, sig in (("import", signal.SIGINT), ("play", signal.SIGINT),
                          ("play", signal.SIGTERM), ("play", signal.SIGHUP), ("play", signal.SIGQUIT)):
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


@unittest.skipIf(os.name == "nt", "the stand-in is a script")
class NewcomerTests(unittest.TestCase):
    """Mistakes of a first-time user: the real command line, a stand-in for Godot, exact messages."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gm-test-")).resolve()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.good = self.fake("good/godot", "4.8.stable.stand-in")
        self.env = {k: v for k, v in os.environ.items() if k != "GODOT"}

    def fake(self, name, version):
        path = self.tmp / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text('''#!%s
import os, sys
if "--version" in sys.argv:
    sys.exit(print("%s"))
if "--import" not in sys.argv:
    print("MONKEY_START seed=1 display=headless signature=tree")
    print("SCRIPT ERROR: planted" if os.environ.get("FAKE_BUG") else "")
    if os.environ.get("FAKE_LOCK"):
        os.chmod(os.environ["FAKE_LOCK"], 0o555)
    print("MONKEY_END steps=7 stuck_ms=0")
''' % (sys.executable, version))
        path.chmod(0o755)
        return path

    def tool(self, project=DEMO, *extra, **env):
        argv = [sys.executable, "-m", "godot_monkey", str(project), "--seconds", "1"]
        if "--out" not in extra:
            argv += ["--out", str(self.tmp / "o")]
        p = subprocess.run(argv + [str(x) for x in extra], cwd=str(ROOT), env=dict(self.env, **env),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        self.assertNotIn("Traceback", p.stdout)
        return p.returncode, p.stdout

    def refused(self, message, *args, **env):
        code, out = self.tool(*args, **env)
        self.assertIn(message, out)
        self.assertEqual((code, len(out.splitlines())), (2, 1), out)  # one line, nothing was played

    def test_named_godot_is_never_replaced_by_another(self):
        path = str(self.good.parent) + os.pathsep + self.env["PATH"]
        for bad, why in (("/wrong/godot", "no such file or command"), (self.tmp, "it is a folder"),
                         (DEMO / "main.gd", "that file is not executable"), ("", "it is empty")):
            with self.subTest(bad=bad):
                self.refused('cannot use --godot "%s": %s' % (bad, why), DEMO, "--godot", bad,
                             GODOT=str(self.good), PATH=path)
        self.refused('cannot use GODOT "/wrong/godot": no such file', DEMO, GODOT="/wrong/godot", PATH=path)

    def test_ways_to_name_godot_that_work(self):
        path = str(self.good.parent) + os.pathsep + self.env["PATH"]
        self.fake("Godot.app/Contents/MacOS/Godot", "4.8.stable.stand-in")
        self.assertEqual(self.tool(DEMO, GODOT=str(self.good))[0], 0)
        self.assertEqual(self.tool(DEMO, "--godot", "godot", PATH=path)[0], 0)
        self.assertEqual(self.tool(DEMO, "--godot", self.tmp / "Godot.app")[0], 0)
        self.assertEqual(self.tool(DEMO, "--godot", "~/good/godot", HOME=str(self.tmp))[0], 0)

    def test_no_godot_says_what_to_do(self):
        with mock.patch.object(cli, "MAC_APP", "/nonexistent"), \
                mock.patch.dict(os.environ, {"PATH": str(self.tmp), "GODOT": ""}):
            self.assertIsNone(cli.find_godot())
            self.assertIn("--godot /path/to/godot", cli.no_godot_message())
            here = os.getcwd()
            self.addCleanup(os.chdir, here)
            os.chdir(str(self.good.parent))
            self.assertIsNone(cli.find_godot())  # ./godot was not named by anyone

    def test_wrong_program_or_old_godot(self):
        self.refused("does not look like Godot", DEMO, "--godot", sys.executable)
        old = self.fake("old", "3.5.3.stable.official")
        self.refused("is Godot 3.5.3.stable.official. godot-monkey needs Godot 4", DEMO, "--godot", old)
        broken = self.tmp / "broken"
        broken.write_bytes(b"\x00\x01")
        broken.chmod(0o755)
        self.refused("could not start", DEMO, "--godot", broken)

    def test_godot_version_is_found_among_other_lines(self):
        noisy = self.fake("noisy", "WARNING: 3.1 things\\n4.8.stable.x\\nbye")
        self.assertEqual(cli.check_godot(str(noisy)), ("4.8.stable.x", None))

    def test_stopping_during_the_version_check_is_clean(self):
        slow = self.tmp / "slow"
        slow.write_text("#!%s\nimport os, time\nopen(os.environ['ASKED'], 'w').close()\ntime.sleep(60)\n" % sys.executable)
        slow.chmod(0o755)
        temp = self.tmp / "temp"
        temp.mkdir()
        for sig in (signal.SIGINT, signal.SIGTERM):
            asked = self.tmp / sig.name
            tool = subprocess.Popen(
                [sys.executable, "-m", "godot_monkey", str(DEMO), "--godot", str(slow), "--out", str(self.tmp / "o")],
                cwd=str(ROOT), env=dict(self.env, ASKED=str(asked), TMPDIR=str(temp)),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
                preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
            end = time.monotonic() + 20
            while not asked.exists() and time.monotonic() < end:
                time.sleep(0.05)
            tool.send_signal(sig)
            out = tool.communicate(timeout=20)[0]
            self.assertEqual((tool.returncode, out), (130, "godot-monkey: stopped, no report written.\n"))
            self.assertEqual(list(temp.iterdir()), [])

    def test_stopping_the_version_check_stops_a_program_behind_a_script(self):
        real = self.tmp / "real"
        real.write_text("#!%s\nimport os, time\nf = open(os.environ['ASKED'], 'w')\n"
                        "for _ in range(400): f.write('x'); f.flush(); time.sleep(0.05)\n" % sys.executable)
        real.chmod(0o755)
        wrapper = self.tmp / "wrapper"
        wrapper.write_text('#!/bin/sh\n"%s" "$@"\nexit 0\n' % real)
        wrapper.chmod(0o755)
        asked = self.tmp / "asked"
        tool = subprocess.Popen(
            [sys.executable, "-m", "godot_monkey", str(DEMO), "--godot", str(wrapper), "--out", str(self.tmp / "o")],
            cwd=str(ROOT), env=dict(self.env, ASKED=str(asked)), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.monotonic() + 20
        while not (asked.exists() and asked.stat().st_size) and time.monotonic() < end:
            time.sleep(0.05)
        tool.send_signal(signal.SIGTERM)
        self.assertEqual(tool.wait(timeout=20), 130)
        time.sleep(0.3)
        size = asked.stat().st_size
        time.sleep(0.5)
        self.assertEqual(asked.stat().st_size, size)

    def test_keep_leaves_nothing_if_godot_is_refused(self):
        temp = self.tmp / "temp"
        temp.mkdir()
        self.refused("does not look like Godot", DEMO, "--keep", "--godot", self.fake("odd", "hello"), TMPDIR=str(temp))
        self.assertEqual(list(temp.iterdir()), [])

    def test_wrong_project_folder(self):
        game = make_project(self.tmp / "repo" / "game")
        g = ("--godot", self.good)
        self.refused("no such folder: path/to/your/game (looked from %s)" % ROOT, "path/to/your/game", *g)
        self.refused("no project.godot in %s. Did you mean %s ?" % (game.parent, game), game.parent, *g)
        self.refused("Give the folder that holds it", self.good.parent, *g)
        self.refused("Give the folder that holds project.godot: %s" % game, game / "project.godot", *g)
        pg = game / "project.godot"
        pg.write_text(pg.read_text().replace("config_version=5", "config_version=4"))
        self.refused("project for Godot 3 or older (config_version=4)", game, *g)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root can write anywhere")
    def test_unwritable_out_is_refused_before_playing(self):
        g = ("--godot", self.good)
        ro = self.tmp / "ro"
        ro.mkdir()
        ro.chmod(0o555)
        self.refused("no permission to write in %s." % ro, DEMO, "--out", ro / "a" / "b", *g)
        self.refused("%s is not a folder" % self.good, DEMO, "--out", self.good / "a", *g)
        self.assertEqual(self.tool(DEMO, *g)[0], 0)
        (self.tmp / "o" / "report.md").chmod(0o444)
        self.refused("no permission to replace", DEMO, *g)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root can write anywhere")
    def test_findings_are_printed_even_if_the_report_fails_at_the_end(self):
        out = self.tmp / "late"
        out.mkdir()
        for bug, code in (("1", 1), ("", 2)):
            out.chmod(0o755)
            got = self.tool(DEMO, "--godot", self.good, "--out", out, FAKE_LOCK=str(out), FAKE_BUG=bug)
            self.assertEqual(got[0], code)
            self.assertIn("No full report: ", got[1])
            self.assertEqual("SCRIPT ERROR: planted" in got[1], bool(bug))

    def test_a_time_too_short_for_any_input_is_refused(self):
        for bad in ("0", "-5", "nan", "inf"):
            code, out = self.tool(DEMO, "--godot", self.good, "--seconds=" + bad)
            self.assertEqual(code, 2)
            self.assertIn("must be 1 or more, not " + bad, out)

    def test_a_run_without_any_input_is_not_clean(self):
        idle = self.fake("idle", "4.8.stable.stand-in")
        idle.write_text(idle.read_text().replace("steps=7", "steps=0"))
        code, out = self.tool(DEMO, "--godot", idle)
        self.assertEqual(code, 2, out)
        self.assertIn("No input was sent", out)
        self.assertIn("Result: **no input**", (self.tmp / "o" / "report.md").read_text())

    def test_limits_that_are_no_real_time_are_refused(self):
        for option in ("--hang", "--startup", "--stuck"):  # with nan a frozen game was never stopped
            for bad in ("nan", "inf", "0", "-1"):
                code, out = self.tool(DEMO, "--godot", self.good, option + "=" + bad)
                self.assertEqual(code, 2, option + bad)
                self.assertIn("must be 1 or more, not " + bad, out)

    def test_a_count_below_zero_is_refused(self):
        for option in ("--steps", "--interval"):
            code, out = self.tool(DEMO, "--godot", self.good, option + "=-5")
            self.assertEqual(code, 2, option)
            self.assertIn("must be 0 or more, not -5", out)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root can read anything")
    def test_a_project_that_may_not_be_read_is_refused(self):
        game = make_project(self.tmp / "closed" / "game")
        self.addCleanup(game.parent.chmod, 0o755)
        game.parent.chmod(0)
        for bad in (game, "a" * 300):
            code, out = self.tool(bad, "--godot", self.good)
            self.assertEqual((code, len(out.splitlines())), (2, 1), out)

    def test_output_has_the_order_shown_in_the_readme(self):
        code, out = self.tool(DEMO, "--godot", self.good, "--seed", "1")
        starts = [x.split(" ")[0] for x in out.splitlines()]
        self.assertEqual((code, starts), (0, ["importing", "playing", "seed:", "0"]))

    def test_godot_log_does_not_show_the_home_folder(self):
        home = self.tmp / "jane-doe"
        home.mkdir()
        env = {k: v for k, v in self.env.items() if k != "XDG_DATA_HOME"}
        fake = self.tmp / "godot-user"
        fake.write_text(self.good.read_text() + '''
    import re
    text = open(os.path.join(sys.argv[sys.argv.index("--path") + 1], "project.godot")).read()
    name = re.search('custom_user_dir_name="(.*)"', text).group(1)
    base = "Library/Application Support" if sys.platform == "darwin" else ".local/share"
    print("MONKEY_USERDIR " + os.path.join(os.environ["HOME"], base, name))
''')
        fake.chmod(0o755)
        with mock.patch.object(self, "env", env):
            self.tool(DEMO, "--godot", fake, HOME=str(home))
        log = (self.tmp / "o" / "godot.log").read_text(encoding="utf-8")
        self.assertRegex(log, "MONKEY_USERDIR <saves>/godot-monkey-")
        self.assertNotIn("jane-doe", log)

    def test_dot_as_project_gets_its_real_name(self):
        env = dict(self.env, PYTHONPATH=str(ROOT), GODOT=str(self.good))
        subprocess.run([sys.executable, "-m", "godot_monkey", ".", "--quiet", "--out", str(self.tmp / "o")],
                       cwd=str(DEMO), env=env, stdout=subprocess.DEVNULL, check=True)
        self.assertEqual(json.loads((self.tmp / "o" / "report.json").read_text())["project"], "demo")

    def test_old_python_is_told_so(self):
        # A pretended version: checks the message, not a real old Python.
        # No pathlib, because Python 2 has none: the message must come before anything needs it.
        code = ("import sys, runpy; sys.modules['pathlib'] = None; sys.version_info = (%s, 'final', 0); "
                "runpy.run_module('godot_monkey', run_name='__main__')")
        for v, text in (("3, 7, 9", "3.7"), ("2, 7, 18", "2.7")):
            p = subprocess.run([sys.executable, "-c", code % v], cwd=str(ROOT), stderr=subprocess.PIPE, text=True)
            self.assertEqual((p.returncode, p.stderr),
                             (2, "godot-monkey: needs Python 3.8 or newer. This is Python %s.\n" % text))

    def test_pyproject_matches_the_code(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('version = "%s"' % cli.__version__, text)
        self.assertIn('requires-python = ">=3.8"', text)
        self.assertIn('godot-monkey = "godot_monkey.cli:main"', text)
        self.assertIn('godot_monkey = ["monkey.gd"]', text)
        self.assertNotRegex(text, r"(?m)^license *= *\{")  # setuptools is removing this form


@unittest.skipUnless(HAVE_GODOT, "Godot not found")
class NewcomerGodotTests(unittest.TestCase):
    def test_real_godot_passes_the_version_check(self):
        version, problem = cli.check_godot(cli.find_godot())
        self.assertIsNone(problem)
        self.assertRegex(version, r"^4\.")


class OtherSystemTests(unittest.TestCase):
    """Windows and Linux behaviour, imitated so that it runs on any system. Not a replacement for a real run."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gm-test-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.args = cli.build_parser().parse_args(["x"])

    def test_paths_with_forward_slashes_are_shortened(self):
        proj = r"C:\Users\Someone\AppData\Local\Temp\godot-monkey-abc\project"
        for path in (proj, proj.replace("\\", "/")):
            self.assertEqual(cli.cleaner(proj)("ERROR: " + path + " x"), "ERROR: <project> x")

    def test_resolved_path_is_shortened_whole(self):
        with mock.patch("os.path.realpath", return_value="/private/tmp/p"):
            self.assertEqual(cli.cleaner("/tmp/p")("at /private/tmp/p/a.gd"), "at <project>/a.gd")

    def test_windows_crash_code_is_a_crash(self):
        run = cli.Run()
        run.started = True
        for code, kind in ((0xC0000005, "crash"), (3, "exit code")):
            found = cli.analyse(run, code, None, "/tmp/none", self.args, False)["findings"]
            self.assertEqual([f["type"] for f in found], [kind])
        self.assertIn("0xC0000005", cli.analyse(run, 0xC0000005, None, "x", self.args, False)["findings"][0]["message"])

    def test_kill_without_process_groups_ends_the_tree(self):
        proc = mock.Mock(pid=42)
        with mock.patch.object(cli, "os", mock.Mock(spec=["environ", "path"], environ=os.environ, path=os.path)), \
                mock.patch.object(cli.subprocess, "run", side_effect=OSError) as ran:
            cli.kill_group(proc)
        self.assertEqual(ran.call_args[0][0][1:], ["/F", "/T", "/PID", "42"])
        proc.kill.assert_called_once_with()  # also when taskkill is missing

    def test_stopping_the_game_stops_programs_under_it(self):
        beat = self.tmp / "beat"
        child = "import sys,time\nwhile 1: open(sys.argv[1], 'a').write('x'); time.sleep(0.05)"
        parent = "import subprocess,sys; subprocess.run([sys.executable, '-c', sys.argv[1], sys.argv[2]])"
        proc = cli.launch([sys.executable, "-c", parent, child, str(beat)], str(ROOT), subprocess.DEVNULL)
        end = time.monotonic() + 20
        while not beat.exists() and time.monotonic() < end:
            time.sleep(0.05)
        cli.kill_group(proc)
        proc.wait()
        time.sleep(0.5)
        size = beat.stat().st_size
        time.sleep(0.5)
        self.assertGreater(size, 0)
        self.assertEqual(beat.stat().st_size, size)

    def test_folder_that_is_locked_for_a_moment_is_deleted(self):
        real, calls = shutil.rmtree, []

        def locked_twice(path, ignore_errors=False):
            calls.append(path)
            if len(calls) > 2:
                real(path, ignore_errors)
        name = "godot-monkey-abc"
        (self.tmp / name).mkdir()
        with mock.patch.object(cli.shutil, "rmtree", locked_twice), \
                mock.patch.object(cli, "data_dir", return_value=self.tmp):
            self.assertEqual(cli.remove_user_dir(name, []), [])
        self.assertFalse((self.tmp / name).exists())

    def test_folder_that_stays_locked_is_reported(self):
        with mock.patch.object(cli.shutil, "rmtree"), mock.patch.object(cli.time, "sleep"), \
                mock.patch.object(cli, "data_dir", return_value=self.tmp.parent):
            self.assertEqual(cli.remove_user_dir(self.tmp.name, []), [self.tmp])

    def test_ctrl_break_cleans_up(self):
        code = ("import signal, sys\nfrom godot_monkey import cli\n"
                "signal.SIGBREAK = sig = getattr(signal, 'SIGBREAK', None) or signal.SIGUSR1\n"
                "cli.check_godot = lambda godot: ('4.x', None)\n"
                "cli.make_copy = lambda *a: signal.raise_signal(sig)\n"
                "sys.exit(cli.main(sys.argv[1:]))\n")
        env = dict(os.environ, TMPDIR=str(self.tmp), TEMP=str(self.tmp), TMP=str(self.tmp))
        done = subprocess.run([sys.executable, "-c", code, str(CLEAN), "--out", str(self.tmp / "o"),
                               "--godot", sys.executable], cwd=str(ROOT / "addons"), env=env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL)
        self.assertEqual(done.returncode, 130)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_output_in_a_narrow_encoding_does_not_stop_the_tool(self):
        run = "from godot_monkey import cli; cli.main(['nowhere']); print('J\u00f6rg \u6e38\u620f')"
        done = subprocess.run([sys.executable, "-c", run], cwd=str(ROOT / "addons"), stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=dict(os.environ, PYTHONIOENCODING="cp1252"))
        self.assertEqual((done.returncode, done.stdout.strip()), (0, b"J\xf6rg \\u6e38\\u620f"))

    def test_report_for_a_folder_name_that_is_not_text(self):
        data = {"project": "game\udcff", "seed": 1, "godot_version": "x", "seconds_run": 1, "seconds_requested": 1,
                "steps": 0, "stuck_longest_s": 0, "stuck_basis": "x", "status": "clean", "findings": []}
        cli.write_report(self.tmp, data)
        self.assertIn("game\\udcff", (self.tmp / "report.md").read_text(encoding="utf-8"))

    def test_file_that_is_not_a_program_is_a_plain_error(self):
        fake = self.tmp / "godot.exe"
        fake.write_bytes(b"\0not a program")
        fake.chmod(0o755)
        argv = [str(CLEAN), "--out", str(self.tmp / "o"), "--godot", str(fake)]
        with mock.patch("sys.stderr", new=DEVNULL), mock.patch("sys.stdout", new=DEVNULL):
            self.assertEqual(cli.main(argv), 2)
            with mock.patch.object(cli, "check_godot", return_value=("4.x", None)):  # it breaks after the check
                self.assertEqual(cli.main(argv), 2)

    @unittest.skipIf(os.name == "nt", "needs a shell script")
    def test_version_text_that_is_not_utf8(self):
        fake = self.tmp / "godot"
        fake.write_text("#!/bin/sh\nprintf 'v\\377\\n4.8.stable.x\\n'\n")
        fake.chmod(0o755)
        self.assertEqual(cli.check_godot(str(fake)), ("4.8.stable.x", None))
        fake.write_text("#!/bin/sh\nprintf 'v\\377\\n'\n")
        self.assertIn("it printed: v\ufffd", cli.check_godot(str(fake))[1])


@unittest.skipUnless(HAVE_GODOT, "Godot not found")
class RealSaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gm-test-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.proj = make_project(self.tmp / "my g\u00e4me")
        self.pg = self.proj / "project.godot"

    def play(self):
        cli.data_dir().mkdir(parents=True, exist_ok=True)  # a new Linux account has none
        before = set(os.listdir(cli.data_dir()))
        code, _ = run_tool(self.proj, self.tmp / "o", "--seconds", "2", "--seed", "1")
        new = {n for n in set(os.listdir(cli.data_dir())) - before if n.startswith("gm-test-")}
        log = (self.tmp / "o" / "godot.log").read_text(encoding="utf-8")
        used = [x.split("MONKEY_USERDIR ")[1] for x in log.splitlines() if "MONKEY_USERDIR " in x][0]
        self.assertTrue(used.startswith("<saves>/"), used)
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
        self.assertFalse((cli.data_dir() / Path(used).name).exists())

    def test_no_input_is_sent_when_user_dir_is_not_the_throwaway_one(self):
        name = "gm-test-" + self.tmp.name[-8:]
        self.addCleanup(shutil.rmtree, str(cli.data_dir() / name), True)
        real = cli.isolate_user_dir
        with mock.patch.object(cli, "isolate_user_dir", lambda text, _n: real(text, name)):
            code, log, used, _new = self.play()
        self.assertEqual((code, Path(used).name), (1, name))
        self.assertNotIn("MONKEY_INPUT", log)
        self.assertTrue((cli.data_dir() / Path(used).name).exists())  # not ours by name, so it is left alone


if __name__ == "__main__":
    unittest.main()
