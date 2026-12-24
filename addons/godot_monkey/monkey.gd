extends Node
# Injected as an autoload into a temporary copy of the project.
# It sends random input and prints MONKEY_* lines that the Python side reads.

const CONFIG_PATH := "res://_godot_monkey/config.json"
const KEYS := [
	KEY_UP, KEY_DOWN, KEY_LEFT, KEY_RIGHT, KEY_SPACE, KEY_ENTER, KEY_ESCAPE,
	KEY_TAB, KEY_BACKSPACE, KEY_A, KEY_D, KEY_S, KEY_W, KEY_Z, KEY_X,
	KEY_1, KEY_2, KEY_3, KEY_SHIFT, KEY_CTRL,
]

var cfg := {}
var rng := RandomNumberGenerator.new()
var step := 0
var start_ms := 0
var next_input_ms := 0
var next_beat_ms := 0
var last_sig := ""
var last_change_ms := 0
var stuck_max_ms := 0
var use_pixels := false
var finished := false
var queue: Array = []
var emulate_mouse := true


# Without a window Godot gives the game a screen of 64 x 64. A project with no stretch mode (the
# default) would then have nearly all its buttons off the screen. This runs before the game starts.
func _enter_tree() -> void:
	if DisplayServer.get_name() == "headless":
		get_tree().root.size = Vector2i(
			ProjectSettings.get_setting("display/window/size/viewport_width"),
			ProjectSettings.get_setting("display/window/size/viewport_height"))


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	var f := FileAccess.open(CONFIG_PATH, FileAccess.READ)
	if f == null:
		printerr("MONKEY_FATAL cannot read config")
		get_tree().quit(2)
		return
	cfg = JSON.parse_string(f.get_as_text())
	var s := int(cfg["seed"])
	print("MONKEY_USERDIR %s" % OS.get_user_data_dir())
	if OS.get_user_data_dir().get_file() != str(cfg["user_dir"]):
		printerr("ERROR: godot-monkey: user:// is not the throwaway folder. Stopped before any input.")
		finished = true
		get_tree().quit(2)
		return
	seed(s)  # the game's global RNG
	rng.seed = s ^ 0x6d6f6e6b
	emulate_mouse = ProjectSettings.get_setting("input_devices/pointing/emulate_mouse_from_touch", true)
	use_pixels = DisplayServer.get_name() != "headless"


func _process(_delta: float) -> void:
	if finished:
		return
	var now := Time.get_ticks_msec()
	if start_ms == 0:
		# The clocks start at the first frame, so a slow load is not a hang.
		start_ms = now
		next_input_ms = now + int(cfg["start_delay_ms"])
		last_change_ms = now
		print("MONKEY_START seed=%d display=%s signature=%s" % [
			int(cfg["seed"]), DisplayServer.get_name(), "pixels" if use_pixels else "tree"])
	if now >= next_beat_ms:
		next_beat_ms = now + 500
		_beat(now)
	var max_steps := int(cfg["max_steps"])
	# step counts announced inputs. The queue holds the parts of the last one that are not sent yet.
	var all_sent := max_steps > 0 and step >= max_steps and queue.is_empty()
	if (now - start_ms) >= int(float(cfg["seconds"]) * 1000.0) or all_sent:
		finished = true
		_beat(now)
		print("MONKEY_END steps=%d stuck_ms=%d" % [step, stuck_max_ms])
		get_tree().quit(0)
		return
	if not queue.is_empty():
		for fn in queue.pop_front():
			fn.call()
	elif now >= next_input_ms:
		next_input_ms = now + int(cfg["interval_ms"])
		_do_input()


func _beat(now: int) -> void:
	var sig := _signature()
	if sig != last_sig:
		last_sig = sig
		last_change_ms = now
	var stuck := now - last_change_ms
	if stuck > stuck_max_ms:
		stuck_max_ms = stuck
	print("MONKEY_BEAT ms=%d step=%d stuck_ms=%d" % [now - start_ms, step, stuck_max_ms])


func _signature() -> String:
	if use_pixels:
		var tex := get_viewport().get_texture()
		if tex == null:
			return ""
		var img := tex.get_image()
		if img == null:
			return ""
		img.resize(64, 64, Image.INTERPOLATE_NEAREST)
		return str(img.get_data().hex_encode().hash())
	var acc := PackedStringArray()
	_sig_walk(get_tree().root, acc, 0)
	return str(",".join(acc).hash())


func _sig_walk(node: Node, acc: PackedStringArray, depth: int) -> void:
	if node == self or acc.size() > 4000:
		return
	var part := "%s:%s" % [node.name, node.get_class()]
	if node is CanvasItem:
		part += ":%s" % [node.visible]
	if node is Control:
		part += ":%s:%s" % [node.position, node.size]
		if "text" in node:
			part += ":" + str(node.text)
	if node is Range:
		part += ":%s" % [node.value]
	if node is Node2D or node is Node3D:
		part += ":%s" % [node.position]
	acc.append(part)
	for c in node.get_children():
		_sig_walk(c, acc, depth + 1)


func _collect_buttons(node: Node, out: Array) -> void:
	if node == self:
		return
	if node is BaseButton and node.is_visible_in_tree() and not node.disabled:
		out.append(node)
	for c in node.get_children():
		_collect_buttons(c, out)


