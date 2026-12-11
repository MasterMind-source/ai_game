using System;
using System.Collections.Generic;
using System.Text.Json.Nodes;
using Godot;
using MegaCrit.Sts2.Core.Multiplayer.Game;
using MegaCrit.Sts2.Core.Nodes.Rooms;
using MegaCrit.Sts2.Core.Nodes;
using MegaCrit.Sts2.Core.Nodes.Combat;
using MegaCrit.Sts2.Core.Nodes.CommonUi;
using MegaCrit.Sts2.Core.Nodes.Screens.Map;
using MegaCrit.Sts2.Core.Runs;

namespace Ninefold.Sim;

internal static partial class SimHost
{
    private static readonly bool LegacyTakeoverEnabled = System.Environment.GetEnvironmentVariable("NINEFOLD_ALLOW_HUMAN_TAKEOVER") == "1"
        && System.Environment.GetEnvironmentVariable("NINEFOLD_SESSION_MODE") is null or "live"
        && DisplayServer.GetName() != "headless";
    private static readonly Queue<HudControlEvent> Controls = new();
    private static long _hudSequence;
    internal static string ControlMode { get; private set; } = "ai";
    internal static long OwnershipEpoch { get; private set; }
    internal static long LastHumanEpoch { get; private set; }
    internal static string? OwnershipNotice { get; private set; }
    internal static bool AiOwnsWrites => ControlMode == "ai";
    internal static bool NativeOwnsWrites => ControlMode == "human_takeover";
    internal static bool NativeFinishing => ControlMode == "exiting";
    internal static bool HudRunEnded => Phase == "ended";
    internal static bool AllowHumanTakeover =>
        (Persistent ? _startConfig?.Takeover == true && DisplayServer.GetName() != "headless" : LegacyTakeoverEnabled) && Phase == "in_run"
        && Run?.Players.Count == 1 && RunManager.Instance.NetService.Type == NetGameType.Singleplayer;
    internal static bool NativeGesture => NCombatRoom.Instance?.Ui?.Hand?.InCardPlay == true
        || NRun.Instance?.GlobalUi?.TargetManager?.IsInSelection == true;
    internal static bool NativeTransition => NGame.Instance?.Transition?.InTransition == true
        || RunManager.Instance.IsChangingRooms || NMapScreen.Instance?.IsTraveling == true;

    internal sealed record HudControlEvent(string runId, long seq, string action, double? scale, string? pacing);

    internal static readonly string[] PacingProfiles = { "slow", "human", "brisk", "instant" };

    internal static bool ValidPacing(string? pacing) => Array.IndexOf(PacingProfiles, pacing) >= 0;

    private static void SwitchOwnership(string mode)
    {
        if (ControlMode == mode) return;
        ControlMode = mode;
        OwnershipEpoch++;
        SimHudFeed.InvalidateVisuals();
        if (mode == "human_takeover") LastHumanEpoch = OwnershipEpoch;
    }

    private static void ResetOwnership() => SwitchOwnership("ai");

    private static void ResetControl()
    {
        ControlMode = "ai";
        OwnershipEpoch = LastHumanEpoch = _hudSequence = 0;
        OwnershipNotice = null;
        Controls.Clear();
        SimHudFeed.InvalidateVisuals();
    }

    internal static JsonObject Takeover(bool enter, JsonObject request)
    {
        if (!MatchesRunIfSupplied(request) || LiveRun() == null || !AllowHumanTakeover)
            return Error("ERR_TAKEOVER_DISABLED", "Human takeover requires an enabled single-player live run");
        if (enter && AiOwnsWrites)
        {
            if (SimProtocol.HasParent)
                return Error("ERR_PENDING_PARENT_ACTION", "Finish the AI selection before taking over");
            OwnershipNotice = null;
            SwitchOwnership("entering");
        }
        else if (!enter && NativeOwnsWrites) SwitchOwnership("exiting");
        else if (enter ? ControlMode is not ("entering" or "human_takeover") : ControlMode is not ("exiting" or "ai"))
            return Error("ERR_CONTROL_OWNERSHIP", "An ownership change is already in progress");
        TickOwnership();
        return DescribeControl(new JsonObject { ["runId"] = RunId });
    }

