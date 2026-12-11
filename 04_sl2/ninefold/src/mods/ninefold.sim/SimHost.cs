using System;
using Ninefold.Sim.Spire;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Reflection.Emit;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using Godot;
using HarmonyLib;
using MegaCrit.Sts2.Core.Combat;
using MegaCrit.Sts2.Core.Commands;
using MegaCrit.Sts2.Core.Entities.Creatures;
using MegaCrit.Sts2.Core.Entities.Save;
using MegaCrit.Sts2.Core.Helpers;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Modding;
using MegaCrit.Sts2.Core.Map;
using MegaCrit.Sts2.Core.Nodes;
using MegaCrit.Sts2.Core.Nodes.CommonUi;
using MegaCrit.Sts2.Core.Nodes.Debug;
using MegaCrit.Sts2.Core.Rooms;
using MegaCrit.Sts2.Core.Runs;
using MegaCrit.Sts2.Core.Saves;
using MegaCrit.Sts2.Core.Saves.Managers;
using Env = System.Environment;

namespace Ninefold.Sim;

internal static partial class SimHost
{
    private static readonly bool NativeBootstrap = Godot.OS.GetCmdlineArgs().Contains("--bootstrap");
    private static readonly bool AutoStart = Env.GetEnvironmentVariable("NINEFOLD_AUTOSTART") == "1";
    internal static readonly bool Strict = Env.GetEnvironmentVariable("NINEFOLD_STRICT_PROTOCOL") == "1";
    internal static readonly bool Persistent = Env.GetEnvironmentVariable("NINEFOLD_PERSISTENT_HOST") == "1";
    internal static string LaunchMode => !Persistent && (NativeBootstrap || AutoStart) ? "bootstrap" : "rpc";
    internal static string LaunchId { get; } = Env.GetEnvironmentVariable("NINEFOLD_LAUNCH_ID") is { Length: > 0 } id
        ? id : Guid.NewGuid().ToString("N");

    private static readonly Dictionary<(string runId, int act, MapCoord? coord), string> Bosses = new();
    private static readonly List<LayoutEvent> UiEvents = new();
    private static readonly string ReturnHotkey = Env.GetEnvironmentVariable("NINEFOLD_RETURN_HOTKEY") ?? "";
    private static long _uiSequence;
    private static Task? _startup;
    private static string? _startError;
    private static bool _nextSpireBridge;
    private static StartConfig? _startConfig;
    private static NSceneBootstrapper? _bootstrapper;
    private static Task? _returnToMenu;
    private static string? _resetError;
    private static long _resetStarted;
    private static readonly TimeSpan ResetTimeout = TimeSpan.FromSeconds(15);
    internal static bool Resetting { get; private set; }
    internal static string? ResetError => _resetError;
    internal static bool ShuttingDown { get; set; }

    internal static long StartEpoch { get; private set; }
    internal static string Phase { get; private set; } = "booting";
    internal static string? RunId { get; private set; }
    internal static string? StartError => _startError;
    internal static JsonObject? Terminal { get; private set; }
    internal static RunState? Run { get; private set; }
    internal static JsonObject? RunLoss { get; private set; }
    internal static int DefeatedBosses => Bosses.Count;
    internal static string? RawSeed => _startConfig?.Seed ?? SimBootstrapSettings.Current.Seed;
    internal static string FastMode => SaveManager.Instance.IsPrefsLoaded
        ? SaveManager.Instance.PrefsSave.FastMode.ToString().ToLowerInvariant() : "normal";
    internal static string WindowMode => DisplayServer.WindowGetMode() is DisplayServer.WindowMode.Fullscreen
        or DisplayServer.WindowMode.ExclusiveFullscreen ? "fullscreen" : "windowed";

    internal sealed record LayoutEvent(long seq, string type, string mode);
    private sealed record StartConfig(string Character, string Act, RoomType Room, int Ascension, string? Seed, string SessionMode, bool Takeover, bool EnableSpireBridge);

