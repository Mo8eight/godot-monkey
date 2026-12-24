# godot-monkey

You have a Godot 4 game and no tests. This tool presses random inputs for a set time and lists the script errors, crashes and freezes it sees.

![Real output from the demo in this repository](docs/demo.svg)

The picture is drawn from the text of a real run of the demo.

Status: version 0.1.0. Tested only on macOS with Godot 4.8. Nobody outside the project has tried it yet. Most of the code and text was written with Claude, an AI model.

It sends random taps, clicks, swipes, key presses, input-map actions and back requests. It also presses visible buttons. It reads the engine log and reports script errors, engine errors, crashes, hangs and (with a window) a screen that stops changing.

The tool does not write to your project's files. It plays a temporary copy with one extra script added. That copy saves to a throwaway `user://` folder, so random presses cannot wipe a save kept in `user://`. If the folder is not the throwaway one, the run stops before any input. The copy and the folder are deleted at the end, also after Ctrl-C.

It does run your game's real code, and it is not a sandbox. Read [What it cannot protect](#what-it-cannot-protect) before you point it at your own game.

## Install and first run

You need Python 3.8 or newer and Godot 4. If your project has no `.godot` folder yet, you need Godot 4.3 or newer, because older versions have no command that only imports. Tested only on macOS with Godot 4.8. Windows, Linux and C# projects have not been tried. If you try one, please open an issue and say what happened, even if it worked.

1. `git clone https://github.com/Mo8eight/godot-monkey` and `cd godot-monkey`.
2. Tell the tool where Godot is, if it is not found by itself:
   `export GODOT=/path/to/godot` (on macOS the path of `Godot.app` works too)
   It looks at `--godot`, then `GODOT`, then `godot` on your PATH, then `/Applications/Godot.app` on macOS. If you set `--godot` or `GODOT` and it cannot be used, the tool stops and says why. It does not try another Godot.
   On Windows, use `$env:GODOT = "C:\path\to\Godot.exe"` in PowerShell, and `py` in place of `python3` below.
   With Godot from Flatpak on Linux, also set `TMPDIR` to a folder in your home: Flatpak hides `/tmp`, where the copy would go.
3. Stay in the `godot-monkey` folder and run it on the demo game. Godot imports the project first. Two runs on our Mac took about 21 and 90 seconds in all:

```
python3 -m godot_monkey examples/demo --seconds 20 --seed 1
```

