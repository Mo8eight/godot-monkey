extends Control
# Planted fault: "nmaes" is a typing mistake, so this script does not compile.

var names := ["Ada", "Linus"]


func _ready() -> void:
	$Names.text = ", ".join(nmaes)
