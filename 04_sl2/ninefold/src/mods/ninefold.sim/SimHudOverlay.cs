using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Text.Json.Nodes;
using Godot;
using HarmonyLib;
using MegaCrit.Sts2.Core.Combat;
using MegaCrit.Sts2.Core.Localization.Fonts;
using MegaCrit.Sts2.Core.Logging;
using MegaCrit.Sts2.Core.Nodes.CommonUi;
using MegaCrit.Sts2.Core.Nodes;
using MegaCrit.Sts2.Core.Nodes.Debug;
using MegaCrit.Sts2.Core.Nodes.Screens.Capstones;
using MegaCrit.Sts2.Core.Nodes.Screens.Map;
using MegaCrit.Sts2.Core.Nodes.Screens.Overlays;
using MegaCrit.Sts2.Core.Runs;

namespace Ninefold.Sim;

internal sealed partial class SimHudOverlay : CanvasLayer
{
    private static readonly Key ToggleKey = Enum.TryParse(
        System.Environment.GetEnvironmentVariable("NINEFOLD_HUD_TOGGLE_KEY"), true, out Key key) && Enum.IsDefined(key)
        ? key : Key.F8;
    private static readonly Color Background = new("#1b263b");
    private static readonly Color Surface = new("#233148");
    private static readonly Color Surface2 = new("#2d3e59");
    private static readonly Color Hover = new("#374b68");
    private static readonly Color Inset = new("#162033");
    private static readonly Color Border = new("#485e80");
    private static readonly Color BorderStrong = new("#667e9f");
    private static readonly Color Ink = new("#f1f5f9");
    private static readonly Color Secondary = new("#d4deeb");
    private static readonly Color Muted = new("#b4c3d8");
    private static readonly Color Accent = new("#34d399");
    private static readonly Color Sky = new("#38bdf8");
    private static readonly Color Warning = new("#fbbf24");
    private static readonly Color Danger = new("#fda4af");
    private readonly StyleBoxFlat _dotStyle = Box(Accent, Accent, 6, 0, 0);
    private readonly List<Button> _speedButtons = new();
    private sealed record BoardRow(PanelContainer Panel, Label Rank, Label Name, ProgressBar Bar, Label Rate, Label Runs);
    private readonly List<BoardRow> _boardRows = new();
    private PanelContainer _leaderboardPopup = null!;
    private OptionButton _boardCategory = null!;
    private OptionButton _boardCharacter = null!;
    private VBoxContainer _fullBoard = null!;
    private HttpRequest? _boardRequest;
    private string _leaderboardApi = "";
    private static readonly string[] BoardCategories = { "", "spirenet", "llm_bot", "llm" };
    private static readonly string[] BoardCharacters = { "", "IRONCLAD", "SILENT", "REGENT", "NECROBINDER", "DEFECT", "FOOL" };
    private readonly List<ScrollContainer> _scrollAreas = new();
    private readonly List<(PanelContainer Panel, Label[] Cells)> _callRows = new();
    private sealed record Inspection(string Key, string Title, string Badge, string Description);
    private readonly List<Button> _deckPills = new();
    private readonly List<Button> _itemPills = new();
    private readonly Dictionary<Button, Inspection> _inspections = new();
    private bool? _interactive;
    private bool? _runControlsAvailable;
    private bool _takeoverAvailable;
    private double _speed;
    private string? _status;
    private bool _drifting;
    private JsonArray? _previousBoard;
    private JsonArray? _previousCalls;
    private readonly List<Button> _buttons = new();
    private Control? _content;
    private Control _side = null!;
    private Control _bottom = null!;
    private SimArenaLayout? _arena;
    private Label _agent = null!;
    private ColorRect _team = null!;
    private Label _run = null!;
    private Label _location = null!;
    private Label _state = null!;
    private PanelContainer _lockBadge = null!;
    private Label _boardEmpty = null!;
    private Label _callsEmpty = null!;
    private VBoxContainer _callList = null!;
    private Label _tokenHeader = null!;
    private JsonObject? _previousBuild;
    private Label _deckEmpty = null!;
    private Label _deckStats = null!;
    private HFlowContainer _deckFlow = null!;
    private HBoxContainer _itemRow = null!;
    private ScrollContainer _itemScroll = null!;
    private ScrollContainer _deckScroll = null!;
    private Label _notice = null!;
    private RichTextLabel _thinking = null!;
    private Button _pause = null!;
    private Button _step = null!;
    private Button _choicePause = null!;
    private Button _takeover = null!;
    private Button? _return;
    private string? _session;
    private bool _returnAvailable;
    private Font? _regular;
    private Font? _bold;
    private Font? _italic;
    private bool _expanded = true;
    private bool _ready;
    private bool _paused;
    private bool _waitingStart;
    private bool _pauseOnChoice = true;
    private long _pendingControlSeq;
    private string _pauseReason = "";
    private string _plannedAction = "";
    private PanelContainer _inspector = null!;
    private Label _inspectorTitle = null!;
    private Label _inspectorBadge = null!;
    private RichTextLabel _inspectorDescription = null!;
    private string? _inspectionKey;
    private SimMapOverlay? _mapOverlay;
    private SimActionOverlay? _actionOverlay;
    private bool _awaitingReturn;
    private string _outcome = "";
    private long _nextUpdate;
    private string? _noticeText;
    private long _noticeUntil;
    private ProgressBar _evaluationBar = null!;
    private Label _evaluationLabel = null!;
    private JsonObject? _previousEvaluation;
    private Button _pacingButton = null!;
    private string _pacing = "human";

