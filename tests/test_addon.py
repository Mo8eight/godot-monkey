import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADDON = ROOT / "addons" / "godot_monkey"
CLEAN = ROOT / "tests" / "fixtures" / "clean"
sys.path.insert(0, str(ROOT / "addons"))

from godot_monkey import cli  # noqa: E402

GODOT = cli.find_godot()
OURS = '"res://addons/godot_monkey/plugin.cfg"'

# Stands in for Godot: writes down what the copy holds, then ends like a clean game.
FAKE_GODOT = """#!%s
import json, os, sys
if "--version" in sys.argv:
    print("4.8.stable.stand-in"); sys.exit()
if "--import" not in sys.argv:
    files = [os.path.join(d, f) for d, _, names in os.walk(".") for f in names]
    text = open("project.godot", encoding="utf-8").read()
    json.dump({"files": files, "text": text}, open(os.environ["SEEN"], "w"))
    print("MONKEY_START seed=1 display=headless signature=tree")
    print("MONKEY_END steps=1 stuck_ms=0")
""" % sys.executable


def install(folder, *more_plugins):
    """The clean game with the addon copied in and enabled, as a store user would have it."""
    shutil.copytree(CLEAN, folder)
    shutil.copytree(ADDON, folder / "addons" / "godot_monkey", ignore=shutil.ignore_patterns("__pycache__"))
    enabled = ", ".join([OURS, *more_plugins])
    with open(folder / "project.godot", "a", encoding="utf-8") as f:
        f.write("\n[editor_plugins]\n\nenabled=PackedStringArray(%s)\n" % enabled)


class AddonFileTests(unittest.TestCase):
    def test_plugin_cfg_names_the_script_and_the_same_version(self):
        cfg = dict(re.findall(r'^(\w+)="(.*)"$', (ADDON / "plugin.cfg").read_text(), re.M))
        self.assertEqual(set(cfg), {"name", "description", "author", "version", "script"})
        self.assertTrue((ADDON / cfg["script"]).read_text().startswith("@tool\nextends EditorPlugin\n"))
        self.assertEqual(cfg["version"], cli.__version__)
        self.assertIn('version = "%s"' % cfg["version"], (ROOT / "pyproject.toml").read_text())

    def test_the_folder_carries_the_licence(self):
        # Users copy only this folder, and the Asset Store wants the licence in the download.
        self.assertEqual((ADDON / "LICENSE").read_text(), (ROOT / "LICENSE").read_text())

    def test_only_our_entry_leaves_the_plugin_list(self):
        for before, after in ((OURS, ""), (OURS + ', "a"', '"a"'), ('"a", ' + OURS, '"a"'),
                              ('"a", ' + OURS + ', "b"', '"a", "b"'), ('"a"', '"a"')):
            with tempfile.TemporaryDirectory() as d:
                line = "enabled=PackedStringArray(%s)"
                self.assertEqual(cli.remove_own_addon(line % before, d), line % after)


