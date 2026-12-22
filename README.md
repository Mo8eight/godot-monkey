# godot-monkey

You have a Godot 4 game and no tests. This tool presses random inputs for a set time and lists the script errors, crashes and freezes it sees.

It sends random taps, clicks, swipes, key presses, input-map actions and back requests. It also presses visible buttons. It reads the engine log and reports script errors, engine errors, crashes, hangs and (with a window) a screen that stops changing.

Your project is never changed. The tool plays a temporary copy with one extra script added. That copy saves to a throwaway `user://` folder, so random presses cannot wipe your real save.

It does run your game's real code. Web links, network calls, purchases and writes to fixed paths outside `user://` still happen, so use a test build or test keys.

![Real output from the demo in this repository](docs/demo.svg)

The picture is drawn from the text of a real run of the demo.

## Install and first run

You need Python 3.8 or newer and Godot 4. Tested only on macOS with Godot 4.8. Windows, Linux and C# projects have not been tried.

1. `git clone https://github.com/Mo8eight/godot-monkey` and `cd godot-monkey`.
2. Tell the tool where Godot is, if it is not found by itself:
   `export GODOT=/path/to/godot`
   It looks at `--godot`, then `GODOT`, then `godot` on your PATH, then `/Applications/Godot.app` on macOS.
3. Run it on the demo game (a few minutes at most, the first run builds the import cache):

```
python3 -m godot_monkey examples/demo --seconds 20 --seed 1
```

To use it on your own game, point it at the folder that holds `project.godot`:

```
python3 -m godot_monkey path/to/your/game --seconds 60
```

Or install the command: `pip install .` then `godot-monkey path/to/your/game`.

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

The demo has two planted problems: a Save button that calls a method on null, and a Boss button that never returns.

## Options

| Option | Meaning |
| --- | --- |
| `--seconds N` | How long to play. Default 30. |
| `--seed N` | Plan the same inputs again. The seed is always printed. |
| `--hang N` | Seconds without a frame that count as a hang. Default 5. |
| `--stuck N` | Seconds without a screen change that count as stuck. Default 10. Window mode only. |
| `--steps N` | Stop after N inputs instead of after a time. |
| `--window` | Open a real window. Default is `--headless`. |
| `--out DIR` | Where `report.md`, `report.json` and `godot.log` go. Default `monkey-report`. |
| `--godot PATH` | Godot executable. |

Exit code: 0 clean, 1 problems found, 2 no full test (no Godot, no `project.godot`, game never started, or the game quit by itself early with no problems seen).

## The random seed

The same seed gives the same planned inputs, but not an exact replay. Inputs are timed by the clock, and a button press picks from the buttons on screen at that moment. A bug may need several tries to come back. The tool seeds its own random numbers and the game's global random generator (`seed()` is called from the injected script). A game that makes its own `RandomNumberGenerator` and does not seed it can still behave differently on a replay, even with the same planned inputs.

## Stuck time

The report shows the longest stretch with no visible progress. With a window this compares the pixels of the screen. Headless has no screen, so the tool compares the state of the scene tree instead (node names, positions, sizes, text, values). Only the window version counts as a finding.

## Tests

```
python3 -m unittest discover -s tests -v
```

The tests that start Godot are skipped if Godot is not found. They take about two minutes.

## What it cannot do

It plays at random, so it finds crashes and errors, not wrong game rules.

If the game quits by itself, for example because a Quit button was pressed, the run ends early and is reported as "quit early", not as clean.

The default mode has no screen, so it can miss drawing and shader errors. Use `--window` for those.

If your project has no `.godot` folder, every run imports it again, because the copy is thrown away.

Most of this code and text was written with Claude, an AI model.

## Licence

MIT. See LICENSE.