# Buttons made in code are called @Button@4, so show the text on them too.
func _caption(btn: BaseButton) -> String:
	var text := str(btn.text) if "text" in btn else ""
	return " " + JSON.stringify(text.left(40)) if text != "" else ""


func _do_input() -> void:
	step += 1
	# Always the same number of random draws per step, so the input list
	# depends on the seed only, never on what the game did.
	var roll := rng.randi_range(0, 99)
	var a := rng.randf()
	var b := rng.randf()
	var c := rng.randf()
	var d := rng.randf()
	var idx := rng.randi()
	var size := get_viewport().get_visible_rect().size
	var p0 := Vector2(a * size.x, b * size.y)
	var p1 := Vector2(c * size.x, d * size.y)
	if roll < 30:
		print("MONKEY_INPUT %d tap %.1f %.1f" % [step, p0.x, p0.y])
		queue.append([func(): _motion(p0)])
		queue.append([func(): _touch(p0, true)])
		queue.append([func(): _touch(p0, false)])
	elif roll < 45:
		print("MONKEY_INPUT %d click %.1f %.1f" % [step, p0.x, p0.y])
		_queue_click(p0)
	elif roll < 60:
		print("MONKEY_INPUT %d swipe %.1f %.1f %.1f %.1f" % [step, p0.x, p0.y, p1.x, p1.y])
		queue.append([func(): _motion(p0)])
		queue.append([func(): _touch(p0, true)])
		var last := p0
		for i in range(1, 6):
			var p := p0.lerp(p1, i / 5.0)
			var from := last
			queue.append([func(): _drag(p, p - from)])
			last = p
		queue.append([func(): _touch(p1, false)])
	elif roll < 72:
		var k: int = KEYS[idx % KEYS.size()]
		print("MONKEY_INPUT %d key %s" % [step, OS.get_keycode_string(k)])
		queue.append([func(): _key(k, true)])
		queue.append([func(): _key(k, false)])
	elif roll < 82:
		var actions := InputMap.get_actions()
		actions.sort()
		if actions.is_empty():
			print("MONKEY_INPUT %d action none" % step)
		else:
			var name: String = actions[idx % actions.size()]
			print("MONKEY_INPUT %d action %s" % [step, name])
			queue.append([func(): _action(name, true)])
			queue.append([func(): _action(name, false)])
	elif roll < 97:
		var buttons := []
		_collect_buttons(get_tree().root, buttons)
		buttons.sort_custom(func(x, y): return str(x.get_path()) < str(y.get_path()))
		if buttons.is_empty():
			print("MONKEY_INPUT %d button none" % step)
		else:
			var btn: BaseButton = buttons[idx % buttons.size()]
			print("MONKEY_INPUT %d button %d | %s%s" % [step, idx % buttons.size(), btn.name, _caption(btn)])
			var center: Vector2 = btn.get_global_transform_with_canvas() * (btn.size / 2.0)
			_queue_click(center)
	else:
		print("MONKEY_INPUT %d back" % step)
		queue.append([func(): get_tree().root.propagate_notification(NOTIFICATION_WM_GO_BACK_REQUEST)])
		queue.append([func(): _action("ui_cancel", true)])
		queue.append([func(): _action("ui_cancel", false)])


# A click is spread over three frames (move, press, release) so the GUI
# sees the pointer over a control before the button goes down.
func _queue_click(p: Vector2) -> void:
	queue.append([func(): _motion(p)])
	queue.append([func(): _click(p, true)])
	queue.append([func(): _click(p, false)])


# Pointer events go straight into the root viewport in game coordinates.
# Window coordinates would be rescaled by the project's stretch settings,
# so taps would land in the wrong place.
func _send(e: InputEvent) -> void:
	get_viewport().push_input(e, true)


func _motion(p: Vector2) -> void:
	var m := InputEventMouseMotion.new()
	m.position = p
	m.global_position = p
	_send(m)


func _drag(p: Vector2, rel: Vector2) -> void:
	var e := InputEventScreenDrag.new()
	e.index = 0
	e.position = p
	e.relative = rel
	_send(e)
	if emulate_mouse:
		var m := InputEventMouseMotion.new()
		m.position = p
		m.global_position = p
		m.relative = rel
		m.button_mask = MOUSE_BUTTON_MASK_LEFT
		_send(m)


func _touch(p: Vector2, pressed: bool) -> void:
	var e := InputEventScreenTouch.new()
	e.index = 0
	e.position = p
	e.pressed = pressed
	_send(e)
	if emulate_mouse:
		_click(p, pressed)


func _click(p: Vector2, pressed: bool) -> void:
	var e := InputEventMouseButton.new()
	e.button_index = MOUSE_BUTTON_LEFT
	e.position = p
	e.global_position = p
	e.pressed = pressed
	e.button_mask = MOUSE_BUTTON_MASK_LEFT if pressed else 0
	_send(e)


func _key(k: int, pressed: bool) -> void:
	var e := InputEventKey.new()
	e.keycode = k
	e.physical_keycode = k
	e.pressed = pressed
	Input.parse_input_event(e)


func _action(name: String, pressed: bool) -> void:
	var e := InputEventAction.new()
	e.action = name
	e.pressed = pressed
	e.strength = 1.0 if pressed else 0.0
	Input.parse_input_event(e)
