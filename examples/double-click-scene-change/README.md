# A double click breaks my scene change

**The question, in our words:** Changing the scene works, but now and then I get "cannot call the method on a null value". Why?

People ask it, or something close to it, here:

- [Problem with "cannot call the method 'change_to_file' on a null value"](https://forum.godotengine.org/t/problem-with-cannot-call-the-method-change-to-file-on-a-null-value/81430)
- [Await causing get_tree() to return null](https://forum.godotengine.org/t/await-causing-get-tree-to-return-null/53937)

**Status:** this project's tests played this example on Godot 4.8 (macOS, no window): the planted fault was found, and the fix on this page cleared it. Other systems have not been tried.

## The planted fault

Start waits 0.4 seconds for a fade, then opens the level. A second click during the fade makes a second change wait for the same timer. The first change takes the menu out of the tree. For the second one `get_tree()` is null.

## Run it

From the `godot-monkey` folder:

```
python3 -m godot_monkey examples/double-click-scene-change --seconds 30 --seed 1
```

## What should happen

A `script error` about calling `change_scene_to_file` on a null value, and exit code 1. Godot may print an engine error about the missing tree as well. Then you see two findings for one fault.

## Read the report

The finding shows the script and line. The input named next to it is only the last one before the error. The second click came a little earlier, so read the inputs before it too. They are in `monkey-report/godot.log`.

## Fix it

Make this the first line of `_on_start()` in `menu.gd`:

```gdscript
	$Start.disabled = true
```

Then run the same command again. The finding should be gone.

## What this does not show

The tool sends about 14 inputs a second on our Mac. A fault that needs two clicks in the same few milliseconds can still be missed.
