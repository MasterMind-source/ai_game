using MegaCrit.Sts2.Core.Entities.Creatures;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.Localization;
using MegaCrit.Sts2.Core.Models;
using System;
using Ninefold.Sim.Spire;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using Godot;
using MegaCrit.Sts2.Core.Entities.Actions;
using MegaCrit.Sts2.Core.GameActions;
using MegaCrit.Sts2.Core.Runs;

namespace Ninefold.Sim;

internal static partial class SimProtocol
{
    private sealed class Entry(string runId, long actionSeq, long decisionSeq, JsonObject request, Func<JsonObject> execute, object? selectionToken, bool cancel)
    {
        internal readonly string RunId = runId;
        internal readonly long ActionSeq = actionSeq;
        internal readonly long DecisionSeq = decisionSeq;
        internal readonly JsonObject Request = request;
        internal Func<JsonObject>? Execute = execute;
        internal object? SelectionToken = selectionToken;
        internal readonly bool Cancel = cancel;
        internal string State = "accepted";
        internal string? Error;
        internal string? LifecycleReason;
        internal List<Task>? Transitions;
        internal bool HasEventTransition;
        internal Task? Task;
        internal GameAction? Action;
        internal bool Dispatched;
        internal bool HasExecution => State is "accepted" or "selection_opened";
    }

    private static readonly Dictionary<(string RunId, long ActionSeq), Entry> Ledger = new();
    private static readonly HashSet<long> Occupied = new();
    private static Entry? _active;
    private static Entry? _parent;
    private static readonly List<Entry> ParentStack = new();
    private static Entry? _dispatching;
    private static string? _fingerprint;
    private static long _observationVersion;
    private static long _decisionSeq;
    private static bool _wasReady;
    private static bool _advanceDecision;
    private static object? _selectionToken;
    private static long _selectionSeq;
    private static long _exposedObservationVersion = -1;
    private static long _exposedDecisionSeq = -1;

    internal sealed record LegalAction(string Kind, string Handle, JsonObject Params, Func<JsonObject> Execute, object? Model = null, int Slot = -1, Creature? Target = null);
    internal sealed record Selection(object Token, string Screen, string Prompt, int Min, int Max,
        bool Ordered, bool Cancelable, JsonArray Candidates, IReadOnlyList<CardModel>? Cards = null,
        int RawMin = -1, int RawMax = -1, PileType Pile = PileType.None, LocString? PromptKey = null);
    private sealed record Snapshot(JsonObject Data, List<LegalAction> Actions, Selection? Scope, bool Ready, string Fingerprint, object? SpireContext);

    internal static bool ExecutingAction => _dispatching != null;
    internal static bool HasParent => _parent != null;
    internal static bool HasActive => _active != null;
    private static bool PreviewReady => _wasReady && _active == null && SimHost.AiOwnsWrites && SimHost.Phase == "in_run";

    internal static JsonObject DescribeWindow(JsonObject data)
    {
        data["decisionSeq"] = _decisionSeq;
        data["observationVersion"] = _observationVersion;
        data["decisionReady"] = PreviewReady;
        return data;
    }

    internal static bool MatchesPreviewWindow(JsonObject window) =>
        PreviewReady
        && SimHost.Number<long>(window, "decisionSeq") == _decisionSeq
        && SimHost.Number<long>(window, "observationVersion") == _observationVersion
        && SimHost.Number<long>(window, "ownershipEpoch") == SimHost.OwnershipEpoch;

    internal static bool MatchesSelection(string? selectionId) =>
        _selectionToken != null && selectionId == $"sel-{_selectionSeq}"
        && ReferenceEquals(_selectionToken, SimFlows.DecisionSelectionToken);
    internal static string ActiveDiagnostic =>
        $"active={_active?.ActionSeq}:{_active?.Request["handle"]} decision={_active?.DecisionSeq} parent={_parent?.ActionSeq}";

