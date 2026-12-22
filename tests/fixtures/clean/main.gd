extends Control
# A game with nothing wrong in it. Used to check for false alarms.

var score := 0
var label: Label


func _ready() -> void:
	var box := VBoxContainer.new()
	box.position = Vector2(40, 80)
	box.size = Vector2(280, 300)
	add_child(box)
	label = Label.new()
	label.text = "Score: 0"
	box.add_child(label)
	var b := Button.new()
	b.text = "Play"
	b.custom_minimum_size = Vector2(280, 70)
	b.pressed.connect(func(): score += 1; label.text = "Score: %d" % score)
	box.add_child(b)
