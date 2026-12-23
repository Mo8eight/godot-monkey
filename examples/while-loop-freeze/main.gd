extends Control
# Two cards offer an upgrade each. They must never offer the same one.
# Planted fault: the loop in _deal() cannot end when only one upgrade is left.

var pool := ["Speed", "Armor", "Range", "Luck"]
var left := ""
var right := ""


func _ready() -> void:
	$TakeLeft.pressed.connect(func(): _take(left))
	$TakeRight.pressed.connect(func(): _take(right))
	_deal()


func _take(upgrade: String) -> void:
	pool.erase(upgrade)
	_deal()


func _deal() -> void:
	left = pool.pick_random()
	right = pool.pick_random()
	while left == right:
		right = pool.pick_random()
	$Offer.text = "%s or %s" % [left, right]