    internal static JsonObject Observe(bool includeAudit, bool includeSpireFrame = false, JsonObject? expectedSpireFrame = null)
    {
        bool encode = includeSpireFrame && SpireBridge.Enabled;
        Snapshot snapshot = Refresh(includeAudit, encode);
        JsonObject data = snapshot.Data;
        data["decisionReady"] = snapshot.Ready;
        data["decisionSeq"] = _decisionSeq;
        data["observationVersion"] = _observationVersion;
        data["selectionScope"] = ScopeJson(snapshot.Scope);
        data["pendingParentActionSeq"] = _parent?.ActionSeq;
        data["pendingParentActionSeqs"] = new JsonArray(
            ParentStack.Append(_parent).Where(entry => entry != null)
                .Select(entry => (JsonNode?)JsonValue.Create(entry!.ActionSeq)).ToArray());
        data["legalActions"] = ActionsJson(snapshot.Actions);
        if (encode && snapshot.Ready)
        {
            try
            {
                var profile = SpireBridge.ResolveProfile(expectedSpireFrame);
                var decision = SpireActionMapper.Build(snapshot.Data["awaiting"]!.GetValue<string>(),
                    snapshot.SpireContext, snapshot.Actions, snapshot.Scope, $"sel-{_selectionSeq}",
                    profile.FullSelection);
                data["spireFrame"] = SpireBridge.Encode(decision, checked((int)_decisionSeq), expectedSpireFrame);
            }
            catch (Exception error)
            {
                return SimHost.Error("ERR_SPIRE_INCOMPATIBLE", error.GetBaseException().Message);
            }
        }
        data["uiEvents"] = JsonSerializer.SerializeToNode(SimHost.DrainUiEvents());
        data["hudControlEvents"] = JsonSerializer.SerializeToNode(SimHost.HudEvents());
        SimHost.DescribeControl(data);
        if (snapshot.Ready)
        {
            _exposedDecisionSeq = _decisionSeq;
            _exposedObservationVersion = _observationVersion;
        }
        return data;
    }

    private static JsonObject? ScopeJson(Selection? selection) => selection == null ? null : new JsonObject
    {
        ["selectionId"] = $"sel-{_selectionSeq}", ["screen"] = selection.Screen, ["prompt"] = selection.Prompt,
        ["min"] = selection.Min, ["max"] = selection.Max, ["ordered"] = selection.Ordered,
        ["cancelable"] = selection.Cancelable, ["allowEmpty"] = selection.Min == 0,
        ["candidates"] = selection.Candidates.DeepClone(),
    };

    private static JsonArray ActionsJson(List<LegalAction> actions) => new(actions.Select((action, index) =>
        (JsonNode)new JsonObject
        {
            ["actionId"] = index, ["kind"] = action.Kind,
            ["handle"] = action.Handle, ["params"] = action.Params.DeepClone(),
        }).ToArray());

    private static Snapshot Refresh(bool audit = false, bool captureSpire = false)
    {
        Snapshot snapshot = ReadSnapshot(audit, captureSpire);
        bool newSelection = !ReferenceEquals(_selectionToken, snapshot.Scope?.Token);
        if (newSelection)
        {
            _selectionToken = snapshot.Scope?.Token;
            if (_selectionToken != null) _selectionSeq++;
        }
        bool changed = _fingerprint != snapshot.Fingerprint || newSelection;
        if (changed)
        {
            _fingerprint = snapshot.Fingerprint;
            _observationVersion++;
        }
        if (snapshot.Ready && (!_wasReady || _advanceDecision || newSelection))
        {
            _decisionSeq++;
            _advanceDecision = false;
        }
        if (!snapshot.Ready || snapshot.Ready != _wasReady || changed)
            SimHudFeed.InvalidateVisuals();
        _wasReady = snapshot.Ready;
        return snapshot;
    }

