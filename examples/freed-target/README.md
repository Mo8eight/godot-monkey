# An error that only shows up sometimes

**The question, in our words:** The error "previously freed" comes and goes. How do I make it happen again?

People ask it, or something close to it, here:

- [What is the cause of this "Invalid get index… on previously freed instance" error](https://forum.godotengine.org/t/what-is-the-cause-of-this-invalid-get-index-on-previously-freed-instance-error-in-godot/28629)
- [Occasionally seeing ERROR: Scene instance is missing](https://forum.godotengine.org/t/exporting-2d-game-in-release-only-occasionally-seeing-error-scene-instance-is-missing-causing-crash/121223)

**Status:** this project's tests played this example on Godot 4.8 (macOS, no window): the planted fault was found, and the fix on this page cleared it. Other systems have not been tried.

## The planted fault

Pick a target and attack it three times: the enemy is freed. `target` still points at it. If you pick a new target first, all is well. If you press Attack once more, you get the error.

## Run it

From the `godot-monkey` folder:

```
python3 -m godot_monkey examples/freed-target --steps 150 --seed 1
```

## What should happen

A `crash`, and exit code 1. On Godot 4.8 (macOS), calling `take_hit()` on the freed enemy stopped the game with signal 11 and printed no script error first. A short script without this tool did the same. We have not tried other Godot versions or a run from the editor, where you may see a different message. `--steps 150` ends the run after 150 inputs, or after 30 seconds if that comes first.

## Read the report

The report prints the seed. Run again with the same `--seed` and the tool plans the same inputs. This is not an exact replay: timing can differ, and a button press picks from the buttons on screen at that moment. If nothing comes back, try a few seeds:

```
for s in 1 2 3 4 5; do python3 -m godot_monkey examples/freed-target --steps 150 --seed $s --out monkey-report/seed-$s; done
```

## Fix it

Use this as `_on_attack()` in `main.gd`:

```gdscript
func _on_attack() -> void:
	target.take_hit()
	$Status.text = "Target: %d hits left" % target.hp
	if target.hp <= 0:
		target = null
		$Attack.disabled = true
```

Then run the same command again. The finding should be gone.

## What this does not show

The first thread is from 2018 and Godot 3; the cause is the same. The second is about an exported release build. This tool runs your project with the Godot program you give it, not your exported game. A fault that is only in the export will not show up.