@unittest.skipIf(os.name == "nt", "the stand-in is a script with a #! line")
class AddonRunTests(unittest.TestCase):
    """Starts the tool with the arguments that plugin.gd uses."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gm-test-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.proj = self.tmp / "my g\u00e4me"
        install(self.proj, '"res://addons/other/plugin.cfg"')
        (self.proj / "addons" / "other").mkdir()
        (self.proj / "addons" / "other" / "plugin.cfg").write_text("[plugin]\n")
        self.out = self.proj / ".godot" / "monkey-report"
        self.out.mkdir(parents=True)
        self.fake = self.tmp / "godot"
        self.fake.write_text(FAKE_GODOT)
        self.fake.chmod(0o755)
        self.seen = self.tmp / "seen.json"

    def run_tool(self, godot):
        # A script in the project with the name of a Python module must not be picked up.
        (self.proj / "json.py").write_text("raise SystemExit('wrong json')\n")
        return subprocess.run(
            [sys.executable, "-B", str(self.proj / "addons" / "godot_monkey"), str(self.proj) + "/",
             "--godot", str(godot), "--out", str(self.out), "--log", str(self.out / "messages.txt")],
            env=dict(os.environ, SEEN=str(self.seen)), cwd=str(self.proj),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)

    def test_the_game_does_not_see_the_addon_and_the_project_stays_as_it_was(self):
        done = self.run_tool(self.fake)
        self.assertEqual((done.returncode, done.stdout), (0, b""))
        seen = json.loads(self.seen.read_text())
        self.assertFalse([f for f in seen["files"] if "addons/godot_monkey" in f])
        self.assertIn("./addons/other/plugin.cfg", seen["files"])
        self.assertIn('enabled=PackedStringArray("res://addons/other/plugin.cfg")', seen["text"])
        self.assertIn(OURS, (self.proj / "project.godot").read_text(encoding="utf-8"))
        self.assertEqual({p.name for p in (self.proj / "addons" / "godot_monkey").iterdir()},
                         {p.name for p in ADDON.iterdir() if p.name != "__pycache__"})
        self.assertIn("Result: **clean**", (self.out / "report.md").read_text())
        self.assertIn("0 finding(s)", (self.out / "messages.txt").read_text())

    def test_the_log_can_hold_a_name_that_is_not_text(self):
        log = self.tmp / "log.txt"
        code = "from godot_monkey import cli; raise SystemExit(cli.main(['no\\udcff', '--log', %r]))" % str(log)
        done = subprocess.run([sys.executable, "-c", code], cwd=str(ADDON.parent), timeout=60)
        self.assertEqual(done.returncode, 2)
        self.assertIn("no such folder: no\\udcff", log.read_text(encoding="utf-8"))

    def test_the_log_never_replaces_a_file(self):
        mine = self.proj / "notes.txt"
        mine.write_text("mine")
        for log, why in ((mine, "File exists"), (self.tmp / "none" / "log.txt", "No such file")):
            done = subprocess.run([sys.executable, str(ADDON), str(self.proj), "--godot", str(self.fake), "--log", str(log)],
                                  cwd=str(self.tmp), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  encoding="utf-8", timeout=60)
            self.assertEqual((done.returncode, len(done.stdout.splitlines())), (2, 1), done.stdout)
            self.assertIn("cannot use --log %s: %s" % (log, why), done.stdout)
        self.assertEqual(mine.read_text(), "mine")

    def test_the_reason_for_no_report_is_in_the_messages(self):
        (self.proj / "project.godot").write_bytes(b"\xff\xfe")
        self.assertEqual(self.run_tool(self.fake).returncode, 2)
        self.assertFalse((self.out / "report.md").exists())
        self.assertIn("could not copy the project", (self.out / "messages.txt").read_text())


# A second plugin that uses the menu callback as a click would, and prints what the window shows.
DRIVER = """@tool
extends EditorPlugin

var target: Node
var asked := false


func _process(_delta: float) -> void:
	if target == null:
		target = _find(get_tree().root)
	elif not asked:
		asked = true
		target._on_menu()
		print("DRIVER ASK ", target._ask.visible)
		target._ask.get_ok_button().pressed.emit()
		print("DRIVER PID ", target._pid)
	elif target._pid == -1:
		print("DRIVER TEXT ", target._text.text)
		get_tree().quit()


func _find(node: Node) -> Node:
	var its_script: Script = node.get_script()
	if its_script != null and its_script.resource_path == "res://addons/godot_monkey/plugin.gd":
		return node
	for child in node.get_children(true):
		var found := _find(child)
		if found != null:
			return found
	return null
"""


@unittest.skipUnless(GODOT, "Godot 4 not found (set GODOT)")
class EditorTests(unittest.TestCase):
    def test_menu_item_plays_the_game_and_shows_the_report(self):
        with tempfile.TemporaryDirectory() as d:
            proj = Path(d) / "game"
            install(proj, '"res://addons/driver/plugin.cfg"')
            (proj / "addons" / "driver").mkdir()
            (proj / "addons" / "driver" / "plugin.gd").write_text(DRIVER)
            (proj / "addons" / "driver" / "plugin.cfg").write_text(
                '[plugin]\n\nname="Driver"\ndescription=""\nauthor=""\nversion="1"\nscript="plugin.gd"\n')
            base = [GODOT, "--headless", "--path", str(proj)]
            subprocess.run(base + ["--import"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
            out = subprocess.run(base + ["--editor"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 encoding="utf-8", errors="replace", timeout=240).stdout
            self.assertNotIn("SCRIPT ERROR", out)
            self.assertIn("DRIVER ASK true", out)
            self.assertNotIn("DRIVER PID -1", out)
            self.assertIn("DRIVER TEXT # godot-monkey report", out)
            self.assertIn("Result: **clean**", out)
            self.assertTrue((proj / ".godot" / "monkey-report" / "report.md").is_file())


if __name__ == "__main__":
    unittest.main()
