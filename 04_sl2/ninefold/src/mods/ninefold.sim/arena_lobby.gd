extends Control

const REGULAR = preload("res://themes/fonts/zhs/noto_sans_mono_cjksc_regular_shared.tres")
const BOLD = preload("res://themes/fonts/zhs/source_han_serif_sc_bold_shared.tres")
const MEDIUM = preload("res://themes/fonts/zhs/source_han_serif_sc_medium_shared.tres")
const BACKGROUND = Color("#1b263b")
const PANEL = Color("#233148")
const SURFACE = Color("#2d3e59")
const HOVER = Color("#374b68")
const INSET = Color("#162033")
const BORDER = Color("#485e80")
const BORDER_STRONG = Color("#667e9f")
const INK = Color("#f1f5f9")
const SECONDARY = Color("#d4deeb")
const MUTED = Color("#b4c3d8")
const ACCENT = Color("#34d399")
const WARNING = Color("#fbbf24")
const SKY = Color("#38bdf8")
const DANGER = Color("#fda4af")
const PLAYERS = [Color("#2563eb"), Color("#9333ea"), Color("#f97316"), Color("#10b981")]
const PLAYER_TEXT = [Color("#bfdbfe"), Color("#e9d5ff"), Color("#fed7aa"), Color("#a7f3d0")]
const CHARACTERS = {
	"IRONCLAD": "铁甲战士", "SILENT": "静默猎手", "REGENT": "储君",
	"NECROBINDER": "亡灵契约师", "DEFECT": "故障机器人", "FOOL": "愚者",
}
const CATEGORIES = {"spirenet": "SpireNet 超级策略", "llm_bot": "大模型算法", "llm": "实时语言模型"}
const MODES = {"live": "嵌入观战", "headless": "后台运行", "replay": "轨迹回放"}
const STATUSES = {
	"starting": "启动中", "running": "运行中", "paused": "已暂停", "aborting": "结束中",
	"aborted": "已中止", "stopped": "已停止", "completed": "已完成",
	"failed": "失败", "drift": "回放漂移",
}
const OUTCOMES = {
	"defeat": "战败", "victory": "胜利", "abandoned": "已放弃",
}
const FORMATS = {"same_seed": "单种子对比", "multi_seed": "多种子批量模拟", "ascension_ladder": "进阶梯度模拟", "custom": "自定义系列"}
const ACTS = {"OVERGROWTH": "蔓生之境", "HIVE": "蜂巢", "GLORY": "荣光", "UNDERDOCKS": "地下港湾"}
const ROOMS = ["unassigned", "Monster", "Elite", "Boss", "Treasure", "Shop", "Event", "RestSite"]
const ROOM_LABELS = {"Unassigned": "未分配", "Monster": "战斗", "Elite": "精英", "Boss": "首领", "Treasure": "宝箱", "Shop": "商店", "Event": "事件", "RestSite": "休息处", "Ancient": "远古者", "Map": "地图"}
const WEIGHTS = {"win_points": 100.0, "boss_points": 20.0, "floor_points": 1.0, "hp_weight": 0.0, "speed_bonus": 0.0}
const FILTER_STATES = ["", "victory", "defeat", "stopped", "aborted", "failed", "drift"]
const SPEEDS = [1.0, 1.5, 2.0]
const ACTIVE = ["starting", "running", "paused", "aborting"]

var _url := OS.get_environment("SL2_ARENA_API_URL").trim_suffix("/")
var _embedded := OS.get_environment("NINEFOLD_PERSISTENT_HOST") == "1"
var _selected := ""
var _active := {}
var _settling := ""
var _peer: WebSocketPeer
var _ws_open := false
var _connection_generation := 0
var _tournaments_dirty := false
var _match_details := {}
var _loading_matches := {}
var _service_ok := false
var _foreground_ready := false
var _foreground_state := "unknown"
var _foreground_error := ""
var _health_retry := 0.0
var _health_polling := false
var _health_generation := 0
var _retry := 0.0
var _busy := false
var _refreshing := false
var _refresh_again := false
var _records := {}
var _items := {}
var _algorithms: Array[Dictionary] = [
	{"id": "llm", "display_name": "语言模型", "kind": "llm", "category": "llm", "model_family": "LLM", "color": "#c084fc"},
]
var _loading_algorithms := false
var _algorithm_catalog_loaded := false

var _seed: LineEdit
var _character: OptionButton
var _ascension: OptionButton
var _mode: OptionButton
var _agent_label: Label
var _agent: OptionButton
var _algorithm_pickers := {}
var _series_algorithm: OptionButton
var _catalog_algorithm: OptionButton
var _random_seed_count: SpinBox
var _speed: OptionButton
var _agent_fields: GridContainer
var _model: LineEdit
var _algorithm_params: LineEdit
var _companion: CheckBox
var _pack: OptionButton
var _portrait: TextureRect
var _provider: OptionButton
var _voice_id: OptionButton
var _voice_volume: HSlider
var _voice_volume_label: Label
var _voice_mode: OptionButton
var _fallback: CheckBox
var _preview_button: Button
var _preview_request: HTTPRequest
var _preview_player: AudioStreamPlayer
var _persona: OptionButton
var _system_prompt: LineEdit
var _personas: Array = []
var _llm_defaults := {}
var _persona_chosen := false
var _base_url: LineEdit
var _key: LineEdit
var _trace: LineEdit
var _trace_label: Label
var _gui_replay: CheckBox
var _takeover: CheckBox
var _start: Button
var _status: Label
var _status_dot: Panel
var _feedback: Label
var _tree: Tree
var _details: RichTextLabel
var _pause: Button
var _abort: Button
var _replay_headless: Button
var _replay_visible: Button
var _pages: Array[Control] = []
var _tabs: Array[Button] = []
var _pools: Array = []
var _presets: Array = []
var _seed_picker: OptionButton
var _seed_summary: Label
var _seed_timer: Timer
var _algorithm_description: Label
var _history_algorithm: OptionButton
var _history_seed: LineEdit
var _history_status: OptionButton
var _repeat: Button
var _catalog: VBoxContainer
var _catalog_feedback: Label
var _pool_picker: OptionButton
var _pool_name: LineEdit
var _pool_seeds: TextEdit
var _pool_save: Button
var _pool_copy: Button
var _pool_delete: Button
var _pool_busy := false
var _format: OptionButton
var _preset_picker: OptionButton
var _preset_name: LineEdit
var _preset_save: Button
var _preset_delete: Button
var _tournament_seed: LineEdit
var _tournament_pool: OptionButton
var _tournament_seeds: TextEdit
var _tournament_character: OptionButton
var _tournament_characters: LineEdit
var _tournament_ascension: OptionButton
var _tournament_levels: LineEdit
var _tournament_act: OptionButton
var _tournament_start_room: OptionButton
var _tournament_concurrency: SpinBox
var _scoring: OptionButton
var _weight_fields := {}
var _weight_grid: GridContainer
var _entrant_list: VBoxContainer
var _entrants: Array[Dictionary] = []
var _progress: ProgressBar
var _progress_text: Label
var _matches: Tree
var _selected_entrant := ""
var _tournament_limit: LineEdit
var _tournament_timeout: LineEdit
var _tournament_list: ItemList
var _participant_list: Tree
var _chip_styles := {}
var _tournament_report: RichTextLabel
var _tournament_feedback: Label
var _tournament_cancel: Button
var _tournament_start: Button
var _tournament_replay: Array[Button] = []
var _tournaments := {}
var _selected_tournament := ""
var _selected_participant := ""
var _tournament_busy := false
var _stats_character: OptionButton
var _stats_ascension: OptionButton
var _stats_pool: OptionButton
var _stats_source: OptionButton
var _stats_overview: Label
var _stats_ladder: VBoxContainer
var _stats_category: OptionButton
var _stats_family: OptionButton
var _stats_sort: OptionButton
var _stats_total: Label
var _series_win_rate: ProgressBar
var _stats_seeds: RichTextLabel
var _stats_highlights: ItemList
var _stats_reason: Label
var _stats_feedback: Label
var _stats_generation := 0
var _stats_snapshot := ""
var _stats_query := ""
var _stats_highlight_rows: Array[Dictionary] = []

func _ready() -> void:
	if not _embedded:
		hide()
		set_process(false)
		return
	theme = _lobby_theme()
	_build()
	_show_details()
	if _url.is_empty():
		_feedback.text = "请通过 Python 桌面入口启动大厅。"

func _load_algorithms(refresh := false) -> void:
	if _loading_algorithms:
		return
	_loading_algorithms = true
	var response := await _request("/api/algorithms/refresh" if refresh else "/api/algorithms")
	_loading_algorithms = false
	if response[0] != 200 or not response[1] is Array:
		_catalog_feedback.text = _error_message(response)
		return
	var entries: Array[Dictionary] = []
	entries.assign(response[1])
	if entries.is_empty():
		return
	var selected_id: String = _selected_algorithm(_agent).get("id", "")
	var filter_id := _option_value(_history_algorithm)
	_algorithms = entries
	if not _algorithm_catalog_loaded:
		var picker: Dictionary = _algorithm_pickers[_agent]
		var prefer_llm := (
			not str(_llm_defaults.get("model", "")).is_empty()
			and not str(_llm_defaults.get("base_url", "")).is_empty()
			and bool(_llm_defaults.get("has_api_key", false))
		)
		picker["category"].select(CATEGORIES.keys().find("llm" if prefer_llm else "llm_bot"))
		selected_id = "llm" if prefer_llm else ""
		_algorithm_catalog_loaded = true
	_fill_stats_families()
	_refresh_algorithm_picker(_agent, selected_id, true)
	_refresh_algorithm_picker(_history_algorithm, filter_id, true)
	_refresh_algorithm_picker(_series_algorithm, "", true)
	_refresh_algorithm_picker(_catalog_algorithm, "", true)
	var catalog_ids := {}
	for algorithm in entries:
		catalog_ids[algorithm["id"]] = true
	for entrant in _entrants.duplicate():
		if not catalog_ids.has(entrant["algorithm_id"]):
			_entrants.erase(entrant)
			entrant["card"].queue_free()
	_render_algorithm_catalog()
	_update_form()
	_filter_history()
	if refresh:
		_catalog_feedback.text = "算法库已刷新"

func _algorithm_picker(parent: Control, role: OptionButton, allow_all: bool, changed: Callable, horizontal := false) -> OptionButton:
	var group: BoxContainer = HBoxContainer.new() if horizontal else VBoxContainer.new()
	group.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	group.add_theme_constant_override("separation", 8 if horizontal else 6)
	parent.add_child(group)
	var category := _options(group, (["全部大类"] if allow_all else []) + CATEGORIES.values())
	if not allow_all and not _algorithm_catalog_loaded and role == _character:
		category.select(CATEGORIES.keys().find("llm"))
	var scope := _options(group, [])
	var choices := _options(group, [])
	_algorithm_pickers[choices] = {"category": category, "scope": scope, "role": role, "all": allow_all}
	category.item_selected.connect(func(_index):
		_refresh_algorithm_picker(choices, "", true)
		changed.call()
	)
	scope.item_selected.connect(func(_index):
		_refresh_algorithm_picker(choices)
		changed.call()
	)
	choices.item_selected.connect(func(_index): changed.call())
	if role:
		role.item_selected.connect(func(_index):
			_refresh_algorithm_picker(choices, "", true)
			changed.call()
		)
	_refresh_algorithm_picker(choices, "", true)
	return choices

func _refresh_algorithm_picker(options: OptionButton, selected_id := "", reset_scope := false) -> void:
	var picker: Dictionary = _algorithm_pickers[options]
	var category: OptionButton = picker["category"]
	var scope: OptionButton = picker["scope"]
	var role: OptionButton = picker["role"]
	var role_id: String = CHARACTERS.keys()[role.selected] if role else ""
	if not selected_id.is_empty():
		for algorithm in _algorithms:
			if algorithm["id"] == selected_id:
				var index := CATEGORIES.keys().find(algorithm.get("category"))
				if index >= 0:
					category.select(index + int(picker["all"]))
				break
	var category_index := category.selected - int(picker["all"])
	var category_id: String = CATEGORIES.keys()[category_index] if category_index >= 0 else ""
	if reset_scope:
		var previous_scope := _option_value(scope)
		scope.clear()
		scope.add_item(CHARACTERS.get(role_id, "全部角色与家族"))
		scope.set_item_metadata(0, "")
		if not role and category_id in ["llm_bot", "spirenet"]:
			for character in CHARACTERS:
				scope.add_item(CHARACTERS[character])
				scope.set_item_metadata(scope.item_count - 1, "role:" + character)
		if category_id == "llm_bot":
			var families := {}
			for algorithm in _algorithms:
				if algorithm.get("category") == category_id and (not role or algorithm.get("character") == role_id):
					families[algorithm.get("model_family", "")] = true
			for family in families:
				scope.add_item(family)
				scope.set_item_metadata(scope.item_count - 1, "family:" + family)
		scope.select(0)
		_select_value(scope, previous_scope)
	if not selected_id.is_empty() and not role and _option_value(scope).is_empty():
		for algorithm in _algorithms:
			if algorithm["id"] == selected_id and algorithm.get("character") != null:
				_select_value(scope, "role:" + str(algorithm["character"]))
				break
	scope.visible = category_id in ["llm_bot", "spirenet"] and (scope.item_count > 1 or role != null)
	options.clear()
	if picker["all"]:
		options.add_item("符合条件的全部算法")
		options.set_item_metadata(0, "")
	var filter := _option_value(scope) if scope.visible else ""
	for algorithm in _algorithms:
		if category_id.is_empty() or algorithm.get("category") != category_id or (category_id == "llm_bot" and not role and filter.is_empty()):
			continue
		var character = algorithm.get("character")
		if role and character != null and character != role_id:
			continue
		if not _matches_algorithm_scope(algorithm, filter):
			continue
		options.add_item(algorithm["display_name"])
		options.set_item_metadata(options.item_count - 1, algorithm["id"])
		options.set_item_disabled(options.item_count - 1, role != null and not algorithm.get("available", true))
		options.get_popup().set_item_tooltip(options.item_count - 1, algorithm.get("description", ""))
	if options.item_count:
		options.select(0)
		_select_value(options, selected_id)
	else:
		options.add_item("暂无可选算法")
		options.set_item_metadata(0, "")
		options.select(0)
	options.disabled = options.item_count == 1

