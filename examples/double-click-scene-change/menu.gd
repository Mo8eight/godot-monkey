extends Control
# Start waits for a short fade and then opens the level.
# Planted fault: a second click during the fade makes a second change waiting.
# The first change takes this menu out of the tree, so get_tree() is null for the second.


func _ready() -> void:
	$Start.pressed.connect(_on_start)


func _on_start() -> void:
	$Status.text = "Loading ..."
	if $Fade.is_stopped():
		$Fade.start()
	await $Fade.timeout
	get_tree().change_scene_to_file("res://level.tscn")