    internal void Build(SimArenaLayout? arena)
    {
        Name = "SimHudOverlay";
        Layer = 2;
        _regular = BundledFont(FontType.Regular, "noto_sans_mono_cjksc_regular_shared");
        _bold = BundledFont(FontType.Bold, "source_han_serif_sc_bold_shared");
        _italic = BundledFont(FontType.Italic, "source_han_serif_sc_medium_shared");

        _arena = arena;
        if (arena == null)
        {
            _content = Add(this, new Control { Name = "HudContent" });
            _content.SetAnchorsAndOffsetsPreset(Control.LayoutPreset.FullRect);
            _side = Panel(_content, 1, 0, 1, 1, -434, 10, -10, -32);
            _bottom = Panel(_content, 0, 1, 1, 1, 10, -252, -444, -32);
        }
        else
        {
            _side = PanelContents(arena.RightPanel, 12);
            _bottom = PanelContents(arena.BottomPanel, 0);
        }

        var column = Add(_side, new VBoxContainer());
        column.AddThemeConstantOverride("separation", 10);

        var statusCard = Card(column);
        var statusRow = Row(statusCard);
        var heading = Label(statusRow, "选手状态", 16, Secondary, bold: true);
        heading.SizeFlagsHorizontal = Control.SizeFlags.ExpandFill;
        var dot = Add(statusRow, new Panel
        {
            CustomMinimumSize = new Vector2(9, 9),
            SizeFlagsVertical = Control.SizeFlags.ShrinkCenter,
        });
        dot.AddThemeStyleboxOverride("panel", _dotStyle);
        _state = Badge(statusRow, "AI 托管", Accent, 93);
        _lockBadge = (PanelContainer)Badge(statusRow, "竞技锁定", Sky, 62).GetParent();
        var pulse = CreateTween().SetLoops();
        pulse.TweenProperty(dot, "modulate:a", 0.45f, 0.8);
        pulse.TweenProperty(dot, "modulate:a", 1.0f, 0.8);
        var entrant = Row(statusCard);
        _team = Add(entrant, new ColorRect { Color = Accent, CustomMinimumSize = new Vector2(5, 0) });
        _agent = Label(entrant, "杀戮尖塔2模拟", 24, Ink, bold: true);
        _agent.SizeFlagsHorizontal = Control.SizeFlags.ExpandFill;
        var evaluation = Row(statusCard);
        evaluation.Name = "Evaluation";
        evaluation.CustomMinimumSize = new Vector2(0, 22);
        evaluation.AddThemeConstantOverride("separation", 6);
        _evaluationBar = Add(evaluation, new ProgressBar
        {
            Name = "WinProbability",
            MinValue = 0,
            MaxValue = 100,
            ShowPercentage = false,
            CustomMinimumSize = new Vector2(70, 14),
            SizeFlagsVertical = Control.SizeFlags.ShrinkCenter,
        });
        _evaluationLabel = Label(evaluation, "", 12, Muted);
        _evaluationLabel.SizeFlagsHorizontal = Control.SizeFlags.ExpandFill;
        evaluation.Hide();
        _run = Label(statusCard, "角色 —", 16, Secondary);
        _location = Label(statusCard, "种子 —", 16, Muted);

        var actions = Card(column);
        Label(actions, "快捷控制", 19, Ink, bold: true);
        var speedRow = Row(actions);
        foreach (double speed in Speeds)
            _speedButtons.Add(ActionButton(speedRow, FormattableString.Invariant($"{speed:F1}×"),
                () => ControlEvent("speed", speed)));
        var controls = Row(actions);
        _pause = ActionButton(controls, "暂停", () => ControlEvent(_paused ? "resume" : "pause"));
        _takeover = ActionButton(controls, "人工接管", () =>
            ControlEvent(SimHost.NativeOwnsWrites ? "takeover.exit" : "takeover.enter"));
        ActionButton(controls, arena != null ? $"全屏 [{ToggleKey}]" : $"收起 [{ToggleKey}]", () => Toggle());
        var pacing = Row(actions);
        _step = ActionButton(pacing, "单步推进", () => ControlEvent("step"));
        _choicePause = ActionButton(pacing, "选择停顿：开", () => ControlEvent("toggle_choice_pause"));
        _pacingButton = ActionButton(pacing, "节奏：拟人", CyclePacing);
        if (arena != null)
        {
            if (SimHost.Persistent)
                _return = ActionButton(actions, "结束并返回大厅", arena.ReturnToLobby, danger: true, always: true);
            else
                ActionButton(actions, "结束并返回大厅", () => ControlEvent("abort"), danger: true);
        }
        _notice = Label(actions, "", 15, Warning);
        _notice.Hide();

        var stream = Card(column);
        ((Control)stream.GetParent()).SizeFlagsVertical = Control.SizeFlags.ExpandFill;
        Label(stream, "决策依据", 19, Ink, bold: true);
        var inset = Add(stream, new PanelContainer { SizeFlagsVertical = Control.SizeFlags.ExpandFill });
        inset.AddThemeStyleboxOverride("panel", Box(Inset, Border, 10, 10, 8));
        _thinking = Add(inset, new RichTextLabel
        {
            Name = "Thinking",
            Text = "等待决策",
            ScrollActive = true,
            ScrollFollowing = true,
            MouseForcePassScrollEvents = false,
            FocusMode = Control.FocusModeEnum.None,
            CustomMinimumSize = new Vector2(0, 92),
        });
        SetFont(_thinking, "normal_font", _regular);
        SetFont(_thinking, "bold_font", _bold);
        SetFont(_thinking, "italics_font", _italic);
        SetFont(_thinking, "bold_italics_font", _italic);
        SetFont(_thinking, "mono_font", _regular);
        _thinking.AddThemeFontSizeOverride("normal_font_size", 16);
        _thinking.AddThemeConstantOverride("line_separation", 4);
        _thinking.AddThemeColorOverride("default_color", Secondary);

        var rankings = Card(column);
        var rankingHeader = Row(rankings);
        var rankingTitle = Label(rankingHeader, "胜率榜单", 19, Ink, bold: true);
        rankingTitle.SizeFlagsHorizontal = Control.SizeFlags.ExpandFill;
        ActionButton(rankingHeader, "展开", OpenLeaderboard);
        _boardEmpty = Label(rankings, "暂无已完成对局", 15, Muted);
        for (int index = 0; index < 5; index++)
        {
            BoardRow row = CreateBoardRow(rankings, compact: true);
            row.Panel.Hide();
            _boardRows.Add(row);
        }
        BuildLeaderboardPopup();

        var bottom = Row(_bottom);
        var calls = Card(bottom, expand: true);
        var deck = Card(bottom, expand: true);
        calls.AddThemeConstantOverride("separation", 4);
        deck.AddThemeConstantOverride("separation", 4);
        Label(calls, "决策日志", 19, Ink, bold: true);
        Label(deck, "当前构筑总览", 19, Ink, bold: true);
        _deckStats = Label(deck, "牌组 0  ·  升级 0  ·  遗物 0  ·  药水 0  ·  金币 0", 15, Secondary);
        _itemScroll = Add(deck, new ScrollContainer
        {
            VerticalScrollMode = ScrollContainer.ScrollMode.Disabled,
            CustomMinimumSize = new Vector2(0, 36),
            MouseForcePassScrollEvents = false,
        });
        _scrollAreas.Add(_itemScroll);
        _itemRow = Row(_itemScroll);
        _deckScroll = Add(deck, new ScrollContainer
        {
            SizeFlagsVertical = Control.SizeFlags.ExpandFill,
            HorizontalScrollMode = ScrollContainer.ScrollMode.Disabled,
            CustomMinimumSize = new Vector2(0, 68),
            MouseForcePassScrollEvents = false,
        });
        _scrollAreas.Add(_deckScroll);
        _deckFlow = Add(_deckScroll, new HFlowContainer { SizeFlagsHorizontal = Control.SizeFlags.ExpandFill });
        var (_, headers) = CallRow(calls, true);
        var columnTitles = new[] { "序号", "中文动作", "耗时", "Token", "状态" };
        for (int i = 0; i < columnTitles.Length; i++) headers[i].Text = columnTitles[i];
        _tokenHeader = headers[3];
        _tokenHeader.Hide();
        var callScroll = Add(calls, new ScrollContainer
        {
            SizeFlagsVertical = Control.SizeFlags.ExpandFill,
            HorizontalScrollMode = ScrollContainer.ScrollMode.Disabled,
            VerticalScrollMode = ScrollContainer.ScrollMode.Auto,
            MouseForcePassScrollEvents = false,
        });
        _scrollAreas.Add(callScroll);
        _callList = Add(callScroll, new VBoxContainer { SizeFlagsHorizontal = Control.SizeFlags.ExpandFill });
        _callList.AddThemeConstantOverride("separation", 4);
        _callsEmpty = Label(_callList, "等待调用", 15, Muted);
        _deckEmpty = Label(deck, "暂无牌组", 15, Muted);
        _deckScroll.Hide();
        _itemScroll.Hide();
        BuildInspector();
        _ready = true;
        SetSpeed(1);
        Log.Info($"[ninefold] HUD mounted layer={Layer} zhs={_regular != null}/{_bold != null}/{_italic != null} toggle={ToggleKey}", 0);
    }

    private static readonly double[] Speeds = { 1.0, 1.5, 2.0 };

    private static HBoxContainer Row(Node parent)
    {
        var row = Add(parent, new HBoxContainer());
        row.AddThemeConstantOverride("separation", 8);
        return row;
    }