func _matches_algorithm_scope(algorithm: Dictionary, filter: String) -> bool:
	if filter.begins_with("role:"):
		return algorithm.get("character") == filter.substr(5)
	if filter.begins_with("family:"):
		return algorithm.get("model_family") == filter.substr(7)
	return true

func _selected_algorithm(options: OptionButton) -> Dictionary:
	var id := _option_value(options)
	for algorithm in _algorithms:
		if algorithm["id"] == id:
			return algorithm
	return {}

func _foreground_blocked() -> bool:
	return not _foreground_ready or not _settling.is_empty()

func _foreground_reason() -> String:
	if _foreground_state == "faulted":
		return "前台宿主故障" if _foreground_error.is_empty() else "前台宿主故障 · " + _foreground_error
	if _foreground_state == "resetting" or not _settling.is_empty():
		return "前台宿主重置中"
	if _foreground_state == "starting":
		return "前台宿主启动中"
	return "前台宿主暂不可用"

func _process(delta: float) -> void:
	if _url.is_empty():
		return
	_health_retry -= delta
	if _health_retry <= 0.0 and not _health_polling:
		_health_retry = 1.0
		_poll_health()
	if _peer == null:
		_retry -= delta
		if _retry > 0.0:
			return
		_peer = WebSocketPeer.new()
		_peer.inbound_buffer_size = 1048576
		var ws_url := _url.replace("http://", "ws://").replace("https://", "wss://")
		if _peer.connect_to_url(ws_url + "/ws/hud?tournaments=1") != OK:
			_disconnected()
			return
	_peer.poll()
	match _peer.get_ready_state():
		WebSocketPeer.STATE_OPEN:
			if not _ws_open:
				_ws_open = true
				_connection_status()
				_sync()
			while _peer.get_available_packet_count() > 0:
				var event = JSON.parse_string(_peer.get_packet().get_string_from_utf8())
				if event is Dictionary:
					_accept_event(event)
			if _tournaments_dirty:
				_tournaments_dirty = false
				_render_tournaments()
		WebSocketPeer.STATE_CLOSED:
			_disconnected()

func _close() -> void:
	if _peer != null:
		_peer.close()
	get_window().close_requested.emit()

func focus_match(run_id: String, settling: bool) -> void:
	if settling:
		_settling = run_id
		_health_generation += 1
		_health_retry = 0.0
	if not run_id.is_empty():
		_selected = run_id
		_history_algorithm.select(0)
		_history_status.select(0)
		_history_seed.clear()
		_filter_history()
		_show_page(0)
		if _items.has(run_id):
			_items[run_id].select(0)
	_connection_status()
	_show_details()
	if not _url.is_empty():
		_refresh()

func abort_match(run_id: String) -> void:
	var response := await _request("/api/runs/" + run_id + "/control", HTTPClient.METHOD_POST, {"action": "abort"})
	if _settling == run_id and response[0] not in [200, 409]:
		_feedback.text = _error_message(response)

func _disconnected() -> void:
	_peer = null
	_retry = 1.0
	_ws_open = false
	_connection_generation += 1
	_connection_status()

func _connection_status() -> void:
	var color := ACCENT if _ws_open and not _foreground_blocked() else WARNING if _service_ok else MUTED
	_status.text = "服务在线" if _ws_open else "实时重连中" if _service_ok else "服务连接中"
	if _service_ok and _foreground_blocked():
		_status.text = _foreground_reason()
	_status.add_theme_color_override("font_color", color)
	_status_dot.add_theme_stylebox_override("panel", _box(color, color, 8, 0, 0))
	_update_form()
	_update_tournament_buttons()
	_update_run_replay_buttons()

func _request(path: String, method := HTTPClient.METHOD_GET, body := {}) -> Array:
	var request := HTTPRequest.new()
	request.timeout = 8
	add_child(request)
	var has_body := method in [HTTPClient.METHOD_POST, HTTPClient.METHOD_PUT]
	var headers := PackedStringArray(["Content-Type: application/json"]) if has_body else PackedStringArray()
	var payload := JSON.stringify(body) if has_body else ""
	var result := request.request(_url + path, headers, method, payload)
	if result != OK:
		request.queue_free()
		return [0, null]
	var response: Array = await request.request_completed
	request.queue_free()
	if response[0] != HTTPRequest.RESULT_SUCCESS:
		return [0, null]
	return [response[1], null if response[3].is_empty() else JSON.parse_string(response[3].get_string_from_utf8())]

func _fill_personas(options: OptionButton, selected: String) -> void:
	options.clear()
	options.add_item("使用服务默认人设")
	for persona in _personas:
		options.add_item(persona["name"])
		options.set_item_metadata(options.item_count - 1, persona["id"])
		options.get_popup().set_item_tooltip(options.item_count - 1, persona["description"])
	if not selected.is_empty() and not _personas.any(func(item): return item["id"] == selected):
		options.add_item(selected)
		options.set_item_metadata(options.item_count - 1, selected)
	_select_value(options, selected)

func _load_personas() -> void:
	var response := await _request("/api/llm/personas")
	if response[0] != 200 or not response[1] is Array:
		return
	_personas = response[1]
	_fill_personas(_persona, _option_value(_persona))
	for entry in _entrants:
		if entry["llm"]:
			var options: OptionButton = entry["persona"]
			_fill_personas(options, _option_value(options))

func _apply_persona(agent: Dictionary, options: OptionButton, prompt: LineEdit) -> void:
	var selected := _option_value(options)
	if not selected.is_empty():
		agent["persona"] = selected
	if not prompt.text.strip_edges().is_empty():
		agent["system_prompt"] = prompt.text

func _load_llm_defaults() -> void:
	var response := await _request("/api/llm/defaults")
	if response[0] != 200 or not response[1] is Dictionary:
		return
	_llm_defaults = response[1]
	var default_model := str(_llm_defaults.get("model", "")).strip_edges()
	var default_url := str(_llm_defaults.get("base_url", "")).strip_edges()
	var default_persona := str(_llm_defaults.get("persona", "")).strip_edges()
	if _model.text.strip_edges().is_empty() and not default_model.is_empty():
		_model.text = default_model
	if _base_url.text.strip_edges().is_empty() and not default_url.is_empty():
		_base_url.text = default_url
	if bool(_llm_defaults.get("has_api_key", false)):
		_key.placeholder_text = "已加载本机 API Key（留空直接使用）"
	if not _persona_chosen and not default_persona.is_empty():
		_fill_personas(_persona, default_persona)

func _sync() -> void:
	var generation := _connection_generation
	var response := await _request("/api/health")
	if generation != _connection_generation:
		return
	if response[0] != 200 or not response[1] is Dictionary:
		return
	var active_id = response[1].get("active_run_id")
	await _load_personas()
	await _load_llm_defaults()
	await _load_companions()
	await _load_algorithms()
	await _load_pools()
	await _load_presets()
	_queue_seed_summary()
	await _refresh()
	await _refresh_tournaments()
	for id in [_selected] if _selected == active_id else [active_id, _selected]:
		if id is String and not id.is_empty():
			var detail := await _request("/api/runs/" + id)
			if detail[0] == 200:
				_store(detail[1])

func _poll_health() -> void:
	_health_polling = true
	var generation := _health_generation
	var response := await _request("/api/health")
	_health_polling = false
	if generation == _health_generation:
		_accept_health(response)

func _accept_health(response: Array) -> void:
	_service_ok = response[0] == 200 and response[1] is Dictionary
	if _service_ok:
		var health: Dictionary = response[1]
		_foreground_ready = health.get("foreground_ready") == true
		_foreground_state = str(health.get("foreground_state", "unknown"))
		var error = health.get("foreground_error")
		_foreground_error = str(error) if error != null else ""
		if _foreground_ready and health.get("active_run_id") != _settling:
			_settling = ""
	else:
		_foreground_ready = false
		_foreground_state = "unavailable"
		_foreground_error = ""
	_connection_status()

func _refresh() -> void:
	if _refreshing:
		_refresh_again = true
		return
	_refreshing = true
	var response := await _request("/api/runs")
	_refreshing = false
	if response[0] == 200:
		for record in response[1]:
			_store(record, false)
		if _selected.is_empty() and not _records.is_empty():
			_selected = _records.keys().back()
		if _items.has(_selected):
			_items[_selected].select(0)
		_show_details()
	if _refresh_again:
		_refresh_again = false
		_refresh.call_deferred()

func _accept_event(event: Dictionary) -> void:
	var tournament_id: String = event.get("tournament_id", "")
	if not tournament_id.is_empty():
		if event.get("type") == "tournament_update":
			_store_tournament(event, false)
			_tournaments_dirty = true
		elif event.get("type") == "run_finished":
			if event.get("seed") == _seed.text.strip_edges():
				_queue_seed_summary()
		return
	var id := str(event.get("run_id", ""))
	if id.is_empty():
		return
	match event.get("type", ""):
		"run_meta", "run_finished":
			_store(event)
			if event["type"] == "run_finished" and event.get("seed") == _seed.text.strip_edges():
				_queue_seed_summary()
		"state_snapshot":
			if _records.has(id):
				_store({"run_id": id, "state": event["state"], "revision": event.get("revision", 0)})

func _store(change: Dictionary, render := true) -> void:
	var id: String = change["run_id"]
	if not _records.has(id):
		_records[id] = {}
	var record: Dictionary = _records[id]
	if int(change.get("revision", 0)) < int(record.get("revision", 0)):
		return
	if record.has("finished_at") and change.get("status", "") in ACTIVE:
		return
	record.merge(change, true)
	if record.get("status", "") in ACTIVE:
		_active[id] = _visible_run(record)
	else:
		_active.erase(id)
	if not _items.has(id):
		var new_item := _tree.create_item(_tree.get_root(), 0)
		new_item.set_metadata(0, id)
		_items[id] = new_item
	var item: TreeItem = _items[id]
	var fields := [
		record.get("seed", "—"),
		record.get("algorithm_name", record.get("agent", "—")),
		_character_name(record),
		"A%d" % int(record.get("ascension", 0)),
		_mode_name(record),
		_floor(record),
		_result(record),
		_time(record).left(16),
	]
	for column in range(fields.size()):
		var value := str(fields[column])
		if item.get_text(column) != value:
			item.set_text(column, value)
	item.set_custom_color(1, Color.from_string(record.get("color", ""), INK))
	item.set_custom_color(6, _status_color(str(record.get("status", ""))))
	item.visible = _history_includes(record)
	if render:
		_show_details()

func _character_name(record: Dictionary) -> String:
	var key: String = record.get("character", "")
	return CHARACTERS.get(key, key)

func _mode_name(record: Dictionary) -> String:
	if record.get("replay_gui", false):
		return "可视回放"
	return MODES.get(record.get("mode"), "—")

func _floor(record: Dictionary) -> String:
	var terminal: Dictionary = record.get("terminal") if record.get("terminal") is Dictionary else {}
	var state: Dictionary = record.get("state", {})
	var floor_value = terminal.get("totalFloor", state.get("totalFloor", record.get("floor")))
	if floor_value == null:
		floor_value = record.get("floor")
	return "—" if floor_value == null else str(int(floor_value))

func _result(record: Dictionary) -> String:
	var status: String = record.get("status", "")
	var outcome = (record["terminal"] if record.get("terminal") is Dictionary else {}).get("outcome")
	if outcome != null and status == "completed":
		return OUTCOMES.get(outcome, outcome)
	return STATUSES.get(status, status)

func _time(record: Dictionary) -> String:
	var value: String = record.get("finished_at", record.get("started_at", "—"))
	return value.replace("T", " ").left(19)

func _selected_record() -> Dictionary:
	return _records.get(_selected, {}) if _items.has(_selected) and _items[_selected].visible else {}

func _update_run_replay_buttons() -> void:
	var record := _selected_record()
	var trace: String = str(record.get("trace_path") if record.get("trace_path") != null else "")
	var replayable: bool = not trace.is_empty() and record.get("replayable", false)
	_replay_headless.disabled = not replayable or _busy or _active.values().has(false) or not _service_ok
	_replay_visible.disabled = not replayable or _busy or _active.values().has(true) or _foreground_blocked() or not _service_ok