    private static void TickOwnership()
    {
        if (ControlMode == "entering")
        {
            // An accepted action can open a selection after the enter request arrived.
            if (SimProtocol.HasParent)
            {
                OwnershipNotice = "ERR_PENDING_PARENT_ACTION";
                SwitchOwnership("ai");
            }
            else if (!SimProtocol.HasActive && SimProtocol.EngineIdleForHandback && !NativeTransition)
                SwitchOwnership("human_takeover");
        }
        else if (NativeFinishing && !NativeGesture && !NativeTransition && !SimNativeInput.Busy
            && !SimFlows.NativeSelectionPending && !SimFlows.NativeTreasurePending && SimProtocol.EngineIdleForHandback
            && !RunManager.Instance.IsPaused && NModalContainer.Instance?.OpenModal == null)
        {
            SimProtocol.InvalidateOwnershipBaseline();
            SwitchOwnership("ai");
        }
    }

    internal static JsonObject DescribeControl(JsonObject data)
    {
        data["capabilities"] = new JsonArray("hud_push", "hud_control_ack", "human_takeover");
        if (Persistent)
        {
            ((JsonArray)data["capabilities"]!).Add("run_reset");
            if (SimArenaLayout.Instance != null) ((JsonArray)data["capabilities"]!).Add("ui_view");
            data["resetError"] = ResetError;
        }
        data["controlMode"] = ControlMode;
        data["ownershipEpoch"] = OwnershipEpoch;
        data["lastHumanOwnershipEpoch"] = LastHumanEpoch;
        if (OwnershipNotice != null) data["ownershipNotice"] = OwnershipNotice;
        data["allowHumanTakeover"] = AllowHumanTakeover;
        return data;
    }

    internal static bool MatchesRun(JsonObject request) =>
        RunId is { Length: > 0 } activeRunId && Text(request, "runId") == activeRunId;

    internal static bool MatchesRunOrMenu(JsonObject request) =>
        RunId != null ? MatchesRun(request)
            : request["runId"] == null && Number<long>(request, "startEpoch") == StartEpoch;

    internal static bool MatchesRunIfSupplied(JsonObject request) =>
        !request.TryGetPropertyValue("runId", out JsonNode? supplied)
        || (supplied == null ? RunId == null : MatchesRun(request));

    internal static JsonObject QueueHudControl(string? action, double? scale = null, string? pacing = null)
    {
        if (LiveRun() == null) return Error("ERR_RUN_LOST", "No live run");
        if (action == "set_pacing" ? scale != null || !ValidPacing(pacing) : pacing != null)
            return Error("ERR_INVALID_ACTION", "Expected a pacing profile for set_pacing");
        if (action is "takeover.enter" or "takeover.exit")
        {
            if (!AllowHumanTakeover) return Error("ERR_TAKEOVER_DISABLED", "Human takeover is locked");
        }
        else if (!(action is "pause" or "resume" or "abort" or "step" or "toggle_choice_pause" or "companion.mute" or "companion.unmute" or "set_pacing" && scale == null
            || action == "speed" && scale is 1.0 or 1.5 or 2.0))
            return Error("ERR_INVALID_ACTION", "Unsupported HUD control");
        if (Controls.Count >= 32) return Error("ERR_HUD_QUEUE_FULL", "HUD control queue is full");
        var item = new HudControlEvent(RunId!, ++_hudSequence, action!, scale, pacing);
        Controls.Enqueue(item);
        return new JsonObject { ["seq"] = item.seq, ["runId"] = item.runId };
    }

    internal static HudControlEvent[] HudEvents() => Controls.ToArray();

    internal static JsonObject AckHud(JsonObject request, string field)
    {
        if (!MatchesRunIfSupplied(request) || Number<long>(request, field) is not long seq || seq < 0 || seq > _hudSequence)
            return Error("ERR_INVALID_ACTION", "Expected an issued HUD sequence for this run");
        while (Controls.TryPeek(out var item) && item.seq <= seq) Controls.Dequeue();
        return new JsonObject { ["ok"] = true, ["ackHudSeq"] = seq };
    }
}
