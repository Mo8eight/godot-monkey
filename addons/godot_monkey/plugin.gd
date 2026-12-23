@tool
extends EditorPlugin
# Adds Project > Tools > Run Godot Monkey.
# It only starts the Python tool in this folder and shows the report it writes.

const MENU_ITEM := "Run Godot Monkey"
const VERSION_CHECK := "import sys; sys.exit(sys.version_info < (3, 8))"
const ASK := """Godot Monkey plays a temporary copy of this project for 30 seconds
with random input. No game window opens. Your project files and the
saves in user:// are not touched.

It tests the files on disk, so save your scenes and scripts first.

It runs your game's real code and is not a sandbox. Web requests,
purchases, and files your game writes or deletes by a full path are real."""
const NO_PYTHON := """Godot Monkey needs Python 3.8 or newer, and none was found.

1. Install it from https://www.python.org/downloads/
   On Windows, tick "Add python.exe to PATH" in the installer.
2. Close Godot and open it again.
3. Choose Project > Tools > Run Godot Monkey."""
const PLAYING := """Playing a copy of the project. This often takes one or two minutes.

You can close this window and keep working. It comes back with the report."""

var _ask: ConfirmationDialog
var _result: AcceptDialog
var _text: TextEdit
var _timer: Timer
var _python := PackedStringArray()
var _out := ""
var _pid := -1


func _enter_tree() -> void:
	add_tool_menu_item(MENU_ITEM, _on_menu)


func _exit_tree() -> void:
	# A run that is still going ends by itself and deletes its own copy.
	remove_tool_menu_item(MENU_ITEM)
	if is_instance_valid(_ask):
		_ask.queue_free()
	if is_instance_valid(_result):
		_result.queue_free()


func _on_menu() -> void:
	if _result == null:
		_build_windows()
	DirAccess.make_dir_recursive_absolute(_out)
	if _pid != -1:
		_show(PLAYING)
		return
	_python = _find_python()
	if _python.is_empty():
		_show(NO_PYTHON)
		return
	_ask.popup_centered()


func _build_windows() -> void:
	_ask = ConfirmationDialog.new()
	_ask.title = MENU_ITEM
	_ask.dialog_text = ASK
	_ask.ok_button_text = "Run"
	_ask.confirmed.connect(_start)
	_result = AcceptDialog.new()
	_result.title = "Godot Monkey"
	_result.exclusive = false  # the editor stays usable during a run
	_result.add_button("Show files", true).pressed.connect(_show_files)
	_text = TextEdit.new()
	_text.editable = false
	_text.wrap_mode = TextEdit.LINE_WRAPPING_BOUNDARY
	_result.add_child(_text)
	_timer = Timer.new()
	_timer.timeout.connect(_check)
	add_child(_timer)
	# Inside .godot, so that Godot neither imports the report nor exports it with the game.
	# The editor's own settings are in .godot/editor, so this is one folder up.
	var hidden := EditorInterface.get_editor_paths().get_project_settings_dir().get_base_dir()
	_out = ProjectSettings.globalize_path(hidden.path_join("monkey-report"))
	EditorInterface.get_base_control().add_child(_ask)
	EditorInterface.get_base_control().add_child(_result)


# Returns the command and its first arguments, or an empty array.
func _find_python() -> PackedStringArray:
	var commands := PackedStringArray(["python3", "python"])
	if OS.get_name() == "Windows":
		commands = PackedStringArray(["py -3", "python", "python3"])
	elif OS.get_name() == "macOS":
		# An app opened from the Finder does not get the PATH of the terminal.
		commands = PackedStringArray(["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "python3"])
	for command in commands:
		var parts := command.split(" ")
		if command.is_absolute_path() and not FileAccess.file_exists(command):
			continue
		var args := parts.slice(1)
		args.append_array(PackedStringArray(["-c", VERSION_CHECK]))
		if OS.execute(parts[0], args) == 0:
			return parts
	return PackedStringArray()


func _start() -> void:
	# Without the old files, whatever is there at the end comes from this run.
	for path: String in [_report_path(), _messages_path()]:
		if FileAccess.file_exists(path) and DirAccess.remove_absolute(path) != OK:
			_show("Could not delete the old file %s. Close it and try again." % path)
			return
	var args := _python.slice(1)
	args.append_array(PackedStringArray([
		"-B",  # no __pycache__ in the project
		ProjectSettings.globalize_path("res://addons/godot_monkey"),
		ProjectSettings.globalize_path("res://"),
		"--godot", OS.get_executable_path(),
		"--out", _out,
		"--log", _messages_path(),
	]))
	_pid = OS.create_process(_python[0], args)
	if _pid == -1:
		_show("Could not start %s." % _python[0])
		return
	_timer.start(0.5)
	_show(PLAYING)


func _check() -> void:
	if OS.is_process_running(_pid):
		return
	_timer.stop()
	_pid = -1
	var report := _read(_report_path())
	if report.is_empty():
		report = "The run ended without a report."
	_show("%s\n\n## Messages from the tool\n\n%s" % [report, _read(_messages_path())])


func _read(path: String) -> String:
	return FileAccess.get_file_as_string(path) if FileAccess.file_exists(path) else ""


func _report_path() -> String:
	return _out.path_join("report.md")


func _messages_path() -> String:
	return _out.path_join("messages.txt")


func _show(message: String) -> void:
	_text.text = message
	if not _result.visible:
		_result.popup_centered(Vector2i(Vector2(720, 480) * EditorInterface.get_editor_scale()))


func _show_files() -> void:
	OS.shell_show_in_file_manager(_out)
