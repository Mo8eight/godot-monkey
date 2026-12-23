# My game freezes and prints no error

**The question, in our words:** The game stops moving, there is no error message, and I do not know where it hangs. How do I find it?

People ask it, or something close to it, here:

- [While loop freezes the game](https://forum.godotengine.org/t/while-loop-freezes-the-game/94818)
- ["Random" infinite freezing without errors](https://forum.godotengine.org/t/random-infinite-freezing-without-errors-a-tool-for-tracking-internal-processes/137590)
- [Proposal 701: Handle infinite while-loop with error message](https://github.com/godotengine/godot-proposals/issues/701)

**Status:** this project's tests played this example on Godot 4.8 (macOS, no window): the planted fault was found, and the fix on this page cleared it. Other systems have not been tried.

## The planted fault

Two cards offer two different upgrades. `_deal()` in `main.gd` draws again until they differ. Each upgrade you take leaves the pool. When one is left, the two cards are always the same and the loop never ends. You only see it after three picks.

## Run it

From the `godot-monkey` folder:

```
python3 -m godot_monkey examples/while-loop-freeze --seconds 30 --seed 1 --hang 5
```

## What should happen

One finding of the type `hang`, and exit code 1. `--hang 5` means: five seconds without a frame count as a freeze. The tool then stops the game, so your terminal does not hang too.

## Read the report

Look at the input named next to the finding in `monkey-report/report.md`. It is the last thing the tool did before the freeze. The tool cannot name the line of code. Start at the function behind that input and look for a `while`.

## Fix it

Put this at the top of `_deal()` in `main.gd`:

```gdscript
	if pool.size() < 2:
		$Offer.text = "No more choices"
		$TakeLeft.disabled = true
		$TakeRight.disabled = true
		return
```

Then run the same command again. The finding should be gone.

## What this does not show

A slow step, such as loading a big level, can also take more than five seconds. If your game does that, raise `--hang`.
