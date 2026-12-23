# How is this different from GUT and GdUnit4?

They check what you tell them to check. godot-monkey presses things you did not think of. They do different jobs, so you can use both.

[GUT](https://gut.readthedocs.io/) and [GdUnit4](https://godot-gdunit-labs.github.io/gdUnit4/latest/) are unit test frameworks. You write tests, and they tell you which ones fail. We read their public pages on 23 December 2026. We have not compared them by running them.

| | godot-monkey | GUT | GdUnit4 |
| --- | --- | --- | --- |
| You write tests | No | Yes, in GDScript | Yes, in GDScript or C# |
| Goes into your project | Nothing. It works on a copy. A menu item for the editor is [an addon, if you want it](../README.md#in-the-godot-editor) | An addon | An addon |
| What it runs | The whole game from its first scene | The parts your tests load | The parts your tests load |
| Can simulate input | Yes, at random | Yes, [the input you write](https://gut.readthedocs.io/en/latest/Mocking-Input.html) | Yes, [the input you write](https://godot-gdunit-labs.github.io/gdUnit4/latest/advanced_testing/sceneRunner/) |
| Knows if a result is wrong ("the score should be 10") | No | Yes | Yes |
| Notices script errors | Yes | [Yes](https://gut.readthedocs.io/en/latest/Error-Tracking.html), during a test, from Godot 4.5 | [Yes](https://godot-gdunit-labs.github.io/gdUnit4/latest/first_steps/settings/), as a setting |
| Can replace a real service with a fake | No, [your game must do it](keep-real-services-out.md) | Yes, [doubles](https://gut.readthedocs.io/en/latest/Doubles.html) | Yes, [mocks](https://godot-gdunit-labs.github.io/gdUnit4/latest/advanced_testing/mock/) |
| Same result every time | Not promised | Depends on your test | Depends on your test |

GdUnit4 also has [fuzzers](https://godot-gdunit-labs.github.io/gdUnit4/latest/advanced_testing/fuzzing/). They feed random values into a test you wrote. godot-monkey sends random input to the whole game. The names are close, the jobs are not.

## Which one do I need?

- **You have no tests and want to know if the game falls over:** start with godot-monkey. There is nothing to write.
- **You have a rule that must stay true,** such as prices, damage or saving and loading: write a test in GUT or GdUnit4. Random presses cannot see that a number is wrong.
- **You want to change old code without fear:** GUT or GdUnit4.
- **You are about to give a build to other people:** both.

## Use them together

1. godot-monkey finds an error.
2. You [make it happen again](reproduce-a-finding.md) and find the cause.
3. You write one small test for that cause in GUT or GdUnit4, and fix it.

From then on the test guards that spot, and random play can look for the next one.
