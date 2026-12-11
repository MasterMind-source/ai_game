using System.Text.Json.Nodes;
using Godot;
using HarmonyLib;
using MegaCrit.Sts2.Core.Logging;
using MegaCrit.Sts2.Core.Nodes;
using MegaCrit.Sts2.Core.Nodes.Combat;
using MegaCrit.Sts2.Core.Nodes.Rooms;
using MegaCrit.Sts2.Core.Saves;

namespace Ninefold.Sim;

internal sealed partial class SimArenaLayout : Node
{
    internal static bool Requested =>
        System.Environment.GetEnvironmentVariable("NINEFOLD_ARENA_EMBED") == "1"
        && DisplayServer.GetName() != "headless";

    internal static SimArenaLayout? Instance { get; private set; }
    internal static SubViewport? GameViewport => NGame.Instance?.GetViewport() as SubViewport;
    private static readonly Vector2 SplitSize = new(1472, 828);
    private static readonly Vector2 FullSize = new(1920, 1080);
    private static readonly AccessTools.FieldRef<NPlayerHand, NCardPlay?> CurrentCardPlay =
        AccessTools.FieldRefAccess<NPlayerHand, NCardPlay?>("_currentCardPlay");

    internal Control RightPanel { get; private set; } = null!;
    internal Control BottomPanel { get; private set; } = null!;
    private SubViewportContainer _container = null!;
    private SubViewport _game = null!;
    private Window _window = null!;
    private Control _lobby = null!;
    internal string? ServiceRunId { get; private set; }
    internal bool InLobby => SimHost.Persistent && _lobby.Visible;
    internal SimCompanionStage? Stage { get; set; }
    internal bool PureHidden => _full;
    private bool _full;
    private bool _closing;
    internal bool FinishingShutdown { get; private set; }
    private ulong _stopWaitingForAssets;
    private MouseButtonMask _gameButtons;
    private MouseButtonMask _panelButtons;
    private MouseButtonMask _discardReleases;

    internal static void CheckShell()
    {
        if (NGame.Instance?.GetParent() is not SubViewport viewport
            || viewport.GetParent() is not SubViewportContainer
            || viewport.GetVisibleRect().Size != FullSize
            || NGame.Instance.RootSceneContainer.Owner != NGame.Instance)
            throw new System.InvalidOperationException("Arena embed requires arena_shell.tscn as the startup scene");

        Log.Info($"[ninefold] Arena game in {viewport.GetPath()}, logical={viewport.GetVisibleRect().Size}, owner={NGame.Instance.RootSceneContainer.Owner.Name}", 0);
    }

    public override void _Ready()
    {
        ProcessMode = ProcessModeEnum.Always;
        _game = GameViewport!;
        _container = (SubViewportContainer)_game.GetParent();
        var shell = _container.GetParent();
        RightPanel = shell.GetNode<Control>("RightPanel");
        BottomPanel = shell.GetNode<Control>("BottomPanel");
        _lobby = shell.GetNode<Control>("LobbyOverlay");
        _game.HandleInputLocally = true;
        _window = GetWindow();
        GetTree().AutoAcceptQuit = false;
        _window.CloseRequested += RequestShutdown;
        _window.FocusExited += OnFocusExited;
        Instance = this;
    }

    public override void _ExitTree()
    {
        _window.CloseRequested -= RequestShutdown;
        _window.FocusExited -= OnFocusExited;
        Instance = null;
    }

    internal void RequestShutdown() => SimHost.ShuttingDown = true;

    internal void UpdateShutdown()
    {
        if (!_closing)
        {
            _closing = true;
            SetProcessInput(false);
            CancelGesture("shutdown");
            _game.GuiReleaseFocus();
            _game.GuiDisableInput = true;
            _game.RenderTargetUpdateMode = SubViewport.UpdateMode.Disabled;
            _stopWaitingForAssets = Time.GetTicksMsec() + 2000;
            return;
        }

        if (SimHost.Resetting) SimHost.Tick();
        if (Time.GetTicksMsec() < _stopWaitingForAssets
            && (SimHost.Resetting || SimHost.Phase == "starting" || NAssetLoader.Instance.IsProcessing()))
            return;

        FinishingShutdown = true;
        var game = NGame.Instance;
        if (game?.GameStartupComplete.IsCompletedSuccessfully == true)
            game.Quit();
        else
            GetTree().Quit(0);
    }

