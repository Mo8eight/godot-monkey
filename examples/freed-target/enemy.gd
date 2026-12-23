extends Node

var hp := 3


func take_hit() -> void:
	hp -= 1
	if hp <= 0:
		queue_free()