    internal static void Patch(Harmony harmony)
    {
        harmony.Patch(AccessTools.Method(typeof(NSceneBootstrapper), "StartNewRun"),
            prefix: Hook(nameof(BeginStartup)), postfix: Hook(nameof(TrackStartup)));
        // OnEnded returns a large struct. Patching it directly generates a broken
        // return-buffer shim with the shipped Harmony runtime on Linux.
        var win = AccessTools.Method(typeof(RunManager), nameof(RunManager.WinRun));
        var kill = AccessTools.Method(typeof(CreatureCmd), nameof(CreatureCmd.Kill),
            new[] { typeof(IReadOnlyCollection<Creature>), typeof(CardModel), typeof(bool) });
        foreach (var caller in new[] { win, kill })
            harmony.Patch(AccessTools.AsyncMoveNext(caller), transpiler: Hook(nameof(CaptureTerminalCall)));
        harmony.Patch(AccessTools.Method(typeof(RunManager), "AbandonInternal"),
            prefix: Hook(nameof(Abandoning)));
        harmony.Patch(AccessTools.Method(typeof(RunManager), nameof(RunManager.CleanUp)),
            prefix: Hook(nameof(CleaningUp)));
        SimNativeInput.Patch(harmony);
        if (Persistent)
            harmony.Patch(AccessTools.Method(typeof(ProgressSaveManager), nameof(ProgressSaveManager.SaveProgress)),
                prefix: Hook(nameof(BlockProgressSave)));
        if (Strict)
        {
            harmony.Patch(AccessTools.Method(typeof(NGame), nameof(NGame.ApplyDisplaySettings)),
                prefix: Hook(nameof(AllowDisplaySettings)));
            foreach (string method in new[] { "DebugModifyTimescale", "ToggleFullscreen" })
                harmony.Patch(AccessTools.Method(typeof(NGame), method), prefix: Hook(nameof(AllowDisplaySettings)));
            harmony.Patch(AccessTools.Method(typeof(NDevConsole), "_Input"), prefix: Hook(nameof(AllowConsoleInput)));
        }
        CombatManager.Instance.CombatWon += CombatWon;
    }

    private static HarmonyMethod Hook(string name) => new(AccessTools.Method(typeof(SimHost), name));

    private static void BeginStartup()
    {
        Phase = "starting";
        Engine.TimeScale = 1;
    }

    private static void TrackStartup(Task __result) => _startup = __result;
    private static bool AllowDisplaySettings() => Phase is "booting" or "menu_ready";
    private static bool AllowConsoleInput() => false;
    private static bool BlockProgressSave() => false;

    private static bool MenuReady(NGame game) =>
        game.GameStartupComplete.IsCompletedSuccessfully && game.MainMenu?.IsInsideTree() == true
        && !game.Transition.InTransition && NModalContainer.Instance?.OpenModal == null
        && !NAssetLoader.Instance.IsProcessing()
        && ModManager.GetLoadedMods().Any(mod => mod.manifest?.id == "ninefold.sim");

    internal static JsonObject RequestReset(JsonObject? request = null)
    {
        if (request != null && !MatchesRunOrMenu(request))
            return Error("ERR_STALE_RUN", "Reset belongs to a different run");
        if (!Persistent) return Error("ERR_INVALID_ACTION", "Reset requires a persistent host");
        if (_resetError != null) return Error("ERR_RESET_FAILED", _resetError);
        if (request?.ContainsKey("enableSpireBridge") == true)
        {
            if (Value<bool>(request, "enableSpireBridge") is not bool enabled)
                return Error("ERR_INVALID_ACTION", "Expected boolean enableSpireBridge");
            _nextSpireBridge = enabled;
        }
        if (!Resetting && Phase != "menu_ready")
        {
            SimArenaLayout.Instance?.CancelGesture("reset");
            Engine.TimeScale = 1;
            SimProtocol.LatchAbandonment();
            ResetOwnership();
            SimHudFeed.SetRun(null);
            _resetStarted = Stopwatch.GetTimestamp();
            Resetting = true;
            Phase = "resetting";
        }
        return new JsonObject { ["hostPhase"] = Phase };
    }

