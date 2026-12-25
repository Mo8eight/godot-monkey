# What does this report mean?

Every finished run writes three files to `monkey-report` (or the folder you gave with `--out`):

| File | Use it for |
| --- | --- |
| `report.md` | Reading. Start here. |
| `report.json` | The same facts for a script, plus the first 200 inputs. |
| `godot.log` | Everything the game printed, with the time in seconds, and every input. |

A run that you stop with Ctrl-C writes no report. Neither does a game that never started and printed no errors.

## The result line

| Result | Exit code | Meaning |
| --- | --- | --- |
| **clean** | 0 | Nothing broke in this run. It does not mean the game has no bugs: another seed presses other things. |
| **problems found** | 1 | At least one finding. |
| **quit early** | 2 | The game closed itself before the time was up, for example through a Quit button, and nothing broke until then. Not a full test. |
| **no input** | 2 | The time was up before the first input, for example with a short `--seconds` and a slow first frame. Not a test. |

If there are findings, the result is "problems found", also when the game quit early.

## One finding, line by line

This is from a real run of the demo game, made with an earlier version of the tool:

```
1. **script error** (seen 12 times, first at 1.3 s, after input 9 `button 1 | @Button@5`)

   SCRIPT ERROR: Invalid call. Nonexistent function 'write_file' in base 'Nil'.
             at: _on_save (res://main.gd:49)
```

- **script error**: the kind of problem. See the table below.
- **seen 12 times**: the same message from the same line of code is counted, not listed again.
- **first at 1.3 s**: counted from the moment Godot was started, so loading time is included.
- **after input 9**: the last input the tool had announced before the error. It is the first suspect, not proof. A timer or an earlier input can be the cause.
- **`button 1 | @Button@5`**: it pressed the button with that node name. A button made in code without a name gets a name like `@Button@5` from Godot. The number after `button` is its place in the list of buttons on screen, counted from 0. The tool now also adds the text on the button, such as `"Save"`.
- **`at: _on_save (res://main.gd:49)`**: your file and line. Go there first.

## Kinds of findings

| Kind | What happened | Where to look |
| --- | --- | --- |
| script error | A GDScript error while the game ran. | The `at:` line. |
| engine error | An error line from Godot, a shader error, or your own `push_error()`. It is not always a fault in your code. | The message and its `at:` line. |
| script load failure | An error line is about loading. Either a script or resource did not load, or your own `push_error()` has words like "Cannot load". The tool stopped the run about 3 seconds later. | Usually another finding in the same report names the file. |
| hang | The game was playing, then no frame for more than 5 seconds (`--hang`). Either an endless loop, or loading that blocks the game that long. | The last input. If the game was only loading, use a higher `--hang`. |
| crash | The game process died, or Godot's crash handler spoke up. | The end of `godot.log`. |
| exit code | The game ended by itself with an exit code other than 0. | Your calls to `get_tree().quit()`. |
| could not finish | The game did not start in time (`--startup`, 60 seconds), did not close, or ran far past its time. | The end of `godot.log`. |
| stuck screen | The picture did not change for 10 seconds (`--stuck`) while input arrived. Only with `--window`. | A dead end, or a screen that waits for something the tool cannot do, such as typing a real name. |

"First at 0.0 s" on a stuck screen, a script load failure or "could not finish" means that no time was measured. The same goes for a crash or exit code found only when the process ended.

Warnings are not findings. They are in `godot.log`.

## "Longest stretch with no visible progress"

With `--window` this compares the picture. Without a window there is no picture, so the tool compares names, positions, sizes, texts and values in the scene tree. A long stretch without a window is a hint, never a finding.

## Before you share a report

Read `godot.log` first. The tool replaces two paths in it and in the findings: the copy of your project becomes `<project>`, and the folder that holds the save folders becomes `<saves>`, because that path can contain your user name. Everything else your game prints is kept as it is. Check it for keys, tokens and other paths with your name in them.

Next: [How do I make it happen again?](reproduce-a-finding.md)