To use it on your own game, first read [What it cannot protect](#what-it-cannot-protect). Then point it at the folder that holds `project.godot`. It must be a Godot 4 project:

```
python3 -m godot_monkey path/to/your/game --seconds 60
```

Python says `No module named godot_monkey`? Then you are in another folder: `cd` back to `godot-monkey`.

To run it from any folder, install the command. Still in the `godot-monkey` folder (this downloads setuptools, the usual Python build tool):

```
python3 -m venv .venv
.venv/bin/pip install .
```

Then call it by its full path: `/path/to/godot-monkey/.venv/bin/godot-monkey path/to/your/game`. On Windows the folder is `.venv\Scripts`, not `.venv/bin`. Tried on macOS only.

## In the Godot editor

The folder `addons/godot_monkey` is the whole tool and also an editor addon. You still need Python 3.8 or newer, and the menu item needs Godot 4.2 or newer.

1. Copy `addons/godot_monkey` into the `addons` folder of your project.
2. Turn on "Godot Monkey" in Project > Project Settings, in the list of plugins.
3. Read [What it cannot protect](#what-it-cannot-protect), save your work, then choose Project > Tools > Run Godot Monkey.

It plays for 30 seconds without a window and then shows the report. The files are in `.godot/monkey-report` in your project, which Godot does not export. For other settings use the command line. The copy that is played does not contain the addon.

Status: a test runs the menu item in the real Godot 4.8 editor on macOS, without a window. Nobody has clicked it by hand yet.

## Sample output

This is a real run of the command above on the demo game:

```
importing project ...
playing for 20.0 s with seed 1 ...
seed: 1
script error: SCRIPT ERROR: Invalid call. Nonexistent function 'write_file' in base 'Nil'.
hang: No frame for more than 5 seconds. The game was stopped.
2 finding(s), 108 inputs, stuck 4.5 s. Report: monkey-report/report.md
```

The demo has two planted problems: a Save button that calls a method on null, and a Boss button that never returns. So the demo ends with exit code 1, which is the expected result. Your number of inputs and stuck time will differ a little. The details are in `monkey-report/report.md`.

More small projects, one per question (a freeze, a double click, a stuck pause and others), are in [examples](examples/README.md).

## Options

| Option | Meaning |
| --- | --- |
| `--seconds N` | How long to play, 1 or more. Default 30. |
| `--seed N` | Plan the same inputs again. The seed is always printed. |
| `--hang N` | Seconds without a frame that count as a hang. Default 5. Raise it if your game loads for longer than that between scenes. |
| `--stuck N` | Seconds without a screen change that count as stuck. Default 10. Window mode only. |
| `--startup N` | Seconds to wait for the first frame. Default 60. A game that shows none in that time is reported as a problem. Raise it if your game loads for longer. |
| `--steps N` | Stop after N inputs, or after `--seconds` if that comes first. |
| `--window` | Open a real window. Default is `--headless`. |
| `--out DIR` | Where `report.md`, `report.json` and `godot.log` go. Default `monkey-report` in the folder you run it from. Inside your project, that adds a folder to it. An older report there is replaced. Files of the same names that are not a godot-monkey report are never overwritten: the tool stops instead. |
| `--godot PATH` | The Godot 4 program, or `Godot.app` on macOS. If it cannot be used, the tool stops. |
| `--keep` | Keep the temporary copy and print where it is. |

`--help` lists the rest.

Exit code: 0 clean, 1 problems found, 2 no full test (no usable Godot 4, no Godot 4 project, a Python that is too old, wrong option, the project could not be copied, `--out` holds other files or cannot be written, game never started, no input was sent, or the game quit by itself early with no problems seen), 130 stopped by Ctrl-C or `kill`.

## The random seed

The same seed gives the same planned inputs, but not an exact replay. Inputs are timed by the clock, and a button press picks from the buttons on screen at that moment. A bug may need several tries to come back. The tool seeds its own random numbers and the game's global random generator (`seed()` is called from the injected script). A game that makes its own `RandomNumberGenerator` and does not seed it can still behave differently on a replay, even with the same planned inputs.

## Guides

- [What does this report mean?](docs/read-the-report.md)
- [How do I make it happen again?](docs/reproduce-a-finding.md)
- [How do I keep real purchases and network calls out?](docs/keep-real-services-out.md)
- [How is this different from GUT and GdUnit4?](docs/gut-and-gdunit4.md)
- [How do I run it every night on my own computer?](docs/run-on-a-schedule.md)

## Stuck time

The report shows the longest stretch with no visible progress. With a window this compares the pixels of the screen. Headless has no screen, so the tool compares the state of the scene tree instead (node names, positions, sizes, text, values). Only the window version counts as a finding.

## Tests

```
python3 -m unittest discover -s tests -v
```

The tests that start Godot are skipped if Godot is not found. All tests take a few minutes.

Some tests imitate Windows and Linux behavior on any system. They do not show that the tool works there. `.github/workflows/test.yml` runs the tests on Linux, Windows and macOS when it is started by hand. It has not been run yet.

## What it cannot protect

- **Anything your game reaches outside `res://` and `user://`.** Web links, network calls, purchases, cloud saves, and files written or deleted by a full path (Documents, or the folder Godot is in) are real. Use a test build or test keys.
- **Editor code.** If the project has no `.godot` folder, Godot imports the copy first. That runs your `@tool` scripts and enabled editor plugins, and Godot may write its own editor settings and cache.
- **Programs your game starts.** One started with `OS.create_process` can keep running after the test. The tool says so if that program still holds the game's output.
- **A forced kill.** `kill -9`, "End task" on Windows, a crash of the tool or a power cut leaves the temporary copy, the save folder and maybe the game behind. All folder names start with `godot-monkey-`: look in your temp folder and, for saves, `~/Library/Application Support` (macOS), `~/.local/share` (Linux) or `%APPDATA%` (Windows).
- **Disk space.** The whole project is copied, and so is everything its links point to. Links that lead back to a folder above them are skipped. `.git` and `monkey-report` folders are left out.
- **Settings in `override.cfg`, `project.binary` or `project_settings_override`.** The copy ignores all three, because they can move `user://` back to the real folder.
- **C# games.** Not tried. The tool does not build C#, and .NET code that asks the system for a save folder gets the real one.

If a folder could not be deleted, the tool prints its path.

## What it cannot do

It plays at random, so it finds crashes and errors, not wrong game rules.

If the game quits by itself, for example because a Quit button was pressed, the run ends early and is reported as "quit early", not as clean.

The default mode has no screen, so it can miss drawing and shader errors. The game is told that its screen has the size set in your project. Use `--window` for those.

An engine error that Godot prints on the same line as text from your game (`printraw` without a line end) is missed. Script errors are found there.

If your project has no `.godot` folder, every run imports it again, because the copy is thrown away.

## How it was made

Most of this code and text was written with Claude, an AI model.

## License

MIT. See LICENSE.
