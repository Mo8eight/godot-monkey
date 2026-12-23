extends Control
# Pick a target, attack it three times and it is gone.
# Planted fault: target still points at the enemy after that enemy was freed.

const Enemy := preload("res://enemy.gd")

var target


func _ready() -> void:
	$NextTarget.pressed.connect(_on_next_target)
	$Attack.pressed.connect(_on_attack)


func _on_next_target() -> void:
	if $Enemies.get_child_count() == 0:
		for i in 3:
			$Enemies.add_child(Enemy.new())
	target = $Enemies.get_child(0)
	$Attack.disabled = false
	$Status.text = "Target: %d hits left" % target.hp


func _on_attack() -> void:
	target.take_hit()
	$Status.text = "Target: %d hits left" % target.hp
