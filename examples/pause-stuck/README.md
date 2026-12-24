# My game pauses and never comes back

**The question, in our words:** The game pauses, but no key brings it back. There is no error. Can a test notice that?

People ask it, or something close to it, here:

- [Get_tree().pause](https://forum.godotengine.org/t/get-tree-pause/63081)
- [Can't unpause game even with process mode](https://forum.godotengine.org/t/cant-unpause-game-even-with-process-mode/144658)

**Status:** this project's tests played this example on Godot 4.8 (macOS, with a window): the planted fault was found, and the fix on this page cleared it. Other systems have not been tried.

## The planted fault

Escape sets `get_tree().paused`. That also stops the script that waits for Escape, so the second press is never seen.

## Run it

From the `godot-monkey` folder:

```
python3 -m godot_monkey examples/pause-stuck --window --seconds 30 --stuck 10 --seed 1
```

## What should happen

A window opens. Leave the mouse and keyboard alone until it closes. You should get one finding of the type `stuck screen`, and exit code 1.

You need `--window` here. Without it there is no picture to compare, so the tool only writes down the longest time without a change and ends with exit code 0.

## Read the report

`stuck screen` means: the picture stayed the same for at least `--stuck` seconds while inputs kept coming. The finding does not name one input. Look in `monkey-report/godot.log` for the place where `stuck_ms` starts to grow, and read the inputs just before it.

## Fix it

Let this script run during a pause, and stop the ball yourself. Add `_ready()` and change `_process()` in `main.gd`:

```gdscript
func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS


func _process(delta: float) -> void:
	if get_tree().paused:
		return
	time += delta
	$Ball.position.x = 140.0 + 140.0 * sin(time * 2.0)
```

Then run the same command again. The finding should be gone.

## What this does not show

A menu or a puzzle that stands still on purpose looks the same as a stuck game. For such a game, raise `--stuck` or ignore this finding.