    private static VBoxContainer Card(Node parent, bool expand = false)
    {
        var panel = Add(parent, new PanelContainer());
        if (expand) panel.SizeFlagsHorizontal = panel.SizeFlagsVertical = Control.SizeFlags.ExpandFill;
        panel.AddThemeStyleboxOverride("panel", Box(Surface, Border, 10, 12, 10));
        var content = Add(panel, new VBoxContainer());
        content.AddThemeConstantOverride("separation", 7);
        return content;
    }

    private Label Badge(Node parent, string caption, Color color, int width = 0)
    {
        var panel = Add(parent, new PanelContainer { SizeFlagsVertical = Control.SizeFlags.ShrinkCenter });
        panel.AddThemeStyleboxOverride("panel", Box(Inset, Border, 14, 7, 3));
        var label = Label(panel, caption, 14, color, bold: true);
        label.HorizontalAlignment = HorizontalAlignment.Center;
        label.CustomMinimumSize = new Vector2(width, 0);
        return label;
    }

    private (PanelContainer Panel, Label[] Cells) CallRow(Node parent, bool header)
    {
        var panel = Add(parent, new PanelContainer { Visible = header });
        panel.AddThemeStyleboxOverride("panel", Box(header ? Surface2 : Inset, header ? Border : Inset, 5, 7, 0));
        var row = Row(panel);
        var widths = new[] { 40, 0, 56, 55, 42 };
        var labels = new Label[widths.Length];
        for (int index = 0; index < labels.Length; index++)
        {
            labels[index] = Label(row, "", 15, header ? Ink : Secondary, bold: header);
            labels[index].CustomMinimumSize = new Vector2(widths[index], 0);
            if (widths[index] == 0) labels[index].SizeFlagsHorizontal = Control.SizeFlags.ExpandFill;
        }
        return (panel, labels);
    }

    private static StyleBoxFlat Box(Color background, Color border, int radius, int horizontal, int vertical)
    {
        var style = new StyleBoxFlat
        {
            BgColor = background,
            BorderColor = border,
            ContentMarginLeft = horizontal,
            ContentMarginRight = horizontal,
            ContentMarginTop = vertical,
            ContentMarginBottom = vertical,
        };
        style.SetBorderWidthAll(1);
        style.SetCornerRadiusAll(radius);
        return style;
    }

    private static MarginContainer PanelContents(Control panel, int horizontal)
    {
        var contents = Add(panel, new MarginContainer());
        contents.SetAnchorsAndOffsetsPreset(Control.LayoutPreset.FullRect);
        contents.AddThemeConstantOverride("margin_left", horizontal);
        contents.AddThemeConstantOverride("margin_right", horizontal);
        contents.AddThemeConstantOverride("margin_top", 10);
        contents.AddThemeConstantOverride("margin_bottom", 12);
        return contents;
    }

    internal void HideContent()
    {
        CloseLeaderboard();
        _side?.Hide();
        _bottom?.Hide();
        _inspector?.Hide();
        if (IsInstanceValid(_mapOverlay)) _mapOverlay!.Hide();
        if (IsInstanceValid(_actionOverlay)) _actionOverlay!.UpdatePreview(null, false);
        RenderEvaluation(null);
    }

    internal void Release()
    {
        CloseLeaderboard();
        _arena?.Stage?.ClearStage();
        if (_arena != null) _arena.Stage = null;
        _ready = false;
        _side?.QueueFree();
        _bottom?.QueueFree();
        if (IsInstanceValid(_mapOverlay)) _mapOverlay!.QueueFree();
        if (IsInstanceValid(_actionOverlay)) _actionOverlay!.QueueFree();
        QueueFree();
    }

    private static T Add<T>(Node parent, T child) where T : Control
    {
        child.MouseFilter = Control.MouseFilterEnum.Ignore;
        parent.AddChild(child);
        return child;
    }

    private static MarginContainer Panel(Control parent, float left, float top, float right, float bottom,
        float offsetLeft, float offsetTop, float offsetRight, float offsetBottom)
    {
        var panel = Add(parent, new PanelContainer { ClipContents = true });
        panel.AnchorLeft = left;
        panel.AnchorTop = top;
        panel.AnchorRight = right;
        panel.AnchorBottom = bottom;
        panel.OffsetLeft = offsetLeft;
        panel.OffsetTop = offsetTop;
        panel.OffsetRight = offsetRight;
        panel.OffsetBottom = offsetBottom;
        panel.AddThemeStyleboxOverride("panel", Box(Background, Border, 10, 0, 0));
        var padding = Add(panel, new MarginContainer());
        foreach (string edge in new[] { "left", "right", "top", "bottom" })
            padding.AddThemeConstantOverride("margin_" + edge, 10);
        return padding;
    }

    private Label Label(Node parent, string text, int size, Color color, bool bold = false)
    {
        var label = Add(parent, new Label
        {
            Text = text, ClipText = true,
            TextOverrunBehavior = TextServer.OverrunBehavior.TrimEllipsis,
        });
        SetFont(label, "font", bold ? _bold : _regular);
        label.AddThemeFontSizeOverride("font_size", size);
        label.AddThemeColorOverride("font_color", color);
        return label;
    }

    private Button ActionButton(Node parent, string caption, Action action, bool danger = false, bool always = false)
    {
        var button = Add(parent, new Button
        {
            Text = caption,
            FocusMode = Control.FocusModeEnum.None,
            ActionMode = BaseButton.ActionModeEnum.Press,
            SizeFlagsHorizontal = Control.SizeFlags.ExpandFill,
            CustomMinimumSize = new Vector2(0, 36),
        });
        button.MouseFilter = Control.MouseFilterEnum.Stop;
        SetFont(button, "font", _regular);
        button.AddThemeFontSizeOverride("font_size", 16);
        button.AddThemeColorOverride("font_color", danger ? Danger : Ink);
        button.AddThemeColorOverride("font_hover_color", Ink);
        button.AddThemeColorOverride("font_pressed_color", Ink);
        button.AddThemeColorOverride("font_disabled_color", Muted);
        button.AddThemeStyleboxOverride("normal", Box(danger ? new Color("#592c3a") : Surface2,
            danger ? new Color("#a45d70") : Border, 10, 7, 4));
        button.AddThemeStyleboxOverride("hover", Box(danger ? new Color("#713343") : Hover,
            danger ? Danger : BorderStrong, 10, 7, 4));
        button.AddThemeStyleboxOverride("pressed", Box(danger ? new Color("#713343") : Surface2,
            danger ? Danger : Accent, 10, 7, 4));
        button.AddThemeStyleboxOverride("disabled", Box(Background, Border, 10, 7, 4));
        button.Pressed += () =>
        {
            if (always || Interactive()) action();
        };
        if (always) button.MouseFilter = Control.MouseFilterEnum.Stop;
        else _buttons.Add(button);
        return button;
    }

    private void SetSpeed(double speed)
    {
        if (_speed == speed) return;
        _speed = speed;
        for (int index = 0; index < _speedButtons.Count; index++)
        {
            bool active = speed == Speeds[index];
            var button = _speedButtons[index];
            button.AddThemeStyleboxOverride("normal", Box(active ? new Color("#17664f") : Surface2,
                active ? Accent : Border, 10, 7, 4));
            button.AddThemeStyleboxOverride("hover", Box(active ? new Color("#216f59") : Hover,
                active ? Accent : BorderStrong, 10, 7, 4));
        }
    }

    private static void SetFont(Control control, string slot, Font? font)
    {
        if (font != null) control.AddThemeFontOverride(slot, font);
    }