    private static void TickReset()
    {
        try
        {
            if (Stopwatch.GetElapsedTime(_resetStarted) >= ResetTimeout)
                throw new TimeoutException($"Main menu did not become ready within {ResetTimeout.TotalSeconds}s of reset");
            if (SimRpc.HoldResetForProbe || NGame.Instance is not { } game) return;
            // Core's startup and scene transitions own their asynchronous continuations.
            // Let them leave the scene or finish before disposing the run they reference.
            if (!game.GameStartupComplete.IsCompleted || _startup is { IsCompleted: false }) return;
            if (!game.GameStartupComplete.IsCompletedSuccessfully)
                throw new InvalidOperationException("The native game did not finish booting");
            if (_returnToMenu == null)
            {
                RunManager.Instance.IsPaused = false;
                if (NativeTransition || NAssetLoader.Instance.IsProcessing()) return;
                if (game.MainMenu?.IsInsideTree() != true || RunManager.Instance.DebugOnlyGetState() != null)
                {
                    _returnToMenu = game.ReturnToMainMenu();
                    return;
                }
            }
            else if (!_returnToMenu.IsCompleted) return;
            _returnToMenu?.GetAwaiter().GetResult();
            if (!MenuReady(game)) return;

            if (_bootstrapper != null && GodotObject.IsInstanceValid(_bootstrapper)) _bootstrapper.QueueFree();
            _bootstrapper = null;
            _startup = _returnToMenu = null;
            _startConfig = null;
            _startError = null;
            Run = null;
            RunId = null;
            Terminal = RunLoss = null;
            Bosses.Clear();
            UiEvents.Clear();
            _uiSequence = 0;
            ResetControl();
            SimFlows.ResetRunTracking();
            SpireBridge.Reset();
            SimProtocol.Reset();
            SimState.ResetCardTracking();
            SimHudFeed.SetRun(null);
            SimBootstrapSettings.Configure(null, null, null, 0, null);
            // The sandbox's template copy is unchanged because SaveProgress is patched.
            SaveManager.Instance.InitProgressData();
            SimEntry.DisableFtue();
            Engine.TimeScale = 1;
            StartEpoch++;
            Resetting = false;
            Phase = "menu_ready";
        }
        catch (Exception error)
        {
            _resetError = error.GetBaseException().Message;
            Resetting = false;
            Phase = "reset_failed";
            MegaCrit.Sts2.Core.Logging.Log.Warn("[ninefold] reset failed: " + error, 0);
        }
    }

    internal static void Tick()
    {
        if (Resetting)
        {
            TickReset();
            return;
        }
        if (Phase == "in_run")
        {
            if (LiveRun() != null) TickOwnership();
            return;
        }
        if (Phase is "ended" or "start_failed" or "run_lost" or "reset_failed") return;

        if (_startup is { IsCompleted: true } startup)
        {
            _startup = null;
            if (startup.IsCompletedSuccessfully && RunManager.Instance.DebugOnlyGetState() is { CurrentRoom: not null } run)
            {
                Adopt(run);
                Phase = "in_run";
            }
            else
            {
                StartFailed(startup.Exception?.GetBaseException().Message ?? "Run initialization did not create a room");
            }
            return;
        }

        // The main menu can become ready while its deferred preload is still active.
        // Bootstrapping a run then overlaps resource requests and can stall Godot's loader.
        if (Phase == "booting" && NGame.Instance is { } game && MenuReady(game))
        {
            if (LaunchMode == "rpc") Phase = "menu_ready";
            else if (AutoStart && !NativeBootstrap) Launch();
        }
    }

    internal static RunState? LiveRun()
    {
        if (Phase != "in_run") return null;
        if (Run != null && ReferenceEquals(Run, RunManager.Instance.DebugOnlyGetState())) return Run;
        LoseRun("state_mismatch", "Live engine state no longer matches the adopted run");
        return null;
    }

    private static void CleaningUp(RunManager __instance, bool graceful)
    {
        if (Resetting || Run == null || !ReferenceEquals(Run, __instance.DebugOnlyGetState())) return;
        // Async callers appear as generated MoveNext frames, so include their declaring types.
        string caller = string.Join(" <- ", new StackTrace(2).GetFrames().Take(10)
            .Select(frame => frame.GetMethod()).Select(method => $"{method?.DeclaringType?.Name}.{method?.Name}"));
        string reason = !graceful ? "window_closed" :
            caller.Contains("ReturnToMainMenu", StringComparison.Ordinal) ? "returned_to_menu" : "engine_cleanup";
        MegaCrit.Sts2.Core.Logging.Log.Info(
            $"[ninefold] cleanup run={RunId} phase={Phase} reason={reason} room={Run.CurrentRoom?.Id} coord={Run.CurrentMapCoord} {SimProtocol.ActiveDiagnostic} caller={caller}", 0);
        if (Phase == "in_run") LoseRun(reason, caller);
        else if (Phase == "ended")
        {
            SimProtocol.SettleTerminalCleanup();
            SimFlows.ResetRunTracking();
        }
    }