func _show_details() -> void:
	var record := _selected_record()
	_repeat.disabled = record.is_empty() or not record.get("seed") is String or record["seed"].is_empty()
	var trace: String = str(record.get("trace_path") if record.get("trace_path") != null else "")
	_update_run_replay_buttons()
	_update_tournament_buttons()
	var status: String = record.get("status", "")
	_pause.disabled = not _active.has(_selected) or status not in ["running", "paused"]
	_pause.text = "继续" if status == "paused" else "暂停"
	_abort.disabled = record.is_empty() or not _active.has(_selected) or status == "aborting"
	_update_form()
	var report := "选择对局查看战报。"
	if not record.is_empty():
		var state: Dictionary = record.get("state", {})
		var room: String = ROOM_LABELS.get(state.get("roomType", ""), "")
		var algorithm_name: String = record.get("algorithm_name", record.get("agent", "—"))
		var model = record.get("model")
		var agent := algorithm_name if model == null else "%s · %s" % [algorithm_name, model]
		var result := _result(record)
		var outcome = (record["terminal"] if record.get("terminal") is Dictionary else {}).get("outcome")
		if outcome != null and status != "completed":
			result += "  /  " + OUTCOMES.get(outcome, outcome)
		var mode_details := "%s  ·  %s  ·  %.1f×" % [_mode_name(record), agent, record.get("speed", 1.0)]
		report = "%s  ·  %s  ·  A%d     %s\n%s     第 %s 层     %s\n对局 %s\n轨迹 %s" % [
			record.get("seed", "—"), _character_name(record), int(record.get("ascension", 0)),
			result, mode_details, _floor(record), _time(record) + " UTC",
			_selected, trace if not trace.is_empty() else "—",
		]
		if status in ACTIVE and not room.is_empty():
			report += "\n房间 %s  ·  决策 %d" % [room, int(state.get("decisionSeq", 0))]
		if record.has("error"):
			report += "\n" + str(record["error"])
		if record.has("history_error"):
			report += "\n历史落盘失败 " + str(record["history_error"])
	if _details.text != report:
		_details.text = report

func _update_form() -> void:
	var replay := _mode.selected == 2
	_trace.visible = replay
	_trace_label.visible = replay
	_gui_replay.visible = replay
	_agent_label.visible = not replay
	_agent.get_parent().visible = not replay
	_character.disabled = replay
	_ascension.disabled = replay
	_seed.editable = not replay
	_seed_picker.disabled = replay
	var selected := _selected_algorithm(_agent)
	_algorithm_description.text = str(selected.get("description", ""))
	_agent.add_theme_color_override("font_color", Color.from_string(selected.get("color", ""), INK))
	_agent_fields.visible = not replay and selected.get("kind") == "llm"
	var defaults: Dictionary = selected.get("default_params", {})
	_algorithm_params.visible = not replay and selected.get("kind") != "llm" and not defaults.is_empty()
	_algorithm_params.placeholder_text = JSON.stringify(defaults)

	_takeover.disabled = _mode.selected != 0
	if _takeover.disabled:
		_takeover.set_pressed_no_signal(false)
	var visible_match := _mode.selected == 0 or (replay and _gui_replay.button_pressed)
	_start.disabled = (not replay and (selected.is_empty() or not selected.get("available", true))) or _busy or not _service_ok or _active.values().has(visible_match) or (visible_match and _foreground_blocked())
	_start.tooltip_text = _foreground_reason() if visible_match and _foreground_blocked() else ""

func _visible_run(record: Dictionary) -> bool:
	return record.get("mode") == "live" or record.get("replay_gui", false)

func _load_companions() -> void:
	var response := await _request("/api/companion/packs")
	if response[0] != 200 or not response[1] is Array:
		return
	var selected := _option_value(_pack)
	_pack.clear()
	for id in response[1]:
		_pack.add_item("鲸鱼娘" if id == "whale_musume" else str(id))
		_pack.set_item_metadata(_pack.item_count - 1, id)
	_select_value(_pack, selected)
	_load_portrait()

func _load_portrait() -> void:
	var id := _option_value(_pack)
	if id.is_empty():
		return
	var request := HTTPRequest.new()
	request.body_size_limit = 4194304
	request.timeout = 4
	add_child(request)
	if request.request(_url + "/api/companion/packs/" + id.uri_encode() + "/portrait") == OK:
		var result: Array = await request.request_completed
		if result[0] == HTTPRequest.RESULT_SUCCESS and result[1] == 200 and id == _option_value(_pack):
			var image := Image.new()
			if image.load_png_from_buffer(result[3]) == OK:
				_portrait.texture = ImageTexture.create_from_image(image)
	request.queue_free()

func _companion_config() -> Dictionary:
	var config := {"enabled": _companion.button_pressed and _mode.selected == 0 and _agent_fields.visible, "pack_id":_option_value(_pack), "voice_provider":["off","doubao_tts","whale_voice"][_provider.selected], "voice_mode":["key","every"][_voice_mode.selected], "muted":_provider.selected == 0, "allow_fallback":_fallback.button_pressed}
	var selected_voice := _option_value(_voice_id)
	if not selected_voice.is_empty():
		config["voice_id"] = selected_voice
	return config

func _stop_preview() -> void:
	if is_instance_valid(_preview_request):
		_preview_request.cancel_request()
		_preview_request.queue_free()
	_preview_request = null
	_preview_player.stop()
	_preview_player.stream = null
	_preview_button.text = "试听吐槽"

func _companion_settings_path() -> String:
	return OS.get_executable_path().get_base_dir().path_join("../../../data/companion_zoom.cfg").simplify_path()

func _volume_percent_to_db(percent: float) -> float:
	if percent <= 0.0:
		return -80.0
	if percent <= 100.0:
		return linear_to_db(percent / 100.0)
	return clampf((percent - 100.0) / 200.0 * 18.0, 0.0, 18.0)

func _load_voice_volume() -> void:
	var percent := 180.0
	var cfg := ConfigFile.new()
	if cfg.load(_companion_settings_path()) == OK:
		percent = float(cfg.get_value("audio", "volume_percent", 180.0))
	percent = clampf(roundf(percent), 0.0, 300.0)
	if is_instance_valid(_voice_volume):
		_voice_volume.set_value_no_signal(percent)
	if is_instance_valid(_voice_volume_label):
		_voice_volume_label.text = "%d%%" % int(percent)
	if is_instance_valid(_preview_player):
		_preview_player.volume_db = _volume_percent_to_db(percent)

func _save_voice_volume(percent: float) -> void:
	var clamped := clampf(roundf(percent), 0.0, 300.0)
	if is_instance_valid(_voice_volume_label):
		_voice_volume_label.text = "%d%%" % int(clamped)
	if is_instance_valid(_preview_player):
		_preview_player.volume_db = _volume_percent_to_db(clamped)
	var cfg := ConfigFile.new()
	var path := _companion_settings_path()
	cfg.load(path)
	cfg.set_value("audio", "volume_percent", clamped)
	cfg.save(path)

func _preview_voice() -> void:
	_load_voice_volume()
	if is_instance_valid(_preview_request) or _preview_player.playing:
		_stop_preview()
		return
	var request := HTTPRequest.new()
	_preview_request = request
	request.timeout = 32
	request.body_size_limit = 4194304
	add_child(request)
	_preview_button.text = "取消试听"
	request.request_completed.connect(func(result, code, _headers, body):
		if request != _preview_request:
			return
		_stop_preview()
		if result == HTTPRequest.RESULT_SUCCESS and code == 200:
			_preview_player.stream = AudioStreamWAV.load_from_buffer(body)
			_preview_player.play()
			_preview_button.text = "停止试听"
		else:
			_feedback.text = "试听失败，请检查语音后端。"
	)
	if request.request(_url + "/api/companion/preview", ["Content-Type: application/json"], HTTPClient.METHOD_POST, JSON.stringify(_companion_config())) != OK:
		_stop_preview()

func _submit() -> void:
	_stop_preview()
	if _mode.selected == 2:
		_replay(_trace.text.strip_edges(), _gui_replay.button_pressed)
		return
	var selected := _selected_algorithm(_agent)
	var agent := {"type": "llm" if selected.get("kind") == "llm" else "algorithm", "algorithm_id": selected["id"]}
	if selected.get("kind") == "llm":
		_apply_persona(agent, _persona, _system_prompt)
		var parameters := {"model": _model.text.strip_edges(), "base_url": _base_url.text.strip_edges(), "api_key": _key.text}
		for field in parameters:
			var text: String = parameters[field]
			if not text.is_empty():
				agent[field] = text
	elif _algorithm_params.visible and not _algorithm_params.text.strip_edges().is_empty():
		var params = JSON.parse_string(_algorithm_params.text)
		if not params is Dictionary:
			_feedback.text = "算法参数必须是 JSON 对象。"
			return
		agent["params"] = params
	_key.clear()
	_start_run({

		"mode": MODES.keys()[_mode.selected],
		"seed": _seed.text.strip_edges(),
		"character": CHARACTERS.keys()[_character.selected],
		"ascension": _ascension.selected,
		"agent_config": agent,
		"companion_config": _companion_config(),
		"speed": SPEEDS[_speed.selected],
		"allow_human_takeover": _takeover.button_pressed,
		"start_paused": _mode.selected == 0,
		"hold_on_end": _mode.selected == 0,
	})

func _replay(trace: String, gui: bool) -> void:
	if trace.is_empty():
		_feedback.text = "请输入轨迹文件路径。"
		return
	_start_run({
		"trace_path": trace, "replay_gui": gui,
		"speed": SPEEDS[_speed.selected],
		"start_paused": gui, "hold_on_end": gui,
	}, "/api/replays")

func _error_message(response: Array) -> String:
	if response[1] is Dictionary and response[1].get("detail") is String:
		return response[1]["detail"]
	if response[1] is Dictionary and response[1].get("detail") is Array:
		return str(response[1]["detail"][0].get("msg", "参数无效"))
	return "请求失败，请检查本机服务。"

func _start_run(body: Dictionary, path := "/api/runs") -> void:
	if (body.get("mode") == "live" or body.get("replay_gui", false)) and _foreground_blocked():
		_feedback.text = _foreground_reason()
		_stats_feedback.text = _foreground_reason()
		return
	_busy = true
	_feedback.text = "正在提交"
	_show_details()
	var response := await _request(path, HTTPClient.METHOD_POST, body)
	_busy = false
	if response[0] != 201:
		_feedback.text = _error_message(response)
		_tournament_feedback.text = _feedback.text
		_show_details()
		return
	_selected = response[1]["run_id"]
	_feedback.text = "对局已提交"
	if not _records.has(_selected):
		_store(response[1])
	_items[_selected].select(0)
	_show_details()

func _control(action: String) -> void:
	var response := await _request("/api/runs/" + _selected + "/control", HTTPClient.METHOD_POST, {"action": action})
	if response[0] == 200:
		_feedback.text = ""
	else:
		_feedback.text = _error_message(response)

func _build() -> void:
	var margins: MarginContainer = $Margins
	var content := VBoxContainer.new()
	content.add_theme_constant_override("separation", 16)
	margins.add_child(content)

	var bar := PanelContainer.new()
	bar.add_theme_stylebox_override("panel", _box(PANEL, BORDER, 10, 18, 12))
	content.add_child(bar)
	var header := HBoxContainer.new()
	bar.add_child(header)

	var brand := HBoxContainer.new()
	brand.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	header.add_child(brand)
	_dot(brand, ACCENT)
	_label(brand, "杀戮尖塔2模拟 · AI 爬塔竞技场", 28, INK, BOLD)
	var tabs := HBoxContainer.new()
	header.add_child(tabs)
	for caption in ["单局观战", "系列模拟", "数据统计", "算法与种子池"]:
		var tab := _button(tabs, caption, _show_page.bind(_tabs.size()))
		tab.toggle_mode = true
		tab.custom_minimum_size.x = 144
		tab.add_theme_stylebox_override("normal", _box(BACKGROUND, BORDER, 25))
		tab.add_theme_stylebox_override("hover", _box(HOVER, BORDER_STRONG, 25))
		tab.add_theme_stylebox_override("pressed", _box(Color("#244b50"), ACCENT, 25))
		_tabs.append(tab)

	var tools := HBoxContainer.new()
	tools.alignment = BoxContainer.ALIGNMENT_END
	tools.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	header.add_child(tools)
	_status_dot = _dot(tools, MUTED)
	_status = _label(tools, "服务连接中", 17, MUTED, MEDIUM)
	_button(tools, "退出", _close, "danger")

	for index in _tabs.size():
		var columns := HBoxContainer.new()
		columns.add_theme_constant_override("separation", 22)
		columns.size_flags_vertical = Control.SIZE_EXPAND_FILL
		content.add_child(columns)
		_pages.append(columns)
	_build_form(_card(_pages[0], 580))
	_build_history(_card(_pages[0], 0))
	_build_tournament_form(_card(_pages[1], 695))
	_build_tournament_history(_card(_pages[1], 0))
	var stats := _card(_pages[2], 0)
	_build_analytics(stats)
	_build_catalog()
	_show_page(0)
	_render_algorithm_catalog()

func _show_page(index: int) -> void:
	for page in _pages.size():
		_pages[page].visible = page == index
		_tabs[page].set_pressed_no_signal(page == index)
	if index == 2:
		_refresh_analytics()

func _option_value(options: OptionButton) -> String:
	if options.selected < 0:
		return ""
	var value = options.get_selected_metadata()
	return "" if value == null else str(value)

func _select_value(options: OptionButton, value: String) -> void:
	options.select(0)
	for index in options.item_count:
		if options.get_item_metadata(index) == value:
			options.select(index)
			return

func _values(text: String) -> Array[String]:
	var result: Array[String] = []
	for part in text.replace("，", ",").replace("\n", ",").split(",", false):
		var value := part.strip_edges()
		if not value.is_empty():
			result.append(value)
	return result

func _grid(parent: Control, columns: int) -> GridContainer:
	var grid := GridContainer.new()
	grid.columns = columns
	grid.add_theme_constant_override("h_separation", 10)
	grid.add_theme_constant_override("v_separation", 7)
	parent.add_child(grid)
	return grid

func _scroll_column(parent: Control) -> VBoxContainer:
	var scroll := ScrollContainer.new()
	scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	parent.add_child(scroll)
	var column := VBoxContainer.new()
	column.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	column.add_theme_constant_override("separation", 9)
	scroll.add_child(column)
	return column

func _multiline(parent: Control, hint: String, height := 75) -> TextEdit:
	var field := TextEdit.new()
	field.placeholder_text = hint
	field.custom_minimum_size.y = height
	field.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	parent.add_child(field)
	return field

