"""The example projects: pages and files fit together, and (with Godot) each fault is found and each fix works."""
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    from addons.godot_monkey import cli  # the layout with the editor addon
except ImportError:
    from godot_monkey import cli  # noqa: E402

EXAMPLES = ROOT / "examples"
# folder: (finding, file with the fault, text to replace, its replacement as shown on the page)
FAULTS = {
    "while-loop-freeze": ("hang", "main.gd", "func _deal() -> void:\n", None),
    "double-click-scene-change": ("script error", "menu.gd", "func _on_start() -> void:\n", None),
    "freed-target": ("crash", "main.gd", re.compile(r"func _on_attack.*", re.S), ""),
    "broken-screen": ("script load failure", "credits.gd", re.compile(r"\t\$Names.*", re.S), ""),
    "weapon-key": ("script error", "main.gd", re.compile(r"\t\tif event\.keycode.*", re.S), ""),
    "pause-stuck": ("stuck screen", "main.gd", re.compile(r"func _process.*?(?=\n\n\nfunc _unhandled)", re.S), ""),
}


def page(name):
    return (EXAMPLES / name / "README.md").read_text(encoding="utf-8")


def command(name):
    """The arguments of the first command on the page."""
    line = re.search(r"^python3 -m godot_monkey (.*)$", page(name), re.M).group(1)
    return shlex.split(line)


def fixed(name):
    """The faulty file with the page's fix put in, as the page says."""
    _kind, file, old, new = FAULTS[name]
    code = (EXAMPLES / name / file).read_text(encoding="utf-8")
    fix = re.search(r"```gdscript\n(.*?)\n```", page(name), re.S).group(1)
    if new is None:  # the fix goes below the line
        assert code.count(old) == 1
        return code.replace(old, old + fix + "\n")
    assert len(old.findall(code)) == 1
    tail = "" if name == "pause-stuck" else "\n"
    return old.sub(lambda _m: fix + tail, code)


class PageTests(unittest.TestCase):
    def test_every_example_is_listed(self):
        folders = {p.parent.name for p in EXAMPLES.glob("*/project.godot")} - {"demo"}
        self.assertEqual(folders, set(FAULTS))
        index = (EXAMPLES / "README.md").read_text(encoding="utf-8")
        for name in folders:
            self.assertIn("(%s/README.md)" % name, index)

    def test_commands_use_options_that_exist(self):
        for name in FAULTS:
            for line in re.findall(r"python3 -m godot_monkey ([^;|\n]*)", page(name)):
                with self.subTest(line=line):
                    args = cli.build_parser().parse_args(shlex.split(line.replace("$s", "1")))
                    if args.project != "path/to/your/game":
                        self.assertEqual(args.project, "examples/" + name)
            for option in re.findall(r"`(--[a-z]+)", page(name)):
                self.assertIn(option, cli.build_parser().format_help())

    def test_guides_use_options_and_links_that_exist(self):
        for guide in [ROOT / "README.md"] + sorted((ROOT / "docs").glob("*.md")):
            text = guide.read_text(encoding="utf-8")
            with self.subTest(guide=guide.name):
                for option in re.findall(r"(?:`|godot_monkey .*?)(--[a-z]+)", text):
                    self.assertIn(option, cli.build_parser().format_help())
                for link in re.findall(r"\]\((?!https?:|#)([^)#]+)", text):
                    self.assertTrue((guide.parent / link).exists(), link)

    def test_files_and_nodes_named_in_the_projects_exist(self):
        for name in FAULTS:
            folder = EXAMPLES / name
            for f in list(folder.glob("*.gd")) + list(folder.glob("*.tscn")) + [folder / "project.godot"]:
                for ref in re.findall(r"res://([\w./-]+)", f.read_text(encoding="utf-8")):
                    self.assertTrue((folder / ref).is_file(), "%s: %s" % (f, ref))
            for scene in folder.glob("*.tscn"):
                nodes = set(re.findall(r'\[node name="(\w+)"', scene.read_text(encoding="utf-8")))
                used = set(re.findall(r"\$(\w+)", scene.with_suffix(".gd").read_text(encoding="utf-8")))
                self.assertLessEqual(used, nodes, scene)

    def test_the_fix_on_the_page_fits_the_code(self):
        for name, (_kind, file, _old, _new) in FAULTS.items():
            self.assertNotEqual(fixed(name), (EXAMPLES / name / file).read_text(encoding="utf-8"))


@unittest.skipUnless(cli.find_godot(), "Godot 4 not found (set GODOT)")
class PlayTests(unittest.TestCase):
    def play(self, name, project):
        with tempfile.TemporaryDirectory() as d:
            argv = [str(project)] + command(name)[1:] + ["--out", d, "--quiet"]
            with open(os.devnull, "w") as null, mock.patch("sys.stdout", new=null):
                code = cli.main(argv)
            return code, json.loads((Path(d) / "report.json").read_text(encoding="utf-8"))

    def check(self, name):
        code, rep = self.play(name, EXAMPLES / name)
        self.assertEqual(code, 1)
        kinds = [f["type"] for f in rep["findings"]]
        self.assertIn(FAULTS[name][0], kinds)
        if FAULTS[name][0] == "crash":
            self.assertEqual(len(kinds), 1, rep["findings"])
        with tempfile.TemporaryDirectory() as d:
            copy = Path(d) / name
            shutil.copytree(EXAMPLES / name, copy)
            (copy / FAULTS[name][1]).write_text(fixed(name), encoding="utf-8")
            code, rep = self.play(name, copy)
            self.assertEqual((code, rep["findings"]), (0, []))

    def test_while_loop_freeze(self):
        self.check("while-loop-freeze")

    def test_double_click_scene_change(self):
        self.check("double-click-scene-change")

    def test_freed_target(self):
        self.check("freed-target")

    def test_broken_screen(self):
        self.check("broken-screen")

    def test_weapon_key(self):
        self.check("weapon-key")

    @unittest.skipUnless(os.environ.get("MONKEY_WINDOW"), "opens a window (set MONKEY_WINDOW=1)")
    def test_pause_stuck(self):
        self.check("pause-stuck")


if __name__ == "__main__":
    unittest.main()
