extends Control


func _ready() -> void:
	$Back.pressed.connect(func(): get_tree().change_scene_to_file("res://menu.tscn"))