func _build_tournament_form(panel: VBoxContainer) -> void:
	_label(panel, "系列模拟配置", 28, INK, BOLD)
	var column := _scroll_column(panel)
	var preset_row := HBoxContainer.new()
	column.add_child(preset_row)
	_preset_picker = _options(preset_row, ["系列模拟预设"])
	_preset_picker.item_selected.connect(_load_selected_preset)
	_preset_delete = _button(preset_row, "删除预设", _delete_preset)
	var name_row := HBoxContainer.new()
	column.add_child(name_row)
	_preset_name = _line(name_row, "新预设名称")
	_preset_save = _button(name_row, "保存当前配置", _save_preset)
	var fields := _grid(column, 2)
	_label(fields, "模拟方式")
	_format = _options(fields, FORMATS.values())
	_format.select(1)
	_label(fields, "单种子")
	_tournament_seed = _line(fields, "填写开局种子")
	_label(fields, "多种子来源")
	_tournament_pool = _options(fields, ["手动输入"])
	_label(fields, "随机种子数")
	_random_seed_count = SpinBox.new()
	_random_seed_count.min_value = 1
	_random_seed_count.max_value = 64
	_random_seed_count.value = 5
	fields.add_child(_random_seed_count)
	_tournament_seeds = _multiline(column, "每行一个种子，留空时按数量随机生成")
	_label(fields, "基础角色")
	_tournament_character = _options(fields, CHARACTERS.values())
	_tournament_character.item_selected.connect(_uncheck_other_roles)
	_label(fields, "自定义角色列表")
	_tournament_characters = _line(fields, "可留空，或输入 IRONCLAD,SILENT")
	_label(fields, "幕")
	_tournament_act = _options(fields, ACTS.values())
	_label(fields, "起始房间")
	_tournament_start_room = _options(fields, ["地图起步"] + ROOMS.slice(1).map(func(room): return ROOM_LABELS[room]))
	_label(fields, "基础进阶")
	var levels := []
	for value in range(11):
		levels.append("A%d" % value)
	_tournament_ascension = _options(fields, levels)
	_label(fields, "进阶列表")
	_tournament_levels = _line(fields, "例如 0,5,10")
	_label(fields, "并发度")
	_tournament_concurrency = SpinBox.new()
	_tournament_concurrency.min_value = 1
	_tournament_concurrency.max_value = 4
	_tournament_concurrency.value = 2
	fields.add_child(_tournament_concurrency)
	_label(fields, "每局决策上限")
	_tournament_limit = _line(fields, "留空不限")
	_label(fields, "单局超时（秒）")
	_tournament_timeout = _line(fields, "600")
	_tournament_timeout.text = "600"
	_label(fields, "计分规则")
	_scoring = _options(fields, ["标准爬塔", "自定义权重"])
	_weight_grid = _grid(column, 5)
	for label in ["胜利", "Boss", "楼层", "HP", "速度"]:
		_label(_weight_grid, label, 16)
	for key in WEIGHTS:
		var weight := _line(_weight_grid, "")
		weight.custom_minimum_size.x = 70
		weight.text = str(WEIGHTS[key])
		_weight_fields[key] = weight
	_format.item_selected.connect(func(_index: int): _update_rules_form())
	_scoring.item_selected.connect(func(_index: int): _update_rules_form())
	_tournament_pool.item_selected.connect(func(_index: int): _update_rules_form())
	_update_rules_form()
	var header := HBoxContainer.new()
	column.add_child(header)
	var title := _label(header, "参测算法", 22, INK, BOLD)
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_button(header, "批量添加当前角色", _add_role_entrants)
	_button(header, "清空勾选", func():
		for entry in _entrants:
			entry["check"].button_pressed = false
	)
	var picker_row := HBoxContainer.new()
	picker_row.add_theme_constant_override("separation", 8)
	column.add_child(picker_row)
	_series_algorithm = _algorithm_picker(picker_row, _tournament_character, false, func(): pass)
	var add_entrant := _button(picker_row, "添加选手", func():
		_enable_entrant(_selected_algorithm(_series_algorithm))
	)
	add_entrant.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	_entrant_list = VBoxContainer.new()
	column.add_child(_entrant_list)
	_tournament_start = _button(panel, "启动系列模拟", _submit_tournament, "primary")
	_tournament_feedback = _label(panel, "", 16, ACCENT)
	_tournament_feedback.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART

func _update_rules_form() -> void:
	var format_index := _format.selected
	_tournament_seed.editable = format_index == 0
	_tournament_pool.disabled = format_index == 0
	_tournament_seeds.visible = format_index != 0 and _option_value(_tournament_pool).is_empty()
	_random_seed_count.editable = _tournament_seeds.visible
	_tournament_levels.editable = format_index >= 2
	_tournament_characters.editable = format_index == 3
	_weight_grid.visible = _scoring.selected == 1

func _add_entrant(algorithm_id: String, enabled: bool, config := {}, variant := false) -> void:
	var algorithm: Dictionary = {}
	for spec in _algorithms:
		if spec["id"] == algorithm_id:
			algorithm = spec
			break
	var caption: String = algorithm.get("display_name", algorithm_id)
	var color := Color.from_string(algorithm.get("color", ""), MUTED)
	var card := PanelContainer.new()
	var style := _box(SURFACE, color, 10, 10, 5)
	style.border_width_left = 4
	card.add_theme_stylebox_override("panel", style)
	_entrant_list.add_child(card)
	var column := VBoxContainer.new()
	card.add_child(column)
	var row := HBoxContainer.new()
	column.add_child(row)
	var check := _checkbox(row, caption)
	check.button_pressed = enabled
	check.add_theme_color_override("font_color", color)
	var alias := _line(row, "选手别名")
	alias.text = str(config.get("name", caption))
	var is_llm: bool = algorithm.get("kind") == "llm" or config.get("type") == "llm"
	var param := _line(column, "模型名（留空使用本机配置）" if is_llm else JSON.stringify(algorithm.get("default_params", {})))
	var parameter = config.get("model") if is_llm else config.get("params")
	if parameter != null:
		param.text = str(parameter) if is_llm else JSON.stringify(parameter)
	param.visible = variant
	var persona_options: OptionButton
	var system_prompt: LineEdit
	var initial_persona: String = str(config.get("persona") if config.get("persona") != null else "")
	if is_llm:
		persona_options = _options(column, [])
		_fill_personas(persona_options, initial_persona)
		system_prompt = _line(column, "自定义人设指令（可选）")
		if config.get("system_prompt") is String:
			system_prompt.text = config["system_prompt"]
	var entry := {"persona": persona_options, "system_prompt": system_prompt, "card": card, "algorithm_id": algorithm_id, "check": check, "name": alias, "param": param, "llm": is_llm}
	_entrants.append(entry)
	if variant:
		_button(row, "移除", func():
			_entrants.erase(entry)
			card.queue_free()
		)
	else:
		_button(row, "添加变体", func():
			var number := 2
			while _entrants.any(func(other): return other["name"].text == "%s %d" % [caption, number]):
				number += 1
			_add_entrant(algorithm_id, true, {"name": "%s %d" % [caption, number], "params": algorithm.get("default_params", {})}, true)
		)

func _enable_entrant(algorithm: Dictionary) -> void:
	if algorithm.is_empty() or not algorithm.get("available", true):
		return
	for entry in _entrants:
		if entry["algorithm_id"] == algorithm["id"]:
			entry["check"].button_pressed = true
			return
	_add_entrant(algorithm["id"], true)

func _uncheck_other_roles(index: int) -> void:
	var role: String = CHARACTERS.keys()[index]
	for entry in _entrants:
		for algorithm in _algorithms:
			var restriction = algorithm.get("character")
			if algorithm["id"] == entry["algorithm_id"] and restriction != null and restriction != role:
				entry["check"].button_pressed = false
				break

func _add_role_entrants() -> void:
	var role: String = CHARACTERS.keys()[_tournament_character.selected]
	for algorithm in _algorithms:
		if algorithm.get("character") == role:
			_enable_entrant(algorithm)

func _tournament_body() -> Dictionary:
	var format_id: String = FORMATS.keys()[_format.selected]
	var seed := _tournament_seed.text.strip_edges()
	var timeout := _tournament_timeout.text.strip_edges()
	var limit := _tournament_limit.text.strip_edges()
	if not timeout.is_valid_float() or float(timeout) <= 0 or (not limit.is_empty() and (not limit.is_valid_int() or int(limit) < 0)):
		_tournament_feedback.text = "请检查决策上限与单局超时。"
		return {}
	var body := {
		"format": format_id, "character": CHARACTERS.keys()[_tournament_character.selected],
		"act": ACTS.keys()[_tournament_act.selected], "start_room_mode": ROOMS[_tournament_start_room.selected],
		"ascension": _tournament_ascension.selected, "concurrency": int(_tournament_concurrency.value),
		"max_decisions": null if limit.is_empty() else int(limit), "per_run_timeout_sec": float(timeout),
	}
	var pool_id := _option_value(_tournament_pool)
	if format_id == "same_seed":
		if seed.is_empty():
			_tournament_feedback.text = "请填写开局种子。"
			return {}
		body["seed"] = seed
	elif not pool_id.is_empty():
		body["seed_pool_id"] = pool_id
	else:
		var seeds := _values(_tournament_seeds.text)
		if seeds.is_empty():
			for index in int(_random_seed_count.value):
				seeds.append(Crypto.new().generate_random_bytes(5).hex_encode().to_upper())
		body["seeds"] = seeds
	if _format.selected >= 2:
		var levels: Array[int] = []
		for level in _values(_tournament_levels.text):
			if not level.is_valid_int() or int(level) < 0 or int(level) > 10:
				_tournament_feedback.text = "进阶须为 0 至 10 的整数。"
				return {}
			levels.append(int(level))
		if format_id == "ascension_ladder" and levels.is_empty():
			_tournament_feedback.text = "请填写进阶阶梯。"
			return {}
		if not levels.is_empty():
			body["ascensions"] = levels
	if format_id == "custom" and not _tournament_characters.text.strip_edges().is_empty():
		body["characters"] = _values(_tournament_characters.text.to_upper())
	var scoring := {"type": "standard_climb" if _scoring.selected == 0 else "points_weighted"}
	if _scoring.selected == 1:
		for key in _weight_fields:
			var weight: String = _weight_fields[key].text.strip_edges()
			if not weight.is_valid_float() or float(weight) < 0:
				_tournament_feedback.text = "计分权重须为非负数。"
				return {}
			scoring[key] = float(weight)
	body["scoring_rule"] = scoring
	var agents: Array[Dictionary] = []
	for entry in _entrants:
		if not entry["check"].button_pressed:
			continue
		var roles: Array = body.get("characters", [body["character"]])
		for spec in _algorithms:
			var restriction = spec.get("character")
			if spec["id"] == entry["algorithm_id"] and restriction != null and (roles.size() != 1 or restriction != roles[0]):
				_tournament_feedback.text = "%s 仅适用于 %s。" % [spec["display_name"], CHARACTERS.get(restriction, restriction)]
				return {}
		var agent := {"name": entry["name"].text.strip_edges(), "type": "llm" if entry["llm"] else "algorithm", "algorithm_id": entry["algorithm_id"]}
		var parameter: String = entry["param"].text.strip_edges()
		if not parameter.is_empty() and entry["llm"]:
			agent["model"] = parameter
		elif not parameter.is_empty():
			var parser := JSON.new()
			if parser.parse(parameter) != OK or not parser.data is Dictionary:
				_tournament_feedback.text = "%s 的参数须为 JSON 对象。" % agent["name"]
				return {}
			agent["params"] = parser.data
		if entry["llm"]:
			_apply_persona(agent, entry["persona"], entry["system_prompt"])
		agents.append(agent)
	if agents.size() < 2:
		_tournament_feedback.text = "请勾选至少两名选手。"
		return {}
	body["agents"] = agents
	return body

func _submit_tournament() -> void:
	var body := _tournament_body()
	if body.is_empty():
		return
	_tournament_busy = true
	_tournament_feedback.text = "正在提交系列模拟"
	_update_tournament_buttons()
	var response := await _request("/api/tournaments", HTTPClient.METHOD_POST, body)
	_tournament_busy = false
	if response[0] == 202:
		_selected_tournament = response[1]["tournament_id"]
		_selected_entrant = ""
		_selected_participant = ""
		_tournament_feedback.text = "系列模拟已提交"
		_store_tournament(response[1])
	else:
		_tournament_feedback.text = _error_message(response)
	_update_tournament_buttons()

func _load_presets(selected := "") -> void:
	var response := await _request("/api/tournament-presets")
	if response[0] != 200 or not response[1] is Array:
		return
	_presets = response[1]
	_preset_picker.clear()
	_preset_picker.add_item("系列模拟预设")
	for preset in _presets:
		_preset_picker.add_item(preset["name"])
		_preset_picker.set_item_metadata(_preset_picker.item_count - 1, preset["id"])
	_select_value(_preset_picker, selected)
	_update_tournament_buttons()

