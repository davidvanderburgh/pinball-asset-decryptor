# A mode in GDScript, the language of the game's own code. Every function is optional; delete the ones you do not need.
# The .mode file still sets its name, time, screen and sounds, and what starts it.
# Save, then press Try it. Check finds a mistake and says its line. To divide, write m.div(a, b): a 0 is safe in it.


# The mode has just started.
func start(m):
	m.my.jackpots = 0
	m.hud("HIT ANYTHING")


# A switch was hit while the mode runs. Return true to keep the form from scoring it.
func shot(m, sw):
	m.my.jackpots += 1
	m.score(1000 * m.my.jackpots)
	if m.my.jackpots == 10:
		m.award("TEN HITS", "MORE TIME")
		m.add_seconds(10)


# Ten times a second while the mode runs.
func tick(m):
	if m.total() >= 1000000:
		m.end()


# The mode is over: time ran out, the ball ended, or its own code ended it.
func end(m, why):
	m.log("%d hits, %d points (%s)" % [m.my.jackpots, m.total(), why])


# A switch was hit in a game while the mode is not running.
# func idle(m, sw):
# 	if sw == "name of a switch" and m.can_start():
# 		m.start()
