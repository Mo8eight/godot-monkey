extends Control
# Number keys choose a weapon.
# Planted fault: there are two weapons, but every number key is accepted.

var weapons := ["Sword", "Bow"]


func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed:
		if event.keycode >= KEY_1 and event.keycode <= KEY_9:
			$Weapon.text = weapons[event.keycode - KEY_1]