func _load_selected_preset(index: int) -> void:
	_update_tournament_buttons()
	if index == 0:
		return
	var preset: Dictionary = _presets[index - 1]
	var config: Dictionary = preset["config"]
	_preset_name.text = preset["name"]
	var seed = config.get("seed")
	_tournament_seed.text = "" if seed == null else str(seed)
	_tournament_seeds.text = "\n".join(config["seeds"] if config.get("seeds") is Array else [])
	_select_value(_tournament_pool, str(config.get("seed_pool_id", "")))
	_format.select(FORMATS.keys().find(config["format"]))
	_tournament_character.select(maxi(0, CHARACTERS.keys().find(config["character"])))
	_tournament_characters.text = ",".join(config["characters"] if config.get("characters") is Array else [])
	_tournament_ascension.select(int(config["ascension"]))
	var levels: Array = config["ascensions"] if config.get("ascensions") is Array else []
	_tournament_levels.text = ",".join(levels.map(func(level): return str(int(level))))
	_tournament_act.select(maxi(0, ACTS.keys().find(config["act"])))
	_tournament_start_room.select(maxi(0, ROOMS.find(config["start_room_mode"])))
	_tournament_concurrency.value = config["concurrency"]
	_tournament_timeout.text = str(config["per_run_timeout_sec"])
	_tournament_limit.text = _int_text(config["max_decisions"]) if config["max_decisions"] != null else ""
	var scoring: Dictionary = config["scoring_rule"]
	_scoring.select(1 if scoring["type"] == "points_weighted" else 0)
	for key in WEIGHTS:
		_weight_fields[key].text = str(scoring[key])
	for entry in _entrants:
		entry["card"].queue_free()
	_entrants.clear()
	var seen := {}
	for agent in config["agents"]:
		var id: String = agent.get("algorithm_id") if agent.get("algorithm_id") is String else ("llm" if agent["type"] == "llm" else "")
		_add_entrant(id, true, agent, seen.has(id) or not agent.get("params", {}).is_empty() or agent.get("model") != null)
		seen[id] = true
	_refresh_algorithm_picker(_series_algorithm, "", true)
	_update_rules_form()
	_tournament_feedback.text = "已载入预设"

func _save_preset() -> void:
	var config := _tournament_body()
	if config.is_empty():
		return
	_tournament_busy = true
	_update_tournament_buttons()
	var response := await _request("/api/tournament-presets", HTTPClient.METHOD_POST, {"name": _preset_name.text.strip_edges(), "config": config})
	if response[0] == 201:
		await _load_presets(response[1]["id"])
	_tournament_feedback.text = "预设已保存" if response[0] == 201 else _error_message(response)
	_tournament_busy = false
	_update_tournament_buttons()

func _delete_preset() -> void:
	var id := _option_value(_preset_picker)
	if id.is_empty():
		return
	_tournament_busy = true
	_update_tournament_buttons()
	var response := await _request("/api/tournament-presets/" + id, HTTPClient.METHOD_DELETE)
	if response[0] == 204:
		await _load_presets()
	_tournament_feedback.text = "预设已删除" if response[0] == 204 else _error_message(response)
	_tournament_busy = false
	_update_tournament_buttons()

func _build_tournament_history(column: VBoxContainer) -> void:
	_label(column, "系列模拟记录", 28, INK, BOLD)
	_progress_text = _label(column, "已完成 0 / 0 局", 16, SECONDARY)
	_progress_text.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	_progress = ProgressBar.new()
	_progress.show_percentage = false
	_progress.custom_minimum_size.y = 12
	column.add_child(_progress)
	_series_win_rate = _win_rate_bar(column, 0, ACCENT)
	_series_win_rate.show_percentage = true
	_tournament_list = ItemList.new()
	_tournament_list.add_theme_stylebox_override("panel", _box(INSET, BORDER))
	_tournament_list.custom_minimum_size.y = 116
	column.add_child(_tournament_list)
	_tournament_list.item_selected.connect(func(index: int):
		_selected_tournament = _tournament_list.get_item_metadata(index)
		_selected_entrant = ""
		_selected_participant = ""
		_render_participants()
	)
	_label(column, "选手胜率", 22, INK, BOLD)
	_participant_list = _table(column, ["名次", "算法 / 选手", "胜 / 负", "胜率", "均层", "最高层", "均 Boss", "突破"], [65, 210, 95, 77, 76, 76, 64, 72])
	_participant_list.item_selected.connect(func():
		_selected_entrant = _participant_list.get_selected().get_metadata(0)
		_selected_participant = ""
		_render_matches()
	)
	_label(column, "逐种子对局", 22, INK, BOLD)
	_matches = _table(column, ["种子", "角色", "进阶", "终局", "楼层", "Boss", "HP"], [130, 103, 60, 125, 60, 60, 60])
	_matches.item_selected.connect(func():
		_selected_participant = _matches.get_selected().get_metadata(0)
		_show_tournament_report()
		_load_match_detail(_selected_tournament, _selected_participant)
	)
	_tournament_report = RichTextLabel.new()
	_tournament_report.selection_enabled = true
	_tournament_report.custom_minimum_size.y = 84
	column.add_child(_tournament_report)
	var actions := HBoxContainer.new()
	column.add_child(actions)
	_tournament_cancel = _button(actions, "取消选中系列模拟", _cancel_tournament, "danger")
	_tournament_replay.append(_button(actions, "后台回放", _replay_tournament_participant.bind(false)))
	_tournament_replay.append(_button(actions, "嵌入回放", _replay_tournament_participant.bind(true)))
	_render_participants()

func _table(parent: Control, labels: Array, widths: Array) -> Tree:
	var table := Tree.new()
	table.columns = labels.size()
	table.hide_root = true
	table.column_titles_visible = true
	table.select_mode = Tree.SELECT_ROW
	table.size_flags_vertical = Control.SIZE_EXPAND_FILL
	table.custom_minimum_size.y = 135
	for index in labels.size():
		table.set_column_title(index, labels[index])
		table.set_column_custom_minimum_width(index, widths[index])
		table.set_column_expand(index, index < 2)
	parent.add_child(table)
	return table

func _refresh_tournaments() -> void:
	var response := await _request("/api/tournaments?summary=true")
	if response[0] == 200:
		for tournament in response[1]:
			_store_tournament(tournament, false)
		_render_tournaments()

func _store_tournament(record: Dictionary, render := true) -> void:
	var id: String = record["tournament_id"]
	var previous: Dictionary = _tournaments.get(id, {})
	if int(record.get("revision", 0)) < int(previous.get("revision", 0)):
		return
	_tournaments[id] = record
	if render:
		_render_tournaments()

func _cancel_tournament() -> void:
	_tournament_busy = true
	_update_tournament_buttons()
	var response := await _request("/api/tournaments/" + _selected_tournament + "/cancel", HTTPClient.METHOD_POST)
	_tournament_busy = false
	if response[0] == 200:
		_tournament_feedback.text = "已请求取消，正在回收运行中选手"
		_store_tournament(response[1])
	else:
		_tournament_feedback.text = _error_message(response)
	_update_tournament_buttons()

func _render_tournaments() -> void:
	_tournament_list.clear()
	var ids := _tournaments.keys()
	ids.sort_custom(func(a, b): return _tournaments[a]["created_at"] > _tournaments[b]["created_at"])
	if _selected_tournament.is_empty() and not ids.is_empty():
		_selected_tournament = ids[0]
	for id in ids:
		var record: Dictionary = _tournaments[id]
		var status: String = record["status"]
		var index := _tournament_list.add_item("%s  ·  %s A%d  ·  %s  ·  %d/%d 局 · %.1f%%  ·  %s UTC" % [
			str(record["seed"]) if record.get("seed") != null else FORMATS.get(record.get("format"), "系列模拟"), _character_name(record), int(record.get("ascension", 0)),
			_tournament_status(status), int(record.get("completed_matches", 0)), int(record.get("total_matches", 0)), float(record.get("win_rate", 0)) * 100, str(record["created_at"]).replace("T", " ").left(19),
		])
		_tournament_list.set_item_metadata(index, id)
		_tournament_list.set_item_custom_fg_color(index, _status_color(status))
		if id == _selected_tournament:
			_tournament_list.select(index)
	_render_participants()

func _tournament_status(status: String) -> String:
	var extra := {"queued": "排队中", "cancelling": "取消中", "cancelled": "已取消", "timeout": "超时", "completed_with_errors": "已结束（有失败）"}
	return extra.get(status, STATUSES.get(status, status))

func _render_participants() -> void:
	_participant_list.clear()
	var root := _participant_list.create_item()
	var tournament: Dictionary = _tournaments.get(_selected_tournament, {})
	var total := int(tournament.get("total_matches", 0))
	var completed := int(tournament.get("completed_matches", 0))
	_progress.max_value = maxi(total, 1)
	_progress.value = completed
	var running := PackedStringArray()
	for row in tournament.get("active_matches", []):
		running.append("%s · %s · A%d" % [row.get("name", ""), row.get("seed", ""), int(row.get("ascension", 0))])
	_series_win_rate.value = float(tournament.get("win_rate", 0)) * 100.0
	_progress_text.text = "已完成 %d / %d 局 · 胜 %d / 负 %d · 均层 %.1f · 均 Boss %.1f" % [completed, total, int(tournament.get("wins", 0)), int(tournament.get("losses", 0)), float(tournament.get("average_floor", 0)), float(tournament.get("average_bosses", 0))]
	if not running.is_empty():
		_progress_text.text += "   运行中  " + " / ".join(running)
	_progress_text.tooltip_text = _progress_text.text
	var entries: Array = tournament.get("standings", []).duplicate()
	if entries.is_empty():
		entries = tournament.get("participants", [])
	else:
		entries.sort_custom(func(a, b):
			if a.get("win_rate", 0) == b.get("win_rate", 0):
				return a.get("average_floor", 0) > b.get("average_floor", 0)
			return a.get("win_rate", 0) > b.get("win_rate", 0)
		)
	if _selected_entrant.is_empty() and not entries.is_empty():
		_selected_entrant = _entrant_key(entries[0])
	for position in entries.size():
		var entry: Dictionary = entries[position]
		var item := _participant_list.create_item(root)
		var id := _entrant_key(entry)
		item.set_metadata(0, id)
		var rank := position + 1 if entry.has("win_rate") else 0
		var name: String = entry.get("name", "选手")
		var algorithm: String = entry.get("algorithm_name", name)
		var terminal: Dictionary = entry["terminal"] if entry.get("terminal") is Dictionary else {}
		var win: float = 1.0 if terminal.get("outcome") == "victory" else 0.0
		var values := [
			"#%d" % rank if rank > 0 else "—", name if name == algorithm else "%s · %s" % [name, algorithm],
			"%d / %d" % [int(entry.get("wins", win)), maxi(0, int(entry.get("scored_matches", 0)) - int(entry.get("wins", win)))], "%.2f%%" % (float(entry.get("win_rate", win)) * 100),
			_decimal(entry.get("average_floor", terminal.get("totalFloor"))),
			_int_text(entry.get("highest_floor", terminal.get("totalFloor"))),
			_decimal(float(entry.get("total_bosses", terminal.get("bossesDefeated", 0))) / maxi(1, int(entry.get("scored_matches", 1)))),
			"A%d" % int(entry["highest_cleared_ascension"]) if entry.get("highest_cleared_ascension") != null else "—",
		]
		for index in values.size():
			item.set_text(index, values[index])
		item.set_custom_color(1, Color.from_string(entry.get("color", ""), INK))
		item.set_tooltip_text(1, values[1])
		if rank >= 1 and rank <= PLAYERS.size():
			_chip(item, 0, values[0], PLAYER_TEXT[rank - 1], PLAYERS[rank - 1])
		if id == _selected_entrant:
			item.select(0)
	_render_matches()

func _entrant_key(row: Dictionary) -> String:
	return str(row.get("entrant_id", row.get("participant_id", "")))

func _decimal(value) -> String:
	return "—" if value == null else "%.2f" % float(value)

func _render_matches() -> void:
	_matches.clear()
	var root := _matches.create_item()
	var tournament: Dictionary = _tournaments.get(_selected_tournament, {})
	for entry in tournament.get("matches", tournament.get("participants", [])):
		if _entrant_key(entry) != _selected_entrant:
			continue
		var item := _matches.create_item(root)
		item.set_metadata(0, entry["run_id"])
		var terminal: Dictionary = entry["terminal"] if entry.get("terminal") is Dictionary else {}
		var status: String = entry["status"]
		var outcome: String = str(terminal.get("outcome", ""))
		var values := [
			str(entry.get("seed", tournament.get("seed", "—"))),
			_character_name(entry if entry.has("character") else tournament),
			"A%d" % int(entry.get("ascension", tournament.get("ascension", 0))),
			OUTCOMES.get(outcome, _tournament_status(status)) if status == "completed" else _tournament_status(status),
			_int_text(terminal.get("totalFloor", entry.get("floor"))),
			_int_text(terminal.get("bossesDefeated", entry.get("bosses"))),
			_int_text(terminal.get("hpBeforeKill", entry.get("hp"))),
		]
		for index in values.size():
			item.set_text(index, values[index])
		item.set_custom_color(3, _status_color(status))
		if entry["run_id"] == _selected_participant:
			item.select(0)
	_show_tournament_report()

func _chip(item: TreeItem, column: int, caption: String, ink: Color, outline: Color) -> void:
	if not _chip_styles.has(outline):
		_chip_styles[outline] = _box(INSET, outline, 15, 0, 0)
	item.set_cell_mode(column, TreeItem.CELL_MODE_CUSTOM)
	item.set_text(column, "")
	item.set_tooltip_text(column, caption)
	item.set_custom_draw_callback(column, _draw_chip.bind(caption, ink, _chip_styles[outline]))

func _draw_chip(_item: TreeItem, cell: Rect2, caption: String, ink: Color, style: StyleBoxFlat) -> void:
	var size := 16
	var width := minf(cell.size.x - 4.0, MEDIUM.get_string_size(caption, HORIZONTAL_ALIGNMENT_LEFT, -1, size).x + 20.0)
	if width < 1.0:
		return
	var chip := Rect2(cell.position + Vector2(2, (cell.size.y - 25.0) / 2.0), Vector2(width, 25))
	var canvas := _participant_list.get_canvas_item()
	style.draw(canvas, chip)
	var baseline := (chip.size.y - MEDIUM.get_height(size)) / 2.0 + MEDIUM.get_ascent(size)
	MEDIUM.draw_string(canvas, chip.position + Vector2(0, baseline), caption, HORIZONTAL_ALIGNMENT_CENTER, width, size, ink)