    private static Font? BundledFont(FontType type, string resource) =>
        FontManager.GetSubstituteFont("zhs", type) ?? ResourceLoader.Load<Font>($"res://themes/fonts/zhs/{resource}.tres");

    private static bool ModalOrTransition() => NDevConsole.IsConsoleVisible || SimHost.NativeTransition
        || NModalContainer.Instance?.OpenModal != null || RunManager.Instance.IsPaused;
    private static bool CoveredByNativeScreen() => NMapScreen.Instance?.IsOpen == true
        || NCapstoneContainer.Instance?.InUse == true || NOverlayStack.Instance?.ScreenCount > 0
        || SimFlows.NativeSelectionPending;
    private bool Interactive() => (_arena?.RightPanel.Visible ?? _expanded)
        && (_arena != null || _awaitingReturn
            || (!ModalOrTransition() && !SimHost.NativeGesture && !CoveredByNativeScreen()));

    internal static bool IsToggleKey(InputEventKey input) =>
        input.Keycode == ToggleKey && !input.CtrlPressed && !input.ShiftPressed && !input.AltPressed && !input.MetaPressed;

    internal static bool HotkeyMatches(InputEventKey input)
    {
        if (!IsToggleKey(input)) return false;
        if (InputMap.GetActions().Any(action => InputMap.EventIsAction(input, action, exactMatch: true))) return false;
        if (NInputManager.Instance is { } manager)
            foreach (string field in new[] { "_mKbInputMap", "_fKbInputMap", "_debugInputMap" })
                if (AccessTools.Field(typeof(NInputManager), field)?.GetValue(manager) is System.Collections.IDictionary map
                    && (map.Contains(input.Keycode) || map.Values.Cast<object>().Contains(input.Keycode))) return false;
        return true;
    }

    internal bool Toggle()
    {
        if (!_ready) return false;
        if (_arena != null)
        {
            CloseLeaderboard();
            _arena.Toggle();
            return true;
        }
        if (!_awaitingReturn && (ModalOrTransition() || SimHost.NativeGesture)) return false;
        SimHudFeed.InvalidateVisuals();
        CloseLeaderboard();
        _expanded = !_expanded;
        _content!.Visible = _expanded;
        Log.Info($"[ninefold] HUD {(_expanded ? "expanded" : "hidden")}", 0);
        return true;
    }

    // Called before GUI routing as well as on each frame so gesture release cannot activate a HUD button.
    internal void UpdateHitTesting(bool mayEnable = false)
    {
        if (!_ready) return;
        bool returnAvailable = _arena?.RightPanel.Visible == true;
        if (_return != null && returnAvailable != _returnAvailable)
        {
            _returnAvailable = returnAvailable;
            _return.Disabled = !returnAvailable;
            _return.MouseFilter = returnAvailable ? Control.MouseFilterEnum.Stop : Control.MouseFilterEnum.Ignore;
        }
        bool interactive = Interactive();
        if (interactive && !mayEnable) return;
        bool runControlsAvailable = interactive && !SimHost.HudRunEnded && !_awaitingReturn;
        bool takeoverAvailable = runControlsAvailable && !_waitingStart && SimHost.AllowHumanTakeover
            && !SimHost.NativeTransition && !SimHost.NativeGesture
            && SimHost.ControlMode is not ("entering" or "exiting");
        if (_interactive != interactive)
        {
            _interactive = interactive;
            var filter = interactive ? Control.MouseFilterEnum.Stop : Control.MouseFilterEnum.Ignore;
            foreach (Button button in _buttons)
            {
                if (button == _takeover || button == _pause || button == _step
                    || button == _choicePause || button == _pacingButton || _speedButtons.Contains(button)) continue;
                button.MouseFilter = filter;
                button.Disabled = !interactive;
            }
            foreach (var scroll in _scrollAreas)
            {
                scroll.MouseFilter = filter;
                scroll.GetHScrollBar().MouseFilter = filter;
                scroll.GetVScrollBar().MouseFilter = filter;
            }
            _thinking.MouseFilter = filter;
        }
        if (_runControlsAvailable != runControlsAvailable)
        {
            _runControlsAvailable = runControlsAvailable;
            SetControlAvailable(_pause, runControlsAvailable);
            SetControlAvailable(_step, runControlsAvailable);
            SetControlAvailable(_choicePause, runControlsAvailable);
            SetControlAvailable(_pacingButton, runControlsAvailable);
            foreach (Button button in _speedButtons)
                SetControlAvailable(button, runControlsAvailable);
        }
        if (_takeoverAvailable != takeoverAvailable || _takeover.Disabled == takeoverAvailable)
        {
            _takeoverAvailable = takeoverAvailable;
            SetControlAvailable(_takeover, takeoverAvailable);
        }
    }

    private static void SetControlAvailable(Button button, bool available)
    {
        button.Disabled = !available;
        button.MouseFilter = available ? Control.MouseFilterEnum.Stop : Control.MouseFilterEnum.Ignore;
    }

    internal void TrackSession(string? runId)
    {
        if (!_ready || runId == _session) return;
        CloseLeaderboard();
        _arena?.Stage?.ClearStage();
        _session = runId;
        _nextUpdate = 0;
        _noticeText = null;
        _pendingControlSeq = 0;
        if (IsInstanceValid(_mapOverlay)) _mapOverlay!.Hide();
        if (IsInstanceValid(_actionOverlay)) _actionOverlay!.UpdatePreview(null, false);
        RenderEvaluation(null);
        CloseInspector();
        foreach (var scroll in _scrollAreas)
        {
            scroll.ScrollHorizontal = 0;
            scroll.ScrollVertical = 0;
        }
        Render(new JsonObject());
    }

    internal void Update()
    {
        if (!_ready) return;
        if (_arena?.Stage is { Visible: true } stage && (_arena.PureHidden || _arena.InLobby || ModalOrTransition())) { _arena.CancelStageGesture(); stage.Hide(); stage.StopAudio(); }
        if (_content != null) _content.Visible = _expanded && !ModalOrTransition();
        _inspector.Visible = _inspectionKey != null && _bottom.IsVisibleInTree() && Interactive();
        if (_inspector.Visible)
        {
            var bottom = _bottom.GetGlobalRect();
            _inspector.Position = new Vector2(bottom.Position.X + 12, bottom.Position.Y - _inspector.Size.Y - 8);
        }
        UpdateHitTesting(mayEnable: true);
        long now = Stopwatch.GetTimestamp();
        if (_leaderboardPopup.Visible && (!Interactive() || SimHost.NativeGesture)) CloseLeaderboard();
        _notice.Visible = _noticeText != null && now < _noticeUntil;
        if (now >= _nextUpdate)
        {
            _nextUpdate = now + Stopwatch.Frequency / 12;
            if (SimHudFeed.Take() is { } data) Render(data);
            UpdateControlLabels();
        }
        UpdateViewerVisuals();
    }