    internal void Toggle()
    {
        if (_closing || InLobby) return;
        CancelGesture("layout");
        SimHudFeed.InvalidateVisuals();
        _full = !_full;
        ApplyLayout();
    }

    private void ApplyLayout()
    {
        _container.Size = _full ? FullSize : SplitSize;
        RightPanel.Visible = BottomPanel.Visible = !InLobby && !_full;
    }

    internal JsonObject SetView(JsonObject request)
    {
        if (!SimHost.MatchesRunOrMenu(request))
            return SimHost.Error("ERR_STALE_RUN", "View belongs to a different run");
        string? view = SimHost.Text(request, "view");
        switch (view)
        {
            case "match" when !SimHost.Resetting && SimHost.ResetError == null:
                SwitchView(false, SimHost.Text(request, "serviceRunId"), false);
                break;
            case "lobby":
                SwitchView(true, SimHost.Text(request, "focusRunId"), SimHost.Value<bool>(request, "settling") == true);
                break;
            default:
                return SimHost.Error("ERR_INVALID_ACTION", "Expected lobby or an available match view");
        }
        return new JsonObject { ["view"] = view };
    }

    internal void ReturnToLobby()
    {
        if (_closing || InLobby) return;
        string? runId = ServiceRunId;
        SwitchView(true, runId, runId != null);
        if (runId != null)
            _lobby.Call("abort_match", runId);
        else
            SimHost.RequestReset();
    }

    private void SwitchView(bool lobby, string? runId, bool settling)
    {
        if (lobby) SimHudFeed.InvalidateVisuals();
        CancelGesture("view");
        GetViewport().GuiReleaseFocus();
        _game.GuiReleaseFocus();
        _panelButtons = 0;
        _full = false;
        _game.GuiDisableInput = lobby;
        bool viewChanged = _lobby.Visible != lobby;
        _lobby.Visible = lobby;
        ServiceRunId = lobby ? null : runId;
        ApplyLayout();
        if (viewChanged && NGame.Instance is { } game)
        {
            float volume = SaveManager.Instance.SettingsSave.VolumeMaster;
            game.AudioManager.SetMasterVol(volume);
            game.DebugAudio.SetMasterAudioVolume(volume);
        }
        if (lobby) _lobby.Call("focus_match", runId ?? "", settling);
    }

    private void OnFocusExited()
    {
        if (_closing) return;
        CancelGesture("focus");
        _game.GuiReleaseFocus();
        _panelButtons = 0;
    }

    internal void CancelStageGesture()
    {
        if (Stage?.Dragging != true) return;
        Stage.CancelDrag();
        _discardReleases |= _panelButtons;
        _panelButtons = 0;
    }

    internal void CancelGesture(string reason)
    {
        CancelStageGesture();
        var pressed = _gameButtons;
        _discardReleases |= pressed;
        _gameButtons = 0;
        bool active = SimHost.NativeGesture;
        if (NCombatRoom.Instance?.Ui?.Hand is { InCardPlay: true } hand)
            CurrentCardPlay(hand)?.CancelPlayCard();
        var target = NRun.Instance?.GlobalUi?.TargetManager;
        if (target?.IsInSelection == true)
            target.CancelTargeting();
        if (active) NGame.Instance?.CursorManager.SetCursorShown(true);
        foreach (var button in TrackedButtons)
        {
            if ((pressed & ButtonMask(button)) == 0) continue;
            using var release = new InputEventMouseButton
            {
                ButtonIndex = button,
                Position = _game.GetMousePosition(),
            };
            _game.PushInput(release, true);
        }
        if (!active) return;
        Log.Info($"[ninefold] Arena gesture canceled ({reason})", 0);
    }

    private static readonly MouseButton[] TrackedButtons =
        { MouseButton.Left, MouseButton.Right, MouseButton.Middle, MouseButton.Xbutton1, MouseButton.Xbutton2 };