    internal static JsonObject Submit(JsonObject request)
    {
        string? runId = SimHost.Text(request, "runId");
        long? actionSeq = SimHost.Number<long>(request, "actionSeq");
        if (runId == null || actionSeq is null or < 0)
            return Reject("ERR_INVALID_ACTION", "Expected runId and a nonnegative actionSeq");
        var key = (runId, actionSeq.Value);
        RunState? live = SimHost.LiveRun();
        if (Ledger.TryGetValue(key, out Entry? existing))
            return JsonNode.DeepEquals(existing.Request, request) ? Reply(existing) :
                Reject("ERR_IDEMPOTENCY_CONFLICT", "Action sequence already has a different payload");
        if (runId != SimHost.RunId || live == null)
            return SimHost.RunLoss != null && runId == SimHost.RunId
                ? Reject("ERR_RUN_LOST", SimHost.Text(SimHost.RunLoss, "reason")!)
                : Reject("ERR_INVALID_ACTION", "Run is not accepting actions");
        if (!SimHost.AiOwnsWrites)
            return Reject("ERR_CONTROL_OWNERSHIP", "AI does not own the run");

        long? decision = SimHost.Number<long>(request, "decisionSeq");
        long? version = SimHost.Number<long>(request, "observationVersion");
        // An accepted action runs on the next pump. Its offered version still owns the slot.
        if (_active is { Dispatched: false } queued && decision == queued.DecisionSeq
            && version == SimHost.Number<long>(queued.Request, "observationVersion"))
            return Reject("ERR_DECISION_OCCUPIED", "Decision is already claimed");

        Snapshot snapshot = Refresh();
        if (version != _observationVersion)
            return Reject("ERR_STALE_OBSERVATION", "Observation version changed");
        if (decision is long sequence && Occupied.Contains(sequence))
            return Reject("ERR_DECISION_OCCUPIED", "Decision is already claimed");
        if (decision != _decisionSeq || decision != _exposedDecisionSeq || version != _exposedObservationVersion || !snapshot.Ready)
            return Reject("ERR_INVALID_ACTION", "Decision window is not available");

        bool cancel = false;
        Func<JsonObject> execute;
        if (request.ContainsKey("selection"))
        {
            if (request.ContainsKey("actionId") || request.ContainsKey("handle")
                || request["selection"] is not JsonObject selection || snapshot.Scope is not { } scope
                || SimHost.Text(selection, "selectionId") != $"sel-{_selectionSeq}")
                return Reject("ERR_INVALID_ACTION", "Invalid selection scope");

            string? mode = SimHost.Text(selection, "mode");
            cancel = mode == "cancel";
            if (cancel)
            {
                if (!scope.Cancelable || (selection["indices"] != null && selection["indices"] is not JsonArray { Count: 0 }))
                    return Reject("ERR_INVALID_ACTION", "Selection cannot be canceled with that payload");
                execute = SimFlows.CancelSelect;
            }
            else
            {
                if (mode != "take" || selection["indices"] is not JsonArray indices
                    || indices.Count < scope.Min || indices.Count > scope.Max)
                    return Reject("ERR_INVALID_ACTION", "Invalid selection count");
                HashSet<int> seen = new();
                foreach (JsonNode? index in indices)
                {
                    if (index is not JsonValue value || !value.TryGetValue(out int pick)
                        || pick < 0 || pick >= scope.Candidates.Count || !seen.Add(pick))
                        return Reject("ERR_INVALID_ACTION", "Selection indices must be unique and in range");
                }
                execute = () => SimFlows.TakeSelect(-1, indices);
            }
        }
        else
        {
            int? id = SimHost.Number<int>(request, "actionId");
            if (id is not int index || index < 0 || index >= snapshot.Actions.Count
                || SimHost.Text(request, "handle") != snapshot.Actions[index].Handle)
                return Reject("ERR_INVALID_ACTION", "Action is absent from the current legal action table");
            execute = snapshot.Actions[index].Execute;
        }

        Entry entry = new(runId, actionSeq.Value, _decisionSeq, (JsonObject)request.DeepClone(), execute,
            SimFlows.DecisionSelectionToken, cancel);
        Ledger.Add(key, entry);
        Occupied.Add(_decisionSeq);
        _active = entry;
        SimHudFeed.InvalidateVisuals();
        JsonObject accepted = Reply(entry);
        SimDeterminismProbe.AfterAccepted();
        return accepted;
    }

    internal static JsonObject Status(JsonObject request)
    {
        if (!SimHost.MatchesRun(request))
            return Reject("ERR_STALE_RUN", "Action belongs to a different run");
        SimHost.LiveRun();
        string? runId = SimHost.RunId;
        long? seq = SimHost.Number<long>(request, "actionSeq");
        return runId != null && seq is long value && Ledger.TryGetValue((runId, value), out Entry? entry)
            ? Reply(entry) : Reject("ERR_INVALID_ACTION", "Action sequence is unknown");
    }

