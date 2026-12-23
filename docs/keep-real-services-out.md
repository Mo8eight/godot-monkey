# How do I keep real purchases and network calls out?

The tool does not block anything. It runs your game's real code, so a Buy button that reaches a real shop will reach it. Your game has to switch these things off itself. One check in one place is enough.

## What is already safe, and what is not

| Safe | Not safe |
| --- | --- |
| Your project files. The game runs from a copy. | Web requests, leaderboards, analytics, chat, multiplayer servers. |
| Saves in `user://`. The run gets an empty throwaway folder. | Purchases, ads and cloud saves. |
| | Links that open a browser, and programs your game starts. |
| | Files your game reads or writes by a full path. |

Because `user://` is empty, your game starts like a first launch. A login saved in `user://` is not there. A key written in your code, or kept anywhere else, still works.

## 1. Find what leaves the game

Run this on your project:

```
grep -rnE "HTTPRequest|HTTPClient|WebSocketPeer|StreamPeerTCP|PacketPeerUDP|ENetMultiplayerPeer|shell_open|create_process|OS\.execute|Engine\.get_singleton" --include="*.gd" --include="*.tscn" path/to/your/game
```

`Engine.get_singleton` is on the list because Godot plugins for shops and ads are often called that way. This search does not see inside compiled plugins (`.gdextension`), so also go through your `addons` folder by name.

## 2. Send it all through one check

Put the check in one script:

```gdscript
# services.gd
class_name Services


static func are_real() -> bool:
	return OS.has_feature("template")
```

`template` is Godot's own tag for an exported game. The normal Godot program, which this tool uses, does not have it. So real services are on only in a game you exported, and there is nothing to switch off by hand.

Then ask it before every call that leaves the game:

```gdscript
func buy(item_id: String) -> void:
	if not Services.are_real():
		print("TEST: would buy ", item_id)
		_on_purchase_done(item_id)  # carry on as if it worked
		return
	# the real purchase goes here
```

The fake answer matters. Without it the tool never sees the screens that come after a purchase.

This also turns real services off when you press Play in the editor. If you need them there, use a variable that you set only for the test:

```gdscript
static func are_real() -> bool:
	return not OS.has_environment("MY_GAME_TEST")
```

```
MY_GAME_TEST=1 python3 -m godot_monkey path/to/your/game --seconds 60
```

The tool passes your environment variables on to the game. The weak point: if you forget the variable, the real services are on. The menu item in the Godot editor does not set it for you.

If you have a test server or test keys, use them as well. Then a missed call does no harm.

## 3. Check it before you trust it

1. Turn the network off on your computer. The tool itself does not need it.
2. Run `python3 -m godot_monkey path/to/your/game --seconds 60`.
3. Look for your own message: `grep "TEST: would" monkey-report/godot.log`.
4. Look for errors about connections in the report. Each one is a call you missed. No errors is not proof: a failed request can stay silent. The list from step 1 is the real check.
5. Turn the network on again only when both look right.

Presses are random. If your message is missing, the tool may simply not have reached the shop. Run longer or try other seeds.

## Editor plugins and `@tool` scripts

If your project has no `.godot` folder, Godot imports the copy first. That runs `@tool` scripts and enabled editor plugins before the game starts. If one of them uses the network, open your project once in the editor before you test. The folder is then there and the import is skipped.

## Phone shops

The tool runs your game on your computer, not on a phone. It tests your menus around a purchase, not the phone shop's own window.