    private void UpdateViewerVisuals()
    {
        Viewport? viewport = SimArenaLayout.GameViewport ?? NGame.Instance?.GetViewport();
        if (viewport != null && !IsInstanceValid(_actionOverlay))
        {
            _actionOverlay = new SimActionOverlay();
            viewport.AddChild(_actionOverlay);
            _actionOverlay.SetAnchorsAndOffsetsPreset(Control.LayoutPreset.FullRect);
        }
        bool aiViewer = _session != null && SimHost.Phase == "in_run" && SimHost.AiOwnsWrites
            && _expanded && _arena?.PureHidden != true && !ModalOrTransition() && !SimHost.NativeGesture;
        var visuals = aiViewer ? SimHudFeed.CurrentVisuals() : null;
        if (IsInstanceValid(_actionOverlay))
            _actionOverlay!.UpdatePreview(visuals?["actionPreview"] as JsonObject,
                aiViewer && !_paused && !SimFlows.NativeSelectionPending && NCapstoneContainer.Instance?.InUse != true);
        SimMapOverlay.Sync(ref _mapOverlay, visuals?["mapPlan"] as JsonObject, _regular);
        RenderEvaluation(CombatManager.Instance.IsInProgress ? visuals?["evaluation"] as JsonObject : null);
    }

    internal void NotifyMouseMotion() => _actionOverlay?.MouseMoved();

    private void RenderEvaluation(JsonObject? evaluation)
    {
        if (_evaluationBar == null || ReferenceEquals(evaluation, _previousEvaluation)) return;
        _previousEvaluation = evaluation;
        var row = _evaluationBar.GetParent<Control>();
        row.Visible = evaluation != null;
        if (evaluation == null) return;
        double? probability = Number(evaluation, "winProb");
        _evaluationBar.Visible = probability is >= 0 and <= 1;
        if (_evaluationBar.Visible) _evaluationBar.Value = probability!.Value * 100;
        var details = new List<string>();
        if (_evaluationBar.Visible) details.Add(FormattableString.Invariant($"胜率 {probability:P0}"));
        if (Number(evaluation, "value") is double value && double.IsFinite(value))
            details.Add(FormattableString.Invariant($"估值 {value:+0.##;-0.##;0}"));
        if (Number(evaluation, "postCombatHp") is double hp && double.IsFinite(hp))
            details.Add(FormattableString.Invariant($"战后 HP {hp:0}"));
        else if (Number(evaluation, "postCombatHpRatio") is double ratio && ratio is >= 0 and <= 1)
            details.Add(FormattableString.Invariant($"战后 HP {ratio:P0}"));
        _evaluationLabel.Text = string.Join(" · ", details);
    }

    private void UpdateControlLabels()
    {
        _pause.Text = _waitingStart ? "开始模拟" : _paused ? "继续" : "暂停";
        _choicePause.Text = _pauseOnChoice ? "选择停顿：开" : "选择停顿：关";
        _pacingButton.Text = "节奏：" + PacingCaption(_pacing);
        if (_return != null)
            _return.Text = _awaitingReturn ? "返回大厅（已结束）" : "结束并返回大厅";
        _takeover.Text = SimHost.NativeOwnsWrites ? "交还 AI" : "人工接管";
        var (state, color) = _awaitingReturn
            ? _outcome switch
            {
                "victory" => ("已结束 · 胜利", Accent),
                "defeat" => ("已结束 · 战败", Danger),
                _ => ("已结束", Secondary),
            }
            : _waitingStart ? ("已就绪 · 点击单步或继续", Accent)
            : SimHost.ControlMode switch
        {
            "entering" => ("正在接管", Warning),
            "human_takeover" => ("人工接管", Sky),
            "exiting" => ("正在交还 AI", Warning),
            _ when _paused => (_pauseReason switch
            {
                "choice" => _plannedAction.Length > 0 ? $"选择停顿 · 拟执行：{_plannedAction}" : "选择停顿",
                "first_combat" => "首战就绪 · 点击单步或继续",
                "step" => "单步待命",
                _ => "已暂停",
            }, Warning),
            _ => ("AI 托管", Accent),
        };
        _lockBadge.Visible = !SimHost.AllowHumanTakeover;
        if (_status != state)
        {
            _status = _state.Text = state;
            _state.TooltipText = state;
            _state.AddThemeColorOverride("font_color", color);
            _dotStyle.BgColor = _dotStyle.BorderColor = color;
        }
    }

    private void ControlEvent(string action, double? scale = null, string? pacing = null)
    {
        if (action.StartsWith("takeover.", StringComparison.Ordinal) && !_takeoverAvailable) return;
        var reply = SimHost.QueueHudControl(action, scale, pacing);
        if (reply["error"] != null)
        {
            ShowNotice("控制未受理");
            return;
        }
        if (action is "pause" or "takeover.enter" or "step") _arena?.Stage?.InvalidateAudio();
        _pendingControlSeq = SimHost.Number<long>(reply, "seq") ?? _pendingControlSeq;
        switch (action)
        {
            case "resume":
                SetWaitingStart(false);
                _paused = false;
                break;
            case "pause":
            case "step":
                if (action == "step") SetWaitingStart(false);
                _paused = true;
                _pauseReason = action == "step" ? "step" : "manual";
                break;
            case "speed":
                if (scale is double speed) SetSpeed(speed);
                break;
            case "set_pacing":
                if (pacing != null) _pacing = pacing;
                break;
            case "toggle_choice_pause":
                _pauseOnChoice = !_pauseOnChoice;
                if (!_pauseOnChoice && _pauseReason == "choice") _paused = false;
                break;
        }
        UpdateControlLabels();
    }

    private void CyclePacing()
    {
        string[] profiles = SimHost.PacingProfiles;
        int index = Array.IndexOf(profiles, _pacing);
        ControlEvent("set_pacing", pacing: profiles[(index + 1) % profiles.Length]);
    }

    private static string PacingCaption(string pacing) => pacing switch
    {
        "slow" => "慢放",
        "human" => "拟人",
        "brisk" => "紧凑",
        "instant" => "全速",
        _ => "拟人",
    };

    private void SetWaitingStart(bool waiting)
    {
        if (_waitingStart == waiting) return;
        _waitingStart = waiting;
        _pause.AddThemeStyleboxOverride("normal", Box(waiting ? new Color("#17664f") : Surface2,
            waiting ? Accent : Border, 10, 7, 4));
        _pause.AddThemeStyleboxOverride("hover", Box(waiting ? new Color("#216f59") : Hover,
            waiting ? Accent : BorderStrong, 10, 7, 4));
    }

    private void ShowNotice(string message)
    {
        _noticeText = _notice.Text = message;
        _noticeUntil = Stopwatch.GetTimestamp() + 4 * Stopwatch.Frequency;
    }

