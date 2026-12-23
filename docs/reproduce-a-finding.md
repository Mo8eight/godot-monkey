# How do I make it happen again?

## 1. Run the same seed

The seed is in the report. Use it with the same options as before:

```
python3 -m godot_monkey path/to/your/game --seed 1234 --seconds 60 --out again
```

`--out again` keeps the first report. Without it, the new run replaces the old one.

Write your options down. The report holds the seed, the time and the Godot version, but not `--interval`, `--hang`, `--stuck`, `--startup`, `--steps` or `--window`.

## 2. If it does not come back

The same seed plans the same inputs. It is not a recording. Three things can still differ:

- **Timing.** Inputs are sent by the clock, so on a slower run an input arrives at another moment in the game. Two runs of the demo with seed 1 reached 108 and 115 inputs.
- **What is on screen.** "Press a button" picks from the buttons visible at that moment.
- **Your game's own dice.** The tool seeds Godot's global random numbers once, at the start. A game that calls `randomize()`, or makes its own `RandomNumberGenerator` without a seed, still rolls differently.

So try the same seed three or four times. If your game has its own random numbers, give them a fixed seed for the test.

## 3. Try it by hand

This is often the quickest way. Look at what came just before the error:

```
grep -n -B 10 "SCRIPT ERROR" monkey-report/godot.log
```

For a hang, look at the end of the log, because the game printed nothing after it froze:

```
grep "MONKEY_INPUT" monkey-report/godot.log | tail -n 10
```

| In the log | What to do in your game |
| --- | --- |
| `tap 175.5 609.5`, `click ...` | Touch or click there. The numbers are x and y in the game's own coordinates, not pixels of your monitor. |
| `swipe 10 20 300 400` | Drag from the first point to the second. |
| `key Down` | Press that key. |
| `action jump` | Do what that action of the input map does. |
| `button 1 \| Shop "Buy"` | Press the button whose node is called `Shop`. The text on it is `Buy`. |
| `back` | The Android back button. The tool also sends `ui_cancel`. |
| `button none`, `action none` | Nothing was there to press. |

Try the last few inputs in a row and fast, not only the last one. By default the tool waits only 50 milliseconds between inputs.

## 4. Make the run shorter

If the finding says "after input 40", stop there:

```
python3 -m godot_monkey path/to/your/game --seed 1234 --seconds 60 --steps 40 --out short
```

Input 40 is still sent in full. Then the game ends at once. If the error comes a moment later, for example from a timer or an animation, use a higher number.

`--steps` does not change the plan. The first 40 inputs are the same as in the long run, apart from which button was on screen.

## 5. Check your fix

One clean run with the old seed is a good sign, not proof. Run a few seeds:

```
for s in 1 2 3 4 5; do
  python3 -m godot_monkey path/to/your/game --seed $s --seconds 60 --out reports/seed-$s
done
```

Once you know the cause, write a normal test for it. Such a test checks that one thing every time. See [GUT and GdUnit4](gut-and-gdunit4.md).

## About `--keep`

`--keep` leaves the temporary copy of your project behind and prints where it is. That copy still contains the tool. If you open it in Godot and press Play, the random presses start again. Fix bugs in your own project, not in the copy.
