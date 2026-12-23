extends Control
# Escape should pause the game and, pressed again, carry on.
# Planted fault: the pause also stops this script, so it never sees the second press.

var time := 0.0


func _process(delta: float) -> void:
	time += delta
	$Ball.position.x = 140.0 + 140.0 * sin(time * 2.0)


func _unhandled_input(event: InputEvent) -> void:
	if event.is_action_pressed("ui_cancel"):
		get_tree().paused = not get_tree().paused
		$Status.text = "Paused" if get_tree().paused else "Playing"