func _current_participant() -> Dictionary:
	var tournament: Dictionary = _tournaments.get(_selected_tournament, {})
	for entry in tournament.get("matches", tournament.get("participants", [])):
		if entry["run_id"] == _selected_participant:
			var detail: Dictionary = _match_details.get(_selected_participant, {})
			if detail.get("status") == entry.get("status"):
				return detail
			return entry
	return {}

func _load_match_detail(tournament_id: String, run_id: String) -> void:
	if run_id.is_empty() or _loading_matches.has(run_id):
		return
	_loading_matches[run_id] = true
	var response := await _request("/api/tournaments/%s/matches/%s" % [tournament_id, run_id])
	_loading_matches.erase(run_id)
	if response[0] == 200:
		_match_details[run_id] = response[1]
	if tournament_id == _selected_tournament and run_id == _selected_participant:
		_show_tournament_report()

func _show_tournament_report() -> void:
	var tournament: Dictionary = _tournaments.get(_selected_tournament, {})
	var entry := _current_participant()
	var report := ""
	if not entry.is_empty():
		report = "%s  ·  %s\n轨迹 %s" % [entry.get("name", "选手"), entry.get("model") if entry.get("model") != null else entry.get("algorithm_name", entry.get("agent", "—")), entry.get("trace_path") if entry.get("trace_path") != null else "—"]
		var decision_ms = entry.get("avg_decision_ms")
		var elapsed_ms = entry.get("elapsed_ms")
		report += "\n决策均耗时 %s · 整局耗时 %s" % [_latency(decision_ms), _latency(elapsed_ms)]
		if entry.get("error") != null:
			report += "\n" + str(entry["error"])
	if tournament.has("report_path"):
		report += ("\n" if not report.is_empty() else "") + "战报 " + str(tournament["report_path"])
	_tournament_report.text = report
	_update_tournament_buttons()

func _update_tournament_buttons() -> void:
	_tournament_start.disabled = _tournament_busy or not _service_ok
	_preset_save.disabled = _tournament_start.disabled
	_preset_delete.disabled = _preset_save.disabled or _option_value(_preset_picker).is_empty()
	var tournament: Dictionary = _tournaments.get(_selected_tournament, {})
	_tournament_cancel.disabled = _tournament_busy or not _service_ok or tournament.get("status") not in ["queued", "running"]
	var replayable: bool = _current_participant().get("replayable", false)
	for index in _tournament_replay.size():
		var visible_match := index == 1
		_tournament_replay[index].disabled = (
			not replayable or _busy or not _service_ok or _active.values().has(visible_match)
			or (visible_match and _foreground_blocked())
		)

func _replay_tournament_participant(gui: bool) -> void:
	var tournament_id := _selected_tournament
	var run_id := _selected_participant
	var entry := _current_participant()
	if entry.get("replayable", false) and entry.get("trace_path") == null:
		await _load_match_detail(tournament_id, run_id)
		if tournament_id != _selected_tournament or run_id != _selected_participant:
			return
		entry = _current_participant()
	if entry.get("replayable", false) and entry.get("trace_path") is String:
		_replay(entry["trace_path"], gui)

func _latency(value) -> String:
	return "-" if value == null else "%.1f ms" % float(value)

func _int_text(value) -> String:
	return "—" if value == null else str(int(value))

func _build_form(panel: VBoxContainer) -> void:
	_section(panel, "新建对局", "配置开局与操控方式")
	var column := _scroll_column(panel)
	_label(column, "开局条件", 19, SKY, BOLD)
	var fields := GridContainer.new()
	fields.columns = 2
	fields.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	fields.add_theme_constant_override("h_separation", 14)
	fields.add_theme_constant_override("v_separation", 10)
	column.add_child(fields)
	_label(fields, "模式")
	_mode = _options(fields, MODES.values())
	_label(fields, "种子")
	_seed = _line(fields, "留空随机生成")
	_label(fields, "种子池")
	_seed_picker = _options(fields, ["从种子池选入"])
	_seed_picker.item_selected.connect(func(_index: int):
		var seed := _option_value(_seed_picker)
		if not seed.is_empty():
			_seed.text = seed
			_queue_seed_summary()
	)
	_seed_summary = _label(column, "留空时使用随机种子", 16, MUTED)
	_seed_summary.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_seed_timer = Timer.new()
	_seed_timer.one_shot = true
	_seed_timer.wait_time = 0.25
	add_child(_seed_timer)
	_seed_timer.timeout.connect(_refresh_seed_summary)
	_seed.text_changed.connect(func(_value: String): _queue_seed_summary())
	_label(fields, "角色")
	_character = _options(fields, CHARACTERS.values())
	_label(fields, "进阶")
	var levels := []
	for value in range(11):
		levels.append("A" + str(value))
	_ascension = _options(fields, levels)
	_agent_label = _label(fields, "智能体")
	_agent_label.size_flags_vertical = Control.SIZE_SHRINK_BEGIN
	_agent = _algorithm_picker(fields, _character, false, func():
		_algorithm_params.clear()
		_update_form()
	)
	_label(fields, "初始倍速")
	_speed = _options(fields, ["1.0×", "1.5×", "2.0×"])
	_trace_label = _label(fields, "轨迹文件")
	_trace = _line(fields, "JSONL 文件路径")
	_algorithm_description = _label(column, "", 16, SECONDARY)
	_algorithm_description.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART

	_agent_fields = GridContainer.new()
	_agent_fields.columns = 2
	_agent_fields.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_agent_fields.add_theme_constant_override("h_separation", 14)
	_agent_fields.add_theme_constant_override("v_separation", 10)
	column.add_child(_agent_fields)
	_label(_agent_fields, "模型名")
	_model = _line(_agent_fields, "留空读取 Python 配置")
	_label(_agent_fields, "服务地址")
	_base_url = _line(_agent_fields, "Base URL")
	_label(_agent_fields, "API 凭据")
	_key = _line(_agent_fields, "留空读取 Python 配置")
	_key.secret = true
	_label(_agent_fields, "角色人设")
	_persona = _options(_agent_fields, [])
	_fill_personas(_persona, "whale_musume")
	_persona.item_selected.connect(func(_index): _persona_chosen = true)
	_label(_agent_fields, "自定义人设")
	_system_prompt = _line(_agent_fields, "附加角色口吻或策略偏好（可选）")
	_label(_agent_fields, "伴玩形象")
	var companion_row := HBoxContainer.new()
	companion_row.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	companion_row.add_theme_constant_override("separation", 8)
	_agent_fields.add_child(companion_row)
	_companion = _checkbox(companion_row, "启用")
	_companion.button_pressed = OS.get_environment("SL2_COMPANION_ENABLED") == "1"
	_pack = _options(companion_row, ["鲸鱼娘"])
	_pack.set_item_metadata(0, "whale_musume")
	_pack.item_selected.connect(func(_i): _load_portrait())
	_label(_agent_fields, "角色预览")
	var preview_row := HBoxContainer.new()
	preview_row.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	preview_row.add_theme_constant_override("separation", 10)
	_agent_fields.add_child(preview_row)
	_portrait = TextureRect.new()
	_portrait.custom_minimum_size = Vector2(64, 64)
	_portrait.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	_portrait.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
	preview_row.add_child(_portrait)
	_preview_player = AudioStreamPlayer.new()
	add_child(_preview_player)
	_preview_player.finished.connect(_stop_preview)
	_preview_button = _button(preview_row, "试听吐槽", _preview_voice)
	_preview_button.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	_label(_agent_fields, "语音后端")
	_provider = _options(_agent_fields, ["仅气泡", "豆包语音", "本地 whale-voice"])
	_provider.select(maxi(0, ["off","doubao_tts","whale_voice"].find(OS.get_environment("SL2_VOICE_PROVIDER"))))
	_label(_agent_fields, "豆包音色")
	var doubao_voices := [
		["撒娇学妹（软萌）", "zh_female_sajiaoxuemei_uranus_bigtts"],
		["萌丫头（萝莉）", "zh_female_mengyatou_uranus_bigtts"],
		["米仔（俏皮动漫）", "zh_female_mizai_uranus_bigtts"],
		["小艾（灵动少女）", "zh_female_xiaoai_uranus_bigtts"],
		["俏皮女（傲娇）", "zh_female_qiaopinv_uranus_bigtts"],
		["甜美桃子", "zh_female_tianmeitaozi_uranus_bigtts"],
		["Vivi（温柔）", "zh_female_vv_uranus_bigtts"],
	]
	_voice_id = _options(_agent_fields, [])
	for item in doubao_voices:
		_voice_id.add_item(item[0])
		_voice_id.set_item_metadata(_voice_id.item_count - 1, item[1])
	_select_value(_voice_id, OS.get_environment("SL2_DOUBAO_VOICE"))
	_label(_agent_fields, "语音音量")
	var volume_row := HBoxContainer.new()
	volume_row.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	volume_row.add_theme_constant_override("separation", 8)
	_agent_fields.add_child(volume_row)
	_voice_volume = HSlider.new()
	_voice_volume.min_value = 0
	_voice_volume.max_value = 300
	_voice_volume.step = 10
	_voice_volume.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_voice_volume.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	volume_row.add_child(_voice_volume)
	_voice_volume_label = _label(volume_row, "180%", 16, INK, MEDIUM)
	_voice_volume_label.custom_minimum_size.x = 52
	_load_voice_volume()
	_voice_volume.value_changed.connect(_save_voice_volume)
	_label(_agent_fields, "播报频率")
	_voice_mode = _options(_agent_fields, ["关键节点", "每步吐槽"])
	_voice_mode.select(1 if OS.get_environment("SL2_VOICE_MODE") == "every" else 0)
	_label(_agent_fields, "语音降级")
	_fallback = _checkbox(_agent_fields, "本地不可用时回退豆包")
	_fallback.button_pressed = OS.get_environment("SL2_VOICE_ALLOW_FALLBACK") == "1"
	_algorithm_params = _line(column, "算法参数（JSON）")

	var footer_checks := HBoxContainer.new()
	footer_checks.add_theme_constant_override("separation", 18)
	panel.add_child(footer_checks)
	_takeover = _checkbox(footer_checks, "允许人工接管")
	_gui_replay = _checkbox(footer_checks, "可视化 GUI 回放")
	_gui_replay.toggled.connect(func(_pressed: bool): _update_form())
	_start = _button(panel, "开始对局", _submit, "primary")
	_start.custom_minimum_size.y = 50
	_feedback = _label(panel, "", 16, ACCENT, MEDIUM)
	_feedback.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_mode.item_selected.connect(func(_index): _update_form())

func _build_history(column: VBoxContainer) -> void:
	_section(column, "历史战报与实时监控", "查看运行状态或回放已完成的轨迹")
	_history_algorithm = _algorithm_picker(column, null, true, _filter_history, true)
	var filters := HBoxContainer.new()
	filters.add_theme_constant_override("separation", 10)
	column.add_child(filters)
	_history_seed = _line(filters, "筛选种子")
	_history_seed.text_changed.connect(func(_value: String): _filter_history())
	_history_status = _options(filters, ["全部终局", "胜利", "战败", "已停止", "已中止", "失败", "回放漂移"])
	_history_status.item_selected.connect(func(_index: int): _filter_history())
	_tree = Tree.new()
	_tree.columns = 8
	_tree.hide_root = true
	_tree.column_titles_visible = true
	_tree.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_tree.select_mode = Tree.SELECT_ROW
	_tree.create_item()
	column.add_child(_tree)
	var names := ["种子", "算法", "角色", "进阶", "模式", "楼层", "状态 / 终局", "时间 UTC"]
	var widths := [102, 146, 105, 55, 101, 57, 125, 166]
	for index in range(names.size()):
		_tree.set_column_title(index, names[index])
		_tree.set_column_custom_minimum_width(index, widths[index])
		_tree.set_column_expand(index, index == 0 or index == 1 or index == 7)
	_tree.item_selected.connect(func():
		_selected = _tree.get_selected().get_metadata(0)
		_show_details()
	)
	_label(column, "战报详情", 21, INK, BOLD)
	_details = RichTextLabel.new()
	_details.custom_minimum_size.y = 178
	_details.selection_enabled = true
	_details.text = "选择对局查看战报。"
	column.add_child(_details)
	var actions := HBoxContainer.new()
	column.add_child(actions)
	_pause = _button(actions, "暂停", func(): _control("resume" if _pause.text == "继续" else "pause"))
	_abort = _button(actions, "结束对局", func(): _control("abort"), "danger")
	var spacer := Control.new()
	spacer.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	actions.add_child(spacer)
	_repeat = _button(actions, "同种子再战", _repeat_run)
	_replay_headless = _button(actions, "后台回放", func(): _replay(_records[_selected]["trace_path"], false))
	_replay_visible = _button(actions, "嵌入回放", func(): _replay(_records[_selected]["trace_path"], true))
	_pause.disabled = true
	_abort.disabled = true
	_replay_headless.disabled = true
	_replay_visible.disabled = true