    private void Render(JsonObject data)
    {
        if (_arena is { PureHidden: false, InLobby: false } && !ModalOrTransition())
        {
            var companion = data["companion"] as JsonObject;
            if (companion != null && _arena.Stage == null)
            {
                _arena.Stage = new SimCompanionStage();
                AddChild(_arena.Stage);
                _arena.Stage.Build(_regular, muted => ControlEvent(muted ? "companion.mute" : "companion.unmute"));
            }
            _arena.Stage?.Snapshot(_session, companion);
        }
        var meta = data["runMeta"] as JsonObject ?? new JsonObject();
        var summary = data["summary"] as JsonObject ?? new JsonObject();
        string algorithm = Text(meta, "agent", "杀戮尖塔2模拟");
        string entrant = Text(meta, "participant");
        _agent.Text = entrant.Length == 0 ? algorithm : $"{entrant} · {algorithm}";
        _agent.TooltipText = Text(meta, "model", _agent.Text);
        _team.Color = Color.FromString(Text(meta, "color"), Accent);
        string hp = IntegerText(summary, "hp");
        if (Number(summary, "maxHp") != null) hp += "/" + IntegerText(summary, "maxHp");
        _run.Text = $"{CharacterName(Text(meta, "character", "—"))}  ·  A{IntegerText(meta, "ascension", "0")}"
            + $"  ·  第 {IntegerText(summary, "floor")} 层  ·  HP {hp}  ·  {IntegerText(summary, "steps", "0")} 步";
        _run.TooltipText = _run.Text;
        _location.Text = $"种子 {Text(meta, "seed", "—")}  ·  {Text(summary, "room", "—")}";
        _location.TooltipText = _location.Text;
        _awaitingReturn = SimHost.Value<bool>(data, "awaitingReturn") == true;
        if (_awaitingReturn || (SimHost.Number<long>(data, "ackHudSeq") ?? 0) >= _pendingControlSeq)
        {
            _paused = SimHost.Value<bool>(meta, "paused") == true;
            _pauseOnChoice = SimHost.Value<bool>(meta, "pauseOnChoice") ?? true;
            _pauseReason = Text(data, "pauseReason");
            SetWaitingStart(SimHost.Value<bool>(meta, "waitingStart") == true);
            SetSpeed(Number(meta, "requestedSpeed") ?? Number(meta, "speed") ?? 1);
            _pacing = Text(meta, "pacing", "human");
        }
        _plannedAction = Text(data, "plannedAction");
        _outcome = Text(meta, "outcome");
        _tokenHeader.Visible = SimHost.Value<bool>(meta, "isLlm") == true;

        _leaderboardApi = Text(meta, "leaderboardApi", OS.GetEnvironment("SL2_ARENA_API_URL"));
        var board = data["winRates"] as JsonArray;
        var calls = data["callLogs"] as JsonArray;
        if (!JsonNode.DeepEquals(board, _previousBoard)) RenderBoard(_previousBoard = board);
        if (!JsonNode.DeepEquals(calls, _previousCalls)) RenderCalls(_previousCalls = calls);
        var build = data["build"] as JsonObject;
        if (!JsonNode.DeepEquals(_previousBuild, build))
        {
            _previousBuild = build;
            RenderDeck(build ?? new JsonObject());
        }
        string drift = Text(data, "driftAlert");
        if (_drifting != (drift.Length > 0))
        {
            _drifting = drift.Length > 0;
            _thinking.AddThemeColorOverride("default_color", _drifting ? Warning : Secondary);
        }
        string text = drift.Length > 0 ? $"重放漂移 · {drift}\n\n" : "";
        string synopsis = Text(summary, "decision");
        string thinking = Text(data, "thinking");
        if (SimHost.NativeOwnsWrites)
            text += "人工操作中";
        else
        {
            if (_plannedAction.Length > 0) text += $"拟执行：{_plannedAction}\n";
            if (synopsis.Length > 0) text += $"摘要 · {synopsis}\n\n";
            if (thinking.Length > 0) text += $"思考流\n{thinking}\n\n";
            if (summary["topCandidates"] is JsonArray { Count: > 0 } candidates)
            {
                text += "候选动作\n";
                foreach (var item in candidates)
                {
                    if (item is not JsonObject candidate) continue;
                    double score = Number(candidate, "score") ?? 0;
                    text += FormattableString.Invariant($"{score:+0.##;-0.##;0}  {Text(candidate, "action")}\n");
                }
            }
            text = text.TrimEnd();
            if (text.Length == 0) text = "等待决策";
        }
        if (_thinking.Text != text)
        {
            _thinking.ScrollFollowing = thinking.StartsWith("思考中…", StringComparison.Ordinal);
            _thinking.Text = text;
        }
        string notice = Text(data, "controlNotice");
        if (notice.Length > 0 && notice != _noticeText) ShowNotice(notice);
        if (notice.Length == 0 && !_notice.Visible) _noticeText = null;
    }

    private static string Text(JsonObject source, string key, string fallback = "") =>
        source[key] is JsonValue value ? value.ToString() : fallback;

    private BoardRow CreateBoardRow(Node parent, bool compact)
    {
        var panel = Add(parent, new PanelContainer());
        panel.AddThemeStyleboxOverride("panel", Box(Inset, Border, 8, 7, 4));
        var row = Row(panel);
        var rank = Label(row, "", 14, Ink, bold: true);
        rank.CustomMinimumSize = new Vector2(35, 0);
        var name = Label(row, "", compact ? 14 : 18, Ink);
        name.SizeFlagsHorizontal = Control.SizeFlags.ExpandFill;
        var bar = Add(row, new ProgressBar
        {
            MaxValue = 100, ShowPercentage = false,
            SizeFlagsHorizontal = compact ? Control.SizeFlags.Fill : Control.SizeFlags.ExpandFill,
            SizeFlagsVertical = Control.SizeFlags.ShrinkCenter,
            CustomMinimumSize = new Vector2(compact ? 40 : 130, 10),
        });
        bar.AddThemeStyleboxOverride("background", Box(Background, Border, 6, 0, 0));
        var rate = Label(row, "", compact ? 14 : 20, Accent, bold: true);
        rate.CustomMinimumSize = new Vector2(compact ? 65 : 90, 0);
        rate.HorizontalAlignment = HorizontalAlignment.Right;
        var runs = Label(row, "", 13, Muted);
        runs.CustomMinimumSize = new Vector2(compact ? 50 : 72, 0);
        runs.HorizontalAlignment = HorizontalAlignment.Right;
        return new BoardRow(panel, rank, name, bar, rate, runs);
    }

    private void FillBoardRow(BoardRow row, JsonObject entry)
    {
        int rank = (int)(Number(entry, "rank") ?? 0);
        Color color = Color.FromString(Text(entry, "color"), Accent);
        double rate = 100 * (Number(entry, "win_rate") ?? 0);
        row.Panel.Show();
        row.Rank.Text = $"#{rank}";
        row.Rank.AddThemeColorOverride("font_color", RankColor(rank));
        row.Name.Text = Text(entry, "display_name", "—");
        row.Name.TooltipText = row.Name.Text;
        if (entry["characters"] is JsonArray characters)
            row.Name.TooltipText += $" · {Text(entry, "model_family")} · {string.Join(" / ", characters.Select(role => CharacterName(role?.ToString() ?? "")))}";
        row.Bar.Value = rate;
        row.Bar.AddThemeStyleboxOverride("fill", Box(color, color, 6, 0, 0));
        row.Rate.Text = FormattableString.Invariant($"{rate:F2}%");
        row.Rate.AddThemeColorOverride("font_color", color);
        row.Runs.Text = $"{IntegerText(entry, "runs", "0")} 局";
    }

    private void RenderBoard(JsonArray? entries)
    {
        _boardEmpty.Visible = entries == null || entries.Count == 0;
        for (int index = 0; index < _boardRows.Count; index++)
        {
            BoardRow row = _boardRows[index];
            JsonObject? entry = Entry(entries, index);
            row.Panel.Visible = entry != null;
            if (entry != null) FillBoardRow(row, entry);
        }
    }