    private static void LoseRun(string reason, string caller)
    {
        RunLoss = new JsonObject
        {
            ["reason"] = reason, ["caller"] = caller,
            ["room"] = Run?.CurrentRoom?.Id.ToString(), ["totalFloor"] = Run?.TotalFloor,
            ["mapCoord"] = Run?.CurrentMapCoord is { } coord ? new JsonArray(coord.col, coord.row) : null,
        };
        MegaCrit.Sts2.Core.Logging.Log.Info($"[ninefold] run lost run={RunId} {SimProtocol.ActiveDiagnostic} reason={reason}", 0);
        Phase = "run_lost";
        SimHudFeed.SetRun(null);
        Run = null;
        SimProtocol.LatchRunLoss(reason);
        SimFlows.ResetRunTracking();
        ResetOwnership();
        Engine.TimeScale = 1;
    }

    private static void Adopt(RunState run)
    {
        if (ReferenceEquals(Run, run)) return;
        Run = run;
        RunId = Guid.NewGuid().ToString("N");
        SimHudFeed.SetRun(RunId);
    }

    private static void Launch()
    {
        BeginStartup();
        try
        {
            NSceneBootstrapper node = SceneHelper.Instantiate<NSceneBootstrapper>("debug/scene_bootstrapper");
            if (Persistent) _bootstrapper = node;
            NGame.Instance!.AddChildSafely(node);
        }
        catch (Exception exception)
        {
            StartFailed(exception.Message);
        }
    }

    private static void StartFailed(string reason)
    {
        _startError = reason;
        Phase = "start_failed";
        Engine.TimeScale = 1;
    }

    internal static JsonObject Start(JsonObject request)
    {
        if (_resetError != null) return Error("ERR_RESET_FAILED", _resetError);
        if (request.ContainsKey("startEpoch") && Number<long>(request, "startEpoch") != StartEpoch)
            return Error("ERR_STALE_RUN", "Start belongs to a previous host cycle");
        if (Resetting) return Error("ERR_START_IN_PROGRESS", "The previous run is resetting");
        if (LaunchMode == "bootstrap") return Error("ERR_START_OWNER_MISMATCH", "Bootstrap owns start");
        if (_startConfig == null && Phase != "menu_ready")
            return Error("ERR_START_IN_PROGRESS", "Main menu is not ready");
        if (!TryStartConfig(request, out StartConfig? config, out string error))
            return Error(_startConfig == null ? "ERR_INVALID_ACTION" : "ERR_START_IN_PROGRESS", error);
        if (_startConfig != null)
            return _startConfig == config ? StartReply() : Error("ERR_START_IN_PROGRESS", "A start is already claimed");

        try { SpireBridge.Prepare(config!.EnableSpireBridge); }
        catch (Exception exception) { return Error("ERR_SPIRE_INCOMPATIBLE", exception.GetBaseException().Message); }

        _startConfig = config;
        _nextSpireBridge = false;
        SimBootstrapSettings.Configure(config!.Character, config.Act, config.Room.ToString(), config.Ascension, config.Seed);
        Launch();
        return StartReply();
    }

