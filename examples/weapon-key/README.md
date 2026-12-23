# Can I test my gameplay without writing tests?

**The question, in our words:** Unit tests check single functions. Can playing the game be automated too?

People ask it, or something close to it, here:

- [Automate unit tests and game testing](https://forum.godotengine.org/t/automate-unit-tests-and-game-testing/144018)
- [godot-e2e: testing the running game with Python](https://forum.godotengine.org/t/godot-e2e-out-of-process-e2e-testing-for-godot-using-python-and-pytest/141476)

**Status:** this project's tests played this example on Godot 4.8 (macOS, no window): the planted fault was found, and the fix on this page cleared it. Other systems have not been tried.

## The planted fault

Number keys choose a weapon. There are two weapons, but the code accepts every number key. You press 1 and 2 when you try it yourself. A player presses 3.

## Run it

From the `godot-monkey` folder:

```
python3 -m godot_monkey examples/weapon-key --seconds 60 --seed 1
```

## What should happen

A `script error` about an index that is out of bounds, and exit code 1.

Time matters here. With seed 1 the first `3` is planned as input 316, which is about 23 seconds in at 14 inputs a second. With `--seconds 10` this run should come out clean, although the fault is there. One clean short run says little.

## Read the report

The input next to the finding should be `key 3`. That is the whole recipe: start the game, press 3.

## Fix it

Replace the last two lines of `main.gd`:

```gdscript
		var slot: int = event.keycode - KEY_1
		if slot >= 0 and slot < weapons.size():
			$Weapon.text = weapons[slot]
```

Then run the same command again. The finding should be gone.

## What this does not show

The tool presses 20 different keys, and 1, 2 and 3 are the only numbers among them. A fault on key 7 would be missed. It also does not know your rules: if key 1 gave you the bow, it would not notice. For that you need tests you write yourself, for example with the tool in the second link.