    private void BuildLeaderboardPopup()
    {
        _leaderboardPopup = Add(this, new PanelContainer { Visible = false });
        _leaderboardPopup.SetAnchor(Side.Left, 0.17f);
        _leaderboardPopup.SetAnchor(Side.Right, 0.78f);
        _leaderboardPopup.SetAnchor(Side.Top, 0.13f);
        _leaderboardPopup.SetAnchor(Side.Bottom, 0.81f);
        _leaderboardPopup.OffsetLeft = _leaderboardPopup.OffsetTop = 0;
        _leaderboardPopup.OffsetRight = _leaderboardPopup.OffsetBottom = 0;
        _leaderboardPopup.MouseFilter = Control.MouseFilterEnum.Stop;
        _leaderboardPopup.AddThemeStyleboxOverride("panel", Box(Background, BorderStrong, 12, 18, 14));
        var column = Add(_leaderboardPopup, new VBoxContainer());
        var header = Row(column);
        var title = Label(header, "全局模拟胜率榜单", 23, Ink, bold: true);
        title.SizeFlagsHorizontal = Control.SizeFlags.ExpandFill;
        ActionButton(header, "关闭", CloseLeaderboard, always: true);
        var filters = Row(column);
        _boardCategory = BoardFilter(filters, new[] { "全部大类", "SpireNet 超级策略", "大模型算法", "实时语言模型" });
        _boardCharacter = BoardFilter(filters, BoardCharacters.Select(role => role.Length == 0 ? "全部角色" : CharacterName(role)));
        var scroll = Add(column, new ScrollContainer
        {
            HorizontalScrollMode = ScrollContainer.ScrollMode.Disabled,
            SizeFlagsVertical = Control.SizeFlags.ExpandFill,
        });
        scroll.MouseFilter = Control.MouseFilterEnum.Stop;
        scroll.MouseForcePassScrollEvents = false;
        _fullBoard = Add(scroll, new VBoxContainer { SizeFlagsHorizontal = Control.SizeFlags.ExpandFill });
    }

    private OptionButton BoardFilter(Node parent, IEnumerable<string> choices)
    {
        var button = Add(parent, new OptionButton { FocusMode = Control.FocusModeEnum.None });
        button.MouseFilter = Control.MouseFilterEnum.Stop;
        SetFont(button, "font", _regular);
        if (_regular != null) button.GetPopup().AddThemeFontOverride("font", _regular);
        foreach (string choice in choices) button.AddItem(choice);
        button.ItemSelected += _ => LoadLeaderboard();
        return button;
    }

    private void OpenLeaderboard()
    {
        _leaderboardPopup.Show();
        LoadLeaderboard();
    }

    private void CancelBoardRequest()
    {
        if (_boardRequest == null) return;
        _boardRequest.CancelRequest();
        _boardRequest.QueueFree();
        _boardRequest = null;
    }

    private void CloseLeaderboard()
    {
        _boardCategory?.GetPopup().Hide();
        _boardCharacter?.GetPopup().Hide();
        _leaderboardPopup?.Hide();
        CancelBoardRequest();
    }

    private void LoadLeaderboard()
    {
        CancelBoardRequest();
        foreach (Node child in _fullBoard.GetChildren())
        {
            _fullBoard.RemoveChild(child);
            child.QueueFree();
        }
        if (!Uri.TryCreate(_leaderboardApi, UriKind.Absolute, out Uri? api)
            || !api.IsLoopback || api.Scheme != Uri.UriSchemeHttp)
        {
            Label(_fullBoard, "本地榜单服务不可用", 16, Muted);
            return;
        }
        var loading = Label(_fullBoard, "正在读取榜单…", 16, Muted);
        string category = BoardCategories[_boardCategory.Selected];
        string role = BoardCharacters[_boardCharacter.Selected];
        string query = "sort=win_rate";
        if (category.Length > 0) query += "&category=" + category;
        if (role.Length > 0) query += "&character=" + role;
        var request = new HttpRequest { Timeout = 5, BodySizeLimit = 8 * 1024 * 1024 };
        AddChild(request);
        _boardRequest = request;
        request.RequestCompleted += (_, status, _, body) =>
        {
            if (_boardRequest != request) return;
            _boardRequest = null;
            request.QueueFree();
            JsonArray? entries = null;
            if (status == 200)
            {
                try { entries = (JsonNode.Parse(body) as JsonObject)?["entries"] as JsonArray; }
                catch (System.Text.Json.JsonException) { }
            }
            if (entries == null) loading.Text = "读取榜单失败";
            else if (entries.Count == 0) loading.Text = "当前筛选没有已完成对局";
            else
            {
                loading.Hide();
                foreach (JsonObject entry in entries.OfType<JsonObject>())
                    FillBoardRow(CreateBoardRow(_fullBoard, compact: false), entry);
            }
        };
        if (request.Request(api.GetLeftPart(UriPartial.Authority) + "/api/analytics/leaderboard?" + query) != Error.Ok)
        {
            CancelBoardRequest();
            loading.Text = "读取榜单失败";
        }
    }

    private void RenderCalls(JsonArray? entries)
    {
        int count = entries?.Count ?? 0;
        _callsEmpty.Visible = count == 0;
        while (_callRows.Count < count) _callRows.Add(CallRow(_callList, false));
        for (int index = 0; index < _callRows.Count; index++)
        {
            var (panel, cells) = _callRows[index];
            var entry = Entry(entries, index);
            panel.Visible = entry != null;
            if (entry == null) continue;
            cells[0].Text = "#" + IntegerText(entry, "actionSeq");
            cells[1].Text = Text(entry, "action", "—");
            cells[1].TooltipText = cells[1].Text;
            cells[2].Text = IntegerText(entry, "latencyMs") + " ms";
            bool isLlm = SimHost.Value<bool>(entry, "isLlm") == true;
            cells[3].Visible = isLlm;
            cells[3].Text = isLlm ? IntegerText(entry, "tokens") : "";
            cells[3].CustomMinimumSize = new Vector2(isLlm ? 55 : 0, 0);
            cells[4].Text = Text(entry, "status", "—");
            cells[4].AddThemeColorOverride("font_color", cells[4].Text switch
            {
                "完成" => Accent,
                "兜底" => Warning,
                "失败" => Danger,
                _ => Muted,
            });
        }
    }