    private static MouseButtonMask ButtonMask(MouseButton button) => button switch
    {
        MouseButton.Left => MouseButtonMask.Left,
        MouseButton.Right => MouseButtonMask.Right,
        MouseButton.Middle => MouseButtonMask.Middle,
        MouseButton.Xbutton1 => MouseButtonMask.MbXbutton1,
        MouseButton.Xbutton2 => MouseButtonMask.MbXbutton2,
        _ => 0,
    };

    public override void _Input(InputEvent input)
    {
        if (InLobby) return;
        var outer = GetViewport();
        if (input is InputEventKey key && SimHudOverlay.HotkeyMatches(key) && outer.GuiGetFocusOwner() is not LineEdit and not TextEdit)
        {
            if (key.Pressed && !key.Echo) Toggle();
            outer.SetInputAsHandled();
            return;
        }

        if (input is not InputEventMouse mouse)
        {
            if (_panelButtons == 0 && outer.GuiGetFocusOwner() == null)
                _game.PushInput(input, true);
            return;
        }

        bool stageCaptured = Stage?.Dragging == true;
        if (_gameButtons == 0 && (_panelButtons == 0 || stageCaptured) &&
            (Stage?.Handle(mouse) == true || stageCaptured))
        {
            if (mouse is InputEventMouseButton stageButton)
            {
                MouseButtonMask mask = ButtonMask(stageButton.ButtonIndex);
                if (stageButton.Pressed)
                {
                    _discardReleases &= ~mask;
                    _panelButtons |= mask;
                    _game.GuiReleaseFocus();
                }
                else _panelButtons &= ~mask;
            }
            outer.SetInputAsHandled();
            return;
        }
        var toGameContainer = _container.GetGlobalTransformWithCanvas().AffineInverse();
        bool inGame = Stage?.OverBar(mouse.Position) != true && new Rect2(Vector2.Zero, _container.Size).HasPoint(toGameContainer * mouse.Position);
        if (input is InputEventMouseButton button && ButtonMask(button.ButtonIndex) is var bit && bit != 0)
        {
            if (button.Pressed)
            {
                _discardReleases &= ~bit;
                if (inGame)
                {
                    _gameButtons |= bit;
                }
                else
                {
                    _panelButtons |= bit;
                    _game.GuiReleaseFocus();
                }
            }
            else
            {
                bool fromPanel = (_panelButtons & bit) != 0;
                _panelButtons &= ~bit;
                if (!inGame && (SimHost.NativeGesture || (_gameButtons & bit) != 0))
                    CancelGesture("panel");
                if ((_discardReleases & bit) != 0 || (inGame && fromPanel))
                {
                    _discardReleases &= ~bit;
                    _gameButtons &= ~bit;
                    outer.SetInputAsHandled();
                    return;
                }
                _gameButtons &= ~bit;
            }
        }
    }

    internal void WarpMouse(Vector2 position)
    {
        var toWindow = GetWindow().GetFinalTransform() * _container.GetGlobalTransformWithCanvas()
            * _game.GetFinalTransform();
        Input.WarpMouse(toWindow * position);
    }

    internal void Describe(JsonObject info)
    {
        if (SimHost.Persistent)
        {
            info["view"] = InLobby ? "lobby" : "match";
            info["serviceRunId"] = ServiceRunId;
        }
        info["layoutState"] = _full ? "full" : "split";
        info["gameVisibleSize"] = Vector(_game.GetVisibleRect().Size);
        info["gameRenderSize"] = Vector(_game.Size);
        info["gameRect"] = Rect(_container);
        info["rightPanelRect"] = RightPanel.Visible ? Rect(RightPanel) : null;
        info["bottomPanelRect"] = BottomPanel.Visible ? Rect(BottomPanel) : null;
    }

    private static JsonArray Vector(Vector2 value) => new((int)value.X, (int)value.Y);
    private static JsonArray Rect(Control control) => new(
        (int)control.Position.X, (int)control.Position.Y, (int)control.Size.X, (int)control.Size.Y);
}
