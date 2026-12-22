extends Control
# Tiny demo game for godot-monkey.
# Planted problem 1: the "Save" button calls a method on null (script error).
# Planted problem 2: the "Boss" button appears after 3 plays and never returns (freeze).

var score := 0
var label: Label
var boss: Button


func _ready() -> void:
	var box := VBoxContainer.new()
	box.position = Vector2(40, 80)
	box.size = Vector2(280, 400)
	add_child(box)
	label = Label.new()
	label.text = "Score: 0"
	box.add_child(label)
	box.add_child(_button("Play", _on_play))
	box.add_child(_button("Save", _on_save))
	box.add_child(_button("Reset", _on_reset))
	boss = _button("Boss", _on_boss)
	boss.visible = false
	box.add_child(boss)


func _button(text: String, cb: Callable) -> Button:
	var b := Button.new()
	b.text = text
	b.custom_minimum_size = Vector2(280, 70)
	b.pressed.connect(cb)
	return b


func _on_play() -> void:
	score += 1
	label.text = "Score: %d" % score
	boss.visible = score >= 3


func _on_reset() -> void:
	score = 0
	label.text = "Score: 0"
	boss.visible = false


func _on_save() -> void:
	var data = null
	data.write_file("save.dat")  # planted error: data is null


func _on_boss() -> void:
	while true:  # planted freeze
		pass


func _notification(what: int) -> void:
	if what == NOTIFICATION_WM_GO_BACK_REQUEST:
		_on_reset()