func _build_catalog() -> void:
	var algorithm_panel := _card(_pages[3], 0)
	_section(algorithm_panel, "已注册算法", "色标、家族、版本、简介与脚本来源")
	_catalog_algorithm = _algorithm_picker(algorithm_panel, null, true, _render_algorithm_catalog, true)
	_catalog = _scroll_column(algorithm_panel)
	_catalog_feedback = _label(algorithm_panel, "", 15, ACCENT)
	_button(algorithm_panel, "刷新算法库", func(): _load_algorithms(true))
	var pool_panel := _card(_pages[3], 0)
	_section(pool_panel, "种子池管理", "内置只读种子池可复制为自定义池")
	_pool_picker = _options(pool_panel, ["新建自定义池"])
	_pool_picker.item_selected.connect(_select_pool)
	_pool_name = _line(pool_panel, "种子池名称")
	_pool_seeds = _multiline(pool_panel, "每行一个固定种子", 150)
	var pool_actions := HBoxContainer.new()
	pool_panel.add_child(pool_actions)
	_pool_copy = _button(pool_actions, "复制为自定义池", _copy_pool)
	_pool_save = _button(pool_actions, "新建 / 保存", _save_pool, "primary")
	_pool_delete = _button(pool_actions, "删除自定义池", _delete_pool, "danger")
	var future := _label(pool_panel, "后续将在此接入实时模型服务地址、模型选择和连接状态。", 15, MUTED)
	future.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	future.hide()
	var toggle := _button(pool_panel, "未来实时 LLM 配置说明", func(): future.visible = not future.visible)
	pool_panel.move_child(toggle, future.get_index())
	_update_pool_actions()

func _load_pools() -> void:
	var pool_id := _option_value(_pool_picker)
	var tournament_pool_id := _option_value(_tournament_pool)
	var response := await _request("/api/seed-pools")
	if response[0] != 200 or not response[1] is Array:
		return
	_pools = response[1]
	_pool_picker.clear()
	_pool_picker.add_item("选择种子池")
	_tournament_pool.clear()
	_tournament_pool.add_item("手动输入")
	_seed_picker.clear()
	_seed_picker.add_item("从种子池选入")
	if _stats_pool:
		_stats_pool.clear()
		_stats_pool.add_item("全部种子")
	for pool in _pools:
		_pool_picker.add_item(pool["name"] + (" · 内置" if pool["read_only"] else ""))
		_pool_picker.set_item_metadata(_pool_picker.item_count - 1, pool["id"])
		if _stats_pool:
			_stats_pool.add_item(pool["name"])
			_stats_pool.set_item_metadata(_stats_pool.item_count - 1, pool["id"])
		_tournament_pool.add_item(pool["name"])
		_tournament_pool.set_item_metadata(_tournament_pool.item_count - 1, pool["id"])
		for seed in pool["seeds"]:
			_seed_picker.add_item("%s · %s" % [pool["name"], seed])
			_seed_picker.set_item_metadata(_seed_picker.item_count - 1, seed)
	_select_value(_pool_picker, pool_id)
	_select_value(_tournament_pool, tournament_pool_id)
	_update_rules_form()
	_update_pool_actions()
	if _stats_pool:
		_refresh_analytics()

func _build_analytics(panel: VBoxContainer) -> void:
	_label(panel, "全局模拟胜率榜单", 28, INK, BOLD)
	var filters := HFlowContainer.new()
	panel.add_child(filters)
	_stats_category = _options(filters, ["全部大类"] + CATEGORIES.values())
	_stats_family = _options(filters, ["全部模型家族"])
	_stats_sort = _options(filters, ["按胜率", "按均层", "按局数"])
	for option in [_stats_category, _stats_family, _stats_sort]:
		option.item_selected.connect(func(_index): _refresh_analytics())
	_stats_character = _options(filters, ["全部角色"] + CHARACTERS.values())
	_stats_ascension = _options(filters, ["全部进阶"])
	for level in range(11):
		_stats_ascension.add_item("A%d" % level)
	_stats_pool = _options(filters, ["全部种子"])
	_stats_source = _options(filters, ["全部来源", "仅系列模拟", "仅单局"])
	_stats_character.item_selected.connect(func(_index: int): _refresh_analytics())
	_stats_ascension.item_selected.connect(func(_index: int): _refresh_analytics())
	_stats_pool.item_selected.connect(func(_index: int): _refresh_analytics())
	_stats_source.item_selected.connect(func(_index: int): _refresh_analytics())
	_button(filters, "刷新统计", _refresh_analytics, "primary")
	_button(filters, "导出 JSON", _export_analytics.bind("json"))
	_button(filters, "导出 CSV", _export_analytics.bind("csv"))
	_stats_feedback = _label(panel, "选择筛选条件后刷新统计", 15, MUTED)
	var overview_badge := PanelContainer.new()
	overview_badge.add_theme_stylebox_override("panel", _box(SURFACE, BORDER, 10))
	panel.add_child(overview_badge)
	_stats_overview = _label(overview_badge, "", 20, INK, BOLD)
	var split := _scroll_column(panel)
	_stats_ladder = VBoxContainer.new()
	_stats_ladder.add_theme_constant_override("separation", 6)
	split.add_child(_stats_ladder)
	_stats_total = _label(panel, "", 16, ACCENT, BOLD)
	var seed_card := _card(split, 0)
	_section(seed_card, "种子难度榜", "按算法楼层跨度排序")
	_stats_seeds = RichTextLabel.new()
	_stats_seeds.custom_minimum_size.y = 110
	_stats_seeds.add_theme_font_override("normal_font", REGULAR)
	_stats_seeds.add_theme_font_size_override("normal_font_size", 15)
	seed_card.add_child(_stats_seeds)
	var highlight_card := _card(split, 0)
	_section(highlight_card, "高光名局推荐", "选择一局后可启动嵌入回放或后台回放")
	var highlight_row := HBoxContainer.new()
	highlight_card.add_child(highlight_row)
	_stats_highlights = ItemList.new()
	_stats_highlights.custom_minimum_size = Vector2(500, 135)
	_stats_highlights.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	highlight_row.add_child(_stats_highlights)
	_stats_highlights.item_selected.connect(_show_analytics_highlight)
	var replay_actions := VBoxContainer.new()
	highlight_row.add_child(replay_actions)
	_button(replay_actions, "嵌入回放", func(): _replay_analytics_highlight(true), "primary")
	_button(replay_actions, "后台回放", func(): _replay_analytics_highlight(false))
	_stats_reason = _label(highlight_card, "", 15, SECONDARY)
	_stats_reason.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART

func _fill_stats_families() -> void:
	var selected := _option_value(_stats_family)
	_stats_family.clear()
	_stats_family.add_item("全部模型家族")
	var families := {}
	for algorithm in _algorithms:
		var family: String = algorithm.get("model_family", "")
		if not family.is_empty():
			families[family] = true
	var names := families.keys()
	names.sort()
	for family in names:
		_stats_family.add_item(family)
		_stats_family.set_item_metadata(_stats_family.item_count - 1, family)
	_select_value(_stats_family, selected)

func _win_rate_bar(parent: Control, value: float, color: Color) -> ProgressBar:
	var bar := ProgressBar.new()
	bar.value = value
	bar.show_percentage = false
	bar.custom_minimum_size = Vector2(78, 12)
	bar.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	bar.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	bar.add_theme_stylebox_override("background", _box(INSET, BORDER, 8, 0, 0))
	bar.add_theme_stylebox_override("fill", _box(color, color, 8, 0, 0))
	parent.add_child(bar)
	return bar

func _leaderboard_row(row: Dictionary, rank: int) -> void:
	var color := Color.from_string(row.get("color", ""), ACCENT)
	var card := PanelContainer.new()
	card.add_theme_stylebox_override("panel", _box(SURFACE, color if rank <= 3 else BORDER, 10, 12, 8))
	_stats_ladder.add_child(card)
	var line := HBoxContainer.new()
	line.add_theme_constant_override("separation", 14)
	card.add_child(line)
	_label(line, "#%d" % rank, 20, color, BOLD).custom_minimum_size.x = 55
	var name := VBoxContainer.new()
	name.custom_minimum_size.x = 210
	name.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	line.add_child(name)
	var title := _label(name, row.get("display_name", ""), 18, INK, BOLD)
	title.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	title.tooltip_text = title.text
	var roles := PackedStringArray()
	for role in row.get("characters", []):
		roles.append(CHARACTERS.get(role, role))
	var subtitle := _label(name, "%s · %s" % [row.get("model_family", ""), " / ".join(roles)], 14, MUTED)
	subtitle.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	var secondary := _label(line, "胜 %d / 负 %d\n均层 %.1f · 均 Boss %.1f" % [int(row.get("wins", 0)), int(row.get("losses", 0)), float(row.get("avg_floor", 0)), float(row.get("avg_bosses", 0))], 14)
	secondary.custom_minimum_size.x = 180
	var rate := float(row.get("win_rate", 0)) * 100.0
	_win_rate_bar(line, rate, color)
	var sample := PanelContainer.new()
	sample.add_theme_stylebox_override("panel", _box(INSET, BORDER, 9, 8, 2))
	sample.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	line.add_child(sample)
	_label(sample, "本地 %d 局" % int(row.get("runs", 0)), 14, SECONDARY)
	var percentage := _label(line, "%.2f%%" % rate, 24, color, BOLD)
	percentage.custom_minimum_size.x = 112
	percentage.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT

func _analytics_query() -> String:
	var query := "?exclude_non_strict=false"
	if _stats_category.selected > 0:
		query += "&category=" + CATEGORIES.keys()[_stats_category.selected - 1]
	var family := _option_value(_stats_family)
	if not family.is_empty():
		query += "&model_family=" + family.uri_encode()
	query += "&sort=" + ["win_rate", "avg_floor", "runs"][_stats_sort.selected]
	if _stats_character.selected > 0:
		query += "&character=" + CHARACTERS.keys()[_stats_character.selected - 1].uri_encode()
	if _stats_ascension.selected > 0:
		query += "&ascension=%d" % (_stats_ascension.selected - 1)
	var pool_id := _option_value(_stats_pool)
	if not pool_id.is_empty():
		query += "&seed_pool_id=" + pool_id.uri_encode()
	var sources := ["all", "tournament", "single"]
	query += "&source=" + sources[_stats_source.selected]
	return query

func _refresh_analytics() -> void:
	if not _stats_overview or _url.is_empty():
		return
	_stats_generation += 1
	var generation := _stats_generation
	var query := _analytics_query()
	_stats_feedback.text = "正在读取统计数据…"
	var response := await _request("/api/analytics/summary" + query)
	if generation != _stats_generation:
		return
	if response[0] != 200 or not response[1] is Dictionary:
		_stats_feedback.text = _error_message(response)
		return
	var data: Dictionary = response[1]
	_stats_snapshot = data.get("snapshot_id", "")
	_stats_query = query
	var overview: Dictionary = data.get("overview", {})
	var global_overview: Dictionary = data.get("global_overview", overview)
	_stats_overview.text = "全局 %d 局　·　%d 胜　·　%.2f%% 胜率" % [int(global_overview.get("total_runs", 0)), int(global_overview.get("wins", 0)), float(global_overview.get("win_rate", 0)) * 100.0]
	for child in _stats_ladder.get_children():
		_stats_ladder.remove_child(child)
		child.queue_free()
	var ladder: Array = data.get("algorithm_ladder", [])
	var wins := 0
	for index in ladder.size():
		_leaderboard_row(ladder[index], index + 1)
		wins += int(ladder[index].get("wins", 0))
	_stats_total.text = "总计 %d 局 · %d 胜 · %.2f%%" % [int(overview.get("total_runs", 0)), wins, float(overview.get("win_rate", 0)) * 100]
	if not ladder.is_empty():
		_stats_total.text += "　榜首 %s · %.2f%%" % [ladder[0]["display_name"], float(ladder[0]["win_rate"]) * 100]
	else:
		_label(_stats_ladder, "当前筛选没有已完成对局", 17, MUTED)
	_stats_seeds.clear()
	for row in data.get("seed_difficulty", []):
		_stats_seeds.append_text("%s · %d 局 · %.1f%% · 均层 %.1f · 跨度 %d · 最佳 %s\n" % [row.get("seed", ""), int(row.get("runs", 0)), float(row.get("win_rate", 0)) * 100.0, float(row.get("avg_floor", 0)), int(row.get("floor_spread", 0)), row.get("best_algorithm", "")])
	_stats_highlight_rows.assign(data.get("highlights", []))
	_stats_highlights.clear()
	for row in _stats_highlight_rows:
		_stats_highlights.add_item("[%s] %s · %s · %s · F%d" % [row.get("tag", ""), row.get("title", ""), row.get("algorithm_name", ""), row.get("seed", ""), int(row.get("floor", 0))])
	_stats_reason.text = ""
	_stats_feedback.text = "统计已更新 · 人工接管记录 %d 局" % int(overview.get("non_strict_runs", 0))

func _show_analytics_highlight(index: int) -> void:
	if index >= 0 and index < _stats_highlight_rows.size():
		_stats_reason.text = _stats_highlight_rows[index].get("reason", "")

func _replay_analytics_highlight(gui: bool) -> void:
	var index := _stats_highlights.get_selected_items()
	if index.is_empty():
		_stats_feedback.text = "请先选择一条高光名局。"
		return
	var row: Dictionary = _stats_highlight_rows[index[0]]
	if not row.get("replayable", false) or str(row.get("trace_path", "")).is_empty():
		_stats_feedback.text = "该局没有可用回放轨迹。"
		return
	_replay(str(row["trace_path"]), gui)

func _export_analytics(format: String) -> void:
	var query := _analytics_query()
	if _stats_snapshot.is_empty() or query != _stats_query:
		await _refresh_analytics()
		if query != _stats_query or query != _analytics_query():
			return
	var generation := _stats_generation
	var saved := await _request("/api/analytics/export?format=%s&persist=true&snapshot_id=%s%s" % [format, _stats_snapshot.uri_encode(), query.replace("?", "&")])
	if generation != _stats_generation:
		return
	if saved[0] == 200 and saved[1] is Dictionary:
		_stats_feedback.text = "已导出 %s · %s 行 · %s 字节" % [saved[1].get("path", ""), saved[1].get("rows", 0), saved[1].get("bytes", 0)]
	else:
		_stats_feedback.text = _error_message(saved)