    private void RenderDeck(JsonObject data)
    {
        _deckStats.Text = $"牌组 {IntegerText(data, "deckCount", "0")}  ·  攻 {IntegerText(data, "attack", "0")}/技 {IntegerText(data, "skill", "0")}/能 {IntegerText(data, "power", "0")}/状态诅咒 {IntegerText(data, "status_curse", "0")}"
            + $"  ·  升级 {IntegerText(data, "upgradedCount", "0")}  ·  遗物 {IntegerText(data, "relicCount", "0")}"
            + $"  ·  药水 {IntegerText(data, "potionCount", "0")}/{IntegerText(data, "potionSlots", "0")}  ·  金币 {IntegerText(data, "gold", "0")}";
        if (data["detailsTruncated"] is JsonValue truncated && truncated.TryGetValue<bool>(out bool cut) && cut)
            _deckStats.Text += "  ·  部分明细";
        _deckStats.TooltipText = _deckStats.Text;
        var relics = data["relics"] as JsonArray ?? new JsonArray();
        var potions = data["potions"] as JsonArray ?? new JsonArray();
        var relicDetails = data["relicDetails"] as JsonArray;
        var potionDetails = data["potionDetails"] as JsonArray;
        var newRelics = new HashSet<int>();
        if (data["newRelicIndices"] is JsonArray indices)
            foreach (var value in indices)
                if (value is JsonValue number && number.TryGetValue<int>(out int index)) newRelics.Add(index);

        int itemCount = relics.Count + potions.Count;
        _itemScroll.Visible = itemCount > 0;
        while (_itemPills.Count < itemCount) _itemPills.Add(InspectorPill(_itemRow));
        for (int index = 0; index < _itemPills.Count; index++)
        {
            if (index >= itemCount)
            {
                HidePill(_itemPills[index]);
                continue;
            }
            bool relic = index < relics.Count;
            string name = (relic ? relics[index] : potions[index - relics.Count])?.ToString() ?? "";
            var details = Entry(relic ? relicDetails : potionDetails, relic ? index : index - relics.Count);
            bool added = relic && (newRelics.Contains(index) || SimHost.Value<bool>(details ?? new(), "isNew") == true);
            string badge = relic
                ? details != null && SimHost.Value<bool>(details, "showCounter") == true
                    ? $"遗物 · 计数 {IntegerText(details, "counter")}" : "遗物"
                : "药水 · " + (details == null ? "—" : Text(details, "usage") switch
                {
                    "CombatOnly" => "仅限战斗", "AnyTime" => "随时使用",
                    "Automatic" => "自动生效", "None" => "不可主动使用",
                    var usage => usage.Length > 0 ? usage : "—",
                });
            SetPill(_itemPills[index], added ? $"+ {name}" : name, relic ? Warning : Sky,
                added ? Accent : null, new Inspection($"{relic}:{index}:{name}", name, badge,
                    details == null ? "" : Text(details, "desc")));
        }

        var entries = data["deck"] as JsonArray ?? new JsonArray();
        _deckEmpty.Visible = entries.Count == 0;
        _deckScroll.Visible = entries.Count > 0;
        while (_deckPills.Count < entries.Count) _deckPills.Add(InspectorPill(_deckFlow));
        for (int index = 0; index < _deckPills.Count; index++)
        {
            var pill = _deckPills[index];
            if (Entry(entries, index) is not { } entry)
            {
                HidePill(pill);
                continue;
            }
            bool upgraded = SimHost.Value<bool>(entry, "upgraded") == true;
            string name = Text(entry, "name");
            string count = IntegerText(entry, "count", "1");
            string caption = name + (upgraded ? " ↑" : "") + " ×" + count;
            var (type, ink) = Text(entry, "type") switch
            {
                "attack" => ("攻击", Danger), "skill" => ("技能", Sky), "power" => ("能力", Warning),
                _ => ("状态／诅咒", Muted),
            };
            string rarity = Text(entry, "rarity", "—") switch
            {
                "Basic" => "基础", "Common" => "普通", "Uncommon" => "罕见", "Rare" => "稀有",
                "Ancient" => "远古", "Event" => "事件", "Token" => "衍生", "Status" => "状态",
                "Curse" => "诅咒", "Quest" => "任务", "None" => "—", var value => value,
            };
            string badge = $"{type} · {rarity} · 费用 {Text(entry, "cost", "—")} · {(upgraded ? "已升级" : "未升级")} · ×{count}";
            SetPill(pill, caption, ink, upgraded ? Accent : null,
                new Inspection($"card:{type}:{name}:{upgraded}", name, badge, Text(entry, "desc")));
        }
        if (_inspectionKey != null)
        {
            var current = _inspections.Values.FirstOrDefault(item => item.Key == _inspectionKey);
            if (current != null) ShowInspection(current);
            else CloseInspector();
        }
    }

    private void BuildInspector()
    {
        _inspector = Add(this, new PanelContainer
        {
            Name = "BuildInspector", Visible = false, CustomMinimumSize = new Vector2(420, 0),
            ZIndex = 2,
        });
        _inspector.MouseFilter = Control.MouseFilterEnum.Stop;
        _inspector.AddThemeStyleboxOverride("panel", Box(Inset, BorderStrong, 10, 12, 10));
        var column = Add(_inspector, new VBoxContainer());
        column.AddThemeConstantOverride("separation", 6);
        var heading = Row(column);
        _inspectorTitle = Label(heading, "", 21, Ink, bold: true);
        _inspectorTitle.SizeFlagsHorizontal = Control.SizeFlags.ExpandFill;
        var close = ActionButton(heading, "关闭", CloseInspector);
        close.SizeFlagsHorizontal = Control.SizeFlags.ShrinkEnd;
        _inspectorBadge = Label(column, "", 15, Accent);
        _inspectorDescription = Add(column, new RichTextLabel
        {
            CustomMinimumSize = new Vector2(0, 126),
            AutowrapMode = TextServer.AutowrapMode.WordSmart,
            ScrollActive = true, MouseForcePassScrollEvents = false,
            FocusMode = Control.FocusModeEnum.None,
        });
        _inspectorDescription.MouseFilter = Control.MouseFilterEnum.Stop;
        SetFont(_inspectorDescription, "normal_font", _regular);
        _inspectorDescription.AddThemeFontSizeOverride("normal_font_size", 17);
        _inspectorDescription.AddThemeColorOverride("default_color", Secondary);
    }

    private Button InspectorPill(Node parent)
    {
        var pill = Add(parent, new Button
        {
            ActionMode = BaseButton.ActionModeEnum.Press,
            FocusMode = Control.FocusModeEnum.None,
        });
        SetFont(pill, "font", _regular);
        pill.AddThemeFontSizeOverride("font_size", 15);
        _buttons.Add(pill);
        SetControlAvailable(pill, Interactive());
        pill.Pressed += () =>
        {
            if (!Interactive() || !_inspections.TryGetValue(pill, out var item)) return;
            if (_inspectionKey == item.Key) CloseInspector();
            else ShowInspection(item);
        };
        return pill;
    }

    private void CloseInspector()
    {
        _inspectionKey = null;
        _inspector.Hide();
    }

    private void ShowInspection(Inspection item)
    {
        _inspectionKey = item.Key;
        _inspectorTitle.Text = _inspectorTitle.TooltipText = item.Title;
        _inspectorBadge.Text = _inspectorBadge.TooltipText = item.Badge;
        string description = string.IsNullOrWhiteSpace(item.Description) ? "暂无详细说明" : item.Description;
        if (_inspectorDescription.Text != description) _inspectorDescription.Text = description;
        _inspector.Show();
    }

    private void HidePill(Button pill)
    {
        _inspections.Remove(pill);
        pill.Hide();
    }

    private void SetPill(Button pill, string caption, Color ink, Color? border, Inspection item)
    {
        _inspections[pill] = item;
        pill.Show();
        pill.Text = caption;
        pill.TooltipText = caption;
        pill.AddThemeColorOverride("font_color", ink);
        pill.AddThemeColorOverride("font_hover_color", ink);
        pill.AddThemeColorOverride("font_pressed_color", ink);
        pill.AddThemeStyleboxOverride("normal", Box(Inset, border ?? ink.Darkened(0.36f), 12, 6, 2));
        pill.AddThemeStyleboxOverride("hover", Box(Hover, border ?? ink, 12, 6, 2));
        pill.AddThemeStyleboxOverride("pressed", Box(Surface2, Accent, 12, 6, 2));
    }

    private static JsonObject? Entry(JsonArray? entries, int index) =>
        entries != null && index < entries.Count ? entries[index] as JsonObject : null;

    private static Color RankColor(int rank) => rank switch
    {
        1 => Warning,
        2 => new Color("#93c5fd"),
        3 => new Color("#d8b4fe"),
        4 => new Color("#fdba74"),
        _ => Muted,
    };

    private static string CharacterName(string character) => character switch
    {
        "IRONCLAD" => "铁甲战士",
        "SILENT" => "静默猎手",
        "REGENT" => "储君",
        "NECROBINDER" => "亡灵契约师",
        "DEFECT" => "故障机器人",
        "FOOL" => "愚者",
        _ => character,
    };

    private static double? Number(JsonObject source, string key) =>
        source[key] is JsonValue value && value.TryGetValue<double>(out double number) ? number : null;

    private static string IntegerText(JsonObject source, string key, string fallback = "—") =>
        Number(source, key) is double number
            ? ((long)number).ToString(System.Globalization.CultureInfo.InvariantCulture) : fallback;
}
