# My build check passes although a script is broken

**The question, in our words:** Godot ends with exit code 0 even when a script has an error. How do I make my build check fail?

People ask it, or something close to it, here:

- [Things that exit 0 in Godot 4 headless even though they failed](https://forum.godotengine.org/t/things-that-exit-0-in-godot-4-headless-even-though-they-failed-measured-reproducible/145990)
- [Issue 83042: --export-release should output a non-zero exit code on errors](https://github.com/godotengine/godot/issues/83042)

**Status:** this project's tests played this example on Godot 4.8 (macOS, no window): the planted fault was found, and the fix on this page cleared it. Other systems have not been tried.

## The planted fault

The game starts and plays. Only the credits screen is broken: `credits.gd` has a typing mistake, `nmaes`. You do not notice until someone opens that screen.

## Run it

From the `godot-monkey` folder:

```
python3 -m godot_monkey examples/broken-screen --seconds 30 --seed 1
```

## What should happen

At least a `script error` with the parse error and a `script load failure`, and exit code 1. The tool stops about three seconds after the first load error, because a script that does not load will not get better.

## Read the report

In a build script, use the exit code:

```
python3 -m godot_monkey path/to/your/game --seconds 60 --seed 1 || exit 1
```

0 is clean, 1 is problems found, 2 is no full test. This line stops the build on 1 and on 2. Keep the `monkey-report` folder, so you can see why it failed.

## Fix it

Correct the last line of `credits.gd`:

```gdscript
	$Names.text = ", ".join(names)
```

Then run the same command again. The finding should be gone.

## What this does not show

The tool only meets screens it reaches by chance. A clean run does not prove that every script loads. It also does not test the export itself, which is what the second link is about.
