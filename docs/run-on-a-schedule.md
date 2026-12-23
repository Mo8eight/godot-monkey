# How do I run it every night on my own computer?

You need one small script and the scheduler your computer already has. Nothing is uploaded: the reports stay in a folder on your disk.

Before you start, read [How do I keep real purchases and network calls out?](keep-real-services-out.md) Nobody is watching at night.

## 1. The script

Save this as `monkey-night.sh` and change the four paths. Use full paths: a scheduler does not know your usual folders.

```sh
#!/bin/sh
GODOT="/full/path/to/godot"
PYTHON="/full/path/to/python3"
TOOL="/full/path/to/godot-monkey"
GAME="/full/path/to/your/game"
export GODOT

mkdir -p "$HOME/monkey-reports"
out="$HOME/monkey-reports/$(date +%Y-%m-%d-%H%M%S)"
cd "$TOOL" || exit 2
"$PYTHON" -m godot_monkey "$GAME" --seconds 600 --out "$out"
code=$?
echo "$(date +%Y-%m-%d) exit $code $out" >> "$HOME/monkey-reports/summary.txt"
exit $code
```

- `command -v python3` prints the full path of Python.
- On macOS, Godot is usually `/Applications/Godot.app/Contents/MacOS/Godot`.
- There is no `--seed`, on purpose. Every night then tries something new, and the seed is in the report if something breaks.
- Every night gets its own folder. With one fixed folder, each run would replace the report before it.

Run it once by hand before you schedule it:

```
sh /full/path/to/monkey-night.sh
```

## 2. The schedule

### macOS

Save this as `~/Library/LaunchAgents/local.godot-monkey.plist`, with your own path:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key>
	<string>local.godot-monkey</string>
	<key>ProgramArguments</key>
	<array>
		<string>/bin/sh</string>
		<string>/full/path/to/monkey-night.sh</string>
	</array>
	<key>StartCalendarInterval</key>
	<dict>
		<key>Hour</key>
		<integer>3</integer>
		<key>Minute</key>
		<integer>30</integer>
	</dict>
</dict>
</plist>
```

Turn it on, and off again:

```
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.godot-monkey.plist
launchctl bootout gui/$(id -u)/local.godot-monkey
```

If the Mac sleeps at 3:30, the run starts when it wakes up. Keep the game and the tool out of Desktop, Documents and Downloads: macOS [protects these folders](https://support.apple.com/guide/mac-help/control-access-to-files-and-folders-on-mac-mchld5a35146/mac) and may refuse a job that runs by itself.

### Linux

Run `crontab -e` and add this line:

```
30 3 * * * /bin/sh /full/path/to/monkey-night.sh
```

If the computer is off or asleep at 3:30, that night is skipped.

### Windows

Task Scheduler can start `python -m godot_monkey ...` with the godot-monkey folder as "Start in". The script above is not for Windows.

We have checked the script itself with a stand-in for Godot. We have not left any of these schedules running overnight, and the tool has only been tested on macOS so far. If you try one, please open an issue and say how it went.

## 3. In the morning

Open `summary.txt`. The number after `exit` tells you what to do:

| Exit | Meaning | Do |
| --- | --- | --- |
| 0 | Clean | Nothing. |
| 1 | Problems found | Open `report.md` in that folder. [What it means](read-the-report.md). No report there? Then Python or the tool failed: run the script by hand. |
| 2 | No full test | Run the script by hand and read its message. Often a wrong path, or the game quit by itself. |
| 130 | Stopped from outside | Look at tomorrow's run. |

No new line at all means that the script did not run to its end.

## Good to know

- **How long it takes:** copying and importing your project, then `--seconds`. If a game hangs, the tool stops it.
- **No window by default.** That is right for a night run. `--window` needs a desktop that is logged in.
- **Disk space:** each run copies your whole project and deletes the copy at the end. The reports stay until you delete them.
- **Crashes of the computer:** a power cut in the middle leaves the copy and the throwaway save folder behind. The names of both start with `godot-monkey-`. [Where to look](../README.md#what-it-cannot-protect).