    internal static JsonObject SetSpeed(JsonObject request)
    {
        if (!SimHost.MatchesRun(request))
            return SimHost.Error("ERR_STALE_RUN", "Speed change belongs to a different run");
        double? scale = SimHost.Number<double>(request, "scale");
        if (scale is not (1.0 or 1.5 or 2.0))
            return SimHost.Error("ERR_INVALID_SPEED", "Allowed scales are 1.0, 1.5 and 2.0");
        if (SimHost.NativeOwnsWrites && SimHost.LiveRun() != null)
        {
            if (EngineBusy() || SimHost.NativeGesture || SimHost.NativeTransition || SimNativeInput.Busy)
                return SimHost.Error("ERR_BUSY_SPEED_CHANGE", "Speed changes require an idle native run");
            Engine.TimeScale = scale.Value;
            return new JsonObject { ["scale"] = Engine.TimeScale, ["appliedAtDecisionSeq"] = _decisionSeq };
        }
        Snapshot snapshot = Refresh();
        if (!snapshot.Ready || _active != null || _parent != null || snapshot.Scope != null
            || SimFlows.DecisionSelectionToken != null || EngineBusy())
            return SimHost.Error("ERR_BUSY_SPEED_CHANGE", "Speed changes require an idle decision");
        Engine.TimeScale = scale.Value;
        return new JsonObject { ["scale"] = Engine.TimeScale, ["appliedAtDecisionSeq"] = _decisionSeq };
    }

    internal static void Tick()
    {
        if (_active is { State: "failed" })
        {
            _active = null;
            Advance();
        }
        if (_active is { } active)
        {
            if (!active.Dispatched)
            {
                active.Dispatched = true;
                Dispatch(active);
                return;
            }

            object? selectionToken = SimFlows.DecisionSelectionToken;
            bool opened = selectionToken != null && !ReferenceEquals(active.SelectionToken, selectionToken)
                || active.HasEventTransition && SimFlows.EventRewardPromptOpen;
            if (opened)
            {
                if (_parent != null) ParentStack.Add(_parent);
                _parent = active;
                active.State = "selection_opened";
                _active = null;
                Advance();
            }
            else if (Completed(active) && (opened || CanSettle(active)))
            {
                Finish(active);
                _active = null;
                Advance();
            }
        }

        while (_active == null && _parent is { } parent && Completed(parent)
            && SimFlows.DecisionSelectionToken == null && CanSettle(parent))
        {
            Finish(parent);
            _parent = ParentStack.Count > 0 ? ParentStack[^1] : null;
            if (ParentStack.Count > 0) ParentStack.RemoveAt(ParentStack.Count - 1);
            Advance();
        }
    }

    private static void Dispatch(Entry entry)
    {
        if (SimHost.LiveRun() == null)
        {
            if (entry.State != "failed") Fail(entry, "Run ended before the accepted action could execute");
            return;
        }

        var queue = RunManager.Instance.ActionQueueSet;
        void OnEnqueued(GameAction action)
        {
            if (entry.HasExecution) entry.Action ??= action;
        }
        queue.ActionEnqueued += OnEnqueued;
        _dispatching = entry;
        try
        {
            JsonObject result = entry.Execute!();
            if (SimHost.Value<bool>(result, "ok") == false)
                Fail(entry, SimHost.Text(result, "message") ?? SimHost.Text(result, "error") ?? "Native action rejected");
        }
        catch (Exception ex)
        {
            GD.PrintErr($"[Ninefold.Sim] Accepted action {entry.ActionSeq} threw: {ex}");
            Fail(entry, ex.Message);
        }
        finally
        {
            _dispatching = null;
            queue.ActionEnqueued -= OnEnqueued;
        }
    }

    internal static void Track(Task task)
    {
        if (_dispatching is { HasExecution: true } owner) owner.Task = task;
        else MegaCrit.Sts2.Core.Helpers.TaskHelper.RunSafely(task);
    }

    internal static void TrackTransition(Task task)
    {
        Entry? owner = _dispatching ?? _parent ?? _active;
        if (owner is { HasExecution: true }) (owner.Transitions ??= new()).Add(task);
    }

    internal static void TrackEventTransition(Task task)
    {
        Entry? owner = _dispatching ?? _parent ?? _active;
        if (owner is not { HasExecution: true }) return;
        owner.HasEventTransition = true;
        (owner.Transitions ??= new()).Add(task);
    }

    internal static bool EngineIdleForHandback => !EngineBusy();

    private static bool Completed(Entry entry) =>
        (entry.Task == null || entry.Task.IsCompleted)
        && (entry.Action == null || entry.Action.CompletionTask.IsCompleted)
        && (entry.Transitions == null || entry.Transitions.All(task => task.IsCompleted));

