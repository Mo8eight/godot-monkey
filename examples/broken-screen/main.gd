extends Control
# The game starts and plays. Only the credits screen is broken.

var score := 0


func _ready() -> void:
	$Play.pressed.connect(_on_play)
	$Credits.pressed.connect(_on_credits)


func _on_play() -> void:
	score += 1
	$Score.text = "Score: %d" % score


func _on_credits() -> void:
	get_tree().change_scene_to_file("res://credits.tscn")