    private static bool TryStartConfig(JsonObject request, out StartConfig? config, out string error)
    {
        config = null;
        error = "Invalid character";
        string? character = Text(request, "character");
        CharacterModel? model = ModelDb.AllCharacters.FirstOrDefault(c => Matches(c, character));
        if (model == null) return false;
        error = "Invalid act";
        string? actName = Text(request, "act");
        int? index = Number<int>(request, "act");
        if (!index.HasValue && int.TryParse(actName, out int parsed)) index = parsed;
        IReadOnlyList<ActModel> defaults = ActModel.GetDefaultList();
        ActModel? act = index is int position && position >= 0 && position < defaults.Count
            ? defaults[position] : ModelDb.Acts.FirstOrDefault(a => Matches(a, actName));
        if (act == null) return false;
        error = "Invalid ascension";
        int? ascension = Number<int>(request, "ascension");
        if (ascension is null or < 0 or > 10) return false;
        error = "Invalid startRoomMode";
        JsonNode? roomNode = request["startRoomMode"] ?? request["room"];
        string? roomName = roomNode == null ? nameof(RoomType.Unassigned) : Text(roomNode);
        if (roomName == null || !Enum.GetNames<RoomType>().Contains(roomName, StringComparer.OrdinalIgnoreCase)
            || !Enum.TryParse(roomName, true, out RoomType room) || room == RoomType.Map) return false;
        error = "Invalid seed";
        JsonNode? seedNode = request["seed"] ?? request["rawSeed"];
        string? seed = Text(seedNode);
        if (seedNode != null && seed == null) return false;
        string sessionMode = Env.GetEnvironmentVariable("NINEFOLD_SESSION_MODE") ?? "live";
        bool takeover = Env.GetEnvironmentVariable("NINEFOLD_ALLOW_HUMAN_TAKEOVER") == "1";
        if (Persistent)
        {
            error = "Expected sessionMode live or replay and a boolean allowHumanTakeover";
            sessionMode = request.ContainsKey("sessionMode") ? Text(request, "sessionMode") ?? "" : "live";
            bool? requested = Number<bool>(request, "allowHumanTakeover");
            if (sessionMode is not ("live" or "replay")
                || request.ContainsKey("allowHumanTakeover") && requested == null) return false;
            takeover = requested == true;
        }
        error = "Expected boolean enableSpireBridge";
        bool? enableSpireBridge = Value<bool>(request, "enableSpireBridge");
        if (request.ContainsKey("enableSpireBridge") && enableSpireBridge == null) return false;
        config = new StartConfig(model.Id.Entry, act.Id.Entry, room, ascension.Value, seed, sessionMode,
            sessionMode == "live" && takeover, enableSpireBridge ?? _startConfig?.EnableSpireBridge ?? _nextSpireBridge);
        return true;
    }

    private static bool Matches(AbstractModel model, string? id) =>
        model.Id.Entry.Equals(id, StringComparison.OrdinalIgnoreCase)
        || model.Id.ToString().Equals(id, StringComparison.OrdinalIgnoreCase);

    private static JsonObject StartReply() => new()
    {
        ["ok"] = Phase != "start_failed", ["hostPhase"] = Phase, ["runId"] = RunId,
        ["started"] = Phase != "start_failed", ["startError"] = _startError,
        ["seed"] = RawSeed, ["seedInput"] = RawSeed, ["character"] = _startConfig?.Character,
        ["act"] = _startConfig?.Act, ["room"] = _startConfig?.Room.ToString(), ["ascension"] = _startConfig?.Ascension,
    };

    private static void CombatWon(CombatRoom room)
    {
        if (Resetting || Phase is "ended" or "run_lost" or "reset_failed") return;
        SpireBridge.RecordWin(room);
        if (room.RoomType != RoomType.Boss || RunManager.Instance.DebugOnlyGetState() is not { } run) return;
        Adopt(run);
        Bosses.TryAdd((RunId!, run.CurrentActIndex, run.CurrentMapCoord), room.Encounter.Id.Entry);
    }

    internal static bool HasDefeatedBoss(RunState run, MapCoord coord) =>
        RunId != null && Bosses.ContainsKey((RunId, run.CurrentActIndex, coord));

    private static IEnumerable<CodeInstruction> CaptureTerminalCall(IEnumerable<CodeInstruction> instructions)
    {
        var original = AccessTools.Method(typeof(RunManager), nameof(RunManager.OnEnded));
        var replacement = AccessTools.Method(typeof(SimHost), nameof(EndRun));
        var code = instructions.ToList();
        var call = code.Single(instruction => instruction.Calls(original));
        call.opcode = OpCodes.Call;
        call.operand = replacement;
        return code;
    }

    private static PostRunProgressUpdateResult EndRun(RunManager manager, bool isVictory)
    {
        if (manager.DebugOnlyGetState() is { } run)
            Latch(run, manager.IsAbandoned ? "abandoned" : isVictory ? "victory" : "defeat");
        return manager.OnEnded(isVictory);
    }

