# Examples

Each folder is a very small Godot 4 project with one fault put in on purpose, and a page that shows how to find it. Each page starts from a question people really asked, with links.

| Question | Folder | Finding to expect |
| --- | --- | --- |
| My game freezes and prints no error | [while-loop-freeze](while-loop-freeze/README.md) | hang |
| A double click breaks my scene change | [double-click-scene-change](double-click-scene-change/README.md) | script error |
| An error only shows up sometimes | [freed-target](freed-target/README.md) | crash |
| My build check passes although a script is broken | [broken-screen](broken-screen/README.md) | script load failure |
| Can I test my gameplay without writing tests? | [weapon-key](weapon-key/README.md) | script error |
| My game pauses and never comes back | [pause-stuck](pause-stuck/README.md) | stuck screen, needs `--window` |

The tests have played five of these on Godot 4.8 (macOS, no window): each fault was found and each fix cleared it. `pause-stuck` needs a window and has not been run. If you see something else, please open an issue.

[demo](demo) is the example from the main README. It has two faults and has been run.
