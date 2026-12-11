extends SceneTree

const LOBBY = preload("res://mods/ninefold.sim/arena_lobby.tscn")

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	var lobby = LOBBY.instantiate()
	root.add_child(lobby)
	lobby._accept_health([200, {"foreground_ready": true, "foreground_state": "ready"}])
	if lobby._start.disabled:
		_fail("Ready host should allow starting a visible run")
		return

	lobby.focus_match("held-run", true)
	lobby._accept_event({
		"type": "run_finished", "run_id": "held-run", "status": "completed", "mode": "live",
	})
	lobby._accept_health([200, {"foreground_ready": false, "foreground_state": "resetting"}])
	if not lobby._start.disabled or not lobby._status.text.contains("重置中"):
		_fail("Completed record cleared the foreground reset gate")
		return

	lobby._accept_health([200, {
		"foreground_ready": false, "foreground_state": "faulted", "foreground_error": "reset failed",
	}])
	if not lobby._start.disabled or not lobby._status.text.contains("reset failed"):
		_fail("Faulted host should disable start and display the error")
		return

	lobby._accept_health([200, {"foreground_ready": true, "foreground_state": "ready"}])
	if lobby._start.disabled or not lobby._start.tooltip_text.is_empty():
		_fail("Ready host should reopen the gate and clear its reason")
		return
	if lobby._tabs[1].text != "系列模拟" or lobby._tournament_start.text != "启动系列模拟":
		_fail("Series simulation labels have not been applied")
		return
	lobby._algorithms.assign([
		{"id": "spire_iron", "display_name": "铁甲策略", "category": "spirenet", "character": "IRONCLAD", "kind": "algorithm"},
		{"id": "spire_silent", "display_name": "静默策略", "category": "spirenet", "character": "SILENT", "kind": "algorithm"},
		{"id": "iron_gpt", "display_name": "GPT", "category": "llm_bot", "character": "IRONCLAD", "model_family": "OpenAI", "kind": "algorithm"},
		{"id": "iron_claude", "display_name": "Claude", "category": "llm_bot", "character": "IRONCLAD", "model_family": "Claude", "kind": "algorithm"},
	])
	var single_picker: Dictionary = lobby._algorithm_pickers[lobby._agent]
	single_picker["category"].select(0)
	lobby._refresh_algorithm_picker(lobby._agent, "", true)
	if lobby._option_value(lobby._agent) != "spire_iron" or lobby._agent.item_count != 1:
		_fail("SpireNet picker should only expose the current role")
		return
	lobby._character.select(1)
	lobby._character.item_selected.emit(1)
	if lobby._option_value(lobby._agent) != "spire_silent":
		_fail("Changing the role should select its matching SpireNet model")
		return
	var series_picker: Dictionary = lobby._algorithm_pickers[lobby._series_algorithm]
	series_picker["category"].select(1)
	lobby._refresh_algorithm_picker(lobby._series_algorithm, "", true)
	lobby._select_value(series_picker["scope"], "family:OpenAI")
	lobby._refresh_algorithm_picker(lobby._series_algorithm)
	if lobby._option_value(lobby._series_algorithm) != "iron_gpt" or lobby._series_algorithm.item_count != 1:
		_fail("Family filtering should limit the series picker to matching rules bots")
		return
	lobby._add_role_entrants()
	if lobby._entrants.size() != 3:
		_fail("Bulk entry should include the available algorithms for the selected role")
		return
	lobby._leaderboard_row({"display_name": "GPT", "characters": ["IRONCLAD"], "model_family": "OpenAI", "win_rate": 0.75, "runs": 4}, 1)
	if lobby._stats_ladder.get_child_count() != 1:
		_fail("Leaderboard should create a row card")
		return
	lobby.queue_free()
	print("Arena lobby foreground gate passed")
	quit()

func _fail(reason: String) -> void:
	push_error(reason)
	quit(1)