    private static bool CanSettle(Entry entry) =>
        entry.State == "failed" || SimHost.Phase == "ended" ||
        (!SimFlows.Transitioning && (_parent != null && entry != _parent || !EngineBusy()));

    private static void Finish(Entry entry)
    {
        if (entry.State == "failed") return;
        Exception? error = entry.Task?.Exception?.GetBaseException() ?? entry.Action?.Exception?.GetBaseException()
            ?? entry.Transitions?.Select(task => task.Exception?.GetBaseException()).FirstOrDefault(error => error != null);
        if (error != null)
        {
            GD.PrintErr($"[Ninefold.Sim] Accepted action {entry.ActionSeq} task failed: {error}");
            Fail(entry, error.Message);
            return;
        }

        entry.State = entry.Cancel || entry.Task?.IsCanceled == true || entry.Action?.State == GameActionState.Canceled
            || entry.Transitions?.Any(task => task.IsCanceled) == true
            || entry.Task is Task<bool> { IsCompletedSuccessfully: true, Result: false } ? "canceled" : "committed";
        ReleaseExecution(entry);
    }

    private static void Fail(Entry entry, string error)
    {
        entry.State = "failed";
        entry.Error = error;
        ReleaseExecution(entry);
        Engine.TimeScale = 1;
    }

    private static void ReleaseExecution(Entry entry)
    {
        entry.Execute = null;
        entry.SelectionToken = null;
        entry.Task = null;
        entry.Action = null;
        entry.Transitions = null;
    }

    private static void Cancel(Entry? entry)
    {
        if (entry == null || entry.State == "failed") return;
        entry.State = "canceled";
        ReleaseExecution(entry);
    }

    private static void Advance()
    {
        SimHudFeed.InvalidateVisuals();
        _observationVersion++;
        _advanceDecision = true;
        _wasReady = false;
    }

    internal static void Reset()
    {
        SimHudFeed.InvalidateVisuals();
        Ledger.Clear();
        Occupied.Clear();
        ParentStack.Clear();
        _active = _parent = _dispatching = null;
        _fingerprint = null;
        _selectionToken = null;
        _observationVersion = _decisionSeq = _selectionSeq = 0;
        _wasReady = _advanceDecision = false;
        _exposedObservationVersion = _exposedDecisionSeq = -1;
    }

    internal static void InvalidateOwnershipBaseline()
    {
        _exposedObservationVersion = _exposedDecisionSeq = -1;
        Advance();
    }

    internal static void LatchRunLoss(string reason)
    {
        foreach (Entry? entry in new[] { _active }.Concat(ParentStack).Append(_parent))
        {
            if (entry == null) continue;
            entry.LifecycleReason = reason;
            Fail(entry, $"Run lost: {reason}");
        }
        ParentStack.Clear();
        _active = _parent = null;
        InvalidateOwnershipBaseline();
    }

    internal static void SettleTerminalCleanup()
    {
        foreach (Entry? entry in new[] { _active }.Concat(ParentStack).Append(_parent))
        {
            if (entry == null) continue;
            if (entry.Dispatched && Completed(entry)) Finish(entry);
            else Cancel(entry);
        }
        ParentStack.Clear();
        _active = _parent = null;
        if (SimHost.NativeOwnsWrites || SimHost.NativeFinishing) InvalidateOwnershipBaseline();
    }

    internal static void LatchAbandonment()
    {
        Cancel(_active);
        foreach (Entry entry in ParentStack) Cancel(entry);
        Cancel(_parent);
        ParentStack.Clear();
        _active = _parent = null;
        Advance();
    }

    private static JsonObject Reject(string code, string message)
    {
        JsonObject result = SimHost.Error(code, message);
        result["status"] = "rejected";
        return result;
    }

    private static JsonObject Reply(Entry entry) => new()
    {
        ["ok"] = true, ["runId"] = entry.RunId, ["actionSeq"] = entry.ActionSeq,
        ["lifecycleReason"] = entry.LifecycleReason,
        ["decisionSeq"] = entry.DecisionSeq, ["status"] = entry.State, ["error"] = entry.Error,
    };

    internal static JsonObject Done() => new() { ["ok"] = true };
    internal static JsonArray Strings(IEnumerable<string> items) => new(items.Select(item => (JsonNode?)JsonValue.Create(item)).ToArray());
}