    private static void Abandoning(RunManager __instance)
    {
        if (__instance.DebugOnlyGetState() is { } run) Latch(run, "abandoned");
    }

    private static void Latch(RunState run, string outcome)
    {
        if (Resetting || Terminal != null || Phase is "run_lost" or "reset_failed" || run.Players.Count == 0) return;
        Adopt(run);
        var player = run.Players[0];
        Terminal = new JsonObject
        {
            ["outcome"] = outcome, ["ascension"] = run.AscensionLevel, ["totalFloor"] = run.TotalFloor,
            ["bossesDefeated"] = Bosses.Count, ["defeatedBossIds"] = SimProtocol.Strings(Bosses.Values),
            ["hpBeforeKill"] = player.Creature.CurrentHp, ["maxHp"] = player.Creature.MaxHp, ["gold"] = player.Gold,
            ["masterDeck"] = SimState.CaptureDeck(player),
        };
        Phase = "ended";
        ResetOwnership();
        Engine.TimeScale = 1;
    }

    internal static JsonObject Abandon()
    {
        if (LiveRun() is not { } run) return Error("ERR_INVALID_ACTION", "No active run");
        SimProtocol.LatchAbandonment();
        Latch(run, "abandoned");
        if (!Persistent) RunManager.Instance.CleanUp();
        return new JsonObject { ["abandoned"] = true, ["hostPhase"] = Phase, ["terminal"] = Terminal?.DeepClone() };
    }

    internal static JsonObject SetWindow(JsonObject request)
    {
        if (SimArenaLayout.Requested) return Error("ERR_INVALID_ACTION", "Arena layout uses the local hotkey");
        if (Phase != "in_run") return Error("ERR_INVALID_ACTION", "No active run");
        switch (Text(request, "mode"))
        {
            case "fullscreen":
                DisplayServer.WindowSetMode(DisplayServer.WindowMode.Fullscreen);
                break;
            case "windowed" when Number<int>(request, "width") is int width && width > 0
                && Number<int>(request, "height") is int height && height > 0:
                DisplayServer.WindowSetMode(DisplayServer.WindowMode.Windowed);
                DisplayServer.WindowSetSize(new Vector2I(width, height));
                break;
            default:
                return Error("ERR_INVALID_ACTION", "Expected fullscreen or windowed with positive dimensions");
        }
        SimHudFeed.InvalidateVisuals();
        Vector2I size = DisplayServer.WindowGetSize();
        return new JsonObject { ["mode"] = WindowMode, ["width"] = size.X, ["height"] = size.Y };
    }

    internal static bool HandleReturnKey(InputEventKey key)
    {
        Key code = key.Keycode;
        bool plain = !key.CtrlPressed && !key.ShiftPressed;
        bool f11 = code == Key.F11 && plain;
        bool modifiedF = code == Key.F && key.CtrlPressed && key.ShiftPressed;
        bool match = ReturnHotkey.ToUpperInvariant() switch
        {
            "" => f11 || modifiedF,
            "CTRL+SHIFT+F" => modifiedF,
            _ => plain && Enum.TryParse(ReturnHotkey, true, out Key configured) && code == configured,
        };
        if (!match || key.AltPressed || key.MetaPressed || WindowMode != "fullscreen") return false;
        if (UiEvents.Count == 0) UiEvents.Add(new LayoutEvent(++_uiSequence, "layout.request", "split"));
        return true;
    }

    internal static LayoutEvent[] DrainUiEvents()
    {
        LayoutEvent[] result = UiEvents.ToArray();
        UiEvents.Clear();
        return result;
    }

    internal static string? Text(JsonObject request, string key) => Text(request[key]);
    private static string? Text(JsonNode? node) => node is JsonValue value && value.TryGetValue(out string? text) ? text : null;
    internal static T? Value<T>(JsonObject request, string key) where T : struct => Number<T>(request, key);
    internal static T? Number<T>(JsonObject request, string key) where T : struct =>
        request[key] is JsonValue value && value.TryGetValue(out T result) ? result : null;

    internal static JsonObject Error(string code, string detail) =>
        new() { ["ok"] = false, ["code"] = code, ["error"] = code, ["message"] = detail };
}