func _render_algorithm_catalog() -> void:
	if not _catalog:
		return
	for child in _catalog.get_children():
		child.queue_free()
	var picker: Dictionary = _algorithm_pickers[_catalog_algorithm]
	var category_index: int = picker["category"].selected
	var category_id: String = CATEGORIES.keys()[category_index - 1] if category_index > 0 else ""
	var selected := _option_value(_catalog_algorithm)
	var scope: OptionButton = picker["scope"]
	var filter := _option_value(scope) if scope.visible else ""
	for algorithm in _algorithms:
		if not selected.is_empty() and algorithm["id"] != selected:
			continue
		if not category_id.is_empty() and algorithm.get("category") != category_id:
			continue
		if not _matches_algorithm_scope(algorithm, filter):
			continue
		var color := Color.from_string(algorithm.get("color", ""), MUTED)
		var card := PanelContainer.new()
		var style := _box(SURFACE, color, 9, 12, 8)
		style.border_width_left = 4
		card.add_theme_stylebox_override("panel", style)
		_catalog.add_child(card)
		var column := VBoxContainer.new()
		card.add_child(column)
		_label(column, algorithm.get("display_name", algorithm["id"]), 21, color, BOLD)
		_label(column, "%s  ·  %s  ·  v%s" % [algorithm.get("family", "—"), algorithm["id"], algorithm.get("version", "—")], 15, SECONDARY, REGULAR)
		var description := _label(column, algorithm.get("description", ""), 15, MUTED, REGULAR)
		description.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		var source := _label(column, algorithm.get("source_path", "built-in"), 14, SKY, REGULAR)
		source.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS

func _select_pool(index: int) -> void:
	if index > 0:
		var pool: Dictionary = _pools[index - 1]
		_pool_name.text = pool["name"]
		_pool_seeds.text = "\n".join(pool["seeds"])
	else:
		_pool_name.clear()
		_pool_seeds.clear()
	_update_pool_actions()

func _update_pool_actions() -> void:
	var has_pool := _pool_picker.selected > 0
	var readonly: bool = has_pool and _pools[_pool_picker.selected - 1]["read_only"]
	_pool_name.editable = not readonly
	_pool_seeds.editable = not readonly
	_pool_picker.disabled = _pool_busy
	_pool_save.disabled = _pool_busy or readonly or not _service_ok
	_pool_copy.disabled = _pool_busy
	_pool_copy.visible = readonly
	_pool_save.text = "新建自定义池" if readonly or not has_pool else "保存修改"
	_pool_delete.disabled = _pool_busy or readonly or not has_pool or not _service_ok

func _save_pool() -> void:
	var seeds := _values(_pool_seeds.text)
	var name := _pool_name.text.strip_edges()
	if name.is_empty() or seeds.is_empty():
		_catalog_feedback.text = "请填写池名称与至少一个种子。"
		return
	_pool_busy = true
	_update_pool_actions()
	var selected := _option_value(_pool_picker)
	var method := HTTPClient.METHOD_POST if selected.is_empty() else HTTPClient.METHOD_PUT
	var path := "/api/seed-pools" if selected.is_empty() else "/api/seed-pools/" + selected
	var response := await _request(path, method, {"name": name, "seeds": seeds})
	if response[0] in [200, 201]:
		_catalog_feedback.text = "种子池已保存"
		await _load_pools()
		_select_value(_pool_picker, response[1]["id"])
		_select_pool(_pool_picker.selected)
	else:
		_catalog_feedback.text = _error_message(response)
	_pool_busy = false
	_update_pool_actions()

func _copy_pool() -> void:
	var source := _option_value(_pool_picker)
	if source.is_empty():
		return
	var pool: Dictionary = _pools[_pool_picker.selected - 1]
	_pool_name.text = pool["name"] + " 副本"
	_pool_seeds.text = "\n".join(pool["seeds"])
	_select_value(_pool_picker, "")
	_update_pool_actions()

func _delete_pool() -> void:
	var pool_id := _option_value(_pool_picker)
	if pool_id.is_empty():
		return
	_pool_busy = true
	_update_pool_actions()
	var response := await _request("/api/seed-pools/" + pool_id, HTTPClient.METHOD_DELETE)
	if response[0] == 204:
		_catalog_feedback.text = "种子池已删除"
		await _load_pools()
		_select_pool(0)
	else:
		_catalog_feedback.text = _error_message(response)
	_pool_busy = false
	_update_pool_actions()

func _queue_seed_summary() -> void:
	if _seed_timer:
		_seed_timer.start()

func _refresh_seed_summary() -> void:
	var seed := _seed.text.strip_edges()
	if seed.is_empty():
		_seed_summary.text = "留空时使用随机种子"
		return
	_seed_summary.text = "正在查询历史成绩…"
	var response := await _request("/api/seeds/" + seed.uri_encode() + "/summary")
	if _seed.text.strip_edges() == seed:
		_seed_summary.text = ("该种子已有 %d 份历史成绩可同屏对比" % int(response[1]["historical_results"])) if response[0] == 200 else "暂时无法查询历史成绩"

func _history_includes(record: Dictionary) -> bool:
	var algorithm_id := _option_value(_history_algorithm)
	var picker: Dictionary = _algorithm_pickers[_history_algorithm]
	var category_index: int = picker["category"].selected
	var scope: OptionButton = picker["scope"]
	if category_index > 0 and algorithm_id.is_empty():
		var category_id: String = CATEGORIES.keys()[category_index - 1]
		var found := false
		for spec in _algorithms:
			if spec["id"] == record.get("algorithm_id") and spec.get("category") == category_id and _matches_algorithm_scope(spec, _option_value(scope) if scope.visible else ""):
				found = true
				break
		if not found:
			return false
	var query := _history_seed.text.strip_edges().to_lower()
	var terminal: Dictionary = record["terminal"] if record.get("terminal") is Dictionary else {}
	var status: String = record.get("status", "")
	var outcome := str(terminal.get("outcome", status)) if status == "completed" else status
	var status_filter: String = FILTER_STATES[_history_status.selected]
	return (
		(algorithm_id.is_empty() or record.get("algorithm_id") == algorithm_id)
		and (query.is_empty() or query in str(record.get("seed", "")).to_lower())
		and (status_filter.is_empty() or status_filter == outcome)
	)

func _filter_history() -> void:
	if not _items:
		return
	for run_id in _items:
		var record: Dictionary = _records.get(run_id, {})
		_items[run_id].visible = _history_includes(record)
	_show_details()

func _repeat_run() -> void:
	var record: Dictionary = _records.get(_selected, {})
	if record.is_empty():
		return
	_seed.text = str(record.get("seed", ""))
	var character: String = record.get("character", "IRONCLAD")
	var index := CHARACTERS.keys().find(character)
	if index >= 0:
		_character.select(index)
	_ascension.select(clampi(int(record.get("ascension", 0)), 0, 10))
	_select_value(_algorithm_pickers[_agent]["scope"], "")
	_refresh_algorithm_picker(_agent, str(record.get("algorithm_id") if record.get("algorithm_id") != null else ""), true)
	if _mode.selected == 2:
		_mode.select(0)
	_update_form()
	_show_page(0)
	_queue_seed_summary()


func _card(parent: Control, width: int) -> VBoxContainer:
	var panel := PanelContainer.new()
	panel.clip_contents = true
	panel.size_flags_vertical = Control.SIZE_EXPAND_FILL
	panel.custom_minimum_size.x = width
	if width == 0:
		panel.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	parent.add_child(panel)
	var inset := MarginContainer.new()
	inset.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	inset.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_padding(inset, 26, 23)
	panel.add_child(inset)
	var column := VBoxContainer.new()
	column.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	column.size_flags_vertical = Control.SIZE_EXPAND_FILL
	column.add_theme_constant_override("separation", 13)
	inset.add_child(column)
	return column

func _padding(control: MarginContainer, horizontal: int, vertical: int) -> void:
	for edge in ["left", "right"]:
		control.add_theme_constant_override("margin_" + edge, horizontal)
	for edge in ["top", "bottom"]:
		control.add_theme_constant_override("margin_" + edge, vertical)

func _label(parent: Node, caption: String, point_size := 18, color := MUTED, font: Font = MEDIUM) -> Label:
	var label := Label.new()
	label.text = caption
	label.add_theme_font_override("font", font)
	label.add_theme_font_size_override("font_size", point_size)
	label.add_theme_color_override("font_color", color)
	parent.add_child(label)
	return label

func _line(parent: Node, hint: String) -> LineEdit:
	var line := LineEdit.new()
	line.placeholder_text = hint
	line.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	line.custom_minimum_size.y = 43
	parent.add_child(line)
	return line

func _options(parent: Node, labels: Array) -> OptionButton:
	var options := OptionButton.new()
	for caption in labels:
		options.add_item(caption)
	options.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	options.custom_minimum_size.y = 43
	options.clip_text = true
	options.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	parent.add_child(options)
	return options

func _button(parent: Node, caption: String, action: Callable, variant := "") -> Button:
	var button := Button.new()
	button.text = caption
	button.custom_minimum_size.y = 42
	button.pressed.connect(action)
	if variant == "primary":
		button.add_theme_stylebox_override("normal", _box(Color("#17664f"), ACCENT))
		button.add_theme_stylebox_override("hover", _box(Color("#21835f"), Color("#6ee7b7")))
	elif variant == "danger":
		button.add_theme_stylebox_override("normal", _box(Color("#592c3a"), Color("#a45d70")))
		button.add_theme_stylebox_override("hover", _box(Color("#713343"), DANGER))
		button.add_theme_color_override("font_color", DANGER)
	parent.add_child(button)
	return button

func _section(parent: Node, title: String, description: String) -> void:
	var row := VBoxContainer.new()
	row.add_theme_constant_override("separation", 3)
	parent.add_child(row)
	_label(row, title, 30, INK, BOLD)
	_label(row, description, 16, MUTED)

func _dot(parent: Node, color: Color) -> Panel:
	var point := Panel.new()
	point.custom_minimum_size = Vector2(11, 11)
	point.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	point.add_theme_stylebox_override("panel", _box(color, color, 8, 0, 0))
	parent.add_child(point)
	return point

func _status_color(status: String) -> Color:
	if status in ["running", "completed"]:
		return ACCENT
	if status in ["queued", "starting", "paused", "aborting", "cancelling"]:
		return WARNING
	if status in ["failed", "drift", "timeout", "completed_with_errors"]:
		return DANGER
	return MUTED

func _checkbox(parent: Node, caption: String) -> CheckBox:
	var check := CheckBox.new()
	check.text = caption
	parent.add_child(check)
	return check

func _box(color: Color, border: Color, radius := 10, horizontal := 14, vertical := 5) -> StyleBoxFlat:
	var box := StyleBoxFlat.new()
	box.bg_color = color
	box.border_color = border
	box.set_border_width_all(1)
	box.set_corner_radius_all(radius)
	box.content_margin_left = horizontal
	box.content_margin_right = horizontal
	box.content_margin_top = vertical
	box.content_margin_bottom = vertical
	return box

func _lobby_theme() -> Theme:
	var palette := Theme.new()
	palette.default_font = REGULAR
	palette.default_font_size = 18
	palette.set_constant("separation", "HBoxContainer", 12)
	palette.set_stylebox("panel", "PanelContainer", _box(PANEL, BORDER, 10, 10, 8))
	palette.set_stylebox("panel", "PopupMenu", _box(PANEL, BORDER))
	palette.set_stylebox("panel", "Tree", _box(INSET, BORDER, 10, 3, 3))
	palette.set_stylebox("title_button_normal", "Tree", _box(SURFACE, SURFACE, 0, 8, 8))
	palette.set_stylebox("title_button_hover", "Tree", _box(HOVER, BORDER_STRONG, 0, 8, 8))
	palette.set_font("title_button_font", "Tree", BOLD)
	palette.set_stylebox("selected", "Tree", _box(SURFACE, BORDER, 4, 4, 4))
	palette.set_stylebox("selected_focus", "Tree", _box(Color("#31536c"), BORDER_STRONG, 4, 4, 4))
	var focus := _box(Color.TRANSPARENT, BORDER_STRONG)
	focus.draw_center = false
	palette.set_stylebox("focus", "Tree", focus)
	palette.set_constant("v_separation", "Tree", 10)
	for type in ["Button", "OptionButton", "LineEdit", "TextEdit"]:
		palette.set_stylebox("normal", type, _box(SURFACE, BORDER))
		palette.set_stylebox("hover", type, _box(HOVER, BORDER_STRONG))
		palette.set_stylebox("pressed", type, _box(Color("#244b50"), ACCENT))
		palette.set_stylebox("disabled", type, _box(BACKGROUND, BORDER))
		palette.set_stylebox("read_only", type, _box(BACKGROUND, BORDER))
		palette.set_stylebox("focus", type, focus)
		palette.set_color("font_color", type, INK)
		palette.set_color("font_hover_color", type, INK)
		palette.set_color("font_pressed_color", type, INK)
		palette.set_color("font_disabled_color", type, Color("#93a6c0"))
		palette.set_color("font_placeholder_color", type, MUTED)
	palette.set_color("font_color", "Tree", INK)
	palette.set_color("title_button_color", "Tree", SECONDARY)
	palette.set_color("font_color", "CheckBox", SECONDARY)
	palette.set_color("font_color", "ItemList", INK)
	palette.set_color("default_color", "RichTextLabel", SECONDARY)
	palette.set_stylebox("normal", "RichTextLabel", _box(INSET, BORDER, 10, 15, 11))
	palette.set_stylebox("background", "ProgressBar", _box(INSET, BORDER, 8, 0, 0))
	palette.set_stylebox("fill", "ProgressBar", _box(ACCENT, ACCENT, 8, 0, 0))
	return palette
